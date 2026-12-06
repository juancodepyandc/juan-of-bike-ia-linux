"""Export imprimable : un solide fermé écrit À CÔTÉ du GLB d'affichage, sur demande seulement.

Le GLB d'affichage n'est jamais remplacé ni réécrit : son empreinte SHA-256 est prise avant et après, et un écart est
écrit comme une panne. Le solide (`solide_imprimable.fabriquer`, couleur reportée) n'est gardé que si l'instrument
l'accepte (solide fermé orienté, sans auto-intersection confirmée, moins de `PART_INVENTEE_MAX` de surface inventée,
moins de `PART_PERDUE_MAX` de surface perdue) ; sinon il est absent et le motif est rendu.

Ce que l'export coûte (mesuré sur r1_tri le 06/12/2026, 1,5 M faces) : environ 650 s et 15 Go de mémoire vive au pic,
surtout pour l'atlas de couleur. C'est pourquoi il n'est fait que sur demande (`--imprimable on`, option `imprimable`
du pont, préférence `aurora3d_imprimable` de l'interface, `scripts/aurora 3d --imprimable on`).

La fidélité à la référence est mesurée par le même juge (`juge_3d.verdict`, exigence `fidelite_reference`) sur le
fichier d'affichage et sur le solide coloré ; les écarts sont rendus mesure par mesure (solide − affichage). Ils
informent : ils ne décident ni de l'export ni de la livraison (le solide est un fichier SUPPLÉMENTAIRE).
"""
from __future__ import annotations

import datetime
import functools
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

SCHEMA = "aurora.export-imprimable.v1"
SUFFIXE = ".imprimable"
# Exigences du verdict rendu pour le solide : celles d'une pièce à imprimer fidèle à sa référence.
EXIGENCES_DU_SOLIDE = ("fidelite_reference", "imprimable", "sans_fragment")
EXIGENCES_DE_FIDELITE = ("fidelite_reference",)
# Sans référence détourée, le solide est jugé sur ce qui ne demande pas de référence.
EXIGENCES_SANS_REFERENCE = ("imprimable", "sans_fragment")
PREFIXE_FIDELITE = "fidelite."


def empreinte(chemin: str | Path) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def chemins(affichage: str | Path) -> tuple[Path, Path]:
    """(STL, GLB coloré) écrits à côté du fichier d'affichage : `<nom>.imprimable.stl` et `<nom>.imprimable.glb`."""
    a = Path(affichage)
    stl = a.with_name(a.stem + SUFFIXE + ".stl")
    return stl, stl.with_suffix(".glb")


def mesures_de_fidelite(verdict: dict[str, Any] | None) -> dict[str, float]:
    """{clé: mesure} des contrôles `fidelite.*` d'un verdict, quel que soit leur statut (tenu, manque, avis)."""
    sortie: dict[str, float] = {}
    for bloc in ((verdict or {}).get("exigences") or {}).values():
        for ligne in (bloc or {}).get("controles") or []:
            cle, mesure = ligne.get("cle"), ligne.get("mesure")
            if isinstance(cle, str) and cle.startswith(PREFIXE_FIDELITE) and isinstance(mesure, (int, float)):
                sortie[cle[len(PREFIXE_FIDELITE):]] = float(mesure)
    return sortie


def ecarts(affichage: dict[str, float], solide: dict[str, float]) -> dict[str, float]:
    """Solide − affichage pour chaque mesure présente des deux côtés."""
    return {k: round(solide[k] - affichage[k], 6) for k in affichage if k in solide}


def _resume_verdict(v: dict[str, Any]) -> dict[str, Any]:
    return {"verdict": v.get("verdict"), "manques": [{k: m.get(k) for k in ("exigence", "cle", "mesure", "seuil", "sens")}
                                                     for m in v.get("manques") or []],
            "non_jugees": v.get("non_jugees") or []}


def exporter(affichage: str | Path, *, reference: str | Path | None = None, journal: str | Path | None = None,
             fabriquer: Callable[..., dict[str, Any]] | None = None, juger: Callable[..., dict[str, Any]] | None = None,
             dire: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Écrit le solide imprimable à côté de `affichage` et rend le rapport. Ne lève jamais : une panne est un motif.

    `reference` : image détourée de la référence (fidélité mesurée sur les deux fichiers) ; absente, la fidélité est
    dite non mesurée. `fabriquer` et `juger` remplacent `solide_imprimable.fabriquer` et `juge_3d.verdict.juger`
    (les tests en donnent des factices)."""
    debut = time.monotonic()
    dire = dire or (lambda _m: None)
    affichage = Path(affichage)
    stl, glb = chemins(affichage)
    rapport: dict[str, Any] = {"schema": SCHEMA, "affichage": str(affichage), "present": False, "stl": None,
                               "glb": None, "motif": None}
    try:
        if not affichage.is_file():
            rapport["motif"] = "fichier d'affichage absent : %s" % affichage
            return rapport
        avant = empreinte(affichage)
        rapport["empreinte_affichage"] = avant
        if fabriquer is None:
            from solide_imprimable import fabriquer
        dire("solide imprimable à côté de %s (sur demande, ~650 s et ~15 Go mesurés sur 1,5 M faces)" % affichage.name)
        # tri_visible=False : le fichier d'affichage a déjà passé le tri de visibilité du pipeline quand il est actif,
        # et l'export ne réserve pas la carte graphique après une génération.
        fab = fabriquer(affichage, stl, couleur=True, tri_visible=False)
        rapport["fabrication"] = {k: v for k, v in fab.items() if not str(k).startswith("_")}
        rapport["impression"] = fab.get("apres")
        rapport["ecart_a_l_affichage"] = {k: (fab.get("ecart") or {}).get(k) for k in (
            "part_exterieure_perdue", "part_du_solide_inventee", "origine_vers_solide")
            if k in (fab.get("ecart") or {})}
        couleur = fab.get("couleur") or {}
        if not fab.get("imprimable") or not stl.is_file():
            rapport["motif"] = fab.get("motif") or "solide non vérifié par juge_3d.impression"
        elif not glb.is_file():
            rapport["motif"] = "couleur non reportée : %s" % (couleur.get("motif") or "GLB coloré absent")
            rapport["stl"] = str(stl)
        else:
            rapport.update(present=True, stl=str(stl), glb=str(glb))
        if rapport["present"]:
            # Le solide n'est « présent » que si le juge mesuré tient `imprimable` sur le GLB livré (06/12/2026) :
            # sur le fauteuil, `solide_imprimable` acceptait (16 paires signalées, 0 confirmée en rationnels) et
            # `juge_3d.verdict` refusait le même fichier (auto-intersections 0,0142 pour un maximum de 0). Un fichier
            # que le juge refuse n'est jamais annoncé présent ; il est gardé sous le nom `.refuse` pour inspection.
            if juger is None:
                from juge_3d.verdict import juger
            a_reference = bool(reference and Path(reference).is_file())
            contexte = {"reference": str(reference)} if a_reference else {}
            v_sol = juger(str(glb), list(EXIGENCES_DU_SOLIDE if a_reference else EXIGENCES_SANS_REFERENCE),
                          contexte=contexte)
            rapport["verdict_du_solide"] = _resume_verdict(v_sol)
            bloc = (v_sol.get("exigences") or {}).get("imprimable") or {}
            if bloc.get("statut") != "tenue":
                manques = [m for m in v_sol.get("manques") or [] if m.get("exigence") == "imprimable"]
                mesure = "; ".join("%s mesuré %s, seuil %s %s" % (
                    m.get("cle"), m.get("mesure"), "au plus" if m.get("sens") == "max" else "au moins", m.get("seuil"))
                    for m in manques) or "exigence %s" % (bloc.get("statut") or "absente du verdict")
                refuses = []
                for f in (stl, glb):
                    r = f.with_name(f.stem + ".refuse" + f.suffix)
                    os.replace(f, r)
                    refuses.append(str(r))
                rapport.update(present=False, stl=None, glb=None, fichiers_refuses=refuses,
                               motif="juge_3d.impression refuse : %s" % mesure)
            if a_reference:
                v_aff = juger(str(affichage), list(EXIGENCES_DE_FIDELITE), contexte=contexte)
                f_aff, f_sol = mesures_de_fidelite(v_aff), mesures_de_fidelite(v_sol)
                rapport["fidelite"] = {"affichage": f_aff, "solide": f_sol, "ecarts": ecarts(f_aff, f_sol),
                                       "sens": "solide − affichage ; recouvrement et structure : plus haut est mieux ; "
                                               "non couverte, hors référence, couleur (ΔE), relief (°) : plus bas"}
            else:
                rapport["fidelite"] = {"motif": "non mesurée : aucune référence détourée"}
        apres = empreinte(affichage)
        rapport["affichage_inchange"] = apres == avant
        if apres != avant:
            rapport.update(present=False, motif="le fichier d'affichage a changé pendant l'export (empreinte %s → %s)"
                           % (avant[:12], apres[:12]))
    except Exception as erreur:  # noqa: BLE001 - l'export est un supplément : sa panne est dite, jamais levée
        rapport.update(present=False, motif="panne de l'export : %s: %s" % (type(erreur).__name__, erreur))
    finally:
        rapport["duree_s"] = round(time.monotonic() - debut, 1)
        if journal:
            try:
                Path(journal).parent.mkdir(parents=True, exist_ok=True)
                Path(journal).write_text(json.dumps(rapport, ensure_ascii=False, indent=1, default=str),
                                         encoding="utf-8")
                rapport["journal"] = str(journal)
            except OSError:
                pass
    return rapport


def resume(rapport: dict[str, Any] | None) -> dict[str, Any] | None:
    """Ce qu'un client affiche : état (`en_cours`, `present`, `absent`), motif, fichiers (attendus tant que l'export
    tourne), verdict d'impression, écarts de fidélité, journal."""
    if not isinstance(rapport, dict):
        return None
    imp = rapport.get("impression") or {}
    etat = rapport.get("etat") or ("present" if rapport.get("present") else "absent")
    return {"etat": etat, "present": bool(rapport.get("present")), "motif": rapport.get("motif"),
            "stl": rapport.get("stl"), "glb": rapport.get("glb"),
            "stl_attendu": rapport.get("stl_attendu"), "glb_attendu": rapport.get("glb_attendu"),
            "journal": rapport.get("journal"),
            "impression": {k: imp.get(k) for k in ("solide_ferme_oriente", "paires_qui_se_coupent", "faces", "coques",
                                                    "volume_cm3")} if imp else None,
            "ecarts_de_fidelite": (rapport.get("fidelite") or {}).get("ecarts"),
            "affichage_inchange": rapport.get("affichage_inchange"), "duree_s": rapport.get("duree_s")}


# ----------------------------------------------------------------------------------------- tâche de suite
# L'export coûte ~650 s : il ne retarde jamais la livraison du fichier d'affichage. Le pipeline écrit le journal
# « en_cours » (chemins attendus), lance la suite dans un processus détaché (`aurora_3d_pipeline.py
# --suite-imprimable JOURNAL` : même script, donc même verrou 3D du pont — `_is_3d_generation_active` voit tout
# processus de ce script —, même marque AURORA_BRIDGE_JOB et même plafond mémoire, hérités), puis rend. La suite
# remplace le journal par « present » ou « absent » avec son motif et ajoute l'étape à journal/audit.json.
# Une suite tuée sans rapport est constatée par le lecteur (`pipeline_delivery.imprimable`) et écrite : jamais muette.
OPTION_SUITE = "--suite-imprimable"
# Budget de grille de la suite, en Go (défaut : celui de `solide_imprimable`). Les tests en donnent un petit.
ENV_BUDGET = "AURORA_IMPRIMABLE_BUDGET_GO"
# Mémoire vive minimale pour démarrer la suite sous le verrou des calculs lourds : pic mesuré 14,98 Go sur r1_tri
# (1,5 M faces, atlas 8192², 06/12/2026, `juge/imprimable/20261206/r1_tri_enroulement/bilan.json`), arrondi au Go.
MEMOIRE_DE_LA_SUITE = "16G"


def _maintenant() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _ecrire(journal: Path, contenu: dict[str, Any]) -> None:
    journal.parent.mkdir(parents=True, exist_ok=True)
    provisoire = journal.with_name(journal.name + ".ecriture")
    provisoire.write_text(json.dumps(contenu, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    os.replace(provisoire, journal)  # un lecteur ne voit jamais un journal à moitié écrit


def lancer_la_suite(affichage: str | Path, journal: str | Path, commande: list[str], *,
                    references: list[str] | None = None, cwd: str | Path | None = None) -> dict[str, Any]:
    """Écrit le journal « en_cours » et lance `commande + [journal]` détachée (nouvelle session, aucune sortie
    partagée avec l'appelant : le pont qui lit la sortie du pipeline n'attend pas la suite). Rend le journal écrit."""
    affichage, journal = Path(affichage), Path(journal)
    stl, glb = chemins(affichage)
    rapport: dict[str, Any] = {"schema": SCHEMA, "etat": "en_cours", "present": False, "affichage": str(affichage),
                               "stl": None, "glb": None, "stl_attendu": str(stl.resolve()),
                               "glb_attendu": str(glb.resolve()), "motif": None, "journal": str(journal.resolve()),
                               "references": [str(r) for r in references or [] if r], "lance_le": _maintenant()}
    try:
        rapport["empreinte_affichage"] = empreinte(affichage)
        _ecrire(journal, rapport)
        with open(journal.with_suffix(".log"), "ab") as sortie:
            p = subprocess.Popen(list(commande) + [str(journal.resolve())], stdin=subprocess.DEVNULL, stdout=sortie,
                                 stderr=subprocess.STDOUT, start_new_session=True, close_fds=True,
                                 cwd=None if cwd is None else str(cwd))
        rapport["pid"] = p.pid
    except Exception as erreur:  # noqa: BLE001 - une suite non lancée est dite
        rapport.update(etat="absent", motif="suite imprimable non lancée : %s: %s" % (type(erreur).__name__, erreur))
    rapport["resume"] = resume(rapport)
    try:
        _ecrire(journal, rapport)
    except OSError as erreur:
        rapport.update(etat="absent", motif="journal de la suite non écrit : %s" % erreur)
        rapport["resume"] = resume(rapport)
    return rapport


def _ajouter_a_l_audit(journal: Path, rapport: dict[str, Any]) -> None:
    """L'étape finale `imprimable` à la fin de journal/audit.json (le rapport de la génération)."""
    chemin = journal.parent / "audit.json"
    try:
        audit = json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else []
        if not isinstance(audit, list):
            audit = []
        audit.append({"stage": "imprimable", "ok": bool(rapport.get("present")), **(rapport.get("resume") or {})})
        _ecrire(chemin, audit)
    except Exception as erreur:  # noqa: BLE001 - dit dans le journal de la suite
        rapport.setdefault("limites", []).append("journal/audit.json non complété : %s" % erreur)


def suite(journal: str | Path, *, fabriquer: Callable[..., dict[str, Any]] | None = None,
          juger: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """Corps de la tâche de suite : lit le journal « en_cours », détoure la référence, exporte, écrit l'état final
    (« present » ou « absent » avec son motif) dans le journal et dans journal/audit.json. Ne lève jamais."""
    journal = Path(journal)
    attente: dict[str, Any] = {}
    try:
        attente = json.loads(journal.read_text(encoding="utf-8"))
        affichage = Path(attente["affichage"])
        reference = None
        brute = next((r for r in attente.get("references") or [] if Path(r).is_file()), None)
        if brute:
            import juge_livraison
            reference, motif_ref = juge_livraison.reference_detouree(
                brute, affichage.parent.parent / "reference" / "face_detouree.png")
            if motif_ref:
                attente["motif_reference"] = motif_ref
        if fabriquer is None:
            from solide_imprimable import fabriquer
        budget = os.environ.get(ENV_BUDGET)
        if budget:
            fabriquer = functools.partial(fabriquer, budget_memoire_octets=float(budget) * 1e9)
        rapport = exporter(affichage, reference=reference, fabriquer=fabriquer, juger=juger)
        # Le fichier livré ne doit pas avoir changé depuis la livraison non plus (empreinte du lancement).
        if rapport.get("empreinte_affichage") and attente.get("empreinte_affichage") and \
                rapport["empreinte_affichage"] != attente["empreinte_affichage"]:
            rapport.update(present=False, affichage_inchange=False,
                           motif="le fichier d'affichage a changé entre la livraison et l'export")
    except Exception as erreur:  # noqa: BLE001 - une panne de la suite est écrite, jamais tue
        rapport = {"schema": SCHEMA, "present": False,
                   "motif": "panne de la suite imprimable : %s: %s" % (type(erreur).__name__, erreur)}
    final = {**{k: attente.get(k) for k in ("affichage", "stl_attendu", "glb_attendu", "references", "lance_le",
                                            "pid", "empreinte_affichage")},
             **rapport, "etat": "present" if rapport.get("present") else "absent", "fini_le": _maintenant(),
             "journal": str(journal.resolve())}
    if not final["present"]:
        final["stl"] = final["glb"] = None
    final["resume"] = resume(final)
    _ajouter_a_l_audit(journal, final)
    final["resume"] = resume(final)
    _ecrire(journal, final)
    return final
