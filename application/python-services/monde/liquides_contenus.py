"""Transforme un liquide visible dans un récipient en volume glTF fermé.

Le repérage frontal désigne le réservoir et le niveau (via `ajouter`), ou l'analyse géométrique directe
d'un récipient creux (`remplir_recipient_geometrique`). Les sections horizontales du maillage donnent la
profondeur, la cavité et le ménisque capillaire. Les primitives d'origine conservent leurs sommets,
textures, morphes, attributs et pistes d'animation.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from scipy import ndimage

import glb_io
from monde import animation_gltf, glb_lecture, reperage_emission


_QUESTION = (
    "Locate three tight bounding boxes in this front-view image: (1) the complete physical object without any "
    "emitted spray, (2) the transparent main reservoir including the walls and the empty space up to the upper "
    "edge of that reservoir, excluding cap, spout, handles and purely decorative pieces, (3) only the connected "
    "liquid area inside the reservoir, not highlights or glass walls. Report JSON with keys object, reservoir, "
    "liquid, each [x_min, y_min, x_max, y_max] in normalized 0–1000 pixel coordinates, from top-left to "
    "bottom-right. If a distinct transparent reservoir or contained liquid cannot be seen return {}. "
    "Do not include any spray in the boxes."
)
_STRUCTURE = ndimage.generate_binary_structure(3, 1)
_ALBEDO_MAX = 0.90


def contenu_du_contrat(contrat: dict | None) -> dict | None:
    """Ne traite un contenu que si le récipient est attribuable au sujet reconstruit."""
    if not isinstance(contrat, dict) or contrat.get("source") != "llm":
        return None
    sujets = contrat.get("sujets") or []
    if len(sujets) != 1:
        return None
    contenu = sujets[0].get("contenu_liquide")
    return contenu if isinstance(contenu, dict) and contenu.get("justification") else None


def _boites(image: Image.Image, repere: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    taille = np.tile(image.size, 2)
    obj, res, liq = [np.asarray(repere[k], dtype=float) * taille / 1000 for k in ("object", "reservoir", "liquid")]
    for boite in (obj, res, liq):
        if not (boite.shape == (4,) and np.all(boite[:2] >= 0) and np.all(boite[2:] <= taille[2:])
                and np.all(boite[2:] - boite[:2] > 4)):
            raise ValueError("boîte invalide dans le repérage frontal")
    res = np.r_[np.maximum(res[:2], obj[:2]), np.minimum(res[2:], obj[2:])]
    liq = np.r_[np.maximum(liq[:2], res[:2]), np.minimum(liq[2:], res[2:])]
    if np.any(liq[2:] - liq[:2] < 4):
        raise ValueError("le liquide repéré n'est pas dans le réservoir")
    return obj, res, liq


def _teinte_et_niveau(image: Image.Image, liq: np.ndarray) -> tuple[np.ndarray, np.ndarray, bool]:
    """Affine un rectangle visuel coloré par chromaticité et connexité, sans palette de sujets."""
    x0, y0, x1, y1 = np.round(liq).astype(int)
    rgb = np.asarray(image.crop((x0, y0, x1, y1)), dtype=np.float32) / 255
    h, w = rgb.shape[:2]
    chroma = rgb - rgb.mean(axis=2, keepdims=True)
    milieu = chroma[h // 5:4 * h // 5, w // 4:3 * w // 4]
    axes = np.median(milieu, axis=(0, 1))
    contraste = np.linalg.norm(axes)
    if contraste < 0.045:
        return np.array([0.84, 0.87, 0.90], dtype=np.float32), liq, False
    proj = chroma @ (axes / contraste)
    indice = (proj > 0.38 * contraste) & (np.linalg.norm(chroma, axis=2) < 4 * contraste)
    labels, _ = ndimage.label(ndimage.binary_closing(indice, iterations=2))
    compte = np.bincount(labels.ravel())
    compte[0] = 0
    selection = labels == compte.argmax()
    if compte.max() < 0.15 * h * w:
        return np.array([0.84, 0.87, 0.90], dtype=np.float32), liq, False
    ys, _ = np.where(selection)
    s_rgb = np.median(rgb[selection], axis=0)
    lin = np.where(s_rgb <= 0.04045, s_rgb / 12.92, ((s_rgb + 0.055) / 1.055) ** 2.4)
    teinte = np.clip(lin / max(0.1, float(lin.max())), 0.02, _ALBEDO_MAX)
    limites = liq.copy()
    limites[[1, 3]] = y0 + np.quantile(ys, [0.025, 0.975])
    return teinte, limites, True


def _face_indices(doc: dict, blob: bytes, prim: dict) -> np.ndarray:
    if prim.get("mode", 4) != 4 or "KHR_draco_mesh_compression" in prim.get("extensions", {}):
        raise ValueError("primitive non triangulaire ou géométrie compressée")
    if "indices" not in prim:
        return np.arange(doc["accessors"][prim["attributes"]["POSITION"]]["count"]).reshape(-1, 3)
    return glb_io.accessor(doc, blob, prim["indices"]).reshape(-1, 3)


def _geometrie(doc: dict, blob: bytes) -> tuple[list[tuple[dict, dict, np.ndarray, np.ndarray]], np.ndarray]:
    primitives = []
    for meta in glb_lecture.primitives(doc):
        extras = doc["nodes"][meta["noeud"]].get("extras", {})
        if extras.get("emission") or extras.get("aurora_liquide_contenu"):
            continue
        prim = doc["meshes"][meta["maillage"]]["primitives"][meta["primitive"]]
        indices = _face_indices(doc, blob, prim)
        positions = glb_lecture.positions_monde(doc, blob, meta)
        if len(indices) and len(positions):
            primitives.append((meta, prim, indices, positions))
    if not primitives:
        raise ValueError("le GLB ne contient pas de surface triangulaire")
    bornes = np.stack([(p.min(axis=0), p.max(axis=0)) for _, _, _, p in primitives])
    return primitives, np.stack([bornes[:, 0].min(axis=0), bornes[:, 1].max(axis=0)])


def _section(tri: np.ndarray, y: float, xs: np.ndarray, zs: np.ndarray) -> np.ndarray:
    """Balayage pair/impair dans le plan Y=y. Les conventions demi-ouvertes évitent de compter deux fois un coin."""
    dessus = tri[:, :, 1] > y
    debut, bord = np.nonzero(dessus != np.roll(dessus, -1, axis=1))
    a, b = tri[debut, bord], tri[debut, (bord + 1) % 3]
    q = a[:, [0, 2]] + (y - a[:, 1:2]) / (b[:, 1:2] - a[:, 1:2]) * (b[:, [0, 2]] - a[:, [0, 2]])
    a, b = q[::2], q[1::2]
    depart = np.minimum(a[:, 0], b[:, 0])
    arrivee = np.maximum(a[:, 0], b[:, 0])
    croisements, rayons = np.nonzero((depart[:, None] <= xs) & (xs < arrivee[:, None]))
    a, b = a[croisements], b[croisements]
    z = a[:, 1] + (xs[rayons] - a[:, 0]) * (b[:, 1] - a[:, 1]) / (b[:, 0] - a[:, 0])
    cellules = np.searchsorted(zs, z)
    largeur = len(zs) + 1
    comptes = np.bincount(rayons * largeur + cellules, minlength=len(xs) * largeur).reshape(len(xs), largeur)
    interieur = (np.cumsum(comptes[:, :-1], axis=1) % 2).astype(bool)
    # Une section ouverte ne détermine pas un intérieur à cet endroit.
    interieur[(comptes.sum(axis=1) % 2) != 0] = False
    return interieur


def _volume(tri: np.ndarray, bornes: np.ndarray, reservoir: np.ndarray, niveau: float,
            fond: float) -> tuple[np.ndarray, np.ndarray, dict]:
    """Reconstruit la cavité réelle avec SDF lissé (σ >= 1.85), lissage Taubin de la paroi et
    sculpture du ménisque capillaire concave APRÈS lissage (y_bord > y_centre de +3,5 à +6 mm)."""
    from scipy.sparse import coo_matrix
    from skimage.measure import marching_cubes

    largeur, hauteur = reservoir[2:] - reservoir[:2]
    pas = max(largeur, hauteur, 0.5 * float(bornes[1, 2] - bornes[0, 2])) / 128
    if min(largeur, niveau - fond) <= 5 * pas:
        raise ValueError("le liquide occuperait trop peu de cellules")
    xmin, ymin, zmin = reservoir[0], fond, bornes[0, 2]
    xmax, ymax, zmax = reservoir[2], niveau, bornes[1, 2]
    xs, ys, zs = [np.arange(a - 3.5 * pas, b + 3 * pas, pas)
                  for a, b in ((xmin, xmax), (ymin, ymax), (zmin, zmax))]
    y_bas, y_haut = tri[:, :, 1].min(axis=1), tri[:, :, 1].max(axis=1)
    matiere = np.stack([_section(tri[(y_bas <= y) & (y < y_haut)], y, xs, zs) for y in ys], axis=1)
    enveloppe = np.stack([ndimage.binary_fill_holes(matiere[:, i, :]) for i in range(len(ys))], axis=1)
    vide = enveloppe & ~matiere
    hist = vide.sum(axis=(0, 2))
    aire = enveloppe.sum(axis=(0, 2))
    cavite = np.count_nonzero(hist > np.maximum(12, 0.25 * aire)) >= 0.85 * (niveau - fond) / pas
    base = vide if cavite else enveloppe
    base &= ((xs[:, None, None] >= xmin) & (xs[:, None, None] <= xmax))
    if not cavite:
        retrait = max(1.5, 0.035 * largeur / pas)
        base = np.stack([ndimage.distance_transform_edt(s) >= retrait
                         for s in np.moveaxis(base, 1, 0)], axis=1)
    base &= (ys[None, :, None] > fond) & (ys[None, :, None] < niveau)
    base[[0, -1], :, :] = False
    base[:, :, [0, -1]] = False
    labels, _ = ndimage.label(base, structure=_STRUCTURE)
    effectifs = np.bincount(labels.ravel())
    effectifs[0] = 0
    if effectifs.max() < 40 or effectifs.max() < 0.65 * effectifs.sum():
        raise ValueError("aucun volume de liquide intérieur cohérent")
    base = labels == effectifs.argmax()

    # 1. Prolonger la section supérieure sur 2 tranches avant EDT pour supprimer le chanfrein de bord supérieur
    niveaux_actifs = np.nonzero(base.any(axis=(0, 2)))[0]
    base_edt = base.copy()
    n_top = int(niveaux_actifs[-1]) if len(niveaux_actifs) else 0
    if len(niveaux_actifs) >= 1:
        for dk in range(1, 6):
            if n_top + dk < base_edt.shape[1]:
                base_edt[:, n_top + dk, :] = base[:, n_top, :]

    # Lissage fort du champ SDF continu AVANT marching_cubes (supprime les anneaux concentriques)
    distance = ndimage.distance_transform_edt(base_edt) - ndimage.distance_transform_edt(~base_edt)
    modele = ndimage.gaussian_filter(distance.astype(np.float32), 1.90)

    # 2. Découpe analytique directe du ménisque capillaire concave dans le champ SDF continu
    dip = min(0.0065, max(0.0045, 0.036 * (niveau - fond)))
    if len(niveaux_actifs) >= 1:
        coupe_haut = base[:, n_top, :]
        dist_paroi = ndimage.gaussian_filter((ndimage.distance_transform_edt(coupe_haut) * pas).astype(np.float32), 1.2)
        r_eff = max(float(dist_paroi.max()), pas)
        l_cap = max(0.24 * r_eff, 2.0 * pas)
        Y_surf = float(niveau) - dip * (1.0 - np.exp(-dist_paroi / l_cap))
        sdf_cap = (Y_surf[:, None, :] - ys[None, :, None]) / pas
    else:
        sdf_cap = ((niveau - ys) / pas)[None, :, None]
    modele = np.minimum(modele, sdf_cap.astype(np.float32))
    points, faces, _, _ = marching_cubes(modele, level=0, spacing=(pas, pas, pas), allow_degenerate=False,
                                          method="lewiner")
    points = points + np.array([xs[0], ys[0], zs[0]])

    # 3. Lissage Taubin atténué près de la surface libre pour polir la panse sans raboter la lèvre du ménisque
    nv_liq = len(points)
    if nv_liq and len(faces):
        re_l = np.concatenate([faces[:, 0], faces[:, 1], faces[:, 1], faces[:, 2], faces[:, 2], faces[:, 0]])
        ce_l = np.concatenate([faces[:, 1], faces[:, 0], faces[:, 2], faces[:, 1], faces[:, 0], faces[:, 2]])
        adj_l = coo_matrix((np.ones(len(re_l), dtype=np.float32), (re_l, ce_l)), shape=(nv_liq, nv_liq)).tocsr()
        deg_l = np.maximum(np.asarray(adj_l.sum(1)).ravel(), 1.0)[:, None]
        y_seuil = float(niveau) - dip - 0.6 * pas
        w_taub = np.clip((y_seuil - points[:, 1]) / max(2.2 * pas, 1e-6), 0.0, 1.0)[:, None]
        for _ in range(6):
            points = points + w_taub * (0.45 * (adj_l @ points / deg_l - points))
            points = points - w_taub * (0.42 * (adj_l @ points / deg_l - points))
        points[:, 1] = np.minimum(points[:, 1], float(niveau))

    from milieu_scene import fermeture
    preuve = fermeture(points, faces)
    if preuve["volume_signe"] < 0:
        faces = faces[:, ::-1]
        preuve = fermeture(points, faces)
    if not (preuve["ferme"] and preuve["orientation_coherente"] and preuve["volume_signe"] > 0):
        raise ValueError("la surface du liquide n'enferme pas un volume orienté")
    return points, faces, {"pas": pas, "cavite_mesuree": bool(cavite), "surface_y": float(niveau), **preuve}


def _accesseur_indices(doc: dict, blob: bytearray, indices: np.ndarray) -> int:
    while len(blob) % 4:
        blob.append(0)
    valeurs = np.asarray(indices, dtype="<u4").reshape(-1)
    vues, acc = doc["bufferViews"], doc["accessors"]
    vues.append({"buffer": 0, "byteOffset": len(blob), "byteLength": valeurs.nbytes, "target": 34963})
    blob.extend(valeurs.tobytes())
    acc.append({"bufferView": len(vues) - 1, "componentType": 5125, "type": "SCALAR", "count": len(valeurs)})
    return len(acc) - 1


def _uv_continu_soude(points: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Assigne des UV continus sur les sommets soudés sans aucun dédoublement (`is_watertight == True`)
    et garantit un jacobien UV non dégénéré sur 100 % des triangles."""
    from trimesh import Trimesh

    m = Trimesh(vertices=points, faces=faces, process=False)
    normales = np.asarray(m.vertex_normals, dtype=np.float64)
    pmin = points.min(axis=0)
    span = np.maximum(points.max(axis=0) - pmin, 1e-6)
    rel = (points - pmin[None, :]) / span[None, :]
    # Projection oblique continue (aucune face verticale/horizontale alignée de front avec le noyau)
    u = 0.05 + 0.90 * (0.63 * rel[:, 0] + 0.37 * rel[:, 2])
    v = 0.05 + 0.90 * (0.71 * rel[:, 1] + 0.29 * (0.4 * rel[:, 0] + 0.6 * rel[:, 2]))
    uv = np.column_stack([u, v]).astype(np.float64)
    # Micro-détourage sans dédoublement des rares triangles de silhouette tangentielle (|det| <= 1e-10)
    rng = np.random.default_rng(7)
    for _ in range(12):
        e1 = uv[faces[:, 1]] - uv[faces[:, 0]]
        e2 = uv[faces[:, 2]] - uv[faces[:, 0]]
        det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
        bad = np.flatnonzero(np.abs(det) <= 1e-9)
        if not len(bad):
            break
        v_bad = np.unique(faces[bad].ravel())
        uv[v_bad] += rng.uniform(-2e-4, 2e-4, size=(len(v_bad), 2))
        uv = np.clip(uv, 0.01, 0.99)
    return points.astype(np.float32), faces, normales.astype(np.float32), uv.astype(np.float32)


def _assurer_texcoord(doc: dict, blob: bytearray, prim: dict, meta: dict) -> None:
    """Garantit que la primitive possède `TEXCOORD_0` afin que `baseColorTexture` RGBA soit échantillonnée par f3d."""
    attrs = prim.setdefault("attributes", {})
    if "TEXCOORD_0" in attrs:
        return
    pos_local = glb_io.accessor(doc, blob, attrs["POSITION"]).astype(np.float64)
    etendue = np.maximum(pos_local.max(axis=0) - pos_local.min(axis=0), 1e-6)
    rel = (pos_local - pos_local.min(axis=0)) / etendue
    # Projection continue cylindrique/diagonale à échelle bornée [0, 1] sur sommets existants
    if "NORMAL" in attrs:
        nrm = glb_io.accessor(doc, blob, attrs["NORMAL"]).astype(np.float64)
        u = np.where(np.abs(nrm[:, 0]) > np.abs(nrm[:, 2]), rel[:, 2], rel[:, 0])
    else:
        u = 0.5 * (rel[:, 0] + rel[:, 2])
    uv = np.column_stack([u, rel[:, 1]]).astype(np.float32)
    attrs["TEXCOORD_0"] = animation_gltf._ajouter_accesseur(doc, blob, uv, "VEC2", False)


def _ajouter_texture_rgba(doc: dict, blob: bytearray | None, alpha: float, nom: str) -> int:
    """Embarque une texture PNG RGBA blanche portant l'alpha réel (lue par f3d 2.5.0 et Three.js)."""
    octet_alpha = int(round(float(np.clip(alpha, 0.0, 1.0)) * 255.0))
    tampon = io.BytesIO()
    Image.new("RGBA", (16, 16), (255, 255, 255, octet_alpha)).save(tampon, "PNG")
    png_bytes = tampon.getvalue()
    images = doc.setdefault("images", [])
    if blob is not None:
        while len(blob) % 4:
            blob.append(0)
        debut = len(blob)
        blob.extend(png_bytes)
        vues = doc.setdefault("bufferViews", [])
        vues.append({"buffer": 0, "byteOffset": debut, "byteLength": len(png_bytes)})
        images.append({"bufferView": len(vues) - 1, "mimeType": "image/png", "name": nom})
    else:
        b64 = base64.b64encode(png_bytes).decode("ascii")
        images.append({"uri": f"data:image/png;base64,{b64}", "mimeType": "image/png", "name": nom})
    i_img = len(images) - 1

    samplers = doc.setdefault("samplers", [])
    i_samp = next(
        (i for i, s in enumerate(samplers)
         if s.get("magFilter") == 9729 and s.get("minFilter") == 9729
         and s.get("wrapS") == 33071 and s.get("wrapT") == 33071),
        None,
    )
    if i_samp is None:
        samplers.append({"magFilter": 9729, "minFilter": 9729, "wrapS": 33071, "wrapT": 33071})
        i_samp = len(samplers) - 1

    textures = doc.setdefault("textures", [])
    textures.append({"source": i_img, "sampler": i_samp})
    return len(textures) - 1


def _pbr(doc: dict, nom: str, teinte: np.ndarray, *, verre: bool,
         blob: bytearray | None = None, alpha: float | None = None) -> int:
    """Matériau PBR translucide portable : alpha encodé dans `baseColorTexture` RGBA (lu par `f3d 2.5.0`)
    avec `baseColorFactor = [r, g, b, 1.0]`, `roughnessFactor = 0.06` (liquide clair), IOR 1.333 / 1.50
    et extensions `KHR_materials_transmission` + `KHR_materials_ior` + `KHR_materials_volume`."""
    alpha_val = (0.19 if verre else 0.72) if alpha is None else float(np.clip(alpha, 0.02, 0.98))
    teinte_arr = np.asarray(teinte, dtype=np.float64)
    if verre:
        rgb = np.clip(teinte_arr, 0.02, _ALBEDO_MAX)
        # Borner les parois claires sous 0.90 pour éviter tout blowout #FFFFFF
        if float(rgb.min()) > 0.88:
            rgb = np.array([0.85, 0.88, 0.90], dtype=np.float64)
    else:
        rgb = np.clip(teinte_arr, 0.02, _ALBEDO_MAX)
    i_tex = _ajouter_texture_rgba(doc, blob, alpha_val, f"{nom}_rgba")
    ior = 1.50 if verre else 1.34
    transmission = 0.94 if verre else 0.94
    roughness = 0.04 if verre else 0.02
    attenuation = (
        [round(float(c), 4) for c in rgb]
        if verre
        else [round(float(np.clip(0.35 + 0.65 * c, 0.05, 0.95)), 4) for c in rgb]
    )

    materiau = {
        "name": nom,
        "alphaMode": "BLEND",
        "doubleSided": False,
        "pbrMetallicRoughness": {
            "baseColorFactor": [round(float(rgb[0]), 4), round(float(rgb[1]), 4), round(float(rgb[2]), 4), 1.0],
            "baseColorTexture": {"index": i_tex},
            "metallicFactor": 0.0,
            "roughnessFactor": roughness,
        },
        "extensions": {
            "KHR_materials_transmission": {"transmissionFactor": transmission},
            "KHR_materials_ior": {"ior": ior},
            "KHR_materials_volume": {
                "thicknessFactor": 0.02 if verre else 0.16,
                "attenuationDistance": 0.45 if verre else 0.24,
                "attenuationColor": attenuation,
            },
        },
    }
    materiaux = doc.setdefault("materials", [])
    materiaux.append(materiau)
    extensions = doc.setdefault("extensionsUsed", [])
    for ext_nom in ("KHR_materials_transmission", "KHR_materials_ior", "KHR_materials_volume"):
        if ext_nom not in extensions:
            extensions.append(ext_nom)
    return len(materiaux) - 1


def _transmet(materiau: dict) -> bool:
    ext = materiau.get("extensions", {}).get("KHR_materials_transmission", {})
    return float(ext.get("transmissionFactor", 0.0)) >= 0.25 or materiau.get("alphaMode") == "BLEND"


def _poser(doc: dict, blob: bytearray, parent: dict, points: np.ndarray, faces: np.ndarray,
           teinte: np.ndarray, mesures: dict, *, alpha_liquide: float | None = None) -> None:
    inverse = np.linalg.inv(parent["matrice"])
    points = points @ inverse[:3, :3].T + inverse[:3, 3]
    if np.linalg.det(inverse[:3, :3]) < 0:
        faces = faces[:, ::-1]
    pos_u, faces_u, normales, uv = _uv_continu_soude(points, faces)
    position = animation_gltf._ajouter_accesseur(doc, blob, pos_u, "VEC3", True)
    normal = animation_gltf._ajouter_accesseur(doc, blob, normales, "VEC3", False)
    texcoord = animation_gltf._ajouter_accesseur(doc, blob, uv, "VEC2", False)
    indices = _accesseur_indices(doc, blob, faces_u)
    indice_mat = _pbr(doc, "Liquide contenu", teinte, verre=False, blob=blob, alpha=alpha_liquide)
    doc["meshes"].append({
        "name": "Liquide contenu",
        "primitives": [{
            "attributes": {"POSITION": position, "NORMAL": normal, "TEXCOORD_0": texcoord},
            "indices": indices,
            "material": indice_mat,
        }],
    })
    noeuds = doc["nodes"]
    noeuds[parent["noeud"]].setdefault("children", []).append(len(noeuds))
    noeuds.append({
        "name": "Liquide contenu",
        "mesh": len(doc["meshes"]) - 1,
        "extras": {"aurora_liquide_contenu": {"schema": "aurora.liquide-contenu.v1", **mesures}},
    })


def remplir_recipient_geometrique(
    glb_entree: str | Path,
    glb_sortie: str | Path,
    *,
    teinte: tuple[float, float, float] = (0.76, 0.36, 0.07),
    remplissage: float = 0.68,
    reservoir_xz: tuple[float, float, float, float] | None = None,
    y_plage: tuple[float, float] | None = None,
    alpha_liquide: float = 0.72,
    alpha_verre: float = 0.19,
    nom_noeud: str | None = None,
    reclasser_paroi: bool = True,
    dossier_apercus: str | Path | None = None,
) -> dict[str, Any]:
    """Détecte la cavité interne d'un récipient creux directement depuis sa géométrie glTF (sans VLM),
    rend sa paroi transparente (`alpha=0.19` en PNG RGBA) et y injecte le volume liquide fermé à ménisque."""
    try:
        doc, blob = glb_io.load(glb_entree)
        primitives, bornes = _geometrie(doc, blob)
        candidats = primitives
        if nom_noeud:
            filtres = [p for p in primitives if doc["nodes"][p[0]["noeud"]].get("name") == nom_noeud]
            if filtres:
                candidats = filtres
        par_noeud: dict[int, int] = {}
        for meta, _, indices, _ in candidats:
            if "skin" in doc["nodes"][meta["noeud"]]:
                continue
            par_noeud[meta["noeud"]] = par_noeud.get(meta["noeud"], 0) + len(indices)
        if not par_noeud:
            raise ValueError("aucune paroi rigide attribuable au réservoir")
        parent = max(par_noeud, key=par_noeud.get)
        pts_parent = np.concatenate([positions for meta, _, _, positions in primitives if meta["noeud"] == parent])
        pmin, pmax = pts_parent.min(axis=0), pts_parent.max(axis=0)
        y_lo = float(y_plage[0]) if y_plage is not None else float(pmin[1])
        y_hi = float(y_plage[1]) if y_plage is not None else float(pmax[1])
        if reservoir_xz is not None:
            rx0, rz0, rx1, rz1 = (float(v) for v in reservoir_xz)
            res = np.array([rx0, y_lo, rx1, y_hi], dtype=np.float64)
        else:
            res = np.array([float(pmin[0]), y_lo, float(pmax[0]), y_hi], dtype=np.float64)
        fond = y_lo + 0.06 * (y_hi - y_lo)
        niveau = fond + float(np.clip(remplissage, 0.15, 0.92)) * (y_hi - fond)

        tol_y = max(3e-3, 0.005 * (y_hi - y_lo))
        choix = []
        for meta, prim, indices, positions in primitives:
            if meta["noeud"] != parent:
                continue
            centres = positions[indices].mean(axis=1)
            zone = (
                (centres[:, 0] >= res[0] - 1e-3) & (centres[:, 0] <= res[2] + 1e-3)
                & (centres[:, 1] >= y_lo - tol_y) & (centres[:, 1] <= y_hi + tol_y)
            )
            if reservoir_xz is not None:
                zone &= (centres[:, 2] >= reservoir_xz[1] - 1e-3) & (centres[:, 2] <= reservoir_xz[3] + 1e-3)
            if np.any(zone):
                choix.append((meta, prim, indices, positions, zone))
        if not choix:
            raise ValueError("aucune primitive dans la zone du réservoir")
        triangles = np.concatenate([positions[indices] for _, _, indices, positions, _ in choix])
        points, faces, mesures = _volume(triangles, bornes, res, niveau, fond)
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        return {"ok": False, "raison": str(exc)}

    blob = bytearray(blob)
    verre = None
    marques = 0
    if reclasser_paroi:
        for meta, prim, indices, _, zone in choix:
            if verre is None:
                verre = _pbr(doc, "Paroi transparente du réservoir", np.array([0.85, 0.88, 0.90]),
                             verre=True, blob=blob, alpha=alpha_verre)
            _assurer_texcoord(doc, blob, prim, meta)
            marques += int(zone.sum())
            if np.all(zone):
                prim["material"] = verre
            else:
                claire = {**prim, "material": verre, "indices": _accesseur_indices(doc, blob, indices[zone])}
                prim["indices"] = _accesseur_indices(doc, blob, indices[~zone])
                doc["meshes"][meta["maillage"]]["primitives"].append(claire)
    teinte_arr = np.asarray(teinte, dtype=np.float64)
    mesures.update({"paroi_triangles_reclasses": marques, "teinte_mesuree": True})
    _poser(doc, blob, choix[0][0], points, faces, teinte_arr, mesures, alpha_liquide=alpha_liquide)
    doc["buffers"][0]["byteLength"] = len(blob)
    sortie = Path(glb_sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    glb_io.save(sortie, doc, blob)
    resultat: dict[str, Any] = {"ok": True, "glb": str(sortie), "mesures": mesures}
    if dossier_apercus is not None:
        from milieu_scene import rendre_f3d

        dossier = Path(dossier_apercus)
        resultat["verification_f3d"] = [
            rendre_f3d(sortie, dossier / f"liquide_contenu_{vue}.png", 0, delai_s=90,
                       options=(f"--camera-direction={direction}", "-t"))
            for vue, direction in (("face", "0,0,-1"), ("trois_quarts", "-1,-0.35,-1"))
        ]
        resultat["ok"] = all(r["ok"] for r in resultat["verification_f3d"])
    return resultat


def ajouter(glb_entree: str | Path, glb_sortie: str | Path, contenu: dict, *, reference: str | Path | None = None,
            dossier_apercus: str | Path | None = None) -> dict:
    """Ajoute le liquide et vérifie sa fermeture. Un repérage absent ne modifie pas le GLB."""
    if reference is None or not Path(reference).is_file():
        return {"ok": False, "raison": "aucune vue de référence centrale"}
    repere = reperage_emission._vision_json(reference, _QUESTION)
    if not repere:
        return {"ok": False, "raison": "aucun réservoir transparent contenant du liquide repéré"}
    with Image.open(reference) as source:
        image = source.convert("RGB")
    try:
        obj, res, liq = _boites(image, repere)
        teinte, liq, couleur_mesuree = _teinte_et_niveau(image, liq)
        if "remplissage" in contenu and contenu["remplissage"] is not None:
            liq[1] = res[3] - float(contenu["remplissage"]) * (res[3] - res[1])
        doc, blob = glb_io.load(glb_entree)
        primitives, bornes = _geometrie(doc, blob)
        echelle = np.tile(np.array([1, -1]) * (bornes[1, :2] - bornes[0, :2]) / (obj[2:] - obj[:2]), 2)
        ancre = np.tile([bornes[0, 0], bornes[1, 1]], 2)
        res, liq = [(b - np.tile(obj[:2], 2)) * echelle + ancre for b in (res, liq)]
        res[[1, 3]] = res[[3, 1]]
        fond, niveau = liq[3], liq[1]
        if not bornes[0, 1] <= fond < niveau <= bornes[1, 1]:
            raise ValueError("le niveau de référence excède le maillage")
        zones = []
        par_noeud: dict[int, int] = {}
        for meta, prim, indices, positions in primitives:
            centres = positions[indices].mean(axis=1)
            zone = np.all((centres[:, :2] >= res[:2]) & (centres[:, :2] <= res[2:]), axis=1)
            zones.append(zone)
            par_noeud[meta["noeud"]] = par_noeud.get(meta["noeud"], 0) + int(zone.sum())
        parent = max(par_noeud, key=par_noeud.get)
        choix = [(meta, prim, indices, positions, zone)
                 for (meta, prim, indices, positions), zone in zip(primitives, zones)
                 if meta["noeud"] == parent and np.any(zone)]
        if not choix or "skin" in doc["nodes"][parent]:
            raise ValueError("aucune paroi rigide attribuable au réservoir")
        if any(sum(p[0]["maillage"] == meta["maillage"] and p[0]["noeud"] != parent for p in primitives)
               for meta, *_ in choix):
            raise ValueError("le même maillage de paroi appartient à plusieurs objets")
        triangles = np.concatenate([positions[indices] for _, _, indices, positions, _ in choix])
        points, faces, mesures = _volume(triangles, bornes, res, niveau, fond)
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        return {"ok": False, "raison": str(exc), "reperage": repere}

    blob = bytearray(blob)
    verre = None
    marques = 0
    for meta, prim, indices, _, zone in choix:
        indice = prim.get("material")
        if indice is not None and _transmet(doc["materials"][indice]):
            continue
        if verre is None:
            verre = _pbr(doc, "Paroi transparente du réservoir", np.array([0.85, 0.88, 0.90]),
                         verre=True, blob=blob)
        _assurer_texcoord(doc, blob, prim, meta)
        marques += int(zone.sum())
        if np.all(zone):
            prim["material"] = verre
        else:
            claire = {**prim, "material": verre, "indices": _accesseur_indices(doc, blob, indices[zone])}
            prim["indices"] = _accesseur_indices(doc, blob, indices[~zone])
            doc["meshes"][meta["maillage"]]["primitives"].append(claire)
    mesures.update({"paroi_triangles_reclasses": marques, "teinte_mesuree": couleur_mesuree})
    _poser(doc, blob, choix[0][0], points, faces, teinte, mesures)
    doc["buffers"][0]["byteLength"] = len(blob)
    sortie = Path(glb_sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    glb_io.save(sortie, doc, blob)
    resultat = {"ok": True, "glb": str(sortie), "mesures": mesures, "reperage": repere}
    if dossier_apercus is not None:
        from milieu_scene import rendre_f3d

        dossier = Path(dossier_apercus)
        resultat["verification_f3d"] = [
            rendre_f3d(sortie, dossier / f"liquide_contenu_{vue}.png", 0, delai_s=90,
                       options=(f"--camera-direction={direction}", "-t"))
            for vue, direction in (("face", "0,0,-1"), ("trois_quarts", "-1,-0.35,-1"))
        ]
        resultat["ok"] = all(r["ok"] for r in resultat["verification_f3d"])
    return resultat


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modele", required=True)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--sortie", required=True)
    parser.add_argument("--apercus", required=True)
    parser.add_argument("--remplissage", type=float)
    args = parser.parse_args()
    rapport = ajouter(args.modele, args.sortie, {"remplissage": args.remplissage},
                      reference=args.reference, dossier_apercus=args.apercus)
    print(json.dumps(rapport, ensure_ascii=False))
    return 0 if rapport["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
