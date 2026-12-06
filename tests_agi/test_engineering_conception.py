"""Conception d'ingénieur : cahier des charges, dimensionnement physique, électricité, passage à l'assemblage."""
from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path

import pytest

from application import engineering_catalogue as cat
from application import engineering_conception as ec
from application import engineering_dimensionnement as dim

RACINE = Path(__file__).resolve().parents[1]
BANC = json.loads((RACINE / "tests_agi" / "fixtures" / "banc_conception.json").read_text(encoding="utf-8"))


def _banc():
    spec = importlib.util.spec_from_file_location("banc_conception", RACINE / "scripts" / "evaluation" / "banc_conception.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------- catalogue et physique

def test_catalogue_complet_et_source():
    for a in cat.tous_les_articles():
        assert a.get("ref") and a.get("source"), a
        assert a.get("masse_g", a.get("masse_g_par_led", a.get("masse_g_par_m", 0))) is not None
    for m in cat.MOTEURS_BRUSHLESS:
        for e in m["essais"]:
            assert e["helice"] in cat.HELICES
            pts = sorted(e["points"])
            assert all(b[3] > a[3] and b[1] > a[1] for a, b in zip(pts, pts[1:])), "poussée et courant croissent avec les gaz"


def test_courant_de_vol_suit_l_essai_du_fabricant():
    essai = cat.MOTEURS_BRUSHLESS[2]["essais"][5]          # MN3110 KV700, 12x4, 14,8 V
    poussee, courant, _, _ = dim._essai_courbes(essai)
    for t, i in zip(poussee, courant):
        assert dim.courant_a_poussee(t, poussee, courant, 0.3) == pytest.approx(i)
    # sous le premier point : P ∝ T^1,5 (quantité de mouvement), pas une droite qui descend sous le courant à vide
    assert dim.courant_a_poussee(poussee[0] / 2, poussee, courant, 0.3) == pytest.approx(courant[0] / 2 ** 1.5)
    assert dim.courant_a_poussee(1.0, poussee, courant, 0.3) == 0.3


def test_densite_d_enveloppe_mesuree_sur_le_catalogue():
    d = cat.densite_enveloppe
    assert 1.5 < d("moteur_brushless") < 1.9 and 1.7 < d("batterie_lipo") < 2.0 and d("carte_electronique") < 1.2
    assert d("categorie_inconnue") is None


def test_moteur_cc_droite_couple_vitesse():
    m = next(x for x in cat.MOTOREDUCTEURS if x["ref"].startswith("Pololu 50:1"))
    p = dim.point_moteur_cc(m, m["couple_bloque_Nm"] / 2, 12.0)
    assert p["vitesse_tr_min"] == pytest.approx(100.0) and p["courant_A"] == pytest.approx(0.2 + 5.3 / 2)
    assert dim.point_moteur_cc(m, 0.0, 6.0)["vitesse_tr_min"] == pytest.approx(100.0)


def test_pas_a_pas_perd_son_couple_au_dela_de_la_vitesse_de_coin():
    m = cat.PAS_A_PAS[0]                                          # 17HS19 : 24 V / (2 × 3 mH × 2 A) = 2000 pas/s = 10 tr/s
    assert dim.couple_pas_a_pas(m, 5, 24.0) == pytest.approx(0.7 * 0.59)
    assert dim.couple_pas_a_pas(m, 20, 24.0) == pytest.approx(0.7 * 0.59 / 2)


# --------------------------------------------------------------------------- cahier des charges

def test_grandeurs_de_la_demande_converties():
    g = {x["grandeur"]: x["valeur"] for x in ec.grandeurs_de_demande("Robot qui roule à 25 km/h pendant 2 heures avec 3,5 kg, roues de 15 cm")}
    assert g["vitesse"] == pytest.approx(25 / 3.6) and g["duree"] == 120 and g["masse"] == 3.5 and g["longueur"] == 150


def test_cahier_infidele_renvoie_l_ecart_chiffre():
    cas = next(c for c in BANC["demandes"] if c["id"] == "robot_livreur")
    cdc = json.loads(json.dumps(cas["cahier"]))
    assert ec.verifier_cahier_fidele(cas["demande"], cdc) == []
    del cdc["autonomie_min"]
    [e] = ec.verifier_cahier_fidele(cas["demande"], cdc)
    assert "2 heures" in e and "autonomie_min = 120" in e
    rover = next(c for c in BANC["demandes"] if c["id"] == "rover_tout_terrain")
    cdc = json.loads(json.dumps(rover["cahier"]))
    cdc["fonctions"][0]["parametres"]["pente_max_deg"] = 20         # « 20 % » recopié comme des degrés
    assert any("atan(20 / 100) = 11.3°" in e for e in ec.verifier_cahier_fidele(rover["demande"], cdc))


def test_cahier_hors_contrat():
    with pytest.raises(ec.ErreurCahier, match="inconnu"):
        ec.normaliser_cahier({"projet": True, "titre": "x", "besoin": "x", "hypotheses": [],
                              "fonctions": [{"id": "a", "type": "teleporter", "description": "", "parametres": {}}]})
    with pytest.raises(ec.ErreurCahier, match="course_mm"):
        ec.normaliser_cahier({"projet": True, "titre": "x", "besoin": "x", "hypotheses": [],
                              "fonctions": [{"id": "a", "type": "roulage", "description": "", "parametres": {"course_mm": 3}}]})


# --------------------------------------------------------------------------- banc complet

@pytest.mark.parametrize("cas", BANC["demandes"], ids=[c["id"] for c in BANC["demandes"]])
def test_banc_de_conception(cas):
    d = ec.concevoir_projet(cas["cahier"])
    r = _banc().evaluer(cas, cas["cahier"], d)
    assert all(v is not False for v in r.values()), (r, d["ecarts"], [v for v in d["verifications"] if not v["ok"]])
    if cas["attendu"] == "conforme":
        assert d["conforme"] and d["resume"]["masse_totale_g"] > 0
        for k, v in cas["objectifs"].items():
            assert d["resume"][k] >= v


def test_demande_impossible_dite_avec_ses_chiffres():
    cas = next(c for c in BANC["demandes"] if c["id"] == "drone_impossible")
    d = ec.concevoir_projet(cas["cahier"])
    assert not d["conforme"] and d["resume"]["masse_totale_g"] is None and "autonomie_min" not in d["resume"]
    assert "masse ≤ 250 g" in d["ecarts"][0] and "min" in d["ecarts"][0]


def test_drone_dimensionne_coherent_avec_l_essai():
    cas = next(c for c in BANC["demandes"] if c["id"] == "drone_photo")
    d = ec.concevoir_projet(cas["cahier"])
    vol = next(s for s in d["sous_systemes"] if s["fonction"] == "vol_multirotor")
    calc = {c["grandeur"]: c["valeur"] for c in vol["calculs"]}
    assert calc["autonomie en stationnaire"] >= 20 and calc["gaz en stationnaire"] <= 65
    assert d["masse_totale_g"] == pytest.approx(calc["masse au décollage"], rel=0.02)
    assert d["contraintes_structure"][0].startswith("Moteurs à au moins")


def test_brochage_sans_doublon_et_sur_les_bonnes_broches():
    for cas in BANC["demandes"]:
        d = ec.concevoir_projet(cas["cahier"])
        for ss in d["sous_systemes"]:
            b = ss.get("brochage")
            if not b:
                continue
            assert not b["manques"]
            mcu = next(m for m in cat.MICROCONTROLEURS if m["ref"] == b["microcontroleur"])
            caps = {x["nom"]: x["caps"] for x in mcu["broches"]}
            vues = [p for t in b["table"] for p in t["broches"] if not p.startswith("PCA9685")]
            assert len(vues) == len(set(vues)), b["table"]
            for t in b["table"]:
                if t["usage"].startswith("PWM"):
                    assert "pwm" in caps[t["broches"][0]]
                if t["usage"].startswith("ADC"):
                    assert "adc" in caps[t["broches"][0]]


def test_section_de_fil():
    assert ec._awg(5.0, 10.0)["awg"] == 22          # 7 A admissibles ≥ 1,25 × 5 A
    assert ec._awg(10.0, 200.0)["awg"] == 10        # crête : 4 × 55 A ≥ 200 A
    assert ec._awg(0.01, 0.02)["awg"] == 26


def test_dossier_ecrit(tmp_path):
    d = ec.concevoir_projet(BANC["demandes"][1]["cahier"])
    f = ec.ecrire_dossier(d, tmp_path)
    md = Path(f["md"]).read_text(encoding="utf-8")
    assert "## 3. Architecture électrique" in md and "Brochage" in md and "| Référence |" in md
    assert Path(f["svg"]).read_text(encoding="utf-8").startswith("<svg")


# --------------------------------------------------------------------------- lecture par le modèle (simulé)

def test_le_modele_corrige_son_cahier_sur_l_ecart_chiffre():
    cas = next(c for c in BANC["demandes"] if c["id"] == "robot_livreur")
    oublie = json.loads(json.dumps(cas["cahier"]))
    del oublie["autonomie_min"]
    reponses = [json.dumps(oublie), json.dumps(cas["cahier"])]
    vus = []

    def interroger(messages):
        vus.append(messages[-1]["content"])
        return reponses.pop(0)
    journal = []
    r = ec.lire_cahier_des_charges(cas["demande"], interroger=interroger, journal=journal)
    assert r["ok"] and r["tours"] == 2 and r["conception"]["conforme"]
    assert "2 heures" in vus[1] and "autonomie_min = 120" in vus[1]


def test_demande_impossible_signalee_une_fois_puis_rendue():
    cas = next(c for c in BANC["demandes"] if c["id"] == "drone_impossible")
    vus = []

    def interroger(messages):
        vus.append(messages[-1]["content"])
        return json.dumps(cas["cahier"])
    r = ec.lire_cahier_des_charges(cas["demande"], interroger=interroger)
    assert r["ok"] and r["tours"] == 2 and not r["conception"]["conforme"]
    assert "impossible" in vus[1]


def test_projet_hors_portee():
    r = ec.lire_cahier_des_charges("un dragon majestueux", interroger=lambda m: '{"projet": false, "titre": "dragon", '
                                   '"besoin": "", "fonctions": [], "hypotheses": []}')
    assert r["ok"] and r["projet"] is False


# --------------------------------------------------------------------------- passage au moteur d'assemblages

def test_composants_reels_imposes_a_la_lecture_mecanique():
    from application import engineering_assembly_pipeline as pipe
    cas = next(c for c in BANC["demandes"] if c["id"] == "drone_course")
    d = ec.concevoir_projet(cas["cahier"])
    lecture = json.loads((RACINE / "tests_agi" / "fixtures" / "lecture_libre_drone_qwen27b.json").read_text(encoding="utf-8"))["tours"][0]
    ecarts = ec.ecarts_composants(lecture, d)
    assert any("contrôleur de vol" in e for e in ecarts) and not any("moteur de propulsion" in e for e in ecarts)
    ex, decisions = ec.appliquer_conception(lecture, d)
    assert len(decisions) == 3
    calc = pipe.calculer(ex, cas["demande"])
    assert all(c["ok"] for c in calc["controles"].values()), pipe.ecarts_de_conception(calc)
    masses = calc["masse"]["masses_g"]
    moteur = next(c for c in d["sous_systemes"][0]["composants"] if c["categorie"] == "moteur_brushless")
    assert [m for k, m in masses.items() if k.startswith("moteur_brushless")] == [pytest.approx(moteur["masse_g"])] * 4


def test_composant_achete_sans_fiche_pese_selon_sa_categorie():
    from application.engineering_assembly_checks import masse_piece

    class P:
        origine, categorie, parametres, matiere = "achete", "moteur_brushless", {}, "acier"
        final = None
    import application.engineering_assembly_checks as chk
    vol = chk.volume
    try:
        chk.volume = lambda s: math.pi * 14 ** 2 * 33                      # enveloppe Ø28 × 33 mm
        assert masse_piece(P) == pytest.approx(math.pi * 14 ** 2 * 33 * cat.densite_enveloppe("moteur_brushless") * 1e-3)
        assert 25 < masse_piece(P) < 45                                    # pas 160 g d'acier plein
    finally:
        chk.volume = vol
