"""Poutres en porte-à-faux : la charge au bout libre.

Loi générale, sans valeur propre à un objet : une pièce rayonnante qui ne porte qu'une pièce la porte à son bout
libre (marge = épaisseur de la porteuse) ; une position chiffrée par la lecture (décalage, alignement) n'est jamais
déplacée.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application.engineering_assembly import demi_etendue, rotation_z  # noqa: E402
from application.engineering_assembly_pipeline import calculer  # noqa: E402

TOURS = json.loads((Path(__file__).parent / "fixtures" / "lecture_libre_drone_qwen27b.json").read_text(encoding="utf-8"))["tours"]


def _bout(c, bras: str, porte: str) -> float:
    """Matière restante entre le bord extérieur de la pièce portée et le bout du bras."""
    r, q = c["pieces"][bras], c["pieces"][porte]
    d = rotation_z(r.orientation_deg)[:3, :3] @ np.array([1.0, 0.0, 0.0])
    return (float(np.asarray(r.centre) @ d) + demi_etendue(r, d)) - (float(np.asarray(q.centre) @ d) + demi_etendue(q, d))


def test_support_centre_sur_un_bras_passe_au_bout_libre():
    """Run réel n° 1 : support « centré » sur un bras de 100 mm qui dépassait de 48 mm au-delà du moteur."""
    c = calculer(copy.deepcopy(TOURS[0]))
    assert all(x["ok"] for x in c["controles"].values()), [k for k, x in c["controles"].items() if not x["ok"]]
    for k in range(1, 5):
        assert _bout(c, f"bras_moteur_{k}", f"support_moteur_{k}") == pytest.approx(5.0, abs=0.6)
        # moteur et hélice ont suivi leur support
        s, m = c["pieces"][f"support_moteur_{k}"], c["pieces"][f"moteur_brushless_{k}"]
        assert np.allclose(np.asarray(s.centre)[:2], np.asarray(m.centre)[:2], atol=0.5)
    assert sum("bout libre" in d["decision"] for d in c["decisions"]) == 4


def test_position_chiffree_par_la_lecture_n_est_pas_deplacee():
    ex = copy.deepcopy(TOURS[0])
    sup = next(p for p in ex["pieces"] if p["nom"] == "support_moteur")
    sup["position"]["decalage_mm"] = [10, 0]
    c = calculer(ex)
    assert not any("bout libre" in d["decision"] for d in c["decisions"])
    assert _bout(c, "bras_moteur_1", "support_moteur_1") > 20.0
