"""Réparation de texture fidèle : une couleur que le sujet montre n'est pas un défaut.

Banc du 21/11/2026 (« Asterix qui brandit son glaive ») : la référence montre un haut NOIR à manches, le modèle
livré a le torse et les bras couleur PEAU, mouchetés de noir (ΔE2000 médian 14,8 contre la référence, seuil 12).
Cause : `reparer_texels_noirs_hors_grille_glb` repeignait par seuils de couleur (« gris d'occlusion » = neutre,
sombre, entouré de couleurs vives, en petits îlots UV) tout vêtement sombre et neutre ; l'atlas du générateur
étant fait de dizaines de milliers de petits îlots, chaque morceau du vêtement passait pour un îlot isolé.

Ces cas sont construits pour avoir une réponse connue : un sujet sphérique dont l'atlas est fragmenté (un îlot UV
par triangle, comme l'atlas du générateur), peint par une fonction de matière de la position 3D, et une
référence rendue de face par la même fonction de matière. Les régions (torse, ceinture, pupilles…) sont des
définitions du cas, pas des réglages du moteur.

Lancé comme programme (`--preuves DOSSIER [--revision REV]`), le module écrit les mêmes cas, rendus par la
version du moteur demandée (le fichier de travail, ou une révision git), dans `DOSSIER` : JSON des mesures et
planches de l'atlas avant / après.
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import types
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SERVICES_DIR = ROOT / "application" / "python-services"
if str(SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR))

import glb_io  # noqa: E402

# ------------------------------------------------------------------------------------------ définitions du cas

TAILLE_ATLAS = 512           # côté de l'atlas des cas construits (taille de test, pas un réglage du moteur)
TAILLE_REFERENCE = 512       # côté de l'image de référence
RAYON_SUJET = 0.5            # sphère de rayon 0,5 (unités du modèle)
PEAU = (232, 190, 160)
NOIR_VETEMENT = (30, 30, 34)  # « noir » d'un vêtement tel qu'un générateur le cuit (ni 0 ni neutre parfait)
VERT = (40, 170, 60)
ROUGE = (220, 30, 30)
ORANGE = (210, 120, 40)
GRIS_MORT = (92, 90, 88)     # plaque grise morte, la couleur citée par l'ancien test du moteur
PUPILLE = (6, 6, 8)
BLANC = (240, 240, 242)
CENTRES_PLAQUES = ((0.30, -0.02), (-0.28, 0.05), (0.05, -0.08), (-0.10, 0.12))   # (x, y) sur la face avant
RAYON_PLAQUE = 0.07
CENTRES_PUPILLES = ((-0.09, 0.30), (0.09, 0.30))
RAYON_PUPILLE = 0.04
CENTRE_DENTS = (0.0, 0.20)
RAYON_DENTS = 0.05


def _sphere_soupe(subdivisions: int = 3):
    """Icosphère en soupe de triangles : un îlot UV par triangle, rangés en grille dans l'atlas."""
    import trimesh

    sph = trimesh.creation.icosphere(subdivisions=subdivisions, radius=RAYON_SUJET)
    pos = sph.vertices[sph.faces.reshape(-1)].astype(np.float32)
    n_f = len(sph.faces)
    faces = np.arange(n_f * 3, dtype=np.uint32).reshape(-1, 3)
    nrm = (pos / np.linalg.norm(pos, axis=1, keepdims=True)).astype(np.float32)
    g = int(np.ceil(np.sqrt(n_f)))
    cell = 1.0 / g
    marge = cell * 0.12
    uv = np.zeros((n_f * 3, 2), dtype=np.float32)
    for f in range(n_f):
        x0, y0 = (f % g) * cell, (f // g) * cell
        uv[3 * f + 0] = (x0 + marge, y0 + marge)
        uv[3 * f + 1] = (x0 + cell - marge, y0 + marge)
        uv[3 * f + 2] = (x0 + marge, y0 + cell - marge)
    return pos, nrm, uv, faces


def _glb(pos, nrm, uv, faces, tex_rgb: np.ndarray) -> tuple[dict, bytes]:
    buf_png = io.BytesIO()
    Image.fromarray(tex_rgb, mode="RGB").save(buf_png, format="PNG")
    blob = bytearray()
    bvs: list[dict] = []

    def _add(raw: bytes) -> int:
        while len(blob) % 4:
            blob.append(0)
        off = len(blob)
        blob.extend(raw)
        bvs.append({"buffer": 0, "byteOffset": off, "byteLength": len(raw)})
        return len(bvs) - 1

    bv_p, bv_n, bv_u, bv_i = _add(pos.tobytes()), _add(nrm.tobytes()), _add(uv.tobytes()), _add(faces.tobytes())
    bv_b = _add(buf_png.getvalue())
    doc = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2},
                                    "indices": 3, "material": 0}]}],
        "accessors": [
            {"bufferView": bv_p, "componentType": 5126, "count": len(pos), "type": "VEC3",
             "min": pos.min(0).tolist(), "max": pos.max(0).tolist()},
            {"bufferView": bv_n, "componentType": 5126, "count": len(pos), "type": "VEC3"},
            {"bufferView": bv_u, "componentType": 5126, "count": len(pos), "type": "VEC2"},
            {"bufferView": bv_i, "componentType": 5125, "count": faces.size, "type": "SCALAR"},
        ],
        "images": [{"bufferView": bv_b, "mimeType": "image/png"}],
        "textures": [{"source": 0}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}, "doubleSided": True}],
        "bufferViews": bvs, "buffers": [{"byteLength": len(blob)}],
    }
    return doc, bytes(blob)


def _dans_disques(x: np.ndarray, y: np.ndarray, z: np.ndarray, centres, rayon: float) -> np.ndarray:
    m = np.zeros(x.shape, dtype=bool)
    for cx, cy in centres:
        m |= (np.hypot(x - cx, y - cy) <= rayon) & (z > 0.0)
    return m


def _regions(cas: str, p: np.ndarray) -> dict[str, np.ndarray]:
    """Régions nommées du cas (définitions géométriques) pour des points 3D `p` (…, 3)."""
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    if cas == "sombre_integral":
        return {"corps": np.ones(x.shape, dtype=bool)}
    if cas == "vetement_noir":
        # Un haut sombre de 0,14 de haut entre la peau et la ceinture : moins de la moitié de tout voisinage
        # 3D de la taille de celui de l'ancien détecteur (64 voisins sur 2 048 graines, ~3 % de l'aire), comme
        # un haut à manches entre visage, mains et ceinture sur un personnage.
        tete = y > 0.16
        torse = (y > 0.02) & ~tete
        ceinture = (y > -0.06) & (y <= 0.02)
        jambes = y <= -0.06
        return {"tete": tete, "torse": torse, "ceinture": ceinture, "jambes": jambes}
    if cas == "plaques_mortes":
        pupilles = _dans_disques(x, y, z, CENTRES_PUPILLES, RAYON_PUPILLE)
        dents = _dans_disques(x, y, z, (CENTRE_DENTS,), RAYON_DENTS) & ~pupilles
        plaques = _dans_disques(x, y, z, CENTRES_PLAQUES, RAYON_PLAQUE) & ~pupilles & ~dents
        tete = (y > 0.18) & ~pupilles & ~dents & ~plaques
        jambes = (y <= -0.25) & ~plaques
        torse = ~(tete | pupilles | dents | plaques | jambes)
        return {"tete": tete, "torse": torse, "plaques": plaques, "pupilles": pupilles, "dents": dents,
                "jambes": jambes}
    raise ValueError(cas)


def _couleur_modele(cas: str, nom: str) -> tuple[int, int, int]:
    table = {
        "sombre_integral": {"corps": NOIR_VETEMENT},
        "vetement_noir": {"tete": PEAU, "torse": NOIR_VETEMENT, "ceinture": VERT, "jambes": ROUGE},
        "plaques_mortes": {"tete": PEAU, "torse": ORANGE, "plaques": GRIS_MORT, "pupilles": PUPILLE,
                           "dents": BLANC, "jambes": ROUGE},
    }
    return table[cas][nom]


def _couleur_reference(cas: str, nom: str) -> tuple[int, int, int]:
    """Ce que la référence montre : la matière réelle (une plaque morte n'existe que sur le modèle)."""
    if cas == "plaques_mortes" and nom == "plaques":
        return ORANGE
    return _couleur_modele(cas, nom)


def construire_cas(cas: str, c2v: types.ModuleType, graine: int = 7, silhouette_carree: bool = False):
    """→ (doc, blob, atlas (H, W, 3), masque des îlots, régions dans l'atlas, référence RGBA)."""
    pos, nrm, uv, faces = _sphere_soupe()
    vide = np.zeros((TAILLE_ATLAS, TAILLE_ATLAS, 3), dtype=np.uint8)
    doc, blob = _glb(pos, nrm, uv, faces, vide)
    masque, pos_uv = c2v._rasterize_uv_islands_and_pos(doc, blob, TAILLE_ATLAS, TAILLE_ATLAS, 0)
    regions = {k: v & masque for k, v in _regions(cas, pos_uv).items()}
    rng = np.random.default_rng(graine)
    atlas = np.zeros_like(vide)      # gouttière noire, comme un atlas cuit sans remplissage
    for nom, m in regions.items():
        base = np.array(_couleur_modele(cas, nom), dtype=np.float32)
        # Grain de cuisson : ±8 niveaux sur les matières sombres (des texels y tombent sous 12), ±3 ailleurs.
        ecart = 8.0 if base.max() < 60 else 3.0
        bruit = rng.normal(0.0, ecart, size=(int(m.sum()), 1)).astype(np.float32)
        atlas[m] = np.clip(np.round(base[None, :] + bruit), 0, 255).astype(np.uint8)
    doc, blob = _glb(pos, nrm, uv, faces, atlas)

    # Référence : la même sphère vue de face (orthographique), éclairage doux, alpha net.
    n = TAILLE_REFERENCE
    rayon_px = 0.45 * n
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    x = (xx - n / 2) / rayon_px * RAYON_SUJET
    y = -(yy - n / 2) / rayon_px * RAYON_SUJET
    r2 = x * x + y * y
    dedans = r2 <= RAYON_SUJET ** 2
    if silhouette_carree:
        # Silhouette carrée (recouvrement π/4 avec le disque du modèle) : la vue ne se recale pas.
        dedans = (np.abs(x) <= RAYON_SUJET) & (np.abs(y) <= RAYON_SUJET)
    z = np.sqrt(np.maximum(RAYON_SUJET ** 2 - r2, 0.0))
    p = np.stack([x, y, z], axis=-1)
    ref = np.zeros((n, n, 4), dtype=np.uint8)
    ombre = 0.80 + 0.20 * (z / RAYON_SUJET)
    for nom, m in _regions(cas, p).items():
        m = m & dedans
        coul = np.array(_couleur_reference(cas, nom), dtype=np.float32)
        ref[m, :3] = np.clip(np.round(coul[None, :] * ombre[m][:, None]), 0, 255).astype(np.uint8)
    ref[dedans, 3] = 255
    return doc, blob, atlas, masque, regions, ref


def reparer_cas(cas: str, c2v: types.ModuleType, *, avec_reference: bool, dossier: Path,
                silhouette_carree: bool = False):
    doc, blob, atlas, masque, regions, ref = construire_cas(cas, c2v, silhouette_carree=silhouette_carree)
    chemin = dossier / f"{cas}.glb"
    glb_io.save(str(chemin), doc, blob)
    rep = c2v.reparer_texels_noirs_hors_grille_glb(
        chemin, ref_rgba=(ref if avec_reference else None), cartoon_mode=False, allow_front_projection=False)
    j2, b2 = glb_io.load(str(chemin))
    apres = np.asarray(Image.open(io.BytesIO(glb_io.image_bytes(j2, b2, 0))).convert("RGB"))
    return atlas, apres, masque, regions, ref, rep


def part_changee(avant: np.ndarray, apres: np.ndarray, m: np.ndarray) -> float:
    if not m.any():
        return 0.0
    return float((avant[m] != apres[m]).any(axis=1).mean())


def ecart_a_la_reference(cas: str, nom: str, apres: np.ndarray, m: np.ndarray) -> float:
    """ΔE2000 médian entre les texels de la région et la couleur que la référence montre pour elle."""
    from skimage.color import deltaE_ciede2000, rgb2lab

    attendu = np.array(_couleur_reference(cas, nom), dtype=np.float64)[None, None, :] / 255.0
    obtenu = apres[m].astype(np.float64)[None, :, :] / 255.0
    return float(np.median(deltaE_ciede2000(rgb2lab(obtenu), rgb2lab(attendu))))


# ------------------------------------------------------------------------------------------------- tests

import pytest  # noqa: E402

import cartoon_2d_volumizer as C2V  # noqa: E402


PREUVES = ("projection_de_la_reference", "palette_de_la_reference", "projection_et_palette_de_la_reference")


@pytest.fixture()
def dossier(tmp_path: Path) -> Path:
    return tmp_path


def test_vetement_noir_que_la_reference_montre_reste_noir(dossier: Path):
    avant, apres, masque, regions, _, rep = reparer_cas("vetement_noir", C2V, avec_reference=True, dossier=dossier)
    assert rep["ok"] is True
    for nom in ("torse", "tete", "ceinture", "jambes"):
        assert part_changee(avant, apres, regions[nom]) == 0.0, (nom, rep["repeint"])
    r = rep["repeint"]
    assert r["texels"] == 0
    assert r["preuve"] in PREUVES
    arb = r["arbitrage"][0]
    assert arb["suspects"] > 0          # le torse est bien suspect : c'est la référence qui l'acquitte
    assert arb["suspects_montres_par_la_reference"] == arb["suspects"]
    assert arb["jugees_par_projection"]["composantes"] > 0       # la face avant est vue
    # Le dos n'est pas vu : il suit le vote de la face dans la même plage (l'invisible suit le visible), ou la
    # palette le juge s'il en est séparé ; dans les deux cas, aucun suspect ne reste sans preuve.
    assert arb["sans_preuve"]["texels"] == 0, arb["sans_preuve"]


def test_vue_non_recalable_la_palette_seule_acquitte_le_vetement_noir(dossier: Path):
    """Référence dont la silhouette ne se superpose pas (vue de trois quarts, perspective, autre pose) :
    la palette des couleurs que le sujet montre suffit à garder le vêtement noir."""
    avant, apres, masque, regions, _, rep = reparer_cas("vetement_noir", C2V, avec_reference=True,
                                                        dossier=dossier, silhouette_carree=True)
    arb = rep["repeint"]["arbitrage"][0]
    assert arb["vues_alignees"] == [] and arb["motif_projection"]
    assert rep["repeint"]["preuve"] == "palette_de_la_reference"
    assert part_changee(avant, apres, masque) == 0.0, rep["repeint"]


def test_vue_non_recalable_la_palette_seule_repeint_les_plaques_mortes(dossier: Path):
    avant, apres, masque, regions, _, rep = reparer_cas("plaques_mortes", C2V, avec_reference=True,
                                                        dossier=dossier, silhouette_carree=True)
    assert rep["repeint"]["preuve"] == "palette_de_la_reference"
    assert part_changee(avant, apres, regions["plaques"]) > 0.9, rep["repeint"]
    assert ecart_a_la_reference("plaques_mortes", "plaques", apres, regions["plaques"]) < 12.0
    for nom in ("pupilles", "dents", "tete", "torse", "jambes"):
        assert part_changee(avant, apres, regions[nom]) == 0.0, nom


def test_plaques_grises_mortes_que_la_reference_ne_montre_pas_sont_repeintes(dossier: Path):
    avant, apres, masque, regions, _, rep = reparer_cas("plaques_mortes", C2V, avec_reference=True, dossier=dossier)
    assert rep["ok"] is True
    plaques = regions["plaques"]
    assert part_changee(avant, apres, plaques) > 0.9, rep["repeint"]
    assert ecart_a_la_reference("plaques_mortes", "plaques", avant, plaques) > 30.0
    assert ecart_a_la_reference("plaques_mortes", "plaques", apres, plaques) < 12.0, rep["repeint"]
    r = rep["repeint"]
    assert r["texels"] > 0 and 0.0 < r["part_aire_uv"] < 0.2
    assert r["preuve"] in PREUVES
    # Ce qui n'était pas suspect n'a pas bougé (le lissage de couture ne touche que le repeint).
    for nom in ("pupilles", "dents"):
        assert part_changee(avant, apres, regions[nom]) == 0.0, nom


def test_sans_reference_rien_de_sombre_ni_de_neutre_n_est_repeint(dossier: Path):
    for cas in ("vetement_noir", "plaques_mortes"):
        avant, apres, masque, regions, _, rep = reparer_cas(cas, C2V, avec_reference=False, dossier=dossier)
        assert rep["ok"] is True
        assert part_changee(avant, apres, masque) == 0.0, (cas, rep["repeint"])
        assert rep["repeint"]["texels"] == 0
        assert rep["repeint"]["preuve"] is None
        assert "aucune référence" in rep["repeint"]["motif"]


def test_pupilles_dents_et_blancs_intacts(dossier: Path):
    avant, apres, masque, regions, _, rep = reparer_cas("plaques_mortes", C2V, avec_reference=True, dossier=dossier)
    for nom in ("pupilles", "dents", "tete", "torse", "jambes"):
        m = regions[nom]
        assert m.any(), nom
        assert part_changee(avant, apres, m) == 0.0, (nom, rep["repeint"])


def test_sujet_entierement_sombre_reste_sombre(dossier: Path):
    for avec_ref in (True, False):
        avant, apres, masque, regions, _, rep = reparer_cas(
            "sombre_integral", C2V, avec_reference=avec_ref, dossier=dossier)
        assert part_changee(avant, apres, masque) == 0.0, rep["repeint"]
        assert rep["repeint"]["texels"] == 0


def test_la_gouttiere_hors_des_ilots_est_remplie_sans_toucher_aux_ilots(dossier: Path):
    """Un texel qu'aucun triangle ne couvre n'est jamais vu : le remplir ne repeint aucune matière."""
    avant, apres, masque, regions, _, rep = reparer_cas("vetement_noir", C2V, avec_reference=False, dossier=dossier)
    gouttiere = ~masque
    assert float((avant[gouttiere].max(axis=1) == 0).mean()) > 0.99
    assert float((apres[gouttiere].max(axis=1) == 0).mean()) < 0.01
    assert rep["repeint"]["gouttiere_remplie"] > 0
    assert part_changee(avant, apres, masque) == 0.0


def test_reference_illisible_dit_son_motif(dossier: Path):
    """Une référence sans silhouette ne prouve rien : rien n'est repeint, le motif le dit."""
    doc, blob, atlas, masque, regions, ref = construire_cas("plaques_mortes", C2V)
    chemin = dossier / "illisible.glb"
    glb_io.save(str(chemin), doc, blob)
    vide = np.zeros_like(ref)
    rep = C2V.reparer_texels_noirs_hors_grille_glb(chemin, ref_rgba=vide, cartoon_mode=False,
                                                   allow_front_projection=False)
    assert rep["repeint"]["texels"] == 0
    assert rep["repeint"]["preuve"] is None and rep["repeint"]["motif"]


def test_plusieurs_vues_de_reference_forment_une_seule_palette(dossier: Path):
    """Une couleur montrée par une seule des vues (le dos, par exemple) est une couleur du sujet."""
    # Vue de face non recalable (silhouette carrée) : seule la palette juge, et elle réunit les deux vues.
    doc, blob, atlas, masque, regions, ref = construire_cas("plaques_mortes", C2V, silhouette_carree=True)
    chemin = dossier / "vues.glb"
    glb_io.save(str(chemin), doc, blob)
    vue_grise = ref.copy()
    vue_grise[ref[..., 3] > 0, :3] = GRIS_MORT          # une vue où le sujet montre ce gris
    avant = atlas
    rep = C2V.reparer_texels_noirs_hors_grille_glb(chemin, ref_rgba=[ref, vue_grise], cartoon_mode=False,
                                                   allow_front_projection=False)
    j2, b2 = glb_io.load(str(chemin))
    apres = np.asarray(Image.open(io.BytesIO(glb_io.image_bytes(j2, b2, 0))).convert("RGB"))
    assert part_changee(avant, apres, regions["plaques"]) == 0.0, rep["repeint"]
    assert rep["repeint"]["vues_de_reference"] == 2


# --------------------------------------------------------------------------------------------- preuves

def _charger_moteur(revision: str | None) -> types.ModuleType:
    if not revision:
        return C2V
    rel = "application/python-services/cartoon_2d_volumizer.py"
    source = subprocess.run(["git", "-C", str(ROOT), "show", f"{revision}:{rel}"], check=True,
                            capture_output=True, text=True).stdout
    spec = importlib.util.spec_from_loader(f"cartoon_2d_volumizer_{revision}", loader=None)
    module = importlib.util.module_from_spec(spec)
    module.__file__ = str(SERVICES_DIR / "cartoon_2d_volumizer.py")
    exec(compile(source, module.__file__, "exec"), module.__dict__)
    return module


def ecrire_preuves(dossier: Path, revision: str | None) -> dict:
    moteur = _charger_moteur(revision)
    etiquette = revision or "fichier_de_travail"
    dossier.mkdir(parents=True, exist_ok=True)
    sortie: dict = {"moteur": etiquette, "cas": {}}
    for cas, avec_ref in (("vetement_noir", True), ("vetement_noir", False), ("plaques_mortes", True),
                          ("plaques_mortes", False), ("sombre_integral", True)):
        with tempfile.TemporaryDirectory() as td:
            avant, apres, masque, regions, ref, rep = reparer_cas(cas, moteur, avec_reference=avec_ref,
                                                                  dossier=Path(td))
        nom_cas = f"{cas}_{'avec' if avec_ref else 'sans'}_reference"
        mesures = {}
        for nom, m in regions.items():
            mesures[nom] = {
                "texels": int(m.sum()),
                "part_changee": round(part_changee(avant, apres, m), 4),
                "delta_e2000_median_a_la_reference_avant": round(ecart_a_la_reference(cas, nom, avant, m), 2),
                "delta_e2000_median_a_la_reference_apres": round(ecart_a_la_reference(cas, nom, apres, m), 2),
                "couleur_mediane_avant": np.median(avant[m], axis=0).astype(int).tolist(),
                "couleur_mediane_apres": np.median(apres[m], axis=0).astype(int).tolist(),
            }
        rapport = {k: v for k, v in rep.items()}
        sortie["cas"][nom_cas] = {"regions": mesures, "rapport_de_la_fonction": rapport}
        planche = np.concatenate([avant, apres], axis=1)
        Image.fromarray(planche).save(dossier / f"{etiquette}_{nom_cas}_atlas_avant_apres.png")
        Image.fromarray(ref).save(dossier / f"{nom_cas}_reference.png")
    (dossier / f"{etiquette}_mesures.json").write_text(json.dumps(sortie, indent=2, ensure_ascii=False,
                                                                  default=str))
    return sortie


if __name__ == "__main__":
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--preuves", required=True, type=Path)
    analyseur.add_argument("--revision", default=None, help="révision git du moteur (défaut : fichier de travail)")
    a = analyseur.parse_args()
    res = ecrire_preuves(a.preuves, a.revision)
    for nom, c in res["cas"].items():
        print(nom, {k: (v["part_changee"], v["delta_e2000_median_a_la_reference_apres"])
                    for k, v in c["regions"].items()})
