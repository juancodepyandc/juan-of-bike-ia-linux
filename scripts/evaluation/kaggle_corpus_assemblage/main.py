"""Job distant (scripts/kaggle_lourd.py) : le VRAI modèle de lecture sur tout le corpus de fidélité des assemblages.

Sur Kaggle (2 × T4) ou Colab : installe Ollama, tire le même modèle que le poste, clone la branche main publique du dépôt
(--commit, défaut main ; --sujets pour une partie du corpus ; aucun identifiant), puis pour chaque demande du corpus :
lire_exigences (3 réparations, comme le poste) puis concevoir sans rendu f3d, --tirages fois (défaut 3) avec les
options de production (température 0,1, graine libre : chaque tirage est indépendant). Un seul tirage par sujet est
trop bruité pour juger une consigne ou une loi : le taux au premier tour se lit par sujet sur les tirages. Les
tirages sont entrelacés (tirage 1 de tous les sujets, puis tirage 2…) : une session coupée couvre déjà tout le corpus.
Écrit dans AURORA_SORTIES :
  resultats.json        un enregistrement par (sujet, tirage) : verdict, tours, écart de chaque tour, durée ; et
                        par_sujet : tirages, conformes au premier tour, conformes au final, taux au premier tour
  lectures/<sujet>_t<k>.json journal complet de la lecture (réponse du modèle à chaque tour)
  ollama_serve.log      journal du serveur (aucun secret)
Écrit après chaque sujet : une session coupée garde ce qui est fait.

Sur le poste (--local, 06/12/2026) : le même job tourne avec l'Ollama déjà servi par le poste (OLLAMA_URL, aucun
téléchargement) et le code de l'arbre qui contient ce script, au commit vérifié par --commit. La garde de VRAM ne
s'applique pas : c'est le même modèle, les mêmes poids et la même quantification, que la carte de 16 Go complète par le
processeur. Seule la durée change, et la machine est écrite dans resultats.json. Le lancer sous scripts/verrou_lourd.sh.
--annuler-si-distant DOSSIER (la file du répartiteur) : avant chaque sujet, si une passe distante du même commit et
d'un sujet commun est partie (en_cours/ ou faits/), le local s'arrête proprement, sans doubler la mesure.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path

MODELE = os.environ.get("AURORA_MODELE", "orcarouter/Qwen3.8-27B-Uncensored:latest")
DEPOT = "https://github.com/juancodepyandc/juan-of-bike-ia-linux.git"
ICI = Path(__file__).resolve().parent
SORTIES = Path(os.environ.get("AURORA_SORTIES", ICI / "sorties"))
TEMP = Path(os.environ.get("AURORA_TEMP", "/tmp"))
SORTIES.mkdir(parents=True, exist_ok=True)
(SORTIES / "lectures").mkdir(exist_ok=True)


def etape(texte: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {texte}", flush=True)


def ollama_pret(delai_s: float = 120.0) -> bool:
    fin = time.time() + delai_s
    while time.time() < fin:
        try:
            urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=5).read()
            return True
        except Exception:  # noqa: BLE001
            time.sleep(2)
    return False


def installer_ollama() -> str:
    """Le script officiel exige zstd et systemd (absents de Colab) : zstd installé d'abord, et en repli l'archive
    officielle décompressée dans le grand dossier temporaire. Le journal de chaque essai est gardé dans les sorties."""
    etape("installation d'Ollama")
    journal = open(SORTIES / "installation_ollama.log", "a")
    subprocess.run("(apt-get update -qq && apt-get install -y -qq zstd) || true", shell=True, stdout=journal,
                   stderr=subprocess.STDOUT)
    r = subprocess.run("curl -fsSL https://ollama.com/install.sh | sh", shell=True, stdout=journal,
                       stderr=subprocess.STDOUT)
    if r.returncode == 0 and shutil.which("ollama"):
        return shutil.which("ollama")
    dossier = TEMP / "ollama"
    dossier.mkdir(parents=True, exist_ok=True)
    for archive, extraire in (("ollama-linux-amd64.tar.zst", "zstd -dc | tar -x -C"),
                              ("ollama-linux-amd64.tgz", "tar -xz -C")):
        r = subprocess.run(f"curl -fsSL https://ollama.com/download/{archive} | {extraire} {dossier}", shell=True,
                           stdout=journal, stderr=subprocess.STDOUT)
        if r.returncode == 0 and (dossier / "bin" / "ollama").is_file():
            return str(dossier / "bin" / "ollama")
    raise SystemExit("Ollama impossible à installer (voir installation_ollama.log)")


def par_sujet(enregs: list[dict]) -> dict:
    """Taux au premier tour et au final par sujet, sur les tirages faits (une panne compte comme un échec)."""
    bilan: dict[str, dict] = {}
    for e in enregs:
        b = bilan.setdefault(e["sujet"], {"tirages": 0, "premier_tour": 0, "final": 0})
        b["tirages"] += 1
        b["premier_tour"] += bool(e.get("premier_tour_conforme"))
        b["final"] += e.get("verdict") == "conforme"
    for b in bilan.values():
        b["taux_premier_tour"] = round(b["premier_tour"] / b["tirages"], 3)
        b["taux_final"] = round(b["final"] / b["tirages"], 3)
    return bilan


def main() -> int:
    import argparse
    a = argparse.ArgumentParser()
    a.add_argument("--commit", default=os.environ.get("AURORA_COMMIT", "main"))
    a.add_argument("--sujets", default=os.environ.get("AURORA_SUJETS", ""), help="identifiants séparés par des virgules")
    a.add_argument("--tirages", type=int, default=int(os.environ.get("AURORA_TIRAGES", "3")))
    a.add_argument("--local", action="store_true", help="poste : Ollama déjà servi, code de cet arbre")
    a.add_argument("--machine", default=os.environ.get("AURORA_DISTANT", "?"), help="machine écrite dans les résultats")
    a.add_argument("--annuler-si-distant", metavar="FILE_REPARTITEUR", default="")
    a.add_argument("--commits", default=os.environ.get("AURORA_COMMITS", ""),
                   help="comparaison A/B sur la même machine : deux commits ou plus, tirages entrelacés")
    a.add_argument("--code", default="", help=argparse.SUPPRESS)          # interne : arbre déjà extrait
    a.add_argument("--tirage", type=int, default=0, help=argparse.SUPPRESS)  # interne : numéro du tirage unique
    args = a.parse_args()
    commit = args.commit
    sujets_voulus = set(filter(None, args.sujets.split(",")))
    if args.code:                         # un tirage d'un commit de la comparaison, dans son propre processus
        os.environ.setdefault("OLLAMA_URL", "http://127.0.0.1:11434")
        sha = subprocess.run(["git", "-C", args.code, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        return passe(Path(args.code), sha, 1, sujets_voulus, args.machine, "", premier=args.tirage)
    if args.local:
        return main_local(args, commit, sujets_voulus)
    # 1. Ollama : installé s'il manque, modèles dans le grand dossier temporaire, servi en local seulement
    # 0. Le modèle réel du poste (~17 Go en Q4, plus le contexte de 16 384 jetons) doit tenir en VRAM : jamais un modèle
    #    plus petit ou plus quantifié à la place (les mesures du corpus valent pour le modèle de Juan)
    vram = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                          capture_output=True, text=True).stdout.split()
    vram_mo = sum(int(x) for x in vram if x.isdigit())
    etape(f"VRAM totale {vram_mo} Mio sur {len(vram)} carte(s)")
    # poids du modèle réel : 17 Go (orcarouter/Qwen3.8-27B, `ollama list`) + 3 Go de contexte et de tampons. Une L4
    # (23 Go) le porte entier ; un T4 seul (15 Go) non — jamais de repli sur un modèle réduit.
    if vram_mo < int(os.environ.get("AURORA_VRAM_MIN_MO", "20000")):
        etape("VRAM insuffisante pour le modèle réel : arrêt (aucun repli sur un modèle réduit)")
        (SORTIES / "resultats.json").write_text(json.dumps({"erreur": "vram insuffisante", "vram_mo": vram_mo}))
        return 3
    binaire = shutil.which("ollama") or installer_ollama()
    env = dict(os.environ, OLLAMA_MODELS=str(TEMP / "ollama_modeles"), OLLAMA_HOST="127.0.0.1:11434",
               OLLAMA_KEEP_ALIVE="2h")
    serveur = subprocess.Popen([binaire, "serve"], env=env, stdout=open(SORTIES / "ollama_serve.log", "w"),
                               stderr=subprocess.STDOUT)
    if not ollama_pret():
        etape("Ollama ne répond pas")
        return 2
    etape(f"téléchargement de {MODELE}")
    subprocess.run([binaire, "pull", MODELE], env=env, check=True, stdout=subprocess.DEVNULL)
    commits = [c for c in args.commits.split(",") if c] or [commit]
    codes = [extraire(c, TEMP / ("depot" if len(commits) == 1 else f"depot_{c}")) for c in commits]
    machine = os.environ.get("AURORA_DISTANT", "?")
    if len(commits) == 1:
        code_ret = passe(codes[0], rev(codes[0]), args.tirages, sujets_voulus, machine, "")
    else:
        code_ret = comparer(commits, codes, args.tirages, args.sujets, machine)
    serveur.terminate()
    return code_ret


def rev(code: Path) -> str:
    return subprocess.run(["git", "-C", str(code), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def extraire(commit: str, code: Path) -> Path:
    """Clone superficiel du dépôt public au commit voulu, seulement ce que la conception utilise."""
    if not code.exists():
        etape(f"clone du dépôt public ({commit})")
        subprocess.run(["git", "clone", "--filter=blob:none", "--no-checkout", DEPOT, str(code)], check=True)
        subprocess.run(["git", "-C", str(code), "sparse-checkout", "set", "--no-cone", "/application/*.py",
                        "/application/python-services/memoire_gpu.py", "/tests_agi/fixtures/corpus_fidelite.json",
                        "/scripts/evaluation/corpus_fidelite_assemblage.py"], check=True)
        subprocess.run(["git", "-C", str(code), "checkout", "-q", commit], check=True)
    return code


def comparer(commits: list[str], codes: list[Path], tirages: int, sujets: str, machine: str) -> int:
    """A/B à machine égale : le tirage k de chaque commit, puis le tirage k + 1… Chaque tirage tourne dans son propre
    processus (deux versions du moteur ne se chargent pas dans le même interpréteur) et écrit sous SORTIES/<commit>/.
    Une session coupée garde des comparaisons équilibrées : chaque commit a le même nombre de tirages, à une près."""
    bilan = {"machine": machine, "modele": MODELE, "commits": {}}
    for k in range(1, tirages + 1):
        for c, code in zip(commits, codes):
            sortie = SORTIES / c
            sortie.mkdir(parents=True, exist_ok=True)
            env = dict(os.environ, AURORA_SORTIES=str(sortie / f"t{k}"), AURORA_TEMP=str(TEMP / f"travail_{c}"))
            etape(f"comparaison : commit {c}, tirage {k}/{tirages}")
            subprocess.run([sys.executable, str(Path(__file__).resolve()), "--code", str(code), "--tirage", str(k),
                            "--sujets", sujets, "--machine", machine], env=env)
            enregs = []
            for f in sorted(sortie.glob("t*/resultats.json")):
                try:
                    enregs += json.loads(f.read_text()).get("sujets") or []
                except (OSError, ValueError):
                    pass
            bilan["commits"][c] = {"sha": rev(code), "par_sujet": par_sujet(enregs), "tirages_faits": k}
            (SORTIES / "comparaison.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1))
    return 0


def distant_parti(file_repartiteur: str, sha: str, sujet: str) -> str:
    """Id d'une passe distante du même commit portant ce sujet, déjà partie (en_cours/ ou faits/), sinon ""."""
    if not file_repartiteur:
        return ""
    for etat in ("en_cours", "faits"):
        for job in sorted(Path(file_repartiteur, etat).glob("*/job.json")):
            try:
                arguments = json.loads(job.read_text()).get("arguments") or []
            except (OSError, ValueError):
                continue
            if "--commit" not in arguments:
                continue
            c = str(arguments[arguments.index("--commit") + 1])
            sujets = set(arguments[arguments.index("--sujets") + 1].split(",")) if "--sujets" in arguments else set()
            if len(c) >= 7 and sha.startswith(c) and (not sujets or sujet in sujets):
                return job.parent.name
    return ""


def main_local(args, commit: str, sujets_voulus: set) -> int:
    code = ICI.parents[2]
    sha = subprocess.run(["git", "-C", str(code), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    voulu = subprocess.run(["git", "-C", str(code), "rev-parse", commit], capture_output=True, text=True).stdout.strip()
    if commit != "main" and voulu != sha:
        etape(f"l'arbre {code} est à {sha[:7]}, pas à {commit} : arrêt")
        return 2
    os.environ.setdefault("OLLAMA_URL", "http://127.0.0.1:11434")
    return passe(code, sha, args.tirages, sujets_voulus, args.machine, args.annuler_si_distant)


def passe(code: Path, sha: str, tirages: int, sujets_voulus: set, machine: str, file_repartiteur: str,
          premier: int = 0) -> int:
    sys.path.insert(0, str(code))
    sys.path.insert(0, str(code / "application" / "python-services"))
    os.environ.setdefault("OLLAMA_URL", "http://127.0.0.1:11434")
    from application.engineering_assembly_pipeline import depuis_demande
    corpus = json.loads((code / "tests_agi" / "fixtures" / "corpus_fidelite.json").read_text())
    resultats = {"commit": sha, "modele": MODELE, "machine": machine, "sujets": []}
    resultats["tirages"] = tirages
    numeros = [premier] if premier else list(range(1, tirages + 1))
    for k, sujet in ((k, s) for k in numeros for s in corpus["sujets"]):
        if sujets_voulus and sujet["id"] not in sujets_voulus:
            continue
        parti = distant_parti(file_repartiteur, sha, sujet["id"])
        if parti:
            resultats["annule"] = f"passe distante {parti} partie sur le même commit et le sujet {sujet['id']}"
            (SORTIES / "resultats.json").write_text(json.dumps(resultats, ensure_ascii=False, indent=1))
            etape(f"arrêt propre : {resultats['annule']}")
            return 0
        nom = f"{sujet['id']}_t{k}"
        etape(f"sujet {sujet['id']}, tirage {k}")
        t0 = time.time()
        enreg = {"sujet": sujet["id"], "tirage": k, "demande": sujet["demande"]}
        try:
            r = depuis_demande(sujet["demande"], dossier=TEMP / "conceptions" / nom, modele=MODELE,
                               rendre_f3d=False)
            journal_f = Path(r.get("dossier") or "") / "journal" / "lecture_exigences.json"
            journal = json.loads(journal_f.read_text()) if journal_f.is_file() else {"journal": r.get("journal_lecture")}
            (SORTIES / "lectures" / f"{nom}.json").write_text(json.dumps(journal, ensure_ascii=False, indent=1))
            conception = Path(r.get("dossier") or "")
            if conception.is_dir():     # le GLB et le rapport reviennent : rendus f3d faits sur le poste
                shutil.copytree(conception, SORTIES / "conceptions" / nom, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns("*.blend", "*.blend1"))
            tours = [t for t in journal.get("journal") or [] if isinstance(t, dict) and "tour" in t and "reponse" in t]
            rapport = r.get("rapport") or {}
            enreg.update({
                "lecture_ok": bool(r.get("rapport")) or r.get("hors_portee", False),
                "hors_portee": bool(r.get("hors_portee")),
                "verdict": rapport.get("verdict") or ("lecture refusée" if not r.get("hors_portee") else "hors portée"),
                "tours": journal.get("tours") or len(tours),
                "premier_tour_conforme": bool(rapport.get("verdict") == "conforme" and (journal.get("tours") == 1)),
                "ecarts_par_tour": [{"tour": t.get("tour"), "ecart": (t.get("ecart") or "")[:1500]} for t in tours],
                "controles_en_echec": [k for k, v in (rapport.get("controles") or {}).items()
                                       if isinstance(v, dict) and not v.get("ok")],
                "raison": r.get("raison"),
            })
        except Exception as exc:  # noqa: BLE001 — une panne est un résultat, dite telle quelle
            enreg.update({"verdict": "panne", "erreur": repr(exc)[:800], "trace": traceback.format_exc()[-3000:]})
        enreg["duree_s"] = round(time.time() - t0, 1)
        resultats["sujets"].append(enreg)
        resultats["par_sujet"] = par_sujet(resultats["sujets"])
        (SORTIES / "resultats.json").write_text(json.dumps(resultats, ensure_ascii=False, indent=1))
        etape(f"{nom} : {enreg.get('verdict')} en {enreg.get('tours')} tour(s), {enreg['duree_s']} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
