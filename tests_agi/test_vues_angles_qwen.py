"""vues_angles_qwen : graphe, invites et enchaînement avec un ComfyUI simulé (aucune carte graphique)."""
from __future__ import annotations

import io
from pathlib import Path
import sys
import types

import numpy as np
import pytest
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


def _comfy_simule(monkeypatch, octets, soumission=None):
    faux = types.ModuleType("comfy_client")
    faux.check_comfy_health = lambda: {"online": True}
    faux.upload_reference_image = lambda chemin: "face_aurora.png"
    faux.submit_workflow = soumission or (lambda g: "id1")
    faux.poll_job_completion = lambda pid, timeout_s: octets
    monkeypatch.setitem(sys.modules, "comfy_client", faux)


def test_sans_detourage_n_appelle_pas_birefnet(tmp_path, monkeypatch):
    tampon = io.BytesIO()
    Image.fromarray(np.full((32, 24, 3), 128, np.uint8)).save(tampon, format="PNG")
    _comfy_simule(monkeypatch, tampon.getvalue())
    interdit = types.ModuleType("volume_multivues")

    def detourer(img):
        raise AssertionError("le détourage ne doit pas être chargé")

    interdit.detourer = detourer
    monkeypatch.setitem(sys.modules, "volume_multivues", interdit)
    r = vaq.generer(tmp_path / "face.png", tmp_path / "vues", [180], detourage=False)
    assert not r["pannes"]
    assert r["vues"][0]["chemin"] == r["vues"][0]["brute"] and r["vues"][0]["detouree"] is False
    assert Image.open(r["vues"][0]["chemin"]).mode == "RGB"


def test_delai_de_soumission_devient_une_panne(tmp_path, monkeypatch):
    def lente(g):
        raise TimeoutError("timed out")

    _comfy_simule(monkeypatch, b"", soumission=lente)
    r = vaq.generer(tmp_path / "face.png", tmp_path / "vues", [90, 180], detourage=False)
    assert not r["vues"] and len(r["pannes"]) == 2 and "TimeoutError" in r["pannes"][0]
    assert (tmp_path / "vues" / "vues.json").exists()


def test_comfy_absent_donne_une_panne(tmp_path, monkeypatch):
    faux = types.ModuleType("comfy_client")
    faux.check_comfy_health = lambda: {"online": False, "error": "refused"}
    monkeypatch.setitem(sys.modules, "comfy_client", faux)
    r = vaq.generer(tmp_path / "face.png", tmp_path / "vues", [180])
    assert r["pannes"] and not r["vues"]


def _profil(miroir: bool = False, fond: int = 0) -> Image.Image:
    """Silhouette asymétrique sur fond transparent : corps, et un nez et des pieds pointés vers la droite."""
    a = np.zeros((200, 160, 4), np.uint8)
    a[30:190, 60:100] = (90, 120, 160, 255)
    a[40:60, 100:125] = (200, 160, 140, 255)     # nez
    a[180:190, 100:140] = (60, 60, 60, 255)      # pieds
    if miroir:
        a = a[:, ::-1].copy()
    return Image.fromarray(a, "RGBA")


def test_partenaire_miroir():
    assert vaq.partenaire_miroir(90) == 270 and vaq.partenaire_miroir(315) == 45
    assert vaq.partenaire_miroir(0) is None and vaq.partenaire_miroir(180) is None


def test_controle_orientation_silhouettes():
    assert vaq.controle_orientation(_profil(True), _profil())["verdict"] == "oriente"
    r = vaq.controle_orientation(_profil(), _profil())
    assert r["verdict"] == "inverse" and r["g"] < -0.9
    symetrique = np.zeros((200, 160, 4), np.uint8)
    symetrique[30:190, 50:110] = 255
    s = Image.fromarray(symetrique, "RGBA")
    assert vaq.controle_orientation(s, s)["verdict"] == "indetermine"


def test_controle_insensible_au_cadrage():
    decale = Image.new("RGBA", (400, 500))
    decale.paste(_profil(True).resize((240, 300)), (130, 150))
    assert vaq.controle_orientation(decale, _profil())["verdict"] == "oriente"


def test_vue_inversee_refaite_avec_une_autre_graine(tmp_path, monkeypatch):
    def octets(img):
        tampon = io.BytesIO()
        fond = Image.new("RGBA", img.size, (255, 255, 255, 255))
        fond.alpha_composite(img)
        fond.convert("RGB").save(tampon, format="PNG")
        return tampon.getvalue()

    soumis = []
    reponses = {}
    faux = types.ModuleType("comfy_client")
    faux.check_comfy_health = lambda: {"online": True}
    faux.upload_reference_image = lambda chemin: "face_aurora.png"

    def soumettre(g):
        soumis.append(g["14"]["inputs"]["seed"])
        pid = "id%d" % len(soumis)
        # Première réponse du même côté que la vue partenaire, la suivante retournée.
        reponses[pid] = octets(_profil(miroir=len(soumis) > 1))
        return pid

    faux.submit_workflow = soumettre
    faux.poll_job_completion = lambda pid, timeout_s: reponses[pid]
    monkeypatch.setitem(sys.modules, "comfy_client", faux)
    partenaire = tmp_path / "vue_090.png"
    _profil().save(partenaire)
    face = tmp_path / "face.png"
    _profil().save(face)
    # Masque du contrôle : tout ce qui n'est pas blanc (le détourage réel est rembg).
    detoureur = lambda im: Image.fromarray(  # noqa: E731
        np.dstack([np.asarray(im), np.where(np.asarray(im).min(axis=2) < 250, 255, 0).astype(np.uint8)]), "RGBA")
    r = vaq.generer(face, tmp_path / "vues", [270], detourage=False, partenaires={90: partenaire},
                    detoureur=detoureur)
    assert not r["pannes"], r["pannes"]
    v = r["vues"][0]
    assert [e["orientation"]["verdict"] for e in v["essais"]] == ["inverse", "oriente"]
    assert v["orientation"]["verdict"] == "oriente"
    assert soumis == [42 + 270, 42 + 270 + 1000]
    assert r["vues"][0]["brute"].endswith("vue_270_essai1_brute.png")


def test_vue_toujours_inversee_signalee(tmp_path, monkeypatch):
    tampon = io.BytesIO()
    fond = Image.new("RGBA", (160, 200), (255, 255, 255, 255))
    fond.alpha_composite(_profil())
    fond.convert("RGB").save(tampon, format="PNG")
    faux = types.ModuleType("comfy_client")
    faux.check_comfy_health = lambda: {"online": True}
    faux.upload_reference_image = lambda chemin: "x.png"
    faux.submit_workflow = lambda g: "id"
    faux.poll_job_completion = lambda pid, timeout_s: tampon.getvalue()
    monkeypatch.setitem(sys.modules, "comfy_client", faux)
    partenaire = tmp_path / "p.png"
    _profil().save(partenaire)
    r = vaq.generer(partenaire, tmp_path / "v", [270], detourage=False, partenaires={90: partenaire},
                    essais_orientation=1, detoureur=None)
    # 1 essai de base + 1 nouvelle graine + 2 départs voisins (315° et 225°), puis écartée en le disant.
    assert not r["vues"] and len(r["ecartees"][0]["essais"]) == 4
    assert any("écarté" in p and "jamais franchement orientée" in p for p in r["pannes"])


VUES_0612 = Path("/home/juan/AuroraIA/application/output/calcul_distant/texture-hd/vues_qwen/"
                 "20261206-010611-704778/sorties")


@pytest.mark.skipif(not (VUES_0612 / "vue_270.png").exists(), reason="vues du 06/12/2026 absentes")
def test_vraie_vue_270_du_06_12_reconnue_inversee():
    r = vaq.controle_orientation(Image.open(VUES_0612 / "vue_270.png"), Image.open(VUES_0612 / "vue_090.png"))
    assert r["verdict"] == "inverse"
    from PIL import ImageOps
    miroir = ImageOps.mirror(Image.open(VUES_0612 / "vue_090.png"))
    assert vaq.controle_orientation(miroir, Image.open(VUES_0612 / "vue_090.png"))["verdict"] == "oriente"


def test_depart_depuis_une_vue_connue_proche(tmp_path, monkeypatch):
    """Une vue déjà faite à 90° au plus (le dos pour 270°) sert de départ avant les vues voisines générées."""
    entrees = []

    def octets(img):
        tampon = io.BytesIO()
        fond = Image.new("RGBA", img.size, (255, 255, 255, 255))
        fond.alpha_composite(img)
        fond.convert("RGB").save(tampon, format="PNG")
        return tampon.getvalue()

    faux = types.ModuleType("comfy_client")
    faux.check_comfy_health = lambda: {"online": True}
    faux.upload_reference_image = lambda chemin: Path(chemin).name

    def soumettre(g):
        entrees.append(g["7"]["inputs"]["image"])
        return g["7"]["inputs"]["image"]

    faux.submit_workflow = soumettre
    # Depuis la face : toujours du côté de la vue partenaire ; depuis le dos : bien retournée.
    faux.poll_job_completion = lambda pid, timeout_s: octets(_profil(miroir=pid.startswith("depart_180")))
    monkeypatch.setitem(sys.modules, "comfy_client", faux)
    p90, p180, face = tmp_path / "p90.png", tmp_path / "p180.png", tmp_path / "face.png"
    _profil().save(p90)
    _profil().save(p180)
    _profil().save(face)
    detoureur = lambda im: Image.fromarray(  # noqa: E731
        np.dstack([np.asarray(im), np.where(np.asarray(im).min(axis=2) < 250, 255, 0).astype(np.uint8)]), "RGBA")
    r = vaq.generer(face, tmp_path / "v", [270], detourage=False, partenaires={90: p90, 180: p180},
                    essais_orientation=1, detoureur=detoureur)
    assert not r["pannes"], r["pannes"]
    assert entrees == ["face.png", "face.png", "depart_180.png"]
    assert r["vues"][0]["orientation"]["verdict"] == "oriente"
    assert r["vues"][0]["brute"].endswith("vue_270_depuis180_brute.png")
    # Face (0°) et dos (180°) encadrent 270° : l'identité est mesurée (même motif, fidèle).
    assert r["vues"][0]["identite"]["mesurable"] and r["vues"][0]["identite"]["verdict"] == "fidele"



def _bicolore(haut, bas, miroir=False) -> Image.Image:
    """Profil dont le haut et le bas ont deux couleurs données (identité par bandes de hauteur)."""
    a = np.asarray(_profil(miroir)).copy()
    sujet = a[..., 3] > 0
    lignes = np.nonzero(sujet.any(axis=1))[0]
    milieu = (lignes.min() + lignes.max()) // 2
    a[:milieu][sujet[:milieu]] = (*haut, 255)
    a[milieu:][sujet[milieu:]] = (*bas, 255)
    return Image.fromarray(a, "RGBA")


def test_identite_mesuree_seulement_si_encadree():
    face, dos = _bicolore((200, 40, 40), (40, 40, 200)), _bicolore((180, 50, 50), (40, 40, 200))
    assert not vaq.controle_identite(face, 90, {0: face})["mesurable"]
    fidele = vaq.controle_identite(_bicolore((200, 40, 40), (40, 40, 200), True), 90, {0: face, 180: dos})
    assert fidele["mesurable"] and fidele["verdict"] == "fidele" and fidele["distance"] < 0.05
    autre = vaq.controle_identite(_bicolore((40, 200, 40), (40, 40, 200), True), 90, {0: face, 180: dos})
    assert autre["verdict"] == "autre_sujet" and autre["distance"] > vaq.SEUIL_IDENTITE
    # Les couleurs comptent à leur hauteur : les deux couleurs inversées ne sont pas le même sujet.
    renverse = vaq.controle_identite(_bicolore((40, 40, 200), (200, 40, 40), True), 90, {0: face, 180: dos})
    assert renverse["verdict"] == "autre_sujet"


def test_vue_d_un_autre_sujet_refaite(tmp_path, monkeypatch):
    def octets(img):
        tampon = io.BytesIO()
        fond = Image.new("RGBA", img.size, (255, 255, 255, 255))
        fond.alpha_composite(img)
        fond.convert("RGB").save(tampon, format="PNG")
        return tampon.getvalue()

    graines = []
    faux = types.ModuleType("comfy_client")
    faux.check_comfy_health = lambda: {"online": True}
    faux.upload_reference_image = lambda chemin: Path(chemin).name

    def soumettre(g):
        graines.append(g["14"]["inputs"]["seed"])
        return str(len(graines))

    faux.submit_workflow = soumettre
    # Première réponse : bien orientée mais d'un autre sujet (haut vert) ; seconde : le bon sujet.
    faux.poll_job_completion = lambda pid, timeout_s: octets(
        _bicolore((40, 200, 40) if pid == "1" else (200, 40, 40), (40, 40, 200), miroir=True))
    monkeypatch.setitem(sys.modules, "comfy_client", faux)
    face, p90, p180 = tmp_path / "face.png", tmp_path / "p90.png", tmp_path / "p180.png"
    _bicolore((200, 40, 40), (40, 40, 200)).save(face)
    _bicolore((200, 40, 40), (40, 40, 200)).save(p90)
    _bicolore((190, 45, 45), (40, 40, 200)).save(p180)
    detoureur = lambda im: Image.fromarray(  # noqa: E731
        np.dstack([np.asarray(im), np.where(np.asarray(im).min(axis=2) < 250, 255, 0).astype(np.uint8)]), "RGBA")
    r = vaq.generer(face, tmp_path / "v", [270], detourage=False, partenaires={90: p90, 180: p180},
                    detoureur=detoureur)
    assert not r["pannes"], r["pannes"]
    v = r["vues"][0]
    assert [e["identite"]["verdict"] for e in v["essais"]] == ["autre_sujet", "fidele"]
    assert graines == [42 + 270, 42 + 270 + 1000]
