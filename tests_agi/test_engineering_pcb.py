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


def test_empreinte_wson12_generee_depuis_le_dessin_ti(tmp_path, monkeypatch):
    from application import engineering_pcb_empreintes as ge
    monkeypatch.setenv("AURORA_EMPREINTES_GENEREES", str(tmp_path))
    r = ge.generer("Package_SON:WSON-12-1EP_3x3mm_P0.5mm")
    assert r and r["pastille_flottante"] == "13"
    g = ge.geometrie_son(ge.BOITIERS["Package_SON:WSON-12-1EP_3x3mm_P0.5mm"])["pads"]
    p = {q["num"]: q for q in g}
    # dessin DRR0012E : entraxe des rangées 2,78 mm, pas 0,5 mm, broche 1 en haut à gauche, 7 en bas à droite
    assert p["1"]["x"] == -1.39 and p["1"]["y"] == -1.25 and p["7"]["x"] == 1.39 and p["7"]["y"] == 1.25
    assert p["12"]["y"] == -1.25 and (p["13"]["w"], p["13"]["h"]) == (1.3, 2.5)
    texte = (tmp_path / "Aurora_Generees.pretty" / f"{r['empreinte']}.kicad_mod").read_text()
    assert texte.count('(pad "') == 13 + 4 and "F.CrtYd" in texte


def test_brochage_reel_teensy41():
    from application import engineering_pcb_empreintes as ge
    m = ge.module_decrit("PJRC Teensy 4.1 (i.MX RT1062, 600 MHz)")
    g = ge.geometrie_module(m, {"1": "VCC", "2": "GND", "3": "D18", "4": "A14", "5": "D0"})
    inv: dict[str, list[str]] = {}
    for pad, num in g["broches"].items():
        inv.setdefault(num, []).append(pad)
    # carte PJRC : Vin = pastille 48 (côté USB, rangée droite), 3 masses, 18 = pastille 40, A14 = broche 38, 0 = pastille 2
    assert inv["1"] == ["48"] and sorted(inv["2"], key=int) == ["1", "34", "47"]
    assert inv["3"] == ["40"] and inv["5"] == ["2"] and not g["manquantes"]
    pos = {q["num"]: q for q in g["pastilles"]}
    assert pos["38"]["x"] > 0 and pos["1"]["y"] < 0 and abs(pos["1"]["x"] - pos["48"]["x"]) == 15.24
    assert [p for p in inv["4"]] == [k for k, q in pos.items() if k == inv["4"][0]]


def test_port_d_acces_sur_le_bord_impose_par_la_pose():
    # bord « -y » de la pose (vu depuis la normale, y vers le haut) = bas de la carte dans KiCad (y vers le bas)
    emp = [{"ref": "U9", "type": "module", "bord": True, "cote_impose": pcb.COTE_DE_BORD["-y"], "boite_mm": [18.5, 61.5],
            "broches": {}},
           {"ref": "R1", "type": "bibliotheque", "bord": False, "boite_mm": [2.0, 1.0], "broches": {}}]
    p = pcb.placer(emp, {"nets": []}, 120.0, 90.0, marge=1.0, poids_reseau={}, graine=3, iterations=3000)
    x, y, ang = p["positions"]["U9"]
    assert ang == 180.0 and abs(y - (90.0 - 1.0 - 61.5 / 2)) <= 0.5 and p["penalite"] == 0


def test_decouplage_tenu_au_placement_sur_les_pastilles_reelles():
    emp = [{"ref": "U1", "type": "bibliotheque", "bord": False, "boite_mm": [3.5, 3.5], "broches": {}},
           {"ref": "C1", "type": "bibliotheque", "bord": False, "boite_mm": [2.0, 1.0], "broches": {}},
           {"ref": "R1", "type": "bibliotheque", "bord": False, "boite_mm": [2.0, 1.0], "broches": {}}]
    li = {"condensateur": "C1", "servi": "U1", "reseau": "VS", "distance_max_mm": 1.5,
          "pastilles_condensateur": [[-0.8, 0.0, 0.4]], "pastilles_servi": [[1.39, -0.25, 0.125]]}
    p = pcb.placer(emp, {"nets": []}, 60.0, 40.0, marge=0.3, poids_reseau={}, graine=5, iterations=4000, liens=[li])
    (xu, yu, au), (xc, yc, ac) = p["positions"]["U1"], p["positions"]["C1"]

    def monde(x, y, a, v):
        r = math.radians(a)
        return x + v[0] * math.cos(r) + v[1] * math.sin(r), y - v[0] * math.sin(r) + v[1] * math.cos(r)

    d = math.dist(monde(xc, yc, ac, li["pastilles_condensateur"][0]), monde(xu, yu, au, li["pastilles_servi"][0])) - 0.4 - 0.125
    assert p["penalite"] == 0 and d <= 1.5 + 0.5      # tolérance : arrondi des positions à la grille de 0,5 mm


def test_brochage_reel_pololu_d36v50():
    from application import engineering_pcb_empreintes as ge
    m = ge.module_decrit("Pololu D36V50F12 (12 V 4,5 A)")
    g = ge.geometrie_module(m, {"1": "VIN", "2": "GND", "3": "VOUT"})
    pos = {q["num"]: q for q in g["pastilles"]}
    inv: dict[str, list[str]] = {}
    for pad, num in g["broches"].items():
        inv.setdefault(num, []).append(pad)
    # dessin Pololu reg24d : puissance doublée sur les deux rangées, 4 trous de masse, rangées à 1,27 et 3,81 mm du bord
    assert len(inv["1"]) == 2 and len(inv["2"]) == 4 and len(inv["3"]) == 2 and not g["manquantes"]
    assert {round(pos[p]["y"], 2) for p in inv["1"]} == {11.43, 8.89}
    assert max(abs(q["x"]) for q in g["pastilles"]) == 6.35
