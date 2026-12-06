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



def test_parametre_egare_replace_sans_boucle_de_refus():
    """Lu au banc avec le modèle local (06/12) : les paramètres d'autres fonctions, souvent à 0, faisaient refuser le
    cahier quatre fois de suite. Ils sont maintenant retirés (vides), portés au premier niveau ou déplacés vers
    l'unique fonction qui les porte."""
    brut = {"projet": True, "titre": "x", "besoin": "x", "hypotheses": [], "autonomie_min": None, "commande": None,
            "fonctions": [
                {"id": "rouler", "type": "roulage", "description": "", "parametres": {
                    "vitesse_max_m_s": 1.0, "charge_kg": 3, "quantite": 0, "nombre_axes": 0, "portee_mm": 0, "debit_l_min": 0}},
                {"id": "bras", "type": "articulation", "description": "", "parametres": {
                    "nombre_axes": 4, "vitesse_marche_m_s": 1.0, "hauteur_marche_mm": 180}},
                {"id": "jambes", "type": "locomotion_pattes", "description": "", "parametres": {"nombre_pattes": 2}}]}
    cdc, _ = ec.normaliser_cahier(brut)
    assert "autonomie_min" not in cdc and "commande" not in cdc          # null : laissé aux valeurs par défaut
    rouler, bras, jambes = cdc["fonctions"]
    assert rouler["parametres"] == {"vitesse_max_m_s": 1.0} and cdc["charge_utile_kg"] == 3
    assert bras["parametres"] == {"nombre_axes": 4}
    assert jambes["parametres"]["vitesse_marche_m_s"] == 1.0 and jambes["parametres"]["hauteur_marche_mm"] == 180


def test_schema_impose_une_fonction_ne_porte_que_ses_parametres():
    jsonschema = pytest.importorskip("jsonschema")
    bon = {"projet": True, "titre": "x", "besoin": "x", "hypotheses": [], **{k: None for k in ec.CHAMPS_PREMIER_NIVEAU},
           "fonctions": [{"id": "r", "type": "roulage", "description": "", "citation": "roule",
                          "parametres": {"vitesse_max_m_s": 1.0}}]}
    jsonschema.validate(bon, ec.SCHEMA_JSON)
    egare = json.loads(json.dumps(bon))
    egare["fonctions"][0]["parametres"]["charge_kg"] = 3
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(egare, ec.SCHEMA_JSON)
    sans_premier_niveau = {k: v for k, v in bon.items() if k != "autonomie_min"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(sans_premier_niveau, ec.SCHEMA_JSON)


def test_limites_inventees_retirees_et_grandeurs_portees_depuis_la_demande():
    """drone_photo au banc : le modèle avait inventé un diamètre d'hélice maximal et une poussée/poids, la conception
    devenait infaisable. quadrupede : 8 kg et 90 minutes n'étaient écrits dans aucun champ en quatre tours."""
    demande = "Drone de photographie aérienne qui emporte un appareil de 300 g pendant 20 minutes, télécommandé."
    cdc = {"projet": True, "titre": "x", "besoin": "x", "hypotheses": [], "charge_utile_kg": 0.3, "autonomie_min": 20,
           "fonctions": [{"id": "vol", "type": "vol_multirotor", "description": "",
                          "parametres": {"diametre_helice_max_pouces": 6, "poussee_poids_min": 1.5}}]}
    ec.ajuster_a_la_demande(demande, cdc)
    assert cdc["fonctions"][0]["parametres"] == {}
    course = "Drone de course 5 pouces, rapport poussée/poids d'au moins 8, 4 minutes de vol."
    cdc = {"projet": True, "titre": "x", "besoin": "x", "hypotheses": [], "autonomie_min": 4,
           "fonctions": [{"id": "vol", "type": "vol_multirotor", "description": "",
                          "parametres": {"diametre_helice_max_pouces": 5, "poussee_poids_min": 8, "nombre_rotors": 4}}]}
    ec.ajuster_a_la_demande(course, cdc)
    assert cdc["fonctions"][0]["parametres"] == {"diametre_helice_max_pouces": 5, "poussee_poids_min": 8}
    quad = ("Robot quadrupède d'inspection en extérieur, dos à 50 cm du sol, qui trotte à 1,2 m/s en portant 8 kg de "
            "capteurs, cartographie son environnement et tient 90 minutes.")
    cdc = {"projet": True, "titre": "x", "besoin": "x", "hypotheses": [], "fonctions": [
        {"id": "pattes", "type": "locomotion_pattes", "description": "",
         "parametres": {"nombre_pattes": 4, "hauteur_mm": 500, "vitesse_marche_m_s": 1.2}}]}
    ec.ajuster_a_la_demande(quad, cdc)
    assert cdc["charge_utile_kg"] == 8 and cdc["autonomie_min"] == 90
    assert not ec.verifier_cahier_fidele(quad, cdc)
    petit = "Drone de 250 g maximum qui vole 2 heures."
    cdc = {"projet": True, "titre": "x", "besoin": "x", "hypotheses": [], "autonomie_min": 120,
           "fonctions": [{"id": "vol", "type": "vol_multirotor", "description": "", "parametres": {}}]}
    ec.ajuster_a_la_demande(petit, cdc)
    assert cdc["masse_max_kg"] == 0.25 and "charge_utile_kg" not in cdc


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
    rouler = next(x for x in oublie["fonctions"] if x["type"] == "roulage")
    del rouler["parametres"]["vitesse_max_m_s"]
    reponses = [json.dumps(oublie), json.dumps(cas["cahier"])]
    vus = []

    def interroger(messages):
        vus.append(messages[-1]["content"])
        return reponses.pop(0)
    journal = []
    r = ec.lire_cahier_des_charges(cas["demande"], interroger=interroger, journal=journal)
    assert r["ok"] and r["tours"] == 2 and r["conception"]["conforme"]
    assert "1 m/s" in vus[1] and "vitesse_max_m_s = 1" in vus[1]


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
    # la lecture libre du modèle dessine une structure de 570 g (un châssis 5" réel pèse ~120 g) : tout le reste tient,
    # mais le vol est refusé contre le rapport 8 exigé par la demande (et non plus contre la règle générale 2:1)
    assert all(c["ok"] for k, c in calc["controles"].items() if k != "vol"), pipe.ecarts_de_conception(calc)
    vol = calc["controles"]["vol"]
    assert vol["seuils"]["poussee_poids_min"] == 8.0 and 2.0 < vol["poussee_poids"] < 8.0 and "poussee_poids" in vol["defauts"]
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


# --------------------------------------------------------------------------- robots à pattes

def _cas(cid):
    return next(c for c in BANC["demandes"] if c["id"] == cid)


def test_humanoide_couples_et_structure_physiques():
    d = ec.concevoir_projet(_cas("humanoide")["cahier"])
    assert d["conforme"]
    j = next(s for s in d["sous_systemes"] if s["id"] == "jambes")
    M = d["masse_dimensionnement_g"] / 1000.0
    l = j["segments"]["longueur_mm"] / 1000.0
    # montée d'une marche : le genou porte 1,2 m g l sin(θ/2) ; aucun cas n'est sous l'appui statique m g l sin(θ0/2)
    genou = next(c for c in j["composants"] if c["articulation"] == "genou")
    assert genou["couple_crete_requis_Nm"] >= M * dim.G * l * math.sin(math.radians(35) / 2)
    act = next(a for a in dim.candidats_actionneurs(48.0) if a["ref"] == genou["ref"])
    assert act["couple_crete_Nm"] >= 1.2 * genou["couple_crete_requis_Nm"]
    assert j["segments"]["cuisse"]["contrainte_MPa"] <= dim.ALU_6061["limite_MPa"] / 2.5 + 1e-6
    assert j["nombre_actionneurs"] == 12
    # masse : la conception tient sa propre masse
    assert d["bouclage_masse_g"][-1] <= d["masse_dimensionnement_g"] * 1.01


def test_bus_can_dimensionnes_et_vision_separee():
    d = ec.concevoir_projet(_cas("humanoide")["cahier"])
    cmd = next(s for s in d["sous_systemes"] if s["id"] == "commande")
    noeuds = sum(c["quantite"] for s in d["sous_systemes"] for c in s["consommateurs"] if (c.get("signaux") or {}).get("can"))
    assert cmd["bus_can"] == math.ceil(noeuds * 260 * ec.F_COMMANDE_CAN / 0.7e6)
    assert not cmd["microcontroleur"].get("vision") and cmd["calculateur_vision"].get("vision")
    lignes = [t for t in cmd["brochage"]["table"] if t["usage"].startswith("bus CAN")]
    assert len(lignes) == cmd["bus_can"] and not cmd["brochage"]["manques"]
    broches = [b for t in cmd["brochage"]["table"] for b in t["broches"] if not b.startswith("PCA")]
    assert len(broches) == len(set(broches))


def test_marche_trop_haute_ou_trop_rapide_refusee_avec_ses_chiffres():
    base = {"nombre_pattes": 2, "hauteur_mm": 1000, "vitesse_marche_m_s": 0.5}
    trop_haut = dim.dimensionner_locomotion_pattes({**base, "hauteur_marche_mm": 900}, 20000, 48.0)
    assert not trop_haut["faisable"] and "900" in trop_haut["ecart"]
    trop_vite = dim.dimensionner_locomotion_pattes({**base, "vitesse_marche_m_s": 3.0}, 20000, 48.0)
    assert not next(v for v in trop_vite["verifications"] if v["critere"].startswith("Froude"))["ok"]


def test_actionneur_le_plus_leger_qui_tient_tout():
    cands = dim.candidats_actionneurs(48.0)
    a = dim.choisir_actionneur(30.0, 10.0, 120.0, 60.0, cands)
    assert a["couple_crete_Nm"] >= 36.0 and a["couple_continu_Nm"] >= 10.0
    plus_legers = [c for c in cands if c["masse_g"] < a["masse_g"]]
    assert all(c["couple_crete_Nm"] < 36.0 or c["couple_continu_Nm"] < 10.0 or 0.8 * c["vitesse_vide_deg_s"] < 120.0
               or c["vitesse_nominale_deg_s"] < 60.0 for c in plus_legers)


# --------------------------------------------------------------------------- exploration de concepts

def test_exploration_compare_les_architectures_par_le_calcul():
    r = ec.explorer_concepts(_cas("drone_photo")["cahier"])
    ids = [v["id"] for v in r["variantes"]]
    assert any("nombre_rotors = 6" in i for i in ids) and any("nombre_rotors = 8" in i for i in ids)
    ok = [v for v in r["variantes"] if v["conforme"] and not v["changement_de_principe"]]
    rec = next(v for v in r["variantes"] if v["id"] == r["recommandee"])
    assert rec["conforme"] and r["recommandee"] in r["front_pareto"]
    assert not any(ec._domine(v, rec) for v in ok if v is not rec)     # la recommandée n'est dominée par aucune autre


def test_changement_de_principe_propose_jamais_impose():
    r = ec.explorer_concepts(_cas("quadrupede")["cahier"])
    rec = next(v for v in r["variantes"] if v["id"] == r["recommandee"])
    assert not rec["changement_de_principe"]                            # le quadrupède demandé reste un quadrupède
    for p in r["propositions_innovantes"]:                              # une proposition fait mieux, chiffres à l'appui
        v = next(x for x in r["variantes"] if x["id"] == p["id"])
        assert v["changement_de_principe"] and ec._domine(v, rec) and "%" in p["gain"]


def test_bipede_sans_cheville_refuse():
    ss = dim.dimensionner_locomotion_pattes({"nombre_pattes": 2, "hauteur_mm": 1200, "articulations_par_patte": 3}, 25000, 48.0)
    assert not ss["faisable"] and "cheville" in ss["ecart"]


def test_cartes_temps_reel_reparties_quand_les_bus_can_debordent():
    cdc = json.loads(json.dumps(_cas("quadrupede")["cahier"]))
    cdc["fonctions"][0]["parametres"].update({"nombre_pattes": 6, "articulations_par_patte": 5})     # 30 actionneurs CAN
    d = ec.concevoir_projet(cdc)
    cmd = next(s for s in d["sous_systemes"] if s["id"] == "commande")
    assert cmd["faisable"], cmd.get("ecart")
    noeuds = sum(c["quantite"] for s in d["sous_systemes"] for c in s["consommateurs"] if (c.get("signaux") or {}).get("can"))
    assert noeuds >= 18 and cmd["bus_can"] == math.ceil(noeuds * 260 * ec.F_COMMANDE_CAN / 0.7e6)
    assert d["conforme"], d["ecarts"]
    par_carte = math.ceil(cmd["bus_can"] / cmd["microcontroleurs_temps_reel"])
    assert cmd["microcontroleurs_temps_reel"] >= 2 and par_carte <= cmd["microcontroleur"].get("can", 0) + ec.CAN_SPI_MAX


@pytest.mark.parametrize("cas", BANC["demandes"], ids=[c["id"] for c in BANC["demandes"]])
def test_choix_laisses_au_dimensionnement_gardent_le_bon_verdict(cas):
    """Les choix que la demande ne dit pas (roues motrices, rotors, articulations par patte) retirés du cahier de
    référence : le dimensionnement les fait lui-même et rend le même verdict."""
    cdc, _ = ec.normaliser_cahier(json.loads(json.dumps(cas["cahier"])))
    ec.ajuster_a_la_demande(cas["demande"], cdc)
    assert not ec.verifier_cahier_fidele(cas["demande"], cdc)
    assert ec.concevoir_projet(cdc)["conforme"] == (cas["attendu"] == "conforme")


def test_fonction_ajoutee_qui_empeche_le_projet_devient_une_option():
    """drone_photo au banc n°2 : le modèle ajoute de lui-même un cardan 3 axes (articulation) ; le drone ne tenait plus
    20 min. L'ajout non demandé est retiré et rendu en option chiffrée ; ce qui est demandé reste conforme."""
    cas = next(c for c in BANC["demandes"] if c["id"] == "drone_photo")
    cdc = json.loads(json.dumps(cas["cahier"]))
    for f in cdc["fonctions"]:
        f["citation"] = "Drone de photographie aérienne"
    cdc["fonctions"].append({"id": "cardan", "type": "articulation", "description": "stabilisateur 3 axes", "citation": "",
                             "parametres": {"nombre_axes": 3, "charge_kg": 2.5, "vitesse_deg_s": 120, "precision_mm": 0.5}})
    cdc, _ = ec.normaliser_cahier(cdc)
    d = ec.concevoir_projet(cdc)
    assert not d["conforme"]
    assert [f["id"] for f in ec.fonctions_non_demandees(cas["demande"], cdc)] == ["cardan"]
    cdc2, d2 = ec.sans_ajouts_qui_empechent(cas["demande"], cdc, d)
    assert d2["conforme"] and [o["fonction"] for o in d2["options_non_retenues"]] == ["cardan"]
    assert all(f["id"] != "cardan" for f in cdc2["fonctions"])


def test_humanoide_lu_par_le_modele_reste_faisable():
    """Banc n°3 : le modèle écrit 5 kg par bras (« porte 5 kg avec ses deux bras ») et 6 axes ; le genou demandait
    151 N·m de crête à 270°/s. La charge est partagée entre les bras, et un étage 4:1 (courroie crantée) existe."""
    cas = next(c for c in BANC["demandes"] if c["id"] == "humanoide")
    cdc = json.loads(json.dumps(cas["cahier"]))
    bras = next(f for f in cdc["fonctions"] if f["type"] == "articulation")
    bras["parametres"].update({"charge_kg": 5, "nombre_axes": 6})
    cdc, _ = ec.normaliser_cahier(cdc)
    ec.ajuster_a_la_demande(cas["demande"], cdc)
    assert bras["id"] and next(f for f in cdc["fonctions"] if f["type"] == "articulation")["parametres"]["charge_kg"] == 2.5
    assert ec.concevoir_projet(cdc)["conforme"]
    chacun = "Robot qui porte 5 kg avec chaque bras."
    cdc = {"projet": True, "titre": "x", "besoin": "x", "hypotheses": [], "charge_utile_kg": 5, "fonctions": [
        {"id": "b", "type": "articulation", "description": "", "parametres": {"charge_kg": 5, "quantite": 2}}]}
    ec.ajuster_a_la_demande(chacun, cdc)
    assert cdc["fonctions"][0]["parametres"]["charge_kg"] == 5


def test_cote_nulle_de_l_enveloppe_n_est_pas_une_limite():
    """« 15 × 15 cm » ne fixe pas la hauteur : une cote 0 écrite par le modèle ne doit pas rendre l'enveloppe nulle."""
    base = {"fonctions": [{"type": "roulage", "parametres": {"vitesse_max_m_s": 0.3}}]}
    cdc, _ = ec.normaliser_cahier({**base, "dimensions_max_mm": [150, 150, 0]})
    assert cdc["dimensions_max_mm"] == [150.0, 150.0]
    assert any("non fixée" in h for h in cdc["hypotheses"])
    cdc, _ = ec.normaliser_cahier({**base, "dimensions_max_mm": [150, 0, 80]})
    assert "dimensions_max_mm" not in cdc
    cdc, _ = ec.normaliser_cahier({**base, "dimensions_max_mm": [150, 150, 80]})
    assert cdc["dimensions_max_mm"] == [150.0, 150.0, 80.0]
    d = ec.concevoir_projet({**base, "dimensions_max_mm": [150, 150, 0]})
    assert not any("enveloppe permise" in v["critere"] for v in d["verifications"])


def test_rail_bas_tire_en_cascade_quand_le_bus_est_trop_haut():
    """Batterie 10S (42 V pleine charge) : aucun régulateur 3,3 V n'accepte cette entrée ; le 3,3 V est tiré du rail 5 V
    (étage en cascade) au lieu de rendre le projet infaisable, et le rail 5 V porte la consommation de l'étage aval."""
    source = {"ref": "LiPo 10S essai", "tension_nominale_V": 37.0, "tension_min_V": 32.0, "tension_max_V": 42.0,
              "type": "batterie", "courant_max_A": 400.0}

    def charge(nom, v, i):
        return {"nom": nom, "quantite": 1, "tension_V": [0.95 * v, 1.05 * v], "courant_moyen_A": i, "courant_crete_A": i,
                "signaux": {}, "pilote": None, "rail": None, "tension_nominale_V": v}
    conso = [charge("capteur 3,3 V", 3.3, 0.25), charge("calculateur 5 V", 5.0, 2.0)]
    arch = ec.architecture_electrique({}, conso, source, {}, 0.3)
    assert not arch["ecarts"], arch["ecarts"]
    r33 = next(r for r in arch["rails"] if r["tension_V"] == 3.3)
    assert "rail 5V" in r33["source"]
    r5 = next(r for r in arch["rails"] if r["tension_V"] == 5.0)
    assert any("rail 3.3V" in c for c in r5["charges"]) and r5["courant_A"] > 2.0


def test_spi_des_mcp2515_sur_les_broches_materielles():
    """Le MCP2515 se branche sur le SPI matériel de la carte (SCK, MOSI, MISO), jamais sur des GPIO quelconques."""
    assert sum(1 for m in cat.MICROCONTROLEURS if m.get("spi")) >= 5
    for mcu in cat.MICROCONTROLEURS:
        if not mcu.get("spi"):
            continue
        conso = [{"nom": "servo CAN", "quantite": 4, "signaux": {"can": 1}}]
        b = ec.attribuer_broches(mcu, conso, ["can_spi"])
        spi = [t for t in b["table"] if t["usage"].startswith("SPI")]
        assert spi and spi[0]["broches"] == list(mcu["spi"]), mcu["ref"]
        autres = [x for t in b["table"] if not t["usage"].startswith("SPI") for x in t["broches"]]
        assert not set(autres) & set(mcu["spi"]), mcu["ref"]


def test_tube_de_patte_statique_fatigue_et_raideur():
    """Le tube tient les trois critères : Re/2,5 en statique, Goodman ≥ 1,5 (0 → crête à chaque pas), flèche ≤ 1 % L."""
    for M, L in ((20.0, 0.15), (60.0, 0.40), (150.0, 0.43), (400.0, 0.5)):
        t = dim.tube_flexion(M, L)
        assert t["contrainte_MPa"] <= dim.ALU_6061["limite_MPa"] / 2.5 + 1e-6
        assert t["coef_fatigue"] >= dim.COEF_FATIGUE - 1e-6
        assert t["fleche_mm"] <= dim.FLECHE_MAX * L * 1000 + 1e-6
        assert t["critere"] in ("statique", "fatigue", "raideur", "minimum")
    # un segment long et peu chargé est dimensionné par sa raideur, un segment court et très chargé par la fatigue
    assert dim.tube_flexion(60.0, 0.40)["critere"] == "raideur"
    assert dim.tube_flexion(400.0, 0.15)["critere"] in ("fatigue", "statique")


def test_profile_des_segments_de_bras_contrainte_fatigue_et_fleche():
    import application.engineering_dimensionnement as dm
    leger = dm.dimensionner_articulation({"nombre_axes": 4, "portee_mm": 300, "charge_kg": 0.2, "precision_mm": 1})
    assert leger["profile"]["tient"] and leger["masse_lineique_g_mm"] == 0.25        # l'hypothèse suffit
    precis = dm.dimensionner_articulation({"nombre_axes": 6, "portee_mm": 800, "charge_kg": 3, "precision_mm": 0.5})
    prof = precis["profile"]
    assert prof["tient"] and prof["fleche_bout_mm"] <= 0.5                             # flèche tenue dans la précision
    assert precis["masse_lineique_g_mm"] >= prof["masse_lineique_g_mm"] > 0.25          # masse relevée et bouclée
    assert all(v["ok"] for v in precis["verifications"])
    assert any("relevée" in h for h in precis["hypotheses"])
