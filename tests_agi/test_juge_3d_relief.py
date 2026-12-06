"""Relief non attesté par la référence (`fidelite._relief`) : une surface granuleuse que la photo ne montre pas
est mesurée ; un relief que la photo montre (du détail de luminance au même endroit) n'est pas compté.
Réponses connues sur des quadrilatères synthétiques, rendu numpy, sans carte graphique."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_juge_3d_rendu_fidelite as base  # noqa: E402
from juge_3d import fidelite  # noqa: E402

N = 64                      # subdivisions : une cellule = 4 pixels de la grille de 256


def _quad(chemin: Path, bosses: np.ndarray | None, couleur=(0.25, 0.22, 0.20)) -> Path:
    """Quadrilatère 2 × 2 de couleur unie ; `bosses` : hauteur z par sommet ((N+1)², ou None : plan)."""
    positions, faces, uv = base._quadrilatere(N)
    if bosses is not None:
        positions = positions.copy()
        positions[:, 2] = bosses
    image = base._octets(np.full((8, 8, 3), couleur))
    return base._ecrire_glb(chemin, [{"positions": positions, "faces": faces, "uv": uv, "image": image}])


def _grain(amplitude: float, gauche: bool = True, droite: bool = True, graine: int = 3) -> np.ndarray:
    """Hauteurs aléatoires par sommet (une surface granuleuse), limitées à une moitié si demandé."""
    positions, _, _ = base._quadrilatere(N)
    z = np.random.default_rng(graine).normal(scale=amplitude, size=len(positions))
    x = positions[:, 0]
    garde = (gauche & (x < -0.05)) | (droite & (x > 0.05))
    return np.where(garde, z, 0.0)


def _reference(detail_gauche: bool) -> np.ndarray:
    """Plaque de la couleur du modèle ; avec `detail_gauche`, la moitié gauche porte un grain de luminance fort
    (ce qu'une photo montre d'un relief éclairé), la droite reste unie."""
    from scipy import ndimage

    n = 1024
    lin = np.full((n, n, 3), (0.25, 0.22, 0.20))
    if detail_gauche:
        g = ndimage.gaussian_filter(np.random.default_rng(5).normal(size=(n, n)), 2.0)
        g = g / np.abs(g).max()
        lin[:, : n // 2] *= (1.0 + 0.8 * g[:, : n // 2])[..., None]
    return base._reference(np.clip(lin, 0.02, 0.6))


def _relief(chemin: Path, reference: np.ndarray) -> dict:
    r = fidelite.mesurer(chemin, reference, pose=base.POSE_FACE)
    assert r["mesurable"] is True, r
    return r["relief"]


def test_une_surface_plane_n_a_aucun_relief(tmp_path):
    r = _relief(_quad(tmp_path / "plan.glb", None), _reference(False))
    assert r["mesurable"] and r["angle_rms_deg"] < 0.5 and r["part_reference_plate"] > 0.95


def test_une_surface_granuleuse_sur_une_reference_unie_est_mesuree(tmp_path):
    r = _relief(_quad(tmp_path / "grain.glb", _grain(0.008)), _reference(False))
    assert r["mesurable"] and r["angle_rms_deg"] > 8.0


def test_le_relief_croit_avec_l_amplitude_du_grain(tmp_path):
    a = _relief(_quad(tmp_path / "a.glb", _grain(0.003)), _reference(False))["angle_rms_deg"]
    b = _relief(_quad(tmp_path / "b.glb", _grain(0.008)), _reference(False))["angle_rms_deg"]
    assert 0.5 < a < b


def test_un_relief_que_la_reference_montre_n_est_pas_compte(tmp_path):
    """Grain à gauche seulement, là où la photo montre du détail : la zone plate (droite) est lisse."""
    r = _relief(_quad(tmp_path / "atteste.glb", _grain(0.008, droite=False)), _reference(True))
    assert r["mesurable"] and r["angle_rms_deg"] < 1.0
    assert r["angle_rms_deg_sur_detail_montre"] > 8.0


def test_contre_le_meme_grain_du_cote_plat_est_compte(tmp_path):
    """Contre-preuve : le même grain posé du côté où la photo est unie est mesuré."""
    r = _relief(_quad(tmp_path / "non_atteste.glb", _grain(0.008, gauche=False)), _reference(True))
    assert r["mesurable"] and r["angle_rms_deg"] > 8.0


def _verdict(relief, recouvrement=0.93):
    lignes = [{"cle": "fidelite.relief", "instrument": "fidelite", "sens": "max", "mesure": relief, "statut": "avis"},
              {"cle": "fidelite.recouvrement", "instrument": "fidelite", "sens": "min", "mesure": recouvrement,
               "statut": "avis"}]
    return {"exigences": {"fidelite_reference": {"statut": "tenue", "controles": lignes}}}


def test_le_relief_est_un_controle_de_fidelite_qui_informe_sans_refuser():
    import importlib

    # import_module passe par sys.modules : un test qui a importé juge_3d sous patch.dict(sys.modules) laisse
    # l'attribut juge_3d.controles en place mais retire les modules ; « from juge_3d import controles » rendrait
    # alors l'ancien module (ses exigences inscrites dans un registre qui n'est plus celui de juge_3d.exigences).
    importlib.import_module("juge_3d.controles")  # inscrit les exigences
    from juge_3d.exigences import EXIGENCES

    c = next(c for c in EXIGENCES["fidelite_reference"] if c.cle == "fidelite.relief")
    assert c.sens == "max" and c.instrument == "fidelite" and c.avis and not c.resserrable
    assert "06/12/2026" in c.origine and "37,6" in c.origine          # l'origine porte l'étalonnage daté
    assert c.applicable({"fidelite": {"relief": {"mesurable": True}}}, {})
    assert not c.applicable({"fidelite": {"relief": {"mesurable": False}}}, {})


def test_un_raffinage_dont_le_relief_recule_n_est_pas_adopte():
    """Lion du 05/12/2026 : original 9,9°, UltraShape 19,1° — même si la silhouette progresse."""
    import raffinage_ultrashape as ru

    d = ru.comparer(_verdict(9.9044, 0.90), _verdict(19.0901, 0.95), instruments_decisifs=("fidelite",))
    assert not d["adopte"]
    assert any("fidelite.relief : recule" in r for r in d["raisons"])


def test_contre_un_raffinage_dont_le_relief_progresse_reste_adoptable():
    import raffinage_ultrashape as ru

    d = ru.comparer(_verdict(19.0, 0.90), _verdict(9.9, 0.95), instruments_decisifs=("fidelite",))
    assert d["adopte"], d["raisons"]
