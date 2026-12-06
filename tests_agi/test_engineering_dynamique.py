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
        assert t["echauffement_relatif"] == pytest.approx((t["couple_efficace_Nm"] / t["couple_continu_Nm"]) ** 2, rel=0.02, abs=1e-3)
    # les articulations du plan sagittal (hanche, genou, cheville en tangage) portent les plus gros couples efficaces
    # de la jambe, comme dans la marche humaine (Winter) ; roulis et lacet bien moins
    eff = {k[:-2]: t["couple_efficace_Nm"] for k, t in b["thermique"].items() if k.endswith("_g") and not k.startswith("bras")}
    assert min(eff[k] for k in ("hanche_tangage", "genou", "cheville_tangage")) > max(
        eff[k] for k in ("hanche_lacet", "hanche_roulis", "cheville_roulis"))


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


def test_dossier_complete_par_la_dynamique(dossier, tmp_path, monkeypatch):
    monkeypatch.setenv("AURORA_SANS_FILM", "1")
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


def test_rebouclage_rend_l_humanoide_conforme(dossier, monkeypatch):
    # première conception : l'autonomie simulée manque (pertes au rendement nominal, le majorant d'avant les constantes
    # moteur publiées) ; le redimensionnement sur les mesures de marche (coût de transport, couples efficaces) change la
    # batterie et rend le dossier conforme, sans hypothèse propre au robot
    # (les bras étant simulés, leur maintien ne compte plus au forfait du dimensionnement : le rendement nominal pris
    # pour majorant est abaissé à 70 % pour que la première batterie manque encore)
    monkeypatch.setattr(dy, "PERTES_PAR_KM", False)
    monkeypatch.setattr(dy, "RENDEMENT_ACTIONNEUR_NOMINAL", 0.70)
    d = dy.reboucler(copy.deepcopy(dossier))
    h = d["rebouclage_dynamique"]
    assert not h[0]["conforme"] and h[-1]["conforme"]
    assert d["conforme"] and d["dynamique"]["ok"]
    assert h[-1]["batterie"] != h[0]["batterie"]
    assert h[-1]["autonomie_marche_min"] >= d["cahier_des_charges"]["autonomie_min"]
    assert any("mesuré en marche simulée" in x for x in d["hypotheses"])


def test_film_de_la_marche(dossier, jambes, tmp_path):
    m = _modele(dossier, jambes)
    sim = dy.simuler_marche(m, 0.5, 0.5, n_pas=2, images_par_s=10)
    f = dy.filmer(m, sim["_images_qpos"], tmp_path / "marche.mp4", 10, taille=(320, 180))
    assert f["images"] == len(sim["_images_qpos"]) > 10
    from PIL import Image
    planche = np.asarray(Image.open(f["planche"]))
    assert planche.shape[:2] == (180, 640) and planche.std() > 5      # une image, pas un aplat


def test_pertes_moteur_par_constante_publiee(dossier):
    # pertes cuivre (τ/Km)² des actionneurs du catalogue, pertes de réducteur au rendement par étage : la première
    # conception de l'humanoïde tient alors l'autonomie demandée sans redimensionnement
    d = dy.reboucler(copy.deepcopy(dossier))
    b = d["dynamique"]["bilan"]
    assert d["conforme"] and len(d["rebouclage_dynamique"]) == 1
    assert b["origine_pertes"] == ["constante moteur publiée"] and b["pertes_reducteurs_W"] > 0


def test_deroule_du_pied_baisse_le_cout_de_transport(dossier, monkeypatch):
    # attaque par le talon, centre de pression du talon vers les métatarses, décollage sur la pointe : la marche tient
    # et coûte moins d'énergie qu'à pied plat (humanoïde du banc : coût de transport 0,85 → 0,76)
    monkeypatch.setattr(dy, "DEROULE_PIED", False)
    plat = dy.valider_bipede(dossier)
    monkeypatch.setattr(dy, "DEROULE_PIED", True)
    deroule = dy.valider_bipede(dossier)
    assert deroule["ok"] and not deroule["marche_reelle"]["chute"]
    assert deroule["bilan"]["cout_de_transport"] < 0.95 * plat["bilan"]["cout_de_transport"]
    sim = dy.plan_de_marche(dy.modele_bipede(next(s for s in dossier["sous_systemes"] if s["fonction"] == "locomotion_pattes"),
                                             dossier["masse_totale_g"], 1.7), 0.8, 0.5, 0.8, 0.005, 4)
    th = sim["tangage_pieds"]["g"]
    assert th.max() > 0.2 and th.min() < -0.1          # pointe basse au décollage, pointe relevée à l'attaque


def test_escalier_monte_marche_apres_marche(dossier, jambes):
    # escalier normal 17 × 29 cm (Blondel) : le robot monte six marches sans tomber, pied levé au-dessus du nez de
    # marche, bassin qui monte avec le pied d'appui ; les couples de crête sont rendus face à ceux des actionneurs
    m = _modele(dossier, jambes)
    e = dy.monter_escalier(m)
    assert e["ok"] and not e["chute"] and e["marches_montees"] >= 5
    assert e["couples"]["genou"]["crete_utile_Nm"] > 50          # monter coûte au genou bien plus que marcher à plat
    assert float(dy.hauteur_sol(dy.avec_escalier(m), 10.0)) > 1.0


def test_escalier_descendu_marche_apres_marche(dossier, jambes):
    # descente depuis un palier, marches de 18 cm (cahier de l'humanoïde) et giron de 28 cm : le pied avance au-dessus
    # de sa marche au-delà du nez puis descend ; le retour du point de capture par les chevilles empêche la dérive
    # vers l'avant qui posait les pieds au bord des marches
    m = _modele(dossier, jambes)
    e = dy.descendre_escalier(m, 0.18, 0.28)
    assert e["ok"] and not e["chute"] and e["marches_franchies"] >= 5
    assert e["couples"]["genou"]["crete_utile_Nm"] > 50          # la jambe d'appui retient le corps (excentrique)
    assert float(dy.hauteur_sol(dy.avec_escalier(m, 0.18, 0.28, 8, "descente"), 10.0)) == 0.0


def test_bras_du_dossier_et_masse_conservee(dossier, jambes):
    b = dy.bras_du_dossier(dossier)
    assert b is not None and b["lacet"] and len(b["actionneurs"]) == 5 and b["charge_kg"] == 2.5
    b["charge_portee_kg"] = b["charge_kg"]
    m = dy.modele_bipede(jambes, dossier["masse_totale_g"], 1.7, bras=b)
    model = mujoco.MjModel.from_xml_string(m["xml"])
    # masse du robot inchangée (les bras sont pris au tronc), plus la charge tenue dans les deux mains
    assert abs(float(sum(model.body_mass)) - (dossier["masse_totale_g"] / 1000.0 + 5.0)) < 0.02 * m["masse_kg"]
    assert model.nu == 12 + 10


def test_manipulation_prise_levee_et_portage(dossier, jambes):
    # prise au plan de travail (0,53 H), levée à 90°/s jusqu'au portage, puis marche chargée de 5 kg : sans chute, ZMP
    # loin du bord des pieds, axes des bras sous leur crête et leur couple continu
    m = _modele(dossier, jambes)
    r = dy.manipuler(dossier, m, 1.0, 0.511, 0.0, None)
    lev = r["levee"]
    assert r["ok"], r["ecarts"]
    assert not lev["chute"] and lev["marge_zmp_min_mm"] >= dy.MARGE_ZMP_MIN_MM
    assert abs(lev["hauteur_prise_m"] - 0.53 * 1.7) < 0.01
    assert lev["ecart_main_max_mm"] < 20.0
    # l'épaule porte la charge : son couple au maintien est de l'ordre de m g d (2,5 kg × 9,81 × 0,3 m ≈ 7 N·m et plus)
    assert lev["bras"]["bras2_g"]["couple_efficace_Nm"] > 5.0
    assert not r["marche_chargee"]["chute"]
    th = r["bilan_portage"]["thermique"]
    assert all(t["ok"] for k, t in th.items() if k.startswith("bras"))


def test_bras_sous_dimensionne_sature_avec_remede(dossier, jambes):
    d = copy.deepcopy(dossier)
    ss = next(s for s in d["sous_systemes"] if s["fonction"] == "articulation")
    faible = min((a for a in dim.candidats_actionneurs(48.0) if a["famille"] == "robotique"),
                 key=lambda a: a["couple_crete_Nm"])
    for c in ss["composants"]:
        if c.get("axe") in (2, 3):
            c["ref"] = faible["ref"]
    b = dy.bras_du_dossier(d)
    b["charge_portee_kg"] = b["charge_kg"]
    m = dy.modele_bipede(jambes, d["masse_totale_g"], 1.7, bras=b)
    lev = dy.simuler_manipulation(m)
    sat = {k: a for k, a in lev["bras"].items() if a["saturation_part"] > 0.02}
    assert sat, lev["bras"]
