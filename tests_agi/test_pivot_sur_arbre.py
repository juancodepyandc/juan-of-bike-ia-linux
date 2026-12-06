"""Pivot sur arbre : une pièce ronde qui tourne sur la pièce qui la porte, sans tige déclarée.

Loi générale (engineering_assembly.arbres_des_pivots) : le moteur crée l'arbre emmanché dans le porteur, centre la
pièce sur lui, pose une rondelle d'appui et choisit l'arrêt en bout d'arbre selon ce qui tourne — écrou autofreiné
ISO 10511 pour une roue, anneau élastique DIN 471 pour un roulement, goupille ISO 2338 pour une pièce fabriquée.
Avant cette loi, un tel pivot devenait une charnière de bord (une roue articulée sur des charnons).

Lectures écrites à la main (aucun modèle de langage). Les mesures portent sur les solides construits.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application import engineering_standards as normes  # noqa: E402
from application.engineering_assembly import ErreurConception, boite_englobante, volume  # noqa: E402
from application.engineering_assembly_pipeline import calculer  # noqa: E402
from application.engineering_composants import arbre_de_rotation  # noqa: E402

VOITURE = json.loads((Path(__file__).parent / "fixtures" / "lecture_voiture_rc.json").read_text(encoding="utf-8"))


def _porteur(piece_ronde: dict, liaison: dict | None = None) -> dict:
    return {"titre": "pièce ronde sur son porteur", "procede": "usinage", "matiere": "aluminium",
            "pieces": [{"id": "socle", "nom": "Socle", "forme": "bloc", "dimensions_mm": [60, 40, 30], "base": True,
                        "origine": "fabrique", "matiere": "aluminium", "procede": "usinage"}, piece_ronde],
            "liaisons": [liaison or {"entre": [piece_ronde["id"], "socle"], "type": "pivot"}]}


def _controles_ok(r: dict) -> dict:
    return {k: v.get("ok") for k, v in r["controles"].items() if isinstance(v, dict) and v.get("ok") is not True}


def _articles(r: dict, norme: str) -> list:
    return [q for res in r["resultats"] for q in res.quincaillerie if (q.article or {}).get("norme") == norme]


def _coaxiaux(a, b) -> float:
    """Distance entre les axes de deux pièces de révolution d'axe parallèle."""
    from application.engineering_assembly import _axe_tige
    u, _ = _axe_tige(a)
    dv = np.asarray(b.centre, dtype=float) - np.asarray(a.centre, dtype=float)
    return float(np.linalg.norm(dv - u * float(dv @ u)))


@pytest.fixture(scope="module")
def voiture():
    return calculer(copy.deepcopy(VOITURE))


def test_roues_tournent_sur_un_arbre_arretees_par_ecrou(voiture):
    r = voiture
    assert not _controles_ok(r), _controles_ok(r)
    roues = [p for p in r["pieces"].values() if p.categorie == "roue"]
    assert len(roues) == 4
    types = {l["id"]: l["type"] for l in r["graphe"]["liaisons"]}
    assert "charniere" not in types.values() and "colle" not in [types[l["id"]] for l in r["graphe"]["liaisons"]
                                                                  if any(e.startswith("roue_") for e in l["entre"])]
    ecrous = _articles(r, "ISO 10511")
    assert len(ecrous) == 4
    for roue in roues:
        arbre = r["pieces"][f"arbre_{roue.id}"]
        d, _ = arbre_de_rotation("roue", "cylindre", [roue.dims[0], roue.dims[-1]])
        assert arbre.dims[0] == d == 5.0                     # 5 % de Ø100 → M5
        assert roue.forme == "tube" and roue.dims[1] > d      # alésage du fabricant au jeu tournant
        assert _coaxiaux(arbre, roue) < 0.05
        pivot = next(l for l in r["graphe"]["liaisons"] if l["type"] == "pivot" and roue.id in l["entre"])
        assert set(pivot["entre"]) == {arbre.id, roue.id}
        emm = next(l for l in r["graphe"]["liaisons"] if l["type"] == "emmanchement" and arbre.id in l["entre"])
        porteur = pivot["_arret_bout"]["porteur"]
        assert porteur in emm["entre"] and porteur.startswith("porte_moyeu")
        # l'arbre est vraiment serré dans le porte-moyeu, et ne touche pas la roue
        assert volume(arbre.solide ^ r["pieces"][porteur].solide) > 0.0
        assert volume(arbre.solide ^ roue.solide) == pytest.approx(0.0, abs=1e-3)
        # la roue tourne d'un tour complet sans rien heurter
        assert any("un tour complet" in str(dd.get("raison")) for dd in r["decisions"] if dd.get("sujet") == pivot["id"])


def test_la_roue_ne_frotte_pas_sur_le_porteur(voiture):
    """Entre la face du porte-moyeu et la roue : la rondelle d'appui et le jeu axial du procédé."""
    r = voiture
    for roue in (p for p in r["pieces"].values() if p.categorie == "roue"):
        pivot = next(l for l in r["graphe"]["liaisons"] if l["type"] == "pivot" and roue.id in l["entre"])
        porteur = r["pieces"][pivot["_arret_bout"]["porteur"]]
        assert volume(roue.solide ^ porteur.solide) == pytest.approx(0.0, abs=1e-3)
        a = np.array([1.0, 0.0, 0.0])
        b_r, b_p = boite_englobante(roue.solide), boite_englobante(porteur.solide)
        ecart = max(b_p[0] @ a - b_r[1] @ a, b_r[0] @ a - b_p[1] @ a)
        h = normes.ISO7089[5.0][2]
        assert ecart == pytest.approx(h + pivot["_arret_bout"]["jeu_axial_mm"], abs=1e-3)


def test_roulement_arrete_par_anneau_elastique():
    roulement = {"id": "galet", "nom": "Galet", "forme": "cylindre", "axe": "x", "dimensions_mm": [22, 7],
                 "origine": "achete", "categorie": "roulement", "position": {"par_rapport_a": "socle", "cote": "droite"}}
    r = calculer(_porteur(roulement))
    assert not _controles_ok(r), _controles_ok(r)
    anneaux = _articles(r, "DIN 471")
    assert len(anneaux) == 1
    d = anneaux[0].article["d"]
    assert d in normes.ALESAGES_ROULEMENTS and d == 9.0      # alésage ISO 15 le plus proche de 0,4 × 22
    arbre = r["pieces"]["arbre_galet"]
    # la gorge est réellement usinée dans l'arbre : il a perdu de la matière à l'endroit de l'anneau
    plein = np.pi * (arbre.dims[0] / 2.0) ** 2 * arbre.dims[1]
    assert volume(arbre.solide) < plein - 0.5 * np.pi * ((d / 2) ** 2 - (normes.DIN471[d][0] / 2) ** 2) * normes.DIN471[d][1]
    assert not _articles(r, "ISO 10511")


def test_piece_fabriquee_arretee_par_goupille():
    disque = {"id": "poulie", "nom": "Poulie", "forme": "cylindre", "axe": "y", "dimensions_mm": [50, 10],
              "origine": "fabrique", "matiere": "aluminium", "procede": "usinage",
              "position": {"par_rapport_a": "socle", "cote": "avant"}}
    r = calculer(_porteur(disque))
    assert not _controles_ok(r), _controles_ok(r)
    goupilles = _articles(r, "ISO 2338")
    assert len(goupilles) == 1
    poulie, arbre = r["pieces"]["poulie"], r["pieces"]["arbre_poulie"]
    assert poulie.forme == "cylindre"                          # percée au jeu tournant, pas changée en tube
    assert _coaxiaux(arbre, poulie) < 0.05
    assert poulie.traversees["arbre_poulie"]["type"] == "pivot"   # percée au jeu tournant par la traversée


def test_roue_posee_de_chant_refusee_avec_le_remede():
    roue = {"id": "roue", "nom": "Roue", "forme": "cylindre", "axe": "z", "dimensions_mm": [80, 30], "origine": "achete",
            "categorie": "roue", "position": {"par_rapport_a": "socle", "cote": "gauche"}}
    with pytest.raises(ErreurConception) as exc:
        calculer(_porteur(roue))
    assert "contre la face que son axe traverse" in str(exc.value) and "dessus" in str(exc.value)


def test_couvercle_en_pivot_reste_une_charniere():
    """La loi ne touche que les pièces rondes posées sur la face que leur axe traverse : un couvercle reste articulé
    sur son bord."""
    from application.engineering_assembly import arbres_des_pivots, decomposer_contenants, developper_motifs, normaliser
    couvercle = {"id": "couvercle", "nom": "Couvercle", "forme": "bloc", "dimensions_mm": [60, 40, 4],
                 "origine": "fabrique", "position": {"par_rapport_a": "socle", "cote": "dessus"}}
    d = []
    g = decomposer_contenants(developper_motifs(normaliser(_porteur(couvercle)), d), d)
    arbres_des_pivots(g, d)
    assert not [p for p in g["pieces"] if p["id"].startswith("arbre_")]
    assert not any(l.get("_arret_bout") for l in g["liaisons"])
