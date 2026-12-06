"""Lois physiques et normes des cartes électroniques (PCB) : chaque cote d'une carte vient d'ici.

Aucune largeur, aucun isolement, aucune impédance n'est fixé à la main dans la conception : tout est calculé depuis le
courant, la tension, l'empilement réel du fabricant et l'échauffement admis, avec la norme citée.

  largeur_piste        IPC-2221B §6.2 (courbe des couches externes), prise pour toutes les couches comme le
                       recommande IPC-2152 (les couches internes ne chauffent pas plus que les externes : la courbe
                       interne d'IPC-2221 est trop pessimiste d'un facteur ≈ 2 ; la courbe externe reste du côté sûr).
  isolement            IPC-2221B tableau 6-1 (B1 interne, B2 externe nue, B4 externe vernie), selon la tension.
  impedance_*          Hammerstad et Jensen (1980) pour le microruban, IPC-2141A pour la ligne triplaque et les paires.
  inductance_ligne     L' = Z0 √εeff / c (ligne au-dessus d'un plan), d'où la distance maximale d'un découplage.
  via_*                le fût d'un trou métallisé vu comme une piste de section π (d + e) e.
  fusion_onderdonk     courant de fusion d'une piste (Onderdonk) : garde de court-circuit sous le fusible.

Les capacités des fabricants et les empilements sont des données sourcées (`FABRICANTS`, `EMPILEMENTS`).
"""
from __future__ import annotations

import math
from typing import Any

MIL = 0.0254                         # mm
ETA0 = 376.730313668                 # Ω, impédance du vide
C0 = 299_792_458.0                   # m/s
RHO_CU_20 = 1.724e-8                 # Ω·m, cuivre recuit (IACS) à 20 °C
ALPHA_CU = 0.00393                   # 1/K
ONCE_UM = 34.79                      # µm de cuivre par once/ft² (1 oz)

# --------------------------------------------------------------------------- données sourcées

# Capacités de fabrication (ce que l'usine sait faire, pas ce qui est souhaitable) : bornes basses des règles.
FABRICANTS: dict[str, dict[str, Any]] = {
    "jlcpcb_standard": {
        "nom": "JLCPCB, procédé standard",
        "source": "https://jlcpcb.com/capabilities/pcb-capabilities", "verifie": False,
        "piste_min_mm": {2: 0.127, 4: 0.09, 6: 0.09},
        "espace_min_mm": {2: 0.127, 4: 0.09, 6: 0.09},
        "via_trou_min_mm": 0.3, "via_couronne_min_mm": 0.13,
        "trou_min_mm": 0.3, "couronne_pastille_min_mm": 0.13,
        "bord_cuivre_min_mm": 0.3, "trou_trou_min_mm": 0.5, "masque_pont_min_mm": 0.1,
        "serigraphie_min_mm": 0.15, "epaisseurs_mm": [0.8, 1.0, 1.2, 1.6, 2.0],
        "cuivre_ext_oz": [1.0, 2.0], "cuivre_int_oz": [0.5, 1.0, 2.0],
        "couches": [1, 2, 4, 6, 8],
    },
}

# Empilements (épaisseurs en mm, εr à 1 GHz donné par le fabricant). Un empilement décrit les diélectriques entre
# couches de cuivre consécutives ; la conception prend celui qui tient l'impédance demandée avec une largeur fabricable.
EMPILEMENTS: dict[str, dict[str, Any]] = {
    "2c_1.6_fr4": {
        "couches": 2, "epaisseur_mm": 1.6, "source": "JLCPCB, empilement 2 couches 1,6 mm (FR-4 TG155)", "verifie": False,
        "cuivre_oz": [1.0, 1.0], "dielectriques": [{"h_mm": 1.51, "er": 4.5, "type": "âme"}],
    },
    "4c_1.6_JLC04161H-7628": {
        "couches": 4, "epaisseur_mm": 1.6, "source": "JLCPCB JLC04161H-7628 (prépreg 7628, εr 4,4)", "verifie": False,
        "cuivre_oz": [1.0, 0.5, 0.5, 1.0],
        "dielectriques": [{"h_mm": 0.2104, "er": 4.4, "type": "prépreg 7628"},
                          {"h_mm": 1.065, "er": 4.6, "type": "âme"},
                          {"h_mm": 0.2104, "er": 4.4, "type": "prépreg 7628"}],
    },
    "4c_1.6_JLC04161H-3313": {
        "couches": 4, "epaisseur_mm": 1.6, "source": "JLCPCB JLC04161H-3313 (prépreg 3313, εr 4,05)", "verifie": False,
        "cuivre_oz": [1.0, 0.5, 0.5, 1.0],
        "dielectriques": [{"h_mm": 0.0994, "er": 4.05, "type": "prépreg 3313"},
                          {"h_mm": 1.265, "er": 4.6, "type": "âme"},
                          {"h_mm": 0.0994, "er": 4.05, "type": "prépreg 3313"}],
    },
}

# IPC-2221B tableau 6-1 : isolement minimal (mm) entre conducteurs par tranche de tension crête (V, borne haute).
_TABLE_6_1 = {
    "B1": [0.05, 0.05, 0.1, 0.1, 0.2, 0.2, 0.2, 0.2, 0.25],       # conducteurs internes
    "B2": [0.1, 0.1, 0.6, 0.6, 0.6, 1.25, 1.25, 1.25, 2.5],       # externes, nus, ≤ 3050 m d'altitude
    "B4": [0.13, 0.13, 0.13, 0.13, 0.4, 0.4, 0.4, 0.4, 0.8],      # externes, sous vernis permanent
}
_TRANCHES_V = [15, 30, 50, 100, 150, 170, 250, 300, 500]
_AU_DELA_PAR_V = {"B1": 0.0025, "B2": 0.005, "B4": 0.00305}       # mm/V au-delà de 500 V


def epaisseur_cuivre_mm(oz: float) -> float:
    return oz * ONCE_UM / 1000.0


# --------------------------------------------------------------------------- pistes : courant et échauffement

def courant_admissible(section_mm2: float, dT: float) -> float:
    """Courant (A) d'une piste de section donnée pour un échauffement dT (K), IPC-2221B : I = 0,048 ΔT^0,44 A^0,725,
    A en mil². Courbe externe, prise pour toutes les couches (IPC-2152, voir l'en-tête)."""
    a_mil2 = section_mm2 / (MIL * MIL)
    return 0.048 * dT ** 0.44 * a_mil2 ** 0.725


def echauffement(courant_A: float, section_mm2: float) -> float:
    """Échauffement (K) d'une piste parcourue par courant_A : inverse de `courant_admissible`."""
    a_mil2 = section_mm2 / (MIL * MIL)
    return (courant_A / (0.048 * a_mil2 ** 0.725)) ** (1 / 0.44)


def largeur_piste(courant_A: float, dT: float, cuivre_oz: float) -> dict[str, Any]:
    """Largeur minimale (mm) d'une piste qui porte courant_A (RMS) avec un échauffement ≤ dT, sur cuivre_oz."""
    t = epaisseur_cuivre_mm(cuivre_oz)
    if courant_A <= 0:
        return {"largeur_mm": 0.0, "section_mm2": 0.0, "formule": "aucun courant"}
    a_mil2 = (courant_A / (0.048 * dT ** 0.44)) ** (1 / 0.725)
    s = a_mil2 * MIL * MIL
    return {"largeur_mm": s / t, "section_mm2": s, "epaisseur_mm": t,
            "formule": f"IPC-2221B ext. : A = (I / (0,048 ΔT^0,44))^(1/0,725) = {a_mil2:.1f} mil² ; w = A / t"}


def resistance_piste(longueur_mm: float, largeur_mm: float, cuivre_oz: float, temperature_C: float = 20.0) -> float:
    """Résistance (Ω) d'une piste, cuivre à la température donnée."""
    s = largeur_mm * epaisseur_cuivre_mm(cuivre_oz) * 1e-6
    rho = RHO_CU_20 * (1 + ALPHA_CU * (temperature_C - 20.0))
    return rho * longueur_mm * 1e-3 / s if s > 0 else math.inf


def fusion_onderdonk(section_mm2: float, duree_s: float, t_amb_C: float = 25.0) -> float:
    """Courant de fusion (A) d'un conducteur cuivre en duree_s (Onderdonk) : I = A √(log10(1 + (Tm − Ta)/(234 + Ta)) / (33 s)),
    A en circular mils. Sert à vérifier qu'une piste survit au temps de fusion du fusible en court-circuit."""
    a_cmil = section_mm2 / (math.pi / 4 * MIL * MIL)
    return a_cmil * math.sqrt(math.log10(1 + (1083 - t_amb_C) / (234 + t_amb_C)) / (33 * duree_s))


# --------------------------------------------------------------------------- isolement

def isolement(tension_V: float, emplacement: str = "B2") -> dict[str, Any]:
    """Isolement minimal (mm) entre deux conducteurs dont la différence de tension crête est tension_V."""
    col = _TABLE_6_1[emplacement]
    v = abs(tension_V)
    for borne, d in zip(_TRANCHES_V, col):
        if v <= borne:
            return {"isolement_mm": d, "norme": f"IPC-2221B tab. 6-1 {emplacement}, ≤ {borne} V"}
    return {"isolement_mm": col[-1] + _AU_DELA_PAR_V[emplacement] * (v - 500),
            "norme": f"IPC-2221B tab. 6-1 {emplacement}, > 500 V"}


# --------------------------------------------------------------------------- impédance

def _z01(u: float) -> float:
    f = 6 + (2 * math.pi - 6) * math.exp(-((30.666 / u) ** 0.7528))
    return ETA0 / (2 * math.pi) * math.log(f / u + math.sqrt(1 + 4 / (u * u)))


def _eps_e(u: float, er: float) -> float:
    a = 1 + math.log((u ** 4 + (u / 52) ** 2) / (u ** 4 + 0.432)) / 49 + math.log(1 + (u / 18.1) ** 3) / 18.7
    b = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053
    return (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u) ** (-a * b)


def impedance_microruban(w: float, h: float, t: float, er: float) -> dict[str, float]:
    """Microruban (piste externe au-dessus d'un plan), Hammerstad et Jensen 1980 avec correction d'épaisseur.
    w, h, t en mm. Rend Z0 (Ω) et εeff. Précision ≤ 1 % pour 0,01 ≤ w/h ≤ 100."""
    u = w / h
    if t > 0:
        th = t / h
        coth2 = (1 / math.tanh(math.sqrt(6.517 * u))) ** 2
        du1 = th / math.pi * math.log(1 + 4 * math.e / (th * coth2))
        dur = 0.5 * (1 + 1 / math.cosh(math.sqrt(max(er - 1, 0.0)))) * du1
    else:
        du1 = dur = 0.0
    u1, ur = u + du1, u + dur
    ee = _eps_e(ur, er)
    z0 = _z01(ur) / math.sqrt(ee)
    eeff = ee * (_z01(u1) / _z01(ur)) ** 2
    return {"z0_ohm": z0, "eps_eff": eeff}


def impedance_triplaque(w: float, b: float, t: float, er: float) -> dict[str, float]:
    """Ligne triplaque symétrique (piste interne entre deux plans séparés de b), IPC-2141A :
    Z0 = 60/√εr · ln(1,9 b / (0,8 w + t)), valable pour w/b < 0,35 et t/b < 0,25."""
    return {"z0_ohm": 60 / math.sqrt(er) * math.log(1.9 * b / (0.8 * w + t)), "eps_eff": er}


def impedance_differentielle(z0: float, s: float, h: float, structure: str = "microruban") -> float:
    """Impédance différentielle d'une paire couplée par la bordure, IPC-2141A : microruban
    Zd = 2 Z0 (1 − 0,48 e^(−0,96 s/h)) ; triplaque Zd = 2 Z0 (1 − 0,347 e^(−2,9 s/b))."""
    if structure == "microruban":
        return 2 * z0 * (1 - 0.48 * math.exp(-0.96 * s / h))
    return 2 * z0 * (1 - 0.347 * math.exp(-2.9 * s / h))


def largeur_pour_impedance(z_cible: float, h: float, t: float, er: float, structure: str = "microruban",
                           ecart_s: float | None = None) -> dict[str, Any]:
    """Largeur (mm) qui donne z_cible (dichotomie : Z décroît avec w). Si ecart_s est donné, z_cible est l'impédance
    DIFFÉRENTIELLE de la paire à l'écart s."""
    def z(w: float) -> float:
        z0 = (impedance_microruban(w, h, t, er) if structure == "microruban" else impedance_triplaque(w, h, t, er))["z0_ohm"]
        return impedance_differentielle(z0, ecart_s, h, structure) if ecart_s is not None else z0
    lo, hi = 0.01, 20 * h
    if not (z(hi) <= z_cible <= z(lo)):
        return {"largeur_mm": None, "raison": f"{z_cible:g} Ω hors d'atteinte ({z(hi):.1f}-{z(lo):.1f} Ω) sur h = {h} mm"}
    for _ in range(80):
        mid = math.sqrt(lo * hi)
        if z(mid) > z_cible:
            lo = mid
        else:
            hi = mid
    w = math.sqrt(lo * hi)
    return {"largeur_mm": w, "z_ohm": z(w), "structure": structure, "h_mm": h, "er": er, "ecart_mm": ecart_s}


def inductance_lineique_nH_mm(z0: float, eps_eff: float) -> float:
    """Inductance par unité de longueur d'une ligne au-dessus de son plan de retour : L' = Z0 √εeff / c (nH/mm)."""
    return z0 * math.sqrt(eps_eff) / C0 * 1e9 * 1e-3


def distance_max_decouplage(di_A: float, tr_s: float, dv_V: float, z0: float, eps_eff: float,
                            via_nH: float = 2 * 0.5) -> dict[str, Any]:
    """Distance maximale (mm) entre une broche d'alimentation et son condensateur de découplage : la chute
    L di/dt sur la liaison (piste + deux vias) doit rester sous dv_V au front tr_s. Rend aussi le budget d'inductance."""
    l_budget_nH = dv_V * tr_s / di_A * 1e9 if di_A > 0 else math.inf
    lp = inductance_lineique_nH_mm(z0, eps_eff)
    d = (l_budget_nH - via_nH) / lp / 2      # aller et retour : la boucle fait deux fois la distance
    return {"distance_max_mm": max(d, 0.0), "budget_nH": l_budget_nH, "L_lineique_nH_mm": lp,
            "formule": "d = (ΔV tr / ΔI − L_vias) / (2 L')"}


# Inductance série équivalente (ESL) typique des condensateurs céramiques multicouches selon le boîtier (nH) ;
# source : notes d'application Murata et Kemet (ordre de grandeur des familles X7R standard), à préciser par fiche.
ESL_BOITIER_NH = {"0201": 0.3, "0402": 0.4, "0603": 0.55, "0805": 0.7, "1206": 1.0, "1210": 1.1}


def distance_max_decouplage_esl(boitier: str, z0: float, eps_eff: float) -> dict[str, Any]:
    """Distance maximale (mm) broche → condensateur de découplage : l'inductance de la liaison ne doit pas dépasser
    l'ESL du condensateur lui-même (sinon le montage, et non le composant, fixe l'impédance haute fréquence : au-delà,
    doubler la distance double l'impédance de découplage). d = ESL / L'."""
    esl = ESL_BOITIER_NH.get(boitier, 0.7)
    lp = inductance_lineique_nH_mm(z0, eps_eff)
    return {"distance_max_mm": esl / lp, "esl_nH": esl, "L_lineique_nH_mm": lp, "formule": "d = ESL / L', L' = Z0 √εeff / c"}


# --------------------------------------------------------------------------- vias

def via_inductance_nH(longueur_mm: float, d_mm: float) -> float:
    """Inductance d'un via (Goldfarb et Pucel 1991, approx. usuelle) : L = 0,2 h (ln(4h/d) + 1) nH, h et d en mm."""
    return 0.2 * longueur_mm * (math.log(4 * longueur_mm / d_mm) + 1)


def via_courant(trou_mm: float, placage_um: float, dT: float) -> float:
    """Courant admissible (A) d'un via : son fût est une piste de section π (d + e) e (e : épaisseur de placage)."""
    e = placage_um / 1000.0
    return courant_admissible(math.pi * (trou_mm + e) * e, dT)


def nombre_vias(courant_A: float, trou_mm: float, placage_um: float, dT: float) -> int:
    return max(1, math.ceil(courant_A / via_courant(trou_mm, placage_um, dT)))


# --------------------------------------------------------------------------- empilement

def geometrie_couche(empilement: dict[str, Any], couche: int) -> dict[str, Any]:
    """Pour la couche de cuivre `couche` (0 = dessus), la structure de ligne et la hauteur au plan de référence le
    plus proche (on suppose les couches internes en plans pour les cartes ≥ 4 couches)."""
    n = empilement["couches"]
    d = empilement["dielectriques"]
    t = epaisseur_cuivre_mm(empilement["cuivre_oz"][couche])
    if couche in (0, n - 1):
        di = d[0] if couche == 0 else d[-1]
        return {"structure": "microruban", "h_mm": di["h_mm"], "er": di["er"], "t_mm": t}
    # couche interne entre deux diélectriques : triplaque (asymétrique ramenée à b = somme)
    b = d[couche - 1]["h_mm"] + d[couche]["h_mm"] + t
    er = (d[couche - 1]["er"] * d[couche - 1]["h_mm"] + d[couche]["er"] * d[couche]["h_mm"]) / (b - t)
    return {"structure": "triplaque", "h_mm": b, "er": er, "t_mm": t}
