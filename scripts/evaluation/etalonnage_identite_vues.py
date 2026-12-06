#!/usr/bin/env python3
"""Étalonnage du contrôle d'identité des vues générées (`vues_angles_qwen.controle_identite`) sur les sujets du disque.

Pourquoi (06/12/2026) : le seuil SEUIL_IDENTITE = 0,26 avait été posé sur un seul sujet (deux vues fidèles 0,161 et
0,185, une vue qui avait changé de sujet 0,341). Le banc de vues générées sur 8 sujets attend une machine distante ;
en attendant, la mesure elle-même s'étalonne sur ce qui est déjà sur le disque : les rendus face/dos/gauche/droite
(RGBA, détourage exact) des livrables du banc 3D. Pour chaque sujet :
    authentique : distance d'une vue de côté (gauche, droite) aux vues face et dos DU MÊME sujet — c'est le cas
                  « vue fidèle » que le contrôle doit laisser passer ;
    imposteur   : distance de la même vue de côté aux vues face et dos d'un AUTRE sujet (autre nom de cas du banc,
                  jamais un rejeu du même cas) — c'est le cas « la vue a changé de sujet » qu'il doit arrêter.
Le seuil retenu minimise l'erreur équilibrée (moyenne des faux refus et des fausses acceptations) ; à erreur égale, le
milieu de l'intervalle optimal. Les rendus d'un même modèle sont plus cohérents entre eux que des vues générées :
la distribution authentique est donc une borne basse, et le rapport donne aussi la place des trois points mesurés
sur des vues réellement générées.

    python scripts/evaluation/etalonnage_identite_vues.py SORTIE.json [--banc DOSSIER ...]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE / "application" / "python-services"))

# Les sorties vivent dans le dépôt principal, pas dans un arbre de travail secondaire.
BANC = Path.home() / "AuroraIA" / "application" / "output" / "3d" / "banc"
VUES = {"face": 0, "gauche": 90, "dos": 180, "droite": 270}
# Points mesurés sur des vues réellement générées (Qwen, personnage du banc 20261128_nuit, 06/12/2026).
POINTS_GENERES = {"fideles": [0.161, 0.185], "autre_sujet": [0.341]}


def sujets(racines: list[Path]) -> list[dict[str, Any]]:
    trouves = []
    for racine in racines:
        for apercus in sorted(racine.glob("*/*/apercus")):
            chemins = {n: apercus / ("vue_%s.png" % n) for n in VUES}
            if all(p.is_file() for p in chemins.values()):
                cas = apercus.parent.name.rsplit("_t", 1)[0]
                trouves.append({"run": str(apercus.parent), "cas": cas, "vues": chemins})
    return trouves


def seuil_optimal(authentiques: list[float], imposteurs: list[float]) -> dict[str, Any]:
    valeurs = sorted(set(authentiques + imposteurs))
    candidats = [(a + b) / 2 for a, b in zip(valeurs, valeurs[1:])] or valeurs
    meilleur, ex = None, []
    for t in candidats:
        frr = sum(d > t for d in authentiques) / max(len(authentiques), 1)
        far = sum(d <= t for d in imposteurs) / max(len(imposteurs), 1)
        e = (frr + far) / 2
        if meilleur is None or e < meilleur - 1e-12:
            meilleur, ex = e, [t]
        elif abs(e - meilleur) <= 1e-12:
            ex.append(t)
    t = (min(ex) + max(ex)) / 2
    return {"seuil": round(t, 4), "erreur_equilibree": round(meilleur, 4), "intervalle_optimal": [round(min(ex), 4), round(max(ex), 4)],
            "faux_refus": round(sum(d > t for d in authentiques) / max(len(authentiques), 1), 4),
            "fausses_acceptations": round(sum(d <= t for d in imposteurs) / max(len(imposteurs), 1), 4)}


def quantiles(v: list[float]) -> dict[str, float]:
    import numpy as np

    a = np.asarray(v, float)
    return {k: round(float(np.quantile(a, q)), 4) for k, q in
            (("min", 0), ("p05", .05), ("p25", .25), ("mediane", .5), ("p75", .75), ("p95", .95), ("max", 1))} | {"n": len(v)}


def main(arguments: list[str] | None = None) -> int:
    import vues_angles_qwen as vq
    from PIL import Image

    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("sortie")
    a.add_argument("--banc", action="append", default=None)
    o = a.parse_args(arguments)
    liste = sujets([Path(b) for b in (o.banc or [str(BANC)])])
    if len({s["cas"] for s in liste}) < 2:
        raise SystemExit("il faut au moins deux cas de sujets avec les quatre rendus : %d trouvé(s)" % len(liste))
    signatures = {}
    for s in liste:
        signatures[s["run"]] = {n: vq.signature_couleurs(Image.open(p)) for n, p in s["vues"].items()}
    authentiques, imposteurs, detail = [], [], []
    for s in liste:
        sig = signatures[s["run"]]
        for cote in ("gauche", "droite"):
            d = vq.distance_identite(sig[cote], [sig["face"], sig["dos"]])
            authentiques.append(d)
            detail.append({"run": s["run"], "vue": cote, "contre": s["run"], "type": "authentique", "distance": round(d, 4)})
            for autre in liste:
                if autre["cas"] == s["cas"]:
                    continue
                sa = signatures[autre["run"]]
                d = vq.distance_identite(sig[cote], [sa["face"], sa["dos"]])
                imposteurs.append(d)
                detail.append({"run": s["run"], "vue": cote, "contre": autre["run"], "type": "imposteur",
                               "distance": round(d, 4)})
    choix = seuil_optimal(authentiques, imposteurs)
    t = choix["seuil"]
    rapport = {"schema": "aurora.etalonnage-identite-vues.v1", "sujets": len(liste),
               "cas": sorted({s["cas"] for s in liste}), "seuil_actuel": vq.SEUIL_IDENTITE,
               "authentiques": quantiles(authentiques), "imposteurs": quantiles(imposteurs), "choix": choix,
               "points_generes": {k: [{"distance": d, "verdict_au_seuil": "fidele" if d <= t else "autre_sujet"}
                                      for d in v] for k, v in POINTS_GENERES.items()},
               "points_generes_bien_classes": all(d <= t for d in POINTS_GENERES["fideles"])
               and all(d > t for d in POINTS_GENERES["autre_sujet"]),
               "detail": detail}
    Path(o.sortie).parent.mkdir(parents=True, exist_ok=True)
    Path(o.sortie).write_text(json.dumps(rapport, ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in rapport.items() if k != "detail"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
