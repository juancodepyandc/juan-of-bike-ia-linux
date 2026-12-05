"""Câblage de la génération par pièces dans le pipeline 3D : faux moteurs (sous-processus remplacé), ni carte ni poids.

Le déclencheur est la lecture STRUCTURÉE de la demande (champ `pieces`), jamais un mot du prompt. Un moteur absent,
en panne ou hors délai, comme une mesure défavorable, est dit dans l'audit et la génération garde le maillage d'un
seul tenant ; un découpage mesuré sain découpe le GLB texturé lui-même, texture intacte.
"""
from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import trimesh
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "application" / "python-services"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SERVICES))

import aurora_3d_pipeline as pipeline  # noqa: E402
import generation_par_pieces as gpp  # noqa: E402
import lecture_demande  # noqa: E402

SOURCE = SERVICES / "aurora_3d_pipeline.py"
LUE = {"source": "llm", "pieces": [{"nom": "cape", "justification": "avec une cape"}]}


def _boite(centre, cote=1.0):
    m = trimesh.creation.box(extents=(cote, cote, cote))
    m.apply_translation(centre)
    return m


def _maillage_texture(chemin: Path) -> Path:
    """Deux boîtes séparées, une seule primitive, texturées par une image (le maillage fin du générateur)."""
    union = trimesh.util.concatenate([_boite((0, 0, 0)), _boite((3, 0, 0))])
    uv = np.random.default_rng(0).random((len(union.vertices), 2))
    image = Image.fromarray(np.random.default_rng(1).integers(0, 255, (16, 16, 3), dtype=np.uint8))
    union.visual = trimesh.visual.TextureVisuals(uv=uv, image=image)
    union.export(str(chemin))
    return chemin


def _reference(chemin: Path) -> Path:
    tab = np.zeros((32, 32, 4), np.uint8)
    tab[8:24, 8:24] = (200, 50, 50, 255)
    Image.fromarray(tab, "RGBA").save(chemin)
    return chemin


def _argument(commande, nom):
    return commande[commande.index(nom) + 1]


def _faux_moteurs(completion="saine", appels=None):
    """Remplace le sous-processus des moteurs : PartCrafter rend les deux boîtes (déplacées, à l'échelle 1/2),
    HoloPart rend pour chaque patch une pièce fermée — le patch lui-même (« saine ») ou une boîte qui englobe
    l'autre pièce (« penetrante »)."""
    def executer(commande, **_):
        sortie = Path(_argument(commande, "--sortie"))
        nom = commande[commande.index("moteur") + 1]
        if appels is not None:
            appels.append(nom)
        if nom == "partcrafter":
            n = int(_argument(commande, "--pieces"))
            dossier = sortie / f"n{n:02d}"
            dossier.mkdir(parents=True, exist_ok=True)
            fichiers = []
            for i, centre in enumerate([(0, 0, 0), (3, 0, 0)][:n]):
                piece = _boite(centre)
                piece.apply_scale(0.5)
                piece.apply_translation((10, -2, 1))
                fichiers.append(str(dossier / f"piece_{i:02d}.glb"))
                piece.export(fichiers[-1])
            rapport = {"ok": True, "mesures": {"essais": {str(n): {"fichiers": fichiers}}}, "motif": "faux"}
        else:
            patchs = gpp._patchs_par_nom(_argument(commande, "--scene"))
            fichiers = []
            for k, (nom_patch, patch) in enumerate(sorted(patchs.items())):
                piece = trimesh.Trimesh(patch.vertices, patch.faces)
                if completion == "penetrante" and k == 0:
                    piece = _boite(piece.bounds.mean(0), cote=20.0)
                fichiers.append(str(sortie / f"complete_{nom_patch}.glb"))
                piece.export(fichiers[-1])
            rapport = {"ok": True, "mesures": {"fichiers": fichiers}, "motif": "faux"}
        (sortie / "rapport_moteur.json").write_text(json.dumps(rapport))
        return SimpleNamespace(returncode=0)
    return executer


@pytest.fixture
def run(tmp_path, monkeypatch):
    python = tmp_path / "env" / "python"
    python.parent.mkdir()
    python.write_text("")
    monkeypatch.setattr(gpp, "PYTHON_PIECES", python)
    monkeypatch.setattr(pipeline, "_free_gpu_before_shape", lambda audit=None: None)
    monkeypatch.delenv("AURORA_GENERATION_PAR_PIECES", raising=False)
    sortie = tmp_path / "run"
    sortie.mkdir()
    return SimpleNamespace(maillage=_maillage_texture(tmp_path / "fin.glb"), reference=_reference(tmp_path / "ref.png"),
                           sortie=sortie)


def _lancer(run, lecture=LUE, executer=None, sujet_unique=True):
    audit: list = []
    rendu = pipeline._generer_par_pieces(str(run.maillage), str(run.reference), lecture=lecture, run_id="essai",
                                         output_dir=run.sortie, audit=audit, sujet_unique=sujet_unique,
                                         executer=executer)
    etapes = [e for e in audit if e.get("stage") == "generation_par_pieces"]
    assert len(etapes) == 1, audit
    return rendu, etapes[0]


def test_la_lecture_qui_annonce_des_pieces_declenche_le_chemin_et_les_pieces_saines_sont_gardees(run):
    appels = []
    rendu, etape = _lancer(run, executer=_faux_moteurs("saine", appels))
    assert appels == ["partcrafter", "holopart"]
    assert etape["ok"] and etape["adopte"] and etape["nombre"] == 2, etape
    assert rendu == etape["maillage"] != str(run.maillage)
    import pygltflib
    g = pygltflib.GLTF2().load(rendu)
    prims = g.meshes[0].primitives
    assert len(prims) == 2 and {p.material for p in prims} == {0}
    assert sorted(p.extras["aurora_piece"] for p in prims) == [0, 1]
    assert len(g.images) == 1                               # la texture n'est ni recopiée ni perdue
    assert sum(etape["faces_par_piece"]) == 24              # chaque face d'origine dans une seule pièce
    scene = trimesh.load(rendu, force="scene", process=False)
    assert all(getattr(m.visual, "uv", None) is not None for m in scene.geometry.values())


def test_sans_piece_annoncee_rien_n_est_lance(run):
    appels = []
    for lecture in ({"source": "llm", "pieces": []}, {"source": "indisponible", "pieces": LUE["pieces"]}, None):
        rendu, etape = _lancer(run, lecture=lecture, executer=_faux_moteurs("saine", appels))
        assert rendu == str(run.maillage) and not etape["adopte"]
        assert "n'annonce aucune pièce" in etape["motif"]
    assert appels == []


def test_plusieurs_sujets_ne_passent_pas(run):
    appels = []
    rendu, etape = _lancer(run, executer=_faux_moteurs("saine", appels), sujet_unique=False)
    assert rendu == str(run.maillage) and appels == [] and "plusieurs sujets" in etape["motif"]


def test_environnement_absent_dit_et_maillage_unique_garde(run, monkeypatch):
    monkeypatch.setattr(gpp, "PYTHON_PIECES", run.sortie / "absent" / "python")
    rendu, etape = _lancer(run, executer=_faux_moteurs())
    assert rendu == str(run.maillage)
    assert not etape["ok"] and not etape["adopte"]
    assert "environnement des pièces absent" in etape["motif"]


def test_moteur_hors_delai_dit_et_maillage_unique_garde(run):
    def hors_delai(commande, **_):
        raise subprocess.TimeoutExpired(commande, 1)
    rendu, etape = _lancer(run, executer=hors_delai)
    assert rendu == str(run.maillage) and not etape["ok"] and "hors délai" in etape["motif"]


def test_panne_de_completion_dite_et_maillage_unique_garde(run):
    guide = _faux_moteurs("saine")

    def holopart_en_panne(commande, **k):
        if "holopart" in commande:
            sortie = Path(_argument(commande, "--sortie"))
            (sortie / "rapport_moteur.json").write_text(json.dumps({"ok": False, "mesures": {},
                                                                    "motif": "OutOfMemoryError : CUDA"}))
            return SimpleNamespace(returncode=1)
        return guide(commande, **k)
    rendu, etape = _lancer(run, executer=holopart_en_panne)
    assert rendu == str(run.maillage) and not etape["ok"]
    assert "complétion HoloPart" in etape["motif"] and "OutOfMemoryError" in etape["motif"]


def test_mesures_defavorables_gardent_le_maillage_unique(run):
    rendu, etape = _lancer(run, executer=_faux_moteurs("penetrante"))
    assert rendu == str(run.maillage) and not etape["adopte"]
    assert "écarté par la mesure" in etape["motif"]
    raisons = " ".join(etape["verdict"]["raisons"])
    assert "s'écarte de sa partie visible" in raisons and "entre dans la pièce" in raisons


def test_l_interrupteur_coupe_l_etape(run, monkeypatch):
    monkeypatch.setenv("AURORA_GENERATION_PAR_PIECES", "0")
    appels = []
    rendu, etape = _lancer(run, executer=_faux_moteurs("saine", appels))
    assert rendu == str(run.maillage) and appels == [] and "AURORA_GENERATION_PAR_PIECES=0" in etape["motif"]


def test_la_lecture_garde_les_seules_pieces_nommees_par_la_demande():
    demande = "une escrimeuse avec une cape rouge et de longs cheveux"
    brut = [{"nom": "cape", "justification": "une cape rouge"},
            {"nom": "Cape", "justification": "une cape rouge"},           # doublon
            {"nom": "chapeau", "justification": "un chapeau à plume"},    # absent de la demande
            {"nom": "cheveux", "justification": "de longs cheveux"}, "bruit"]
    assert lecture_demande._valider_pieces(brut, demande) == [
        {"nom": "cape", "justification": "une cape rouge"}, {"nom": "cheveux", "justification": "de longs cheveux"}]
    assert lecture_demande._valider_pieces(None, demande) == []
    assert lecture_demande.lecture_indisponible(demande, "test")["pieces"] == []
    assert "pieces" in pipeline.CHAMPS_AUDIT_LECTURE


def _fonction(nom: str) -> ast.FunctionDef:
    arbre = ast.parse(SOURCE.read_text(encoding="utf-8"))
    return next(n for n in ast.walk(arbre) if isinstance(n, ast.FunctionDef) and n.name == nom)


def test_le_coeur_appelle_l_etape_apres_la_forme_et_avant_le_rig_hors_scene():
    coeur = _fonction("_run_pipeline_core")
    appels = {n.func.id: n for n in ast.walk(coeur) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
              and n.func.id in ("_raffiner_la_forme", "_generer_par_pieces", "mouvement_a_deriver")}
    assert appels["_raffiner_la_forme"].lineno < appels["_generer_par_pieces"].lineno \
        < appels["mouvement_a_deriver"].lineno
    garde = next(n for n in ast.walk(coeur) if isinstance(n, ast.If)
                 and any(c is appels["_generer_par_pieces"] for c in ast.walk(n)))
    assert ast.unparse(garde.test) == "not _piece_de_scene"
    mots = {k.arg: ast.unparse(k.value) for k in appels["_generer_par_pieces"].keywords}
    assert mots["lecture"] == "_LECTURES_DEMANDE.get(run_id)"
