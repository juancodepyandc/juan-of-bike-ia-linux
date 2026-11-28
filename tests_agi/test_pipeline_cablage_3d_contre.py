"""Contre-preuve du câblage 3D du 21/11/2026 (`aurora_3d_pipeline.py`) : chaque test prouve un défaut du câblage
tel qu'il est écrit aujourd'hui, par une réponse connue, sans carte graphique, sans Ollama ni réseau.

  D1  l'interface passe `--no-scene` pour tout sujet isolé : le pipeline y lit « pièce d'une scène composée » et
      ne met jamais à l'échelle ni au sol un objet demandé seul ;
  D2  une mise à la cote qui n'a trouvé aucun fichier s'écrit « ok » ;
  D3  `journal/audit.json` n'est jamais réécrit après les étapes des autres voies (échelle, sol, matières, juge) ;
  D4  les matières composées depuis le fichier ANIMÉ sont rangées dans `modele/` ;
  (D5, l'échelle de repli et le plancher du générateur face à la cible de l'usage « jeu », mesure le générateur et
      non le câblage : elle n'est pas dans ce fichier) ;
  D6  la panne de la recherche ouverte désarme le choix du modèle de langage (panne avalée) ;
  D7  le juge reçoit la cote d'une pièce de scène que l'échelle a laissée intacte ;
  D8  une cote « pour le sujet » met à l'échelle une scène composée entière.

Preuves : application/output/3d/juge/pipeline_cablage/20261121/contre_*.json.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "application" / "python-services"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import aurora_3d_pipeline as pipeline  # noqa: E402
import echelle_reelle  # noqa: E402
from test_fragments_flottants import _ecrire, _sphere  # noqa: E402

PREUVES = ROOT / "application" / "output" / "3d" / "juge" / "pipeline_cablage" / "20261121"
SOURCE = SERVICES / "aurora_3d_pipeline.py"
WRAPPER = SERVICES / "aurora_hunyuan" / "aurora_trellis_wrapper.py"


def _preuve(nom: str, contenu) -> None:
    PREUVES.mkdir(parents=True, exist_ok=True)
    (PREUVES / nom).write_text(json.dumps(contenu, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def _fonction(nom: str, chemin: Path = SOURCE) -> ast.FunctionDef:
    arbre = ast.parse(chemin.read_text(encoding="utf-8"))
    return next(n for n in ast.walk(arbre) if isinstance(n, ast.FunctionDef) and n.name == nom)


def _noms(noeud: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(noeud) if isinstance(n, ast.Name)}


def _lecture(demande="un objet", *, cote_m=None, taille_usuelle_m=None, usages=None):
    return {
        "schema": "aurora.lecture-demande.v2", "source": "llm", "demande": demande, "sujet": demande,
        "sujet_en": demande, "mouvement": "", "exemplaires": 1, "corps_articule": False, "conception": False,
        "sujets": [{"nom": None, "nomme": False, "nature": demande, "nature_en": demande, "clause": demande,
                    "mouvement": "", "mouvement_en": "", "cadrage": None, "modifications": None}],
        "style": {"texte": "", "cible": None, "construction": None, "justification": ""},
        "lieu": {"type": None, "justification": ""}, "usages": usages or [], "cote_m": cote_m,
        "taille_usuelle_m": taille_usuelle_m,
        "voit_au_travers": {"present": None, "justification": "", "justifie": False},
        "reponse_modele": "{}",
    }


def _decentre(dossier: Path, nom="decentre.glb") -> Path:
    """GLB ni à l'échelle, ni posé, ni centré : 1,5 de haut, bas à -0,05."""
    s, f = _sphere(1.0, (0, 0, 0), 12, 24)
    s = s * np.array([0.5, 0.75, 0.25]) + np.array([0.3, 0.7, -0.4])
    dossier.mkdir(parents=True, exist_ok=True)
    return _ecrire(dossier / nom, [[(s, f)]])


def _hauteur(fichier: Path) -> float:
    bas, haut = echelle_reelle._emprise(fichier)
    return float(haut[1] - bas[1])


# ── D1 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_D1_un_sujet_isole_lance_par_l_interface_est_mis_a_l_echelle(tmp_path, monkeypatch):
    """L'interface (ModelView.tsx) ajoute `--no-scene` pour `referenceFraming === 'isolated_subject'` ; la CLI en
    fait `allow_scene=False`. Le câblage lit `allow_scene is False` comme « pièce d'une scène composée » : aucun
    objet isolé de l'interface n'est jamais mis à l'échelle ni posé au sol. Aucune marque ne distingue une vraie
    pièce de scène (l'orchestrateur ne pose que `--no-scene`)."""
    run_id = "run_d1_interface"
    racine = tmp_path / run_id
    fichier = _decentre(racine / "modele", "modele_couleurs.glb")
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda prompt, rid, **o: {
        "ok": True, "final_mesh": str(fichier), "livraison": {"modele_couleurs": str(fichier)},
        "audit_trail": []})
    pipeline._LECTURES_DEMANDE[run_id] = _lecture("une figurine de 15 cm", cote_m={"hauteur": 0.15})
    try:
        # exactement l'appel de la CLI pour `--no-scene` posé par l'interface sur un sujet isolé
        res = pipeline.run_pipeline("une figurine de 15 cm", run_id, output_dir=racine / "work", allow_scene=False)
    finally:
        pipeline._LECTURES_DEMANDE.pop(run_id, None)
    etapes = {e["stage"]: e for e in res["audit_trail"]}
    _preuve("contre_D1_interface_no_scene.json", {"audit": res["audit_trail"], "hauteur_m": _hauteur(fichier)})
    assert not etapes["echelle_reelle"].get("skipped"), etapes["echelle_reelle"].get("motif")
    assert _hauteur(fichier) == pytest.approx(0.15, rel=1e-3)
    assert not etapes["pose_au_sol"].get("skipped")


def test_D1_bis_la_piece_de_scene_n_est_pas_deduite_du_seul_allow_scene_false():
    """Même défaut, lu à l'entrée du cœur : `_piece_de_scene = allow_scene is False` confond l'objet isolé de
    l'interface et la pièce lancée par `scene_orchestrator` (qui passe aussi `--no-scene`)."""
    coeur = _fonction("_run_pipeline_core")
    affectation = next(n for n in ast.walk(coeur) if isinstance(n, ast.Assign)
                       and any(isinstance(t, ast.Name) and t.id == "_piece_de_scene" for t in n.targets))
    assert ast.unparse(affectation.value) != "allow_scene is False"


# ── D2 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_D2_une_mise_a_la_cote_sans_aucun_fichier_n_est_pas_un_succes(tmp_path):
    audit: list = []
    pipeline._mettre_a_la_cote({"modele_couleurs": str(tmp_path / "absent.glb")}, None, None,
                               {"hauteur": 0.15}, audit)
    _preuve("contre_D2_cote_sans_fichier.json", audit)
    entree = audit[-1]
    assert entree["stage"] == "echelle_reelle"
    assert entree["ok"] is False and (entree.get("motif") or entree.get("error")), entree


# ── D3 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_D3_le_journal_d_audit_porte_les_etapes_ajoutees_apres_le_coeur(tmp_path, monkeypatch):
    run_id = "run_d3_journal"
    racine = tmp_path / run_id
    fichier = _decentre(racine / "modele", "modele_couleurs.glb")
    journal = racine / "journal"
    journal.mkdir(parents=True)
    (journal / "audit.json").write_text(json.dumps([{"stage": "coeur"}]), encoding="utf-8")
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda prompt, rid, **o: {
        "ok": True, "kind": "assemblage", "final_mesh": str(fichier),
        "livraison": {"modele_couleurs": str(fichier)}, "audit_trail": [{"stage": "coeur"}]})
    pipeline._LECTURES_DEMANDE[run_id] = _lecture("une boite de 20 cm", cote_m={"hauteur": 0.2})
    try:
        res = pipeline.run_pipeline("une boite de 20 cm", run_id, output_dir=racine / "work")
    finally:
        pipeline._LECTURES_DEMANDE.pop(run_id, None)
    rendues = [e["stage"] for e in res["audit_trail"]]
    ecrites = [e["stage"] for e in json.loads((journal / "audit.json").read_text(encoding="utf-8"))]
    _preuve("contre_D3_journal_audit.json", {"rendues": rendues, "journal": ecrites})
    assert "pose_au_sol" in rendues
    manquantes = [s for s in rendues if s not in ecrites]
    assert not manquantes, "étapes absentes de journal/audit.json : %s" % manquantes


# ── D4 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_D4_les_matieres_du_fichier_anime_ne_sont_pas_rangees_dans_modele(tmp_path, monkeypatch):
    import matiere_objet
    run_id = "run_d4_matieres"
    racine = tmp_path / run_id
    statique = _decentre(racine / "modele", "modele_couleurs.glb")
    anime = _decentre(racine / "mouvement", "mouvement_couleurs.glb")
    vu: dict = {}

    def composer(source, sortie, effets, **k):
        vu["source"], vu["sortie"] = Path(source), Path(sortie)
        return {"ok": True, "glb": str(sortie), "effets": {}}
    monkeypatch.setattr(matiere_objet, "effets_du_contrat", lambda contrat: {"contenu": {"x": 1}})
    monkeypatch.setattr(matiere_objet, "composer", composer)
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda prompt, rid, **o: {
        "ok": True, "final_mesh": str(anime), "rigged_mesh": str(anime),
        "livraison": {"modele_couleurs": str(statique), "mouvement_couleurs": str(anime)},
        "audit_trail": [{"stage": "echelle_reelle", "ok": True}]})
    pipeline._LECTURES_DEMANDE[run_id] = _lecture("un verre qui bouge")
    try:
        res = pipeline.run_pipeline("un verre qui bouge", run_id, output_dir=racine / "work")
    finally:
        pipeline._LECTURES_DEMANDE.pop(run_id, None)
    _preuve("contre_D4_matieres_animees.json", {"source": str(vu.get("source")), "sortie": str(vu.get("sortie")),
                                               "final_mesh": res.get("final_mesh")})
    assert vu["source"].parent.name == "mouvement"
    assert vu["sortie"].parent.name == "mouvement", "le fichier animé avec ses matières est rangé dans modele/"


# ── D6 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_D6_la_panne_de_la_recherche_ouverte_ne_desarme_pas_le_choix_du_modele(monkeypatch):
    import urllib.request

    import agi_core.prompt_intelligence as pi
    vu: dict = {}

    def panne(*a, **k):
        raise RuntimeError("réseau coupé")

    def requete(req, *a, **k):
        vu["modele"] = json.loads(req.data.decode("utf-8")).get("model")
        raise OSError("pas d'Ollama dans le test")
    monkeypatch.delenv("AURORA_MOTION_LLM", raising=False)
    monkeypatch.setattr(pi, "resolve_open_world_entity", panne)
    monkeypatch.setattr(pi, "_select_available_ollama_model", lambda: ("modele-installe:1b", False))
    monkeypatch.setattr(urllib.request, "urlopen", requete)
    pipeline._character_visual_desc("Un sujet quelconque")
    _preuve("contre_D6_modele_choisi.json", vu)
    assert vu.get("modele") == "modele-installe:1b"


# ── D7 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_D7_le_juge_ne_recoit_pas_la_cote_d_une_piece_laissee_a_l_orchestrateur():
    """`_echelle_et_sol(piece_de_scene=True)` ne touche pas au fichier ; le juge mesuré reçoit pourtant `cote_m`
    (exigence `echelle_reelle`) et refuserait la pièce que l'orchestrateur de scène n'a pas encore mise à la taille."""
    coeur = _fonction("_run_pipeline_core")
    appel = next(n for n in ast.walk(coeur) if isinstance(n, ast.Call)
                 and getattr(n.func, "id", "") == "_juger_la_livraison_mesuree")
    mot = next(k for k in appel.keywords if k.arg == "cote_m")
    cote = next(n for n in ast.walk(coeur) if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "_cote_m" for t in n.targets))
    assert "_piece_de_scene" in _noms(mot.value) | _noms(cote.value)


# ── D8 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_D8_la_cote_du_sujet_n_est_pas_appliquee_a_la_scene_composee(tmp_path):
    """La lecture définit `cote` comme « la dimension réelle que la demande donne pour le sujet ». Une scène
    composée (homme de 1,80 m assis sur une chaise) mesure moins que son sujet debout : la mettre à 1,80 m
    agrandit tout. Le câblage dit déjà que la taille estimée est celle d'un sujet, « pas de l'ensemble » ; la cote
    passe pourtant avant ce garde-fou."""
    fichier = _decentre(tmp_path)
    avant = _hauteur(fichier)
    audit: list = []
    pipeline._echelle_et_sol({"modele_couleurs": str(fichier)}, None, None,
                             _lecture("un homme de 1,80 m assis sur une chaise", cote_m={"hauteur": 1.8}),
                             audit, scene=True)
    etape = next(e for e in audit if e["stage"] == "echelle_reelle")
    _preuve("contre_D8_cote_scene.json", {"audit": audit, "avant_m": avant, "apres_m": _hauteur(fichier)})
    assert etape.get("skipped") is True and "scène" in etape["motif"]
    assert _hauteur(fichier) == pytest.approx(avant, rel=1e-3)
