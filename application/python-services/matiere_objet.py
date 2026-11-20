"""Compose les matières demandées sur le GLB qui sera réellement livré."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from monde import animation_gltf, emissions_objet


def effets_du_contrat(contrat: dict | None) -> dict:
    from monde.liquides_contenus import contenu_du_contrat

    effets = {}
    contenu = contenu_du_contrat(contrat)
    if contenu:
        effets["contenu"] = contenu
    emissions = emissions_objet.emissions_du_contrat(contrat)
    if emissions:
        effets["emissions"] = emissions
    return effets


def _signature(chemin: Path) -> tuple[dict, int, bytes]:
    gltf, binaire = animation_gltf._lire(chemin)
    return gltf, len(binaire), hashlib.sha256(binaire).digest()


def _conserve_source(signature: tuple[dict, int, bytes], candidat: Path) -> bool:
    avant, longueur, empreinte = signature
    apres, binaire = animation_gltf._lire(candidat)
    # Les indices et les données des pistes, peaux et morphs restent valides dans le fichier dérivé.
    for cle in ("accessors", "bufferViews", "animations", "skins"):
        attendus = avant.get(cle, [])
        if attendus != apres.get(cle, [])[:len(attendus)]:
            return False
    return hashlib.sha256(memoryview(binaire)[:longueur]).digest() == empreinte


def composer(source: Path, sortie: Path, effets: dict, *, racine: Path,
             reference: str | Path | None = None) -> dict:
    from monde.liquides_contenus import ajouter as ajouter_contenu

    if source.resolve() == sortie.resolve():
        raise ValueError("La composition de matière doit produire un fichier dérivé")
    if not effets:
        return {"ok": True, "glb": None, "effets": {}}

    sortie.parent.mkdir(parents=True, exist_ok=True)
    journal = racine / "journal"
    journal.mkdir(parents=True, exist_ok=True)
    apercus = racine / "apercus"
    operations = {
        "contenu": (ajouter_contenu, {}),
        "emissions": (emissions_objet.ajouter, {"dossier_verifications": journal / "verifications"}),
    }
    courant = source
    rapports = {}
    with TemporaryDirectory(prefix=".matieres-", dir=sortie.parent) as staging:
        for nom, (ajouter, options) in operations.items():
            if nom not in effets:
                continue
            candidat = Path(staging) / f"{nom}.glb"
            try:
                signature = _signature(courant)
                rapport = ajouter(courant, candidat, effets[nom], reference=reference,
                                  dossier_apercus=apercus, **options)
                rapport.pop("glb", None)
                if rapport.get("ok"):
                    rapport["source_preservee"] = _conserve_source(signature, candidat)
                    if rapport["source_preservee"]:
                        courant = candidat
                    else:
                        rapport.update(ok=False, error="Les données ou les pistes du GLB source ont changé")
            except Exception as exc:  # une matière indisponible laisse la livraison et les autres effets utilisables
                rapport = {"ok": False, "error": str(exc)}
            rapports[nom] = rapport
        if courant != source:
            courant.replace(sortie)
        resultat = {"ok": all(r.get("ok") for r in rapports.values()),
                    "glb": str(sortie) if courant != source else None, "effets": rapports}
        rapport_temp = Path(staging) / "matieres.json"
        rapport_temp.write_text(json.dumps({"source": str(source), **resultat}, ensure_ascii=False, indent=2),
                                encoding="utf-8")
        rapport_temp.replace(journal / "matieres.json")
    return resultat


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entree", required=True, type=Path)
    parser.add_argument("--sortie", required=True, type=Path)
    parser.add_argument("--contrat", required=True, type=Path)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--reference")
    args = parser.parse_args()
    effets = effets_du_contrat(json.loads(args.contrat.read_text(encoding="utf-8")))
    resultat = composer(args.entree, args.sortie, effets, racine=args.run, reference=args.reference)
    print(json.dumps(resultat, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
