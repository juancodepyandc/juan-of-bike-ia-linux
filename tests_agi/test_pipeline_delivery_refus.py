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


def test_un_refus_de_scene_conserve_les_deux_glb_et_leurs_roles(tmp_path):
    run = tmp_path / "run_scene"
    maquette = _un_glb(run / "modele" / "maquette.glb", 1)
    visite = _un_glb(run / "modele" / "visite.glb", 2)
    avant = {fichier: fichier.read_bytes() for fichier in (maquette, visite)}
    resultat = {"ok": False, "is_scene": True, "final_mesh": str(visite),
                "livraison": {"scene_couleurs": str(maquette), "scene_visite": str(visite)}}
    rendu = pipeline_delivery.preserve_failed_mesh(resultat, run, run.name)
    assert rendu["livraison"] == resultat["livraison"] and rendu["final_mesh"] == str(visite)
    assert rendu["livraison_deja_rangee"] and rendu["mesh_produced"]
    assert all(fichier.read_bytes() == octets for fichier, octets in avant.items())


def test_recu_de_scene_detecte_la_modification_d_une_variante(tmp_path):
    import pytest
    from agi_core.operation_receipts import read_receipt, write_receipt

    visite = _un_glb(tmp_path / "visite.glb", 1)
    maquette = _un_glb(tmp_path / "maquette.glb", 2)
    resultat = {"ok": True, "is_scene": True, "final_mesh": str(visite),
                "livraison": {"scene_visite": str(visite), "scene_couleurs": str(maquette),
                              "scene_maquette": str(maquette), "scene_geometrie": None}}
    artifacts = pipeline_delivery.receipt_artifacts(resultat)
    assert artifacts == [visite, maquette]
    write_receipt(tmp_path, "run", "une scène", "producteur", resultat, artifacts)
    recu = read_receipt(tmp_path, "run", "une scène", "producteur")
    assert [f["path"] for f in recu["artifacts"]] == ["visite.glb", "maquette.glb"]
    _un_glb(maquette, 3)
    with pytest.raises(ValueError, match="bytes no longer match"):
        read_receipt(tmp_path, "run", "une scène", "producteur")


def test_recu_du_modele_dense_couvre_aussi_la_variante_jeu(tmp_path):
    import pytest
    from agi_core.operation_receipts import read_receipt, write_receipt

    dense = _un_glb(tmp_path / "modele_couleurs.glb", 1)
    jeu = _un_glb(tmp_path / "modele_couleurs_jeu.glb", 2)
    resultat = {"ok": True, "final_mesh": str(dense),
                "livraison": {"modele_couleurs": str(dense), "modele_couleurs_jeu": str(jeu)}}
    artifacts = pipeline_delivery.receipt_artifacts(resultat)
    assert artifacts == [dense, jeu]
    write_receipt(tmp_path, "run", "un modèle", "producteur", resultat, artifacts)
    read_receipt(tmp_path, "run", "un modèle", "producteur")
    _un_glb(jeu, 3)
    with pytest.raises(ValueError, match="bytes no longer match"):
        read_receipt(tmp_path, "run", "un modèle", "producteur")
