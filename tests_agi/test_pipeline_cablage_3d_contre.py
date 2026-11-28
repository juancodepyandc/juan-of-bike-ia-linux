"""Contre-preuve du câblage 3D du 21/11/2026 (`aurora_3d_pipeline.py`) : chaque test prouve un défaut du câblage
tel qu'il est écrit aujourd'hui, par une réponse connue, sans carte graphique, sans Ollama ni réseau.

  D1  l'interface passe `--no-scene` pour tout sujet isolé : le pipeline y lit « pièce d'une scène composée » et
      ne met jamais à l'échelle ni au sol un objet demandé seul ;
  D2  une mise à la cote qui n'a trouvé aucun fichier s'écrit « ok » ;
  D3  `journal/audit.json` n'est jamais réécrit après les étapes des autres voies (échelle, sol, matières, juge) ;
  D4  les matières composées depuis le fichier ANIMÉ sont rangées dans `modele/` ;
  D5  l'échelle de repli et le plancher du générateur dépassent la cible de l'usage « jeu » ;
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


# ── D5 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _cible_jeu() -> int:
    cible = pipeline.cible_triangles_usage(_lecture(usages=[{"usage": "jeu", "justification": "jeu"}]))
    assert cible and cible.get("cible"), cible
    return int(cible["cible"])


def test_D5_l_echelle_de_repli_du_generateur_ne_depasse_pas_la_cible_de_l_usage():
    """Si le premier palier de l'export échoue, `_raw_glb_ladder` passe à 500 000, 350 000, 250 000 faces : la
    cible « jeu » posée par le pipeline (AURORA_TRELLIS2_DECIMATION) est alors écartée sans un mot."""
    arbre = ast.parse(WRAPPER.read_text(encoding="utf-8"))
    echelle = next(n for n in ast.walk(arbre) if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == "_raw_glb_ladder" for t in n.targets))
    libres = [ast.unparse(t.elts[1]) for t in echelle.value.elts if "decimation_target" not in _noms(t.elts[1])]
    _preuve("contre_D5_paliers.json", {"cible_jeu": _cible_jeu(), "paliers_hors_cible": libres})
    assert not libres, "paliers de repli indépendants de la cible : %s" % libres


def test_D5_bis_le_plancher_du_generateur_multi_entites_depasse_la_cible_de_l_usage():
    cible = _cible_jeu()
    arbre = ast.parse(WRAPPER.read_text(encoding="utf-8"))
    planchers = []
    for appel in (n for n in ast.walk(arbre) if isinstance(n, ast.Call)):
        for mot in appel.keywords:
            if mot.arg == "decimation_target" and isinstance(mot.value, ast.Call) \
                    and getattr(mot.value.func, "id", "") == "max":
                planchers += [a.value for a in mot.value.args
                              if isinstance(a, ast.Constant) and isinstance(a.value, (int, float)) and a.value > cible]
    assert not planchers, "plancher %s > cible jeu %s" % (planchers, cible)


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


# ══ Contre-épreuve du 28/11/2026 : budget des usages, mise à la cote, pièces rattachées ════════════════════════════
#
# Chaque test cherche un chemin de sortie, un cas ou un fichier que la réparation du 28/11 (`budget_d_usage`,
# `fragments_flottants.rattacher`, câblage de `_tenir_les_usages` / `_rattacher_les_pieces`) laisse hors de sa loi.
# Un test rouge nomme la loi violée ; les tests verts sont les contre-exemples que la loi a tenus.
#
#   B1  le fichier livré APRÈS la composition des matières (`final_mesh`) dépasse le budget tenu avant elle ;
#   B2  les fichiers livrés à part pour chaque personnage (scène multi-entités) ne tiennent jamais le budget ;
#   B3  morphs, pistes d'animation et poids de peau suivent les sommets gardés ;       (vert)
#   B4  les instances d'un même maillage sont comptées comme le juge les compte ;       (vert)
#   B5  film, impression et web seuls ne réduisent rien ; cible absente dite ;          (vert)
#   B6  une scène composée tient le budget d'un bloc, une pièce de scène le laisse ;    (vert)
#   C1  la cote d'un sujet, donnée pour UN exemplaire, s'applique au groupe entier de plusieurs exemplaires ;
#   C2  sujet couché : la plus grande dimension et l'axe nommé sont tenus ;             (vert)
#   C3  l'écart d'échelle du juge pour une plage plausible, d'un côté ou de l'autre ;   (vert)
#   F1  un vrai débris part, une pièce du sujet reste et touche ;                       (vert)
#   F2  le rattachement garde peau, texture et bornes d'accesseur ; repère de nœud ;   (vert)
#
# Preuves : application/output/3d/juge/livraison/20261128/contre/.

import shutil  # noqa: E402

import budget_d_usage  # noqa: E402
import fragments_flottants  # noqa: E402
from juge_3d import controles as controles_juge  # noqa: E402
from juge_3d import fichier as instrument_fichier  # noqa: E402
from juge_3d import solidite  # noqa: E402
from monde import animation_gltf, glb_lecture  # noqa: E402
from test_fragments_flottants import _sphere as _sphere_f  # noqa: E402
from test_pipeline_cablage_3d import (_deux_zones, _glb_texture, _livraison_dense,  # noqa: E402,F401
                                      _sphere_atlas, budget_reduit, lecture as _lecture_28)

PREUVES_C = ROOT / "application" / "output" / "3d" / "juge" / "livraison" / "20261128" / "contre"


def _preuve_c(nom: str, contenu) -> None:
    PREUVES_C.mkdir(parents=True, exist_ok=True)
    (PREUVES_C / nom).write_text(json.dumps(contenu, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def _triangles(chemin) -> int:
    """Triangles dessinés, comptés par l'instrument du juge lui-même."""
    return int(instrument_fichier.mesurer(Path(chemin))["contenu"]["triangles_dessines"])


def _ajouter_un_volume(entree, sortie, faces_par_cote=40, rayon=0.3):
    """Ajoute au GLB un maillage et un nœud neufs (un volume fermé), octets d'origine intacts : ce que fait
    `monde.liquides_contenus.ajouter` d'un liquide (volume de marching cubes, `_poser`) au fichier qu'il reçoit."""
    gltf, binaire = animation_gltf._lire(entree)
    binaire = bytearray(binaire)
    sommets, faces = _sphere_f(rayon, (0.0, 0.5, 0.0), faces_par_cote, 2 * faces_par_cote)

    def vue(octets: bytes, cible: int) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(octets),
                                    "target": cible})
        binaire.extend(octets)
        return len(gltf["bufferViews"]) - 1

    p = np.ascontiguousarray(sommets, np.float32)
    gltf["accessors"].append({"bufferView": vue(p.tobytes(), 34962), "componentType": 5126, "count": len(p),
                              "type": "VEC3", "min": p.min(axis=0).tolist(), "max": p.max(axis=0).tolist()})
    i_pos = len(gltf["accessors"]) - 1
    f = np.ascontiguousarray(faces.reshape(-1), np.uint32)
    gltf["accessors"].append({"bufferView": vue(f.tobytes(), 34963), "componentType": 5125, "count": int(f.size),
                              "type": "SCALAR"})
    gltf["meshes"].append({"name": "liquide", "primitives": [{"attributes": {"POSITION": i_pos},
                                                              "indices": len(gltf["accessors"]) - 1, "mode": 4}]})
    gltf["nodes"].append({"name": "liquide", "mesh": len(gltf["meshes"]) - 1})
    gltf["scenes"][int(gltf.get("scene", 0))]["nodes"].append(len(gltf["nodes"]) - 1)
    animation_gltf._ecrire(Path(sortie), gltf, binaire)
    return len(faces)


# ── B1 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_B1_le_fichier_livre_apres_la_composition_des_matieres_tient_encore_le_budget(tmp_path, monkeypatch,
                                                                                    budget_reduit):
    """Loi (budget_d_usage, en-tête ; carnet palier 2) : « dès que le jeu est servi, chaque fichier livré tient le
    budget, quel que soit le chemin qui l'a produit ». `run_pipeline` compose les matières APRÈS le cœur (donc après
    le budget et le juge) et range le résultat dans `final_mesh` et `livraison["matieres_couleurs"]` : un liquide
    contenu est un volume NEUF (73 580 triangles mesurés pour un verre cylindrique, `contre/volume_liquide.json`)
    ajouté à un fichier réduit pile au budget. Personne ne recompte ni ne réduit ce fichier-là."""
    import matiere_objet
    import monde.liquides_contenus as liquides

    run_id = "run_b1_matieres"
    racine = tmp_path / run_id
    livraison = _livraison_dense(racine)
    statique = Path(livraison["modele_couleurs"])
    # ce que le cœur a fait : le fichier livré tient le budget avant la composition
    assert budget_d_usage.tenir(statique, budget_reduit)["atteint"] is True
    avant = _triangles(statique)
    ajoutes: dict = {}
    monkeypatch.setattr(matiere_objet, "effets_du_contrat", lambda contrat: {"contenu": {"remplissage": 0.5}})
    monkeypatch.setattr(liquides, "ajouter", lambda entree, sortie, contenu, **k: (
        ajoutes.update(faces=_ajouter_un_volume(entree, sortie)) or {"ok": True, "glb": str(sortie)}))
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda prompt, rid, **o: {
        "ok": True, "final_mesh": str(statique), "livraison": {"modele_couleurs": str(statique)},
        "audit_trail": [{"stage": "echelle_reelle", "ok": True}]})
    pipeline._LECTURES_DEMANDE[run_id] = _lecture("un verre rempli de limonade")
    try:
        res = pipeline.run_pipeline("un verre rempli de limonade", run_id, output_dir=racine / "work")
    finally:
        pipeline._LECTURES_DEMANDE.pop(run_id, None)
    final = Path(res["final_mesh"])
    apres = _triangles(final)
    _preuve_c("B1_budget_apres_matieres.json", {"budget": budget_reduit, "avant_composition": avant,
                                               "volume_ajoute": ajoutes.get("faces"), "final_mesh": final.name,
                                               "triangles_final": apres})
    assert final.name == "matieres_couleurs.glb" and ajoutes.get("faces")
    assert apres <= budget_reduit, "le fichier livré (%s) dessine %d triangles pour un budget de %d" % (
        final.name, apres, budget_reduit)


def test_B1_bis_le_volume_d_un_liquide_contenu_pese_des_dizaines_de_milliers_de_triangles(tmp_path):
    """Mesure (pas une exigence) qui donne son ordre de grandeur à B1 : `liquides_contenus._volume` sur un verre
    cylindrique de 8 cm × 12 cm (paroi de 3 mm, 96 × 48 quadrilatères) rend un volume de marching cubes dont le
    nombre de triangles est du même ordre que le budget du jeu (135 000)."""
    pytest.importorskip("skimage")
    import monde.liquides_contenus as liquides

    def cylindre(r, h, y0=0.0, n=96, m=48):
        t = np.linspace(0, 2 * np.pi, n, endpoint=False)
        pts = np.array([[r * np.cos(a), y, r * np.sin(a)] for y in np.linspace(y0, y0 + h, m) for a in t])
        tri = []
        for j in range(m - 1):
            for i in range(n):
                a, b = j * n + i, j * n + (i + 1) % n
                tri += [(a, b, a + n), (b, b + n, a + n)]
        return pts, np.array(tri)

    def disque(r, y, sens, n=96):
        t = np.linspace(0, 2 * np.pi, n, endpoint=False)
        bord = np.array([[r * np.cos(a), y, r * np.sin(a)] for a in t])
        return np.array([[[0, y, 0], bord[i], bord[(i + 1) % n]][::sens] for i in range(n)])

    (po, fo), (pi_, fi) = cylindre(0.04, 0.12), cylindre(0.037, 0.117, 0.003)
    tri = np.concatenate([po[fo], pi_[fi][:, ::-1], disque(0.04, 0.0, -1), disque(0.037, 0.003, 1)])
    plats = tri.reshape(-1, 3)
    points, faces, mesures = liquides._volume(tri, np.array([plats.min(0), plats.max(0)]),
                                              np.array([-0.04, 0.0, 0.04, 0.12]), 0.08, 0.003)
    _preuve_c("volume_liquide.json", {"triangles_du_volume": int(len(faces)), "sommets": int(len(points)),
                                     "ferme": bool(mesures.get("ferme")), "budget_du_jeu": 135000,
                                     "paroi_triangles": int(len(tri))})
    assert len(faces) > 20000 and mesures.get("ferme") is True


# ── B2 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_B2_les_personnages_livres_a_part_tiennent_le_budget(tmp_path, budget_reduit):
    """Loi : chaque fichier livré tient le budget. `_livrer_personnages` copie dans modele/personnages/ et
    mouvement/personnages/ le GLB de chaque entité d'une scène multi-entités (l'interface les anime un par un) ; le
    cœur l'appelle AVANT `_tenir_les_usages`, qui ne reçoit que la livraison (`FICHIERS_LIVRES_A_POSER`). Sans usage
    dit, chaque entité est exportée à sa part du plafond du générateur (650 000 / entités) : ces copies restent hors
    budget alors que l'ensemble composé le tient."""
    run_root = tmp_path / "run_b2"
    pos, nor, uv, faces = _sphere_atlas()
    image = np.full((64, 64, 3), 128, np.uint8)
    places = []
    (run_root / "travail").mkdir(parents=True)
    for i in range(2):
        source = _glb_texture(run_root / "travail" / ("entite_%d.glb" % i), pos, nor, uv, _deux_zones(faces, pos),
                              image, peau=False)
        rigge = _glb_texture(run_root / "travail" / ("entite_%d_rig.glb" % i), pos, nor, uv, _deux_zones(faces, pos),
                             image)
        places.append({"index": i, "glb": str(source), "rigged_glb": str(rigge)})
    audit: list = []
    livres = pipeline._livrer_personnages(run_root, places, audit)
    livraison = _livraison_dense(run_root)
    # exactement l'appel du cœur (`_run_pipeline_core`, après `_echelle_et_sol`)
    pipeline._tenir_les_usages(livraison, livraison["modele_couleurs"], livraison["mouvement_couleurs"], _lecture_28(),
                               audit)
    fichiers = {Path(p[k]).name: _triangles(p[k]) for p in livres for k in ("glb", "rigged_glb") if p.get(k)}
    appel = next(n for n in ast.walk(_fonction("_run_pipeline_core")) if isinstance(n, ast.Call)
                 and getattr(n.func, "id", "") == "_tenir_les_usages")
    _preuve_c("B2_personnages_hors_budget.json", {
        "budget": budget_reduit, "ensemble_compose": _triangles(livraison["modele_couleurs"]),
        "personnages": fichiers, "noms_passes_a_tenir_les_usages": sorted(_noms(appel))})
    assert _triangles(livraison["modele_couleurs"]) <= budget_reduit
    assert len(fichiers) == 4
    hors = {nom: n for nom, n in fichiers.items() if n > budget_reduit}
    assert not hors, "fichiers livrés hors budget (%d) : %s" % (budget_reduit, hors)


# ── B3 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _glb_anime_avec_morph(chemin, pos, nor, uv, faces):
    """Fichier riggé (peau à deux os) avec une cible de morphing par primitive (0,05 × la normale) et deux pistes
    d'animation : les poids du morph et la rotation de l'os."""
    image = np.full((64, 64, 3), 128, np.uint8)
    _glb_texture(chemin, pos, nor, uv, _deux_zones(faces, pos), image)
    gltf, binaire = animation_gltf._lire(chemin)
    binaire = bytearray(binaire)

    def acc(valeurs, type_, cible=None):
        v = np.ascontiguousarray(valeurs, np.float32)
        while len(binaire) % 4:
            binaire.append(0)
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binaire), "byteLength": v.nbytes,
                                    **({"target": cible} if cible else {})})
        binaire.extend(v.tobytes())
        gltf["accessors"].append({"bufferView": len(gltf["bufferViews"]) - 1, "componentType": 5126,
                                  "count": int(len(v)), "type": type_})
        return len(gltf["accessors"]) - 1

    cible = acc(0.05 * nor, "VEC3", 34962)
    for prim in gltf["meshes"][0]["primitives"]:
        prim["targets"] = [{"POSITION": cible}]
    gltf["meshes"][0]["weights"] = [0.0]
    temps = acc(np.array([[0.0], [0.5], [1.0]]).reshape(-1, 1)[:, 0], "SCALAR")
    poids = acc(np.array([0.0, 1.0, 0.0]), "SCALAR")
    quat = acc(np.array([[0, 0, 0, 1], [0, 0.38, 0, 0.92], [0, 0, 0, 1]]), "VEC4")
    gltf["animations"] = [{"name": "geste", "samplers": [
        {"input": temps, "output": poids, "interpolation": "LINEAR"},
        {"input": temps, "output": quat, "interpolation": "LINEAR"}],
        "channels": [{"sampler": 0, "target": {"node": 0, "path": "weights"}},
                     {"sampler": 1, "target": {"node": 2, "path": "rotation"}}]}]
    animation_gltf._ecrire(Path(chemin), gltf, binaire)
    return Path(chemin)


def test_B3_morphs_pistes_et_poids_de_peau_suivent_les_sommets_gardes(tmp_path):
    pos, nor, uv, faces = _sphere_atlas()
    source = _glb_anime_avec_morph(tmp_path / "anime.glb", pos, nor, uv, faces)
    g0, b0 = glb_lecture.lire(source)
    pistes0 = [(budget_d_usage._brut(g0, b0, s["input"]).tolist(), budget_d_usage._brut(g0, b0, s["output"]).tolist())
               for s in g0["animations"][0]["samplers"]]
    rapport = budget_d_usage.tenir(source, len(faces) // 5, tmp_path / "jeu.glb")
    assert rapport["atteint"] is True and rapport["palier"] == "exact", rapport
    g1, b1 = glb_lecture.lire(tmp_path / "jeu.glb")
    pistes1 = [(budget_d_usage._brut(g1, b1, s["input"]).tolist(), budget_d_usage._brut(g1, b1, s["output"]).tolist())
               for s in g1["animations"][0]["samplers"]]
    assert pistes1 == pistes0 and g1["animations"][0]["channels"] == g0["animations"][0]["channels"]
    assert g1["skins"][0]["joints"] == g0["skins"][0]["joints"]
    assert g1["meshes"][0].get("weights") == [0.0]
    ecarts, sommes, vus = [], [], 0
    for prim in g1["meshes"][0]["primitives"]:
        assert len(prim["targets"]) == 1
        p = budget_d_usage._brut(g1, b1, prim["attributes"]["POSITION"]).astype(np.float64)
        n = budget_d_usage._brut(g1, b1, prim["attributes"]["NORMAL"]).astype(np.float64)
        t = budget_d_usage._brut(g1, b1, prim["targets"][0]["POSITION"]).astype(np.float64)
        w = budget_d_usage._brut(g1, b1, prim["attributes"]["WEIGHTS_0"]).astype(np.float64)
        assert len(p) == len(n) == len(t) == len(w)
        ecarts.append(np.abs(t - 0.05 * n).max())             # la cible reste celle de SON sommet
        sommes.append(np.abs(w.sum(axis=1) - 1.0).max())      # les poids de chaque sommet gardé somment toujours à 1
        vus += len(p)
    _preuve_c("B3_morph_peau_pistes.json", {"rapport": {k: rapport.get(k) for k in (
        "triangles_avant", "triangles_apres", "palier", "atteint")}, "sommets_gardes": vus,
        "ecart_cible_max": max(ecarts), "ecart_somme_poids_max": max(sommes)})
    assert max(ecarts) < 1e-6 and max(sommes) < 1e-5


# ── B4 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_B4_un_maillage_dessine_par_plusieurs_noeuds_et_deux_maillages_sont_comptes_comme_le_juge(tmp_path):
    a = _sphere_f(1.0, (0, 0, 0), 40, 80)
    b = _sphere_f(0.5, (3, 0, 0), 30, 60)
    source = _ecrire(tmp_path / "plusieurs.glb", [[a], [b]], texture=False)
    gltf, binaire = animation_gltf._lire(source)
    gltf["nodes"].append({"name": "second_exemplaire", "mesh": 0, "translation": [0.0, 0.0, 4.0]})
    gltf["scenes"][0]["nodes"].append(len(gltf["nodes"]) - 1)
    animation_gltf._ecrire(source, gltf, binaire)
    dessines = _triangles(source)
    assert dessines == 2 * len(a[1]) + len(b[1])                       # le juge compte les instances
    assert budget_d_usage.compter(source)["triangles_dessines"] == dessines
    budget = dessines // 4
    rapport = budget_d_usage.tenir(source, budget, tmp_path / "jeu.glb")
    comptes = {i: m["faces"] for i, m in budget_d_usage.compter(tmp_path / "jeu.glb")["maillages"].items()}
    _preuve_c("B4_instances.json", {"avant": dessines, "budget": budget, "apres": _triangles(tmp_path / "jeu.glb"),
                                   "faces_par_maillage": comptes, "rapport": rapport.get("paliers")})
    assert rapport["atteint"] is True and _triangles(tmp_path / "jeu.glb") <= budget
    assert comptes[0] < len(a[1]) and comptes[1] < len(b[1])           # chaque maillage cède sa part


# ── B5 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("usages", [["film"], ["impression"], ["web"], ["film", "impression"]])
def test_B5_un_usage_sans_budget_de_triangles_ne_reduit_rien(tmp_path, budget_reduit, usages):
    livraison = _livraison_dense(tmp_path)
    avant = {k: Path(v).read_bytes() for k, v in livraison.items()}
    audit: list = []
    pipeline._tenir_les_usages(livraison, None, None, _lecture_28(usages=[{"usage": u, "justification": ""}
                                                                      for u in usages]), audit)
    assert audit[-1]["skipped"] is True and audit[-1]["ok"] is True
    assert {k: Path(v).read_bytes() for k, v in livraison.items()} == avant
    assert not any(k.endswith("_dense") for k in livraison)


def test_B5_bis_impression_dite_avec_le_jeu_garde_un_exemplaire_dense_par_fichier(tmp_path, budget_reduit):
    livraison = _livraison_dense(tmp_path)
    denses = {k: _triangles(v) for k, v in livraison.items()}
    pipeline._tenir_les_usages(livraison, None, None, _lecture_28(usages=[
        {"usage": "jeu", "justification": ""}, {"usage": "impression", "justification": ""}]), [])
    for cle, dense in denses.items():
        assert _triangles(livraison[cle]) <= budget_reduit
        assert _triangles(livraison[cle + "_dense"]) == dense


def test_B5_ter_une_cible_illisible_est_dite_et_le_fichier_reste_intact(tmp_path, monkeypatch):
    livraison = _livraison_dense(tmp_path)
    avant = Path(livraison["modele_couleurs"]).read_bytes()
    monkeypatch.setattr(pipeline, "cible_triangles_usage",
                        lambda lu: {"usage": "jeu", "cle": "jeu.triangles", "cible": None, "motif": "registre illisible"})
    audit: list = []
    pipeline._tenir_les_usages(livraison, None, None, _lecture_28(), audit)
    assert audit[-1]["ok"] is False and "illisible" in audit[-1]["motif"]
    assert Path(livraison["modele_couleurs"]).read_bytes() == avant


def test_B5_quater_un_fichier_sous_le_budget_n_est_pas_reecrit_et_la_reduction_se_rejoue_sans_effet(tmp_path):
    pos, nor, uv, faces = _sphere_atlas(30, 60)
    source = _glb_texture(tmp_path / "petit.glb", pos, nor, uv, _deux_zones(faces, pos),
                          np.full((64, 64, 3), 128, np.uint8))
    octets = source.read_bytes()
    r = budget_d_usage.tenir(source, len(faces) + 1)
    assert r["atteint"] is True and r["modifie"] is False and source.read_bytes() == octets
    budget = len(faces) // 3
    assert budget_d_usage.tenir(source, budget)["atteint"] is True
    reduit = source.read_bytes()
    r2 = budget_d_usage.tenir(source, budget)
    assert r2["modifie"] is False and source.read_bytes() == reduit


# ── B6 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_B6_une_scene_composee_tient_le_budget_d_un_bloc_et_une_piece_de_scene_le_laisse(tmp_path, monkeypatch,
                                                                                         budget_reduit):
    run_id = "run_b6_scene"
    racine = tmp_path / run_id
    scene = Path(_livraison_dense(racine)["modele_couleurs"])
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda prompt, rid, **o: {
        "ok": True, "is_scene": True, "final_mesh": str(scene), "audit_trail": [{"stage": "scene_orchestrator"}]})
    pipeline._LECTURES_DEMANDE[run_id] = _lecture("un homme assis sur une chaise")
    try:
        res = pipeline.run_pipeline("un homme assis sur une chaise", run_id, output_dir=racine / "work")
    finally:
        pipeline._LECTURES_DEMANDE.pop(run_id, None)
    etapes = {e["stage"]: e for e in res["audit_trail"]}
    _preuve_c("B6_scene.json", {"audit": res["audit_trail"], "triangles": _triangles(scene)})
    assert etapes["budget_usage"]["ok"] is True and _triangles(scene) <= budget_reduit
    # la pièce lancée par l'orchestrateur (marque posée) n'est pas réduite seule : l'ensemble l'est
    piece = Path(_livraison_dense(tmp_path / "piece")["modele_couleurs"])
    octets = piece.read_bytes()
    monkeypatch.setenv(pipeline.MARQUE_PIECE_DE_SCENE, "1")
    audit: list = []
    pipeline._tenir_les_usages({"modele_couleurs": str(piece)}, None, None, _lecture_28(), audit,
                               piece_de_scene=pipeline._est_piece_de_scene())
    assert audit[-1]["skipped"] is True and piece.read_bytes() == octets


# ── C1 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _largeur(fichier: Path) -> float:
    bas, haut = echelle_reelle._emprise(fichier)
    return float(haut[0] - bas[0])


@pytest.mark.parametrize("cote, axe", [({"largeur": 0.5}, 0), ({"plus_grande": 0.5}, 0)])
def test_C1_la_cote_donnee_pour_un_exemplaire_ne_s_applique_pas_au_groupe_de_plusieurs(tmp_path, cote, axe):
    """Loi (lecture_demande, contrat `cote`) : « la dimension réelle que la demande donne pour le SUJET ». Trois
    chaises demandées (`exemplaires` = 3) sortent dans UN fichier, côte à côte ; « trois chaises larges de 50 cm »
    donne {"largeur": 0,5} (ou {"plus_grande": 0,5} quand la demande ne dit pas le sens). `_echelle_et_sol` mesure
    l'emprise du fichier entier : le groupe devient large de 50 cm et chaque chaise de 12,5 cm (même défaut que D8 pour
    une scène, sans son garde-fou). Seul l'axe « hauteur » échappe au défaut, parce que les exemplaires sont de même
    hauteur."""
    groupe = [_sphere(0.5, (x, 0.5, 0), 12, 24) for x in (-1.5, 0.0, 1.5)]
    fichier = _ecrire(tmp_path / "trois.glb", [[g] for g in groupe], texture=False)
    audit: list = []
    pipeline._echelle_et_sol({"modele_couleurs": str(fichier)}, None, None,
                             {**_lecture("trois chaises larges de 50 cm", cote_m=cote), "exemplaires": 3}, audit)
    etendue = echelle_reelle.etendue(fichier)
    _preuve_c("C1_cote_de_plusieurs_exemplaires_%s.json" % next(iter(cote)), {
        "emprise_du_groupe_apres_m": etendue, "diametre_d_un_exemplaire_apres_m": etendue[axe] / 4.0,
        "cote_demandee_pour_un_exemplaire_m": 0.5,
        "audit": [{k: e.get(k) for k in ("stage", "ok", "skipped", "motif", "cote_m")} for e in audit]})
    etape = next(e for e in audit if e["stage"] == "echelle_reelle")
    # l'échelle est soit appliquée à UN exemplaire, soit non appliquée et dite ; jamais au groupe entier
    applique_au_groupe = bool(etape.get("ok")) and abs(etendue[axe] - 0.5) < 1e-3
    assert not applique_au_groupe, "le groupe de 3 exemplaires est mis à %.3f m : chaque exemplaire mesure %.3f m" % (
        etendue[axe], etendue[axe] / 4.0)


# ── C2 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def _couche(dossier: Path) -> Path:
    """Sujet allongé le long de X (1,7 de long, 0,3 de haut, 0,4 de large), hors de l'origine."""
    s, f = _sphere(1.0, (0, 0, 0), 14, 28)
    s = s * np.array([0.85, 0.15, 0.2]) + np.array([2.0, 1.0, -0.5])
    return _ecrire(dossier / "couche.glb", [[(s, f)]], texture=False)


@pytest.mark.parametrize("cote, axe", [({"plus_grande": 1.7}, 0), ({"largeur": 1.7}, 0)])
def test_C2_un_sujet_couche_est_mis_a_sa_longueur_sans_deformation_puis_pose(tmp_path, cote, axe):
    fichier = _couche(tmp_path)
    avant = echelle_reelle.etendue(fichier)
    audit: list = []
    pipeline._echelle_et_sol({"modele_couleurs": str(fichier)}, None, None, _lecture("un sujet couché", cote_m=cote),
                             audit)
    apres = echelle_reelle.etendue(fichier)
    bas, haut = echelle_reelle._emprise(fichier)
    _preuve_c("C2_couche_%s.json" % next(iter(cote)), {"avant": avant, "apres": apres, "bas": bas, "haut": haut})
    assert apres[axe] == pytest.approx(1.7, rel=1e-3)
    assert apres / apres[axe] == pytest.approx(avant / avant[axe], rel=1e-3)     # aucune déformation
    assert bas[1] == pytest.approx(0.0, abs=1e-6) and 0.5 * (bas[0] + haut[0]) == pytest.approx(0.0, abs=1e-6)
    # rejouer la mise à la cote ne l'empile pas
    pipeline._echelle_et_sol({"modele_couleurs": str(fichier)}, None, None, _lecture("un sujet couché", cote_m=cote), [])
    assert echelle_reelle.etendue(fichier)[axe] == pytest.approx(1.7, rel=1e-3)


# ── C3 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("etendue, plage, attendu", [
    ([0.1, 0.212132, 0.1], [0.25, 0.5], 0.25 / 0.212132 - 1.0),     # le cas du banc de nuit : 0,1785, trop petit
    ([0.1, 0.30, 0.1], [0.25, 0.5], 0.0),                           # dans la plage : aucun écart
    ([0.1, 0.9, 0.1], [0.25, 0.5], 0.9 / 0.5 - 1.0),                # au-dessus de la plage
    ([0.1, 0.25, 0.1], [0.25, 0.5], 0.0),                           # sur la borne basse
])
def test_C3_l_ecart_d_echelle_d_une_plage_plausible_ne_compte_que_le_cote_franchi(etendue, plage, attendu):
    mesure = controles_juge._ecart_d_echelle({"solidite": {"mesurable": True, "etendue": etendue}},
                                             {"taille_plausible_m": plage})
    assert mesure == pytest.approx(attendu, abs=1e-6)


# ── R1 : la réduction ne casse ni les coutures, ni les zones, ni la variété ─────────────────────────────────────

def _lire_prims(chemin):
    gltf, binaire = glb_lecture.lire(chemin)
    sortie = []
    for prim in gltf["meshes"][0]["primitives"]:
        p = budget_d_usage._brut(gltf, binaire, prim["attributes"]["POSITION"]).astype(np.float64)
        t = budget_d_usage._brut(gltf, binaire, prim["attributes"]["TEXCOORD_0"]).astype(np.float64)
        f = budget_d_usage._brut(gltf, binaire, prim["indices"]).reshape(-1, 3).astype(np.int64)
        sortie.append((p, t, f))
    return sortie


def test_R1_la_reduction_garde_la_couture_d_atlas_les_bornes_de_zone_et_la_surface_de_chaque_matiere(tmp_path):
    pos, nor, uv, faces = _sphere_atlas()
    source = _glb_texture(tmp_path / "s.glb", pos, nor, uv, _deux_zones(faces, pos),
                          np.full((64, 64, 3), 128, np.uint8))
    avant = _lire_prims(source)
    budget_d_usage.tenir(source, len(faces) // 6, tmp_path / "r.glb")
    apres = _lire_prims(tmp_path / "r.glb")
    mesures = []
    for (p0, t0, f0), (p1, t1, f1) in zip(avant, apres):
        etendue_u = np.ptp(t1[f1][:, :, 0], axis=1)                      # largeur en u de chaque triangle
        aire0 = 0.5 * np.linalg.norm(np.cross(p0[f0[:, 1]] - p0[f0[:, 0]], p0[f0[:, 2]] - p0[f0[:, 0]]), axis=1).sum()
        aire1 = 0.5 * np.linalg.norm(np.cross(p1[f1[:, 1]] - p1[f1[:, 0]], p1[f1[:, 2]] - p1[f1[:, 0]]), axis=1).sum()
        mesures.append({"triangle_a_cheval_sur_la_couture": int((etendue_u > 0.5).sum()),
                        "y_zone_avant": [float(p0[f0][:, :, 1].min()), float(p0[f0][:, :, 1].max())],
                        "y_zone_apres": [float(p1[f1][:, :, 1].min()), float(p1[f1][:, :, 1].max())],
                        "aire_avant": float(aire0), "aire_apres": float(aire1)})
    _preuve_c("R1_coutures_zones.json", mesures)
    for m in mesures:
        assert m["triangle_a_cheval_sur_la_couture"] == 0                # aucun triangle ne traverse la couture
        assert m["y_zone_apres"] == pytest.approx(m["y_zone_avant"], abs=1e-6)   # la frontière de zone ne bouge pas
        assert abs(m["aire_apres"] / m["aire_avant"] - 1.0) < 0.05       # la surface de chaque matière est tenue


def test_R1_bis_la_reduction_rend_les_zones_plates_plus_grossieres_que_les_zones_courbes(tmp_path):
    """Variété du maillage : un maillage réduit au quart ne devient pas uniforme. Un plateau plat et une sphère,
    chacun d'abord maillé à la même densité : la part des faces gardées doit être bien plus faible sur le plat."""
    n = 40
    xs = np.linspace(-1.0, 1.0, n + 1)
    grille = np.array([[x, -1.2, z] for x in xs for z in xs])
    plat = []
    for i in range(n):
        for j in range(n):
            a = i * (n + 1) + j
            plat += [(a, a + 1, a + n + 1), (a + 1, a + n + 2, a + n + 1)]
    plat = np.array(plat)
    sph, sf = _sphere_f(0.8, (0.0, 0.0, 0.0), 40, 80)
    sommets = np.concatenate([grille, sph])
    triangles = np.concatenate([plat, sf + len(grille)])
    source = _ecrire(tmp_path / "plat_et_sphere.glb", [[(sommets, triangles)]], texture=False)
    rapport = budget_d_usage.tenir(source, len(triangles) // 4, tmp_path / "r.glb")
    gltf, binaire = glb_lecture.lire(tmp_path / "r.glb")
    prim = gltf["meshes"][0]["primitives"][0]
    p = budget_d_usage._brut(gltf, binaire, prim["attributes"]["POSITION"]).astype(np.float64)
    f = budget_d_usage._brut(gltf, binaire, prim["indices"]).reshape(-1, 3).astype(np.int64)
    sur_le_plat = np.all(np.abs(p[f][:, :, 1] + 1.2) < 1e-6, axis=1)
    gardees_plat = float(sur_le_plat.sum()) / len(plat)
    gardees_sphere = float((~sur_le_plat).sum()) / len(sf)
    _preuve_c("R1_bis_variete.json", {"rapport": {k: rapport.get(k) for k in ("triangles_avant", "triangles_apres",
                                                                           "palier", "atteint")},
                                     "part_gardee_plat": gardees_plat, "part_gardee_sphere": gardees_sphere})
    assert rapport["atteint"] is True
    assert gardees_plat < 0.5 * gardees_sphere


# ── R2 : la réduction ne fait pas manquer au fichier une exigence qu'il tenait ───────────────────────────────────

ENTREES_28 = ROOT / "application" / "output" / "3d" / "juge" / "livraison" / "20261128" / "entrees"


@pytest.mark.parametrize("nom", ["exploratrice_modele_couleurs", "exploratrice_mouvement_couleurs"])
def test_R2_la_reduction_au_budget_ne_fait_pas_manquer_volume_ferme_a_un_fichier_qui_le_tenait(tmp_path, nom):
    """Loi (juge_3d, `volume_ferme`) : « part des rayons qui voient l'intérieur d'une paroi » au plus 0,01. L'entrée
    est le fichier LIVRÉ par le banc de nuit du 28/11 (copie rangée par la voie livraison) : il tient `volume_ferme`
    (0,0022) et manque `jeu.triangles` (626 110). Le budget du jeu est tenu par l'étage exact, sommets d'origine, 0
    flottant — et la part des rayons qui voient un intérieur passe à 0,0146 (statique) et 0,0154 (animé) : le
    fichier réduit est refusé par une autre exigence. `budget_d_usage.tenir` ne vérifie que le compte des
    triangles avant d'écrire (en-tête, point 6) ; rien ne rejoue les exigences que le fichier tenait. Mesures dans
    `contre/juge_cpu_dense_contre_135k.json` et `contre/interieur_visible_avant_apres.json`."""
    from juge_3d import seuils

    entree = ENTREES_28 / ("%s.glb" % nom)
    if not entree.is_file():
        pytest.skip("fichier de banc absent : %s" % entree)
    seuil = float(seuils.valeur("solidite.interieur_visible"))
    copie = tmp_path / entree.name
    shutil.copy2(entree, copie)
    avant = float(solidite.mesurer(copie)["interieur_visible"]["part"])
    rapport = budget_d_usage.tenir(copie, 135000)
    apres = float(solidite.mesurer(copie)["interieur_visible"]["part"])
    _preuve_c("R2_%s.json" % nom, {"seuil": seuil, "interieur_visible_avant": avant, "interieur_visible_apres": apres,
                                   "rapport": {k: rapport.get(k) for k in ("triangles_avant", "triangles_apres",
                                                                           "palier", "atteint", "duree_s")}})
    assert avant <= seuil and rapport["atteint"] is True, (avant, rapport.get("motif"))
    assert apres <= seuil, "volume_ferme tenu avant la réduction (%.4f), manqué après (%.4f > %.2f)" % (
        avant, apres, seuil)


# ── B7 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_B7_un_budget_que_les_lignes_de_caractere_interdisent_est_dit_sans_rien_detruire(tmp_path):
    """Chaque triangle est sa propre primitive (donc sa propre matière) : toutes les arêtes sont des frontières de
    matière. Aucun budget inférieur n'est atteignable sans détruire des matières : la loi le dit."""
    pos, nor, uv, faces = _sphere_atlas(10, 20)
    zones = [faces[i:i + 1] for i in range(len(faces))]
    source = _glb_texture(tmp_path / "morcele.glb", pos, nor, uv, zones, np.full((16, 16, 3), 128, np.uint8))
    budget = len(faces) // 5
    r = budget_d_usage.tenir(source, budget, tmp_path / "r.glb")
    _preuve_c("B7_budget_impossible.json", {k: r.get(k) for k in ("atteint", "modifie", "motif", "triangles_avant",
                                                                  "triangles_apres")})
    assert r["atteint"] is False and r.get("motif")
    sortie = tmp_path / "r.glb"
    if sortie.exists():                                   # écrit seulement si valide : matières toutes gardées
        gltf, _ = glb_lecture.lire(sortie)
        assert len(gltf["meshes"][0]["primitives"]) == len(zones)


# ── B8 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cible", [135000, 650000, 7])
@pytest.mark.parametrize("entites", [1, 2, 3, 5, 8])
def test_B8_la_part_de_chaque_entite_ne_fait_jamais_depasser_la_cible_de_l_ensemble(cible, entites):
    arbre = ast.parse(WRAPPER.read_text(encoding="utf-8"))
    fonction = next(n for n in ast.walk(arbre) if isinstance(n, ast.FunctionDef) and n.name == "_part_par_entite")
    espace: dict = {}
    exec(compile(ast.Module(body=[fonction], type_ignores=[]), str(WRAPPER), "exec"), espace)  # noqa: S102
    part = espace["_part_par_entite"](cible, entites)
    assert part >= 1
    if cible >= entites:                                   # sous un face par entité, le plancher d'une face prime
        assert part * entites <= cible


# ── F1 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_F1_un_vrai_debris_part_une_piece_du_sujet_reste_et_touche(tmp_path):
    corps = _sphere_f(1.0, (0, 0, 0), 24, 48)
    levier = _sphere_f(0.08, (0.0, 1.105, 0.0), 8, 12)           # pièce du sujet, à 2,5 cm du corps
    eclat = _sphere_f(0.04, (0.0, -1.6, 0.0), 6, 8)              # débris : loin, petit
    total = len(corps[1]) + len(levier[1]) + len(eclat[1])
    source = _ecrire(tmp_path / "sujet.glb", [[tuple(np.concatenate(p) if i == 0 else np.concatenate(
        [corps[1], levier[1] + len(corps[0]), eclat[1] + len(corps[0]) + len(levier[0])]) for i, p in enumerate(
        zip(corps, levier, eclat)))]])
    assert solidite.mesurer(source)["morceaux"]["flottants"] == 2
    r1 = fragments_flottants.rattacher(source)
    assert r1["modifie"] is True and r1["grappes_rattachees"] == 1
    r2 = fragments_flottants.retirer(source)
    apres = solidite.mesurer(source)["morceaux"]
    faces = len(lecture_maillage(source).faces)
    _preuve_c("F1_debris_et_piece.json", {"rattacher": r1.get("grappes"), "retirer": {
        k: r2.get(k) for k in ("modifie", "faces_retirees", "part_aire_flottante")}, "apres": apres,
        "faces_apres": faces, "faces_avant": total})
    assert r2["modifie"] is True and r2["faces_retirees"] == len(eclat[1])
    assert apres["flottants"] == 0 and faces == total - len(eclat[1])         # le levier est resté, l'éclat a disparu


def test_F1_bis_une_piece_importante_du_sujet_n_est_ni_retiree_ni_deplacee(tmp_path):
    """Au-delà de 2 % de la surface, ce n'est plus un débris (étalonnage du 21/11) ; loin du corps, ce n'est plus
    une pièce détachée de peu : rien ne bouge."""
    corps = _sphere_f(1.0, (0, 0, 0), 24, 48)
    aile = _sphere_f(0.45, (0.0, 2.2, 0.0), 14, 28)
    sommets = np.concatenate([corps[0], aile[0]])
    faces = np.concatenate([corps[1], aile[1] + len(corps[0])])
    source = _ecrire(tmp_path / "deux.glb", [[(sommets, faces)]])
    octets = source.read_bytes()
    assert fragments_flottants.retirer(source)["modifie"] is False
    assert fragments_flottants.rattacher(source)["modifie"] is False
    assert source.read_bytes() == octets


# ── F2 ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def lecture_maillage(chemin):
    from juge_3d import maillage
    return maillage.lire(chemin)


def test_F2_le_rattachement_d_un_fichier_riggé_ne_touche_que_les_positions_de_la_piece_et_ses_bornes(tmp_path):
    corps = _sphere_f(1.0, (0, 0, 0), 24, 48)
    levier = _sphere_f(0.08, (0.0, 1.105, 0.0), 8, 12)
    sommets = np.concatenate([corps[0], levier[0]])
    faces = np.concatenate([corps[1], levier[1] + len(corps[0])])
    uv = np.random.default_rng(5).random((len(sommets), 2))
    nor = sommets / np.maximum(np.linalg.norm(sommets, axis=1, keepdims=True), 1e-9)
    source = _glb_texture(tmp_path / "rigge.glb", sommets, nor, uv, [faces], np.full((32, 32, 3), 99, np.uint8))
    g0, b0 = glb_lecture.lire(source)
    prim0 = g0["meshes"][0]["primitives"][0]
    lu0 = {nom: budget_d_usage._brut(g0, b0, i) for nom, i in prim0["attributes"].items()}
    img0 = g0["bufferViews"][g0["images"][0]["bufferView"]]
    octets_image0 = bytes(b0[img0["byteOffset"]:img0["byteOffset"] + img0["byteLength"]])
    r = fragments_flottants.rattacher(source, tmp_path / "r.glb")
    assert r["modifie"] is True, r
    g1, b1 = glb_lecture.lire(tmp_path / "r.glb")
    prim1 = g1["meshes"][0]["primitives"][0]
    lu1 = {nom: budget_d_usage._brut(g1, b1, i) for nom, i in prim1["attributes"].items()}
    img1 = g1["bufferViews"][g1["images"][0]["bufferView"]]
    changes = np.flatnonzero(np.any(lu1["POSITION"] != lu0["POSITION"], axis=1))
    acc = g1["accessors"][prim1["attributes"]["POSITION"]]
    _preuve_c("F2_rattacher_rigge.json", {"sommets_deplaces": int(len(changes)), "sommets_du_levier": int(len(levier[0])),
                                         "bornes": [acc["min"], acc["max"]]})
    assert set(changes) <= set(range(len(corps[0]), len(sommets)))             # rien d'autre que la pièce ne bouge
    for nom in lu0:
        if nom != "POSITION":
            assert np.array_equal(lu0[nom], lu1[nom]), nom                        # normales, atlas, articulations, poids
    assert bytes(b1[img1["byteOffset"]:img1["byteOffset"] + img1["byteLength"]]) == octets_image0
    reel = lu1["POSITION"].astype(np.float32)
    assert np.allclose(acc["min"], reel.min(axis=0), atol=1e-6) and np.allclose(acc["max"], reel.max(axis=0), atol=1e-6)


def test_F2_bis_le_rattachement_respecte_le_repere_du_noeud_de_la_piece(tmp_path):
    """La pièce est un maillage à part, porté par un nœud à l'échelle 0,5 et décalé : le déplacement monde est
    converti dans le repère du nœud, et la pièce touche réellement le corps après coup."""
    corps = _sphere_f(1.0, (0, 0, 0), 24, 48)
    levier = _sphere_f(0.16, (0.0, 0.0, 0.0), 8, 12)                      # rayon 0,08 une fois à l'échelle 0,5
    source = _ecrire(tmp_path / "noeuds.glb", [[corps], [levier]])
    gltf, binaire = animation_gltf._lire(source)
    gltf["nodes"][1].update({"scale": [0.5, 0.5, 0.5], "translation": [0.0, 1.0 + 0.025 + 0.08, 0.0]})
    animation_gltf._ecrire(source, gltf, binaire)
    assert solidite.mesurer(source)["morceaux"]["flottants"] == 1
    r = fragments_flottants.rattacher(source, tmp_path / "r.glb")
    apres = solidite.mesurer(tmp_path / "r.glb")["morceaux"]
    _preuve_c("F2_bis_noeud_a_l_echelle.json", {"rapport": r.get("grappes"), "apres": apres})
    assert r["modifie"] is True and apres["flottants"] == 0
