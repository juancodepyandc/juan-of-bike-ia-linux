"""Contre-épreuve du tour 2 de la voie « livraison » (28/11/2026, 13 h) : cas construits à réponse connue, qui ne
figurent pas dans `test_pipeline_cablage_3d.py` ni dans `test_pipeline_cablage_3d_contre.py`.

Chaque test éprouve une loi du tour 2 (carnet `vague_20261128/livraison.md`) là où les tests de la voie ne l'ont
pas fait :

  B1  budget tenu après la composition des matières, sur le chemin ANIMÉ, avec un contenu qui porte sa propre matière
      transmissive ; le fichier de départ n'est pas recompté ;
  B2  budget tenu sur les copies par personnage quand un usage dense est dit (exemplaire dense à côté), et la
      relance ne détruit pas l'exemplaire dense ;
  C1  cote par exemplaire : exemplaires faits de pièces qui se touchent, exemplaires de tailles différentes, un seul
      ensemble pour plusieurs annoncés, un ensemble en trop ;
  R2  borne de paroi mince : cinq formes à nappes doubles, écart de 0,07 et 0,4 couche, intérieur visible et budget,
      puis la frontière (budget inatteignable) ;
  I   image identique écrite une fois, images presque identiques gardées distinctes, fichier relu valide ;
  S   scène mise en mètres par le facteur du socle (socle qui n'est pas à l'unité, objet posé dessus) ;
  A   avancement du moteur de styles : sur la sortie standard pendant le cœur, restitué après une panne et après un
      cœur imbriqué (l'orchestrateur de scène appelle le pipeline pour chaque entité) ;
  F   rattacher ne déplace pas une pièce posée exprès à distance.

Les tests marqués `xfail(strict=True)` portent un défaut MESURÉ et non réparé : ils documentent la mesure (fichier
de preuve) et deviennent rouges le jour où le défaut disparaît, pour que la marque soit retirée.

Preuves : application/output/3d/juge/livraison/20261128/tour2/.
"""
from __future__ import annotations

import io
import json
import shutil
import sys
import threading
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "application" / "python-services"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import aurora_3d_pipeline as pipeline  # noqa: E402
import budget_d_usage  # noqa: E402
import echelle_reelle  # noqa: E402
import fragments_flottants  # noqa: E402
from juge_3d import controles as _controles_du_juge  # noqa: E402,F401  (déclare les seuils au registre)
from juge_3d import fichier as instrument_fichier  # noqa: E402
from juge_3d import maillage as maillage_juge  # noqa: E402
from juge_3d import seuils, solidite  # noqa: E402
from monde import animation_gltf, glb_lecture  # noqa: E402
from test_fragments_flottants import _ecrire, _sphere  # noqa: E402
from test_pipeline_cablage_3d import (_deux_zones, _fusion, _glb_texture, _livraison_dense,  # noqa: E402,F401
                                      _sphere_atlas, budget_reduit, lecture)

PREUVES = ROOT / "application" / "output" / "3d" / "juge" / "livraison" / "20261128" / "tour2"


def _preuve(nom: str, contenu) -> None:
    PREUVES.mkdir(parents=True, exist_ok=True)
    (PREUVES / nom).write_text(json.dumps(contenu, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def _triangles(chemin) -> int:
    return int(instrument_fichier.mesurer(Path(chemin))["contenu"]["triangles_dessines"])


def _boite(centre, dimensions):
    """Boîte fermée (douze triangles), sommets non partagés entre faces voisines : un bloc simple à mesure connue."""
    c, d = np.asarray(centre, np.float64), np.asarray(dimensions, np.float64) / 2.0
    s = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], np.float64) * d + c
    f = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4),
         (1, 5, 7), (1, 7, 3)]
    return s, np.asarray(f)


# ── B1 : la composition des matières, sur le chemin animé ───────────────────────────────────────────────────────

def _ajouter_un_volume_transmissif(entree, sortie, faces_par_cote=40, rayon=0.3):
    """Ce que fait `liquides_contenus.ajouter` : un maillage et un nœud neufs (volume fermé) qui portent LEUR matière
    (verre liquide : transmission, indice 1,33), octets d'origine intacts."""
    gltf, binaire = animation_gltf._lire(entree)
    binaire = bytearray(binaire)
    sommets, faces = _sphere(rayon, (0.0, 0.5, 0.0), faces_par_cote, 2 * faces_par_cote)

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
    gltf.setdefault("materials", []).append({
        "name": "liquide", "alphaMode": "BLEND",
        "pbrMetallicRoughness": {"baseColorFactor": [0.9, 0.95, 1.0, 1.0], "roughnessFactor": 0.05},
        "extensions": {"KHR_materials_transmission": {"transmissionFactor": 1.0}, "KHR_materials_ior": {"ior": 1.33}}})
    gltf["extensionsUsed"] = sorted(set(gltf.get("extensionsUsed", [])) | {"KHR_materials_transmission",
                                                                          "KHR_materials_ior"})
    gltf["meshes"].append({"name": "liquide", "primitives": [{
        "attributes": {"POSITION": i_pos}, "indices": len(gltf["accessors"]) - 1, "mode": 4,
        "material": len(gltf["materials"]) - 1}]})
    gltf["nodes"].append({"name": "liquide", "mesh": len(gltf["meshes"]) - 1})
    gltf["scenes"][int(gltf.get("scene", 0))]["nodes"].append(len(gltf["nodes"]) - 1)
    animation_gltf._ecrire(Path(sortie), gltf, binaire)
    return len(faces)


def test_B1_bis_le_fichier_compose_depuis_l_anime_tient_le_budget_garde_sa_peau_et_la_matiere_du_contenu(
        tmp_path, monkeypatch, budget_reduit):
    """Chemin animé : la composition part du fichier ANIMÉ (`mouvement_couleurs`) et écrit `mouvement/matieres_couleurs.glb`.
    Le contenu apporte sa propre matière transmissive. Loi : le fichier composé tient le budget, garde la peau de son
    corps, garde la matière et les extensions du contenu ; le fichier de départ n'est pas recompté (étape à portée
    `matieres_couleurs` seule)."""
    import matiere_objet
    import monde.liquides_contenus as liquides

    run_id = "run_tour2_b1_anime"
    racine = tmp_path / run_id
    livraison = _livraison_dense(racine)
    statique, anime = Path(livraison["modele_couleurs"]), Path(livraison["mouvement_couleurs"])
    assert budget_d_usage.tenir(statique, budget_reduit)["atteint"] is True
    assert budget_d_usage.tenir(anime, budget_reduit)["atteint"] is True
    octets_anime = anime.read_bytes()
    ajoutes: dict = {}
    monkeypatch.setattr(matiere_objet, "effets_du_contrat", lambda contrat: {"contenu": {"remplissage": 0.5}})
    monkeypatch.setattr(liquides, "ajouter", lambda entree, sortie, contenu, **k: (
        ajoutes.update(faces=_ajouter_un_volume_transmissif(entree, sortie)) or {"ok": True, "glb": str(sortie)}))
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda prompt, rid, **o: {
        "ok": True, "final_mesh": str(statique), "rigged_mesh": str(anime),
        "livraison": {"modele_couleurs": str(statique), "mouvement_couleurs": str(anime)},
        "audit_trail": [{"stage": "echelle_reelle", "ok": True}]})
    pipeline._LECTURES_DEMANDE[run_id] = lecture("un verre rempli de limonade")
    try:
        res = pipeline.run_pipeline("un verre rempli de limonade", run_id, output_dir=racine / "work")
    finally:
        pipeline._LECTURES_DEMANDE.pop(run_id, None)
    final = Path(res["final_mesh"])
    gltf, binaire = glb_lecture.lire(final)
    etapes = [e for e in res["audit_trail"] if e.get("stage") == "budget_usage"]
    avec_peau = [p for m in gltf["meshes"] for p in m["primitives"] if "JOINTS_0" in p["attributes"]]
    liquide = [p for m in gltf["meshes"] for p in m["primitives"] if "JOINTS_0" not in p["attributes"]]
    _preuve("B1_bis_anime.json", {
        "budget": budget_reduit, "volume_ajoute": ajoutes.get("faces"), "final_mesh": str(final.relative_to(racine)),
        "triangles_final": _triangles(final), "etapes_budget": etapes,
        "primitives_avec_peau": len(avec_peau), "primitives_sans_peau": len(liquide),
        "extensions": gltf.get("extensionsUsed")})
    assert final.parent.name == "mouvement" and final.name == "matieres_couleurs.glb" and ajoutes.get("faces")
    assert _triangles(final) <= budget_reduit
    assert etapes and etapes[-1].get("portee") == ["matieres_couleurs"] and set(etapes[-1]["fichiers"]) == {
        "matieres_couleurs"}
    assert anime.read_bytes() == octets_anime, "le fichier animé de départ a été recompté ou réécrit"
    assert gltf.get("skins") and avec_peau, "la peau du corps n'a pas survécu à la réduction du fichier composé"
    # la matière du contenu est restée : une primitive qui la porte, avec ses extensions
    noms = [m.get("name") for m in gltf["materials"]]
    assert "liquide" in noms and "KHR_materials_transmission" in gltf["materials"][noms.index("liquide")].get(
        "extensions", {})
    assert any(p.get("material") == noms.index("liquide") for p in liquide)


# ── B2 : les copies par personnage, avec un usage dense dit ─────────────────────────────────────────────────────

def _personnages_denses(run_root: Path, n=2):
    pos, nor, uv, faces = _sphere_atlas(60, 120)
    image = np.full((64, 64, 3), 128, np.uint8)
    (run_root / "travail").mkdir(parents=True, exist_ok=True)
    places = []
    for i in range(n):
        source = _glb_texture(run_root / "travail" / ("entite_%d.glb" % i), pos, nor, uv, _deux_zones(faces, pos), image,
                              peau=False)
        rigge = _glb_texture(run_root / "travail" / ("entite_%d_rig.glb" % i), pos, nor, uv, _deux_zones(faces, pos), image)
        places.append({"index": i, "glb": str(source), "rigged_glb": str(rigge)})
    return places


def _dits(*usages):
    return lecture(usages=[{"usage": u, "justification": ""} for u in usages])


def test_B2_bis_un_usage_dense_dit_garde_l_exemplaire_dense_de_chaque_personnage_et_la_relance_ne_le_detruit_pas(
        tmp_path, budget_reduit):
    run_root = tmp_path / "run_tour2_b2"
    audit: list = []
    livres = pipeline._livrer_personnages(run_root, _personnages_denses(run_root), audit)
    livraison = _livraison_dense(run_root)
    avant = {Path(p[k]).name: _triangles(p[k]) for p in livres for k in ("glb", "rigged_glb") if p.get(k)}
    assert len(avant) == 4 and all(n > budget_reduit for n in avant.values())
    chemins = {Path(p[k]).name: Path(p[k]) for p in livres for k in ("glb", "rigged_glb") if p.get(k)}
    for _ in range(2):                                    # la seconde passe est un rejeu de l'aval sur les mêmes fichiers
        pipeline._tenir_les_usages(livraison, livraison["modele_couleurs"], livraison["mouvement_couleurs"],
                                   _dits("jeu", "film"), audit, personnages=livres)
    densites = {}
    for nom, chemin in chemins.items():
        dense = chemin.with_name(chemin.stem + "_dense.glb")
        densites[nom] = {"reduit": _triangles(chemin), "dense": _triangles(dense) if dense.is_file() else None}
    _preuve("B2_bis_dense_par_personnage.json", {"budget": budget_reduit, "avant": avant, "apres": densites})
    for nom, d in densites.items():
        assert d["reduit"] <= budget_reduit, (nom, d)
        assert d["dense"] == avant[nom], "exemplaire dense de %s : %s triangles au lieu de %s" % (nom, d["dense"],
                                                                                              avant[nom])


def _tore_a_deux_nappes(chemin, n=50, ecart_relatif=0.0010):
    """Tore à deux nappes (nappe extérieure orientée vers l'extérieur, nappe intérieure retournée) : réductible, mais
    PAS jusqu'à un budget de dix pour cent (mesuré : 2 576 triangles pour un budget de 2 000)."""
    pos, uv, faces = _grille(_tore, 2 * n, n, True, True)
    return _deux_nappes(chemin, pos, uv, faces, ecart_relatif)


@pytest.mark.xfail(strict=True, reason="DÉFAUT MESURÉ (tour2/B2_ter_relance_apres_budget_manque.json) : quand le budget "
                   "n'est pas atteint, une relance de `_tenir_les_usages` recopie le fichier DÉJÀ réduit par-dessus "
                   "l'exemplaire dense (`shutil.copy2` avant `tenir`, gardé par `compter > budget` seulement)")
def test_B2_ter_la_relance_apres_un_budget_manque_ne_remplace_pas_l_exemplaire_dense(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "cible_triangles_usage", lambda lu: {"usage": "jeu", "cle": "test", "cible": 2000,
                                                                       "origine": "test"})
    run_root = tmp_path / "run_tour2_b2_ter"
    (run_root / "modele").mkdir(parents=True)
    fichier = _tore_a_deux_nappes(run_root / "modele" / "modele_couleurs.glb")
    livraison = {"modele_couleurs": str(fichier)}
    dense_n = _triangles(fichier)
    audit: list = []
    pipeline._tenir_les_usages(livraison, str(fichier), None, _dits("jeu", "film"), audit)
    apres_1 = _triangles(fichier)
    dense = Path(livraison["modele_couleurs_dense"])
    dense_1 = _triangles(dense)
    pipeline._tenir_les_usages(livraison, str(fichier), None, _dits("jeu", "film"), audit)
    dense_2 = _triangles(dense)
    _preuve("B2_ter_relance_apres_budget_manque.json", {
        "budget": 2000, "triangles_d_origine": dense_n, "reduit_apres_le_premier_passage": apres_1,
        "budget_atteint_au_premier_passage": apres_1 <= 2000, "dense_apres_le_premier_passage": dense_1,
        "dense_apres_la_relance": dense_2})
    assert apres_1 > 2000, "le cas n'est pas celui d'un budget manqué"
    assert dense_1 == dense_n
    assert dense_2 == dense_n, "l'exemplaire dense est passé de %d à %d triangles à la relance" % (dense_n, dense_2)


# ── C1 : la cote par exemplaire ────────────────────────────────────────────────────────────────────────────────

def _chaise(x0: float, echelle: float = 1.0):
    """Chaise de cinq pièces qui se touchent : assise 0,4 m de large et quatre pieds sous elle."""
    e = echelle
    pieces = [_boite((x0, 0.45 * e, 0.0), (0.4 * e, 0.05 * e, 0.4 * e))]
    for dx in (-0.175, 0.175):
        for dz in (-0.175, 0.175):
            pieces.append(_boite((x0 + dx * e, 0.2125 * e, dz * e), (0.05 * e, 0.425 * e, 0.05 * e)))
    return pieces


def _largeurs(fichier):
    return sorted(round(float(e[0]), 5) for e in echelle_reelle.ensembles(fichier))


def test_C1_bis_un_exemplaire_fait_de_pieces_qui_se_touchent_est_un_seul_ensemble_a_sa_largeur(tmp_path):
    fichier = _ecrire(tmp_path / "deux_chaises.glb", [[_fusion(*(_chaise(0.0) + _chaise(1.5)))]], texture=False)
    assert _largeurs(fichier) == pytest.approx([0.4, 0.4], abs=1e-4)           # pas les pieds de 5 cm, pas le groupe
    r = echelle_reelle.appliquer(fichier, {"largeur": 0.8}, exemplaires=2)
    apres = _largeurs(fichier)
    _preuve("C1_bis_chaises.json", {"rapport": r, "largeurs_apres_m": apres,
                                    "largeur_du_fichier_m": float(echelle_reelle.etendue(fichier)[0])})
    assert r["modifie"] is True and r["exemplaires"]["ensembles_separes"] == 2
    assert apres == pytest.approx([0.8, 0.8], rel=1e-3)
    assert float(echelle_reelle.etendue(fichier)[0]) == pytest.approx(3.8, rel=1e-3)      # le groupe : 1,9 m × 2


def test_C1_ter_des_exemplaires_de_tailles_differentes_prennent_la_cote_par_la_mediane(tmp_path):
    boites = [_boite((x, 0.5 * w, 0.0), (w, w, w)) for x, w in ((-3.0, 0.8), (0.0, 1.0), (3.0, 1.2))]
    fichier = _ecrire(tmp_path / "trois_tailles.glb", [[b] for b in boites], texture=False)
    r = echelle_reelle.appliquer(fichier, {"largeur": 0.5}, exemplaires=3)
    apres = _largeurs(fichier)
    _preuve("C1_ter_tailles_differentes.json", {"rapport": r, "largeurs_apres_m": apres})
    assert r["modifie"] is True and r["avant_m"] == pytest.approx(1.0, rel=1e-4)       # la médiane, pas le groupe
    assert apres == pytest.approx([0.4, 0.5, 0.6], rel=1e-3)


def test_C1_quater_moins_d_ensembles_que_d_exemplaires_ne_met_rien_a_l_echelle_et_le_dit(tmp_path):
    # trois exemplaires annoncés ; deux se touchent : le fichier montre deux ensembles
    boites = [_boite((0.0, 0.5, 0.0), (1.0, 1.0, 1.0)), _boite((1.0, 0.5, 0.0), (1.0, 1.0, 1.0)),
              _boite((5.0, 0.5, 0.0), (1.0, 1.0, 1.0))]
    fichier = _ecrire(tmp_path / "colles.glb", [[_fusion(*boites)]], texture=False)
    octets = fichier.read_bytes()
    r = echelle_reelle.appliquer(fichier, {"largeur": 0.5}, exemplaires=3)
    _preuve("C1_quater_moins_d_ensembles.json", r)
    assert r["modifie"] is False and r["exemplaires"]["ensembles_separes"] == 2
    assert "2 ensemble" in r["motif"] and "3 exemplaires" in r["motif"]
    assert fichier.read_bytes() == octets


def test_C1_quinquies_un_ensemble_en_trop_est_dit_au_lieu_d_etre_pris_pour_un_exemplaire(tmp_path):
    # deux exemplaires annoncés ; un éclat flottant fait un troisième ensemble : la médiane serait fausse
    boites = [_boite((0.0, 0.5, 0.0), (1.0, 1.0, 1.0)), _boite((4.0, 0.5, 0.0), (1.0, 1.0, 1.0)),
              _boite((8.0, 0.05, 0.0), (0.1, 0.1, 0.1))]
    fichier = _ecrire(tmp_path / "eclat.glb", [[_fusion(*boites)]], texture=False)
    octets = fichier.read_bytes()
    r = echelle_reelle.appliquer(fichier, {"largeur": 0.5}, exemplaires=2)
    assert r["modifie"] is False and r["exemplaires"]["ensembles_separes"] == 3 and "3 ensemble" in r["motif"]
    assert fichier.read_bytes() == octets


def test_C1_sexies_le_pipeline_met_le_fichier_anime_au_meme_facteur_que_le_statique(tmp_path):
    """La cote d'un exemplaire s'applique aux deux fichiers livrés : mêmes ensembles, même facteur, même dimension."""
    dossiers = {}
    for nom in ("modele", "mouvement"):
        (tmp_path / nom).mkdir()
        dossiers[nom] = _ecrire(tmp_path / nom / (nom + "_couleurs.glb"), [[_fusion(*(_chaise(0.0) + _chaise(1.5)))]],
                                texture=False)
    audit: list = []
    pipeline._echelle_et_sol({"modele_couleurs": str(dossiers["modele"]), "mouvement_couleurs": str(dossiers["mouvement"])},
                             None, None, {**lecture("deux chaises larges de 80 cm", cote_m={"largeur": 0.8}),
                                          "exemplaires": 2}, audit)
    etape = next(e for e in audit if e["stage"] == "echelle_reelle")
    largeurs = {nom: _largeurs(f) for nom, f in dossiers.items()}
    _preuve("C1_sexies_pipeline.json", {"etape": etape, "largeurs": largeurs})
    assert etape["ok"] is True and etape["exemplaires"] == 2
    for nom, valeurs in largeurs.items():
        assert valeurs == pytest.approx([0.8, 0.8], rel=1e-3), nom


@pytest.mark.xfail(strict=True, reason="DÉFAUT MESURÉ (tour2/C1_septies_hauteur_exemplaires_colles.json) : la loi des "
                   "exemplaires s'applique à TOUS les axes ; la hauteur d'un groupe aligné est celle d'un exemplaire "
                   "et se mesurait avant le tour 2, elle n'est plus mise à la cote quand les exemplaires se touchent")
def test_C1_septies_la_hauteur_d_exemplaires_alignes_et_colles_reste_mise_a_la_cote(tmp_path):
    boites = [_boite((x, 0.5, 0.0), (1.0, 1.0, 1.0)) for x in (0.0, 1.0, 2.0)]      # trois cubes côte à côte, collés
    fichier = _ecrire(tmp_path / "colles_hauteur.glb", [[_fusion(*boites)]], texture=False)
    r = echelle_reelle.appliquer(fichier, {"hauteur": 0.5}, exemplaires=3)
    _preuve("C1_septies_hauteur_exemplaires_colles.json", {
        "rapport": r, "hauteur_apres_m": float(echelle_reelle.etendue(fichier)[1]),
        "sans_exemplaires_avant_le_tour_2": "appliquer(fichier, {'hauteur': 0.5}) met la hauteur du groupe à 0,5"})
    assert float(echelle_reelle.etendue(fichier)[1]) == pytest.approx(0.5, rel=1e-3), r.get("motif")


# ── R2 : la borne de paroi mince, cinq formes à nappes doubles ─────────────────────────────────────────────────

def _grille(X, nu, nv, ferme_u=True, ferme_v=False):
    u = np.linspace(0, 1, nu, endpoint=False) if ferme_u else np.linspace(0, 1, nu + 1)
    v = np.linspace(0, 1, nv, endpoint=False) if ferme_v else np.linspace(0, 1, nv + 1)
    uu, vv = np.meshgrid(u, v, indexing="ij")
    pos = X(uu, vv).reshape(-1, 3)
    nu_, nv_ = len(u), len(v)
    uv = np.stack([uu.reshape(-1), vv.reshape(-1)], 1)
    faces = []
    for i in range(nu_ if ferme_u else nu_ - 1):
        for j in range(nv_ if ferme_v else nv_ - 1):
            i1, j1 = (i + 1) % nu_, (j + 1) % nv_
            a, b, c, d = i * nv_ + j, i1 * nv_ + j, i * nv_ + j1, i1 * nv_ + j1
            faces += [(a, b, c), (b, d, c)]
    return pos, uv, np.asarray(faces)


def _normales(pos, faces):
    n = np.zeros_like(pos)
    t = np.cross(pos[faces[:, 1]] - pos[faces[:, 0]], pos[faces[:, 2]] - pos[faces[:, 0]])
    for k in range(3):
        np.add.at(n, faces[:, k], t)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)


def _sphere_p(u, v):
    t, p = 0.1 + (np.pi - 0.2) * v, 2 * np.pi * u
    return np.stack([np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)], -1)


def _ellipsoide(u, v):
    return _sphere_p(u, v) * np.array([1.8, 0.6, 0.6])


def _tore(u, v):
    a, b = 2 * np.pi * u, 2 * np.pi * v
    return np.stack([(1 + 0.35 * np.cos(b)) * np.cos(a), 0.35 * np.sin(b), (1 + 0.35 * np.cos(b)) * np.sin(a)], -1)


def _gourde(u, v):
    t, p = 0.05 + 0.9 * v, 2 * np.pi * u
    r = (0.55 + 0.3 * np.sin(np.pi * t) + 0.12 * np.sin(3 * np.pi * t)) * np.sin(np.pi * t) ** 0.5
    return np.stack([r * np.cos(p), (t - 0.5) * 2.2, r * np.sin(p)], -1)


def _super(u, v):
    s = _sphere_p(u, v)
    return np.sign(s) * np.abs(s) ** 0.45


# (génératrice, fermée en u, fermée en v)
FORMES = {"sphere": (_sphere_p, True, False), "ellipsoide": (_ellipsoide, True, False), "tore": (_tore, True, True),
          "gourde": (_gourde, True, False), "superquadrique": (_super, True, False)}


def _deux_nappes(chemin, pos, uv, faces, ecart_relatif):
    """Une nappe orientée vers l'extérieur et, à `ecart_relatif` de la diagonale en dedans, sa jumelle retournée :
    le défaut de reconstruction que la borne de paroi mince (point 8 de `budget_d_usage`) doit tenir."""
    nor = _normales(pos, faces)
    ecart = ecart_relatif * float(np.linalg.norm(np.ptp(pos, axis=0)))
    p = np.concatenate([pos, pos - nor * ecart])
    f = np.concatenate([faces, faces[:, ::-1] + len(pos)])
    return _glb_texture(chemin, p, np.concatenate([nor, -nor]), np.concatenate([uv, uv]), [f],
                        np.full((32, 32, 3), 128, np.uint8), peau=False)


def _couche_du_juge(chemin) -> float:
    """Une couche du juge : 1,5 pixel de sa trame (`solidite._vue`), en fraction de la diagonale du fichier."""
    soude = maillage_juge.souder(maillage_juge.lire(chemin))
    centre = 0.5 * (soude.sommets.max(axis=0) + soude.sommets.min(axis=0))
    rayon = float(np.linalg.norm(soude.sommets - centre, axis=1).max())
    return 1.5 * 2.0 * rayon / (solidite.RESOLUTION - 1) / float(np.linalg.norm(np.ptp(soude.sommets, axis=0)))


def _reduire_une_forme(tmp_path, nom, fraction_de_couche, n=50, budget_relatif=0.1):
    """Écart entre nappes = `fraction_de_couche` d'une couche du juge ; budget = `budget_relatif` des triangles."""
    generatrice, ferme_u, ferme_v = FORMES[nom]
    pos, uv, faces = _grille(generatrice, 2 * n, n, ferme_u, ferme_v)
    sonde = _deux_nappes(tmp_path / (nom + "_sonde.glb"), pos, uv, faces, 0.001)
    ecart = fraction_de_couche * _couche_du_juge(sonde)
    fichier = _deux_nappes(tmp_path / (nom + ".glb"), pos, uv, faces, ecart)
    triangles = _triangles(fichier)
    avant = float(solidite.mesurer(fichier)["interieur_visible"]["part"])
    rapport = budget_d_usage.tenir(fichier, int(triangles * budget_relatif))
    apres = float(solidite.mesurer(fichier)["interieur_visible"]["part"])
    return {"forme": nom, "ecart_en_couches": fraction_de_couche, "triangles": triangles, "budget": int(triangles * budget_relatif),
            "interieur_avant": avant, "interieur_apres": apres, "atteint": rapport.get("atteint"),
            "palier": rapport.get("palier"), "triangles_apres": rapport.get("triangles_apres"),
            "motif": rapport.get("motif")}


@pytest.mark.parametrize("fraction_de_couche", [0.07, 0.4])
@pytest.mark.parametrize("nom", list(FORMES))
def test_R2_bis_nappes_doubles_a_un_rapport_de_reduction_realiste_le_budget_est_tenu_et_volume_ferme_aussi(
        tmp_path, nom, fraction_de_couche):
    """Cinq formes à nappes doubles, écart de 0,07 puis 0,4 couche entre les nappes, réduction à 22 % des triangles
    (le rapport du banc : 135 000 pour 626 110) : le budget est tenu ET le fichier réduit passe `volume_ferme` (seuil du
    juge). Le plus gros écart mesuré entre l'avant et l'après est rangé dans la preuve : il est petit devant le seuil
    mais n'est pas nul (« jamais pire qu'avant » n'est pas tenu à la lettre, voir `R2_ter` pour la frontière)."""
    seuil = float(seuils.valeur("solidite.interieur_visible"))
    mesure = _reduire_une_forme(tmp_path, nom, fraction_de_couche, budget_relatif=0.22)
    mesure["degradation"] = round(mesure["interieur_apres"] - mesure["interieur_avant"], 6)
    _preuve("R2_bis_%s_%s.json" % (nom, str(fraction_de_couche).replace(".", "_")), {**mesure, "seuil": seuil})
    assert mesure["interieur_avant"] <= seuil
    assert mesure["atteint"] is True, mesure
    assert mesure["interieur_apres"] <= seuil, mesure


@pytest.mark.xfail(strict=True, reason="DÉFAUT MESURÉ (tour2/R2_ter_nappes_minces.json) : à un rapport de réduction de 10 "
                   "pour 1 (budget inatteignable : les coutures retiennent 2 300 à 2 950 triangles pour 2 000), la borne "
                   "ne tient que le déplacement de CHAQUE nappe sous une demi-couche, pas leur déplacement relatif : "
                   "l'intérieur visible dépasse le seuil du juge (tore et gourde à 0,02) et le fichier appauvri est "
                   "écrit quand même (`modifie` vrai, `atteint` faux)")
def test_R2_ter_un_budget_inatteignable_ne_fait_pas_ecrire_un_fichier_qui_perd_volume_ferme(tmp_path):
    seuil = float(seuils.valeur("solidite.interieur_visible"))
    mesures = [_reduire_une_forme(tmp_path, nom, 0.07, budget_relatif=0.1) for nom in FORMES]
    _preuve("R2_ter_nappes_minces.json", {"seuil": seuil, "mesures": mesures})
    pires = [m for m in mesures if m["interieur_avant"] <= seuil < m["interieur_apres"]]
    assert not pires, ["%s : %.4f → %.4f (atteint=%s, %s triangles pour un budget de %s)" % (
        m["forme"], m["interieur_avant"], m["interieur_apres"], m["atteint"], m["triangles_apres"], m["budget"])
        for m in pires]


# ── I : une image identique n'est écrite qu'une fois ───────────────────────────────────────────────────────────

def _png(pixels: np.ndarray, niveau: int = 6) -> bytes:
    tampon = io.BytesIO()
    Image.fromarray(pixels).save(tampon, "PNG", compress_level=niveau)
    return tampon.getvalue()


def _quatre_matieres(chemin: Path):
    """Quatre matières : A, B (octets identiques), C (un pixel de plus d'une unité), D (mêmes pixels que A, autre
    compression : octets différents). Chacune sur sa primitive."""
    base = (np.random.default_rng(7).random((16, 16, 3)) * 255).astype(np.uint8)
    proche = base.copy()
    proche[0, 0, 0] = (int(proche[0, 0, 0]) + 1) % 256
    octets = [_png(base), _png(base), _png(proche), _png(base, niveau=0)]
    assert octets[0] == octets[1] and len({*octets}) == 3
    fichier = _ecrire(chemin, [[(_sphere(0.2, (i, 0.2, 0), 6, 10)) for i in range(4)]], texture=False)
    gltf, binaire = animation_gltf._lire(fichier)
    binaire = bytearray(binaire)
    gltf["images"], gltf["textures"], gltf["materials"] = [], [], []
    for i, o in enumerate(octets):
        while len(binaire) % 4:
            binaire.append(0)
        gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(o)})
        binaire.extend(o)
        gltf["images"].append({"bufferView": len(gltf["bufferViews"]) - 1, "mimeType": "image/png"})
        gltf["textures"].append({"source": i})
        gltf["materials"].append({"name": "matiere_%d" % i,
                                  "pbrMetallicRoughness": {"baseColorTexture": {"index": i}}})
        gltf["meshes"][0]["primitives"][i]["material"] = i
    animation_gltf._ecrire(fichier, gltf, binaire)
    return fichier, octets


def _pixels_de_la_matiere(chemin, i_materiau):
    gltf, binaire = glb_lecture.lire(chemin)
    texture = gltf["textures"][gltf["materials"][i_materiau]["pbrMetallicRoughness"]["baseColorTexture"]["index"]]
    vue = gltf["bufferViews"][gltf["images"][texture["source"]]["bufferView"]]
    octets = bytes(binaire[vue["byteOffset"]:vue["byteOffset"] + vue["byteLength"]])
    return np.asarray(Image.open(io.BytesIO(octets)).convert("RGB")), octets


def test_I_une_image_identique_est_ecrite_une_fois_les_presque_identiques_restent_distinctes_et_le_fichier_est_valide(
        tmp_path):
    import trimesh

    from monde import export_gltf

    fichier, octets = _quatre_matieres(tmp_path / "quatre.glb")
    avant = [_pixels_de_la_matiere(fichier, i)[0] for i in range(4)]
    gltf0, binaire0 = glb_lecture.lire(fichier)
    positions_avant = [glb_lecture.accesseur(gltf0, binaire0, p["attributes"]["POSITION"])
                       for p in gltf0["meshes"][0]["primitives"]]
    copies_avant = instrument_fichier.mesurer(fichier)["poids_mort"]["images_en_double"]["copies_en_trop"]
    r = export_gltf._une_image_une_fois(fichier)
    gltf, binaire = glb_lecture.lire(fichier)
    apres = [_pixels_de_la_matiere(fichier, i) for i in range(4)]
    copies_apres = instrument_fichier.mesurer(fichier)["poids_mort"]["images_en_double"]["copies_en_trop"]
    scene = trimesh.load(str(fichier), force="scene")
    _preuve("I_quatre_matieres.json", {"rapport": r, "images_avant": len(octets), "images_apres": len(gltf["images"]),
                                       "copies_en_trop_avant": copies_avant, "copies_en_trop_apres": copies_apres,
                                       "geometries_relues": len(scene.geometry)})
    assert copies_avant == 1 and copies_apres == 0 and r["modifie"] is True
    assert len(gltf["images"]) == 3                                   # A=B réunies ; C (un pixel) et D (autre octets) gardées
    textures = [gltf["materials"][i]["pbrMetallicRoughness"]["baseColorTexture"]["index"] for i in range(4)]
    sources = [gltf["textures"][t]["source"] for t in textures]
    assert sources[0] == sources[1] and len({sources[0], sources[2], sources[3]}) == 3
    for i in range(4):                                                # chaque matière affiche exactement ses pixels
        assert np.array_equal(apres[i][0], avant[i]), "la matière %d n'affiche plus ses pixels" % i
    assert not np.array_equal(apres[0][0], apres[2][0])               # l'image presque identique n'a pas été confondue
    assert apres[2][1] == octets[2] and apres[3][1] == octets[3]      # octets des images gardées inchangés
    assert len(scene.geometry) == 4
    positions_apres = [glb_lecture.accesseur(gltf, binaire, p["attributes"]["POSITION"])
                       for p in gltf["meshes"][0]["primitives"]]
    for a, b in zip(positions_avant, positions_apres):
        assert np.array_equal(a, b)


def test_I_bis_une_image_partagee_entre_deux_usages_de_texture_reste_valide_apres_la_fusion(tmp_path):
    """La même image sert de couleur de base à une matière et de carte de relief à une autre (octets identiques, deux
    images dans le fichier) : la fusion garde chacun des deux usages, avec son échantillonneur."""
    from monde import export_gltf

    fichier, _ = _quatre_matieres(tmp_path / "usages.glb")
    gltf, binaire = animation_gltf._lire(fichier)
    gltf["samplers"] = [{"wrapS": 33071, "wrapT": 33071}, {"wrapS": 10497, "wrapT": 10497}]
    gltf["textures"][1]["sampler"] = 1
    gltf["materials"][1]["normalTexture"] = {"index": 1}
    animation_gltf._ecrire(fichier, gltf, binaire)
    export_gltf._une_image_une_fois(fichier)
    lu, _ = glb_lecture.lire(fichier)
    m1 = lu["materials"][1]
    t_couleur, t_relief = m1["pbrMetallicRoughness"]["baseColorTexture"]["index"], m1["normalTexture"]["index"]
    assert t_couleur == t_relief == 1 and lu["textures"][1].get("sampler") == 1       # l'échantillonneur de l'usage reste
    assert lu["textures"][0].get("sampler") is None                                    # celui de la matière A aussi
    assert lu["textures"][0]["source"] == lu["textures"][1]["source"]                  # une seule image pour les deux


# ── S : la scène en mètres par le facteur du socle ─────────────────────────────────────────────────────────────

def test_S_la_scene_prend_le_facteur_du_socle_meme_quand_le_socle_n_est_pas_a_l_unite_et_qu_un_objet_le_depasse(
        tmp_path):
    import scene_orchestrator as so

    socle = _ecrire(tmp_path / "socle.glb", [[_sphere(0.82375, (0.0, 0.82375, 0.0), 12, 24)]], texture=False)
    objet = _sphere(0.25, (0.3, 1.8975, 0.0), 8, 16)                    # posé au sommet du socle
    scene = _ecrire(tmp_path / "scene.glb", [[_sphere(0.82375, (0.0, 0.82375, 0.0), 12, 24)], [objet]], texture=False)
    hauteur_socle, hauteur_scene = (float(echelle_reelle.etendue(f)[1]) for f in (socle, scene))
    assert hauteur_socle == pytest.approx(1.6475, rel=1e-4) and hauteur_scene == pytest.approx(2.1475, rel=1e-4)
    largeur_avant = float(echelle_reelle.etendue(scene)[0])
    r = so.mettre_la_scene_en_metres(scene, str(socle), 0.194)
    apres = echelle_reelle.etendue(scene)
    _preuve("S_scene_en_metres.json", {"rapport": r, "etendue_apres_m": apres.tolist(),
                                       "hauteur_attendue_m": 2.1475 * 0.194 / 1.6475})
    assert r["modifie"] is True and r["facteur"] == pytest.approx(0.194 / 1.6475, rel=1e-4)
    assert float(apres[1]) == pytest.approx(2.1475 * 0.194 / 1.6475, rel=1e-3)         # le socle à 0,194 m, l'objet avec
    assert float(apres[0]) == pytest.approx(largeur_avant * 0.194 / 1.6475, rel=1e-3)     # un facteur uniforme


def test_S_bis_les_tailles_de_la_paire_ne_devinent_rien_quand_une_entite_n_a_rien_lu(tmp_path, monkeypatch):
    import scene_orchestrator as so

    verre = _ecrire(tmp_path / "verre.glb", [[_sphere(0.5, (0, 0.5, 0), 12, 24)]], texture=False)
    rondelle = _ecrire(tmp_path / "rondelle.glb", [[_sphere(0.5, (0, 0.5, 0), 12, 24)]], texture=False)
    monkeypatch.setattr(so, "real_heights", lambda a, c: {"actor_m": 0.18, "target_m": None})     # réponse à moitié
    acteur = {"role": "verre", "desc": "un verre", "glb": str(verre),
              "taille_lue": {"cote_m": None, "taille_usuelle_m": {"axe": "hauteur", "min": 0.15, "max": 0.25}}}
    cible_sans_lecture = {"role": "rondelle", "desc": "une rondelle", "glb": str(rondelle), "taille_lue": None}
    t = so._tailles_de_la_paire(acteur, cible_sans_lecture, "une rondelle")
    assert t["actor_m"] is None and t["target_m"] is None and t["source"] is None and t["motif"]
    # une cote dite sur deux axes n'est pas lue au hasard : aucune hauteur n'est inventée
    assert so.hauteur_reelle_lue(str(verre), {"cote_m": {"hauteur": 0.2, "largeur": 0.1}, "taille_usuelle_m": None}) is None
    # cote dite sur UN axe : elle prime sur la fourchette usuelle
    assert so.hauteur_reelle_lue(str(verre), {"cote_m": {"hauteur": 0.2}, "taille_usuelle_m": {
        "axe": "hauteur", "min": 0.5, "max": 0.9}}) == pytest.approx(0.2, rel=1e-3)


# ── A : l'avancement du moteur de styles ───────────────────────────────────────────────────────────────────────

def _coeur_faux(emissions):
    def coeur(prompt, rid, **o):
        emissions(prompt, rid)
        return {"ok": False, "error": "faux cœur", "audit_trail": []}
    return coeur


def test_A_apres_une_panne_du_coeur_l_avancement_repart_sur_la_sortie_d_erreur(tmp_path, monkeypatch, capsys):
    import universal_style_engine

    def coeur(prompt, rid, **o):
        universal_style_engine.dire_avancement("PROGRESS:style:avant la panne")
        raise RuntimeError("panne du cœur")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", coeur)
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    with pytest.raises(RuntimeError):
        pipeline.run_pipeline("un objet", "run_tour2_panne", output_dir=tmp_path / "w")
    universal_style_engine.dire_avancement("PROGRESS:style:apres la panne")
    sortie = capsys.readouterr()
    assert "avant la panne" in sortie.out and "apres la panne" not in sortie.out
    assert "apres la panne" in sortie.err


def test_A_bis_un_coeur_imbrique_rend_l_emetteur_du_coeur_exterieur(tmp_path, monkeypatch, capsys):
    """L'orchestrateur de scène appelle le pipeline pour chaque entité, depuis le cœur d'un pipeline : la ligne émise
    APRÈS le retour du pipeline interne part encore sur la sortie standard, et celle d'après le pipeline sur l'erreur."""
    import universal_style_engine as moteur

    appels = []

    def coeur(prompt, rid, **o):
        appels.append(rid)
        moteur.dire_avancement("PROGRESS:style:exterieur avant")
        if len(appels) == 1:
            pipeline.run_pipeline("entité", "run_tour2_interne", output_dir=tmp_path / "interne")
        moteur.dire_avancement("PROGRESS:style:exterieur apres l'interne")
        return {"ok": False, "error": "faux cœur", "audit_trail": []}
    monkeypatch.setattr(pipeline, "_run_pipeline_core", coeur)
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    pipeline.run_pipeline("une scène", "run_tour2_externe", output_dir=tmp_path / "externe")
    moteur.dire_avancement("PROGRESS:style:hors du pipeline")
    sortie = capsys.readouterr()
    assert appels == ["run_tour2_externe", "run_tour2_interne"]
    for ligne in ("exterieur avant", "exterieur apres l'interne"):
        assert ligne in sortie.out and ligne not in sortie.err, ligne
    assert "hors du pipeline" in sortie.err and "hors du pipeline" not in sortie.out


@pytest.mark.xfail(strict=True, reason="LIMITE CONNUE (carnet : « l'émetteur d'avancement est une contextvar ») : une "
                   "ligne émise depuis un fil neuf du cœur ne suit pas l'émetteur et repart sur la sortie d'erreur")
def test_A_ter_une_ligne_emise_depuis_un_fil_du_coeur_va_sur_la_sortie_standard(tmp_path, monkeypatch, capsys):
    import universal_style_engine as moteur

    def coeur(prompt, rid, **o):
        fil = threading.Thread(target=lambda: moteur.dire_avancement("PROGRESS:style:depuis un fil"))
        fil.start()
        fil.join()
        return {"ok": False, "error": "faux cœur", "audit_trail": []}
    monkeypatch.setattr(pipeline, "_run_pipeline_core", coeur)
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    pipeline.run_pipeline("un objet", "run_tour2_fil", output_dir=tmp_path / "w")
    sortie = capsys.readouterr()
    assert "depuis un fil" in sortie.out


# ── F : rattacher ne déplace pas une pièce posée exprès à distance ─────────────────────────────────────────────

CORPS = _sphere(1.0, (0.0, 0.0, 0.0), 14, 24)


def _positions(chemin):
    gltf, binaire = glb_lecture.lire(chemin)
    return glb_lecture.accesseur(gltf, binaire, gltf["meshes"][0]["primitives"][0]["attributes"]["POSITION"])


@pytest.mark.parametrize("nom,piece", [
    ("aureole_a_quatre_pour_cent", _sphere(0.25, (0.0, 1.0 + 0.12 + 0.25, 0.0), 8, 12)),   # 12 cm de vide
    ("perle_a_deux_pour_cent", _sphere(0.02, (0.0, 1.0 + 0.045 + 0.02, 0.0), 6, 10)),    # écart > quart de sa propre taille
    ("grosse_piece_lointaine", _sphere(0.5, (0.0, 1.0 + 0.3 + 0.5, 0.0), 8, 12)),        # 10 % de la diagonale
])
def test_F_bis_une_piece_posee_a_distance_n_est_pas_deplacee(tmp_path, nom, piece):
    source = _ecrire(tmp_path / "sujet.glb", [[_fusion(CORPS, piece)]], texture=False)
    octets = source.read_bytes()
    avant = solidite.mesurer(source)["morceaux"]
    r = fragments_flottants.rattacher(source)
    _preuve("F_bis_%s.json" % nom, {"rapport": r, "avant": avant})
    assert avant["flottants"] == 1
    assert r["modifie"] is False and all(g.get("rattachee") is False for g in r["grappes"]), r
    assert source.read_bytes() == octets


def test_F_ter_dans_un_meme_fichier_la_pieces_proche_est_rattachee_et_la_lointaine_ne_bouge_pas(tmp_path):
    levier = _sphere(0.08, (0.0, 1.0 + 0.025 + 0.08, 0.0), 8, 12)       # détachée de peu (2,5 cm) : rattachée
    eclat = _sphere(0.04, (0.0, 1.9, 0.0), 6, 10)                        # posée exprès plus loin : intacte
    source = _ecrire(tmp_path / "deux.glb", [[_fusion(CORPS, levier, eclat)]], texture=False)
    avant_p = _positions(source)
    n_corps, n_levier = len(CORPS[0]), len(levier[0])
    assert solidite.mesurer(source)["morceaux"]["flottants"] == 2
    r = fragments_flottants.rattacher(source, tmp_path / "apres.glb")
    delta = _positions(tmp_path / "apres.glb") - avant_p
    apres = solidite.mesurer(tmp_path / "apres.glb")["morceaux"]
    _preuve("F_ter_proche_et_lointaine.json", {"rapport": r, "apres": apres})
    assert r["modifie"] is True and r["grappes_rattachees"] == 1
    assert np.allclose(delta[:n_corps], 0.0) and np.allclose(delta[n_corps + n_levier:], 0.0)
    assert float(np.linalg.norm(delta[n_corps])) > 0.0 and apres["flottants"] == 1
