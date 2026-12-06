"""Empreintes générées depuis le dessin du fabricant, quand la bibliothèque KiCad installée ne les a pas.

Chaque boîtier est décrit par les cotes de son « land pattern » recommandé (fiche du fabricant), jamais par une
estimation. Le fichier `.kicad_mod` (format KiCad 7) est écrit dans un cache local, une bibliothèque
`Aurora_Generees.pretty`, avec :
- les pastilles cuivre (et la pastille thermique centrale, avec son réseau ou sans réseau si la fiche la veut flottante) ;
- la cour (courtyard) à 0,25 mm du corps et des pastilles (IPC-7351B, densité nominale) ;
- le contour d'assemblage (F.Fab) aux cotes nominales du corps, avec le chanfrein de la broche 1 ;
- la sérigraphie hors des pastilles, avec un repère de broche 1.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

BIBLIOTHEQUE = "Aurora_Generees"

# Boîtiers à pastilles sur deux côtés (SON/DFN/WSON). Cotes en mm, lues sur le dessin du fabricant.
#   corps : largeur × hauteur nominales ; pastille : longueur (perpendiculaire au côté) × largeur ;
#   entraxe : distance entre les centres des deux rangées ; ep : pastille thermique (largeur × hauteur) ;
#   ep_flottante : la fiche interdit de relier la pastille thermique (elle n'aura pas de réseau).
BOITIERS: dict[str, dict[str, Any]] = {
    "Package_SON:WSON-12-1EP_3x3mm_P0.5mm": {
        "nom": "TI_DRR_WSON-12-1EP_3x3mm_P0.5mm_EP1.3x2.5mm",
        "type": "son", "broches": 12, "pas": 0.5, "corps": (3.0, 3.0), "hauteur": 0.8,
        "pastille": (0.62, 0.25), "entraxe": 2.78, "ep": (1.3, 2.5), "ep_flottante": True,
        "source": "Texas Instruments, dessin DRR0012E (4224874/C, 11/2023), « land pattern example » 20X ; "
                  "fiche LM7480-Q1 rév. C, tableau 6-1 : RTN (pastille thermique) laissée flottante",
    },
}


def dossier_cache() -> Path:
    d = Path(os.environ.get("AURORA_EMPREINTES_GENEREES") or Path.home() / ".cache" / "aurora" / "empreintes")
    return d / f"{BIBLIOTHEQUE}.pretty"


def _f(x: float) -> str:
    return f"{x:.4f}".rstrip("0").rstrip(".") or "0"


def geometrie_son(p: dict[str, Any]) -> dict[str, Any]:
    """Pastilles d'un boîtier à deux rangées : broches 1..n/2 sur la rangée gauche de haut en bas, puis n/2+1..n sur
    la rangée droite de bas en haut (vue de dessus, sens trigonométrique, comme sur la fiche)."""
    n2 = p["broches"] // 2
    lx, ly = p["pastille"]
    pads = []
    for k in range(n2):
        y = (k - (n2 - 1) / 2) * p["pas"]
        pads.append({"num": str(k + 1), "x": -p["entraxe"] / 2, "y": y, "w": lx, "h": ly})
    for k in range(n2):
        y = ((n2 - 1) / 2 - k) * p["pas"]
        pads.append({"num": str(n2 + k + 1), "x": p["entraxe"] / 2, "y": y, "w": lx, "h": ly})
    if p.get("ep"):
        pads.append({"num": str(p["broches"] + 1), "x": 0.0, "y": 0.0, "w": p["ep"][0], "h": p["ep"][1], "ep": True})
    return {"pads": pads}


def kicad_mod(p: dict[str, Any]) -> str:
    g = geometrie_son(p)
    cw, ch = p["corps"]
    # cour : enveloppe du corps et des pastilles + 0,25 mm (IPC-7351B, densité nominale), arrondie à 0,01 mm
    ext_x = max(cw / 2, max(abs(q["x"]) + q["w"] / 2 for q in g["pads"])) + 0.25
    ext_y = max(ch / 2, max(abs(q["y"]) + q["h"] / 2 for q in g["pads"])) + 0.25
    ext_x, ext_y = round(ext_x + 0.005, 2), round(ext_y + 0.005, 2)
    l = [f'(footprint "{p["nom"]}" (version 20221018) (generator aurora)',
         '  (layer "F.Cu")',
         f'  (descr "{p["source"]}")',
         f'  (tags "{p["type"].upper()} {p["broches"]} pas {p["pas"]} généré")',
         '  (attr smd)',
         f'  (fp_text reference "REF**" (at 0 {_f(-ext_y - 0.8)}) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))',
         f'  (fp_text value "{p["nom"]}" (at 0 {_f(ext_y + 0.8)}) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))']
    # cour
    l.append(f'  (fp_rect (start {_f(-ext_x)} {_f(-ext_y)}) (end {_f(ext_x)} {_f(ext_y)}) '
             '(stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd"))')
    # assemblage : corps nominal, chanfrein de 0,75 mm au coin de la broche 1
    c = min(0.75, cw / 4)
    pts = [(-cw / 2 + c, -ch / 2), (cw / 2, -ch / 2), (cw / 2, ch / 2), (-cw / 2, ch / 2), (-cw / 2, -ch / 2 + c)]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        l.append(f'  (fp_line (start {_f(a[0])} {_f(a[1])}) (end {_f(b[0])} {_f(b[1])}) '
                 '(stroke (width 0.1) (type solid)) (layer "F.Fab"))')
    # sérigraphie : traits haut et bas du corps, hors des pastilles (dégagement 0,2 mm), repère de broche 1
    sx = min(cw / 2, min(abs(q["x"]) - q["w"] / 2 for q in g["pads"] if not q.get("ep")) - 0.2)
    sy = ch / 2 + 0.11
    for y in (-sy, sy):
        l.append(f'  (fp_line (start {_f(-sx)} {_f(y)}) (end {_f(sx)} {_f(y)}) (stroke (width 0.12) (type solid)) (layer "F.SilkS"))')
    p1 = g["pads"][0]
    l.append(f'  (fp_circle (center {_f(p1["x"] - p1["w"] / 2 - 0.25)} {_f(-sy)}) (end {_f(p1["x"] - p1["w"] / 2 - 0.15)} {_f(-sy)}) '
             '(stroke (width 0.12) (type solid)) (fill solid) (layer "F.SilkS"))')
    for q in g["pads"]:
        if q.get("ep"):
            # pastille thermique : pâte en 4 ouvertures (≈ 80 % de couverture, comme l'exemple de pochoir du dessin)
            l.append(f'  (pad "{q["num"]}" smd rect (at 0 0) (size {_f(q["w"])} {_f(q["h"])}) '
                     '(layers "F.Cu" "F.Mask") (thermal_bridge_angle 45))')
            kw, kh = q["w"] * 0.9 / 2, q["h"] * 0.9 / 2
            for sx_, sy_ in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                l.append(f'  (pad "" smd roundrect (at {_f(sx_ * q["w"] / 4)} {_f(sy_ * q["h"] / 4)}) '
                         f'(size {_f(kw * 0.98)} {_f(kh * 0.98)}) (layers "F.Paste") (roundrect_rratio 0.25))')
        else:
            l.append(f'  (pad "{q["num"]}" smd roundrect (at {_f(q["x"])} {_f(q["y"])}) (size {_f(q["w"])} {_f(q["h"])}) '
                     '(layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.25))')
    l.append(")")
    return "\n".join(l) + "\n"


def generer(cle: str) -> dict[str, Any] | None:
    """`Bibliotheque:Nom` demandé par la netlist → empreinte générée (écrite dans le cache si besoin).
    Rend {lib, empreinte, lib_dir, source, pastille_flottante} ou None si le boîtier n'est pas décrit."""
    p = BOITIERS.get(cle)
    if not p:
        return None
    d = dossier_cache()
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{p['nom']}.kicad_mod"
    texte = kicad_mod(p)
    if not f.exists() or f.read_text(encoding="utf-8") != texte:
        f.write_text(texte, encoding="utf-8")
    return {"lib": BIBLIOTHEQUE, "empreinte": p["nom"], "lib_dir": str(d.parent), "source": p["source"],
            "pastille_flottante": str(p["broches"] + 1) if p.get("ep_flottante") else None}


# --------------------------------------------------------------------------- modules du commerce, brochage réel
# Rangées vues de dessus, chacune listée depuis l'extrémité « accès » (le port USB) ; étiquettes de la carte du
# fabricant. `alias` : nom de broche de la netlist → étiquette (Dn → n est la règle générale des cartes Arduino/Teensy).
MODULES: dict[str, dict[str, Any]] = {
    "PJRC Teensy 4.1": {
        "corps": (18.0, 61.0), "pas": 2.54, "entraxe": 15.24, "percage": 1.0, "pastille": 1.7,
        "rangees": [["GND"] + [str(i) for i in range(0, 13)] + ["3.3V"] + [str(i) for i in range(24, 33)],
                    ["Vin", "GND", "3.3V"] + [str(i) for i in range(23, 12, -1)] + ["GND"] + [str(i) for i in range(41, 32, -1)]],
        "alias": {"VCC": "Vin", "VIN": "Vin", "3V3_OUT": "3.3V", "3V3": "3.3V", "GND": "GND",
                  # entrées analogiques de la carte : A0–A13 = 14–27, A14–A17 = 38–41
                  **{f"A{i}": str(14 + i) for i in range(14)}, **{f"A{i}": str(24 + i) for i in range(14, 18)}},
        "acces": "USB micro-B (programmation)",
        "source": "PJRC, carte de brochage Teensy 4.1 (card11a rev4) ; carte 61 × 18 mm, rangées au pas de 0,6 po",
    },
    # Pololu D36V50Fx : carte 25,4 × 25,4 mm, 12 trous Ø 1,02 mm en deux rangées de 6 au pas de 2,54 mm le long d'un
    # bord (rangée du bord à 1,27 mm du bord, colonnes extrêmes à 6,35 mm des côtés). Étiquettes lues sur la vue
    # isométrique côté sérigraphie du dessin (vue de dessous) : PG/EN, VRP, VIN, GND, GND, VOUT ; vue de dessus
    # (inductance vers le haut, module posé sur ses barrettes), l'ordre est miroir. Puissance doublée sur les deux rangées.
    "Pololu D36V50F": {
        "corps": (25.4, 25.4), "percage": 1.02, "pastille": 1.7,
        "trous": [(lab, x, y) for x, (bord, interieur) in zip((-6.35, -3.81, -1.27, 1.27, 3.81, 6.35),
                                                              (("VOUT", "VOUT"), ("GND", "GND"), ("GND", "GND"),
                                                               ("VIN", "VIN"), ("VRP", "VRP"), ("EN", "PG")))
                  for lab, y in ((bord, 11.43), (interieur, 8.89))],
        "alias": {"VCC": "VIN", "3V3_OUT": "VOUT", "OUT": "VOUT", "IN": "VIN"},
        "source": "Pololu, dessin coté D36V50Fx (reg24d, 24/12/2019), pololu.com/file/0J1732 ; vue isométrique pour les étiquettes",
    },
}


def module_decrit(valeur: str) -> dict[str, Any] | None:
    return next((dict(m, nom=k) for k, m in MODULES.items() if valeur.startswith(k)), None)


def geometrie_module(m: dict[str, Any], broches_netlist: dict[str, str]) -> dict[str, Any]:
    """Pastilles réelles d'un module (numérotation DIP : rangée gauche de haut en bas depuis l'accès, puis rangée droite de
    bas en haut), accès tourné vers −y à angle nul (comme l'ouverture d'un connecteur de bord). Rend {pastilles,
    broches: pastille → broche netlist, manquantes}."""
    pads, etiquette = [], {}
    if m.get("trous"):
        # positions relevées sur le dessin coté (vue de dessus, centre de la carte, y vers le bas)
        for i, (lab, x, y) in enumerate(m["trous"]):
            pads.append({"num": str(i + 1), "x": x, "y": y})
            etiquette[str(i + 1)] = lab
    else:
        n = len(m["rangees"][0])
        y0 = -(n - 1) * m["pas"] / 2
        for i, lab in enumerate(m["rangees"][0]):
            num = str(i + 1)
            pads.append({"num": num, "x": -m["entraxe"] / 2, "y": y0 + i * m["pas"]})
            etiquette[num] = lab
        for i, lab in enumerate(m["rangees"][1]):
            num = str(2 * n - i)
            pads.append({"num": num, "x": m["entraxe"] / 2, "y": y0 + i * m["pas"]})
            etiquette[num] = lab
    broches, manquantes = {}, []
    for num_nl, nom in broches_netlist.items():
        lab = m["alias"].get(nom.upper(), m["alias"].get(nom))
        if lab is None and nom in etiquette.values():
            lab = nom
        if lab is None:
            mm_ = re.fullmatch(r"D?(\d+)", nom)
            lab = mm_.group(1) if mm_ else nom
        cibles = [p for p, e in etiquette.items() if e == lab]
        if not cibles:
            manquantes.append(nom)
        for p in cibles:
            broches[p] = num_nl
    return {"pastilles": pads, "broches": broches, "manquantes": manquantes}
