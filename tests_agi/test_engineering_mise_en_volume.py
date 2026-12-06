"""Mise en volume des robots à pattes depuis le dossier calculé : maquette sans choc, débattements, appuis, formats."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("build123d")
pytest.importorskip("shapely")

from application import engineering_conception as ec  # noqa: E402
from application import engineering_mise_en_volume as mv  # noqa: E402

BANC = Path(__file__).resolve().parent / "fixtures" / "banc_conception.json"


def _dossier(cas_id: str) -> dict:
    banc = json.loads(BANC.read_text(encoding="utf-8"))
    cas = next(c for c in banc["demandes"] if c["id"] == cas_id)
    return ec.concevoir_projet(cas["cahier"])


@pytest.fixture(scope="module")
def humanoide():
    d = _dossier("humanoide")
    return d, mv.maquette_depuis_dossier(d)


def test_geometrie_du_calcul_reprise_telle_quelle(humanoide):
    d, mq = humanoide
    g = next(s for s in d["sous_systemes"] if s.get("geometrie"))["geometrie"]
    # genou au repos fléchi de l'angle du calcul : distance hanche-cheville = celle du dimensionnement
    hanches = [li for li in mq.liaisons if li.nom == "hanche_tangage"]
    genoux = [li for li in mq.liaisons if li.nom == "genou"]
    assert len(hanches) == 2 and len(genoux) == 2
    for h, k in zip(hanches, genoux):
        assert abs(float(((h.point - k.point) ** 2).sum() ** 0.5) - g["longueur_segment_mm"]) < 0.01
    # chaque actionneur du calcul est présent, avec son enveloppe
    refs = {p.reference for p in mq.pieces if p.origine == "achete"}
    for s in d["sous_systemes"]:
        for c in s["composants"]:
            if c.get("articulation") or c.get("axe"):
                assert c["ref"] in refs


def test_vision_ajoute_une_camera_logee_dans_la_tete(humanoide):
    d, mq = humanoide
    assert any("Camera" in (c.get("ref") or "") for s in d["sous_systemes"] for c in s["composants"])
    cam = next(p for p in mq.pieces if "Camera" in p.reference)
    assert cam.forme.center().Z > mv.WINTER["menton"] * mq.hauteur_attendue_mm


def test_maquette_humanoide_verifiee(humanoide):
    _, mq = humanoide
    r = mv.verifier(mq, pas_deg=10.0)
    echecs = [c for c in r["controles"] if not c["ok"]]
    assert not echecs, echecs
    noms = " ".join(c["controle"] for c in r["controles"])
    assert "débattement genou" in noms and "débattement hanche_tangage" in noms
    assert "centre de gravité" in noms
    # toutes les articulations motorisées sont balayées (bras, chevilles, lacet et roulis de hanche compris)
    motorisees = [li for li in mq.liaisons if li.nom != "rotule"]
    assert all(li.plage_deg for li in motorisees), [li.nom for li in motorisees if not li.plage_deg]
    for nom in ("hanche_lacet", "hanche_roulis", "cheville_tangage", "cheville_roulis", "bras_axe1", "bras_axe5"):
        assert f"débattement {nom}" in noms
    # carénages de cuisse et de tibia : coques PETG portées par le segment
    pieces = {p.nom: p for p in mq.pieces}
    for nom in ("carenage_cuisse_G", "carenage_cuisse_D", "carenage_tibia_G", "carenage_tibia_D"):
        assert nom in pieces and pieces[nom].teinte == "carter" and pieces[nom].matiere == "PETG"


def test_rangement_refuse_ce_qui_ne_tient_pas():
    with pytest.raises(ValueError):
        mv.ranger_en_etageres([("batterie", [200.0, 100.0, 90.0])], 80.0, 80.0)
    poses, h = mv.ranger_en_etageres([("a", [60.0, 40.0, 10.0]), ("b", [60.0, 40.0, 12.0])], 100.0, 70.0)
    assert len(poses) == 2 and h > 0


def test_un_dossier_sans_pattes_est_renvoye_au_moteur_d_assemblages():
    with pytest.raises(ValueError):
        mv.maquette_depuis_dossier(_dossier("drone_photo"))


def test_quadrupede_verifie():
    d = _dossier("quadrupede")
    mq = mv.maquette_depuis_dossier(d)
    r = mv.verifier(mq, pas_deg=15.0)
    echecs = [c for c in r["controles"] if not c["ok"]]
    assert not echecs, echecs


def test_rebouclage_masse_maquette_converge_et_reste_conforme():
    for cas in ("humanoide", "quadrupede"):
        d = _dossier(cas)
        d2, mq, hist = mv.reboucler_sur_maquette(d)
        assert d2["conforme"], (cas, d2.get("ecarts"))
        dernier = hist[-1]
        # point fixe : la structure du dossier est celle de la maquette (à 1 % de la masse totale)
        assert abs(dernier["masse_structure_maquette_g"] - dernier["masse_structure_dossier_g"]) <= 0.01 * d2["masse_totale_g"]


def test_bassin_et_cou_carenes(humanoide):
    _, mq = humanoide
    noms = {p.nom: p for p in mq.pieces}
    H = mq.hauteur_attendue_mm
    # roulis de hanche coiffés par une coque qui tourne avec le lacet ; ceinture fixe au moins aussi large qu'un bassin
    for cote in "GD":
        assert noms[f"carter_roulis_{cote}"].corps == f"hanche_lacet_{cote}"
    bb = noms["carter_bassin"].forme.bounding_box()
    assert bb.max.Y - bb.min.Y >= mv.WINTER["largeur_hanches"] * H - 0.5
    # gaine du cou au diamètre d'un cou humain, pas plus large que la tête
    bc, bt = noms["carter_cou"].forme.bounding_box(), noms["carter_tete"].forme.bounding_box()
    assert bc.max.Y - bc.min.Y <= bt.max.Y - bt.min.Y
    assert bc.max.Y - bc.min.Y >= min(mv.DIAMETRE_COU * H, 0.8 * (bt.max.Y - bt.min.Y)) - 0.5


def test_mains_a_l_echelle_et_serrage_du_calcul(humanoide):
    d, mq = humanoide
    H = mq.hauteur_attendue_mm
    # le dimensionnement de la pince a reçu le bras de levier d'une main humaine de cette stature
    mains = next(s for s in d["sous_systemes"] if s.get("fonction") == "prehension")
    from application import engineering_dimensionnement as dim
    assert abs(mains["geometrie"]["bras_levier_mm"] - dim.bras_levier_main_humaine(H)) < 0.5
    noms = {p.nom: p for p in mq.pieces}
    for cote in "GD":
        paume = noms[f"carter_main_{cote}"].forme.bounding_box()
        doigts = noms[f"doigts_{cote}"].forme.bounding_box()
        # main (paume + doigts) de la longueur d'une main humaine, à 5 % près, et au moins aussi large
        longueur = paume.max.Z - min(paume.min.Z, doigts.min.Z)
        assert abs(longueur - dim.LONGUEUR_MAIN * H) <= 0.05 * dim.LONGUEUR_MAIN * H, longueur
        assert paume.max.Y - paume.min.Y >= dim.LARGEUR_MAIN * H - 0.5
    # la fermeture des doigts est une liaison balayée
    assert all(li.plage_deg and max(abs(a) for a in li.plage_deg) > 5 for li in mq.liaisons if li.nom == "pince")


def test_pulpe_reste_sur_le_doigt_meme_avec_un_levier_court():
    """Un bras de levier de serrage plus court que la racine des doigts (gros actionneur) : la pulpe reste sur le doigt,
    hors de la paume et de l'actionneur, et l'écart est dit."""
    d = _dossier("humanoide")
    mains = next(s for s in d["sous_systemes"] if s.get("fonction") == "prehension")
    mains["geometrie"]["bras_levier_mm"] = 20.0
    mq = mv.maquette_depuis_dossier(d)
    noms = {p.nom: p for p in mq.pieces}
    for cote in "GD":
        pulpe = noms[f"pulpe_doigts_{cote}"].forme
        for autre in (f"pince_{cote}_carter", f"carter_main_{cote}"):
            assert mv.volume_commun(pulpe, noms[autre].forme) <= 1.0
    assert any("au lieu de 20 mm" in h for h in mq.hypotheses)


def test_organes_d_usage_perces_discrets(humanoide):
    """Trappe batterie face à la batterie, ports sous un capot de service, arrêt d'urgence seul visible ; positions
    exportées pour la carte (contrat `acces`)."""
    d, mq = humanoide
    acc = {a["fonction"]: a for a in mq.acces}
    assert {"trappe_batterie", "capot_service", "arret_urgence", "charge", "programmation", "interrupteur"} <= set(acc)
    assert all(a["ok"] and a.get("centre_mm") for a in mq.acces)
    # discrets : ports sous le capot, ouvertures dans le dos (normale opposée à l'avant)
    assert all(a["sous"] == "capot_service" for a in mq.acces if a["fonction"] in ("charge", "programmation", "interrupteur"))
    assert acc["trappe_batterie"]["normale"][0] < -0.9 and acc["capot_service"]["normale"][0] < -0.9
    # la batterie sort par sa trappe : ouverture ≥ ses deux cotes dans le plan du dos
    batt = next(p for p in mq.pieces if (p.categorie or "").startswith("batterie"))
    bb = batt.forme.bounding_box()
    l, h = sorted(acc["trappe_batterie"]["ouverture_mm"], reverse=True)
    assert l >= max(bb.size.Y, bb.size.Z) and h >= min(bb.size.Y, bb.size.Z)
    noms = {p.nom for p in mq.pieces}
    assert {"trappe_batterie", "capot_service", "arret_urgence"} <= noms


def test_pose_des_cartes_pour_le_chantier_cartes(humanoide):
    import numpy as np
    """Chaque carte a sa pose (centre, normale, axe x) et le bord tourné vers l'ouverture de programmation."""
    d, mq = humanoide
    ref = next(s["brochage"]["microcontroleur"] for s in d["sous_systemes"] if s.get("brochage"))
    poses = mv.poses_cartes(mq, ref)
    assert sum(p["commande"] for p in poses) == 1
    for p in poses:
        n, x = np.array(p["normale"]), np.array(p["axe_x"])
        assert abs(n @ x) < 1e-9 and abs(np.linalg.norm(n) - 1) < 1e-9
        v = p["vers_programmation"]
        assert v is not None
        dv = np.array(v["port_centre_mm"]) - np.array(p["centre_mm"])
        # le bord choisi est le plus orienté vers le port parmi les quatre
        assert np.array(v["direction"]) @ dv >= abs(x @ dv) - 1e-6


def test_faisceau_longueurs_mesurees_sur_la_maquette(humanoide):
    """Chaque branche de puissance a sa longueur mesurée (articulations traversées, boucles de service) et sa chute ≤ 3 %."""
    import copy
    from application import engineering_faisceau as fs
    d, mq = humanoide
    d = copy.deepcopy(d)
    f = fs.faisceau(d, mq)
    assert f["branches"] and not f["non_localises"]
    par_vers = {b["vers"]: b for b in f["branches"]}
    # plus loin dans la jambe, plus long : la cheville passe par toutes les articulations de la hanche et le genou
    assert par_vers["actionneur cheville tangage"]["longueur_max_m"] > par_vers["actionneur genou"]["longueur_max_m"] \
        > par_vers["actionneur hanche lacet"]["longueur_max_m"]
    assert all(b["ok"] and b["chute_V"] <= b["chute_max_V"] for b in f["branches"])
    fils = {x["vers"]: x for x in d["architecture_electrique"]["fils"]}
    assert all(fils[b["vers"]]["longueur_mesuree"] for b in f["branches"])
    assert any(v["sous_systeme"] == "faisceau" for v in d["verifications"])
    # masse des fils recalculée sur les longueurs mesurées, et la masse totale suit
    assert f["masse_fils"]["mesuree_g"] > 0 and d["masse_totale_g"] != humanoide[0]["masse_totale_g"]
    # bus CAN : chaque actionneur CAN sur un bus, chaînes de la racine vers le bout, longueur ≤ 40 m à 1 Mbit/s
    can = f["bus_can"]
    assert can["bus"] and not can["non_places"] and all(b["ok"] for b in can["bus"])
    assert sum(b["noeuds"] for b in can["bus"]) == sum(c["quantite"] for ss in d["sous_systemes"]
                                                         for c in ss.get("consommateurs") or [] if "can" in (c.get("signaux") or {}))
    # le firmware numérote les nœuds dans l'ordre de la chaîne (identifiant à programmer dans chaque actionneur)
    from application import engineering_firmware as fw
    projet = fw.generer(d)[0]
    h = projet["fichiers"]["include/broches.h"]
    assert h.count("constexpr NoeudCan NOEUD_") == sum(b["noeuds"] for b in can["bus"])
    assert "Programmer cet identifiant" in projet["fichiers"]["PROTOCOLE.md"]
    jambe = next(b for b in can["bus"] if any("genou" in n for n in b["ordre"]))
    assert jambe["ordre"].index(next(n for n in jambe["ordre"] if "genou" in n)) < \
        jambe["ordre"].index(next(n for n in jambe["ordre"] if "cheville_roulis" in n))
