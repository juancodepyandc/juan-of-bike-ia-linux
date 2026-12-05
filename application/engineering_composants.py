"""Modèles détaillés des composants achetés et finition des pièces fabriquées, pour le rendu d'un assemblage.

L'ingénierie (contacts, liaisons, contrôles, masses) travaille sur l'ENVELOPPE déclarée par la lecture : un moteur
est un cylindre, une batterie un pavé. Le rendu, lui, doit montrer l'objet réel : cloche ventilée et bobinage d'un
moteur sans balais, pales vrillées d'une hélice, pack souple d'une batterie avec ses fils et son connecteur. Ce module
construit, pour une CATÉGORIE de composant (déclarée par la lecture, champ `categorie`), un modèle paramétrique tiré
des proportions usuelles de la catégorie et mis à l'échelle de l'enveloppe déclarée : il tient TOUJOURS dans cette
enveloppe (aucun contrôle d'interférence n'est faussé) et porte plusieurs matières.

Aucune règle propre à un sujet : une catégorie est un type de composant du commerce (comme une bibliothèque de pièces
normalisées), ses proportions sont des définitions géométriques générales (rapport pas/diamètre d'une hélice,
répartition cloche/stator d'un moteur extérieur), valables à toute taille.
"""
from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np

from application.engineering_assembly import manifold, matrice_vers_3x4

# Matières de rendu (couleur sRGB 0-255, métallicité, rugosité). Valeurs génériques d'aspect, pas de propriétés
# mécaniques : celles-ci restent celles de la matière déclarée de la pièce (`engineering_standards.MATIERES`).
MATIERES_RENDU: dict[str, dict[str, Any]] = {
    "anodise_noir": {"nom": "aluminium anodisé noir", "couleur": (34, 34, 38), "metal": 0.85, "rugosite": 0.38},
    "anodise_couleur": {"nom": "aluminium anodisé", "couleur": (176, 38, 44), "metal": 0.85, "rugosite": 0.35},
    "aluminium": {"nom": "aluminium usiné", "couleur": (196, 198, 202), "metal": 1.0, "rugosite": 0.28},
    "acier": {"nom": "acier", "couleur": (168, 170, 174), "metal": 1.0, "rugosite": 0.25},
    "cuivre": {"nom": "fil de cuivre émaillé", "couleur": (178, 104, 48), "metal": 1.0, "rugosite": 0.32},
    "aimant": {"nom": "aimant néodyme", "couleur": (120, 122, 128), "metal": 1.0, "rugosite": 0.4},
    "plastique_noir": {"nom": "plastique noir", "couleur": (22, 22, 24), "metal": 0.0, "rugosite": 0.55},
    "plastique_gris": {"nom": "plastique gris", "couleur": (90, 92, 96), "metal": 0.0, "rugosite": 0.5},
    "composite_helice": {"nom": "polycarbonate chargé", "couleur": (24, 24, 27), "metal": 0.0, "rugosite": 0.35},
    "gaine_batterie": {"nom": "gaine thermorétractable", "couleur": (34, 62, 120), "metal": 0.0, "rugosite": 0.42},
    "etiquette": {"nom": "étiquette", "couleur": (225, 226, 228), "metal": 0.0, "rugosite": 0.5},
    "silicone_rouge": {"nom": "fil silicone rouge", "couleur": (178, 28, 30), "metal": 0.0, "rugosite": 0.6},
    "silicone_noir": {"nom": "fil silicone noir", "couleur": (18, 18, 18), "metal": 0.0, "rugosite": 0.6},
    "connecteur_jaune": {"nom": "connecteur nylon", "couleur": (232, 186, 36), "metal": 0.0, "rugosite": 0.45},
    "connecteur_blanc": {"nom": "connecteur JST", "couleur": (236, 234, 226), "metal": 0.0, "rugosite": 0.5},
    "pcb": {"nom": "circuit imprimé FR4", "couleur": (18, 82, 46), "metal": 0.0, "rugosite": 0.5},
    "puce": {"nom": "boîtier de circuit", "couleur": (26, 26, 28), "metal": 0.0, "rugosite": 0.4},
    "etain": {"nom": "étain", "couleur": (196, 196, 200), "metal": 1.0, "rugosite": 0.3},
    "caoutchouc": {"nom": "caoutchouc", "couleur": (30, 30, 30), "metal": 0.0, "rugosite": 0.8},
    "verre": {"nom": "verre optique traité", "couleur": (28, 38, 52), "metal": 0.0, "rugosite": 0.05},
    "plastique_blanc": {"nom": "plastique blanc", "couleur": (230, 230, 226), "metal": 0.0, "rugosite": 0.5},
}

Partie = tuple[Any, str]          # (solide local, clé de MATIERES_RENDU)


# --------------------------------------------------------------------------- primitives locales (repère z en haut)

def _cyl(r: float, z0: float, z1: float, r1: float | None = None, n: int = 0):
    m3 = manifold()
    h = max(z1 - z0, 1e-3)
    nseg = n or max(24, min(96, int(2 * math.pi * max(r, r1 or r) / 0.8)))
    return m3.Manifold.cylinder(h, float(r), float(r if r1 is None else r1), nseg, False).translate((0.0, 0.0, z0))


def _boite(sx: float, sy: float, sz: float, c=(0.0, 0.0, 0.0)):
    m3 = manifold()
    return m3.Manifold.cube([max(sx, 1e-3), max(sy, 1e-3), max(sz, 1e-3)], True).translate(tuple(float(v) for v in c))


def _boite_arrondie(sx: float, sy: float, sz: float, r: float, c=(0.0, 0.0, 0.0)):
    """Pavé aux arêtes verticales arrondies (rayon r), centré sur c."""
    m3 = manifold()
    r = max(0.0, min(r, 0.49 * min(sx, sy)))
    if r < 0.05:
        return _boite(sx, sy, sz, c)
    sec = m3.CrossSection.square([sx - 2 * r, sy - 2 * r], True).offset(r, m3.JoinType.Round, 2.0, 32)
    return m3.Manifold.extrude(sec, float(sz)).translate((float(c[0]), float(c[1]), float(c[2]) - sz / 2.0))


def _coussin(sx: float, sy: float, sz: float, r: float, c=(0.0, 0.0, 0.0)):
    """Pavé aux arêtes TOUTES arrondies (enveloppe convexe de 8 sphères) : pack souple, boîtier moulé."""
    m3 = manifold()
    r = max(0.05, min(r, 0.49 * min(sx, sy, sz)))
    pts = []
    s = m3.Manifold.sphere(r, 24)
    for ix in (-1, 1):
        for iy in (-1, 1):
            for iz in (-1, 1):
                pts.append(s.translate((ix * (sx / 2 - r), iy * (sy / 2 - r), iz * (sz / 2 - r))))
    return m3.Manifold.batch_hull(pts).translate(tuple(float(v) for v in c))


def _rot_z(s, deg: float):
    return s.rotate((0.0, 0.0, float(deg)))


# --------------------------------------------------------------------------- moteur sans balais à rotor extérieur

def moteur_brushless(dims: list[float]) -> list[Partie]:
    """Cloche tournante ventilée sur stator bobiné, embase de fixation, axe. Enveloppe : cylindre [diamètre, hauteur]."""
    d, h = dims[0], dims[-1]
    R = d / 2.0
    z0, z1 = -h / 2.0, h / 2.0
    h_axe = min(0.14 * h, 0.35 * d)                  # axe qui dépasse au-dessus de la cloche (porte l'hélice)
    h_embase = 0.13 * h
    h_jour = 0.07 * h                                # jour entre embase et cloche : on voit le bobinage
    zb = z0 + h_embase
    zc = zb + h_jour
    zt = z1 - h_axe
    parties: list[Partie] = []
    # embase en croix (quatre branches de fixation) sur un moyeu
    embase = _cyl(0.30 * R, z0, zb)
    for k in range(4):
        branche = _boite(0.92 * d, 0.16 * d, h_embase, (0.0, 0.0, z0 + h_embase / 2.0))
        embase = embase + (_rot_z(branche, 45.0 + 90.0 * k) ^ _cyl(0.47 * d, z0, zb))
    parties.append((embase, "anodise_noir"))
    # stator bobiné visible dans le jour
    parties.append((_cyl(0.80 * R, zb, zc + 0.3), "cuivre"))
    # cloche : jupe, bandeau d'aimants légèrement en retrait, toit chanfreiné ajouré
    m3 = manifold()
    chanfrein = min(0.10 * d, 0.25 * (zt - zc))
    profil = [(0.0, zc), (R, zc), (R, zt - chanfrein), (R - chanfrein, zt), (0.0, zt)]
    cloche = m3.Manifold.revolve(m3.CrossSection([[(x, z) for x, z in profil]]), 96).rotate((0.0, 0.0, 0.0))
    cloche = cloche - (_cyl(R + 1.0, zc + 0.18 * (zt - zc), zc + 0.24 * (zt - zc)) - _cyl(0.97 * R, zc, zt))
    events = []
    for k in range(6):
        fente = _boite(0.36 * R, 0.16 * R, 3.0 * chanfrein + 1.0, (0.55 * R, 0.0, zt))
        events.append(_rot_z(fente, 60.0 * k))
    cloche = cloche - m3.Manifold.batch_boolean(events, m3.OpType.Add)
    parties.append((cloche, "anodise_couleur"))
    # aimants visibles par les fentes, au fond de la cloche
    parties.append((_cyl(0.78 * R, zt - 3.0 * chanfrein, zt - 2.0 * chanfrein), "aimant"))
    # axe et écrou de serrage
    r_axe = max(0.75, 0.06 * d)
    parties.append((_cyl(r_axe, zc, z1), "acier"))
    parties.append((_cyl(2.2 * r_axe, zt, zt + 0.45 * h_axe, n=6), "aluminium"))
    return parties


# --------------------------------------------------------------------------- hélice

def _profil_naca(n: int, epaisseur_rel: float, cambrure: float = 0.04, p_c: float = 0.4) -> np.ndarray:
    """Profil NACA 4 chiffres (corde unité, bord d'attaque en x = 0) : contour fermé, extrados puis intrados."""
    beta = np.linspace(0.0, math.pi, n)
    x = 0.5 * (1 - np.cos(beta))                       # points resserrés aux bords d'attaque et de fuite
    yt = 5 * epaisseur_rel * (0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4)
    yc = np.where(x < p_c, cambrure / p_c ** 2 * (2 * p_c * x - x ** 2),
                  cambrure / (1 - p_c) ** 2 * ((1 - 2 * p_c) + 2 * p_c * x - x ** 2))
    dyc = np.where(x < p_c, 2 * cambrure / p_c ** 2 * (p_c - x), 2 * cambrure / (1 - p_c) ** 2 * (p_c - x))
    th = np.arctan(dyc)
    xu, yu = x - yt * np.sin(th), yc + yt * np.cos(th)
    xl, yl = x + yt * np.sin(th), yc - yt * np.cos(th)
    return np.concatenate([np.stack([xu[::-1], yu[::-1]], 1), np.stack([xl[1:-1], yl[1:-1]], 1)])


def rapport_pas_diametre(d: float) -> float:
    """Pas usuel rapporté au diamètre quand la désignation ne le donne pas : les petites hélices rapides (≤ 7 pouces)
    sont « carrées » (P/D ≈ 0,9), les grandes hélices lentes de multirotor sont à faible pas (P/D ≈ 0,45 vers 15
    pouces et au-delà) ; interpolation linéaire entre les deux."""
    pouces = d / 25.4
    if pouces <= 7.0:
        return 0.9
    if pouces >= 15.0:
        return 0.45
    return 0.9 - 0.45 * (pouces - 7.0) / 8.0


def pas_de_designation(reference: str, d: float) -> float | None:
    """Pas (mm) lu dans la désignation usuelle d'une hélice : « 5045 », « 5x4.5 », « 10x4.7 », « 1045 »… Retenu
    seulement si le diamètre qu'elle annonce concorde avec l'enveloppe (à ±60 %)."""
    import re
    t = str(reference or "").lower().replace(",", ".")
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)", t):
        d_in, p_in = float(m.group(1)), float(m.group(2))
        if 0.6 < d_in * 25.4 / d < 1.6:
            return p_in * 25.4
    for m in re.finditer(r"(?<!\d)(\d{2})(\d{2})(?!\d)", t):
        for d_in, p_in in ((int(m.group(1)) / 10.0, int(m.group(2)) / 10.0), (float(m.group(1)), int(m.group(2)) / 10.0)):
            if 0.6 < d_in * 25.4 / d < 1.6:
                return p_in * 25.4
    return None


def _loft_ferme(sections: np.ndarray):
    """Sections fermées de même nombre de points (stations × points × 3) → solide fermé, bouts bouchés."""
    m3 = manifold()
    ns, npt, _ = sections.shape
    sommets = sections.reshape(-1, 3)
    faces = []
    for i in range(ns - 1):
        for j in range(npt):
            a0, a1 = i * npt + j, i * npt + (j + 1) % npt
            b0, b1 = (i + 1) * npt + j, (i + 1) * npt + (j + 1) % npt
            faces += [[a0, b0, a1], [a1, b0, b1]]
    c0, c1 = len(sommets), len(sommets) + 1
    sommets = np.vstack([sommets, sections[0].mean(0), sections[-1].mean(0)])
    for j in range(npt):
        faces.append([c0, j, (j + 1) % npt])
        faces.append([c1, (ns - 1) * npt + (j + 1) % npt, (ns - 1) * npt + j])
    v = np.ascontiguousarray(sommets, dtype=np.float32)
    f = np.ascontiguousarray(np.asarray(faces), dtype=np.uint32)
    a, b, c = v[f[:, 0]].astype(float), v[f[:, 1]].astype(float), v[f[:, 2]].astype(float)
    if float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) < 0:
        f = np.ascontiguousarray(f[:, ::-1])
    return m3.Manifold(m3.Mesh(vert_properties=v, tri_verts=f))


def helice(dims: list[float], nombre_pales: int | None = None, pas: float | None = None,
           gauche: bool = False) -> list[Partie]:
    """Moyeu et pales vrillées au pas géométrique réel : à chaque rayon r la corde est calée à β = atan(P / 2πr),
    profil NACA cambré (extrados vers la poussée) qui s'amincit vers le bout, corde maximale vers 45 % du rayon,
    flèche arrière douce. `gauche` donne l'hélice de sens inverse (pales en miroir) : sur un multirotor, deux
    moteurs voisins tournent en sens opposés. Enveloppe : cylindre [diamètre, hauteur du moyeu]."""
    d, h = dims[0], dims[-1]
    R = d / 2.0
    pales = max(2, min(6, int(nombre_pales or (3 if d <= 7.2 * 25.4 else 2))))
    P = float(pas or rapport_pas_diametre(d) * d)
    r_moyeu = max(0.075 * d, 1.6)
    stations = np.linspace(0.85 * r_moyeu, R, 26)
    sections = []
    for r in stations:
        x = r / R
        corde = R * (0.10 + 0.16 * math.sin(math.pi * min(1.0, 1.05 * x)) ** 0.8)
        corde = max(corde * (0.92 * math.sqrt(max(0.0, 1.0 - x ** 8)) + 0.08 * (1.0 - x)), 0.035 * R)
        beta = math.atan(P / (2 * math.pi * max(r, 1e-3)))
        e_rel = 0.16 - 0.09 * x
        # la hauteur de l'enveloppe borne la projection axiale de la section : on réduit la corde, jamais le calage
        proj = corde * math.sin(beta) + e_rel * corde * math.cos(beta)
        if proj > 0.94 * h:
            corde *= 0.94 * h / proj
        prof = _profil_naca(22, e_rel)
        s_ = (prof[:, 0] - 0.35) * corde
        t_ = prof[:, 1] * corde
        tang = s_ * math.cos(beta) + t_ * math.sin(beta)
        axial = -s_ * math.sin(beta) + t_ * math.cos(beta)
        tang = (tang + 0.08 * R * x ** 2) * (-1.0 if gauche else 1.0)
        sections.append(np.stack([np.full_like(tang, r), tang, axial], 1))
    pale = _loft_ferme(np.stack(sections))
    r_alesage = min(0.45 * r_moyeu, 2.6)
    corps = _cyl(r_moyeu, -h / 2.0, h / 2.0)
    for k in range(pales):
        corps = corps + _rot_z(pale, 360.0 * k / pales)
    corps = (corps ^ _cyl(R, -h / 2.0, h / 2.0)) - _cyl(r_alesage, -h, h)
    # écrou d'hélice (écrou d'arbre à embase) posé sur le moyeu, dans l'enveloppe
    h_ecrou = 0.35 * h
    corps = corps - _cyl(r_moyeu * 1.05, h / 2.0 - h_ecrou, h)
    ecrou = _cyl(0.9 * r_moyeu, h / 2.0 - h_ecrou, h / 2.0 - 0.6 * h_ecrou, n=48) + \
        _cyl(0.62 * r_moyeu, h / 2.0 - 0.6 * h_ecrou, h / 2.0 - 0.1 * h_ecrou, n=6) + \
        _cyl(0.62 * r_moyeu, h / 2.0 - 0.1 * h_ecrou, h / 2.0, 0.45 * r_moyeu, n=6)
    return [(corps, "composite_helice"), (ecrou, "aluminium")]


# --------------------------------------------------------------------------- batterie au lithium-polymère

def batterie_lipo(dims: list[float]) -> list[Partie]:
    """Pack souple gainé (arêtes arrondies), étiquette, sortie des fils de puissance silicone et connecteur, prise
    d'équilibrage. Enveloppe : pavé [X, Y, Z], fils et connecteurs du côté +X, tous dans l'enveloppe."""
    x, y, z = dims[:3]
    sortie = min(0.20 * x, max(10.0, 1.4 * z))       # longueur réservée aux fils et au connecteur
    lx = x - sortie
    cx = -x / 2.0 + lx / 2.0
    r = min(0.22 * z, 0.18 * y, 4.0)
    e_et = min(0.4, 0.02 * z)                        # étiquette collée sur la gaine (dessus et dessous)
    parties: list[Partie] = [(_coussin(lx, y, z - 2 * e_et, r, (cx, 0.0, 0.0)), "gaine_batterie")]
    for sz in (-1, 1):
        etiquette = _boite_arrondie(0.5 * lx, y - 2 * r, e_et + 0.05, min(1.5, 0.1 * y),
                                    (cx, 0.0, sz * (z / 2.0 - e_et / 2.0 - 0.025)))
        parties.append((etiquette, "etiquette"))
    # fils de puissance (rouge, noir) : sortent de la face +X, filent vers le connecteur
    r_fil = max(0.6, min(0.09 * z, 0.07 * y, 2.6))
    x_pack = -x / 2.0 + lx
    x_conn = x / 2.0 - min(0.45 * sortie, 2.4 * z)
    for sy, mat in ((-1, "silicone_rouge"), (1, "silicone_noir")):
        fil = _cyl(r_fil, 0.0, x_conn - x_pack + 0.5).rotate((0.0, 90.0, 0.0)).translate((x_pack - 0.2, sy * 1.6 * r_fil, 0.0))
        parties.append((fil, mat))
    # connecteur de puissance (corps nylon et ses deux douilles)
    lc = x / 2.0 - x_conn
    hc = min(0.55 * z, 4.6 * r_fil)
    wc = min(0.8 * y, 8.0 * r_fil)
    corps = _boite_arrondie(lc, wc, hc, 0.25 * hc, (x_conn + lc / 2.0, 0.0, 0.0))
    parties.append((corps, "connecteur_jaune"))
    for sy in (-1, 1):
        parties.append((_cyl(0.32 * hc, 0.0, 0.3).rotate((0.0, 90.0, 0.0)).translate((x / 2.0 - 0.3, sy * 0.25 * wc, 0.0)),
                        "etain"))
    # prise d'équilibrage : petit boîtier blanc sur une nappe, au-dessus des fils de puissance
    hb = min(0.18 * z, 2.6)
    if z / 2.0 - hb > r_fil + 0.5:
        nappe = _boite(0.55 * sortie, min(0.35 * y, 6.0), 0.8, (x_pack + 0.275 * sortie, 0.0, z / 2.0 - 1.4 * hb))
        parties.append((nappe, "plastique_gris"))
        prise = _boite(0.22 * sortie, min(0.4 * y, 9.0), hb, (x_pack + 0.62 * sortie, 0.0, z / 2.0 - 0.55 * hb))
        parties.append((prise, "connecteur_blanc"))
    return parties


# --------------------------------------------------------------------------- cartes électroniques

def carte_electronique(dims: list[float]) -> list[Partie]:
    """Circuit imprimé (1,6 mm si l'enveloppe le permet), composants en relief dans l'enveloppe, plages étamées."""
    x, y, z = dims[:3]
    e = min(1.6, z)
    zb = -z / 2.0
    parties: list[Partie] = [(_boite_arrondie(x, y, e, min(2.0, 0.05 * min(x, y)), (0.0, 0.0, zb + e / 2.0)), "pcb")]
    libre = z - e
    if libre > 0.4:
        hp = min(libre, max(0.8, 0.12 * min(x, y)))
        cote = 0.32 * min(x, y)
        parties.append((_boite(cote, cote, hp, (0.0, 0.0, zb + e + hp / 2.0)), "puce"))
        for k, (fx, fy) in enumerate(((0.32, 0.28), (-0.30, -0.26), (0.30, -0.30), (-0.28, 0.30))):
            hk = min(libre, hp * (0.5 + 0.15 * k))
            parties.append((_boite(0.12 * x, 0.08 * y, hk, (fx * x, fy * y, zb + e + hk / 2.0)),
                            "puce" if k % 2 == 0 else "plastique_noir"))
        # rangée de connecteurs sur un bord
        hc = min(libre, max(1.0, 0.18 * min(x, y)))
        parties.append((_boite(0.5 * x, 0.08 * y, hc, (0.0, 0.42 * y, zb + e + hc / 2.0)), "plastique_noir"))
    # plages étamées le long de deux bords
    for s in (-1, 1):
        for i in range(6):
            parties.append((_boite(0.04 * x, 0.03 * y, 0.05, (-0.25 * x + i * 0.1 * x, s * 0.45 * y, zb + e + 0.02)), "etain"))
    return parties


# --------------------------------------------------------------------------- moteur pas à pas, servomoteur, roulement

def moteur_pas_a_pas(dims: list[float]) -> list[Partie]:
    """Corps carré à coins abattus entre deux flasques en aluminium, axe sur le dessus. Enveloppe : pavé [X, Y, Z]."""
    x, y, z = dims[:3]
    h_axe = min(0.2 * z, 0.5 * min(x, y))
    zc = z / 2.0 - h_axe
    hz = zc + z / 2.0
    m3 = manifold()
    c = 0.12 * min(x, y)
    oct_ = [(-x / 2 + c, -y / 2), (x / 2 - c, -y / 2), (x / 2, -y / 2 + c), (x / 2, y / 2 - c), (x / 2 - c, y / 2),
            (-x / 2 + c, y / 2), (-x / 2, y / 2 - c), (-x / 2, -y / 2 + c)]
    corps = m3.Manifold.extrude(m3.CrossSection([oct_]), float(hz)).translate((0.0, 0.0, -z / 2.0))
    flasque = 0.2 * hz
    bas = corps ^ _boite(x, y, flasque, (0.0, 0.0, -z / 2.0 + flasque / 2.0))
    haut = corps ^ _boite(x, y, flasque, (0.0, 0.0, zc - flasque / 2.0))
    milieu = corps ^ _boite(x * 0.98, y * 0.98, hz - 2 * flasque, (0.0, 0.0, -z / 2.0 + hz / 2.0))
    r_axe = max(1.0, 0.06 * min(x, y))
    return [(bas, "aluminium"), (haut, "aluminium"), (milieu, "plastique_noir"),
            (_cyl(0.26 * min(x, y), zc, zc + 0.12 * h_axe), "aluminium"), (_cyl(r_axe, zc, z / 2.0), "acier")]


def servomoteur(dims: list[float]) -> list[Partie]:
    """Boîtier, pattes de fixation en haut, sortie cannelée décentrée. Enveloppe : pavé [X, Y, Z] (pattes selon X)."""
    x, y, z = dims[:3]
    h_sortie = min(0.14 * z, 0.3 * y)
    zt = z / 2.0 - h_sortie
    patte = 0.12 * x
    corps = _boite_arrondie(x - 2 * patte, y, zt + z / 2.0, 0.08 * y, (0.0, 0.0, (zt - z / 2.0) / 2.0))
    pattes = _boite(x, y, 0.08 * z, (0.0, 0.0, zt - 0.28 * z))
    for s in (-1, 1):
        pattes = pattes - _cyl(0.22 * patte, -z, z).translate((s * (x / 2.0 - patte / 2.0), 0.0, 0.0))
    return [(corps, "plastique_noir"), (pattes, "plastique_noir"),
            (_cyl(0.22 * y, zt, zt + 0.4 * h_sortie).translate((0.22 * x, 0.0, 0.0)), "plastique_gris"),
            (_cyl(0.11 * y, zt, z / 2.0).translate((0.22 * x, 0.0, 0.0)), "aluminium")]


def roulement(dims: list[float]) -> list[Partie]:
    """Bague extérieure, bague intérieure, flasques d'étanchéité. Enveloppe : cylindre [D, B] (ou tube [D, d, B])."""
    D, B = dims[0], dims[-1]
    d = dims[1] if len(dims) == 3 else 0.4 * D
    e = 0.12 * (D - d)
    return [(_cyl(D / 2, -B / 2, B / 2) - _cyl(D / 2 - e, -B, B), "acier"),
            (_cyl(d / 2 + e, -B / 2, B / 2) - _cyl(d / 2, -B, B), "acier"),
            (_cyl(D / 2 - e, -B / 2 + 0.1, B / 2 - 0.1) - _cyl(d / 2 + e, -B, B), "caoutchouc")]


def camera(dims: list[float]) -> list[Partie]:
    """Caméra embarquée : boîtier moulé, objectif cylindrique strié vers l'avant (−Y, face avant du repère de
    conception), bague et verre. Enveloppe : pavé [X, Y, Z]."""
    x, y, z = dims[:3]
    l_corps = 0.62 * y
    yc = y / 2.0 - l_corps / 2.0                         # le boîtier occupe l'arrière, l'objectif sort vers −Y
    corps = _coussin(x, l_corps, z, 0.12 * min(x, z), (0.0, yc, 0.0))
    r_obj = 0.34 * min(x, z)
    y0, y1 = y / 2.0 - l_corps + 0.5, -y / 2.0
    longueur = y0 - y1
    objectif = _cyl(r_obj, 0.0, 0.8 * longueur, 0.92 * r_obj)
    stries = [_rot_z(_boite(0.5, 0.25, 0.5 * longueur, (r_obj, 0.0, 0.3 * longueur)), 15.0 * k) for k in range(24)]
    m3 = manifold()
    objectif = objectif - m3.Manifold.batch_boolean(stries, m3.OpType.Add)
    bague = _cyl(0.92 * r_obj, 0.8 * longueur, longueur) - _cyl(0.6 * r_obj, 0.8 * longueur - 1.0, longueur + 1.0)
    verre = _cyl(0.6 * r_obj, longueur - 0.6, longueur - 0.3)
    # axe local z → −Y, base de l'objectif contre le boîtier
    pose = lambda s_: s_.rotate((90.0, 0.0, 0.0)).translate((0.0, y0, 0.0))   # noqa: E731
    return [(corps, "plastique_noir"), (pose(objectif), "anodise_noir"), (pose(bague), "plastique_gris"),
            (pose(verre), "verre")]


def roue(dims: list[float]) -> list[Partie]:
    """Roue : pneu sculpté sur jante à rayons et moyeu. Enveloppe : cylindre [diamètre, largeur], axe de la pièce, ou
    tube [diamètre, alésage du moyeu, largeur] quand elle tourne sur un arbre."""
    d, h = dims[0], dims[-1]
    R = d / 2.0
    e_pneu = 0.22 * R
    m3 = manifold()
    pneu = _cyl(R, -0.46 * h, 0.46 * h) - _cyl(R - e_pneu, -h, h)
    n = max(16, int(2 * math.pi * R / 6.0))
    sculptures = [_rot_z(_boite(1.2, 0.35 * 2 * math.pi * R / n, 0.7 * h, (R, 0.0, 0.0)), 360.0 * k / n) for k in range(n)]
    pneu = (pneu - m3.Manifold.batch_boolean(sculptures, m3.OpType.Add)) + (_cyl(R - 0.6, -h / 2, h / 2) - _cyl(R - e_pneu, -h, h))
    jante = _cyl(R - e_pneu, -0.44 * h, 0.44 * h) - _cyl(R - e_pneu - 0.08 * R, -h, h)
    moyeu = _cyl(0.22 * R, -h / 2, h / 2)
    rayons = [_rot_z(_boite(0.62 * R, 0.10 * R, 0.4 * h, (0.5 * R, 0.0, 0.0)), 72.0 * k) for k in range(5)]
    jante = m3.Manifold.batch_boolean([jante, moyeu, *rayons], m3.OpType.Add)
    if len(dims) == 3:                                   # tube [diamètre, alésage du moyeu, largeur] : roue sur arbre
        jante = jante - _cyl(dims[1] / 2.0, -h, h)
    return [(pneu, "caoutchouc"), (jante, "aluminium")]


# --------------------------------------------------------------------------- organes de commande et capteurs

def joystick(dims: list[float]) -> list[Partie]:
    """Manche à deux axes (cardan) : boîtier carré sur circuit, dôme de protection, levier et capuchon strié.
    Enveloppe : pavé [X, Y, Z], levier vers +Z."""
    x, y, z = dims[:3]
    w = min(x, y)
    h_boit = 0.38 * z
    zb = -z / 2.0
    m3 = manifold()
    parties: list[Partie] = [(_boite_arrondie(x, y, min(1.6, 0.1 * z), 0.06 * w, (0.0, 0.0, zb + 0.05 * z)), "pcb")]
    zb1 = zb + min(1.6, 0.1 * z)
    boitier = _boite_arrondie(0.86 * x, 0.86 * y, h_boit, 0.08 * w, (0.0, 0.0, zb1 + h_boit / 2.0))
    parties.append((boitier, "plastique_noir"))
    zt = zb1 + h_boit
    r_dome = 0.36 * w
    dome = m3.Manifold.sphere(r_dome, 64).translate((0.0, 0.0, zt - 0.35 * r_dome)) ^ _cyl(r_dome + 1, zt, zt + r_dome)
    parties.append((dome, "plastique_gris"))
    h_cap = min(0.22 * z, 0.3 * w)
    r_lev = max(0.8, 0.07 * w)
    parties.append((_cyl(r_lev, zt, z / 2.0 - h_cap), "acier"))
    r_cap = 0.24 * w
    cap = _cyl(r_cap, z / 2.0 - h_cap, z / 2.0 - 0.15 * h_cap, 0.9 * r_cap)
    cap = cap + (m3.Manifold.sphere(0.9 * r_cap, 48).scale((1.0, 1.0, 0.18 * h_cap / (0.9 * r_cap)))
                 .translate((0.0, 0.0, z / 2.0 - 0.15 * h_cap)) ^ _cyl(r_cap, z / 2.0 - 0.15 * h_cap, z / 2.0))
    stries = [_rot_z(_boite(0.08 * r_cap, 0.4, h_cap, (r_cap, 0.0, z / 2.0 - h_cap / 2.0)), 360.0 * k / 20)
              for k in range(20)]
    parties.append((cap - m3.Manifold.batch_boolean(stries, m3.OpType.Add), "caoutchouc"))
    return parties


def antenne(dims: list[float]) -> list[Partie]:
    """Antenne fouet articulée : embase SMA hexagonale, rotule, tige gainée à embout arrondi. Enveloppe : cylindre
    [diamètre, longueur], tige selon l'axe."""
    d, h = dims[0], dims[-1]
    R = d / 2.0
    z0 = -h / 2.0
    h_emb = min(0.12 * h, 2.5 * d)
    parties: list[Partie] = [(_cyl(R, z0, z0 + 0.45 * h_emb, n=6), "aluminium"),
                             (_cyl(0.8 * R, z0 + 0.45 * h_emb, z0 + h_emb), "plastique_noir")]
    m3 = manifold()
    r_tige = 0.42 * R
    parties.append((m3.Manifold.sphere(0.62 * R, 32).translate((0.0, 0.0, z0 + h_emb + 0.5 * R)), "plastique_noir"))
    parties.append((_cyl(r_tige, z0 + h_emb + 0.5 * R, h / 2.0 - r_tige, 0.75 * r_tige), "caoutchouc"))
    parties.append((m3.Manifold.sphere(0.75 * r_tige, 24).translate((0.0, 0.0, h / 2.0 - r_tige)), "caoutchouc"))
    return parties


def ecran(dims: list[float]) -> list[Partie]:
    """Afficheur : cadre noir, dalle de verre en retrait, zone active sombre, nappe et circuit au dos.
    Enveloppe : pavé [X, Y, Z], face d'affichage vers +Z."""
    x, y, z = dims[:3]
    e_cad = 0.55 * z
    zb = -z / 2.0
    parties: list[Partie] = [(_boite_arrondie(x, y, 0.3 * z, 0.03 * min(x, y), (0.0, 0.0, zb + 0.15 * z)), "pcb")]
    cadre = _boite_arrondie(0.98 * x, 0.94 * y, e_cad, 0.04 * min(x, y), (0.0, 0.0, z / 2.0 - e_cad / 2.0))
    fenetre = _boite_arrondie(0.9 * x, 0.82 * y, e_cad, 0.02 * min(x, y), (0.0, 0.0, z / 2.0))
    parties.append((cadre - fenetre, "plastique_noir"))
    parties.append((_boite(0.9 * x, 0.82 * y, 0.1, (0.0, 0.0, z / 2.0 - 0.25 * e_cad)), "verre"))
    parties.append((_boite(0.86 * x, 0.74 * y, 0.08, (0.0, 0.02 * y, z / 2.0 - 0.3 * e_cad)), "puce"))
    parties.append((_boite(0.3 * x, 0.08 * y, 0.15 * z, (0.0, -0.5 * y + 0.04 * y, zb + 0.38 * z)), "cuivre"))
    return parties


def interrupteur(dims: list[float]) -> list[Partie]:
    """Interrupteur à levier : corps, canon fileté, écrou, levier incliné. Enveloppe : pavé [X, Y, Z], levier vers +Z."""
    x, y, z = dims[:3]
    w = min(x, y)
    zb = -z / 2.0
    h_corps = 0.45 * z
    parties: list[Partie] = [(_boite(x, y, h_corps, (0.0, 0.0, zb + h_corps / 2.0)), "plastique_noir")]
    zc = zb + h_corps
    h_canon = 0.18 * z
    parties.append((_cyl(0.32 * w, zc, zc + h_canon), "aluminium"))
    parties.append((_cyl(0.45 * w, zc, zc + 0.4 * h_canon, n=6), "aluminium"))
    longueur = z / 2.0 - zc - h_canon
    levier = _cyl(0.1 * w, 0.0, longueur / math.cos(math.radians(14)), 0.14 * w).rotate((14.0, 0.0, 0.0))
    parties.append((levier.translate((0.0, 0.0, zc + h_canon)) ^ _boite(x, y, z), "acier"))
    for k in (-1, 0, 1):
        parties.append((_boite(0.12 * x, 0.06 * y, 0.04 * z, (k * 0.3 * x, 0.0, zb + 0.02 * z)), "etain"))
    return parties


def bouton_poussoir(dims: list[float]) -> list[Partie]:
    """Bouton poussoir : embase carrée, collerette, capuchon bombé. Enveloppe : cylindre [diamètre, hauteur]."""
    d, h = dims[0], dims[-1]
    R = d / 2.0
    m3 = manifold()
    z0 = -h / 2.0
    parties: list[Partie] = [(_cyl(R, z0, z0 + 0.35 * h), "plastique_noir"),
                             (_cyl(0.9 * R, z0 + 0.35 * h, z0 + 0.45 * h), "aluminium")]
    capuchon = _cyl(0.78 * R, z0 + 0.45 * h, h / 2.0 - 0.12 * h)
    bombe = m3.Manifold.sphere(0.78 * R, 48).scale((1.0, 1.0, 0.12 * h / (0.78 * R))).translate((0.0, 0.0, h / 2.0 - 0.12 * h))
    parties.append((capuchon + (bombe ^ _cyl(R, h / 2.0 - 0.12 * h, h / 2.0)), "anodise_couleur"))
    return parties


def capteur_ultrason(dims: list[float]) -> list[Partie]:
    """Télémètre à ultrasons : circuit, deux transducteurs cylindriques grillagés vers l'avant (−Y), quartz.
    Enveloppe : pavé [X, Y, Z] (Y = profondeur)."""
    x, y, z = dims[:3]
    e = min(1.6, 0.12 * y)
    y_pcb = y / 2.0 - e / 2.0
    parties: list[Partie] = [(_boite(x, e, z, (0.0, y_pcb, 0.0)), "pcb")]
    r = min(0.23 * x, 0.46 * z)
    longueur = y - e
    m3 = manifold()
    for s in (-1, 1):
        corps = _cyl(r, 0.0, longueur).rotate((90.0, 0.0, 0.0)).translate((s * 0.27 * x, y / 2.0 - e, 0.0))
        parties.append((corps, "aluminium"))
        grille = _cyl(0.82 * r, 0.0, 0.3).rotate((90.0, 0.0, 0.0)).translate((s * 0.27 * x, -y / 2.0 + 0.3, 0.0))
        trous = [_cyl(0.06 * r, -1.0, 1.0).rotate((90.0, 0.0, 0.0)).translate((s * 0.27 * x + i * 0.2 * r,
                 -y / 2.0, j * 0.2 * r)) for i in range(-3, 4) for j in range(-3, 4) if i * i + j * j <= 9]
        parties.append((grille - m3.Manifold.batch_boolean(trous, m3.OpType.Add), "plastique_noir"))
    parties.append((_boite_arrondie(0.12 * x, 0.25 * longueur, 0.18 * z, 0.05 * z,
                                    (0.0, y / 2.0 - e - 0.125 * longueur, 0.25 * z)), "aluminium"))
    return parties


def motoreducteur(dims: list[float]) -> list[Partie]:
    """Motoréducteur à courant continu : moteur cylindrique à flasque, carter de réduction, sortie à méplat.
    Enveloppe : pavé [X, Y, Z], moteur selon −X, sortie selon +Y sur le carter."""
    x, y, z = dims[:3]
    l_moteur = 0.5 * x
    r_m = 0.45 * min(y, z)
    moteur = _cyl(r_m, 0.0, l_moteur).rotate((0.0, -90.0, 0.0)).translate((-x / 2.0 + l_moteur, 0.0, 0.0))
    flasque = _cyl(0.7 * r_m, 0.0, 0.06 * l_moteur).rotate((0.0, -90.0, 0.0)).translate((-x / 2.0 + 0.06 * l_moteur, 0.0, 0.0))
    l_carter = x - l_moteur
    h_sortie = min(0.25 * y, 0.4 * l_carter)
    carter = _boite_arrondie(l_carter, y - h_sortie, z, 0.12 * min(l_carter, z), (x / 2.0 - l_carter / 2.0, -h_sortie / 2.0, 0.0))
    xs = x / 2.0 - 0.35 * l_carter
    sortie = _cyl(0.12 * min(l_carter, z), 0.0, h_sortie).rotate((-90.0, 0.0, 0.0)).translate((xs, y / 2.0 - h_sortie, 0.0))
    meplat = _boite(1.0 * min(l_carter, z), h_sortie + 1, 0.12 * min(l_carter, z), (xs, y / 2.0 - h_sortie / 2.0,
                    0.12 * min(l_carter, z) * 0.9))
    return [(moteur, "acier"), (flasque, "plastique_noir"), (carter, "connecteur_jaune"), (sortie - meplat, "plastique_blanc")]


# --------------------------------------------------------------------------- registre

CATEGORIES: dict[str, tuple[tuple[str, ...], Callable[[list[float]], list[Partie]]]] = {
    # catégorie : (formes d'enveloppe admises, constructeur)
    "moteur_brushless": (("cylindre",), moteur_brushless),
    "helice": (("cylindre",), helice),
    "batterie_lipo": (("bloc",), batterie_lipo),
    "carte_electronique": (("bloc",), carte_electronique),
    "moteur_pas_a_pas": (("bloc",), moteur_pas_a_pas),
    "servomoteur": (("bloc",), servomoteur),
    "roulement": (("cylindre", "tube"), roulement),
    "camera": (("bloc",), camera),
    "roue": (("cylindre", "tube"), roue),
    "joystick": (("bloc",), joystick),
    "antenne": (("cylindre",), antenne),
    "ecran": (("bloc",), ecran),
    "interrupteur": (("bloc",), interrupteur),
    "bouton_poussoir": (("cylindre",), bouton_poussoir),
    "capteur_ultrason": (("bloc",), capteur_ultrason),
    "motoreducteur": (("bloc",), motoreducteur),
}
# Composants qui entraînent un composant monté sur leur arbre
MOTEURS = {"moteur_brushless", "moteur_pas_a_pas", "servomoteur"}
# Composants qui se montent sur l'arbre d'un autre composant acheté (écrou d'arbre du fabricant), jamais dans ses trous
SUR_ARBRE = {"helice"}
# Composants qui tournent librement autour de leur axe : leur enveloppe d'ingénierie (cylindre [diamètre, hauteur])
# est le VOLUME BALAYÉ par la rotation, qui doit rester libre de toute autre pièce, jeu compris.
TOURNANTES = {"helice"}
# Composants du commerce qui tournent sur un arbre (liaison pivot avec la pièce qui les porte), et l'arrêt axial qui
# les retient en bout d'arbre : une roue par un écrou autofreiné (ISO 10511) sur rondelle, la bague intérieure d'un
# roulement par un anneau élastique (DIN 471). Une pièce fabriquée qui tourne sur un arbre est arrêtée par une
# goupille transversale (ISO 2338).
SUR_AXE = {"roue": "ecrou", "roulement": "circlip"}


def arbre_de_rotation(categorie: str | None, forme: str, dims: list[float]) -> tuple[float, str]:
    """Diamètre nominal de l'arbre sur lequel tourne une pièce, et la règle qui le donne.

    Roulement : son alésage (déclaré en tube, sinon l'alésage normalisé ISO 15 le plus proche de 0,4 × D). Roue ou pièce
    fabriquée : le plus petit diamètre de filetage ISO qui atteint 5 % du diamètre extérieur (règle de proportion des
    essieux de modèles réduits et de chariots, au moins M3), plafonné à 20 % pour garder un moyeu autour."""
    from application import engineering_standards as normes
    D = float(dims[0])
    if categorie == "roulement":
        if forme == "tube" and len(dims) == 3:
            return float(dims[1]), "alésage déclaré du roulement"
        d = min((x for x in normes.ALESAGES_ROULEMENTS if x <= 0.5 * D), key=lambda x: abs(x - 0.4 * D),
                default=normes.ALESAGES_ROULEMENTS[0])
        return d, f"alésage normalisé ISO 15 le plus proche de 0,4 × D ({0.4 * D:.1f} mm)"
    serie = sorted(normes.ISO10511)
    cible = max(3.0, 0.05 * D)
    d = next((x for x in serie if x >= cible - 1e-9), serie[-1])
    d = max([x for x in serie if x <= max(serie[0], 0.2 * D)] or [serie[0]]) if d > 0.2 * D else d
    return d, f"plus petit filetage ISO ≥ 5 % du diamètre ({cible:.1f} mm), au plus 20 % pour garder un moyeu"


# Diamètres d'hélice du commerce (pouces), du micro-drone au gros multirotor
DIAMETRES_HELICE_POUCES = (2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0,
                           17.0, 18.0, 20.0, 22.0, 24.0, 26.0, 28.0, 30.0)


def jeu_rotor(diametre: float) -> float:
    """Jeu radial minimal autour d'un volume balayé. Règle de conception (pas une norme) : un dixième du rayon,
    pour la flexion des pales en charge, le battement et la tolérance de montage ; au moins 3 mm."""
    return max(3.0, 0.05 * float(diametre))


def diametres_commerce(categorie: str) -> list[float]:
    """Diamètres du commerce (mm) d'une catégorie tournante, croissants ; vide si la catégorie n'en a pas."""
    return [p * 25.4 for p in DIAMETRES_HELICE_POUCES] if categorie == "helice" else []
def taille_imposee(categorie: str, demande: str = "", *textes: Any) -> str | None:
    """Taille chiffrée qui fixe le diamètre d'une pièce tournante, lue dans la demande ou dans la lecture du modèle
    (nom, référence, fonction de la pièce) : désignation usuelle (« 5045 », « 5x4.5 »), Ø ou nombre suivi d'une
    unité (« 5 pouces », « 127 mm », « 10" »). Les cotes de l'enveloppe ne comptent pas : le modèle les donne
    toujours. Rend le texte trouvé, ou None quand aucune taille n'est fixée."""
    import re
    import unicodedata
    if categorie not in TOURNANTES:
        return None
    taille = re.compile(r"(\d+(?:[.,]\d+)?\s*[x×*]\s*\d+(?:[.,]\d+)?|(?<!\d)\d{4}(?!\d)|(?<![a-z])o\s*\d+(?:[.,]\d+)?"
                        r"|\d+(?:[.,]\d+)?\s*(?:pouces?|po\b|inch(?:es)?|in\b|\"|''|mm\b|cm\b))")

    def plat(t: Any) -> str:
        return unicodedata.normalize("NFKD", str(t or "").lower().replace("ø", "o").replace("×", "x")).encode("ascii", "ignore").decode()

    for t in textes:
        m = taille.search(plat(t))
        if m:
            return m.group(0).strip()
    mots = next((m for c, m in _VOCABULAIRE if c == categorie), (categorie,))
    d = plat(demande)
    for m in re.finditer(r"\b(?:%s)s?\b" % "|".join(map(re.escape, mots)), d):
        fenetre = re.split(r"[,;]| et | avec | puis ", d[m.end():m.end() + 48])[0]
        t = taille.search(fenetre)
        if t:
            return t.group(0).strip()
    return None


def diametres_de_taille(taille: str) -> list[float]:
    """Diamètres (mm) que peut annoncer une taille écrite : « 5x4.5 » → 5 pouces, « 5045 » → 5 pouces (ou 50 pour
    « 1045 » lu 10 pouces), « 5 pouces », « 10" », « 127 mm », « 12,7 cm », « o127 » (Ø en mm)."""
    import re
    t = str(taille or "").lower().replace(",", ".").replace("×", "x").strip()
    m = re.match(r"(\d+(?:\.\d+)?)\s*[x*]", t)
    if m:
        return [float(m.group(1)) * 25.4]
    m = re.fullmatch(r"(\d{2})(\d{2})", t)
    if m:
        return [x * 25.4 for x in (int(m.group(1)) / 10.0, float(m.group(1))) if x <= 30.0]
    m = re.match(r"(?:o\s*)?(\d+(?:\.\d+)?)\s*(pouces?|po|inch(?:es)?|in|\"|''|mm|cm)?", t)
    if not m:
        return []
    v, u = float(m.group(1)), m.group(2) or "mm"
    return [v * (10.0 if u == "cm" else 1.0 if u == "mm" else 25.4)]


SYNONYMES_CATEGORIES = {
    "moteur_sans_balais": "moteur_brushless", "brushless": "moteur_brushless", "moteur_bldc": "moteur_brushless",
    "propeller": "helice", "helices": "helice", "batterie": "batterie_lipo", "lipo": "batterie_lipo",
    "accumulateur": "batterie_lipo", "carte": "carte_electronique", "pcb": "carte_electronique",
    "controleur_de_vol": "carte_electronique", "controleur": "carte_electronique", "esc": "carte_electronique",
    "nema": "moteur_pas_a_pas", "stepper": "moteur_pas_a_pas", "servo": "servomoteur", "roulement_a_billes": "roulement",
    "camera_fpv": "camera", "objectif": "camera", "webcam": "camera", "pneu": "roue", "wheel": "roue",
    "manche": "joystick", "gimbal": "joystick", "stick": "joystick", "antenna": "antenne", "afficheur": "ecran",
    "display": "ecran", "lcd": "ecran", "oled": "ecran", "inverseur": "interrupteur", "switch": "interrupteur",
    "bouton": "bouton_poussoir", "poussoir": "bouton_poussoir", "ultrason": "capteur_ultrason",
    "sonar": "capteur_ultrason", "telemetre": "capteur_ultrason", "moteur_reducteur": "motoreducteur",
    "gearmotor": "motoreducteur", "moteur_cc": "motoreducteur",
}


def resoudre_categorie(valeur: Any, forme: str) -> str | None:
    """Catégorie connue et compatible avec la forme d'enveloppe, sinon None (rendu d'enveloppe adoucie)."""
    if not isinstance(valeur, str) or not valeur.strip():
        return None
    import re
    import unicodedata
    t = unicodedata.normalize("NFKD", valeur.lower()).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-z0-9]+", "_", t).strip("_")
    t = SYNONYMES_CATEGORIES.get(t, t)
    if t in CATEGORIES and forme in CATEGORIES[t][0]:
        return t
    return None


# Vocabulaire technique des catégories, lu dans le nom, la référence puis la fonction d'un composant acheté quand la
# lecture n'a pas rempli `categorie`. L'hélice passe avant le moteur qui la porte ; « support moteur » n'est jamais
# un moteur (ce mot désigne une pièce qui le porte).
_VOCABULAIRE = (("helice", ("helice", "propeller", "prop")),
                ("motoreducteur", ("motoreducteur", "reducteur", "gearmotor")),
                ("joystick", ("joystick", "manche", "gimbal", "stick")),
                ("antenne", ("antenne", "antenna")),
                ("ecran", ("ecran", "afficheur", "display", "lcd", "oled")),
                ("capteur_ultrason", ("ultrason", "ultrasons", "sonar", "telemetre")),
                ("interrupteur", ("interrupteur", "inverseur", "switch")),
                ("bouton_poussoir", ("bouton", "poussoir")),
                ("servomoteur", ("servo", "servomoteur")),
                ("moteur_pas_a_pas", ("pas a pas", "stepper", "nema")),
                ("moteur_brushless", ("brushless", "sans balais", "bldc", "outrunner", "moteur")),
                ("batterie_lipo", ("lipo", "batterie", "battery", "accu", "accumulateur")),
                ("carte_electronique", ("carte", "controleur", "esc", "pcb", "variateur", "recepteur", "flight")),
                ("roulement", ("roulement", "bearing")),
                ("camera", ("camera", "objectif", "webcam")),
                ("roue", ("roue", "pneu", "wheel")))


def deduire_categorie(forme: str, *textes: Any) -> str | None:
    """Catégorie d'un composant acheté par son vocabulaire (premier texte qui en contient un), compatible avec sa forme."""
    import re
    import unicodedata
    for texte in textes:
        t = unicodedata.normalize("NFKD", str(texte or "").lower()).encode("ascii", "ignore").decode()
        t = " " + re.sub(r"[^a-z0-9]+", " ", t) + " "
        if " support " in t or " platine " in t:
            continue
        for cat, mots in _VOCABULAIRE:
            if any(f" {m} " in t for m in mots) and forme in CATEGORIES[cat][0]:
                return cat
    return None


def options_de_rendu(p) -> dict[str, Any]:
    """Paramètres réels d'un composant lus sur la pièce : pas et nombre de pales d'une hélice, sens de rotation."""
    par = getattr(p, "parametres", None) or {}
    if p.categorie != "helice":
        return {}
    pas = par.get("pas_mm") or pas_de_designation(p.reference, float(p.dims[0]))
    pales = par.get("nombre_pales")
    # une hélice sur deux d'une couronne tourne en sens inverse (couples de réaction annulés)
    return {"pas": pas, "nombre_pales": int(pales) if pales else None, "gauche": bool((p.instance or 0) % 2)}


# Entraxes normalisés (mm) des motifs de fixation des composants du commerce.
_ENTRAXES_BRUSHLESS = (9.0, 12.0, 16.0, 19.0, 25.0, 30.0, 35.0)     # embases en carré (moteurs 11xx à 5xxx)
_ENTRAXES_NEMA = ((20.0, 16.0, 2.0), (28.0, 23.0, 2.5), (35.0, 26.0, 3.0), (42.3, 31.0, 3.0), (56.4, 47.14, 5.0),
                  (86.0, 69.6, 6.0))                                  # (côté, entraxe, vis) NEMA 8 à 34


def motif_fixation_usuel(categorie: str | None, forme: str, dims: list[float]) -> tuple[dict[str, Any], str] | None:
    """Motif de fixation d'un composant de catalogue dont la lecture n'a pas déclaré les trous : celui de la série
    normalisée la plus proche de son enveloppe. Rend (trous_existants, règle) ou None si la catégorie n'en a pas."""
    if categorie == "moteur_brushless" and forme == "cylindre":
        d = float(dims[0])
        e = min(_ENTRAXES_BRUSHLESS, key=lambda x: abs(x - 0.56 * d))
        vis = "M2" if e <= 12.0 else ("M3" if d <= 50.0 else "M4")
        prof = 2.5 if vis == "M2" else (4.0 if vis == "M3" else 6.0)
        return ({"vis": vis, "entraxe_mm": [e, e], "nombre": 4, "profondeur_mm": min(prof, 0.18 * float(dims[-1]) + 1.0),
                 "degagement_central_mm": round(0.25 * d, 1)},
                f"embase en carré {e:g}×{e:g} mm {vis} : entraxe normalisé le plus proche de 0,56 × Ø cloche "
                f"({d:g} mm), dégagement central 0,25 × Ø pour le bout d'arbre et son circlip")
    if categorie == "moteur_pas_a_pas" and forme == "bloc":
        t = sorted(float(x) for x in dims[:3])
        cote = 0.5 * (t[1] + t[2]) if abs(t[1] - t[2]) < abs(t[0] - t[1]) else 0.5 * (t[0] + t[1])
        c, e, v = min(_ENTRAXES_NEMA, key=lambda n: abs(n[0] - cote))
        return ({"vis": f"M{v:g}", "entraxe_mm": [e, e], "nombre": 4, "profondeur_mm": round(1.2 * v + 1.0, 1),
                 "degagement_central_mm": round(0.53 * c, 1)},
                f"face NEMA de côté {c:g} mm (la plus proche de {cote:g} mm) : 4 trous M{v:g} à {e:g} mm, centrage "
                f"Ø{0.53 * c:.1f} mm")
    return None


def _vers_axe(axe: str) -> np.ndarray:
    """Rotation qui amène l'axe local z sur l'axe déclaré de la pièce (cylindres d'axe x ou y)."""
    R = np.eye(4)
    if axe == "x":
        R[:3, :3] = [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]
    elif axe == "y":
        R[:3, :3] = [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
    return R


def parties_de_rendu(p) -> list[Partie] | None:
    """Parties détaillées d'une pièce, posées dans le repère monde, ou None (rendu de son solide d'ingénierie)."""
    cat = getattr(p, "categorie", None)
    if not cat or cat not in CATEGORIES:
        return None
    try:
        locales = CATEGORIES[cat][1](list(p.dims), **options_de_rendu(p))
    except Exception:  # noqa: BLE001 — un modèle de rendu raté ne bloque jamais l'assemblage : enveloppe rendue
        return None
    M = p.repere() @ (_vers_axe(p.axe) if p.forme in ("cylindre", "tube") else np.eye(4))
    sortie = []
    for solide, mat in locales:
        if solide is None or solide.is_empty():
            continue
        sortie.append((solide.transform(matrice_vers_3x4(M)), mat))
    return sortie or None


def materiau_gltf(cle: str) -> dict[str, Any]:
    from application import engineering_standards as normes
    m = MATIERES_RENDU[cle]
    return {"name": m["nom"], "pbrMetallicRoughness": {"baseColorFactor": [*normes.lineaire(m["couleur"]), 1.0],
                                                       "metallicFactor": float(m["metal"]),
                                                       "roughnessFactor": float(m["rugosite"])},
            "doubleSided": False}
