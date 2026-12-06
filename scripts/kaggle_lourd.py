#!/usr/bin/env python3
"""Exécuteur des calculs lourds sur trois machines : la carte du poste, un GPU Kaggle privé, une VM GPU Colab.

Pourquoi (05/12/2026) : la carte de 16 Go du poste ne fait tourner qu'un calcul lourd à la fois (scripts/verrou_lourd.sh).
Kaggle prête gratuitement des GPU (T4 ×2 de 15 Go chacun, P100 16 Go ; 30 h par semaine sur ce compte) et Colab une T4
de 15 Go (API officielle et outil google-colab-cli, connexion Google faite une fois) : un fil dont le calcul est
portable l'y envoie quand la carte locale est prise, au lieu d'attendre des heures. Le même job, sans modification,
tourne sur les trois machines.

Un JOB est un dossier :
    mon_job/
      job.json        description (voir JOB_DEFAUT ci-dessous)
      main.py         point d'entrée (nom libre, champ « entree ») ; tout le code du dossier voyage, sauf entrees/
      entrees/        (facultatif) données lourdes : envoyées en dataset Kaggle PRIVÉ, montées en lecture seule

Le point d'entrée tourne avec le même contrat sur Kaggle et sur le poste ; il lit ses chemins dans l'environnement :
    AURORA_ENTREES   dossier des entrées (lecture seule)
    AURORA_SORTIES   dossier des sorties : tout ce qui y est écrit est rapatrié (20 Go au plus sur Kaggle)
    AURORA_POIDS     dossier des poids Hugging Face demandés dans job.json, un sous-dossier par dépôt (« org/nom »)
    AURORA_TEMP      dossier de travail volumineux et non rapatrié (le /tmp de Kaggle, bien plus grand que 20 Go)
    AURORA_DISTANT   « kaggle », « colab » ou « local »
    HF_HOME          cache Hugging Face

Commandes :
    kaggle_lourd.py quota                         temps GPU restant cette semaine
    kaggle_lourd.py lancer   JOB [--ou auto|kaggle|colab|colab-g4|local] [--sorties DIR]
                             envoie, attend et rapatrie (bloquant). « auto » : le poste si le verrou lourd est libre et
                             la carte assez libre, sinon Kaggle si son quota couvre la durée, sinon Colab s'il est
                             connecté, sinon le poste en attendant son tour au verrou. Un job « gros » (champ
                             "gros": true, ou carte_mo > 15000) passe d'abord par la G4 du second compte Colab.
    kaggle_lourd.py envoyer  JOB                  envoie seulement ; écrit envoi.json dans le dossier d'exécution
    kaggle_lourd.py etat     EXECUTION            état Kaggle (queued, running, complete, error…)
    kaggle_lourd.py journal  EXECUTION            dernières lignes du journal distant
    kaggle_lourd.py attendre EXECUTION            attend la fin puis rapatrie
    kaggle_lourd.py recuperer EXECUTION           rapatrie les sorties et vérifie chaque fichier contre le reçu distant
    kaggle_lourd.py annuler  EXECUTION            arrête la session Kaggle
EXECUTION est le dossier écrit par « envoyer » (il contient envoi.json).

Garanties :
  - tout est PRIVÉ (noyau et datasets) et gratuit ; aucun identifiant n'entre dans un noyau (un jeton HF n'est lu que
    depuis les « secrets » Kaggle du noyau, s'ils existent, pour un dépôt à accès restreint) ;
  - le code envoyé est haché ; le noyau écrit un reçu (sorties/_aurora_recu.json) avec le code de sortie, la durée, le
    matériel et le SHA-256 de chaque sortie ; « recuperer » refuse un fichier qui ne correspond pas ;
  - limites vérifiées AVANT l'envoi : 12 h par session GPU, quota hebdomadaire restant, taille du code embarqué ;
    au rapatriement : alerte si les sorties approchent 20 Go ;
  - un échec distant n'est jamais silencieux : code de sortie non nul, journal rapatrié, état écrit dans resultat.json.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unicodedata
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
RACINE = Path(__file__).resolve().parents[1]
SORTIES_DEFAUT = RACINE / "application" / "output" / "calcul_distant"
# Le même fichier verrou que scripts/verrou_lourd.sh, pour que « auto » sache si la carte locale est prise.
VERROU_DEFAUT = RACINE / "application" / "output" / "3d" / "juge" / "vague_20261128" / "carte.verrou"

# Kaggle (docs kernels_metadata, vérifiées le 05/12/2026) : machine_shape « NvidiaTeslaT4 » = deux T4 de 15 Go,
# « NvidiaTeslaP100 » = une P100 de 16 Go, « NvidiaL4 » ; une session GPU dure 12 h au plus ; /kaggle/working garde
# 20 Go de sorties. Le quota hebdomadaire se lit sur le compte (quota_view), il n'est pas supposé.
ACCELERATEURS = {"t4x2": "NvidiaTeslaT4", "p100": "NvidiaTeslaP100", "l4": "NvidiaL4", "aucun": ""}
SESSION_MAX_S = 12 * 3600
SORTIES_MAX_OCTETS = 20 * 1024 ** 3
# Au-delà, les entrées partent en une seule archive : Kaggle refuse un dataset de plus de 1 000 fichiers, et la création
# d'un dataset de quelques centaines de fichiers échouait en « 499 Client Error » (06/12/2026, 4 h 31 et 4 h 41) alors
# que l'archive unique passait (cape-nappe2, extraite et vérifiée sur le noyau).
DATASET_FICHIERS_MAX = int(os.environ.get("AURORA_KAGGLE_FICHIERS_MAX", "50"))
CODE_EMBARQUE_MAX = 900 * 1024          # au-delà, le code doit passer par entrees/ (le source d'un noyau reste petit)
JOB_DEFAUT = {
    "nom": None,                 # identifiant stable du job (le noyau Kaggle est réutilisé et versionné à chaque envoi)
    "entree": "main.py",
    "arguments": [],
    "pip": [],                   # paquets à installer sur Kaggle (ignorés sur le poste : l'appelant fournit son venv)
    "hf": [],                    # [{"depot": "org/nom", "type": "model", "revision": null, "motifs": ["*.safetensors"]}]
    "accelerateur": "t4x2",      # t4x2 | p100 | l4 | aucun, ou une valeur machine_shape brute
    "internet": True,            # nécessaire pour pip et Hugging Face
    "duree_max_min": 120,        # coupe la session au-delà (≤ 720)
    "carte_mo": None,            # mémoire de carte exigée en local (« auto ») ; défaut : toute la carte (verrou_lourd)
    "ram": None,                 # minimum de mémoire vive en local, transmis à verrou_lourd.sh (ex. « 12G »)
}


# ---------------------------------------------------------------------------------------------------------------- job

def lire_job(dossier):
    dossier = Path(dossier).resolve()
    chemin = dossier / "job.json"
    if not chemin.is_file():
        raise SystemExit(f"kaggle_lourd: {chemin} absent")
    job = dict(JOB_DEFAUT, **json.loads(chemin.read_text(encoding="utf-8")))
    # Borné avec empreinte, pas tronqué : deux noms qui ne différaient qu'après le 36e caractère devenaient le même job
    # et s'écrasaient en file sans erreur (06/12/2026 : 4 jobs du lot 5 de mouvements perdus sur 5).
    job["nom"] = slug_borne(job["nom"] or dossier.name, 36)
    if not (dossier / job["entree"]).is_file():
        raise SystemExit(f"kaggle_lourd: point d'entrée {job['entree']} absent de {dossier}")
    if job["accelerateur"] in ACCELERATEURS:
        job["machine_shape"] = ACCELERATEURS[job["accelerateur"]]
    else:
        job["machine_shape"] = str(job["accelerateur"])
    duree = int(float(job["duree_max_min"]) * 60)
    if duree <= 0 or (job["machine_shape"] and duree > SESSION_MAX_S):
        raise SystemExit(f"kaggle_lourd: duree_max_min={job['duree_max_min']} hors de ]0, 720] (session GPU de 12 h)")
    job["duree_max_s"] = duree
    return dossier, job


def slug(texte, longueur=36):
    texte = unicodedata.normalize("NFKD", str(texte)).encode("ascii", "ignore").decode().lower()
    texte = re.sub(r"[^a-z0-9]+", "-", texte).strip("-")
    if not texte:
        raise SystemExit("kaggle_lourd: nom de job vide")
    return texte[:longueur].strip("-")


def slug_borne(base, longueur=50):
    """Slug Kaggle d'au plus `longueur` caractères ; trop long, il garde son début et une empreinte de l'ensemble
    pour rester unique (deux noms qui ne diffèrent qu'à la fin ne se heurtent pas)."""
    complet = slug(base, longueur=10_000)
    if len(complet) <= longueur:
        return complet
    return complet[:longueur - 9].strip("-") + "-" + hashlib.sha256(complet.encode()).hexdigest()[:8]


def paquet_code(dossier):
    """Archive tar.gz déterministe du code du job (sans entrees/ ni caches), et son SHA-256."""
    tampon = io.BytesIO()
    with tarfile.open(fileobj=tampon, mode="w:gz", compresslevel=9) as archive:
        for chemin in sorted(dossier.rglob("*")):
            relatif = chemin.relative_to(dossier)
            if relatif.parts[0] in {"entrees", "__pycache__", ".git"} or chemin.is_dir() or "__pycache__" in relatif.parts:
                continue
            info = archive.gettarinfo(str(chemin), arcname=str(relatif))
            info.mtime, info.uid, info.gid, info.uname, info.gname = 0, 0, 0, "", ""
            with open(chemin, "rb") as fichier:
                archive.addfile(info, fichier)
    donnees = tampon.getvalue()
    if len(donnees) > CODE_EMBARQUE_MAX:
        raise SystemExit(f"kaggle_lourd: code du job {len(donnees) // 1024} Kio compressé > {CODE_EMBARQUE_MAX // 1024} Kio : "
                         "placer les fichiers lourds dans entrees/ (dataset privé)")
    return donnees, hashlib.sha256(donnees).hexdigest()


def sha256(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as fichier:
        for bloc in iter(lambda: fichier.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


# ----------------------------------------------------------------------------------------------------- noyau distant

AMORCE = r'''# Aurora — exécuteur de calcul lourd, généré, PRIVÉ. Aucun identifiant n'est stocké ici.
import base64, hashlib, io, json, os, platform, shutil, signal, subprocess, sys, tarfile, threading, time
from pathlib import Path

JOB = __JOB__
CODE_B64 = __CODE__
CODE_SHA256 = __SHA__
PLATEFORME = __PLATEFORME__
# Kaggle rapatrie /kaggle/working (20 Go) et offre un /tmp bien plus grand ; Colab garde tout sous /content.
SORTIES = Path("/kaggle/working/sorties") if PLATEFORME == "kaggle" else Path("/content/aurora/sorties")
BASE = Path("/tmp") if PLATEFORME == "kaggle" else Path("/content/aurora")
TEMP, POIDS, CODE = BASE / "aurora_temp", BASE / "aurora_poids", BASE / "aurora_job"
for dossier in (SORTIES, CODE):
    shutil.rmtree(dossier, ignore_errors=True)
for dossier in (SORTIES, TEMP, POIDS, CODE):
    dossier.mkdir(parents=True, exist_ok=True)
debut = time.time()
recu = {"job": JOB["nom"], "code_sha256": CODE_SHA256, "debut": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "etapes": []}

def etape(nom, **infos):
    ligne = {"etape": nom, "t": round(time.time() - debut, 1), **infos}
    recu["etapes"].append(ligne)
    print("AURORA_ETAPE " + json.dumps(ligne, ensure_ascii=False), flush=True)

def ecrire_recu(code):
    fichiers = {}
    total = 0
    for chemin in sorted(SORTIES.rglob("*")):
        if chemin.is_file() and chemin.name != "_aurora_recu.json":
            h = hashlib.sha256()
            with open(chemin, "rb") as f:
                for bloc in iter(lambda: f.read(1 << 20), b""):
                    h.update(bloc)
            taille = chemin.stat().st_size
            total += taille
            fichiers[str(chemin.relative_to(SORTIES))] = {"sha256": h.hexdigest(), "octets": taille}
    recu.update(code_sortie=code, duree_s=round(time.time() - debut, 1), fichiers=fichiers, octets_total=total)
    (SORTIES / "_aurora_recu.json").write_text(json.dumps(recu, indent=1, ensure_ascii=False))
    print("AURORA_FIN " + json.dumps({"code": code, "octets": total, "fichiers": len(fichiers)}), flush=True)

code = 1
try:
    brut = base64.b64decode(CODE_B64)
    if hashlib.sha256(brut).hexdigest() != CODE_SHA256:
        raise RuntimeError("code du job altéré en transit")
    with tarfile.open(fileobj=io.BytesIO(brut), mode="r:gz") as archive:
        archive.extractall(CODE, filter="data")
    try:
        smi = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=60).stdout.strip()
    except Exception as exc:
        smi = f"absent ({type(exc).__name__})"
    recu["materiel"] = {"gpu": smi, "python": platform.python_version(), "cpu": os.cpu_count(),
                        "disque_tmp_go": round(shutil.disk_usage("/tmp").free / 1e9, 1)}
    etape("materiel", **recu["materiel"])
    if JOB.get("pip"):
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", *JOB["pip"]], check=True, timeout=1800)
        etape("pip", paquets=JOB["pip"])
    env = dict(os.environ, AURORA_SORTIES=str(SORTIES), AURORA_TEMP=str(TEMP), AURORA_POIDS=str(POIDS),
               AURORA_DISTANT=PLATEFORME, HF_HOME=str(TEMP / "hf"), HF_HUB_DISABLE_PROGRESS_BARS="1", PYTHONUNBUFFERED="1")
    try:                                    # facultatif : seulement pour un dépôt à accès restreint (Kaggle)
        if PLATEFORME != "kaggle":
            raise ImportError
        from kaggle_secrets import UserSecretsClient
        env["HF_TOKEN"] = UserSecretsClient().get_secret("HF_TOKEN")
    except Exception:
        pass
    if JOB.get("hf"):
        from huggingface_hub import snapshot_download
        for depot in JOB["hf"]:
            cible = POIDS / depot["depot"]
            snapshot_download(repo_id=depot["depot"], repo_type=depot.get("type", "model"), revision=depot.get("revision"),
                              allow_patterns=depot.get("motifs"), local_dir=str(cible), token=env.get("HF_TOKEN") or False)
            taille = sum(p.stat().st_size for p in cible.rglob("*") if p.is_file())
            etape("poids", depot=depot["depot"], octets=taille)
    entrees = None
    racine_entrees = Path("/kaggle/input")
    if JOB.get("dataset"):
        marques = sorted(racine_entrees.rglob("_aurora_entrees*.json")) if racine_entrees.is_dir() else []
        marques = [m for m in marques if json.loads(m.read_text()).get("dataset") == JOB["dataset"]]
        if not marques:
            raise RuntimeError(f"dataset d'entrées {JOB['dataset']} non monté sous /kaggle/input")
        # Un job re-déposé sous le même nom versionne le même dataset, et Kaggle peut monter la version précédente
        # (mesuré le 06/12/2026 : cape-nappe6 a tourné sur les anciennes entrées, mêmes noms et mêmes tailles).
        # Seule l'empreinte du contenu, écrite dans l'entête au moment de l'envoi, désigne la bonne version.
        bonnes = [m for m in marques if json.loads(m.read_text()).get("empreinte") == JOB.get("entrees_sha")]
        if JOB.get("entrees_sha") and not bonnes:
            vues = sorted({str(json.loads(m.read_text()).get("empreinte"))[:12] for m in marques})
            raise RuntimeError(f"version périmée du dataset {JOB['dataset']} montée : empreinte attendue "
                               f"{JOB['entrees_sha'][:12]}, trouvée {vues} ; aucune exécution sur d'anciennes entrées")
        marque_choisie = (bonnes or marques)[0]
        monte = marque_choisie.parent
        marque = json.loads(marque_choisie.read_text())
        attendu = marque["fichiers"]
        entrees = TEMP / "entrees"
        if marque.get("paquet"):                    # plus de 1 000 fichiers : une archive à extraire
            with tarfile.open(monte / marque["paquet"]) as archive:
                archive.extractall(entrees, filter="data")
            manquants = [n for n, s in attendu.items() if not (entrees / n).is_file() or (entrees / n).stat().st_size != s]
            if manquants:
                raise RuntimeError(f"{len(manquants)} entrées absentes ou tronquées, ex. {manquants[:3]}")
        else:
            plat = marque["plat"]
            manquants = [n for n, s in attendu.items() if not (monte / plat[n]).is_file() or (monte / plat[n]).stat().st_size != s]
            if manquants:
                raise RuntimeError(f"{len(manquants)} entrées absentes ou tronquées, ex. {manquants[:3]}")
            for nom in attendu:
                lien = entrees / nom
                lien.parent.mkdir(parents=True, exist_ok=True)
                lien.symlink_to(monte / plat[nom])
        if marque.get("sha"):                       # contenu vérifié octet par octet, pas seulement la taille
            def _sha(chemin):
                h = hashlib.sha256()
                with open(chemin, "rb") as f:
                    for bloc in iter(lambda: f.read(1 << 22), b""):
                        h.update(bloc)
                return h.hexdigest()
            faux = [n for n, h in marque["sha"].items() if _sha(entrees / n) != h]
            if faux:
                raise RuntimeError(f"{len(faux)} entrées au contenu différent de l'envoi, ex. {faux[:3]}")
        etape("entrees", dossier=str(entrees), fichiers=len(attendu), empreinte=str(marque.get("empreinte"))[:12])
    elif JOB.get("archive_entrees"):                # Colab : archive téléversée par le poste, vérifiée ici
        archive_entrees = Path(JOB["archive_entrees"])
        if JOB.get("parties_entrees"):              # téléversée en morceaux : recollée dans l'ordre
            with open(archive_entrees, "wb") as recolle:
                for morceau in JOB["parties_entrees"]:
                    with open(morceau, "rb") as m:
                        shutil.copyfileobj(m, recolle, 1 << 22)
                    os.remove(morceau)
        if not archive_entrees.is_file():
            raise RuntimeError(f"archive des entrées {archive_entrees} absente")
        entrees = TEMP / "entrees"
        shutil.rmtree(entrees, ignore_errors=True)
        with tarfile.open(archive_entrees) as archive:
            archive.extractall(entrees, filter="data")
        attendu = json.loads((entrees / "_aurora_entrees.json").read_text())["fichiers"]
        manquants = [n for n, s in attendu.items() if not (entrees / n).is_file() or (entrees / n).stat().st_size != s]
        if manquants:
            raise RuntimeError(f"{len(manquants)} entrées absentes ou tronquées, ex. {manquants[:3]}")
        etape("entrees", dossier=str(entrees), fichiers=len(attendu))
    env["AURORA_ENTREES"] = str(entrees or (TEMP / "entrees_vides"))
    Path(env["AURORA_ENTREES"]).mkdir(parents=True, exist_ok=True)
    etape("lancement", entree=JOB["entree"])
    with open(SORTIES / "_aurora_journal.txt", "w") as journal:
        processus = subprocess.Popen([sys.executable, "-u", JOB["entree"], *JOB.get("arguments", [])], cwd=str(CODE),
                                     env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                                     start_new_session=True)
        # Le job est arrêté ICI, avant la limite de la plateforme : Kaggle tue tout le noyau à son délai, et le poste
        # tuait seulement sa connexion à Colab pendant que le job continuait (06/12/2026 : rendus 4K, sept objets
        # rendus, archive des sorties tronquée et rien de rapatrié). Arrêté ici, le job laisse ses sorties partielles
        # au reçu et à l'archive, comme une fin normale.
        def arreter_au_delai():
            recu["arret_duree_max"] = True
            print(f"AURORA_DELAI durée maximale atteinte ({JOB['duree_max_s']} s) : arrêt du job, sorties conservées",
                  flush=True)
            # Tout le GROUPE du job, pas seulement son processus direct : ses sous-processus gardaient le tuyau de sortie
            # ouvert, la lecture ne finissait jamais et aucun reçu n'était écrit (06/12/2026 : porte-fauteuil-distant,
            # 4 h 30 muet après un manque de mémoire de la carte, délai atteint, rien rendu).
            for sig, attente in ((signal.SIGTERM, 90), (signal.SIGKILL, 30)):
                try:
                    os.killpg(processus.pid, sig)
                except ProcessLookupError:
                    break
                try:
                    processus.wait(timeout=attente)
                    break
                except subprocess.TimeoutExpired:
                    pass
            time.sleep(30)
            # Un descendant sorti du groupe (setsid) peut encore tenir le tuyau : on le ferme pour que le reçu s'écrive.
            try:
                processus.stdout.close()
            except Exception:
                pass
        garde = None
        if JOB.get("duree_max_s"):
            marge = min(900, max(60, JOB["duree_max_s"] // 10))
            garde = threading.Timer(max(60, JOB["duree_max_s"] - marge - (time.time() - debut)), arreter_au_delai)
            garde.daemon = True
            garde.start()
        try:
            for ligne in processus.stdout:
                sys.stdout.write(ligne)
                journal.write(ligne)
        except (ValueError, OSError):      # tuyau fermé par l'arrêt au délai
            pass
        try:
            code = processus.wait(timeout=180)
        except subprocess.TimeoutExpired:
            processus.kill()
            code = processus.wait()
        if garde:
            garde.cancel()
    etape("termine", code=code, arret_duree_max=bool(recu.get("arret_duree_max")))
except BaseException as exc:
    import traceback
    traceback.print_exc()
    recu["erreur"] = f"{type(exc).__name__}: {exc}"
    code = code if code not in (0, None) else 1
finally:
    ecrire_recu(code)
    if PLATEFORME == "colab":                       # une seule archive à rapatrier par le poste
        # Écrite à côté puis renommée : le poste ne peut jamais télécharger une archive à moitié écrite.
        with tarfile.open(BASE / "sorties.tar.part", "w") as archive:
            archive.add(SORTIES, arcname="sorties")
        os.replace(BASE / "sorties.tar.part", BASE / "sorties.tar")
if code:
    sys.exit(code)
'''


def construire_noyau(dossier_noyau, proprietaire, job, code, empreinte, dataset, entrees_sha=None):
    titre = "Aurora Lourd " + job["nom"].replace("-", " ").title()
    # Kaggle dérive l'identifiant du noyau de son TITRE entier : un slug tronqué ne désigne pas le noyau créé
    # (mesuré le 06/12/2026 : « …-flexion-f4f » suivi pendant que Kaggle exécutait « …-flexion-f4f6f8 »).
    slug_noyau = slug(titre, longueur=10_000)
    entete = {k: job[k] for k in ("nom", "entree", "arguments", "pip", "hf", "duree_max_s")}
    entete["dataset"] = dataset
    entete["entrees_sha"] = entrees_sha
    source = (AMORCE.replace("__JOB__", repr(entete)).replace("__PLATEFORME__", repr("kaggle")).replace("__SHA__", repr(empreinte))
              .replace("__CODE__", repr(base64.b64encode(code).decode())))
    dossier_noyau.mkdir(parents=True, exist_ok=True)
    (dossier_noyau / "aurora_lourd.py").write_text(source, encoding="utf-8")
    meta = {"id": f"{proprietaire}/{slug_noyau}", "title": titre, "code_file": "aurora_lourd.py", "language": "python",
            "kernel_type": "script", "is_private": True, "enable_gpu": bool(job["machine_shape"]),
            "enable_internet": bool(job["internet"]), "machine_shape": job["machine_shape"],
            "dataset_sources": [dataset] if dataset else [], "competition_sources": [], "kernel_sources": [],
            "model_sources": []}
    (dossier_noyau / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return meta


# ---------------------------------------------------------------------------------------------------------- API Kaggle

_API = None


def api():
    global _API
    if _API is None:
        try:
            from kaggle.api.kaggle_api_extended import KaggleApi
        except ImportError:
            raise SystemExit("kaggle_lourd: client kaggle absent de ce Python (il est installé pour python3 du système)")
        _API = KaggleApi()
        _API.authenticate()
    return _API


def proprietaire():
    nom = api().config_values.get("username")
    if not nom:
        raise SystemExit("kaggle_lourd: le jeton Kaggle (~/.kaggle) n'identifie aucun compte")
    return nom


def quota():
    q = api().quota_view()
    g = q.gpu_quota
    tot, util, res = (x.total_seconds() for x in (g.total_time_allowed, g.time_used, g.time_reserved))
    return {"gpu_restant_s": max(0.0, tot - util - res), "gpu_utilise_s": util, "gpu_reserve_s": res, "gpu_total_s": tot,
            "renouvellement": str(q.quota_refresh_time)}


def publier_entrees(dossier_entrees, reference, *, delai_s=1800):
    """Crée ou versionne le dataset PRIVÉ des entrées et attend qu'il soit prêt ; une marque le rend identifiable."""
    a = api()
    fichiers = {str(p.relative_to(dossier_entrees)): p.stat().st_size for p in sorted(dossier_entrees.rglob("*")) if p.is_file()}
    if not fichiers:
        return None, None
    sha = {nom: _sha256_fichier(dossier_entrees / nom) for nom in fichiers}
    empreinte = hashlib.sha256(json.dumps(sha, sort_keys=True).encode()).hexdigest()
    # La marque porte l'empreinte dans son NOM : l'attente de publication ne passe que quand Kaggle liste la
    # nouvelle version (mêmes noms plats et mêmes tailles ne distinguent pas deux versions).
    nom_marque = f"_aurora_entrees_{empreinte[:16]}.json"
    with tempfile.TemporaryDirectory(prefix="aurora_entrees_") as tmp:
        etage = Path(tmp)
        # Kaggle aplatit ou archive les sous-dossiers d'un dataset : chaque fichier est envoyé à plat sous un nom
        # sans « / », et le noyau reconstruit l'arborescence par liens symboliques d'après la marque.
        # Kaggle DÉCOMPRESSE les archives d'un dataset (mesuré le 06/12/2026 : « depot.tar » est arrivé en dossier
        # « 00000_depot/ », et le noyau a refusé une entrée absente) : chaque nom plat reçoit un suffixe neutre, le
        # noyau recrée le nom d'origine par son lien symbolique.
        if len(fichiers) > DATASET_FICHIERS_MAX:
            # Kaggle refuse un dataset de plus de 1 000 fichiers (mesuré le 06/12/2026) : les entrées partent en une
            # archive au suffixe neutre (Kaggle ne la décompresse pas), que le noyau extrait puis vérifie.
            paquet = "00000_entrees_paquet.aurora"
            with tarfile.open(etage / paquet, "w") as archive:
                for nom in fichiers:
                    archive.add(dossier_entrees / nom, arcname=nom)
            plat = {}
            marque = {"dataset": reference, "fichiers": fichiers, "paquet": paquet, "sha": sha, "empreinte": empreinte}
            attendus_publies = {paquet: (etage / paquet).stat().st_size}
        else:
            plat = {nom: f"{i:05d}_" + re.sub(r"[^A-Za-z0-9._-]", "_", Path(nom).name) + ".aurora"
                    for i, nom in enumerate(fichiers)}
            for nom in fichiers:
                cible = etage / plat[nom]
                try:
                    os.link(dossier_entrees / nom, cible)          # pas de copie des gros fichiers
                except OSError:
                    shutil.copy2(dossier_entrees / nom, cible)
            marque = {"dataset": reference, "fichiers": fichiers, "plat": plat, "sha": sha, "empreinte": empreinte}
            attendus_publies = {plat[n]: t for n, t in fichiers.items()}
        (etage / nom_marque).write_text(json.dumps(marque))
        attendus_publies[nom_marque] = (etage / nom_marque).stat().st_size
        titre = ("Aurora entrees " + reference.split("/")[1])[:50]
        (etage / "dataset-metadata.json").write_text(json.dumps({"title": titre, "id": reference,
                                                                 "licenses": [{"name": "other"}]}))
        try:
            a.dataset_status(reference)
            existe = True
        except Exception:
            existe = False
        reponse = (a.dataset_create_version(str(etage), version_notes=dt.datetime.now().isoformat(), quiet=True,
                                            convert_to_csv=False, delete_old_versions=False) if existe
                   else a.dataset_create_new(str(etage), public=False, quiet=True, convert_to_csv=False))
    erreur = getattr(reponse, "error", None)
    if erreur:
        raise SystemExit(f"kaggle_lourd: Kaggle refuse le dataset {reference} : {erreur}")
    limite = time.monotonic() + delai_s
    # Juste après la création, Kaggle répond 403 au statut d'un dataset privé le temps de le propager (mesuré le
    # 05/12/2026) : une erreur n'est pas un refus tant que le délai court.
    while True:
        try:
            statut = str(a.dataset_status(reference)).lower()
        except Exception as exc:
            statut = f"erreur {exc}"
        if "ready" in statut and _fichiers_publies(a, reference, attendus_publies):
            break
        if time.monotonic() > limite:
            raise SystemExit(f"kaggle_lourd: dataset {reference} toujours pas prêt après {delai_s} s ({statut[:120]})")
        time.sleep(15)
    return reference, empreinte


def _sha256_fichier(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 22), b""):
            h.update(bloc)
    return h.hexdigest()


def _fichiers_publies(a, reference, attendus):
    """Vrai si la version publiée du dataset porte exactement les fichiers attendus (nom plat → taille).

    « ready » seul ne suffit pas : après une nouvelle version, le statut peut répondre « ready » pour l'ancienne."""
    vus, jeton = {}, None
    try:
        while True:
            r = a.dataset_list_files(reference, page_token=jeton, page_size=200)
            for f in getattr(r, "files", None) or []:
                vus[f.name] = f.total_bytes
            jeton = getattr(r, "next_page_token", None) or getattr(r, "nextPageToken", None)
            if not jeton:
                break
    except Exception:
        return False
    return all(vus.get(nom) == taille for nom, taille in attendus.items())


def etat(reference):
    r = api().kernels_status(reference)
    return {"statut": str(r.status).split(".")[-1].lower(), "echec": r.failure_message or ""}


def journal(reference, fenetre_s=20, lignes=60):
    a, lu = api(), []

    def lire():
        try:
            for evenement in a.kernels_logs_stream(reference):
                lu.append(str(evenement.get("data", "")))
        except Exception as exc:
            lu.append(f"(flux du journal fermé : {type(exc).__name__})")
    fil = threading.Thread(target=lire, daemon=True)
    fil.start()
    fil.join(fenetre_s)
    texte = "".join(lu)
    if not texte.strip():
        try:
            texte = a.kernels_logs(reference) or ""
        except Exception as exc:
            texte = f"(journal indisponible : {exc})"
    return texte.splitlines()[-lignes:]


def annuler(reference):
    from kagglesdk.kernels.types.kernels_api_service import (ApiCancelKernelSessionRequest,
                                                             ApiGetKernelSessionLogsStreamRequest)
    a = api()
    proprio, nom, version = a.parse_kernel_string(reference)
    demande = ApiGetKernelSessionLogsStreamRequest()
    demande.user_name, demande.kernel_slug, demande.version_label = proprio, nom, version or ""
    demande.wait_for_logs_url_seconds = 1
    with a.build_kaggle_client() as client:
        session = getattr(client.kernels.kernels_api_client.get_kernel_session_logs_stream(demande), "kernel_session_id", 0)
        if not session:
            raise SystemExit("kaggle_lourd: session introuvable (déjà finie ?)")
        arret = ApiCancelKernelSessionRequest()
        arret.kernel_session_id = session
        reponse = client.kernels.kernels_api_client.cancel_kernel_session(arret)
    return {"erreur": reponse.error_message or ""}


# ------------------------------------------------------------------------------------------------------- orchestration

def dossier_execution(job, sorties):
    base = Path(sorties) if sorties else SORTIES_DEFAUT / job["nom"]
    # Horodatage + numéro de processus : deux fils qui lancent le même job dans la même seconde ne se heurtent pas
    # (mesuré le 06/12/2026 : le second envoi s'arrêtait sur un dossier déjà existant).
    execution = base / f"{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    execution.mkdir(parents=True, exist_ok=False)
    return execution


def envoyer(dossier_job, *, sorties=None, verbeux=print):
    dossier, job = lire_job(dossier_job)
    code, empreinte = paquet_code(dossier)
    proprio = proprietaire()
    if job["machine_shape"]:
        q = quota()
        if q["gpu_restant_s"] < job["duree_max_s"]:
            raise SystemExit(f"kaggle_lourd: quota GPU restant {q['gpu_restant_s'] / 3600:.1f} h < durée demandée "
                             f"{job['duree_max_s'] / 3600:.1f} h (renouvellement {q['renouvellement']}) : "
                             "réduire duree_max_min ou attendre")
    execution = dossier_execution(job, sorties)
    dataset = entrees_sha = None
    entrees = dossier / "entrees"
    if entrees.is_dir() and any(p.is_file() for p in entrees.rglob("*")):
        verbeux(f"kaggle_lourd: publication des entrées en dataset privé…")
        dataset, entrees_sha = publier_entrees(entrees, f"{proprio}/" + slug_borne(f"aurora-lourd-{job['nom']}-entrees"))
    meta = construire_noyau(execution / "noyau", proprio, job, code, empreinte, dataset, entrees_sha)
    reponse = api().kernels_push(str(execution / "noyau"), timeout=str(job["duree_max_s"]), acc=job["machine_shape"] or None)
    erreur = getattr(reponse, "error", None)
    if erreur:
        raise SystemExit(f"kaggle_lourd: Kaggle refuse le noyau {meta['id']} : {erreur}")
    envoi = {"job": job["nom"], "dossier_job": str(dossier), "noyau": reponse.ref or meta["id"], "url": reponse.url,
             "version": reponse.version_number, "accelerateur": job["machine_shape"], "duree_max_s": job["duree_max_s"],
             "dataset": dataset, "code_sha256": empreinte, "envoye": dt.datetime.now().isoformat(timespec="seconds")}
    # La référence utilisée ensuite est « proprio/slug » : la version courante est celle qui vient d'être poussée.
    envoi["reference"] = meta["id"]
    trouve = re.search(r"/code/([^/?#]+/[^/?#]+)", str(reponse.url or ""))
    if trouve and trouve.group(1).lower() != meta["id"].lower():
        # L'URL rendue par Kaggle fait foi sur l'identifiant réellement créé.
        verbeux(f"kaggle_lourd: Kaggle a créé {trouve.group(1)} et non {meta['id']} : suivi de {trouve.group(1)}")
        envoi["reference"] = trouve.group(1)
    (execution / "envoi.json").write_text(json.dumps(envoi, indent=1, ensure_ascii=False), encoding="utf-8")
    verbeux(f"kaggle_lourd: envoyé {envoi['reference']} v{envoi['version']} ({job['machine_shape'] or 'CPU'}) → {envoi['url']}")
    return execution


def lire_envoi(execution):
    chemin = Path(execution) / "envoi.json"
    if not chemin.is_file():
        raise SystemExit(f"kaggle_lourd: {chemin} absent (ce n'est pas un dossier d'exécution)")
    return json.loads(chemin.read_text(encoding="utf-8"))


def attendre(execution, *, pas_s=60, verbeux=print):
    envoi = lire_envoi(execution)
    limite = time.monotonic() + envoi["duree_max_s"] + 3 * 3600       # file d'attente comprise
    dernier = None
    while True:
        try:
            courant = etat(envoi["reference"])
        except Exception as exc:                                       # réseau : on réessaie, sans conclure
            courant = {"statut": "inconnu", "echec": str(exc)[:200]}
        if courant["statut"] != dernier:
            verbeux(f"kaggle_lourd: {envoi['reference']} {courant['statut']} {courant['echec']}".rstrip())
            dernier = courant["statut"]
        if courant["statut"] not in {"queued", "running", "inconnu", "new", "pending"}:
            return courant
        if time.monotonic() > limite:
            raise SystemExit(f"kaggle_lourd: {envoi['reference']} toujours {courant['statut']} après le délai")
        time.sleep(pas_s)


def recuperer(execution, *, statut=None, verbeux=print):
    execution = Path(execution)
    envoi = lire_envoi(execution)
    cible = execution / "sorties"
    # Déjà rapatrié et vérifié : un second rapatriement (un fil qui relance « recuperer » pendant le suivi du
    # répartiteur, 06/12/2026) effaçait les bonnes sorties et écrivait « aucun reçu » par-dessus le bon résultat.
    deja = execution / "resultat.json"
    if (cible / "_aurora_recu.json").is_file() and deja.is_file():
        precedent = json.loads(deja.read_text(encoding="utf-8"))
        if precedent.get("fichiers") is not None:
            verbeux(f"kaggle_lourd: sorties déjà rapatriées et vérifiées → {cible}")
            return precedent
    if cible.exists():
        shutil.rmtree(cible)
    brut = execution / "_brut"
    brut.mkdir(exist_ok=True)
    api().kernels_output(envoi["reference"], path=str(brut), force=True, quiet=True)
    racine = brut / "sorties"
    recu_chemin = racine / "_aurora_recu.json"
    if not recu_chemin.is_file():
        lignes = journal(envoi["reference"], fenetre_s=5)
        (execution / "journal_distant.txt").write_text("\n".join(lignes), encoding="utf-8")
        resultat = {"ok": False, "statut": statut, "erreur": "aucun reçu : le noyau n'a pas atteint son amorce",
                    "journal": str(execution / "journal_distant.txt")}
        (execution / "resultat.json").write_text(json.dumps(resultat, indent=1, ensure_ascii=False), encoding="utf-8")
        return resultat
    return verifier_sorties(execution, racine, statut=statut, verbeux=verbeux)


def verifier_sorties(execution, racine, *, statut=None, verbeux=print):
    """Déplace les sorties rapatriées dans execution/sorties après les avoir vérifiées contre le reçu distant."""
    execution, racine = Path(execution), Path(racine)
    cible = execution / "sorties"
    recu = json.loads((racine / "_aurora_recu.json").read_text(encoding="utf-8"))
    differents = [n for n, info in recu["fichiers"].items()
                  if not (racine / n).is_file() or sha256(racine / n) != info["sha256"]]
    shutil.move(str(racine), str(cible))
    shutil.rmtree(execution / "_brut", ignore_errors=True)
    if differents:
        raise SystemExit(f"kaggle_lourd: {len(differents)} sorties différentes du reçu distant, ex. {differents[:3]}")
    if recu["octets_total"] > 0.9 * SORTIES_MAX_OCTETS:
        verbeux(f"kaggle_lourd: ATTENTION sorties {recu['octets_total'] / 1e9:.1f} Go, proches de la limite de 20 Go")
    resultat = {"ok": recu["code_sortie"] == 0 and not recu.get("erreur"), "statut": statut,
                "code_sortie": recu["code_sortie"], "erreur": recu.get("erreur"), "duree_s": recu["duree_s"],
                "materiel": recu.get("materiel"), "fichiers": len(recu["fichiers"]), "octets": recu["octets_total"],
                "sorties": str(cible), "journal": str(cible / "_aurora_journal.txt")}
    (execution / "resultat.json").write_text(json.dumps(resultat, indent=1, ensure_ascii=False), encoding="utf-8")
    verbeux(f"kaggle_lourd: rapatrié {resultat['fichiers']} fichiers ({resultat['octets'] / 1e6:.1f} Mo), "
            f"code {resultat['code_sortie']}, vérifiés contre le reçu → {cible}")
    return resultat


# ------------------------------------------------------------------------------------------------------------- Colab

# Colab (API officielle du 17/11/2026 et son outil « google-colab-cli ») : une VM GPU gratuite (T4 15 Go) est allouée,
# l'amorce y tourne dans le noyau, puis la VM est rendue. La connexion Google est faite une fois (jeton au trousseau).
# Les chemins de upload/download sont relatifs à la RACINE du serveur Jupyter de la VM (« / », mesuré le 06/12/2026),
# pas à /content ; un dossier parent absent fait échouer le téléversement (erreur 500).
# Mémoire de chaque carte, lue par nvidia-smi sur les VM obtenues (06/12/2026).
MEMOIRE_CARTE_MO = {"T4": 15360, "L4": 23034, "A100": 40960, "G4": 97887}
COLAB_MORCEAU = int(os.environ.get("AURORA_COLAB_MORCEAU_MO", "24")) * 1024 * 1024
COLAB_GPU = {"t4x2": "T4", "t4": "T4", "p100": "T4", "l4": "L4", "aucun": None}


def colab_bin():
    chemin = os.environ.get("AURORA_COLAB_CLI") or str(Path.home() / ".venvs" / "colab-cli" / "bin" / "colab")
    return chemin if Path(chemin).is_file() else shutil.which("colab")


# Deuxième compte Google (05/12/2026) : celui de Juan qui a droit à la G4 est rangé sous un profil à part
# (scripts/colab_profil.py), pour garder les deux comptes connectés en même temps.
PROFIL_G4 = os.environ.get("AURORA_COLAB_G4_PROFIL", "g4")
# Cartes de ce compte (H100 refusée le 06/12/2026). L'A100 d'abord : une demande de G4 expire souvent au bout de
# 15 min et, tant qu'elle pèse côté serveur, l'A100 et la L4 sont refusées aussi (06/12/2026, 2 h 14 à 3 h 14 : trois
# rondes perdues ; A100 accordée aussitôt, demandée seule). La G4 reste tentée en dernier.
CARTES_G4 = [c for c in os.environ.get("AURORA_COLAB_G4_CARTES", "A100,L4,G4").split(",") if c]


def colab(*args, timeout=600, flux=False, profil="defaut"):
    """Appelle l'outil Colab sans terminal : une demande de connexion échoue au lieu d'attendre une saisie."""
    binaire = colab_bin()
    if not binaire:
        raise SystemExit("kaggle_lourd: outil Colab absent (python3 -m venv ~/.venvs/colab-cli && "
                         "~/.venvs/colab-cli/bin/pip install google-colab-cli)")
    commande = [binaire] if profil == "defaut" else [str(Path(binaire).parent / "python"),
                                                     str(RACINE / "scripts" / "colab_profil.py"), profil]
    if flux:
        return subprocess.Popen([*commande, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1)
    return subprocess.run([*commande, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)


def colab_pret(profil="defaut"):
    """Vrai si l'outil Colab est installé ET connecté au compte Google du profil (aucune saisie n'est demandée)."""
    if not colab_bin():
        return False
    try:
        r = colab("sessions", timeout=90, profil=profil)
    except Exception:
        return False
    return r.returncode == 0 and "authorization code" not in (r.stdout + r.stderr).lower()


def lancer_colab(dossier_job, *, sorties=None, verbeux=print, profil="defaut", gpu=None):
    dossier, job = lire_job(dossier_job)
    if not colab_pret(profil):
        connexion = ("~/.venvs/colab-cli/bin/colab sessions" if profil == "defaut"
                     else f"~/.venvs/colab-cli/bin/python scripts/colab_profil.py {profil} sessions")
        raise SystemExit(f"kaggle_lourd: Colab (profil {profil}) n'est pas connecté : lancer une fois « {connexion} » "
                         "dans un terminal et coller le code Google")
    code, empreinte = paquet_code(dossier)
    execution = dossier_execution(job, sorties)
    session = f"aurora-{job['nom']}-{execution.name}"[:60]
    entete = {k: job[k] for k in ("nom", "entree", "arguments", "pip", "hf", "duree_max_s")}
    entrees = dossier / "entrees"
    archive_locale = None
    if entrees.is_dir() and any(p.is_file() for p in entrees.rglob("*")):
        archive_locale = execution / "entrees.tar"
        fichiers = {str(p.relative_to(entrees)): p.stat().st_size for p in sorted(entrees.rglob("*")) if p.is_file()}
        with tarfile.open(archive_locale, "w") as archive:
            for nom in fichiers:
                archive.add(entrees / nom, arcname=nom)
            marque = json.dumps({"fichiers": fichiers}).encode()
            info = tarfile.TarInfo("_aurora_entrees.json")
            info.size = len(marque)
            archive.addfile(info, io.BytesIO(marque))
        entete["archive_entrees"] = "/content/aurora_entrees.tar"
        taille = archive_locale.stat().st_size
        if taille > COLAB_MORCEAU:
            morceaux_entrees = []
            with open(archive_locale, "rb") as f:
                for i in range((taille + COLAB_MORCEAU - 1) // COLAB_MORCEAU):
                    local = execution / f"entrees.tar.{i:04d}"
                    local.write_bytes(f.read(COLAB_MORCEAU))
                    morceaux_entrees.append((local, f"content/aurora_entrees.tar.{i:04d}"))
            entete["parties_entrees"] = [f"/{d}" for _, d in morceaux_entrees]
        else:
            morceaux_entrees = [(archive_locale, "content/aurora_entrees.tar")]
    source = (AMORCE.replace("__JOB__", repr(entete)).replace("__PLATEFORME__", repr("colab"))
              .replace("__SHA__", repr(empreinte)).replace("__CODE__", repr(base64.b64encode(code).decode())))
    amorce = execution / "noyau" / "aurora_lourd_colab.py"
    amorce.parent.mkdir(parents=True)
    amorce.write_text(source, encoding="utf-8")
    gpu = gpu or COLAB_GPU.get(job["accelerateur"], job["accelerateur"])
    envoi = {"job": job["nom"], "plateforme": "colab", "profil": profil, "session": session, "accelerateur": gpu,
             "duree_max_s": job["duree_max_s"], "code_sha256": empreinte, "envoye": dt.datetime.now().isoformat(timespec="seconds")}
    (execution / "envoi.json").write_text(json.dumps(envoi, indent=1, ensure_ascii=False), encoding="utf-8")
    statut, t0 = "error", time.time()
    try:
        # Une liste de cartes est essayée dans l'ordre : la G4 du second compte peut être occupée (une seule à la fois,
        # refus « precondition failed » mesuré le 06/12/2026) alors que l'A100 et la L4 du même compte sont libres.
        refus = []
        cartes = list(gpu) if isinstance(gpu, (list, tuple)) else [gpu]
        # Une carte trop petite pour la mémoire déclarée du job n'est pas demandée (06/12/2026 : un job qui exige plus
        # de 23 Go a reçu une L4 et s'est arrêté au bout de 2 s, « VRAM insuffisante »).
        if job.get("carte_mo"):
            cartes = [c for c in cartes if not c or MEMOIRE_CARTE_MO.get(c, 10 ** 9) >= int(job["carte_mo"])]
            if not cartes:
                raise SystemExit(f"kaggle_lourd: aucune carte de ce compte n'a {job['carte_mo']} Mio")
        for carte in cartes:
            r = colab("new", "-s", session, *(["--gpu", carte] if carte else []), timeout=900, profil=profil)
            if r.returncode == 0:
                gpu = carte
                break
            refus.append(f"{carte or 'CPU'} : {(r.stdout + r.stderr).strip()[-200:]}")
        else:
            raise SystemExit("kaggle_lourd: Colab refuse toutes les VM demandées : " + " | ".join(refus))
        envoi["accelerateur"] = gpu
        (execution / "envoi.json").write_text(json.dumps(envoi, indent=1, ensure_ascii=False), encoding="utf-8")
        verbeux(f"kaggle_lourd: VM Colab {gpu or 'CPU'} allouée ({session})")
        if archive_locale:
            # Un seul envoi de 138 Mo vers la T4 a coupé en SSLEOFError (06/12/2026) et deux vers l'A100 ont expiré : les
            # entrées partent en morceaux de COLAB_MORCEAU octets, chacun réessayé, recollés par l'amorce sur la VM.
            for i, (local, distant) in enumerate(morceaux_entrees):
                for essai in range(4):
                    r = colab("upload", "-s", session, str(local), distant, timeout=1800, profil=profil)
                    if r.returncode == 0:
                        break
                    verbeux(f"kaggle_lourd: morceau {i + 1}/{len(morceaux_entrees)} refusé (essai {essai + 1}), nouvel essai")
                    time.sleep(10 * (essai + 1))
                else:
                    raise SystemExit(f"kaggle_lourd: téléversement des entrées refusé : {(r.stdout + r.stderr).strip()[-400:]}")
                if local != archive_locale:
                    local.unlink()
        t_exec = time.time()       # l'allocation et le téléversement ne mangent pas la durée du job
        processus = colab("exec", "-s", session, "-f", str(amorce), "--timeout", "0", flux=True, profil=profil)
        with open(execution / "journal_distant.txt", "w") as journal_local:
            for ligne in processus.stdout:
                sys.stdout.write(ligne)
                journal_local.write(ligne)
                # L'amorce arrête le job avant duree_max_s et archive ses sorties ; le poste ne coupe qu'en dernier
                # recours, une fois cette marge passée (VM muette).
                if time.time() - t_exec > job["duree_max_s"] + 1200:
                    processus.kill()
                    verbeux("kaggle_lourd: VM Colab muette au-delà de la durée maximale, arrêt")
                    break
        code_exec = processus.wait()
        statut = "complete" if code_exec == 0 else "error"
        brut = execution / "_brut"
        brut.mkdir()
        r = colab("download", "-s", session, "content/aurora/sorties.tar", str(brut / "sorties.tar"), timeout=7200, profil=profil)
        if r.returncode or not (brut / "sorties.tar").is_file():
            resultat = {"ok": False, "ou": "colab", "statut": statut, "erreur": "sorties non rapatriées : "
                        + (r.stdout + r.stderr).strip()[-300:], "journal": str(execution / "journal_distant.txt")}
            (execution / "resultat.json").write_text(json.dumps(resultat, indent=1, ensure_ascii=False), encoding="utf-8")
            return execution, resultat
        try:
            with tarfile.open(brut / "sorties.tar") as archive:
                archive.extractall(brut, filter="data")
        except (tarfile.ReadError, EOFError) as exc:
            # Archive tronquée : ce qui est lisible reste sur le disque, et le résultat le dit au lieu de disparaître
            # sans resultat.json.
            resultat = {"ok": False, "ou": "colab", "statut": statut, "erreur": f"archive des sorties tronquée ({exc}) ; "
                        f"extrait partiel sous {brut / 'sorties'}", "journal": str(execution / "journal_distant.txt")}
            (execution / "resultat.json").write_text(json.dumps(resultat, indent=1, ensure_ascii=False), encoding="utf-8")
            return execution, resultat
        (brut / "sorties.tar").unlink()
        resultat = verifier_sorties(execution, brut / "sorties", statut=statut, verbeux=verbeux)
        resultat["ou"] = "colab" if profil == "defaut" else f"colab-{profil}"
        (execution / "resultat.json").write_text(json.dumps(resultat, indent=1, ensure_ascii=False, default=str),
                                                  encoding="utf-8")
        return execution, resultat
    finally:
        arret = colab("stop", "-s", session, timeout=300, profil=profil)
        verbeux(f"kaggle_lourd: VM Colab rendue ({'ok' if arret.returncode == 0 else arret.stderr.strip()[-200:]})")


# --------------------------------------------------------------------------------------------------------- mode local

def verrou_fichier():
    return Path(os.environ.get("AURORA_VERROU_LOURD", VERROU_DEFAUT))


def script_verrou():
    chemin = Path(os.environ.get("AURORA_VERROU_LOURD_SCRIPT", RACINE / "scripts" / "verrou_lourd.sh"))
    return chemin if chemin.is_file() else None


def carte_locale_libre(job):
    """Vrai si le verrou lourd est libre maintenant ET que la carte a la mémoire demandée."""
    chemin = verrou_fichier()
    if chemin.exists():
        with open(chemin, "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(f, fcntl.LOCK_UN)
            except OSError:
                return False
    if not job["machine_shape"]:
        return True
    try:
        libre, total = (int(x) for x in subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=30).stdout.splitlines()[0].split(","))
    except Exception:
        return False
    besoin = int(job["carte_mo"]) if job.get("carte_mo") else total - 1024
    return libre >= besoin


def lancer_local(dossier_job, *, sorties=None, verbeux=print):
    dossier, job = lire_job(dossier_job)
    execution = dossier_execution(job, sorties)
    cible = execution / "sorties"
    temp = execution / "_temp"
    for d in (cible, temp):
        d.mkdir(parents=True)
    env = dict(os.environ, AURORA_SORTIES=str(cible), AURORA_TEMP=str(temp), AURORA_DISTANT="local",
               AURORA_ENTREES=str(dossier / "entrees"), AURORA_POIDS=os.environ.get("AURORA_POIDS", str(temp / "poids")))
    if job["hf"]:
        try:
            from huggingface_hub import snapshot_download
        except ImportError:
            raise SystemExit("kaggle_lourd: huggingface_hub absent de ce Python : lancer avec .venv/bin/python")
        for depot in job["hf"]:
            snapshot_download(repo_id=depot["depot"], repo_type=depot.get("type", "model"), revision=depot.get("revision"),
                              allow_patterns=depot.get("motifs"), local_dir=str(Path(env["AURORA_POIDS"]) / depot["depot"]))
    # Le job local tourne dans l'environnement Python du dépôt (torch, trimesh…), pas forcément celui qui lance ce
    # script (le Python système porte le client Kaggle) : AURORA_PYTHON_LOCAL, sinon .venv du dépôt, sinon l'actuel.
    venv = RACINE / ".venv" / "bin" / "python"
    python = os.environ.get("AURORA_PYTHON_LOCAL") or (str(venv) if venv.is_file() else sys.executable)
    commande = [python, "-u", job["entree"], *job["arguments"]]
    verrou = script_verrou()
    if verrou:
        options = ["--nom", f"kaggle_lourd local {job['nom']}"]
        if job.get("ram"):
            options += ["--ram", str(job["ram"])]
        options += ["--carte", str(job["carte_mo"] if job.get("carte_mo") is not None else ("tout" if job["machine_shape"] else 0))]
        commande = ["bash", str(verrou), *options, "--", *commande]
    else:
        verbeux("kaggle_lourd: ATTENTION scripts/verrou_lourd.sh absent : exécution locale sans le verrou commun")
    t0 = time.time()
    with open(cible / "_aurora_journal.txt", "w") as journal_local:
        processus = subprocess.Popen(commande, cwd=str(dossier), env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, bufsize=1)
        for ligne in processus.stdout:
            sys.stdout.write(ligne)
            journal_local.write(ligne)
        code = processus.wait()
    shutil.rmtree(temp, ignore_errors=True)
    resultat = {"ok": code == 0, "ou": "local", "code_sortie": code, "duree_s": round(time.time() - t0, 1),
                "sorties": str(cible), "journal": str(cible / "_aurora_journal.txt")}
    (execution / "resultat.json").write_text(json.dumps(resultat, indent=1, ensure_ascii=False), encoding="utf-8")
    return execution, resultat


def est_gros(job):
    """Un gros calcul (déclaré « gros », ou plus de 15 Go de carte exigés) va d'abord sur la plus grosse carte."""
    return bool(job.get("gros")) or (job.get("carte_mo") or 0) > 15000


def choisir(job, verbeux=print):
    """Ordre « auto » : un gros calcul va d'abord sur la G4 du second compte Colab ; sinon la carte du poste si elle est
    libre, puis Kaggle si son quota couvre la durée, puis Colab T4, puis la G4 ; sinon le poste, qui attend son tour au
    verrou commun (un gros calcul refusé partout attend aussi le poste)."""
    g4 = None
    if est_gros(job):
        g4 = colab_pret(PROFIL_G4)
        if g4:
            return "colab-g4", "gros calcul, G4 connectée"
    if carte_locale_libre(job):
        return "local", "carte locale libre"
    try:
        if not job["machine_shape"] or quota()["gpu_restant_s"] >= job["duree_max_s"]:
            return "kaggle", "carte locale prise, quota Kaggle suffisant"
        raison = "quota Kaggle insuffisant"
    except BaseException as exc:
        raison = f"Kaggle injoignable ({str(exc)[:80]})"
    if colab_pret():
        return "colab", f"carte locale prise, {raison}"
    if g4 is None and colab_pret(PROFIL_G4):
        return "colab-g4", f"carte locale prise, {raison}, Colab T4 non connecté"
    return "local", f"carte locale prise, {raison}, Colab non connecté : attente du verrou"


def lancer(dossier_job, *, ou="auto", sorties=None, verbeux=print):
    _, job = lire_job(dossier_job)
    if ou == "auto":
        ou, raison = choisir(job)
        verbeux(f"kaggle_lourd: {raison} → exécution {ou}")
    if ou == "local":
        return lancer_local(dossier_job, sorties=sorties, verbeux=verbeux)
    if ou == "colab":
        return lancer_colab(dossier_job, sorties=sorties, verbeux=verbeux)
    if ou == "colab-g4":
        return lancer_colab(dossier_job, sorties=sorties, verbeux=verbeux, profil=PROFIL_G4, gpu=CARTES_G4)
    execution = envoyer(dossier_job, sorties=sorties, verbeux=verbeux)
    final = attendre(execution, verbeux=verbeux)
    resultat = recuperer(execution, statut=final["statut"], verbeux=verbeux)
    resultat["ou"] = "kaggle"
    return execution, resultat


# --------------------------------------------------------------------------------------------------------------- CLI

def main(argv=None):
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sous = parseur.add_subparsers(dest="commande", required=True)
    sous.add_parser("quota")
    p = sous.add_parser("lancer")
    p.add_argument("job")
    p.add_argument("--ou", choices=("auto", "kaggle", "colab", "colab-g4", "local"), default="auto")
    p.add_argument("--sorties")
    p = sous.add_parser("envoyer")
    p.add_argument("job")
    p.add_argument("--sorties")
    for nom in ("etat", "journal", "attendre", "recuperer", "annuler"):
        sous.add_parser(nom).add_argument("execution")
    a = parseur.parse_args(argv)
    if a.commande == "quota":
        q = quota()
        print(json.dumps({**q, "gpu_restant_h": round(q["gpu_restant_s"] / 3600, 2), "colab_connecte": colab_pret(),
                          "colab_g4_connecte": colab_pret(PROFIL_G4)},
                         ensure_ascii=False))
        return 0
    if a.commande == "lancer":
        execution, resultat = lancer(a.job, ou=a.ou, sorties=a.sorties)
        print(json.dumps({"execution": str(execution), **resultat}, ensure_ascii=False, default=str))
        return 0 if resultat["ok"] else 1
    if a.commande == "envoyer":
        print(envoyer(a.job, sorties=a.sorties))
        return 0
    envoi = lire_envoi(a.execution)
    if a.commande == "etat":
        print(json.dumps(etat(envoi["reference"]), ensure_ascii=False))
    elif a.commande == "journal":
        print("\n".join(journal(envoi["reference"])))
    elif a.commande == "attendre":
        final = attendre(a.execution)
        resultat = recuperer(a.execution, statut=final["statut"])
        print(json.dumps(resultat, ensure_ascii=False, default=str))
        return 0 if resultat["ok"] else 1
    elif a.commande == "recuperer":
        resultat = recuperer(a.execution, statut=etat(envoi["reference"])["statut"])
        print(json.dumps(resultat, ensure_ascii=False, default=str))
        return 0 if resultat["ok"] else 1
    elif a.commande == "annuler":
        print(json.dumps(annuler(envoi["reference"]), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
