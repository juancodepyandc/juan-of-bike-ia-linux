"""Le juge mesuré au bout du pipeline : ce que la demande exige, ce qu'on répare, ce qu'on décide.

Jusqu'au 21/11/2026 la livraison était décidée par un modèle de vision qui regardait une planche à 384 px : il
donnait la même note à une coque plate et à un vrai volume, et laissait passer des rigs qui déchirent le maillage.
Ici la décision repose sur des MESURES (`juge_3d`) confrontées à ce que la demande exige ; l'avis du modèle de
vision reste consigné, il ne décide plus.

Ce module ne connaît aucun sujet. Il fait trois choses :

1. **Dire ce que la demande exige** (`exigences_de_la_demande`), à partir de faits de la demande : y a-t-il un
   seul sujet, une forme en volume est-elle attendue, une référence existe-t-elle, un fichier animé est-il livré.
2. **Réparer ce qui se répare exactement** avant de juger : aujourd'hui les fragments flottants. Une réparation
   ne dégrade jamais le fichier ; si elle ne suffit pas, le fichier reste tel quel.
3. **Décider** (`juger_la_livraison`) : accepté, ou refusé avec chaque contrôle manqué, sa mesure et son seuil.
   Un refus dit aussi s'il vaut la peine de REGÉNÉRER : seulement si tous les contrôles manqués dépendent du
   tirage (forme, texture, fidélité). Un défaut du système (un rig qui déchire) se retrouverait à l'identique
   au tirage suivant : le refaire coûterait une demi-heure pour le même refus.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

SCHEMA = "aurora.juge-livraison.v1"

# Familles de contrôles (le préfixe de leur clé) dont la mesure change d'un tirage à l'autre de la génération :
# forme, texture, fidélité. Les autres mesurent ce que le système fabrique de la même façon à chaque fois (rig,
# mouvement, échelle, validité du fichier, répartition des matières et de la transparence : observé le 21/11, un
# verre et son contenu sortent en UNE matière transmissive quel que soit le tirage). Se tromper dans ce sens
# coûte un refus dit ; se tromper dans l'autre coûte trois générations d'une demi-heure pour le même refus.
DEPEND_DU_TIRAGE = frozenset({"solidite", "texture", "fidelite", "verite"})


# Usage dit par la demande → exigence de livraison. L'affichage web n'ajoute rien à ce que tout fichier doit tenir.
EXIGENCE_D_USAGE = {"impression": "imprimable", "jeu": "pret_jeu", "film": "pret_film"}


def exigences_d_usage(usages: list | None) -> list[str]:
    """Exigences des usages que la demande a dits (contrat de lecture : liste de {usage, justification})."""
    noms = [u.get("usage") if isinstance(u, dict) else u for u in (usages or [])]
    return [EXIGENCE_D_USAGE[n] for n in dict.fromkeys(noms) if n in EXIGENCE_D_USAGE]


def exigences_de_la_demande(*, sujet_unique: bool, forme_attendue: str | None, texture: bool,
                            reference: str | Path | None, fichier_anime: bool, mouvement_demande: bool = False,
                            squelette_attendu: str | None = None, cote_m: dict[str, float] | None = None,
                            usages: list | None = None) -> tuple[list[str], dict[str, Any]]:
    """Exigences et contexte d'une demande, à partir de ses faits. Aucun sujet, aucun mot de la demande."""
    exigences = ["fichier_valide"]
    contexte: dict[str, Any] = {}
    if sujet_unique:
        exigences.append("sans_fragment")
    if forme_attendue == "volume":
        exigences.append("volume_ferme")
    if texture:
        exigences.append("texture_360")
    if reference:
        exigences.append("fidelite_reference")
        contexte["reference"] = str(reference)
    if fichier_anime:
        exigences.append("rig_complet")
        if squelette_attendu:
            contexte["squelette_attendu"] = squelette_attendu
        if squelette_attendu == "humanoide":
            # Décision du 20/11/2026 : un personnage riggé porte des doigts articulés et un visage articulé.
            contexte.update({"doigts_attendus": True, "visage_attendu": True})
        if mouvement_demande:
            exigences.append("mouvement_juste")
    if cote_m:
        exigences.append("echelle_reelle")
        contexte["cote_m"] = dict(cote_m)
    exigences += exigences_d_usage(usages)
    return exigences, contexte


def exigences_d_une_autre_voie(*, scene: bool, assemblage: bool, cote_m: dict[str, float] | None = None,
                               usages: list | None = None) -> tuple[list[str], dict[str, Any]]:
    """Exigences d'une livraison qui ne vient pas de la reconstruction d'un sujet : scène composée, assemblage
    d'ingénierie. Ce que tout fichier doit tenir, plus ce que cette voie promet."""
    exigences = ["fichier_valide"]
    contexte: dict[str, Any] = {}
    if scene:
        exigences.append("scene_coherente")
    if assemblage:
        exigences.append("mecanisme_juste")
    if cote_m:
        exigences.append("echelle_reelle")
        contexte["cote_m"] = dict(cote_m)
    exigences += exigences_d_usage(usages)
    return exigences, contexte


def reference_detouree(reference: str | Path | None, sortie: str | Path) -> tuple[str | None, str | None]:
    """La référence avec sa silhouette, et le motif quand elle n'est pas obtenue : (chemin, None) ou (None, motif).

    Une image sans canal alpha est détourée par l'outil du pipeline et écrite dans `sortie` ; une image déjà
    détourée est rendue telle quelle. Sans silhouette la fidélité ne se mesure pas : le motif est rendu pour être
    dit, jamais avalé.
    """
    if not reference:
        return None, "aucune image de référence"
    if not Path(reference).is_file():
        return None, "image de référence introuvable : %s" % reference
    from PIL import Image

    try:
        with Image.open(reference) as image:
            if image.mode in ("RGBA", "LA") and image.getchannel("A").getextrema()[0] < 250:
                return str(reference), None
        import volume_multivues

        rgba = volume_multivues.detourer(reference)
        bas, haut = rgba.getchannel("A").getextrema()
        if bas >= 250 or haut == 0:
            return None, "le détourage n'a rien séparé du fond"
        sortie = Path(sortie)
        sortie.parent.mkdir(parents=True, exist_ok=True)
        rgba.save(sortie)
        return str(sortie), None
    except Exception as erreur:  # noqa: BLE001 - la panne est rendue comme motif
        return None, "détourage en panne : %s: %s" % (type(erreur).__name__, str(erreur)[:200])


def _reparer(fichiers: dict[str, str | None], exigences: list[str], dire: Callable[[str], None] | None) -> list[dict]:
    """Réparations exactes, avant le jugement. Chaque rapport dit ce qui a été fait, ou pourquoi rien ne l'a été."""
    rapports = []
    # Tout fichier livré : rien de ce que rien n'utilise (images sans texture, copies d'images). Mesuré le
    # 21/11/2026 : jusqu'à 66 % du poids d'un fichier livré. Exact : ce qui s'affiche ne change pas.
    import fichier_allege

    for role, chemin in fichiers.items():
        if not chemin or not Path(chemin).is_file():
            continue
        try:
            rapport = fichier_allege.alleger(chemin)
        except Exception as erreur:  # noqa: BLE001 - une réparation en panne laisse le fichier intact
            rapport = {"modifie": False, "motif": "panne de la réparation : %s: %s" % (type(erreur).__name__, erreur)}
        rapports.append({"reparation": "fichier_allege", "fichier": role, **{
            k: rapport.get(k) for k in ("modifie", "octets", "part_retiree", "octets_d_images_retires", "motif")}})
        if rapport.get("modifie") and dire:
            dire("%s allégé : %d image(s) inutilisée(s) retirée(s), %.1f Mo → %.1f Mo" % (
                role, len(rapport.get("images_retirees") or []), rapport["octets"]["avant"] / 1e6,
                rapport["octets"]["apres"] / 1e6))
    # Tout fichier livré : chaque nœud, maillage, matériau et animation porte un nom (mesuré le 21/11/2026 : le
    # matériau des livraisons n'en portait aucun). Seul le texte du fichier change.
    import fichier_nomme

    for role, chemin in fichiers.items():
        if not chemin or not Path(chemin).is_file():
            continue
        try:
            rapport = fichier_nomme.nommer(chemin)
        except Exception as erreur:  # noqa: BLE001 - une réparation en panne laisse le fichier intact
            rapport = {"modifie": False, "motif": "panne de la réparation : %s: %s" % (type(erreur).__name__, erreur)}
        rapports.append({"reparation": "fichier_nomme", "fichier": role, **{
            k: rapport.get(k) for k in ("modifie", "nommes", "departages", "motif")}})
    if "sans_fragment" in exigences:
        import fragments_flottants

        for role, chemin in fichiers.items():
            if not chemin or not Path(chemin).is_file():
                continue
            try:
                rapport = fragments_flottants.retirer(chemin)
            except Exception as erreur:  # noqa: BLE001 - une réparation en panne laisse le fichier intact : le juge tranchera
                rapport = {"modifie": False, "motif": "panne de la réparation : %s: %s" % (type(erreur).__name__, erreur)}
            rapports.append({"reparation": "fragments_flottants", "fichier": role, **{
                k: rapport.get(k) for k in ("modifie", "faces_retirees", "fragments_flottants", "part_aire_flottante",
                                            "motif")}})
            if rapport.get("modifie") and dire:
                dire("%s : %d fragment(s) flottant(s) retiré(s) (%d triangles)" % (
                    role, rapport.get("fragments_flottants") or 0, rapport.get("faces_retirees") or 0))
    return rapports


def juger_la_livraison(statique: str | Path | None, anime: str | Path | None, exigences: list[str],
                       contexte: dict[str, Any] | None = None, *, journal: str | Path | None = None,
                       reparer: bool = True, dire: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Répare ce qui se répare, juge, consigne une livraison acceptée, et dit si un refus mérite un autre tirage."""
    from juge_3d import verdict

    fichiers = {"statique": None if statique is None else str(statique), "anime": None if anime is None else str(anime)}
    reparations = _reparer(fichiers, exigences, dire) if reparer else []
    complet = verdict.juger_une_livraison(fichiers["statique"], fichiers["anime"], exigences, contexte=contexte,
                                          dire=dire)
    sortie: dict[str, Any] = {"schema": SCHEMA, "verdict": complet["verdict"], "resume": complet["resume"],
                              "exigences": exigences, "manques": complet["manques"],
                              # contrôles qui informent sans refuser (instrument au biais connu)
                              "avis": complet.get("avis", []),
                              "non_jugees": complet["non_jugees"], "reparations": reparations,
                              "etats": {nom: {e: b["statut"] for e, b in v["exigences"].items()}
                                        for nom, v in complet["fichiers"].items()}}
    if complet["verdict"] == "accepte":
        from juge_3d import seuils

        try:
            if verdict.consigner_livraison_acceptee(complet):
                sortie["resserrements"] = seuils.resserrer()
        except (OSError, ValueError) as erreur:
            sortie["resserrements"] = {"mesurable": False, "motif": "%s: %s" % (type(erreur).__name__, erreur)}
        mouvements = sortie.get("resserrements")
        if dire and isinstance(mouvements, list) and mouvements:
            dire("cliquet du juge : %d seuil(s) resserré(s) sur les livraisons acceptées" % len(mouvements))
    fautifs = {str(m.get("cle") or "").partition(".")[0] for m in complet["manques"]}
    sortie["regenerable"] = bool(fautifs) and fautifs <= DEPEND_DU_TIRAGE
    # Nombre de contrôles manqués : ce qui permet de garder le meilleur de plusieurs tirages refusés.
    sortie["controles_manques"] = len(complet["manques"])
    if journal:
        journal = Path(journal)
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_text(json.dumps({**sortie, "detail": complet}, ensure_ascii=False, indent=1, default=str),
                           encoding="utf-8")
        sortie["journal"] = str(journal)
    return sortie
