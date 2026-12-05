"""Raffinage de forme par UltraShape-1.0, derrière TRELLIS.2 : adaptateur du pipeline.

UltraShape-1.0 (Jia et al. 2025, arXiv:2512.21185) reprend un maillage grossier et l'image de référence détourée,
encode la surface en jetons localisés par voxels et régénère la géométrie fine par diffusion (DiT à mélange
d'experts), puis extrait la surface à une grille de 1024³. Le moteur tourne dans un environnement à part
(`~/.local/share/auroraia/envs/ultrashape`) par `ultrashape_moteur.py` ; ce module ne charge ni torch ni le
modèle : il prépare la commande, la lance, relit le rapport du moteur et rend un CANDIDAT.

Il ne remplace jamais un livrable : l'adoption d'un candidat appartient au juge mesuré (`juge_3d`), sur les mêmes
exigences que le maillage d'origine. Toute impossibilité (code, environnement, poids, image sans silhouette, délai,
moteur en échec) est rendue avec son motif, jamais tue.

Licence : le dépôt porte la TENCENT HUNYUAN 3D 2.1 COMMUNITY LICENSE (territoire hors UE) ; usage strictement
personnel, décision de Juan du 28/11/2026 (`audit/3d_2026-11-28/modeles_candidats.json`).
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

SCHEMA = "aurora.raffinage-ultrashape.v1"
BASE = Path.home() / ".local" / "share" / "auroraia"
RACINE = Path(os.environ.get("AURORA_ULTRASHAPE_ROOT", str(BASE / "external" / "UltraShape-1.0"))).expanduser()
PYTHON = Path(os.environ.get("AURORA_ULTRASHAPE_PYTHON", str(BASE / "envs" / "ultrashape" / "bin" / "python"))
              ).expanduser()
MOTEUR = Path(__file__).resolve().parent / "ultrashape_moteur.py"
DEPOT_POIDS = "infinith/UltraShape"
FICHIER_POIDS = "ultrashape_v1.pt"
DELAI_S = 3000.0      # mesuré le 05/12/2026 sur la RTX 5070 Ti : voir application/output/3d/juge/ultrashape/


def point_de_controle() -> Path | None:
    """Poids locaux seulement (aucun téléchargement) : variable d'environnement, puis cache du Hub."""
    env = os.environ.get("AURORA_ULTRASHAPE_CHECKPOINT", "").strip()
    if env:
        return Path(env).expanduser() if Path(env).expanduser().is_file() else None
    cache = Path(os.environ.get("HF_HUB_CACHE", str(Path.home() / ".cache" / "huggingface" / "hub")))
    instantanes = sorted((cache / ("models--" + DEPOT_POIDS.replace("/", "--")) / "snapshots").glob(
        "*/" + FICHIER_POIDS))
    return instantanes[-1] if instantanes else None


def disponibilite() -> dict[str, Any]:
    """Ce qui manque pour lancer le moteur (vide : tout est là)."""
    manques = []
    if not (RACINE / "ultrashape").is_dir():
        manques.append("code UltraShape-1.0 absent (%s)" % RACINE)
    if not (RACINE / "configs" / "infer_dit_refine.yaml").is_file():
        manques.append("configuration infer_dit_refine.yaml absente")
    if not PYTHON.is_file():
        manques.append("environnement à part absent (%s)" % PYTHON)
    if point_de_controle() is None:
        manques.append("poids %s/%s absents du cache local" % (DEPOT_POIDS, FICHIER_POIDS))
    return {"pret": not manques, "manques": manques}


def _image_detouree(image: Path) -> bool:
    from PIL import Image

    with Image.open(image) as im:
        return im.mode == "RGBA" and im.getchannel("A").getextrema()[0] < 255


def raffiner(maillage: str | Path, image: str | Path, dossier: str | Path, *, pas: int = 50,
             latents: int = 32768, octree: int = 1024, graine: int = 42, delai_s: float = DELAI_S,
             lanceur: Callable[..., subprocess.CompletedProcess] | None = None) -> dict[str, Any]:
    """Lance le moteur sur (`maillage`, `image`) ; écrit `dossier/raffine.glb`, `moteur.json` et `moteur.log`.

    Rend {"ok", "candidat", "moteur", "motif", "duree_s"}. `lanceur` remplace `subprocess.run` (tests)."""
    debut = time.monotonic()
    maillage, image, dossier = Path(maillage), Path(image), Path(dossier)
    rapport: dict[str, Any] = {"schema": SCHEMA, "ok": False, "candidat": None,
                               "entree": {"maillage": str(maillage), "image": str(image)}}
    etat = disponibilite()
    if not etat["pret"]:
        rapport["motif"] = "UltraShape indisponible : " + " ; ".join(etat["manques"])
        return rapport
    if not maillage.is_file() or not image.is_file():
        rapport["motif"] = "maillage ou image introuvable"
        return rapport
    if not _image_detouree(image):
        rapport["motif"] = "image sans silhouette (canal alpha) : UltraShape exige une référence détourée"
        return rapport
    dossier.mkdir(parents=True, exist_ok=True)
    candidat, json_moteur = dossier / "raffine.glb", dossier / "moteur.json"
    for ancien in (candidat, json_moteur):
        ancien.unlink(missing_ok=True)
    commande = [str(PYTHON), "-u", str(MOTEUR), "--racine", str(RACINE),
                "--config", str(RACINE / "configs" / "infer_dit_refine.yaml"), "--ckpt", str(point_de_controle()),
                "--image", str(image.resolve()), "--mesh", str(maillage.resolve()), "--sortie", str(candidat),
                "--rapport", str(json_moteur), "--steps", str(pas), "--num-latents", str(latents),
                "--octree-res", str(octree), "--seed", str(graine)]
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONNOUSERSITE": "1"}
    lancer = lanceur or subprocess.run
    with (dossier / "moteur.log").open("w", encoding="utf-8") as journal:
        try:
            fin = lancer(commande, cwd=str(RACINE), env=env, stdout=journal, stderr=subprocess.STDOUT,
                         timeout=delai_s, check=False)
        except subprocess.TimeoutExpired:
            rapport.update({"motif": "UltraShape hors délai (%.0f s)" % delai_s,
                            "duree_s": round(time.monotonic() - debut, 1)})
            return rapport
    moteur = json.loads(json_moteur.read_text(encoding="utf-8")) if json_moteur.is_file() else None
    rapport["moteur"] = moteur
    rapport["duree_s"] = round(time.monotonic() - debut, 1)
    if fin.returncode != 0 or not (moteur or {}).get("ok") or not candidat.is_file() or candidat.stat().st_size == 0:
        rapport["motif"] = "moteur en échec (code %s) : %s" % (fin.returncode, (moteur or {}).get(
            "motif", "aucun rapport du moteur"))
        return rapport
    rapport.update({"ok": True, "candidat": str(candidat)})
    return rapport


def materiau_sans_texture(chemin: str | Path):
    """Le matériau du maillage remplacé, pour que le raffiné se présente au juge comme lui : un raffineur rend une
    géométrie nue, que l'instrument de fidélité refuse à juste titre de mesurer (couleur de base inconnue, mesuré
    le 05/12/2026 sur le personnage). Seuls les facteurs se transportent (le raffiné n'a pas de coordonnées UV) :
    un matériau texturé rend `None`, et le refus du juge reste alors la réponse honnête."""
    import pygltflib
    import trimesh

    g = pygltflib.GLTF2().load(str(chemin))
    if not g.materials:
        return None
    m = g.materials[0]
    pbr = m.pbrMetallicRoughness
    if pbr is None or pbr.baseColorTexture is not None or pbr.metallicRoughnessTexture is not None:
        return None
    return trimesh.visual.material.PBRMaterial(
        name=m.name, baseColorFactor=pbr.baseColorFactor, metallicFactor=pbr.metallicFactor,
        roughnessFactor=pbr.roughnessFactor, emissiveFactor=m.emissiveFactor, alphaMode=m.alphaMode,
        doubleSided=m.doubleSided)


def _avec_materiau(maillage, materiau):
    import trimesh

    if materiau is not None:
        maillage.visual = trimesh.visual.TextureVisuals(material=materiau)
    return maillage


def ramener_au_budget(source: str | Path, faces_cible: int, sortie: str | Path, *, materiau=None) -> dict[str, Any]:
    """Le maillage raffiné décimé au nombre de faces du maillage qu'il remplace : un raffineur rend des millions de
    faces (13,7 M sur le fauteuil, 05/12/2026) que la livraison ramène de toute façon au budget de l'export. La
    comparaison avant → après se fait donc à budget égal, par la même décimation quadrique que le nettoyage du
    pipeline (`mesh_sanitize._soft_clean` : normales et bords préservés), sans rien retirer d'autre."""
    import pymeshlab
    import trimesh

    m = trimesh.load(str(source), force="mesh", process=False)
    avant = int(len(m.faces))
    if avant <= faces_cible:
        _avec_materiau(m, materiau).export(str(sortie))
        return {"ok": True, "faces_avant": avant, "faces_apres": avant, "decime": False}
    ms = pymeshlab.MeshSet()
    ms.add_mesh(pymeshlab.Mesh(vertex_matrix=m.vertices.astype("float64"), face_matrix=m.faces.astype("int32")))
    del m
    ms.meshing_decimation_quadric_edge_collapse(targetfacenum=int(faces_cible), preservenormal=True,
                                                planarquadric=True, preserveboundary=True, boundaryweight=2.0,
                                                qualitythr=0.3)
    c = ms.current_mesh()
    r = trimesh.Trimesh(c.vertex_matrix(), c.face_matrix(), process=False)
    _avec_materiau(r, materiau).export(str(sortie))
    return {"ok": True, "faces_avant": avant, "faces_apres": int(len(r.faces)), "decime": True}


def _controles(verdict_fichier: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Tous les contrôles d'un verdict de fichier, par clé (la même clé peut servir plusieurs exigences)."""
    sortie: dict[str, dict[str, Any]] = {}
    for bloc in verdict_fichier.get("exigences", {}).values():
        for c in bloc.get("controles", []):
            sortie.setdefault(c["cle"], c)
    return sortie


def comparer(avant: dict[str, Any], apres: dict[str, Any], *, instruments_decisifs: tuple[str, ...] = ("verite",),
             ) -> dict[str, Any]:
    """Décision d'adoption d'un candidat d'après les verdicts du juge sur l'original et sur le candidat.

    Adopté seulement si (1) aucune exigence tenue par l'original n'est perdue, (2) aucun contrôle tenu ne devient
    non tenu, (3) aucune mesure des instruments décisifs ne recule et au moins une progresse strictement.
    Une mesure décisive absente d'un côté interdit l'adoption : on n'adopte pas sur ce qu'on n'a pas mesuré."""
    ca, cp = _controles(avant), _controles(apres)
    lignes, raisons = [], []
    progres = False
    for cle in sorted(set(ca) | set(cp)):
        a, p = ca.get(cle, {}), cp.get(cle, {})
        ma, mp, sens = a.get("mesure"), p.get("mesure"), a.get("sens") or p.get("sens")
        evolution = None
        if isinstance(ma, (int, float)) and isinstance(mp, (int, float)) and sens in ("min", "max"):
            evolution = "progres" if (mp > ma if sens == "min" else mp < ma) else (
                "egal" if mp == ma else "recul")
        lignes.append({"cle": cle, "sens": sens, "avant": ma, "apres": mp, "statut_avant": a.get("statut"),
                       "statut_apres": p.get("statut"), "evolution": evolution})
        if a.get("statut") == "tenu" and p.get("statut") != "tenu":
            raisons.append("%s : tenu avant, %s après" % (cle, p.get("statut", "absent")))
        if (a.get("instrument") or p.get("instrument")) in instruments_decisifs:
            if evolution is None:
                raisons.append("%s : mesure décisive absente ou non comparable" % cle)
            elif evolution == "recul":
                raisons.append("%s : recule (%s → %s)" % (cle, ma, mp))
            elif evolution == "progres":
                progres = True
    ea = {e: b["statut"] for e, b in avant.get("exigences", {}).items()}
    ep = {e: b["statut"] for e, b in apres.get("exigences", {}).items()}
    for e, s in ea.items():
        if s == "tenue" and ep.get(e) != "tenue":
            raisons.append("exigence %s : tenue avant, %s après" % (e, ep.get(e, "absente")))
    if not progres:
        raisons.append("aucune mesure décisive ne progresse")
    return {"adopte": not raisons, "raisons": raisons, "controles": lignes,
            "exigences": {"avant": ea, "apres": ep}, "verdicts": {"avant": avant.get("verdict"),
                                                                   "apres": apres.get("verdict")}}


def instruments_decisifs(contexte: dict[str, Any]) -> tuple[str, ...]:
    """La mesure qui décide : la vérité terrain quand la demande la fournit, sinon la fidélité à la référence."""
    return ("verite",) if contexte.get("verite") else ("fidelite",)


def epreuve(original: str | Path, candidat: str | Path, exigences: list[str], contexte: dict[str, Any],
            dossier: str | Path, decisifs: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Juge l'original et le candidat sur les mêmes exigences, le même contexte et le même état des seuils (lu une
    fois, jamais écrit : le cliquet n'apprend que des livraisons acceptées), écrit `epreuve.json` et rend la
    décision de `comparer`."""
    from juge_3d import seuils, verdict

    etat = seuils.lire()
    avant = verdict.juger(original, list(exigences), contexte=dict(contexte), etat_seuils=etat)
    apres = verdict.juger(candidat, list(exigences), contexte=dict(contexte), etat_seuils=etat)
    decisifs = decisifs or instruments_decisifs(contexte)
    decision = comparer(avant, apres, instruments_decisifs=decisifs)
    rapport = {"schema": "aurora.epreuve-ultrashape.v1", "original": str(original), "candidat": str(candidat),
               "exigences": list(exigences), "contexte": contexte, "instruments_decisifs": list(decisifs), **decision,
               "verdict_complet": {"avant": avant, "apres": apres}}
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "epreuve.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1, default=str),
                                         encoding="utf-8")
    return rapport
