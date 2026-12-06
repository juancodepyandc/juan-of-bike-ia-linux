"""f3d 2.5 rend la pose de repos aux bornes d'une animation (début : animation non appliquée ; fin : instant refusé
par arrondi). `milieu_scene.rendre_f3d` décale ces instants vers l'intérieur de la plage lue dans le fichier."""
from __future__ import annotations

import sys
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import milieu_scene as ms  # noqa: E402
from test_juge_3d_secondaire import cape_sur_deux_bras  # noqa: E402


def test_les_bornes_sont_decalees_vers_l_interieur():
    assert ms.instant_dans_la_plage(0.0, (0.0, 10.4)) == 1e-3
    assert ms.instant_dans_la_plage(10.4, (0.0, 10.4)) == 10.4 - 1e-3
    assert ms.instant_dans_la_plage(5.0, (0.0, 10.4)) == 5.0
    assert ms.instant_dans_la_plage(0.0, None) == 0.0          # sans animation : inchangé
    assert ms.instant_dans_la_plage(None, (0.0, 1.0)) is None  # rendu statique : inchangé
    assert abs(ms.instant_dans_la_plage(0.0, (0.0, 0.5)) - 0.0005) < 1e-12


def test_la_plage_est_lue_dans_le_fichier_et_appliquee_a_la_commande(tmp_path):
    glb = cape_sur_deux_bras(tmp_path / "cape.glb")
    plage = ms.plage_animation(glb)
    assert plage is not None and plage[0] == 0.0 and plage[1] > 0.0
    commandes = []

    def executer(commande, **_):
        commandes.append(commande)
        return type("R", (), {"returncode": 1, "stderr": ""})()

    r = ms.rendre_f3d(glb, tmp_path / "t0.png", 0.0, executer=executer)
    assert r["instant_s"] == 0.0 and r["instant_rendu_s"] > 0.0
    assert any(a.startswith("--animation-time=") and float(a.split("=")[1]) > 0 for a in commandes[0])
    r = ms.rendre_f3d(glb, tmp_path / "fin.png", plage[1], executer=executer)
    assert r["instant_rendu_s"] < plage[1]
