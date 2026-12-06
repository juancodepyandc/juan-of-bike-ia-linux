#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""banc_3d.lanceur — rejoue les créneaux du corpus par le pipeline natif, un à la fois, et consigne ce qui est livré.

Le banc ne retouche rien et ne note rien : il lance la même commande qu'un utilisateur (`aurora_3d_pipeline.py`),
attend la fin, range le résultat que le pipeline annonce, mesure les fichiers réellement livrés avec les
instruments de `juge_3d` et rend une planche f3d sous quatre angles. Générer (carte graphique, lent) et mesurer
(processeur, rapide) sont séparés : `--rejuger` reprend des sorties existantes avec les instruments du jour.

Règles :
  - un seul créneau à la fois, et un verrou empêche deux bancs de tourner ensemble ;
  - un fichier `PAUSE` dans le dossier de sortie suspend le banc entre deux créneaux (pour rendre la carte
    graphique à un autre travail) ;
  - une entrée absente, un pipeline en échec, un fichier non livré ou une mesure impossible sont consignés
    comme tels, jamais comme une réussite ;
  - aucun module du pipeline ne lit le corpus.

Usage (depuis `application/python-services`) :
    python -m banc_3d.lanceur --sortie DOSSIER [--tour 0] [--creneau ID ...] [--essais 1]
    python -m banc_3d.lanceur --sortie DOSSIER --rejuger
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

ICI = Path(__file__).resolve().parent
SERVICES = ICI.parent
RACINE = SERVICES.parents[1]
if str(SERVICES) not in sys.path:
    sys.path.insert(0, str(SERVICES))

SCHEMA = "aurora.banc-3d.bilan.v1"
CORPUS = ICI / "corpus.json"
PIPELINE = SERVICES / "aurora_3d_pipeline.py"
ANIMATION = {"statique": "off", "scene": "off", "rigge": "on", "anime": "on", "articule": "on", "scene_animee": "on"}
# Caméras des quatre vues d'un objet tourné vers +Z : direction du regard, de la caméra vers l'objet.
# Une vue porte le nom du FLANC DU SUJET qu'elle montre, comme dans `volume_multivues` : la vue « gauche »
# montre son flanc gauche, la caméra est donc sur +X et le sujet y regarde vers la gauche de l'image.
# (Les aperçus historiques du pipeline nomment au contraire le côté d'où l'on regarde.)
VUES = {"face": "0,0,-1", "gauche": "-1,0,0", "dos": "0,0,1", "droite": "1,0,0"}
DEMANDE_VERITE = "reproduis fidelement cet objet"


def hauteur_de_la_verite(verite: str | Path) -> float:
    """Hauteur réelle (axe Y du glTF), en mètres arrondis au millimètre : la cote que la demande annonce."""
    from juge_3d import maillage

    return round(float(np.ptp(maillage.lire(verite).sommets[:, 1])), 3)


def demande_verite(hauteur_m: float) -> str:
    """La demande donne la hauteur réelle : des photos rendues ne montrent pas l'échelle (la caméra cadre l'objet),
    et le juge ne peut exiger une cote à 2 % que si la demande l'a dite (mesuré le 05/12/2026 : fauteuil du
    28/11 refusé à 21 % d'écart sur une taille que rien dans l'entrée ne donnait)."""
    return "%s, haut de %s cm" % (DEMANDE_VERITE, ("%.1f" % (100.0 * hauteur_m)).replace(".", ","))


def charger_corpus() -> dict[str, Any]:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def sujet_du_tour(creneau: dict[str, Any], tour: int) -> dict[str, Any]:
    sujets = creneau["sujets"]
    return sujets[tour % len(sujets)]


def _rendre(glb: Path, png: Path, direction: str, cote: int = 1024) -> dict[str, Any]:
    import milieu_scene

    return milieu_scene.rendre_f3d(glb, png, None, resolution=(cote, cote), logiciel=True,
                                   options=("--camera-direction=%s" % direction, "--no-background", "-a"))


def planche(glb: Path, sortie: Path, cote: int = 640) -> dict[str, Any]:
    """Quatre rendus f3d (face, flanc gauche, dos, flanc droit) du fichier livré, assemblés côte à côte."""
    from PIL import Image

    sortie.parent.mkdir(parents=True, exist_ok=True)
    rendus, images = {}, []
    for nom, direction in VUES.items():
        png = sortie.with_name("%s_%s.png" % (sortie.stem, nom))
        r = _rendre(glb, png, direction, cote)
        rendus[nom] = {"ok": r.get("ok"), "blanc_pur": r.get("part_blanc_pur")}
        if r.get("ok"):
            images.append((nom, Image.open(png).convert("RGBA")))
    if not images:
        return {"ok": False, "rendus": rendus}
    toile = Image.new("RGB", (cote * len(images), cote), (214, 214, 218))
    for rang, (_, image) in enumerate(images):
        toile.paste(image, (rang * cote, 0), image)
    toile.save(sortie)
    for nom in VUES:
        sortie.with_name("%s_%s.png" % (sortie.stem, nom)).unlink(missing_ok=True)
    return {"ok": len(images) == len(VUES), "planche": str(sortie), "rendus": rendus}


def preparer_la_verite(categorie: str, graine: int, dossier: Path) -> dict[str, Any]:
    """Objet de géométrie exacte (moteur procédural) et ses quatre « photos » rendues par f3d."""
    from monde import export_gltf, meubles
    from monde.ir import Instance, Noeud, Pose, Scene

    dossier.mkdir(parents=True, exist_ok=True)
    objet = meubles.generer(categorie, graine=graine)
    verite = dossier / "verite.glb"
    export_gltf.exporter(Scene(racine=Noeud(nom="objet", instances=[Instance(objet, Pose())])), verite)
    images = []
    for nom, direction in VUES.items():
        png = dossier / ("vue_%s.png" % nom)
        rendu = _rendre(verite, png, direction)
        if not rendu.get("ok"):
            return {"ok": False, "erreur": "rendu f3d de la vue %s impossible : %s" % (nom, rendu.get("erreur"))}
        images.append(str(png))
    return {"ok": True, "verite": str(verite), "images": images,
            "dimensions_m": [objet.largeur, objet.hauteur, objet.profondeur]}


def preparer_entree(creneau: dict[str, Any], sujet: dict[str, Any], tour: int, dossier: Path) -> dict[str, Any]:
    if creneau["entree"] == "texte":
        return {"ok": True, "demande": sujet["demande"], "images": []}
    if creneau["entree"] == "photo":
        images = [str(RACINE / chemin) for chemin in sujet["images"]]
        absentes = [chemin for chemin in images if not Path(chemin).is_file()]
        if absentes:
            return {"ok": False, "erreur": "photo absente : %s" % ", ".join(absentes)}
        return {"ok": True, "demande": sujet["demande"], "images": images}
    if creneau["entree"] == "photos_rendues":
        prepare = preparer_la_verite(sujet["categorie"], tour, dossier)
        if not prepare["ok"]:
            return prepare
        demande = demande_verite(hauteur_de_la_verite(prepare["verite"]))
        return {"ok": True, "demande": demande, "images": prepare["images"], "verite": prepare["verite"],
                "dimensions_m": prepare["dimensions_m"]}
    return {"ok": False, "erreur": "type d'entrée inconnu : %s" % creneau["entree"]}


def commande(creneau: dict[str, Any], entree: dict[str, Any], run_id: str, sortie: Path,
             python: str | None = None) -> list[str]:
    cmd = [python or sys.executable, str(PIPELINE), "--prompt", entree["demande"], "--run-id", run_id,
           "--output-dir", str(sortie), "--animation", ANIMATION[creneau["livrable"]], "--max-precision"]
    for image in entree["images"]:
        cmd += ["--image", image]
    return cmd


def resultat_du_pipeline(sortie_standard: str) -> dict[str, Any] | None:
    """Dernière ligne JSON portant `ok` : c'est ce que le pipeline annonce à son appelant."""
    for ligne in reversed(sortie_standard.splitlines()):
        ligne = ligne.strip()
        if ligne.startswith("{") and '"ok"' in ligne[:40]:
            try:
                return json.loads(ligne)
            except json.JSONDecodeError:
                continue
    return None


def fichiers_livres(dossier_run: Path) -> dict[str, list[str]]:
    """Ce qui se trouve réellement dans le dossier livré, par rôle."""
    def lister(sous_dossier: str, motif: str) -> list[str]:
        base = dossier_run / sous_dossier
        # chemins en « / » sur tout système : le bilan se relit pareil partout et les rôles se
        # reconnaissent par leur fin (« /modele_couleurs.glb »)
        return sorted(p.as_posix() for p in base.glob(motif)) if base.is_dir() else []

    return {"modele": lister("modele", "*.glb") + lister("modele", "*.stl"),
            # une demande à plusieurs sujets est livrée comme une scène, chaque sujet gardant son dossier
            "scene": lister("scene", "*.glb"),
            "personnages": lister("modele/personnages", "*.glb"),
            "mouvement": lister("mouvement", "*.glb"),
            "reference": lister("reference", "*.png"),
            "apercus": lister("apercus", "*.png")}


def _modele_principal(livres: dict[str, list[str]]) -> str | None:
    for nom in ("modele_couleurs.glb", "scene_monde.glb", "assemblage.glb"):
        for chemin in livres["modele"]:
            if chemin.endswith("/" + nom):
                return chemin
    glbs = [c for c in livres["modele"] if c.endswith(".glb")]
    if glbs:
        return glbs[0]
    return next((c for c in livres.get("scene", []) if c.endswith("/scene_couleurs.glb")), None)


def _fichier(livres: dict[str, list[str]], role: str, nom: str) -> str | None:
    return next((c for c in livres[role] if c.endswith("/" + nom)), None)


def _reference_detouree(livres: dict[str, list[str]]) -> str | None:
    """La référence de face AVEC sa silhouette : une image sans canal alpha ne dit pas où finit le sujet.

    `face.png` est détourée quand la demande part d'une photo ; quand elle part d'un texte, la référence dessinée
    est sur fond plein et seule la vue de face de la reconstruction en volume, si elle a eu lieu, est détourée.
    """
    from PIL import Image

    # d'abord le détourage que le juge du pipeline a écrit, puis la référence si elle est déjà détourée
    candidats = [c for c in livres["reference"] if c.endswith("/face_detouree.png")]
    candidats += [c for c in livres["reference"] if c.endswith("/face.png")]
    candidats += [c for c in livres["reference"] if c.endswith("_vue_face.png")]
    for chemin in candidats:
        try:
            with Image.open(chemin) as image:
                if image.mode in ("RGBA", "LA") and image.getchannel("A").getextrema()[0] < 255:
                    return chemin
        except OSError:
            continue
    return None


def contexte_du_creneau(dossier_run: Path, creneau: dict[str, Any], livres: dict[str, list[str]]) -> dict[str, Any]:
    """Ce que la demande fournit au verdict : référence détourée, vérité terrain et sa cote, attentes du créneau."""
    contexte: dict[str, Any] = dict(creneau.get("attentes") or {})
    tour = dossier_run.name.rpartition("_t")[2]
    if tour.isdigit() and creneau.get("sujets"):
        sujet = sujet_du_tour(creneau, int(tour))
        contexte.update({k: sujet[k] for k in ("cote_m", "taille_plausible_m") if k in sujet})
    reference = _reference_detouree(livres)
    if reference:
        contexte["reference"] = reference
    verite = dossier_run.parent / "_entrees" / dossier_run.name / "verite.glb"
    if verite.is_file():
        from juge_3d import maillage

        contexte["verite"] = str(verite)
        # La vérité est construite à l'échelle réelle ; la demande en annonce la hauteur (`demande_verite`) : c'est
        # la cote attendue, sur son axe. La plus grande dimension reste donnée aux instruments (impression, en mm).
        contexte["cote_m"] = {"hauteur": hauteur_de_la_verite(verite)}
        contexte["plus_grande_dimension_m"] = float(np.ptp(maillage.lire(verite).sommets, axis=0).max())
    return contexte


def mesurer_la_livraison(dossier_run: Path, creneau: dict[str, Any]) -> dict[str, Any]:
    """Verdict mesuré de ce qui a été livré. Une mesure impossible est dite, avec son motif."""
    livres = fichiers_livres(dossier_run)
    statique = _modele_principal(livres)
    anime = _fichier(livres, "mouvement", "mouvement_couleurs.glb")
    bilan: dict[str, Any] = {"fichiers": livres, "modele_principal": statique, "fichier_anime": anime, "mesures": {}}
    if statique is None and anime is None:
        bilan["verdict"] = {"verdict": "refuse", "resume": "aucun modèle livré", "manques": [], "non_jugees": []}
        return bilan
    from juge_3d import verdict

    try:
        contexte = contexte_du_creneau(dossier_run, creneau, livres)
        bilan["contexte"] = contexte
        complet = verdict.juger_une_livraison(statique, anime, list(creneau["exigences"]), contexte=contexte)
    except Exception as erreur:  # noqa: BLE001 - un juge en panne est consigné, il n'arrête pas le banc
        bilan["verdict"] = {"verdict": "refuse", "resume": "panne du juge : %s: %s" % (type(erreur).__name__, erreur),
                            "manques": [], "non_jugees": []}
    else:
        # Les rapports d'instruments (lourds) restent dans leur propre fichier ; le bilan garde le verdict.
        (dossier_run / "banc_verdict.json").write_text(json.dumps(complet, ensure_ascii=False, indent=1, default=str),
                                                      encoding="utf-8")
        bilan["verdict"] = {"verdict": complet["verdict"], "resume": complet["resume"], "manques": complet["manques"],
                            "non_jugees": complet["non_jugees"],
                            "exigences": {nom: {e: b["statut"] for e, b in v["exigences"].items()}
                                          for nom, v in complet["fichiers"].items()}}
    principal = anime or statique
    try:
        bilan["mesures"]["planche"] = planche(Path(principal), dossier_run / "apercus" / "banc_planche.png")
    except Exception as erreur:  # noqa: BLE001
        bilan["mesures"]["planche"] = {"ok": False, "motif": "%s: %s" % (type(erreur).__name__, str(erreur)[:300])}
    return bilan


def jouer_un_creneau(creneau: dict[str, Any], tour: int, sortie: Path, essais: int, delai_s: int) -> dict[str, Any]:
    sujet = sujet_du_tour(creneau, tour)
    run_id = "%s_t%d" % (creneau["id"], tour)
    bilan: dict[str, Any] = {"schema": SCHEMA, "creneau": creneau["id"], "tour": tour, "sujet": sujet,
                             "run_id": run_id, "exigences": creneau["exigences"], "essais_autorises": essais}
    entree = preparer_entree(creneau, sujet, tour, sortie / "_entrees" / run_id)
    bilan["entree"] = {k: v for k, v in entree.items() if k != "ok"}
    if not entree["ok"]:
        bilan.update({"ok": False, "etat": "entree_absente", "erreur": entree["erreur"]})
        return bilan
    cmd = commande(creneau, entree, run_id, sortie)
    bilan["commande"] = cmd
    # Seul le nombre d'essais est fixé : les gardes de mémoire du pipeline restent celles d'un utilisateur.
    environnement = {**os.environ, "AURORA_PERFECTION_ESSAIS": str(essais)}
    debut = time.monotonic()
    journal = sortie / ("%s_sortie.log" % run_id)
    try:
        with journal.open("w", encoding="utf-8") as flux:
            processus = subprocess.run(cmd, cwd=str(SERVICES), env=environnement, stdout=subprocess.PIPE,
                                       stderr=flux, text=True, timeout=delai_s)
        sortie_standard, code = processus.stdout or "", processus.returncode
    except subprocess.TimeoutExpired as depasse:
        sortie_standard, code = (depasse.stdout or b"").decode("utf-8", "replace") if isinstance(depasse.stdout, bytes) else (depasse.stdout or ""), None
        bilan["erreur"] = "délai de %d s dépassé" % delai_s
    bilan["duree_s"] = round(time.monotonic() - debut, 1)
    bilan["code_retour"] = code
    annonce = resultat_du_pipeline(sortie_standard)
    (sortie / ("%s_resultat.json" % run_id)).write_text(
        json.dumps(annonce, ensure_ascii=False, indent=1) if annonce else "null", encoding="utf-8")
    bilan["pipeline"] = None if annonce is None else {
        "ok": annonce.get("ok"), "erreur": annonce.get("error"), "final_mesh": annonce.get("final_mesh"),
        "etapes": [e.get("stage") for e in (annonce.get("audit_trail") or []) if isinstance(e, dict)]}
    bilan["etat"] = ("sans_annonce" if annonce is None else "annonce_ok" if annonce.get("ok") else "annonce_refus")
    bilan.update(mesurer_la_livraison(sortie / run_id, creneau))
    bilan["ok"] = bool(annonce and annonce.get("ok") and bilan["modele_principal"])
    return bilan


def rejuger(sortie: Path, corpus: dict[str, Any]) -> list[dict[str, Any]]:
    """Reprend les bilans existants et remesure les fichiers livrés avec les instruments du jour."""
    par_id = {c["id"]: c for c in corpus["creneaux"]}
    bilans = []
    for chemin in sorted(sortie.glob("*_bilan.json")):
        ancien = json.loads(chemin.read_text(encoding="utf-8"))
        creneau = par_id.get(ancien.get("creneau"))
        if creneau is None:
            continue
        ancien.update(mesurer_la_livraison(sortie / ancien["run_id"], creneau))
        chemin.write_text(json.dumps(ancien, ensure_ascii=False, indent=1), encoding="utf-8")
        bilans.append(ancien)
    return bilans


def synthese_du_banc(bilans: list[dict[str, Any]], tour: int) -> dict[str, Any]:
    """Compte séparément les annonces, les verdicts mesurés et leurs preuves de rendu."""
    verdicts = dict.fromkeys(("accepte", "refuse", "incomplet", "non_mesure"), 0)
    acceptes_rendus = 0
    for bilan in bilans:
        verdict = (bilan.get("verdict") or {}).get("verdict")
        verdicts[verdict if verdict in verdicts else "non_mesure"] += 1
        planche_f3d = (bilan.get("mesures") or {}).get("planche") or {}
        if verdict == "accepte" and planche_f3d.get("ok") is True:
            acceptes_rendus += 1
    return {"schema": SCHEMA, "tour": tour, "creneaux": len(bilans), "verdicts": verdicts,
            "acceptes_et_rendus": acceptes_rendus,
            "annonces_ok": sum(b.get("etat") == "annonce_ok" for b in bilans),
            "lignes": [_ligne(b) for b in bilans]}


def _ligne(bilan: dict[str, Any]) -> str:
    verdict = (bilan.get("verdict") or {}).get("verdict", "-")
    return "%-30s %-14s %7s s  juge=%-9s %s" % (
        bilan["creneau"], bilan.get("etat"), bilan.get("duree_s", "-"), verdict,
        ((bilan.get("pipeline") or {}).get("erreur") or bilan.get("erreur") or "")[:90])


def _processus_vivant(verrou: Path) -> bool:
    """Le processus dont le numéro est dans `verrou` tourne-t-il encore ? Sous Windows, os.kill(pid, 0)
    n'interroge pas : il TERMINE le processus (TerminateProcess) ou lève une erreur pour un numéro libre ;
    on y demande donc au système un handle du processus et son code de sortie."""
    try:
        pid = int(verrou.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        noyau = ctypes.WinDLL("kernel32", use_last_error=True)
        noyau.OpenProcess.restype = wintypes.HANDLE
        noyau.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        noyau.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        noyau.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = noyau.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED : il existe, à un autre compte
        try:
            code = wintypes.DWORD()
            return bool(noyau.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            noyau.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def main(arguments: list[str] | None = None) -> int:
    analyse = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    analyse.add_argument("--sortie", required=True)
    analyse.add_argument("--tour", type=int, default=0)
    analyse.add_argument("--creneau", action="append", default=[], help="identifiant de créneau (répétable) ; tous par défaut")
    analyse.add_argument("--essais", type=int, default=1, help="essais du pipeline après refus de sa porte")
    analyse.add_argument("--delai", type=int, default=3 * 3600, help="délai par créneau, en secondes")
    analyse.add_argument("--rejuger", action="store_true", help="ne génère rien : remesure les sorties existantes")
    analyse.add_argument("--reprendre", action="store_true", help="saute les créneaux qui ont déjà un bilan")
    a = analyse.parse_args(arguments)
    sortie = Path(a.sortie).resolve()
    sortie.mkdir(parents=True, exist_ok=True)
    corpus = charger_corpus()
    if a.rejuger:
        bilans = rejuger(sortie, corpus)
    else:
        verrou = sortie / "banc.verrou"
        if verrou.exists() and not _processus_vivant(verrou):
            verrou.unlink()                      # verrou d'un banc interrompu : il ne protège plus rien
        try:
            descripteur = os.open(verrou, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            print("un banc tourne déjà sur ce dossier (%s)" % verrou, file=sys.stderr)
            return 2
        os.write(descripteur, str(os.getpid()).encode())
        os.close(descripteur)
        bilans = []
        try:
            connus = {c["id"] for c in corpus["creneaux"]}
            inconnus = [c for c in a.creneau if c not in connus]
            if inconnus:
                print("créneau inconnu : %s" % ", ".join(inconnus), file=sys.stderr)
                return 2
            for creneau in corpus["creneaux"]:
                if a.creneau and creneau["id"] not in a.creneau:
                    continue
                fichier = sortie / ("%s_t%d_bilan.json" % (creneau["id"], a.tour))
                if a.reprendre and fichier.is_file():
                    bilans.append(json.loads(fichier.read_text(encoding="utf-8")))
                    continue
                while (sortie / "PAUSE").exists():
                    time.sleep(10)
                print("BANC:debut %s" % creneau["id"], flush=True)
                bilan = jouer_un_creneau(creneau, a.tour, sortie, a.essais, a.delai)
                fichier.write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding="utf-8")
                bilans.append(bilan)
                print("BANC:fin   %s" % _ligne(bilan), flush=True)
        finally:
            verrou.unlink(missing_ok=True)
    synthese = synthese_du_banc(bilans, a.tour)
    (sortie / "bilan_banc.json").write_text(json.dumps(synthese, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n".join(synthese["lignes"]))
    print("BANC:total %d annoncé(s), %d accepté(s) par le juge, %d accepté(s) avec planche f3d" % (
        synthese["annonces_ok"], synthese["verdicts"]["accepte"], synthese["acceptes_et_rendus"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
