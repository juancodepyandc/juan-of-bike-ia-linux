"""Branchement de la physique secondaire sur la sortie du transfert (rigify_autorig._retarget_bvh_on_mia).

Blender et le module de physique sont remplacés : on vérifie seulement le câblage — appel après un transfert réussi,
jamais après un échec, rapport écrit à côté du fichier, échec du module rapporté sans faire échouer le transfert.
"""
from __future__ import annotations

import json
import subprocess
import sys
import types

import rigify_autorig


def _faux_blender(monkeypatch, reussi=True):
    monkeypatch.setattr(rigify_autorig, "find_blender", lambda: "blender")

    def run(cmd, **kwargs):
        sortie = cmd[-2] if cmd[-1] == "clip" else cmd[-1]
        if reussi:
            open(sortie, "wb").write(b"glTF")
        return subprocess.CompletedProcess(cmd, 0, "MIA_MOCAP_OK\n" if reussi else "MIA_MOCAP_FAIL raison\n", "")

    monkeypatch.setattr(rigify_autorig.subprocess, "run", run)


def _faux_module(monkeypatch, animer):
    module = types.ModuleType("physique_secondaire")
    module.animer = animer
    monkeypatch.setitem(sys.modules, "physique_secondaire", module)


def test_un_transfert_reussi_passe_par_la_physique_secondaire_et_ecrit_son_rapport(tmp_path, monkeypatch):
    _faux_blender(monkeypatch)
    vus = []

    def animer(glb):
        vus.append(glb)
        return {"modifie": False, "motif": "aucune partie ne s'améliore à la mesure"}

    _faux_module(monkeypatch, animer)
    sortie = tmp_path / "anime.glb"
    ok, journal = rigify_autorig._retarget_bvh_on_mia("rig.glb", "m.bvh", str(sortie), nom_du_clip="clip")
    assert ok and vus == [str(sortie)]
    assert "PHYSIQUE_SECONDAIRE: non appliquée" in journal
    rapport = json.loads((tmp_path / "anime.glb.secondaire.json").read_text(encoding="utf-8"))
    assert rapport["modifie"] is False


def test_un_transfert_echoue_n_appelle_pas_la_physique(tmp_path, monkeypatch):
    _faux_blender(monkeypatch, reussi=False)
    _faux_module(monkeypatch, lambda glb: (_ for _ in ()).throw(AssertionError("ne doit pas être appelé")))
    ok, journal = rigify_autorig._retarget_bvh_on_mia("rig.glb", "m.bvh", str(tmp_path / "a.glb"))
    assert not ok and "PHYSIQUE_SECONDAIRE" not in journal


def test_un_echec_du_module_laisse_le_transfert_livre(tmp_path, monkeypatch):
    _faux_blender(monkeypatch)

    def animer(glb):
        raise MemoryError("plafond")

    _faux_module(monkeypatch, animer)
    ok, journal = rigify_autorig._retarget_bvh_on_mia("rig.glb", "m.bvh", str(tmp_path / "a.glb"))
    assert ok and "échec du module (MemoryError: plafond)" in journal


def test_la_physique_peut_etre_coupee_par_l_appelant(tmp_path, monkeypatch):
    _faux_blender(monkeypatch)
    _faux_module(monkeypatch, lambda glb: (_ for _ in ()).throw(AssertionError("coupée")))
    ok, journal = rigify_autorig._retarget_bvh_on_mia("rig.glb", "m.bvh", str(tmp_path / "a.glb"), secondaire=False)
    assert ok and "PHYSIQUE_SECONDAIRE" not in journal
