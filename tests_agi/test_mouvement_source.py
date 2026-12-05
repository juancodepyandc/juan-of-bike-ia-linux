"""Choix de la source d'un mouvement (mouvement_source.py) : réponses connues, faux générateurs et faux juges injectés.

Aucun modèle n'est chargé (tests_agi/conftest.py coupe Ollama et ComfyUI) : la lecture, la suite d'actions, les
générateurs et la vision sont des faux.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

import mouvement_source as ms
import transfert_mouvement as tm
from juge_3d import source_mouvement as sm

from test_juge_3d_source_mouvement import ACTIONS, ecrire_bvh, mouvement_lisse

LECTURE = {"source": "modele", "mouvement": "salue puis se met en garde",
           "sujets": [{"nom": None, "nature": "escrimeuse", "mouvement": "salue puis se met en garde",
                       "mouvement_en": "a person salutes then takes an en garde stance"}]}


def _bascule(images: list[dict], debut: int, angle: float = 170.0) -> list[dict]:
    for k in range(debut, len(images)):
        images[k]["LeftForeArm"] = (0.0, 0.0, angle)
    return images


# --------------------------------------------------------------------------- suite d'actions

def test_suite_d_actions_par_le_modele_injecte():
    vu = {}

    def interroger(texte):
        vu["texte"] = texte
        return json.dumps({"actions": ["a person salutes", "a person takes an en garde stance"],
                           "deplacement": False, "justification": "stays in place"})

    r = ms.suite_d_actions(LECTURE, interroger=interroger)
    assert r["source"] == "modele" and r["actions"] == ACTIONS and r["deplacement"] is False
    assert vu["texte"].endswith("a person salutes then takes an en garde stance")


def test_suite_d_actions_indisponible_ne_s_invente_pas():
    hors = ms.suite_d_actions(LECTURE, interroger=lambda t: "je ne sais pas")
    assert hors["source"] == "indisponible" and hors["actions"] == [LECTURE["sujets"][0]["mouvement_en"]]
    assert hors["deplacement"] is None and "hors contrat" in hors["motif"]

    def panne(t):
        raise ConnectionRefusedError("coupé")

    p = ms.suite_d_actions(LECTURE, interroger=panne)
    assert p["source"] == "indisponible" and "indisponible" in p["motif"]
    vide = ms.suite_d_actions({"source": "indisponible", "raison": "x"}, interroger=panne)
    assert vide["actions"] == [] and vide["motif"]


# --------------------------------------------------------------------------- réparation

def test_reparation_d_un_saut_de_torsion_bornee_et_mesuree(tmp_path):
    src = ecrire_bvh(tmp_path / "saut.bvh", _bascule(mouvement_lisse(), 52))
    r = ms.reparer_torsions(src, tmp_path / "repare.bvh")
    assert r["repare"] and r["motif"] is None, r
    assert r["ecart_positions_max_m"] <= 1e-9          # aucune position d'articulation n'a bougé
    assert r["ecart_positions_relu_max_m"] <= 1e-5     # relu après écriture à six décimales
    assert r["apres"]["sauts_restants"] == 0 and r["apres"]["utilisable"]
    assert r["avant"]["sauts_restants"] == 1
    assert r["torsions_apres"]["max_deg"] < 1e-6
    # la réparation garde le mouvement visible : l'instrument mesure le même déplacement et la même durée
    a, b = sm.mesurer(src), sm.mesurer(tmp_path / "repare.bvh")
    assert a["description"]["images"] == b["description"]["images"]


def test_saut_visible_non_repare_sans_inventer(tmp_path):
    images = mouvement_lisse()
    images[40]["LeftArm"] = (images[40]["LeftArm"][0] + 120.0, 0.0, 0.0)
    src = ecrire_bvh(tmp_path / "pic.bvh", images)
    r = ms.reparer_torsions(src, tmp_path / "x.bvh")
    assert r["repare"] is False and "inventerait" in r["motif"]
    c = ms.comparer_reparations(src, tmp_path / "cmp")
    interp = c["lois"]["interpolation_spherique_bornee"]
    assert interp["repare"] and interp["ecart_positions_max_m"] > 0.05      # elle déplace la main
    assert c["loi_retenue"] is None and "invente" not in (c["motif"] or "x")  # rien n'est retenu, c'est dit
    assert "déplacer une articulation" in c["motif"]


def test_comparaison_des_lois_retient_le_balancement_pur(tmp_path):
    # comme sur le banc : la torsion choisie par la cinématique inverse dérive lentement (3° par image jusqu'à 150°),
    # puis bascule d'un coup vers sa valeur de repos
    images = mouvement_lisse()
    for k, im in enumerate(images):
        im["LeftForeArm"] = (0.0, 0.0, 3.0 * k if k < 52 else -10.0)
    src = ecrire_bvh(tmp_path / "saut.bvh", images)
    c = ms.comparer_reparations(src, tmp_path / "cmp")
    assert c["loi_retenue"] == "balancement_pur"
    t = c["tableau"]
    assert t["balancement_pur"]["sauts_restants"] == 0 and t["balancement_pur"]["ecart_positions_max_m"] <= 1e-9
    # la continuité retire aussi le saut mais garde le demi-tour de torsion sur la suite du clip
    assert t["continuite_de_la_torsion"]["sauts_restants"] == 0
    assert t["continuite_de_la_torsion"]["torsion_relative_max_deg"] > 100.0


# --------------------------------------------------------------------------- raccord

def test_raccord_de_deux_segments_sans_saut(tmp_path):
    a = ecrire_bvh(tmp_path / "a.bvh", mouvement_lisse(60, marche_m=0.5))
    seg_b = mouvement_lisse(60)
    for im in seg_b:
        im["_racine"] = (5.0, 0.1, -2.0)                 # ailleurs, plus haut : le raccord doit le ramener
        im["LeftArm"] = (im["LeftArm"][0] + 70.0, 0.0, 0.0)
    b = ecrire_bvh(tmp_path / "b.bvh", seg_b)
    r = ms.raccorder([a, b], tmp_path / "ab.bvh")
    assert r["fait"] and r["images"] == 119
    assert r["raccords"][0]["ecart_pose_max_deg"] >= 70.0          # 70° ajoutés au bras, plus le balancement
    m = sm.mesurer(tmp_path / "ab.bvh")
    assert m["utilisable"] and m["mesures"]["sauts"]["nombre"] == 0, m["defauts"]
    cin = tm.cinematique_bvh(tm.lire_bvh(tmp_path / "ab.bvh"))
    racine = cin["positions"][:, 0]
    pas_racine = np.linalg.norm(np.diff(racine, axis=0), axis=1)
    assert pas_racine.max() < 0.02                       # pas de téléportation au raccord
    autre = ecrire_bvh(tmp_path / "c.bvh", mouvement_lisse(30), pas=1.0 / 20.0)
    assert ms.raccorder([a, autre], tmp_path / "x.bvh")["fait"] is False


# --------------------------------------------------------------------------- choix

def _candidat(tmp_path, nom, images, **k):
    p = ecrire_bvh(tmp_path / (nom + ".bvh"), images)
    return {"id": nom, "generateur": "faux", "graine": 1, "tirage": 0, "variante": "ik", "bvh": str(p),
            "voie": "phrase", **k}


def test_choix_du_meilleur_parmi_de_faux_candidats(tmp_path):
    actions = {"actions": ACTIONS, "deplacement": False}
    cands = [_candidat(tmp_path, "marche", mouvement_lisse(marche_m=3.0)),
             _candidat(tmp_path, "saut_visible", (lambda im: (im.__setitem__(40, {**im[40], "LeftArm": (
                 im[40]["LeftArm"][0] + 120.0, 0.0, 0.0)}), im)[1])(mouvement_lisse())),
             _candidat(tmp_path, "bascule", _bascule(mouvement_lisse(), 52)),
             _candidat(tmp_path, "lisse", mouvement_lisse())]
    mesures = ms.mesurer_candidats(cands, tmp_path)
    ids = [c["id"] for c in mesures]
    assert "bascule_repare" in ids                       # la bascule de torsion est réparée en un candidat de plus
    choix = ms.classer(mesures, actions)
    tab = {l["id"]: l for l in choix["tableau"]}
    assert "deplacement_non_demande" in tab["marche"]["francs"]
    assert "saut" in tab["saut_visible"]["francs"] and "saut" in tab["bascule"]["francs"]
    assert tab["bascule_repare"]["francs"] == [] and tab["lisse"]["francs"] == []
    assert choix["meilleur"]["id"] in ("lisse", "bascule_repare") and choix["aucun_ne_tient"] is False
    # la phrase vue respectée passe devant
    for c in mesures:
        if c["id"] == "bascule_repare":
            c["phrase"] = {"verdict": "respecte"}
        elif c["id"] == "lisse":
            c["phrase"] = {"verdict": "non_juge", "motif": "juge non fiable"}
    assert ms.classer(mesures, actions)["meilleur"]["id"] == "bascule_repare"
    for c in mesures:
        if c["id"] == "lisse":
            c["phrase"] = {"verdict": "ne_respecte_pas", "motif": "action non vue"}
    tab2 = {l["id"]: l for l in ms.classer(mesures, actions)["tableau"]}
    assert "phrase_non_respectee" in tab2["lisse"]["francs"]


def test_aucun_candidat_ne_tient_rend_le_moins_mauvais(tmp_path):
    actions = {"actions": ACTIONS, "deplacement": False}
    cands = [_candidat(tmp_path, "marche", mouvement_lisse(marche_m=3.0)),
             _candidat(tmp_path, "marche_et_saut", _bascule(mouvement_lisse(marche_m=3.0), 30))]
    choix = ms.classer(ms.mesurer_candidats(cands, tmp_path, reparer=False), actions)
    assert choix["meilleur"] is None and choix["aucun_ne_tient"] is True
    assert choix["moins_mauvais"]["id"] == "marche"
    assert "aucun candidat ne tient" in choix["motif"] and "tailles de son départ" in choix["motif"]


# --------------------------------------------------------------------------- générateurs et chaîne complète

def test_generateur_momask_injecte_copie_les_deux_variantes(tmp_path):
    origine = tmp_path / "gen"
    origine.mkdir()

    def faux_momask(prompt, ext, repeat_times, gpu_id, timeout_s, seed, motion_length):
        cands = []
        for i in range(repeat_times):
            ik = ecrire_bvh(origine / ("sample0_repeat%d_len90_ik.bvh" % i), mouvement_lisse())
            ecrire_bvh(origine / ("sample0_repeat%d_len90.bvh" % i), mouvement_lisse())
            cands.append({"index": i, "length": 90, "bvh_ik": str(ik), "joints_ik": None})
        return {"ok": True, "candidates": cands}

    g = ms.GenerateurMoMask(generer=faux_momask)
    r = g.generer("a person waves", 7, 2, tmp_path / "sortie")
    assert r["ok"] and len(r["candidats"]) == 4
    assert {c["variante"] for c in r["candidats"]} == {"ik", "brut"} and all(c["graine"] == 7 for c in r["candidats"])
    assert all(Path(c["bvh"]).is_file() for c in r["candidats"])
    echec = ms.GenerateurMoMask(generer=lambda *a, **k: {"ok": False, "error": "CUDA error: out of memory"})
    e = echec.generer("x", 1, 1, tmp_path / "e")
    assert e["ok"] is False and "out of memory" in e["motif"] and e["candidats"] == []


class _FauxGenerateur:
    def __init__(self, nom, fabrique):
        self.nom, self.fabrique, self.appels = nom, fabrique, []

    def disponible(self):
        return True, ""

    def generer(self, texte, graine, nombre, dossier, duree_s=None):
        self.appels.append((texte, graine, nombre))
        Path(dossier).mkdir(parents=True, exist_ok=True)
        cands = []
        for t in range(nombre):
            p = ecrire_bvh(Path(dossier) / ("%s_g%d_t%d.bvh" % (self.nom, graine, t)), self.fabrique(texte, graine, t))
            cands.append({"generateur": self.nom, "graine": graine, "tirage": t, "variante": "ik", "bvh": str(p),
                          "texte": texte})
        return {"ok": True, "candidats": cands, "motif": None}


def test_chaine_complete_avec_faux_modeles(tmp_path):
    # générateur A : marche (défaut franc : la demande reste sur place) ; générateur B : bascule de torsion au 1er
    # tirage, lisse au second
    a = _FauxGenerateur("a", lambda texte, g, t: mouvement_lisse(marche_m=3.0))
    b = _FauxGenerateur("b", lambda texte, g, t: _bascule(mouvement_lisse(), 40) if t == 0 else mouvement_lisse())

    def interroger(texte):
        return json.dumps({"actions": ACTIONS, "deplacement": False})

    def vision(images, question):
        nom = Path(images[0]).name
        vues = "temoin_fige" not in nom
        ordre = [[1, 2], [6, 7]] if "temoin_inverse" not in nom else [[6, 7], [1, 2]]
        return {"actions": [{"rang": i + 1, "visible": vues, "instants": ordre[i] if vues else []} for i in range(2)],
                "se_deplace": False}

    r = ms.choisir_la_source("une escrimeuse qui salue puis se met en garde", tmp_path, lire=lambda d: LECTURE,
                             interroger_texte=interroger, vision=vision, generateurs=[a, b], graines=(1,), tirages=2)
    assert r["meilleur"] is not None and r["meilleur"]["generateur"] == "b"
    assert r["meilleur"]["phrase"] == "respecte"
    assert (tmp_path / "choix.json").is_file()
    tab = {l["id"]: l for l in r["choix"]["tableau"]}
    assert any("deplacement_non_demande" in l["francs"] for l in tab.values() if l["generateur"] == "a")
    # la phrase enchaîne deux actions : chaque action est aussi générée seule, puis raccordée
    assert [x[0] for x in b.appels][-2:] == ACTIONS
    assert r["segments"] and any(s["fait"] for s in r["segments"])


def test_chaine_conserve_les_candidats_si_un_moteur_echoue(tmp_path):
    def panne(*args):
        raise RuntimeError("moteur indisponible")

    a = _FauxGenerateur("a", panne)
    b = _FauxGenerateur("b", lambda *args: mouvement_lisse())
    rapport = ms.choisir_la_source(
        "x", tmp_path, lecture=LECTURE,
        interroger_texte=lambda texte: {"actions": ["a person salutes"], "deplacement": False},
        generateurs=[a, b], graines=(1,), tirages=1,
    )
    assert rapport["meilleur"]["generateur"] == "b"
    assert rapport["generateurs"]["a"]["appels"][0]["motif"] == "RuntimeError: moteur indisponible"


def test_chaine_sans_vision_ne_passe_jamais_pour_un_succes(tmp_path):
    b = _FauxGenerateur("b", lambda texte, g, t: mouvement_lisse())
    r = ms.choisir_la_source("x", tmp_path, lire=lambda d: LECTURE,
                             interroger_texte=lambda t: json.dumps({"actions": ["a person salutes"],
                                                                     "deplacement": False}),
                             vision=None, generateurs=[b], graines=(1,), tirages=1)
    assert r["meilleur"]["phrase"] == "non_juge"
    assert "n'a pas été vu respecter la phrase" in r["motif"]


def test_convention_des_rotations_choisie_par_la_mesure(tmp_path):
    """Les rotations d'un générateur, écrites en lignes et en colonnes : seule la bonne retombe sur ses positions."""
    src = ecrire_bvh(tmp_path / "vrai.bvh", mouvement_lisse())
    b = tm.lire_bvh(src)
    cin = tm.cinematique_bvh(b)
    loc = tm.locales_depuis_monde(cin["rotations"], b["parents"])
    ms.ecrire_bvh(b, loc, cin["positions"][:, 0], tmp_path / "lignes.bvh")
    ms.ecrire_bvh(b, np.swapaxes(loc, -1, -2), cin["positions"][:, 0], tmp_path / "colonnes.bvh")
    # le générateur rend la position absolue du bassin (le canal de la racine, sans son décalage)
    np.savez(tmp_path / "g.npz", positions=cin["positions"] - b["decalages"][0], cadence=30.0)
    r = ms.choisir_convention_rotations(tmp_path / "g.npz", tmp_path / "lignes.bvh", tmp_path / "colonnes.bvh")
    assert r["convention"] == "lignes" and r["bvh"].endswith("lignes.bvh")
    assert r["ecarts"]["lignes"]["ecart_moyen_m"] <= 1e-4 < r["ecarts"]["colonnes"]["ecart_moyen_m"]


def test_fiabilite_du_juge_matrice_d_appariement(tmp_path):
    planches = {"saluer": {"source": str(ecrire_bvh(tmp_path / "s.bvh", mouvement_lisse()))},
                "marcher": {"source": str(ecrire_bvh(tmp_path / "m.bvh", mouvement_lisse(marche_m=3.0)))}}
    actions = {"saluer": {"texte_en": "a person salutes then takes an en garde stance", "actions": ACTIONS},
               "marcher": {"texte_en": "a person walks forward", "actions": ["a person walks forward"]}}

    def oui_a_tout(images, question):
        n = question.count("\n1)") + question.count("\n2)")
        return {"actions": [{"rang": i + 1, "visible": True, "instants": [i + 1]} for i in range(n)],
                "se_deplace": False}

    r = ms.fiabilite_du_juge(planches, actions, tmp_path / "f1", oui_a_tout)
    assert r["separe"] is False and r["acceptation_hors_diagonale"] == 1.0
    assert "ne sépare pas" in r["motif"]

    def juste(images, question):
        nom = Path(images[0]).name
        demande = "saluer" if nom.startswith("saluer") else "marcher"
        sienne = ("en garde" in question) == (demande == "saluer")
        n = 2 if "en garde" in question else 1
        if "temoin_fige" in nom:
            sienne = False
        ordre = [[1], [6]] if "temoin_inverse" not in nom else [[6], [1]]
        return {"actions": [{"rang": i + 1, "visible": sienne, "instants": ordre[i] if sienne else []}
                            for i in range(n)], "se_deplace": False}

    r2 = ms.fiabilite_du_juge(planches, actions, tmp_path / "f2", juste)
    assert r2["acceptation_diagonale"] == 1.0 and r2["acceptation_hors_diagonale"] == 0.0
    assert r2["temoins_tenus"] is True and r2["separe"] is True and r2["motif"] is None


def test_deplacement_demande_mais_absent_ecarte_le_candidat(tmp_path):
    """Loi du déplacement dans les deux sens : une demande qui déplace le sujet écarte un sujet resté sur place."""
    cands = [_candidat(tmp_path, "sur_place", mouvement_lisse()),
             _candidat(tmp_path, "avance", mouvement_lisse(marche_m=3.0))]
    mesures = ms.mesurer_candidats(cands, tmp_path, reparer=False)
    choix = ms.classer(mesures, {"actions": ["a person walks forward"], "deplacement": True})
    tab = {l["id"]: l for l in choix["tableau"]}
    assert "deplacement_absent" in tab["sur_place"]["francs"]
    assert tab["avance"]["francs"] == [] and choix["meilleur"]["id"] == "avance"
    # sans lecture du déplacement (modèle indisponible : None), aucune des deux lois ne s'applique
    tab = {l["id"]: l for l in ms.classer(mesures, {"actions": ["x"], "deplacement": None})["tableau"]}
    assert tab["sur_place"]["francs"] == [] and tab["avance"]["francs"] == []


def test_motionstreamer_generation_puis_conversion_avec_faux_environnements(tmp_path):
    """La part carte (génération des .npz, une suite d'actions comprise) puis la part processeur (BVH sur le
    squelette de MoMask) : la convention des rotations est choisie par la mesure avec l'ordre que le convertisseur
    dit ; une génération qui ne produit rien est dite, jamais un succès."""
    modele = ecrire_bvh(tmp_path / "modele.bvh", mouvement_lisse())
    b = tm.lire_bvh(modele)
    cin = tm.cinematique_bvh(b)
    loc = tm.locales_depuis_monde(cin["rotations"], b["parents"])
    vus = {}

    def executer(env, dossier, programme, spec, journal, delai_s):
        vus.setdefault(env, []).append(spec)
        if env == ms.MOTIONSTREAMER_ENV:
            for t in spec["travaux"]:
                np.savez(t["sortie"], positions=cin["positions"] - b["decalages"][0], cadence=30.0,
                         bornes_images=np.asarray([40 * (i + 1) for i in range(len(t["textes"]))]))
            return 0, "MSTREAM_FIN"
        for t in spec["travaux"]:
            s = t["sorties"]
            ms.ecrire_bvh(b, loc, cin["positions"][:, 0], s["rotations"])
            ms.ecrire_bvh(b, np.swapaxes(loc, -1, -2), cin["positions"][:, 0], s["rotations_t"])
            for v in ("ik", "brut"):
                ms.ecrire_bvh(b, loc, cin["positions"][:, 0], s[v])
        return 0, "ORDRE_DES_ARTICULATIONS %s\nCONVERSION_OK" % json.dumps(list(range(len(b["noms"]))))

    g = ms.GenerateurMotionStreamer(executer=executer)
    lat = g.generer_latents([{"texte": "a person salutes", "graine": 1, "cle": "phrase"},
                             {"textes": ACTIONS, "graine": 1, "cle": "suite"}], tmp_path / "ms")
    assert lat["ok"] and lat["manques"] == []
    assert vus[ms.MOTIONSTREAMER_ENV][0]["travaux"][1]["textes"] == ACTIONS
    r = g.convertir(lat["travaux"], tmp_path / "ms")
    assert r["ok"] and r["refus"] == []
    rot = [c for c in r["candidats"] if c["variante"] == "rotations"]
    assert len(rot) == 2 and all(c["convention"]["convention"] == "lignes" for c in rot)
    assert all(c["convention"]["ecarts"]["lignes"]["appariement"] == "ordre du convertisseur" for c in rot)
    suite = [c for c in rot if c["cle"] == "suite"][0]
    assert suite["bornes_images"] == [40, 80] and suite["texte"] == " | ".join(ACTIONS)
    index = ms._indexer_motionstreamer([], r["candidats"])
    assert {c["voie"] for c in index} == {"phrase", "suite_latente"}
    rien = ms.GenerateurMotionStreamer(executer=lambda *a, **k: (1, "CUDA error: out of memory"))
    e = rien.generer_lot([{"texte": "x", "graine": 1}], tmp_path / "vide")
    assert e["ok"] is False and "out of memory" in e["motif"] and e["candidats"] == []


def test_lignes_de_commande_convertir_puis_choisir_sans_fiabilite(tmp_path, monkeypatch):
    """Banc du 28/11/2026 : l'étape « convertir » plantait sur l'index (KeyError 'id') après avoir converti ; et un
    choix dont la fiabilité du juge n'a pas été mesurée rend la phrase « non jugé », jamais un succès."""
    modele = ecrire_bvh(tmp_path / "modele.bvh", mouvement_lisse())
    b = tm.lire_bvh(modele)
    cin = tm.cinematique_bvh(b)
    loc = tm.locales_depuis_monde(cin["rotations"], b["parents"])
    dossier = tmp_path / "demande"
    (dossier / "motionstreamer").mkdir(parents=True)
    npz = dossier / "motionstreamer" / "motionstreamer_phrase_g1.npz"
    np.savez(npz, positions=cin["positions"] - b["decalages"][0], cadence=30.0, bornes_images=np.asarray([40]))
    (dossier / "motionstreamer" / "travaux_motionstreamer.json").write_text(json.dumps([
        {"textes": ["a person salutes"], "texte": "a person salutes", "graine": 1, "sortie": str(npz),
         "base": "motionstreamer_phrase_g1", "cle": "phrase"}]), encoding="utf-8")

    def executer(env, d, programme, spec, journal, delai_s):
        for t in spec["travaux"]:
            for v, chemin in t["sorties"].items():
                ms.ecrire_bvh(b, np.swapaxes(loc, -1, -2) if v == "rotations_t" else loc, cin["positions"][:, 0],
                              chemin)
        return 0, "ORDRE_DES_ARTICULATIONS %s\nCONVERSION_OK" % json.dumps(list(range(len(b["noms"]))))

    monkeypatch.setattr(ms, "_executer_dans_env", executer)
    assert ms.main(["convertir", "--dossier", str(dossier)]) == 0
    conv = json.loads((dossier / "conversion_motionstreamer.json").read_text(encoding="utf-8"))
    assert conv["ok"] and "motionstreamer_phrase_g1_rotations" in conv["candidats"]
    index = json.loads((dossier / "candidats.json").read_text(encoding="utf-8"))
    assert {c["variante"] for c in index} == {"rotations", "ik", "brut"} and all(c["id"] for c in index)
    actions = tmp_path / "actions.json"
    actions.write_text(json.dumps({"texte_en": "a person salutes", "actions": ["a person salutes"],
                                   "deplacement": False}), encoding="utf-8")
    assert ms.main(["mesurer", "--dossier", str(dossier)]) == 0
    assert ms.main(["choisir", "--dossier", str(dossier), "--actions", str(actions),
                    "--fiabilite", str(tmp_path / "absente.json")]) == 0
    choix = json.loads((dossier / "choix.json").read_text(encoding="utf-8"))
    assert choix["meilleur"] is not None
    assert {l["phrase"] for l in choix["tableau"]} == {"non_juge"}
    assert "non mesurée" in choix["motif"]
    # avec l'évaluateur texte↔mouvement : la distance de chaque candidat utilisable entre dans le choix
    vus = {}

    def correspondance(mesures, texte, evaluateur):
        vus["texte"] = texte
        for k, c in enumerate(m for m in mesures if m["mesure"].get("utilisable")):
            c["correspondance"] = {"distance": 3.0 + k, "rang": k + 1}
        return {"mesurable": True}

    monkeypatch.setattr(ms, "_correspondance", correspondance)
    assert ms.main(["choisir", "--dossier", str(dossier), "--actions", str(actions), "--correspondance"]) == 0
    choix = json.loads((dossier / "choix.json").read_text(encoding="utf-8"))
    assert vus["texte"] == "a person salutes" and choix["correspondance"]["mesurable"]
    assert choix["meilleur"]["distance_phrase"] == 3.0
    assert any(c.get("correspondance") for c in json.loads((dossier / "mesures.json").read_text(encoding="utf-8")))


def test_actions_enchainees_non_jugees_la_voie_segments_passe_devant(tmp_path):
    """Une phrase de deux actions dont le respect n'est pas vu : le raccord (une action par morceau) passe devant un
    tirage de la phrase entière moins coûteux ; une phrase d'une action garde le seul ordre du coût ; une phrase vue
    respectée passe devant tout."""
    lisse = _candidat(tmp_path, "phrase_lisse", mouvement_lisse())
    lisse["voie"] = "phrase"
    raccord = _candidat(tmp_path, "raccord", mouvement_lisse())
    raccord["voie"] = "segments"
    mesures = ms.mesurer_candidats([lisse, raccord], tmp_path, reparer=False)
    mesures[1]["mesure"]["mesures"]["figees"]["part"] = 0.05      # le raccord coûte plus (images dupliquées)
    assert ms._cout(mesures[1]["mesure"]) > ms._cout(mesures[0]["mesure"])
    deux = {"actions": ACTIONS, "deplacement": False}
    c = ms.classer(mesures, deux)
    assert c["classement"][0] == "raccord" and "segments" in c["loi_de_classement"]
    une = {"actions": ACTIONS[:1], "deplacement": False}
    couts = {l["id"]: l["cout"] for l in ms.classer(mesures, une)["tableau"]}
    assert ms.classer(mesures, une)["classement"][0] == min(couts, key=couts.get)
    vue = [dict(m) for m in mesures]
    vue[0]["phrase"] = {"verdict": "respecte"}
    assert ms.classer(vue, deux)["meilleur"]["id"] == "phrase_lisse"


def test_rotations_hymotion_rend_les_rotations_locales_et_les_positions_de_smplx(tmp_path):
    """Variante « rotations » de HY-Motion : rotations locales (22, ordre SMPL) et positions que SMPL-X rend pour les
    mêmes poses ; le bassin porte sa position absolue. Demande les modèles SMPL-X (sinon le test est sauté)."""
    import pytest
    import hymotion_to_bvh as h2b
    if not (h2b.SMPLX_DIR / "smplx").is_dir():
        pytest.skip("modèles SMPL-X absents")
    pytest.importorskip("smplx")
    n = 12
    poses = np.zeros((n, 156), dtype=np.float32)
    poses[:, 3 * 18 + 2] = np.linspace(0.0, 1.2, n)          # coude gauche (articulation 18) qui se plie
    trans = np.zeros((n, 3), dtype=np.float32)
    trans[:, 2] = np.linspace(0.0, 0.5, n)
    src = tmp_path / "brut.npz"
    np.savez(src, poses=poses, trans=trans, betas=np.zeros((1, 16), np.float32), gender=np.array(["neutral"]))
    d = np.load(ms.rotations_hymotion(src, tmp_path / "r.npz"))
    assert d["rotations"].shape == (n, 22, 3, 3) and d["positions"].shape == (n, 22, 3)
    assert np.allclose(d["translation"], d["positions"][:, 0])
    assert np.allclose(d["rotations"][:, 0], np.eye(3), atol=1e-5)          # aucune rotation globale
    assert float(d["cadence"]) == 30.0
