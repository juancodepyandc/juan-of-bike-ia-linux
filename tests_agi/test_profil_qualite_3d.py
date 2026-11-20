"""Un seul profil « précision maximale » pour l'interface, la ligne de commande et la route du tunnel."""
from __future__ import annotations

import re
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
SERVICES = RACINE / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import profil_qualite_3d  # noqa: E402


def test_une_valeur_choisie_par_l_utilisateur_l_emporte():
    environnement = {"AURORA_TRELLIS2_QUALITY": "512"}
    profil_qualite_3d.appliquer(environnement)
    assert environnement["AURORA_TRELLIS2_QUALITY"] == "512"
    assert environnement["AURORA_TRELLIS2_STEPS"] == profil_qualite_3d.PRECISION_MAXIMALE["AURORA_TRELLIS2_STEPS"]
    assert set(profil_qualite_3d.PRECISION_MAXIMALE) <= set(environnement)


def test_le_pipeline_applique_le_profil_sans_recopier_ses_valeurs():
    source = (SERVICES / "aurora_3d_pipeline.py").read_text(encoding="utf-8")
    bloc = source.split("    if args.max_precision:\n", 1)[1].split("\n\n", 1)[0]
    assert "profil_qualite_3d.appliquer(os.environ)" in bloc
    assert "setdefault(" not in bloc, "le pipeline fixe de nouveau lui-même des réglages de précision maximale"


def test_la_route_du_tunnel_applique_le_meme_profil_et_transmet_l_option():
    """La route posait ses propres valeurs, plus basses : c'est ainsi que le tunnel avait divergé."""
    source = (RACINE / "application" / "routes" / "vite_bp_routes.py").read_text(encoding="utf-8")
    assert "profil_qualite_3d.appliquer(_run_env)" in source
    assert 'cmd.append("--max-precision")' in source
    reglage_fixe_a_la_main = re.compile(
        r"""_run_env\[\s*["'](%s)["']\s*\]\s*=""" % "|".join(
            re.escape(nom) for nom in profil_qualite_3d.PRECISION_MAXIMALE if nom != "AURORA_VLM_MATERIALS"))
    assert reglage_fixe_a_la_main.findall(source) == []
