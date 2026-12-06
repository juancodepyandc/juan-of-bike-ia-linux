"""Netlist tirée du dossier de conception : tous les cas du banc sans fil en l'air, tout alimenté, tout relié."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from application import engineering_conception as ec
from application import engineering_netlist as nl

BANC = json.loads((Path(__file__).resolve().parent / "fixtures" / "banc_conception.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("cas", [c["id"] for c in BANC["demandes"]])
def test_netlist_du_banc_sans_fil_en_l_air(cas):
    d = ec.concevoir_projet(next(c for c in BANC["demandes"] if c["id"] == cas)["cahier"])
    net = nl.construire(d)
    assert all(v["ok"] for v in net["verifications"]), net["verifications"]
    # chaque réseau a au moins deux broches, et chaque broche citée existe sur son composant
    refs = {c["ref"]: set(c["broches"]) for c in net["composants"]}
    for nom, noeuds in net["reseaux"].items():
        assert len(noeuds) >= 2, nom
        assert all(b in refs[r] for r, b in noeuds), nom
    # format KiCad équilibré et netlist neutre cohérente
    k = nl.kicad(net, cas)
    assert k.count("(") == k.count(")") and '(export (version "E")' in k
    j = nl.neutre(net, d)
    assert {n["nom"] for n in j["nets"]} == set(net["reseaux"])
    assert all(n["classe"] in ("puissance", "signal", "haute_vitesse", "masse") for n in j["nets"])


def test_arbre_d_alimentation_humanoide():
    d = ec.concevoir_projet(next(c for c in BANC["demandes"] if c["id"] == "humanoide")["cahier"])
    net = nl.construire(d)
    noms = {c["ref"]: c for c in net["composants"]}
    # 24 actionneurs CAN, chacun sur un bus CAN, alimentés par le bus batterie
    can = [c for c in net["composants"] if c["ref"].startswith("M")]
    assert len(can) == 24
    for c in can:
        assert any((c["ref"], "CANH") in v for k, v in net["reseaux"].items() if k.startswith("CAN"))
        assert (c["ref"], "VCC") in net["reseaux"]["VBUS"]
    # la masse relie tout ce qui est alimenté
    assert all((r, "GND") in net["reseaux"]["GND"] for r, c in noms.items() if "GND" in c["broches"])


def test_dossier_ecrit_la_netlist(tmp_path):
    d = ec.concevoir_projet(next(c for c in BANC["demandes"] if c["id"] == "robot_livreur")["cahier"])
    f = ec.ecrire_dossier(d, tmp_path)
    assert Path(f["netlist_kicad"]).read_text(encoding="utf-8").startswith("(export")
    assert json.loads(Path(f["netlist"]).read_text(encoding="utf-8"))["schema"] == "aurora.netlist.v1"
    assert any(v["sous_systeme"] == "netlist" for v in d["verifications"])


def test_protections_dimensionnees_par_leur_loi():
    """Fusible à la tension du bus, coupure électronique, écrêtage, découplage et arrêt d'urgence, dans la netlist."""
    d = ec.concevoir_projet(next(c for c in BANC["demandes"] if c["id"] == "humanoide")["cahier"])
    a = d["architecture_electrique"]
    v_max = a["tension_bus_V"][2]
    # 42 V : un fusible automobile (32 V) ne coupe pas l'arc ; le calibre couvre 0,7 × la crête
    assert a["protection"]["tension_assignee_V"] >= v_max
    assert a["protection"]["fusible_A"] >= 0.7 * a["courant_crete_A"]
    p = {x["fonction"]: x for x in a["protections"]}
    assert p["écrêtage du bus"]["vwm_V"] >= v_max
    assert p["découplage du bus"]["capacite_uF"] >= p["découplage du bus"]["besoin_uF"] > 0
    assert p["anti-inversion et coupure"]["echauffement_K"] <= 50
    assert "arrêt d'urgence" in p
    net = nl.construire(d)
    roles = [c["role"] for c in net["composants"]]
    assert "arrêt d'urgence" in roles and "écrêtage du bus" in roles and roles.count("MOSFET de coupure") >= 1
    # l'arrêt d'urgence est en série avec EN : ouvert, EN ne voit plus la batterie
    es = next(c for c in net["composants"] if c["role"] == "arrêt d'urgence")
    assert (es["ref"], "2") in net["reseaux"]["EN"]


def test_un_engin_volant_se_desarme_au_lieu_de_couper_en_vol():
    d = ec.concevoir_projet(next(c for c in BANC["demandes"] if c["id"] == "drone_course")["cahier"])
    p = {x["fonction"]: x for x in d["architecture_electrique"]["protections"]}
    assert "arrêt d'urgence" not in p and "désarmement" in p["arrêt"]["ref"]
    # le découplage d'un pilote de propulsion se compte en millifarads (≈ 1000 µF sur un 4S de course)
    assert p["découplage du bus"]["capacite_uF"] >= 470


def test_les_lignes_spi_restent_des_signaux():
    d = ec.concevoir_projet(next(c for c in BANC["demandes"] if c["id"] == "humanoide")["cahier"])
    j = nl.neutre(nl.construire(d), d)
    spi = [n for n in j["nets"] if "MISO" in n["nom"] or "MOSI" in n["nom"]]
    assert spi and all(n["classe"] == "signal" for n in spi)


def test_empreintes_et_decouplage_dans_la_netlist_neutre():
    d = ec.concevoir_projet(next(c for c in BANC["demandes"] if c["id"] == "humanoide")["cahier"])
    j = nl.neutre(nl.construire(d), d)
    par_role = {}
    for c in j["composants"]:
        par_role.setdefault(c["role"], []).append(c)
    assert par_role["écrêtage du bus"][0]["empreinte"] == "Diode_SMD:D_SMB"
    assert all(q.get("empreinte") for q in par_role["MOSFET de coupure"])
    # les condensateurs du bus se partagent les actionneurs à découpler, sans en oublier
    servis = [r for c in par_role["découplage du bus"] for r in c["decouple"]]
    assert len(servis) == len(set(servis)) >= 24


def test_controleur_lm7480_broches_de_la_fiche():
    d = ec.concevoir_projet(next(c for c in BANC["demandes"] if c["id"] == "humanoide")["cahier"])
    j = nl.neutre(nl.construire(d), d)
    u = next(c for c in j["composants"] if c["role"] == "anti-inversion et coupure")
    num = {b["nom"]: b["num"] for b in u["broches"]}
    assert num["DGATE"] == "1" and num["VS"] == "10" and num["C"] == "12" and len(num) == 12
    # fiche TI, tableau 6-1 : VSNS et SW inutilisés sont reliés ensemble à VS ; 100 nF entre VS et GND
    nets = {n["nom"]: n for n in j["nets"]}
    vs = next(n for n in nets.values() if [u["ref"], "10"] in n["noeuds"])
    assert [u["ref"], "3"] in vs["noeuds"] and [u["ref"], "4"] in vs["noeuds"]
    assert not [b for b in u["broches"] if b["type_elec"] == "no_connect"]
    assert any(c["role"].startswith("découplage de VS") and c.get("decouple") == [u["ref"]] for c in j["composants"])
    assert u["empreinte"].startswith("Package_SON:WSON-12")
    # VS alimenté et CAP sur sa pompe de charge
    nets = {n["nom"]: n for n in j["nets"]}
    assert [u["ref"], "11"] in nets["LM_CAP"]["noeuds"]
