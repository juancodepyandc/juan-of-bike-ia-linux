"""Lectures réelles et libres du modèle local (drone, 5 décembre 2026), rejouées sans le modèle.

Le modèle omettait les identifiants et les catégories, écrivait « radial » ou « dedans » une plaque comme côté,
décrivait la batterie achetée en bac et nommait les pièces d'une liaison sous « pieces ». Chaque tour sauvegardé
doit maintenant être accepté et conçu conforme, par des lois générales consignées en hypothèses ou décisions :
- normalisation tolérante de la lecture ;
- vis d'un composant acheté sans longueur normalisée pour sa prise : lamage approfondi jusqu'à la série ;
- pièce posée librement sur une face déjà occupée : place libre la plus proche, sinon face opposée ;
- sangle qui cherche une bande libre entre les pièces voisines.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application.engineering_assembly import normaliser  # noqa: E402
from application.engineering_assembly_pipeline import concevoir, verifier_fidele  # noqa: E402

DEMANDE = ("un châssis de drone quadrirotor avec quatre supports moteur, quatre moteurs brushless, leurs hélices "
           "et une batterie LiPo")
TOURS = json.loads((Path(__file__).parent / "fixtures" / "lecture_libre_drone_qwen27b.json").read_text(encoding="utf-8"))["tours"]


def _sans_reference(ex: dict) -> dict:
    ex = copy.deepcopy(ex)
    for p in ex["pieces"]:
        p.pop("reference", None)
    return ex


# les tours du run 2 (4 à 6) écrivent « 10x4.5 » (10 pouces = 254 mm) pour une hélice de 100 mm : ils se contredisent
CONTREDITS = [k for k in range(len(TOURS)) if any(p.get("reference") == "10x4.5" for p in TOURS[k]["pieces"])]
ACCEPTES = [k for k in range(len(TOURS)) if k not in CONTREDITS]


@pytest.mark.parametrize("k", ACCEPTES)
def test_chaque_tour_reel_est_accepte_par_le_verificateur(k):
    assert verifier_fidele(DEMANDE)(copy.deepcopy(TOURS[k])) is None


@pytest.mark.parametrize("k", CONTREDITS)
def test_taille_contredite_par_le_diametre_revient_au_modele(k):
    """Désignation « 10x4.5 » écrite à 100 mm. Depuis le 05/12 (tailles_des_designations) : la demande ne fixant aucune
    taille, la désignation fait foi (254 mm, hypothèse écrite) et la contradiction ne revient plus au modèle ; quand la
    demande fixe une taille, la contradiction chiffrée lui revient toujours."""
    assert CONTREDITS == [4, 5, 6]
    message = verifier_fidele(DEMANDE)(copy.deepcopy(TOURS[k]))
    assert not message or "annonce un diamètre" not in message
    fixee = DEMANDE + " et des hélices de 10 pouces"
    message = verifier_fidele(fixee)(copy.deepcopy(TOURS[k]))
    assert message and "« 10x4.5 »" in message and "254 mm" in message and "100" in message


def test_normalisation_tolerante_consignee():
    g = normaliser(copy.deepcopy(TOURS[0]))
    h = " | ".join(g["hypotheses"])
    assert "radial" in h and "bac" in h
    par_id = {p["id"]: p for p in g["pieces"]}
    assert par_id["batterie_lipo"]["forme"] == "bloc"
    assert par_id["moteur_brushless"]["categorie"] == "moteur_brushless"


def test_premier_tour_reel_concu_conforme(tmp_path):
    rapport = concevoir(copy.deepcopy(TOURS[0]), tmp_path, rendre_f3d=False)
    assert rapport["verdict"] == "conforme", {k: c for k, c in rapport["controles"].items() if not c["ok"]}
    decisions = json.dumps(rapport.get("decisions") or [], ensure_ascii=False)
    # la batterie ne peut pas se poser sur les bras : elle passe sous le châssis, tenue par sangle
    assert "batterie_lipo" in decisions and "occupée" in decisions
    # les vis du moteur, sous le support que le bras couvre, sont posées à l'établi avant le sous-ensemble
    assert any(e["texte"].startswith("Prémonter à l'établi") for e in rapport["gamme"])


def test_tour_avec_boulon_sur_composant_concu_conforme(tmp_path):
    rapport = concevoir(copy.deepcopy(TOURS[3]), tmp_path, rendre_f3d=False)
    assert rapport["verdict"] == "conforme", {k: c for k, c in rapport["controles"].items() if not c["ok"]}
    nomenclature = json.dumps(rapport.get("nomenclature") or rapport, ensure_ascii=False)
    assert "M3×" in nomenclature


def test_cadre_en_h_un_support_par_bras_et_bras_poses_sur_le_plateau(tmp_path):
    """Run 2 : quatre bras nommés à part, rayonnants contre les flancs du plateau (posés en X), un support ×4 relié à
    chacun, liaisons écrites « piece_1 »/« piece_2 » et motif sous une clé mal orthographiée."""
    ex = _sans_reference(TOURS[4])
    assert "entre" not in ex["liaisons"][0] and "motif_repition" in json.dumps(ex)
    g = normaliser(copy.deepcopy(ex))
    assert all(len(l["entre"]) == 2 for l in g["liaisons"])
    rapport = concevoir(ex, tmp_path, rendre_f3d=False)
    assert rapport["verdict"] == "conforme", {k: c for k, c in rapport["controles"].items() if not c["ok"]}
    decisions = json.dumps(rapport.get("decisions") or [], ensure_ascii=False)
    assert "un exemplaire sur chacun de" in decisions          # un support par bras, pas 16 liaisons croisées
    # bras rayonnants déclarés contre les flancs : depuis le 05/12 (couronnes_rayonnantes), une couronne régulière en X
    # autour du centre du plateau, et non plus deux bras par flanc en chant contre chant (cadre en H)
    assert "couronne régulière" in decisions


def test_prose_au_lieu_du_json_ne_consomme_pas_un_tour():
    """4e tour du run réel n° 2 : une explication en prose, pas d'objet. Le modèle est relancé pour l'objet seul,
    son explication gardée, et le tour n'est pas perdu."""
    from application.engineering_requirements import lire_exigences
    prose = "Le problème vient de l'ambiguïté dans le positionnement des supports moteurs. Je restructure..."
    appels = []

    def interroger(messages):
        appels.append(messages)
        return prose if len(appels) == 1 else json.dumps(_sans_reference(TOURS[4]), ensure_ascii=False)
    journal = []
    r = lire_exigences(DEMANDE, interroger=interroger, verifier=verifier_fidele(DEMANDE), reparations=0, journal=journal)
    assert r["ok"] and r["tours"] == 1, r
    assert len(appels) == 2 and appels[1][-2]["content"].startswith("Le problème")
    assert "UNIQUEMENT l'objet JSON" in appels[1][-1]["content"]
    assert journal[0].get("relance_json")
