"""Conception d'une carte électronique (PCB) prête à fabriquer, depuis la netlist neutre « aurora.netlist.v1 ».

Chaîne (aucune cote fixée à la main : chaque valeur vient d'un calcul de `engineering_pcb_calculs` ou d'une donnée
sourcée) :

1. implantation   chaque composant de la netlist devient une empreinte : un module embarqué (régulateur, pilote,
                  microcontrôleur, interface) est soudé sur la carte ; un appareil déporté (batterie, moteur, capteur,
                  interrupteur) est relié par un connecteur choisi sur le courant de ses contacts ; ses contacts de
                  puissance et de signal sont séparés si aucun connecteur ne tient les deux.
2. règles         par réseau : largeur IPC-2221B/2152 pour l'échauffement admis, isolement IPC-2221B tableau 6-1 selon la
                  tension, impédance (Hammerstad-Jensen, IPC-2141A) sur l'empilement réel du fabricant ; un réseau dont
                  la piste serait plus large que ses pastilles devient un plan de cuivre interne (carte 4 couches).
3. placement      recuit simulé : longueur de fil pondérée par le courant, connecteurs sur le bord, sans chevauchement.
4. routage        Freerouting (local), puis plans et coulées de masse remplis, DRC KiCad (`engineering_pcb_kicad`).
5. juge           mesures sur la carte routée : DRC, connexions manquantes, largeur réelle de chaque piste contre son
                  courant, échauffement et chute de tension calculés sur les pistes posées, isolement, plans.
6. reprise        si le juge refuse (routage incomplet, DRC), la carte grandit ou passe à 4 couches, et on recommence.

Le module ne dépend pas de KiCad : `engineering_pcb_kicad` s'exécute sous le Python de KiCad (pcbnew) dans un
sous-processus et lit le plan JSON produit ici.
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from application import engineering_catalogue as cat
from application import engineering_pcb_calculs as calc
from application.engineering_pcb_empreintes import generer as generer_empreinte, geometrie_module, module_decrit

RACINE = Path(__file__).resolve().parents[1]

# --------------------------------------------------------------------------- données sourcées : connecteurs de carte

# Courant par contact (A) et tension assignés par le fabricant. « motif » donne le nom KiCad de l'empreinte pour n
# contacts. Les connecteurs sont triés du plus petit au plus gros : on prend le premier qui tient.
CONNECTEURS_CARTE: list[dict[str, Any]] = [
    {"famille": "JST PH 2,0 mm", "courant_A": 2.0, "tension_V": 100, "n": (2, 16), "pas_mm": 2.0,
     "lib": "Connector_JST", "motif": "JST_PH_B{n}B-PH-K_1x{n:02d}_P2.00mm_Vertical",
     "source": "JST, fiche série PH (2 A, 100 V)", "verifie": False},
    {"famille": "JST XH 2,5 mm", "courant_A": 3.0, "tension_V": 250, "n": (2, 16), "pas_mm": 2.5,
     "lib": "Connector_JST", "motif": "JST_XH_B{n}B-XH-A_1x{n:02d}_P2.50mm_Vertical",
     "source": "JST, fiche série XH (3 A, 250 V)", "verifie": False},
    {"famille": "Phoenix MKDS 1,5 5,08 mm", "courant_A": 13.5, "tension_V": 250, "n": (2, 12), "pas_mm": 5.08,
     "lib": "TerminalBlock_Phoenix", "motif": "TerminalBlock_Phoenix_MKDS-1,5-{n}-5.08_1x{n:02d}_P5.08mm_Horizontal",
     "source": "Phoenix Contact MKDS 1,5/ 2-5,08 (13,5 A UL, 250 V)", "verifie": False},
    {"famille": "AMASS XT30", "courant_A": 15.0, "tension_V": 500, "n": (2, 2), "pas_mm": 5.0,
     "lib": "Connector_AMASS", "motif": "AMASS_XT30U-F_1x02_P5.0mm_Vertical",
     "source": "AMASS XT30U (15 A continu)", "verifie": False},
    {"famille": "AMASS XT60", "courant_A": 30.0, "tension_V": 500, "n": (2, 2), "pas_mm": 7.2,
     "lib": "Connector_AMASS", "motif": "AMASS_XT60-F_1x02_P7.20mm_Vertical",
     "source": "AMASS XT60 (30 A continu)", "verifie": False},
]

PORTE_FUSIBLES: list[dict[str, Any]] = [
    {"famille": "porte-fusible 5×20 mm", "courant_max_A": 10.0, "mots": ["5×20", "5x20"], "lib": "Fuse",
     "empreinte": "Fuseholder_Clip-5x20mm_Bel_FC-203-22_Lateral_P17.80x5.00mm_D1.17mm_Horizontal",
     "source": "Bel FC-203-22 (fusibles 5×20 jusqu'à 10 A)", "verifie": False},
    {"famille": "porte-fusible lame mini", "courant_max_A": 30.0, "mots": ["mini"], "lib": "Fuse", "empreinte": "Fuseholder_Blade_Mini_Keystone_3568",
     "source": "Keystone 3568 (fusibles lame mini, 30 A)", "verifie": False},
    {"famille": "porte-fusible lame ATO", "courant_max_A": 40.0, "mots": ["ATO"], "lib": "Fuse", "empreinte": "Fuseholder_Blade_ATO_Littelfuse_Pudenz_2_Pin",
     "source": "Littelfuse Pudenz (fusibles ATO, 40 A)", "verifie": False},
]

# Brochage physique par famille de boîtier : nom logique de broche (netlist) → numéros des pastilles de l'empreinte
# KiCad. Le motif s'applique au nom de l'empreinte. Sources : conventions des bibliothèques KiCad (KLC) et fiches.
BROCHAGES_BOITIERS: list[dict[str, Any]] = [
    {"motif": r"^D_(SMA|SMB|SMC|SOD|MELF|0[46]0[23]|1206)", "broches": {"K": ["1"], "A": ["2"]},
     "source": "KLC : pastille 1 = cathode des diodes"},
    {"motif": r"^TDSON-8", "broches": {"S": ["1", "2", "3"], "G": ["4"], "D": ["5"]},
     "source": "Infineon PG-TDSON-8-1 (SuperSO8) : 1-3 source, 4 grille, languette drain ; empreinte KiCad TDSON-8-1"},
    {"motif": r"^Infineon_PG-HSOF-8", "broches": {"G": ["1"], "S": ["2", "3", "4", "5", "6", "7", "8"], "D": ["9"]},
     "source": "Infineon PG-HSOF-8 (TOLL) : 1 grille, 2-8 source, languette drain"},
    {"motif": r"^SOT-23(-3)?$", "broches": {"G": ["1"], "S": ["2"], "D": ["3"]},
     "source": "brochage usuel des MOSFET en SOT-23 (1 G, 2 S, 3 D), à confirmer par fiche"},
    {"motif": r"^TO-252", "broches": {"G": ["1"], "D": ["2"], "S": ["3"]},
     "source": "DPAK (TO-252) : 1 grille, 2 et languette drain, 3 source"},
    {"motif": r"^(CP_|C_|R_|L_|Fuse_)", "broches": {"+": ["1"], "-": ["2"], "1": ["1"], "2": ["2"]},
     "source": "KLC : pastille 1 = borne + des condensateurs polarisés"},
]

# Résistances à couche épaisse (Yageo RC, fiche « RC_L ») : puissance à 70 °C et tension maximale de service.
BOITIERS_R = [("0402", 0.0625, 50.0), ("0603", 0.1, 75.0), ("0805", 0.125, 150.0), ("1206", 0.25, 200.0), ("2512", 1.0, 200.0)]
# Condensateurs électrolytiques radiaux : diamètre usuel selon le produit C × V (µF·V), ordre de grandeur des séries
# 105 °C (Panasonic FR, Nichicon UHE) ; à remplacer par la référence exacte quand la netlist la donne.
DIAMETRES_ELECTROLYTIQUES = [(1000, 6.3, 2.5), (3300, 8.0, 3.5), (6800, 10.0, 5.0), (15000, 12.5, 5.0), (33000, 16.0, 7.5),
                             (68000, 18.0, 7.5)]

_KICAD_LIB = None


def _fichier_empreinte(lib: str, nom: str) -> bool:
    global _KICAD_LIB
    if _KICAD_LIB is None:
        for d in [os.environ.get("KICAD_FOOTPRINT_DIR"), "/usr/share/kicad/footprints", "/usr/local/share/kicad/footprints"]:
            if d and Path(d).exists():
                _KICAD_LIB = Path(d)
                break
    return _KICAD_LIB is None or (_KICAD_LIB / f"{lib}.pretty" / f"{nom}.kicad_mod").exists()


def _valeur_si(t: str, unite: str) -> float | None:
    """« 470 µF 63 V » → 470e-6 pour µF ; « 100 kΩ » → 1e5 pour Ω."""
    m = re.search(r"([\d.,]+)\s*([pnµumkM]?)\s*" + unite, t)
    if not m:
        return None
    mult = {"p": 1e-12, "n": 1e-9, "µ": 1e-6, "u": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6, "": 1.0}[m.group(2)]
    return float(m.group(1).replace(",", ".")) * mult


def empreinte_discrete(c: dict[str, Any], tension_max_V: float) -> dict[str, Any] | None:
    """Empreinte d'un composant discret : celle que donne la netlist (champ « empreinte »), sinon déduite par le
    calcul (R : puissance V²/R et tension de service ; C : céramique ou électrolytique selon la valeur et la
    tension, marge de tension × 2). Rend aussi la correspondance pastille → broche de la netlist."""
    lib = nom = None
    hyp = None
    if c.get("empreinte") and ":" in c["empreinte"]:
        lib, nom = c["empreinte"].split(":", 1)
    elif c["ref"].startswith("R"):
        r = _valeur_si(c["valeur"], "Ω")
        if r:
            p = tension_max_V ** 2 / r
            for boitier, pw, vmax in BOITIERS_R:
                if p <= 0.5 * pw and tension_max_V <= vmax:
                    lib, nom = "Resistor_SMD", f"R_{boitier}_{ {'0402': '1005', '0603': '1608', '0805': '2012', '1206': '3216', '2512': '6332'}[boitier]}Metric"
                    hyp = f"{c['ref']} : boîtier {boitier} (P = V²/R = {p * 1000:.1f} mW ≤ 50 % de {pw * 1000:g} mW, {tension_max_V:g} V ≤ {vmax:g} V)"
                    break
    elif c["ref"].startswith("C"):
        cf = _valeur_si(c["valeur"], "F")
        vr = _valeur_si(c["valeur"], "V") or 2 * tension_max_V
        if cf and cf > 10e-6:
            cv = cf * 1e6 * vr
            d, pas = next(((d, pas) for lim, d, pas in DIAMETRES_ELECTROLYTIQUES if cv <= lim), DIAMETRES_ELECTROLYTIQUES[-1][1:])
            lib, nom = "Capacitor_THT", f"CP_Radial_D{d:.1f}mm_P{pas:.2f}mm"
            hyp = f"{c['ref']} : électrolytique Ø{d:g} mm (C × V = {cv:.0f} µF·V, diamètre usuel des séries 105 °C, à confirmer)"
        elif cf:
            boitier = "0603" if vr <= 50 and cf <= 1e-6 else "0805" if vr <= 50 else "1206"
            lib, nom = "Capacitor_SMD", f"C_{boitier}_{ {'0603': '1608', '0805': '2012', '1206': '3216'}[boitier]}Metric"
            hyp = f"{c['ref']} : céramique {boitier} ({vr:g} V assignés)"
    if not lib:
        return None
    gen = None
    if not _fichier_empreinte(lib, nom):
        # absente de la bibliothèque installée : générée depuis le dessin du fabricant si le boîtier est décrit
        gen = generer_empreinte(f"{lib}:{nom}")
        if not gen:
            return {"manque": f"{lib}:{nom}"}
        lib, nom = gen["lib"], gen["empreinte"]
    br = next((b for b in BROCHAGES_BOITIERS if re.search(b["motif"], nom)), None)
    par_nom = {b["nom"]: b["num"] for b in c["broches"]}
    pads: dict[str, str] = {}
    if br:
        for nom_b, num in par_nom.items():
            for pad in br["broches"].get(nom_b, []):
                pads[pad] = num
    if len(pads) < len(par_nom):
        if c["ref"][:1] == "U" and c.get("empreinte"):
            # circuit intégré : la netlist numérote ses broches comme la fiche du fabricant, donc comme les pastilles
            pads = {b["num"]: b["num"] for b in c["broches"]}
        elif len(par_nom) <= 2:
            # repli : broches dans l'ordre de la netlist (composant à deux bornes)
            pads = {str(k + 1): b["num"] for k, b in enumerate(c["broches"])}
    r = {"lib": lib, "empreinte": nom, "broches": pads, "hypothese": hyp,
         "source": gen["source"] if gen else br["source"] if br else None,
         "complet": len(set(pads.values())) == len(par_nom)}
    if gen:
        r["lib_dir"] = gen["lib_dir"]
    return r


# Les listes du catalogue dont les articles sont des modules électroniques soudés sur la carte de commande.
_LISTES_EMBARQUEES = ("REGULATEURS", "PILOTES_CC", "PILOTES_PAS_A_PAS", "MICROCONTROLEURS", "CONTROLEURS_DE_VOL", "EXTENSIONS")

# Paramètres de conception : ce sont des exigences (et non des cotes), écrites dans le dossier comme hypothèses.
EXIGENCES_DEFAUT = {
    "echauffement_K": 10.0,          # échauffement admis des pistes (IPC-2152 : 10 K est l'usage pour une carte fermée)
    "temperature_ambiante_C": 40.0,  # ambiance dans le boîtier
    "chute_max_pct": 1.0,            # chute de tension admise sur la carte par réseau de puissance
    "fabricant": "jlcpcb_standard",
    "isolement": "B2",               # externe, nue (sans vernis), ≤ 3050 m
    "pas_grille_mm": 0.5,
    "marge_bord_mm": 1.0,
}


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t.strip().lower())


def article_catalogue(valeur: str) -> tuple[dict[str, Any] | None, str | None]:
    """Article du catalogue nommé par `valeur` et le nom de la liste qui le contient."""
    for nom in dir(cat):
        liste = getattr(cat, nom)
        if not nom.isupper():
            continue
        articles = list(liste.values()) if isinstance(liste, dict) else liste if isinstance(liste, list) else []
        for a in articles:
            if isinstance(a, dict) and a.get("ref") and _norm(a["ref"]) == _norm(valeur):
                return a, nom
    return None, None


# --------------------------------------------------------------------------- 1. implantation

def _courant_noeud(netlist: dict[str, Any]) -> dict[tuple[str, str], tuple[float, float, str, float]]:
    """(ref, num) → (courant continu, crête, réseau, tension) du contact : le courant de la broche quand la netlist le
    donne, sinon celui du réseau partagé entre ses consommateurs."""
    broches = {(c["ref"], b["num"]): b for c in netlist["composants"] for b in c["broches"]}
    out = {}
    for n in netlist["nets"]:
        for ref, num in n["noeuds"]:
            b = broches.get((ref, str(num)), {})
            ib = float(b.get("courant_A") or 0.0)
            if ib > 0:
                ratio = n["courant_cont_A"] / n["courant_crete_A"] if n.get("courant_crete_A") else 1.0
                ic, icr = ib * ratio, ib
            else:
                ic, icr = float(n.get("courant_cont_A") or 0.0), float(n.get("courant_crete_A") or 0.0)
            out[(ref, str(num))] = (ic, icr, n["nom"], float(n.get("tension_V") or 0.0))
    return out


def choisir_connecteur(nb: int, courant_A: float, tension_V: float) -> dict[str, Any] | None:
    for c in CONNECTEURS_CARTE:
        if c["n"][0] <= max(nb, c["n"][0]) <= c["n"][1] and c["courant_A"] >= courant_A and c["tension_V"] >= tension_V:
            n = max(nb, c["n"][0])
            return {**c, "nb": n, "empreinte": c["motif"].format(n=n)}
    return None


def implanter(netlist: dict[str, Any]) -> dict[str, Any]:
    """Empreinte de chaque composant de la netlist. Rend {"empreintes": [...], "hypotheses": [...], "ecarts": [...]}."""
    noeuds = _courant_noeud(netlist)
    empreintes, hyp, ecarts = [], [], []
    for c in netlist["composants"]:
        art, liste = article_catalogue(c.get("reference_catalogue") or c["valeur"])
        pins = [b for b in c["broches"] if (c["ref"], b["num"]) in noeuds]
        if not pins:
            continue
        tension = max([noeuds[(c["ref"], b["num"])][3] for b in pins] + [0.0])
        if c["ref"][:1] in "RCDQ" and not c["ref"].startswith("CN") or c.get("empreinte"):
            d = empreinte_discrete(c, tension)
            if d and d.get("manque"):
                ecarts.append(f"{c['ref']} ({c['valeur'][:40]}) : empreinte {d['manque']} absente de la bibliothèque KiCad")
                continue
            if d:
                if not d["complet"]:
                    ecarts.append(f"{c['ref']} : brochage physique inconnu pour {d['empreinte']}")
                    continue
                if d["hypothese"]:
                    hyp.append(d["hypothese"])
                empreintes.append({"ref": c["ref"], "type": "bibliotheque", "lib": d["lib"], "empreinte": d["empreinte"],
                                   "valeur": c["valeur"], "role": c["role"], "source": d["source"], "bord": False,
                                   "broches": d["broches"], "decouple": c.get("decouple"),
                                   **({"lib_dir": d["lib_dir"]} if d.get("lib_dir") else {})})
                continue
        if c["ref"].startswith("U") and liste is None:
            ecarts.append(f"{c['ref']} ({c['valeur'][:40]}) : circuit intégré sans empreinte dans la netlist ni le catalogue "
                          "(boîtier et brochage physique à fournir)")
            continue
        m = re.match(r"fusible\D*?([\d.,]+)\s?A\b", c["valeur"])
        if m:
            cal = float(m.group(1).replace(",", "."))
            fam = next((p for p in PORTE_FUSIBLES if any(k in c["valeur"] for k in p["mots"]) and p["courant_max_A"] >= cal), None)
            ph = fam or next((p for p in PORTE_FUSIBLES if p["courant_max_A"] >= cal), None)
            if ph is None:
                ecarts.append(f"{c['ref']} : aucun porte-fusible de carte pour {cal:g} A (fusible sur le faisceau)")
                continue
            empreintes.append({"ref": c["ref"], "type": "bibliotheque", "lib": ph["lib"], "empreinte": ph["empreinte"],
                               "valeur": c["valeur"], "role": c["role"], "source": ph["source"],
                               "broches": {b["num"]: b["num"] for b in pins}, "bord": False})
            continue
        # un module monté sur entretoises (ordinateur monocarte, contrôleur de vol, carte de développement à trous de
        # fixation et connecteurs propres) n'est pas soudé : il est relié par câble, comme un appareil déporté
        if liste in _LISTES_EMBARQUEES and (art or {}).get("montage") != "entretoises":
            env = (art or {}).get("enveloppe_mm") or [max(10.0, 2.54 * (len(pins) // 2 + 1)), 10.0, 3.0]
            md = module_decrit(c["valeur"])
            if md:
                g = geometrie_module(md, {b["num"]: b["nom"] for b in pins})
                if not g["manquantes"]:
                    # brochage réel du fabricant ; un module à port d'accès (USB) va au bord, port tourné vers l'extérieur
                    empreintes.append({"ref": c["ref"], "type": "module", "valeur": c["valeur"], "role": c["role"],
                                       "enveloppe_mm": list(md["corps"]), "hauteur_mm": float(env[2]) if len(env) > 2 else 5.0,
                                       "broches": g["broches"], "pastilles": g["pastilles"], "pas_percage": md["percage"],
                                       "diametre_pastille": md["pastille"], "bord": bool(md.get("acces")),
                                       "acces": md.get("acces"), "source": md["source"], "brochage_physique": True})
                    if md.get("acces"):
                        hyp.append(f"{c['ref']} : {md['acces']} au bord de la carte, tourné vers l'extérieur")
                    continue
                ecarts.append(f"{c['ref']} : broches {', '.join(g['manquantes'])} absentes du brochage {md['nom']}")
            empreintes.append({"ref": c["ref"], "type": "module", "valeur": c["valeur"], "role": c["role"],
                               "enveloppe_mm": [float(env[0]), float(env[1])], "hauteur_mm": float(env[2]) if len(env) > 2 else 5.0,
                               "broches": {b["num"]: b["nom"] for b in pins}, "bord": False,
                               "source": (art or {}).get("source"), "brochage_physique": False})
            hyp.append(f"{c['ref']} ({c['valeur'][:40]}) : module sur barrettes 2,54 mm d'après son enveloppe ; brochage physique à relire")
            continue
        # appareil déporté : connecteur(s) au bord de la carte
        groupes: dict[str, list[dict[str, Any]]] = {"": pins}
        imax = max(noeuds[(c["ref"], b["num"])][0] for b in pins)
        vmax = max(noeuds[(c["ref"], b["num"])][3] for b in pins)
        con = choisir_connecteur(len(pins), imax, vmax)
        if con is None:
            # pas de connecteur unique : contacts de puissance et de signal séparés
            seuil = CONNECTEURS_CARTE[0]["courant_A"]
            groupes = {"P": [b for b in pins if noeuds[(c["ref"], b["num"])][0] > seuil],
                       "S": [b for b in pins if noeuds[(c["ref"], b["num"])][0] <= seuil]}
        for suffixe, gp in groupes.items():
            if not gp:
                continue
            i_g = max(noeuds[(c["ref"], b["num"])][0] for b in gp)
            v_g = max(noeuds[(c["ref"], b["num"])][3] for b in gp)
            con = choisir_connecteur(len(gp), i_g, v_g)
            if con is None:
                ecarts.append(f"{c['ref']} : {i_g:.1f} A par contact au-delà des connecteurs de carte : liaison par faisceau")
                continue
            empreintes.append({"ref": c["ref"] + suffixe, "ref_netlist": c["ref"], "type": "bibliotheque", "lib": con["lib"],
                               "empreinte": con["empreinte"], "valeur": f"{con['famille']} {con['nb']} contacts → {c['valeur'][:40]}",
                               "role": f"connecteur de {c['role']}", "source": con["source"], "bord": True,
                               "courant_contact_A": i_g, "courant_assigne_A": con["courant_A"],
                               "broches": {str(k + 1): b["num"] for k, b in enumerate(gp)}})
    return {"empreintes": empreintes, "hypotheses": hyp, "ecarts": ecarts}


# --------------------------------------------------------------------------- 2. règles par réseau

def regles(netlist: dict[str, Any], empilement: dict[str, Any], ex: dict[str, Any]) -> dict[str, Any]:
    """Classe de chaque réseau : largeur, isolement, via, plan éventuel. Tout est calculé, avec la formule."""
    fab = calc.FABRICANTS[ex["fabricant"]]
    nc = empilement["couches"]
    w_min, e_min = fab["piste_min_mm"][nc], fab["espace_min_mm"][nc]
    oz_ext = empilement["cuivre_oz"][0]
    v_max = max(float(n.get("tension_V") or 0) for n in netlist["nets"])
    iso_ext = calc.isolement(v_max, ex["isolement"])
    iso = max(e_min, iso_ext["isolement_mm"])
    via_trou = fab["via_trou_min_mm"]
    via_d = via_trou + 2 * fab["via_couronne_min_mm"]
    classes, affect, calculs = {}, {}, []
    geo = calc.geometrie_couche(empilement, 0)
    for n in netlist["nets"]:
        i = float(n.get("courant_cont_A") or 0.0)
        lp = calc.largeur_piste(i, ex["echauffement_K"], oz_ext)
        # largeur arrondie AU-DESSUS au micron (les fichiers Specctra et Gerber arrondissent au plus près)
        w = math.ceil(max(w_min, lp["largeur_mm"]) * (ex.get("elargir") or {}).get(n["nom"], 1.0) * 1000) / 1000
        cl = {"largeur_mm": w, "isolement_mm": iso, "via_trou_mm": via_trou, "via_diametre_mm": via_d,
              "courant_A": i, "largeur_ipc_mm": lp["largeur_mm"], "formule": lp["formule"]}
        if i > 0.5:
            # vias de puissance : assez de fûts pour le courant
            trou = max(via_trou, 0.4)
            cl["via_trou_mm"], cl["via_diametre_mm"] = trou, trou + 2 * fab["via_couronne_min_mm"]
            cl["vias_par_transition"] = calc.nombre_vias(i, trou, 20, ex["echauffement_K"])
        z = n.get("impedance_ohm")
        if z:
            # paire différentielle : on cherche la largeur et l'écart fabricables qui donnent z
            sol = None
            for ecart in [e_min * k for k in (1.0, 1.5, 2.0, 3.0, 4.0)]:
                r = calc.largeur_pour_impedance(float(z), geo["h_mm"], geo["t_mm"], geo["er"], geo["structure"], ecart_s=ecart)
                if r["largeur_mm"] and r["largeur_mm"] >= w_min:
                    sol = r
                    break
            if sol:
                cl.update({"largeur_mm": max(w, sol["largeur_mm"]), "paire_ecart_mm": sol["ecart_mm"], "impedance_ohm": float(z),
                           "impedance_calculee_ohm": sol["z_ohm"]})
            else:
                cl["impedance_impossible"] = f"{z} Ω différentiel inatteignable sur cet empilement avec les règles du fabricant"
        classes[n["nom"]] = cl
    return {"classes": classes, "isolement": iso_ext | {"retenu_mm": iso}, "piste_min_mm": w_min, "espace_min_mm": e_min,
            "fabricant": fab["nom"]}


def _nom_classe(cl: dict[str, Any]) -> str:
    """Les réseaux de règles identiques partagent une classe KiCad."""
    k = f"W{cl['largeur_mm']:.3f}_V{cl['via_diametre_mm']:.2f}"
    if cl.get("paire_ecart_mm"):
        k += f"_Z{cl['impedance_ohm']:.0f}"
    return k


# --------------------------------------------------------------------------- 3. placement

def _boite(e: dict[str, Any]) -> tuple[float, float]:
    """Encombrement (mm) de l'empreinte, connu après chargement (rempli par `mesurer_empreintes`)."""
    return tuple(e.get("boite_mm") or e.get("enveloppe_mm") or (10.0, 10.0))  # type: ignore[return-value]


def placer(empreintes: list[dict[str, Any]], netlist: dict[str, Any], largeur: float, hauteur: float, *,
           marge: float, poids_reseau: dict[str, float], graine: int = 1, iterations: int = 20000,
           liens: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Recuit simulé. Coût = Σ réseaux poids × demi-périmètre de la boîte des broches + pénalité de chevauchement
    des encombrements (espacés de l'isolement de courtoisie `marge`) + pénalité hors carte. Les connecteurs restent
    collés au bord, tournés vers l'extérieur. Rend {ref: (x, y, angle)}."""
    rnd = random.Random(graine)
    refs = [e["ref"] for e in empreintes]
    par_ref = {e["ref"]: e for e in empreintes}
    # réseaux en termes d'empreintes (une broche netlist → l'empreinte qui la porte)
    porte = {}
    for e in empreintes:
        rn = e.get("ref_netlist", e["ref"])
        for num_fp, num_nl in e["broches"].items():
            porte[(rn, str(num_nl) if e["type"] != "module" or e.get("pastilles") else str(num_fp))] = e["ref"]
    nets = []
    for n in netlist["nets"]:
        fps = sorted({porte[(r, str(num))] for r, num in n["noeuds"] if (r, str(num)) in porte})
        if len(fps) >= 2:
            nets.append((poids_reseau.get(n["nom"], 1.0), fps))
    pos: dict[str, list[float]] = {}

    def dims(r: str, ang: float) -> tuple[float, float]:
        w, h = _boite(par_ref[r])
        return (h, w) if int(round(ang / 90)) % 2 else (w, h)

    def sur_bord(r: str) -> list[float]:
        """Position aléatoire sur le bord (celui imposé s'il y en a un), angle tel que l'ouverture regarde dehors."""
        cote = par_ref[r]["cote_impose"] if par_ref[r].get("cote_impose") is not None else rnd.randrange(4)
        ang = [90.0, 0.0, 270.0, 180.0][cote]       # gauche, haut, droite, bas
        w, h = dims(r, ang)
        if cote in (0, 2):
            y = rnd.uniform(marge + h / 2, hauteur - marge - h / 2) if hauteur - 2 * marge > h else hauteur / 2
            x = marge + w / 2 if cote == 0 else largeur - marge - w / 2
        else:
            x = rnd.uniform(marge + w / 2, largeur - marge - w / 2) if largeur - 2 * marge > w else largeur / 2
            y = marge + h / 2 if cote == 1 else hauteur - marge - h / 2
        return [x, y, ang]

    mobiles = [r for r in refs if not par_ref[r].get("fixe")]
    for r in refs:
        if par_ref[r].get("fixe"):
            pos[r] = [float(par_ref[r]["fixe"][0]), float(par_ref[r]["fixe"][1]), 0.0]
        elif par_ref[r]["bord"]:
            pos[r] = sur_bord(r)
        else:
            pos[r] = [rnd.uniform(0.3, 0.7) * largeur, rnd.uniform(0.3, 0.7) * hauteur, 0.0]

    def chevauchement(a: str, b: str) -> float:
        wa, ha = dims(a, pos[a][2])
        wb, hb = dims(b, pos[b][2])
        dx = (wa + wb) / 2 + marge - abs(pos[a][0] - pos[b][0])
        dy = (ha + hb) / 2 + marge - abs(pos[a][1] - pos[b][1])
        return dx * dy if dx > 0 and dy > 0 else 0.0

    def hors(a: str) -> float:
        w, h = dims(a, pos[a][2])
        p = 0.0
        p += max(0.0, marge + w / 2 - pos[a][0]) + max(0.0, pos[a][0] + w / 2 + marge - largeur)
        p += max(0.0, marge + h / 2 - pos[a][1]) + max(0.0, pos[a][1] + h / 2 + marge - hauteur)
        return p

    nets_de: dict[str, list[int]] = {r: [] for r in refs}
    for k, (_, fps) in enumerate(nets):
        for f in fps:
            nets_de[f].append(k)

    def cout_net(k: int) -> float:
        wgt, fps = nets[k]
        xs = [pos[f][0] for f in fps]
        ys = [pos[f][1] for f in fps]
        return wgt * (max(xs) - min(xs) + max(ys) - min(ys))

    liens_de: dict[str, list[tuple[str, dict[str, Any]]]] = {r: [] for r in refs}
    for li in liens or []:
        if li["condensateur"] in liens_de and li["servi"] in liens_de and li.get("pastilles_condensateur") \
                and li.get("pastilles_servi"):
            liens_de[li["condensateur"]].append((li["servi"], li))
            liens_de[li["servi"]].append((li["condensateur"], li))

    def pastille(r: str, v: list[float]) -> tuple[float, float]:
        """Position sur la carte d'un point v donné dans le repère de l'empreinte, relatif au centre de sa boîte
        (même rotation que la pose KiCad : x' = x cos a + y sin a, y' = −x sin a + y cos a)."""
        a = math.radians(pos[r][2])
        c, s_ = math.cos(a), math.sin(a)
        return pos[r][0] + v[0] * c + v[1] * s_, pos[r][1] - v[0] * s_ + v[1] * c

    def ecart_decouplage(a: str, b: str, li: dict[str, Any]) -> float:
        """Dépassement de la distance permise entre les pastilles du réseau découplé (bord à bord, comme le juge),
        positions réelles des pastilles. Contrainte, pas préférence."""
        if li["condensateur"] != a:
            a, b = b, a
        d = min(math.dist(pastille(a, pa[:2]), pastille(b, pb[:2])) - pa[2] - pb[2]
                for pa in li["pastilles_condensateur"] for pb in li["pastilles_servi"])
        return max(0.0, d - li["distance_max_mm"])

    def cout_local(r: str) -> float:
        """Part du coût qui dépend de r : ses réseaux, ses chevauchements, son débord (recalcul incrémental)."""
        return sum(cout_net(k) for k in nets_de[r]) + 1000.0 * (sum(chevauchement(r, b) for b in refs if b != r) + hors(r)
                                                                + sum(ecart_decouplage(r, b, d) for b, d in liens_de[r]))

    def cout() -> float:
        pen = sum(chevauchement(a, b) for i, a in enumerate(refs) for b in refs[i + 1:]) + sum(hors(a) for a in refs)
        dec = sum(ecart_decouplage(a, b, d) for a in refs for b, d in liens_de[a]) / 2
        return sum(cout_net(k) for k in range(len(nets))) + 1000.0 * (pen + dec)

    c_act = cout()
    t0 = max(largeur, hauteur)
    for k in range(iterations):
        t = t0 * (1 - k / iterations) + 1e-3
        r = rnd.choice(mobiles)
        ancien = list(pos[r])
        avant = cout_local(r)
        if par_ref[r]["bord"]:
            pos[r] = sur_bord(r) if rnd.random() < 0.3 else [ancien[0] + rnd.gauss(0, t / 3) * (ancien[2] in (0.0, 180.0)),
                                                              ancien[1] + rnd.gauss(0, t / 3) * (ancien[2] in (90.0, 270.0)), ancien[2]]
        else:
            if rnd.random() < 0.1:
                pos[r] = [ancien[0], ancien[1], (ancien[2] + 90.0) % 180.0]
            else:
                pos[r] = [ancien[0] + rnd.gauss(0, t / 3), ancien[1] + rnd.gauss(0, t / 3), ancien[2]]
        delta = cout_local(r) - avant
        if delta <= 0 or rnd.random() < math.exp(-delta / max(t, 1e-6)):
            c_act += delta
        else:
            pos[r] = ancien
    # légalisation : chaque empreinte encore en conflit essaie toutes les places d'une grille (bord pour un
    # connecteur, intérieur sinon) et prend la moins coûteuse sans chevauchement
    pas_l = max(1.0, min(largeur, hauteur) / 60)

    def conflit(r: str) -> float:
        return sum(chevauchement(r, b) for b in refs if b != r) + hors(r)

    def compacter() -> None:
        """Tasse les éléments de bord de chaque côté vers le début du côté, dans leur ordre, chacun à la première place
        sans conflit après le précédent (il saute les obstacles : trous des coins, connecteurs du côté voisin) : les
        petits trous laissés par le recuit se regroupent en fin de côté, où un connecteur en conflit peut entrer."""
        for ang in (90.0, 0.0, 270.0, 180.0):
            vertical = ang in (90.0, 270.0)
            k = 1 if vertical else 0
            fin = (hauteur if vertical else largeur) - marge
            cote = sorted((r for r in mobiles if par_ref[r]["bord"] and pos[r][2] == ang and conflit(r) <= 1e-9),
                          key=lambda r: pos[r][k])
            curseur = marge
            for r in cote:
                ancien_ = list(pos[r])
                long_ = dims(r, ang)[k]
                c = curseur + long_ / 2
                for _ in range(len(refs)):
                    if c + long_ / 2 > fin:
                        break
                    pos[r][k] = c
                    gene = [b for b in refs if b != r and chevauchement(r, b) > 1e-9]
                    if not gene and hors(r) <= 1e-9:
                        break
                    c = max([pos[b][k] + dims(b, pos[b][2])[k] / 2 + marge + long_ / 2 for b in gene] + [c + 0.5])
                if c + long_ / 2 > fin or conflit(r) > 1e-9:
                    pos[r] = ancien_
                curseur = pos[r][k] + long_ / 2 + marge

    for tour in range(4):
        fautifs = [r for r in mobiles if conflit(r) > 1e-9]
        if not fautifs:
            break
        if tour > 0 and any(par_ref[r]["bord"] for r in fautifs):
            compacter()
            fautifs = [r for r in mobiles if conflit(r) > 1e-9]
        for r in sorted(fautifs, key=lambda r: -_boite(par_ref[r])[0] * _boite(par_ref[r])[1]):
            ancien, meilleur_c = list(pos[r]), None
            if par_ref[r]["bord"]:
                cands = []
                angles = (90.0, 0.0, 270.0, 180.0)
                if par_ref[r].get("cote_impose") is not None:
                    angles = (angles[par_ref[r]["cote_impose"]],)
                for ang in angles:
                    w, h = dims(r, ang)
                    vertical = ang in (90.0, 270.0)
                    long_, prof = (h, w) if vertical else (w, h)       # le long du bord, et en profondeur
                    L_bord = hauteur if vertical else largeur
                    fixe = (marge + w / 2 if ang == 90.0 else largeur - marge - w / 2) if vertical else \
                        (marge + h / 2 if ang == 0.0 else hauteur - marge - h / 2)
                    # intervalles déjà pris le long de ce bord par les empreintes qui entrent dans sa bande
                    pris = []
                    for b in refs:
                        if b == r:
                            continue
                        wb, hb = dims(b, pos[b][2])
                        if vertical:
                            dans = abs(pos[b][0] - fixe) < (wb + w) / 2 + marge
                            lo, hi = pos[b][1] - hb / 2, pos[b][1] + hb / 2
                        else:
                            dans = abs(pos[b][1] - fixe) < (hb + h) / 2 + marge
                            lo, hi = pos[b][0] - wb / 2, pos[b][0] + wb / 2
                        if dans:
                            pris.append((lo - marge, hi + marge))
                    # trous libres, puis trois places par trou : chaque extrémité et le point le plus proche de
                    # l'actuelle (le recuit l'avait mise là pour ses réseaux)
                    debut, libres = marge, []
                    for lo, hi in sorted(pris):
                        if lo - debut >= long_:
                            libres.append((debut, lo))
                        debut = max(debut, hi)
                    if L_bord - marge - debut >= long_:
                        libres.append((debut, L_bord - marge))
                    vise = pos[r][1] if vertical else pos[r][0]
                    for lo, hi in libres:
                        for c in {lo + long_ / 2, hi - long_ / 2, min(max(vise, lo + long_ / 2), hi - long_ / 2)}:
                            cands.append([fixe, c, ang] if vertical else [c, fixe, ang])
            else:
                cands = [[x, y, a] for a in (0.0, 90.0) for x in _plage(marge, largeur - marge, pas_l)
                         for y in _plage(marge, hauteur - marge, pas_l)]
            for cnd in cands:
                pos[r] = cnd
                if conflit(r) > 1e-9:
                    continue
                c = sum(cout_net(k) for k in nets_de[r]) + 1000.0 * sum(ecart_decouplage(r, b, d) for b, d in liens_de[r])
                if meilleur_c is None or c < meilleur_c[0]:
                    meilleur_c = (c, cnd)
            pos[r] = meilleur_c[1] if meilleur_c else ancien
    c_act = cout()
    # légalité : seuls comptent les conflits d'une empreinte mobile (les trous fixes des coins débordent
    # volontairement de la marge de courtoisie et ne bougeront pas)
    pen = sum(chevauchement(a, b) for i, a in enumerate(refs) for b in refs[i + 1:]
              if a in mobiles or b in mobiles) + sum(hors(a) for a in mobiles)
    pas = EXIGENCES_DEFAUT["pas_grille_mm"]
    return {"positions": {r: (round(p[0] / pas) * pas, round(p[1] / pas) * pas, p[2]) for r, p in pos.items()},
            "cout": c_act, "penalite": pen,
            "conflits": {r: round(conflit(r), 2) for r in mobiles if conflit(r) > 1e-9}}


# bord de la carte (repère de la pose fournie par la mise en volume : x = plus grande cote, y = normale × x, vu depuis
# la normale) → côté du placement (0 gauche, 1 haut, 2 droite, 3 bas, y de KiCad vers le bas)
COTE_DE_BORD = {"-x": 0, "+y": 1, "+x": 2, "-y": 3}


def liens_decouplage(empreintes: list[dict[str, Any]], empilement: dict[str, Any], classes: dict[str, Any],
                     netlist: dict[str, Any]) -> list[dict[str, Any]]:
    """Paires (condensateur de découplage céramique, composant servi posé sur la carte) et distance maximale entre leurs
    pastilles : d = ESL / L' (l'inductance de la liaison ne dépasse pas celle du condensateur). L' est celle d'une piste
    externe de la largeur de classe du réseau découplé au-dessus de son plan de retour. Les réservoirs (électrolytiques,
    actionneurs déportés) n'entrent pas : leur rôle est basse fréquence, la distance n'y fixe pas l'impédance."""
    par_ref = {e["ref"]: e for e in empreintes}
    geo = calc.geometrie_couche(empilement, 0)
    nets_de: dict[tuple[str, str], str] = {(r, str(n)): x["nom"] for x in netlist["nets"] for r, n in x["noeuds"]}
    liens = []
    for e in empreintes:
        m = re.match(r"C_(\d{4})_", e.get("empreinte") or "")
        if not (e.get("decouple") and m and m.group(1) in calc.ESL_BOITIER_NH):
            continue
        rn = e.get("ref_netlist", e["ref"])
        reseaux = {nets_de.get((rn, str(num))) for num in e["broches"].values()} - {None}
        alim = [n for n in reseaux if n.upper() not in ("GND", "MASSE", "0V")]
        if not alim:
            continue
        w = classes.get(alim[0], {}).get("largeur_mm", 0.2)
        z = calc.impedance_microruban(w, geo["h_mm"], geo["t_mm"], geo["er"])
        d = calc.distance_max_decouplage_esl(m.group(1), z["z0_ohm"], z["eps_eff"])
        for servi in e["decouple"]:
            f = par_ref.get(servi)
            if f and not f.get("bord") and f["type"] != "trou":
                liens.append({"condensateur": e["ref"], "servi": servi, "reseau": alim[0],
                              "distance_max_mm": round(d["distance_max_mm"], 3), "esl_nH": d["esl_nH"],
                              "L_lineique_nH_mm": round(d["L_lineique_nH_mm"], 4)})
    return liens


def _plage(a: float, b: float, pas: float) -> list[float]:
    if b < a:
        return [(a + b) / 2]
    n = int((b - a) / pas)
    return [a + k * pas for k in range(n + 1)] + [b]


# --------------------------------------------------------------------------- KiCad (sous-processus)

def python_kicad() -> str | None:
    """Un interpréteur Python qui importe pcbnew (celui de KiCad)."""
    for p in [os.environ.get("AURORA_KICAD_PYTHON"), "/usr/bin/python3", shutil.which("python3")]:
        if p and Path(p).exists():
            r = subprocess.run([p, "-c", "import pcbnew"], capture_output=True)
            if r.returncode == 0:
                return p
    return None


def freerouting() -> list[str] | None:
    """Commande Freerouting : un jar 2.x avec un Java ≥ 25, sinon None."""
    jar = os.environ.get("AURORA_FREEROUTING_JAR")
    cands = [Path(jar)] if jar else []
    cands += sorted((RACINE / "application" / "outils").glob("freerouting-*.jar")) + sorted(Path.home().glob("outils/freerouting*.jar"))
    javas = [os.environ.get("AURORA_JAVA"), "/usr/lib/jvm/java-25-openjdk-amd64/bin/java", shutil.which("java")]
    for j in javas:
        if not j or not Path(j).exists():
            continue
        v = subprocess.run([j, "-version"], capture_output=True, text=True).stderr
        m = re.search(r'version "(\d+)', v)
        if m and int(m.group(1)) >= 25:
            for c in cands:
                if c.exists():
                    return [j, "-jar", str(c)]
    return None


def executer_kicad(plan: dict[str, Any], sortie: Path, *, delai_s: int = 1800) -> dict[str, Any]:
    py = python_kicad()
    if py is None:
        raise RuntimeError("KiCad (module pcbnew) introuvable : installer KiCad ≥ 7 ou régler AURORA_KICAD_PYTHON")
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    script = Path(__file__).with_name("engineering_pcb_kicad.py")
    env = {**os.environ, "PYTHONPATH": ""}
    r = subprocess.run([py, "-I", str(script), str(sortie / "plan.json"), str(sortie)], capture_output=True, text=True,
                       timeout=delai_s, env=env)
    (sortie / "kicad.log").write_text(r.stdout + "\n" + r.stderr, encoding="utf-8")
    mes = sortie / "mesures.json"
    if r.returncode != 0 or not mes.exists():
        raise RuntimeError(f"échec du sous-processus KiCad ({r.returncode}) : {r.stderr[-2000:]}")
    return json.loads(mes.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- chute de tension : réseau résistif

def chute_reseau(net: dict[str, Any], mes_net: dict[str, Any], plan: dict[str, Any], t_C: float) -> dict[str, Any] | None:
    """Chute de tension (V) d'un réseau d'alimentation tel qu'il est routé : graphe de résistances (pistes à chaud,
    vias, pastilles), courant injecté à la broche source (power_out), soutiré à chaque broche consommatrice selon son
    courant ; potentiels par la loi des nœuds (laplacien, numpy). Rend la pire chute source → consommateur."""
    try:
        import numpy as np
    except Exception:  # noqa: BLE001
        return None
    nl = plan["netlist"]
    broche = {(c["ref"], b["num"]): b for c in nl["composants"] for b in c["broches"]}
    # empreinte → (ref netlist, numéro netlist) de chaque pastille
    pad_nl: dict[tuple[str, str], tuple[str, str]] = {}
    for e in plan["empreintes"]:
        rn = e.get("ref_netlist", e["ref"])
        for pad_num, num_nl in e["broches"].items():
            pad_nl[(e["ref"], str(pad_num))] = (rn, str(num_nl) if e["type"] != "module" or e.get("pastilles") else str(pad_num))
    nc = plan["empilement"]["couches"]
    oz = plan["empilement"]["cuivre_oz"]
    noeuds: dict[tuple, int] = {}

    def id_(cle: tuple) -> int:
        return noeuds.setdefault(cle, len(noeuds))

    aretes: list[tuple[int, int, float]] = []
    pads = mes_net.get("pastilles") or []
    for k, p in enumerate(pads):
        couches = range(nc) if p["couches"] == "toutes" else p["couches"]
        base = id_(("pad", k))
        for l in couches:
            aretes.append((base, id_(("padc", k, l)), 1e-6))

    def accroche(x: float, y: float, l: int) -> int:
        for k, p in enumerate(pads):
            if (p["couches"] == "toutes" or l in p["couches"]) and math.hypot(x - p["x"], y - p["y"]) <= p["rayon"] + 1e-3:
                return id_(("padc", k, l))
        return id_(("pt", round(x, 3), round(y, 3), l))

    for t in mes_net.get("pistes") or []:
        l = t["couche"]
        o = oz[0] if l in (0, nc - 1) else oz[l]
        r = calc.resistance_piste(t["longueur_mm"], t["largeur_mm"], o, t_C)
        aretes.append((accroche(*t["a"], l), accroche(*t["b"], l), max(r, 1e-7)))
    for x, y, d in mes_net.get("via_pos") or []:
        # fût : cuivre de 20 µm sur l'épaisseur de la carte
        r_v = calc.RHO_CU_20 * plan["empilement"]["epaisseur_mm"] * 1e-3 / (math.pi * (d + 0.02) * 0.02 * 1e-6)
        ids = [accroche(x, y, l) for l in range(nc)]
        for a, b2 in zip(ids, ids[1:]):
            aretes.append((a, b2, r_v / (nc - 1)))
    src, puits = [], []
    for k, p in enumerate(pads):
        b = broche.get(pad_nl.get((p["ref"], p["num"]), ("", "")))
        if not b:
            continue
        if b.get("type_elec") == "power_out":
            src.append(k)
        elif float(b.get("courant_A") or 0) > 0:
            puits.append((k, float(b["courant_A"])))
    if not src or not puits:
        return None
    n = len(noeuds)
    G = np.zeros((n, n))
    for a, b2, r in aretes:
        g = 1.0 / r
        G[a, a] += g
        G[b2, b2] += g
        G[a, b2] -= g
        G[b2, a] -= g
    i = np.zeros(n)
    for k, cour in puits:
        i[noeuds[("pad", k)]] -= cour
    ref = noeuds[("pad", src[0])]
    for k in src[1:]:
        G[ref, :] += 0  # plusieurs sources : la première sert de référence
    garde = [j for j in range(n) if j != ref]
    try:
        v = np.zeros(n)
        v[garde] = np.linalg.solve(G[np.ix_(garde, garde)] + 1e-12 * np.eye(len(garde)), i[garde])
    except np.linalg.LinAlgError:
        return None
    pire = min(puits, key=lambda kc: v[noeuds[("pad", kc[0])]])
    return {"chute_V": float(-v[noeuds[("pad", pire[0])]]), "vers": pads[pire[0]]["ref"]}


# --------------------------------------------------------------------------- 5. juge

def juger(plan: dict[str, Any], mesures: dict[str, Any], ex: dict[str, Any]) -> dict[str, Any]:
    """Verdict mesuré de la carte routée. Chaque critère porte sa valeur, son seuil et son origine."""
    v: list[dict[str, Any]] = []

    def crit(nom, valeur, seuil, sens, origine, detail=""):
        ok = valeur <= seuil + 1e-9 if sens == "<=" else valeur >= seuil - 1e-9
        v.append({"critere": nom, "valeur": round(float(valeur), 4), "seuil": round(float(seuil), 4), "sens": sens,
                  "ok": bool(ok), "origine": origine, "detail": detail})

    drc = mesures["drc"]
    crit("DRC : violations de règles (erreurs)", drc["erreurs"], 0, "<=", "KiCad DRC", "; ".join(drc["exemples"][:5]))
    crit("connexions manquantes", drc["non_connectes"], 0, "<=", "KiCad DRC (unconnected items)")
    # ports d'accès (USB de programmation…) : au bord, tournés vers l'extérieur, à moins de la marge de placement du bord
    ac = mesures.get("acces") or []
    # tolérance : marge de placement au bord (isolement ou bord cuivre du fabricant, + 0,5 mm), excès de cour du
    # module (0,25 mm, IPC-7351B) et demi-pas de grille
    tol = max(plan["regles"]["isolement"]["retenu_mm"], calc.FABRICANTS[ex["fabricant"]]["bord_cuivre_min_mm"]) + 0.5 \
        + 0.25 + EXIGENCES_DEFAUT["pas_grille_mm"] / 2
    impose = {e["ref"]: e.get("bord_impose") for e in plan["empreintes"]}
    loin = [f"{a['ref']} à {a['distance_bord_mm']} mm" + ("" if a["vers_exterieur"] else " (tourné vers l'intérieur)")
            + (f" sur le bord {a.get('bord')} au lieu de {impose[a['ref']]}" if impose.get(a["ref"]) and a.get("bord") != impose[a["ref"]] else "")
            for a in ac if not a["vers_exterieur"] or a["distance_bord_mm"] > tol + 1e-6
            or (impose.get(a["ref"]) and a.get("bord") != impose[a["ref"]])]
    if ac:
        crit("ports d'accès loin du bord ou tournés vers l'intérieur", len(loin), 0, "<=",
             "position du bout « accès » du module contre Edge.Cuts", "; ".join(loin))
    dec = mesures.get("decouplage") or []
    if dec:
        trop = [f"{x['condensateur']}→{x['servi']} {x['distance_mm']:.2f} > {x['distance_max_mm']:.2f} mm" for x in dec
                if x["distance_mm"] > x["distance_max_mm"] + 1e-6]
        crit("condensateurs de découplage trop loin de leur broche", len(trop), 0, "<=",
             "d = ESL / L' (L' = Z0 √εeff / c, Hammerstad-Jensen sur la piste de la classe)", "; ".join(trop[:6]))
    hors = mesures.get("hors_contour") or []
    crit("empreintes hors du contour de la carte", len(hors), 0, "<=", "boîte des empreintes contre Edge.Cuts", ", ".join(hors[:8]))
    classes = plan["regles"]["classes"]
    oz = plan["empilement"]["cuivre_oz"]
    plans = set(plan.get("plans") or {})
    pires, chutes = [], []
    for net, m in mesures["reseaux"].items():
        cl = classes.get(net)
        if not cl or net in plans or not m["pistes"]:
            continue
        i = cl["courant_A"]
        w_min = min(p["largeur_mm"] for p in m["pistes"])
        couche = min(m["pistes"], key=lambda p: p["largeur_mm"])["couche"]
        o = oz[0] if couche in (0, plan["empilement"]["couches"] - 1) else oz[couche]
        dT = calc.echauffement(i, w_min * calc.epaisseur_cuivre_mm(o)) if i > 0 else 0.0
        pires.append((dT, net, w_min, i))
        if i > 0.1 and cl.get("tension_V", 0) > 0:
            nd = next((x for x in (plan.get("netlist") or {}).get("nets", []) if x["nom"] == net), None)
            res = chute_reseau(nd, m, plan, ex["temperature_ambiante_C"] + dT) if nd and m.get("pastilles") else None
            if res is not None:
                chutes.append((100 * res["chute_V"] / cl["tension_V"], net))
            else:
                # borne haute : toute la longueur routée du réseau parcourue par tout le courant
                r = sum(calc.resistance_piste(p["longueur_mm"], p["largeur_mm"], o, ex["temperature_ambiante_C"] + dT) for p in m["pistes"])
                chutes.append((100 * r * i / cl["tension_V"], net))
    if pires:
        dT, net, w, i = max(pires)
        crit("échauffement de la piste la plus sollicitée (K)", dT, ex["echauffement_K"], "<=",
             "IPC-2221B/2152 sur la largeur réellement posée", f"{net} : {w:.3f} mm pour {i:.2f} A")
    if chutes:
        pct, net = max(chutes)
        crit("chute de tension sur la carte, pire réseau (%)", pct, ex["chute_max_pct"], "<=",
             "réseau résistif des pistes et vias posés (loi des nœuds), courant de chaque broche", net)
        v[-1]["par_reseau"] = {n: round(p, 3) for p, n in chutes}
    # largeur posée ≥ largeur de classe (le routeur peut étrangler une piste à l'approche d'une pastille)
    etrangles = [f"{n}: {min(p['largeur_mm'] for p in m['pistes']):.3f} < {classes[n]['largeur_mm']:.3f}"
                 for n, m in mesures["reseaux"].items() if n in classes and m["pistes"] and n not in plans
                 and min(p["largeur_mm"] for p in m["pistes"]) < classes[n]["largeur_mm"] - 1e-3 and classes[n]["courant_A"] > 0.1]
    crit("pistes de puissance étranglées sous leur largeur calculée", len(etrangles), 0, "<=", "largeur IPC de la classe",
         "; ".join(etrangles[:6]))
    imp = [n for n, cl in classes.items() if cl.get("impedance_impossible")]
    crit("réseaux à impédance imposée non tenue", len(imp), 0, "<=", "Hammerstad-Jensen / IPC-2141A", ", ".join(imp[:6]))
    a_relire = [e["ref"] for e in plan["empreintes"] if e["type"] == "module" and not e.get("brochage_physique")]
    ok = all(c["ok"] for c in v)
    return {"conforme": ok, "criteres": v, "avertissements": ([f"brochage physique à relire : {', '.join(a_relire)}"] if a_relire else [])}


# --------------------------------------------------------------------------- chaîne complète

def _choisir_empilement(regles_2c: dict[str, Any], netlist: dict[str, Any], ex: dict[str, Any], forcer_4: bool) -> str:
    if forcer_4:
        return "4c_1.6_JLC04161H-7628"
    if any(cl.get("impedance_impossible") for cl in regles_2c["classes"].values()):
        return "4c_1.6_JLC04161H-7628"
    return "2c_1.6_fr4"


def concevoir_carte(netlist: dict[str, Any], sortie: Path, *, exigences: dict[str, Any] | None = None,
                    essais_max: int = 4, graine: int = 1, pose: dict[str, Any] | None = None) -> dict[str, Any]:
    """Netlist neutre → carte routée, vérifiée, avec ses fichiers de fabrication. Boucle jusqu'à un verdict conforme
    (la carte grandit de 20 % en surface, puis passe à 4 couches) ou jusqu'à essais_max. `pose` : pose de la carte de
    commande dans la maquette (`pose_cartes` de la mise en volume) ; son `vers_programmation.bord` fixe le bord où
    sort le port de programmation, face à l'ouverture de la coque."""
    ex = {**EXIGENCES_DEFAUT, **(exigences or {})}
    imp = implanter(netlist)
    bord_prog = ((pose or {}).get("vers_programmation") or {}).get("bord")
    if bord_prog in COTE_DE_BORD:
        for e in imp["empreintes"]:
            if e.get("acces"):
                e["cote_impose"], e["bord_impose"] = COTE_DE_BORD[bord_prog], bord_prog
                imp["hypotheses"].append(f"{e['ref']} : port d'accès sur le bord {bord_prog} de la carte, face à l'ouverture "
                                         f"« programmation » de la coque ({pose['vers_programmation'].get('distance_mm')} mm)")
    hyp = list(imp["hypotheses"]) + [f"échauffement admis des pistes {ex['echauffement_K']:g} K, ambiance {ex['temperature_ambiante_C']:g} °C",
                                     f"isolement IPC-2221B {ex['isolement']}"]
    forcer_4, echelle = False, 1.0
    historique = []
    for essai in range(1, essais_max + 1):
        emp_nom = _choisir_empilement(regles(netlist, calc.EMPILEMENTS["2c_1.6_fr4"], ex), netlist, ex, forcer_4)
        emp = calc.EMPILEMENTS[emp_nom]
        rg = regles(netlist, emp, ex)
        for n in netlist["nets"]:
            rg["classes"][n["nom"]]["tension_V"] = float(n.get("tension_V") or 0.0)
        plan = {"titre": netlist.get("titre") or "carte", "empilement": emp | {"nom": emp_nom}, "regles": rg,
                "empreintes": imp["empreintes"], "netlist": netlist, "exigences": ex, "essai": essai,
                "echelle_surface": echelle, "graine": graine,
                "freerouting": freerouting(), "classes_kicad": {n: _nom_classe(c) for n, c in rg["classes"].items()}}
        d = sortie / f"essai_{essai}"
        mes = executer_kicad(plan, d)
        if mes.get("passer_4_couches"):
            historique.append({"essai": essai, "empilement": emp_nom, "echelle_surface": echelle, "conforme": False,
                               "echecs": [f"réseaux trop larges pour des pistes, plan interne requis : {', '.join(mes['plans_requis'])}"],
                               "dossier": str(d)})
            forcer_4 = True
            continue
        if mes.get("placement_illegal"):
            # les encombrements ne tiennent pas sur la surface (le recuit et la légalisation laissent un débord)
            historique.append({"essai": essai, "empilement": emp_nom, "echelle_surface": echelle, "conforme": False,
                               "echecs": [f"placement impossible sur {mes['carte_mm'][0]}×{mes['carte_mm'][1]} mm "
                                          f"(pénalité {mes['penalite']:.1f}) : carte agrandie"], "dossier": str(d)})
            echelle *= 1.2
            continue
        plan.update(mes.get("plan_complete") or {})
        verdict = juger(plan, mes, ex)
        historique.append({"essai": essai, "empilement": emp_nom, "echelle_surface": echelle, "conforme": verdict["conforme"],
                           "echecs": [c["critere"] for c in verdict["criteres"] if not c["ok"]], "dossier": str(d)})
        if verdict["conforme"]:
            break
        echecs = " ".join(historique[-1]["echecs"])
        chute = next((c for c in verdict["criteres"] if c["critere"].startswith("chute") and not c["ok"]), None)
        if chute and not ("manquantes" in echecs or "DRC" in echecs or "hors du contour" in echecs):
            # R ∝ L / w : le rapport (chute mesurée / chute admise, marge de 5 %) se partage à parts égales entre
            # l'élargissement (w) et le raccourcissement (L, par le poids du réseau au placement) : élargir seul
            # encombre la carte et le routage échoue (humanoïde, 06/12 : 22 liaisons non routées)
            el = dict(ex.get("elargir") or {})
            pp = dict(ex.get("poids_placement") or {})
            for net, pct in chute["par_reseau"].items():
                if pct > ex["chute_max_pct"]:
                    rapport = pct / ex["chute_max_pct"] * 1.05
                    if net in el:
                        # deuxième échec du même réseau : la variation d'un routage à l'autre noie les petits pas ;
                        # tout le rapport passe sur la largeur (seul levier qui ne dépend pas du routeur)
                        el[net] *= rapport
                    else:
                        k = math.sqrt(rapport)
                        el[net] = k
                        pp[net] = pp.get(net, 1.0) * k
            ex["elargir"] = el
            ex["poids_placement"] = pp
            continue
        if "manquantes" in echecs or "DRC" in echecs or "hors du contour" in echecs:
            if emp["couches"] == 2 and echelle >= 1.44:
                forcer_4 = True
            else:
                echelle *= 1.2
        else:
            break
    rendus = {}
    dfin = Path(historique[-1]["dossier"])
    for cote in ("dessus", "dessous"):
        svg = dfin / f"pistes_{cote}.svg"
        if svg.exists():
            try:
                import cairosvg
                png = dfin / f"pistes_{cote}.png"
                cairosvg.svg2png(url=str(svg), write_to=str(png), output_width=1800, background_color="white")
                rendus[f"pistes_{cote}"] = str(png)
            except Exception as e:  # noqa: BLE001 — cairosvg absent : le SVG reste livré
                rendus[f"pistes_{cote}_erreur"] = str(e)[:200]
    if (dfin / "carte.step").exists():
        rendus.update(rendre_carte(dfin / "carte.step", dfin))
    rapport = {"titre": plan["titre"], "conforme": verdict["conforme"], "rendus": rendus, "verdict": verdict, "historique": historique,
               "dossier_final": historique[-1]["dossier"], "empilement": plan["empilement"]["nom"],
               "regles": rg, "hypotheses": hyp, "ecarts": imp["ecarts"], "fichiers": mes.get("fichiers", {}),
               "carte_mm": mes.get("carte_mm")}
    (sortie / "rapport_carte.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    return rapport


def main() -> int:
    import argparse
    a = argparse.ArgumentParser(description="Netlist aurora.netlist.v1 → carte routée prête à fabriquer")
    a.add_argument("netlist")
    a.add_argument("--sortie", required=True)
    a.add_argument("--graine", type=int, default=1)
    a.add_argument("--essais", type=int, default=4)
    a.add_argument("--reprendre", help="rapport_carte.json d'une conception non conforme : repart de ses exigences apprises")
    a.add_argument("--pose", help="mise_en_volume.json (pose_cartes) : bord du port de programmation face à la coque")
    o = a.parse_args()
    exigences = None
    if o.reprendre:
        # reprise d'une conception inachevée : mêmes exigences que son dernier essai (élargissements et poids appris),
        # plus la correction de chute que ce dernier essai demandait
        rap = json.loads(Path(o.reprendre).read_text(encoding="utf-8"))
        exigences = dict(json.loads((Path(rap["dossier_final"]) / "plan.json").read_text(encoding="utf-8"))["exigences"])
        chute = next((c for c in rap["verdict"]["criteres"] if c["critere"].startswith("chute") and not c["ok"]), None)
        if chute:
            el = dict(exigences.get("elargir") or {})
            for net, pct in chute.get("par_reseau", {}).items():
                if pct > exigences["chute_max_pct"]:
                    el[net] = el.get(net, 1.0) * pct / exigences["chute_max_pct"] * 1.05
            exigences["elargir"] = el
    pose = None
    if o.pose:
        poses = json.loads(Path(o.pose).read_text(encoding="utf-8")).get("pose_cartes") or []
        pose = next((p for p in poses if p.get("commande")), None)
    r = concevoir_carte(json.loads(Path(o.netlist).read_text(encoding="utf-8")), Path(o.sortie), graine=o.graine, essais_max=o.essais,
                        pose=pose, exigences=exigences)
    print(json.dumps({k: r[k] for k in ("titre", "conforme", "empilement", "carte_mm", "historique")}, ensure_ascii=False, indent=1))
    return 0 if r["conforme"] else 1



# --------------------------------------------------------------------------- rendus 3D (f3d)

VUES_CARTE = {"trois_quarts": ((0.45, 0.75, -1.0), (0.0, 0.0, 1.0)), "dessus": ((0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
              "dessous": ((0.0, 0.0, 1.0), (0.0, 1.0, 0.0))}


def rendre_carte(step: Path, dossier: Path, resolution=(1600, 1200)) -> dict[str, str]:
    """Rendus f3d du modèle 3D de la carte (STEP KiCad, composants compris) : binaire du poste s'il existe (celui qui
    fait foi, AGENTS.md §11), sinon la bibliothèque Python hors écran (OSMesa)."""
    out: dict[str, str] = {}
    try:
        from application.engineering_assembly_export import F3D
        exe = str(F3D) if Path(F3D).is_file() else shutil.which("f3d")
    except Exception:  # noqa: BLE001
        exe = shutil.which("f3d")
    if exe:
        for nom, (direc, haut) in VUES_CARTE.items():
            ch = dossier / f"rendu_{nom}.png"
            cmd = [exe, str(step), f"--output={ch}", f"--camera-direction={','.join(str(x) for x in direc)}",
                   f"--up={'+Z' if haut[2] else '+Y'}", f"--resolution={resolution[0]},{resolution[1]}",
                   "--ambient-occlusion=true", "--anti-aliasing=true", "--tone-mapping=true", "--grid=false",
                   "--axis=false", "--filename=false", "--bg-color=0.86,0.88,0.91", "--progress=false"]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600, check=False)
            if ch.is_file():
                out[nom] = str(ch)
        if out:
            return out
    try:
        import f3d
        import numpy as np
    except Exception as e:  # noqa: BLE001
        return {"erreur": f"aucun rendu : f3d indisponible ({e})"[:300]}
    for nom, (direc, haut) in VUES_CARTE.items():
        try:
            try:
                eng = f3d.Engine.create(True)
            except Exception:  # noqa: BLE001
                eng = f3d.Engine.create_osmesa()
            for k, v in (("render.background.color", [0.86, 0.88, 0.91]), ("render.effect.antialiasing.enable", True),
                         ("render.effect.ambient_occlusion", True), ("render.effect.tone_mapping", True),
                         ("scene.up_direction", "+Z" if haut[2] else "+Y"), ("ui.filename", False),
                         ("render.grid.enable", False), ("render.hdri.ambient", True)):
                try:
                    eng.options[k] = v
                except Exception:  # noqa: BLE001
                    pass
            eng.scene.add(str(step))
            cam = eng.window.camera
            cam.reset_to_bounds()
            pos, foc = np.array(cam.position), np.array(cam.focal_point)
            dist = float(np.linalg.norm(pos - foc))
            v = np.array(direc, float)
            v /= np.linalg.norm(v)
            cam.position = tuple(foc - v * dist)
            cam.view_up = haut
            cam.reset_to_bounds()
            eng.window.size = resolution
            ch = dossier / f"rendu_{nom}.png"
            eng.window.render_to_image().save(str(ch))
            out[nom] = str(ch)
        except Exception as e:  # noqa: BLE001
            out[f"{nom}_erreur"] = str(e)[:200]
    return out


if __name__ == "__main__":
    raise SystemExit(main())
