#!/usr/bin/env python3
"""Corpus de fidélité des assemblages : taux de conformité au premier passage, et cliquet contre les régressions.

Le corpus (tests_agi/fixtures/corpus_fidelite.json) est un jeu fixe de demandes variées (drone, boîte à charnière,
voiture RC, table, étagère, support mural, pince, boîtier vissé), chacune avec les lectures déjà obtenues :
« reelle » (premier tour d'un vrai run du modèle local) ou « ecrite » (style libre du modèle, écrit à la main).

    rejouer (défaut, sans modèle) : chaque lecture passe le vérificateur complet (verifier_fidele : quantités de la
        demande, puis conception à blanc et les 10 contrôles). Une lecture est conforme au premier passage si le
        vérificateur ne renvoie aucun écart. Comparé à la référence (corpus_fidelite_reference.json) : une lecture
        conforme dans la référence et refusée maintenant est une RÉGRESSION → code de sortie 1. Une correction du
        moteur ou de la consigne qui fait baisser un sujet est refusée.
        Deux cliquets : la GÉOMÉTRIE (référence corpus_fidelite_reference.json : une lecture conforme ne doit jamais
        redevenir refusée pour une raison géométrique) et la PHYSIQUE (corpus_fidelite_reference_physique.json :
        éléments finis, vol, imprimabilité, roulage). Une lecture refusée par la seule physique est marquée PHY : un
        vrai défaut vu, pas une régression, sauf si la référence physique la donnait conforme.
    --enregistrer : sans régression, la référence prend les nouveaux états (elle ne peut que monter).
    --lire MODELE : interroge le modèle local, un tour sans réparation, pour les sujets demandés (--sujets) ou ceux
        sans lecture réelle, et ajoute la lecture au corpus (nature « reelle »). À lancer SOUS le verrou lourd commun
        (scripts/verrou_lourd.sh du dépôt de la suite 3D), suivi d'un `ollama stop`.

Le rapport est écrit dans application/output/3d/assemblages/corpus_fidelite/<horodatage>.json.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))

CORPUS = RACINE / "tests_agi" / "fixtures" / "corpus_fidelite.json"
REFERENCE = RACINE / "tests_agi" / "fixtures" / "corpus_fidelite_reference.json"
# validation physique (éléments finis, vol, imprimabilité, roulage) : son propre cliquet. Une lecture conforme en
# géométrie mais refusée par la physique pour un VRAI défaut (poussée insuffisante, pièce qui casse) n'est pas une
# régression du moteur : c'est un défaut que le moteur voit enfin. Elle le devient si la référence physique la
# donnait conforme.
REFERENCE_PHYSIQUE = RACINE / "tests_agi" / "fixtures" / "corpus_fidelite_reference_physique.json"
SORTIES = RACINE / "application" / "output" / "3d" / "assemblages" / "corpus_fidelite"


def cle(sujet: dict, lecture: dict) -> str:
    return f"{sujet['id']}/{lecture['id']}"


def rejouer(corpus: dict, sujets: set[str] | None = None) -> dict:
    from application.engineering_assembly_pipeline import verifier_fidele
    resultats: dict[str, dict] = {}
    for sujet in corpus["sujets"]:
        if sujets and sujet["id"] not in sujets:
            continue
        verifier = verifier_fidele(sujet["demande"])
        for lecture in sujet["lectures"]:
            t0 = time.time()
            try:
                ecart = verifier(copy.deepcopy(lecture["lecture"]))
            except Exception as exc:  # noqa: BLE001 — une panne du moteur est un refus, dite telle quelle
                ecart = f"panne du moteur : {exc!r}"[:500]
            geometrie = not ecart
            if ecart:                                       # refus : la géométrie seule passait-elle ?
                import os
                os.environ["AURORA_SANS_PHYSIQUE"] = "1"
                try:
                    geometrie = not verifier(copy.deepcopy(lecture["lecture"]))
                except Exception:  # noqa: BLE001
                    geometrie = False
                finally:
                    os.environ.pop("AURORA_SANS_PHYSIQUE", None)
            resultats[cle(sujet, lecture)] = {"sujet": sujet["id"], "nature": lecture["nature"], "conforme": not ecart,
                                              "conforme_geometrie": geometrie, "refus_physique": bool(ecart) and geometrie,
                                              "ecart": (ecart or "")[:600], "duree_s": round(time.time() - t0, 1)}
    return resultats


def bilan(resultats: dict, reference: dict, reference_physique: dict | None = None) -> dict:
    reference_physique = reference_physique or {}
    regressions = sorted(k for k, r in resultats.items()
                         if (reference.get(k) is True and not r.get("conforme_geometrie", r["conforme"]))
                         or (reference_physique.get(k) is True and not r["conforme"]))
    progres = sorted(k for k, r in resultats.items() if reference.get(k) is False and r["conforme"])
    reelles = [r for r in resultats.values() if r["nature"] == "reelle"]
    par_sujet: dict[str, dict] = {}
    for r in resultats.values():
        s = par_sujet.setdefault(r["sujet"], {"lectures": 0, "conformes": 0})
        s["lectures"] += 1
        s["conformes"] += int(r["conforme"])
    return {"taux_premier_passage_reel": (round(sum(r["conforme"] for r in reelles) / len(reelles), 3) if reelles else None),
            "lectures_reelles": len(reelles), "lectures": len(resultats),
            "conformes": sum(r["conforme"] for r in resultats.values()),
            "conformes_geometrie": sum(r.get("conforme_geometrie", r["conforme"]) for r in resultats.values()),
            "refus_physiques": sorted(k for k, r in resultats.items() if r.get("refus_physique")),
            "par_sujet": par_sujet, "regressions": regressions, "progres": progres}


def lire(corpus: dict, modele: str, sujets: set[str] | None) -> list[str]:
    from application.engineering_assembly_pipeline import verifier_fidele
    from application.engineering_requirements import lire_exigences
    ajoutees = []
    for sujet in corpus["sujets"]:
        if sujets and sujet["id"] not in sujets:
            continue
        if not sujets and any(l["nature"] == "reelle" for l in sujet["lectures"]):
            continue
        journal: list[dict] = []
        t0 = time.time()
        lire_exigences(sujet["demande"], modele=modele, verifier=verifier_fidele(sujet["demande"]), reparations=0,
                       journal=journal)
        premiere = next((t for t in journal if isinstance(t.get("reponse"), dict)), None)
        if premiere is None:
            print(f"{sujet['id']} : aucune lecture exploitable ({journal[-1] if journal else 'journal vide'})"[:400])
            continue
        n = sum(1 for l in sujet["lectures"] if l["nature"] == "reelle") + 1
        lecture = {"id": f"reelle_{n}", "nature": "reelle",
                   "origine": f"modèle local {modele}, {dt.datetime.now().strftime('%d/%m/%Y %H:%M')}, premier tour "
                              f"({time.time() - t0:.0f} s)", "lecture": premiere["reponse"]}
        sujet["lectures"].append(lecture)
        ajoutees.append(cle(sujet, lecture))
        CORPUS.write_text(json.dumps(corpus, ensure_ascii=False, indent=1))     # écrit à chaque sujet : rien de perdu
    return ajoutees


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--sujets", help="identifiants séparés par des virgules (défaut : tous)")
    a.add_argument("--lire", metavar="MODELE", help="ajoute une lecture réelle du modèle local (sous le verrou lourd)")
    a.add_argument("--enregistrer", action="store_true", help="sans régression, la référence prend les nouveaux états")
    args = a.parse_args(argv)
    sujets = set(args.sujets.split(",")) if args.sujets else None
    corpus = json.loads(CORPUS.read_text())
    if args.lire:
        print("lectures ajoutées :", ", ".join(lire(corpus, args.lire, sujets)) or "aucune")
    reference = json.loads(REFERENCE.read_text()) if REFERENCE.exists() else {}
    reference_physique = json.loads(REFERENCE_PHYSIQUE.read_text()) if REFERENCE_PHYSIQUE.exists() else {}
    resultats = rejouer(corpus, sujets)
    b = bilan(resultats, reference, reference_physique)
    SORTIES.mkdir(parents=True, exist_ok=True)
    rapport = SORTIES / f"{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    rapport.write_text(json.dumps({"bilan": b, "resultats": resultats}, ensure_ascii=False, indent=1))
    for k, r in resultats.items():
        print(f"{'OK ' if r['conforme'] else ('PHY' if r.get('refus_physique') else 'NON')} {k:40s} {r['duree_s']:6.1f} s  {r['ecart'][:150]}")
    print(json.dumps({k: v for k, v in b.items() if k != "par_sujet"}, ensure_ascii=False))
    print("rapport :", rapport)
    if b["regressions"]:
        print("RÉGRESSION : " + ", ".join(b["regressions"]) + " — correction refusée", file=sys.stderr)
        return 1
    if args.enregistrer:
        nouvelle = dict(reference)
        nouvelle.update({k: r.get("conforme_geometrie", r["conforme"]) for k, r in resultats.items()})
        REFERENCE.write_text(json.dumps(dict(sorted(nouvelle.items())), ensure_ascii=False, indent=1) + "\n")
        phys = dict(reference_physique)
        phys.update({k: r["conforme"] for k, r in resultats.items()})
        REFERENCE_PHYSIQUE.write_text(json.dumps(dict(sorted(phys.items())), ensure_ascii=False, indent=1) + "\n")
        print("référence enregistrée :", REFERENCE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
