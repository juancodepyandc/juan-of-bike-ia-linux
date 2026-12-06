"""Export imprimable : le solide est écrit À CÔTÉ du GLB d'affichage, qui reste identique octet pour octet.

Le solide vient du vrai `solide_imprimable.fabriquer` sur une petite grille (budget réduit par `functools.partial`),
la couleur du vrai report ; seul le juge de fidélité est factice quand il n'est pas l'objet du test. L'étape du
pipeline (`aurora_3d_pipeline._exporter_l_imprimable`) est appelée sur un résultat écrit à la main : aucune génération.
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import subprocess
import sys
import time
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
    blocs = {"fidelite_reference": {"statut": "tenue", "controles": lignes}}
    if "imprimable" in exigences:
        blocs["imprimable"] = {"statut": "tenue", "controles": [
            {"cle": "impression.auto_intersections", "mesure": 0.0, "statut": "tenu"}]}
    return {"verdict": "accepte", "exigences": blocs, "manques": [], "non_jugees": []}


def _juge_qui_refuse_l_impression(fichier, exigences, contexte=None):
    """Le cas du fauteuil (06/12/2026) : solide accepté par `solide_imprimable`, refusé par `juge_3d.verdict`."""
    v = _faux_juge(fichier, exigences, contexte)
    if "imprimable" in exigences:
        manque = {"exigence": "imprimable", "cle": "impression.auto_intersections", "mesure": 0.01416204,
                  "seuil": 0.0, "sens": "max", "statut": "manque"}
        v["exigences"]["imprimable"] = {"statut": "manquee", "controles": [manque]}
        v["manques"].append(manque)
        v["verdict"] = "refuse"
    return v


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
    journal = json.loads((tmp_path / "journal" / "imprimable.json").read_text(encoding="utf-8"))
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


def _attendre_la_fin(valeur, delai_s=900):
    import pipeline_delivery
    fin = time.monotonic() + delai_s
    etat = pipeline_delivery.imprimable_a_jour(valeur)
    while etat["etat"] == "en_cours" and time.monotonic() < fin:
        time.sleep(1.0)
        etat = pipeline_delivery.imprimable_a_jour(valeur)
    return etat


def test_display_result_is_returned_before_the_follow_up_export_ends(tmp_path, monkeypatch):
    """La vraie tâche de suite (`aurora_3d_pipeline.py --suite-imprimable`, processus détaché) : le résultat rend
    « en_cours » et les chemins attendus avant que le solide existe, puis l'état passe à « present »."""
    import aurora_3d_pipeline as P

    monkeypatch.setenv(export_imprimable.ENV_BUDGET, str(BUDGET / 1e9))
    monkeypatch.setenv("AURORA_IMPRIMABLE_VERROU", "0")  # le banc ne fait pas la queue derrière les calculs lourds
    run = tmp_path / "run"
    (run / "modele").mkdir(parents=True)
    affichage = _glb_colore(run / "modele" / "modele_couleurs.glb")
    sha = _sha(affichage)
    result = {"ok": True, "final_mesh": str(affichage), "livraison": {"modele_couleurs": str(affichage)},
              "audit_trail": []}
    debut = time.monotonic()
    resume = P._exporter_l_imprimable(result, [])
    rendu_en = time.monotonic() - debut
    stl, glb = export_imprimable.chemins(affichage)
    assert resume["etat"] == "en_cours" and resume["present"] is False
    assert resume["stl_attendu"] == str(stl.resolve()) and resume["glb_attendu"] == str(glb.resolve())
    assert not stl.exists(), "le solide existe déjà : l'export n'est pas une suite"
    assert rendu_en < 10.0, rendu_en
    assert result["audit_trail"][-1]["etat"] == "en_cours"
    assert json.loads((run / "journal" / "imprimable.json").read_text(encoding="utf-8"))["etat"] == "en_cours"
    fini = _attendre_la_fin(resume)
    assert fini["etat"] == "present", fini
    assert stl.is_file() and glb.is_file() and _sha(affichage) == sha and fini["affichage_inchange"] is True
    audit = json.loads((run / "journal" / "audit.json").read_text(encoding="utf-8"))
    assert audit[-1]["stage"] == "imprimable" and audit[-1]["etat"] == "present"
    refuse = {"ok": False, "final_mesh": str(affichage), "audit_trail": []}
    assert P._exporter_l_imprimable(refuse, [])["motif"] == "livraison refusée : rien à exporter"


def _journal_en_cours(tmp_path, affichage, pid):
    journal = tmp_path / "journal" / "imprimable.json"
    rapport = {"etat": "en_cours", "present": False, "affichage": str(affichage), "pid": pid,
               "empreinte_affichage": _sha(affichage), "journal": str(journal)}
    rapport["resume"] = export_imprimable.resume(rapport)
    export_imprimable._ecrire(journal, rapport)
    return journal, rapport["resume"]


def test_status_goes_from_running_to_absent_with_its_motive(tmp_path):
    import pipeline_delivery

    feuille = trimesh.Trimesh(np.array([[0, 0, 0], [0.1, 0, 0], [0, 0, 0.1], [0.1, 0, 0.1]], float),
                              np.array([[0, 1, 2], [1, 3, 2]]), process=False)
    affichage = tmp_path / "feuille.glb"
    feuille.export(str(affichage))
    vivante = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", export_imprimable.OPTION_SUITE])
    try:
        journal, en_cours = _journal_en_cours(tmp_path, affichage, vivante.pid)
        assert pipeline_delivery.imprimable_a_jour(en_cours)["etat"] == "en_cours"
        export_imprimable.suite(journal, fabriquer=PETIT, juger=_faux_juge)
    finally:
        vivante.terminate()
        vivante.wait()
    fini = pipeline_delivery.imprimable_a_jour(en_cours)
    assert fini["etat"] == "absent" and fini["present"] is False and fini["motif"]
    assert pipeline_delivery.imprimable({"imprimable": en_cours})["etat"] == "absent"


def test_a_crash_of_the_follow_up_is_recorded_and_leaves_the_display_glb_intact(tmp_path):
    import pipeline_delivery

    affichage = _glb_colore(tmp_path / "a.glb")
    sha = _sha(affichage)
    journal, en_cours = _journal_en_cours(tmp_path, affichage, os.getpid())

    def panne(*_a, **_k):
        raise RuntimeError("grille impossible")
    final = export_imprimable.suite(journal, fabriquer=panne, juger=_faux_juge)
    assert final["etat"] == "absent" and "grille impossible" in final["motif"]
    assert pipeline_delivery.imprimable_a_jour(en_cours)["motif"] == final["motif"]
    assert json.loads((tmp_path / "journal" / "audit.json").read_text(encoding="utf-8"))[-1]["etat"] == "absent"
    # tuée sans rapport : le lecteur le constate et l'écrit
    mort = subprocess.Popen([sys.executable, "-c", "pass"])
    mort.wait()
    journal2, en_cours2 = _journal_en_cours(tmp_path / "b", affichage, mort.pid)
    lu = pipeline_delivery.imprimable_a_jour(en_cours2)
    assert lu["etat"] == "absent" and "interrompue" in lu["motif"]
    assert json.loads(journal2.read_text(encoding="utf-8"))["etat"] == "absent"
    assert _sha(affichage) == sha


def test_follow_up_goes_through_the_heavy_lock_without_the_card(tmp_path, monkeypatch):
    import aurora_3d_pipeline as P

    monkeypatch.delenv("AURORA_IMPRIMABLE_VERROU", raising=False)
    (tmp_path / "modele").mkdir()
    affichage = _glb_colore(tmp_path / "modele" / "modele_couleurs.glb")
    vu = {}

    def faux_lancement(aff, journal, commande, **k):
        vu["commande"] = commande
        return {"etat": "en_cours", "present": False, "stl_attendu": "x", "glb_attendu": "y"}
    monkeypatch.setattr(export_imprimable, "lancer_la_suite", faux_lancement)
    P._exporter_l_imprimable({"ok": True, "livraison": {"modele_couleurs": str(affichage)}, "audit_trail": []}, [])
    c = vu["commande"]
    assert Path(c[0]).as_posix().endswith("scripts/verrou_lourd.sh") and c[c.index("--carte") + 1] == "0"
    assert c[c.index("--") + 1:][-1] == export_imprimable.OPTION_SUITE



def test_a_solid_accepted_by_the_tool_but_refused_by_the_judge_is_absent(tmp_path):
    affichage = _glb_colore(tmp_path / "m.glb")
    sha = _sha(affichage)
    rapport = export_imprimable.exporter(affichage, fabriquer=PETIT, juger=_juge_qui_refuse_l_impression)
    assert rapport["fabrication"]["imprimable"] is True  # l'outil l'acceptait
    assert rapport["present"] is False and rapport["stl"] is None and rapport["glb"] is None
    assert rapport["motif"] == ("juge_3d.impression refuse : impression.auto_intersections mesuré 0.01416204, "
                                "seuil au plus 0.0")
    stl, glb = export_imprimable.chemins(affichage)
    assert not stl.exists() and not glb.exists()
    assert sorted(Path(f).name for f in rapport["fichiers_refuses"]) == ["m.imprimable.refuse.glb",
                                                                         "m.imprimable.refuse.stl"]
    assert all(Path(f).is_file() for f in rapport["fichiers_refuses"])
    assert _sha(affichage) == sha
    assert export_imprimable.resume(rapport)["etat"] == "absent"
