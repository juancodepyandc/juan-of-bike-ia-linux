"""Mécanismes : pièce traversante, liaisons glissière / pivot / hélicoïdale, cohérence cinématique.

Lectures écrites à la main (aucun modèle de langage) : chaque test a une réponse connue — un diamètre d'alésage
fixé par ISO 286 ou par le jeu du procédé, une course, une avance d'un pas par tour, un refus avec son motif.
Toutes les mesures portent sur les solides construits et les fichiers écrits.
"""
from __future__ import annotations

import copy
import json
import math
import struct
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application import engineering_standards as normes  # noqa: E402
from application.engineering_assembly import (ErreurConception, ajustement_iso286, concevoir_mecanisme,  # noqa: E402
                                              decomposer_contenants, developper_motifs, normaliser, placer,
                                              rotation_axe, matrice_vers_3x4, solide_filete, specification_filetage,
                                              translation, volume, cylindre, boite)
from application.engineering_requirements import lire_exigences  # noqa: E402


def _placer(ex):
    d = []
    g = decomposer_contenants(developper_motifs(normaliser(copy.deepcopy(ex)), d), d)
    return g, placer(g, d), d


def _rayon_alesage(solide, centre, axe, radial):
    """Rayon mesuré de l'alésage : rayon lancé depuis l'axe jusqu'à la première paroi."""
    p0 = np.asarray(centre, dtype=float)
    p1 = p0 + np.asarray(radial, dtype=float) * 100.0
    hits = solide.ray_cast(tuple(p0), tuple(p1))
    return float(hits[0].distance) * 100.0


def _glb(chemin):
    raw = Path(chemin).read_bytes()
    n = struct.unpack_from("<I", raw, 12)[0]
    return json.loads(raw[20:20 + n]), raw[20 + n + 8:]


def _tige_dans_bloc(procede, liaison, **options):
    return {"titre": "Tige dans un bloc", "procede": procede, "matiere": "pla" if procede.startswith("impression") else "aluminium",
            "pieces": [{"id": "bloc", "nom": "Bloc", "forme": "bloc", "dimensions_mm": [40, 30, 30], "origine": "fabrique"},
                       {"id": "tige", "nom": "Tige", "forme": "cylindre", "dimensions_mm": [8, 60], "origine": "fabrique",
                        "position": {"par_rapport_a": "bloc", "cote": "traverse", "axe": "x"}}],
            "liaisons": [{"entre": ["tige", "bloc"], "type": liaison, **options}]}


# --------------------------------------------------------------------------- normes

def test_ajustements_iso286_aux_valeurs_des_tables():
    g = ajustement_iso286(12.0, "glissant")          # H7/g6, 10–18 mm : trou 0/+18 µm, arbre −6/−17 µm
    assert g["ajustement"] == "H7/g6" and g["jeu_min_mm"] == pytest.approx(0.006) and g["jeu_max_mm"] == pytest.approx(0.035)
    t = ajustement_iso286(8.0, "tournant")           # H8/f7, 6–10 : trou 0/+22, arbre −13/−28
    assert t["jeu_min_mm"] == pytest.approx(0.013) and t["jeu_max_mm"] == pytest.approx(0.050)
    s = ajustement_iso286(8.0, "serre")              # H7/p6, 6–10 : trou 0/+15, arbre +15/+24 → serrage 0 à 24 µm
    assert s["jeu_min_mm"] == pytest.approx(-0.024) and s["jeu_max_mm"] == pytest.approx(0.0)


def test_filetages_normalises():
    tr = specification_filetage(11.6)                # Tr12×3 : ISO 2904, ac = 0,25
    assert specification_filetage(11.0)["d"] == 10.0  # à égale distance : le plus petit nominal
    assert tr["designation"] == "Tr12×3" and tr["d3"] == pytest.approx(12 - 2 * (1.5 + 0.25)) and tr["D4"] == pytest.approx(12.5)
    m = specification_filetage(8.2, "metrique")
    assert m["designation"] == "M8" and m["pas"] == 1.25 and m["d3"] == pytest.approx(8 - 1.226869 * 1.25, abs=1e-3)
    assert specification_filetage(16, pas=2.2)["pas"] == 2.0          # pas ramené au plus proche de la série


# --------------------------------------------------------------------------- 1. tige dans un bloc

@pytest.mark.parametrize("procede,liaison,options,diametre", [
    ("impression_fdm", "pivot", {"arret_axial": False}, 8.0 + 0.45),       # jeu de rotation FDM > H8/f7 (31,5 µm)
    ("usinage", "pivot", {"arret_axial": False}, 8.0 + 0.05),              # usinage : 0,05 mm > H8/f7 moyen
    ("impression_fdm", "glissiere", {"course_mm": 5}, 8.0 + 0.40),         # glissant FDM
    ("impression_fdm", "emmanchement", {}, 8.0 - 0.10),                    # serrage FDM > H7/p6 moyen (12 µm)
])
def test_tige_dans_un_bloc_alesage_au_bon_diametre(procede, liaison, options, diametre):
    g, pieces, decisions = _placer(_tige_dans_bloc(procede, liaison, **options))
    bloc, tige = pieces["bloc"], pieces["tige"]
    for radial in ((0, 0, 1), (0, 1, 0), (0, -0.70710678, 0.70710678)):
        assert 2 * _rayon_alesage(bloc.solide, tige.centre, (1, 0, 0), radial) == pytest.approx(diametre, abs=0.03)
    commun = volume(bloc.solide ^ tige.solide)
    if diametre >= 8.0:
        assert commun <= 0.05                                              # aucune interpénétration
    else:
        attendu = math.pi * 8.0 * 0.05 * 40.0                              # anneau de serrage sur la traversée
        assert commun == pytest.approx(attendu, rel=0.1)
    assert any("alésage" in d["decision"] for d in decisions)


# --------------------------------------------------------------------------- 2. coulisseau sur guidage

def _coulisseau(course, butee=False):
    ex = {"titre": "Coulisseau", "procede": "impression_fdm", "matiere": "petg",
          "pieces": [{"id": "rail", "nom": "Guidage", "forme": "bloc", "dimensions_mm": [200, 40, 10], "origine": "fabrique"},
                     {"id": "chariot", "nom": "Chariot", "forme": "bloc", "dimensions_mm": [40, 40, 20], "origine": "fabrique",
                      "position": {"par_rapport_a": "rail", "cote": "dessus", "alignement": {"x": "min"}}}],
          "liaisons": [{"entre": ["rail", "chariot"], "type": "glissiere", "axe": "x", "course_mm": course}]}
    if butee:
        ex["pieces"].append({"id": "butee", "nom": "Butée", "forme": "bloc", "dimensions_mm": [10, 40, 20], "origine": "fabrique",
                             "position": {"par_rapport_a": "rail", "cote": "dessus", "alignement": {"x": "max"},
                                          "decalage_mm": [-40, 0, 0]}})
        ex["liaisons"].append({"entre": ["rail", "butee"], "type": "colle"})
    return ex


def test_coulisseau_sur_son_guidage_avec_sa_course():
    g, pieces, decisions = _placer(_coulisseau(100))
    [l] = [x for x in g["liaisons"] if x["type"] == "glissiere"]
    meca = l["_mecanisme"]
    assert meca["degre_de_liberte"] == "translation" and meca["course_mm"] == pytest.approx(100.0)
    assert meca["axe"] == pytest.approx([1.0, 0.0, 0.0])
    gl = l["_glissiere"]
    assert gl["guide"] == "rail" and gl["coulisseau"] == "chariot"
    # rail en saillie sur le guidage, rainure dans le chariot, au jeu glissant FDM, sans se toucher
    assert gl["jeu_mm"] == pytest.approx(0.40)
    assert volume(pieces["rail"].solide) > 200 * 40 * 10
    assert volume(pieces["chariot"].solide) < 40 * 40 * 20
    for dx in (0.0, 50.0, 100.0):
        bouge = pieces["chariot"].solide.transform(matrice_vers_3x4(translation([dx, 0, 0])))
        assert volume(bouge ^ pieces["rail"].solide) <= 0.05
    [chaine] = g["_mecanismes"]
    assert chaine["pilotes"][0]["intervalle"] == pytest.approx([0.0, 100.0])


def test_course_insuffisante_refusee_avec_la_butee_qui_gene():
    with pytest.raises(ErreurConception) as e:
        _placer(_coulisseau(150, butee=True))            # 200 − 40 (chariot) − 40 (butée à 40 mm du bout) − 10 = 110 libres
    assert "course insuffisante" in str(e.value) and "butee" in str(e.value)
    g, _, _ = _placer(_coulisseau(100, butee=True))
    assert g["_mecanismes"][0]["pilotes"][0]["intervalle"][1] == pytest.approx(100.0)


# --------------------------------------------------------------------------- 3. vis-écrou : un tour avance d'un pas

def _vis_ecrou(pas=None, sens=None):
    l = {"entre": ["vis", "ecrou"], "type": "helicoidale", "course_mm": 20}
    if pas:
        l["pas_mm"] = pas
    if sens:
        l["sens"] = sens
    return {"titre": "Vis et écrou", "procede": "impression_fdm", "matiere": "pla",
            "pieces": [{"id": "ecrou", "nom": "Écrou", "forme": "bloc", "dimensions_mm": [40, 30, 40], "origine": "fabrique"},
                       {"id": "vis", "nom": "Vis", "forme": "cylindre", "dimensions_mm": [16, 120], "origine": "fabrique",
                        "position": {"par_rapport_a": "ecrou", "cote": "traverse", "axe": "y", "sortie": "arriere",
                                     "depassement_mm": 20}}],
            "liaisons": [l]}


@pytest.mark.parametrize("pas,sens,avance", [(None, None, 4.0), (2.0, None, 2.0), (None, "gauche", -4.0)])
def test_un_tour_de_vis_avance_d_un_pas(pas, sens, avance):
    g, pieces, _ = _placer(_vis_ecrou(pas, sens))
    [l] = g["liaisons"]
    assert l["_filetage"]["designation"].startswith(f"Tr16×{abs(avance):g}")
    assert l["_mecanisme"]["avance_par_tour_mm"] == pytest.approx(avance)
    [pil] = g["_mecanismes"][0]["pilotes"]
    [mv] = pil["mouvements"].values()
    assert mv["rotation_par_unite_deg"] == pytest.approx(1.0)
    assert 360.0 * mv["translation_par_unite_mm"] == pytest.approx(avance)
    # course de 20 mm : 5 tours d'un Tr16×4
    assert abs(pil["intervalle"][1] - pil["intervalle"][0]) * abs(avance) / 360.0 == pytest.approx(20.0)


def test_filet_reel_invariant_par_le_mouvement_helicoidal_et_ecrou_sans_interference():
    spec = specification_filetage(12.0)                  # Tr12×3
    P = spec["pas"]
    axe = np.array([0.0, 0.0, 1.0])
    vis = solide_filete(spec, 30.0, (0, 0, 0), axe)
    fenetre = cylindre(8.0, 18.0, axe, (0, 0, 15.0))
    for angle in (90.0, 360.0):
        M = translation(axe * P * angle / 360.0) @ rotation_axe(axe, math.radians(angle), (0, 0, 0))
        deplacee = vis.transform(matrice_vers_3x4(M))
        diff = volume((deplacee ^ fenetre) - (vis ^ fenetre)) + volume((vis ^ fenetre) - (deplacee ^ fenetre))
        assert diff < 0.01 * volume(vis ^ fenetre)       # le filet se superpose à lui-même : un tour = un pas
    jeu = 0.3
    ecrou = boite([30, 30, 12], (0, 0, 15.0)) - solide_filete(spec, 6 * P, (0, 0, 15.0 - 3 * P), axe, jeu_radial=jeu)
    for angle in (0.0, 45.0, 200.0, 720.0):
        M = translation(axe * P * angle / 360.0) @ rotation_axe(axe, math.radians(angle), (0, 0, 0))
        assert volume(vis.transform(matrice_vers_3x4(M)) ^ ecrou) < 0.05
    # une translation seule d'un demi-pas, elle, fait entrer les filets l'un dans l'autre : l'écrou est vraiment taraudé
    assert volume(vis.transform(matrice_vers_3x4(translation(axe * P / 2))) ^ ecrou) > 50.0


# --------------------------------------------------------------------------- 4. serre-pièce complet

SERRE = {"titre": "Serre-pièce à vis", "procede": "impression_fdm", "matiere": "pla",
         "pieces": [
             {"id": "base", "nom": "Semelle", "forme": "bloc", "dimensions_mm": [60, 160, 12], "origine": "fabrique"},
             {"id": "mors_fixe", "nom": "Mors fixe", "forme": "bloc", "dimensions_mm": [60, 22, 40], "origine": "fabrique",
              "position": {"par_rapport_a": "base", "cote": "dessus", "alignement": {"y": "max"}}},
             {"id": "mors_mobile", "nom": "Mors mobile", "forme": "bloc", "dimensions_mm": [60, 22, 40], "origine": "fabrique",
              "position": {"par_rapport_a": "base", "cote": "dessus", "alignement": {"y": "min"}, "decalage_mm": [0, 40, 0]}},
             {"id": "vis", "nom": "Vis de manœuvre", "forme": "cylindre", "dimensions_mm": [12, 140], "origine": "fabrique",
              "position": {"par_rapport_a": "mors_fixe", "cote": "traverse", "axe": "y", "sortie": "arriere",
                           "depassement_mm": 0}},
             {"id": "poignee", "nom": "Bouton de manœuvre", "forme": "cylindre", "dimensions_mm": [26, 14], "axe": "y",
              "origine": "fabrique", "position": {"par_rapport_a": "vis", "cote": "avant", "decalage_mm": [0, 12, 0]}}],
         "liaisons": [
             {"entre": ["base", "mors_fixe"], "type": "colle", "demontable": False},
             {"entre": ["base", "mors_mobile"], "type": "glissiere", "axe": "y", "course_mm": 45},
             {"entre": ["vis", "mors_fixe"], "type": "helicoidale"},
             {"entre": ["vis", "mors_mobile"], "type": "pivot"},
             {"entre": ["vis", "poignee"], "type": "emmanchement", "demontable": False}]}


@pytest.fixture(scope="module")
def serre(tmp_path_factory):
    d = tmp_path_factory.mktemp("serre")
    return concevoir_mecanisme(copy.deepcopy(SERRE), d, rendre_f3d=False), d


def test_serre_piece_se_construit_et_sa_course_est_verifiee(serre):
    rapport, _ = serre
    assert rapport["verdict"] == "conforme", {k: v for k, v in rapport["controles"].items() if not v["ok"]}
    meca = rapport["controles"]["mecanisme"]
    assert meca["ok"] and meca["balayages"][0]["positions_verifiees"] >= 100 and meca["balayages"][0]["collision"] is None
    par_type = {l["type"]: l for l in rapport["liaisons"]}
    assert par_type["glissiere"]["calculs"]["mecanisme"]["course_mm"] == pytest.approx(45.0)
    hel = par_type["helicoidale"]["calculs"]
    assert hel["filetage"]["designation"] == "Tr12×3" and hel["mecanisme"]["avance_par_tour_mm"] == pytest.approx(3.0)
    assert hel["mecanisme"]["course_mm"] == pytest.approx(45.0)
    assert hel["irreversible"] is True                    # hélice 4,9° < frottement : la vis tient le serrage seule
    assert "ISO 2338" in json.dumps(rapport["nomenclature"]["quincaillerie"], ensure_ascii=False)
    # montage réel : le mors glisse sur son rail, la vis entre par l'avant, la goupille par le dessus
    textes = [e["texte"] for e in rapport["gamme"]]
    assert textes.index(next(t for t in textes if t.startswith("Monter Mors mobile"))) < \
        textes.index(next(t for t in textes if t.startswith("Monter Vis")))
    assert rapport["controles"]["montage"]["ok"] and rapport["controles"]["interferences"]["ok"]


def test_serre_piece_exports_lisibles_et_mors_qui_avance_au_pas(serre):
    rapport, d = serre
    assert rapport["relecture_glb"]["maillages"] == rapport["relecture_glb"]["maillages_fermes"]
    doc, binaire = _glb(rapport["fichiers"]["mecanisme"])
    assert doc["extras"]["aurora_mecanisme"]["filets_reels"][0]["filetage"] == "Tr12×3"
    [anim] = doc["animations"]
    noeuds = {i: n for i, n in enumerate(doc["nodes"])}
    porteurs = {c["target"]["node"]: {} for c in anim["channels"]}

    def lire(acc):
        a = doc["accessors"][acc]
        v = doc["bufferViews"][a["bufferView"]]
        n = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[a["type"]]
        return np.frombuffer(binaire, dtype=np.float32, count=a["count"] * n, offset=v["byteOffset"]).reshape(a["count"], n)
    for c in anim["channels"]:
        s = anim["samplers"][c["sampler"]]
        porteurs[c["target"]["node"]][c["target"]["path"]] = (lire(s["input"])[:, 0], lire(s["output"]))
    vis = next(i for i, n in noeuds.items() if n.get("name", "").startswith("corps:") and "vis" in json.dumps(n["extras"]))
    mors = next(i for i, n in noeuds.items() if n.get("name", "").startswith("corps:") and "mors_mobile" in json.dumps(n["extras"]))
    t, rot = porteurs[vis]["rotation"]
    _, pos = porteurs[vis]["translation"]
    _, pos_mors = porteurs[mors]["translation"]
    angle = np.array([2 * math.degrees(math.atan2(np.linalg.norm(q[:3]), q[3])) for q in rot])
    # rotation cumulée (les quaternions repassent par 0 à chaque tour) : mesurée clé par clé
    cumul = np.concatenate([[0.0], np.cumsum(np.abs(((np.diff(angle) + 180) % 360) - 180))])
    k = int(np.argmin(np.abs(cumul - 360.0)))
    avance_vis = float(np.linalg.norm(pos[k] - pos[0])) * 1000.0
    avance_mors = float(np.linalg.norm(pos_mors[k] - pos_mors[0])) * 1000.0
    assert cumul[k] == pytest.approx(360.0, abs=1.0)
    assert avance_vis == pytest.approx(3.0, abs=0.01) and avance_mors == pytest.approx(3.0, abs=0.01)
    fin = int(np.argmax(np.linalg.norm(pos_mors - pos_mors[0], axis=1)))
    assert float(np.linalg.norm(pos_mors[fin] - pos_mors[0])) * 1000.0 == pytest.approx(45.0, abs=0.01)


# --------------------------------------------------------------------------- 5. refus motivés

def test_refus_axe_non_parallele():
    ex = copy.deepcopy(SERRE)
    ex["liaisons"][1]["axe"] = "x"
    with pytest.raises(ErreurConception) as e:
        _placer(ex)
    assert "ne sont pas parallèles" in str(e.value)


def test_refus_vis_trop_courte_pour_la_course():
    ex = copy.deepcopy(SERRE)
    ex["pieces"][3]["position"]["depassement_mm"] = -10      # la vis s'arrête 10 mm avant la face arrière de l'écrou
    ex["liaisons"][1]["course_mm"] = 30
    ex["liaisons"][2]["course_mm"] = 30
    ex["pieces"][3]["dimensions_mm"][1] = 130
    with pytest.raises(ErreurConception) as e:
        _placer(ex)
    assert "en prise" in str(e.value) or "écrou" in str(e.value)


def test_refus_alesage_plus_grand_que_la_piece():
    ex = _tige_dans_bloc("impression_fdm", "pivot", arret_axial=False)
    ex["pieces"][1]["dimensions_mm"] = [28, 60]              # Ø28 dans un bloc de 30 : 1 mm de paroi
    with pytest.raises(ErreurConception) as e:
        _placer(ex)
    assert "il ne reste que" in str(e.value) and "matière autour" in str(e.value)


def test_refus_traversee_sans_liaison():
    ex = copy.deepcopy(SERRE)
    del ex["liaisons"][3]                                     # plus de liaison entre la vis et le mors mobile
    with pytest.raises(ErreurConception) as e:
        _placer(ex)
    assert "traverse mors_mobile sans liaison" in str(e.value)


def test_refus_dedans_une_piece_pleine_dit_quoi_ecrire():
    ex = copy.deepcopy(SERRE)
    ex["pieces"][3]["position"] = {"par_rapport_a": "mors_fixe", "cote": "dedans", "hauteur_mm": 10}
    with pytest.raises(ErreurConception) as e:
        normaliser(ex)
    msg = str(e.value)
    assert "pièce pleine" in msg and '"cote": "traverse"' in msg and "helicoidale" in msg


def test_la_lecture_renvoie_l_ecriture_attendue_au_modele_puis_accepte():
    fausse = copy.deepcopy(SERRE)
    fausse["pieces"][3]["position"] = {"par_rapport_a": "mors_fixe", "cote": "dedans", "hauteur_mm": 10}
    bonne = copy.deepcopy(SERRE)
    for ex in (fausse, bonne):
        ex.update({"assemblage": True, "fonctions": [], "hypotheses": []})
    reponses = [json.dumps(fausse), json.dumps(fausse), json.dumps(bonne)]
    vus = []

    def interroger(messages):
        vus.append(messages)
        return reponses[len(vus) - 1]
    r = lire_exigences("une vis qui fait avancer une pièce", interroger=interroger)
    assert r["ok"] and r["tours"] == 3
    assert '"cote": "traverse"' in vus[1][-1]["content"]
    assert "EXACTEMENT le même défaut" in vus[2][-1]["content"]


def test_la_consigne_decrit_la_grammaire_des_mecanismes_sans_nommer_de_sujet():
    from application.engineering_requirements import CONSIGNE, SCHEMA_JSON
    pos = SCHEMA_JSON["properties"]["pieces"]["items"]["properties"]["position"]["properties"]
    assert "traverse" in pos["cote"]["enum"] and {"axe", "sortie", "depassement_mm"} <= set(pos)
    lia = SCHEMA_JSON["properties"]["liaisons"]["items"]["properties"]
    assert {"glissiere", "pivot", "helicoidale"} <= set(lia["type"]["enum"]) and {"course_mm", "pas_mm", "axe"} <= set(lia)
    assert "cote traverse" in CONSIGNE and "glissiere" in CONSIGNE
    assert "étau" not in CONSIGNE.lower() and "etau" not in CONSIGNE.lower()


def test_un_pivot_sans_traversee_reste_une_charniere():
    ex = {"titre": "Boîte", "procede": "impression_fdm", "matiere": "pla",
          "pieces": [{"id": "caisse", "nom": "Caisse", "forme": "bac", "dimensions_mm": [100, 80, 40], "paroi_mm": 2.4,
                      "origine": "fabrique"},
                     {"id": "couvercle", "nom": "Couvercle", "forme": "plaque", "dimensions_mm": [100, 80, 3],
                      "origine": "fabrique", "position": {"par_rapport_a": "caisse", "cote": "dessus"}}],
          "liaisons": [{"entre": ["caisse", "couvercle"], "type": "pivot", "bord": "arriere"}]}
    g, _, decisions = _placer(ex)
    assert g["liaisons"][0]["type"] == "charniere"
    assert any("charnière" in d["decision"] for d in decisions)


def test_une_vis_qui_finit_dans_son_ecrou_y_trouve_un_taraudage_debouchant():
    ex = _vis_ecrou()
    ex["pieces"][1]["position"]["depassement_mm"] = -4          # le bout de la vis s'arrête 4 mm dans l'écrou
    g, pieces, decisions = _placer(ex)
    ecrou, vis = pieces["ecrou"], pieces["vis"]
    # sur l'axe, plus aucune matière dans l'écrou : la vis peut y avancer
    p0 = np.asarray(vis.centre) + np.array([0.0, -100.0, 0.0])
    hits = ecrou.solide.ray_cast(tuple(p0), tuple(p0 + np.array([0.0, 200.0, 0.0])))
    assert not hits
    assert any(d["decision"] == "taraudage débouchant" for d in decisions)
    pil = g["_mecanismes"][0]["pilotes"][0]
    assert pil["butee_plus"] is None                             # aucun fond n'arrête la vis
