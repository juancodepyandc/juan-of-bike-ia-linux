"""Un atlas isotrope : la mesure du rapport des axes, sa correction, et l'encadrement du dépliage natif.

Réponses connues : un dépliage sans étirement écrasé d'un facteur choisi doit être mesuré à ce facteur et rendu
isotrope ; le vrai empaqueteur (celui de l'export natif), sur des carrés et une bande très longue, doit reproduire
le défaut avec ses réglages par défaut et le perdre avec les réglages de `atlas_isotrope`.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import atlas_isotrope  # noqa: E402


def _surface_depliee(n: int = 12, graine: int = 3):
    """Une grille de triangles dans un plan incliné, dépliée sans étirement dans le carré unité."""
    rng = np.random.default_rng(graine)
    xs, ys = np.meshgrid(np.linspace(0.0, 1.0, n), np.linspace(0.0, 1.0, n), indexing="ij")
    plan = np.stack([xs.ravel(), ys.ravel()], axis=1)
    plan += rng.uniform(-0.2, 0.2, plan.shape) / n * ((plan > 0) & (plan < 1))     # triangles quelconques
    u, v = np.array([0.6, 0.0, 0.8]), np.array([0.0, 1.0, 0.0])                      # repère orthonormé du plan
    sommets = plan[:, :1] * u + plan[:, 1:] * v
    i, j = np.meshgrid(np.arange(n - 1), np.arange(n - 1), indexing="ij")
    a, b, c, d = i * n + j, (i + 1) * n + j, (i + 1) * n + j + 1, i * n + j + 1
    faces = np.concatenate([np.stack([a, b, c], -1).reshape(-1, 3), np.stack([a, c, d], -1).reshape(-1, 3)])
    return sommets, faces, plan.copy()


def test_les_reglages_suivent_la_texture_a_cuire():
    assert atlas_isotrope.options_d_empaquetage(4096) == {"resolution": 4096, "max_chart_size": 4096, "padding": 2}
    assert atlas_isotrope.options_d_empaquetage(8192)["padding"] == 4
    assert atlas_isotrope.options_d_empaquetage(1024)["padding"] == 1        # jamais sans marge
    with pytest.raises(ValueError):
        atlas_isotrope.options_d_empaquetage(0)


def test_un_depliage_sans_etirement_est_mesure_isotrope():
    sommets, faces, uv = _surface_depliee()
    m = atlas_isotrope.rapport_des_axes(sommets, faces, uv)
    assert m["mesurable"] and m["rapport"] == pytest.approx(1.0, abs=1e-9)
    assert m["anisotropie_mediane"] == pytest.approx(1.0, abs=1e-6) and m["anisotropie_p95"] == pytest.approx(1.0, abs=1e-6)


@pytest.mark.parametrize("facteur", [18.0, 139.0, 1.07])
def test_un_atlas_ecrase_est_mesure_a_son_facteur(facteur):
    sommets, faces, uv = _surface_depliee()
    ecrase = uv * np.array([1.0 / facteur, 1.0])          # atlas `facteur` fois plus large que haut, normalisé
    m = atlas_isotrope.rapport_des_axes(sommets, faces, ecrase)
    assert m["rapport"] == pytest.approx(facteur, rel=1e-9)
    assert m["anisotropie_mediane"] == pytest.approx(facteur, rel=1e-6)
    assert m["anisotropie_mediane_corrigee"] == pytest.approx(1.0, abs=1e-6)
    # dans l'autre sens : atlas plus haut que large
    m = atlas_isotrope.rapport_des_axes(sommets, faces, uv * np.array([1.0, 1.0 / facteur]))
    assert m["rapport"] == pytest.approx(1.0 / facteur, rel=1e-9)


def test_une_texture_non_carree_qui_compense_est_isotrope():
    sommets, faces, uv = _surface_depliee()
    ecrase = uv * np.array([1.0 / 4.0, 1.0])
    # Une texture quatre fois plus large que haute rend à chaque texel la même longueur dans les deux sens.
    m = atlas_isotrope.rapport_des_axes(sommets, faces, ecrase, taille=(4096.0, 1024.0))
    assert m["rapport"] == pytest.approx(1.0, rel=1e-9)


def test_un_ilot_degenere_ne_fausse_pas_la_mesure():
    sommets, faces, uv = _surface_depliee()
    ecrase = uv * np.array([1.0 / 18.0, 1.0])
    # Un barreau de deux triangles déplié mille fois trop long, comme celui qui a écrasé la lanterne.
    barreau = np.array([[0.0, 0.0, 2.0], [0.26, 0.0, 2.0], [0.26, 0.002, 2.0], [0.0, 0.002, 2.0]])
    uv_barreau = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1e-5], [0.0, 1e-5]])
    n = len(sommets)
    sommets2 = np.concatenate([sommets, barreau])
    faces2 = np.concatenate([faces, np.array([[n, n + 1, n + 2], [n, n + 2, n + 3]])])
    m = atlas_isotrope.rapport_des_axes(sommets2, faces2, np.concatenate([ecrase, uv_barreau]))
    assert m["rapport"] == pytest.approx(18.0, rel=1e-6)


def test_la_correction_rend_l_atlas_isotrope_et_reste_dans_le_carre():
    sommets, faces, uv = _surface_depliee()
    for facteur in (18.0, 1.0 / 18.0, 1.3):
        ecrase = uv * (np.array([1.0 / facteur, 1.0]) if facteur > 1 else np.array([1.0, facteur]))
        m = atlas_isotrope.rapport_des_axes(sommets, faces, ecrase)
        corrige, fait = atlas_isotrope.rendre_isotrope(ecrase, m["rapport"])
        apres = atlas_isotrope.rapport_des_axes(sommets, faces, corrige)
        assert apres["rapport"] == pytest.approx(1.0, abs=1e-9) and apres["anisotropie_p95"] == pytest.approx(1.0, abs=1e-6)
        assert corrige.min() >= 0.0 and corrige.max() <= 1.0
        assert fait["corrige"] and fait["axe_reduit"] == ("v" if facteur > 1 else "u")
        assert fait["part_du_carre_laissee_vide"] == pytest.approx(1.0 - min(facteur, 1.0 / facteur), rel=1e-9)
    intact, fait = atlas_isotrope.rendre_isotrope(uv, 1.0 + 1e-6)          # écart sous un texel : rien n'est touché
    assert not fait["corrige"] and np.array_equal(intact, uv)
    with pytest.raises(ValueError):
        atlas_isotrope.rendre_isotrope(uv, float("nan"))


def test_une_entree_sans_triangle_est_dite_non_mesurable():
    m = atlas_isotrope.rapport_des_axes(np.zeros((0, 3)), np.zeros((0, 3), dtype=int), np.zeros((0, 2)))
    assert m["mesurable"] is False and m["motif"]
    plat = atlas_isotrope.rapport_des_axes(np.zeros((3, 3)), np.array([[0, 1, 2]]), np.zeros((3, 2)))
    assert plat["mesurable"] is False


class _Maillage:
    """Un dépliage factice, à la signature de `cumesh.CuMesh.uv_unwrap`, qui rend un atlas écrasé."""

    recus: list = []
    ecrasement = 18.0

    def uv_unwrap(self, compute_charts_kwargs={}, xatlas_compute_charts_kwargs={}, xatlas_pack_charts_kwargs={},
                  return_vmaps=False, verbose=False):
        type(self).recus.append(dict(xatlas_pack_charts_kwargs))
        sommets, faces, uv = _surface_depliee()
        sortie = [sommets.astype(np.float32), faces.astype(np.int32),
                  (uv * np.array([1.0 / self.ecrasement, 1.0])).astype(np.float32)]
        if return_vmaps:
            sortie.append(np.arange(len(sommets), dtype=np.int32))
        return tuple(sortie)


def test_le_depliage_encadre_recoit_les_reglages_et_rend_un_atlas_isotrope():
    _Maillage.recus = []
    origine = _Maillage.uv_unwrap
    journal: list = []
    with atlas_isotrope.depliage_isotrope(journal, classe=_Maillage) as etat:
        etat.taille_texture = 4096
        sommets, faces, uv, correspondance = _Maillage().uv_unwrap(compute_charts_kwargs={"a": 1}, return_vmaps=True)
    assert _Maillage.recus == [{"resolution": 4096, "max_chart_size": 4096, "padding": 2}]
    apres = atlas_isotrope.rapport_des_axes(sommets, faces, uv)
    assert apres["rapport"] == pytest.approx(1.0, abs=1e-5) and uv.dtype == np.float32
    assert len(correspondance) == len(sommets)                       # ce qui suit les coordonnées est rendu tel quel
    assert _Maillage.uv_unwrap is origine and not hasattr(_Maillage, atlas_isotrope._ORIGINE)
    bilan = atlas_isotrope.resume(journal)
    assert bilan["rapport_des_axes"] == pytest.approx(18.0, rel=1e-5) and bilan["corrige"] is True
    assert bilan["anisotropie_mediane"] == pytest.approx(18.0, rel=1e-4)
    assert bilan["anisotropie_mediane_livree"] == pytest.approx(1.0, abs=1e-4) and bilan["pannes"] is None


def test_un_reglage_de_l_appelant_n_est_pas_remplace():
    _Maillage.recus = []
    with atlas_isotrope.depliage_isotrope(classe=_Maillage) as etat:
        etat.taille_texture = 2048
        _Maillage().uv_unwrap({}, {}, {"padding": 6})                  # arguments donnés par position
    assert _Maillage.recus == [{"padding": 6, "resolution": 2048, "max_chart_size": 2048}]


def test_sans_taille_de_texture_les_reglages_d_origine_sont_gardes_et_la_mesure_corrige_quand_meme():
    _Maillage.recus = []
    journal: list = []
    with atlas_isotrope.depliage_isotrope(journal, classe=_Maillage):
        sommets, faces, uv = _Maillage().uv_unwrap()
    assert _Maillage.recus == [{}]
    assert "taille de texture inconnue" in journal[0]["empaquetage_panne"]
    assert atlas_isotrope.rapport_des_axes(sommets, faces, uv)["rapport"] == pytest.approx(1.0, abs=1e-5)


def test_la_methode_d_origine_est_retablie_apres_une_panne_et_les_blocs_ne_s_empilent_pas():
    origine = _Maillage.uv_unwrap
    with pytest.raises(RuntimeError):
        with atlas_isotrope.depliage_isotrope(classe=_Maillage):
            raise RuntimeError("export interrompu")
    assert _Maillage.uv_unwrap is origine
    _Maillage.recus = []
    with atlas_isotrope.depliage_isotrope(classe=_Maillage) as dehors:
        dehors.taille_texture = 4096
        with atlas_isotrope.depliage_isotrope(classe=_Maillage) as dedans:
            dedans.taille_texture = 1024
            _Maillage().uv_unwrap()
        assert _Maillage.recus == [{"resolution": 1024, "max_chart_size": 1024, "padding": 1}]   # un seul encadrement
        _Maillage().uv_unwrap()
        assert _Maillage.recus[-1]["resolution"] == 4096
    assert _Maillage.uv_unwrap is origine and not hasattr(_Maillage, atlas_isotrope._ORIGINE)


def test_une_mesure_en_panne_rend_le_depliage_d_origine_et_le_dit():
    class Casse:
        def uv_unwrap(self, compute_charts_kwargs={}, xatlas_compute_charts_kwargs={}, xatlas_pack_charts_kwargs={},
                      return_vmaps=False, verbose=False):
            return ("pas", "un", "maillage")

    journal: list = []
    with atlas_isotrope.depliage_isotrope(journal, classe=Casse) as etat:
        etat.taille_texture = 4096
        assert Casse().uv_unwrap() == ("pas", "un", "maillage")
    assert journal[0]["mesure_panne"] and atlas_isotrope.resume(journal)["pannes"]


def _pieces_du_cas_construit():
    """400 carrés d'un côté, et une bande de 300 de long pour 0,02 de large : plus longue que l'atlas des carrés."""
    def carre(x, y):
        return (np.array([[x, y, 0], [x + 1, y, 0], [x + 1, y + 1, 0], [x, y + 1, 0]], dtype=np.float32),
                np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int32))

    n = 60
    xs = np.linspace(0.0, 300.0, n + 1, dtype=np.float32)
    bande_s = np.concatenate([np.stack([xs, np.zeros_like(xs), np.full_like(xs, 5.0)], 1),
                              np.stack([xs, np.full_like(xs, 0.02), np.full_like(xs, 5.0)], 1)])
    bande_f = np.array([[i, i + 1, n + 2 + i] for i in range(n)] + [[i, n + 2 + i, n + 1 + i] for i in range(n)],
                       dtype=np.int32)
    return [carre(2.0 * i, 2.0 * j) for i in range(20) for j in range(20)], (bande_s, bande_f)


def _empaqueter(pieces, **options):
    import torch
    from cumesh import xatlas as empaqueteur

    atlas = empaqueteur.Atlas()
    for sommets, faces in pieces:
        atlas.add_mesh(torch.from_numpy(sommets), torch.from_numpy(faces))
    atlas.compute_charts()
    atlas.pack_charts(**options)
    tous_s, toutes_f, tous_uv, decalage = [], [], [], 0
    for i, (sommets, _) in enumerate(pieces):
        correspondance, faces, uv = atlas.get_mesh(i)
        tous_s.append(sommets[correspondance.numpy()])
        toutes_f.append(faces.numpy() + decalage)
        tous_uv.append(uv.numpy())
        decalage += len(correspondance)
    return np.concatenate(tous_s), np.concatenate(toutes_f), np.concatenate(tous_uv)


def test_le_vrai_empaqueteur_ecrase_l_atlas_par_defaut_et_plus_avec_les_reglages():
    pytest.importorskip("cumesh", reason="l'empaqueteur de l'export natif n'est pas installé ici")
    carres, bande = _pieces_du_cas_construit()
    # Par défaut, comme l'export natif : la bande impose sa longueur à l'atlas et tous les carrés sont écrasés.
    sommets, faces, uv = _empaqueter(carres + [bande])
    defaut = atlas_isotrope.rapport_des_axes(sommets, faces, uv)
    assert max(defaut["rapport"], 1.0 / defaut["rapport"]) > 50.0 and defaut["anisotropie_mediane"] > 50.0
    # Avec les réglages : la bande est réduite pour tenir dans le côté, l'atlas redevient presque carré…
    sommets, faces, uv = _empaqueter(carres + [bande], **atlas_isotrope.options_d_empaquetage(1024))
    regle = atlas_isotrope.rapport_des_axes(sommets, faces, uv)
    assert 0.9 < regle["rapport"] < 1.1
    assert uv.min() >= 0.0 and uv.max() <= 1.0 + 1e-6
    # … et la correction du reste le rend isotrope : les carrés retrouvent des texels carrés.
    corrige, _ = atlas_isotrope.rendre_isotrope(uv, regle["rapport"])
    apres = atlas_isotrope.rapport_des_axes(sommets, faces, corrige)
    assert apres["rapport"] == pytest.approx(1.0, abs=1e-6) and apres["anisotropie_mediane"] < 1.02
