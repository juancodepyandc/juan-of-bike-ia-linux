"""Contre-preuve de l'orientation d'après la vue après l'export (règle 0, soudure par distance, instruments).

Chaque test cherche à RÉFUTER une affirmation du rapport de l'étape « diagnostiquer_réparer : orientation » du
28/11/2026 : maillages synthétiques faits pour la mettre en défaut (ruban de Möbius, coques qui se touchent, coutures
aux sommets dédoublés, bords libres, feuillets repliés, faces dégénérées, grand maillage), chiffres cités relus dans
les fichiers de preuve nommés, défauts par défaut inchangés. Aucun module n'est modifié ici.

Les tests ROUGES sont des défauts réels du module (la loi violée est dite dans chaque docstring) ; les verts sont
des affirmations que la contre-preuve n'a pas pu réfuter. Les tests qui relisent `application/output/3d/juge/paroi/
20261128/` sautent quand ce dossier (ignoré par git) est absent. Sans carte graphique : dessinateur numpy.
"""
from __future__ import annotations

import inspect
import json
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest
import trimesh

RACINE = Path(__file__).resolve().parents[1]
SERVICES = RACINE / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import paroi_exterieure as pe  # noqa: E402

PREUVES = RACINE / "application" / "output" / "3d" / "juge" / "paroi" / "20261128"
VUES, COTE = 48, 96        # comme tests_agi/test_orientation_apres_export.py : chaque face extérieure gagne un pixel


# ----------------------------------------------------------------------------------------------------- outils

def _orienter(sommets, faces, **k):
    return pe.orienter_par_la_vue(sommets, faces, directions=VUES, resolution=COTE, **k)


def _juge(sommets, faces):
    """Ce que `juge_3d.impression` mesure du fichier (même code que le juge, soudure du juge)."""
    t = pe._topologie_du_juge(sommets, faces)
    return {k: t[k] for k in ("aretes_libres", "aretes_multiples", "faces_en_double", "paires_voisines_incoherentes",
                              "part_aire_non_orientable", "coques")}


def _sphere(rayon=1.0, finesse=2):
    m = trimesh.creation.icosphere(subdivisions=finesse, radius=rayon)
    return np.asarray(m.vertices, np.float64), np.asarray(m.faces, np.int64)


def _sortantes(sommets, faces):
    t = sommets[faces]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    return np.einsum("ij,ij->i", n, t.mean(axis=1)) > 0


def _tore(n_grand=30, n_petit=16, grand=1.0, petit=0.3):
    i, j = np.meshgrid(np.arange(n_grand), np.arange(n_petit), indexing="ij")
    u, v = 2 * np.pi * i / n_grand, 2 * np.pi * j / n_petit
    s = np.stack([(grand + petit * np.cos(v)) * np.cos(u), (grand + petit * np.cos(v)) * np.sin(u),
                  petit * np.sin(v)], -1).reshape(-1, 3)
    idx = lambda a, b: (a % n_grand) * n_petit + (b % n_petit)  # noqa: E731
    a, b = i.reshape(-1), j.reshape(-1)
    f = np.concatenate([np.stack([idx(a, b), idx(a + 1, b), idx(a + 1, b + 1)], 1),
                        np.stack([idx(a, b), idx(a + 1, b + 1), idx(a, b + 1)], 1)])
    return s, f.astype(np.int64)


def _moebius(tours=48, largeur=0.3):
    u = np.linspace(0, 2 * np.pi, tours, endpoint=False)
    s = []
    for t in u:
        for w in (-largeur, largeur):
            s.append([(1 + w * np.cos(t / 2)) * np.cos(t), (1 + w * np.cos(t / 2)) * np.sin(t), w * np.sin(t / 2)])
    f = []
    for i in range(tours):
        a, b = 2 * i, 2 * i + 1
        c, d = (2 * (i + 1), 2 * (i + 1) + 1) if i + 1 < tours else (1, 0)    # le recollement retourné
        f += [[a, c, b], [b, c, d]]
    return np.asarray(s, np.float64), np.asarray(f, np.int64)


def _revolution(profil, n=48):
    """Surface de révolution autour de l'axe y : `profil` = [(rayon, y), …] ; rend (sommets, faces, segment)."""
    th = 2 * np.pi * np.arange(n) / n
    s, idx = [], []
    for r, y in profil:
        if r == 0:
            idx.append([len(s)] * n)
            s.append([0.0, y, 0.0])
        else:
            idx.append(list(range(len(s), len(s) + n)))
            s += [[r * np.cos(t), y, r * np.sin(t)] for t in th]
    f, seg = [], []
    for k in range(len(profil) - 1):
        for i in range(n):
            j = (i + 1) % n
            a, b, c, d = idx[k][i], idx[k][j], idx[k + 1][j], idx[k + 1][i]
            for tri in ([a, b, c], [a, c, d]):
                if len(set(tri)) == 3:
                    f.append(tri)
                    seg.append(k)
    return np.asarray(s, np.float64), np.asarray(f, np.int64), np.asarray(seg)


def _triangles_orientes(sommets, faces, decimales=6):
    """L'ensemble des triangles ORIENTÉS (rotation cyclique canonique) d'un maillage, par position."""
    sortie = []
    for tri in np.round(np.asarray(sommets)[np.asarray(faces)], decimales):
        p = [tuple(x) for x in tri]
        k = p.index(min(p))
        sortie.append(tuple(p[k:] + p[:k]))
    return sorted(sortie)


def _copier_a_l_envers(sommets, faces, region):
    """Chaque face de `region` reçoit une copie d'enroulement contraire sur des sommets NOUVEAUX à la même position."""
    rang = np.flatnonzero(region)
    utilises = np.unique(faces[rang])
    neuf = np.full(len(sommets), -1, dtype=np.int64)
    neuf[utilises] = len(sommets) + np.arange(len(utilises))
    return (np.concatenate([sommets, sommets[utilises]]), np.concatenate([faces, neuf[faces[rang]][:, ::-1]]))


def _charger(nom):
    chemin = PREUVES / nom
    if not chemin.exists():
        pytest.skip("preuve absente (dossier ignoré par git) : %s" % chemin)
    return json.loads(chemin.read_text(encoding="utf-8"))


def _a_plat(d, prefixe=""):
    for k, v in d.items():
        if isinstance(v, dict):
            yield from _a_plat(v, prefixe + k + ".")
        elif not isinstance(v, list):
            yield prefixe + k, v


# Le pic mémoire du processus mesuré se lit dans /proc/self/status (VmHWM) : `ru_maxrss` hérite du pic du parent.
PIC_MEMOIRE_LISIBLE = pytest.mark.skipif(not Path("/proc/self/status").is_file(),
                                         reason="pic mémoire (VmHWM) lisible seulement via /proc, absent de ce système")


# =============================================================== 1. les chiffres cités sont dans les preuves

@pytest.mark.parametrize("essai,branche,paires,doubles,libres", [
    ("avant_regle0", "sans", 31, 223, 2929), ("avant_regle0", "avec", 29, 283, 374),
    ("regle0_soudure_tolerante", "sans", 0, 0, 3609), ("regle0_soudure_tolerante", "avec", 0, 0, 618)])
def test_le_tableau_du_rejeu_reel_est_dans_les_fichiers_de_preuve(essai, branche, paires, doubles, libres):
    d = dict(_a_plat(_charger("rejeu/%s_%s_remaillage_aval.impression.json" % (essai, branche))))
    assert d["etancheite.paires_voisines_incoherentes"] == paires
    assert d["etancheite.faces_en_double"] == doubles
    assert d["etancheite.aretes_libres"] == libres
    assert d["etancheite.part_aire_non_orientable"] == 0.0


def test_le_prix_en_aretes_libres_cite_est_exact_et_de_meme_ordre_que_le_nombre_de_boucles_de_bord():
    avant = dict(_a_plat(_charger("rejeu/avant_regle0_sans_remaillage_aval.impression.json")))
    apres = dict(_a_plat(_charger("rejeu/regle0_soudure_tolerante_sans_remaillage_aval.impression.json")))
    assert round(apres["etancheite.aretes_libres"] / avant["etancheite.aretes_libres"] - 1, 2) == 0.23
    avant = dict(_a_plat(_charger("rejeu/avant_regle0_avec_remaillage_aval.impression.json")))
    apres = dict(_a_plat(_charger("rejeu/regle0_soudure_tolerante_avec_remaillage_aval.impression.json")))
    assert round(apres["etancheite.aretes_libres"] / avant["etancheite.aretes_libres"] - 1, 2) == 0.65


def test_les_507_groupes_caches_sur_604_ne_valent_que_pour_la_branche_remaillee():
    # Le rapport écrit « 507 of the 604 copy groups were hidden » comme cause générale : la preuve ne le dit que du
    # rejeu remaillé. Sans remaillage la trace réelle porte 547 groupes dont 320 cachés (58 %), et 361 faces d'aire
    # nulle : la cause « copies cachées » y est moins massive, et c'est la moitié du retrait qui est de l'aire nulle.
    def trace(nom):
        j = _charger("rejeu/%s.rejeu.json" % nom)
        return next(t["faces_confondues"] for t in j["journal"] if isinstance(t.get("faces_confondues"), dict))
    avec = trace("regle0_soudure_tolerante_avec_remaillage")
    sans = trace("regle0_soudure_tolerante_sans_remaillage")
    assert (avec["groupes_de_faces_confondues"], avec["groupes_confondus_caches"]) == (604, 507)
    assert (sans["groupes_de_faces_confondues"], sans["groupes_confondus_caches"]) == (547, 320)
    assert sans["faces_d_aire_nulle_retirees"] == 361 and avec["faces_d_aire_nulle_retirees"] == 114


def test_le_diagnostic_du_fichier_livre_est_dans_la_preuve_et_aucune_paire_ne_touche_une_copie():
    d = _charger("diagnostic/personnage_connu_sans_remaillage_tri.diagnostic.json")
    assert d["paires_incoherentes"] == 39 and d["part_aire_non_orientable"] == 0.981261
    assert d["soudure_exacte_concorde_avec_celle_du_juge"] is True
    assert d["torsion"]["faces_de_la_boucle"] == 19 and d["torsion"]["aretes_de_meme_sens_sur_la_boucle"] == 1
    assert [round(x, 3) for x in d["torsion"]["centre_de_l_arete_fermante"]] == [-0.081, 0.260, -0.054]
    assert d["torsion"]["arete_fermante_sur_une_couture"] is True
    assert d["paires"]["arete_sur_une_couture_du_fichier"] == d["paires_incoherentes"]
    # Précision que le rapport tait : sur le fichier LIVRÉ, aucune des 39 paires n'est elle-même une copie ; la
    # liaison avec les copies (201 groupes) passe par les arêtes multiples voisines, établie par l'ablation du
    # rejeu (règle 0 coupée / branchée sur le même décodé), pas par la localisation des paires.
    assert d["paires"]["touchent_une_face_confondue"] == 0 and d["groupes_confondus"] == 201


def test_juge_solidite_ne_mesure_pas_l_orientabilite_et_le_rapport_dit_vrai():
    source = (SERVICES / "juge_3d" / "solidite.py").read_text(encoding="utf-8")
    assert not re.search(r"orientab|incoh[ée]rent|non_orientable", source, re.I)
    d = dict(_a_plat(_charger("rejeu/regle0_sans_remaillage.solidite.json")))
    assert not any("orient" in k for k in d)
    # et impression la mesure bien, de la même manière que la loi (même soudure, mêmes nappes)
    impression = (SERVICES / "juge_3d" / "impression.py").read_text(encoding="utf-8")
    assert "part_aire_non_orientable" in impression


def test_les_pourcentages_des_bords_libres_du_rapport_sont_ceux_des_fichiers():
    sans = [_charger("bords/personnage_connu_sans_remaillage_tri.bords.json"),
            _charger("bords/personnage_connu_graine15839_sans_remaillage_tri.bords.json")]
    assert [b["aretes_libres"] for b in sans] == [3090, 5100]
    dist = [b["distance_a_la_surface_voisine_en_aretes"] for b in sans]
    assert [round(100 * x["part_a_moins_de_0_1"], 1) for x in dist] == [8.5, 16.4]
    assert [round(100 * x["part_a_moins_de_0_5"]) for x in dist] == [49, 54]
    assert [round(100 * x["part_a_moins_de_2"]) for x in dist] == [93, 92]
    assert [round(100 * x["part_sans_surface_dans_les_32_plus_proches"]) for x in dist] == [7, 7]
    assert [b["aretes_par_boucle"]["mediane"] for b in sans] == [4.0, 4.0]
    assert [b["aretes_par_boucle"]["max"] for b in sans] == [272, 794]


def test_les_mouchetures_citees_sont_dans_le_fichier_et_le_rapport_ne_cite_que_trois_couples_sur_six():
    lignes = (PREUVES / "rendus_zoom" / "mouchetures.txt")
    if not lignes.exists():
        pytest.skip("preuve absente")
    sombres = {}
    en_sombres = False
    for ligne in lignes.read_text(encoding="utf-8").splitlines():
        if ligne.startswith("--- aplats sombres"):
            en_sombres = True
            continue
        if en_sombres and ligne.strip():
            nom, _, _, pm = ligne.split()
            sombres[nom] = float(pm)
    assert (sombres["sans_remaillage_tri_face"], sombres["sans_remaillage_natif_face"]) == (9.52, 2.14)
    assert (sombres["sans_remaillage_tri_dos"], sombres["sans_remaillage_natif_dos"]) == (7.85, 2.62)
    assert (sombres["avec_remaillage_tri_face"], sombres["avec_remaillage_natif_face"]) == (7.31, 2.80)
    rapports = {(b, v): sombres["%s_tri_%s" % (b, v)] / sombres["%s_natif_%s" % (b, v)]
                for b in ("sans_remaillage", "avec_remaillage") for v in ("face", "dos", "dessus")}
    # Les six couples natif/loi existent ; le plus faible (dessus, sans remaillage) est hors de la fourchette
    # « 2,6 à 4,4 fois » écrite dans le résumé : le sens du constat (la loi moucheté plus) tient dans les six.
    assert len(rapports) == 6 and min(rapports.values()) > 2.0 and min(rapports.values()) < 2.6


def test_les_faces_arriere_cachees_contre_montrees_ne_changent_qu_un_pixel_au_plus_sur_les_rejeux():
    texte = (PREUVES / "rendus_rejeu" / "ecarts_faces_arriere.txt")
    if not texte.exists():
        pytest.skip("preuve absente")
    ecarts = [eval(re.search(r"\{.*\}", l).group(0)) for l in texte.read_text(encoding="utf-8").splitlines() if "rc=0" in l]
    assert len(ecarts) == 4 and all(v <= 1 for e in ecarts for v in e.values())


def test_la_loi_laisse_pourtant_des_pixels_vus_par_l_envers_sur_256_directions_et_ce_n_est_pas_nul_apres_la_regle_0():
    # « Aucune paroi retournée n'est visible » vaut des trois vues d'f3d. La mesure de la loi, sur 256 directions
    # (chaque pixel gagné par un envers), n'est pas nulle après la loi : 6 716 à 11 259 pixels sur 1,5e8. Faible
    # (< 1e-4) mais des parois retournées se voient d'ailleurs que de face, de dos et de dessus.
    for nom in ("regle0_soudure_tolerante_sans_remaillage", "regle0_soudure_tolerante_avec_remaillage"):
        j = _charger("rejeu/%s.rejeu.json" % nom)
        o = next(t for t in j["journal"] if t.get("etape") == "orientation d'après la vue")
        assert 0 < o["pixels_par_l_envers_apres"] < 1e-4 * o["pixels_vus"]


def test_la_loi_remaillee_et_sans_remaillage_durent_ce_que_le_rapport_dit_et_la_variation_d_un_rejeu_a_l_autre_est_aussi_grande():
    def duree(nom):
        j = _charger("rejeu/%s.rejeu.json" % nom)
        return next(t["duree_s"] for t in j["journal"] if t.get("etape") == "orientation d'après la vue")
    assert (duree("avant_regle0_sans_remaillage"), duree("regle0_soudure_tolerante_sans_remaillage")) == (43.94, 49.05)
    assert (duree("avant_regle0_avec_remaillage"), duree("regle0_soudure_tolerante_avec_remaillage")) == (2.74, 3.36)
    # Deux variantes de la MÊME règle 0 (soudure exacte / tolérante) diffèrent de 8 s sur 57 : « 44 s → 49 s » ne
    # prouve pas un surcoût de la règle, la mesure n'a pas de répétition.
    assert abs(duree("regle0_sans_remaillage") - duree("regle0_soudure_tolerante_sans_remaillage")) > 5


def test_la_diagonale_de_l_objet_rejoue_couvre_la_grille_absolue_de_l_aval():
    ply = PREUVES / "rejeu" / "regle0_soudure_tolerante_sans_remaillage.ply"
    if not ply.exists():
        pytest.skip("preuve absente")
    s = np.asarray(trimesh.load(ply, process=False).vertices, np.float64)
    diagonale = float(np.linalg.norm(np.ptp(s, axis=0)))
    assert diagonale >= 1.0                                           # l'hypothèse écrite dans `non_verifie`
    assert pe.TOLERANCE_DE_SOUDURE * diagonale >= np.sqrt(3) * 1e-5   # √3·1e-5 : le plus loin que l'arrondi de l'aval soude


# ============================================================================ 2. les défauts par défaut

def test_le_tri_est_demande_par_defaut_pour_un_sujet_opaque_et_coupable(monkeypatch):
    # Défaut basculé à 1 le 06/12/2026 sur la mesure des deux lois en 1536 (envers 20,07 % → 0,21 %, relief 28,6° → 5,5°).
    monkeypatch.delenv("AURORA_TRI_VISIBILITE", raising=False)
    monkeypatch.delenv("AURORA_PAROI_EXTERIEURE", raising=False)
    try:
        import aurora_3d_pipeline as pipeline
    except Exception as erreur:  # noqa: BLE001
        pytest.skip("pipeline non importable ici : %r" % (erreur,))
    lecture = {"source": "llm", "voit_au_travers": {"present": False, "justification": "sujet opaque"}}
    decision = pipeline.decider_tri_visibilite(lecture)
    assert decision["demande"] is True and decision["interrupteur"] == "1"
    assert pipeline.decider_tri_visibilite(lecture, "0")["demande"] is False         # et l'interrupteur coupe
    transparent = {"source": "llm", "voit_au_travers": {"present": True, "justification": "verre"}}
    assert pipeline.decider_tri_visibilite(transparent)["demande"] is False          # jamais sur ce qu'on voit au travers
    assert pipeline.decider_tri_visibilite({"source": "indisponible"})["demande"] is False   # ni sans lecture


def test_les_defauts_dans_le_texte_des_sources_n_ont_pas_change():
    pipeline = (SERVICES / "aurora_3d_pipeline.py").read_text(encoding="utf-8")
    assert re.search(r'os\.environ\.get\("AURORA_TRI_VISIBILITE",\s*"1"\)', pipeline)
    assert not re.search(r'os\.environ\.get\("AURORA_TRI_VISIBILITE",\s*"0"\)', pipeline)
    assert '_tr_env["AURORA_PAROI_EXTERIEURE"] = "1" if _tri_vis["demande"] else "0"' in pipeline
    wrapper = (SERVICES / "aurora_hunyuan" / "aurora_trellis_wrapper.py").read_text(encoding="utf-8")
    assert re.search(r'os\.environ\.get\("AURORA_PAROI_EXTERIEURE",\s*"0"\)\s*==\s*"1"', wrapper)
    # la loi n'est branchée que dans cette garde : aucun autre site n'appelle l'encadrement de l'orientation
    sites = [m.start() for m in re.finditer(r"orientation_par_la_vue\(", wrapper)]
    garde = wrapper.index('os.environ.get("AURORA_PAROI_EXTERIEURE", "0") == "1"')
    assert sites and all(garde < s < garde + 1500 for s in sites)


def test_la_regle_0_est_active_par_defaut_dans_la_loi_et_ne_change_pas_la_signature_des_autres_reglages():
    p = inspect.signature(pe.orienter_par_la_vue).parameters
    assert p["une_face_par_triangle"].default is True
    for nom, defaut in (("retirer_les_torsions_cachees", True), ("retirer_les_plis_vus", True),
                        ("decision_d_un_seul_cote", True), ("couper_les_torsions_restantes", True)):
        assert p[nom].default is defaut
    assert pe.TOLERANCE_DE_SOUDURE == 2e-5 and pe.ANNEAU_DU_DECODE_ORIENTE == "arête"


# ====================================================================== 3. maillages faits pour la mettre en défaut

def test_un_ruban_de_moebius_ressort_sans_paire_ni_nappe_tordue_et_la_coupe_visible_est_comptee():
    s, f = _moebius()
    r = _orienter(s, f)
    rap, sortie = r["rapport"], np.asarray(r["faces"])
    j = _juge(s, sortie)
    assert j["paires_voisines_incoherentes"] == 0 and j["part_aire_non_orientable"] == 0.0
    assert rap["paires_incoherentes_apres"] == j["paires_voisines_incoherentes"]               # trace = juge
    assert rap["part_aire_non_orientable_apres"] == j["part_aire_non_orientable"]
    # la loi coupe une face VUE pour défaire la torsion : elle le dit (pixels de la coupe) au lieu de le taire
    assert len(sortie) == len(f) - 1 and rap["torsions_coupees"]["faces"] == 1
    assert rap["torsions_coupees"]["pixels_des_faces_coupees"] > 0 and rap["part_aire_retiree"] > 0


def test_un_ruban_de_moebius_dont_chaque_face_est_copiee_a_l_envers_ressort_comme_le_ruban_seul():
    s, f = _moebius()
    seul = np.asarray(_orienter(s, f)["faces"])
    s2, f2 = _copier_a_l_envers(s, f, np.ones(len(f), bool))
    r = _orienter(s2, f2)
    sortie = np.asarray(r["faces"])
    assert r["rapport"]["faces_confondues"]["faces_confondues_retirees"] == len(f)
    # Règle 0 seule : le ruban ressort comme le ruban seul, une face par triangle.
    sans = _orienter(s2, f2, epaissir_les_feuilles=False)
    assert len(sans["faces"]) == len(seul)
    # Règle 8 : ses deux côtés en lentille, le ruban épaissi est une surface fermée, orientable et cohérente (là où
    # le ruban seul a tout son bord libre).
    j = _juge(r["sommets"], sortie)
    assert j["aretes_libres"] == 0 and _juge(s, seul)["aretes_libres"] > 0
    assert j["paires_voisines_incoherentes"] == 0 and j["part_aire_non_orientable"] == 0.0
    assert j["faces_en_double"] == 0 and j["aretes_multiples"] == 0 and r["rapport"]["faces_confondues_apres"] == 0


def test_deux_solides_qui_se_touchent_par_une_face_commune_perdent_les_copies_et_rien_de_visible():
    cube = trimesh.creation.box(extents=[1, 1, 1])
    a, fa = np.asarray(cube.vertices, np.float64), np.asarray(cube.faces, np.int64)
    b = a.copy()
    b[:, 0] = 1.0 - b[:, 0]                                  # miroir autour de x = 0,5 : la face commune coïncide
    s, f = np.concatenate([a, b]), np.concatenate([fa, fa[:, ::-1] + len(a)])
    assert pe._copies_et_aires_nulles(s, f)["faces_confondues"] == 4
    r = _orienter(s, f)
    sortie = np.asarray(r["faces"])
    assert len(sortie) == len(f) - 2 and r["rapport"]["faces_confondues_apres"] == 0
    j = _juge(s, sortie)
    assert j["aretes_libres"] == 0 and j["paires_voisines_incoherentes"] == 0 and j["faces_en_double"] == 0
    avant = pe.cotes_vus(s, f, directions=VUES, resolution=COTE)
    apres = pe.cotes_vus(s, sortie, directions=VUES, resolution=COTE)
    assert int(np.asarray(avant["endroit"]).sum()) == int(np.asarray(apres["endroit"]).sum())      # même extérieur
    assert int(np.asarray(apres["envers"]).sum()) == 0


@pytest.mark.parametrize("vers_le_vide", [False, True])
def test_une_sphere_a_couture_dedoublee_garde_ses_faces_et_ressort_coherente_de_part_et_d_autre(vers_le_vide):
    s, f = _sphere()
    bande = [i for i in range(len(s)) if s[i, 1] >= 0 and abs(s[i, 0]) < 0.3]      # une couture de sommets dédoublés
    neuf = {v: len(s) + k for k, v in enumerate(bande)}
    f2 = f.copy()
    for k in np.flatnonzero(s[f].mean(axis=1)[:, 0] > 0):
        f2[k] = [neuf.get(v, v) for v in f[k]]
    s2 = np.concatenate([s, s[bande]])
    if vers_le_vide:
        f2 = f2[:, ::-1]
    r = _orienter(s2, f2)
    sortie = np.asarray(r["faces"])
    j = _juge(s2, sortie)
    assert len(sortie) == len(f) and _sortantes(s2, sortie).all()
    assert (j["aretes_libres"], j["paires_voisines_incoherentes"], j["part_aire_non_orientable"]) == (0, 0, 0.0)


def test_une_surface_ouverte_dont_une_bande_est_retournee_ne_gagne_aucun_bord_libre():
    s, f, _ = _revolution([(0.5, 0.5), (0.5, -0.5)])                              # un tube sans couvercles
    f = f.copy()
    bande = s[f].mean(axis=1)[:, 2] > 0.2
    f[bande] = f[bande][:, ::-1]
    avant = _juge(s, f)
    r = _orienter(s, f)
    apres = _juge(s, np.asarray(r["faces"]))
    assert avant["aretes_libres"] == apres["aretes_libres"] == 96
    assert apres["paires_voisines_incoherentes"] == 0 and r["rapport"]["torsions_coupees"]["faces"] == 0


def test_une_sphere_percee_d_un_trou_ne_gagne_aucun_bord_libre_et_aucune_face_ne_part():
    s, f = _sphere(finesse=3)
    trou = np.linalg.norm(s[f].mean(axis=1) - np.array([0.0, 0.0, 1.0]), axis=1) < 0.35
    f = f[~trou]
    libres = _juge(s, f)["aretes_libres"]
    assert libres > 0
    r = _orienter(s, f[:, ::-1])                                                    # et tournée vers le vide
    sortie = np.asarray(r["faces"])
    assert len(sortie) == len(f) and _sortantes(s, sortie).all()
    assert _juge(s, sortie)["aretes_libres"] == libres


def test_les_faces_degenerees_partent_seules_et_la_surface_qui_reste_est_intacte():
    s, f = _sphere()
    # trois sortes : indices répétés, trois sommets alignés EXACTEMENT (aire nulle), deux sommets au même point
    s2 = np.concatenate([s, [[0.0, 0.0, 0.0], [0.5, 0.0, 0.0], [1.0, 0.0, 0.0], [3.0, 3.0, 3.0]]])
    n = len(s)
    parasites = np.array([[0, 0, 1], [n, n + 1, n + 2], [n + 3, n + 3, 5], [2, 2, 2]])
    r = _orienter(s2, np.concatenate([f, parasites]))
    sortie = np.asarray(r["faces"])
    assert r["rapport"]["faces_confondues"]["faces_d_aire_nulle_retirees"] == 4
    assert r["rapport"]["faces_d_aire_nulle_apres"] == 0 and pe._copies_et_aires_nulles(s2, sortie)["faces_d_aire_nulle"] == 0
    assert len(sortie) == len(f) and _sortantes(s2, sortie).all()
    assert _juge(s2, sortie)["aretes_libres"] == 0
    assert r["gardees"].shape == (len(f) + 4,) and not r["gardees"][len(f):].any()


def test_deux_feuillets_paralleles_a_un_dixieme_de_millieme_ne_se_confondent_pas_et_la_trace_dit_ce_que_le_juge_voit():
    n = 10
    xs = np.linspace(0, 1, n + 1)
    x, y = np.meshgrid(xs, xs, indexing="ij")
    s1 = np.stack([x, y, 0 * x], -1).reshape(-1, 3)
    f1 = []
    for i in range(n):
        for j in range(n):
            a = i * (n + 1) + j
            f1 += [[a, a + n + 1, a + 1], [a + 1, a + n + 1, a + n + 2]]
    f1 = np.asarray(f1)
    s2 = s1.copy()
    s2[:, 2] = 1e-3
    s, f = np.concatenate([s1, s2]), np.concatenate([f1, f1 + len(s1)])
    r = _orienter(s, f)
    sortie = np.asarray(r["faces"])
    j = _juge(s, sortie)
    assert len(sortie) == len(f) and r["rapport"]["faces_confondues"]["faces_confondues_retirees"] == 0
    assert r["rapport"]["paires_incoherentes_apres"] == j["paires_voisines_incoherentes"] == 0


def test_une_piece_repliee_a_plat_sur_elle_meme_ressort_coherente_et_la_trace_dit_ce_que_le_juge_voit():
    # Un tube d'un tour dont le bord est replié sur la paroi (pli à 180°), faces d'une moitié retournées : le plus
    # proche d'une pièce repliée qui n'est pas une copie exacte (les triangulations des deux couches diffèrent).
    s, f, _ = _revolution([(0.5, 0.5), (0.5, -0.5), (0.45, -0.5), (0.45, 0.3)], n=36)
    g = f.copy()
    moitie = s[g].mean(axis=1)[:, 0] > 0
    g[moitie] = g[moitie][:, ::-1]
    r = _orienter(s, g)
    sortie = np.asarray(r["faces"])
    j = _juge(s, sortie)
    assert r["rapport"]["paires_incoherentes_apres"] == j["paires_voisines_incoherentes"]
    assert r["rapport"]["part_aire_non_orientable_apres"] == j["part_aire_non_orientable"]
    assert j["paires_voisines_incoherentes"] == 0


def test_la_loi_ne_depend_ni_de_l_echelle_ni_de_la_translation_ni_de_l_ordre_des_faces():
    # Coque creuse dont une calotte interne est copiée à l'envers : copies, aires nulles et soudure en jeu.
    ext, inte = _sphere(1.0), _sphere(0.8)
    s = np.concatenate([ext[0], inte[0]])
    f = np.concatenate([ext[1], inte[1][:, ::-1] + len(ext[0])])
    interne = np.zeros(len(f), bool)
    interne[len(ext[1]):] = True
    s, f = _copier_a_l_envers(s, f, interne & (s[f].mean(axis=1)[:, 2] > 0.4))
    s = np.concatenate([s, s[:1]])
    f = np.concatenate([f, [[0, 1, len(s) - 1]]])           # + une face d'aire nulle (sommet dédoublé)
    reference = _triangles_orientes(s, np.asarray(_orienter(s, f)["faces"]))
    # échelle : mêmes indices de faces gardées
    gardees = _orienter(s, f)["gardees"]
    for facteur in (1e-3, 1e3):
        assert np.array_equal(_orienter(s * facteur + 7.0, f)["gardees"], gardees)
    # ordre : permutation des faces et des sommets, mêmes triangles orientés (par position)
    rng = np.random.default_rng(0)
    pf, ps = rng.permutation(len(f)), rng.permutation(len(s))
    inverse = np.empty_like(ps)
    inverse[ps] = np.arange(len(s))
    s_p, f_p = s[ps], inverse[f][pf]
    assert _triangles_orientes(s_p, np.asarray(_orienter(s_p, f_p)["faces"])) == reference


def test_la_loi_est_deterministe_sur_le_dessinateur_numpy():
    s, f = _tore()
    g = f.copy()
    g[(s[g].mean(axis=1)[:, 0] > 0.5)] = g[(s[g].mean(axis=1)[:, 0] > 0.5)][:, ::-1]
    a, b = _orienter(s, g), _orienter(s, g)
    assert np.array_equal(a["faces"], b["faces"]) and np.array_equal(a["retournees"], b["retournees"])


def test_une_feuille_a_deux_enroulements_garde_exactement_les_memes_pixels_en_rendu_double_face():
    # Le retrait d'une copie d'enroulement contraire ne change aucun pixel TANT QUE le rendu montre les deux côtés
    # (le GLB livré est doubleSided : mesuré sur personnage_connu_sans_remaillage_tri.glb). Il en retire la moitié
    # pour un rendu qui cache les faces arrière (f3d --backface-type hidden) : la matière livrée est doubleSided,
    # le cas n'est donc pas un défaut, mais c'est la condition de la règle 0 et elle est ici écrite.
    n = 8
    xs = np.linspace(-1, 1, n + 1)
    x, y = np.meshgrid(xs, xs, indexing="ij")
    s = np.stack([x, y, 0 * x], -1).reshape(-1, 3)
    f = []
    for i in range(n):
        for j in range(n):
            a = i * (n + 1) + j
            f += [[a, a + n + 1, a + 1], [a + 1, a + n + 1, a + n + 2]]
    s2, f2 = _copier_a_l_envers(s, np.asarray(f), np.ones(len(f), bool))
    sortie = np.asarray(_orienter(s2, f2, epaissir_les_feuilles=False)["faces"])
    assert len(sortie) == len(f)
    total = lambda sa, fa: int(sum(np.asarray(v).sum() for v in pe.cotes_vus(sa, fa, directions=VUES, resolution=COTE).values()))  # noqa: E731
    assert total(s2, f2) == total(s2, sortie)
    # Avec la lentille (règle 8), les deux côtés restent, chacun tourné vers son observateur : aucun pixel n'est vu
    # par un envers, en rendu simple face comme double face.
    lentille = _orienter(s2, f2)
    vus = pe.cotes_vus(np.asarray(lentille["sommets"]), np.asarray(lentille["faces"]), directions=VUES,
                       resolution=COTE)
    assert int(np.asarray(vus["envers"]).sum()) == 0 and int(np.asarray(vus["endroit"]).sum()) > 0
    material = (RACINE / "application" / "output" / "3d" / "juge" / "paroi" / "20261127" / "tirage_reel"
                / "personnage_connu_sans_remaillage_tri.glb")
    if material.exists():
        blob = material.read_bytes()
        longueur = int.from_bytes(blob[12:16], "little")
        assert all(m.get("doubleSided") for m in json.loads(blob[20:20 + longueur])["materials"])


def test_les_parties_de_la_loi_sans_dessin_restent_lineaires_sur_un_grand_maillage():
    import time

    def mesurer(n):
        s, f = _tore(n, n // 2)
        s, f = _copier_a_l_envers(s, f, np.arange(len(f)) % 10 == 0)
        t = time.perf_counter()
        soudees = pe._souder_par_position(s, f)
        tri = s[f]
        aire = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
        red = pe._reduire_les_faces_confondues(soudees, aire, np.ones(len(f), int), np.zeros(len(f), int))
        garde = red["gardees"]
        v = pe._voisines_par_arete(soudees[garde])
        pe._nappes(int(garde.sum()), v["f1"], v["f2"], v["meme_sens"])
        return len(f), time.perf_counter() - t
    petit, t1 = mesurer(300)
    grand, t2 = mesurer(600)
    assert grand >= 3.9 * petit
    assert t2 < 12 * max(t1, 0.05) and t2 < 60                  # 4× les faces : pas de croissance quadratique


@pytest.mark.skipif(not Path(pe.F3D).exists(), reason="f3d absent")
def test_l_instrument_f3d_voit_une_paroi_retournee_et_ne_dit_rien_d_une_surface_bien_tournee(tmp_path):
    rng = np.random.default_rng(3)
    s, f = _sphere(finesse=3)

    def glb(faces, nom):
        t = trimesh.Trimesh(s, faces, process=False)
        t.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
            doubleSided=True, baseColorFactor=[200, 60, 60, 255]))
        chemin = tmp_path / (nom + ".glb")
        t.export(chemin)
        return str(chemin)
    bonne = pe.rendre_avec_f3d(glb(f, "bonne"), str(tmp_path), "bonne", resolution=192)
    h = f.copy()
    k = rng.random(len(f)) < 0.25
    h[k] = h[k][:, ::-1]
    retournee = pe.rendre_avec_f3d(glb(h, "retournee"), str(tmp_path), "retournee", resolution=192)
    assert all(v == 0 for v in bonne["pixels_qui_changent_avec_les_faces_arriere"].values())
    assert all(v > 500 for v in retournee["pixels_qui_changent_avec_les_faces_arriere"].values())


# ============================================================================== 4. DÉFAUTS PROUVÉS (tests rouges)

def test_une_soudure_par_distance_ne_chaine_pas_des_sommets_distants_de_plus_que_la_tolerance():
    """Loi violée : « deux sommets à moins de tolérance × diagonale n'en font qu'un » (docstring de
    `_souder_par_position`) et « soudure comme le juge » : la soudure du juge (`juge_3d.maillage.souder`) arrondit
    à une grille, elle n'enchaîne pas. `connected_components` sur les paires proches fait une fermeture TRANSITIVE
    (single linkage) : une polyligne dont le pas est sous la tolérance devient UN sommet, quelle que soit sa
    longueur. Mesuré : un ruban de 0,48 de long (80 000 sommets, pas 1,2e-5, aire 0,24) tombe à 2 sommets et ses
    79 998 faces, d'aire non nulle, partent comme « d'aire nulle » (probe du 28/11/2026)."""
    pas_relatif = 0.9
    s0, f0 = _sphere(1.0)
    n = 3000
    chaine = np.stack([np.arange(n) * 0.0, np.zeros(n), np.zeros(n)], -1)
    sommets = np.concatenate([s0, chaine + np.array([0.0, 3.0, 0.0])])
    diagonale = float(np.linalg.norm(np.ptp(sommets, axis=0)))
    tolerance = pe.TOLERANCE_DE_SOUDURE * diagonale
    chaine[:, 0] = np.arange(n) * pas_relatif * tolerance                 # pas : 0,9 tolérance
    sommets = np.concatenate([s0, chaine + np.array([0.0, 3.0, 0.0])])
    diagonale = float(np.linalg.norm(np.ptp(sommets, axis=0)))
    tolerance = pe.TOLERANCE_DE_SOUDURE * diagonale
    faces = np.concatenate([f0, np.stack([np.arange(n - 2), np.arange(1, n - 1), np.arange(2, n)], 1) + len(s0)])
    assert np.ptp(chaine[:, 0]) / (n - 1) < tolerance                 # chaque pas est sous la tolérance
    soudees = pe._souder_par_position(sommets, faces)
    identifiant = np.full(len(sommets), -1)
    identifiant[faces.reshape(-1)] = soudees.reshape(-1)
    en_chaine = identifiant[len(s0):]
    etendue = max(float(np.ptp(chaine[identifiant[len(s0):] == g], axis=0).max()) for g in np.unique(en_chaine))
    assert etendue <= 2.0 * tolerance, (
        "des sommets distants de %.2e (%.0f fois la tolérance) n'en font qu'un" % (etendue, etendue / tolerance))


def test_un_sommet_inutilise_ne_soude_pas_les_deux_sommets_d_une_vraie_face():
    """Loi violée : le résultat d'une loi qui juge des faces ne dépend pas de sommets que AUCUNE face n'emploie
    (`_souder_par_position` ne retient les sommets utilisés que pour la diagonale ; le KD-tree porte tous les
    sommets). Un sommet orphelin posé entre deux sommets d'une face (distants de 1,5 tolérance) les relie : la
    face, d'aire non nulle, ses trois sommets distincts, part comme « d'aire nulle »."""
    s, f = _sphere(1.0)
    a = np.array([5.0, 0.0, 0.0])
    c = a + np.array([0.0, 0.01, 0.0])
    # la diagonale des sommets UTILISÉS (sphère + triangle) fixe la tolérance : on y place b à 1,5 tolérance de a
    diagonale = float(np.linalg.norm(np.ptp(np.concatenate([s, [a, c]]), axis=0)))
    tolerance = pe.TOLERANCE_DE_SOUDURE * diagonale
    b = a + np.array([1.5 * tolerance, 0.0, 0.0])
    base = np.concatenate([s, [a, b, c]])
    triangle = np.array([[len(s), len(s) + 1, len(s) + 2]])
    faces = np.concatenate([f, triangle])
    sans = pe._faces_confondues(pe._souder_par_position(base, faces), np.ones(len(faces)))["nulle"]
    assert not sans[-1]                                               # sans l'orphelin, la face est gardée
    avec_orphelin = np.concatenate([base, [0.5 * (a + b)]])
    avec = pe._faces_confondues(pe._souder_par_position(avec_orphelin, faces), np.ones(len(faces)))["nulle"]
    assert not avec[-1], "un sommet que nulle face n'emploie a fait partir une face d'aire non nulle"


def test_le_cadrage_du_dessin_ne_depend_pas_des_sommets_que_nulle_face_n_emploie():
    """Loi violée : même principe (la loi mesure la surface, pas le tableau de sommets). `cotes_vus` cadre le dessin
    sur le minimum et le maximum de TOUS les sommets : un sommet orphelin à dix diamètres divise la résolution
    effective par dix et le nombre de pixels gagnés par la surface avec elle (mesuré : 100 fois moins à
    résolution 96). Hors de portée du bord de la grille unité de TRELLIS, mais les sommets d'une face retirée par
    `trier_le_decode` restent dans le tableau."""
    s, f = _sphere(1.0)
    avant = pe.cotes_vus(s, f, directions=VUES, resolution=COTE)
    pixels = int(np.asarray(avant["endroit"]).sum() + np.asarray(avant["envers"]).sum())
    orphelin = np.concatenate([s, [[20.0, 0.0, 0.0]]])
    apres = pe.cotes_vus(orphelin, f, directions=VUES, resolution=COTE)
    pixels_apres = int(np.asarray(apres["endroit"]).sum() + np.asarray(apres["envers"]).sum())
    assert pixels_apres >= 0.5 * pixels, "pixels gagnés par la surface : %d avec un sommet inutilisé, %d sans" % (
        pixels_apres, pixels)


def _ecarter_un_sommet(sommets, faces, a, ecart):
    """Scinde le sommet `a` en deux (a, a') distants de `ecart` : un demi-éventail passe sur a' et deux faces
    étroites referment la coupure. Rend un maillage toujours fermé et orienté, aux faces étroites d'aire > 0."""
    autour = [tuple(np.roll(x, -int(np.flatnonzero(x == a)[0]))) for x in faces if a in x]
    suivant = {p: q for _, p, q in autour}
    anneau = [autour[0][1]]
    while suivant[anneau[-1]] != anneau[0]:
        anneau.append(suivant[anneau[-1]])
    droite = set(anneau[:2])
    neuf = len(sommets)
    sortie = []
    for x in faces:
        if a in x:
            r = tuple(np.roll(x, -int(np.flatnonzero(x == a)[0])))
            sortie.append([neuf, r[1], r[2]] if r[1] in droite else list(r))
        else:
            sortie.append(list(x))
    sortie += [[anneau[0], neuf, a], [neuf, anneau[2], a]]
    return np.concatenate([sommets, [sommets[a] + ecart]]), np.asarray(sortie)


def test_la_regle_0_n_ouvre_pas_une_surface_que_le_juge_voit_fermee_et_que_l_aval_garde_fermee():
    """Loi violée : « ne jamais percer de trou sur un maillage fermé » (garde de `hygiene_topologique_glb_mesh`,
    écrite dans le wrapper) et la définition du juge. Une face « d'aire nulle » de la règle 0 est aussi une face dont
    deux sommets sont soudés à 2e-5 de la diagonale, alors que le juge ne soude qu'à 1e-6 et que la grille de l'aval
    (1e-5 absolu) peut la garder : deux faces étroites d'aire > 0 qui referment un sommet scindé de 5e-6 × la
    diagonale partent, la surface fermée s'ouvre. Même constat sur le rejeu réel remaillé (test suivant)."""
    s, f = _sphere(1.0, finesse=2)
    diagonale = float(np.linalg.norm(np.ptp(s, axis=0)))
    s2, f2 = _ecarter_un_sommet(s, f, 3, 5e-6 * diagonale * np.array([1.0, 0.0, 0.0]))
    assert _juge(s2, f2)["aretes_libres"] == 0                                    # le juge la voit fermée
    from aurora_hunyuan.aurora_trellis_wrapper import hygiene_topologique_glb_mesh

    t = trimesh.Trimesh(s2.copy(), f2.copy(), process=False)
    hygiene_topologique_glb_mesh(t)
    assert len(t.faces) == len(f2) and _juge(np.asarray(t.vertices), np.asarray(t.faces))["aretes_libres"] == 0  # l'aval aussi
    sortie = np.asarray(_orienter(s2, f2)["faces"])
    assert _juge(s2, sortie)["aretes_libres"] == 0, (
        "la règle 0 a retiré %d faces d'aire non nulle et ouvert la surface (%d arêtes libres)" % (
            len(f2) - len(sortie), _juge(s2, sortie)["aretes_libres"]))


def test_sur_le_rejeu_remaille_reel_les_faces_dites_d_aire_nulle_ouvrent_une_surface_que_le_juge_voyait_fermee():
    ply = PREUVES / "rejeu" / "avant_regle0_avec_remaillage.ply"
    if not ply.exists():
        pytest.skip("preuve absente")
    m = trimesh.load(ply, process=False)
    s, f = np.asarray(m.vertices, np.float64), np.asarray(m.faces, np.int64)
    t = s[f]
    aire = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    # Corrigé le 28/11/2026 (étape de réparation) : la précondition d'origine (« des faces d'aire > 0 sont dites
    # d'aire nulle ») affirmait le défaut lui-même et ne pouvait que rester rouge une fois le défaut corrigé. Elle est
    # remplacée par le fait du fichier (des faces étroites, d'aire > 0, ont deux sommets que la loi soude) et par la
    # loi attendue : les faces que la règle 0 retire comme dégénérées (d'aire nulle ou étroites) n'ouvrent pas la
    # surface fermée.
    soudees = pe._souder_par_position(s, f)
    conf = pe._faces_confondues(soudees, aire)
    avec_aire = conf["nulle"] & (aire > 0)
    assert _juge(s, f)["aretes_libres"] == 0                  # la sortie de l'ancienne loi est fermée (preuve du rejeu)
    assert int(conf["etroite"].sum()) > 0                     # 34 faces d'aire > 0 dont deux sommets se soudent
    libres = _juge(s, f[~avec_aire])["aretes_libres"]
    assert libres == 0, "%d faces d'aire non nulle retirées : %d arêtes libres de plus" % (int(avec_aire.sum()), libres)
    red = pe._reduire_les_faces_confondues(soudees, aire, np.ones(len(f), int), np.zeros(len(f), int),
                                          exactes=pe._souder_par_position(s, f, tolerance_relative=0.0))
    retirees = (conf["nulle"] | conf["etroite"]) & ~red["hors_nappes"]
    libres = _juge(s, f[~retirees])["aretes_libres"]
    assert libres == 0, "%d faces dégénérées retirées par la règle 0 : %d arêtes libres" % (int(retirees.sum()), libres)


@PIC_MEMOIRE_LISIBLE
def test_la_soudure_n_a_pas_une_memoire_quadratique_sur_des_sommets_groupes():
    """Loi violée : la mémoire d'une étape de la loi est linéaire en la taille de l'entrée (la leçon de
    `trimesh.split` : des étapes dont la mémoire explose tuent des générations entières). `query_pairs` rend TOUTES
    les paires à moins de la tolérance : n points dans un amas (un composant minuscule, un plissement écrasé) font
    n(n−1)/2 paires. Mesuré : 8 000 sommets = 1,8 Go, 4 000 = 0,5 Go ; 40 000 = 45 Go (extrapolé)."""
    code = textwrap.dedent("""
        import sys
        import numpy as np
        sys.path.insert(0, %r)
        import paroi_exterieure as pe
        import trimesh
        n = int(sys.argv[1])
        m = trimesh.creation.icosphere(subdivisions=3)
        s, f = np.asarray(m.vertices), np.asarray(m.faces)
        amas = 1e-6 * np.random.default_rng(0).standard_normal((n, 3)) + np.array([2.0, 0.0, 0.0])
        faces = np.stack([np.arange(n - 2), np.arange(1, n - 1), np.arange(2, n)], 1) + len(s)
        pe._souder_par_position(np.concatenate([s, amas]), np.concatenate([f, faces]))
        # VmHWM (pic du processus APRÈS l'exec) : `ru_maxrss` hérite du pic du processus appelant et ne mesure rien ici
        print([int(l.split()[1]) // 1024 for l in open("/proc/self/status") if l.startswith("VmHWM")][0])
    """ % str(SERVICES))

    def pic(n):
        sortie = subprocess.run([sys.executable, "-c", code, str(n)], capture_output=True, text=True, timeout=300)
        assert sortie.returncode == 0, sortie.stderr[-400:]
        return int(sortie.stdout.strip().splitlines()[-1])
    petit, grand = pic(300), pic(6000)
    assert grand - petit < 300, "6 000 sommets groupés : %d Mo de plus que 300 sommets" % (grand - petit)


# ============================================================ 5. VÉRIFICATION DE MIDI (28/11/2026) : la réparation

def _tolerance(sommets):
    return pe.TOLERANCE_DE_SOUDURE * float(np.linalg.norm(np.ptp(sommets, axis=0)))


def _volume_signe(sommets, faces):
    t = sommets[faces]
    return float(np.einsum("ij,ij->i", np.cross(t[:, 0], t[:, 1]), t[:, 2]).sum() / 6.0)


def _sous_ensemble(entree, sortie):
    """Chaque face rendue est une face reçue (mêmes trois sommets, dans un sens ou dans l'autre)."""
    a = {tuple(sorted(r)) for r in np.asarray(entree).tolist()}
    return all(tuple(sorted(r)) in a for r in np.asarray(sortie).tolist())


def _eclater_un_sommet(sommets, faces, v, eps, rng):
    """Le sommet `v` d'une surface fermée devient autant de sommets (un par face qui le portait, à `eps` de lui) que
    de faces ; les ailes (v_j, r, v_j+1) et le polygone central les referment : la surface reste fermée, et ses
    faces ailes et centrales sont toutes d'aire non nulle, à deux sommets dans la même tolérance de soudure."""
    inc = np.flatnonzero((faces == v).any(axis=1))
    anneau = []
    for i in inc:
        a, b, c = faces[i]
        while a != v:
            a, b, c = b, c, a
        anneau.append((b, c))
    suivante = dict(anneau)
    ordre = [anneau[0][0]]
    while suivante[ordre[-1]] != ordre[0]:
        ordre.append(suivante[ordre[-1]])
    k = len(ordre)
    nouveaux = len(sommets) + np.arange(k)
    sommets2 = np.concatenate([sommets, sommets[v] + eps * rng.standard_normal((k, 3))])
    faces2 = [list(f) for f in faces if v not in f]
    for j in range(k):
        faces2.append([nouveaux[j], ordre[j], ordre[(j + 1) % k]])
        faces2.append([nouveaux[(j + 1) % k], ordre[(j + 1) % k], nouveaux[j]])
    for j in range(1, k - 1):
        faces2.append([nouveaux[0], nouveaux[j + 1], nouveaux[j]])
    return sommets2, np.asarray(faces2, np.int64)


def _amas_de_faces_etroites(niveau=12, facteur=1e-1):
    """Une sphère fermée dont une face est raffinée en éventails emboîtés autour d'un de ses sommets : `niveau`
    sommets de plus en plus proches de lui, donc un amas de faces dont les trois sommets tiennent dans une même
    tolérance de soudure. La surface reste fermée sur les indices (0 arête libre)."""
    s, f = _sphere(finesse=2)
    s, f = [*s], [list(r) for r in f]
    for _ in range(niveau):
        a, b, c = f[0]
        p = np.array(s[a]) + facteur * ((np.array(s[a]) + s[b] + s[c]) / 3 - np.array(s[a]))
        s.append(p)
        i = len(s) - 1
        f[0] = [a, b, i]
        f.append([b, c, i])
        f.append([c, a, i])
    return np.asarray(s), np.asarray(f, np.int64)


@pytest.mark.parametrize("fabrique", ["sphere", "tore"])
@pytest.mark.parametrize("echelle", [1e-4, 1.0, 1e3])
def test_une_entree_deja_propre_ressort_identique_a_toutes_les_echelles(fabrique, echelle):
    s, f = _sphere(finesse=2) if fabrique == "sphere" else _tore(24, 12)
    s = s * echelle + np.array([3.0, -2.0, 5.0]) * echelle
    r = _orienter(s, f)
    assert np.array_equal(r["faces"], f)
    assert r["retournees"] is None and (r["gardees"] is None or r["gardees"].all())


@pytest.mark.parametrize("echelle", [1e-3, 1.0, 1e3])
@pytest.mark.parametrize("largeur_en_tolerances", [3.0, 10.0, 1e3])
def test_un_ruban_fin_garde_toutes_ses_faces_et_n_ouvre_rien_a_toutes_les_echelles(echelle, largeur_en_tolerances):
    """Un ruban plus large que la tolérance de soudure est une surface : la loi n'en retire aucune face, ni n'en
    ouvre le pourtour, quelle que soit l'échelle."""
    n = 400
    longueur = echelle
    x = np.linspace(0, longueur, n)
    w = largeur_en_tolerances * pe.TOLERANCE_DE_SOUDURE * longueur
    s = np.concatenate([np.stack([x, 0 * x, 0 * x], 1), np.stack([x, w + 0 * x, 0 * x], 1)])
    f = np.asarray([t for i in range(n - 1) for t in ([i, i + 1, n + i], [i + 1, n + i + 1, n + i])], np.int64)
    r = _orienter(s, f)
    assert len(r["faces"]) == len(f) and _sous_ensemble(f, r["faces"])
    assert _juge(s, r["faces"])["aretes_libres"] <= _juge(s, f)["aretes_libres"]


def test_une_polyligne_au_pas_sous_la_tolerance_n_emporte_pas_la_sphere_qui_la_touche():
    """Contre-épreuve de la soudure par grappes : un ruban de 3 000 sommets au pas de 0,9 tolérance, collé à une
    sphère. La sphère garde ses 320 faces, tournées vers le dehors, et le ruban ne perd que des faces dégénérées."""
    s, f = _sphere(finesse=2)
    tol = _tolerance(np.concatenate([s, s + [3.0, 0, 0]]))
    n = 3000
    x = np.arange(n) * 0.9 * tol
    ruban = np.concatenate([np.stack([x, 0 * x, 0 * x], 1), np.stack([x, 3 * tol + 0 * x, 0 * x], 1)]) + [2.0, 0, 0]
    fr = np.asarray([t for i in range(n - 1) for t in ([i, i + 1, n + i], [i + 1, n + i + 1, n + i])], np.int64)
    tout_s, tout_f = np.concatenate([s, ruban]), np.concatenate([f, fr + len(s)])
    r = _orienter(tout_s, tout_f)
    assert _sous_ensemble(tout_f, r["faces"])
    assert _sortantes(s, r["faces"][np.all(r["faces"] < len(s), axis=1)]).all()
    assert int(np.all(r["faces"] < len(s), axis=1).sum()) == len(f)


def test_deux_cent_mille_sommets_inutilises_ne_changent_ni_la_sortie_ni_le_temps_de_facon_notable():
    s, f = _sphere(finesse=2)
    inutiles = np.random.default_rng(3).uniform(-1e3, 1e3, (200_000, 3))
    avec = _orienter(np.concatenate([s, inutiles]), f)
    sans = _orienter(s, f)
    assert np.array_equal(avec["faces"], sans["faces"]) and avec["rapport"]["retournees"] == sans["rapport"]["retournees"]


@pytest.mark.parametrize("graine", range(6))
def test_une_face_d_aire_exactement_nulle_qui_ferme_une_surface_n_est_pas_retiree(graine):
    """Un cube (coordonnées exactes) dont une arête est coupée en son milieu exact : une face d'aire exactement nulle
    referme la T-jonction. La loi la garde, la tourne comme ses voisines, et remet en ordre les faces retournées."""
    boite = trimesh.creation.box(extents=(1, 1, 1))
    s, f = np.asarray(boite.vertices) + 0.5, np.asarray(boite.faces, np.int64)
    d = {}
    for i, (a, b, c) in enumerate(f):
        for u, v in ((a, b), (b, c), (c, a)):
            d.setdefault((u, v), []).append(i)
    (a, b), (i1,) = next((k, v) for k, v in d.items() if len(v) == 1 and (k[1], k[0]) in d)
    m = len(s)
    s = np.concatenate([s, [(s[a] + s[b]) / 2]])
    k = list(f[i1]).index(a)
    a_, b_, c_ = f[i1][k], f[i1][(k + 1) % 3], f[i1][(k + 2) % 3]
    f = f.copy()
    f[i1] = [a_, m, c_]
    f = np.concatenate([f, [[m, b_, c_]], [[a, b, m]]])
    t = s[f]
    assert int((0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) == 0).sum()) == 1
    assert _juge(s, f)["aretes_libres"] == 0
    rng = np.random.default_rng(graine)
    h = f.copy()
    k = rng.random(len(f)) < 0.4
    h[k] = h[k][:, ::-1]
    r = _orienter(s, h)
    j = _juge(s, r["faces"])
    assert len(r["faces"]) == len(f) and j["aretes_libres"] == 0 and j["paires_voisines_incoherentes"] == 0
    assert _volume_signe(s, r["faces"]) > 0


def test_une_soupe_de_triangles_au_bruit_de_flottant_ressort_coherente_et_sortante():
    s0, f0 = _sphere(finesse=2)
    soupe = s0[f0].reshape(-1, 3) + 1e-7 * np.random.default_rng(0).standard_normal((3 * len(f0), 3))
    f = np.arange(len(soupe)).reshape(-1, 3)
    rng = np.random.default_rng(9)
    k = rng.random(len(f)) < 0.5
    h = f.copy()
    h[k] = h[k][:, ::-1]
    r = _orienter(soupe, h)
    assert len(r["faces"]) == len(f) and _juge(soupe, r["faces"])["paires_voisines_incoherentes"] == 0
    assert _volume_signe(soupe, r["faces"]) > 0


@pytest.mark.parametrize("decalage", [2.0, 0.5])
def test_deux_spheres_qui_se_touchent_ou_se_coupent_restent_deux_coques_fermees_et_sortantes(decalage):
    s, f = _sphere(finesse=2)
    tout_s, tout_f = np.concatenate([s, s + [decalage, 0, 0]]), np.concatenate([f, f + len(s)])
    r = _orienter(tout_s, tout_f)
    j = _juge(tout_s, r["faces"])
    assert len(r["faces"]) == len(tout_f) and j["aretes_libres"] == 0 and j["paires_voisines_incoherentes"] == 0
    assert _volume_signe(tout_s, r["faces"]) > 0


def test_une_sphere_et_sa_cavite_confondue_ne_gardent_qu_une_coque_sortante():
    s, f = _sphere(finesse=2)
    r = _orienter(np.concatenate([s, s]), np.concatenate([f, f[:, ::-1] + len(s)]))
    j = _juge(np.concatenate([s, s]), r["faces"])
    assert len(r["faces"]) == len(f) and j["aretes_libres"] == 0 and j["faces_en_double"] == 0
    assert _volume_signe(np.concatenate([s, s]), r["faces"]) > 0


@PIC_MEMOIRE_LISIBLE
def test_la_loi_entiere_tient_deux_cent_mille_faces_en_temps_et_en_memoire_bornes():
    """Mesuré le 28/11/2026 sur 612 000 faces (3 % retournées, 2 % copiées, 200 000 sommets inutilisés, dessin tramé
    à 8 directions et 512 pixels) : 21 s, pic 663 Mo, contre 21 s et 642 Mo pour la loi commitée. Ici 200 000 faces."""
    code = textwrap.dedent("""
        import sys, time
        import numpy as np
        sys.path.insert(0, %r)
        import paroi_exterieure as pe
        ng, npn = 360, 280
        i, j = np.meshgrid(np.arange(ng), np.arange(npn), indexing="ij")
        u, v = 2 * np.pi * i / ng, 2 * np.pi * j / npn
        s = np.stack([(1 + 0.3 * np.cos(v)) * np.cos(u), (1 + 0.3 * np.cos(v)) * np.sin(u), 0.3 * np.sin(v)], -1).reshape(-1, 3)
        idx = lambda a, b: (a %% ng) * npn + (b %% npn)
        a, b = i.reshape(-1), j.reshape(-1)
        f = np.concatenate([np.stack([idx(a, b), idx(a + 1, b), idx(a + 1, b + 1)], 1),
                            np.stack([idx(a, b), idx(a + 1, b + 1), idx(a, b + 1)], 1)]).astype(np.int64)
        rng = np.random.default_rng(0)
        k = rng.random(len(f)) < 0.03
        f[k] = f[k][:, [0, 2, 1]]
        s = np.concatenate([s, rng.uniform(-3, 3, (50000, 3))])
        t0 = time.time()
        r = pe.orienter_par_la_vue(s, f, directions=8, resolution=384,
                                   dessiner_pixels=pe.dessiner_pixels_par_le_tramage_du_juge,
                                   dessiner_image=pe.dessiner_image_par_le_tramage_du_juge)
        pic = [int(l.split()[1]) // 1024 for l in open("/proc/self/status") if l.startswith("VmHWM")][0]
        t = pe._topologie_du_juge(s, r["faces"])
        print(len(f), round(time.time() - t0, 1), pic, t["aretes_libres"], t["paires_voisines_incoherentes"])
    """ % str(SERVICES))
    sortie = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=600)
    assert sortie.returncode == 0, sortie.stderr[-600:]
    faces, duree, pic, libres, paires = (float(x) for x in sortie.stdout.strip().splitlines()[-1].split())
    assert faces == 201600 and duree < 120 and pic < 1500 and libres == 0 and paires == 0


# ------------------------------------------------------------------------------------- défauts prouvés à midi

def test_un_amas_de_faces_etroites_qui_ferme_une_surface_n_est_pas_retire_d_un_bloc():
    """Loi violée : « une face dégénérée n'est retirée que si son retrait n'ouvre rien » (`_degenerees_a_garder`).
    Mesuré le 28/11/2026 à midi : une sphère fermée dont une face est raffinée en éventails emboîtés (18 faces
    étroites, d'aire non nulle, dont les trois sommets tiennent dans une tolérance de soudure) perd les 18 faces ;
    la surface passe de 0 à 4 arêtes libres. Le garde remet une face seulement si cela fait baisser, à elle seule, le
    nombre d'arêtes libres : sur un amas qui forme un disque, remettre une face de plus ouvre autant d'arêtes qu'elle
    n'en ferme, et le glouton s'arrête à un minimum local alors que remettre l'amas entier referme tout."""
    s, f = _amas_de_faces_etroites()
    assert _juge(s, f)["aretes_libres"] == 0
    r = _orienter(s, f)
    assert _juge(s, r["faces"])["aretes_libres"] == 0, "la loi ouvre une surface fermée : %d arêtes libres" % (
        _juge(s, r["faces"])["aretes_libres"])


@pytest.mark.parametrize("graine", [6, 39])
def test_un_sommet_eclate_en_sommets_voisins_ne_ferme_ni_n_ouvre_la_surface(graine):
    """Même loi, amas de forme usuelle : un sommet éclaté en k sommets à une demi-tolérance de lui, que referment
    des faces ailes (k) et un polygone central (k − 2). Mesuré à midi sur 60 graines (écart de 0,05 à 3
    tolérances, 20 % des faces retournées) : la loi du commit en ouvre 39, la loi réparée 5 (graines 6, 19, 26, 39,
    40 : 3 à 6 arêtes libres sur une surface fermée, et pour la graine 39 quatre paires incohérentes)."""
    s, f = _sphere(finesse=2)
    rng = np.random.default_rng(graine)
    v = int(rng.integers(0, len(s)))
    eps = _tolerance(s) * float(rng.choice([0.05, 0.2, 0.5, 1.0, 3.0]))
    s2, f2 = _eclater_un_sommet(s, f, v, eps, rng)
    assert _juge(s2, f2)["aretes_libres"] == 0
    h = f2.copy()
    k = rng.random(len(h)) < 0.2
    h[k] = h[k][:, ::-1]
    j = _juge(s2, _orienter(s2, h)["faces"])
    assert j["aretes_libres"] == 0 and j["paires_voisines_incoherentes"] == 0, j
