"""Loi d'épaisseur à l'export : une feuille sans épaisseur (deux copies d'un triangle, d'enroulements contraires,
comme la cape ou la mèche que le décodeur rend en double) devient une lentille fermée d'épaisseur infime au lieu de
garder un bord ouvert. Réponses connues, sans carte graphique (dessinateur numpy)."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import trimesh

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import paroi_exterieure as pe  # noqa: E402

VUES, COTE = 48, 96


def _grille(nx: int, nz: int, x=(-1.0, 1.0), z=(1.0, 2.0), y: float = 0.0):
    """Une feuille plane y = cste, en grille : sommets, faces dont l'endroit regarde +y."""
    xs, zs = np.linspace(*x, nx), np.linspace(*z, nz)
    gx, gz = np.meshgrid(xs, zs, indexing="ij")
    s = np.column_stack([gx.ravel(), np.full(gx.size, y), gz.ravel()])
    i = np.arange(nx * nz).reshape(nx, nz)
    a, b, c, d = i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel(), i[:-1, 1:].ravel()
    f = np.concatenate([np.column_stack([a, d, b]), np.column_stack([b, d, c])])
    return s, f


def _feuille_double(nx: int = 6, nz: int = 6, **k):
    """La feuille telle que le décodeur la rend : deux copies aux mêmes positions, sommets distincts, enroulements
    contraires (les deux côtés d'une paroi sans épaisseur)."""
    s, f = _grille(nx, nz, **k)
    return np.concatenate([s, s]), np.concatenate([f, f[:, ::-1] + len(s)])


def _reunir(*pieces):
    sommets, faces, decalage = [], [], 0
    for s, f in pieces:
        sommets.append(s)
        faces.append(f + decalage)
        decalage += len(s)
    return np.concatenate(sommets), np.concatenate(faces)


def _boite():
    m = trimesh.creation.box(extents=(2.0, 2.0, 2.0)).subdivide().subdivide()
    return np.asarray(m.vertices, np.float64), np.asarray(m.faces, np.int64)


def _orienter(s, f, **k):
    return pe.orienter_par_la_vue(s, f, directions=VUES, resolution=COTE, **k)


def _sortie(r, s):
    return np.asarray(r.get("sommets", s), np.float64), np.asarray(r["faces"], np.int64)


def test_une_feuille_seule_devient_une_lentille_fermee():
    s, f = _feuille_double()
    r = _orienter(s, f)
    s2, f2 = _sortie(r, s)
    topo = pe._topologie_du_juge(s2, f2)
    assert topo["aretes_libres"] == 0 and topo["faces_en_double"] == 0
    assert topo["paires_voisines_incoherentes"] == 0 and topo["aretes_multiples"] == 0
    # les deux côtés, chacun une fois ; aux deux coins, la corde et ses deux faces passent en éventail : chaque côté
    # de face à corde devient 4 faces (3 coins + 1 milieu) au lieu de 1
    assert len(f2) == len(f) + 4 * 2 * 3
    assert pe._copies_et_aires_nulles(s2, f2)["faces_confondues"] == 0
    ep = r["rapport"]["feuilles"]
    assert ep["feuilles_epaissies"] == len(f) // 2 and ep["sommets_ecartes"] == 16
    assert ep["cordes_ouvertes"] == 2 and ep["feuilles_en_eventail"] == 4
    # l'épaisseur est infime : chaque sommet reste à l'écart prescrit du plan, et pas au-delà
    diagonale = float(np.linalg.norm(np.ptp(s, axis=0)))
    ecart = np.abs(s2[np.unique(f2)][:, 1])
    assert ecart.max() <= pe.EPAISSEUR_DES_FEUILLES * diagonale * (1 + 1e-9)
    # les deux côtés sont plus loin l'un de l'autre que les deux soudures (loi : 2 tolérances ; juge : 1e-6)
    assert 2 * ecart.max() > 2 * pe.TOLERANCE_DE_SOUDURE * diagonale


def test_chaque_cote_de_la_lentille_regarde_dehors():
    s, f = _feuille_double()
    r = _orienter(s, f)
    s2, f2 = _sortie(r, s)
    t = s2[f2]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    milieu = t.mean(axis=1)[:, 1]
    penchees = np.abs(milieu) > 1e-12                         # faces qui touchent un sommet écarté
    assert penchees.any() and (np.sign(n[penchees, 1]) == np.sign(milieu[penchees])).all()


def test_contre_sans_la_loi_le_bord_reste_ouvert():
    """Contre-preuve : sans épaissir, la règle 0 ne garde qu'une copie et le bord de la feuille s'ouvre."""
    s, f = _feuille_double()
    sans = _orienter(s, f, epaissir_les_feuilles=False)
    topo = pe._topologie_du_juge(*_sortie(sans, s))
    assert topo["aretes_libres"] == 2 * (5 + 5)


def test_une_nageoire_posee_sur_une_boite_se_referme_sur_la_boite():
    boite = _boite()
    s, f = _reunir(boite, _feuille_double(5, 5))
    r = _orienter(s, f)
    s2, f2 = _sortie(r, s)
    topo = pe._topologie_du_juge(s2, f2)
    sans = pe._topologie_du_juge(*_sortie(_orienter(s, f, epaissir_les_feuilles=False), s))
    assert sans["aretes_libres"] > 0 and topo["aretes_libres"] == 0 and topo["faces_en_double"] == 0
    # la boîte ne bouge pas : ses sommets gardent leurs positions exactes
    assert np.array_equal(s2[: len(boite[0])], boite[0])


def test_une_bande_large_d_un_triangle_se_ferme_en_eventails():
    """Aucun sommet intérieur : chaque côté prend un sommet en son centre, la bande se ferme quand même."""
    s, f = _feuille_double(2, 6)
    r = _orienter(s, f)
    ep = r["rapport"]["feuilles"]
    assert ep["sommets_ecartes"] == 0 and ep["feuilles_en_eventail"] == len(f) // 2
    s2, f2 = _sortie(r, s)
    topo = pe._topologie_du_juge(s2, f2)
    assert topo["aretes_libres"] == 0 and topo["faces_en_double"] == 0 and topo["paires_voisines_incoherentes"] == 0
    assert len(r["origine"]) == len(f2) and set(np.unique(r["origine"])) <= set(range(len(f)))


def test_la_loi_relue_par_elle_meme_ne_change_plus_rien():
    """Idempotence : la lentille relue par la loi n'a plus de feuille (ses côtés sont à quatre tolérances)."""
    s, f = _feuille_double()
    r = _orienter(s, f)
    s2, f2 = _sortie(r, s)
    r2 = _orienter(s2, f2)
    assert r2["rapport"]["faces_confondues"].get("feuilles_sans_epaisseur", 0) == 0
    s3, f3 = _sortie(r2, s2)
    assert pe._topologie_du_juge(s3, f3)["aretes_libres"] == 0


def test_une_feuille_rendue_en_quatre_copies_se_ferme_en_une_seule_lentille():
    """Le décodé remaillé du 28/11 portait ses feuilles en groupes de plus de deux copies (1 673 copies retirées
    dans 600 groupes) : deux copies de chaque côté, sur des sommets tous distincts. Une seule copie contraire est
    rendue par triangle, et le bord se ferme quand même."""
    s, f = _feuille_double()
    s4, f4 = _reunir((s, f), (s, f))
    r = _orienter(s4, f4)
    s2, f2 = _sortie(r, s4)
    topo = pe._topologie_du_juge(s2, f2)
    assert topo["aretes_libres"] == 0 and topo["faces_en_double"] == 0 and topo["aretes_multiples"] == 0
    assert r["rapport"]["feuilles"]["feuilles_epaissies"] == len(f) // 2
    sans = pe._topologie_du_juge(*_sortie(_orienter(s4, f4, epaissir_les_feuilles=False), s4))
    assert sans["aretes_libres"] > 0
