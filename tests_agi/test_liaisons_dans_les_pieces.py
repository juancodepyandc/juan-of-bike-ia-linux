"""Liaisons écrites dans les pièces (« pieces »: [{"nom": a, "liaisons": [{"avec": b, "type": …}]}]).

Run réel du 06/12/2026 (Qwen3.8-27B, Colab) : l'étagère et la pince déclaraient toutes leurs liaisons dans les pièces,
chacune des deux côtés ; la lecture était refusée quatre tours de suite pour « ces pièces n'ont aucune liaison ».
Loi vérifiée (_liaisons_declarees) : ces liaisons sont lues, une déclaration des deux côtés compte une fois.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application.engineering_assembly import _liaisons_declarees, normaliser  # noqa: E402
from application.engineering_assembly_pipeline import verifier_fidele  # noqa: E402

CORPUS = json.loads((RACINE / "tests_agi" / "fixtures" / "corpus_fidelite.json").read_text(encoding="utf-8"))


def _sujet(sid: str) -> dict:
    return next(s for s in CORPUS["sujets"] if s["id"] == sid)


def _lecture(sid: str, lid: str = "colab_0612_tour1") -> dict:
    return copy.deepcopy(next(l["lecture"] for l in _sujet(sid)["lectures"] if l["id"] == lid))


def test_liaisons_declarees_des_deux_cotes_comptent_une_fois():
    ex = {"pieces": [{"nom": "a", "liaisons": [{"avec": "b", "type": "vis", "justification": "x"}]},
                     {"nom": "b", "liaisons": [{"avec": "a", "type": "vis", "justification": "y"},
                                               {"avec": "c", "type": "colle"}]},
                     {"nom": "c"}]}
    ls = _liaisons_declarees(ex)
    assert [sorted(l["entre"]) for l in ls] == [["a", "b"], ["b", "c"]]
    assert ls[0]["justification"] == "x y"


def test_etagere_reelle_ses_liaisons_sont_lues():
    g = normaliser(_lecture("etagere"))
    paires = {frozenset(l["entre"]) for l in g["liaisons"]}
    assert len(g["liaisons"]) == len(paires) == 7          # 2 montants entre eux + 3 tablettes × 2 montants
    ecart = verifier_fidele(_sujet("etagere")["demande"])(_lecture("etagere"))
    assert "aucune liaison" not in (ecart or "")


def test_pince_reelle_ses_liaisons_sont_lues():
    ls = _liaisons_declarees(_lecture("pince_charniere"))
    assert ls and all(len(l["entre"]) == 2 for l in ls)
    assert len({(frozenset(l["entre"]), l.get("type")) for l in ls}) == len(ls)


def test_languette_suit_la_piece_qui_la_fixe_et_le_loquet_verrouille_l_ouvrant():
    """Run réel du 06/12 (boîte) : languette sans référence, collée au couvercle et « loquet » avec le coffre.
    Elle suit le couvercle (liaison rigide), son décalage scalaire est un retrait depuis son bord aligné (pas un jour
    de 10 mm qui la décolle), et le loquet verrouille le couvercle articulé sur le coffre."""
    g = normaliser(_lecture("boite_charniere"))
    pos = next(p["position"] for p in g["pieces"] if p["id"] == "langouette_loquet")
    assert pos["par_rapport_a"] == "couvercle" and pos["decalage_mm"] == [-10.0, 0.0, 0.0]
    loquet = next(l for l in g["liaisons"] if l["type"] == "loquet")
    assert set(loquet["entre"]) == {"coffre", "couvercle"}
    assert verifier_fidele(_sujet("boite_charniere")["demande"])(_lecture("boite_charniere")) is None


def test_ecart_normal_garde_sans_liaison_rigide():
    """Sans liaison rigide à sa référence, un décalage scalaire reste un écart le long de la normale."""
    ex = {"pieces": [{"id": "a", "forme": "plaque", "dimensions_mm": [100, 100, 10]},
                     {"id": "b", "forme": "plaque", "dimensions_mm": [20, 20, 10],
                      "position": {"par_rapport_a": "a", "cote": "avant", "decalage_mm": 10}}],
          "liaisons": [{"entre": ["a", "b"], "type": "aimant"}]}
    pos = next(p["position"] for p in normaliser(ex)["pieces"] if p["id"] == "b")
    assert pos["decalage_mm"] == [0.0, -10.0, 0.0]


def test_vis_retournee_quand_le_moteur_recouvre_les_tetes(monkeypatch):
    """Run réel du 06/12 (drone) : support 30 × 30 sous un moteur Ø22 et ses 4 vis ; la vis support–bras était posée au
    centre du support, sous le moteur (trajet et outil barrés). Elle vient maintenant par-dessous le bras.

    Cette lecture est géométriquement fidèle, mais physiquement refusée (corpus : cliquet physique « PHY ») : des
    moteurs Ø22 × 25 (≈ 16 g, classe 1806) sous des hélices de 10 pouces et quatre bras pleins en aluminium de 180 g
    donnent une poussée/poids de 1,98 < 2. Le refus physique est vérifié à part, avec son remède."""
    from application.engineering_assembly_pipeline import calculer
    s = _sujet("drone_quadrirotor")
    c = calculer(dict(_lecture("drone_quadrirotor"), _demande=s["demande"]))
    assert not c["controles"]["montage"]["blocages"]
    assert any("vis retournée" in str(d.get("decision")) for d in c["decisions"])
    assert not c["controles"]["vol"]["ok"] and c["controles"]["vol"]["defauts"] == ["poussee_poids"]
    monkeypatch.setenv("AURORA_SANS_PHYSIQUE", "1")
    assert verifier_fidele(s["demande"])(_lecture("drone_quadrirotor")) is None


def test_bossages_d_angle_pour_les_vis_d_un_couvercle_sur_parois_minces():
    """Run réel du 06/12 (boîtier ABS imprimé, parois de 3 mm) : « aucune vis ne convient » pour le couvercle. Les vis
    prennent maintenant dans quatre bossages fondus aux angles intérieurs du bac."""
    from application.engineering_assembly_pipeline import calculer
    c = calculer(_lecture("boitier_electronique"))
    assert not any("boitier_base" in e["entre"] and "couvercle" in e["entre"] for e in c["controles"]["liaisons_realisees"]["erreurs"])
    assert any("bossages d'angle" in str(d.get("decision")) for d in c["decisions"])
