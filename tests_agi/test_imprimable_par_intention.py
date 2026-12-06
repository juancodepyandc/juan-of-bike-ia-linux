"""L'usage lu dans la demande déclenche l'export imprimable ; l'option explicite et l'environnement l'emportent."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "application" / "python-services"))

from aurora_3d_pipeline import imprimable_demande  # noqa: E402


def test_un_prototype_imprimable_demande_le_solide():
    assert imprimable_demande(None, "printable_prototype", None) == "1"


def test_un_apercu_visuel_ne_le_demande_pas():
    assert imprimable_demande(None, "visual_preview", None) is None
    assert imprimable_demande(None, "character", None) is None
    assert imprimable_demande(None, None, None) is None


def test_l_option_explicite_l_emporte_sur_l_usage():
    assert imprimable_demande("off", "printable_prototype", None) == "0"
    assert imprimable_demande("on", "visual_preview", "0") == "1"


def test_un_environnement_deja_pose_n_est_pas_ecrase_par_l_usage():
    assert imprimable_demande(None, "printable_prototype", "0") is None
    assert imprimable_demande(None, "visual_preview", "1") is None
