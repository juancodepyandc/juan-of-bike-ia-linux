"""Après un refus, une livraison déjà rangée reste telle qu'elle est : le fichier animé ne prend pas la place du modèle."""
from __future__ import annotations

import sys
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pipeline_delivery  # noqa: E402
from test_fichier_allege import _glb, _image  # noqa: E402


def _un_glb(chemin: Path, graine: int) -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    return _glb(chemin, [_image(graine)], [{"source": 0}], [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}])


def test_un_refus_apres_le_rangement_ne_deplace_plus_rien(tmp_path):
    run = tmp_path / "run_a"
    modele = _un_glb(run / "modele" / "modele_couleurs.glb", 1)
    anime = _un_glb(run / "mouvement" / "mouvement_couleurs.glb", 2)
    octets_modele, octets_anime = modele.read_bytes(), anime.read_bytes()
    # Le pipeline refuse un personnage animé : `final_mesh` désigne le fichier animé, la livraison est déjà rangée.
    resultat = {"ok": False, "error": "juge_mesure: rig_complet", "final_mesh": str(anime),
                "livraison": {"modele_couleurs": str(modele), "mouvement_couleurs": str(anime)}}
    rendu = pipeline_delivery.preserve_failed_mesh(resultat, run, "run_a")
    assert rendu["mesh_produced"] is True and rendu["validation_status"] == "failed" and rendu["ok"] is False
    assert rendu["livraison_deja_rangee"] is True and rendu["livraison"] == resultat["livraison"]
    assert modele.read_bytes() == octets_modele                 # le modèle statique n'est pas écrasé
    assert anime.is_file() and anime.read_bytes() == octets_anime  # le fichier animé reste à sa place


def test_un_resultat_reussi_est_rendu_tel_quel(tmp_path):
    resultat = {"ok": True, "final_mesh": "x.glb"}
    assert pipeline_delivery.preserve_failed_mesh(resultat, tmp_path, "run") is resultat


def test_sans_livraison_rangee_et_sans_maillage_le_resultat_le_dit(tmp_path):
    (tmp_path / "run_b").mkdir()
    rendu = pipeline_delivery.preserve_failed_mesh({"ok": False, "error": "panne"}, tmp_path / "run_b", "run_b")
    assert rendu["mesh_produced"] is False
