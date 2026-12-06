#!/usr/bin/env python3
"""Répartiteur des machines de calcul : la carte du poste, Kaggle (2×T4, et processeur), Colab T4, Colab G4/A100/L4.

Pourquoi (06/12/2026) : les fils du projet 3D attendaient la carte du poste à la file de scripts/verrou_lourd.sh (sept
calculs à 1 h 50) pendant que les trois machines distantes, connectées et gratuites, ne faisaient rien. Les fils lancent
déjà eux-mêmes des calculs distants avec scripts/kaggle_lourd.py ; ce répartiteur ne les remplace pas, il voit TOUT ce
qui tourne (y compris ce qu'un fil a lancé directement) et remplit les machines libres avec la file commune.

File commune (un dossier par demande, sous application/output/calcul_distant/repartiteur/) :
    file/<id>/       demande en attente : copie du dossier de job (job.json, code, entrees/ en liens physiques)
                     + demande.json (fil, cibles permises, empreinte, date)
    en_cours/<id>/   demande prise par une machine : lanceur.log, lanceur.pid, machine.json
    faits/<id>/      demande terminée : resultat.json (celui de kaggle_lourd) et execution/ (sorties rapatriées)

Pas de doublon : l'empreinte d'une demande est le SHA-256 du code empaqueté (même règle que kaggle_lourd) et de la liste
des entrées (nom, taille, SHA-256). Une demande dont l'empreinte est déjà en file, en cours, ou faite avec succès est
refusée, et la réponse donne le dossier où lire le résultat. Deux rondes simultanées ne prennent jamais la même demande :
la prise est un renommage atomique file/ → en_cours/, et la ronde tient un verrou exclusif.

Commandes :
    repartiteur.py etat                      occupation des quatre machines + file (texte) ; --json pour les fils
    repartiteur.py deposer JOB --fil NOM [--cibles kaggle,colab,colab-g4] [--priorite N]
                                             met un job portable dans la file ; affiche l'id et le dossier du résultat
    repartiteur.py reserve JOB --fil NOM [--cibles …]
                                             inscrit un banc permanent (variance, paramètres plus élevés) : relancé, au plus
                                             toutes les 2 h, dès qu'une machine est libre et que la file est vide
    repartiteur.py ronde                     une passe : clôt les demandes finies, puis envoie la file sur les machines libres
    repartiteur.py boucle [--pas 300]        rondes sans fin (service), une ligne de journal par événement
    repartiteur.py bilan                     bilan court d'occupation (pour le coordinateur)
    repartiteur.py resultat ID               état d'une demande et chemin de ses sorties

Règles de placement (le poste n'est jamais choisi : sa file appartient à verrou_lourd.sh, que les fils utilisent déjà) :
    - job sans carte (accelerateur « aucun ») : Kaggle processeur (ne consomme pas le quota GPU), au plus KAGGLE_CPU_MAX
      à la fois ; sinon Colab processeur ;
    - job « gros » (champ gros, ou carte_mo > 15000) : Colab G4/A100/L4 du second compte, sinon il attend ;
    - autre job à carte : Kaggle 2×T4 si aucun job GPU Kaggle ne tourne et que le quota couvre sa durée, sinon Colab T4,
      sinon le second compte Colab ;
    - une machine est occupée dès qu'elle porte une session, qu'elle vienne du répartiteur ou d'un fil.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE / "scripts"))
import kaggle_lourd as kl  # noqa: E402

BASE = Path(os.environ.get("AURORA_REPARTITEUR", RACINE / "application" / "output" / "calcul_distant" / "repartiteur"))
FILE, EN_COURS, FAITS = BASE / "file", BASE / "en_cours", BASE / "faits"
# Réserve : bancs permanents des chantiers (répétitions pour la variance, paramètres plus élevés). Quand la file est vide
# et qu'une machine reste libre, la ronde en remet un en file (le moins récemment lancé), pour qu'aucune machine ne dorme.
RESERVE = BASE / "reserve"
RESERVE_ESPACEMENT_H = float(os.environ.get("AURORA_REPARTITEUR_RESERVE_ESPACEMENT_H", "2"))
JOURNAL = BASE / "journal.log"
VERROU_RONDE = BASE / "ronde.verrou"
VERROU_JOURNAL = RACINE / "application" / "output" / "3d" / "juge" / "verrou_lourd" / "journal.log"
FILE_VERROU = Path(str(kl.VERROU_DEFAUT) + ".file")
# Kaggle : 5 sessions processeur simultanées (06/12/2026 : refus « Maximum batch CPU session count of 5 reached ») ; un refus
# « session count » remet la machine au repos.
KAGGLE_CPU_MAX = int(os.environ.get("AURORA_REPARTITEUR_KAGGLE_CPU_MAX", "5"))
# Kaggle refuse un troisième noyau GPU : « Maximum batch GPU session count of 2 reached » (06/12/2026).
KAGGLE_GPU_MAX = int(os.environ.get("AURORA_REPARTITEUR_KAGGLE_GPU_MAX", "2"))
# Colab : une carte à la fois par compte. Le second compte (1 480 unités) refuse A100 et L4 tant qu'il tient une G4
# (mesuré le 06/12/2026 à 2 h 33, après trois rondes de refus) ; kaggle_lourd y essaie G4, puis A100, puis L4.
COLAB_GPU_MAX = int(os.environ.get("AURORA_REPARTITEUR_COLAB_GPU_MAX", "1"))
COLAB_G4_GPU_MAX = int(os.environ.get("AURORA_REPARTITEUR_COLAB_G4_GPU_MAX", "1"))
# Sessions simultanées par compte Colab, processeur compris (mesuré le 06/12/2026 sur le compte gratuit).
COLAB_SESSIONS_MAX = int(os.environ.get("AURORA_REPARTITEUR_COLAB_SESSIONS_MAX", "2"))
KAGGLE_FILE_MAX_MIN = float(os.environ.get("AURORA_REPARTITEUR_KAGGLE_FILE_MAX_MIN", "15"))
FENETRE_KAGGLE_H = 13          # une session Kaggle dure 12 h au plus : au-delà de 13 h, un noyau ne peut plus tourner
PYTHON_KAGGLE = os.environ.get("AURORA_REPARTITEUR_PYTHON", "/usr/bin/python3")   # le client kaggle vit là


def maintenant():
    return dt.datetime.now().isoformat(timespec="seconds")


def journaliser(texte):
    BASE.mkdir(parents=True, exist_ok=True)
    ligne = f"{maintenant()} {texte}"
    with open(JOURNAL, "a", encoding="utf-8") as f:
        f.write(ligne + "\n")
    print(ligne, flush=True)


def lire_json(chemin, defaut=None):
    try:
        return json.loads(Path(chemin).read_text(encoding="utf-8"))
    except Exception:
        return defaut


def ecrire_json(chemin, donnees):
    chemin = Path(chemin)
    tmp = chemin.with_name(chemin.name + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(donnees, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(chemin)


# --------------------------------------------------------------------------------------------------- empreinte, dépôt

def empreinte(dossier):
    _, code_sha = kl.paquet_code(Path(dossier))
    h = hashlib.sha256(code_sha.encode())
    entrees = Path(dossier) / "entrees"
    if entrees.is_dir():
        for p in sorted(entrees.rglob("*")):
            if p.is_file():
                h.update(f"{p.relative_to(entrees)}\0{p.stat().st_size}\0{kl.sha256(p)}\n".encode())
    return h.hexdigest()


def demandes(etage):
    if not etage.is_dir():
        return []
    sortie = []
    for d in sorted(etage.iterdir()):
        meta = lire_json(d / "demande.json")
        if d.is_dir() and meta:
            sortie.append((d, meta))
    return sortie


def copier_job(source, cible):
    """Copie le code ; les entrées passent en liens physiques (pas de copie des gros fichiers, même disque)."""
    def lier(src, dst):
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)
    shutil.copytree(source, cible, copy_function=lier,
                    ignore=shutil.ignore_patterns("__pycache__", ".git"), symlinks=False)


def inscrire_reserve(job, fil, cibles=None):
    """Range un banc permanent : il sera relancé quand une machine est libre et que la file est vide."""
    dossier, conf = kl.lire_job(job)
    RESERVE.mkdir(parents=True, exist_ok=True)
    cible = RESERVE / conf["nom"]
    if cible.exists():
        shutil.rmtree(cible)
    copier_job(dossier, cible)
    permises = [c for c in (cibles or ["kaggle", "colab", "colab-g4"]) if c in {"kaggle", "colab", "colab-g4"}]
    ecrire_json(cible / "reserve.json", {"fil": fil, "cibles": permises, "inscrit": maintenant(), "dernier": None})
    journaliser(f"RESERVE {conf['nom']} fil={fil} cibles={','.join(permises)}")
    return {"ok": True, "reserve": str(cible)}


def puiser_reserve(places):
    """Remet en file un banc de la réserve qu'une place libre peut prendre (le plus anciennement lancé d'abord)."""
    if not RESERVE.is_dir():
        return None
    limite = (dt.datetime.now() - dt.timedelta(hours=RESERVE_ESPACEMENT_H)).isoformat()
    # Un banc dont un job du même nom est déjà en file ou en cours n'est pas re-déposé : deposer() remplacerait ce
    # job (06/12/2026 à 6 h 51 : atlas-juge-banc ré-inscrit a arrêté son propre dépôt après 10 min de calcul).
    occupes = {str((m.get("job") or {}).get("nom")) for etage in (FILE, EN_COURS) for _, m in demandes(etage)}
    candidats = []
    for d in RESERVE.iterdir():
        meta = lire_json(d / "reserve.json")
        if not meta or (meta.get("dernier") or "") > limite or int(meta.get("echecs_consecutifs", 0)) >= 2:
            continue
        try:
            _, conf = kl.lire_job(d)
        except SystemExit:
            continue
        if conf.get("nom") in occupes:
            continue
        essai = {"job": {k: conf.get(k) for k in ("nom", "accelerateur", "duree_max_min", "gros", "carte_mo")},
                 "cibles": meta["cibles"]}
        if placer(essai, dict(places))[0]:
            candidats.append((meta.get("dernier") or "", d, meta))
    if not candidats:
        return None
    _, d, meta = min(candidats, key=lambda c: c[0])
    r = deposer(d, meta["fil"] + " (banc de réserve)", meta["cibles"], priorite=0, repetition=True)
    meta["dernier"] = maintenant()
    ecrire_json(d / "reserve.json", meta)
    return r


def deposer(job, fil, cibles=None, priorite=50, repetition=False):
    dossier, conf = kl.lire_job(job)
    cle = empreinte(dossier)
    for etage in (FILE, EN_COURS):
        for d, meta in demandes(etage):
            if meta.get("empreinte") == cle:
                return {"ok": False, "doublon": True, "id": d.name, "etat": etage.name,
                        "message": f"même job déjà {etage.name.replace('_', ' ')} ({meta.get('fil')})",
                        "resultat": str(FAITS / d.name)}
    for d, meta in ([] if repetition else demandes(FAITS)):
        res = lire_json(d / "resultat.json") or {}
        if meta.get("empreinte") == cle and res.get("ok"):
            return {"ok": False, "doublon": True, "id": d.name, "etat": "faits",
                    "message": f"même job déjà fait avec succès ({meta.get('fil')})", "resultat": str(d)}
    # Une répétition de banc ne remplace jamais rien : un job du même nom déjà en file ou en cours a la priorité.
    if repetition:
        for etage in (FILE, EN_COURS):
            for d, meta in demandes(etage):
                if (meta.get("job") or {}).get("nom") == conf["nom"]:
                    return {"ok": False, "doublon": True, "id": d.name, "etat": etage.name,
                            "message": f"job du même nom déjà {etage.name.replace('_', ' ')} : répétition sautée"}
    # Une nouvelle version d'un job encore en file le remplace (06/12/2026 : un fil a re-déposé ultratex avec Kaggle en
    # cible pendant que l'ancienne version, G4 seule, attendait encore : les deux ont tourné).
    for d, meta in demandes(FILE):
        if (meta.get("job") or {}).get("nom") == conf["nom"]:
            shutil.rmtree(d, ignore_errors=True)
            journaliser(f"REMPLACE {d.name} par une nouvelle version ({fil})")
    # Une version EN COURS est arrêtée proprement (SIGINT : kaggle_lourd rend sa VM Colab dans son « finally ») ; un fil
    # qui la tuait lui-même (SIGKILL, 06/12/2026 2 h 46) laissait un échec muet et pouvait laisser une VM allouée.
    for d, meta in demandes(EN_COURS):
        if (meta.get("job") or {}).get("nom") == conf["nom"]:
            machine = lire_json(d / "machine.json") or {}
            pid = machine.get("pid")
            meta["remplace_par"] = fil
            ecrire_json(d / "demande.json", meta)
            if machine.get("cible") == "kaggle":
                # Arrêter le suivi ne libère rien chez Kaggle (un noyau en file ne s'annule pas par l'API) et laissait
                # des noyaux orphelins qui occupaient les deux places GPU (06/12/2026 : 7 h en file). Le suivi
                # continue jusqu'à la fin du noyau ; son résultat est rangé, noté « remplacé ».
                journaliser(f"REMPLACE {d.name} (Kaggle : suivi gardé jusqu'à sa fin) par une nouvelle version ({fil})")
                continue
            if pid and vivant(pid):
                try:
                    os.kill(pid, signal.SIGINT)
                except OSError:
                    pass
            journaliser(f"REMPLACE {d.name} (en cours, arrêt propre) par une nouvelle version ({fil})")
    ident = f"{dt.datetime.now():%Y%m%d-%H%M%S}-{conf['nom']}"[:60]
    FILE.mkdir(parents=True, exist_ok=True)
    temp = FILE / f".{ident}.depot{os.getpid()}"
    copier_job(dossier, temp)
    permises = [c for c in (cibles or ["kaggle", "colab", "colab-g4"]) if c in {"kaggle", "colab", "colab-g4"}]
    ecrire_json(temp / "demande.json", {"id": ident, "fil": fil, "source": str(dossier), "empreinte": cle,
                                        "cibles": permises, "priorite": int(priorite), "depose": maintenant(),
                                        "job": {k: conf.get(k) for k in ("nom", "accelerateur", "duree_max_min", "gros",
                                                                         "carte_mo", "hf")}})
    temp.rename(FILE / ident)
    journaliser(f"DEPOT {ident} fil={fil} accel={conf['accelerateur']} cibles={','.join(permises)}")
    return {"ok": True, "id": ident, "file": str(FILE / ident), "resultat": str(FAITS / ident)}


# ----------------------------------------------------------------------------------------------------- occupation

def colab_sessions(profil):
    """Sessions Colab du profil : [{"nom", "materiel"}], ou None si l'outil ne répond pas."""
    try:
        r = kl.colab("sessions", timeout=120, profil=profil)
    except Exception:
        return None
    if r.returncode:
        return None
    sessions = []
    for ligne in (r.stdout + r.stderr).splitlines():
        m = re.match(r"\s*\[(.*?)\]\s+(\S+)\s*\|\s*Hardware:\s*([^|]+)", ligne)
        if m:
            sessions.append({"nom": m.group(1), "vm": m.group(2), "materiel": m.group(3).strip()})
    return sessions


def envois_connus():
    """envoi.json écrits par kaggle_lourd (sous calcul_distant/) : référence du noyau → accélérateur."""
    connus = {}
    for chemin in (RACINE / "application" / "output" / "calcul_distant").rglob("envoi.json"):
        e = lire_json(chemin) or {}
        if e.get("reference"):
            connus[e["reference"]] = e
    return connus


def kaggle_sessions():
    """Noyaux Kaggle du compte encore en file ou en marche (fenêtre de 13 h), avec leur accélérateur si connu."""
    a = kl.api()
    proprio = kl.proprietaire()
    limite = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=FENETRE_KAGGLE_H)
    connus = envois_connus()
    actifs = []
    for k in a.kernels_list(mine=True, page_size=40, sort_by="dateRun") or []:
        ref = getattr(k, "ref", "") or ""
        quand = getattr(k, "last_run_time", None) or getattr(k, "lastRunTime", None)
        if isinstance(quand, str):
            try:
                quand = dt.datetime.fromisoformat(quand.replace("Z", "+00:00"))
            except ValueError:
                quand = None
        if quand is not None:
            if quand.tzinfo is None:
                quand = quand.replace(tzinfo=dt.timezone.utc)
            if quand < limite:
                continue
        if not ref.startswith(proprio + "/"):
            continue
        try:
            statut = kl.etat(ref)["statut"]
        except Exception:
            statut = "inconnu"
        if statut in {"queued", "running", "new", "pending"}:
            accel = (connus.get(ref) or {}).get("accelerateur")
            envoye = (connus.get(ref) or {}).get("envoye")
            attente = ((dt.datetime.now() - dt.datetime.fromisoformat(envoye)).total_seconds() / 60) if envoye else (
                (dt.datetime.now(dt.timezone.utc) - quand).total_seconds() / 60 if quand else 0)
            actifs.append({"reference": ref, "statut": statut, "attente_min": round(attente),
                           "gpu": True if accel is None else bool(accel), "accelerateur": accel or "?"})
    return actifs


def poste():
    """Qui tient le verrou lourd du poste, et qui attend (lu dans son journal et sa file de tickets)."""
    tenu, attente = None, []
    lignes = VERROU_JOURNAL.read_text(encoding="utf-8", errors="replace").splitlines()[-400:] if VERROU_JOURNAL.is_file() else []
    debut, fin_ou_arret, attentes = {}, set(), {}
    for l in lignes:
        m = re.match(r"(\S+ \S+) pid=(\d+) nom=\"(.*?)\" (DEBUT|FIN|ATTENTE|ARRETEE)", l)
        if not m:
            continue
        quand, pid, nom, quoi = m.groups()
        if quoi == "DEBUT":
            debut[pid] = (quand, nom)
        elif quoi == "ATTENTE":
            attentes[pid] = (quand, nom)
        else:
            fin_ou_arret.add(pid)
    for pid, (quand, nom) in debut.items():
        if pid not in fin_ou_arret and Path(f"/proc/{pid}").exists():
            tenu = {"pid": int(pid), "nom": nom, "depuis": quand}
    for pid, (quand, nom) in attentes.items():
        if pid not in debut and pid not in fin_ou_arret and Path(f"/proc/{pid}").exists():
            attente.append({"pid": int(pid), "nom": nom, "depuis": quand})
    try:
        util, util_mem, total = (int(x) for x in subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=30).stdout.splitlines()[0].split(","))
        carte = {"utilisation_pct": util, "memoire_mio": util_mem, "total_mio": total}
    except Exception:
        carte = None
    return {"tenu": tenu, "attente": attente, "carte": carte}


def occupation():
    o = {"date": maintenant(), "poste": poste()}
    try:
        o["kaggle"] = {"sessions": kaggle_sessions(), "quota": kl.quota()}
    except BaseException as exc:
        o["kaggle"] = {"erreur": str(exc)[:200]}
    for profil, cle in (("defaut", "colab"), (kl.PROFIL_G4, "colab-g4")):
        s = colab_sessions(profil)
        o[cle] = {"sessions": s} if s is not None else {"erreur": "outil Colab muet ou profil déconnecté"}
    o["file"] = [{"id": d.name, **m} for d, m in demandes(FILE)]
    o["en_cours"] = [{"id": d.name, **m, "machine": lire_json(d / "machine.json")} for d, m in demandes(EN_COURS)]
    return o


def libres(o):
    """Places libres par machine, en tenant compte de tout ce qui tourne (fils et répartiteur)."""
    places = {}
    k = o.get("kaggle", {})
    if "sessions" in k:
        # Un noyau GPU « queued » compte toujours, même si plus personne ne le suit et que le site ne le montre pas
        # dans les noyaux actifs : Kaggle le compte dans sa limite de deux (mesuré le 06/12/2026 à 13 h : deux envois
        # refusés « Maximum batch GPU session count of 2 reached » avec deux noyaux en file depuis 2 et 7 h).
        gpu = sum(1 for s in k["sessions"] if s["gpu"])
        cpu = sum(1 for s in k["sessions"] if not s["gpu"])
        # Ce que le répartiteur vient d'envoyer peut ne pas encore apparaître côté Kaggle : on le compte aussi.
        vus = {s["reference"].split("/")[-1] for s in k["sessions"]}
        for e in o["en_cours"]:
            m = e.get("machine") or {}
            # Déjà visible côté Kaggle (son noyau porte le nom du job) : déjà compté dans les sessions ci-dessus.
            noyau = "aurora-lourd-" + str((e.get("job") or {}).get("nom", ""))
            if m.get("cible") == "kaggle" and noyau not in vus:
                if m.get("gpu"):
                    gpu += 1
                else:
                    cpu += 1
        places["kaggle-gpu"] = max(0, KAGGLE_GPU_MAX - gpu)
        # File GPU Kaggle bloquée (06/12/2026 : deux noyaux T4 « queued » près de 2 h la nuit) : tant qu'un noyau GPU
        # attend depuis plus de KAGGLE_FILE_MAX_MIN, aucun job à carte n'y est envoyé ; Colab prend le relais.
        # Un noyau orphelin (son job a été remplacé ou abandonné, et personne ne le suit) ne mesure plus la file : resté
        # « queued » 2 h 30 le 06/12/2026, il bloquait toute carte Kaggle. Seuls les noyaux d'un job suivi comptent ;
        # si la file est vraiment pleine, le prochain envoi attendra à son tour et rebloquera après KAGGLE_FILE_MAX_MIN.
        suivis = {"aurora-lourd-" + str((e.get("job") or {}).get("nom", "")) for e in o["en_cours"]}
        if any(s["gpu"] and s["statut"] == "queued" and s.get("attente_min", 0) > KAGGLE_FILE_MAX_MIN
               and s["reference"].split("/")[-1] in suivis for s in k["sessions"]):
            places["kaggle-gpu"] = 0
            places["kaggle-gpu-bloque"] = True
        places["kaggle-cpu"] = max(0, KAGGLE_CPU_MAX - cpu)
        places["kaggle-quota-s"] = k["quota"]["gpu_restant_s"]
    for cle, maxi in (("colab", COLAB_GPU_MAX), ("colab-g4", COLAB_G4_GPU_MAX)):
        c = o.get(cle, {})
        if "sessions" in c:
            noms = {s["nom"] for s in c["sessions"] if s["materiel"].upper() != "CPU"}
            # Un envoi du répartiteur pas encore visible côté Colab compte aussi (sa session porte le nom du job).
            en_vol = sum(1 for e in o["en_cours"] if (e.get("machine") or {}).get("cible") == cle
                         and (e.get("machine") or {}).get("gpu")
                         and not any((e.get("job") or {}).get("nom", "~") in n for n in noms))
            # Le compte Colab limite aussi le nombre TOTAL de sessions, processeur compris (06/12/2026 : deux sessions
            # processeur ouvertes par des fils, et la T4 comme le processeur refusés, « too many active sessions »).
            tous = {s["nom"] for s in c["sessions"]}
            en_vol_tous = sum(1 for e in o["en_cours"] if (e.get("machine") or {}).get("cible") == cle
                              and not any((e.get("job") or {}).get("nom", "~") in n for n in tous))
            restantes = max(0, COLAB_SESSIONS_MAX - len(tous) - en_vol_tous)
            places[cle + "-gpu"] = min(restantes, max(0, maxi - len(noms) - en_vol))
            places[cle + "-cpu"] = restantes
    for cle in au_repos():
        if cle in places:
            places[cle] = 0
    return places


# -------------------------------------------------------------------------------------------------------- ronde

FAMINE_H = float(os.environ.get("AURORA_REPARTITEUR_FAMINE_H", "4"))


def ordre_de_service(file, instant=None):
    """Ordre de la file : priorité, puis date de dépôt ; MAIS un job de priorité normale (>= 50) qui attend depuis plus
    de FAMINE_H heures passe devant tout job qui attend depuis moins longtemps, et les affamés passent du plus ancien au
    plus récent. Sans cela, un fil qui dépose à priorité haute toutes les deux heures affamait sans fin un fil à
    priorité normale (06/12/2026 : neuf jobs d'assemblages en file depuis 15 h 15, doublés à chaque place Kaggle).
    Les priorités volontairement basses (bancs de réserve, jobs mis en retrait) restent derrière."""
    instant = instant or dt.datetime.now()

    def attente_h(meta):
        try:
            return (instant - dt.datetime.fromisoformat(str(meta.get("depose")))).total_seconds() / 3600
        except ValueError:
            return 0.0

    def cle(dm):
        meta = dm[1]
        priorite = int(meta.get("priorite", 50))
        affame = priorite >= 50 and attente_h(meta) >= FAMINE_H
        return (0 if affame else 1, "" if not affame else meta.get("depose", ""), -priorite, meta.get("depose", ""))

    return sorted(file, key=cle)


def placer(meta, places):
    job = meta["job"]
    cibles = meta.get("cibles") or ["kaggle", "colab", "colab-g4"]
    gpu = (job.get("accelerateur") or "t4x2") != "aucun"
    duree_s = float(job.get("duree_max_min") or 120) * 60
    gros = bool(job.get("gros")) or (job.get("carte_mo") or 0) > 15000
    if not gpu:
        if "kaggle" in cibles and places.get("kaggle-cpu", 0) > 0:
            return "kaggle", False
        if "colab" in cibles and places.get("colab-cpu", 0) > 0:
            return "colab", False
        return None, False
    if gros:
        return ("colab-g4", True) if "colab-g4" in cibles and places.get("colab-g4-gpu", 0) > 0 else (None, True)
    if "kaggle" in cibles and places.get("kaggle-gpu", 0) > 0 and places.get("kaggle-quota-s", 0) >= duree_s:
        return "kaggle", True
    if "colab" in cibles and places.get("colab-gpu", 0) > 0:
        return "colab", True
    if "colab-g4" in cibles and places.get("colab-g4-gpu", 0) > 0:
        return "colab-g4", True
    return None, True


def lancer(dossier, meta, cible, gpu):
    execution = dossier / "execution"
    log = open(dossier / "lanceur.log", "a")
    p = subprocess.Popen([PYTHON_KAGGLE, "-u", str(RACINE / "scripts" / "kaggle_lourd.py"), "lancer", str(dossier),
                          "--ou", cible, "--sorties", str(execution)],
                         cwd=str(RACINE), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                         start_new_session=True)
    (dossier / "lanceur.pid").write_text(str(p.pid))
    ecrire_json(dossier / "machine.json", {"cible": cible, "gpu": gpu, "pid": p.pid, "lance": maintenant()})
    journaliser(f"LANCE {dossier.name} fil={meta.get('fil')} → {cible}{' GPU' if gpu else ' processeur'} (pid {p.pid})")


def vivant(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:   # un zombie de ce processus compte comme fini
        etat = Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0]
        return etat != "Z"
    except Exception:
        return True


REFUS_DE_MACHINE = ("Colab refuse toutes les VM", "Maximum batch GPU session count", "Maximum batch CPU session count",
                    "session count", "n'est pas connecté",
                    "quota GPU restant",
                    # Kaggle a monté une version précédente du dataset d'entrées : le noyau refuse de tourner
                    # dessus ; on relance après le repos, le temps que la nouvelle version se propage.
                    "version périmée du dataset",
                    # réseau ou service injoignable avant que le job ne tourne (06/12/2026 : 499 de Kaggle à la
                    # création du dataset d'entrées, coupure SSL d'un téléversement Colab)
                    "499 Client Error", "Server Error", "ConnectionError", "ReadTimeout", "SSLError",
                    "téléversement des entrées refusé")
ESSAIS_MAX = int(os.environ.get("AURORA_REPARTITEUR_ESSAIS_MAX", "8"))
REPOS_REFUS_MIN = float(os.environ.get("AURORA_REPARTITEUR_REPOS_REFUS_MIN", "15"))
REPOS = BASE / "repos.json"
DISQUE_MIN_GO = float(os.environ.get("AURORA_REPARTITEUR_DISQUE_MIN_GO", "8"))
REPOS_MAX_MIN = float(os.environ.get("AURORA_REPARTITEUR_REPOS_MAX_MIN", "120"))


def mettre_au_repos(cible, gpu, raison):
    repos = lire_json(REPOS, {}) or {}
    cle = f"{cible}-{'gpu' if gpu else 'cpu'}"
    # Refus répétés (06/12/2026 : T4 du compte gratuit refusée en boucle, quota du jour épuisé) : le repos double à
    # chaque refus consécutif, jusqu'à REPOS_MAX_MIN ; une réussite sur cette machine remet la série à zéro.
    serie = int((repos.get(cle) or {}).get("serie", 0)) + 1
    duree = min(REPOS_MAX_MIN, REPOS_REFUS_MIN * 2 ** (serie - 1))
    repos[cle] = {"jusqua": (dt.datetime.now() + dt.timedelta(minutes=duree)).isoformat(timespec="seconds"),
                  "raison": raison, "serie": serie, "duree_min": duree}
    ecrire_json(REPOS, repos)


def repos_fini(cible, gpu):
    repos = lire_json(REPOS, {}) or {}
    if repos.pop(f"{cible}-{'gpu' if gpu else 'cpu'}", None) is not None:
        ecrire_json(REPOS, repos)


def au_repos():
    maintenant_ = dt.datetime.now().isoformat()
    return {cle: v for cle, v in (lire_json(REPOS, {}) or {}).items() if v.get("jusqua", "") > maintenant_}


def clore():
    """Déplace en faits/ les demandes dont le lanceur est fini, avec le résultat de kaggle_lourd."""
    for d, meta in demandes(EN_COURS):
        machine = lire_json(d / "machine.json") or {}
        pid = machine.get("pid")
        if pid and vivant(pid):
            continue
        try:
            os.waitpid(pid, os.WNOHANG)
        except Exception:
            pass
        resultats = sorted((d / "execution").glob("*/resultat.json")) if (d / "execution").is_dir() else []
        res = lire_json(resultats[-1]) if resultats else None
        if res is None:
            texte = (d / "lanceur.log").read_text(errors="replace")[-1500:] if (d / "lanceur.log").is_file() else ""
            res = {"ok": False, "erreur": "lanceur fini sans resultat.json", "fin_du_journal": texte}
        texte_lanceur = (d / "lanceur.log").read_text(errors="replace")[-4000:] if (d / "lanceur.log").is_file() else ""
        refus = None if meta.get("remplace_par") else next((m for m in REFUS_DE_MACHINE
                                                                  if m in texte_lanceur + str(res.get("erreur") or "")), None)
        if not res.get("ok") and refus and int(meta.get("essais", 0)) < ESSAIS_MAX:
            # La machine n'a pas été obtenue (capacité Colab, places GPU Kaggle) : le job n'a pas tourné. Il retourne
            # en file, et la machine se repose REPOS_REFUS_MIN avant qu'on lui redemande quoi que ce soit.
            meta["essais"] = int(meta.get("essais", 0)) + 1
            ecrire_json(d / "demande.json", meta)
            mettre_au_repos(machine.get("cible"), machine.get("gpu"), refus)
            shutil.rmtree(d / "execution", ignore_errors=True)
            for f in ("machine.json", "lanceur.pid"):
                (d / f).unlink(missing_ok=True)
            (d / "lanceur.log").rename(d / f"lanceur.refus{meta['essais']}.log")
            d.rename(FILE / d.name)
            journaliser(f"REFUS {d.name} fil={meta.get('fil')} : {machine.get('cible')} non obtenue ({refus}) → "
                        f"retour en file (essai {meta['essais']}/{ESSAIS_MAX})")
            continue
        res["machine"] = machine.get("cible")
        if res.get("ok") or res.get("statut") in ("complete", "error"):   # la machine a été obtenue
            repos_fini(machine.get("cible"), machine.get("gpu"))
        # Un banc de réserve qui échoue deux fois de suite n'est plus relancé (il brûlerait la machine pour rien) ;
        # une réussite remet son compteur à zéro. Le fil le ré-inscrit une fois corrigé.
        banc = RESERVE / (meta.get("job") or {}).get("nom", "~")
        if str(meta.get("fil", "")).endswith("(banc de réserve)") and (banc / "reserve.json").is_file():
            r = lire_json(banc / "reserve.json") or {}
            r["echecs_consecutifs"] = 0 if res.get("ok") else int(r.get("echecs_consecutifs", 0)) + 1
            ecrire_json(banc / "reserve.json", r)
        # kaggle_lourd écrit ses chemins sous en_cours/ : ils pointent vers faits/ une fois la demande close.
        res = json.loads(json.dumps(res, default=str).replace(json.dumps(str(d))[1:-1], json.dumps(str(FAITS / d.name))[1:-1]))
        ecrire_json(d / "resultat.json", res)
        FAITS.mkdir(parents=True, exist_ok=True)
        d.rename(FAITS / d.name)
        journaliser(f"FIN {d.name} fil={meta.get('fil')} sur {machine.get('cible')} → "
                    f"{'OK' if res.get('ok') else ('REMPLACE (arrêt voulu)' if meta.get('remplace_par') else 'ECHEC')} "
                    f"{(res.get('erreur') or '')[:160]}".rstrip())


def ronde():
    BASE.mkdir(parents=True, exist_ok=True)
    with open(VERROU_RONDE, "a") as v:
        try:
            fcntl.flock(v, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return {"ok": False, "message": "une autre ronde tourne"}
        clore()
        # Disque du poste presque plein (06/12/2026 : 8 Ko libres) : chaque job finit par rapatrier ses sorties ici, donc
        # rien ne part tant que l'espace libre est sous DISQUE_MIN_GO ; ce qui tourne déjà continue.
        libre_go = shutil.disk_usage(BASE).free / 1e9
        if libre_go < DISQUE_MIN_GO:
            journaliser(f"ATTENTE disque du poste : {libre_go:.1f} Go libres < {DISQUE_MIN_GO} Go, aucun lancement")
            return {"ok": True, "lances": [], "disque_go": round(libre_go, 1)}
        o = occupation()
        places = libres(o)
        lances = []
        file_triee = ordre_de_service(demandes(FILE))
        for d, meta in file_triee:
            cible, gpu = placer(meta, places)
            if not cible:
                continue
            EN_COURS.mkdir(parents=True, exist_ok=True)
            pris = EN_COURS / d.name
            try:
                d.rename(pris)            # prise atomique
            except OSError:
                continue
            lancer(pris, meta, cible, gpu)
            lances.append((d.name, cible))
            if cible == "kaggle":
                places["kaggle-gpu" if gpu else "kaggle-cpu"] -= 1
                if gpu:
                    places["kaggle-quota-s"] -= float(meta["job"].get("duree_max_min") or 120) * 60
            else:
                # Sur Colab, la place processeur compte les sessions du compte (toutes) : chaque lancement la consomme,
                # et une carte ne peut plus partir quand le compte n'a plus de session (06/12/2026 : deux processeurs
                # et une T4 lancés dans la même ronde pour une limite de deux sessions).
                if gpu:
                    places[f"{cible}-gpu"] -= 1
                places[f"{cible}-cpu"] -= 1
                places[f"{cible}-gpu"] = min(places[f"{cible}-gpu"], places[f"{cible}-cpu"])
        # Une place qu'aucune demande en file ne peut prendre (cibles, taille de carte) reste vide sinon : un banc de
        # la réserve la remplit même si la file n'est pas vide (06/12/2026 : Colab T4 vide pendant que trois demandes
        # attendaient Kaggle ou la G4). puiser_reserve ne retient qu'un banc qu'une place restante accepte.
        if any(v > 0 for k, v in places.items() if not k.endswith("-s")):
            puise = puiser_reserve(places)
            if puise and puise.get("ok"):
                d = FILE / puise["id"]
                meta = lire_json(d / "demande.json")
                cible, gpu = placer(meta, places)
                if cible:
                    EN_COURS.mkdir(parents=True, exist_ok=True)
                    d.rename(EN_COURS / d.name)
                    lancer(EN_COURS / d.name, meta, cible, gpu)
                    lances.append((d.name, cible))
        return {"ok": True, "lances": lances, "places": places, "occupation": o}


# --------------------------------------------------------------------------------------------------------- textes

def texte_etat(o):
    p = o["poste"]
    l = [f"Occupation au {o['date']}"]
    carte = p.get("carte") or {}
    if p["tenu"]:
        l.append(f"- Poste : « {p['tenu']['nom']} » depuis {p['tenu']['depuis'][11:16]}"
                 f" (carte {carte.get('utilisation_pct', '?')} %, {carte.get('memoire_mio', '?')} Mio) ; "
                 f"{len(p['attente'])} en attente")
    else:
        l.append(f"- Poste : verrou libre (carte {carte.get('utilisation_pct', '?')} %) ; {len(p['attente'])} en attente")
    for a in p["attente"]:
        l.append(f"    attend depuis {a['depuis'][11:16]} : {a['nom']}")
    k = o.get("kaggle", {})
    if "sessions" in k:
        l.append(f"- Kaggle : {len(k['sessions'])} session(s) "
                 + (", ".join(f"{s['reference'].split('/')[-1]} {s['statut']} depuis {s.get('attente_min', '?')} min ({'GPU' if s['gpu'] else 'processeur'})"
                              for s in k["sessions"]) or "aucune")
                 + f" ; quota GPU {k['quota']['gpu_restant_s'] / 3600:.1f} h")
    else:
        l.append(f"- Kaggle : {k.get('erreur')}")
    for cle, nom in (("colab", "Colab T4"), ("colab-g4", "Colab G4/A100")):
        c = o.get(cle, {})
        if "sessions" in c:
            l.append(f"- {nom} : " + (", ".join(f"{s['nom']} ({s['materiel']})" for s in c["sessions"]) or "libre"))
        else:
            l.append(f"- {nom} : {c.get('erreur')}")
    for cle, v in au_repos().items():
        l.append(f"- Au repos jusqu'à {v['jusqua'][11:16]} : {cle} ({v['raison']})")
    l.append(f"- File du répartiteur : {len(o['file'])} en attente, {len(o['en_cours'])} en cours")
    for e in o["en_cours"]:
        l.append(f"    en cours : {e['id']} ({e.get('fil')}) sur {(e.get('machine') or {}).get('cible')}")
    for e in o["file"]:
        l.append(f"    en file : {e['id']} ({e.get('fil')})")
    return "\n".join(l)


def bilan():
    o = occupation()
    faits_recents = []
    limite = (dt.datetime.now() - dt.timedelta(hours=6)).isoformat()
    for d, meta in demandes(FAITS):
        res = lire_json(d / "resultat.json") or {}
        if (meta.get("depose") or "") >= limite:
            faits_recents.append(f"{d.name} {'OK' if res.get('ok') else 'échec'} sur {res.get('machine')}")
    return texte_etat(o) + ("\n- Terminés (6 h) : " + "; ".join(faits_recents) if faits_recents else "")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sous = ap.add_subparsers(dest="commande", required=True)
    p = sous.add_parser("etat")
    p.add_argument("--json", action="store_true")
    p = sous.add_parser("deposer")
    p.add_argument("job")
    p.add_argument("--fil", required=True)
    p.add_argument("--cibles")
    p.add_argument("--priorite", type=int, default=50)
    p = sous.add_parser("reserve", help="inscrit un banc permanent, relancé quand une machine est libre")
    p.add_argument("job")
    p.add_argument("--fil", required=True)
    p.add_argument("--cibles")
    sous.add_parser("ronde")
    p = sous.add_parser("boucle")
    p.add_argument("--pas", type=int, default=300)
    sous.add_parser("bilan")
    p = sous.add_parser("resultat")
    p.add_argument("id")
    a = ap.parse_args(argv)
    if a.commande == "etat":
        o = occupation()
        print(json.dumps(o, ensure_ascii=False, indent=1, default=str) if a.json else texte_etat(o))
    elif a.commande == "deposer":
        r = deposer(a.job, a.fil, a.cibles.split(",") if a.cibles else None, a.priorite)
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    elif a.commande == "reserve":
        print(json.dumps(inscrire_reserve(a.job, a.fil, a.cibles.split(",") if a.cibles else None), ensure_ascii=False))
    elif a.commande == "ronde":
        r = ronde()
        print(json.dumps({k: v for k, v in r.items() if k != "occupation"}, ensure_ascii=False, default=str))
    elif a.commande == "boucle":
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        journaliser(f"BOUCLE démarrée (pas {a.pas} s, pid {os.getpid()})")
        while True:
            try:
                ronde()
            except BaseException as exc:
                if isinstance(exc, SystemExit) and exc.code == 0:
                    raise
                journaliser(f"ERREUR ronde : {type(exc).__name__} {str(exc)[:200]}")
            time.sleep(a.pas)
    elif a.commande == "bilan":
        print(bilan())
    elif a.commande == "resultat":
        for etage in (FILE, EN_COURS, FAITS):
            d = etage / a.id
            if d.is_dir():
                print(json.dumps({"etat": etage.name, "dossier": str(d), "resultat": lire_json(d / "resultat.json"),
                                  "machine": lire_json(d / "machine.json")}, ensure_ascii=False, indent=1))
                return 0
        print(f"demande {a.id} inconnue")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
