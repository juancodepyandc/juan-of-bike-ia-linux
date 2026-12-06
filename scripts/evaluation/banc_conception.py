"""Banc de la conception d'ingénieur : demandes complexes variées, critères mesurables, avant/après.

Modes :
  --mode cahiers   les cahiers des charges de référence du banc (mesure le dimensionnement seul, sans modèle) ;
  --mode modele    le cahier est écrit par le modèle local (Ollama), sans aucune aide : mesure Aurora seule ;
  --avant DOSSIERS rapports de l'ancienne chaîne (assemblage seul) : mêmes critères, mesurés sur ce qu'elle produit.

Critères (tous calculés, aucun jugement à la main) :
  cahier_fidele        chaque grandeur chiffrée de la demande est dans le cahier, convertie
  fonctions_couvertes  chaque fonction a un sous-système dimensionné
  objectifs_tenus      autonomie, vitesse… atteintes ou dépassées (valeurs calculées)
  verifications        toutes les vérifications chiffrées du dossier tiennent
  electrique           architecture complète (source, protection, fils, pilotes) sans écart
  nomenclature_reelle  chaque composant a une référence du commerce et une source
  bouclage_masse       la conception tient sa propre masse (masse réelle ≤ masse de dimensionnement + 1 %)
  gamme                gamme de câblage et d'essais présente (≥ 5 étapes)
  verdict_juste        conforme quand c'est faisable ; infaisable dit avec un écart chiffré quand ça ne l'est pas
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))

from application import engineering_conception as ec  # noqa: E402

BANC = RACINE / "tests_agi" / "fixtures" / "banc_conception.json"
CRITERES = ("cahier_fidele", "fonctions_couvertes", "objectifs_tenus", "verifications", "electrique", "nomenclature_reelle",
            "bouclage_masse", "gamme", "verdict_juste")


def evaluer(cas: dict, cdc: dict | None, dossier: dict | None) -> dict:
    r = {k: False for k in CRITERES}
    if not cdc or not dossier:
        return r
    r["cahier_fidele"] = not ec.verifier_cahier_fidele(cas["demande"], cdc)
    ids = {f["id"] for f in cdc.get("fonctions") or []}
    sss = {s["id"]: s for s in dossier["sous_systemes"]}
    r["fonctions_couvertes"] = bool(ids) and all(i in sss and sss[i].get("faisable") and sss[i]["composants"] for i in ids)
    res = dossier.get("resume") or {}
    obj = cas.get("objectifs") or {}
    r["objectifs_tenus"] = all((res.get(k) or 0) >= v * 0.999 for k, v in obj.items())
    r["verifications"] = bool(dossier["verifications"]) and all(v["ok"] for v in dossier["verifications"])
    a = dossier.get("architecture_electrique") or {}
    r["electrique"] = bool(a.get("source") and a.get("fils") and a.get("protection")) and not any(
        "energie_electricite" in e for e in dossier["ecarts"])
    r["nomenclature_reelle"] = bool(dossier["nomenclature"]) and all(l.get("ref") and l.get("source") for l in dossier["nomenclature"])
    # la conception tient sa propre masse : masse réelle ≤ masse pour laquelle elle a été dimensionnée (+1 %)
    r["bouclage_masse"] = bool(dossier.get("bouclage_converge"))
    r["gamme"] = len(dossier.get("gamme_electrique") or []) >= 5
    if cas.get("attendu") == "infaisable":
        r["verdict_juste"] = not dossier["conforme"] and any(re.search(r"\d", e) for e in dossier["ecarts"] + [
            f"{v['critere']} {v['valeur']}" for v in dossier["verifications"] if not v["ok"]])
        # pour une demande impossible, les critères de réussite n'ont pas de sens : seul le verdict compte
        for k in CRITERES:
            if k not in ("cahier_fidele", "verdict_juste"):
                r[k] = None
    else:
        r["verdict_juste"] = bool(dossier["conforme"])
    return r


def evaluer_ancien_rapport(rapport: dict, demande: str) -> dict:
    """Mêmes critères sur un rapport de l'ancienne chaîne (assemblage seul) : ce qu'il contient réellement."""
    r = {k: False for k in CRITERES}
    noms = json.dumps(rapport, ensure_ascii=False).lower()
    r["cahier_fidele"] = False                                   # pas de cahier des charges chiffré
    r["fonctions_couvertes"] = False                             # aucune fonction dimensionnée (pièces et liaisons seulement)
    r["objectifs_tenus"] = any(k in noms for k in ("autonomie", "poussée/poids", "poussee_poids"))
    r["verifications"] = False
    r["electrique"] = any(k in noms for k in ("fusible", "awg", "régulateur", "regulateur"))
    from application import engineering_catalogue as cat
    refs = {a["ref"].lower() for a in cat.tous_les_articles()}
    achetees = (rapport.get("nomenclature") or {}).get("achetees", [])
    r["nomenclature_reelle"] = bool(achetees) and all((l.get("reference") or "").lower() in refs for l in achetees)
    r["bouclage_masse"] = False
    r["gamme"] = False                                           # gamme mécanique seule, aucune étape électrique ni essai
    r["verdict_juste"] = False
    return r


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("--mode", choices=["cahiers", "modele"], default="cahiers")
    a.add_argument("--modele")
    a.add_argument("--seulement", nargs="*")
    a.add_argument("--avant", nargs="*", help="rapport.json de l'ancienne chaîne")
    a.add_argument("--volume", action="store_true", help="mettre aussi en volume les robots à pattes (STEP, STL, glTF, rendus)")
    a.add_argument("--sortie", default=str(RACINE / "application" / "output" / "conception" / "banc"))
    args = a.parse_args()
    banc = json.loads(BANC.read_text(encoding="utf-8"))
    sortie = Path(args.sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    lignes = []
    if args.avant:
        for chemin in args.avant:
            rap = json.loads(Path(chemin).read_text(encoding="utf-8"))
            r = evaluer_ancien_rapport(rap, rap.get("demande", ""))
            lignes.append({"id": Path(chemin).parent.name, "mode": "avant", "criteres": r})
    for cas in banc["demandes"]:
        if args.seulement and cas["id"] not in args.seulement:
            continue
        t0 = time.time()
        journal: list = []
        if args.mode == "cahiers":
            cdc = cas["cahier"]
            dossier = ec.concevoir_projet(cdc)
            tours = 0
            lecture = None
        else:
            lec = ec.lire_cahier_des_charges(cas["demande"], modele=args.modele, journal=journal)
            cdc = lec.get("cahier") if lec.get("ok") else None
            dossier = lec.get("conception")
            if cdc and dossier is None and lec.get("projet") is not False:
                dossier = ec.concevoir_projet(cdc)
            tours = lec.get("tours")
            lecture = {"ok": lec.get("ok"), "raison": lec.get("raison"), "modele": lec.get("modele")}
        r = evaluer(cas, cdc, dossier)
        d = sortie / args.mode / cas["id"]
        d.mkdir(parents=True, exist_ok=True)
        if dossier:
            ec.ecrire_dossier(dossier, d)
        volume = None
        if args.volume and dossier and dossier.get("faisable") and any(
                s.get("geometrie") for s in dossier.get("sous_systemes") or []):
            from application import engineering_mise_en_volume as mv
            rv = mv.mettre_en_volume(dossier, d / "maquette_3d")
            volume = {"ok": rv["verification"]["ok"], "controles_ok": sum(c["ok"] for c in rv["verification"]["controles"]),
                      "controles": len(rv["verification"]["controles"]), "dossier": str(d / "maquette_3d")}
        (d / "journal.json").write_text(json.dumps({"cahier": cdc, "journal": journal}, ensure_ascii=False, indent=2, default=str),
                                        encoding="utf-8")
        lignes.append({"id": cas["id"], "mode": args.mode, "criteres": r, "tours_cahier": tours, "lecture": lecture, "volume": volume,
                       "duree_s": round(time.time() - t0, 1),
                       "resume": (dossier or {}).get("resume"), "ecarts": (dossier or {}).get("ecarts")})
        print(json.dumps(lignes[-1], ensure_ascii=False, default=str), flush=True)
    synthese = {}
    for mode in sorted({l["mode"] for l in lignes}):
        ls = [l for l in lignes if l["mode"] == mode]
        tot = ok = 0
        for l in ls:
            for k, v in l["criteres"].items():
                if v is None:
                    continue
                tot += 1
                ok += bool(v)
        synthese[mode] = {"cas": len(ls), "criteres_tenus": ok, "criteres": tot, "taux": round(ok / max(tot, 1), 4),
                          "cas_parfaits": sum(1 for l in ls if all(v is not False for v in l["criteres"].values()))}
    (sortie / f"synthese_{args.mode}.json").write_text(json.dumps({"synthese": synthese, "lignes": lignes}, ensure_ascii=False, indent=2,
                                                                 default=str), encoding="utf-8")
    print(json.dumps(synthese, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
