"""Contre-preuves de la réparation de texture « sur preuve » (cartoon_2d_volumizer).

Chaque test affirme ce que la loi « une couleur que le sujet montre n'est pas un défaut ; un texel n'est repeint
que sur une preuve » exige, sur un cas construit à réponse connue (les cas et les mesures de l'écrivain sont
réutilisés : `tests_agi/test_reparation_texture_fidele.py`). Un test qui échoue aujourd'hui désigne un défaut du
moteur ; la docstring dit lequel et la mesure.
"""
from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SERVICES_DIR = ROOT / "application" / "python-services"
if str(SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR))

import cartoon_2d_volumizer as C2V  # noqa: E402
import glb_io  # noqa: E402


def _charger_ecrivain():
    chemin = Path(__file__).with_name("test_reparation_texture_fidele.py")
    spec = importlib.util.spec_from_file_location("test_reparation_texture_fidele_pour_contre", chemin)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


W = _charger_ecrivain()

NOIR_VETEMENT = W.NOIR_VETEMENT
ORANGE = W.ORANGE
GRIS_MORT = W.GRIS_MORT
PEAU = W.PEAU


def _atlas_apres(chemin: Path) -> np.ndarray:
    j2, b2 = glb_io.load(str(chemin))
    return np.asarray(Image.open(io.BytesIO(glb_io.image_bytes(j2, b2, 0))).convert("RGB"))


def _reparer(doc, blob, ref, chemin: Path, **kw):
    glb_io.save(str(chemin), doc, blob)
    args = dict(ref_rgba=ref, cartoon_mode=False, allow_front_projection=False)
    args.update(kw)
    rep = C2V.reparer_texels_noirs_hors_grille_glb(chemin, **args)
    return rep, _atlas_apres(chemin)


def _de2000_median(a: np.ndarray, couleur) -> float:
    from skimage.color import deltaE_ciede2000, rgb2lab

    att = np.array(couleur, dtype=np.float64)[None, None, :] / 255.0
    return float(np.median(deltaE_ciede2000(rgb2lab(a.astype(np.float64)[None] / 255.0), rgb2lab(att))))


# --------------------------------------------------------------------------------------------------------
# 1. Un texel jamais cuit (noir pur) est acquitté par n'importe quel sombre de la référence (palette sans recalage)

def test_trous_noirs_purs_ne_sont_pas_acquittes_par_leur_propre_frange(tmp_path, monkeypatch):
    """Des texels jamais cuits (0, 0, 0) avec le grain de cuisson de l'atlas (±8 niveaux, comme les vraies
    matières sombres du cas de l'écrivain) dans un flanc orange que la référence montre orange, vue NON recalable
    (le cas courant : trois quarts, comme la vraie référence du banc). Le seuil de suspicion (`max(RGB) <= 10`)
    laisse 8,6 % des texels de chaque plaque non suspects ; ces texels, de la MÊME famille que la plaque, sont
    ses voisins de contact : `_arbitrer_suspects` les compte comme témoins « montré » (`meme & couleur_montree`)
    sans qu'aucune référence ne les ait jugés. Mesure : 2 297 contacts « montrés » contre 837 « non montrés »,
    la plaque est gardée (0 % repeint, ΔE2000 à la référence 52,6) ; sans grain (témoin ci-dessous) : 747
    contre 1 149 et 100 % repeint.
    Défaut : la frange non suspecte d'un défaut le témoigne contre lui-même (un contact avec soi n'est pas un
    contexte).
    """
    monkeypatch.setattr(W, "GRIS_MORT", (0, 0, 0))
    doc, blob, atlas, masque, regions, ref = W.construire_cas("plaques_mortes", C2V, silhouette_carree=True)
    assert regions["plaques"].any() and regions["pupilles"].any()
    rep, apres = _reparer(doc, blob, ref, tmp_path / "trous.glb")
    trous = regions["plaques"]
    part = W.part_changee(atlas, apres, trous)
    ecart = _de2000_median(apres[trous], ORANGE)
    assert part > 0.9, (part, ecart, rep["repeint"]["arbitrage"][0]["jugees_par_palette"])
    assert ecart < 12.0, (part, ecart)


def test_controle_trous_noirs_sans_grain_sont_repeints(tmp_path, monkeypatch):
    """Témoin du test précédent (doit passer) : mêmes plaques mais exactement (0, 0, 0), sans grain : aucune
    frange non suspecte, le contexte absent (le noir n'est jamais montré au contact de l'orange) repeint 100 %.
    La seule différence est la frange : c'est elle qui acquitte."""
    monkeypatch.setattr(W, "GRIS_MORT", (0, 0, 0))
    doc, blob, atlas, masque, regions, ref = W.construire_cas("plaques_mortes", C2V, silhouette_carree=True)
    atlas = atlas.copy()
    atlas[regions["plaques"]] = (0, 0, 0)
    pos, nrm, uv, faces = W._sphere_soupe()
    doc, blob = W._glb(pos, nrm, uv, faces, atlas)
    rep, apres = _reparer(doc, blob, ref, tmp_path / "sans_grain.glb")
    assert W.part_changee(atlas, apres, regions["plaques"]) > 0.9, rep["repeint"]


def test_controle_trous_noirs_purs_repeints_quand_la_reference_ne_montre_aucun_sombre(tmp_path, monkeypatch):
    """Contrôle (doit passer) : mêmes trous grainés, mais la référence montre les pupilles orange, donc aucun
    sombre : la couleur absente de toutes les vues est repeinte (loi (2a) de l'arbitre). Cela écarte la
    « palette non locale » comme cause du test précédent : ce qui acquitte les trous grainés est leur frange."""
    monkeypatch.setattr(W, "GRIS_MORT", (0, 0, 0))
    monkeypatch.setattr(W, "PUPILLE", ORANGE)
    doc, blob, atlas, masque, regions, ref = W.construire_cas("plaques_mortes", C2V, silhouette_carree=True)
    rep, apres = _reparer(doc, blob, ref, tmp_path / "controle.glb")
    assert W.part_changee(atlas, apres, regions["plaques"]) > 0.9, rep["repeint"]


# --------------------------------------------------------------------------------------------------------
# 2. Une référence RGBA opaque : son fond compte comme couleur du sujet

def test_fond_opaque_de_la_reference_n_est_pas_une_couleur_du_sujet(tmp_path):
    """Une référence RGBA dont l'alpha est 255 partout (rendu sur fond gris, ou export qui a aplati le canal) :
    `_vues_de_reference` ne détoure que les images SANS canal alpha ; ici le fond gris devient « surface montrée
    par le sujet » et acquitte les plaques grises mortes. Le sujet ne montre pas son fond.
    Défaut : un alpha entièrement opaque n'est pas un détourage.
    """
    doc, blob, atlas, masque, regions, ref = W.construire_cas("plaques_mortes", C2V, silhouette_carree=True)
    fond = ref[..., 3] == 0
    # Contrôle : la même référence, alpha conservé, répare les plaques (test de l'écrivain, même cas).
    rep_c, apres_c = _reparer(doc, blob, Image.fromarray(ref, mode="RGBA"), tmp_path / "alpha.glb")
    assert W.part_changee(atlas, apres_c, regions["plaques"]) > 0.9, rep_c["repeint"]
    ref_opaque = ref.copy()
    ref_opaque[fond, :3] = GRIS_MORT
    ref_opaque[..., 3] = 255
    doc, blob, atlas, masque, regions, _ = W.construire_cas("plaques_mortes", C2V, silhouette_carree=True)
    rep, apres = _reparer(doc, blob, Image.fromarray(ref_opaque, mode="RGBA"), tmp_path / "opaque.glb")
    part = W.part_changee(atlas, apres, regions["plaques"])
    assert part > 0.9, (part, rep["repeint"])


def test_fond_opaque_en_tableau_rgba_n_est_pas_une_couleur_du_sujet(tmp_path):
    """Même défaut avec un tableau RGBA (`_to_rgba_uint8` rend un tableau à 4 canaux tel quel)."""
    doc, blob, atlas, masque, regions, ref = W.construire_cas("plaques_mortes", C2V, silhouette_carree=True)
    ref_opaque = ref.copy()
    ref_opaque[ref[..., 3] == 0, :3] = GRIS_MORT
    ref_opaque[..., 3] = 255
    rep, apres = _reparer(doc, blob, ref_opaque, tmp_path / "opaque_tab.glb")
    assert W.part_changee(atlas, apres, regions["plaques"]) > 0.9, rep["repeint"]


# --------------------------------------------------------------------------------------------------------
# 3. Un vêtement noir collé à une plaque morte : la décision est par composante, pas par texel

def _sphere_hemispheres():
    """Icosphère en soupe, UV continues par hémisphère (projection orthographique) : un îlot UV par hémisphère,
    donc une plaque et un vêtement voisins sur la sphère sont voisins dans l'atlas (même composante UV)."""
    import trimesh

    sph = trimesh.creation.icosphere(subdivisions=3, radius=W.RAYON_SUJET)
    pos = sph.vertices[sph.faces.reshape(-1)].astype(np.float32)
    n_f = len(sph.faces)
    faces = np.arange(n_f * 3, dtype=np.uint32).reshape(-1, 3)
    nrm = (pos / np.linalg.norm(pos, axis=1, keepdims=True)).astype(np.float32)
    uv = np.zeros((n_f * 3, 2), dtype=np.float32)
    marge = 0.01
    for f in range(n_f):
        tri = pos[3 * f:3 * f + 3]
        avant = float(tri[:, 2].mean()) >= 0.0
        for k in range(3):
            x, y = float(tri[k, 0]), float(tri[k, 1])
            u = (x / W.RAYON_SUJET + 1.0) / 2.0 * (0.5 - 2 * marge) + marge + (0.0 if avant else 0.5)
            v = (y / W.RAYON_SUJET + 1.0) / 2.0 * (1.0 - 2 * marge) + marge
            uv[3 * f + k] = (u, v)
    return pos, nrm, uv, faces


def _cas_vetement_colle_a_une_plaque(garment_r: float, plaque_r: float):
    pos, nrm, uv, faces = _sphere_hemispheres()
    vide = np.zeros((W.TAILLE_ATLAS, W.TAILLE_ATLAS, 3), dtype=np.uint8)
    doc, blob = W._glb(pos, nrm, uv, faces, vide)
    masque, pos_uv = C2V._rasterize_uv_islands_and_pos(doc, blob, W.TAILLE_ATLAS, W.TAILLE_ATLAS, 0)
    centre_v = (-0.04, 0.0)
    centre_p = (-0.04 + garment_r + plaque_r - 0.004, 0.0)

    def regions(p):
        x, y, z = p[..., 0], p[..., 1], p[..., 2]
        vet = (np.hypot(x - centre_v[0], y - centre_v[1]) <= garment_r) & (z > 0)
        pla = (np.hypot(x - centre_p[0], y - centre_p[1]) <= plaque_r) & (z > 0) & ~vet
        return {"vetement": vet, "plaque": pla, "reste": ~(vet | pla)}

    coul_modele = {"vetement": NOIR_VETEMENT, "plaque": GRIS_MORT, "reste": ORANGE}
    coul_ref = {"vetement": NOIR_VETEMENT, "plaque": ORANGE, "reste": ORANGE}
    reg = {k: v & masque for k, v in regions(pos_uv).items()}
    rng = np.random.default_rng(7)
    atlas = np.zeros_like(vide)
    for nom, m in reg.items():
        base = np.array(coul_modele[nom], dtype=np.float32)
        ecart = 8.0 if base.max() < 60 else 3.0
        atlas[m] = np.clip(np.round(base[None, :] + rng.normal(0, ecart, (int(m.sum()), 1))), 0, 255).astype(np.uint8)
    doc, blob = W._glb(pos, nrm, uv, faces, atlas)

    n = W.TAILLE_REFERENCE
    rayon_px = 0.45 * n
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    x = (xx - n / 2) / rayon_px * W.RAYON_SUJET
    y = -(yy - n / 2) / rayon_px * W.RAYON_SUJET
    r2 = x * x + y * y
    dedans = r2 <= W.RAYON_SUJET ** 2
    z = np.sqrt(np.maximum(W.RAYON_SUJET ** 2 - r2, 0.0))
    ref = np.zeros((n, n, 4), dtype=np.uint8)
    ombre = 0.80 + 0.20 * (z / W.RAYON_SUJET)
    for nom, m in regions(np.stack([x, y, z], axis=-1)).items():
        m = m & dedans
        coul = np.array(coul_ref[nom], dtype=np.float32)
        ref[m, :3] = np.clip(np.round(coul[None, :] * ombre[m][:, None]), 0, 255).astype(np.uint8)
    ref[dedans, 3] = 255
    return doc, blob, atlas, masque, reg, ref


def test_vetement_noir_colle_a_une_grande_plaque_morte_n_est_pas_repeint(tmp_path):
    """Plaque morte (grise, la référence montre orange) accolée à un vêtement noir que la référence montre noir,
    vus de face. Le vote par texel dit « garder » pour tout le vêtement ; mais l'arbitre juge par COMPOSANTE UV
    (8-connexité) et la plaque, plus grande, l'emporte : tout le vêtement est repeint en orange (ΔE2000 à la
    référence ~50). Défaut : la matière réelle voisine d'un défaut est repeinte avec lui.
    """
    doc, blob, atlas, masque, reg, ref = _cas_vetement_colle_a_une_plaque(0.05, 0.10)
    assert reg["vetement"].sum() > 300 and reg["plaque"].sum() > reg["vetement"].sum()
    rep, apres = _reparer(doc, blob, ref, tmp_path / "colle.glb")
    part_vet = W.part_changee(atlas, apres, reg["vetement"])
    assert part_vet == 0.0, (part_vet, rep["repeint"])


def test_plaque_morte_collee_a_un_grand_vetement_noir_est_quand_meme_repeinte(tmp_path):
    """Réciproque : petite plaque morte accolée à un grand vêtement noir que la référence montre noir. La
    majorité de la composante (le vêtement) l'emporte, la plaque reste grise. Défaut : un défaut prouvé par la
    projection (texels vus, la référence montre orange) n'est pas réparé parce qu'un voisin est légitime."""
    doc, blob, atlas, masque, reg, ref = _cas_vetement_colle_a_une_plaque(0.10, 0.05)
    assert reg["plaque"].sum() > 300 and reg["vetement"].sum() > reg["plaque"].sum()
    rep, apres = _reparer(doc, blob, ref, tmp_path / "colle2.glb")
    assert W.part_changee(atlas, apres, reg["plaque"]) > 0.9, rep["repeint"]
    assert W.part_changee(atlas, apres, reg["vetement"]) == 0.0, rep["repeint"]




# --------------------------------------------------------------------------------------------------------
# 4. La résolution de l'atlas dépasse celle de la référence : les petits détails ne sont pas « de surface »

def _pupilles_vues_sur(rayon: float, tmp_path, monkeypatch, nom: str):
    monkeypatch.setattr(W, "TAILLE_ATLAS", 2048)         # atlas plus fin que la référence (512 px), comme le réel
    monkeypatch.setattr(W, "RAYON_PUPILLE", rayon)
    doc, blob, atlas, masque, regions, ref = W.construire_cas("plaques_mortes", C2V, silhouette_carree=True)
    pup = regions["pupilles"]
    assert int(pup.sum()) >= 8, int(pup.sum())
    rep, apres = _reparer(doc, blob, ref, tmp_path / f"{nom}.glb")
    return W.part_changee(atlas, apres, pup), int(pup.sum()), rep


def test_controle_pupilles_de_neuf_pixels_gardees_sur_un_grand_atlas(tmp_path, monkeypatch):
    """Contrôle du test suivant (doit passer) : mêmes atlas et référence, pupilles de 0,02 (9 px de rayon dans la
    référence) : elles sont « de surface », la palette les connaît, elles restent. Seule la taille change."""
    part, n, rep = _pupilles_vues_sur(0.02, tmp_path, monkeypatch, "grosses")
    assert part == 0.0, (part, n, rep["repeint"])


def test_details_plus_petits_que_trois_pixels_de_la_reference_ne_sont_pas_repeints(tmp_path, monkeypatch):
    """Un personnage en pied dans une référence de 512 px montre ses pupilles sur 1 à 2 pixels, alors que l'atlas
    (4096 texels de côté par défaut, `AURORA_TRELLIS2_TEXTURE`) les cuit sur des dizaines de texels.
    `_palette_de_surface` ne garde que les pixels dont les 8 voisins sont de la même famille : une pupille de
    moins de 3 px n'est jamais « de surface », sa couleur n'entre pas dans la palette, et les pupilles du modèle
    (quasi noires, donc suspectes) sont repeintes par la peau voisine (vue non recalable : la palette seule
    juge, comme sur la vraie référence du banc). Mesure : 64 % des 31 texels de pupille repeints (rayon 0,003).
    Défaut : la palette ne voit pas ce que l'atlas montre à une résolution supérieure à la sienne.
    """
    part, n, rep = _pupilles_vues_sur(0.003, tmp_path, monkeypatch, "petites")
    assert part == 0.0, (part, n, rep["repeint"])


# --------------------------------------------------------------------------------------------------------
# 5. Repeindre ne doit pas éloigner le modèle de la référence (piste (a) du chantier)

def test_un_repeint_n_eloigne_jamais_un_texel_vu_de_la_couleur_de_la_reference(tmp_path, monkeypatch):
    """Plaques jamais cuites (2, 2, 2) sur un flanc orange que la référence montre GRIS SOMBRE (70, 70, 72), vue
    recalable (la projection juge). Le texel est faux (ΔE2000 médian 19,3 à la référence) mais le remplissage
    prend la couleur des voisines (l'orange) : après « réparation », ΔE2000 médian 38,8, le double. Le chantier
    demandait : « si repeindre éloigne le modèle de la référence, rien n'est repeint » ; l'écrivain a écarté
    cette loi (test de profil) au lieu de remplir par la couleur que la référence montre à la projection.
    Défaut : la réparation dégrade la fidélité à la référence sur les texels qu'elle a prouvés faux.
    """
    gris_ref = (70, 70, 72)
    couleur_ref = W._couleur_reference
    monkeypatch.setattr(W, "GRIS_MORT", (3, 3, 3))
    monkeypatch.setattr(W, "_couleur_reference", lambda cas, nom: gris_ref if nom == "plaques" else couleur_ref(cas, nom))
    doc, blob, atlas, masque, regions, ref = W.construire_cas("plaques_mortes", C2V)
    plaques = regions["plaques"]
    assert int(plaques.sum()) > 100
    # Plaques jamais cuites : (2, 2, 2) sans grain, donc toutes suspectes, aucune ne nourrit le remplissage.
    atlas = atlas.copy()
    atlas[plaques] = (2, 2, 2)
    pos, nrm, uv, faces = W._sphere_soupe()
    doc, blob = W._glb(pos, nrm, uv, faces, atlas)
    rep, apres = _reparer(doc, blob, ref, tmp_path / "eloigne.glb", allow_front_projection=False)
    avant_de = _de2000_median(atlas[plaques], gris_ref)
    apres_de = _de2000_median(apres[plaques], gris_ref)
    assert apres_de <= avant_de + 1.0, (avant_de, apres_de, rep["repeint"]["texels"])


# --------------------------------------------------------------------------------------------------------
# 6. Un détecteur qui plante ne doit pas dire « aucun texel suspect »

def test_detecteur_de_gris_indisponible_ne_passe_pas_pour_aucun_suspect(tmp_path, monkeypatch):
    """`_detecter_zones_grises_occlusion_6d` avale toute exception (`except Exception: return zeros`) : si le
    k-d tree plante (mémoire, scipy), les plaques grises mortes ne sont plus suspectes, et le rapport écrit
    `motif = « aucun texel suspect dans les îlots »`, c'est-à-dire un succès. Règle du projet : un instrument qui
    ne peut pas conclure le DIT ; il ne passe jamais pour un succès. Défaut : échec silencieux déguisé en constat.
    """
    monkeypatch.setattr(W, "PUPILLE", (120, 60, 40))     # aucune pupille quasi noire : seul le détecteur de gris suspecte
    doc, blob, atlas, masque, regions, ref = W.construire_cas("plaques_mortes", C2V, silhouette_carree=True)
    assert int((atlas.max(axis=2) <= 10)[masque].sum()) == 0

    import scipy.spatial

    class _ArbreCasse:
        def __init__(self, *a, **k):
            raise MemoryError("arbre indisponible (simulé)")

    rep_ok, _ = _reparer(doc, blob, ref, tmp_path / "detecteur_sain.glb")      # contrôle : arbre sain
    monkeypatch.setattr(scipy.spatial, "cKDTree", _ArbreCasse)
    rep, apres = _reparer(doc, blob, ref, tmp_path / "detecteur_casse.glb")
    assert rep_ok["repeint"]["arbitrage"][0]["suspects"] > 0, rep_ok["repeint"]    # le détecteur sain suspecte les plaques
    motif = rep["repeint"]["motif"] or ""
    assert "aucun texel suspect" not in motif, rep["repeint"]


# --------------------------------------------------------------------------------------------------------
# 7. Un sujet très sombre sur l'atlas par défaut (4096) doit tenir dans le budget mémoire du chantier

PREUVES_DIR = ROOT / "application" / "output" / "3d" / "juge" / "texture_fidele_contre" / "20261121"
BUDGET_MEMOIRE_GO = 6.0        # budget fixé par le cadre du chantier (« sous 6 Go de mémoire »)

_MESURE_SOMBRE = r"""
import importlib.util, json, resource, sys, time
import numpy as np
sys.path.insert(0, sys.argv[1])
spec = importlib.util.spec_from_file_location("W", sys.argv[2]); W = importlib.util.module_from_spec(spec)
sys.modules["W"] = W; spec.loader.exec_module(W)
import cartoon_2d_volumizer as C2V, glb_io
taille, subdiv, chemin = int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
pos, nrm, uv, faces = W._sphere_soupe(subdiv)
vide = np.zeros((taille, taille, 3), np.uint8)
doc, blob = W._glb(pos, nrm, uv, faces, vide)
masque, _ = C2V._rasterize_uv_islands_and_pos(doc, blob, taille, taille, 0)
atlas = np.zeros_like(vide); atlas[masque] = (4, 4, 5)         # sujet entièrement sombre : (4, 4, 5) partout
doc, blob = W._glb(pos, nrm, uv, faces, atlas)
glb_io.save(chemin, doc, blob)
n = 512
yy, xx = np.mgrid[0:n, 0:n]
ref = np.zeros((n, n, 4), np.uint8); ref[np.hypot(xx - n / 2, yy - n / 2) < 0.45 * n] = (4, 4, 5, 255)
base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6
t = time.time()
rep = C2V.reparer_texels_noirs_hors_grille_glb(chemin, ref_rgba=ref, cartoon_mode=False,
                                               allow_front_projection=False, ecrire=False)
print("RESULTAT " + json.dumps({
    "atlas": taille, "faces": int(len(faces)), "texels_d_ilots": int(masque.sum()),
    "secondes": round(time.time() - t, 1), "pic_memoire_go": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 2),
    "pic_memoire_avant_go": round(base, 2), "texels_repeints": rep["repeint"]["texels"],
    "suspects": rep["repeint"]["arbitrage"][0]["suspects"]}))
"""


def _mesurer_sombre(tmp_path, taille: int, subdiv: int) -> tuple[bool, dict]:
    """Sujet entièrement sombre sur un atlas `taille` × `taille`, dans un processus à part dont l'espace
    d'adressage est plafonné au budget mémoire du cadre du chantier (6 Go) : la mesure ne peut pas le dépasser.
    Rend (le calcul a abouti, la mesure ou l'erreur) et l'écrit sous `PREUVES_DIR`."""
    import json
    import os
    import subprocess

    if sys.platform == "darwin":
        # macOS refuse de plafonner l'espace d'adressage (setrlimit RLIMIT_AS) : la mesure perdrait sa borne.
        pytest.skip("macOS n'applique pas RLIMIT_AS : budget mémoire impossible à poser")
    resource = pytest.importorskip("resource", reason="pas de setrlimit sur ce système : budget mémoire impossible à poser")

    def _limite():
        resource.setrlimit(resource.RLIMIT_AS, (6 * 10 ** 9, 6 * 10 ** 9))

    env = {**os.environ, "OMP_NUM_THREADS": "4"}
    proc = subprocess.run(
        ["nice", "-n", "15", sys.executable, "-c", _MESURE_SOMBRE, str(SERVICES_DIR),
         str(Path(__file__).with_name("test_reparation_texture_fidele.py")), str(taille), str(subdiv),
         str(tmp_path / f"sombre_{taille}.glb")],
        capture_output=True, text=True, preexec_fn=_limite, env=env, timeout=900)
    lignes = [l for l in proc.stdout.splitlines() if l.startswith("RESULTAT ")]
    mesure = json.loads(lignes[-1][len("RESULTAT "):]) if lignes else {"erreur": proc.stderr[-400:]}
    mesure["plafond_espace_d_adressage_go"] = 6.0
    PREUVES_DIR.mkdir(parents=True, exist_ok=True)
    (PREUVES_DIR / f"memoire_sujet_sombre_{taille}.json").write_text(json.dumps(mesure, indent=2, ensure_ascii=False))
    return bool(lignes), mesure


def test_controle_sujet_entierement_sombre_sur_petit_atlas_tient_sous_le_plafond(tmp_path):
    """Contrôle du test suivant (doit passer) : le même sujet sur un atlas de 1024 texels de côté aboutit sous le
    même plafond de 6 Go d'espace d'adressage : le plafond n'est donc pas atteint par les seules bibliothèques,
    c'est la taille de l'atlas (donc le nombre de suspects) qui le fait sauter."""
    abouti, mesure = _mesurer_sombre(tmp_path, 1024, 4)
    assert abouti, mesure
    assert mesure["pic_memoire_go"] < BUDGET_MEMOIRE_GO, mesure


def test_sujet_entierement_sombre_sur_atlas_4096_tient_dans_le_budget_memoire(tmp_path):
    """Sujet entièrement quasi noir (chat noir, scène de nuit) sur l'atlas par défaut de TRELLIS.2 (4096,
    `AURORA_TRELLIS2_TEXTURE`) : tous les texels d'îlots sont suspects (5 020 725 ici) et presque tous sont au
    bord d'un îlot du générateur. `_plages_et_contacts` demande alors toutes les paires de texels à moins de
    3 pas (`query_pairs` : 38 millions d'arêtes) puis en matérialise les couleurs et les normales. Mesure du
    21/11/2026 sans plafond (garde-fou de 14 Go) : pic de mémoire 7,62 Go, 40 s ; sous le plafond de 6 Go du
    cadre l'appel meurt en MemoryError (`_srgb_to_linear`, 192 Mio de plus) : l'export, qui avale l'exception,
    perd alors TOUTE la réparation, gouttière comprise. L'écrivain n'a mesuré que le fichier livré (115 000
    texels sombres, 2,16 Go). Défaut : la mémoire croît avec le nombre de suspects, sans plafond.
    """
    abouti, mesure = _mesurer_sombre(tmp_path, 4096, 6)
    assert abouti, mesure
    assert mesure["pic_memoire_go"] < BUDGET_MEMOIRE_GO, mesure


# --------------------------------------------------------------------------------------------------------
# 8. L'alignement d'exposition (gamma global) repeint une matière que la référence ne montre pas

def _cas_dos_sombre():
    """Face avant : peau en haut, bas sombre (30, 30, 34), tels que la référence les montre ; dos : cape sombre
    (30, 30, 34) que la référence de face ne montre pas. Le sombre fait 65 % de l'atlas. Aucun texel quasi noir."""
    pos, nrm, uv, faces = _sphere_hemispheres()
    vide = np.zeros((W.TAILLE_ATLAS, W.TAILLE_ATLAS, 3), dtype=np.uint8)
    doc, blob = W._glb(pos, nrm, uv, faces, vide)
    masque, pos_uv = C2V._rasterize_uv_islands_and_pos(doc, blob, W.TAILLE_ATLAS, W.TAILLE_ATLAS, 0)

    def peau(p):
        return (p[..., 2] > 0.0) & (p[..., 1] > -0.2)

    atlas = np.zeros_like(vide)
    atlas[masque] = NOIR_VETEMENT
    atlas[masque & peau(pos_uv)] = PEAU
    doc, blob = W._glb(pos, nrm, uv, faces, atlas)
    n = W.TAILLE_REFERENCE
    rayon_px = 0.45 * n
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    x = (xx - n / 2) / rayon_px * W.RAYON_SUJET
    y = -(yy - n / 2) / rayon_px * W.RAYON_SUJET
    r2 = x * x + y * y
    dedans = r2 <= W.RAYON_SUJET ** 2
    z = np.sqrt(np.maximum(W.RAYON_SUJET ** 2 - r2, 0.0))
    ref = np.zeros((n, n, 4), dtype=np.uint8)
    ref[dedans, :3] = NOIR_VETEMENT
    ref[dedans & peau(np.stack([x, y, z], axis=-1)), :3] = PEAU
    ref[dedans, 3] = 255
    cape_cachee = masque & (pos_uv[..., 2] < -0.20)       # texels que la vue de face ne peut pas voir
    return doc, blob, atlas, masque, cape_cachee, ref


def test_alignement_d_exposition_ne_grise_pas_une_cape_noire_que_la_reference_ne_montre_pas(tmp_path):
    """Style dessiné avec projection de face (le chemin réel d'un personnage de dessin animé sans vues
    supplémentaires, `allow_front_projection=True`). `_align_and_project_cartoon_front_uv` compare la luminance
    MÉDIANE de tout l'atlas à celle de la vue de face : un atlas qui porte aussi le dos (ici une cape sombre, 65 %
    de sombre) a une médiane plus basse que la face seule, il est tenu pour « sous-exposé » et reçoit un gamma global (0,48 ici)
    qui éclaircit la cape de (30, 30, 34) à ~(92, 92, 94) : une matière réelle, repeinte sans preuve, par des
    constantes sans origine (0,14 ; 0,25 ; 0,84 ; 0,78 ; 0,90 ; bornes 0,48 et 0,90). L'écrivain a rejeté ce
    même rapport de médianes pour la palette (« gain 0,38 au lieu de 1 », proportions de matières différentes)
    mais l'a laissé ici. Défaut : retouche de couleur globale non arbitrée par la référence.
    """
    doc, blob, atlas, masque, cape, ref = _cas_dos_sombre()
    assert int(cape.sum()) > 2000
    chemin = tmp_path / "cape.glb"
    glb_io.save(str(chemin), doc, blob)
    rep = C2V.reparer_texels_noirs_hors_grille_glb(chemin, ref_rgba=ref, cartoon_mode=True,
                                                   allow_front_projection=True)
    apres = _atlas_apres(chemin)
    ecart = _de2000_median(apres[cape], NOIR_VETEMENT)
    assert ecart < 2.0, (ecart, rep.get("exposure_gamma"), rep.get("exposure_aligned"), rep["repeint"]["texels"])


def test_controle_cape_intacte_sans_alignement_d_exposition(tmp_path):
    """Contrôle du test précédent (doit passer) : même cas en style non dessiné, sans alignement d'exposition ;
    la cape cachée reste (30, 30, 34). La cause du grisage est donc bien le gamma global."""
    doc, blob, atlas, masque, cape, ref = _cas_dos_sombre()
    chemin = tmp_path / "cape_controle.glb"
    glb_io.save(str(chemin), doc, blob)
    C2V.reparer_texels_noirs_hors_grille_glb(chemin, ref_rgba=ref, cartoon_mode=False, allow_front_projection=True)
    assert _de2000_median(_atlas_apres(chemin)[cape], NOIR_VETEMENT) < 2.0


# --------------------------------------------------------------------------------------------------------
# 9. Une référence opaque dont le sujet remplit le cadre n'est pas « sans silhouette »

def test_reference_opaque_qui_remplit_le_cadre_est_lisible(tmp_path):
    """Régression d'un test du dépôt : `tests_agi/test_cartoon_2d_volumizer.py::TestCartoon2DVolumizer::
    test_reparer_texels_noirs_hors_grille_glb` (rouge aujourd'hui : `repaired_black_texels` 0 au lieu de > 500).
    `_vues_de_reference` traite un alpha opaque partout comme « pas d'alpha » et détoure par remplissage depuis la
    bordure (`_to_rgba_uint8`) : un sujet qui remplit le cadre et dont la couleur est celle de la bordure (gros
    plan, fond de la couleur du sujet, vêtement noir sur fond noir) est détouré EN ENTIER, le rapport dit
    « silhouette vide (alpha nul partout) » et rien n'est repeint ; avec alpha 254 le même fichier est réparé
    (932 texels dans le test du dépôt). Le moteur confond « le canal alpha ne détoure rien » et « le sujet est de
    la couleur du fond ». Défaut : une référence lisible est déclarée illisible, la réparation ne se fait plus.
    """
    doc, blob, atlas, masque, regions, ref = W.construire_cas("plaques_mortes", C2V)
    plein = np.zeros_like(ref)
    plein[..., :3] = ORANGE            # gros plan : le sujet est orange sur tout le cadre
    plein[..., 3] = 255
    rep_254, apres_254 = _reparer(doc, blob, np.where(np.arange(4) == 3, 254, plein).astype(np.uint8),
                                  tmp_path / "alpha254.glb")           # contrôle : alpha 254, lisible
    assert W.part_changee(atlas, apres_254, regions["plaques"]) > 0.9, rep_254["repeint"]
    rep, apres = _reparer(doc, blob, plein, tmp_path / "opaque_plein.glb")
    assert W.part_changee(atlas, apres, regions["plaques"]) > 0.9, rep["repeint"]


# --------------------------------------------------------------------------------------------------------
# 10. Les tests d'origine de l'écrivain doivent rester verts avec le moteur qu'il livre

def _tests_de_l_ecrivain():
    return sorted(nom for nom in dir(W) if nom.startswith("test_") and callable(getattr(W, nom)))


@pytest.mark.parametrize("nom", _tests_de_l_ecrivain())
def test_les_tests_d_origine_de_l_ecrivain_passent_avec_le_moteur_livre(nom, tmp_path):
    """Rejoue chacun des dix tests de `tests_agi/test_reparation_texture_fidele.py` avec le moteur tel qu'il est
    dans l'arbre de travail. Le compte rendu de l'écrivain dit « 84 tests verts » ; deux de ses dix tests sont
    rouges aujourd'hui : `test_vetement_noir_que_la_reference_montre_reste_noir` (assertion
    `jugees_par_palette.composantes > 0` : la décision par plage fait suivre le dos par le vote du devant) et
    `test_plusieurs_vues_de_reference_forment_une_seule_palette` (98 % des plaques repeintes : la loi du
    contexte, ajoutée depuis, refuse qu'un gris montré seul acquitte un gris au contact de l'orange). Le moteur
    a changé, ses preuves non : un test qui n'est plus vrai ne prouve plus rien, et la règle d'origine du
    chantier qu'il encode (une couleur montrée par une des vues est une couleur du sujet) n'est plus tranchée.
    """
    fonction = getattr(W, nom)
    params = fonction.__code__.co_varnames[:fonction.__code__.co_argcount]
    kwargs = {}
    if "dossier" in params:
        kwargs["dossier"] = tmp_path
    fonction(**kwargs)


# --------------------------------------------------------------------------------------------------------
# 11. En style dessiné, la référence de l'arbitre est détramée : un mince trait noir réel est un « trait d'encre »

def _cas_bande(hauteur: float):
    """Sphère en soupe : peau au-dessus, rouge au-dessous, et entre les deux une bande NOIRE de `hauteur`
    (une ceinture, un liseré, une paire de lunettes) : la référence montre la même bande, rendue de face.
    La bande de 0,015 fait 7 px dans la référence de 512 px (1 unité du modèle = 460 px)."""
    pos, nrm, uv, faces = W._sphere_soupe()
    vide = np.zeros((W.TAILLE_ATLAS, W.TAILLE_ATLAS, 3), dtype=np.uint8)
    doc, blob = W._glb(pos, nrm, uv, faces, vide)
    masque, pos_uv = C2V._rasterize_uv_islands_and_pos(doc, blob, W.TAILLE_ATLAS, W.TAILLE_ATLAS, 0)

    def regions(p):
        y = p[..., 1]
        return {"haut": y > hauteur / 2, "bande": np.abs(y) <= hauteur / 2, "bas": y < -hauteur / 2}

    couleurs = {"haut": PEAU, "bande": NOIR_VETEMENT, "bas": W.ROUGE}
    rng = np.random.default_rng(3)
    atlas = np.zeros_like(vide)
    reg = {k: v & masque for k, v in regions(pos_uv).items()}
    for nom, m in reg.items():
        base = np.array(couleurs[nom], dtype=np.float32)
        ecart = 8.0 if base.max() < 60 else 3.0
        bruit = rng.normal(0.0, ecart, size=(int(m.sum()), 1))
        atlas[m] = np.clip(np.round(base[None, :] + bruit), 0, 255).astype(np.uint8)
    doc, blob = W._glb(pos, nrm, uv, faces, atlas)
    n = W.TAILLE_REFERENCE
    rayon_px = 0.45 * n
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    x = (xx - n / 2) / rayon_px * W.RAYON_SUJET
    y = -(yy - n / 2) / rayon_px * W.RAYON_SUJET
    r2 = x * x + y * y
    dedans = r2 <= W.RAYON_SUJET ** 2
    z = np.sqrt(np.maximum(W.RAYON_SUJET ** 2 - r2, 0.0))
    ref = np.zeros((n, n, 4), dtype=np.uint8)
    ombre = 0.80 + 0.20 * (z / W.RAYON_SUJET)
    for nom, m in regions(np.stack([x, y, z], axis=-1)).items():
        m = m & dedans
        coul = np.array(couleurs[nom], dtype=np.float32)
        ref[m, :3] = np.clip(np.round(coul[None, :] * ombre[m][:, None]), 0, 255).astype(np.uint8)
    ref[dedans, 3] = 255
    return doc, blob, atlas, reg, ref


def test_controle_bande_noire_mince_gardee_hors_style_dessine(tmp_path):
    """Contrôle du test suivant (doit passer) : la bande noire de 7 px que la référence montre est gardée quand
    le style n'est pas dessiné (la référence n'est pas détramée)."""
    doc, blob, atlas, reg, ref = _cas_bande(0.015)
    rep, apres = _reparer(doc, blob, ref, tmp_path / "bande_normale.glb", cartoon_mode=False)
    assert reg["bande"].sum() > 500
    assert W.part_changee(atlas, apres, reg["bande"]) == 0.0, rep["repeint"]


def test_bande_noire_mince_que_la_reference_montre_n_est_pas_repeinte_en_style_dessine(tmp_path):
    """Même cas, `cartoon_mode=True` (le style du banc : Astérix). `_alignements_reference` et
    `_palette_de_surface` lisent la référence passée par `supprimer_contours_encre_2d`, qui efface comme « trait
    d'encre » tout trait sombre de 9 px au plus (docstring de la fonction) : la bande de 7 px que la référence
    MONTRE disparaît de la référence de l'arbitre, la projection y lit la peau et le rouge, vote « repeindre »
    et le modèle perd sa ceinture : 85 % des 1 033 texels de la bande repeints (mesure du 21/11/2026), contre 0 %
    hors style dessiné. L'arbitre juge donc contre une référence qui n'est plus celle que le sujet montre.
    Défaut : la loi « une couleur que le sujet montre n'est pas un défaut » est suspendue pour tout noir de moins
    de 9 px en style dessiné (ceinture, liseré, lunettes, sourcils, pupilles étroites).
    """
    doc, blob, atlas, reg, ref = _cas_bande(0.015)
    rep, apres = _reparer(doc, blob, ref, tmp_path / "bande_dessinee.glb", cartoon_mode=True)
    part = W.part_changee(atlas, apres, reg["bande"])
    assert part == 0.0, (part, rep["repeint"]["texels"], rep["repeint"]["arbitrage"][0]["jugees_par_projection"])

