"""Rendu détaillé des composants achetés : modèle réel DANS l'enveloppe d'ingénierie, multi-matières, fermé.

L'ingénierie (contacts, contrôles) reste sur l'enveloppe déclarée ; le GLB montre le composant du commerce de la
catégorie déclarée par la lecture, à l'échelle de cette enveloppe. Aucune catégorie ne change un contrôle.
"""
from __future__ import annotations

import copy
import json

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application import engineering_composants as composants  # noqa: E402
from application.engineering_assembly import boite_englobante, normaliser, vers_trimesh, volume  # noqa: E402

ENVELOPPES = {"moteur_brushless": [28, 25], "helice": [127, 8], "batterie_lipo": [75, 35, 25],
              "carte_electronique": [36, 36, 8], "moteur_pas_a_pas": [42, 42, 48], "servomoteur": [40, 20, 38],
              "roulement": [22, 8]}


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
