"""La porte de raffinage rejouée sur un run du banc : bon maillage, référence détourée du run, exigences du juge de
livraison, planches avant/après, run jamais modifié. Moteurs et rendus remplacés (aucune carte graphique)."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image
import trimesh

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

import raffinage_geometrie as rg  # noqa: E402
import monde.rendu as rendu  # noqa: E402


def _run(tmp_path: Path) -> Path:
    run = tmp_path / "run"
    (run / "modele").mkdir(parents=True)
    (run / "reference").mkdir()
    trimesh.creation.box().export(run / "modele" / "modele_couleurs.glb")
    rgba = np.zeros((64, 64, 4), np.uint8)
    rgba[16:48, 16:48] = 255
    Image.fromarray(rgba, "RGBA").save(run / "reference" / "face_detouree.png")
    return run


def test_la_porte_recoit_le_maillage_et_la_reference_du_run(tmp_path, monkeypatch):
    run = _run(tmp_path)
    avant = {p: p.stat().st_mtime_ns for p in run.rglob("*") if p.is_file()}
    vu, rendus = {}, []

    def porte(maillage, image, exigences, contexte, dossier, **_):
        vu.update(maillage=Path(maillage), image=Path(image), exigences=exigences, dossier=Path(dossier))
        return {"adopte": False, "maillage": str(maillage), "moteur": None, "motif": "essai", "candidats": []}

    monkeypatch.setattr(rg, "porte", porte)
    monkeypatch.setattr(rendu, "rendre_vues", lambda glb, dossier, **k: rendus.append((Path(glb), k["prefixe"],
                                                                                       tuple(k["vues"]))) or {"ok": True})
    sortie = tmp_path / "sortie"
    r = rg.porte_sur_un_run_du_banc(run, sortie)
    assert r["motif"] == "essai"
    assert vu["maillage"] == run / "modele" / "modele_couleurs.glb"
    assert vu["image"] == run / "reference" / "face_detouree.png" and vu["dossier"] == sortie
    assert "fichier_valide" in vu["exigences"]
    assert [p for _, p, _ in rendus] == ["avant", "apres"] and "dos" in rendus[0][2]
    assert {p: p.stat().st_mtime_ns for p in run.rglob("*") if p.is_file()} == avant


def test_les_vues_d_un_sujet_seul_existent():
    for nom in ("face", "dos", "gauche", "droite"):
        assert nom in rendu.VUES
