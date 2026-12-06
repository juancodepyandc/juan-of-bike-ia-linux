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
    args = a.parse_args()
    commit = args.commit
    sujets_voulus = set(filter(None, args.sujets.split(",")))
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
    # 2. code : clone superficiel de main, seulement ce que la conception utilise
    code = TEMP / "depot"
    if not code.exists():
        etape(f"clone du dépôt public ({commit})")
        subprocess.run(["git", "clone", "--filter=blob:none", "--no-checkout", DEPOT, str(code)], check=True)
        subprocess.run(["git", "-C", str(code), "sparse-checkout", "set", "--no-cone", "/application/*.py",
                        "/application/python-services/memoire_gpu.py", "/tests_agi/fixtures/corpus_fidelite.json",
                        "/scripts/evaluation/corpus_fidelite_assemblage.py"], check=True)
        subprocess.run(["git", "-C", str(code), "checkout", "-q", commit], check=True)
    sha = subprocess.run(["git", "-C", str(code), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    sys.path.insert(0, str(code))
    sys.path.insert(0, str(code / "application" / "python-services"))
    os.environ["OLLAMA_URL"] = "http://127.0.0.1:11434"
    from application.engineering_assembly_pipeline import depuis_demande
    corpus = json.loads((code / "tests_agi" / "fixtures" / "corpus_fidelite.json").read_text())
    resultats = {"commit": sha, "modele": MODELE, "machine": os.environ.get("AURORA_DISTANT", "?"), "sujets": []}
    resultats["tirages"] = args.tirages
    for k, sujet in ((k, s) for k in range(1, args.tirages + 1) for s in corpus["sujets"]):
        if sujets_voulus and sujet["id"] not in sujets_voulus:
            continue
        nom = f"{sujet['id']}_t{k}"
        etape(f"sujet {sujet['id']}, tirage {k}/{args.tirages}")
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
    serveur.terminate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
