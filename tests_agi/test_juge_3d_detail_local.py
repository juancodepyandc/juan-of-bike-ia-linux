"""Détail local : un détail fin effacé sur une petite zone doit se voir, même quand la vue entière ne bouge presque pas.

Aucune forme ne représente un sujet : un quadrilatère texturé par une image d'aplats et de dégradés, avec une seule
petite zone de détail fin (un damier de rayures d'un à deux texels, comme des phalanges, des ongles ou des poils sur
un grand vêtement). Le modèle intact doit reproduire ce détail ; le même modèle avec la seule zone de détail floutée
doit le perdre nettement dans les fenêtres que le juge choisit (celles où la référence a le plus de détail), alors
que le juge de la vue entière ne la voit presque pas.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from juge_3d import detail_local, fidelite  # noqa: E402
from test_juge_3d_rendu_fidelite import POSE_FACE, _quad_texture, _octets, _reference  # noqa: E402


def _image(flou_detail: bool, n: int = 1024) -> np.ndarray:
    from scipy import ndimage

    y, x = np.mgrid[0:n, 0:n] / n
    lin = np.stack([0.10 + 0.30 * x, 0.08 + 0.25 * y * (1 - x), 0.12 + 0.20 * (1 - y)], axis=-1)
    lin[(x - 0.65) ** 2 + (y - 0.6) ** 2 < 0.04] = (0.45, 0.15, 0.08)
    zone = (np.abs(x - 0.25) < 0.08) & (np.abs(y - 0.25) < 0.08)
    yy, xx = np.mgrid[0:n, 0:n]
    rayures = ((xx // 6 + yy // 10) % 2).astype(float)
    lin[zone] *= (0.45 + 1.1 * rayures[zone])[:, None]
    if flou_detail:
        flou = ndimage.gaussian_filter(lin, (6, 6, 0))
        lin[zone] = flou[zone]
    return np.clip(lin, 0.02, 0.6)


@pytest.fixture(scope="module")
def mesures(tmp_path_factory):
    # Grille fine réduite pour le test (mémoire du rendu sur-échantillonné) : la zone de détail reste résolue.
    patch = pytest.MonkeyPatch()
    patch.setattr(detail_local, "COTE_MAX", 512)
    d = tmp_path_factory.mktemp("detail")
    reference = _reference(_image(False))
    sortie = {}
    for nom, flou in (("intact", False), ("efface", True)):
        glb = _quad_texture(d / ("%s.glb" % nom), _octets(_image(flou)))
        f = fidelite.mesurer(glb, reference, pose=POSE_FACE)
        assert f["mesurable"], f
        sortie[nom] = (f, detail_local.mesurer(glb, reference, rapport_fidelite=f))
    patch.undo()
    return sortie


def test_le_detail_intact_est_reproduit_dans_les_fenetres_de_detail(mesures):
    _, d = mesures["intact"]
    assert d["mesurable"], d
    assert d["structure_recalee"]["mediane"] > 0.9
    # Une copie exacte rend 0,70 à la grille de 512 (06/12/2026) : le rendu lit la texture en bilinéaire puis
    # moyenne 3 × 3 échantillons, la référence est moyennée en surface ; au pixel près, ces deux filtres n'ont pas
    # la même coupure. Le détail local se lit donc en RELATIF (avant/après, modèle contre modèle), pas en absolu.
    assert 0.6 < d["rapport_hf"]["mediane"] < 1.3


def test_un_detail_efface_sur_une_petite_zone_se_voit_localement_et_presque_pas_globalement(mesures):
    f_i, d_i = mesures["intact"]
    f_e, d_e = mesures["efface"]
    perte_locale = d_i["structure_recalee"]["mediane"] - d_e["structure_recalee"]["mediane"]
    perte_globale = f_i["structure"]["correlation_gradients"] - f_e["structure"]["correlation_gradients"]
    assert d_e["rapport_hf"]["mediane"] < 0.5 * d_i["rapport_hf"]["mediane"]
    assert perte_locale > 0.3
    assert perte_locale > 3 * max(perte_globale, 0.0)


def test_les_fenetres_jugees_sont_celles_ou_la_reference_a_du_detail(mesures):
    _, d = mesures["intact"]
    # La zone de détail est centrée en (0,25 ; 0,25) de l'image ; sur la grille, avec sa marge, elle reste dans le
    # quart haut-gauche : les fenêtres les plus riches doivent y tomber.
    centres = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in (f["boite"] for f in d["fenetres"][:4])]
    assert all(cx < 0.5 and cy < 0.5 for cx, cy in centres), centres
