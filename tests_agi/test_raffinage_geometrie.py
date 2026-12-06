"""Porte de raffinage de forme : un candidat ne remplace le maillage que si le juge l'adopte, chaque échec est dit."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest
import trimesh

import raffinage_geometrie as rg


def _glb(chemin: Path, *, texture: bool = False) -> Path:
    m = trimesh.creation.icosphere(2)
    if texture:
        uv = np.random.default_rng(0).random((len(m.vertices), 2))
        image = np.full((8, 8, 3), 200, dtype=np.uint8)
        from PIL import Image

        m.visual = trimesh.visual.TextureVisuals(uv=uv, image=Image.fromarray(image))
    m.export(str(chemin))
    return chemin


def _image(chemin: Path) -> Path:
    from PIL import Image

    a = np.zeros((16, 16, 4), dtype=np.uint8)
    a[4:12, 4:12] = 255
    Image.fromarray(a).save(chemin)
    return chemin


def _raffineur(ok: bool = True):
    def r(maillage, image, dossier, **_):
        Path(dossier).mkdir(parents=True, exist_ok=True)
        if not ok:
            return {"ok": False, "motif": "moteur en échec (code 1) : essai"}
        sortie = Path(dossier) / "raffine.glb"
        shutil.copy(maillage, sortie)
        return {"ok": True, "candidat": str(sortie), "duree_s": 1.0}
    return r


def _ramener(source, faces, sortie, materiau=None):
    shutil.copy(source, sortie)
    return {"ok": True, "faces_avant": faces, "faces_apres": faces, "decime": False}


def _juge(adopte: bool, apres: float = 0.9):
    def j(original, candidat, exigences, contexte, dossier):
        return {"adopte": adopte, "raisons": [] if adopte else ["fidelite.recouvrement : recule"],
                "controles": [{"cle": "fidelite.recouvrement", "avant": 0.8, "apres": apres,
                               "evolution": "progres" if apres > 0.8 else "recul"}]}
    return j


@pytest.fixture(autouse=True)
def _porte_active(monkeypatch):
    monkeypatch.delenv("AURORA_RAFFINAGE_FORME", raising=False)
    monkeypatch.delenv("AURORA_RAFFINAGE_MOTEURS", raising=False)


def test_un_candidat_adopte_remplace_le_maillage(tmp_path):
    m, im = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    r = rg.porte(m, im, ["fichier_valide"], {}, tmp_path / "porte", moteurs=("a",),
                 raffineurs={"a": _raffineur()}, ramener=_ramener, juger=_juge(True),
                 transferer=lambda *a, **k: pytest.fail("pas de texture à reporter"))
    assert r["adopte"] and r["moteur"] == "a"
    assert Path(r["maillage"]) == tmp_path / "porte" / "a" / "budget.glb"
    assert (tmp_path / "porte" / "porte.json").is_file()


def test_un_candidat_refuse_laisse_l_original(tmp_path):
    m, im = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    r = rg.porte(m, im, ["fichier_valide"], {}, tmp_path / "porte", moteurs=("a",),
                 raffineurs={"a": _raffineur()}, ramener=_ramener, juger=_juge(False, 0.7))
    assert not r["adopte"] and r["maillage"] == str(m)
    assert r["candidats"][0]["raisons"] and "aucun candidat adopté" in r["motif"]


def test_un_moteur_en_echec_est_dit_et_l_original_reste(tmp_path):
    m, im = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    r = rg.porte(m, im, [], {}, tmp_path / "porte", moteurs=("a", "inconnu"),
                 raffineurs={"a": _raffineur(ok=False)}, ramener=_ramener, juger=_juge(True))
    assert not r["adopte"] and r["maillage"] == str(m)
    assert [c["motif"] for c in r["candidats"]] == ["moteur en échec (code 1) : essai", "moteur inconnu"]


def test_la_texture_est_reportee_avant_le_juge_et_son_echec_refuse(tmp_path):
    m, im = _glb(tmp_path / "m.glb", texture=True), _image(tmp_path / "ref.png")
    vus = []

    def transfert(source, cible, sortie):
        vus.append((Path(source), Path(cible)))
        return {"ok": False, "motif": "délai de 5400 s dépassé"}

    r = rg.porte(m, im, [], {}, tmp_path / "porte", moteurs=("a",), raffineurs={"a": _raffineur()},
                 ramener=_ramener, juger=lambda *a: pytest.fail("jugé sans texture"), transferer=transfert)
    assert vus == [(m, tmp_path / "porte" / "a" / "budget.glb")]
    assert not r["adopte"] and "texture non reportée" in r["candidats"][0]["motif"]


def test_de_deux_candidats_adoptes_le_plus_grand_progres_gagne(tmp_path):
    m, im = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    juges = {"a": _juge(True, 0.85), "b": _juge(True, 0.95)}
    r = rg.porte(m, im, [], {}, tmp_path / "porte", moteurs=("a", "b"),
                 raffineurs={"a": _raffineur(), "b": _raffineur()}, ramener=_ramener,
                 juger=lambda o, c, e, x, d: juges[Path(d).parent.name](o, c, e, x, d))
    assert r["moteur"] == "b"


def test_porte_coupee_et_reference_absente(tmp_path, monkeypatch):
    m = _glb(tmp_path / "m.glb")
    assert "aucune référence" in rg.porte(m, None, [], {}, tmp_path / "p1")["motif"]
    monkeypatch.setenv("AURORA_RAFFINAGE_FORME", "0")
    r = rg.porte(m, _image(tmp_path / "ref.png"), [], {}, tmp_path / "p2")
    assert not r["adopte"] and "coupée" in r["motif"]


def test_moteurs_par_defaut_et_demandes(monkeypatch):
    assert rg.moteurs_demandes() == ()
    monkeypatch.setenv("AURORA_RAFFINAGE_MOTEURS", "direct3d_v3, ultrashape")
    assert rg.moteurs_demandes() == ("direct3d_v3", "ultrashape")


def test_direct3d_indisponible_est_dit(tmp_path, monkeypatch):
    monkeypatch.setattr(rg, "D3_PYTHON", tmp_path / "absent" / "python")
    r = rg.raffiner_direct3d(tmp_path / "m.glb", tmp_path / "ref.png", tmp_path / "o")
    assert not r["ok"] and "environnement à part absent" in r["motif"]


def test_hi3d_est_enregistre_mais_pas_par_defaut():
    assert rg.RAFFINEURS["hi3d"] is rg.raffiner_hi3d
    assert "hi3d" not in rg.moteurs_demandes()


def test_hi3d_indisponible_est_dit(tmp_path, monkeypatch):
    monkeypatch.setattr(rg, "HI_PYTHON", tmp_path / "absent" / "python")
    monkeypatch.setattr(rg, "HI_RACINE", tmp_path / "pas_de_code")
    monkeypatch.setenv("AURORA_HI3D_MODELE", str(tmp_path / "pas_de_poids"))
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "cache_vide"))
    r = rg.raffiner_hi3d(tmp_path / "m.glb", tmp_path / "ref.png", tmp_path / "o")
    assert not r["ok"] and r["moteur_nom"] == "hi3d"
    for manque in ("code Hi3D v1.0 absent", "environnement à part absent", "poids hi3d-official/Hi3Dv1.0",
                   "encodeur facebook/dinov2-large", "encodeur openai/clip-vit-large-patch14"):
        assert manque in r["motif"]


def _hi3d_installe(tmp_path, monkeypatch) -> Path:
    """Code, environnement, poids complets et encodeurs simulés dans un cache du Hub vide."""
    racine = tmp_path / "Hi3Dv1.0"
    (racine / "sparc3d").mkdir(parents=True)
    python = tmp_path / "env" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("")
    cache = tmp_path / "hub"
    poids = cache / "models--hi3d-official--Hi3Dv1.0" / "snapshots" / "abc"
    for f in rg.HI_FICHIERS:
        (poids / f).parent.mkdir(parents=True, exist_ok=True)
        (poids / f).write_text("{}")
    for depot in rg.HI_ENCODEURS:
        d = cache / ("models--" + depot.replace("/", "--")) / "snapshots" / "x"
        d.mkdir(parents=True)
        (d / "config.json").write_text("{}")
        (d / "model.safetensors").write_text("")
    monkeypatch.setattr(rg, "HI_RACINE", racine)
    monkeypatch.setattr(rg, "HI_PYTHON", python)
    monkeypatch.setenv("HF_HUB_CACHE", str(cache))
    monkeypatch.delenv("AURORA_HI3D_MODELE", raising=False)
    monkeypatch.delenv("AURORA_HI3D_RESOLUTION", raising=False)
    return poids


def test_hi3d_poids_incomplets_sont_dits(tmp_path, monkeypatch):
    poids = _hi3d_installe(tmp_path, monkeypatch)
    assert rg.disponibilite_hi3d() == {"pret": True, "manques": []} and rg.poids_hi3d() == poids
    (poids / "transformer_1024" / "model.safetensors").unlink()
    assert rg.poids_hi3d() is None
    assert any("incomplets" in m for m in rg.disponibilite_hi3d()["manques"])


def test_hi3d_ligne_de_commande_et_candidat(tmp_path, monkeypatch):
    import subprocess

    poids = _hi3d_installe(tmp_path, monkeypatch)
    maillage, image = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    vu: dict = {}

    def lanceur(commande, cwd, env, stdout, stderr, timeout, check):
        vu.update(commande=commande, cwd=cwd, env=env, timeout=timeout)
        a = dict(zip(commande[3::2], commande[4::2]))
        shutil.copy(a["--mesh"], a["--sortie"])
        Path(a["--rapport"]).write_text(json.dumps({"ok": True, "sortie": a["--sortie"]}), encoding="utf-8")
        return subprocess.CompletedProcess(commande, 0)

    r = rg.raffiner_hi3d(maillage, image, tmp_path / "o", lanceur=lanceur, delai_s=12.0, attente_carte_s=34.0)
    c = vu["commande"]
    assert c[:3] == [str(rg.HI_PYTHON), "-u", str(rg.HI_MOTEUR)]
    assert dict(zip(c[3::2], c[4::2])) == {
        "--racine": str(rg.HI_RACINE), "--modele": str(poids), "--image": str(image.resolve()),
        "--mesh": str(maillage.resolve()), "--sortie": str(tmp_path / "o" / "raffine.glb"),
        "--rapport": str(tmp_path / "o" / "moteur.json"), "--attente-carte-s": "34", "--resolution": "1536"}
    assert vu["cwd"] == str(rg.HI_RACINE) and vu["timeout"] == 12.0
    assert vu["env"]["HF_HUB_OFFLINE"] == "1" and vu["env"]["PYTHONNOUSERSITE"] == "1"
    assert r["ok"] and r["candidat"] == str(tmp_path / "o" / "raffine.glb") and r["moteur"]["ok"]
    monkeypatch.setenv("AURORA_HI3D_RESOLUTION", "1024")
    rg.raffiner_hi3d(maillage, image, tmp_path / "o", lanceur=lanceur)
    assert vu["commande"][-2:] == ["--resolution", "1024"]


def test_hi3d_echec_et_delai_du_moteur_rendent_leur_motif(tmp_path, monkeypatch):
    import subprocess

    _hi3d_installe(tmp_path, monkeypatch)
    maillage, image = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")

    def en_echec(commande, **_):
        a = dict(zip(commande[3::2], commande[4::2]))
        Path(a["--rapport"]).write_text('{"ok": false, "motif": "carte graphique indisponible"}', encoding="utf-8")
        return subprocess.CompletedProcess(commande, 1)

    r = rg.raffiner_hi3d(maillage, image, tmp_path / "o", lanceur=en_echec)
    assert not r["ok"] and r["motif"] == "moteur en échec (code 1) : carte graphique indisponible"

    def trop_long(commande, **options):
        raise subprocess.TimeoutExpired(commande, options["timeout"])

    r = rg.raffiner_hi3d(maillage, image, tmp_path / "o", lanceur=trop_long, delai_s=5.0)
    assert not r["ok"] and r["motif"] == "Hi3D v1.0 hors délai (5 s)"


def test_le_moteur_hi3d_rend_le_repere_d_entree_et_ne_decime_pas():
    """Lois pures du moteur, sans torch : recalage sur la boîte d'entrée et tri des seuls débris."""
    import types

    import hi3d_moteur as hm

    v = np.array([[-1.0, -0.5, -0.25], [1.0, 0.5, 0.25]])
    w, facteur, _ = hm.ramener_au_repere(v, [[10.0, 0.0, 0.0], [14.0, 2.0, 1.0]])
    assert facteur == pytest.approx(2.0) and np.allclose(w, [[10.0, 0.0, 0.0], [14.0, 2.0, 1.0]])
    vu = {}
    post = types.SimpleNamespace(COMPONENT_FACE_RATIO=0.005, validate_mesh=lambda m: ("valide", m),
                                 _filter_components=lambda m, r: vu.setdefault("filtre", (m, r)))
    assert hm.sans_decimation(post)("maillage", target_face_count=1_000_000) == (("valide", "maillage"), 0.005)


def test_le_pipeline_poursuit_avec_le_candidat_adopte_et_le_dit(tmp_path, monkeypatch):
    import aurora_3d_pipeline as p
    m, im = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    monkeypatch.setattr(p, "_free_gpu_before_shape", lambda audit=None: None)
    monkeypatch.setenv("AURORA_RAFFINAGE_MOTEURS", "direct3d_v3")
    vu = {}

    def porte(maillage, image, exigences, contexte, dossier):
        vu.update(exigences=exigences, image=image)
        return {"adopte": True, "maillage": str(tmp_path / "adopte.glb"), "moteur": "direct3d_v3",
                "candidats": [{"moteur": "direct3d_v3", "adopte": True, "gain": 0.1}]}

    monkeypatch.setattr(rg, "porte", porte)
    audit: list = []
    sortie = p._raffiner_la_forme(m, im, run_id="r", output_dir=tmp_path, audit=audit, sujet_unique=True,
                                  etre_vivant=True)
    assert sortie == str(tmp_path / "adopte.glb")
    assert "volume_ferme" in vu["exigences"] and "mouvement" not in " ".join(vu["exigences"])
    assert audit[-1]["stage"] == "raffinage_forme" and audit[-1]["adopte"] and audit[-1]["moteur"] == "direct3d_v3"


def test_le_pipeline_garde_l_original_pour_plusieurs_sujets_ou_en_panne(tmp_path, monkeypatch):
    import aurora_3d_pipeline as p

    m, im = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    audit: list = []
    assert p._raffiner_la_forme(m, im, run_id="r", output_dir=tmp_path, audit=audit, sujet_unique=False,
                                etre_vivant=False) == m
    assert "plusieurs sujets" in audit[-1]["motif"]
    monkeypatch.setenv("AURORA_RAFFINAGE_MOTEURS", "direct3d_v3")
    monkeypatch.setattr(p, "_free_gpu_before_shape", lambda audit=None: None)
    monkeypatch.setattr(rg, "porte", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("essai")))
    assert p._raffiner_la_forme(m, im, run_id="r", output_dir=tmp_path, audit=audit, sujet_unique=True,
                                etre_vivant=False) == m
    assert audit[-1]["ok"] is False and "essai" in audit[-1]["motif"]


def test_sans_moteur_demande_le_pipeline_ne_lance_pas_la_porte(tmp_path, monkeypatch):
    """Aucun moteur par défaut (tous refusés par le juge actuel) : la porte n'est pas lancée et le motif est écrit."""
    import aurora_3d_pipeline as p

    m, im = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    monkeypatch.setattr(rg, "porte", lambda *a, **k: pytest.fail("la porte ne doit pas tourner sans moteur"))
    audit: list = []
    assert p._raffiner_la_forme(m, im, run_id="r", output_dir=tmp_path, audit=audit, sujet_unique=True,
                                etre_vivant=False) == m
    assert audit[-1]["adopte"] is False and "aucun moteur" in audit[-1]["motif"]


def test_le_transfert_lit_le_mode_alpha_de_la_source(tmp_path):
    """La résolution ne vient plus de l'image source (4096 à moitié vide chez TRELLIS.2) : l'atlas est cuit à celle
    d'atlas_8k (test_transfert_texture_atlas_8k)."""
    import transfert_texture as tt

    m = _glb(tmp_path / "t.glb", texture=True)
    assert tt._mode_alpha(m) == "OPAQUE"
    assert not hasattr(tt, "_resolution_de")


def test_le_candidat_est_remis_a_la_taille_et_a_la_place_de_l_original(tmp_path):
    from glb_monde import lire_sommets_faces

    o = trimesh.creation.icosphere(2)
    o.apply_scale([0.05, 0.075, 0.05])
    o.apply_translation([0.0, 0.075, 0.0])
    o.export(str(tmp_path / "o.glb"))
    c = o.copy()
    c.apply_scale(0.996)
    c.apply_translation([0.001, -0.0004, 0.0])
    c.export(str(tmp_path / "c.glb"))
    r = rg.recaler_sur(tmp_path / "o.glb", tmp_path / "c.glb")
    v, _ = lire_sommets_faces(tmp_path / "c.glb")
    assert np.allclose(v, o.vertices, atol=1e-7)
    assert abs(r["facteur"] - 1 / 0.996) < 1e-6


def test_le_verrou_de_la_carte_n_est_tenu_que_pendant_le_moteur(tmp_path, monkeypatch):
    import fcntl

    verrou = tmp_path / "carte.verrou"
    monkeypatch.setenv("AURORA_VERROU_CARTE", str(verrou))
    pris = {}

    def libre():
        with open(verrou, "a+") as f:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                return True
            except BlockingIOError:
                return False

    def raffineur(maillage, image, dossier, **_):
        pris["moteur"] = libre()
        return _raffineur()(maillage, image, dossier)

    def ramener(*a, **k):
        pris["budget"] = libre()
        return _ramener(*a, **k)

    m, im = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    r = rg.porte(m, im, [], {}, tmp_path / "porte", moteurs=("a",), raffineurs={"a": raffineur}, ramener=ramener,
                 juger=_juge(True))
    assert pris == {"moteur": False, "budget": True} and r["adopte"]
    assert r["candidats"][0]["attente_verrou_carte_s"] is not None


def test_un_verrou_de_carte_jamais_obtenu_est_dit(tmp_path, monkeypatch):
    import fcntl

    verrou = tmp_path / "carte.verrou"
    monkeypatch.setenv("AURORA_VERROU_CARTE", str(verrou))
    monkeypatch.setenv("AURORA_VERROU_CARTE_ATTENTE_S", "0")
    m, im = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    with open(verrou, "a+") as tenu:
        fcntl.flock(tenu.fileno(), fcntl.LOCK_EX)
        r = rg.porte(m, im, [], {}, tmp_path / "porte", moteurs=("a",), raffineurs={"a": _raffineur()},
                     ramener=_ramener, juger=_juge(True))
    assert not r["adopte"] and "verrou de la carte non obtenu" in r["candidats"][0]["motif"]


def test_la_fidelite_a_la_reference_est_toujours_mesuree(tmp_path):
    vues, contextes = [], []

    def juge(o, c, exigences, x, d):
        vues.append(list(exigences))
        contextes.append(x.get("reference"))
        return _juge(True)(o, c, exigences, x, d)

    m, im = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    rg.porte(m, im, ["imprimable", "volume_ferme"], {}, tmp_path / "porte", moteurs=("a",),
             raffineurs={"a": _raffineur()}, ramener=_ramener, juger=juge)
    assert vues == [["imprimable", "volume_ferme", "fidelite_reference"]]
    assert contextes == [str(im)]
