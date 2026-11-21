"""Nommer ce qui n'a pas de nom : seul le texte du fichier change, un nom existant n'est jamais remplacé."""
from __future__ import annotations

import sys
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fichier_nomme  # noqa: E402
from monde import glb_lecture  # noqa: E402
from test_fichier_allege import _glb, _image  # noqa: E402


def _fichier(tmp_path, materiaux, racine=None):
    return _glb(tmp_path / "f.glb", [_image(1)], [{"source": 0}], materiaux, racine=racine)


def test_les_objets_sans_nom_recoivent_un_nom_et_le_juge_le_lit(tmp_path):
    from juge_3d import fichier as instrument

    chemin = _fichier(tmp_path, [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}])
    avant = instrument.mesurer(chemin)["noms"]
    assert avant["materials"]["part_nommes"] == 0.0
    gltf_avant, binaire_avant = glb_lecture.lire(chemin)
    r = fichier_nomme.nommer(chemin)
    assert r["modifie"] is True and r["nommes"]["materials"] == ["matiere_0"]
    assert r["nommes"]["nodes"] == ["noeud_0"] and r["nommes"]["meshes"] == ["maillage_0"]
    gltf, binaire = glb_lecture.lire(chemin)
    assert bytes(binaire[:len(binaire_avant)]) == bytes(binaire_avant)          # la géométrie et les images intactes
    apres = instrument.mesurer(chemin)
    assert apres["validite"]["nombre_erreurs"] == 0
    assert all(apres["noms"][f]["part_nommes"] == 1.0 for f in ("nodes", "meshes", "materials"))
    # rejouer ne change plus rien
    encore = fichier_nomme.nommer(chemin)
    assert encore["modifie"] is False and "déjà un nom" in encore["motif"]


def test_un_nom_existant_est_garde_et_deux_materiaux_homonymes_sont_departages(tmp_path):
    base = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}
    chemin = _fichier(tmp_path, [{**base, "name": "laiton"}, {**base, "name": "laiton"}, dict(base),
                                 {**base, "name": "matiere_2"}])
    r = fichier_nomme.nommer(chemin)
    gltf, _ = glb_lecture.lire(chemin)
    noms = [m["name"] for m in gltf["materials"]]
    assert noms[0] == "laiton" and noms[3] == "matiere_2"                       # jamais remplacés
    assert noms[1] == "laiton_1" and r["departages"] == [{"rang": 1, "ancien": "laiton", "nouveau": "laiton_1"}]
    assert noms[2] == "matiere_2_" and len(set(noms)) == 4                      # le nom libre le plus proche


def test_les_refus_sont_motives(tmp_path):
    assert "GLB existant" in fichier_nomme.nommer(tmp_path / "absent.glb")["motif"]
    casse = tmp_path / "casse.glb"
    casse.write_bytes(b"pas un glb")
    assert "non lu" in fichier_nomme.nommer(casse)["motif"]
