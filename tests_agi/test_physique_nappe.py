"""Voie nappe de la physique secondaire (`physique_nappe.py`) sur le pan cousu à deux bras du banc synthétique.

La nappe (treillis de particules, un os par particule, peau aux quatre plus proches) doit :
- être portée par l'ancêtre commun des deux bras ;
- ne plus suivre rigidement un membre éloigné ;
- ne pas s'étirer plus que la peau d'origine (contrat du juge, partie par partie) ;
- ne pas trembler ;
- produire, pour une livraison statique, un drapé au repos relu par l'instrument.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import physique_nappe as pn  # noqa: E402
import physique_secondaire as ps  # noqa: E402
from juge_3d import secondaire  # noqa: E402
from test_juge_3d_secondaire import cape_sur_deux_bras  # noqa: E402


def test_le_tirage_couvre_la_partie_au_pas_demande():
    rng = np.random.default_rng(0)
    pts = rng.uniform(0.0, 1.0, size=(4000, 3)) * np.array([1.0, 1.0, 0.0])
    tires = pn._tirage_le_plus_eloigne(pts, 0.1, 10_000)
    d = np.min(np.linalg.norm(pts[:, None] - pts[tires][None], axis=-1), axis=1)
    assert d.max() <= 0.1 + 1e-12
    # Les tirés sont espacés d'au moins le pas (tirage du plus éloigné).
    dd = np.linalg.norm(pts[tires][:, None] - pts[tires][None], axis=-1) + np.eye(len(tires)) * 9
    assert dd.min() > 0.1 - 1e-12


def test_un_pan_cousu_a_deux_bras_par_la_nappe(tmp_path):
    source = cape_sur_deux_bras(tmp_path / "cape.glb")
    sortie = tmp_path / "cape_nappe.glb"
    rapport = ps.animer(source, sortie, voie="nappe")
    assert rapport["modifie"] is True, rapport.get("motif")
    partie = rapport["parties"][0]
    assert partie["nappe"]["porteur_commun"] == "os_2"
    assert partie["nappe"]["epingles"] >= 1 and partie["nappe"]["particules"] > partie["nappe"]["epingles"]
    avant, apres = rapport["avant"], rapport["apres"]
    assert apres["rigide_membre_eloigne"] < avant["rigide_membre_eloigne"]
    assert apres["etirement_p99"] <= avant["etirement_p99"] + 1e-6
    assert apres["inversions_excedent"] <= max(avant["inversions_excedent"], 0.0) + 0.05
    mesure = secondaire.mesurer(sortie)
    assert mesure["nombre_de_parties"] == 1
    assert mesure["parties"][0]["sommets"] == partie["sommets"]
    peau = secondaire.lire_peau(sortie)
    assert secondaire.secondaires(peau).sum() == rapport["ecriture"]["os_ajoutes"]


def test_une_livraison_statique_recoit_un_drape_par_la_nappe(tmp_path):
    source = cape_sur_deux_bras(tmp_path / "statique.glb", battement=0.0)
    sortie = tmp_path / "statique_nappe.glb"
    rapport = ps.animer(source, sortie, voie="nappe")
    assert rapport["simulation"]["statique"] is True and rapport["simulation"]["voie"] == "nappe"
    assert rapport["modifie"] is True, rapport.get("motif")
    peau = secondaire.lire_peau(sortie)
    assert not peau["animations"]


def test_l_anneau_d_attache_garde_ses_distances_et_suit_le_mouvement_rigide():
    """Épingles aux peaux mêlées qui s'écartent : l'anneau rigide garde leurs distances mutuelles et retombe sur le
    mouvement rigide exact quand toutes les peaux le suivent."""
    rng = np.random.default_rng(1)
    p = rng.normal(size=(6, 3))
    t = np.linspace(0.0, 1.0, 5)
    ang = 0.8 * t
    r = np.stack([[[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]] for a in ang])
    k = np.repeat(np.eye(4)[None, None], len(t), axis=0).repeat(2, axis=1)
    k[:, 0, :3, :3] = r
    k[:, 0, :3, 3] = t[:, None] * np.array([0.3, 0.0, 0.0])
    k[:, 1] = k[:, 0]
    k[:, 1, :3, 3] += t[:, None] * np.array([0.0, 0.5, 0.0])     # le second os s'écarte du premier
    n = 6
    peau = {"j": np.tile([0, 1, 0, 0], (n, 1)), "w": np.tile([0.5, 0.5, 0.0, 0.0], (n, 1))}
    peau["w"][:3] = [1.0, 0.0, 0.0, 0.0]                          # trois épingles sur l'os 0, trois mêlées
    nappe = {"graines": np.arange(n), "epingle": np.ones(n, bool), "repos": p, "porteur_commun": None,
             "masse": np.ones(n)}
    pos, rot = pn._poses_epingles(peau, nappe, k)
    d0 = np.linalg.norm(p[:, None] - p[None], axis=-1)
    d = np.linalg.norm(pos[:, :, None] - pos[:, None], axis=-1)
    assert np.allclose(d, d0[None], atol=1e-9)
    assert np.allclose(np.einsum("teij,tekj->teik", rot, rot), np.eye(3), atol=1e-9)
    # Toutes les peaux sur le même os : mouvement rigide exact.
    peau["j"][:] = [0, 0, 0, 0]
    peau["w"][:] = [1.0, 0.0, 0.0, 0.0]
    pos, rot = pn._poses_epingles(peau, nappe, k)
    attendu = np.einsum("tij,ej->tei", r, p) + k[:, 0, None, :3, 3]
    assert np.allclose(pos, attendu, atol=1e-9)
    assert np.allclose(rot, r[:, None], atol=1e-9)


def test_une_attache_sur_plusieurs_branches_est_portee_par_le_tronc():
    """Squelette : 0 bassin → 1 dos → {2 cou → 3 tête, 4 épaule G → 5 bras G, 6 épaule D → 7 bras D}."""
    parent = np.array([-1, 0, 1, 2, 1, 4, 1, 6])
    def peau_de(os_):
        n = len(os_)
        return {"parent": parent, "j": np.stack([os_, np.zeros(n, int), np.zeros(n, int), np.zeros(n, int)], 1),
                "w": np.tile([1.0, 0.0, 0.0, 0.0], (n, 1))}
    aire = np.ones(16)
    # Cape : dos + deux bras → seul le dos porte.
    os_ = np.array([1, 1, 1, 5, 5, 5, 5, 7, 7, 7])
    assert set(pn._support_sur_le_tronc(peau_de(os_), np.arange(10), aire)) == {0, 1, 2}
    # Mèche tête + épaule droite (deux branches, rien sur le tronc) → la branche la plus étendue.
    os_ = np.array([3, 3, 3, 3, 6, 6])
    assert set(pn._support_sur_le_tronc(peau_de(os_), np.arange(6), aire)) == {0, 1, 2, 3}
    # Une seule chaîne (cou et tête) : rien n'est retiré.
    os_ = np.array([2, 2, 3, 3])
    assert set(pn._support_sur_le_tronc(peau_de(os_), np.arange(4), aire)) == {0, 1, 2, 3}


def test_chaque_partie_garde_l_hypothese_acceptee_au_plus_grand_gain(tmp_path):
    """Toutes les hypothèses sont essayées ; la partie garde l'acceptée au plus grand gain, et l'essai final
    (le mélange choisi) est rejugé et porte bien cette hypothèse."""
    source = cape_sur_deux_bras(tmp_path / "cape.glb")
    rapport = ps.animer(source, tmp_path / "cape_balayage.glb", voie="nappe")
    assert rapport["modifie"] is True, rapport.get("motif")
    lignes = rapport["balayage"]
    assert len(lignes) >= len(pn.ITERATIONS_HYPOTHESES)          # au moins chaque nombre de projections
    acceptees = [(l["par_partie"]["0"]["gain"], k, l["hypothese"]) for k, l in enumerate(lignes)
                 if l.get("par_partie", {}).get("0", {}).get("acceptee")]
    assert acceptees
    attendue = max(acceptees, key=lambda t: (t[0], -t[1]))[2]
    assert rapport["hypotheses_choisies"]["0"] == attendue
    assert rapport["essais"][-1]["supports"]["0"] == attendue
    assert not rapport["essais"][-1]["rejetees"]


def test_une_grandeur_proche_de_zero_ne_l_emporte_pas_sur_l_etirement():
    """Une pénétration 0,01 → 0 ne doit pas l'emporter sur un étirement 0,40 → 0,48 (gain absolu, pas relatif) :
    cas réel de la cape de la demande 2 au lot 5."""
    avant = {"penetration": 0.01, "etirement_p99": 0.613, "rigide_membre_eloigne": 0.0,
             "tenue_contre_gravite": 0.0, "inversions_excedent": 0.0}
    moins_etiree = dict(avant, penetration=0.002, etirement_p99=0.401)
    sans_penetration = dict(avant, penetration=0.0, etirement_p99=0.481)
    assert ps._gain(avant, moins_etiree, False) > ps._gain(avant, sans_penetration, False)


def test_les_sous_pas_suivent_la_vitesse_des_epingles(tmp_path):
    """Condition de type CFL : une épingle qui avance de d par image demande au moins d / (CFL × pas) sous-pas,
    jamais moins que le défaut ni plus que le plafond."""
    source = cape_sur_deux_bras(tmp_path / "cape.glb")
    peau = secondaire.lire_peau(source)
    partie = secondaire.parties_libres(peau)["parties"][0]
    matiere = ps.parametres_matiere(ps.FORME_VERS_MATIERE[partie["forme"]], partie)
    nappe = pn.construire_nappe(peau, partie, 0, matiere)
    anim = peau["animations"][0]
    t = secondaire.instants_du_clip(anim)
    k = secondaire.matrices_de_peau(peau, anim, t)
    lent = pn.sous_pas_cfl(peau, nappe, k, ps.SOUS_PAS)
    assert ps.SOUS_PAS <= lent <= pn.SOUS_PAS_MAX
    # le même clip lu une image sur quatre : les épingles avancent quatre fois plus par image
    rapide = pn.sous_pas_cfl(peau, nappe, k[::4], ps.SOUS_PAS)
    assert rapide >= lent
    immobile = pn.sous_pas_cfl(peau, nappe, np.repeat(k[:1], 5, axis=0), ps.SOUS_PAS)
    assert immobile == ps.SOUS_PAS
