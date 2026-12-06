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

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable

SCHEMA = "aurora.export-imprimable.v1"
SUFFIXE = ".imprimable"
# Exigences du verdict rendu pour le solide : celles d'une pièce à imprimer fidèle à sa référence.
EXIGENCES_DU_SOLIDE = ("fidelite_reference", "imprimable", "sans_fragment")
EXIGENCES_DE_FIDELITE = ("fidelite_reference",)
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
            if reference and Path(reference).is_file():
                if juger is None:
                    from juge_3d.verdict import juger
                contexte = {"reference": str(reference)}
                v_aff = juger(str(affichage), list(EXIGENCES_DE_FIDELITE), contexte=contexte)
                v_sol = juger(str(glb), list(EXIGENCES_DU_SOLIDE), contexte=contexte)
                f_aff, f_sol = mesures_de_fidelite(v_aff), mesures_de_fidelite(v_sol)
                rapport["verdict_du_solide"] = _resume_verdict(v_sol)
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
    """Ce qu'un client affiche : présent ou motif, fichiers, verdict d'impression, écarts de fidélité."""
    if not isinstance(rapport, dict):
        return None
    imp = rapport.get("impression") or {}
    return {"present": bool(rapport.get("present")), "motif": rapport.get("motif"), "stl": rapport.get("stl"),
            "glb": rapport.get("glb"),
            "impression": {k: imp.get(k) for k in ("solide_ferme_oriente", "paires_qui_se_coupent", "faces", "coques",
                                                    "volume_cm3")} if imp else None,
            "ecarts_de_fidelite": (rapport.get("fidelite") or {}).get("ecarts"),
            "affichage_inchange": rapport.get("affichage_inchange"), "duree_s": rapport.get("duree_s")}
