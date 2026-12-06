#!/usr/bin/env python3
"""Banc de non-régression 3D sur la tête de main, calculé sur les machines distantes.

Pourquoi (06/12/2026) : une régression du module 3D (génération, empreinte, mesures du juge) ne se voyait qu'à la
prochaine livraison jugée, parfois des jours plus tard. Ce déclencheur, léger et sans verrou de carte, regarde toutes les
30 min si origin/main a changé ; si oui, il construit le paquet du banc (git archive de la tête + entrées fixes) et le
dépose au répartiteur (scripts/repartiteur.py) sous un nom fixe. Un paquet déjà calculé avec succès est refusé par le
répartiteur (empreinte identique), donc le banc ne tourne que pour une tête nouvelle.

Règle de file (06/12/2026, après une matinée où aucun passage n'a tourné) : redéposer sous le même nom remplaçait le
passage qui attendait encore une place, et main bougeait plus vite que les places ne se libéraient ; quatre passages
de suite (045602, 065824, 072138, 083555) ont été remplacés sans jamais tourner. Désormais un passage en file ou en
cours n'est jamais remplacé : la tête plus récente est notée comme seule tête en attente (la dernière écrase la
précédente) et part quand le passage courant a quitté la file. Le banc est déposé à la priorité PRIORITE, au-dessus
du défaut du répartiteur (50), pour passer au moins une fois par jour. À chaque résultat rapatrié, les mesures sont comparées à celles du passage
précédent et toute régression est écrite au journal.

Le dépôt est privé et aucune machine distante n'a de jeton : le code voyage dans le paquet, jamais par un clone distant.

Commandes :
    banc_non_regression_3d.py construire [--tete SHA]     construit le dossier de job (sans le déposer)
    banc_non_regression_3d.py deposer [--tete SHA]        dépose, ou met la tête en attente si un passage est actif
    banc_non_regression_3d.py relancer                    dépose la tête en attente si plus aucun passage n'est actif
    banc_non_regression_3d.py comparer                    compare les résultats rapatriés pas encore comparés
    banc_non_regression_3d.py surveiller [--pas 1800]     les deux, en boucle (service léger)

Une comparaison ne vaut que sur la même carte : les nombres flottants d'une T4 et d'une G4 diffèrent. Chaque type de
carte (A100, L4, G4, T4…) garde sa propre référence : le dernier passage accepté par le juge et sans régression sur cette
carte. Un passage se compare à la référence de SA carte ; s'il n'en existe pas encore, il est comparé à la dernière
référence d'une autre carte à titre seulement indicatif, et devient la première référence de sa carte s'il est accepté.
Un passage en régression ne devient jamais référence : la barre d'une carte ne descend pas.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
MODELE_JOB = Path(__file__).resolve().parent / "banc_non_regression_3d" / "main.py"
NOM = "banc-non-regression-3d"
SORTIES = Path("/home/juan/AuroraIA/application/output")
JOBS = SORTIES / "calcul_distant" / "jobs"
FAITS = SORTIES / "calcul_distant" / "repartiteur" / "faits"
FILE_REPARTITEUR = SORTIES / "calcul_distant" / "repartiteur" / "file"
EN_COURS_REPARTITEUR = SORTIES / "calcul_distant" / "repartiteur" / "en_cours"
ETAT = SORTIES / "3d" / "juge" / "non_regression"
REPARTITEUR = Path("/home/juan/AuroraIA/scripts/repartiteur.py")
TRELLIS_RACINE = Path.home() / ".local/share/auroraia/external/TRELLIS.2"
# pipeline.json de la révision af44b45 tel que le poste l'utilise (correctif local : DINOv3 lu sur camenduru/…)
PIPELINE_POSTE = (Path.home() / ".cache/huggingface/hub/models--microsoft--TRELLIS.2-4B/snapshots/"
                  "af44b45f2e35a493886929c6d786e563ec68364d/pipeline.json")
REFERENCE = SORTIES / "3d/banc/20261128_nuit/personnage_invente_rig_t0/reference/face_detouree.png"
CIBLES = "kaggle,colab,colab-g4"
# Origine : le répartiteur trie la file par priorité décroissante et dépose à 50 par défaut ; 90 place le banc devant
# tout travail ordinaire sans le rendre préemptif (un job déjà lancé n'est jamais arrêté pour lui).
PRIORITE = 90


def maintenant() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def journal(ligne: str) -> None:
    ETAT.mkdir(parents=True, exist_ok=True)
    with open(ETAT / "journal.log", "a", encoding="utf-8") as f:
        f.write(f"{maintenant()} {ligne}\n")
    print(ligne, flush=True)


def lire_etat() -> dict:
    try:
        return json.loads((ETAT / "etat.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def ecrire_etat(etat: dict) -> None:
    ETAT.mkdir(parents=True, exist_ok=True)
    tmp = ETAT / "etat.json.tmp"
    tmp.write_text(json.dumps(etat, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ETAT / "etat.json")


def tete_distante() -> str:
    r = subprocess.run(["git", "-C", str(RACINE), "ls-remote", "origin", "refs/heads/main"], capture_output=True,
                       text=True, timeout=120)
    if r.returncode or not r.stdout.strip():
        raise RuntimeError("origin/main illisible : " + (r.stderr.strip() or "réponse vide"))
    return r.stdout.split()[0]


def construire(tete: str | None = None) -> Path:
    """Dossier de job : job.json, main.py (modèle du banc), entrees/paquet.tar.xz (code de la tête + entrées fixes)."""
    tete = tete or tete_distante()
    subprocess.run(["git", "-C", str(RACINE), "fetch", "-q", "origin", tete], check=True, timeout=600)
    dossier = JOBS / f"banc_non_regression_3d_{tete[:10]}"
    if dossier.exists():
        shutil.rmtree(dossier)
    (dossier / "entrees").mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        (t / "aurora").mkdir()
        archive = subprocess.run(["git", "-C", str(RACINE), "archive", tete, "application/python-services", "auto_rl"],
                                 capture_output=True, check=True, timeout=600).stdout
        with tarfile.open(fileobj=__import__("io").BytesIO(archive)) as a:
            a.extractall(t / "aurora", filter="data")
        shutil.rmtree(t / "aurora" / "auto_rl" / "backups", ignore_errors=True)
        shutil.copytree(TRELLIS_RACINE, t / "trellis2_root", symlinks=False,
                        ignore=shutil.ignore_patterns(".git", "build", "__pycache__", "*.egg-info"))
        (t / "hf_correctifs").mkdir()
        shutil.copyfile(PIPELINE_POSTE, t / "hf_correctifs" / "TRELLIS.2-4B_pipeline.json")
        (t / "ref").mkdir()
        shutil.copyfile(REFERENCE, t / "ref" / "face_detouree.png")
        (t / "commit.txt").write_text(tete + "\n")
        subprocess.run(["tar", "-C", str(t), "-cJf", str(dossier / "entrees" / "paquet.tar.xz"), "."], check=True)
    shutil.copyfile(MODELE_JOB, dossier / "main.py")
    (dossier / "job.json").write_text(json.dumps({
        "nom": NOM, "entree": "main.py", "pip": [], "accelerateur": "t4x2", "gros": True, "carte_mo": 15000,
        "internet": True, "duree_max_min": 120}, indent=1), encoding="utf-8")
    return dossier


def passages_actifs() -> list[str]:
    """Ids des passages du banc encore en file ou en cours au répartiteur (ils ne doivent jamais être remplacés)."""
    actifs = []
    for etage in (FILE_REPARTITEUR, EN_COURS_REPARTITEUR):
        if etage.is_dir():
            actifs += [d.name for d in etage.glob(f"*-{NOM}") if d.is_dir()]
    return sorted(actifs)


def _deposer_au_repartiteur(tete: str) -> dict:
    dossier = construire(tete)
    r = subprocess.run([sys.executable, str(REPARTITEUR), "deposer", str(dossier), "--fil", "module 3D (non-régression)",
                        "--cibles", CIBLES, "--priorite", str(PRIORITE)], capture_output=True, text=True, timeout=600)
    lignes = [l for l in r.stdout.splitlines() if l.startswith("{")]
    return json.loads(lignes[-1]) if lignes else {"ok": False, "erreur": (r.stderr or r.stdout)[-400:]}


def deposer(tete: str | None = None) -> dict:
    """Dépose la tête ; si un passage est déjà en file ou en cours, la note comme seule tête en attente."""
    tete = tete or tete_distante()
    actifs = passages_actifs()
    if actifs:
        etat = lire_etat()
        etat["tete_en_attente"] = tete
        ecrire_etat(etat)
        reponse = {"ok": True, "en_attente": True, "tete": tete, "derriere": actifs}
        journal(f"ATTENTE tete={tete[:10]} derriere {','.join(actifs)} (un passage actif n'est jamais remplacé)")
        return reponse
    reponse = _deposer_au_repartiteur(tete)
    if reponse.get("ok") or reponse.get("doublon"):
        etat = lire_etat()
        etat["derniere_tete_deposee"] = tete
        if etat.get("tete_en_attente") == tete:
            etat.pop("tete_en_attente")
        ecrire_etat(etat)
    journal(f"DEPOT tete={tete[:10]} priorite={PRIORITE} -> {json.dumps(reponse, ensure_ascii=False)[:300]}")
    return reponse


def relancer() -> dict | None:
    """Dépose la tête en attente quand plus aucun passage n'est actif ; sinon ne fait rien."""
    tete = lire_etat().get("tete_en_attente")
    if not tete or passages_actifs():
        return None
    return deposer(tete)


def resultats_rapatries() -> list[dict]:
    """Résultats de banc rapatriés avec succès, du plus ancien au plus récent."""
    sortie = []
    for d in sorted(FAITS.glob(f"*-{NOM}")) if FAITS.is_dir() else []:
        for f in d.glob("execution/*/sorties/resultat_banc.json"):
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            r["_demande"], r["_fichier"] = d.name, str(f)
            sortie.append(r)
    return sortie


def type_de_carte(passage: dict) -> str:
    """Modèle de la carte, premier champ de `nvidia-smi --query-gpu=name,compute_cap,memory.total` (ex. « NVIDIA L4 »).
    Le modèle seul fixe l'arithmétique flottante ; la mémoire libre ou le pilote n'y entrent pas."""
    return (str(passage.get("carte") or "").split(",")[0].strip()) or "inconnue"


def tolerances_par_carte(resultats: list[dict]) -> dict[str, dict[str, float]]:
    """Bruit mesuré, jamais fixé à la main : pour chaque type de carte et chaque mesure, le plus grand écart observé
    entre deux passages de la MÊME tête sur cette carte (même code, même graine : seul le tirage diffère). Sans
    répétition sur une carte, la tolérance est nulle (règle stricte). Avec peu de répétitions l'écart observé
    sous-estime le bruit : il ne peut que grandir avec de nouvelles répétitions, jamais être inventé."""
    groupes: dict[tuple[str, str], list[dict]] = {}
    for r in resultats:
        groupes.setdefault((type_de_carte(r), str(r.get("tete"))), []).append(r)
    tol: dict[str, dict[str, float]] = {}
    for (carte, _), passages in groupes.items():
        if len(passages) < 2:
            continue
        cles = set().union(*[set((p.get("controles") or {})) for p in passages])
        for cle in cles:
            vals = [(p.get("controles") or {}).get(cle, {}).get("mesure") for p in passages]
            vals = [v for v in vals if isinstance(v, (int, float))]
            if len(vals) >= 2:
                t = tol.setdefault(carte, {})
                t[cle] = max(t.get(cle, 0.0), max(vals) - min(vals))
    return tol


def comparer_deux(avant: dict, apres: dict, tolerance: dict[str, float] | None = None) -> dict:
    """Écarts de mesure entre deux passages. Une mesure qui recule n'est une régression que sur la même carte."""
    meme_carte = type_de_carte(avant) == type_de_carte(apres)
    reculs, progres, disparus, dans_le_bruit = [], [], [], []
    ca, cp = avant.get("controles") or {}, apres.get("controles") or {}
    for cle in sorted(set(ca) | set(cp)):
        a, p = ca.get(cle), cp.get(cle)
        if a is None or p is None:
            disparus.append({"cle": cle, "avant": a and a.get("mesure"), "apres": p and p.get("mesure")})
            continue
        ma, mp, sens = a.get("mesure"), p.get("mesure"), a.get("sens") or p.get("sens")
        if not isinstance(ma, (int, float)) or not isinstance(mp, (int, float)) or sens not in ("min", "max") or ma == mp:
            if a.get("statut") == "tenu" and p.get("statut") != "tenu":
                reculs.append({"cle": cle, "avant": ma, "apres": mp, "statut": p.get("statut")})
            continue
        ligne = {"cle": cle, "sens": sens, "avant": ma, "apres": mp, "statut_apres": p.get("statut")}
        if mp > ma if sens == "min" else mp < ma:
            progres.append(ligne)
        elif abs(mp - ma) <= (tolerance or {}).get(cle, 0.0):
            ligne["bruit_mesure"] = (tolerance or {})[cle]
            dans_le_bruit.append(ligne)
        else:
            reculs.append(ligne)
    ea, ep = avant.get("empreinte") or {}, apres.get("empreinte") or {}
    return {"avant": {"tete": avant.get("tete"), "carte": avant.get("carte"), "demande": avant.get("_demande")},
            "apres": {"tete": apres.get("tete"), "carte": apres.get("carte"), "demande": apres.get("_demande")},
            "meme_carte": meme_carte, "geometrie_identique": ea.get("geometrie_sha256") == ep.get("geometrie_sha256"),
            "verdicts": [avant.get("verdict"), apres.get("verdict")],
            "regressions": reculs if meme_carte else [], "ecarts_indicatifs": [] if meme_carte else reculs,
            "progres": progres, "reculs_dans_le_bruit": dans_le_bruit, "tolerance_du_bruit": tolerance or {},
            "mesures_absentes_d_un_cote": disparus}


def references_par_carte(resultats: list[dict]) -> tuple[dict[str, dict], list[tuple[dict, dict | None, dict | None]]]:
    """Rejoue tous les passages dans l'ordre. Rend la référence finale de chaque carte et, pour chaque passage, sa
    comparaison et la référence contre laquelle il a été jugé. La référence d'une carte n'avance que sur un passage
    accepté par le juge et sans régression contre elle."""
    refs: dict[str, dict] = {}
    derniere_acceptee: dict | None = None
    tol = tolerances_par_carte(resultats)
    jugements = []
    for r in resultats:
        carte = type_de_carte(r)
        ref = refs.get(carte) or derniere_acceptee
        c = comparer_deux(ref, r, tol.get(carte) if carte in refs else None) if ref is not None else None
        if c is not None:
            c["reference"] = "meme_carte" if carte in refs else "autre_carte_indicative"
        # La barre ne descend pas : un recul, même dans le bruit, ne devient jamais la référence de sa carte.
        if r.get("verdict") == "accepte" and (c is None or not (c["regressions"] or c["reculs_dans_le_bruit"])):
            refs[carte] = r
            derniere_acceptee = r
        jugements.append((r, ref, c))
    return refs, jugements


def comparer() -> list[dict]:
    etat = lire_etat()
    deja = set(etat.get("compares", []))
    resultats = [r for r in resultats_rapatries() if r.get("controles")]
    refs, jugements = references_par_carte(resultats)
    rapports = []
    for r, ref, c in jugements:
        if r["_demande"] in deja:
            continue
        deja.add(r["_demande"])
        if c is None:
            journal(f"PREMIERE_REFERENCE tete={str(r.get('tete'))[:10]} carte={type_de_carte(r)} verdict={r.get('verdict')}")
            continue
        nom = ETAT / f"comparaison_{r['_demande']}.json"
        nom.write_text(json.dumps(c, indent=1, ensure_ascii=False), encoding="utf-8")
        etat_mot = "REGRESSION" if c["regressions"] else "SANS_REGRESSION"
        journal(f"{etat_mot} tete={str(r.get('tete'))[:10]} carte={type_de_carte(r)} contre {str(c['avant']['tete'])[:10]} "
                f"reference={c['reference']} reculs={len(c['regressions'])} progres={len(c['progres'])} -> {nom}")
        rapports.append(c)
    etat["compares"] = sorted(deja)
    etat["tolerances_du_bruit"] = tolerances_par_carte(resultats)
    etat["references"] = {carte: {"tete": r.get("tete"), "demande": r["_demande"]} for carte, r in sorted(refs.items())}
    ecrire_etat(etat)
    return rapports


def surveiller(pas: float) -> None:
    while True:
        try:
            comparer()
            relancer()
            tete = tete_distante()
            etat = lire_etat()
            if tete not in (etat.get("derniere_tete_deposee"), etat.get("tete_en_attente")):
                deposer(tete)
        except Exception as exc:  # noqa: BLE001 — un tour raté est écrit, le suivant réessaie
            journal(f"ERREUR {type(exc).__name__}: {exc}")
        time.sleep(pas)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sous = p.add_subparsers(dest="commande", required=True)
    for nom in ("construire", "deposer"):
        s = sous.add_parser(nom)
        s.add_argument("--tete")
    sous.add_parser("comparer")
    sous.add_parser("relancer")
    s = sous.add_parser("surveiller")
    s.add_argument("--pas", type=float, default=1800.0)
    a = p.parse_args(argv)
    if a.commande == "construire":
        print(construire(a.tete))
    elif a.commande == "deposer":
        print(json.dumps(deposer(a.tete), ensure_ascii=False))
    elif a.commande == "relancer":
        print(json.dumps(relancer(), ensure_ascii=False))
    elif a.commande == "comparer":
        print(json.dumps(comparer(), ensure_ascii=False, indent=1))
    else:
        surveiller(a.pas)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
