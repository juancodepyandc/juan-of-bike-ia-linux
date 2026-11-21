"""Ne garder que ce qui se voit de l'extérieur : réponses connues, sans carte graphique (dessinateur numpy)."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
import trimesh

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import paroi_exterieure as pe  # noqa: E402

VUES, COTE = 48, 96        # assez pour des sphères de 320 faces : chaque face extérieure gagne un pixel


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


def test_les_directions_couvrent_la_sphere():
    d = pe.directions_de_vue(256)
    assert d.shape == (256, 3) and np.allclose(np.linalg.norm(d, axis=1), 1.0)
    assert np.abs(d.mean(axis=0)).max() < 0.01                 # aucune direction privilégiée
    with pytest.raises(ValueError):
        pe.directions_de_vue(0)


def test_la_paroi_interieure_d_une_coque_double_est_retiree():
    dehors, dedans = _sphere(1.0), _sphere(0.9)
    sommets, faces = _reunir(dehors, dedans)
    r = pe.garder_le_visible(sommets, faces, directions=VUES, resolution=COTE)
    assert r["rapport"]["retire"] is True
    assert r["rapport"]["faces_gardees"] == len(dehors[1]) and len(r["faces"]) == len(dehors[1])
    assert r["gardees"][:len(dehors[1])].all() and not r["gardees"][len(dehors[1]):].any()
    # les sommets sont recompactés : ce qui reste est la sphère extérieure, à sa place
    assert len(r["sommets"]) == len(dehors[0]) and np.allclose(np.linalg.norm(r["sommets"], axis=1), 1.0)
    assert r["rapport"]["part_des_faces_vues"] == pytest.approx(0.5, abs=0.01)


def test_un_objet_enferme_dans_une_paroi_opaque_est_retire_mais_reste_derriere_une_paroi_non_occultante():
    bocal, contenu = _sphere(1.0), _sphere(0.3, centre=(0.1, 0.0, -0.2), finesse=1)
    sommets, faces = _reunir(bocal, contenu)
    opaque = pe.garder_le_visible(sommets, faces, directions=VUES, resolution=COTE)
    assert opaque["rapport"]["retire"] is True and len(opaque["faces"]) == len(bocal[1])
    # Le bocal est en verre : il ne cache rien. Son contenu se voit, tout est gardé.
    occultantes = np.concatenate([np.zeros(len(bocal[1]), bool), np.ones(len(contenu[1]), bool)])
    verre = pe.garder_le_visible(sommets, faces, occultantes=occultantes, directions=VUES, resolution=COTE)
    assert verre["rapport"]["retire"] is False and "rien à retirer" in verre["rapport"]["motif"]
    assert verre["faces"] is faces and verre["rapport"]["faces_occultantes"] == len(contenu[1])


def test_un_recipient_ouvert_garde_sa_cavite():
    # Deux demi-sphères emboîtées, ouvertes vers le haut : l'intérieur du bol se voit par son ouverture.
    def bol(rayon):
        s, f = _sphere(rayon, finesse=3)
        garde = (s[f][:, :, 2] <= 1e-9).all(axis=1)             # moitié basse
        f = f[garde]
        utiles, inverse = np.unique(f.reshape(-1), return_inverse=True)
        return s[utiles], inverse.reshape(-1, 3)

    sommets, faces = _reunir(bol(1.0), bol(0.8))
    r = pe.garder_le_visible(sommets, faces, directions=128, resolution=192)
    gardees = r["gardees"] if r["gardees"] is not None else np.ones(len(faces), bool)
    assert gardees.mean() > 0.98                                 # la cavité n'est pas retirée


def test_un_feuillet_mince_garde_ses_deux_faces():
    carre = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=float)
    dessus = np.array([[0, 1, 2], [0, 2, 3]])
    sommets, faces = _reunir((carre + [0, 0, 0.01], dessus), (carre - [0, 0, 0.01], dessus[:, ::-1]))
    r = pe.garder_le_visible(sommets, faces, directions=VUES, resolution=COTE)
    assert r["rapport"]["retire"] is False and r["faces"] is faces


def test_une_face_qui_touche_une_face_vue_est_gardee():
    faces = np.array([[0, 1, 2], [2, 3, 4], [5, 6, 7]])
    vues = np.array([True, False, False])
    assert pe._anneau(faces, vues).tolist() == [True, True, False]   # la deuxième partage le sommet 2, la troisième rien


def test_un_dessin_qui_ne_couvre_rien_ne_retire_rien_et_le_dit():
    sommets, faces = _reunir(_sphere(1.0), _sphere(0.9))
    r = pe.garder_le_visible(sommets, faces, directions=8, resolution=32,
                             dessiner=lambda *a, **k: np.zeros(0, dtype=np.int64))
    assert r["rapport"]["retire"] is False and "n'a pas couvert" in r["rapport"]["motif"]
    assert r["faces"] is faces
    with pytest.raises(ValueError):
        pe.faces_vues(np.zeros((0, 3)), np.zeros((0, 3), dtype=int))


def test_le_dessinateur_respecte_la_profondeur():
    # Deux carrés face à face le long de z : vu depuis -z vers +z, seul le plus proche gagne des pixels.
    carre = np.array([[-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0]], dtype=float)
    f = np.array([[0, 1, 2], [0, 2, 3]])
    sommets, faces = _reunir((carre + [0, 0, -0.5], f), (carre + [0, 0, 0.5], f))
    centre, rayon = np.zeros(3), 2.0
    devant = pe.dessiner_en_numpy(sommets, faces, np.array([0.0, 0.0, 1.0]), centre, rayon, 64)
    derriere = pe.dessiner_en_numpy(sommets, faces, np.array([0.0, 0.0, -1.0]), centre, rayon, 64)
    assert set(devant.tolist()) == {0, 1} and set(derriere.tolist()) == {2, 3}
