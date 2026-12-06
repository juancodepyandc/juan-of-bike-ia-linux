"""Validation dynamique d'un robot bipède conçu par engineering_conception (MuJoCo).

- le modèle multicorps reprend la masse du dossier et les actionneurs choisis ;
- le filtre dynamique réduit l'écart entre le ZMP du corps entier et le ZMP prévu ;
- l'humanoïde du banc marche à sa vitesse de conception avec SES actionneurs, sans chute, à la vitesse demandée ;
- un actionneur de genou sous-dimensionné fait tomber le robot, et le remède chiffre le couple qui manque ;
- le bilan thermique et énergétique est plausible (coût de transport d'un humanoïde, échauffement des genoux).
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))
sys.path.insert(0, str(RACINE / "tests_agi"))

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
mujoco = pytest.importorskip("mujoco")

from application import engineering_conception as ec  # noqa: E402
from application import engineering_dimensionnement as dim  # noqa: E402
from application import engineering_dynamique as dy  # noqa: E402
from test_engineering_conception import _cas  # noqa: E402


@pytest.fixture(scope="module")
def dossier():
    return ec.concevoir_projet(_cas("humanoide")["cahier"])


@pytest.fixture(scope="module")
def jambes(dossier):
    return next(s for s in dossier["sous_systemes"] if s["fonction"] == "locomotion_pattes")


def _modele(dossier, ss):
    return dy.modele_bipede(ss, dossier["masse_totale_g"], 1.7)


def test_modele_reprend_masse_et_actionneurs(dossier, jambes):
    m = _modele(dossier, jambes)
    model = mujoco.MjModel.from_xml_string(m["xml"])
    assert abs(float(sum(model.body_mass)) - dossier["masse_totale_g"] / 1000.0) < 0.02 * m["masse_kg"]
    assert model.nu == 12
    genou = next(c for c in jambes["composants"] if c.get("articulation") == "genou")
    assert m["actionneurs"]["genou"]["ref"] == genou["ref"]


def test_marche_a_la_vitesse_de_conception(dossier):
    r = dy.valider_bipede(dossier)
    mr = r["marche_reelle"]
    assert not mr["chute"], r["ecarts"]
    assert r["vitesse_validee_m_s"] == r["vitesse_m_s"]
    # vitesse mesurée sur le bassin en régime établi : celle demandée à 5 % près
    assert abs(mr["vitesse_moyenne_m_s"] - r["vitesse_m_s"]) <= 0.05 * r["vitesse_m_s"]
    # le filtre dynamique réduit l'écart de ZMP du corps entier d'au moins moitié
    e = mr["ecart_zmp_multicorps_mm"]
    assert e[-1] <= 0.5 * e[0]
    b = r["bilan"]
    # coût de transport d'un humanoïde à actionneurs électriques : entre la marche humaine (≈ 0,2) et 5
    assert 0.2 <= b["cout_de_transport"] <= 5.0
    assert b["puissance_mecanique_W"] > 0 and b["pertes_joule_W"] > 0
    for nom, t in b["thermique"].items():
        assert t["echauffement_relatif"] == pytest.approx((t["couple_efficace_Nm"] / t["couple_continu_Nm"]) ** 2, rel=0.02)
    # le genou porte le plus gros couple efficace de la jambe en appui fléchi
    eff = {k[:-2]: t["couple_efficace_Nm"] for k, t in b["thermique"].items() if k.endswith("_g")}
    assert max(eff, key=eff.get) == "genou"


def test_genou_sous_dimensionne_tombe_avec_remede(dossier, jambes, monkeypatch):
    d = copy.deepcopy(dossier)
    ss = next(s for s in d["sous_systemes"] if s["fonction"] == "locomotion_pattes")
    faible = next(a for a in dim.candidats_actionneurs(48.0)
                  if a["famille"] == "robotique" and 40.0 <= a["couple_crete_Nm"] <= 60.0)
    for c in ss["composants"]:
        if c.get("articulation") == "genou":
            c["ref"] = faible["ref"]
    monkeypatch.setattr(dy, "ITERATIONS_RECHERCHE_VITESSE", 2)
    r = dy.valider_bipede(d)
    assert r["marche_reelle"]["chute"]
    assert not r["ok"]
    assert r["vitesse_validee_m_s"] < r["vitesse_m_s"]
    # la marche aux couples illimités tient : l'écart nomme le genou et le remède chiffre un couple supérieur
    assert not r["marche_ideale"]["chute"]
    rem = " ".join(r["remedes"])
    assert "genou" in rem
    import re
    besoin = float(re.search(r"genou un actionneur d'au moins (\d+) N·m", rem).group(1))
    assert besoin > faible["couple_crete_Nm"]


def test_dossier_complete_par_la_dynamique(dossier, tmp_path):
    d = copy.deepcopy(dossier)
    r = dy.appliquer_au_dossier(d)
    assert r is not None
    crit = [v["critere"] for v in d["verifications"]]
    assert "marche simulée sans chute à la vitesse demandée (m/s)" in crit
    assert d["conforme"] == (dossier["conforme"] and r["ok"] and all(v["ok"] for v in d["verifications"]))
    f = ec.ecrire_dossier({**d, "resume": ec.resume(d)}, tmp_path)
    assert Path(f["mujoco"]).exists() and Path(f["marche"]).exists()
    mujoco.MjModel.from_xml_path(f["mujoco"])
    assert "Marche simulée (MuJoCo)" in Path(f["md"]).read_text(encoding="utf-8")


def test_sans_bipede_rien(monkeypatch):
    # un quadrupède et un drone n'ont pas de bipède : pas de simulation de marche bipède
    for cid in ("quadrupede", "drone_photo"):
        assert dy.valider_bipede(ec.concevoir_projet(_cas(cid)["cahier"])) is None


def test_desactivable_pour_les_bancs(dossier, monkeypatch):
    monkeypatch.setenv("AURORA_SANS_DYNAMIQUE", "1")
    assert dy.appliquer_au_dossier(copy.deepcopy(dossier)) is None
