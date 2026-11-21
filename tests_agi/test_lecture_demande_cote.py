"""La cote réelle d'une demande : lue sur ses mots, jamais estimée."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from lecture_demande import lire_demande  # noqa: E402

DEMANDE = "une statuette de heron en laiton, 12 cm de haut"


def _lecture(**champs):
    base = {"sujet": "une statuette de heron en laiton", "sujet_en": "a brass heron statuette", "mouvement": "",
            "exemplaires": 1, "corps_articule": False, "conception": False,
            "sujets": [{"nom": None, "nomme": False, "nature": "une statuette", "nature_en": "a statuette",
                        "clause": "une statuette de heron en laiton", "mouvement": "", "mouvement_en": "",
                        "milieu": {"matiere": None, "relation": None, "justification": ""}}],
            "style": {"texte": "", "cible": None, "justification": ""}}
    base.update(champs)
    return base


def _lire(demande, **champs):
    lecture = _lecture(**champs)
    if "sujet" in champs:                       # une autre demande : la clause du sujet suit
        lecture["sujets"][0]["clause"] = champs["sujet"]
    return lire_demande(demande, interroger=lambda _texte: json.dumps(lecture, ensure_ascii=False))


@pytest.mark.parametrize("cote,attendu", [
    ({"valeur": 12, "unite": "cm", "axe": "hauteur", "justification": "12 cm de haut"}, {"hauteur": 0.12}),
    ({"valeur": "12", "unite": "CM", "axe": "hauteur", "justification": "12 cm de haut"}, {"hauteur": 0.12}),
    ({"valeur": 120, "unite": "mm", "axe": None, "justification": "12 cm"}, {"plus_grande": 0.12}),
])
def test_une_cote_donnee_par_la_demande_est_rendue_en_metres_sur_son_axe(cote, attendu):
    lecture = _lire(DEMANDE, cote=cote)
    assert lecture["source"] == "llm" and lecture["cote_m"] == pytest.approx(attendu)


@pytest.mark.parametrize("cote", [None, {}, {"valeur": None, "unite": None, "axe": None, "justification": ""}])
def test_sans_dimension_dans_la_demande_la_cote_est_absente(cote):
    assert _lire("une statuette de heron en laiton", cote=cote)["cote_m"] is None


@pytest.mark.parametrize("cote", [
    {"valeur": 30, "unite": "cm", "axe": "hauteur", "justification": "environ 30 cm"},     # mots absents de la demande
    {"valeur": 12, "unite": "cm", "axe": "hauteur", "justification": "de haut"},           # aucun chiffre
    {"valeur": 12, "unite": "pouces", "axe": "hauteur", "justification": "12 cm de haut"},
    {"valeur": -3, "unite": "cm", "axe": "hauteur", "justification": "12 cm de haut"},
    {"valeur": 12, "unite": "cm", "axe": "diagonale", "justification": "12 cm de haut"},
])
def test_une_cote_qui_ne_se_prouve_pas_par_les_mots_de_la_demande_est_refusee(cote):
    lecture = _lire(DEMANDE, cote=cote)
    assert lecture["source"] != "llm"          # lecture hors contrat : jamais une cote inventée


def test_les_usages_dits_par_la_demande_sont_lus_et_un_usage_devine_est_ecarte():
    demande = "un porte-cles en forme de hibou, a imprimer en 3D"
    lecture = _lire(demande, sujet="un porte-cles en forme de hibou", usages=[
        {"usage": "impression", "justification": "a imprimer en 3D"},
        {"usage": "jeu", "justification": "pour un jeu video"},          # mots absents de la demande
        {"usage": "sculpture", "justification": "a imprimer en 3D"},     # usage hors de la liste
        {"usage": "impression", "justification": "imprimer"}])           # doublon
    assert lecture["source"] == "llm"
    assert lecture["usages"] == [{"usage": "impression", "justification": "a imprimer en 3D"}]
    assert _lire("une statuette de heron en laiton")["usages"] == []


@pytest.mark.parametrize("brut,attendu", [
    ({"min": 25, "max": 45, "unite": "cm", "axe": "hauteur"}, {"axe": "hauteur", "min": 0.25, "max": 0.45}),
    ({"min": "1,5", "max": "1,9", "unite": "m", "axe": None}, {"axe": "plus_grande", "min": 1.5, "max": 1.9}),
    ({"min": None, "max": None, "unite": None, "axe": None}, None),
    ({"min": 40, "max": 20, "unite": "cm", "axe": "hauteur"}, None),          # fourchette à l'envers
    ({"min": 1, "max": 500, "unite": "cm", "axe": "hauteur"}, None),          # fourchette qui ne dit rien
    ({"min": 20, "max": 40, "unite": "brasses", "axe": "hauteur"}, None),    # pas une unité de longueur connue
    ({"min": 2, "max": 3, "unite": "pieds", "axe": "hauteur"}, {"axe": "hauteur", "min": 0.6096, "max": 0.9144}),
    (None, None),
])
def test_la_taille_usuelle_est_une_estimation_qui_n_invalide_jamais_la_lecture(brut, attendu):
    lecture = _lire("une statuette de heron en laiton", taille_usuelle=brut)
    assert lecture["source"] == "llm"
    assert lecture["taille_usuelle_m"] == (pytest.approx(attendu) if attendu else None)
    assert lecture["cote_m"] is None                       # une estimation n'est jamais une cote de la demande


@pytest.mark.parametrize("style,attendu", [
    ({"texte": "en low-poly", "cible": "cgi_3d", "construction": "facettes"}, "facettes"),
    ({"texte": "en low-poly", "cible": "cgi_3d", "construction": "blocs"}, "blocs"),
    ({"texte": "en low-poly", "cible": "cgi_3d", "construction": "spirales"}, None),      # hors de la liste
    ({"texte": "", "cible": None, "construction": "facettes"}, None),                     # sans mots de style, pas de construction
    ({"texte": "en low-poly", "cible": "cgi_3d"}, None),
])
def test_la_construction_d_un_style_n_existe_qu_avec_des_mots_de_style(style, attendu):
    lecture = _lire("un phare en low-poly", sujet="un phare", style={**style, "justification": style.get("texte", "")})
    assert lecture["source"] == "llm" and lecture["style"]["construction"] == attendu


# ------------------------------------------------------------------ matière à travers laquelle on voit (21/11/2026)

def test_un_sujet_en_verre_est_lu_comme_laissant_voir_au_travers():
    demande = "un verre a pied rempli de limonade avec des glacons"
    lecture = _lire(demande, sujet=demande, voit_au_travers={"present": True, "justification": "rempli de limonade"})
    assert lecture["voit_au_travers"] == {"present": True, "justification": "rempli de limonade", "justifie": True}


def test_un_oui_mal_justifie_reste_un_oui_et_le_dit():
    # Se tromper vers « oui » ne coûte que de la matière gardée ; vers « non », un contenu visible effacé.
    demande = "une lanterne de marine en laiton"
    lecture = _lire(demande, sujet=demande, voit_au_travers={"present": True, "justification": "vitres en verre"})
    assert lecture["voit_au_travers"]["present"] is True and lecture["voit_au_travers"]["justifie"] is False


@pytest.mark.parametrize("champ,attendu", [
    ({"present": False, "justification": ""}, False),
    (None, None), ({}, None), ({"present": "oui"}, None),        # absent ou illisible : inconnu, jamais « non »
])
def test_seul_un_non_explicite_vaut_non(champ, attendu):
    lecture = _lire("une statuette de heron en laiton", voit_au_travers=champ)
    assert lecture["source"] == "llm" and lecture["voit_au_travers"]["present"] is attendu


def test_une_lecture_indisponible_ne_dit_rien_de_la_transparence():
    from lecture_demande import lecture_indisponible

    assert lecture_indisponible("un bocal", "modèle en panne")["voit_au_travers"]["present"] is None


@pytest.mark.parametrize("unite,symbole", [
    ("cm", "cm"), ("CM", "cm"), ("centimètres", "cm"), ("Centimetre", "cm"), ("centimeters", "cm"),
    ("mm", "mm"), ("millimètres", "mm"), ("m", "m"), ("mètres", "m"), ("meter", "m"), ("metres", "m"), ("m.", "m"),
    ("pouces", "in"), ("inches", "in"), ("in", "in"), ("pieds", "ft"), ("feet", "ft"), ("ft", "ft"),
    ("ms", None), ("cms", "cm"), ("brasses", None), ("", None), (None, None), ("km", None),
])
def test_une_unite_de_longueur_se_lit_par_son_symbole_ou_par_son_nom(unite, symbole):
    from lecture_demande import unite_de_longueur
    assert unite_de_longueur(unite) == symbole


def test_une_taille_usuelle_ecrite_en_toutes_lettres_donne_toujours_l_echelle():
    # 21/11/2026 : deux cas du banc livrés sans échelle ; une unité écrite en toutes lettres était écartée en silence.
    lecture = _lire("une statuette de heron en laiton",
                    taille_usuelle={"min": 15, "max": 22, "unite": "centimètres", "axe": "hauteur"})
    assert lecture["taille_usuelle_m"] == pytest.approx({"axe": "hauteur", "min": 0.15, "max": 0.22})


def test_une_cote_ecrite_en_toutes_lettres_est_lue_en_metres():
    lecture = _lire("une statuette de heron en laiton, 12 centimètres de haut",
                    cote={"valeur": 12, "unite": "centimètres", "axe": "hauteur",
                          "justification": "12 centimètres de haut"})
    assert lecture["cote_m"] == pytest.approx({"hauteur": 0.12})


@pytest.mark.parametrize("cote,attendu", [
    ({"valeur": 12, "unite": "pouces", "axe": "hauteur", "justification": "12 pouces de haut"}, {"hauteur": 0.3048}),
    ({"valeur": 30.5, "unite": "cm", "axe": "hauteur", "justification": "12 pouces de haut"}, {"hauteur": 0.305}),
    ({"valeur": 12, "unite": "cm", "axe": "hauteur", "justification": "12 pouces de haut"}, None),   # contredit
])
def test_une_cote_convertie_doit_egaler_la_quantite_ecrite(cote, attendu):
    lecture = _lire("une statuette de heron en laiton, 12 pouces de haut", cote=cote)
    if attendu is None:
        assert lecture["source"] != "llm"
    else:
        assert lecture["cote_m"] == pytest.approx(attendu)


def test_la_reponse_du_modele_est_gardee_pour_le_journal():
    lecture = _lire("une statuette de heron en laiton", taille_usuelle={"min": 20, "max": 40, "unite": "brasses"})
    assert lecture["source"] == "llm" and lecture["taille_usuelle_m"] is None
    assert "brasses" in lecture["reponse_modele"]          # le champ écarté reste lisible dans la réponse gardée
