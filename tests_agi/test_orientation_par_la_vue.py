"""Tourner chaque paroi vers l'extérieur d'après la vue : réponses connues, sans carte graphique (dessinateur numpy)."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
import trimesh

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import paroi_exterieure as pe  # noqa: E402

VUES, COTE = 48, 96        # comme tests_agi/test_paroi_exterieure.py : chaque face extérieure gagne un pixel


def _sphere(rayon: float, centre=(0.0, 0.0, 0.0), finesse: int = 2):
    m = trimesh.creation.icosphere(subdivisions=finesse, radius=rayon)
    return np.asarray(m.vertices) + np.asarray(centre), np.asarray(m.faces)


def _reunir(*pieces):
    sommets, faces, decalage = [], [], 0
    for s, f in pieces:
        sommets.append(s)
        faces.append(f + decalage)
        decalage += len(s)
    return np.concatenate(sommets), np.concatenate(faces)


def _normales(sommets, faces):
    t = sommets[faces]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    return n / np.linalg.norm(n, axis=1, keepdims=True), t.mean(axis=1)


def _sortantes(sommets, faces, centre=(0.0, 0.0, 0.0)):
    n, c = _normales(sommets, faces)
    return np.einsum("ij,ij->i", n, c - np.asarray(centre)) > 0


def _memes_orientations(sommets, a, b):
    return bool((np.einsum("ij,ij->i", _normales(sommets, a)[0], _normales(sommets, b)[0]) > 0).all())


def _incoherentes(faces):
    v = pe._voisines_par_arete(np.asarray(faces))
    return int(v["meme_sens"].sum())


def _orienter(sommets, faces, **k):
    return pe.orienter_par_la_vue(sommets, faces, directions=VUES, resolution=COTE, **k)


def _bol_epais(rayon=1.0, interieur=0.7, anneaux=6, meridiens=16):
    """Récipient ouvert à paroi épaisse, fermé et soudé : demi-sphère extérieure, demi-sphère intérieure (la
    cavité), couronne au bord. Rend aussi, pour chaque face, l'orientation juste (vers l'extérieur de la matière :
    dehors pour la coque, vers la cavité pour l'intérieur, vers le haut pour la couronne)."""
    lon = np.linspace(0, 2 * np.pi, meridiens, endpoint=False)
    sommets, index = [], {}

    def sommet(cle, p):
        index[cle] = len(sommets)
        sommets.append(p)

    for nom, r in (("ext", rayon), ("int", interieur)):
        for k in range(anneaux):
            theta = k / anneaux * np.pi / 2
            for j, l in enumerate(lon):
                sommet((nom, k, j), [r * np.cos(theta) * np.cos(l), r * np.cos(theta) * np.sin(l), -r * np.sin(theta)])
        sommet((nom, "pole"), [0.0, 0.0, -r])
    faces, voulu = [], []

    def face(a, b, c, sens):
        faces.append([index[a], index[b], index[c]])
        voulu.append(sens)

    for nom in ("ext", "int"):
        for k in range(anneaux):
            for j in range(meridiens):
                jj = (j + 1) % meridiens
                bas = (nom, k + 1, j) if k + 1 < anneaux else (nom, "pole")
                bas2 = (nom, k + 1, jj) if k + 1 < anneaux else (nom, "pole")
                face((nom, k, j), (nom, k, jj), bas, nom)
                if k + 1 < anneaux:
                    face((nom, k, jj), bas2, bas, nom)
    for j in range(meridiens):
        jj = (j + 1) % meridiens
        face(("ext", 0, j), ("int", 0, j), ("int", 0, jj), "couronne")
        face(("ext", 0, j), ("int", 0, jj), ("ext", 0, jj), "couronne")
    s, f = np.asarray(sommets), np.asarray(faces)
    voulu = np.asarray(voulu)
    n, c = _normales(s, f)
    juste = np.where(voulu == "ext", np.einsum("ij,ij->i", n, c) > 0,
                     np.where(voulu == "int", np.einsum("ij,ij->i", n, c) < 0, n[:, 2] > 0))
    f[~juste] = f[~juste][:, ::-1]
    return s, f


def test_les_cotes_vus_d_une_sphere_bien_orientee_sont_tous_des_endroits():
    s, f = _sphere(1.0)
    c = pe.cotes_vus(s, f, directions=VUES, resolution=COTE)
    assert (c["endroit"] > 0).all() and c["envers"].sum() == 0
    retournee = pe.cotes_vus(s, f[:, ::-1], directions=VUES, resolution=COTE)
    assert retournee["endroit"].sum() == 0 and (retournee["envers"] == c["endroit"]).all()


def test_une_coque_fermee_dont_une_region_est_retournee_ressort_entierement_tournee_vers_l_exterieur():
    s, f = _sphere(1.0)
    _, centres = _normales(s, f)
    region = centres[:, 2] > 0.3                                   # une calotte entière à l'envers
    f_abime = f.copy()
    f_abime[region] = f_abime[region][:, ::-1]
    assert not _sortantes(s, f_abime)[region].any()
    r = _orienter(s, f_abime)
    assert r["rapport"]["retourne"] and r["rapport"]["retournees"] == int(region.sum())
    assert _sortantes(s, r["faces"]).all() and _incoherentes(r["faces"]) == 0
    assert r["rapport"]["pixels_par_l_envers_apres"] == 0 < r["rapport"]["pixels_par_l_envers_avant"]


def test_une_coque_entierement_retournee_est_remise_a_l_endroit_d_un_bloc():
    s, f = _sphere(1.0)
    r = _orienter(s, f[:, ::-1])
    assert r["rapport"]["retournees"] == len(f) and _sortantes(s, r["faces"]).all()


def test_une_coque_double_triee_puis_orientee_ne_garde_que_la_paroi_exterieure_tournee_vers_dehors():
    dehors, dedans = _sphere(1.0), _sphere(0.9)
    s, f = _reunir((dehors[0], dehors[1][:, ::-1]), dedans)          # paroi extérieure livrée à l'envers
    tri = pe.garder_le_visible(s, f, directions=VUES, resolution=COTE, anneau="arête")
    assert len(tri["faces"]) == len(dehors[1])
    r = _orienter(tri["sommets"], tri["faces"])
    assert r["rapport"]["retourne"] and _sortantes(tri["sommets"], r["faces"]).all()
    assert np.allclose(np.linalg.norm(tri["sommets"], axis=1), 1.0)


def _couche_accrochee_par_un_sommet():
    """Une sphère et, dedans, une couche plus petite qui ne la touche qu'en UN sommet (non variété)."""
    dehors = _sphere(1.0)
    p = dehors[0][0]
    s_in, f_in = _sphere(0.3, finesse=1)          # ses facettes plongent plus vite que celles de la sphère
    q = int(np.argmax(s_in @ p))
    rotation = trimesh.geometry.align_vectors(s_in[q] / np.linalg.norm(s_in[q]), p)[:3, :3]
    s_in = s_in @ rotation.T + p * (1.0 - 0.3)
    assert np.allclose(s_in[q], p)
    s, f = _reunir(dehors, (s_in, f_in))
    f = np.where(f == len(dehors[0]) + q, 0, f)                     # le sommet commun
    return s, f, len(dehors[1])


def test_une_couche_interne_accrochee_par_un_sommet_non_variete_part_avec_l_anneau_par_arete():
    s, f, exterieures = _couche_accrochee_par_un_sommet()
    par_sommet = pe.garder_le_visible(s, f, directions=VUES, resolution=COTE, anneau="sommet")
    par_arete = pe.garder_le_visible(s, f, directions=VUES, resolution=COTE, anneau="arête")
    # l'anneau par sommet garde l'éventail de la couche interne autour du sommet commun : c'est le défaut
    assert par_sommet["rapport"]["faces_gardees"] > exterieures
    assert par_arete["rapport"]["faces_gardees"] == exterieures
    assert par_arete["gardees"][:exterieures].all() and not par_arete["gardees"][exterieures:].any()
    r = _orienter(par_arete["sommets"], par_arete["faces"][:, ::-1])
    assert _sortantes(par_arete["sommets"], r["faces"]).all()


def test_un_recipient_ouvert_garde_l_interieur_tourne_vers_l_observateur():
    s, f = _bol_epais()
    intact = _orienter(s, f)
    assert not intact["rapport"]["retourne"] and intact["faces"] is f   # déjà juste : rien ne bouge
    # la cavité livrée à l'envers (tournée vers la matière) est remise face à celui qui regarde dans le bol
    _, centres = _normales(s, f)
    cavite = np.linalg.norm(centres, axis=1) < 0.85
    f_abime = f.copy()
    f_abime[cavite] = f_abime[cavite][:, ::-1]
    r = _orienter(s, f_abime)
    assert _memes_orientations(s, r["faces"], f) and r["rapport"]["retournees"] == int(cavite.sum())


def _feuillet(cote=8):
    g = np.linspace(-1, 1, cote + 1)
    x, y = np.meshgrid(g, g)
    s = np.column_stack([x.ravel(), y.ravel(), 0.2 * np.sin(2 * x.ravel()) * np.cos(y.ravel())])
    i = (np.arange(cote)[:, None] * (cote + 1) + np.arange(cote)[None, :])
    a, b, c, d = i, i + 1, i + cote + 1, i + cote + 2
    f = np.concatenate([np.stack([a, b, d], -1).reshape(-1, 3), np.stack([a, d, c], -1).reshape(-1, 3)])
    return s, f


def test_un_feuillet_ouvert_vu_des_deux_cotes_n_est_ni_mis_en_damier_ni_retourne_en_boucle():
    s, f = _feuillet()
    c = pe.cotes_vus(s, f, directions=VUES, resolution=COTE)
    assert (c["endroit"] > 0).all() and (c["envers"] > 0).all()      # chaque face est vue des deux côtés
    premier = _orienter(s, f)
    assert _incoherentes(premier["faces"]) == 0                      # une seule orientation pour tout le feuillet
    second = _orienter(s, premier["faces"])
    assert not second["rapport"]["retourne"] and second["faces"] is premier["faces"]


def _ruban_de_moebius(tours=48, largeur=0.3):
    u = np.linspace(0, 2 * np.pi, tours, endpoint=False)
    s = []
    for v in (-largeur, largeur):
        s.append(np.column_stack([(1 + v * np.cos(u / 2)) * np.cos(u), (1 + v * np.cos(u / 2)) * np.sin(u),
                                  v * np.sin(u / 2)]))
    s = np.concatenate(s)
    f = []
    for k in range(tours):
        a, b = k, k + tours
        if k + 1 < tours:
            c, d = k + 1, k + 1 + tours
        else:
            c, d = tours, 0                                               # la demi-torsion recolle les bords croisés
        f += [[a, c, b], [b, c, d]]
    return s, np.asarray(f)


def test_une_nappe_non_orientable_sans_dehors_reste_d_un_bloc_et_n_est_coupee_qu_une_fois():
    # Un ruban de Möbius vu en entier : chaque face se voit des deux côtés, la vue ne dit pas où est le dehors.
    # Aucune face ne décide sur le bruit de ses pixels : le ruban garde son orientation native (sa seule couture est
    # sa torsion) et la torsion, qui se voit, est coupée en une face, là où c'est le moins vu.
    s, f = _ruban_de_moebius()
    assert pe._nappes(len(f), **{k: pe._voisines_par_arete(f)[k] for k in ("f1", "f2", "meme_sens")})[
        "non_orientable"].all()
    c = pe.cotes_vus(s, f, directions=VUES, resolution=COTE)
    assert ((c["endroit"] > 0) & (c["envers"] > 0)).all()
    r = _orienter(s, f)
    rp = r["rapport"]
    assert rp["part_aire_dans_une_nappe_non_orientable"] == pytest.approx(1.0)
    assert rp["retournees"] == 0 and rp["morceaux_tordus_natifs"] == 1
    assert rp["plis_vus_retires"] == 0 and rp["torsions_coupees"]["faces"] == int((~r["gardees"]).sum()) == 1
    assert rp["paires_incoherentes_apres"] == 0 and rp["part_aire_non_orientable_apres"] == 0.0
    assert _incoherentes(r["faces"]) == 0
    assert not _orienter(s, r["faces"])["rapport"]["retourne"]        # une seconde passe ne change plus rien


def test_un_ruban_de_moebius_retourne_face_par_face_est_recousu_sur_la_couture_la_plus_courte():
    # Le même ruban, une face sur deux retournée : l'orientation native a une couture à chaque arête. La plus vue
    # des faces garde la sienne et les autres la suivent : il ne reste que la couture de la torsion.
    s, f = _ruban_de_moebius()
    abime = f.copy()
    abime[::2] = abime[::2][:, ::-1]
    assert _incoherentes(abime) > 40
    r = _orienter(s, abime)
    rp = r["rapport"]
    assert rp["morceaux_tordus_reorientes_depuis_leur_face_la_plus_vue"] == 1
    assert int((~r["gardees"]).sum()) <= 3 and rp["part_aire_non_orientable_apres"] == 0.0
    assert _incoherentes(r["faces"]) == 0


def test_une_torsion_cachee_est_retiree_sans_ouvrir_de_trou_visible():
    # Un ruban de Möbius enfermé dans une sphère opaque : jamais vu, il ne peut être orienté ; ses faces qui
    # portent la torsion sont retirées, la sphère reste entière et tournée vers dehors.
    dehors = _sphere(1.0)
    ruban = _ruban_de_moebius()
    s, f = _reunir((dehors[0], dehors[1][:, ::-1]), (ruban[0] * 0.4, ruban[1]))
    r = _orienter(s, f)
    assert r["rapport"]["part_aire_non_orientable_apres"] == 0.0 < r["rapport"]["part_aire_dans_une_nappe_non_orientable"]
    assert r["rapport"]["faces_cachees_retirees_sur_une_torsion"] > 0 and r["rapport"]["torsions_visibles"] == 0
    assert r["gardees"][:len(dehors[1])].all() and not r["gardees"][len(dehors[1]):].all()
    assert _sortantes(s, r["faces"][:len(dehors[1])]).all()
    sans = _orienter(s, f, retirer_les_torsions_cachees=False, retirer_les_plis_vus=False,
                     couper_les_torsions_restantes=False)
    assert sans["gardees"].all() and sans["rapport"]["part_aire_non_orientable_apres"] > 0


def test_un_dessin_qui_ne_couvre_rien_garde_l_orientation_native_et_le_dit():
    s, f = _sphere(1.0)
    r = pe.orienter_par_la_vue(s, f[:, ::-1], directions=8, resolution=32,
                               dessiner_pixels=lambda *a, **k: np.zeros(0, dtype=np.int64))
    assert r["rapport"]["retourne"] is False and "aucune face vue" in r["rapport"]["motif"]
    assert r["retournees"] is None


# ------------------------------------------------------------------------------------------- dans l'export natif

class _FauxMaillage:
    """Un faux CuMesh : init, read, et une unification native qui ne fait rien."""

    unifications = 0

    def init(self, sommets, faces):
        self.sommets, self.faces = np.array(sommets), np.array(faces)

    def read(self):
        return self.sommets, self.faces

    def unify_face_orientations(self):
        type(self).unifications += 1


def test_l_encadrement_oriente_apres_l_unification_native_puis_retablit_la_fonction(monkeypatch):
    monkeypatch.setattr(pe, "DIRECTIONS", VUES)
    monkeypatch.setattr(pe, "RESOLUTION", COTE)
    origine = _FauxMaillage.unify_face_orientations
    s, f = _sphere(1.0)
    journal: list = []
    with pe.orientation_par_la_vue(journal, module=_FauxMaillage):
        m = _FauxMaillage()
        m.init(s, f[:, ::-1])
        m.unify_face_orientations()
    assert _FauxMaillage.unify_face_orientations is origine and _FauxMaillage.unifications == 1
    assert _sortantes(*m.read()).all()
    assert journal[-1]["etape"] == "orientation d'après la vue" and journal[-1]["retournees"] == len(f)
    assert pe.resume(journal)["orientation"]["retournees"] == len(f)


def test_une_panne_du_dessin_laisse_la_surface_telle_quelle_et_le_dit(monkeypatch):
    def casse(*a, **k):
        raise RuntimeError("carte indisponible")

    monkeypatch.setattr(pe, "dessiner_pixels_en_numpy", casse)
    s, f = _sphere(1.0)
    journal: list = []
    with pe.orientation_par_la_vue(journal, module=_FauxMaillage):
        m = _FauxMaillage()
        m.init(s, f[:, ::-1])
        m.unify_face_orientations()
    assert np.array_equal(m.read()[1], f[:, ::-1])
    assert "carte indisponible" in journal[-1]["panne"]
    assert "carte indisponible" in pe.resume(journal)["orientation"]["panne"]


class _FauxBoucheur(_FauxMaillage):
    """Un faux CuMesh dont le bouchage rebouche chaque trou triangulaire (trois arêtes de bord en boucle)."""

    def fill_holes(self, max_hole_perimeter=0.03):
        f = self.faces
        a, b = f.reshape(-1), f[:, [1, 2, 0]].reshape(-1)
        cle = np.minimum(a, b) * (len(self.sommets) + 1) + np.maximum(a, b)
        _, inverse, compte = np.unique(cle, return_inverse=True, return_counts=True)
        bord = compte[inverse] == 1
        suivant = dict(zip(b[bord].tolist(), a[bord].tolist()))      # le bouchon parcourt le bord à rebours
        vus, ajout = set(), []
        for depart in suivant:
            if depart in vus:
                continue
            boucle = [depart]
            while suivant[boucle[-1]] != depart and len(boucle) < 4:
                boucle.append(suivant[boucle[-1]])
            vus.update(boucle)
            if len(boucle) == 3:
                ajout.append(boucle)
        if ajout:
            self.faces = np.concatenate([f, np.asarray(ajout)])

    def remove_faces(self, masque):
        self.faces = self.faces[~np.asarray(masque)]


def test_seul_le_bouchon_qu_une_vue_montre_est_garde(monkeypatch):
    monkeypatch.setattr(pe, "DIRECTIONS", VUES)
    monkeypatch.setattr(pe, "RESOLUTION", COTE)
    dehors, dedans = _sphere(1.0), _sphere(0.5)
    s, f = _reunir((dehors[0], dehors[1][1:]), (dedans[0], dedans[1][1:]))   # un trou dans chaque sphère
    journal: list = []
    with pe.bouchage_du_visible(journal, module=_FauxBoucheur):
        m = _FauxBoucheur()
        m.init(s, f)
        m.fill_holes(max_hole_perimeter=2.5)
    assert journal[-1]["bouchons"] == 2 and journal[-1]["bouchons_vus"] == 1 and journal[-1]["faces_retirees"] == 1
    _, faces = m.read()
    assert len(faces) == len(f) + 1                                  # le trou de la paroi visible est bouché
    assert faces[:, 0].max() < len(s) and (faces < len(dehors[0])).all(axis=1).sum() == len(dehors[1])
    assert pe.resume(journal)["bouchage"]["faces_retirees"] == 1


def test_une_panne_du_bouchage_du_visible_garde_le_bouchage_natif(monkeypatch):
    def casse(*a, **k):
        raise RuntimeError("carte indisponible")

    monkeypatch.setattr(pe, "faces_vues", casse)
    dehors, dedans = _sphere(1.0), _sphere(0.5)
    s, f = _reunir((dehors[0], dehors[1][1:]), (dedans[0], dedans[1][1:]))
    journal: list = []
    with pe.bouchage_du_visible(journal, module=_FauxBoucheur):
        m = _FauxBoucheur()
        m.init(s, f)
        m.fill_holes()
    assert len(m.read()[1]) == len(f) + 2 and "carte indisponible" in journal[-1]["panne"]


# ------------------------------------------------------------------------- plis vus : retrait qui ne se voit pas

def _boite(bas, haut):
    m = trimesh.creation.box(extents=np.subtract(haut, bas))
    m.apply_translation(0.5 * np.add(bas, haut))
    return np.asarray(m.vertices), np.asarray(m.faces)


def _plaque(cote=4, z=0.0):
    """Plaque carrée [0, cote]² à la hauteur z, normales vers +z, quadrillée au pas 1 (diagonale depuis le coin bas
    gauche de chaque carreau)."""
    g = np.arange(cote + 1, dtype=np.float64)
    x, y = np.meshgrid(g, g)
    s = np.column_stack([x.ravel(), y.ravel(), np.full(x.size, z)])
    i = (np.arange(cote)[:, None] * (cote + 1) + np.arange(cote)[None, :])
    a, b, c, d = i, i + 1, i + cote + 1, i + cote + 2
    return s, np.concatenate([np.stack([a, b, d], -1).reshape(-1, 3), np.stack([a, d, c], -1).reshape(-1, 3)])


def _decouvert(s, f, essai_faces):
    gardees = np.ones(len(f), dtype=bool)
    essai = np.zeros(len(f), dtype=bool)
    essai[essai_faces] = True
    groupe = np.full(len(f), -1)
    groupe[essai_faces] = np.arange(len(essai_faces))
    return pe._pixels_decouverts(s, f, gardees, essai, groupe, pe._souder_par_position(s, f), directions=VUES,
                                 resolution=COTE, dessiner_image=None, sur_carte=False)


def test_ce_que_decouvre_le_retrait_d_une_face_se_lit_pixel_par_pixel():
    s, f = _plaque()
    # Une facette rabattue sur la plaque : deux sommets de la plaque, le troisième juste au-dessus d'elle.
    s = np.vstack([s, [1.5, 1.4, 0.001]])
    p, q = 6, 7                                                   # les sommets (1, 1) et (2, 1)
    rabattue = np.array([[p, q, len(s) - 1]])
    f_pli = np.vstack([f, rabattue])
    gagnes, mauvais = _decouvert(s, f_pli, [len(f)])
    assert gagnes[len(f)] > 0 and mauvais[len(f)] == 0          # sa place est reprise par la plaque qu'elle couvre
    # La même facette au-dessus d'une plaque retournée : ce qu'elle cache est un envers.
    gagnes, mauvais = _decouvert(s, np.vstack([f[:, ::-1], rabattue]), [len(f)])
    assert mauvais[len(f)] == gagnes[len(f)] > 0
    # Une face de la plaque, sans rien derrière : le retrait ouvre un trou sur le fond.
    gagnes, mauvais = _decouvert(s, f, [5])
    assert mauvais[5] == gagnes[5] > 0
    # Une facette posée sur la plaque sans la toucher : un trou dans une paroi posée sur une autre se verrait.
    s2 = np.vstack([s, [[1.2, 2.2, 0.001], [1.8, 2.2, 0.001], [1.5, 2.6, 0.001]]])
    f2 = np.vstack([f, [[len(s2) - 3, len(s2) - 2, len(s2) - 1]]])
    gagnes, mauvais = _decouvert(s2, f2, [len(f)])
    assert mauvais[len(f)] == gagnes[len(f)] > 0


def _ruban_pose(pli=None, tours=48, largeur=0.15, hauteur=0.002, releve=1e-4):
    """Un ruban de Möbius couché sur une table, sa demi-torsion concentrée dans la moitié x < 0 et enfermée dans
    une boîte opaque. `pli` : la colonne k est rabattue au-delà de la colonne k + 1 (un peu plus étroite, pour que
    la facette rabattue reste au-dessus du ruban) et les deux colonnes sont relevées de `releve` : le carreau
    (k, k + 1) — faces 2k et 2k + 1 du ruban — est retourné par-dessus ses voisins."""
    u = 2 * np.pi * np.arange(tours) / tours
    avance = np.clip((u - 0.6 * np.pi) / (0.8 * np.pi), 0, 1)
    theta = np.pi * avance
    radial = np.stack([np.cos(u), np.sin(u), 0 * u], 1)
    travers = np.cos(theta)[:, None] * radial + np.sin(theta)[:, None] * np.array([0, 0, 1.0])
    milieu = radial.copy()
    milieu[:, 2] = hauteur + 0.3 * np.sin(np.pi * avance)
    bord0, bord1 = milieu - largeur * travers, milieu + largeur * travers
    if pli is not None:
        angle = u[pli + 1] + 0.5 * (u[1] - u[0])
        for bord, rayon in ((bord0, 1 - 0.8 * largeur), (bord1, 1 + 0.8 * largeur)):
            bord[pli, :2] = rayon * np.array([np.cos(angle), np.sin(angle)])
            bord[pli, 2] += releve
            bord[pli + 1, 2] += releve
    s = np.concatenate([bord0, bord1])
    f = []
    for k in range(tours):
        a, b = k, k + tours
        c, d = (k + 1, k + 1 + tours) if k + 1 < tours else (tours, 0)
        f += [[a, c, b], [b, c, d]]
    table = _boite((-1.6, -1.6, -0.2), (1.6, 1.6, 0.0))
    boite = _boite((-1.5, -1.5, 0.0005), (-0.05, 1.5, 0.6))
    s, f = _reunir(table, boite, (s, np.asarray(f)))
    return s, f, len(table[1]) + len(boite[1])


def test_un_ruban_couche_ne_perd_que_sa_torsion_cachee():
    s, f, decor = _ruban_pose()
    r = pe.orienter_par_la_vue(s, f, directions=96, resolution=192)
    rp = r["rapport"]
    assert rp["part_aire_dans_une_nappe_non_orientable"] > 0 and rp["part_aire_non_orientable_apres"] == 0.0
    assert rp["faces_cachees_retirees_sur_une_torsion"] > 0 and rp["plis_vus_retires"] == 0
    assert rp["torsions_visibles"] == 0 and rp["pixels_par_l_envers_apres"] == 0
    assert r["gardees"][:decor].all()                              # la table et la boîte restent entières


def test_un_pli_vu_dans_une_nappe_tordue_est_retire_sans_que_rien_ne_se_voie():
    k = 6
    s, f, decor = _ruban_pose(pli=k)
    sans = pe.orienter_par_la_vue(s, f, directions=96, resolution=192, retirer_les_plis_vus=False)
    assert sans["rapport"]["torsions_visibles"] > 0               # chaque face vue regarde dehors : le pli se tord
    r = pe.orienter_par_la_vue(s, f, directions=96, resolution=192)
    rp = r["rapport"]
    retirees_vues = np.flatnonzero(~r["gardees"][decor:])
    assert rp["plis_vus_retires"] == 2 and {2 * k, 2 * k + 1} <= set(retirees_vues.tolist())
    assert rp["torsions_visibles"] == 0 and rp["part_aire_non_orientable_apres"] == 0.0
    assert rp["pixels_par_l_envers_apres"] == 0 and r["gardees"][:decor].all()
    assert rp["plis_vus"]["pixels_qui_se_verraient"] > 0          # l'autre face de la paire, essayée, est restée


def test_une_torsion_en_plein_vue_est_gardee_car_son_retrait_se_verrait():
    s, f = _ruban_de_moebius()
    r = _orienter(s, f, couper_les_torsions_restantes=False)
    assert r["gardees"] is None and "torsion(s) restent" in r["rapport"]["motif"]   # rien n'a changé, et c'est dit
    assert r["rapport"]["plis_vus"]["refuses"] > 0
    assert r["rapport"]["plis_vus"]["pixels_qui_se_verraient"] > 0 and r["rapport"]["torsions_visibles"] >= 1
    coupe = _orienter(s, f)["rapport"]["torsions_coupees"]          # puis la coupe en dit le prix, en pixels
    assert coupe["faces"] >= 1 and coupe["pixels_des_faces_coupees"] > 0


def test_une_panne_du_controle_des_plis_garde_l_orientation_et_le_dit():
    def casse(*a, **k):
        raise RuntimeError("dessin indisponible")

    s, f = _ruban_de_moebius()
    abime = f.copy()
    abime[::2] = abime[::2][:, ::-1]
    r = pe.orienter_par_la_vue(s, abime, directions=VUES, resolution=COTE, dessiner_image=casse)
    rp = r["rapport"]
    assert "dessin indisponible" in rp["plis_vus"]["panne"] and "en panne" in rp["torsions_coupees"]["motif"]
    assert r["gardees"].all() and rp["torsions_visibles"] >= 1 and rp["torsions_coupees"]["faces"] == 0
    sain = pe.orienter_par_la_vue(s, abime, directions=VUES, resolution=COTE, retirer_les_plis_vus=False,
                                  couper_les_torsions_restantes=False)
    assert np.array_equal(r["faces"], sain["faces"])              # l'orientation d'après la vue est faite


def test_le_tri_du_decode_prend_l_anneau_demande(monkeypatch):
    monkeypatch.setattr(pe, "DIRECTIONS", VUES)
    monkeypatch.setattr(pe, "RESOLUTION", COTE)
    s, f, exterieures = _couche_accrochee_par_un_sommet()
    journal: list = []
    _, par_defaut = pe.trier_le_decode(s, f, journal)
    _, par_arete = pe.trier_le_decode(s, f, journal, anneau=pe.ANNEAU_DU_DECODE_ORIENTE)
    assert len(par_defaut) > exterieures == len(par_arete)
    assert [t["anneau"] for t in journal] == ["sommet", "arête"]


def test_l_encadrement_transmet_ses_reglages(monkeypatch):
    monkeypatch.setattr(pe, "DIRECTIONS", VUES)
    monkeypatch.setattr(pe, "RESOLUTION", COTE)
    s, f = _ruban_de_moebius()
    journal: list = []
    with pe.orientation_par_la_vue(journal, module=_FauxMaillage, retirer_les_plis_vus=False):
        m = _FauxMaillage()
        m.init(s, f)
        m.unify_face_orientations()
    assert journal[-1]["plis_vus"]["retirer_les_plis_vus"] is False and journal[-1]["plis_vus"]["essayes"] == 0


def test_une_panne_de_l_orientation_est_reprise_a_resolution_reduite(monkeypatch):
    monkeypatch.setattr(pe, "DIRECTIONS", VUES)
    origine = pe.orienter_par_la_vue
    essais: list = []

    def fragile(sommets, faces, **k):
        essais.append(k.get("resolution"))
        if k.get("resolution") == COTE:
            raise RuntimeError("mémoire de la carte pleine")
        return origine(sommets, faces, **k)

    monkeypatch.setattr(pe, "orienter_par_la_vue", fragile)
    s, f = _sphere(1.0)
    journal: list = []
    with pe.orientation_par_la_vue(journal, module=_FauxMaillage, resolution=COTE):
        m = _FauxMaillage()
        m.init(s, f[:, ::-1])
        m.unify_face_orientations()
    assert essais == [COTE, COTE // 2] and _sortantes(*m.read()).all()
    assert "mémoire de la carte pleine" in journal[-1]["repli"] and journal[-1]["resolution_du_repli"] == COTE // 2
    assert "panne" not in journal[-1] and "mémoire" in pe.resume(journal)["orientation"]["repli"]


def test_un_decode_trie_par_arete_sans_orientation_reussie_est_signale(monkeypatch):
    def casse(*a, **k):
        raise RuntimeError("carte indisponible")

    monkeypatch.setattr(pe, "orienter_par_la_vue", casse)
    s, f = _sphere(1.0)
    journal: list = [{"etape": "maillage décodé", "anneau": pe.ANNEAU_DU_DECODE_ORIENTE, "retire": True}]
    with pe.orientation_par_la_vue(journal, module=_FauxMaillage):
        m = _FauxMaillage()
        m.init(s, f[:, ::-1])
        m.unify_face_orientations()
    bilan = pe.resume(journal)
    assert "carte indisponible" in bilan["orientation"]["panne"] and "tri par sommet" in bilan["avertissement"]
    journal[-1].pop("panne")                                          # orientation réussie : rien à signaler
    assert "avertissement" not in pe.resume(journal)
