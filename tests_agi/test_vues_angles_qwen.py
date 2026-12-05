"""vues_angles_qwen : graphe, invites et enchaînement avec un ComfyUI simulé (aucune carte graphique)."""
from __future__ import annotations

import io
import sys
import types

import numpy as np
from PIL import Image

import vues_angles_qwen as vaq


def test_invite_suit_le_vocabulaire_de_la_lora():
    assert vaq.invite(180) == "<sks> back view eye-level shot medium shot"
    assert vaq.invite(90, 30, "close-up") == "<sks> right side view elevated shot close-up"


def test_graphe_relie_des_noeuds_existants():
    g = vaq.graphe("face.png", "<sks> back view eye-level shot medium shot", 7)
    for noeud in g.values():
        for valeur in noeud["inputs"].values():
            if isinstance(valeur, list) and len(valeur) == 2 and isinstance(valeur[0], str):
                assert valeur[0] in g
    assert g["14"]["inputs"]["seed"] == 7
    assert g["2"]["inputs"]["lora_name"] == vaq.MODELES["lora"]


def test_generer_avec_comfy_simule(tmp_path, monkeypatch):
    soumis = []
    image = np.full((64, 48, 3), 255, np.uint8)
    image[16:48, 12:36] = (180, 40, 40)
    tampon = io.BytesIO()
    Image.fromarray(image).save(tampon, format="PNG")

    faux = types.ModuleType("comfy_client")
    faux.check_comfy_health = lambda: {"online": True}
    faux.upload_reference_image = lambda chemin: "face_aurora.png"
    faux.submit_workflow = lambda g: soumis.append(g) or "id%d" % len(soumis)
    faux.poll_job_completion = lambda pid, timeout_s: tampon.getvalue()
    monkeypatch.setitem(sys.modules, "comfy_client", faux)
    # Détourage simulé aussi : le vrai charge BiRefNet (13,5 Go de mémoire mesurés sur le PC le 05/12).
    detourage = types.ModuleType("volume_multivues")

    def detourer(img):
        a = np.asarray(img.convert("RGB"))
        return Image.fromarray(np.dstack([a, np.where(a.min(axis=2) < 250, 255, 0).astype(np.uint8)]), "RGBA")

    detourage.detourer = detourer
    monkeypatch.setitem(sys.modules, "volume_multivues", detourage)

    face = tmp_path / "face.png"
    Image.fromarray(image).save(face)
    r = vaq.generer(face, tmp_path / "vues", [90, 180])
    assert not r["pannes"]
    assert [v["azimut_deg"] for v in r["vues"]] == [90, 180]
    assert "back view" in soumis[1]["9"]["inputs"]["prompt"]
    alpha = np.asarray(Image.open(r["vues"][1]["chemin"]))[..., 3]
    assert alpha[32, 24] > 0
    assert (tmp_path / "vues" / "vues.json").exists()


def test_comfy_absent_donne_une_panne(tmp_path, monkeypatch):
    faux = types.ModuleType("comfy_client")
    faux.check_comfy_health = lambda: {"online": False, "error": "refused"}
    monkeypatch.setitem(sys.modules, "comfy_client", faux)
    r = vaq.generer(tmp_path / "face.png", tmp_path / "vues", [180])
    assert r["pannes"] and not r["vues"]
