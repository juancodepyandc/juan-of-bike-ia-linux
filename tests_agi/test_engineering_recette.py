"""Recette finale : échelle demandée, fonctionnement vérifié, dossier complet."""
from __future__ import annotations

import json
from pathlib import Path

import trimesh

from application import engineering_conception as ec
from application import engineering_recette as rc

BANC = json.loads((Path(__file__).resolve().parent / "fixtures" / "banc_conception.json").read_text(encoding="utf-8"))


def _cas(cid):
    return next(c for c in BANC["demandes"] if c["id"] == cid)


def _maquette(tmp_path, dims_mm):
    """Boîte glTF (mètres, comme les exports) de l'encombrement donné."""
    p = tmp_path / "assemblage.glb"
    p.write_bytes(trimesh.Scene(trimesh.creation.box(extents=[x / 1000.0 for x in dims_mm])).export(file_type="glb"))
    return str(p)


def _res(cas, tmp_path, dims_mm):
    d = ec.concevoir_projet(cas["cahier"])
    fichiers = ec.ecrire_dossier(d, tmp_path / "dossier")
    return {"conception": d, "fichiers": fichiers,
            "assemblage": {"verdict": "conforme", "controles": {"aucun choc": True},
                           "fichiers": {"assemblage": _maquette(tmp_path, dims_mm)}}}


def test_projet_a_l_echelle_et_verifie_est_pret(tmp_path):
    cas = _cas("suiveur_ligne")
    d = ec.concevoir_projet(cas["cahier"])
    dims = [x * 0.9 for x in d["cahier_des_charges"]["dimensions_max_mm"] if x] or [100, 100]
    r = rc.recette(cas["demande"], _res(cas, tmp_path, dims + [20] * (3 - len(dims))))
    assert r["verdict"] == "prêt", r["bloquants"]
    assert r["non_couvert"]          # ce que la chaîne ne fait pas encore est dit


def test_maquette_hors_echelle_refusee(tmp_path):
    cas = _cas("suiveur_ligne")
    d = ec.concevoir_projet(cas["cahier"])
    dims = [x * 1.5 for x in d["cahier_des_charges"]["dimensions_max_mm"] if x]
    r = rc.recette(cas["demande"], _res(cas, tmp_path, dims + [20] * (3 - len(dims))))
    assert r["verdict"] == "à reprendre"
    assert any("encombrement" in b for b in r["bloquants"])


def test_grandeur_de_la_demande_perdue_dans_le_cahier_refusee(tmp_path):
    cas = _cas("suiveur_ligne")
    res = _res(cas, tmp_path, [50, 50, 20])
    r = rc.recette(cas["demande"] + " Il doit peser au plus 0,123 kg.", res)
    assert any("grandeur" in b for b in r["bloquants"])


def test_recette_ecrite(tmp_path):
    cas = _cas("suiveur_ligne")
    r = rc.recette(cas["demande"], _res(cas, tmp_path, [50, 50, 20]))
    f = rc.ecrire_recette(r, tmp_path)
    assert Path(f["recette_md"]).read_text(encoding="utf-8").startswith("# Recette")


def test_les_treize_cas_du_banc_sans_maquette(tmp_path):
    """Sans mise en volume, la recette suit le verdict du dossier : prêt si conforme, à reprendre si infaisable."""
    for cas in BANC["demandes"]:
        d = ec.concevoir_projet(cas["cahier"])
        f = ec.ecrire_dossier(d, tmp_path / cas["id"])
        r = rc.recette(cas["demande"], {"conception": d, "fichiers": f})
        assert (r["verdict"] == "prêt") == (cas["attendu"] != "infaisable"), (cas["id"], r["bloquants"])


def test_organes_d_usage_dimensionnes():
    d = ec.concevoir_projet(_cas("humanoide")["cahier"])
    o = {x["organe"]: x for x in d["organes_usage"]}
    v_max = d["architecture_electrique"]["tension_bus_V"][2]
    assert o["port de charge"]["tension_fin_de_charge_V"] == v_max and o["port de charge"]["courant_A"] > 0
    assert o["mesure de la tension batterie"]["tension_adc_max_V"] <= 3.0
    assert "arrêt d'urgence" in o and "trappe d'accès batterie" in o and "port de programmation" in o
