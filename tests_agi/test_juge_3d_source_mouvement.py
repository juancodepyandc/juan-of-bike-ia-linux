"""Instrument de la source d'un mouvement (juge_3d/source_mouvement.py) : réponses connues sur des BVH construits ici.

Aucun modèle n'est chargé : le juge de vision est un faux injecté, qui reconnaît les planches à leur nom de fichier.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from juge_3d import source_mouvement as sm

# Squelette d'essai (Y vertical, mètres, pose en T) : bassin, deux jambes, colonne, cou et tête, deux bras.
SQUELETTE = [
    # nom, parent, décalage, bout (End Site) ou None
    ("Hips", None, (0.0, 1.0, 0.0), None),
    ("LeftUpLeg", "Hips", (0.1, 0.0, 0.0), None),
    ("LeftLeg", "LeftUpLeg", (0.0, -0.45, 0.0), None),
    ("LeftFoot", "LeftLeg", (0.0, -0.45, 0.0), (0.0, 0.0, 0.12)),
    ("RightUpLeg", "Hips", (-0.1, 0.0, 0.0), None),
    ("RightLeg", "RightUpLeg", (0.0, -0.45, 0.0), None),
    ("RightFoot", "RightLeg", (0.0, -0.45, 0.0), (0.0, 0.0, 0.12)),
    ("Spine", "Hips", (0.0, 0.2, 0.0), None),
    ("Chest", "Spine", (0.0, 0.25, 0.0), None),
    ("Neck", "Chest", (0.0, 0.1, 0.0), None),
    ("Head", "Neck", (0.0, 0.1, 0.0), (0.0, 0.1, 0.0)),
    ("LeftArm", "Chest", (0.15, 0.05, 0.0), None),
    ("LeftForeArm", "LeftArm", (0.28, 0.0, 0.0), None),
    ("LeftHand", "LeftForeArm", (0.25, 0.0, 0.0), (0.08, 0.0, 0.0)),
    ("RightArm", "Chest", (-0.15, 0.05, 0.0), None),
    ("RightForeArm", "RightArm", (-0.28, 0.0, 0.0), None),
    ("RightHand", "RightForeArm", (-0.25, 0.0, 0.0), (-0.08, 0.0, 0.0)),
]
NOMS = [n for n, *_ in SQUELETTE]


def ecrire_bvh(chemin: Path, images: list[dict], pas: float = 1.0 / 30.0) -> Path:
    """`images` : liste de {nom: (rz, ry, rx) en degrés, "_racine": (x, y, z)}. Canaux Zrotation Yrotation Xrotation."""
    enfants = {n: [m for m, p, *_ in SQUELETTE if p == n] for n in NOMS}
    info = {n: (o, b) for n, p, o, b in SQUELETTE}
    lignes = ["HIERARCHY"]

    def bloc(n: str, prof: int) -> None:
        t = "\t" * prof
        lignes.append("%s%s %s" % (t, "ROOT" if prof == 0 else "JOINT", n))
        lignes.append(t + "{")
        o, b = info[n]
        lignes.append("%s\tOFFSET %.6f %.6f %.6f" % (t, *o))
        if prof == 0:
            lignes.append(t + "\tCHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation")
        else:
            lignes.append(t + "\tCHANNELS 3 Zrotation Yrotation Xrotation")
        for e in enfants[n]:
            bloc(e, prof + 1)
        if not enfants[n]:
            bb = b or (0.0, 0.05, 0.0)
            lignes.append(t + "\tEnd Site")
            lignes.append(t + "\t{")
            lignes.append("%s\t\tOFFSET %.6f %.6f %.6f" % (t, *bb))
            lignes.append(t + "\t}")
        lignes.append(t + "}")

    bloc("Hips", 0)
    ordre = []

    def parcours(n: str) -> None:
        ordre.append(n)
        for e in enfants[n]:
            parcours(e)

    parcours("Hips")
    lignes += ["MOTION", "Frames: %d" % len(images), "Frame Time: %.6f" % pas]
    for im in images:
        valeurs = []
        for n in ordre:
            if n == "Hips":
                valeurs += list(im.get("_racine", (0.0, 0.0, 0.0)))
            valeurs += list(im.get(n, (0.0, 0.0, 0.0)))
        lignes.append(" ".join("%.6f" % v for v in valeurs))
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    return chemin


def mouvement_lisse(n: int = 90, pas: float = 1.0 / 30.0, marche_m: float = 0.0) -> list[dict]:
    """Bras qui se balancent (rotation autour de l'axe avant), jambes qui se balancent ; racine qui avance de
    `marche_m` mètres en ligne droite sur le clip."""
    images = []
    for k in range(n):
        t = k * pas
        a = 30.0 * math.sin(2 * math.pi * 0.8 * t)
        g = 15.0 * math.sin(2 * math.pi * 0.8 * t)
        images.append({"_racine": (marche_m * k / max(1, n - 1), 0.0, 0.0),
                       "LeftArm": (-60.0 + a, 0.0, 0.0), "RightArm": (60.0 - a, 0.0, 0.0),
                       "LeftForeArm": (0.0, 0.0, 0.0), "RightForeArm": (0.0, 0.0, 0.0),
                       "LeftUpLeg": (0.0, 0.0, g), "RightUpLeg": (0.0, 0.0, -g),
                       "LeftLeg": (0.0, 0.0, max(0.0, -g) * 2.0), "RightLeg": (0.0, 0.0, max(0.0, g) * 2.0)})
    return images


def test_mouvement_lisse_accepte(tmp_path):
    r = sm.mesurer(ecrire_bvh(tmp_path / "lisse.bvh", mouvement_lisse()))
    assert r["mesurable"] and r["utilisable"], r["defauts"]
    assert r["mesures"]["sauts"]["nombre"] == 0
    assert not [d for d in r["defauts"] if d["gravite"] == "franc"]
    assert r["mesures"]["racine"]["deplacement_net_sur_taille"] < 1e-6
    assert r["description"]["images"] == 90 and abs(r["description"]["cadence"] - 30.0) < 1e-3


def test_saut_de_170_degres_en_une_image_detecte_et_localise(tmp_path):
    images = mouvement_lisse()
    for k in range(52, len(images)):
        images[k]["LeftForeArm"] = (0.0, 0.0, 170.0)      # bascule d'un demi-tour autour de l'avant-bras lui-même
    r = sm.mesurer(ecrire_bvh(tmp_path / "saut.bvh", images))
    assert r["mesurable"] and not r["utilisable"]
    sauts = r["mesures"]["sauts"]
    assert len(sauts["evenements"]) == 1
    ev = sauts["evenements"][0]
    assert ev["images"] == [52, 52]
    assert "LeftForeArm" in ev["articulations"]
    assert abs(ev["angle_max_deg"] - 170.0) < 0.5
    # la main est sur l'axe de l'avant-bras : aucune position d'articulation ne saute, c'est une torsion seule
    assert ev["torsion_seule"] is True
    s = [x for x in sauts["sauts"] if x["articulation"] == "LeftForeArm"][0]
    assert s["nature"] == "torsion" and abs(s["torsion_deg"] - 170.0) < 0.5
    assert any(d["type"] == "saut" and d["gravite"] == "franc" for d in r["defauts"])


def test_saut_visible_dans_les_positions_n_est_pas_une_torsion(tmp_path):
    images = mouvement_lisse()
    rz = images[40]["LeftArm"][0]
    images[40]["LeftArm"] = (rz + 120.0, 0.0, 0.0)      # le bras saute de 120° pour une seule image
    r = sm.mesurer(ecrire_bvh(tmp_path / "pic.bvh", images))
    evs = r["mesures"]["sauts"]["evenements"]
    assert evs and evs[0]["images"][0] == 40
    assert evs[0]["torsion_seule"] is False


def test_marche_detectee_par_le_trajet_de_la_racine(tmp_path):
    r = sm.mesurer(ecrire_bvh(tmp_path / "marche.bvh", mouvement_lisse(marche_m=3.0)))
    h = r["description"]["taille"]
    rac = r["mesures"]["racine"]
    assert abs(rac["deplacement_net_sur_taille"] - 3.0 / h) < 1e-3
    assert abs(rac["chemin_horizontal_sur_taille"] - 3.0 / h) < 1e-3
    assert rac["net_m"] == pytest.approx(3.0, abs=1e-4)
    # le déplacement n'est pas un défaut pour l'instrument (il ne connaît pas la demande)
    assert r["utilisable"]


def test_images_figees_et_clip_fige(tmp_path):
    images = mouvement_lisse()
    for k in range(31, 35):
        images[k] = dict(images[30])
    r = sm.mesurer(ecrire_bvh(tmp_path / "dup.bvh", images))
    f = r["mesures"]["figees"]
    assert f["images_dupliquees"] == 4 and f["plus_longue_suite"] == 4 and f["images"] == [31, 32, 33, 34]
    assert any(d["type"] == "images_dupliquees" and d["gravite"] == "notable" for d in r["defauts"])
    fige = sm.mesurer(ecrire_bvh(tmp_path / "fige.bvh", [dict(images[0]) for _ in range(20)]))
    assert fige["mesures"]["figees"]["fige"] is True
    assert not fige["utilisable"] and any(d["type"] == "fige" for d in fige["defauts"])


def test_gauche_droite_inversees_d_une_image_a_l_autre(tmp_path):
    images = mouvement_lisse()
    # à l'image 45, le corps entier est retourné d'un demi-tour autour de la verticale : chaque membre prend la place
    # de son jumeau, puis le reprend à l'image suivante
    images[45]["Hips"] = (0.0, 180.0, 0.0)
    r = sm.mesurer(ecrire_bvh(tmp_path / "inverse.bvh", images))
    sym = r["mesures"]["symetrie"]
    assert sym["mesurable"] and sym["nombre"] >= 2
    assert {i["image"] for i in sym["inversions"]} == {45, 46}
    assert any(d["type"] == "gauche_droite_inversees" for d in r["defauts"])
    lisse = sm.mesurer(ecrire_bvh(tmp_path / "lisse.bvh", mouvement_lisse()))
    assert lisse["mesures"]["symetrie"]["nombre"] == 0


def test_clip_d_une_image(tmp_path):
    r = sm.mesurer(ecrire_bvh(tmp_path / "une.bvh", mouvement_lisse()[:1]))
    assert r["mesurable"] is False and r["utilisable"] is False
    assert "une seule image" in r["motif"]
    assert r["defauts"][0]["type"] == "une_image"


def test_bvh_illisible(tmp_path):
    p = tmp_path / "casse.bvh"
    p.write_text("HIERARCHY\nROOT Hips\n{\n OFFSET 0 0\n", encoding="utf-8")
    r = sm.mesurer(p)
    assert r["mesurable"] is False and r["utilisable"] is False and r["motif"]
    assert r["defauts"][0]["type"] == "illisible"
    r2 = sm.mesurer(tmp_path / "absent.bvh")
    assert r2["mesurable"] is False and "introuvable" in r2["motif"]


def test_genou_plie_a_rebours_hors_amplitude(tmp_path):
    images = mouvement_lisse()
    for k, im in enumerate(images):
        # genou gauche : flexion d'un côté, puis 40° de l'autre côté de l'alignement pendant quelques images
        im["LeftLeg"] = (0.0, 0.0, 60.0 * abs(math.sin(k / 10.0)) if not 60 <= k < 64 else -40.0)
    r = sm.mesurer(ecrire_bvh(tmp_path / "genou.bvh", images))
    hors = r["mesures"]["amplitudes"]["hors_amplitude"]
    assert [c["articulation"] for c in hors] == ["LeftLeg"]
    assert abs(hors[0]["hyperextension_max_deg"] - 40.0) < 0.5
    assert hors[0]["images_hors_amplitude"] == [60, 61, 62, 63]


def test_planche_rend_trois_vues_et_les_temoins(tmp_path):
    src = ecrire_bvh(tmp_path / "lisse.bvh", mouvement_lisse(marche_m=1.0))
    p = sm.planche(src, tmp_path / "pl" / "c.png", instants=8)
    for k in ("planche", "profil", "dessus"):
        assert Path(p[k]).is_file() and Path(p[k]).stat().st_size > 1000
    assert p["instants_images"] == [0, 13, 25, 38, 51, 64, 76, 89]
    inv = sm.planche(src, tmp_path / "pl" / "i.png", instants=8, ordre=list(range(7, -1, -1)))
    assert inv["instants_images"] == p["instants_images"][::-1]
    fige = sm.planche(src, tmp_path / "pl" / "f.png", instants=8, figer=True)
    assert fige["figee"] is True


ACTIONS = ["a person salutes", "a person takes an en garde stance"]


def _faux_juge(voit_tout: bool = False, ordre_toujours: bool = False):
    """Faux modèle de vision : il reconnaît la planche à son nom. Juste : voit les deux actions dans l'ordre sur la
    planche du candidat, aucune sur le témoin figé, l'ordre inversé sur le témoin inversé."""
    def vision(images, question):
        nom = Path(images[0]).name
        assert "Its successive actions are" in question and ACTIONS[1] in question
        if "temoin_fige" in nom and not voit_tout:
            return {"actions": [{"rang": 1, "visible": False, "instants": []},
                                {"rang": 2, "visible": False, "instants": []}], "se_deplace": False}
        if "temoin_inverse" in nom and not ordre_toujours:
            return {"actions": [{"rang": 1, "visible": True, "instants": [6, 7]},
                                {"rang": 2, "visible": True, "instants": [1, 2]}], "se_deplace": False}
        return {"actions": [{"rang": 1, "visible": True, "instants": [1, 2]},
                            {"rang": 2, "visible": True, "instants": [6, 7]}], "se_deplace": False}
    return vision


def test_juge_de_phrase_qui_separe_ses_temoins(tmp_path):
    src = ecrire_bvh(tmp_path / "c.bvh", mouvement_lisse())
    r = sm.juger_phrase(src, "a person salutes then takes an en garde stance", ACTIONS, tmp_path / "j",
                        vision=_faux_juge())
    assert r["juge_separe"] is True and r["verdict"] == "respecte", r["motif"]
    assert set(r["planches"]) == {"candidat", "fige", "inverse"}


def test_juge_de_vision_indisponible_rend_non_juge(tmp_path):
    src = ecrire_bvh(tmp_path / "c.bvh", mouvement_lisse())
    sans = sm.juger_phrase(src, "x", ACTIONS, tmp_path / "a", vision=None)
    assert sans["verdict"] == "non_juge" and "aucun modèle de vision" in sans["motif"]

    def en_panne(images, question):
        raise ConnectionRefusedError("serveur de modèles coupé")

    panne = sm.juger_phrase(src, "x", ACTIONS, tmp_path / "b", vision=en_panne)
    assert panne["verdict"] == "non_juge" and "indisponible" in panne["motif"]
    hors = sm.juger_phrase(src, "x", ACTIONS, tmp_path / "c", vision=lambda i, q: {"oui": True})
    assert hors["verdict"] == "non_juge" and "hors contrat" in hors["motif"]


def test_juge_qui_dit_oui_a_tout_ne_conclut_pas(tmp_path):
    src = ecrire_bvh(tmp_path / "c.bvh", mouvement_lisse())
    r = sm.juger_phrase(src, "x", ACTIONS, tmp_path / "j", vision=_faux_juge(voit_tout=True))
    assert r["juge_separe"] is False and r["verdict"] == "non_juge"
    assert "ne sépare pas" in r["motif"] and "fige_refuse" in r["motif"]
    r2 = sm.juger_phrase(src, "x", ACTIONS, tmp_path / "k", vision=_faux_juge(ordre_toujours=True))
    assert r2["verdict"] == "non_juge" and "inverse_refuse" in r2["motif"]


def test_temoin_inverse_sans_instants_ne_prouve_pas_le_refus(tmp_path):
    src = ecrire_bvh(tmp_path / "c.bvh", mouvement_lisse())
    juste = _faux_juge()

    def vision(images, question):
        reponse = juste(images, question)
        if "temoin_inverse" in Path(images[0]).name:
            for action in reponse["actions"]:
                action["instants"] = []
        return reponse

    rapport = sm.juger_phrase(src, "x", ACTIONS, tmp_path / "j", vision=vision)
    assert rapport["verdict"] == "non_juge"
    assert rapport["temoins"]["inverse_refuse"] is None

def test_juge_qui_ne_voit_pas_l_action_refuse(tmp_path):
    src = ecrire_bvh(tmp_path / "c.bvh", mouvement_lisse())
    juste = _faux_juge()

    def vision(images, question):
        r = juste(images, question)
        if "temoin" not in Path(images[0]).name:
            r["actions"][1] = {"rang": 2, "visible": False, "instants": []}
        return r

    r = sm.juger_phrase(src, "x", ACTIONS, tmp_path / "j", vision=vision)
    assert r["verdict"] == "ne_respecte_pas" and ACTIONS[1] in r["motif"]


def test_sauts_mesures_sur_le_fichier_du_banc_si_present():
    """Fichier réel du banc (21/11/2026), quand il est sur le disque : le saut des images 185 à 188 est trouvé, et il
    est fait de torsions (les positions ne sautent pas)."""
    p = Path.home() / ".local/share/auroraia/external/momask-codes/generation/aurora_mia_32186/animations/0/" \
                      "sample0_repeat0_len196_ik.bvh"
    if not p.is_file():
        pytest.skip("BVH du banc absent")
    r = sm.mesurer(p)
    ev = r["mesures"]["sauts"]["evenements"]
    assert len(ev) == 1 and ev[0]["images"] == [186, 189] and ev[0]["torsion_seule"] is True
    assert ev[0]["angle_max_deg"] > 160.0
    assert r["mesures"]["racine"]["net_m"] == pytest.approx(3.682, abs=0.01)


def test_tremblement_haute_frequence_mesure(tmp_path):
    """Un bras qui vibre à 12 Hz (au-dessus de la bande volontaire de 6 Hz) est un tremblement ; le même bras qui se
    balance à 0,8 Hz n'en est pas un ; à 10 images/s la bande n'est pas échantillonnée : c'est dit."""
    lisse = sm.mesurer(ecrire_bvh(tmp_path / "lisse.bvh", mouvement_lisse(n=120, pas=1.0 / 60.0), pas=1.0 / 60.0))
    assert lisse["mesures"]["tremblement"]["mesurable"] is True
    assert lisse["mesures"]["tremblement"]["part_au_dessus_de_6hz"] < sm.TREMBLEMENT_NOTABLE
    images = mouvement_lisse(n=120, pas=1.0 / 60.0)
    for k, im in enumerate(images):
        v = 25.0 * math.sin(2 * math.pi * 12.0 * k / 60.0)
        im["LeftArm"] = (im["LeftArm"][0] + v, 0.0, 0.0)
        im["RightArm"] = (im["RightArm"][0] - v, 0.0, 0.0)
    r = sm.mesurer(ecrire_bvh(tmp_path / "tremble.bvh", images, pas=1.0 / 60.0))
    assert r["mesures"]["tremblement"]["part_au_dessus_de_6hz"] > sm.TREMBLEMENT_NOTABLE
    assert "tremblement" in [d["type"] for d in r["defauts"] if d["gravite"] == "notable"]
    lent = sm.mesurer(ecrire_bvh(tmp_path / "lent.bvh", mouvement_lisse(n=40, pas=0.1), pas=0.1))
    assert lent["mesures"]["tremblement"]["mesurable"] is False
    assert any("tremblement" in x for x in lent["limites"])


def test_derive_verticale_et_penetration_distinguees(tmp_path):
    """Un corps qui descend de 12 % de sa taille au fil du clip n'a pas de sol (dérive verticale) ; un corps qui
    plonge sous le sol au milieu du clip et en ressort le traverse (pénétration). Un clip lisse n'a ni l'un ni l'autre."""
    n = 90
    images = mouvement_lisse(n=n)
    for k, im in enumerate(images):
        im["_racine"] = (0.0, -0.2 * k / (n - 1), 0.0)
    r = sm.mesurer(ecrire_bvh(tmp_path / "derive.bvh", images))
    types = {d["type"] for d in r["defauts"] if d["gravite"] == "franc"}
    assert "derive_verticale" in types and "penetration" not in types and r["utilisable"] is False
    assert r["mesures"]["sol"]["derive_verticale_sur_taille"] < -sm.PENETRATION_FRANCHE
    images = mouvement_lisse(n=n)
    for k in range(40, 50):
        images[k]["_racine"] = (0.0, -0.15 * math.sin(math.pi * (k - 39) / 11.0), 0.0)
    r = sm.mesurer(ecrire_bvh(tmp_path / "plonge.bvh", images))
    types = {d["type"] for d in r["defauts"] if d["gravite"] == "franc"}
    assert types == {"penetration"}
    assert set(range(42, 48)) <= set(r["mesures"]["sol"]["penetration"]["images"])
    r = sm.mesurer(ecrire_bvh(tmp_path / "lisse.bvh", mouvement_lisse(n=n)))
    assert not {"derive_verticale", "penetration"} & {d["type"] for d in r["defauts"]}


def _sol_synthetique(vitesse_appui_m_s, vitesse_oscillation_m_s, n=60, pas=1.0 / 30.0, h=1.7):
    """Deux articulations : un pied posé (hauteur 0) qui glisse à `vitesse_appui_m_s`, et un pied qui oscille à
    1 cm du sol (sous la tolérance de contact) à `vitesse_oscillation_m_s` ; plus une tête à `h` (taille)."""
    t = np.arange(n) * pas
    p = np.zeros((n, 3, 3))
    p[:, 0, 0] = vitesse_appui_m_s * t
    p[:, 1, 0] = vitesse_oscillation_m_s * t
    p[:, 1, 1] = 0.01
    p[:, 2, 1] = h
    return sm._sol({"positions": p, "noms": ["appui", "oscillation", "tete"]}, h, pas)


def test_contact_vrai_glissement_lent_toujours_vu():
    """Un appui qui glisse à 0,2 m/s (0,12 taille/s) reste un contact qui glisse, au-dessus du seuil notable, même
    quand l'autre pied passe bas et vite à côté."""
    g = _sol_synthetique(0.2, 3.0)["glissement"]
    assert g["vitesse_moyenne_tailles_s"] > sm.GLISSEMENT_NOTABLE
    assert "appui" in g["articulations_d_appui"]


def test_contact_pied_rapide_bas_n_est_pas_un_appui():
    """Un pied qui passe bas à 3 m/s (oscillation qui rase le sol) n'est pas en appui : il ne compte pas comme
    glissement (avant le 05/12/2026, il était compté et faisait monter le glissement de 0,05 à 0,17 taille/s)."""
    r = _sol_synthetique(0.0, 3.0)["glissement"]
    assert "oscillation" not in r["articulations_d_appui"]
    assert (r["vitesse_moyenne_tailles_s"] or 0.0) < 1e-9
    assert r["temps_bas_et_rapide_s"] > 1.0


def test_vitesse_de_contact_du_juge_egale_celle_des_appuis():
    import appuis_mouvement as am
    assert sm.VITESSE_CONTACT == am.VITESSE_APPUI


def _pied(vitesses_m_s, pas=1.0 / 30.0, h=1.7):
    """Un pied au sol dont la vitesse horizontale suit `vitesses_m_s` (une valeur par image), et une tête à `h`."""
    n = len(vitesses_m_s)
    p = np.zeros((n, 2, 3))
    p[1:, 0, 0] = np.cumsum(np.asarray(vitesses_m_s[1:]) * pas)
    p[:, 1, 1] = h
    return sm._patinage({"positions": p, "noms": ["pied", "tete"]}, h, pas)


def test_patinage_vu_sur_un_pied_qui_ne_s_arrete_jamais():
    r = _pied([1.5] * 45)                                   # 1,5 s bas à 1,5 m/s : jamais posé
    assert r["plages"] and r["plages"][0]["articulation"] == "pied"
    assert r["plages"][0]["duree_s"] >= sm.PATINAGE_FENETRE_S


def test_patinage_absent_quand_le_pied_s_arrete_a_chaque_pas():
    """Un pied bas et rapide qui s'arrête toutes les 0,4 s (un pas qui rase le sol) ne patine pas."""
    cycle = [1.5] * 12 + [0.0] * 6                           # 0,4 s rapide, 0,2 s posé
    assert not _pied(cycle * 4)["plages"]


def test_portee_d_appui_du_juge_egale_celle_des_appuis():
    import appuis_mouvement as am
    assert abs(sm.PORTEE_APPUI_SOURCE - am.PORTEE_APPUI) < 1e-12


def _rz(deg):
    a = np.radians(deg)
    return np.array([[np.cos(a), -np.sin(a), 0.0], [np.sin(a), np.cos(a), 0.0], [0.0, 0.0, 1.0]])


def _rx(deg):
    a = np.radians(deg)
    return np.array([[1.0, 0.0, 0.0], [0.0, np.cos(a), -np.sin(a)], [0.0, np.sin(a), np.cos(a)]])


def test_une_rotation_soutenue_n_est_pas_un_saut():
    """Salto GVHMR du 06/12/2026 : bassin 34,7° → 60,8° → 35,0° par image autour d'un même axe : soutenue. Une pointe
    isolée, un aller-retour ou un changement d'axe restent des sauts."""
    from juge_3d import source_mouvement as sm

    def cas(pas_deg, rotations=None):
        marche = np.stack(rotations if rotations is not None else [_rz(a) for a in pas_deg])
        return sm._rotation_soutenue(marche, np.asarray(pas_deg, float), len(pas_deg) // 2)

    assert cas([2.0, 34.7, 60.8, 35.0, 3.0])                                      # salto
    assert not cas([2.0, 3.0, 60.8, 2.5, 3.0])                                    # pointe isolée
    assert not cas([2.0, 40.0, 60.8, 40.0, 3.0], [_rz(2), _rz(40), _rz(-60.8), _rz(40), _rz(3)])   # aller-retour
    assert not cas([2.0, 40.0, 60.8, 40.0, 3.0], [_rz(2), _rx(40), _rz(60.8), _rx(-40), _rz(3)])   # axe qui change
    assert not cas([60.8, 35.0])                                                  # pas de voisin avant
