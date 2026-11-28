"""L'audit du pipeline dit par quelle loi les poids de peau ont été recalculés (28/11/2026).

Défaut prouvé par la vérification indépendante du chantier rig : l'entrée d'audit `poids_de_peau` du pipeline ne
gardait que le bilan chiffré (modifie, motif, avant, apres, duree_s, memoire_max_mo). La loi retenue et l'essai de
la bande harmonique, que `poids_de_peau.recalculer` rend dans son rapport, n'arrivaient pas dans
`journal/audit.json` : deux livraisons au même bilan ne disaient pas par quelle loi elles l'avaient obtenu.

Le rapport éprouvé ici est un vrai rapport de `recalculer`, sur un bras à deux os construit par les outils de
`test_poids_de_peau`. Sans carte graphique, sans Ollama ni réseau.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "application" / "python-services"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import aurora_3d_pipeline as pipeline  # noqa: E402
import poids_de_peau  # noqa: E402
import test_poids_de_peau as cas  # noqa: E402

SOURCE = SERVICES / "aurora_3d_pipeline.py"
BILAN = ("modifie", "motif", "avant", "apres", "duree_s", "memoire_max_mo")


@pytest.fixture(scope="module")
def recalcul(tmp_path_factory):
    """Un bras à deux os dont les poids montent en marches d'escalier : `recalculer` y retient une loi."""
    dossier = tmp_path_factory.mktemp("audit_du_rig")
    sommets, faces = cas._bras()
    joints, poids = cas._deux_os(sommets, lambda x: np.floor(np.clip((x - 0.7) / 0.6, 0, 0.999) * 4) / 3)
    source = cas._ecrire_glb(dossier / "escalier.glb", sommets, faces, joints, poids, cas.BRAS)
    return source, poids_de_peau.recalculer(source, dossier / "lisse.glb")


def test_l_audit_garde_la_loi_retenue_et_l_essai_de_bande_d_un_vrai_recalcul(recalcul):
    source, rapport = recalcul
    assert rapport["modifie"] is True, rapport.get("motif")
    assert isinstance(rapport.get("loi_retenue"), dict) and rapport["loi_retenue"].get("loi")
    assert isinstance(rapport.get("bande_harmonique"), dict)
    entree = pipeline._audit_des_poids_de_peau(source, rapport)
    assert entree["stage"] == "poids_de_peau" and entree["ok"] is True
    assert entree["fichier"] == "escalier.glb"
    assert entree["loi_retenue"] == rapport["loi_retenue"]
    assert entree["bande_harmonique"] == rapport["bande_harmonique"]
    for cle in BILAN:
        assert entree[cle] == rapport.get(cle)


def test_l_audit_se_relit_dans_le_journal_avec_sa_loi(recalcul):
    """`journal/audit.json` est écrit par `json.dumps(..., default=str)` : la loi doit s'y relire telle quelle."""
    source, rapport = recalcul
    relu = json.loads(json.dumps([pipeline._audit_des_poids_de_peau(source, rapport)], ensure_ascii=False,
                                 indent=1, default=str))[0]
    assert relu["loi_retenue"] == rapport["loi_retenue"]
    assert relu["bande_harmonique"]["loi"] == "bande_harmonique"
    assert relu["bande_harmonique"]["retenue"] is rapport["bande_harmonique"]["retenue"]


def test_l_audit_ne_recopie_pas_les_tableaux_de_calcul(recalcul):
    source, rapport = recalcul
    assert "candidats" in rapport and "calcul" in rapport
    entree = pipeline._audit_des_poids_de_peau(source, rapport)
    assert "candidats" not in entree and "calcul" not in entree and "controles" not in entree


def test_l_audit_n_invente_ni_loi_ni_bande():
    """Un rapport qui ne nomme aucune loi (fichier gardé avant tout essai) donne une entrée qui le dit par None."""
    entree = pipeline._audit_des_poids_de_peau("/un/dossier/modele.glb",
                                               {"modifie": False, "motif": "aucun candidat mesurable"})
    assert entree["fichier"] == "modele.glb"
    assert entree["loi_retenue"] is None and entree["bande_harmonique"] is None
    assert entree["modifie"] is False and entree["motif"] == "aucun candidat mesurable"


def test_le_pipeline_ecrit_cet_audit_par_cette_seule_fonction():
    arbre = ast.parse(SOURCE.read_text(encoding="utf-8"))
    appels = [n for n in ast.walk(arbre) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
              and n.func.id == "_audit_des_poids_de_peau"]
    assert len(appels) == 1

    def paires(dictionnaire):
        return {(c.value, v.value) for c, v in zip(dictionnaire.keys, dictionnaire.values)
                if isinstance(c, ast.Constant) and isinstance(v, ast.Constant)}

    reussites = [n for n in ast.walk(arbre) if isinstance(n, ast.Dict)
                 and {("stage", "poids_de_peau"), ("ok", True)} <= paires(n)]
    assert len(reussites) == 1
