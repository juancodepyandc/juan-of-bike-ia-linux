"""Tests de non-régression et preuves réelles glTF 2.0 + `f3d --translucency-support` :
1. `monde.volume_gltf` : maillage volumétrique multi-couches translucide BLEND + dérive animée ;
2. `monde.liquides_contenus` : `baseColorTexture` RGBA + `KHR_materials_transmission` + `KHR_materials_ior=1.333` + ménisque ;
3. `monde.paysage` : `maillage_eau` à ondes capillaires/houle atténuées à 0 sur la rive + transparence Beer-Lambert ;
4. `sculpted_water_animator` : `K = 4` modes harmoniques en quadrature (`<= 4` cibles pour `f3d 2.5.0`).

L'exécution directe avec `--preuves` génère également les 5 livrables démonstratifs et leurs rendus `f3d` dans
`application/output/3d/essais/verification_native_20261118/preuves_milieux_reels/`.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

import numpy as np
import trimesh
from PIL import Image
from trimesh.visual import TextureVisuals
from trimesh.visual.material import PBRMaterial

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "application" / "python-services"
if str(SERVICES) not in sys.path:
    sys.path.insert(0, str(SERVICES))

import animation_multi_sujets as ams  # noqa: E402
import echantillon_animation as ea  # noqa: E402
import glb_io  # noqa: E402
import milieu_scene as ms  # noqa: E402

# Rendus réels : f3d (et Blender pour les cibles de forme) sont des outils du poste, pas des dépendances Python.
AVEC_F3D = unittest.skipUnless(Path(ms.F3D).is_file(), "f3d absent de cette machine : rendu réel impossible")
AVEC_BLENDER = unittest.skipUnless(shutil.which("blender"), "Blender absent de cette machine")
import sculpted_water_animator as swa  # noqa: E402
from monde import composer, emetteurs, export_gltf, gaz, geometrie as g  # noqa: E402
from monde import liquides_contenus, meubles, paysage, rendu, volume_gltf  # noqa: E402
from monde.ir import Instance, Noeud, Objet, Partie, Pose, Scene  # noqa: E402

PREUVES_DIR = ROOT / "application" / "output" / "3d" / "essais" / "verification_native_20261118" / "preuves_milieux_reels"
BOWSER_RIGGE_GLB = (
    ROOT / "application" / "output" / "3d" / "essais" / "verification_native_20261118"
    / "bowser_entier_rigge" / "mouvement" / "mouvement_couleurs.glb"
)


def _ajouter_camera_options_cible(glb: Path, png: Path, cam_pos: tuple[float, float, float],
                                   focal: tuple[float, float, float], *,
                                   hdri: str = "courtyard", resolution: tuple[int, int] = (1000, 750),
                                   instant: float | None = 0.0) -> dict[str, Any]:
    hdri_path = rendu.HDRI / f"{hdri}.exr"
    opts = (
        ["-q", "-t"] if instant is None
        else ["-a", "-q", "-t", "--animation-progress=false"]
    )
    opts.extend([
        f"--camera-position={cam_pos[0]:.3f},{cam_pos[1]:.3f},{cam_pos[2]:.3f}",
        f"--camera-focal-point={focal[0]:.3f},{focal[1]:.3f},{focal[2]:.3f}",
    ])
    if hdri_path.is_file():
        opts.extend([f"--hdri-file={hdri_path}", "-f"])
    return ms.rendre_f3d(glb, png, instant, resolution=resolution, logiciel=True, options=opts)


def _raycast_sol(parties_sol: list[Partie], x: float, z: float, y_haut: float = 250.0) -> float:
    """Raycast vertical descendant sur les triangles réels du sol pour poser sans flotter ni enterrer."""
    maillage = g.fusionner([p.maillage for p in parties_sol if p.nom != "jupe"])
    pts, _, _ = trimesh.ray.ray_triangle.RayMeshIntersector(maillage).intersects_location(
        np.array([[x, y_haut, z]], dtype=np.float64),
        np.array([[0.0, -1.0, 0.0]], dtype=np.float64),
    )
    if len(pts):
        return float(pts[:, 1].max())
    raise ValueError(f"raycast sol vide en ({x}, {z})")


def _eclaircir_arbres_zone(racine_terrain: Noeud, centres_rayons: list[tuple[float, float, float]]) -> None:
    """Écarte les instances d'arbres d'une zone de clairière ou de berge pour dégager la ligne de vue / objets."""
    for nd in racine_terrain.parcourir():
        if not nd.instances:
            continue
        gardes = []
        for inst in nd.instances:
            ix, iz = float(inst.pose.x), float(inst.pose.z)
            if any(math.hypot(ix - cx, iz - cz) < r for cx, cz, r in centres_rayons):
                continue
            gardes.append(inst)
        nd.instances = gardes


def _elaguer_joints_inutiles(doc: dict[str, Any], blob: bytes) -> tuple[dict[str, Any], bytes, int]:
    """Réduit `skins[0]["joints"]` aux seuls os pondérés et à leurs ancêtres hiérarchiques sans toucher aux canaux d'animation."""
    skins = doc.get("skins") or []
    if not skins:
        return doc, blob, 0
    sk = skins[0]
    old_joints: list[int] = [int(j) for j in (sk.get("joints") or [])]
    if len(old_joints) <= 120:
        return doc, blob, len(old_joints)

    node_to_old = {nid: idx for idx, nid in enumerate(old_joints)}
    parent_of: dict[int, int] = {}
    for p_idx, nd in enumerate(doc.get("nodes") or []):
        for ch in nd.get("children") or []:
            parent_of[int(ch)] = p_idx

    weighted_nodes: set[int] = set()
    for msh in doc.get("meshes") or []:
        for pr in msh.get("primitives") or []:
            attrs = pr.get("attributes") or {}
            if "JOINTS_0" in attrs and "WEIGHTS_0" in attrs:
                ji = glb_io.accessor(doc, blob, attrs["JOINTS_0"])
                wi = glb_io.accessor(doc, blob, attrs["WEIGHTS_0"])
                for idx in np.unique(ji[wi > 1e-6]):
                    if 0 <= int(idx) < len(old_joints):
                        weighted_nodes.add(old_joints[int(idx)])

    keep_nodes: set[int] = set(weighted_nodes)
    for wn in list(weighted_nodes):
        cur = wn
        while cur in parent_of:
            cur = parent_of[cur]
            if cur in node_to_old:
                keep_nodes.add(cur)
    if "skeleton" in sk and int(sk["skeleton"]) in node_to_old:
        keep_nodes.add(int(sk["skeleton"]))

    kept_local = sorted(node_to_old[n] for n in keep_nodes if n in node_to_old)
    if not kept_local:
        return doc, blob, len(old_joints)

    old_to_new = {old: new for new, old in enumerate(kept_local)}
    out = json.loads(json.dumps(doc))
    bin_arr = bytearray(blob)

    from monde import animation_gltf
    out["skins"][0]["joints"] = [old_joints[k] for k in kept_local]
    ibm_idx = sk.get("inverseBindMatrices")
    if ibm_idx is not None:
        ibm = glb_io.accessor(doc, blob, ibm_idx).astype(np.float32)
        ibm_kept = np.ascontiguousarray(ibm[kept_local], dtype="<f4")
        while len(bin_arr) % 4:
            bin_arr.append(0)
        off = len(bin_arr)
        bin_arr.extend(ibm_kept.tobytes())
        out["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": ibm_kept.nbytes})
        out["accessors"].append({
            "bufferView": len(out["bufferViews"]) - 1,
            "componentType": 5126,
            "count": len(kept_local),
            "type": "MAT4",
        })
        out["skins"][0]["inverseBindMatrices"] = len(out["accessors"]) - 1

    # Remap JOINTS_0 on every skinned primitive (unused weight-0 slots safely map to 0)
    lut = np.zeros(len(old_joints), dtype=np.uint16)
    for old_k, new_k in old_to_new.items():
        lut[old_k] = new_k

    for msh in out.get("meshes") or []:
        for pr in msh.get("primitives") or []:
            attrs = pr.get("attributes") or {}
            if "JOINTS_0" in attrs:
                ji_old = glb_io.accessor(doc, blob, attrs["JOINTS_0"]).astype(np.int64)
                ji_new = np.ascontiguousarray(lut[np.clip(ji_old, 0, len(old_joints) - 1)], dtype="<u2")
                while len(bin_arr) % 4:
                    bin_arr.append(0)
                off = len(bin_arr)
                bin_arr.extend(ji_new.tobytes())
                out["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": ji_new.nbytes})
                out["accessors"].append({
                    "bufferView": len(out["bufferViews"]) - 1,
                    "componentType": 5123,
                    "count": len(ji_new),
                    "type": "VEC4",
                })
                attrs["JOINTS_0"] = len(out["accessors"]) - 1

    out["buffers"][0]["byteLength"] = len(bin_arr)
    return out, bytes(bin_arr), len(kept_local)


def _construire_carafe_et_socle(chemin_glb: Path) -> None:
    """Carafe en verre lissée par PCHIP (cavité interne fermée) posée sur un socle mouluré."""
    from scipy.interpolate import PchipInterpolator

    # Courbe extérieure lisse et continue (pied évasé -> panse -> col cintré -> lèvre évasée)
    pts_ext = np.array([
        [0.0, 0.0],
        [0.105, 0.0],
        [0.122, 0.025],
        [0.158, 0.095],
        [0.168, 0.165],
        [0.140, 0.245],
        [0.082, 0.325],
        [0.064, 0.395],
        [0.068, 0.455],
        [0.084, 0.502],
    ], dtype=np.float64)
    pts_int = np.array([
        [0.072, 0.506],
        [0.056, 0.455],
        [0.052, 0.395],
        [0.068, 0.322],
        [0.124, 0.242],
        [0.150, 0.165],
        [0.140, 0.098],
        [0.104, 0.042],
        [0.0, 0.036],
    ], dtype=np.float64)

    def _echantillonner_courbe(pts: np.ndarray, n_dense: int = 24) -> list[tuple[float, float]]:
        d = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
        s = np.linspace(0.0, d[-1], n_dense)
        r_fn = PchipInterpolator(d, pts[:, 0])
        y_fn = PchipInterpolator(d, pts[:, 1])
        return [(float(max(0.0, r_fn(si))), float(y_fn(si))) for si in s]

    profil_carafe = _echantillonner_courbe(pts_ext, 28) + _echantillonner_courbe(pts_int, 24)
    carafe = g.revolution(profil_carafe, y=0.22, sections=64)
    socle_pierre = g.revolution([(0.0, 0.0), (0.28, 0.0), (0.28, 0.04), (0.24, 0.08), (0.24, 0.18),
                                 (0.255, 0.195), (0.255, 0.22), (0.0, 0.22)], sections=48)
    bague_laiton = g.revolution([(0.066, 0.365), (0.075, 0.365), (0.075, 0.388), (0.066, 0.388), (0.066, 0.365)],
                                y=0.22, sections=48)
    noeud = Noeud("carafe_ensemble", parties=[
        Partie(socle_pierre, "pierre", "socle"),
        Partie(bague_laiton, "laiton", "collier"),
        Partie(carafe, "verre", "carafe_verre"),
    ])
    export_gltf.exporter(Scene(noeud), chemin_glb, resolution=256)


def _construire_fontaine_monumentale(chemin_glb: Path, dossier_tmp: Path) -> Path:
    """Fontaine monumentale native multi-matériaux (pierre sculptée, pavés, becs laiton creux, écume, jets)."""
    fontaine = meubles.generer("fontaine", style="classique", largeur=4.2, profondeur=4.2, hauteur=2.8, graine=5)
    parties_extra = [
        Partie(g.cylindre(2.45, 0.10, y=0.0, sections=64), "paves", "parvis"),
    ]
    racine = Noeud(
        "fontaine_monumentale",
        parties=parties_extra,
        instances=[Instance(fontaine, Pose(0.0, 0.0, 0.0, 0.10), "fontaine")],
    )
    jets_noeuds, pistes_totales = composer.emissions_des_objets(racine)
    racine.enfants.extend(jets_noeuds)

    export_gltf.exporter(Scene(racine), chemin_glb, resolution=512)
    from monde import animation_gltf
    animation_gltf.injecter(chemin_glb, pistes_totales, nom="fontaine_jets")
    return chemin_glb


def generer_preuves(dossier_sortie: Path = PREUVES_DIR) -> dict[str, Any]:
    """Génère les 5 vrais livrables `.glb` et leurs rendus multi-angles `f3d --translucency-support`."""
    dossier_sortie = Path(dossier_sortie)
    renders_dir = dossier_sortie / "renders"
    dossier_sortie.mkdir(parents=True, exist_ok=True)
    renders_dir.mkdir(parents=True, exist_ok=True)
    rapport: dict[str, Any] = {}

    with tempfile.TemporaryDirectory(dir=dossier_sortie, prefix=".build_") as tmp_s:
        tmp = Path(tmp_s)

        # ── 1. 1_liquide_complet.glb : carafe translucide à ménisque + bassin vagues + galets + jet ──
        carafe_brute = tmp / "carafe_brute.glb"
        carafe_pleine = tmp / "carafe_pleine.glb"
        _construire_carafe_et_socle(carafe_brute)
        res_carafe = liquides_contenus.remplir_recipient_geometrique(
            carafe_brute, carafe_pleine,
            teinte=(0.78, 0.36, 0.06), remplissage=0.68,
            y_plage=(0.22, 0.725), alpha_liquide=0.36, alpha_verre=0.19,
            nom_noeud="carafe_ensemble", reclasser_paroi=True,
        )
        assert res_carafe["ok"], res_carafe

        orig_jet_b = np.array([-0.9, 0.64, -0.4], dtype=np.float64)
        dir_jet_b = np.array([0.35, 1.0, 0.2], dtype=np.float64)
        dir_jet_b /= float(np.linalg.norm(dir_jet_b))
        r_imp_b = meubles._impact_radial_jet(orig_jet_b, dir_jet_b, 0.50, 1.4, echelle=0.75)
        dh_b = max(math.hypot(float(dir_jet_b[0]), float(dir_jet_b[2])), 1e-6)
        cx_imp_b = float(orig_jet_b[0] + dir_jet_b[0] / dh_b * r_imp_b)
        cz_imp_b = float(orig_jet_b[2] + dir_jet_b[2] / dh_b * r_imp_b)

        bassin_parties = [
            Partie(g.boite(4.84, 0.10, 4.84, x=0.0, y=0.0, z=0.0), "pierre", "socle_bassin"),
            Partie(g.plaque(g.rectangle_xz(-2.14, -2.14, 2.14, 2.14), 0.04, y=0.08), "gravier", "fond_gravier"),
            Partie(g.boite(4.8, 0.65, 0.25, x=0.0, y=0.0, z=-2.28), "pierre", "bord_nord"),
            Partie(g.boite(4.8, 0.65, 0.25, x=0.0, y=0.0, z=2.28), "pierre", "bord_sud"),
            Partie(g.boite(0.25, 0.65, 4.3, x=-2.28, y=0.0, z=0.0), "pierre", "bord_ouest"),
            Partie(g.boite(0.25, 0.65, 4.3, x=2.28, y=0.0, z=0.0), "pierre", "bord_est"),
            Partie(g.cylindre(0.14, 0.52, x=-0.9, y=0.0, z=-0.4, sections=32), "pierre", "fut_buse"),
            Partie(g.cylindre(0.06, 0.12, x=-0.9, y=0.52, z=-0.4, sections=32), "laiton", "buse"),
            Partie(meubles._anneau_ecume(0.11, 0.020, cx=cx_imp_b, y=0.522, cz=cz_imp_b), "vapeur", "ecume_impact_0"),
            Partie(meubles._anneau_ecume(0.21, 0.013, cx=cx_imp_b, y=0.521, cz=cz_imp_b), "vapeur", "ecume_impact_1"),
        ]
        rng = np.random.default_rng(17)
        galets = []
        for idx_g in range(12):
            gx = float(rng.uniform(-1.7, 1.7))
            gz = float(rng.uniform(-1.7, 1.7))
            if math.hypot(gx + 0.9, gz + 0.4) < 0.45:
                continue
            r_g = meubles.generer("rocher", largeur=float(rng.uniform(0.32, 0.65)),
                                  profondeur=float(rng.uniform(0.32, 0.60)),
                                  hauteur=float(rng.uniform(0.14, 0.30)), graine=40 + idx_g)
            galets.append(Instance(r_g, Pose(gx, gz, float(rng.uniform(0, 6.28)), 0.10), f"galet_{idx_g}"))
        jet_bassin, pistes_jet, _ = emetteurs.veine(
            emetteurs.Emission("jet_liquide", origine=(-0.9, 0.64, -0.4), direction=(0.35, 1.0, 0.2),
                               echelle=0.75, nom="jet_bassin", graine=9),
            niveau=0.50, receptacle=1.4,
        )
        bassin_glb = tmp / "bassin_decor.glb"
        export_gltf.exporter(
            Scene(Noeud("bassin", parties=bassin_parties, instances=galets, enfants=[jet_bassin])),
            bassin_glb, resolution=256,
        )
        from monde import animation_gltf
        animation_gltf.injecter(bassin_glb, pistes_jet, nom="jet")

        eau_vive_glb = tmp / "bassin_eau_vive.glb"
        ms.construire_volume_liquide(
            centre_xz=(0.0, 0.0), empreinte_xz=(4.28, 4.28), fond_y=0.02, surface_y=0.52,
            duree_s=2.0, amplitude=0.055, longueur_onde=0.95,
            couleur=ms.couleur_milieu_profond(), chemin=eau_vive_glb, alpha=0.45,
        )
        glb_1 = dossier_sortie / "1_liquide_complet.glb"
        ams.composer([
            {"glb": bassin_glb, "nom": "Bassin_Galets_Jet", "recalage": None},
            {"glb": eau_vive_glb, "nom": "Eau_Gerstner", "recalage": None},
            {"glb": carafe_pleine, "nom": "Carafe_Menisque",
             "recalage": {"echelle": 2.4, "translation": [2.95, 0.0, 0.4]}},
        ], glb_1)
        # Rendu statique au repos SANS --animation-time + instants animés
        r1 = [
            _ajouter_camera_options_cible(glb_1, renders_dir / "1_liquide_statique_repos.png", (5.1, 3.15, 4.9), (0.8, 0.55, 0.05), instant=None),
            _ajouter_camera_options_cible(glb_1, renders_dir / "1_liquide_face.png", (1.55, 2.75, 8.85), (1.15, 0.72, 0.1), instant=0.08),
            _ajouter_camera_options_cible(glb_1, renders_dir / "1_liquide_trois_quarts.png", (5.1, 3.15, 4.9), (0.8, 0.55, 0.05), instant=0.5),
            _ajouter_camera_options_cible(glb_1, renders_dir / "1_liquide_carafe_zoom.png", (2.95, 1.32, 3.15), (2.95, 0.92, 0.4), instant=0.1),
            _ajouter_camera_options_cible(glb_1, renders_dir / "1_liquide_plongee_galets.png", (-2.2, 3.8, 2.8), (0.0, 0.2, 0.0), instant=1.0),
        ]
        rapport["1_liquide_complet"] = {"glb": str(glb_1), "carafe": res_carafe["mesures"], "rendus": r1}

        # ── 2. 2_paysage_nature_erode.glb : montagnes érodées, neige, roche, sable, lac ondulé, forêt ──
        fab = composer.fabrique_meubles()
        racine_p, rel_p = paysage.terrain(220.0, "montagneux", "foret_de_coniferes", eau="lac", graine=4,
                                          fabrique=fab, budget_triangles=620_000)
        xs_s = np.linspace(-95.0, 95.0, 96)
        Xg, Zg = np.meshgrid(xs_s, xs_s)
        Hg = rel_p(Xg, Zg)
        lv_p = float(rel_p.niveau_eau or 0.0)
        dans_lac = Hg < lv_p - 0.35
        cx_lac = float(Xg[dans_lac].mean()) if dans_lac.any() else 0.0
        cz_lac = float(Zg[dans_lac].mean()) if dans_lac.any() else 0.0

        # Cherche un sommet enneigé opposé à une rive basse du lac pour cadrer lac + rivage + falaises + cimes
        hmin_p = float(rel_p.h.min())
        neige_mask = (Hg - hmin_p) / max(rel_p.amplitude, 1e-6) > 0.74
        cand_pics = np.argwhere(neige_mask)
        best_tri_vue = None
        best_tri_sc = -1e9
        ts_ray = np.linspace(0.04, 0.96, 40)
        for rad in (36.0, 48.0, 62.0):
            for a_deg in range(0, 360, 20):
                ang = math.radians(a_deg)
                dv = np.array([math.cos(ang), math.sin(ang)])
                vx, vz = cx_lac + dv[0] * rad, cz_lac + dv[1] * rad
                if max(abs(vx), abs(vz)) > 96.0:
                    continue
                vh = float(rel_p(vx, vz))
                if vh > lv_p + 12.0:
                    continue
                # Cherche le pic enneigé le plus aligné dans la direction opposée au point de vue (-dv)
                pts_neige = np.column_stack([Xg.ravel()[neige_mask.ravel()], Zg.ravel()[neige_mask.ravel()]])
                hs_neige = Hg.ravel()[neige_mask.ravel()]
                if not len(pts_neige):
                    continue
                vecs = pts_neige - np.array([cx_lac, cz_lac])
                aligns = (vecs @ (-dv)) / np.maximum(np.linalg.norm(vecs, axis=1), 1e-6)
                j_pk = int(np.argmax(aligns + 0.015 * (hs_neige - lv_p)))
                px_k, py_k, pz_k = float(pts_neige[j_pk, 0]), float(hs_neige[j_pk]), float(pts_neige[j_pk, 1])

                cam_y_r = max(vh + 5.0, lv_p + 14.0)
                m_l = float((cam_y_r + ts_ray * (lv_p + 0.2 - cam_y_r)
                             - rel_p(vx + ts_ray * (cx_lac - vx), vz + ts_ray * (cz_lac - vz))).min())
                m_p = float((cam_y_r + ts_ray * (py_k + 0.5 - cam_y_r)
                             - rel_p(vx + ts_ray * (px_k - vx), vz + ts_ray * (pz_k - vz))).min())
                if m_l < 1.2 or m_p < -2.0:
                    continue
                sc = min(m_l, 8.0) + min(m_p, 8.0) + 0.25 * (py_k - lv_p) - 0.5 * abs(vh - lv_p - 2.0)
                if sc > best_tri_sc:
                    best_tri_sc = sc
                    best_tri_vue = (vx, cam_y_r, vz, dv, px_k, py_k, pz_k)

        if best_tri_vue is not None:
            vx_r, vy_r, vz_r, best_dir, pic_x, pic_y, pic_z = best_tri_vue
            best_cam_ras = (vx_r, vy_r, vz_r)
        else:
            i_pic = int(np.argmax(Hg))
            pic_x, pic_y, pic_z = float(Xg.ravel()[i_pic]), float(Hg.ravel()[i_pic]), float(Zg.ravel()[i_pic])
            best_dir = np.array([cx_lac - pic_x, cz_lac - pic_z], dtype=np.float64)
            best_dir /= max(float(np.linalg.norm(best_dir)), 1e-9)
            best_cam_ras = (cx_lac + best_dir[0] * 48.0, lv_p + 22.0, cz_lac + best_dir[1] * 48.0)
        cible_lac_pic = (0.52 * cx_lac + 0.48 * pic_x, 0.58 * lv_p + 0.42 * pic_y, 0.52 * cz_lac + 0.48 * pic_z)

        # Point de berge sec sans arbre devant l'objectif sur le même côté dégagé du lac
        rs_b = np.linspace(12.0, 48.0, 32)
        b_xs, b_zs = cx_lac + best_dir[0] * rs_b, cz_lac + best_dir[1] * rs_b
        b_hs = rel_p(b_xs, b_zs)
        sec_i = np.nonzero((b_hs > lv_p + 0.4) & (b_hs < lv_p + 4.5))[0]
        if len(sec_i):
            ib = int(sec_i[0])
            bx_c, bz_c = float(b_xs[ib] + best_dir[0] * 3.5), float(b_zs[ib] + best_dir[1] * 3.5)
        else:
            bx_c, bz_c = best_cam_ras[0], best_cam_ras[2]
        cam_berge_p = (bx_c + best_dir[0] * 6.5, max(float(rel_p(bx_c, bz_c)) + 6.8, lv_p + 7.2), bz_c + best_dir[1] * 6.5)
        _eclaircir_arbres_zone(racine_p, [
            (bx_c, bz_c, 9.5),
            (cam_berge_p[0], cam_berge_p[2], 7.0),
            (bx_c - best_dir[0] * 8.0, bz_c - best_dir[1] * 8.0, 6.5),
        ])
        # Rochers granitiques Voronoi le long du rivage pour casser la ligne de berge lisse
        tang_p = np.array([-best_dir[1], best_dir[0]], dtype=np.float64)
        rochers_riv = []
        for idx_rr, (off_t, sc_r) in enumerate(((-9.5, 1.35), (-3.8, 0.95), (5.2, 1.50), (11.5, 1.15))):
            cand_x = float(0.82 * cx_lac + 0.18 * pic_x + tang_p[0] * off_t)
            cand_z = float(0.82 * cz_lac + 0.18 * pic_z + tang_p[1] * off_t)
            # Avancer vers la berge sèche si le point tombe dans le lac
            for step_d in np.linspace(0.0, 18.0, 25):
                tx = cand_x - best_dir[0] * float(step_d)
                tz = cand_z - best_dir[1] * float(step_d)
                th = float(rel_p.hauteur_maillage(tx, tz))
                if lv_p + 0.12 <= th <= lv_p + 2.2:
                    rk_p = meubles.generer("rocher", largeur=1.8 * sc_r, profondeur=1.5 * sc_r,
                                           hauteur=1.05 * sc_r, graine=120 + idx_rr)
                    rochers_riv.append(Instance(rk_p, Pose(tx, tz, 0.9 * idx_rr, th - 0.30 * sc_r),
                                                f"rocher_rivage_{idx_rr}"))
                    break
        if rochers_riv:
            racine_p.enfants.append(Noeud("rochers_rivage", instances=rochers_riv))

        glb_2 = dossier_sortie / "2_paysage_nature_erode.glb"
        exp_2 = paysage.exporter_glb(racine_p, rel_p, glb_2, resolution=512)
        cam_aer_p = (
            cx_lac + best_dir[0] * 175.0 - best_dir[1] * 18.0,
            max(pic_y + 115.0, lv_p + 172.0),
            cz_lac + best_dir[1] * 175.0 + best_dir[0] * 18.0,
        )
        cam_ras_p = (
            cx_lac + best_dir[0] * 135.0 - best_dir[1] * 10.0,
            max(lv_p + 62.0, float(rel_p(np.clip(best_cam_ras[0], -105, 105), np.clip(best_cam_ras[2], -105, 105))) + 18.0),
            cz_lac + best_dir[1] * 135.0 + best_dir[0] * 10.0,
        )
        cible_aero = (0.72 * cx_lac + 0.28 * pic_x, 0.55 * lv_p + 0.45 * pic_y, 0.72 * cz_lac + 0.28 * pic_z)
        cible_ras = (0.62 * cx_lac + 0.38 * pic_x, 0.58 * lv_p + 0.42 * pic_y, 0.62 * cz_lac + 0.38 * pic_z)
        # Vue berge dégagée cadrant le lac au premier plan, les sapins du rivage et les cimes enneigées
        cible_berge_p = (0.86 * cx_lac + 0.14 * pic_x, lv_p + 4.8, 0.86 * cz_lac + 0.14 * pic_z)
        r2 = [
            _ajouter_camera_options_cible(glb_2, renders_dir / "2_paysage_vue_aerienne.png",
                                          cam_aer_p, cible_aero, hdri="forest", instant=0.3),
            _ajouter_camera_options_cible(glb_2, renders_dir / "2_paysage_vue_rasante.png",
                                          cam_ras_p, cible_ras, hdri="sunrise", instant=0.7),
            _ajouter_camera_options_cible(glb_2, renders_dir / "2_paysage_vue_berge.png",
                                          cam_berge_p, cible_berge_p, hdri="forest", instant=1.1),
        ]
        rapport["2_paysage_nature_erode"] = {"glb": str(glb_2), "export": exp_2, "rendus": r2}

        # ── 3. 3_brume_volumetrique_reelle.glb : vraie brume 3D BLEND Navier-Stokes dans un vallon boisé ──
        obs_vallon = [(-2.5, 1.2, 2.2), (2.2, 2.0, 2.0), (-0.8, -2.6, 2.6), (4.5, 0.6, 2.0), (3.2, -1.5, 1.8)]
        racine_v, rel_v = paysage.terrain(46.0, "vallonne", "foret_temperee", eau="aucune", graine=7,
                                          fabrique=fab, budget_triangles=240_000, obstacles=obs_vallon)
        # Clairière dégagée devant le vallon central et sur l'axe des caméras
        _eclaircir_arbres_zone(racine_v, [
            (0.5, 1.5, 8.5), (0.0, 9.0, 7.0), (8.5, 8.5, 6.0), (-7.5, 6.5, 5.5), (3.2, -1.5, 4.5), (-3.5, -5.5, 4.5),
        ])
        y_creux = float(rel_v(0.0, 0.0))
        lanterne = meubles.generer("lampadaire_rue", style="classique", hauteur=4.2, graine=2)
        parties_sol_v = next(n for n in racine_v.parcourir() if n.nom == "sol").parties
        y_lanterne = _raycast_sol(parties_sol_v, 3.2, -1.5)
        rochers_v = []
        for idx_r, (rx, rz, sc) in enumerate(((-2.5, 1.2, 1.4), (2.2, 2.0, 1.1), (-0.8, -2.6, 1.5), (4.5, 0.6, 1.2))):
            yr = _raycast_sol(parties_sol_v, rx, rz)
            rk = meubles.generer("rocher", largeur=1.4 * sc, profondeur=1.2 * sc, hauteur=0.9 * sc, graine=80 + idx_r)
            rochers_v.append(Instance(rk, Pose(rx, rz, 0.7 * idx_r, yr - 0.15), f"rocher_vallon_{idx_r}"))
        racine_v.enfants.append(Noeud("decor_vallon", instances=[
            Instance(lanterne, Pose(3.2, -1.5, -0.8, y_lanterne - 0.05), "lanterne_vallon"),
            *rochers_v,
        ]))
        glb_3 = dossier_sortie / "3_brume_volumetrique_reelle.glb"
        export_gltf.exporter(Scene(racine_v), glb_3, resolution=256)

        vol_vapeur = gaz.simuler("vapeur", direction=(0.65, 0.35, 0.45), graine=5, resolution=48, nom="brume_vallon")
        vol_spray = gaz.simuler("brume", direction=(0.85, 0.25, 0.4), graine=3, resolution=44, nom="nappe_brume")
        vol_vapeur_place = vol_vapeur.place((-0.8, y_creux + 0.05, -1.0), 10.2)
        vol_spray_place = vol_spray.place((-1.5, y_creux + 0.35, -0.8), 13.5)
        inj_3 = volume_gltf.injecter(
            glb_3, [vol_vapeur_place, vol_spray_place],
            nb_couches=22, resolution_tuile=256, hauteur_plancher=rel_v.hauteur_maillage,
        )
        r3 = [
            _ajouter_camera_options_cible(glb_3, renders_dir / "3_brume_face.png",
                                          (0.4, max(float(rel_v(0.4, 12.5)) + 3.4, y_creux + 4.4), 12.5),
                                          (0.8, y_creux + 1.5, -0.5), hdri="forest", instant=0.25),
            _ajouter_camera_options_cible(glb_3, renders_dir / "3_brume_oblique.png",
                                          (10.5, max(float(rel_v(10.5, 10.0)) + 4.2, y_creux + 6.2), 10.0),
                                          (0.8, y_creux + 1.5, -0.5), hdri="forest", instant=0.5),
            _ajouter_camera_options_cible(glb_3, renders_dir / "3_brume_rasante.png",
                                          (-8.5, max(float(rel_v(-8.5, 7.5)) + 2.6, y_creux + 3.0), 7.5),
                                          (0.8, y_creux + 1.4, -0.5), hdri="courtyard", instant=0.8),
        ]
        rapport["3_brume_volumetrique_reelle"] = {"glb": str(glb_3), "injection": inj_3, "rendus": r3}

        # ── 4. 4_objet_complexe_pbr.glb : fontaine monumentale pierre + bronze + eau vive + jets ──
        glb_4 = dossier_sortie / "4_objet_complexe_pbr.glb"
        _construire_fontaine_monumentale(glb_4, tmp)
        r4 = [
            _ajouter_camera_options_cible(glb_4, renders_dir / "4_objet_statique_repos.png",
                                          (6.05, 3.65, 6.05), (0.0, 1.80, 0.0), hdri="courtyard", instant=None),
            _ajouter_camera_options_cible(glb_4, renders_dir / "4_objet_face.png",
                                          (0.0, 3.05, 8.65), (0.0, 1.85, 0.0), hdri="courtyard", instant=0.2),
            _ajouter_camera_options_cible(glb_4, renders_dir / "4_objet_trois_quarts.png",
                                          (6.05, 3.65, 6.05), (0.0, 1.80, 0.0), hdri="courtyard", instant=0.5),
            _ajouter_camera_options_cible(glb_4, renders_dir / "4_objet_detail.png",
                                          (2.15, 2.05, 2.35), (0.15, 1.25, 0.15), hdri="studio", instant=0.8),
        ]
        rapport["4_objet_complexe_pbr"] = {"glb": str(glb_4), "rendus": r4}

        # ── 5. 5_scene_vivante_integrale.glb : Paysage + Lac animé + Brume + Fontaine + Bowser riggé ──
        rel_5_init, _ = paysage.relief_carre(110.0, "collines", eau="lac", graine=9)
        xs5 = np.linspace(-42.0, 42.0, 60)
        X5, Z5 = np.meshgrid(xs5, xs5)
        H5 = rel_5_init(X5, Z5)
        lv5 = float(rel_5_init.niveau_eau or 0.0)
        lac_m5 = H5 < lv5 - 0.25
        lx5 = float(X5[lac_m5].mean()) if lac_m5.any() else 0.0
        lz5 = float(Z5[lac_m5].mean()) if lac_m5.any() else 0.0

        pente5 = rel_5_init.pente_deg(X5, Z5)
        dist_lac = np.hypot(X5 - lx5, Z5 - lz5)
        candidats_berge = (H5 > lv5 + 0.55) & (H5 < lv5 + 3.8) & (pente5 < 16.0) & (dist_lac > 10.0) & (dist_lac < 32.0)
        if candidats_berge.any():
            idx_best = np.argmin(np.where(candidats_berge, dist_lac + 0.4 * pente5, np.inf))
            bx_ref, bz_ref = float(X5.ravel()[idx_best]), float(Z5.ravel()[idx_best])
        else:
            bx_ref, bz_ref = lx5 + 16.0, lz5 + 12.0

        dir_lac = np.array([lx5 - bx_ref, lz5 - bz_ref], dtype=np.float64)
        dir_lac /= max(float(np.linalg.norm(dir_lac)), 1e-9)
        tang_lac = np.array([-dir_lac[1], dir_lac[0]])
        lacet_vers_lac = math.atan2(dir_lac[0], dir_lac[1])

        fx_obj, fz_obj = bx_ref + tang_lac[0] * 4.8, bz_ref + tang_lac[1] * 4.8
        bx_banc, bz_banc = bx_ref - tang_lac[0] * 4.4, bz_ref - tang_lac[1] * 4.4
        lx_lamp, lz_lamp = bx_banc + tang_lac[0] * 1.4 - dir_lac[0] * 1.9, bz_banc + tang_lac[1] * 1.4 - dir_lac[1] * 1.9

        # Terrassements disjoints avant construction du maillage terrain : zéro pente sous Bowser
        paysage.terrasser_emprise(
            rel_5_init, fx_obj, fz_obj, rayon_plat=2.5, rayon_raccord=3.6,
            hauteur_cible=max(float(rel_5_init(fx_obj, fz_obj)), lv5 + 0.60),
        )
        paysage.terrasser_emprise(
            rel_5_init, bx_banc, bz_banc, rayon_plat=1.4, rayon_raccord=2.4,
            hauteur_cible=max(float(rel_5_init(bx_banc, bz_banc)), lv5 + 0.50),
        )
        paysage.terrasser_emprise(
            rel_5_init, bx_ref, bz_ref, rayon_plat=1.7, rayon_raccord=2.3,
            hauteur_cible=max(float(rel_5_init(bx_ref, bz_ref)), lv5 + 0.50),
        )

        racine_5, rel_5 = paysage.terrain(
            110.0, "collines", "foret_temperee", eau="lac", graine=9,
            fabrique=fab, budget_triangles=340_000, relief_existant=rel_5_init,
        )

        parties_sol_5 = next(n for n in racine_5.parcourir() if n.nom == "sol").parties
        y_font5 = _raycast_sol(parties_sol_5, fx_obj, fz_obj)
        y_banc5 = _raycast_sol(parties_sol_5, bx_banc, bz_banc)
        y_lamp5 = _raycast_sol(parties_sol_5, lx_lamp, lz_lamp)

        # Dégager la berge et l'axe des caméras autour du personnage, de la fontaine et du banc
        _eclaircir_arbres_zone(racine_5, [(bx_ref, bz_ref, 7.5), (fx_obj, fz_obj, 7.0), (bx_banc, bz_banc, 5.5)])

        banc5 = meubles.generer("banc_public", style="classique", graine=3)
        lamp5 = meubles.generer("lampadaire_rue", style="classique", hauteur=4.5, graine=6)
        racine_5.enfants.append(Noeud("mobilier_berge", instances=[
            Instance(banc5, Pose(bx_banc, bz_banc, lacet_vers_lac, y_banc5 - 0.005), "banc_berge"),
            Instance(lamp5, Pose(lx_lamp, lz_lamp, lacet_vers_lac, y_lamp5 - 0.005), "lanterne_berge"),
        ]))

        paysage_5_glb = tmp / "paysage_5.glb"
        paysage.exporter_glb(racine_5, rel_5, paysage_5_glb, resolution=512, animer_eau=True, splat_continu=True)

        fontaine_5_glb = tmp / "fontaine_5.glb"
        _construire_fontaine_monumentale(fontaine_5_glb, tmp)

        y_char5 = float(rel_5.hauteur_maillage(bx_ref, bz_ref))
        entrees_5 = [
            {"glb": paysage_5_glb, "nom": "Paysage_Lac", "recalage": None},
            {"glb": fontaine_5_glb, "nom": "Fontaine_Monumentale",
             "recalage": {"echelle": 0.95, "translation": [fx_obj, y_font5 - 0.005, fz_obj]}},
        ]
        if BOWSER_RIGGE_GLB.is_file():
            import aurora_gltf_animator as aga

            doc_b, blob_b = glb_io.load(BOWSER_RIGGE_GLB)
            doc_ba, blob_ba, _info_b = aga.SkeletalFluidSolver().solve(
                doc_b, blob_b, action="idle_breathing", duration=2.4, fps=24, root_in_place=True,
            )
            doc_ba, blob_ba, _nb_joints = _elaguer_joints_inutiles(doc_ba, bytes(blob_ba))
            bowser_anime_glb = tmp / "bowser_anime.glb"
            glb_io.save(bowser_anime_glb, doc_ba, bytes(blob_ba))
            ech_b = ea.Echantillonneur(doc_ba, bytes(blob_ba))
            b_lo, b_hi = ech_b.boite([None, *np.linspace(0.0, 2.4, 25).tolist()])
            h_bowser = max(float(b_hi[1] - b_lo[1]), 1e-4)
            echelle_b = 1.95 / h_bowser
            ty_b = y_char5 - float(b_lo[1]) * echelle_b + 0.002
            entrees_5.append({
                "glb": bowser_anime_glb,
                "nom": "Personnage_Bowser_Rigge",
                "recalage": {"echelle": echelle_b, "translation": [bx_ref, ty_b, bz_ref]},
            })
        else:
            biped = ROOT / "application" / "output" / "3d" / "essais" / "verification_native_20261118" / "complex_multiphysics_showcase" / "entities" / "demoC_biped_a_walk.glb"
            entrees_5.append({
                "glb": biped,
                "nom": "Personnage_Rigge",
                "recalage": {"echelle": 1.3, "translation": [bx_ref, y_char5, bz_ref]},
            })

        glb_5 = dossier_sortie / "5_scene_vivante_integrale.glb"
        ams.composer(entrees_5, glb_5)

        doc5, bin5 = animation_gltf._lire(glb_5)
        for nd in doc5.get("nodes", []):
            if nd.get("name") in ("Personnage_Bowser_Rigge", "Personnage_Rigge"):
                # Avant local de Bowser orienté vers -Z -> rotation `lacet_vers_lac - 0.15` regarde le lac et la berge
                half = 0.5 * (lacet_vers_lac - 0.15)
                nd["rotation"] = [0.0, math.sin(half), 0.0, math.cos(half)]
        animation_gltf._ecrire(glb_5, doc5, bin5)

        brume_5 = gaz.simuler("brume", direction=(-tang_lac[0] * 0.35 + dir_lac[0] * 0.25, 0.14,
                                                -tang_lac[1] * 0.35 + dir_lac[1] * 0.25),
                              graine=11, resolution=48, nom="brume_lac")
        brume_5_place = brume_5.place(
            (bx_ref + dir_lac[0] * 10.5 + tang_lac[0] * 4.5, lv5 + 0.04,
             bz_ref + dir_lac[1] * 10.5 + tang_lac[1] * 4.5),
            20.0,
        )
        inj_5 = volume_gltf.injecter(
            glb_5, [brume_5_place], nb_couches=22, resolution_tuile=256,
            hauteur_plancher=lambda x, z: np.maximum(rel_5.hauteur_maillage(x, z), lv5),
        )

        focale5 = (0.48 * bx_ref + 0.34 * fx_obj + 0.18 * bx_banc, y_char5 + 1.5,
                   0.48 * bz_ref + 0.34 * fz_obj + 0.18 * bz_banc)

        def _cam_haut(x: float, z: float, h_min: float) -> tuple[float, float, float]:
            if abs(x) < 52.0 and abs(z) < 52.0:
                return (x, max(h_min, float(rel_5(x, z)) + 3.2), z)
            return (x, h_min, z)

        cam_front = _cam_haut(bx_ref + dir_lac[0] * 14.5 - tang_lac[0] * 3.8,
                              bz_ref + dir_lac[1] * 14.5 - tang_lac[1] * 3.8, y_char5 + 5.2)
        cam_side = _cam_haut(bx_ref - tang_lac[0] * 15.5 + dir_lac[0] * 4.5,
                             bz_ref - tang_lac[1] * 15.5 + dir_lac[1] * 4.5, y_char5 + 4.4)
        cam_aero = _cam_haut(lx5 + dir_lac[0] * 16.0, lz5 + dir_lac[1] * 16.0, lv5 + 22.0)
        cam_opp = _cam_haut(bx_ref - dir_lac[0] * 13.0 + tang_lac[0] * 8.0,
                            bz_ref - dir_lac[1] * 13.0 + tang_lac[1] * 8.0, y_char5 + 6.0)

        r5 = [
            _ajouter_camera_options_cible(glb_5, renders_dir / "5_scene_statique_repos.png",
                                          cam_front, focale5, hdri="courtyard", instant=None),
            _ajouter_camera_options_cible(glb_5, renders_dir / "5_scene_integrale_berge.png",
                                          cam_front, focale5, hdri="courtyard", instant=0.15),
            _ajouter_camera_options_cible(glb_5, renders_dir / "5_scene_integrale_profil.png",
                                          cam_side, focale5, hdri="courtyard", instant=0.5),
            _ajouter_camera_options_cible(glb_5, renders_dir / "5_scene_integrale_aerienne.png",
                                          cam_aero, focale5, hdri="forest", instant=0.85),
            _ajouter_camera_options_cible(glb_5, renders_dir / "5_scene_integrale_dos.png",
                                          cam_opp, focale5, hdri="sunrise", instant=1.15),
        ]
        rapport["5_scene_vivante_integrale"] = {"glb": str(glb_5), "brume": inj_5["volumes"], "rendus": r5}

        # ── 6. 6_arbre_dans_brume_anim_curl.glb : Arbre botanique animé + halo brume curl CPU (statique, face & 3/4) ──
        arbre_src = dossier_sortie / "arbre_brume_source.glb"
        arbre_obj = meubles.generer("arbre", style="feuillu", hauteur=3.0, graine=4)
        export_gltf.exporter(Scene(Noeud("arbre_source", instances=[Instance(arbre_obj, Pose(), "arbre")])),
                             arbre_src, resolution=512)
        import aurora_gltf_animator as aga_m

        glb_6 = dossier_sortie / "6_arbre_dans_brume_anim_curl.glb"
        res_6 = aga_m.animate_glb_multiphysics(
            arbre_src, glb_6,
            prompt="arbre dans la brume animée par tourbillons curl",
            solvers=["skeletal", "particles"], duration=2.4, fps=24,
        )
        r6 = [
            _ajouter_camera_options_cible(glb_6, renders_dir / "6_arbre_brume_statique_repos.png",
                                          (5.8, 2.25, 5.8), (0.0, 1.48, 0.0), hdri="courtyard", instant=None),
            _ajouter_camera_options_cible(glb_6, renders_dir / "6_arbre_brume_curl_face.png",
                                          (0.0, 1.95, 8.2), (0.0, 1.48, 0.0), hdri="forest", instant=0.45),
            _ajouter_camera_options_cible(glb_6, renders_dir / "6_arbre_brume_curl_34.png",
                                          (5.8, 2.25, 5.8), (0.0, 1.48, 0.0), hdri="courtyard", instant=1.10),
        ]
        rapport["6_arbre_dans_brume_anim_curl"] = {"glb": str(glb_6), "anim": res_6.get("solver_reports"), "rendus": r6}

    (dossier_sortie / "rapport_preuves.json").write_text(
        json.dumps(rapport, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return rapport


class TestVolumeGltfTranslucide(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vapeur = gaz.simuler("vapeur", graine=2, resolution=28, nom="vap")
        cls.brume = gaz.simuler("brume", direction=(0.9, 0.35, 0.0), graine=1, resolution=36, nom="spr")

    def test_maillage_volumetrique_couches_beer_lambert_et_anti_blowout(self):
        for vol in (self.vapeur, self.brume):
            with self.subTest(milieu=vol.milieu):
                m = volume_gltf.construire_maillage_volume_translucide(vol, nb_couches=22, resolution_tuile=64)
                self.assertTrue(16 <= m["nb_couches"] <= 28)
                self.assertEqual(len(m["cibles"]), 2)
                self.assertLessEqual(max(m["base_color_factor"][:3]), 0.90)
                atlas = m["atlas_rgba"]
                self.assertEqual(atlas.ndim, 3)
                self.assertEqual(atlas.shape[2], 4)
                self.assertGreaterEqual(int(atlas[..., 3].max()), 15)
                # Aucun bord polygonal opaque : bords de l'atlas strictement à alpha = 0
                self.assertEqual(int(atlas[0, :, 3].max()), 0)
                self.assertEqual(int(atlas[-1, :, 3].max()), 0)
                self.assertEqual(int(atlas[:, 0, 3].max()), 0)
                self.assertEqual(int(atlas[:, -1, 3].max()), 0)
                # Bouffées douces 96-128 non parallèles : alpha <= 0.14, normales N=(0,1,0) et emissiveFactor présent
                self.assertLessEqual(int(atlas[..., 3].max()), 38)
                self.assertTrue(96 <= m["mesures_maillage"]["couches"] <= 128)
                self.assertTrue(np.allclose(m["normales"], [0.0, 1.0, 0.0], atol=1e-5))
                self.assertIsNotNone(m["emissive_factor"])
                # Anti-blowout #FFFFFF sur les pixels RGB
                self.assertFalse(np.all(atlas[..., :3] == 255, axis=2).any())

    def test_hauteur_plancher_empeche_penetration_sol(self):
        rel_h = lambda x, z: 2.5 + 0.4 * np.sin(0.5 * x) * np.cos(0.5 * z)
        vol = self.brume.place((0.0, 2.0, 0.0), 8.0)
        m = volume_gltf.construire_maillage_volume_translucide(
            vol, nb_couches=20, resolution_tuile=64, hauteur_plancher=rel_h,
        )
        verts = m["positions"]
        sol_y = rel_h(verts[:, 0], verts[:, 2])
        self.assertTrue(np.all(verts[:, 1] >= sol_y + 0.02))
        d0, d1 = m["cibles"][0][0], m["cibles"][1][0]
        for ang in np.linspace(0.0, 2.0 * math.pi, 12, endpoint=False):
            p_t = verts + math.cos(ang) * d0 + math.sin(ang) * d1
            self.assertTrue(np.all(p_t[:, 1] >= rel_h(p_t[:, 0], p_t[:, 2]) + 0.019))

    @AVEC_F3D
    def test_injection_preserve_aurora_volume_et_rend_dans_f3d(self):
        with tempfile.TemporaryDirectory() as tmp:
            tasse = Path(tmp) / "tasse.glb"
            export_gltf.exporter(Scene(Noeud("tasse", parties=[Partie(g.cylindre(0.05, 0.1), "ceramique", "corps")])),
                                 tasse, resolution=32)
            # Ajoute une animation préalable pour prouver qu'elle n'est pas altérée
            from monde import animation_gltf
            animation_gltf.injecter(tasse, {"tasse": {"temps": [0.0, 1.0], "translation": [[0, 0, 0], [0, 0.02, 0]]}},
                                    nom="existant")
            doc_av, _ = glb_io.load(tasse)
            vol = self.vapeur.place((0.0, 0.12, 0.0), 1.0)
            rep = volume_gltf.injecter(tasse, [vol], nb_couches=18, resolution_tuile=64)
            self.assertTrue(rep["ok"])
            relus = volume_gltf.lire(tasse)
            self.assertEqual(len(relus), 1)
            self.assertTrue(all(np.array_equal(a, b) for a, b in zip(relus[0]["images"], vol.images)))

            doc_ap, blob_ap = glb_io.load(tasse)
            # Préservation des animations et accesseurs existants
            self.assertEqual(doc_ap["animations"][:len(doc_av["animations"])], doc_av["animations"])
            noeud = next(n for n in doc_ap["nodes"] if n.get("name") == "vap")
            self.assertIn("mesh", noeud)
            mesh = doc_ap["meshes"][noeud["mesh"]]
            prim = mesh["primitives"][0]
            self.assertEqual(len(prim["targets"]), 2)
            mat = doc_ap["materials"][prim["material"]]
            self.assertEqual(mat["alphaMode"], "BLEND")
            self.assertFalse(mat["doubleSided"])
            self.assertIn("KHR_materials_specular", mat.get("extensions", {}))
            self.assertEqual(mat["pbrMetallicRoughness"]["roughnessFactor"], 1.0)
            self.assertEqual(mat["pbrMetallicRoughness"]["metallicFactor"], 0.0)
            self.assertIn("baseColorTexture", mat["pbrMetallicRoughness"])
            alpha_moy = ms.alpha_texture(doc_ap, blob_ap, mat["pbrMetallicRoughness"]["baseColorTexture"]["index"])
            self.assertIsNotNone(alpha_moy)
            self.assertTrue(0.0 < alpha_moy < 0.5)

            png = Path(tmp) / "f3d_vol.png"
            r = ms.rendre_f3d(tasse, png, 0.25, resolution=(480, 480), logiciel=True, options=("-a", "-t"))
            self.assertTrue(r["ok"], r)
            self.assertLessEqual(r["part_blanc_pur"], 0.01)


class TestLiquidesContenusPBR(unittest.TestCase):
    def test_pbr_embarque_base_color_texture_rgba_et_extensions(self):
        doc: dict[str, Any] = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 0}]}
        blob = bytearray()
        idx_v = liquides_contenus._pbr(doc, "Verre", np.ones(3), verre=True, blob=blob)
        idx_l = liquides_contenus._pbr(doc, "Liquide", np.array([0.75, 0.35, 0.08]), verre=False, blob=blob)
        for idx, ior, rug_max, tr_min in ((idx_v, 1.50, 0.05, 0.92), (idx_l, 1.34, 0.03, 0.92)):
            mat = doc["materials"][idx]
            pbr = mat["pbrMetallicRoughness"]
            self.assertEqual(mat["alphaMode"], "BLEND")
            self.assertEqual(pbr["baseColorFactor"][3], 1.0)
            self.assertIn("baseColorTexture", pbr)
            self.assertLessEqual(pbr["roughnessFactor"], rug_max)
            self.assertAlmostEqual(mat["extensions"]["KHR_materials_ior"]["ior"], ior, places=2)
            self.assertIn("KHR_materials_transmission", mat["extensions"])
            self.assertGreaterEqual(mat["extensions"]["KHR_materials_transmission"]["transmissionFactor"], tr_min)
            self.assertIn("KHR_materials_volume", mat["extensions"])
        self.assertIn("KHR_materials_transmission", doc["extensionsUsed"])
        self.assertIn("KHR_materials_ior", doc["extensionsUsed"])
        self.assertIn("KHR_materials_volume", doc["extensionsUsed"])

    @AVEC_F3D
    def test_remplissage_geometrique_cree_liquide_ferme_translucide_f3d(self):
        with tempfile.TemporaryDirectory() as tmp:
            brute = Path(tmp) / "carafe.glb"
            pleine = Path(tmp) / "carafe_pleine.glb"
            _construire_carafe_et_socle(brute)
            res = liquides_contenus.remplir_recipient_geometrique(
                brute, pleine, teinte=(0.76, 0.35, 0.07), remplissage=0.68,
                y_plage=(0.22, 0.725), nom_noeud="carafe_ensemble",
            )
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["mesures"]["cavite_mesuree"])
            self.assertTrue(res["mesures"]["ferme"])
            self.assertGreater(res["mesures"]["volume_signe"], 0.0)

            doc, blob = glb_io.load(pleine)
            # 0 triangle de verre opaque résiduel sur le fond ou la paroi de la carafe
            verre_opaque = [m for m in doc["materials"] if m.get("name") == "verre"]
            for m_op in verre_opaque:
                idx_op = doc["materials"].index(m_op)
                for msh in doc["meshes"]:
                    for pr in msh["primitives"]:
                        self.assertNotEqual(pr.get("material"), idx_op)

            noeud_liq = next(n for n in doc["nodes"] if n.get("name") == "Liquide contenu")
            prim = doc["meshes"][noeud_liq["mesh"]]["primitives"][0]
            self.assertIn("TEXCOORD_0", prim["attributes"])
            # Soudure étanche conservée même après génération des UV continus
            pos_liq = glb_io.accessor(doc, blob, prim["attributes"]["POSITION"]).astype(np.float64)
            tri_liq = ea.triangles(doc, blob, prim)
            m_liq = trimesh.Trimesh(vertices=pos_liq, faces=tri_liq, process=False)
            self.assertTrue(m_liq.is_watertight)
            # Ménisque capillaire concave réel sur la surface libre supérieure : bord plus haut que le centre
            up_v = np.unique(tri_liq[m_liq.face_normals[:, 1] > 0.5])
            pos_up = pos_liq[up_v]
            y_hi_liq = float(pos_up[:, 1].max())
            bande_haut = pos_up[pos_up[:, 1] >= y_hi_liq - 0.012]
            r_bh = np.hypot(bande_haut[:, 0], bande_haut[:, 2])
            self.assertGreater(len(bande_haut), 20)
            y_centre = float(bande_haut[r_bh <= float(np.quantile(r_bh, 0.25)), 1].mean())
            y_bord = float(bande_haut[r_bh >= float(np.quantile(r_bh, 0.85)), 1].max())
            self.assertGreater(y_bord - y_centre, 0.002)
            mat = doc["materials"][prim["material"]]
            pbr = mat["pbrMetallicRoughness"]
            alpha_tex = ms.alpha_texture(doc, blob, pbr["baseColorTexture"]["index"])
            self.assertIsNotNone(alpha_tex)
            self.assertAlmostEqual(alpha_tex, 0.72, delta=0.02)
            # Jacobien UV non dégénéré sur chaque face du liquide
            uv = glb_io.accessor(doc, blob, prim["attributes"]["TEXCOORD_0"]).astype(float)
            tri = ea.triangles(doc, blob, prim)
            e1, e2 = uv[tri[:, 1]] - uv[tri[:, 0]], uv[tri[:, 2]] - uv[tri[:, 0]]
            self.assertTrue(np.all(np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) > 0))

            png = Path(tmp) / "carafe_f3d.png"
            r = ms.rendre_f3d(pleine, png, 0.0, resolution=(480, 480), logiciel=True, options=("-a", "-t"))
            self.assertTrue(r["ok"], r)
            self.assertLessEqual(r["part_blanc_pur"], 0.01)


class TestPaysageOndulationsEtRivage(unittest.TestCase):
    def test_maillage_eau_ondule_au_large_et_colle_a_zero_au_rivage(self):
        for eau in ("lac", "riviere", "mer"):
            with self.subTest(eau=eau):
                rel, _ = paysage.relief_carre(180.0, "collines", eau=eau, graine=3)
                m = paysage.maillage_eau(rel, graine=3)
                self.assertIsNotNone(m)
                dessus = m.face_normals[:, 1] > 0.5
                v_dessus = m.vertices[np.unique(m.faces[dessus])]
                h_tri = rel.hauteur_maillage(v_dessus[:, 0], v_dessus[:, 2])
                prof = rel.niveau_eau - h_tri
                rive_croise = (prof >= 0.002) & (prof <= 0.004)
                profond = prof > 0.5
                self.assertTrue(rive_croise.any() and profond.any())
                # Exactement 0.00 % de sommets d'eau sous la triangulation diagonale réelle du terrain
                self.assertTrue(np.all(v_dessus[:, 1] >= h_tri + 0.0019))
                self.assertLessEqual(float((h_tri - rel.niveau_eau).max()), 1e-4)
                # Sur le trait de côte exact, les ondes sont nulles et restent collées à niveau_eau
                self.assertTrue(np.allclose(v_dessus[rive_croise, 1], rel.niveau_eau, atol=1e-5))
                self.assertTrue(np.allclose(v_dessus[prof <= 0.02, 1], rel.niveau_eau, atol=0.0021))
                # Au large, vraies ondulations sur sommets et normales
                self.assertGreater(float(np.ptp(v_dessus[profond, 1])), 0.01)
                n_dessus = m.vertex_normals[np.unique(m.faces[dessus])]
                self.assertGreater(float(np.ptp(n_dessus[profond, 0])), 0.005)
                self.assertTrue(np.all(m.face_normals[dessus, 1] > 0.7))

    def test_terrasser_emprise_et_splat_continu_terrain(self):
        rel, _ = paysage.relief_carre(90.0, "collines", eau="lac", graine=9)
        y_plat = paysage.terrasser_emprise(rel, 12.0, -8.0, rayon_plat=3.2, rayon_raccord=6.5)
        angles = np.linspace(0.0, 2.0 * math.pi, 32, endpoint=False)
        pts_x = 12.0 + 2.8 * np.cos(angles)
        pts_z = -8.0 + 2.8 * np.sin(angles)
        self.assertLess(float(np.ptp(rel(pts_x, pts_z))), 1e-5)
        self.assertAlmostEqual(float(rel(12.0, -8.0)), y_plat, places=5)

        racine, rel2 = paysage.terrain(80.0, "collines", "foret_temperee", eau="lac", graine=9,
                                       vegetation=False, relief_existant=rel)
        with tempfile.TemporaryDirectory() as tmp:
            glb = Path(tmp) / "paysage_splat.glb"
            rep = paysage.exporter_glb(racine, rel2, glb, resolution=128, splat_continu=True)
            self.assertTrue(rep["sol_continu"])
            doc, _ = glb_io.load(glb)
            noms_mat = [m.get("name") for m in doc.get("materials", [])]
            self.assertIn("sol_continu", noms_mat)

    @AVEC_F3D
    def test_exporter_glb_eau_graduee_beer_lambert_et_f3d(self):
        racine, rel = paysage.terrain(120.0, "collines", "foret_temperee", eau="lac", graine=2, vegetation=False)
        with tempfile.TemporaryDirectory() as tmp:
            glb = Path(tmp) / "paysage_lac.glb"
            rep = paysage.exporter_glb(racine, rel, glb, resolution=128)
            self.assertTrue(rep["eau_enrichie"])
            self.assertTrue(rep["eau_animee"])
            doc, blob = glb_io.load(glb)
            self.assertIn("eau_vagues", [a.get("name") for a in doc.get("animations", [])])
            mat_eau = next(m for m in doc["materials"] if m.get("name") == "eau")
            i_eau_mat = doc["materials"].index(mat_eau)
            prim_eau = next(
                p for m in doc["meshes"] for p in m["primitives"] if p.get("material") == i_eau_mat
            )
            self.assertEqual(len(prim_eau.get("targets", [])), 2)
            self.assertEqual(mat_eau["alphaMode"], "BLEND")
            self.assertIn("normalTexture", mat_eau)
            self.assertAlmostEqual(mat_eau["extensions"]["KHR_materials_ior"]["ior"], 1.333, places=3)
            self.assertIn("KHR_materials_transmission", mat_eau["extensions"])
            src = doc["textures"][mat_eau["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]
            img_rgba = np.asarray(Image.open(io.BytesIO(glb_io.image_bytes(doc, blob, src))))
            # L'alpha varie du rivage clair (faible alpha) aux eaux profondes (alpha plus fort)
            self.assertLess(int(img_rgba[..., 3].min()), 30)
            self.assertGreater(int(img_rgba[..., 3].max()), 120)

            png = Path(tmp) / "paysage_f3d.png"
            r = ms.rendre_f3d(glb, png, 0.0, resolution=(480, 360), logiciel=True,
                              options=("-a", "-t", "--camera-direction=-0.6,-0.5,-0.6"))
            self.assertTrue(r["ok"], r)
            self.assertLessEqual(r["part_blanc_pur"], 0.01)


class TestEmetteursVeineBalistique(unittest.TestCase):
    def test_veine_impact_et_eclaboussures_bornes_par_receptacle(self):
        _, pistes, _ = emetteurs.veine(
            emetteurs.Emission("jet_liquide", origine=(0.45, 1.45, 0.0),
                               direction=(0.78, 0.62, 0.0), echelle=0.72,
                               nom="jet_buse_test", graine=10),
            niveau=0.56, receptacle=1.20,
        )
        max_r = 0.0
        max_y = 0.0
        for piste in pistes.values():
            pos = np.asarray(piste["translation"], dtype=np.float64)
            sc = np.asarray(piste["scale"], dtype=np.float64)[:, 0]
            vivant = pos[sc > 1e-4]
            if not len(vivant):
                continue
            r = np.hypot(vivant[:, 0] - 0.45, vivant[:, 2])
            max_r = max(max_r, float(r.max()))
            max_y = max(max_y, float(vivant[:, 1].max()))
        self.assertLessEqual(max_r, 1.25)
        self.assertLessEqual(max_y, 2.5)


class TestSculptedWaterAnimator(unittest.TestCase):
    @AVEC_BLENDER
    def test_quadrature_quatre_cibles_max_avec_blender(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            m = trimesh.creation.box(extents=[4.0, 0.2, 4.0]).subdivide().subdivide().subdivide()
            v = m.vertices
            uv = np.column_stack([(v[:, 0] + 2.0) / 4.0, (v[:, 2] + 2.0) / 4.0])
            m.visual = TextureVisuals(uv=uv, material=PBRMaterial(
                baseColorTexture=Image.new("RGB", (32, 32), (35, 110, 210)), roughnessFactor=0.08
            ))
            src, dst = p / "src.glb", p / "dst.glb"
            src.write_bytes(trimesh.Scene([m]).export(file_type="glb"))
            res = swa.animate_sculpted_water(src, dst, fps=24, loop_s=2.0)
            self.assertTrue(res["ok"], res)
            doc, blob = glb_io.load(dst)
            prim = doc["meshes"][0]["primitives"][0]
            self.assertEqual(len(prim.get("targets", [])), 4)
            ech = ea.Echantillonneur(doc, blob)
            dur = ea.duree(doc, blob=blob)
            self.assertAlmostEqual(dur, 2.0, delta=0.05)
            w0 = ech.poids_morph(0, 0.0)
            wq = ech.poids_morph(0, 0.25 * dur)
            wt = ech.poids_morph(0, dur)
            self.assertTrue(np.allclose(w0, wt, atol=1e-4))
            self.assertTrue(np.allclose(w0, doc["meshes"][0]["weights"], atol=1e-4))
            self.assertGreater(float(np.linalg.norm(wq - w0)), 0.5)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--preuves", action="store_true", help="Génère les 5 GLB réels et rendus f3d")
    parser.add_argument("--sortie", default=str(PREUVES_DIR))
    args, remaining = parser.parse_known_args()
    if args.preuves:
        rep = generer_preuves(Path(args.sortie))
        print(json.dumps(rep, ensure_ascii=False, indent=2, default=str)[:4000])
        return 0
    sys.argv = [sys.argv[0], *remaining]
    unittest.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
