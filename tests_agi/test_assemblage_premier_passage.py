"""Premier passage d'un assemblage : une lecture acceptée par le vérificateur doit donner un verdict conforme.

Cas réels du châssis de drone quadrirotor (thread « Fiabiliser les assemblages 3D complexes », décembre 2026) :
- une lecture acceptée finissait « non conforme » au montage (vis du moteur barrées par le bras), sans retour au
  modèle : le vérificateur fait désormais la conception complète à blanc et renvoie les contrôles en échec ;
- les écarts revenaient un exemplaire à la fois (moteur_1 … moteur_4) et masquaient les autres défauts ;
- une batterie achetée sans trous n'avait aucune liaison démontable possible (sangle ajoutée) ;
- une vis inaccessible une fois les pièces en place se pose désormais en sous-ensemble à l'établi.
Les exigences sont écrites à la main : elles imitent les lectures du modèle local, le moteur est déterministe.
"""
from __future__ import annotations

import copy
import json

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application import engineering_assembly_pipeline as pipeline  # noqa: E402
from application import engineering_standards as normes  # noqa: E402
from application.engineering_assembly import boite_englobante, normaliser, volume  # noqa: E402

DEMANDE = "un châssis de drone quadrirotor avec quatre supports moteur"


def _drone(epaisseur_support: float = 10.0, batterie: str | None = "sangle") -> dict:
    pieces = [
        {"id": "plateau", "nom": "Plateau central", "fonction": "porter", "quantite": 1, "forme": "plaque",
         "dimensions_mm": [120, 120, 4], "origine": "fabrique"},
        {"id": "bras", "nom": "Bras", "fonction": "porter un moteur", "quantite": 4, "forme": "barre",
         "dimensions_mm": [130, 20, 6], "origine": "fabrique", "motif": {"type": "polaire", "nombre": 4, "angle_depart_deg": 45},
         "position": {"par_rapport_a": "plateau", "cote": "dessous", "radial": {"recouvrement_mm": 30}}},
        {"id": "support", "nom": "Support moteur", "fonction": "recevoir le moteur", "quantite": 4, "forme": "cylindre",
         "dimensions_mm": [30, epaisseur_support], "origine": "fabrique",
         "position": {"par_rapport_a": "bras", "cote": "dessus", "alignement": {"x": "max"}}},
        {"id": "moteur", "nom": "Moteur brushless 2205", "fonction": "propulsion", "quantite": 4, "forme": "cylindre",
         "dimensions_mm": [28, 25], "origine": "achete", "reference": "2205",
         "trous_existants": {"vis": "M3", "diametre_cercle_mm": 16, "nombre": 4, "profondeur_mm": 4, "degagement_central_mm": 6},
         "position": {"par_rapport_a": "support", "cote": "dessus"}},
    ]
    liaisons = [
        {"entre": ["plateau", "bras"], "type": "boulon_ecrou", "demontable": True, "justification": "démontable"},
        {"entre": ["bras", "support"], "type": "colle", "demontable": False, "justification": "fixe"},
        {"entre": ["moteur", "support"], "type": "vis", "demontable": True, "justification": "trous du fabricant"},
    ]
    if batterie:
        pieces.append({"id": "batterie", "nom": "Batterie LiPo 3S", "fonction": "énergie", "quantite": 1, "forme": "bloc",
                       "dimensions_mm": [75, 35, 25], "origine": "achete", "position": {"par_rapport_a": "plateau", "cote": "dessus"}})
        liaisons.append({"entre": ["batterie", "plateau"], "type": batterie, "demontable": True,
                         "justification": "remplacement rapide"})
    return {"titre": "Châssis de drone quadrirotor", "procede": "impression_fdm", "matiere": "petg", "pieces": pieces,
            "liaisons": liaisons, "fonctions": ["porter quatre moteurs"], "hypotheses": []}


def _verifier(exigences: dict) -> str | None:
    return pipeline.verifier_fidele(DEMANDE)(copy.deepcopy(exigences))


def test_vis_barree_par_une_piece_posee_avant_se_monte_en_sous_ensemble(tmp_path):
    """Les vis du moteur entrent par-dessous le support, que le bras couvre une fois collé : l'atelier visse le moteur
    sur son support à l'établi, puis colle le sous-ensemble sur le bras. Avant : « trajet d'insertion bloqué »."""
    ex = _drone(batterie=None)
    assert _verifier(ex) is None
    rapport = pipeline.concevoir(copy.deepcopy(ex), tmp_path, demande=DEMANDE, rendre_f3d=False)
    assert rapport["controles"]["montage"]["ok"], rapport["controles"]["montage"]["blocages"][:2]
    assert rapport["verdict"] == "conforme"
    textes = [e["texte"] for e in rapport["gamme"]]
    assert sum(t.startswith("Prémonter à l'établi le sous-ensemble") for t in textes) == 4
    # chaque vis du moteur est posée à l'établi, AVANT que son sous-ensemble rejoigne le bras
    for k in range(1, 5):
        pose_groupe = next(i for i, e in enumerate(rapport["gamme"]) if e["texte"].startswith("Monter le sous-ensemble")
                           and set(e["pieces"]) & {f"support_{k}", f"moteur_{k}"})
        vis = [i for i, e in enumerate(rapport["gamme"]) if any(p.startswith(f"vis_moteur_support_{k}_") for p in e["pieces"])]
        assert vis and max(vis) < pose_groupe


def test_le_verificateur_ne_laisse_passer_que_ce_que_le_verdict_accepte(tmp_path):
    """Propriété du premier passage : une lecture acceptée est conçue conforme (le calcul du vérificateur est réutilisé)."""
    for nom, ex in (("sans_batterie", _drone(batterie=None)), ("batterie_sanglee", _drone())):
        assert _verifier(ex) is None, nom
        assert list(pipeline._DERNIER_CALCUL) == [pipeline._cle_exigences(dict(ex, _demande=DEMANDE))], "calcul accepté gardé pour la conception"
        rapport = pipeline.concevoir(copy.deepcopy(ex), tmp_path / nom, demande=DEMANDE, rendre_f3d=False)
        assert rapport["verdict"] == "conforme", {k: c["ok"] for k, c in rapport["controles"].items()}
        assert not pipeline._DERNIER_CALCUL


def test_un_defaut_de_conception_revient_au_modele_avant_le_verdict():
    """Deux pièces collées chacune au plateau mais qui se chevauchent : les vérifications de lecture d'avant (contacts,
    liaisons à blanc) passaient ; la conception complète voit la collision et la renvoie, noms de la lecture."""
    ex = {"titre": "Support", "procede": "impression_fdm", "matiere": "petg",
          "pieces": [{"id": "plateau", "nom": "Plateau", "fonction": "porter", "quantite": 1, "forme": "plaque",
                      "dimensions_mm": [120, 80, 4], "origine": "fabrique"},
                     {"id": "cale_a", "nom": "Cale A", "fonction": "caler", "quantite": 1, "forme": "bloc",
                      "dimensions_mm": [40, 30, 10], "origine": "fabrique", "position": {"par_rapport_a": "plateau", "cote": "dessus"}},
                     {"id": "cale_b", "nom": "Cale B", "fonction": "caler", "quantite": 1, "forme": "bloc",
                      "dimensions_mm": [40, 30, 10], "origine": "fabrique",
                      "position": {"par_rapport_a": "plateau", "cote": "dessus", "decalage_mm": [20, 0, 0]}}],
          "liaisons": [{"entre": ["plateau", "cale_a"], "type": "colle", "demontable": False, "justification": "fixe"},
                       {"entre": ["plateau", "cale_b"], "type": "colle", "demontable": False, "justification": "fixe"}],
          "fonctions": [], "hypotheses": []}
    message = pipeline.verifier_constructible(copy.deepcopy(ex))
    assert message and "se pénètrent" in message and "cale_a" in message and "cale_b" in message


def test_les_ecarts_des_exemplaires_sont_regroupes_dans_les_noms_de_la_lecture():
    """Support de 5 mm trop mince sous la tête : un seul écart pour les 4 exemplaires, chiffré, sans identifiant
    d'exemplaire (le modèle n'a écrit que « support » et « moteur »)."""
    message = _verifier(_drone(epaisseur_support=5.0))
    assert message
    assert message.count("liaison vis entre moteur, support impossible") == 1
    for k in range(1, 5):
        assert f"support_{k}" not in message and f"moteur_{k}" not in message
    assert "au moins" in message and "épaissis" in message


def test_batterie_sans_trous_tenue_par_une_sangle_sans_etre_usinee(tmp_path):
    rapport = pipeline.concevoir(_drone(), tmp_path, demande=DEMANDE, rendre_f3d=False)
    assert rapport["verdict"] == "conforme", {k: c["ok"] for k, c in rapport["controles"].items()}
    sangle = [l for l in rapport["liaisons"] if l["type"] == "sangle"]
    assert len(sangle) == 1
    c = sangle[0]["calculs"]
    assert c["largeur_mm"] in normes.SANGLE_LARGEURS and c["sangles"] == 2 and c["fentes"] == 4
    articles = [q for q in rapport["nomenclature"]["quincaillerie"] if q["norme"] == "sangle auto-agrippante"]
    assert articles and articles[0]["quantite"] == 2
    assert rapport["controles"]["quincaillerie_normalisee"]["ok"]


def test_aimant_demande_sur_un_achat_sans_trous_se_replie_sur_une_sangle(tmp_path):
    """Un aimant ne se poche pas dans une batterie : le repli justifié est la sangle (démontable, achat intact)."""
    from application.engineering_assembly_pipeline import calculer
    calc = calculer(_drone(batterie="aimant"))
    assert calc["controles"]["liaisons_realisees"]["ok"]
    r = next(r for r in calc["resultats"] if "batterie" in r.entre)
    assert r.type == "sangle" and r.calculs["type_demande"] == "aimant"
    assert any("remplacé par sangle" in d["decision"] for d in r.decisions)
    batterie = calc["pieces"]["batterie"]
    assert volume(batterie.final) == pytest.approx(75 * 35 * 25, rel=1e-6)       # jamais entamée
    plateau = calc["pieces"]["plateau"]
    assert volume(plateau.final) < volume(plateau.solide)                         # les fentes sont dans le plateau
    for q in (p for p in calc["pieces"].values() if p.liaison == r.id):
        b = boite_englobante(q.final)
        assert b[0][2] < boite_englobante(plateau.final)[0][2]                  # la boucle se referme sous le plateau
        assert b[1][2] > boite_englobante(batterie.final)[1][2]                 # et passe sur la batterie


def test_sangle_refusee_quand_la_piece_porteuse_ne_depasse_pas():
    """Batterie aussi large que le plateau : aucune place pour les fentes ; le refus dit ce qu'il faut changer."""
    from application.engineering_assembly import ErreurConception, decomposer_contenants, developper_motifs, placer
    from application.engineering_mates import generer
    ex = {"titre": "x", "procede": "impression_fdm", "matiere": "petg",
          "pieces": [{"id": "plateau", "nom": "Plateau", "forme": "plaque", "dimensions_mm": [75, 35, 4], "origine": "fabrique"},
                     {"id": "batterie", "nom": "Batterie", "forme": "bloc", "dimensions_mm": [75, 35, 25], "origine": "achete",
                      "position": {"par_rapport_a": "plateau", "cote": "dessus"}}],
          "liaisons": [{"entre": ["batterie", "plateau"], "type": "sangle", "demontable": True}]}
    g = decomposer_contenants(developper_motifs(normaliser(ex), []), [])
    pieces = placer(g, [])
    with pytest.raises(ErreurConception, match="ne dépasse pas assez"):
        generer(g["liaisons"][0], pieces)


def test_le_type_sangle_est_dans_le_contrat_de_lecture():
    from application.engineering_requirements import CONSIGNE, SCHEMA_JSON
    assert "sangle" in SCHEMA_JSON["properties"]["liaisons"]["items"]["properties"]["type"]["enum"]
    assert "sangle" in CONSIGNE
    g = normaliser({"titre": "x", "pieces": [{"id": "a", "nom": "A", "forme": "plaque", "dimensions_mm": [50, 50, 3]},
                                            {"id": "b", "nom": "B", "forme": "bloc", "dimensions_mm": [20, 20, 10],
                                             "origine": "achete", "position": {"par_rapport_a": "a", "cote": "dessus"}}],
                    "liaisons": [{"entre": ["b", "a"], "type": "velcro"}]})
    assert g["liaisons"][0]["type"] == "sangle"
    assert json.dumps(g, default=str)
