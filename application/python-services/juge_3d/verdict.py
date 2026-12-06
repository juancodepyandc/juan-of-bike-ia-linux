"""Verdict du juge général : confronter ce qui a été MESURÉ à ce que la demande EXIGE.

Les instruments (`solidite`, `texture`, `rig`, `fidelite`, …) mesurent et ne jugent pas. Ici, et ici seulement,
une mesure devient un contrôle : une grandeur, un sens (« au plus », « au moins ») et un seuil. Chaque seuil est
inscrit au registre `seuils` avec son ORIGINE — une définition géométrique, ou des mesures datées sur des
fichiers réels (`etalonnage.py`). Le cliquet du registre ne le resserre que sur des livraisons acceptées, et
jamais ne le relâche.

Trois règles tiennent le verdict :

1. **Ce que la demande exige, rien d'autre.** Une exigence est un nom (`volume_ferme`, `rig_complet`, …) porté
   par la demande ; elle rassemble des contrôles. Aucun contrôle ne connaît un sujet : il lit une mesure.
   Certains contrôles ne s'appliquent que si le contexte le dit (un squelette humanoïde n'est attendu que d'un
   humanoïde) : le contexte vient de la lecture de la demande, pas du verdict.
2. **Une mesure absente est un échec.** Instrument en panne, donnée manquante, fichier illisible : le contrôle
   est « non mesuré » et l'exigence est manquée. Rien n'est jamais accepté faute d'avoir pu regarder.
3. **Ce qui n'est pas encore jugé est dit.** Une exigence sans contrôle écrit n'est ni tenue ni manquée : elle
   est « non jugée », listée à part, et le verdict d'ensemble est alors « incomplet » et non « accepté ».

Le verdict rend, pour chaque exigence, ses contrôles avec la mesure, le seuil et son origine ; puis la liste des
contrôles manqués, lisible par une boucle de réparation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Callable

from juge_3d import controles as _controles  # noqa: F401 - inscrit les exigences au chargement
from juge_3d import mesures, seuils
from juge_3d.exigences import BESOINS, EXIGENCES, Contexte, Controle, Rapports, instruments_utiles

SCHEMA = "aurora.juge-3d.verdict.v1"
_AUCUN_CONTROLE = "aucun contrôle n'est encore écrit pour cette exigence"

def _juger_controle(c: Controle, rapports: Rapports, contexte: Contexte, etat: dict[str, Any]) -> dict[str, Any]:
    ligne: dict[str, Any] = {"cle": c.cle, "libelle": c.libelle, "instrument": c.instrument, "sens": c.sens,
                             "seuil": seuils.valeur(c.cle, etat), "origine": c.origine}
    if c.applicable is not None and not c.applicable(rapports, contexte):
        ligne.update({"statut": "sans_objet", "mesure": None})
        return ligne
    # Une mesure calculée peut dire pourquoi elle est impossible (un texte au lieu d'un nombre) : ce motif est
    # rendu, plutôt qu'une absence sans explication.
    brute = c.mesure(rapports, contexte) if callable(c.mesure) else None
    valeur = c.lire(rapports, contexte)
    ligne["mesure"] = valeur
    if valeur is None:
        rapport = (rapports.get("instruments") or rapports).get(c.instrument)
        motif = brute if isinstance(brute, str) and brute else \
            (rapport or {}).get("motif") if isinstance(rapport, dict) else None
        ligne.update({"statut": "non_mesure", "motif": motif or "mesure absente du rapport de l'instrument"})
        if c.avis:
            ligne["statut"] = "avis"
        return ligne
    ligne["statut"] = "tenu" if seuils.respecte(c.cle, valeur, etat) else "manque"
    if c.avis and ligne["statut"] == "manque":
        ligne.update({"statut": "avis", "motif": c.avis})
    return ligne


def juger(livrable: str | Path | None, exigences: list[str], *, contexte: Contexte | None = None,
          rapports: Rapports | None = None, etat_seuils: dict[str, Any] | None = None,
          dire: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Verdict d'un livrable pour les exigences d'une demande.

    `contexte` : ce que la demande dit du sujet et ce qu'elle fournit — `reference` (image détourée), `verite`
    (maillage exact), `plus_grande_dimension_m`, et les attentes que seuls certains contrôles lisent.
    `rapports` : mesures déjà faites (forme de `mesures.mesurer_tout`) ; sinon les instruments utiles sont lancés.
    """
    contexte = dict(contexte or {})
    etat = etat_seuils if etat_seuils is not None else seuils.lire()
    if rapports is None:
        dimension = contexte.get("plus_grande_dimension_m")
        rapports = mesures.mesurer_tout(livrable, reference=contexte.get("reference"), verite=contexte.get("verite"),
                                        plus_grande_dimension_mm=None if dimension is None else 1000.0 * dimension,
                                        instruments=instruments_utiles(exigences), dire=dire)
    sortie: dict[str, Any] = {"schema": SCHEMA, "fichier": None if livrable is None else str(livrable),
                              "exigences": {}, "manques": [], "avis": [], "non_jugees": [],
                              "ratchet_level": int(etat.get("ratchet_level", 0))}
    for exigence in exigences:
        controles = EXIGENCES.get(exigence)
        if not controles:
            sortie["exigences"][exigence] = {"statut": "non_jugee", "controles": [], "motif": _AUCUN_CONTROLE}
            sortie["non_jugees"].append(exigence)
            continue
        lignes = [_juger_controle(c, rapports, contexte, etat) for c in controles]
        appliques = [l for l in lignes if l["statut"] != "sans_objet"]
        fautifs = [l for l in appliques if l["statut"] in ("manque", "non_mesure")]
        manquants = [b for b in BESOINS.get(exigence, ()) if not contexte.get(b)]
        if not appliques and exigence in _controles.MOTIF_SI_RIEN_NE_S_APPLIQUE:
            # La demande a dit quelque chose qu'aucun contrôle écrit ne sait mesurer : ce n'est pas « sans objet ».
            sortie["exigences"][exigence] = {"statut": "non_jugee", "controles": lignes,
                                             "motif": _controles.MOTIF_SI_RIEN_NE_S_APPLIQUE[exigence](contexte)}
            sortie["non_jugees"].append(exigence)
            continue
        if not appliques:
            statut = "sans_objet"
        elif fautifs:
            statut = "manquee"
        else:
            statut = "tenue"
        bloc: dict[str, Any] = {"statut": statut, "controles": lignes}
        if manquants and fautifs:
            bloc["motif"] = "non fourni par la demande : " + ", ".join(manquants)
        sortie["exigences"][exigence] = bloc
        for l in lignes:
            if l["statut"] == "avis":
                sortie["avis"].append({"exigence": exigence, **{k: l.get(k) for k in
                                                               ("cle", "libelle", "mesure", "seuil", "sens", "motif")}})
        for l in fautifs:
            sortie["manques"].append({"exigence": exigence, **{k: l.get(k) for k in
                                                              ("cle", "libelle", "instrument", "statut", "mesure", "seuil",
                                                               "sens", "motif")}})
    if sortie["manques"]:
        sortie["verdict"] = "refuse"
    elif sortie["non_jugees"]:
        sortie["verdict"] = "incomplet"
    else:
        sortie["verdict"] = "accepte"
    sortie["mesures_retenues"] = {l["cle"]: l["mesure"] for bloc in sortie["exigences"].values()
                                  for l in bloc["controles"] if l["statut"] == "tenu"}
    return sortie


def consigner_si_accepte(verdict: dict[str, Any], chemin: Path | None = None) -> bool:
    """Une livraison ACCEPTÉE nourrit le cliquet de ses mesures. Rien d'autre ne le nourrit."""
    if verdict.get("verdict") != "accepte":
        return False
    seuils.consigner(verdict.get("mesures_retenues") or {}, chemin)
    return True


def consigner_livraison_acceptee(verdict: dict[str, Any], chemin: Path | None = None) -> bool:
    """Une livraison compte une fois par seuil, sur la moins bonne mesure de ses fichiers."""
    if verdict.get("verdict") != "accepte":
        return False
    retenues = {}
    for fichier in verdict["fichiers"].values():
        for cle, mesure in fichier["mesures_retenues"].items():
            if cle not in seuils.BASE:
                continue
            comparer = max if seuils.BASE[cle][0] == "max" else min
            retenues[cle] = comparer(retenues.get(cle, mesure), mesure)
    if not retenues:
        return False
    empreintes = set()
    for fichier in verdict["fichiers"].values():
        if not fichier["mesures_retenues"]:
            continue
        with Path(fichier["fichier"]).open("rb") as flux:
            empreinte = hashlib.sha256()
            for bloc in iter(lambda: flux.read(1024 * 1024), b""):
                empreinte.update(bloc)
            empreintes.add(empreinte.digest())
    livraison = hashlib.sha256(b"".join(sorted(empreintes))).hexdigest()
    seuils.consigner(retenues, chemin, livraison=livraison)
    return True


# Ce qu'une exigence regarde dit sur QUEL fichier d'une livraison animée elle se juge. La fidélité à la
# référence se lit dans la pose de la référence, donc sur le modèle statique : le fichier animé est livré dans
# une pose du mouvement. Le rig et le mouvement ne se lisent que dans le fichier animé. Tout le reste (solidité,
# texture, validité) doit tenir dans LES DEUX : le fichier animé est celui que l'utilisateur emploie, et le
# rig ne doit ni rouvrir la surface ni abîmer le dépliage.
# Une pièce s'imprime dans sa pose de modèle, pas dans une pose du mouvement : l'aptitude à l'impression se
# juge elle aussi sur le modèle statique.
DANS_LA_POSE_DE_REFERENCE = frozenset({"fidelite_reference", "fidelite_geometrique", "fidelite_identite",
                                       "aucun_voisin", "imprimable"})
DANS_LE_FICHIER_ANIME = frozenset({"rig_complet", "mouvement_juste", "mecanisme_juste", "physique_secondaire",
                                   "matiere_animee"})


def juger_une_livraison(statique: str | Path | None, anime: str | Path | None, exigences: list[str], *,
                        contexte: Contexte | None = None, etat_seuils: dict[str, Any] | None = None,
                        dire: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Verdict d'une livraison faite d'un modèle statique et, s'il existe, de son fichier animé.

    Rend le verdict de chaque fichier et le verdict d'ensemble : refusé si l'un refuse, incomplet si aucun ne
    refuse mais que l'un n'a pas tout jugé. Une exigence de mouvement sans fichier animé est manquée.
    """
    sortie: dict[str, Any] = {"schema": SCHEMA, "fichiers": {}}
    if etat_seuils is None:
        etat_seuils = seuils.lire()
    parts: list[dict[str, Any]] = []
    if anime is None:
        parts.append(juger(statique, exigences, contexte=contexte, etat_seuils=etat_seuils, dire=dire))
        sortie["fichiers"]["statique"] = parts[-1]
    else:
        pour_statique = [e for e in exigences if e not in DANS_LE_FICHIER_ANIME]
        pour_anime = [e for e in exigences if e not in DANS_LA_POSE_DE_REFERENCE]
        if statique is not None and pour_statique:
            parts.append(juger(statique, pour_statique, contexte=contexte, etat_seuils=etat_seuils, dire=dire))
            sortie["fichiers"]["statique"] = parts[-1]
        parts.append(juger(anime, pour_anime, contexte=contexte, etat_seuils=etat_seuils, dire=dire))
        sortie["fichiers"]["anime"] = parts[-1]
    etats = [v["verdict"] for v in parts]
    sortie["verdict"] = "refuse" if "refuse" in etats else "incomplet" if "incomplet" in etats else "accepte"
    sortie["manques"] = [{"fichier": nom, **m} for nom, v in sortie["fichiers"].items() for m in v["manques"]]
    sortie["avis"] = [{"fichier": nom, **m} for nom, v in sortie["fichiers"].items() for m in v.get("avis", [])]
    sortie["non_jugees"] = sorted({e for v in parts for e in v["non_jugees"]})
    sortie["resume"] = " | ".join("%s : %s" % (nom, resume(v)) for nom, v in sortie["fichiers"].items())
    return sortie


def resume(verdict: dict[str, Any]) -> str:
    """Une phrase par contrôle manqué, pour le journal et pour l'utilisateur."""
    # Un avis qui n'a rien pu mesurer le dit avec son motif : il ne passe pas pour une mesure tenue.
    reserves = ["%s : %s — %s, attendu %s %.4g (avis, ne refuse pas)" % (
        a["exigence"], a["libelle"],
        "non mesuré (%s)" % (a.get("motif") or "?") if a.get("mesure") is None else "mesuré %.4g" % a["mesure"],
        "au plus" if a.get("sens") == "max" else "au moins", a["seuil"]) for a in verdict.get("avis") or []]
    if verdict.get("verdict") == "accepte":
        return " ; ".join(["accepté : %d exigence(s) tenue(s)" % len(verdict.get("exigences") or {})] + reserves)
    lignes = []
    # Un instrument qui n'a rien pu mesurer manque tous ses contrôles pour la même raison : elle est dite une fois.
    muets: dict[tuple[str, str], int] = {}
    for m in verdict.get("manques") or []:
        if m["statut"] == "non_mesure":
            cle = (m["exigence"], str(m.get("motif")))
            muets[cle] = muets.get(cle, 0) + 1
    for (exigence, motif), nombre in muets.items():
        if nombre > 1:
            lignes.append("%s : %d contrôles non mesurés (%s)" % (exigence, nombre, motif))
    for m in verdict.get("manques") or []:
        if m["statut"] == "non_mesure":
            if muets[(m["exigence"], str(m.get("motif")))] > 1:
                continue
            lignes.append("%s : %s — non mesuré (%s)" % (m["exigence"], m["libelle"], m.get("motif")))
        else:
            lignes.append("%s : %s — mesuré %.4g, attendu %s %.4g" % (
                m["exigence"], m["libelle"], m["mesure"], "au plus" if m["sens"] == "max" else "au moins", m["seuil"]))
    for e in verdict.get("non_jugees") or []:
        motif = ((verdict.get("exigences") or {}).get(e) or {}).get("motif")
        lignes.append("%s : non jugée (%s)" % (e, motif if motif and motif != _AUCUN_CONTROLE else "aucun contrôle écrit"))
    return " ; ".join(lignes + reserves)


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Juger un livrable 3D contre les exigences d'une demande")
    a.add_argument("fichier")
    a.add_argument("--exigences", required=True, help="noms séparés par des virgules")
    a.add_argument("--reference", help="image détourée de la référence")
    a.add_argument("--verite", help="maillage exact, quand il existe")
    a.add_argument("--contexte", help="JSON du contexte de la demande")
    args = a.parse_args(arguments)
    contexte = json.loads(args.contexte) if args.contexte else {}
    if args.reference:
        contexte["reference"] = args.reference
    if args.verite:
        contexte["verite"] = args.verite
    v = juger(args.fichier, [e.strip() for e in args.exigences.split(",") if e.strip()], contexte=contexte, dire=print)
    print(json.dumps(v, ensure_ascii=False, indent=1))
    print(resume(v))
    return {"accepte": 0, "incomplet": 3}.get(v["verdict"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
