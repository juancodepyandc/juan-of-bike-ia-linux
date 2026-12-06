"""Export imprimable : le solide est écrit À CÔTÉ du GLB d'affichage, qui reste identique octet pour octet.

Le solide vient du vrai `solide_imprimable.fabriquer` sur une petite grille (budget réduit par `functools.partial`),
la couleur du vrai report ; seul le juge de fidélité est factice quand il n'est pas l'objet du test. L'étape du
pipeline (`aurora_3d_pipeline._exporter_l_imprimable`) est appelée sur un résultat écrit à la main : aucune génération.
"""
from __future__ import annotations

import functools
import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "application" / "python-services"))

import trimesh  # noqa: E402

import export_imprimable  # noqa: E402
import solide_imprimable as si  # noqa: E402

BUDGET = 2_000_000 * si.OCTETS_PAR_NOEUD
PETIT = functools.partial(si.fabriquer, budget_memoire_octets=BUDGET)


def _sha(chemin: Path) -> str:
    return hashlib.sha256(Path(chemin).read_bytes()).hexdigest()


def _glb_colore(chemin: Path) -> Path:
    """Boîte de 10 cm subdivisée, couleur par sommet (rouge en haut, bleu en bas) : un fichier d'affichage glTF."""
    boite = trimesh.creation.box(extents=(0.1, 0.1, 0.1))
    for _ in range(3):
        boite = boite.subdivide()
    haut = boite.vertices[:, 1] > 0
    couleurs = np.where(haut[:, None], [220, 30, 30, 255], [30, 30, 220, 255]).astype(np.uint8)
    boite.visual = trimesh.visual.ColorVisuals(boite, vertex_colors=couleurs)
    boite.export(str(chemin))
    return chemin


def _faux_juge(fichier, exigences, contexte=None):
    solide = ".imprimable" in str(fichier)
    lignes = [{"cle": "fidelite.recouvrement", "mesure": 0.96 if solide else 0.95, "statut": "tenu"},
              {"cle": "fidelite.relief", "mesure": 6.5 if solide else 5.5, "statut": "tenu"}]
    return {"verdict": "accepte", "exigences": {"fidelite_reference": {"controles": lignes}}, "manques": [],
            "non_jugees": []}


def test_solid_is_written_beside_and_display_glb_is_byte_identical(tmp_path):
    (tmp_path / "modele").mkdir()
    affichage = _glb_colore(tmp_path / "modele" / "modele_couleurs.glb")
    reference = tmp_path / "face_detouree.png"
    reference.write_bytes(b"png")
    octets_avant, sha_avant = affichage.read_bytes(), _sha(affichage)
    rapport = export_imprimable.exporter(affichage, reference=reference, journal=tmp_path / "journal" / "imprimable.json",
                                         fabriquer=PETIT, juger=_faux_juge)
    assert affichage.read_bytes() == octets_avant and _sha(affichage) == sha_avant
    assert rapport["affichage_inchange"] is True and rapport["empreinte_affichage"] == sha_avant
    assert rapport["present"], rapport["motif"]
    stl, glb = Path(rapport["stl"]), Path(rapport["glb"])
    assert stl == affichage.with_name("modele_couleurs.imprimable.stl") and stl.is_file()
    assert glb == affichage.with_name("modele_couleurs.imprimable.glb") and glb.is_file()
    assert rapport["impression"]["solide_ferme_oriente"] is True
    assert rapport["fidelite"]["ecarts"] == {"recouvrement": pytest.approx(0.01), "relief": pytest.approx(1.0)}
    journal = json.loads((tmp_path / "journal" / "imprimable.json").read_text())
    assert journal["present"] is True and not any(k.startswith("_") for k in journal["fabrication"])


def test_a_refused_solid_is_absent_with_its_motive(tmp_path):
    feuille = trimesh.Trimesh(np.array([[0, 0, 0], [0.1, 0, 0], [0, 0, 0.1], [0.1, 0, 0.1]], float),
                              np.array([[0, 1, 2], [1, 3, 2]]), process=False)
    affichage = tmp_path / "feuille.glb"
    feuille.export(str(affichage))
    sha = _sha(affichage)
    rapport = export_imprimable.exporter(affichage, fabriquer=PETIT, juger=_faux_juge)
    assert rapport["present"] is False and rapport["motif"]
    assert not export_imprimable.chemins(affichage)[0].exists()
    assert _sha(affichage) == sha and rapport["affichage_inchange"] is True


def test_a_display_file_changed_during_export_is_never_reported_present(tmp_path):
    affichage = _glb_colore(tmp_path / "a.glb")

    def fabriquer_qui_touche(source, cible, **_k):
        Path(source).write_bytes(Path(source).read_bytes() + b"\0")
        return PETIT(source, cible, **_k)
    rapport = export_imprimable.exporter(affichage, fabriquer=fabriquer_qui_touche, juger=_faux_juge)
    assert rapport["present"] is False and rapport["affichage_inchange"] is False
    assert "a changé" in rapport["motif"]


def test_pipeline_stage_writes_beside_the_delivered_model_and_records_the_audit(tmp_path):
    import aurora_3d_pipeline as P

    run = tmp_path / "run"
    (run / "modele").mkdir(parents=True)
    affichage = _glb_colore(run / "modele" / "modele_couleurs.glb")
    sha = _sha(affichage)
    result = {"ok": True, "final_mesh": str(affichage), "livraison": {"modele_couleurs": str(affichage)},
              "audit_trail": []}
    with patch.object(si, "fabriquer", PETIT):
        resume = P._exporter_l_imprimable(result, [])
    assert _sha(affichage) == sha
    assert resume["present"] is True, resume["motif"]
    assert result["livraison"]["imprimable_stl"] == str(affichage.with_name("modele_couleurs.imprimable.stl"))
    etape = result["audit_trail"][-1]
    assert etape["stage"] == "imprimable" and etape["ok"] is True and etape["affichage_inchange"] is True
    assert (run / "journal" / "imprimable.json").is_file()
    # sans référence sur disque, la fidélité est dite non mesurée, jamais inventée
    assert resume["ecarts_de_fidelite"] is None
    refuse = {"ok": False, "final_mesh": str(affichage), "audit_trail": []}
    assert P._exporter_l_imprimable(refuse, [])["motif"] == "livraison refusée : rien à exporter"
