"""Objets portés ou accueillis : fidélité à « support pour X », « étui pour X », « socle de X ».

Quand la demande nomme un objet que l'assemblage porte, accueille ou tient (rôle générique : support, socle, étui,
berceau, porte-…, présentoir, housse, coque, crochet, étagère, boîte, range-…), la lecture doit le déclarer :
  - soit comme PIÈCE (origine « achete », dimensions de son enveloppe, masse_kg), posée sur la pièce qui le reçoit ;
  - soit dans « charges » : [{"objet": …, "dimensions_mm": [X, Y, Z], "masse_kg": …, "interface": "<pièce>"}].
Le contrôle vérifie que l'objet est déclaré, que l'interface existe, qu'elle offre une face d'appui horizontale
couvrant l'empreinte de l'objet (ou une liaison qui le tient) et que l'objet ne traverse aucune pièce. Sinon l'écart
revient au modèle avec un remède chiffré. Rien n'est propre à un objet : seules la liste des rôles et une densité
d'hypothèse (enveloppe estimée de la masse) servent. Run réel du 06/12 (support mural pour une enceinte de 4 kg) :
deux plaques vissées, rien ne portait l'enceinte, et la lecture était déclarée conforme.
"""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

import numpy as np

ROLES = ("support", "supports", "socle", "etui", "berceau", "presentoir", "housse", "coque", "crochet", "etagere",
         "boite", "boitier", "range", "porte", "receptacle", "plateau", "cadre", "fixation", "attache", "pied")
MOTS_VIDES = {"un", "une", "des", "le", "la", "les", "l", "mon", "ma", "mes", "son", "sa", "ses", "du", "de", "d",
              "en", "a", "au", "aux", "et", "avec", "qui", "fixe", "fixee", "mural", "murale"}
DENSITE_HYPOTHESE_KG_M3 = 500.0     # objet creux du quotidien (appareil, enceinte, livre…) : hypothèse, écrite comme telle


def _plat(texte: str) -> str:
    return unicodedata.normalize("NFKD", texte.lower()).encode("ascii", "ignore").decode()


def objets_portes(demande: str) -> list[dict[str, Any]]:
    """[{"objet": "enceinte", "masse_kg": 4.0 | None, "role": "support"}] lus dans la demande."""
    t = _plat(demande or "")
    trouves: list[dict[str, Any]] = []
    motif = (r"\b(" + "|".join(ROLES) + r")(?:[- ]\w+)?\b[^.;:]*?\b(?:pour|de)\s+((?:(?:un|une|des|le|la|les|mon|ma|mes|son|sa|ses|du|petit|petite|grand|grande)\s+|l'\s*)*)"
             r"([a-z][a-z-]{2,})(?:\s+de\s+(\d+(?:[.,]\d+)?)\s*(kg|g)\b)?")
    for m in re.finditer(motif, t):
        objet = m.group(3)
        if objet in MOTS_VIDES or objet in ROLES or objet in ("acier", "bois", "aluminium", "abs", "pla", "plastique",
                                                              "contreplaque", "metal", "mur", "verre"):
            continue
        masse = float(m.group(4).replace(",", ".")) * (0.001 if m.group(5) == "g" else 1.0) if m.group(4) else None
        if not any(o["objet"] == objet for o in trouves):
            trouves.append({"objet": objet, "masse_kg": masse, "role": m.group(1)})
    return trouves


def _nomme(texte: Any, objet: str) -> bool:
    s = re.sub(r"[^a-z0-9]+", " ", _plat(str(texte or "")))
    racine = objet[:max(4, len(objet) - 2)]
    return any(mot.startswith(racine) for mot in s.split())


def enveloppe_hypothese(masse_kg: float | None) -> list[float]:
    """Enveloppe estimée d'après la masse (densité d'hypothèse), proportions 1 : 1 : 1,4 (plus haute que large)."""
    m = masse_kg if masse_kg else 1.0
    v = m / DENSITE_HYPOTHESE_KG_M3 * 1e9          # mm³
    a = (v / 1.4) ** (1.0 / 3.0)
    return [round(a), round(a), round(1.4 * a)]


def _est_l_objet(nom: Any, objet: str) -> bool:
    """Le nom désigne l'objet lui-même, pas la pièce qui le porte (« support de l'enceinte » est un support)."""
    s = re.sub(r"[^a-z0-9]+", " ", _plat(str(nom or ""))).split()
    if not s or not _nomme(nom, objet):
        return False
    premier = next((m for m in s if m not in MOTS_VIDES), "")
    return not any(premier.startswith(r) for r in ROLES + ("plaque", "tablette", "berceau", "sangle", "fixation"))


def poses_par_gravite(demande: str, pieces: dict[str, Any]) -> set[str]:
    """Pièces achetées qui sont l'objet porté nommé par la demande : elles peuvent reposer par gravité, sans liaison.
    Leur appui réel sur la matière est mesuré par `ecarts_de_conception` ; ailleurs, ne pas les compter comme
    « sans liaison » ni « flottantes »."""
    portes = [o["objet"] for o in objets_portes(demande)]
    return {pid for pid, p in pieces.items() if getattr(p, "origine", None) == "achete" and any(
        _est_l_objet(getattr(p, "base_id", None) or pid, o) or _est_l_objet(getattr(p, "nom", ""), o) for o in portes)}


def declarations(exigences: dict[str, Any], objet: str) -> tuple[list[dict], list[dict]]:
    pieces = [p for p in exigences.get("pieces") or [] if isinstance(p, dict)
              and (_est_l_objet(p.get("id"), objet) or _est_l_objet(p.get("nom"), objet))]
    charges = [c for c in exigences.get("charges") or [] if isinstance(c, dict) and _nomme(c.get("objet"), objet)]
    return pieces, charges


def ecarts_de_lecture(demande: str, exigences: dict[str, Any]) -> list[str]:
    """Objets portés non déclarés (avant toute conception) : écart et remède chiffré."""
    ecarts = []
    for o in objets_portes(demande):
        pieces, charges = declarations(exigences, o["objet"])
        if pieces or charges:
            continue
        env = enveloppe_hypothese(o["masse_kg"])
        masse = f"{o['masse_kg']:g} kg" if o["masse_kg"] else "masse à estimer"
        ecarts.append(
            f"la demande nomme l'objet porté « {o['objet']} » ({masse}) mais la lecture ne le déclare pas : ajoute-le "
            f"comme pièce achetée (origine achete, dimensions de son enveloppe, masse_kg) posée sur la pièce qui le "
            f"reçoit, ou dans \"charges\": [{{\"objet\": \"{o['objet']}\", \"dimensions_mm\": [...], \"masse_kg\": ..., "
            f"\"interface\": \"<pièce qui le porte>\"}}]. Sans ses cotes, hypothèse : enveloppe {env[0]} × {env[1]} × "
            f"{env[2]} mm ; il lui faut une face d'appui horizontale d'au moins {env[0]} × {env[1]} mm (tablette, "
            "berceau) ou une butée qui le tient")
    return ecarts


class EcartChiffre(str):
    """Écart rendu au modèle, qui peut porter la seule réparation déterministe possible (`remede`, voir
    engineering_assembly.ErreurConception)."""
    remede: dict[str, Any] | None = None


MARGE_TABLETTE_MM = 10.0


def remede_tablette(hote: Any, env) -> dict[str, Any] | None:
    """Tablette horizontale (pavé fabriqué dont la plus petite cote est verticale, tourné d'un multiple de 90°) plus
    petite que l'empreinte de l'objet porté : son plan est porté à l'empreinte plus 10 mm de marge de chaque côté
    (grande cote de l'empreinte sur la grande cote du plan). Une plaque verticale n'a pas ce remède : la retourner ou
    ajouter une tablette sont deux remèdes, le modèle choisit."""
    dims = [float(x) for x in (hote.dims or [])]
    if hote.forme != "bloc" or hote.origine != "fabrique" or len(dims) < 3 or dims[2] > min(dims[0], dims[1]):
        return None
    ang = float(hote.orientation_deg) % 90.0
    if min(ang, 90.0 - ang) > 1e-6:
        return None
    grand, petit = sorted((float(env[0]), float(env[1])), reverse=True)
    i_grand = 0 if dims[0] >= dims[1] else 1
    cible = {i_grand: grand + 2 * MARGE_TABLETTE_MM, 1 - i_grand: petit + 2 * MARGE_TABLETTE_MM}
    cotes = {i: math.ceil(v) for i, v in cible.items() if v > dims[i] + 1e-6}
    if not cotes:
        return None
    return {"piece": hote.base_id or hote.id, "cotes": cotes,
            "raison": f"la tablette doit couvrir l'empreinte de l'objet porté ({grand:.0f} × {petit:.0f} mm) plus "
                      f"{MARGE_TABLETTE_MM:g} mm de marge"}


def ecarts_de_conception(demande: str, exigences: dict[str, Any], pieces_placees: dict[str, Any]) -> list[str]:
    """L'objet déclaré est-il réellement porté ? Appui horizontal sous son empreinte, ou liaison, et aucune
    traversée."""
    from application.engineering_assembly import boite_englobante, volume  # noqa: F401
    ecarts = []
    liaisons = exigences.get("_liaisons_normalisees") or []
    for o in objets_portes(demande):
        brut_p, brut_c = declarations(exigences, o["objet"])
        if brut_p:
            from application.engineering_assembly import _slug
            voulus = {_slug(str(b.get("id") or b.get("nom"))) for b in brut_p}
            ids = {p.id for p in pieces_placees.values() if (p.base_id or p.id) in voulus and not p.est_quincaillerie}
            for pid in ids:
                obj = pieces_placees[pid]
                if obj.solide is None:
                    continue
                bo = boite_englobante(obj.solide)
                tenu = any(pid in (l.get("entre") or []) for l in liaisons)
                # appui mesuré sur la MATIÈRE : une tranche de 1 mm sous l'empreinte, coupée par chaque pièce
                from application.engineering_assembly import boite
                taille = (float(bo[1][0] - bo[0][0]), float(bo[1][1] - bo[0][1]), 1.0)
                tranche = boite(taille, ((bo[0][0] + bo[1][0]) / 2.0, (bo[0][1] + bo[1][1]) / 2.0, float(bo[0][2]) - 0.5))
                appui = 0.0
                for q in pieces_placees.values():
                    if q.id == pid or q.solide is None or q.est_quincaillerie:
                        continue
                    if volume(obj.solide ^ q.solide) > 1.0:
                        ecarts.append(f"l'objet porté {pid} traverse {q.base_id or q.id} : il doit reposer contre, pas dedans")
                    appui += volume(tranche ^ q.solide)          # mm³ sur 1 mm d'épaisseur = mm² d'appui
                empreinte = float((bo[1][0] - bo[0][0]) * (bo[1][1] - bo[0][1]))
                if appui < 0.5 * empreinte and not tenu:
                    ecarts.append(f"l'objet porté {pid} n'a pas d'appui : la face d'appui sous lui couvre "
                                  f"{100 * appui / max(empreinte, 1e-9):.0f} % de son empreinte "
                                  f"({bo[1][0] - bo[0][0]:.0f} × {bo[1][1] - bo[0][1]:.0f} mm) ; ajoute une tablette "
                                  "ou un berceau dessous, ou une liaison qui le tient")
        for c in brut_c:
            itf = re.sub(r"[^a-z0-9_]+", "_", _plat(str(c.get("interface") or ""))).strip("_")
            hotes = [p for p in pieces_placees.values() if (p.base_id or p.id) == itf]
            dims = c.get("dimensions_mm") if isinstance(c.get("dimensions_mm"), list) else None
            env = dims if dims and len(dims) >= 2 else enveloppe_hypothese(c.get("masse_kg") or o["masse_kg"])
            if not hotes:
                ecarts.append(f"charge « {o['objet']} » : son interface « {c.get('interface')} » n'est pas une pièce de "
                              f"la lecture ; nomme la pièce qui le reçoit (face d'appui d'au moins {env[0]:.0f} × "
                              f"{env[1]:.0f} mm)")
                continue
            b = boite_englobante(hotes[0].solide)
            face = float((b[1][0] - b[0][0]) * (b[1][1] - b[0][1]))
            if face < 0.5 * float(env[0]) * float(env[1]):
                e = EcartChiffre(f"charge « {o['objet']} » : {itf} offre {b[1][0] - b[0][0]:.0f} × {b[1][1] - b[0][1]:.0f} mm "
                                 f"en plan pour une enveloppe de {float(env[0]):.0f} × {float(env[1]):.0f} mm : agrandis-la "
                                 f"ou ajoute une tablette d'au moins {float(env[0]):.0f} × {float(env[1]):.0f} mm")
                e.remede = remede_tablette(hotes[0], env)
                ecarts.append(e)
    return ecarts
