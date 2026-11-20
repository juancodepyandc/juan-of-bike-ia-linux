#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""volume_multivues — reconstruit un volume fermé à partir de la face et des vues que la face ne montre pas.

Une image seule ne dit rien de l'arrière d'un sujet. Devant un cadrage coupé (buste, gros plan), le générateur
mono-vue extrude la photo : il rend une feuille emboutie, fermée mais sans volume, que `juge_3d.solidite` mesure
comme une `coque` (essai du 20/11/2026 : épaisseur 0,36 % de la largeur, dos corrélé à la face à +0,97).
Changer la graine ne change rien, puisque l'information manque dans l'entrée.

Cette voie apporte l'information manquante puis la donne à un moteur ENTRAÎNÉ sur plusieurs vues étiquetées :

  1. vues     — la face est celle de la référence, pixels inchangés ; gauche, dos et droite sont les photos
                fournies par l'utilisateur quand il y en a, sinon des vues dérivées cohérentes (MV-Adapter),
                au cadrage réel de la référence, puis détourées ;
  2. forme    — Hunyuan3D-2mv, conditionné par les quatre vues nommées (face, gauche, dos, droite) ;
  3. toilette — les fragments séparés du corps par du vide sont retirés, le maillage est allégé ;
  4. aplomb   — la caméra de la référence est retrouvée par silhouette et le modèle remis face à +Z, verticale
                +Y, sans supposer la convention d'axes du moteur ;
  5. matière  — le peintre de TRELLIS.2 texture ce maillage d'après la référence (PBR, 4096 px) ;
  6. mesure   — `juge_3d.solidite` sur le fichier écrit : la voie n'annonce un succès que pour un `volume`.

Mesuré sur le même essai : volume, 0 bord libre, épaisseur 39 % de la largeur, une seule pièce, forme en 108 s
à 6,4 Go de VRAM, matière en 115 s à 7,0 Go. Les modèles sont chargés l'un après l'autre.

Limites connues : le dos est inventé (plausible, non fidèle) tant que l'utilisateur ne fournit pas ses propres
vues ; la géométrie sort plus lisse que celle du générateur mono-vue en 1536 ; la face n'est pas encore
reprojetée depuis les pixels de la photo.

Usage :
    python volume_multivues.py --face REFERENCE.png --sortie MODELE.glb
        [--vue gauche=G.png] [--vue dos=D.png] [--vue droite=R.png]
        [--cadrage entier|buste|tete] [--photo-reelle] [--graine 1] [--faces 650000]
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

_ICI = Path(__file__).resolve().parent
for _chemin in (str(_ICI), str(_ICI / "aurora_hunyuan")):
    if _chemin not in sys.path:
        sys.path.insert(0, _chemin)

SCHEMA = "aurora.volume-multivues.v1"
MARQUE = "AURORA_VOLUME_RESULT:"

# Étiquettes du moteur de forme pour chaque vue. Sa convention, lue sur ses propres exemples : « left » est
# le profil dont le nez pointe vers la gauche de l'image.
VERS_MOTEUR = {"face": "front", "gauche": "left", "dos": "back", "droite": "right"}
# Vues dérivées : rang dans la planche du générateur (azimuts 0, 45, 90, 180, 270, 315) -> étiquette. Le
# rang 2 montre le sujet le nez vers la gauche de l'image : c'est la vue « gauche » du moteur de forme.
RANG_DERIVE = {"gauche": 2, "dos": 3, "droite": 4}
ESSAIS_MATIERE = ((1024, 4096), (1024, 2048), (512, 2048))   # (résolution des voxels, côté de la texture)
MARGE_D_APLOMB = 0.03   # écart de recouvrement sous lequel la pose retrouvée n'est pas assez sûre pour tourner


def _liberer_le_gpu() -> None:
    gc.collect()
    try:
        import torch

        torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001 - sans GPU il n'y a rien à libérer
        pass


def detourer(image):
    """Image RGBA dont l'alpha délimite le sujet. Une image déjà détourée est rendue telle quelle."""
    from PIL import Image

    if not isinstance(image, Image.Image):
        image = Image.open(image)
    if image.mode == "RGBA" and image.getextrema()[3][0] < 250:
        return image
    import photo_rectifier

    rgba, _ = photo_rectifier.detourer_sujet_intelligent(image.convert("RGB"), use_frontier_instance=False)
    return rgba.convert("RGBA")


def completer_les_vues(face: Path, dossier: Path, radical: str, *, fournies: dict[str, Path] | None = None,
                       cadrage: str = "", photo_reelle: bool = False, graine: int = 42) -> dict[str, Any]:
    """Les quatre vues nommées, détourées et écrites dans `dossier`. Rend chemins et provenance de chacune."""
    fournies = {k: Path(v) for k, v in (fournies or {}).items()}
    inconnues = sorted(set(fournies) - set(RANG_DERIVE))
    if inconnues:
        return {"ok": False, "erreur": "vue inconnue : %s (attendu : gauche, dos, droite)" % ", ".join(inconnues)}
    dossier.mkdir(parents=True, exist_ok=True)
    provenance = {"face": "référence"}
    sources: dict[str, Path] = {"face": Path(face)}
    for nom, chemin in fournies.items():
        if not chemin.is_file():
            return {"ok": False, "erreur": "vue fournie introuvable : %s" % chemin}
        sources[nom] = chemin
        provenance[nom] = "fournie"
    manquantes = [nom for nom in RANG_DERIVE if nom not in sources]
    if manquantes:
        import mvadapter_multiview

        derive = mvadapter_multiview.generate(str(face), str(dossier), radical + "_derivee", seed=graine,
                                              pick=[RANG_DERIVE[nom] for nom in manquantes],
                                              cadrage=cadrage, photo_reelle=photo_reelle)
        if not derive.get("ok"):
            return {"ok": False, "erreur": "vues dérivées impossibles : %s" % derive.get("error")}
        if len(derive["views"]) != len(manquantes):
            return {"ok": False, "erreur": "vues dérivées incomplètes : %d sur %d" % (len(derive["views"]), len(manquantes))}
        for nom, chemin in zip(manquantes, derive["views"]):
            sources[nom] = Path(chemin)
            provenance[nom] = "dérivée"
    vues: dict[str, str] = {}
    for nom, chemin in sources.items():
        sortie = dossier / ("%s_vue_%s.png" % (radical, nom))
        detourer(chemin).save(sortie)
        vues[nom] = str(sortie)
    return {"ok": True, "vues": vues, "provenance": provenance}


def reconstruire_forme(vues: dict[str, str], *, octree: int = 512, pas: int = 50, graine: int = 1):
    """Maillage (trimesh) du moteur multi-vues, conditionné par les vues nommées."""
    import torch
    from PIL import Image
    from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline

    images = {VERS_MOTEUR[nom]: Image.open(chemin).convert("RGBA") for nom, chemin in vues.items()}
    moteur = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
        "tencent/Hunyuan3D-2mv", subfolder="hunyuan3d-dit-v2-mv", variant="fp16")
    try:
        torch.cuda.reset_peak_memory_stats()
        maillage = moteur(image=images, num_inference_steps=pas, octree_resolution=octree, num_chunks=20000,
                          generator=torch.manual_seed(graine), output_type="trimesh")[0]
        pic = torch.cuda.max_memory_allocated() / 2 ** 30
    finally:
        del moteur
        _liberer_le_gpu()
    return maillage, {"octree": octree, "pas": pas, "faces": int(len(maillage.faces)), "pic_vram_go": round(pic, 2)}


def nettoyer_et_alleger(sommets: np.ndarray, faces: np.ndarray, cible_faces: int = 650_000):
    """Retire les fragments séparés du corps par du vide, puis allège. Rend (sommets, faces, rapport)."""
    from juge_3d import maillage as lecture
    from juge_3d import solidite

    brut = lecture.Maillage(np.asarray(sommets, dtype=np.float64), np.asarray(faces, dtype=np.int64),
                            np.zeros(len(faces), np.int64))
    soude = lecture.souder(brut)
    flottantes = solidite.faces_flottantes(soude)
    gardees = soude.faces[~flottantes]
    utilises, renumerote = np.unique(gardees, return_inverse=True)
    sommets, faces = soude.sommets[utilises], renumerote.reshape(-1, 3)
    rapport = {"faces_avant": int(len(soude.faces)), "faces_flottantes_retirees": int(flottantes.sum()),
               "allege": False}
    if len(faces) > cible_faces:
        import fast_simplification

        sommets, faces = fast_simplification.simplify(sommets.astype(np.float32), faces, target_count=int(cible_faces))
        sommets, faces = np.asarray(sommets, dtype=np.float64), np.asarray(faces, dtype=np.int64)
        rapport["allege"] = True
    rapport["faces_apres"] = int(len(faces))
    return sommets, faces, rapport


def remettre_d_aplomb(sommets: np.ndarray, faces: np.ndarray, masque_reference: np.ndarray):
    """Tourne le modèle pour que la caméra de la référence soit sur +Z, verticale +Y. Rend (sommets, rapport)."""
    from juge_3d import maillage as lecture
    from juge_3d import pose_reference

    pose = pose_reference.retrouver(lecture.Maillage(sommets, faces, np.zeros(len(faces), np.int64)),
                                    masque_reference, hauteurs_deg=(0.0,))
    rapport = {"pose": {k: pose.get(k) for k in ("mesurable", "verticale", "azimut_deg", "recouvrement", "marge")},
               "tourne": False}
    if not pose.get("mesurable"):
        rapport["motif"] = "pose non mesurable"
        return sommets, rapport
    deja = pose["verticale"] == "Y" and pose["azimut_deg"] == 0.0
    if deja:
        return sommets, rapport
    if pose["marge"] is not None and pose["marge"] < MARGE_D_APLOMB:
        rapport["motif"] = "silhouette trop symétrique pour décider (marge %.3f)" % pose["marge"]
        return sommets, rapport
    rotation = np.asarray(pose["rotation_vers_gltf"], dtype=np.float64)
    centre = 0.5 * (sommets.max(axis=0) + sommets.min(axis=0))
    rapport["tourne"] = True
    return (sommets - centre) @ rotation.T + centre, rapport


def texturer(sommets: np.ndarray, faces: np.ndarray, reference, *, graine: int = 1):
    """Peint le maillage d'après la référence. Rend (trimesh texturé, rapport) ; lève si aucun palier ne tient."""
    import torch
    import trimesh

    import aurora_trellis_wrapper  # noqa: F401 - configure l'environnement du moteur (chemins, attention, allocateur)
    from trellis2.pipelines import Trellis2TexturingPipeline

    peintre = Trellis2TexturingPipeline.from_pretrained("microsoft/TRELLIS.2-4B", config_file="texturing_pipeline.json")
    peintre.cuda()
    maillage = trimesh.Trimesh(sommets, faces, process=False)
    echecs = []
    try:
        for resolution, cote in ESSAIS_MATIERE:
            try:
                torch.cuda.reset_peak_memory_stats()
                sortie = peintre.run(maillage, reference, seed=graine, resolution=resolution, texture_size=cote)
                return sortie, {"resolution": resolution, "texture_px": cote,
                                "demande": {"resolution": ESSAIS_MATIERE[0][0], "texture_px": ESSAIS_MATIERE[0][1]},
                                "paliers_echoues": echecs,
                                "pic_vram_go": round(torch.cuda.max_memory_allocated() / 2 ** 30, 2)}
            except Exception as erreur:  # noqa: BLE001 - chaque palier échoué est rapporté, puis le suivant est tenté
                echecs.append({"resolution": resolution, "texture_px": cote,
                               "erreur": "%s: %s" % (type(erreur).__name__, str(erreur)[:300])})
                _liberer_le_gpu()
        raise RuntimeError("aucun palier de matière n'a tenu : %s" % json.dumps(echecs, ensure_ascii=False))
    finally:
        del peintre
        _liberer_le_gpu()


def reconstruire(face: str | Path, sortie: str | Path, *, vues: dict[str, Path] | None = None, cadrage: str = "",
                 photo_reelle: bool = False, graine: int = 1, cible_faces: int = 650_000, octree: int = 512,
                 pas: int = 50) -> dict[str, Any]:
    """Enchaîne les six étapes. Ne lève pas : rend {ok, forme, etapes, erreur?}. `ok` exige un volume mesuré."""
    from PIL import Image

    from juge_3d import solidite

    face, sortie = Path(face), Path(sortie)
    rapport: dict[str, Any] = {"schema": SCHEMA, "ok": False, "sortie": str(sortie), "etapes": {}}
    debut = time.monotonic()

    def chrono(nom: str, depuis: float, contenu: dict[str, Any]) -> None:
        rapport["etapes"][nom] = {**contenu, "duree_s": round(time.monotonic() - depuis, 1)}

    try:
        if not face.is_file():
            raise FileNotFoundError("référence introuvable : %s" % face)
        reference = detourer(face)
        t = time.monotonic()
        jeu = completer_les_vues(face, sortie.parent, sortie.stem, fournies=vues, cadrage=cadrage,
                                 photo_reelle=photo_reelle, graine=graine)
        chrono("vues", t, {k: v for k, v in jeu.items() if k != "ok"})
        if not jeu["ok"]:
            raise RuntimeError(jeu["erreur"])
        _liberer_le_gpu()

        t = time.monotonic()
        forme, info = reconstruire_forme(jeu["vues"], octree=octree, pas=pas, graine=graine)
        chrono("forme", t, info)

        t = time.monotonic()
        sommets, faces, info = nettoyer_et_alleger(np.asarray(forme.vertices), np.asarray(forme.faces), cible_faces)
        del forme
        chrono("toilette", t, info)

        t = time.monotonic()
        sommets, info = remettre_d_aplomb(sommets, faces, np.asarray(reference)[..., 3] > 127)
        chrono("aplomb", t, info)

        import trimesh

        nu = sortie.with_name(sortie.stem + "_forme.glb")
        nu.write_bytes(trimesh.Trimesh(sommets, faces, process=False).export(file_type="glb"))
        rapport["forme_seule"] = str(nu)

        t = time.monotonic()
        texture, info = texturer(sommets, faces, reference, graine=graine)
        texture.export(str(sortie))
        chrono("matiere", t, info)

        t = time.monotonic()
        mesure = solidite.mesurer(sortie)
        chrono("mesure", t, {"forme": mesure.get("forme"), "bords": mesure.get("bords"),
                             "morceaux": {k: v for k, v in (mesure.get("morceaux") or {}).items() if k != "secondaires"},
                             "interieur_visible": (mesure.get("interieur_visible") or {}).get("part"),
                             "epaisseur": {k: v for k, v in (mesure.get("epaisseur") or {}).items() if k != "axes"}})
        rapport["forme"] = mesure.get("forme")
        rapport["ok"] = mesure.get("forme") == "volume"
        if not rapport["ok"]:
            rapport["erreur"] = "le résultat mesuré n'est pas un volume : %s" % mesure.get("forme")
    except Exception as erreur:  # noqa: BLE001 - la voie rend toujours un rapport lisible au pipeline
        rapport["erreur"] = "%s: %s" % (type(erreur).__name__, str(erreur)[:600])
    rapport["duree_s"] = round(time.monotonic() - debut, 1)
    return rapport


def _lancer_par_defaut(commande: list[str], environnement: dict[str, str] | None):
    import subprocess

    return subprocess.run(commande, env=environnement, capture_output=True, text=True)


def assurer_le_volume(maillage: str | Path, reference: str | Path, *, etre_vivant: bool | None = None,
                      cadrage: str = "", photo_reelle: bool = False, vues_fournies: dict[str, Any] | None = None,
                      python: str | None = None, environnement: dict[str, str] | None = None,
                      lancer=None, dire=None, interroger=None) -> dict[str, Any]:
    """Mesure le maillage livré par la voie mono-vue et, s'il est mince sans raison, le reconstruit en volume.

    C'est la décision que prend le pipeline après chaque reconstruction, et elle tient ici en un seul endroit :
      - le fichier est un volume                           -> gardé tel quel ;
      - il est mince et le sujet l'est aussi (coque, plaque) -> gardé tel quel ;
      - il est mince sans que rien ne l'explique           -> reconstruit par plusieurs vues ; le fichier mince
        est conservé à côté sous `<nom>_monovue_<forme>.glb` et le volume prend sa place ;
      - la reconstruction échoue                           -> `ok` faux et le motif ; rien n'est remplacé.

    `lancer(commande, environnement)` exécute le sous-processus de reconstruction et rend un objet portant
    `stdout` et `stderr` (le pipeline y met son lanceur surveillé) ; `dire(message)` reçoit les étapes.
    """
    from juge_3d import attente, solidite

    maillage, reference = Path(maillage), Path(reference)
    dire = dire or (lambda message: None)
    mesure = solidite.mesurer(maillage)
    forme = mesure.get("forme")
    bilan: dict[str, Any] = {
        "ok": True, "action": "garde", "forme_mesuree": forme,
        "epaisseur": {k: v for k, v in (mesure.get("epaisseur") or {}).items() if k != "axes"},
        "bords": mesure.get("bords"), "flottants": (mesure.get("morceaux") or {}).get("flottants"),
        "attente": None}
    if forme not in ("coque", "plaque"):
        return bilan
    bilan["attente"] = attente.forme_attendue(etre_vivant=etre_vivant, reference=reference, interroger=interroger)
    if not attente.a_reconstruire_en_volume(forme, bilan["attente"]):
        return bilan
    dire("forme mesuree: %s (epaisseur %.2f %% de la largeur) — reconstruction du volume par plusieurs vues"
         % (forme, 100.0 * float(bilan["epaisseur"].get("epaisseur_sur_largeur") or 0.0)))
    sortie = maillage.with_name(maillage.stem + "_volume.glb")
    commande = [python or sys.executable, str(Path(__file__).resolve()), "--face", str(reference),
                "--sortie", str(sortie), "--cadrage", str(cadrage or "")]
    if photo_reelle:
        commande.append("--photo-reelle")
    for nom, chemin in (vues_fournies or {}).items():
        if chemin and Path(str(chemin)).is_file():
            commande += ["--vue", "%s=%s" % (nom, chemin)]
    processus = (lancer or _lancer_par_defaut)(commande, environnement)
    rapport: dict[str, Any] = {}
    for ligne in reversed((getattr(processus, "stdout", "") or "").splitlines()):
        if ligne.startswith(MARQUE):
            rapport = json.loads(ligne[len(MARQUE):])
            break
    bilan["reconstruction"] = {k: rapport.get(k) for k in ("ok", "forme", "erreur", "duree_s", "etapes")}
    if rapport.get("ok") and sortie.is_file():
        garde = maillage.with_name("%s_monovue_%s.glb" % (maillage.stem, forme))
        maillage.replace(garde)
        sortie.replace(maillage)
        bilan.update({"action": "reconstruit", "mono_vue_conservee": str(garde),
                      "faces": ((rapport.get("etapes") or {}).get("toilette") or {}).get("faces_apres")})
        provenance = (((rapport.get("etapes") or {}).get("vues") or {}).get("provenance") or {})
        dire("volume ferme reconstruit en %s s (vues: %s)"
             % (rapport.get("duree_s"), ", ".join("%s %s" % paire for paire in sorted(provenance.items()))))
        return bilan
    motif = rapport.get("erreur") or (getattr(processus, "stderr", "") or getattr(processus, "stdout", "")
                                      or "aucune sortie")[-400:]
    dire("reconstruction du volume impossible — %s" % str(motif)[:200])
    bilan.update({"ok": False, "action": "echec",
                  "erreur": "forme mesuree: %s, et reconstruction du volume impossible: %s" % (forme, motif)})
    return bilan


def _vues_de_la_ligne(valeurs: list[str]) -> dict[str, Path]:
    vues = {}
    for valeur in valeurs:
        nom, separateur, chemin = valeur.partition("=")
        if not separateur or not chemin:
            raise argparse.ArgumentTypeError("--vue attend NOM=FICHIER, reçu : %s" % valeur)
        vues[nom.strip().lower()] = Path(chemin)
    return vues


def main(arguments: list[str] | None = None) -> int:
    analyse = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    analyse.add_argument("--face", required=True)
    analyse.add_argument("--sortie", help="fichier du volume à écrire")
    analyse.add_argument("--assurer", help="maillage existant à mesurer et, s'il est mince sans raison, à remplacer")
    analyse.add_argument("--etre-vivant", action="store_true", help="avec --assurer : le sujet est un être vivant")
    analyse.add_argument("--vue", action="append", default=[], help="vue fournie : gauche=F, dos=F ou droite=F")
    analyse.add_argument("--cadrage", default="")
    analyse.add_argument("--photo-reelle", action="store_true")
    analyse.add_argument("--graine", type=int, default=1)
    analyse.add_argument("--faces", type=int, default=650_000)
    a = analyse.parse_args(arguments)
    # Génération 100 % locale : les poids sont lus dans les caches, aucune requête vers le dépôt de modèles.
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    if a.assurer:
        bilan = assurer_le_volume(a.assurer, a.face, etre_vivant=a.etre_vivant or None, cadrage=a.cadrage,
                                  photo_reelle=a.photo_reelle, vues_fournies=_vues_de_la_ligne(a.vue),
                                  dire=lambda message: print("PROGRESS:shape:%s" % message, flush=True))
        print("AURORA_VOLUME_BILAN:" + json.dumps(bilan, ensure_ascii=False), flush=True)
        return 0 if bilan["ok"] else 1
    if not a.sortie:
        analyse.error("--sortie est requis sans --assurer")
    rapport = reconstruire(a.face, a.sortie, vues=_vues_de_la_ligne(a.vue), cadrage=a.cadrage,
                           photo_reelle=a.photo_reelle, graine=a.graine, cible_faces=a.faces)
    Path(a.sortie).with_name(Path(a.sortie).stem + "_volume_multivues.json").write_text(
        json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    print(MARQUE + json.dumps(rapport, ensure_ascii=False), flush=True)
    return 0 if rapport["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
