"""Parité de deux épreuves de raffinage (`raffinage_ultrashape.epreuve`) : la même porte jugée à deux endroits.

Deux épreuves concordent quand elles ont (1) la même décision d'adoption, (2) les mêmes CODES de raisons, (3) chaque
mesure, avant et après, égale à sa tolérance près. Le texte des raisons n'est pas comparé : il imprime les valeurs
mesurées (« recule (2.0656 → 2.0991) »), et un écart d'une unité sur la dernière décimale changerait le texte sans
rien changer à la décision.

Codes de raisons : chaque format écrit par `raffinage_ultrashape.comparer` est relu en un code (clé du contrôle + nature
du changement), par exemple « fidelite.couleur:recule » ou « impression.cavites:tenu→avis ». Un texte qui ne suit
aucun de ces formats lève ValueError : il n'est jamais comparé à moitié.

Tolérance d'une mesure, avec son origine :
- si le juge arrondit cette mesure avant de la publier (`round(valeur, n)` dans un module de `juge_3d`, sur la clé que
  lit le contrôle), la tolérance est UN pas de cet arrondi, 10⁻ⁿ : deux valeurs non arrondies aussi proches qu'on
  veut, de part et d'autre d'une limite d'arrondi, sont publiées à un pas d'écart ; le juge ne distingue pas mieux.
  L'origine rendue est le fichier et la ligne de l'arrondi ;
- sinon, ou si le juge arrondit la même clé de deux façons différentes sans que le module de l'instrument tranche,
  la comparaison est exacte (tolérance 0), et l'origine le dit.
Aucune tolérance n'est fixée à la main.
"""
from __future__ import annotations

import ast
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

JUGE = Path(__file__).resolve().parent / "juge_3d"

# Formats exacts de `raffinage_ultrashape.comparer` (même ordre que le code qui les écrit).
_FORMATS = (
    (re.compile(r"^exigence (?P<e>\S+) : tenue avant, (?P<s>.+) après$"), lambda m: "exigence.%s:tenue→%s" % (
        m["e"], m["s"])),
    (re.compile(r"^(?P<c>\S+) : tenu avant, (?P<s>.+) après$"), lambda m: "%s:tenu→%s" % (m["c"], m["s"])),
    (re.compile(r"^(?P<c>\S+) : mesure décisive absente ou non comparable$"), lambda m: "%s:non_comparable" % m["c"]),
    (re.compile(r"^(?P<c>\S+) : recule \(.*\)$"), lambda m: "%s:recule" % m["c"]),
    (re.compile(r"^aucune mesure décisive ne progresse$"), lambda m: "aucun_progres"),
)


def code_de_raison(texte: str) -> str:
    for motif, code in _FORMATS:
        m = motif.match(texte)
        if m:
            return code(m)
    raise ValueError("raison hors des formats de raffinage_ultrashape.comparer : %r" % texte)


def codes(raisons: list[str] | None) -> list[str]:
    return sorted(code_de_raison(r) for r in raisons or [])


def _arrondi(noeud) -> int | None:
    if (isinstance(noeud, ast.Call) and isinstance(noeud.func, ast.Name) and noeud.func.id == "round"
            and len(noeud.args) == 2 and isinstance(noeud.args[1], ast.Constant)
            and isinstance(noeud.args[1].value, int)):
        return noeud.args[1].value
    return None


def _paires(noeud):
    """(clé, valeur) des dictionnaires littéraux et des affectations `d["clé"] = valeur`."""
    if isinstance(noeud, ast.Dict):
        return [(k, v) for k, v in zip(noeud.keys, noeud.values)]
    if isinstance(noeud, ast.Assign) and len(noeud.targets) == 1 and isinstance(noeud.targets[0], ast.Subscript):
        return [(noeud.targets[0].slice, noeud.value)]
    return []


@lru_cache(maxsize=None)
def _module(nom: str) -> dict[str, Any]:
    """Arrondis d'un module du juge : {clé: [(ligne, n, fonction englobante)]}, ses fonctions, et pour chaque clé les
    fonctions appelées pour la remplir (`d["clé"] = f(...)`, `{"clé": f(...)}`)."""
    arbre = ast.parse((JUGE / nom).read_text(encoding="utf-8"))
    arrondis: dict[str, list[tuple[int, int, str | None]]] = {}
    remplie_par: dict[str, set[str]] = {}
    fonctions = {n.name: n for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def visiter(noeud, englobante):
        for enfant in ast.iter_child_nodes(noeud):
            dedans = enfant.name if isinstance(enfant, (ast.FunctionDef, ast.AsyncFunctionDef)) else englobante
            for k, v in _paires(enfant):
                if not (isinstance(k, ast.Constant) and isinstance(k.value, str)):
                    continue
                n = _arrondi(v)
                if n is not None:
                    arrondis.setdefault(k.value, []).append((v.lineno, n, dedans))
                elif isinstance(v, ast.Call) and isinstance(v.func, ast.Name):
                    remplie_par.setdefault(k.value, set()).add(v.func.id)
            visiter(enfant, dedans)

    visiter(arbre, None)
    return {"arrondis": arrondis, "remplie_par": remplie_par, "fonctions": fonctions}


def _atteintes(module: dict[str, Any], depart: set[str], profondeur: int = 4) -> set[str]:
    """Fonctions atteintes depuis `depart` en suivant les `return f(...)` (la valeur rendue est celle de f)."""
    vues, front = set(depart), set(depart)
    for _ in range(profondeur):
        suivant = set()
        for nom in front:
            f = module["fonctions"].get(nom)
            for r in ((n for n in ast.walk(f) if isinstance(n, ast.Return)) if f else ()):
                if isinstance(r.value, ast.Call) and isinstance(r.value.func, ast.Name):
                    suivant.add(r.value.func.id)
        front = suivant - vues
        vues |= front
    return vues


@lru_cache(maxsize=None)
def tolerance(cle_controle: str) -> dict[str, Any]:
    """{"tolerance", "origine"} de la mesure que lit le contrôle `cle_controle`."""
    import juge_3d.controles  # noqa: F401 - inscrit les contrôles au registre
    from juge_3d.exigences import EXIGENCES

    controle = next((c for liste in EXIGENCES.values() for c in liste if c.cle == cle_controle), None)
    if controle is None:
        return {"tolerance": 0.0, "origine": "contrôle inconnu du registre : comparaison exacte"}
    if not isinstance(controle.mesure, str):
        return {"tolerance": 0.0, "origine": "mesure calculée par une fonction du contrôle, sans arrondi déclaré : "
                                             "comparaison exacte"}
    chemin = controle.mesure.split(".")
    nom = controle.instrument + ".py"
    if not (JUGE / nom).is_file():
        return {"tolerance": 0.0, "origine": "module de l'instrument %s absent : comparaison exacte" % nom}
    module = _module(nom)
    lieux = module["arrondis"].get(chemin[-1], [])
    # Une même clé arrondie de plusieurs façons dans le module : seule compte celle des fonctions qui remplissent la
    # clé parente du chemin (`rapport[...]["parent"] = f(...)`, puis les `return g(...)` de f).
    if len({n for _, n, _ in lieux}) > 1 and len(chemin) >= 2:
        sources = _atteintes(module, module["remplie_par"].get(chemin[-2], set()))
        lieux = [l for l in lieux if l[2] in sources]
    pas = {n for _, n, _ in lieux}
    if len(pas) != 1:
        return {"tolerance": 0.0, "origine": "aucun arrondi unique du juge pour « %s » dans juge_3d/%s (%s) : "
                                             "comparaison exacte" % (controle.mesure, nom,
                                                                     "aucun" if not lieux else "plusieurs")}
    n = pas.pop()
    return {"tolerance": 10.0 ** -n, "origine": "un pas de l'arrondi du juge round(·, %d) sur « %s » (%s)" % (
        n, controle.mesure, ", ".join("juge_3d/%s:%d" % (nom, l) for l, _, _ in lieux))}


def _egales(a, b, tol: float) -> bool:
    if isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return a == b
    # Marge relative de l'ordre de l'arithmétique flottante, pour que 2,0992 − 2,0991 compte pour un pas de 10⁻⁴.
    return abs(a - b) <= tol * (1 + 1e-9) + 1e-12


def comparer(reference: dict[str, Any], autre: dict[str, Any]) -> dict[str, Any]:
    """Compare deux épreuves (`epreuve.json`). `identiques` est vrai si décision, codes et mesures concordent."""
    cr, ca = codes(reference.get("raisons")), codes(autre.get("raisons"))
    lr = {c["cle"]: c for c in reference.get("controles") or []}
    la = {c["cle"]: c for c in autre.get("controles") or []}
    mesures = []
    for cle in sorted(set(lr) | set(la)):
        t = tolerance(cle)
        ligne = {"cle": cle, **t}
        for cote in ("avant", "apres"):
            a, b = lr.get(cle, {}).get(cote), la.get(cle, {}).get(cote)
            ligne[cote] = {"reference": a, "autre": b,
                           "ecart": (b - a) if all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                   for x in (a, b)) else None,
                           "dans_la_tolerance": _egales(a, b, t["tolerance"])}
        ligne["concorde"] = ligne["avant"]["dans_la_tolerance"] and ligne["apres"]["dans_la_tolerance"]
        mesures.append(ligne)
    decision = reference.get("adopte") == autre.get("adopte")
    return {"identiques": bool(decision and cr == ca and all(m["concorde"] for m in mesures)),
            "decision": {"reference": reference.get("adopte"), "autre": autre.get("adopte"), "concorde": decision},
            "codes": {"reference": cr, "autre": ca, "concordent": cr == ca},
            "mesures": mesures,
            "mesures_hors_tolerance": [m["cle"] for m in mesures if not m["concorde"]]}


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("reference", help="epreuve.json de référence (poste)")
    ap.add_argument("autre", help="epreuve.json à comparer (distant)")
    a = ap.parse_args()
    r = comparer(json.loads(Path(a.reference).read_text()), json.loads(Path(a.autre).read_text()))
    print(json.dumps(r, ensure_ascii=False, indent=1))
    raise SystemExit(0 if r["identiques"] else 1)
