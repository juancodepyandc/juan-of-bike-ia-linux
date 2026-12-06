"""Cartes électroniques : lois (IPC, impédance), implantation, règles, placement ; chaîne KiCad complète si présente."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from application import engineering_pcb as pcb
from application import engineering_pcb_calculs as calc

NETLIST = {
    "schema": "aurora.netlist.v1", "titre": "essai",
    "composants": [
        {"ref": "BT1", "valeur": "batterie", "role": "source d'énergie",
         "broches": [{"num": "1", "nom": "+", "type_elec": "power_out", "courant_A": 0}, {"num": "2", "nom": "-", "type_elec": "power_in", "courant_A": 0}]},
        {"ref": "U1", "valeur": "Pololu D24V22F5 (5 V 2,5 A)", "role": "régulateur",
         "broches": [{"num": "1", "nom": "VIN", "type_elec": "power_in", "courant_A": 0}, {"num": "2", "nom": "GND", "type_elec": "power_in", "courant_A": 0},
                     {"num": "3", "nom": "VOUT", "type_elec": "power_out", "courant_A": 0}]},
        {"ref": "A1", "valeur": "capteur", "role": "capteur",
         "broches": [{"num": "1", "nom": "VCC", "type_elec": "power_in", "courant_A": 0.5}, {"num": "2", "nom": "GND", "type_elec": "power_in", "courant_A": 0}]},
    ],
    "nets": [
        {"nom": "VBAT", "classe": "puissance", "tension_V": 12.0, "courant_cont_A": 1.0, "courant_crete_A": 2.0, "noeuds": [["BT1", "1"], ["U1", "1"]]},
        {"nom": "+5V", "classe": "puissance", "tension_V": 5.0, "courant_cont_A": 2.0, "courant_crete_A": 3.0, "noeuds": [["U1", "3"], ["A1", "1"]]},
        {"nom": "GND", "classe": "masse", "tension_V": 0.0, "courant_cont_A": 2.0, "courant_crete_A": 3.0,
         "noeuds": [["BT1", "2"], ["U1", "2"], ["A1", "2"]]},
    ],
}


def test_largeur_ipc_et_reciproque():
    r = calc.largeur_piste(1.0, 10.0, 1.0)
    assert 0.28 < r["largeur_mm"] < 0.33          # 1 A, 10 K, 1 oz : ≈ 12 mil (abaque IPC-2221 externe)
    assert calc.echauffement(1.0, r["section_mm2"]) == pytest.approx(10.0, rel=1e-6)
    assert calc.largeur_piste(2.0, 10.0, 2.0)["largeur_mm"] < calc.largeur_piste(2.0, 10.0, 1.0)["largeur_mm"]


def test_impedance_microruban_50_ohm():
    # empilement JLC 7628 (h = 0,2104 mm, εr 4,4) : 50 Ω vers 0,35-0,38 mm (calculateur du fabricant : ≈ 0,36 mm)
    r = calc.largeur_pour_impedance(50, 0.2104, 0.035, 4.4)
    assert 0.33 < r["largeur_mm"] < 0.40
    assert calc.impedance_microruban(r["largeur_mm"], 0.2104, 0.035, 4.4)["z0_ohm"] == pytest.approx(50, rel=1e-3)
    d = calc.largeur_pour_impedance(90, 0.2104, 0.035, 4.4, ecart_s=0.15)
    assert d["z_ohm"] == pytest.approx(90, rel=1e-3) and d["largeur_mm"] < r["largeur_mm"]


def test_isolement_et_decouplage():
    assert calc.isolement(12)["isolement_mm"] == 0.1
    assert calc.isolement(48)["isolement_mm"] == 0.6
    assert calc.isolement(600)["isolement_mm"] == pytest.approx(3.0)
    d = calc.distance_max_decouplage_esl("0402", 50, 3.3)
    assert 1.0 < d["distance_max_mm"] < 2.0
    assert calc.via_courant(0.3, 25, 10) > 1.0


def test_implantation_regles_placement():
    imp = pcb.implanter(NETLIST)
    par = {e["ref"]: e for e in imp["empreintes"]}
    assert par["U1"]["type"] == "module" and par["BT1"]["bord"] and par["A1"]["bord"]
    assert "Connector" in par["BT1"]["lib"]
    rg = pcb.regles(NETLIST, calc.EMPILEMENTS["2c_1.6_fr4"], pcb.EXIGENCES_DEFAUT)
    assert rg["classes"]["+5V"]["largeur_mm"] > rg["classes"]["VBAT"]["largeur_mm"] > rg["piste_min_mm"]
    for e in imp["empreintes"]:
        e["boite_mm"] = [8.0, 6.0]
    p = pcb.placer(imp["empreintes"], NETLIST, 40, 30, marge=0.6, poids_reseau={}, iterations=4000)
    assert p["penalite"] == pytest.approx(0.0, abs=1e-6)


def test_juge_refuse_une_piste_trop_fine():
    rg = pcb.regles(NETLIST, calc.EMPILEMENTS["2c_1.6_fr4"], pcb.EXIGENCES_DEFAUT)
    for n in NETLIST["nets"]:
        rg["classes"][n["nom"]]["tension_V"] = n["tension_V"]
    plan = {"regles": rg, "empilement": calc.EMPILEMENTS["2c_1.6_fr4"], "empreintes": [], "plans": {}}
    mes = {"drc": {"erreurs": 0, "non_connectes": 0, "exemples": []},
           "reseaux": {"+5V": {"pistes": [{"largeur_mm": 0.2, "longueur_mm": 30, "couche": 0}], "vias": 0}}}
    v = pcb.juger(plan, mes, pcb.EXIGENCES_DEFAUT)
    assert not v["conforme"]
    assert any(c["critere"].startswith("échauffement") and not c["ok"] for c in v["criteres"])


@pytest.mark.skipif(pcb.python_kicad() is None or pcb.freerouting() is None, reason="KiCad ou Freerouting absent")
def test_chaine_complete_kicad(tmp_path: Path):
    r = pcb.concevoir_carte(NETLIST, tmp_path, essais_max=4)
    assert r["conforme"], r["verdict"]
    fab = Path(r["fichiers"]["dossier_fabrication"])
    assert list(fab.glob("*.gtl")) and list(fab.glob("*.drl")) and (fab / "positions.csv").exists()
    assert Path(r["fichiers"]["archive_fabricant"]).stat().st_size > 1000
