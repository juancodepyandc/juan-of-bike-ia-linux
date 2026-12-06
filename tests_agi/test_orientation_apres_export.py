"""L'orientation d'après la vue doit tenir APRÈS l'export : une seule face par triangle (règle 0), sinon les copies
cachent derrière des arêtes multiples une incohérence que l'étape suivante fait reparaître. Sans carte graphique
(dessinateur numpy). Mesures réelles du défaut : application/output/3d/juge/paroi/20261128/."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
import trimesh

RACINE = Path(__file__).resolve().parents[1]
SERVICES = RACINE / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import paroi_exterieure as pe  # noqa: E402

VUES, COTE = 48, 96        # comme tests_agi/test_orientation_par_la_vue.py : chaque face extérieure gagne un pixel


def _sphere(rayon: float, finesse: int = 2):
    m = trimesh.creation.icosphere(subdivisions=finesse, radius=rayon)
    return np.asarray(m.vertices, np.float64), np.asarray(m.faces, np.int64)


def _sortantes(sommets, faces, centre=(0.0, 0.0, 0.0)):
    t = sommets[faces]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    return np.einsum("ij,ij->i", n, t.mean(axis=1) - np.asarray(centre)) > 0


def _incoherentes_soudees(sommets, faces):
    """Paires incohérentes vues comme le juge les voit : positions confondues soudées."""
    return int(pe._voisines_par_arete(pe._souder_par_position(sommets, faces))["meme_sens"].sum())


def _copier_a_l_envers(sommets, faces, region):
    """Chaque face de `region` reçoit une copie d'enroulement contraire, portée par des sommets NOUVEAUX à la même
    position : ce que laisse la réparation native des arêtes non variétés (sommets dédoublés)."""
    rang = np.flatnonzero(region)
    utilises = np.unique(faces[rang])
    neuf = np.full(len(sommets), -1, dtype=np.int64)
    neuf[utilises] = len(sommets) + np.arange(len(utilises))
    copies = neuf[faces[rang]][:, ::-1]
    return np.concatenate([sommets, sommets[utilises]]), np.concatenate([faces, copies]), len(faces)


def _garder_la_derniere_copie(sommets, faces):
    """Une étape aval qui ne garde qu'UNE face par triangle (ici la dernière copie, comme peut le faire toute
    déduplication qui ne regarde pas les voisines)."""
    soudees = pe._souder_par_position(sommets, faces)
    cle = np.sort(soudees, axis=1)
    _, inverse = np.unique(cle[::-1], axis=0, return_index=True)
    garder = np.zeros(len(faces), dtype=bool)
    garder[len(faces) - 1 - inverse] = True
    return faces[garder]


def _orienter(sommets, faces, **k):
    return pe.orienter_par_la_vue(sommets, faces, directions=VUES, resolution=COTE, **k)


# ------------------------------------------------------------------------------------- règle 0, en elle-même

def test_un_groupe_de_copies_garde_la_plus_vue_qui_recoit_les_pixels_de_tout_le_groupe_cote_par_cote():
    soudees = np.array([[0, 1, 2], [0, 2, 1], [1, 2, 0], [0, 1, 3]])     # trois copies du même triangle, une autre
    aire = np.ones(4)
    e = np.array([2, 5, 1, 7])
    r = np.array([0, 3, 4, 0])
    red = pe._reduire_les_faces_confondues(soudees, aire, e, r)
    assert red["gardees"].tolist() == [False, True, False, True]          # la plus vue (5 + 3 pixels) reste
    # la face 1 est d'enroulement contraire aux faces 0 et 2 : leur endroit est son envers, et inversement
    assert red["endroit"][1] == 5 + 0 + 4 and red["envers"][1] == 3 + 2 + 1
    assert red["endroit"][3] == 7 and red["envers"][3] == 0
    rap = red["rapport"]
    assert rap["groupes_de_faces_confondues"] == 1 and rap["faces_confondues_retirees"] == 2
    assert rap["groupes_confondus_d_enroulements_contraires"] == 1 and rap["groupes_confondus_vus_des_deux_cotes"] == 1


def test_une_face_d_aire_nulle_part_et_une_face_opaque_ne_se_confond_pas_avec_une_face_qui_laisse_voir():
    soudees = np.array([[0, 1, 2], [2, 1, 0], [0, 1, 4]])
    aire = np.array([1.0, 1.0, 0.0])
    red = pe._reduire_les_faces_confondues(soudees, aire, np.ones(3, int), np.zeros(3, int),
                                          occultantes=np.array([True, False, True]))
    assert red["gardees"].tolist() == [True, True, False]
    assert red["rapport"]["faces_d_aire_nulle_retirees"] == 1 and red["rapport"]["groupes_de_faces_confondues"] == 0


def test_sans_copie_ni_aire_nulle_la_loi_ne_touche_a_rien():
    s, f = _sphere(1.0)
    r = _orienter(s, f)
    assert r["faces"] is f and r["rapport"]["faces_confondues"]["faces_confondues_retirees"] == 0
    assert r["rapport"]["faces_confondues_apres"] == 0 and r["rapport"]["aretes_multiples_apres"] == 0


# --------------------------------------------------------------------- la loi rend une surface stable à l'aval

def _sphere_avec_calotte_copiee(seuil=0.55):
    s, f = _sphere(1.0)
    centres = s[f].mean(axis=1)
    region = centres[:, 2] > seuil                                  # une calotte entière, avec des sommets intérieurs
    s2, f2, origine = _copier_a_l_envers(s, f, region)
    # et une face d'aire nulle posée sur une arête de la sphère : son troisième sommet est un sommet dédoublé à la
    # position du premier (ce que laisse un dédoublement), elle dégénère à la soudure
    a, b = f[0, 0], f[0, 1]
    double = len(s2)
    s2 = np.concatenate([s2, s2[a][None]])
    f2 = np.concatenate([f2, [[a, b, double]]])
    return s2, f2, origine, int(region.sum())


def test_la_loi_ne_laisse_aucune_copie_ni_face_d_aire_nulle_et_garde_la_calotte_tournee_vers_dehors():
    s, f, origine, copiees = _sphere_avec_calotte_copiee()
    assert pe._copies_et_aires_nulles(s, f)["faces_confondues"] == 2 * copiees
    r = _orienter(s, f)
    rap = r["rapport"]
    assert rap["faces_confondues"]["faces_confondues_retirees"] == copiees
    assert rap["faces_confondues"]["faces_d_aire_nulle_retirees"] == 1
    assert rap["faces_confondues_apres"] == 0 and rap["faces_d_aire_nulle_apres"] == 0
    assert rap["aretes_multiples_apres"] == 0 and rap["paires_incoherentes_apres"] == 0
    assert len(r["faces"]) == origine and _sortantes(s, r["faces"]).all()
    # les masques portent sur les faces REÇUES : copies et face d'aire nulle ne sont pas gardées
    assert r["gardees"].shape == (len(f),) and r["gardees"].sum() == origine
    assert not r["gardees"][origine:].any()
    assert pe._copies_et_aires_nulles(s, r["faces"]) == {"faces_confondues": 0, "groupes_confondus": 0,
                                                         "groupes_confondus_d_enroulements_contraires": 0,
                                                         "faces_d_aire_nulle": 0, "faces_etroites": 0}


def test_une_calotte_copiee_vue_est_redressee_par_ses_pixels_meme_sans_la_regle_0():
    # Des copies VUES gagnent des pixels par z-fighting et leur vote les retourne : copies de même sens, qu'une
    # déduplication aval laisse cohérentes. Le défaut est ailleurs : dans les copies que rien ne montre.
    s, f, _, _ = _sphere_avec_calotte_copiee()
    ancienne = _orienter(s, f, une_face_par_triangle=False)
    assert _incoherentes_soudees(s, _garder_la_derniere_copie(s, ancienne["faces"])) == 0


def test_contre_preuve_sans_la_regle_0_une_deduplication_aval_fait_renaitre_des_paires_incoherentes():
    # Des copies CACHÉES (paroi interne d'une coque creuse) n'ont aucun pixel : sans la règle 0, chacune garde son
    # enroulement natif derrière ses arêtes multiples, et l'aval qui n'en garde qu'une retourne la calotte.
    s, f = _deux_spheres_dont_la_paroi_interne_est_copiee()
    ancienne = _orienter(s, f, une_face_par_triangle=False)
    assert ancienne["rapport"]["paires_incoherentes_apres"] == 0     # ce que la loi rapportait à la fin de son étape
    assert _incoherentes_soudees(s, _garder_la_derniere_copie(s, ancienne["faces"])) > 0   # ce que livre l'aval
    nouvelle = _orienter(s, f)
    apres = _garder_la_derniere_copie(s, nouvelle["faces"])
    assert len(apres) == len(nouvelle["faces"]) and _incoherentes_soudees(s, apres) == 0


def _deux_spheres_dont_la_paroi_interne_est_copiee():
    """Une coque creuse : sphère extérieure tournée vers dehors, sphère intérieure tournée vers le vide central
    (vers le centre). Une calotte de la paroi interne est copiée à l'envers, sur des sommets dédoublés."""
    dehors = _sphere(1.0)
    dedans = _sphere(0.8)
    s = np.concatenate([dehors[0], dedans[0]])
    f = np.concatenate([dehors[1], dedans[1][:, ::-1] + len(dehors[0])])
    interne = np.zeros(len(f), dtype=bool)
    interne[len(dehors[1]):] = True
    region = interne & (s[f].mean(axis=1)[:, 2] > 0.4)
    s2, f2, _ = _copier_a_l_envers(s, f, region)
    return s2, f2


def _hygiene_sur_maillage_eclate(sommets, faces):
    """L'hygiène topologique du générateur sur le maillage éclaté (chaque face ses trois sommets) : la borne haute
    des coutures que pose le dépliage UV de l'export."""
    from aurora_hunyuan.aurora_trellis_wrapper import hygiene_topologique_glb_mesh

    m = trimesh.Trimesh(sommets[faces].reshape(-1, 3), np.arange(3 * len(faces)).reshape(-1, 3), process=False)
    hygiene_topologique_glb_mesh(m)
    return np.asarray(m.vertices, np.float64), np.asarray(m.faces, np.int64)


def test_l_hygiene_du_generateur_sur_le_maillage_deplie_ne_fait_plus_renaitre_de_paire_apres_la_loi():
    s, f = _deux_spheres_dont_la_paroi_interne_est_copiee()
    ancienne = _orienter(s, f, une_face_par_triangle=False)
    assert ancienne["rapport"]["paires_incoherentes_apres"] == 0
    assert _incoherentes_soudees(*_hygiene_sur_maillage_eclate(s, np.asarray(ancienne["faces"]))) > 0
    nouvelle = _orienter(s, f)
    assert nouvelle["rapport"]["faces_confondues_apres"] == 0
    assert _incoherentes_soudees(*_hygiene_sur_maillage_eclate(s, np.asarray(nouvelle["faces"]))) == 0


# ------------------------------------------------------------------------------- instruments sur processeur

def _ruban_de_moebius(tours=24, largeur=0.3):
    u = np.linspace(0, 2 * np.pi, tours, endpoint=False)
    s = []
    for t in u:
        for w in (-largeur, largeur):
            s.append([(1 + w * np.cos(t / 2)) * np.cos(t), (1 + w * np.cos(t / 2)) * np.sin(t), w * np.sin(t / 2)])
    f = []
    for i in range(tours):
        a, b = 2 * i, 2 * i + 1
        if i + 1 < tours:
            c, d = 2 * (i + 1), 2 * (i + 1) + 1
        else:
            c, d = 1, 0                                              # le recollement retourné
        f += [[a, c, b], [b, c, d]]
    return np.asarray(s, np.float64), np.asarray(f, np.int64)


def test_le_diagnostic_d_un_fichier_trouve_la_boucle_qui_retourne_et_les_coutures(tmp_path):
    s, f = _ruban_de_moebius()
    chemin = tmp_path / "ruban.ply"
    trimesh.Trimesh(s, f, process=False).export(chemin)
    d = pe.diagnostiquer_l_orientation(str(chemin))
    assert d["part_aire_non_orientable"] == 1.0 and d["torsion"]["boucle_qui_retourne"]
    assert d["torsion"]["aretes_de_meme_sens_sur_la_boucle"] % 2 == 1
    # une sphère éclatée (chaque face ses sommets, comme aux coutures UV) dont une face est retournée
    s2, f2 = _sphere(1.0)
    f2 = f2.copy()
    f2[0] = f2[0][::-1]
    eclate = tmp_path / "sphere.ply"
    trimesh.Trimesh(s2[f2].reshape(-1, 3), np.arange(3 * len(f2)).reshape(-1, 3), process=False).export(eclate)
    d2 = pe.diagnostiquer_l_orientation(str(eclate))
    assert d2["soudure_exacte_concorde_avec_celle_du_juge"] and d2["paires_incoherentes"] == 3
    assert d2["paires"]["arete_sur_une_couture_du_fichier"] == 3 and d2["part_aire_non_orientable"] == 0.0
    assert "torsion" not in d2


def test_l_aval_rejoue_sur_processeur_situe_la_renaissance_des_paires_et_la_regle_0_l_empeche(tmp_path):
    s, f = _deux_spheres_dont_la_paroi_interne_est_copiee()
    chemin = tmp_path / "coque.ply"
    trimesh.Trimesh(s, f, process=False).export(chemin)
    brut = pe.rejouer_l_aval_sur_processeur(str(chemin))
    assert brut["etapes_communes"][0]["paires_voisines_incoherentes"] == 0
    eclate = brut["bornes"]["toutes les arêtes en couture"]
    assert eclate[0]["paires_voisines_incoherentes"] == 0 and eclate[-1]["paires_voisines_incoherentes"] > 0
    corrige = pe.rejouer_l_aval_sur_processeur(str(chemin), orienter=True)
    assert corrige["orientation_simulee"]["faces_confondues_apres"] == 0
    for borne in corrige["bornes"].values():
        assert all(e["paires_voisines_incoherentes"] == 0 and e["part_aire_non_orientable"] == 0.0 for e in borne)


def test_l_aval_ecrit_la_surface_de_fin_de_la_borne_sans_couture_quand_on_la_demande(tmp_path):
    s, f = _deux_spheres_dont_la_paroi_interne_est_copiee()
    chemin = tmp_path / "coque.ply"
    trimesh.Trimesh(s, f, process=False).export(chemin)
    sortie = tmp_path / "sous" / "fin.ply"
    r = pe.rejouer_l_aval_sur_processeur(str(chemin), orienter=True, maillage_sortie=str(sortie))
    ecrit = trimesh.load(sortie, process=False, force="mesh")
    fin = r["bornes"]["aucune couture"][-1]
    assert len(ecrit.faces) == fin["faces"] == r["maillage_sortie"]["faces"]
    import hashlib
    assert r["maillage_sortie"]["sha256"] == hashlib.sha256(sortie.read_bytes()).hexdigest()
    assert "maillage_sortie" not in pe.rejouer_l_aval_sur_processeur(str(chemin))


@pytest.mark.parametrize("vers", ["endroit", "envers"])
def test_une_calotte_copiee_livree_a_l_envers_ressort_tournee_vers_dehors(vers):
    s, f, origine, _ = _sphere_avec_calotte_copiee()
    if vers == "envers":
        f = f[:, ::-1]
    r = _orienter(s, f)
    assert len(r["faces"]) == origine and _sortantes(s, r["faces"]).all()
    assert _incoherentes_soudees(s, r["faces"]) == 0


def _tore(n_grand: int = 40, n_petit: int = 20, grand: float = 1.0, petit: float = 0.3):
    """Tore fermé (aucun bord) en grille (i, j) : la surface la plus simple sans rebord pour mesurer des bords."""
    i, j = np.meshgrid(np.arange(n_grand), np.arange(n_petit), indexing="ij")
    u, v = 2 * np.pi * i / n_grand, 2 * np.pi * j / n_petit
    s = np.stack([(grand + petit * np.cos(v)) * np.cos(u), (grand + petit * np.cos(v)) * np.sin(u),
                  petit * np.sin(v)], -1).reshape(-1, 3)
    idx = lambda a, b: (a % n_grand) * n_petit + (b % n_petit)  # noqa: E731
    a, b = i.reshape(-1), j.reshape(-1)
    f = np.concatenate([np.stack([idx(a, b), idx(a + 1, b), idx(a + 1, b + 1)], 1),
                        np.stack([idx(a, b), idx(a + 1, b + 1), idx(a, b + 1)], 1)])
    return s, f.astype(np.int64), idx


def test_une_fissure_de_largeur_nulle_se_dit_recousable_et_un_vrai_trou_non():
    s, f, idx = _tore()
    assert pe._bords_libres(s, f)["aretes_libres"] == 0
    # Fissure : le long de i = 10, pour 4 < j < 12, les faces du côté i ≥ 10 prennent des sommets dédoublés.
    fendu_s, fendu_f = s.copy(), f.copy()
    lievre = {idx(10, j): len(fendu_s) + k for k, j in enumerate(range(5, 12))}
    fendu_s = np.concatenate([fendu_s, s[list(lievre)]])
    centre_i = (np.arctan2(s[f][:, :, 1], s[f][:, :, 0]).mean(axis=1) % (2 * np.pi)) * 40 / (2 * np.pi)
    cote = centre_i > 10
    for ancien, nouveau in lievre.items():
        fendu_f[cote & (fendu_f == ancien).any(axis=1)] = np.where(
            fendu_f[cote & (fendu_f == ancien).any(axis=1)] == ancien, nouveau,
            fendu_f[cote & (fendu_f == ancien).any(axis=1)])
    fissure = pe._bords_libres(fendu_s, fendu_f)
    assert fissure["aretes_libres"] > 0 and fissure["boucles"] == 1
    # Seules les quatre arêtes qui touchent un bout de la fissure ont l'autre lèvre dans leur propre voisinage.
    assert fissure["aretes_libres"] == 16
    assert fissure["distance_a_la_surface_voisine_en_aretes"]["part_a_moins_de_0_1"] == 0.75
    assert fissure["distance_a_la_surface_voisine_en_aretes"]["mediane"] == 0.0
    # Trou : un bloc de 6 × 6 cases retiré ; l'autre rive est à six arêtes, rien ne le recouvre.
    case_i, case_j = np.divmod(np.arange(len(f)) % (40 * 20), 20)
    troue = f[~((case_i >= 10) & (case_i < 16) & (case_j >= 5) & (case_j < 11))]
    trou = pe._bords_libres(s, troue)
    assert trou["aretes_libres"] == 24 and trou["boucles"] == 1
    assert trou["distance_a_la_surface_voisine_en_aretes"]["part_a_moins_de_0_1"] == 0.0
    assert trou["distance_a_la_surface_voisine_en_aretes"]["part_a_moins_de_0_5"] <= 0.2


def _soudees_comme_le_juge(sommets, faces):
    """Faces réindexées par la soudure du juge (arrondi à 1e-6 de la diagonale), faces dégénérées retirées."""
    from juge_3d import maillage as lecture

    soude = lecture.souder(lecture.Maillage(np.asarray(sommets, np.float64), np.asarray(faces, np.int64),
                                            np.zeros(len(faces), np.int64)))
    return soude.faces


def test_des_copies_sur_des_sommets_presque_confondus_sont_reduites_comme_le_juge_les_voit():
    # La réparation et le remaillage laissent des sommets dédoublés à quelques 1e-7 de la diagonale l'un de l'autre :
    # le juge (grille de 1e-6) et l'aval (grille de 1e-5 en absolu) les soudent, une soudure exacte non.
    s, f = _deux_spheres_dont_la_paroi_interne_est_copiee()
    origine = len(_sphere(1.0)[0]) + len(_sphere(0.8)[0])
    diagonale = float(np.linalg.norm(np.ptp(s, axis=0)))
    decale = s.copy()
    decale[origine:] += 3e-7 * diagonale * np.array([1.0, -1.0, 1.0]) / np.sqrt(3)
    exacte = pe._souder_par_position(decale, f, tolerance_relative=0.0)
    assert pe._faces_confondues(exacte, np.ones(len(f)))["taille"].max() == 1       # exactement : aucune copie
    assert pe._faces_confondues(pe._souder_par_position(decale, f), np.ones(len(f)))["taille"].max() == 2
    r = _orienter(decale, f)
    assert r["rapport"]["faces_confondues_apres"] == 0
    juge = _soudees_comme_le_juge(decale, np.asarray(r["faces"]))
    assert int(pe._voisines_par_arete(juge)["meme_sens"].sum()) == 0
    assert len(np.unique(np.sort(juge, axis=1), axis=0)) == len(juge)               # aucune face en double
    # et l'aval qui ne garde qu'une face par triangle (soudure du juge) ne fait renaître aucune paire
    cle = np.sort(juge, axis=1)
    _, dernier = np.unique(cle[::-1], axis=0, return_index=True)
    assert int(pe._voisines_par_arete(juge[np.sort(len(juge) - 1 - dernier)])["meme_sens"].sum()) == 0


def test_la_soudure_par_distance_ne_depend_pas_du_repere():
    s, f = _sphere(1.0)
    jumeau = np.concatenate([s, s[:5] + 1e-6])                          # cinq sommets dédoublés à 1,7e-6
    faces = np.concatenate([f, [[len(s), len(s) + 1, len(s) + 2]]])
    angle = 0.7
    rotation = np.array([[np.cos(angle), -np.sin(angle), 0], [np.sin(angle), np.cos(angle), 0], [0, 0, 1]])
    a = pe._souder_par_position(jumeau, faces)
    b = pe._souder_par_position(jumeau @ rotation.T, faces)
    paires = np.unique(np.stack([a.reshape(-1), b.reshape(-1)], 1), axis=0)
    assert len(paires) == len(np.unique(a)) == len(np.unique(b))                    # mêmes regroupements
    assert len(np.unique(a)) == len(s)                                               # les jumeaux sont soudés
    assert len(np.unique(pe._souder_par_position(jumeau, faces, tolerance_relative=0.0))) == len(s) + 3


def test_contre_preuve_soudee_exactement_la_loi_laisse_les_copies_presque_confondues(monkeypatch):
    s, f = _deux_spheres_dont_la_paroi_interne_est_copiee()
    origine = len(_sphere(1.0)[0]) + len(_sphere(0.8)[0])
    decale = s.copy()
    decale[origine:] += 3e-7 * float(np.linalg.norm(np.ptp(s, axis=0))) * np.array([1.0, -1.0, 1.0]) / np.sqrt(3)
    exacte = pe._souder_par_position
    monkeypatch.setattr(pe, "_souder_par_position", lambda so, fa, tolerance_relative=0.0: exacte(so, fa, 0.0))
    r = _orienter(decale, f)
    juge = _soudees_comme_le_juge(decale, np.asarray(r["faces"]))
    cle = np.sort(juge, axis=1)
    _, dernier = np.unique(cle[::-1], axis=0, return_index=True)        # l'aval garde la dernière copie
    doubles = len(juge) - len(dernier)
    renaissent = int(pe._voisines_par_arete(juge[np.sort(len(juge) - 1 - dernier)])["meme_sens"].sum())
    assert doubles > 0 and renaissent > 0


# ------------------------------------------- règle 0 sans rien ouvrir (réparation après contre-preuve, 28/11/2026)

def _feuille(cote: float, n: int, decalage=(0.0, 0.0, 0.0)):
    xs = np.linspace(-cote, cote, n + 1)
    x, y = np.meshgrid(xs, xs, indexing="ij")
    s = np.stack([x, y, 0 * x], -1).reshape(-1, 3) + np.asarray(decalage)
    f = []
    for i in range(n):
        for j in range(n):
            a = i * (n + 1) + j
            f += [[a, a + n + 1, a + 1], [a + 1, a + n + 1, a + n + 2]]
    return s, np.asarray(f, np.int64)


def _sphere_et_feuille_double(decalage):
    """Une sphère fermée et une feuille d'épaisseur nulle faite de deux nappes dos à dos (mêmes triangles,
    enroulements contraires, sommets dédoublés) : comme chaîne de faces orientées, la feuille double est nulle et son
    bord n'est libre que si l'on n'en garde qu'une copie."""
    sp, fp = _sphere(1.0)
    sf, ff = _feuille(0.4, 6, decalage)
    s, f, _ = _copier_a_l_envers(np.concatenate([sp, sf]), np.concatenate([fp, ff + len(sp)]),
                                 np.r_[np.zeros(len(fp), bool), np.ones(len(ff), bool)])
    return s, f, len(fp), len(ff)


def _juge(sommets, faces):
    return pe._topologie_du_juge(np.asarray(sommets, np.float64), np.asarray(faces, np.int64))


def test_une_feuille_double_que_rien_ne_montre_part_entiere_et_la_surface_reste_fermee():
    s, f, n_sphere, n_feuille = _sphere_et_feuille_double((0.0, 0.0, 0.0))          # dans la sphère : cachée
    assert _juge(s, f)["aretes_libres"] == 0 and _juge(s, f)["faces_en_double"] == n_feuille
    r = _orienter(s, f)
    rap = r["rapport"]["faces_confondues"]
    assert rap["groupes_confondus_caches"] == n_feuille
    assert rap["groupes_confondus_retires_entierement"] == n_feuille
    sortie = np.asarray(r["faces"])
    j = _juge(s, sortie)
    assert len(sortie) == n_sphere and (j["aretes_libres"], j["faces_en_double"]) == (0, 0)
    assert j["paires_voisines_incoherentes"] == 0 and _sortantes(s, sortie).all()
    # contre-preuve : la loi d'avant (une copie par groupe, toujours) ouvrait le pourtour de la feuille
    sf, ff = _feuille(0.4, 6)
    pourtour = _juge(sf, ff)["aretes_libres"]
    assert pourtour == 24
    soudees = pe._souder_par_position(s, f)
    t = s[f]
    aire = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    red = pe._reduire_les_faces_confondues(soudees, aire, np.zeros(len(f), int), np.zeros(len(f), int))
    une_par_groupe = red["gardees"].copy()
    conf = pe._faces_confondues(soudees, aire)
    tete = np.zeros(len(f), bool)
    _, premiere = np.unique(conf["groupe"][conf["taille"] > 1], return_index=True)
    tete[np.flatnonzero(conf["taille"] > 1)[premiere]] = True
    une_par_groupe |= tete
    assert _juge(s, f[une_par_groupe])["aretes_libres"] == pourtour


def test_une_feuille_double_vue_garde_une_face_par_triangle_et_reste_visible():
    s, f, n_sphere, n_feuille = _sphere_et_feuille_double((3.0, 0.0, 0.0))          # dehors : vue des deux côtés
    r = _orienter(s, f)
    rap = r["rapport"]["faces_confondues"]
    assert rap["groupes_confondus_retires_entierement"] == 0 and rap["faces_confondues_retirees"] == n_feuille
    sortie = np.asarray(r["faces"])
    j = _juge(np.asarray(r["sommets"]), sortie)
    # La feuille vue garde ses deux côtés, écartés en lentille fermée (règle 8, `_epaissir_les_feuilles`) : son
    # pourtour, libre quand elle n'en gardait qu'un (24 arêtes), est refermé, sans face en double.
    assert len(sortie) >= n_sphere + 2 * n_feuille and j["faces_en_double"] == 0
    assert j["aretes_libres"] == 0 and j["aretes_multiples"] == 0
    sans = _orienter(s, f, epaissir_les_feuilles=False)
    assert _juge(s, np.asarray(sans["faces"]))["aretes_libres"] == 24


def test_un_sommet_scinde_referme_par_des_faces_etroites_reste_ferme_et_coherent_meme_livre_a_l_envers():
    s, f = _sphere(1.0)
    diagonale = float(np.linalg.norm(np.ptp(s, axis=0)))
    # Comme `_ecarter_un_sommet` de la contre-preuve : un demi-éventail passe sur un sommet neuf à 5e-6 × la
    # diagonale, deux faces étroites d'aire > 0 referment la coupure.
    a = 3
    autour = [tuple(np.roll(x, -int(np.flatnonzero(x == a)[0]))) for x in f if a in x]
    suivant = {p: q for _, p, q in autour}
    anneau = [autour[0][1]]
    while suivant[anneau[-1]] != anneau[0]:
        anneau.append(suivant[anneau[-1]])
    droite, neuf, g = set(anneau[:2]), len(s), []
    for x in f:
        if a in x:
            rr = tuple(np.roll(x, -int(np.flatnonzero(x == a)[0])))
            g.append([neuf, rr[1], rr[2]] if rr[1] in droite else list(rr))
        else:
            g.append(list(x))
    g += [[anneau[0], neuf, a], [neuf, anneau[2], a]]
    s2, f2 = np.concatenate([s, [s[a] + 5e-6 * diagonale * np.array([1.0, 0.0, 0.0])]]), np.asarray(g)
    for faces in (f2, f2[:, ::-1]):
        r = _orienter(s2, faces)
        sortie = np.asarray(r["faces"])
        exactes = pe._souder_par_position(s2, sortie, tolerance_relative=0.0)
        assert len(sortie) == len(f2) and _juge(s2, sortie)["aretes_libres"] == 0
        assert int(pe._voisines_par_arete(exactes)["meme_sens"].sum()) == 0
        assert r["rapport"]["faces_confondues"]["faces_degenerees_gardees_pour_ne_rien_ouvrir"] == 2
        assert r["rapport"]["faces_hors_nappes"]["paires_incoherentes_sur_les_positions_exactes"] == 0


def test_sur_le_rejeu_remaille_reel_sans_aucun_pixel_la_regle_0_garde_la_surface_fermee_sans_double():
    ply = (RACINE / "application" / "output" / "3d" / "juge" / "paroi" / "20261128" / "rejeu"
           / "avant_regle0_avec_remaillage.ply")
    if not ply.exists():
        pytest.skip("preuve absente")
    m = trimesh.load(ply, process=False)
    s, f = np.asarray(m.vertices, np.float64), np.asarray(m.faces, np.int64)
    t = s[f]
    aire = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    avant = _juge(s, f)
    assert avant["aretes_libres"] == 0 and avant["faces_en_double"] > 0
    red = pe._reduire_les_faces_confondues(pe._souder_par_position(s, f), aire, np.zeros(len(f), int),
                                          np.zeros(len(f), int),
                                          exactes=pe._souder_par_position(s, f, tolerance_relative=0.0))
    apres = _juge(s, f[red["gardees"] | red["hors_nappes"]])
    assert (apres["aretes_libres"], apres["faces_en_double"], apres["part_aire_non_orientable"]) == (0, 0, 0.0)
    assert apres["aretes_multiples"] < avant["aretes_multiples"]


def test_la_soudure_garde_des_grappes_de_diametre_borne_et_ne_depend_ni_de_l_ordre_ni_du_repere():
    rng = np.random.default_rng(5)
    s, f = _sphere(1.0)
    diagonale = float(np.linalg.norm(np.ptp(s, axis=0)))
    tolerance = pe.TOLERANCE_DE_SOUDURE * diagonale
    # un nuage serré autour de chaque sommet (dédoublements) : à moins d'une demi-tolérance les uns des autres, loin
    # du seuil (l'invariance vaut à la précision du calcul près, pas pour des distances égales à la tolérance)
    nuage = s[rng.integers(0, len(s), 4000)] + rng.uniform(-0.15, 0.15, (4000, 3)) * tolerance
    tout = np.concatenate([s, nuage])
    faces = np.concatenate([f, np.stack([len(s) + np.arange(0, 3999, 3)[:1333], len(s) + np.arange(1, 4000, 3)[:1333],
                                         len(s) + np.arange(2, 4000, 3)[:1333]], 1)])
    soudees = pe._souder_par_position(tout, faces)
    ident = np.full(len(tout), -1)
    ident[faces.reshape(-1)] = soudees.reshape(-1)
    for g in np.unique(ident[ident >= 0]):
        membres = tout[ident == g]
        assert float(np.linalg.norm(np.ptp(membres, axis=0))) <= 2.0 * tolerance * (1 + 1e-9)
    perm = rng.permutation(len(tout))
    inverse = np.empty_like(perm)
    inverse[perm] = np.arange(len(tout))
    deplace = tout[perm] * 7.0 + 3.0
    soudees_p = pe._souder_par_position(deplace, inverse[faces])
    # mêmes classes de sommets (par position d'origine), quels que soient l'ordre, l'échelle et la translation
    def classes(points, sf, ff):
        ident = {}
        for k, v in zip(ff.reshape(-1).tolist(), sf.reshape(-1).tolist()):
            ident[k] = v
        groupes = {}
        for k, v in ident.items():
            groupes.setdefault(v, set()).add(tuple(np.round(points[k], 12)))
        return sorted(sorted(x) for x in groupes.values())
    assert classes(tout, soudees, faces) == classes((deplace - 3.0) / 7.0, soudees_p, inverse[faces])


# ------------------------------------------------------------------- vue tramée du rejeu processeur (occultation)

def test_le_dessin_trame_du_juge_occulte_comme_le_dessin_de_reference_et_la_loi_y_redresse_une_calotte():
    """Le dessinateur processeur vectorisé (tramage du juge) cache ce qui est derrière : deux sphères concentriques,
    la petite n'y gagne aucun pixel, comme avec le dessinateur numpy de référence ; et la loi rejouée avec lui
    redresse une calotte copiée livrée à l'envers comme avec la référence (le rejeu processeur `vue="tramage"`
    mesure donc bien la loi avec occultation)."""
    s1, f1 = _sphere(1.0)
    s2, f2 = _sphere(0.5)
    s = np.concatenate([s1, s2])
    f = np.concatenate([f1, f2 + len(s1)])
    for dessin in (pe.dessiner_pixels_par_le_tramage_du_juge, pe.dessiner_pixels_en_numpy):
        vues = pe.cotes_vus(s, f, directions=VUES, resolution=COTE, dessiner_pixels=dessin)
        assert int(vues["endroit"][len(f1):].sum() + vues["envers"][len(f1):].sum()) == 0
        # au bord de la silhouette, une face rasante d'envers peut gagner un pixel (égalité de profondeur) : 11 sur
        # 106 929 mesurés pour le tramage du juge ; au-delà d'un millième, l'occultation serait fausse
        endroit, envers = int(vues["endroit"][:len(f1)].sum()), int(vues["envers"][:len(f1)].sum())
        assert endroit > 0 and envers <= 1e-3 * endroit
    sc, fc, origine, _ = _sphere_avec_calotte_copiee()
    fc = fc[:, ::-1].copy()
    o = pe.orienter_par_la_vue(sc, fc, directions=VUES, resolution=COTE,
                               dessiner_pixels=pe.dessiner_pixels_par_le_tramage_du_juge,
                               dessiner_image=pe.dessiner_image_par_le_tramage_du_juge)
    sortie = np.asarray(o["faces"])
    assert len(sortie) == origine and _sortantes(sc, sortie).all()
    assert o["rapport"]["faces_confondues_apres"] == 0 and _incoherentes_soudees(sc, sortie) == 0


def _bande(nx=36, ny=5, lx=1.8, ly=0.25, z=0.013):
    xs, ys = np.linspace(-lx, lx, nx + 1), np.linspace(-ly, ly, ny + 1)
    x, y = np.meshgrid(xs, ys, indexing="ij")
    s = np.stack([x.ravel(), y.ravel(), np.full(x.size, z)], 1)
    i, j = np.meshgrid(np.arange(nx), np.arange(ny), indexing="ij")
    i, j = i.ravel(), j.ravel()
    k = lambda a, b: a * (ny + 1) + b  # noqa: E731
    f = np.concatenate([np.stack([k(i, j), k(i + 1, j), k(i + 1, j + 1)], 1),
                        np.stack([k(i, j), k(i + 1, j + 1), k(i, j + 1)], 1)])
    return s, f.astype(np.int64)


def _aretes_libres_soudees(sommets, faces):
    arete = pe._aretes_des_faces(pe._souder_par_position(sommets, faces))[2]
    return int((np.bincount(arete) == 1).sum())


def test_une_feuille_double_a_demi_enfouie_perd_sa_partie_cachee_et_garde_sa_partie_vue():
    """Une bande faite de deux copies dos à dos (feuille d'épaisseur nulle, sommets dédoublés) traverse une sphère
    fermée : dedans, rien ne la montre ; dehors, elle est vue des deux côtés. La garder entière à une face par
    triangle (la loi du matin du 28/11 : une région touchée par un seul pixel ne perdait rien) laisse libre tout son
    pourtour ; la partie enfouie part entière (ses copies s'annulent, son retrait ne découvre rien) dès que cela
    laisse moins d'arêtes libres, et chaque triangle vu de la bande garde exactement une face."""
    sphere = trimesh.creation.icosphere(subdivisions=3, radius=1.0)
    sp, fp = np.asarray(sphere.vertices, np.float64), np.asarray(sphere.faces, np.int64)
    sb, fb = _bande()
    s = np.concatenate([sp, sb, sb])
    f = np.concatenate([fp, fb + len(sp), fb[:, ::-1] + len(sp) + len(sb)])
    une_face = np.concatenate([fp, fb + len(sp)])
    # La règle 0 seule (sans la lentille de la règle 8, mesurée plus bas) : une face par triangle vu.
    o = _orienter(s, f, epaissir_les_feuilles=False)
    sortie = np.asarray(o["faces"])
    rap = o["rapport"]["faces_confondues"]
    assert rap["groupes_confondus_retires_entierement"] > 0
    assert _aretes_libres_soudees(s, sortie) < _aretes_libres_soudees(s, une_face)
    assert _incoherentes_soudees(s, sortie) == 0 and o["rapport"]["faces_confondues_apres"] == 0
    centres_bande = sb[fb].mean(axis=1)
    dehors = np.linalg.norm(centres_bande, axis=1) > 1.03
    gardes = np.sort(pe._souder_par_position(s, sortie), axis=1)
    cles = {tuple(c) for c in gardes.tolist()}
    bande_soudee = np.sort(pe._souder_par_position(s, f)[len(fp):len(fp) + len(fb)], axis=1)
    assert all(tuple(c) in cles for c in bande_soudee[dehors].tolist())
    assert len(gardes) == len({tuple(c) for c in gardes.tolist()})
    # la sphère ne perd rien
    assert all(tuple(c) in cles for c in np.sort(pe._souder_par_position(s, f)[:len(fp)], axis=1).tolist())
    # Avec la règle 8, la partie vue garde ses deux côtés en lentille : plus aucun bord libre, rien en double.
    lentille = _orienter(s, f)
    j = pe._topologie_du_juge(np.asarray(lentille["sommets"]), np.asarray(lentille["faces"]))
    assert j["aretes_libres"] == 0 and j["faces_en_double"] == 0 and j["paires_voisines_incoherentes"] == 0


def test_les_faces_hors_nappes_se_tournent_comme_leurs_voisines_de_proche_en_proche():
    """`_tourner_comme_les_voisines` : une chaîne de faces libres (hors nappes) livrées à l'envers au milieu d'une
    sphère bien tournée se retourne entière, de proche en proche depuis ses voisines décidées, et rien d'autre ne
    bouge ; une libre sans aucune voisine décidée garde son orientation."""
    s, f = _sphere(1.0, finesse=3)
    voisines = pe._voisines_par_arete(f)
    chaine = [0]
    while len(chaine) < 12:                      # une chaîne de faces voisines par arête
        dernier = chaine[-1]
        suivantes = np.concatenate([voisines["f2"][voisines["f1"] == dernier], voisines["f1"][voisines["f2"] == dernier]])
        chaine.append(int(next(x for x in suivantes.tolist() if x not in chaine)))
    libres = np.zeros(len(f), dtype=bool)
    libres[chaine] = True
    livrees = f.copy()
    livrees[libres] = livrees[libres][:, [0, 2, 1]]
    tourner = pe._tourner_comme_les_voisines(livrees, ~libres, libres)
    assert np.array_equal(tourner, libres)
    seule = np.zeros(len(f), dtype=bool)
    seule[5] = True
    assert not pe._tourner_comme_les_voisines(livrees, np.zeros(len(f), dtype=bool), seule).any()
