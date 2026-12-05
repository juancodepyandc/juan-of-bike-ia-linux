"""Porte de raffinage de forme : un candidat ne remplace le maillage que si le juge l'adopte, chaque échec est dit."""
from __future__ import annotations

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
    assert rg.moteurs_demandes() == ("direct3d_v3",)
    monkeypatch.setenv("AURORA_RAFFINAGE_MOTEURS", "direct3d_v3, ultrashape")
    assert rg.moteurs_demandes() == ("direct3d_v3", "ultrashape")


def test_direct3d_indisponible_est_dit(tmp_path, monkeypatch):
    monkeypatch.setattr(rg, "D3_PYTHON", tmp_path / "absent" / "python")
    r = rg.raffiner_direct3d(tmp_path / "m.glb", tmp_path / "ref.png", tmp_path / "o")
    assert not r["ok"] and "environnement à part absent" in r["motif"]


def test_le_pipeline_poursuit_avec_le_candidat_adopte_et_le_dit(tmp_path, monkeypatch):
    import aurora_3d_pipeline as p
    m, im = _glb(tmp_path / "m.glb"), _image(tmp_path / "ref.png")
    monkeypatch.setattr(p, "_free_gpu_before_shape", lambda audit=None: None)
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
    monkeypatch.setattr(p, "_free_gpu_before_shape", lambda audit=None: None)
    monkeypatch.setattr(rg, "porte", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("essai")))
    assert p._raffiner_la_forme(m, im, run_id="r", output_dir=tmp_path, audit=audit, sujet_unique=True,
                                etre_vivant=False) == m
    assert audit[-1]["ok"] is False and "essai" in audit[-1]["motif"]


def test_le_transfert_lit_le_mode_alpha_et_la_resolution_de_la_source(tmp_path):
    import transfert_texture as tt

    m = _glb(tmp_path / "t.glb", texture=True)
    assert tt._mode_alpha(m) == "OPAQUE"
    assert tt._resolution_de(m) == 8
    assert tt._resolution_de(_glb(tmp_path / "g.glb"), defaut=2048) == 2048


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
