"""Caméra en perspective, roulis et fond resté dans la silhouette : la mesure de fidélité sur des réponses connues.

Une référence de générateur d'image est en perspective, souvent vue d'un peu au-dessus, parfois penchée, et porte
parfois l'ombre du sujet sur le sol du studio. Les références sont ici des RENDUS du modèle lui-même, par le
rendu de mesure, avec une caméra connue : la mesure doit retrouver cette caméra et un recouvrement proche de 1.
Elle ne doit en revanche absorber ni un vrai écart de forme (un objet 10 % plus large), ni une pièce manquante.

Aucune forme ne représente un sujet : des pavés et une table à pieds, texturés par l'image synthétique des tests
de base (aplats, disques, barres, grain), asymétrique pour que la face, le dos et le miroir se distinguent.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from juge_3d import fidelite  # noqa: E402
from juge_3d import rendu  # noqa: E402

import test_juge_3d_rendu_fidelite as base  # noqa: E402


# --------------------------------------------------------------------------------------------- formes

def _paves(boites: list[tuple[np.ndarray, np.ndarray]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pavés (centre, demi-dimensions) en un maillage texturé : chaque face d'un pavé lit sa propre case de l'atlas.

    L'atlas est découpé en 4 × 4 cases ; la face k du pavé b lit la case (6 b + k) mod 16. Chaque face a ses
    propres sommets (coutures franches), normales vers l'extérieur.
    """
    positions, uvs, faces = [], [], []
    # Faces : (axe normal, signe) ; (s, t) parcourent la face dans un ordre direct vu de l'extérieur.
    for b, (centre, demi) in enumerate(boites):
        centre, demi = np.asarray(centre, float), np.asarray(demi, float)
        for k, (axe, signe) in enumerate(((2, 1), (2, -1), (0, 1), (0, -1), (1, 1), (1, -1))):
            u_axe, v_axe = [a for a in range(3) if a != axe]
            coins = []
            for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p = np.zeros(3)
                p[axe], p[u_axe], p[v_axe] = signe, s, t
                coins.append(centre + p * demi)
            coins = np.array(coins)
            if np.cross(coins[1] - coins[0], coins[2] - coins[0])[axe] * signe < 0:
                coins = coins[::-1]
            case = (6 * b + k) % 16
            cu, cv = (case % 4) / 4.0, (case // 4) / 4.0
            uv = np.array([[cu + 0.01, cv + 0.24], [cu + 0.24, cv + 0.24], [cu + 0.24, cv + 0.01], [cu + 0.01, cv + 0.01]])
            debut = len(positions) * 4
            positions.append(coins)
            uvs.append(uv)
            faces += [(debut, debut + 1, debut + 2), (debut, debut + 2, debut + 3)]
    return np.concatenate(positions), np.array(faces), np.concatenate(uvs)


def _glb(chemin: Path, boites, texture: np.ndarray) -> Path:
    p, f, uv = _paves(boites)
    return base._ecrire_glb(chemin, [{"positions": p, "faces": f, "uv": uv, "image": texture}])


PAVE = [((0.0, 0.0, 0.0), (0.8, 0.5, 0.6))]


def _direction(azimut: float, hauteur: float) -> np.ndarray:
    """Direction de caméra des azimuts de `pose_reference` (verticale Y, azimut 0 = +Z, 90° = +X)."""
    a, e = np.radians(azimut), np.radians(hauteur)
    return np.array([np.cos(e) * np.sin(a), np.sin(e), np.cos(e) * np.cos(a)])


def _reference(modele, azimut, hauteur, distance=None, roulis=0.0, cote=640) -> np.ndarray:
    r = rendu.rendre(modele, _direction(azimut, hauteur), "Y", cote, distance, roulis)
    assert r.mesurable, r.limites
    sortie = np.zeros((cote, cote, 4), np.uint8)
    sortie[r.couverture, :3] = np.rint(rendu.lineaire_vers_srgb(r.albedo[r.couverture]) * 255)
    sortie[r.couverture, 3] = 255
    return sortie


@pytest.fixture(scope="module")
def texture() -> np.ndarray:
    return base._octets(base._motif(512))


@pytest.fixture(scope="module")
def pave(tmp_path_factory, texture) -> rendu.ModeleTexture:
    return rendu.charger(_glb(tmp_path_factory.mktemp("pave") / "pave.glb", PAVE, texture))


def _meilleure(r: dict) -> dict:
    """La lecture (retenue ou rivale) qui superpose le mieux les contours internes : une silhouette symétrique
    laisse deux lectures, l'instrument rapporte les deux."""
    lectures = [r] + ([r["pose_rivale"]] if "pose_rivale" in r else [])
    return max(lectures, key=lambda x: x["structure"]["correlation_gradients"])


# ---------------------------------------------------------------------------------------------- rendu

def test_perspective_frontale_d_un_plan_rend_l_image_orthographique(tmp_path, texture):
    """Un plan vu de face a tous ses points à la même profondeur : la perspective n'y change que l'échelle, que
    le cadrage retire. Couverture identique, albédo identique."""
    p, f, uv = base._quadrilatere(4)
    chemin = base._ecrire_glb(tmp_path / "q.glb", [{"positions": p, "faces": f, "uv": uv, "image": texture}])
    ortho = rendu.rendre(chemin, base.FACE, "Y", 96)
    persp = rendu.rendre(chemin, base.FACE, "Y", 96, distance_relative=1.5)
    assert (ortho.couverture == persp.couverture).all()
    assert np.nanmax(np.abs(ortho.albedo - persp.albedo)) < 1e-9
    assert persp.camera["projection"] == "perspective" and ortho.camera["projection"] == "orthographique"


def test_perspective_profondeur_et_coordonnees_de_texture_exactes_au_centre_des_pixels(tmp_path):
    """Plan z = 0 vu de biais, de près, avec roulis : chaque centre de pixel est un rayon issu du centre optique.
    Profondeur et coordonnées de texture du point touché, calculées par lancer de rayon, sont celles du rendu ;
    la dérivée des coordonnées de texture par pixel (empreinte du filtrage) est celle des différences finies."""
    p, f, uv = base._quadrilatere(1)
    chemin = base._ecrire_glb(tmp_path / "q.glb", [{"positions": p, "faces": f, "uv": uv,
                                                    "image": np.zeros((8, 8, 3), np.uint8)}])
    modele = rendu.charger(chemin)
    pieds = {}
    original = rendu.couleur_de_base

    def espion(m, face, l0, l1, pied=None):
        pieds["pied"], pieds["l0"], pieds["l1"], pieds["face"] = pied, l0, l1, face
        return original(m, face, l0, l1, pied)

    rendu.couleur_de_base = espion
    try:
        direction = np.array([0.6, 0.3, 1.0])
        r = rendu.rendre(modele, direction, "Y", 129, distance_relative=1.6, roulis_deg=12.0)
    finally:
        rendu.couleur_de_base = original
    cam = r.camera
    optique = modele.centre() - cam["distance"] * cam["regard"]

    def rayon(i: float, j: float) -> np.ndarray:
        point = cam["centre_image"] + (j - 64) * cam["taille_pixel"] * cam["droite"] \
            - (i - 64) * cam["taille_pixel"] * cam["haut"]
        d = point - optique
        return optique + (-optique[2] / d[2]) * d                      # le plan z = 0

    def uv_de(x: np.ndarray) -> np.ndarray:
        return np.array([x[0] / 2 + 0.5, 0.5 - x[1] / 2])

    touches = np.flatnonzero(r.couverture.reshape(-1))
    for k in touches[:: max(1, len(touches) // 25)]:
        i, j = divmod(int(k), 129)
        x = rayon(i, j)
        assert abs(r.profondeur[i, j] - (x - modele.centre()) @ cam["regard"]) < 1e-9
        rang = int(np.searchsorted(touches, k))
        coins = modele.faces[pieds["face"][rang]]
        l0, l1 = pieds["l0"][rang], pieds["l1"][rang]
        lu = l0 * modele.uv[coins[0]] + l1 * modele.uv[coins[1]] + (1 - l0 - l1) * modele.uv[coins[2]]
        np.testing.assert_allclose(lu, uv_de(x), atol=1e-9)
        h = 1e-3
        attendu = np.stack([(uv_de(rayon(i, j + h)) - uv_de(rayon(i, j - h))) / (2 * h),
                            (uv_de(rayon(i + h, j)) - uv_de(rayon(i - h, j))) / (2 * h)], axis=-1)
        np.testing.assert_allclose(pieds["pied"][rang], attendu, rtol=1e-5, atol=1e-9)
    assert not r.envers[r.couverture].any()


def test_le_roulis_tourne_l_image_dans_le_sens_horaire(tmp_path):
    """Moitié gauche rouge, moitié droite bleue ; roulis de 90° : la droite de l'objet passe en bas de l'image."""
    p, f, uv = base._quadrilatere(1)
    tex = np.zeros((4, 4, 3), np.uint8)
    tex[:, :2] = [255, 0, 0]
    tex[:, 2:] = [0, 0, 255]
    chemin = base._ecrire_glb(tmp_path / "q.glb", [{"positions": p, "faces": f, "uv": uv, "image": tex,
                                                    "enveloppement": (33071, 33071)}])
    r = rendu.rendre(chemin, base.FACE, "Y", 66, roulis_deg=90.0)
    assert r.albedo[60, 33, 2] > 0.9 and r.albedo[5, 33, 0] > 0.9


def test_une_camera_dans_la_sphere_de_l_objet_ne_rend_rien(pave):
    r = rendu.rendre(pave, base.FACE, "Y", 32, distance_relative=0.9)
    assert r.mesurable is False and any("hors de la sphère" in l for l in r.limites)


# ------------------------------------------------------------------------------------- caméra retrouvée

@pytest.fixture(scope="module")
def mesure_perspective(pave) -> tuple[dict, dict]:
    reference = _reference(pave, 35.0, 25.0, distance=3.0)
    return (fidelite.mesurer(pave, reference, camera_libre=False), fidelite.mesurer(pave, reference))


def test_une_reference_en_perspective_n_est_pas_reproduite_en_orthographique(mesure_perspective):
    ortho, _ = mesure_perspective
    assert ortho["mesurable"] is True
    assert _meilleure(ortho)["silhouette"]["recouvrement"] < 0.97
    # La caméra orthographique est le cas limite : champ nul, focale infinie, et le rapport le dit.
    camera = ortho["camera"]
    assert camera["projection"] == "orthographique" and camera["distance_relative"] is None
    assert camera["champ_objet_deg"] == 0.0 and camera["focale_equivalente_mm"] is None and camera["champ_motif"]


def test_la_camera_en_perspective_retrouve_la_distance_et_le_recouvrement(mesure_perspective):
    ortho, libre = mesure_perspective
    assert libre["mesurable"] is True
    m = _meilleure(libre)
    assert m["silhouette"]["recouvrement"] > 0.985, m["silhouette"]
    assert m["silhouette"]["recouvrement"] > _meilleure(ortho)["silhouette"]["recouvrement"] + 0.02
    pose = libre["pose"] if m is libre else libre["pose_rivale"]
    assert pose["projection"] == "perspective"
    assert abs(pose["force_perspective"] - 1 / 3) < 0.1, pose             # distance 3 rayons = force 1/3
    assert abs(pose["hauteur_deg"] - 25.0) < 3.0 and abs(pose["roulis_deg"]) < 2.0, pose
    assert m["structure"]["correlation_gradients"] > 0.9
    # Le résumé de caméra porte la pose retrouvée et l'écart résiduel sous elle.
    camera = m["camera"]
    assert camera["projection"] == "perspective" and camera["elevation_deg"] == pose["hauteur_deg"]
    assert camera["azimut_deg"] == pose["azimut_deg"] and camera["roulis_deg"] == pose["roulis_deg"]
    assert camera["ecart_residuel"]["un_moins_recouvrement"] < 0.015
    assert 0 < camera["champ_objet_deg"] < camera["champ_image_deg"]["horizontal"] < 180
    # Le rapport dit ce que la caméra libre a gagné sur l'orthographique AFFINÉE (celle de `camera_libre=False`).
    if m is libre:
        assert libre["pose"]["gain_recouvrement"] > 0.02
        assert libre["pose"]["orthographique"]["silhouette"]["recouvrement"] < 0.97
        assert libre["pose"]["orthographique"]["affinee"] is True
        # La distance retrouvée porte son intervalle, qui contient la vraie (3 rayons).
        incertitude = camera["incertitude_distance"]
        assert camera["distance_determinee"] is True, incertitude
        assert incertitude["distance_relative_min"] <= 3.0 * 1.05 and incertitude["distance_relative_max"] >= 3.0 / 1.05
        assert incertitude["focale_equivalente_mm_min"] <= camera["focale_equivalente_mm"] \
            <= incertitude["focale_equivalente_mm_max"]
        assert camera["en_butee"] == [] and libre["pose"]["verticales"]["cherchees"] == ["Y"]


def test_chaque_depart_de_la_camera_libre_est_rapporte_et_l_orthographique_en_fait_partie(mesure_perspective):
    """La caméra libre contient l'orthographique droite : la lecture que retiendrait `camera_libre=False` est un de
    ses départs. Chaque départ est rapporté avec la caméra où sa recherche a fini, et un seul est retenu : celui
    de la pose."""
    _, libre = mesure_perspective
    departs = libre["pose"]["departs_evalues"]
    assert departs and departs[0]["depart_par"] == "contours"
    assert sum(d["retenue"] for d in departs) == 1
    retenu = next(d for d in departs if d["retenue"])
    if "permutee_apres_camera_libre" not in libre["pose"]:
        assert (retenu["azimut_deg"], retenu["hauteur_deg"]) == (libre["pose"]["azimut_deg"],
                                                                 libre["pose"]["hauteur_deg"])
    ortho, _ = mesure_perspective
    grille_droite = (ortho["pose"]["depart"]["azimut_deg"], ortho["pose"]["depart"]["hauteur_deg"])
    # Le départ orthographique est absent seulement s'il coïncide (à un demi-pas) avec un départ déjà pris.
    assert any(d["depart_par"] == "orthographique" for d in departs) or any(
        abs(d["depart"]["azimut_deg"] - grille_droite[0]) < 7.5 and d["depart"]["hauteur_deg"] == grille_droite[1]
        for d in departs), (departs, grille_droite)


def test_la_silhouette_departage_deux_cameras_qu_elle_ne_confond_pas():
    """Règle de choix entre lectures finales : au-delà de `MARGE_POSE_FAIBLE` d'écart de recouvrement, la
    meilleure silhouette ; en deçà, les meilleurs contours ; sans contours, la meilleure silhouette."""
    marge = fidelite.MARGE_POSE_FAIBLE
    bruit = {"recouvrement_recherche": 0.81, "accord_contours": 0.14}       # contours d'un bruit maximisé
    forme = {"recouvrement_recherche": 0.81 + 2 * marge, "accord_contours": 0.01}
    assert fidelite._preferee([bruit, forme]) == 1
    assert fidelite._preferee([forme, bruit]) == 0
    face = {"recouvrement_recherche": 0.95, "accord_contours": 0.6}
    dos = {"recouvrement_recherche": 0.95 + 0.5 * marge, "accord_contours": -0.3}
    assert fidelite._preferee([dos, face]) == 1                            # symétrie : les contours décident
    sans = [{"recouvrement_recherche": 0.90, "accord_contours": None},
            {"recouvrement_recherche": 0.93, "accord_contours": None}]
    assert fidelite._preferee(sans) == 1
    # Ensemble, pas deux à deux : C confondue avec B mais pas avec A, A confondue avec B.
    a = {"recouvrement_recherche": 0.80, "accord_contours": 0.9}
    b = {"recouvrement_recherche": 0.84, "accord_contours": 0.1}
    c = {"recouvrement_recherche": 0.88, "accord_contours": 0.2}
    assert fidelite._preferee([a, b, c]) == 2
    assert fidelite._meilleure_lecture(forme, bruit) and not fidelite._meilleure_lecture(bruit, forme)


def test_une_hauteur_de_30_degres_est_retrouvee(pave):
    r = fidelite.mesurer(pave, _reference(pave, -20.0, 30.0, distance=3.0))
    m = _meilleure(r)
    pose = r["pose"] if m is r else r["pose_rivale"]
    assert abs(pose["hauteur_deg"] - 30.0) < 2.0, pose
    assert m["silhouette"]["recouvrement"] > 0.985


def test_un_roulis_de_10_degres_est_retrouve(pave):
    r = fidelite.mesurer(pave, _reference(pave, 30.0, 15.0, roulis=10.0))
    m = _meilleure(r)
    pose = r["pose"] if m is r else r["pose_rivale"]
    assert abs(pose["roulis_deg"] - 10.0) < 1.5, pose
    assert m["silhouette"]["recouvrement"] > 0.985
    sans = fidelite.mesurer(pave, _reference(pave, 30.0, 15.0, roulis=10.0), camera_libre=False)
    assert _meilleure(sans)["silhouette"]["recouvrement"] < m["silhouette"]["recouvrement"] - 0.02


def test_une_reference_orthographique_reste_orthographique(pave):
    """La caméra libre part de l'orthographique droite et n'en bouge que si la référence le demande."""
    r = fidelite.mesurer(pave, _reference(pave, 30.0, 15.0))
    m = _meilleure(r)
    pose = r["pose"] if m is r else r["pose_rivale"]
    assert pose["force_perspective"] <= 0.05 and abs(pose["roulis_deg"]) < 1.0, pose
    assert m["silhouette"]["recouvrement"] > 0.985
    if m is r:
        # Une référence orthographique ne fixe aucune distance : le rapport le dit, il ne donne pas une focale.
        assert r["camera"]["distance_determinee"] is False, r["camera"]
        assert r["camera"]["incertitude_distance"]["force_min"] == 0.0


def test_le_champ_rapporte_est_celui_de_la_camera_de_la_reference(pave):
    """Sous la caméra qui a rendu la référence, le champ de l'image entière se déduit de la taille d'un pixel
    dans le plan image et de la distance : 2 atan(côté × pixel / 2 distance), et la focale 24 × 36 de même champ
    diagonal. Le rapport doit les retrouver à l'arrondi de la boîte de silhouette près (un pixel sur ~620)."""
    cote, distance = 640, 2.5
    r_ref = rendu.rendre(pave, _direction(35.0, 25.0), "Y", cote, distance)
    attendu_h = np.degrees(2 * np.arctan(0.5 * cote * r_ref.camera["taille_pixel"] / r_ref.camera["distance"]))
    attendue_f = np.hypot(24, 36) * r_ref.camera["distance"] / (np.hypot(cote, cote) * r_ref.camera["taille_pixel"])
    pose = {"position": _direction(35.0, 25.0), "verticale": "Y", "distance_relative": distance, "affiner": False}
    camera = fidelite.mesurer(pave, _reference(pave, 35.0, 25.0, distance=distance, cote=cote), pose=pose)["camera"]
    assert abs(camera["champ_image_deg"]["horizontal"] - attendu_h) < 0.005 * attendu_h, (camera, attendu_h)
    assert camera["champ_image_deg"]["vertical"] == camera["champ_image_deg"]["horizontal"]
    assert abs(camera["focale_equivalente_mm"] - attendue_f) < 0.005 * attendue_f, (camera, attendue_f)
    # La plus grande dimension de l'objet vue depuis le centre optique : moins que l'image, plus que rien.
    assert 0 < camera["champ_objet_deg"] < attendu_h


def _penche(modele: rendu.ModeleTexture, axe: np.ndarray, angle_deg: float) -> rendu.ModeleTexture:
    """Le même modèle tourné de `angle_deg` autour d'un axe horizontal passant par son centre (Rodrigues)."""
    import copy

    k = np.asarray(axe, float) / np.linalg.norm(axe)
    t = np.radians(angle_deg)
    kx = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    rotation = np.eye(3) + np.sin(t) * kx + (1 - np.cos(t)) * kx @ kx
    penche = copy.copy(modele)
    centre = modele.centre()
    penche.sommets = (modele.sommets - centre) @ rotation.T + centre
    for cache in ("_centre", "_rayon", "_servis"):
        if hasattr(penche, cache):
            setattr(penche, cache, None)
    return penche, rotation


def test_un_modele_penche_se_lit_dans_l_elevation(pave):
    """Référence : le modèle droit vu à 30° d'azimut, 10° d'élévation, 3 rayons. Modèle livré penché de 12° autour
    de l'axe horizontal perpendiculaire au regard. La vue qui reproduit la référence est la direction de la caméra
    tournée comme le modèle : son élévation (au-dessus du plan horizontal du modèle livré) s'écarte de 12° de
    celle de la référence, sans roulis. C'est ce décalage qui dira qu'un modèle n'est pas livré droit."""
    azimut, elevation, inclinaison = 30.0, 10.0, 12.0
    direction = _direction(azimut, elevation)
    axe = np.cross(direction, [0.0, 1.0, 0.0])                     # horizontal, perpendiculaire au regard
    penche, rotation = _penche(pave, axe, inclinaison)
    attendue = float(np.degrees(np.arcsin((rotation @ direction)[1])))
    assert abs(abs(attendue - elevation) - inclinaison) < 1e-6
    r = fidelite.mesurer(penche, _reference(pave, azimut, elevation, distance=3.0))
    m = _meilleure(r)
    camera = m["camera"]
    assert abs(camera["elevation_deg"] - attendue) < 2.0, (camera, attendue)
    assert abs(camera["roulis_deg"]) < 2.0 and abs(camera["azimut_deg"] - azimut) < 3.0, camera
    assert m["silhouette"]["recouvrement"] > 0.98, m["silhouette"]
    # Le même modèle droit se lit à l'élévation de la référence : l'écart vient bien de l'inclinaison.
    droit = _meilleure(fidelite.mesurer(pave, _reference(pave, azimut, elevation, distance=3.0)))["camera"]
    assert abs(droit["elevation_deg"] - elevation) < 2.0, droit
    assert abs(abs(camera["elevation_deg"] - droit["elevation_deg"]) - inclinaison) < 2.5


# ------------------------------------------------------------------------- écarts réels non absorbés

def test_un_objet_plus_large_de_10_pour_cent_reste_mesure_comme_tel(tmp_path, texture, pave):
    """Le modèle est 10 % plus large que l'objet de la référence. Sous la vraie caméra, le recouvrement vaut
    environ 1 / 1,1 ; la recherche de caméra ne doit pas faire disparaître cet écart."""
    large = rendu.charger(_glb(tmp_path / "large.glb", [((0.0, 0.0, 0.0), (0.88, 0.5, 0.6))], texture))
    camera = dict(azimut=20.0, hauteur=15.0, distance=2.5)
    reference = _reference(pave, camera["azimut"], camera["hauteur"], distance=camera["distance"])
    verite = fidelite.mesurer(large, reference, pose={"position": _direction(camera["azimut"], camera["hauteur"]),
                                                      "verticale": "Y", "distance_relative": camera["distance"],
                                                      "affiner": False})
    r = fidelite.mesurer(large, reference)
    m = _meilleure(r)
    attendu = verite["silhouette"]["recouvrement"]
    assert attendu < 0.94, verite["silhouette"]
    # Limite mesurée le 21/11/2026 : la recherche part de la lecture de la grille la plus proche en silhouette
    # (15°, 20°) et ne la quitte, pour l'azimut et la hauteur, qu'au gré des contours SANS perdre de silhouette ;
    # sur un modèle à la forme fausse elle s'arrête à 19° de hauteur et absorbe 0,025 de recouvrement. Laisser
    # les contours décider dans la bande de silhouette retrouvait la vraie caméra, mais absorbait un contenu
    # décalé (test du recalage, fichier contre) : écarté. Ce test garde l'absorption sous 0,03.
    assert m["silhouette"]["recouvrement"] < attendu + 0.03, (m["silhouette"], verite["silhouette"])
    # Les deux silhouettes sont ramenées à la même plus grande dimension : l'excès de largeur du modèle se lit
    # en référence non couverte (haut et bas) ou en modèle hors référence, selon l'axe le plus long.
    # L'écart reste visible, à l'absorption tolérée ci-dessus près.
    s = m["silhouette"]
    assert s["part_reference_non_couverte"] + s["part_modele_hors_reference"] > (1.0 - attendu) - 0.03, s


TABLE = [((0.0, 0.85, 0.0), (1.0, 0.15, 0.25)),            # plateau
         ((-0.9, 0.0, 0.0), (0.1, 0.7, 0.25)),             # pied gauche
         ((0.9, 0.0, 0.0), (0.1, 0.7, 0.25)),              # pied droit
         ((0.0, 0.0, 0.0), (0.1, 0.7, 0.25))]              # pied central : la pièce manquante


def test_une_piece_manquante_reste_dans_la_reference_non_couverte(tmp_path, texture):
    """Table à trois pieds en référence, modèle sans le pied central (même boîte englobante) : la part de la
    référence non couverte est celle que mesure la vraie caméra, et la recherche ne la fait pas disparaître."""
    complete = rendu.charger(_glb(tmp_path / "complete.glb", TABLE, texture))
    sans = rendu.charger(_glb(tmp_path / "sans.glb", TABLE[:3], texture))
    camera = dict(azimut=15.0, hauteur=20.0, distance=2.5)
    reference = _reference(complete, camera["azimut"], camera["hauteur"], distance=camera["distance"])
    verite = fidelite.mesurer(sans, reference, pose={"position": _direction(camera["azimut"], camera["hauteur"]),
                                                     "verticale": "Y", "distance_relative": camera["distance"],
                                                     "affiner": False})
    attendu = verite["silhouette"]["part_reference_non_couverte"]
    assert attendu > 0.05, verite["silhouette"]
    r = fidelite.mesurer(sans, reference)
    m = _meilleure(r)
    assert m["silhouette"]["part_reference_non_couverte"] > attendu - 0.015, (m["silhouette"], attendu)


# ---------------------------------------------------------------------------- pose imposée en perspective

def test_une_pose_imposee_porte_sa_distance_et_son_roulis(pave):
    reference = _reference(pave, 35.0, 25.0, distance=2.0, roulis=5.0)
    pose = {"position": _direction(35.0, 25.0), "verticale": "Y", "distance_relative": 2.0, "roulis_deg": 5.0,
            "affiner": False}
    r = fidelite.mesurer(pave, reference, pose=pose)
    assert r["pose"]["distance_relative"] == 2.0 and r["pose"]["roulis_deg"] == 5.0
    assert r["silhouette"]["recouvrement"] > 0.99 and r["couleur"]["fine"]["mediane"] < 1.5
    mauvaise = fidelite.mesurer(pave, reference, pose=dict(pose, distance_relative=0.5))
    assert mauvaise["mesurable"] is False


# ------------------------------------------------------------------------------ fond resté dans la silhouette

FOND = np.array([0.80, 0.77, 0.72])                         # fond de studio clair, en lumière linéaire


def _avec_ombre_au_sol(reference: np.ndarray, attenuation: float = 0.5, graine: int = 3) -> tuple[np.ndarray, float]:
    """Référence de générateur détourée : le fond d'origine reste sous l'alpha nul, et l'ombre portée au sol —
    le fond multiplié par un même facteur sur les trois canaux, plus sombre au centre — est restée dans la
    silhouette, comme le laisse un détourage automatique. Rend (image, part de la silhouette qui est de l'ombre)."""
    marge = reference.shape[0] // 4
    reference = np.pad(reference, ((marge, marge), (marge, marge), (0, 0)))
    h, w = reference.shape[:2]
    sujet = reference[..., 3] > 127
    lignes, colonnes = np.nonzero(sujet)
    y, x = np.mgrid[0:h, 0:w]
    cy, cx = lignes.max(), 0.5 * (colonnes.min() + colonnes.max())
    ry, rx = 0.06 * h, 0.65 * (colonnes.max() - colonnes.min())
    rho = np.sqrt(((y - cy) / ry) ** 2 + ((x - cx) / rx) ** 2)
    k = np.where(rho < 1.0, 1.0 - (1.0 - attenuation) * (1.0 - rho ** 2), 1.0)
    bruit = np.random.default_rng(graine).normal(0.0, 0.004, size=(h, w, 3))
    fond = np.clip(FOND * (1.0 - 0.1 * y / h)[..., None] * k[..., None] + bruit, 0.0, 1.0)
    sortie = np.zeros((h, w, 4), np.uint8)
    sortie[..., :3] = np.rint(rendu.lineaire_vers_srgb(fond) * 255)
    sortie[sujet, :3] = reference[sujet, :3]
    ombre = (k < 0.97) & ~sujet
    sortie[..., 3] = np.where(sujet | ombre, 255, 0)
    return sortie, float(ombre.sum()) / float((sujet | ombre).sum())


def test_l_ombre_au_sol_restee_dans_l_alpha_n_est_pas_comptee_comme_une_forme(pave):
    reference, part_ombre = _avec_ombre_au_sol(_reference(pave, 25.0, 20.0, distance=3.0))
    assert part_ombre > 0.05
    brut = fidelite.mesurer(pave, reference)
    net = fidelite.mesurer(pave, reference, retirer_fond=True)
    m_brut, m_net = _meilleure(brut), _meilleure(net)
    assert m_brut["silhouette"]["recouvrement"] < 0.95, m_brut["silhouette"]
    assert m_net["silhouette"]["recouvrement"] > 0.98, (m_net["silhouette"], net["fond_dans_la_silhouette"])
    fond = net["fond_dans_la_silhouette"]
    assert fond["mesurable"] is True and abs(fond["part_retiree"] - part_ombre) < 0.02, (fond, part_ombre)
    assert fond["silhouette_brute"]["recouvrement"] < m_net["silhouette"]["recouvrement"]


def test_une_piece_coloree_manquante_n_est_pas_prise_pour_du_fond(tmp_path, texture):
    """Même table à trois pieds, sur fond clair avec son ombre : le pied central, texturé, n'a pas la couleur du
    fond ; il manque au modèle et reste compté dans la référence non couverte."""
    complete = rendu.charger(_glb(tmp_path / "complete.glb", TABLE, texture))
    sans = rendu.charger(_glb(tmp_path / "sans.glb", TABLE[:3], texture))
    reference, _ = _avec_ombre_au_sol(_reference(complete, 15.0, 20.0, distance=2.5))
    juste = fidelite.mesurer(complete, reference, retirer_fond=True)
    r = fidelite.mesurer(sans, reference, retirer_fond=True)
    assert _meilleure(juste)["silhouette"]["part_reference_non_couverte"] < 0.02
    manque = _meilleure(r)["silhouette"]["part_reference_non_couverte"]
    assert manque > 0.05, (_meilleure(r)["silhouette"], r["fond_dans_la_silhouette"])


def test_l_etalonnage_mesure_chaque_livraison_dans_son_processus(tmp_path, texture, pave):
    """Banc factice : une livraison complète (pavé contre son rendu en perspective) et une sans référence. Chaque
    livraison mesurable a son rapport, sa planche, sa durée et sa mémoire ; l'autre est une ligne non mesurable
    avec son motif, jamais omise."""
    from PIL import Image

    banc = tmp_path / "banc"
    complete = banc / "complete"
    (complete / "modele").mkdir(parents=True)
    (complete / "reference").mkdir()
    _glb(complete / "modele" / "modele_couleurs.glb", PAVE, texture)
    Image.fromarray(_reference(pave, 35.0, 25.0, distance=3.0, cote=320), "RGBA").save(
        complete / "reference" / "face_detouree.png")
    sans = banc / "sans_reference"
    (sans / "modele").mkdir(parents=True)
    _glb(sans / "modele" / "modele_couleurs.glb", PAVE, texture)

    sortie = tmp_path / "etalonnage"
    donnees = fidelite.etalonner(fidelite.livraisons_du_banc([banc]), sortie)
    lignes = {l["nom"]: l for l in donnees["lignes"]}
    assert set(lignes) == {"banc__complete", "banc__sans_reference"}
    manque = lignes["banc__sans_reference"]
    assert manque["mesurable"] is False and "face_detouree" in manque["motif"]
    ligne = lignes["banc__complete"]
    assert ligne["mesurable"] is True and ligne["code_retour"] == 0, ligne
    assert ligne["duree_s"] > 0 and ligne["memoire_residente_max_mo"] > 0
    assert ligne["silhouette"]["recouvrement"] > 0.97 and ligne["camera"]["projection"] == "perspective"
    assert (sortie / "banc__complete.libre.json").is_file() and (sortie / "banc__complete.libre.png").is_file()
    import json
    assert json.loads((sortie / "etalonnage.json").read_text(encoding="utf-8"))["lignes"] == donnees["lignes"]
    synthese = donnees["synthese"]["par_mode"]["libre"]
    assert synthese["livraisons_mesurees"] == 1 and synthese["non_mesurables"] == ["banc__sans_reference"]
    assert synthese["recouvrement"]["min"] == synthese["recouvrement"]["max"] == round(
        ligne["silhouette"]["recouvrement"], 4)
    # Reprise : une ligne terminée n'est pas remesurée.
    encore = fidelite.etalonner(fidelite.livraisons_du_banc([banc]), sortie, reprendre=True)
    assert encore["lignes"] == donnees["lignes"]


def test_un_fond_noir_ou_efface_n_est_pas_lu(pave):
    """Photo détourée : alpha nul sur du noir. Aucune ombre n'y est lisible, rien n'est retiré."""
    r = fidelite.mesurer(pave, _reference(pave, 30.0, 15.0), retirer_fond=True)
    assert r["fond_dans_la_silhouette"]["mesurable"] is False and "noir" in r["fond_dans_la_silhouette"]["motif"]


# ------------------------------------------------------------------- verticale, bornes et reprise (27/11/2026)

def test_la_verticale_est_celle_du_format(tmp_path, texture):
    """glTF 2.0 § 3.4 définit +Y comme le haut : c'est la seule verticale cherchée pour un GLB. Un format sans
    convention (STL) laisse toutes les verticales cherchées."""
    assert rendu.charger(_glb(tmp_path / "p.glb", PAVE, texture)).verticale_du_format == "Y"
    p, f, _ = _paves(PAVE)
    import struct
    chemin = tmp_path / "p.stl"
    with open(chemin, "wb") as flux:
        flux.write(b"\0" * 80 + struct.pack("<I", len(f)))
        for tri in f:
            flux.write(struct.pack("<12fH", 0, 0, 0, *p[tri[0]], *p[tri[1]], *p[tri[2]], 0))
    assert rendu.charger(chemin).verticale_du_format is None


def test_deux_departs_se_comparent_par_leur_orientation_roulis_compris():
    """Près du pôle, deux cellules de 15° d'azimut ne sont qu'à 2,6° de direction ; leur orientation de caméra diffère
    pourtant de ~15° (l'image y tourne). Une même direction avec 10° de roulis est une autre orientation."""
    def cellule(azimut, hauteur, roulis=0.0):
        return {"position": fidelite._position("Y", azimut, hauteur), "verticale": "Y", "roulis_deg": roulis}
    assert fidelite._angle_entre_cameras(cellule(30.0, 20.0), cellule(30.0, 20.0)) < 1e-6
    assert fidelite._angle_entre_cameras(cellule(30.0, 20.0), cellule(30.0, 20.0, 10.0)) == pytest.approx(10.0, abs=1e-6)
    pres_du_pole = fidelite._angle_entre_cameras(cellule(15.0, 80.0), cellule(30.0, 80.0))
    assert pres_du_pole > 14.0, pres_du_pole
    direction = np.degrees(np.arccos(fidelite._position("Y", 15.0, 80.0) @ fidelite._position("Y", 30.0, 80.0)))
    assert direction < 3.0


def test_la_grille_couvre_toutes_les_hauteurs_et_l_azimut_se_borne_en_arc():
    assert min(fidelite.HAUTEURS_BALAYAGE_DEG) == -80.0 and max(fidelite.HAUTEURS_BALAYAGE_DEG) == 80.0
    horizon, haut = fidelite._bornes_libres((30.0, 0.0)), fidelite._bornes_libres((30.0, 80.0))
    assert horizon[0, 1] - horizon[0, 0] == pytest.approx(2 * fidelite.ETENDUE_LIBRE * fidelite.DEMI_PAS_AZIMUT)
    # Même arc sur la sphère : l'étendue d'azimut est divisée par cos(hauteur).
    assert (haut[0, 1] - haut[0, 0]) * np.cos(np.radians(80.0)) == pytest.approx(horizon[0, 1] - horizon[0, 0])


def test_une_camera_en_butee_est_rapportee():
    """Un paramètre resté sur la borne de sa recherche n'est pas un optimum : le rapport le nomme."""
    pose = {"critere": "silhouettes puis contours internes", "depart": {"azimut_deg": 45.0, "hauteur_deg": 0.0},
            "azimut_deg": 50.0, "hauteur_deg": 3.0, "roulis_deg": -fidelite.ROULIS_MAXIMAL_DEG,
            "force_perspective": 0.0}
    butees = fidelite._butees(pose)["en_butee"]
    assert len(butees) == 1 and butees[0].startswith("roulis"), butees
    # L'orthographique (force 0) est le cas particulier cherché, jamais une butée ; la force maximale en est une.
    assert fidelite._butees(dict(pose, roulis_deg=0.0))["en_butee"] == []
    au_bout = fidelite._butees(dict(pose, roulis_deg=0.0, force_perspective=fidelite.FORCE_PERSPECTIVE_MAXIMALE))
    assert len(au_bout["en_butee"]) == 1 and au_bout["en_butee"][0].startswith("force")
    # Une pose imposée n'a pas été cherchée : rien n'est en butée.
    assert fidelite._butees({"critere": "aucun (pose imposée telle quelle)"})["en_butee"] == []


def test_la_reprise_ne_garde_que_les_mesures_du_meme_instrument(tmp_path, monkeypatch, texture, pave):
    """Une reprise garde une ligne aboutie du même code ; un tableau d'une autre empreinte d'instrument, ou une
    ligne sans rapport lisible, est remesuré."""
    from PIL import Image
    import json
    import subprocess

    banc = tmp_path / "banc"
    (banc / "x" / "modele").mkdir(parents=True)
    (banc / "x" / "reference").mkdir()
    _glb(banc / "x" / "modele" / "modele_couleurs.glb", PAVE, texture)
    Image.fromarray(_reference(pave, 35.0, 25.0, distance=3.0, cote=64), "RGBA").save(
        banc / "x" / "reference" / "face_detouree.png")
    sortie = tmp_path / "sortie"
    sortie.mkdir()
    appels = []

    class _Arret(Exception):
        pass

    def faux_popen(*args, **kwargs):
        appels.append(args)
        raise _Arret()

    monkeypatch.setattr(subprocess, "Popen", faux_popen)
    faite = {"nom": "banc__x", "mode": "libre", "termine": True, "mesurable": True, "rapport_lu": True,
             "code_retour": 0, "silhouette": {"recouvrement": 0.99}}
    for empreinte, attendu in ((fidelite.empreinte_instrument(), 0), ("autre code", 1)):
        appels.clear()
        (sortie / "etalonnage.json").write_text(json.dumps({"empreinte_instrument": empreinte, "lignes": [faite]}),
                                                encoding="utf-8")
        try:
            donnees = fidelite.etalonner(fidelite.livraisons_du_banc([banc]), sortie, reprendre=True)
            assert donnees["lignes"] == [faite]
        except _Arret:
            pass
        assert len(appels) == attendu, (empreinte, appels)
    assert fidelite._ligne_aboutie(dict(faite, rapport_lu=False)) is False
    assert fidelite._ligne_aboutie({"termine": True, "mesurable": False,
                                    "motif": "aucun rapport lisible (code de retour -9 : ...)"}) is False
    assert fidelite._ligne_aboutie({"termine": True, "mesurable": False, "motif": "livraison sans reference"})


def test_un_quadrilatere_couche_sur_z_est_mesure_sur_la_verticale_du_format(tmp_path):
    """Le quadrilatère des tests de base, couché (haut = +Z, face vers -Y), contre sa référence frontale.

    glTF 2.0 § 3.4 définit +Y comme le haut : le modèle est livré couché. La mesure se fait sur la verticale du
    format (chercher l'autre verticale laissait la caméra coucher un modèle trop large pour cacher l'excès,
    contre-preuve du 27/11/2026, `forme_trop_large_1_35.json`). Ce que doit rapporter l'instrument : la verticale
    du format, et l'autre verticale lue en diagnostic. La mesure est écrite sous
    `output/3d/juge/fidelite/20261121_perspective/tests/quadrilatere_couche_sur_z.json` : elle sert de preuve à
    la contestation de `test_juge_3d_rendu_fidelite_contre.py::test_pose_retrouvee_sur_un_objet_dont_la_verticale_est_z`
    (écrit avant cette loi, il exigeait la lecture sur Z)."""
    import json

    motif = base._motif()
    p, f, uv = base._quadrilatere()
    a = np.radians(90.0)
    rotation = np.array([[1.0, 0.0, 0.0], [0.0, np.cos(a), -np.sin(a)], [0.0, np.sin(a), np.cos(a)]])
    chemin = base._ecrire_glb(tmp_path / "z.glb", [{"positions": p @ rotation.T, "faces": f, "uv": uv,
                                                    "image": base._octets(motif)}])
    r = fidelite.mesurer(chemin, base._reference(motif))
    assert r["mesurable"] is True, r
    lectures = [r] + ([r["pose_rivale"]] if "pose_rivale" in r else [])
    mesure = {"recouvrement": r["silhouette"]["recouvrement"], "camera": r["camera"],
              "verticales": r["pose"]["verticales"], "limites": r["limites"],
              "couleur_fine_mediane_des_lectures": [x["couleur"]["fine"]["mediane"] for x in lectures]}
    sortie = (Path(__file__).resolve().parents[1] / "application" / "output" / "3d" / "juge" / "fidelite"
              / "20261121_perspective" / "tests")
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "quadrilatere_couche_sur_z.json").write_text(json.dumps(mesure, ensure_ascii=False, indent=1,
                                                                      default=float), encoding="utf-8")
    assert r["pose"]["verticale"] == "Y" and r["camera"]["verticale"] == "Y", mesure
    autre = r["pose"]["verticales"].get("meilleure_autre_verticale") or {}
    assert autre.get("verticale") == "Z", mesure
    # Ce que voulait le test d'avant : la fidélité reste lue. Un quadrilatère plat se voit de face depuis le pôle
    # (mesuré le 28/11/2026 : élévation -87,5°, recouvrement 1,0, ΔE00 médian 0,13) : c'est l'élévation, pas la
    # verticale, qui dit qu'il est couché.
    assert r["silhouette"]["recouvrement"] > 0.98, mesure
    assert min(mesure["couleur_fine_mediane_des_lectures"]) < 1.0, mesure
    assert r["camera"]["elevation_deg"] < -70.0, mesure
