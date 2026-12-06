"""Rendu détaillé des composants achetés : modèle réel DANS l'enveloppe d'ingénierie, multi-matières, fermé.

L'ingénierie (contacts, contrôles) reste sur l'enveloppe déclarée ; le GLB montre le composant du commerce de la
catégorie déclarée par la lecture, à l'échelle de cette enveloppe. Aucune catégorie ne change un contrôle.
"""
from __future__ import annotations

import copy
import json
import math

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application import engineering_composants as composants  # noqa: E402
from application.engineering_assembly import boite_englobante, normaliser, vers_trimesh, volume  # noqa: E402

ENVELOPPES = {"moteur_brushless": [28, 25], "helice": [127, 8], "batterie_lipo": [75, 35, 25],
              "carte_electronique": [36, 36, 8], "moteur_pas_a_pas": [42, 42, 48], "servomoteur": [40, 20, 38],
              "roulement": [22, 8], "camera": [19, 22, 19], "roue": [60, 25],
              "joystick": [40, 40, 36], "antenne": [10, 180], "ecran": [60, 40, 6], "interrupteur": [12, 8, 25],
              "bouton_poussoir": [12, 10], "capteur_ultrason": [45, 15, 20], "motoreducteur": [70, 22, 19]}


@pytest.mark.parametrize("categorie", sorted(composants.CATEGORIES))
@pytest.mark.parametrize("echelle", [0.5, 1.0, 2.5])
def test_chaque_modele_tient_dans_son_enveloppe_et_reste_ferme(categorie, echelle):
    dims = [x * echelle for x in ENVELOPPES[categorie]]
    parties = composants.CATEGORIES[categorie][1](dims)
    assert len(parties) >= 1
    if len(dims) == 2:
        demi = np.array([dims[0] / 2, dims[0] / 2, dims[1] / 2])
    else:
        demi = np.array(dims) / 2
    for solide, matiere in parties:
        assert matiere in composants.MATIERES_RENDU
        b = boite_englobante(solide)
        assert np.all(b[0] >= -demi - 1e-3) and np.all(b[1] <= demi + 1e-3), (categorie, matiere, b, demi)
        assert vers_trimesh(solide).is_watertight
        assert volume(solide) > 0


def test_categorie_lue_avec_synonymes_et_forme_compatible():
    assert composants.resoudre_categorie("Moteur sans balais", "cylindre") == "moteur_brushless"
    assert composants.resoudre_categorie("LiPo", "bloc") == "batterie_lipo"
    assert composants.resoudre_categorie("hélices", "cylindre") == "helice"
    assert composants.resoudre_categorie("batterie_lipo", "cylindre") is None      # enveloppe incompatible
    assert composants.resoudre_categorie("autre", "bloc") is None
    g = normaliser({"titre": "x", "pieces": [
        {"id": "a", "nom": "A", "forme": "plaque", "dimensions_mm": [80, 80, 3]},
        {"id": "m", "nom": "M", "forme": "cylindre", "dimensions_mm": [28, 25], "origine": "achete", "categorie": "brushless",
         "position": {"par_rapport_a": "a", "cote": "dessus"}},
        {"id": "f", "nom": "F", "forme": "cylindre", "dimensions_mm": [28, 25], "categorie": "brushless",
         "position": {"par_rapport_a": "a", "cote": "dessous"}}],
        "liaisons": [{"entre": ["m", "a"], "type": "colle"}, {"entre": ["f", "a"], "type": "colle"}]})
    par_id = {p["id"]: p for p in g["pieces"]}
    assert par_id["m"]["categorie"] == "moteur_brushless"
    assert "categorie" not in par_id["f"]                 # une pièce fabriquée n'est pas un composant du commerce


def test_drone_detaille_conforme_glb_multi_matieres_et_helice_sur_l_arbre(tmp_path):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    from test_assemblage_premier_passage import _drone
    from application.engineering_assembly_pipeline import concevoir
    ex = _drone()
    for p in ex["pieces"]:
        if p["id"] == "moteur":
            p["categorie"] = "moteur_brushless"
        if p["id"] == "batterie":
            p["categorie"] = "batterie_lipo"
    ex["pieces"].append({"id": "helice", "nom": "Hélice 5 pouces", "fonction": "poussée", "quantite": 4, "forme": "cylindre",
                         "dimensions_mm": [127, 8], "origine": "achete", "categorie": "helice",
                         "position": {"par_rapport_a": "moteur", "cote": "dessus"}})
    ex["liaisons"].append({"entre": ["helice", "moteur"], "type": "vis", "demontable": True, "justification": "écrou d'arbre"})
    rapport = concevoir(copy.deepcopy(ex), tmp_path, rendre_f3d=False)
    assert rapport["verdict"] == "conforme", {k: c["ok"] for k, c in rapport["controles"].items()}
    assert {l["type"] for l in rapport["liaisons"] if "helice" in l["id"]} == {"fournisseur"}
    rel = rapport["relecture_glb"]
    assert rel["maillages"] == rel["maillages_fermes"]
    raw = Path(rapport["fichiers"]["assemblage"]).read_bytes()
    import struct
    doc = json.loads(raw[20:20 + struct.unpack_from("<I", raw, 12)[0]])
    par_nom = {m["name"]: m for m in doc["meshes"]}
    assert len(par_nom["moteur_1"]["primitives"]) >= 5            # embase, bobinage, cloche, aimants, axe, écrou
    assert len(par_nom["batterie"]["primitives"]) >= 5            # pack, étiquettes, fils, connecteur
    noms_mat = {m["name"] for m in doc["materials"]}
    assert {"fil de cuivre émaillé", "gaine thermorétractable", "polycarbonate chargé"} <= noms_mat


def test_arete_adoucie_selon_le_procede_mais_pas_sur_les_panneaux():
    from application.engineering_assembly import Piece, rayon_d_arete
    plaque = Piece(id="p", nom="p", forme="bloc", dims=[120, 120, 4], matiere="petg", procede="impression_fdm")
    assert rayon_d_arete(plaque) == pytest.approx(2.0)
    panneau = Piece(id="q", nom="q", forme="bloc", dims=[300, 12, 150], matiere="pin", procede="bois", arrondi=False)
    assert rayon_d_arete(panneau) == 0.0
    achat = Piece(id="r", nom="r", forme="bloc", dims=[75, 35, 25], matiere="composant", procede="achat", origine="achete")
    assert rayon_d_arete(achat) == 0.0


def _pente_pales(parties, d: float) -> float:
    """Corrélation entre position tangentielle et hauteur des sommets des pales (signe = sens du vrillage)."""
    m = vers_trimesh(parties[0][0])
    v = m.vertices
    r = np.hypot(v[:, 0], v[:, 1])
    sel = (r > 0.45 * d / 2) & (r < 0.85 * d / 2)
    theta = np.arctan2(v[sel, 1], v[sel, 0])
    secteur = 2 * np.pi / 3
    tang = r[sel] * np.sin(theta - np.round(theta / secteur) * secteur)
    return float(np.corrcoef(tang, v[sel, 2])[0, 1])


def test_helice_au_pas_reel_et_sens_alterne():
    d = 127.0
    droite = composants.helice([d, 8], nombre_pales=3, pas=4.5 * 25.4)
    gauche = composants.helice([d, 8], nombre_pales=3, pas=4.5 * 25.4, gauche=True)
    a, b = _pente_pales(droite, d), _pente_pales(gauche, d)
    assert abs(a) > 0.3 and abs(b) > 0.3 and np.sign(a) == -np.sign(b), (a, b)
    # calage mesuré sur le maillage à 0,75 R : atan(P / 2πr) à quelques degrés près (corde non bridée à ce rayon)
    m = vers_trimesh(droite[0][0])
    v = m.vertices
    r = np.hypot(v[:, 0], v[:, 1])
    bande = v[(np.abs(r - 0.75 * d / 2) < 1.0) & (v[:, 0] > 0) & (np.abs(v[:, 1]) < d / 4)]
    largeur = np.ptp(bande[:, 1])
    hauteur = np.ptp(bande[:, 2])
    calage = math.degrees(math.atan2(hauteur, largeur))
    attendu = math.degrees(math.atan(4.5 * 25.4 / (2 * math.pi * 0.75 * d / 2)))
    assert abs(calage - attendu) < 8.0, (calage, attendu)


def test_pas_lu_dans_la_designation():
    assert composants.pas_de_designation("HQ 5045", 127.0) == pytest.approx(4.5 * 25.4)
    assert composants.pas_de_designation("10x4.7", 254.0) == pytest.approx(4.7 * 25.4)
    assert composants.pas_de_designation("1045", 254.0) == pytest.approx(4.5 * 25.4)
    assert composants.pas_de_designation("5045", 254.0) is None            # diamètre annoncé incompatible
    assert composants.rapport_pas_diametre(127.0) == pytest.approx(0.9)
    assert composants.rapport_pas_diametre(400.0) == pytest.approx(0.45)


def test_categorie_deduite_du_vocabulaire_si_la_lecture_l_oublie():
    assert composants.deduire_categorie("cylindre", "Moteur brushless 2306") == "moteur_brushless"
    assert composants.deduire_categorie("cylindre", "Hélice tripale") == "helice"
    assert composants.deduire_categorie("bloc", "Batterie LiPo 4S") == "batterie_lipo"
    assert composants.deduire_categorie("bloc", "Support moteur") is None
    assert composants.deduire_categorie("bloc", "Moteur brushless") is None              # forme incompatible
    g = normaliser({"titre": "x", "pieces": [
        {"id": "a", "nom": "A", "forme": "plaque", "dimensions_mm": [80, 80, 3]},
        {"id": "h", "nom": "Hélice 5 pouces", "forme": "cylindre", "dimensions_mm": [127, 8], "origine": "achete",
         "reference": "5045", "position": {"par_rapport_a": "a", "cote": "dessus"}}],
        "liaisons": [{"entre": ["h", "a"], "type": "colle"}]})
    assert {p["id"]: p for p in g["pieces"]}["h"]["categorie"] == "helice"


def test_lecture_incomplete_du_modele_local_completee_par_le_catalogue(tmp_path):
    """Écarts observés le 5 décembre sur la lecture réelle (Qwen 27B) : moteur sans trous de fixation déclarés,
    hélice sans liaison, catégories absentes. Le catalogue pose le motif normalisé et l'écrou d'arbre, consignés."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    from test_assemblage_premier_passage import _drone
    from application.engineering_assembly_pipeline import concevoir
    ex = _drone()
    for p in ex["pieces"]:
        p.pop("categorie", None)
        if p["id"] == "moteur":
            p.pop("trous_existants", None)
            p["nom"] = "Moteur brushless"
    ex["pieces"].append({"id": "helice", "nom": "Hélice 5045", "fonction": "poussée", "quantite": 4, "forme": "cylindre",
                         "dimensions_mm": [127, 8], "origine": "achete", "reference": "5045",
                         "position": {"par_rapport_a": "moteur", "cote": "dessus"}})
    g = normaliser(copy.deepcopy(ex))
    par_id = {p["id"]: p for p in g["pieces"]}
    assert par_id["moteur"]["categorie"] == "moteur_brushless"
    assert par_id["moteur"]["trous_existants"]["entraxe_mm"] == [16.0, 16.0]
    assert any(set(l["entre"]) == {"helice", "moteur"} for l in g["liaisons"])
    assert any("écrou d'arbre" in h for h in g["hypotheses"]) and any("trous de fixation non déclarés" in h
                                                                       for h in g["hypotheses"])
    rapport = concevoir(copy.deepcopy(ex), tmp_path, rendre_f3d=False)
    from application.engineering_assembly_pipeline import CONTROLES_PHYSIQUES
    assert all(c["ok"] for k, c in rapport["controles"].items() if k not in CONTROLES_PHYSIQUES), \
        {k: c for k, c in rapport["controles"].items() if not c["ok"]}
    # validation physique : le support Ø 30 mm reçoit le motif 16 × 16 mm du catalogue ; ses lamages Ø 6,4 mm passent
    # à 0,5 mm du bord (rayon 11,3 + 3,2 = 14,5 mm pour 15) — vrai défaut d'impression, vu et chiffré
    imp = rapport["controles"]["imprimabilite"]
    assert not imp["ok"] and all(p["defauts"] == ["paroi_mince"] for p in imp["pieces"] if not p["ok"])
