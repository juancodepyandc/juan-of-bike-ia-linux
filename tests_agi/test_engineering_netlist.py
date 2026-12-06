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
