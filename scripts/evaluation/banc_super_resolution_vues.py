#!/usr/bin/env python3
"""Banc : la super-résolution des vues (SeedVR2) améliore-t-elle la projection multi-vues, vue par vue ?

Pourquoi (06/12/2026) : l'essai SeedVR2 du pipeline n'était jugé que sur la vue de face (structure 0,6202 → 0,635),
sans témoin ni écart de couleur ; un agrandissement peut monter la face et dégrader le dos ou les côtés. Ce banc
projette le MÊME modèle deux fois, en boucle fermée avec témoins (`texture_reference_hd.projeter_controle`) :
    sans : chaque vue telle quelle ;
    avec : chaque vue agrandie, JUGÉE contre son image d'origine (jamais contre l'agrandissement) ;
puis, si le résultat est partagé, une troisième projection « par vue » qui ne prend l'agrandissement que pour les vues
où le juge l'a placé au-dessus. Pour chaque livrable et chaque vue, le juge de fidélité (`juge_3d.fidelite`, contre
l'image d'origine) donne la structure (corrélation des gradients), l'écart de couleur ΔE (médiane fine après
correction de lumière) et le rapport d'énergie haute fréquence ; le verdict global est `juge_3d.verdict` (exigence
fidelite_reference) et l'accord global la moyenne des structures des vues.

Règle d'adoption (aucune valeur propre à un sujet) : l'agrandissement n'est adopté que si, sur AUCUNE vue, la
structure ne baisse au-delà du bruit ni l'écart de couleur ne monte au-delà du bruit, et que l'accord global monte.
Bruit : structure ±0,001 (le juge arrondit à 4 décimales et une vue témoin inchangée varie de ce pas d'un rejeu à
l'autre, 0,1338/0,1335 le 05/12/2026) ; ΔE +0,3 (écart juste perceptible de CIE ΔE*ab ≈ 1 ramené à la médiane fine,
critère du fil textures du 06/12/2026).

    python scripts/evaluation/banc_super_resolution_vues.py MODELE.glb SORTIE/ \
        --vue face:ORIG.png:AGRANDIE.png --vue dos:ORIG.png:AGRANDIE.png:0,0,-1 ...

La première vue, sans direction, est la référence (sa caméra est retrouvée par le juge) ; les autres donnent la
direction de leur caméra depuis le centre de l'objet, cherchée autour par le juge.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE / "application" / "python-services"))

BRUIT_STRUCTURE = 0.001
BRUIT_DELTA_E = 0.3
F3D = Path.home() / ".local" / "bin" / "f3d"


def _vues(specs: list[str]) -> list[dict[str, Any]]:
    vues = []
    for i, s in enumerate(specs):
        m = s.split(":")
        if len(m) < 3:
            raise SystemExit("--vue NOM:ORIGINE:AGRANDIE[:X,Y,Z] attendu, reçu %r" % s)
        camera = None
        if len(m) > 3:
            camera = {"depuis": [float(t) for t in m[3].split(",")], "verticale": "Y", "roulis_deg": 0.0,
                      "distance_relative": None, "chercher": True}
        elif i:
            raise SystemExit("seule la première vue (la référence) peut omettre sa direction : %r" % s)
        vues.append({"nom": m[0], "origine": m[1], "agrandie": m[2], "camera": camera})
    return vues


def mesurer_vue(glb: str | Path, origine: str | Path) -> dict[str, Any]:
    from juge_3d import fidelite

    r = fidelite.mesurer(glb, origine, camera_libre=True)
    structure = (r.get("structure") or {}).get("correlation_gradients")
    couleur = r.get("couleur") or {}
    fine = couleur.get("fine_apres_correction") or couleur.get("fine") or {}
    detail = r.get("detail") or {}
    return {"structure": structure, "delta_e": fine.get("mediane"),
            "rapport_hf": detail.get("rapport_energie_haute_frequence"), "mesurable": bool(r.get("mesurable"))}


def juger(glb: str | Path, vues: list[dict[str, Any]]) -> dict[str, Any]:
    from juge_3d import verdict

    par_vue = {v["nom"]: mesurer_vue(glb, v["origine"]) for v in vues}
    structures = [m["structure"] for m in par_vue.values() if m["structure"] is not None]
    v = verdict.juger(glb, ["fidelite_reference"], contexte={"reference": vues[0]["origine"]})
    return {"glb": str(glb), "par_vue": par_vue,
            "accord_global": round(sum(structures) / len(structures), 4) if structures else None,
            "verdict": v.get("verdict"), "verdict_resume": verdict.resume(v)}


def projeter(glb: str | Path, vues: list[dict[str, Any]], agrandies: set[str], sortie: Path) -> dict[str, Any]:
    import texture_reference_hd as thd

    liste = []
    for v in vues:
        origine = thd._lire_rgba(v["origine"])
        if v["nom"] in agrandies:
            liste.append(thd.Vue(thd._lire_rgba(v["agrandie"]), dict(v["camera"]) if v["camera"] else None,
                                 v["nom"], juge=origine))
        else:
            liste.append(thd.Vue(origine, dict(v["camera"]) if v["camera"] else None, v["nom"]))
    t0 = time.time()
    r = thd.projeter_controle(glb, liste, sortie)
    return {"ecrit": sortie.is_file(), "duree_s": round(time.time() - t0, 1), "controle": r.get("controle"),
            "pannes": r.get("pannes")}


def comparer(sans: dict[str, Any], avec: dict[str, Any]) -> dict[str, Any]:
    """Par vue : l'agrandissement gagne, perd ou ne change rien (au bruit près), et pourquoi."""
    par_vue, pertes = {}, []
    for nom, a in sans["par_vue"].items():
        b = avec["par_vue"].get(nom) or {}
        ds = None if a["structure"] is None or b.get("structure") is None else b["structure"] - a["structure"]
        de = None if a["delta_e"] is None or b.get("delta_e") is None else b["delta_e"] - a["delta_e"]
        raisons = []
        if ds is not None and ds < -BRUIT_STRUCTURE:
            raisons.append("structure %+.4f" % ds)
        if de is not None and de > BRUIT_DELTA_E:
            raisons.append("ΔE %+.3f" % de)
        gagne = not raisons and ((ds is not None and ds > BRUIT_STRUCTURE) or (de is not None and de < -BRUIT_DELTA_E))
        par_vue[nom] = {"d_structure": None if ds is None else round(ds, 4), "d_delta_e": None if de is None else round(de, 3),
                        "d_rapport_hf": (None if a["rapport_hf"] is None or b.get("rapport_hf") is None
                                         else round(b["rapport_hf"] - a["rapport_hf"], 4)),
                        "issue": "perd" if raisons else ("gagne" if gagne else "neutre"), "raisons": raisons}
        if raisons:
            pertes.append(nom)
    monte = (sans["accord_global"] is not None and avec["accord_global"] is not None
             and avec["accord_global"] > sans["accord_global"] + BRUIT_STRUCTURE)
    return {"par_vue": par_vue, "vues_qui_perdent": pertes, "accord_global_monte": monte,
            "adopte": not pertes and monte}


def planches(glb: Path, dossier: Path) -> list[str]:
    """Rendus f3d (vrai rendu PBR) face, dos, profils."""
    if not F3D.is_file() or not glb.is_file():
        return []
    sorties = []
    for nom, azimut in (("face", 0), ("profil_90", 90), ("dos", 180), ("profil_270", 270)):
        png = dossier / ("%s_%s.png" % (glb.stem, nom))
        cmd = [str(F3D), str(glb), "--up=+Y", "--output", str(png), "--resolution", "1024,1024",
               "--camera-azimuth-angle", str(azimut), "--bg-color", "0.5,0.5,0.5"]
        try:
            subprocess.run(cmd, check=True, timeout=300, capture_output=True)
            sorties.append(str(png))
        except Exception as exc:  # noqa: BLE001 - un rendu manquant est dit dans le rapport, pas caché
            sorties.append("échec %s : %r" % (png, exc))
    return sorties


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("modele")
    a.add_argument("sortie")
    a.add_argument("--vue", action="append", required=True, metavar="NOM:ORIGINE:AGRANDIE[:X,Y,Z]")
    o = a.parse_args(arguments)
    vues = _vues(o.vue)
    dossier = Path(o.sortie)
    dossier.mkdir(parents=True, exist_ok=True)
    rapport: dict[str, Any] = {"schema": "aurora.banc-super-resolution-vues.v1", "modele": o.modele, "vues": vues,
                               "bruit": {"structure": BRUIT_STRUCTURE, "delta_e": BRUIT_DELTA_E}}
    fichier = dossier / "rapport.json"

    def ecrire() -> None:
        fichier.write_text(json.dumps(rapport, ensure_ascii=False, indent=1, default=str))

    rapport["avant"] = juger(o.modele, vues)
    ecrire()
    tous = {v["nom"] for v in vues}
    for cle, agrandies in (("sans", set()), ("avec", tous)):
        glb = dossier / ("%s_%s.glb" % (Path(o.modele).stem, cle))
        rapport["projection_" + cle] = projeter(o.modele, vues, agrandies, glb)
        rapport[cle] = juger(glb if glb.is_file() else o.modele, vues)
        ecrire()
    comp = comparer(rapport["sans"], rapport["avec"])
    rapport["comparaison"] = comp
    gagnantes = {n for n, c in comp["par_vue"].items() if c["issue"] == "gagne"}
    decision = "adopte_partout" if comp["adopte"] else "refuse"
    if not comp["adopte"] and gagnantes and gagnantes != tous:
        glb = dossier / ("%s_par_vue.glb" % Path(o.modele).stem)
        rapport["projection_par_vue"] = projeter(o.modele, vues, gagnantes, glb)
        rapport["par_vue"] = juger(glb if glb.is_file() else o.modele, vues)
        comp_pv = comparer(rapport["sans"], rapport["par_vue"])
        rapport["comparaison_par_vue"] = comp_pv
        if comp_pv["adopte"]:
            decision = "adopte_sur_les_vues_gagnantes"
    rapport["decision"] = {"issue": decision, "vues_agrandies": sorted(gagnantes) if decision.endswith("gagnantes")
                           else (sorted(tous) if decision == "adopte_partout" else [])}
    ecrire()
    rendus = dossier / "rendus_f3d"
    rendus.mkdir(exist_ok=True)
    rapport["rendus_f3d"] = {}
    for cle in ("sans", "avec", "par_vue"):
        glb = dossier / ("%s_%s.glb" % (Path(o.modele).stem, cle))
        if glb.is_file():
            rapport["rendus_f3d"][cle] = planches(glb, rendus)
    ecrire()
    print(json.dumps({"decision": rapport["decision"], "comparaison": comp}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
