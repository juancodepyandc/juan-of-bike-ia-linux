"""Mise en volume d'un robot articulé depuis son dossier de conception (couche d'ingénieur, §1.56).

Le dossier calculé (`engineering_conception.concevoir_projet`) fixe déjà tout ce qui fait la machine : géométrie des
pattes retenue par le dimensionnement (hauteur, longueur de segment, genou fléchi au repos, écart des hanches, pied),
actionneurs choisis articulation par articulation avec leur enveloppe du catalogue, tubes dimensionnés en flexion,
longueurs des segments de bras, batterie, cartes, capteurs. Ce module les met en volume SANS redeviner une seule cote :

- chaîne de chaque patte : actionneurs aux articulations du calcul, flasques boulonnées sur leurs faces, tubes du
  diamètre et de la paroi dimensionnés ; le moteur de tangage de cheville d'un bipède est remonté sur le tibia et
  attaque le pied par une biellette de même rayon aux deux bouts (rapport 1:1 : le couple dimensionné reste valable,
  la masse distale baisse) ;
- bras série et pinces aux longueurs et actionneurs du calcul ;
- corps : enveloppe dont l'intérieur loge la batterie et les cartes (rangement en étagères vérifié), têtes et capteurs ;
  pour un bipède, hauteurs d'épaule, de menton et d'œil tirées des mêmes tables anthropométriques (Winter) que le
  dimensionnement des jambes.

Puis il VÉRIFIE la machine construite, comme un ingénieur relit sa maquette : aucune interpénétration entre corps
distincts (booléens exacts OpenCascade), débattements réels du genou et de la hanche balayés pas à pas jusqu'aux
angles du calcul (marche, montée de marche), pieds au sol, centre de gravité (masses du catalogue + volumes × masse
volumique) dans le polygone d'appui avec sa marge, hauteur totale égale à celle du cahier, masse de structure mesurée
comparée à l'estimation du dimensionnement.

Sorties : STEP AP214 nommé et coloré (B-rep exacts), STL, 3MF, OBJ, glTF binaire, USD, rendus f3d, rapport JSON.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

# Main : longueur 0,108 H (Winter), largeur 0,051 H (ANSUR II) ; mêmes valeurs que le dimensionnement de la pince
from application import engineering_catalogue as cat
from application.engineering_dimensionnement import LARGEUR_MAIN, LONGUEUR_MAIN, bras_levier_main_humaine

# Masses volumiques (g/mm³) des matières fabriquées
MASSE_VOLUMIQUE = {"aluminium 6061-T6": 2.70e-3, "PETG": 1.27e-3, "caoutchouc": 1.15e-3, "acier": 7.85e-3}

# Teintes (sRGB 0-1) : structure anodisée sombre, carters clairs, actionneurs noirs à flasque usinée
TEINTES = {"structure": (0.20, 0.21, 0.24), "carter": (0.90, 0.91, 0.92), "actionneur": (0.09, 0.09, 0.10),
           "sortie": (0.72, 0.73, 0.76), "semelle": (0.08, 0.08, 0.08), "visiere": (0.06, 0.07, 0.09),
           "accent": (0.85, 0.36, 0.10),
           # arrêt d'urgence : rouge sur fond jaune (IEC 60204-1 § 10.7.3), seule pièce volontairement voyante
           "signal_rouge": (0.80, 0.06, 0.05), "signal_jaune": (0.98, 0.80, 0.05)}

# Tables anthropométriques (Winter, Biomechanics and Motor Control of Human Movement) : hauteurs des repères en
# fraction de la stature. Le dimensionnement des jambes en tire déjà la hanche (0,530) et la malléole (0,039).
WINTER = {"malleole": 0.039, "hanche": 0.530, "epaule": 0.818, "menton": 0.870, "oeil": 0.936, "largeur_epaules": 0.259,
          "largeur_hanches": 0.191}
# Tête : largeur ≈ 0,65 × hauteur menton-vertex (anthropométrie adulte : 15 cm pour 23 cm)
RAPPORT_TETE = 0.65
# Profondeur de poitrine ≈ 0,14 × stature (ANSUR II : 24 à 25 cm pour 1,75 m)
PROFONDEUR_POITRINE = 0.14
# Diamètre du cou ≈ 0,07 × stature (ANSUR II : tour de cou de 39 cm pour 1,76 m, soit 12,4 cm de diamètre)
DIAMETRE_COU = 0.07
R_COQUE_CORPS = 25.0   # rayon des congés de la coque d'un corps de quadrupède

JEU_MM = 4.0           # jeu de montage entre deux pièces de corps différents
EPAISSEUR_CARTER_MM = 3.0


# --------------------------------------------------------------------------- primitives B-rep (build123d, mm)

def _v(p) -> Any:
    from build123d import Vector
    return Vector(*[float(x) for x in p])


def cylindre(d: float, longueur: float, centre, axe) -> Any:
    from build123d import Plane, Solid
    a = np.asarray(axe, float) / np.linalg.norm(axe)
    o = np.asarray(centre, float) - a * longueur / 2.0
    return Solid.make_cylinder(d / 2.0, longueur, Plane(origin=_v(o), z_dir=_v(a)))


def tube(d: float, paroi: float, p0, p1) -> Any:
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    L = float(np.linalg.norm(p1 - p0))
    c = (p0 + p1) / 2.0
    ext = cylindre(d, L, c, p1 - p0)
    return ext - cylindre(d - 2 * paroi, L + 1.0, c, p1 - p0)


def pave(dims, centre, x_dir=(1, 0, 0), z_dir=(0, 0, 1), rayon: float = 0.0) -> Any:
    from build123d import Plane, Solid
    x = np.asarray(x_dir, float) / np.linalg.norm(x_dir)
    z = np.asarray(z_dir, float) / np.linalg.norm(z_dir)
    y = np.cross(z, x)
    dx, dy, dz = (float(v) for v in dims)
    o = np.asarray(centre, float) - x * dx / 2 - y * dy / 2 - z * dz / 2
    b = Solid.make_box(dx, dy, dz, Plane(origin=_v(o), x_dir=_v(x), z_dir=_v(z)))
    r = min(rayon, 0.45 * min(dx, dy, dz))
    if r > 0.2:
        try:
            b = b.fillet(r, b.edges())
        except Exception:  # noqa: BLE001 — un congé refusé par le noyau laisse l'arête vive
            pass
    return b


def flasque(p0, p1, largeur: float, epaisseur: float, normale) -> Any:
    """Plaque oblongue (deux demi-disques reliés) entre p0 et p1, d'épaisseur portée par `normale`."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    n = np.asarray(normale, float) / np.linalg.norm(normale)
    L = float(np.linalg.norm(p1 - p0))
    s = cylindre(largeur, epaisseur, p0, n).fuse(cylindre(largeur, epaisseur, p1, n))
    if L > 1e-6:
        u = (p1 - p0) / L
        s = s.fuse(pave((L, largeur, epaisseur), (p0 + p1) / 2.0, x_dir=u, z_dir=n))
    return s.clean()


def volume_commun(a, b) -> float:
    try:
        r = a.intersect(b)
    except Exception:  # noqa: BLE001
        return 0.0
    if r is None:
        return 0.0
    if hasattr(r, "volume"):
        return float(r.volume)
    return float(sum(getattr(x, "volume", 0.0) for x in r))


def _boite(forme) -> np.ndarray:
    """Boîte englobante [[xmin, ymin, zmin], [xmax, ymax, zmax]] ; mémorisée sur la forme (la boîte optimale
    d'OpenCascade coûte cher sur une coque et `verifier` la redemande à chaque paire)."""
    b = getattr(forme, "_boite_aurora", None)
    if b is None:
        bb = forme.bounding_box()
        b = np.array([[bb.min.X, bb.min.Y, bb.min.Z], [bb.max.X, bb.max.Y, bb.max.Z]])
        try:
            forme._boite_aurora = b
        except AttributeError:
            pass
    return b


def _boites_disjointes(ba: np.ndarray, bb: np.ndarray, marge: float = 0.0) -> bool:
    return bool(np.any(ba[1] + marge < bb[0]) or np.any(bb[1] + marge < ba[0]))


def _boites_se_touchent(a, b, marge: float = 0.0) -> bool:
    return not _boites_disjointes(_boite(a), _boite(b), marge)


def _boite_tournee(b: np.ndarray, point: np.ndarray, axe: np.ndarray, ang_deg: float) -> np.ndarray:
    """Boîte alignée qui contient la boîte b tournée de ang_deg autour de (point, axe) : ses huit coins tournés
    (enveloppe de la pièce tournée, sans tourner le B-rep)."""
    k = np.asarray(axe, float) / np.linalg.norm(axe)
    t = math.radians(ang_deg)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    R = np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * K @ K
    coins = np.array([[b[i][0], b[j][1], b[l][2]] for i in (0, 1) for j in (0, 1) for l in (0, 1)])
    c = (coins - point) @ R.T + point
    return np.array([c.min(axis=0), c.max(axis=0)])


# --------------------------------------------------------------------------- modèle : pièces, corps, liaisons

@dataclass
class Piece:
    nom: str
    forme: Any                     # solide B-rep (build123d)
    corps: str                     # corps rigide qui la porte
    matiere: str
    teinte: str
    origine: str = "fabrique"      # fabrique | achete
    reference: str = ""
    masse_g: float | None = None   # masse du catalogue (pièce achetée) ; sinon volume × masse volumique
    categorie: str | None = None   # modèle détaillé de rendu (engineering_composants) pour une pièce achetée
    dims_catalogue: list[float] | None = None
    repere: tuple | None = None    # (centre, x_dir, z_dir) du modèle détaillé

    def masse(self) -> float:
        if self.masse_g is not None:
            return float(self.masse_g)
        return float(self.forme.volume) * MASSE_VOLUMIQUE.get(self.matiere, 2.7e-3)


@dataclass
class Liaison:
    nom: str
    parent: str
    enfant: str
    point: np.ndarray
    axe: np.ndarray
    plage_deg: tuple[float, float] | None = None     # débattement à balayer depuis le repos (min, max)
    source: str = ""


@dataclass
class Maquette:
    titre: str
    pieces: list[Piece] = field(default_factory=list)
    liaisons: list[Liaison] = field(default_factory=list)
    hypotheses: list[str] = field(default_factory=list)
    appuis: list[Any] = field(default_factory=list)     # polygones des semelles (x, y) au sol
    hauteur_attendue_mm: float | None = None
    acces: list[dict[str, Any]] = field(default_factory=list)   # organes d'usage percés dans la coque

    def ajouter(self, *pieces: Piece) -> None:
        self.pieces.extend(pieces)

    def descendants(self, corps: str) -> set[str]:
        out, pile = {corps}, [corps]
        while pile:
            c = pile.pop()
            for li in self.liaisons:
                if li.parent == c and li.enfant not in out:
                    out.add(li.enfant)
                    pile.append(li.enfant)
        return out

    def voisins(self, a: str, b: str) -> bool:
        return any({li.parent, li.enfant} == {a, b} for li in self.liaisons)


# --------------------------------------------------------------------------- lecture du dossier

def _sous_systeme(d: dict[str, Any], fonction: str) -> dict[str, Any] | None:
    return next((s for s in d.get("sous_systemes") or [] if s.get("fonction") == fonction), None)


def _actionneurs_de_patte(ss: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out = {}
    for c in ss.get("composants") or []:
        if c.get("articulation"):
            out[c["articulation"]] = c
    return out


def _env_cyl(c: dict[str, Any]) -> tuple[float, float]:
    """Enveloppe cylindrique d'un actionneur du catalogue : (diamètre, longueur axiale)."""
    e = [float(x) for x in c.get("enveloppe_mm") or []]
    if len(e) >= 3 and abs(e[0] - e[1]) < 1e-6:
        return e[0], e[2]
    if len(e) >= 3:          # servo ou pas à pas parallélépipédique : cylindre circonscrit à sa section
        return math.hypot(e[0], e[1]), e[2]
    return e[0], e[-1]


def actionneur(nom: str, c: dict[str, Any], centre, axe, sortie: int, corps: str) -> list[Piece]:
    """Actionneur plat du commerce : carter (stator) et flasque de sortie usinée côté `sortie` (+1 ou −1 le long de
    l'axe). L'ensemble tient exactement dans l'enveloppe du catalogue."""
    D, L = _env_cyl(c)
    a = np.asarray(axe, float) / np.linalg.norm(axe)
    centre = np.asarray(centre, float)
    e_s = 0.14 * L
    carter = cylindre(D, L - e_s, centre - sortie * a * e_s / 2.0, a)
    try:
        carter = carter.chamfer(min(0.06 * D, 0.2 * (L - e_s)), None, carter.edges().filter_by(
            lambda e: True))  # chanfrein de toutes les arêtes circulaires
    except Exception:  # noqa: BLE001
        pass
    sortie_f = cylindre(0.62 * D, e_s, centre + sortie * a * (L / 2.0 - e_s / 2.0), a)
    masse = float(c.get("masse_g") or 0.0)
    return [Piece(f"{nom}_carter", carter, corps, "aluminium 6061-T6", "actionneur", "achete", c.get("ref", ""),
                  masse_g=0.85 * masse),
            Piece(f"{nom}_sortie", sortie_f, corps, "aluminium 6061-T6", "sortie", "achete", c.get("ref", ""),
                  masse_g=0.15 * masse)]


# --------------------------------------------------------------------------- jambes

def _carenage_segment(nom: str, p0, p1, retrait0: float, retrait1: float, lat, dedans: float, dehors: float,
                      larg: float, corps: str) -> "Piece | None":
    """Carénage d'un segment : manchon PETG à section arrondie, ouvert aux deux bouts, le long de p0 → p1 retiré de
    `retrait0` et `retrait1` aux bouts (tambours des actionneurs + jeu), de `dedans` à `dehors` le long de `lat`
    (mesurés depuis la ligne p0 p1) et de largeur `larg` dans le troisième sens. Ce qu'il habille (flasque, tube) le
    traverse par ses ouvertures sans le toucher."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    lat = np.asarray(lat, float) / np.linalg.norm(lat)
    axe = p1 - p0
    L = float(np.linalg.norm(axe))
    u = axe / L
    a, b = retrait0, L - retrait1
    e_c = EPAISSEUR_CARTER_MM
    if b - a < max(4 * e_c, 0.8 * larg):            # plus court que large : une bague, pas un carénage
        return None
    epais = dehors - dedans
    c = p0 + u * (a + b) / 2.0 + lat * (dedans + dehors) / 2.0
    r = 0.45 * min(larg, epais)
    ext = pave((b - a, larg, epais), c, x_dir=u, z_dir=lat, rayon=r)
    # cavité plus longue que le manchon : ses bouts arrondis tombent dehors, le manchon reste ouvert
    intr = pave((b - a + 2 * r + 10.0, larg - 2 * e_c, epais - 2 * e_c), c, x_dir=u, z_dir=lat, rayon=max(0.0, r - e_c))
    return Piece(nom, ext - intr, corps, "PETG", "carter")



# Acier S355 des biellettes : module d'Young 200 GPa, limite élastique 355 MPa
E_ACIER_MPA, RE_ACIER_MPA = 200e3, 355.0
PAROI_BIELLETTE = 0.15          # paroi du tube de biellette, en fraction du diamètre


def dimensionner_biellette(effort_N: float, longueur_mm: float) -> tuple[float, float]:
    """Diamètre d'un tube de biellette bi-articulée (paroi 0,15 Ø) et rayon de ses axes : flambage d'Euler (coefficient 3),
    traction (2), axes en double cisaillement (2, τ = 0,577 Re) ; l'alésage des œils (Ø 2 d) laisse au moins 0,6 d."""
    F, L = max(effort_N, 1.0), max(longueur_mm, 1.0)
    k_i = math.pi / 64 * (1 - (1 - 2 * PAROI_BIELLETTE) ** 4)        # I = k_i d⁴
    k_a = math.pi / 4 * (1 - (1 - 2 * PAROI_BIELLETTE) ** 2)         # A = k_a d²
    d_flambage = (3.0 * F * L ** 2 / (math.pi ** 2 * E_ACIER_MPA * k_i)) ** 0.25
    d_traction = math.sqrt(2.0 * F / (RE_ACIER_MPA * k_a))
    d_axe = math.sqrt(2.0 * 2.0 * F / (math.pi * 0.577 * RE_ACIER_MPA))   # deux sections cisaillées, coefficient 2
    d = max(d_flambage, d_traction, d_axe / 0.8, 6.0)
    return d, max(0.3 * d, d_axe / 2.0)


_FICHES: dict[str, dict[str, Any]] = {}


def _couple_crete(c: dict[str, Any]) -> float:
    """Couple de crête que l'actionneur peut donner (fiche du catalogue), à défaut celui que le calcul lui demande."""
    if not _FICHES:
        from application.engineering_dimensionnement import candidats_actionneurs
        _FICHES.update({a.get("ref"): a for a in candidats_actionneurs()})
    fiche = _FICHES.get(c.get("ref"))
    return float((fiche or {}).get("couple_crete_Nm") or c.get("couple_crete_requis_Nm") or 0.0)


def _carter_roulis(nom: str, c_r, d_r, Dr: float, Lr: float, contenu: list[Piece], corps: str) -> Piece:
    """Coque du roulis de hanche, portée par le lacet : elle coiffe le carter du roulis et l'équerre qui le tient (dos,
    flancs, dessus et dessous), à un jeu partout, et reste ouverte vers la hanche, où sortent l'arbre et l'équerre. Ses
    bornes sont celles des pièces contenues (boîtes englobantes), plus le jeu et le retrait de ses congés intérieurs.
    Elle tourne avec le lacet ; le tangage de la cuisse, devant elle, ne la croise pas."""
    e_c = EPAISSEUR_CARTER_MM
    c_r, d_r = np.asarray(c_r, float), np.asarray(d_r, float)
    i_ax = int(np.argmax(np.abs(d_r)))                   # repère du robot : d_r est un axe de coordonnées
    sg = float(np.sign(d_r[i_ax]))
    bbs = [p.forme.bounding_box() for p in contenu]
    lo = np.min([[b.min.X, b.min.Y, b.min.Z] for b in bbs], axis=0)
    hi = np.max([[b.max.X, b.max.Y, b.max.Z] for b in bbs], axis=0)
    e_s = 0.14 * Lr
    avant_stator = float(c_r[i_ax] - sg * (Lr / 2.0 - e_s))   # face du stator côté hanche : la coque s'ouvre là
    fond = hi[i_ax] if sg > 0 else lo[i_ax]
    r_i = 0.12 * min(Dr, float(np.min(np.delete(hi - lo, i_ax))))
    marge = JEU_MM + r_i * (1 - 1 / math.sqrt(3))
    lo_i, hi_i = lo - marge, hi + marge
    lo_i[i_ax], hi_i[i_ax] = sorted([avant_stator, fond + sg * marge])
    # le creux déborde de 2 mm par la face ouverte ; l'extérieur s'arrête à la face du stator
    lo_o, hi_o = lo_i - e_c, hi_i + e_c
    if sg > 0:
        lo_o[i_ax], lo_i[i_ax] = avant_stator, avant_stator - 2.0
    else:
        hi_o[i_ax], hi_i[i_ax] = avant_stator, avant_stator + 2.0
    ext = pave(hi_o - lo_o, (hi_o + lo_o) / 2.0, rayon=r_i + e_c)
    intr = pave(hi_i - lo_i, (hi_i + lo_i) / 2.0, rayon=r_i)
    return Piece(nom, ext - intr, corps, "PETG", "carter")


def _poser_jambes(mq: Maquette, ss: dict[str, Any], corps_racine: str, hanches: list[tuple[np.ndarray, int]],
                  avant: np.ndarray) -> dict[str, Any]:
    """Construit chaque patte depuis son point de hanche (axe de tangage) ; rend les sommets fixés au corps.

    Hanche : le tangage est au point de hanche du calcul ; le roulis (axe x) est placé derrière lui sur le même axe
    (vers le centre du corps pour un quadrupède), le lacet (axe z) au-dessus, son axe passant par la hanche. Chaque
    étage est relié au suivant par une équerre boulonnée sur la sortie de l'un et sur le carter de l'autre ; tout
    l'empilement est espacé de l'épaisseur de tôle plus un jeu de chaque côté."""
    g = ss["geometrie"]
    acts = _actionneurs_de_patte(ss)
    seg = ss["segments"]
    bip = bool(g["bipede"])
    l = float(g["longueur_segment_mm"])
    th0 = math.radians(float(g["genou_repos_deg"]))
    e = float(g["epaisseur_semelle_mm"])           # même tôle que la semelle du calcul de masse
    D_t, p_t = float(seg["cuisse"]["diametre_mm"]), float(seg["cuisse"]["paroi_mm"])
    D_tb, p_tb = float(seg["tibia"]["diametre_mm"]), float(seg["tibia"]["paroi_mm"])
    noms = list(g["articulations"])
    sommets: list[tuple] = []
    z_ = np.array([0.0, 0.0, 1.0])
    y_ax = np.array([0.0, 1.0, 0.0])
    pas_empil = e + 2 * JEU_MM                      # écart entre deux étages : une tôle et un jeu de chaque côté
    alu = "aluminium 6061-T6"
    for k, (Hp, s) in enumerate(hanches):
        cote = ("G" if s > 0 else "D") if bip else f"{k + 1}"
        lat = np.array([0.0, float(s), 0.0])
        Dp, Lp = _env_cyl(acts["hanche_tangage"])
        y_in_p = Hp[1] - s * Lp / 2.0               # face intérieure (carter) du tangage
        # le roulis se place du côté opposé au genou (derrière la hanche d'un bipède, devant celle d'un coude arrière) :
        # la cuisse balaie l'autre côté sans jamais le croiser
        d_r = -avant if bip else avant
        cuisse = f"cuisse_{cote}"
        corps_tangage = corps_racine                # corps qui porte le carter de tangage
        if "hanche_roulis" in noms:
            Dr, Lr = _env_cyl(acts["hanche_roulis"])
            c_r = Hp + d_r * (Dp / 2.0 + pas_empil + Lr / 2.0)
            rl = f"hanche_roulis_{cote}"
            parent_r = corps_racine
            lacet = "hanche_lacet" in noms
            if lacet:
                Dl, Ll = _env_cyl(acts["hanche_lacet"])
                z_bas_l = Hp[2] + max(Dp, Dr) / 2.0 + pas_empil
                c_l = np.array([Hp[0], Hp[1], z_bas_l + Ll / 2.0])
                lc = f"hanche_lacet_{cote}"
                pcs = actionneur(f"hanche_lacet_{cote}", acts["hanche_lacet"], c_l, -z_, 1, corps_racine)
                pcs[1].corps = lc
                mq.ajouter(*pcs)
                mq.liaisons.append(Liaison("hanche_lacet", corps_racine, lc, c_l, z_))
                sommets.append((c_l, z_, Dl, Ll))
                # équerre du lacet : plaque sous la sortie, jusqu'à l'arrière du roulis, puis plaque sur son carter
                x_dos = c_r + d_r * (Lr / 2.0 + e / 2.0)
                zp = z_bas_l - e / 2.0
                p0 = np.array([c_l[0], c_l[1], zp])
                p1 = np.array([x_dos[0], c_l[1], zp])
                larg = 0.62 * min(Dl, Dr)
                hz = flasque(p0, p1, larg, e, z_)
                vt = pave((e, larg, zp - (c_r[2] - 0.31 * Dr) + e / 2.0),
                          np.array([x_dos[0], c_r[1], (zp + e / 2.0 + c_r[2] - 0.31 * Dr) / 2.0]), rayon=1.0)
                mq.ajouter(Piece(f"equerre_lacet_{cote}", hz.fuse(vt).clean(), lc, alu, "structure"))
                parent_r = lc
            pcs = actionneur(f"hanche_roulis_{cote}", acts["hanche_roulis"], c_r, -d_r, 1, parent_r)
            pcs[1].corps = rl
            mq.ajouter(*pcs)
            if lacet:
                eq = next(p for p in mq.pieces if p.nom == f"equerre_lacet_{cote}")
                mq.ajouter(_carter_roulis(f"carter_roulis_{cote}", c_r, d_r, Dr, Lr, [pcs[0], eq], lc))
            mq.liaisons.append(Liaison("hanche_roulis", parent_r, rl, c_r, avant))
            if not lacet:
                sommets.append((c_r, avant, Dr, Lr))
                # support du roulis : plaque sur le dos du carter, jusqu'au flanc du corps
                x_dos = c_r + d_r * (Lr / 2.0 + e / 2.0)
                y_flanc = Hp[1] - s * (max(Dr, Lp) / 2.0 + JEU_MM)
                y_lo, y_hi = sorted([y_flanc, Hp[1] + s * 0.31 * Dr])
                sup = pave((e, y_hi - y_lo, 0.62 * Dr), np.array([x_dos[0], (y_lo + y_hi) / 2.0, c_r[2]]), rayon=1.0)
                mq.ajouter(Piece(f"support_roulis_{cote}", sup, corps_racine, alu, "structure"))
            # équerre du roulis : plaque sur la sortie (vers la hanche), plaque sur la face intérieure du tangage
            x_sortie = c_r - d_r * (Lr / 2.0 + e / 2.0)
            hz_y = abs((Hp[1] + s * 0.31 * Dr) - (y_in_p - s * e)) 
            y_c = ((Hp[1] + s * 0.31 * Dr) + (y_in_p - s * e)) / 2.0
            pl1 = pave((e, hz_y, 0.62 * min(Dr, Dp)), np.array([x_sortie[0], y_c, Hp[2]]), rayon=1.0)
            l2 = abs(x_sortie[0] - Hp[0]) + e / 2.0
            pl2 = pave((l2 + 0.31 * Dp, e, 0.62 * min(Dr, Dp)),
                       np.array([(x_sortie[0] + Hp[0] + d_r[0] * -0.31 * Dp) / 2.0 + d_r[0] * e / 4.0, y_in_p - s * e / 2.0, Hp[2]]),
                       rayon=1.0)
            mq.ajouter(Piece(f"equerre_roulis_{cote}", pl1.fuse(pl2).clean(), rl, alu, "structure"))
            corps_tangage = rl
        else:
            sommets.append((Hp, y_ax, Dp, Lp))
        pcs = actionneur(f"hanche_tangage_{cote}", acts["hanche_tangage"], Hp, lat, 1, corps_tangage)
        pcs[1].corps = cuisse
        mq.ajouter(*pcs)
        mq.liaisons.append(Liaison("hanche_tangage", corps_tangage, cuisse, Hp, y_ax,
                                   (-float(g["debattement_hanche_deg"]) / 2.0, float(g["debattement_hanche_deg"]) / 2.0),
                                   "débattement de hanche en appui (dimensionnement)"))
        # ----- cuisse : flasque sur la sortie du tangage (côté extérieur) et sur le carter du genou, tube dimensionné
        recul = 1.0 if bip else -1.0              # genou en avant (bipède) ; en arrière (quadrupède, coude arrière)
        K = Hp + recul * avant * l * math.sin(th0 / 2) - z_ * l * math.cos(th0 / 2)
        A = Hp - z_ * float(g["hanche_cheville_mm"])
        Dk, Lk = _env_cyl(acts["genou"])
        pl_h = Hp + lat * (Lp / 2.0 + e / 2.0)
        pl_k = K + lat * (Lk / 2.0 + e / 2.0)
        mq.ajouter(Piece(f"flasque_cuisse_{cote}", flasque(pl_h, pl_k, 0.62 * min(Dp, Dk), e, lat), cuisse, alu, "structure"))
        mq.ajouter(Piece(f"tube_cuisse_{cote}", tube(D_t, p_t, pl_h + lat * (e / 2.0 + D_t / 2.0), pl_k + lat * (e / 2.0 + D_t / 2.0)),
                         cuisse, alu, "structure"))
        # carénage de cuisse entre les tambours de hanche et de genou : en travers, de la moitié intérieure des
        # actionneurs jusqu'au-delà du tube ; aussi large que le plus petit tambour
        ec = EPAISSEUR_CARTER_MM
        car = _carenage_segment(f"carenage_cuisse_{cote}", Hp, K, Dp / 2.0 + JEU_MM, Dk / 2.0 + JEU_MM, lat,
                                -min(Lp, Lk) / 2.0 + JEU_MM, max(Lp, Lk) / 2.0 + e + D_t + JEU_MM + ec, 
                                max(min(Dp, Dk), 0.62 * min(Dp, Dk) + 2 * (JEU_MM + ec), D_t + 2 * (JEU_MM + ec)), cuisse)
        if car is not None:
            mq.ajouter(car)
        tib = f"tibia_{cote}"
        pcs = actionneur(f"genou_{cote}", acts["genou"], K, lat, -1, cuisse)
        pcs[1].corps = tib
        mq.ajouter(*pcs)
        flex = float(g["genou_max_deg"]) - float(g["genou_repos_deg"])
        # flexion : le tibia tourne vers l'arrière d'un genou en avant (rotation −y), vers l'avant d'un coude arrière
        mq.liaisons.append(Liaison("genou", cuisse, tib, K, y_ax, (-flex, 0.0) if bip else (0.0, flex),
                                   "flexion maximale du genou (phase aérienne, montée de marche)"))
        y_fl = K[1] - s * (Lk / 2.0 + e / 2.0)     # plan de la flasque du tibia (côté intérieur, sur la sortie du genou)
        pk_in = np.array([K[0], y_fl, K[2]])
        if bip:
            u_t = (A - K) / np.linalg.norm(A - K)
            # cardan de cheville au point de cheville : croisillon de côté c, chape du tibia (axe x) et joues du pied
            Wp = float(g["pied_mm"][1])
            c = 0.25 * Wp
            dj = c / 2.0 + JEU_MM + e / 2.0
            card = f"cardan_{cote}"
            pied = f"pied_{cote}"
            mq.ajouter(Piece(f"croisillon_{cote}", pave((c, c, c), A, rayon=0.12 * c), card, "acier", "sortie"))
            mq.ajouter(Piece(f"axe_roulis_cheville_{cote}", cylindre(0.4 * c, 2 * dj + e, A, avant), card, "acier", "sortie"))
            mq.ajouter(Piece(f"axe_tangage_cheville_{cote}", cylindre(0.4 * c, 2 * dj + e, A, y_ax), card, "acier", "sortie"))
            mq.liaisons.append(Liaison("cheville_roulis", tib, card, A, avant))
            mq.liaisons.append(Liaison("cheville_tangage", card, pied, A, y_ax))
            # chape du tibia : deux joues (plans yz) et un pont au-dessus de la course des joues du pied
            z_pont = A[2] + c / 2.0 + JEU_MM + c / 2.0 + e / 2.0
            joues_t = None
            for sg in (-1, 1):
                xj = A[0] + sg * dj
                j = flasque(np.array([xj, A[1], A[2]]), np.array([xj, A[1], z_pont]), c, e, avant)
                joues_t = j if joues_t is None else joues_t.fuse(j)
            y_lo, y_hi = sorted([y_fl - s * e / 2.0, A[1] + s * c / 2.0])
            pont = pave((2 * dj + e, y_hi - y_lo, e), np.array([A[0], (y_lo + y_hi) / 2.0, z_pont]), rayon=1.0)
            # alésages : les axes du croisillon traversent les joues (ajustement glissant, diamètre de l'axe)
            joues_t = joues_t - cylindre(0.4 * c, 2 * dj + 2 * e, A, avant)
            mq.ajouter(Piece(f"chape_cheville_{cote}", joues_t.fuse(pont).clean(), tib, alu, "structure"))
            E = np.array([A[0], y_fl, z_pont])
            mq.ajouter(Piece(f"flasque_tibia_{cote}", flasque(pk_in, E, 0.62 * Dk * 0.8, e, lat), tib, alu, "structure"))
            mq.ajouter(Piece(f"tube_tibia_{cote}", tube(D_tb, p_tb, pk_in - lat * (e / 2.0 + D_tb / 2.0), E - lat * (e / 2.0 + D_tb / 2.0)),
                             tib, alu, "structure"))
            # pied : patin caoutchouc au sol, semelle, joues du pied (plans xz) autour du croisillon
            Lp_ = float(g["pied_mm"][0])
            xc = A[0] + Lp_ * (0.5 - float(g["cheville_dans_pied"]))
            e_patin = 4.0
            # contour du pied en plan : talon et pointe arrondis au demi-largeur du pied (contour oblong, comme une
            # semelle de chaussure), même longueur hors tout que le pied du calcul
            p_talon = np.array([xc - Lp_ / 2.0 + Wp / 2.0, A[1], 0.0])
            p_pointe = np.array([xc + Lp_ / 2.0 - Wp / 2.0, A[1], 0.0])
            mq.ajouter(Piece(f"patin_{cote}", flasque(p_talon + z_ * e_patin / 2.0, p_pointe + z_ * e_patin / 2.0, Wp, e_patin, z_),
                             pied, "caoutchouc", "semelle"))
            z_sem = e_patin + e / 2.0
            mq.ajouter(Piece(f"semelle_{cote}", flasque(p_talon + z_ * z_sem, p_pointe + z_ * z_sem, Wp - 2.0, e, z_), pied,
                             alu, "structure"))
            for sg in (-1, 1):
                yj = A[1] + sg * dj
                jo = flasque(np.array([A[0], yj, A[2]]), np.array([A[0], yj, z_sem + e / 2.0 + c / 2.0]), c, e, y_ax)
                jo = jo - cylindre(0.4 * c, 2 * dj + 2 * e, A, y_ax)
                mq.ajouter(Piece(f"joue_pied_{cote}{'ab'[sg > 0]}", jo, pied, alu, "structure"))
            # moteurs de cheville remontés sur le tibia (contre la flasque, sous le genou) ; chacun attaque le pied par
            # une manivelle et une biellette, le bras de levier au pied égal au rayon de manivelle (rapport 1:1)
            pos = Dk / 2.0 + JEU_MM
            y_rod_prec = A[1]
            y_rod_min = A[1] + s * (dj + e / 2.0 + JEU_MM)
            for nom_a, levier in (("cheville_tangage", "arriere"), ("cheville_roulis", "lateral")):
                Da, La = _env_cyl(acts[nom_a])
                pos += Da / 2.0
                cm = K + u_t * pos
                cm = np.array([cm[0], y_fl + s * (e / 2.0 + La / 2.0), cm[2]])
                pos += Da / 2.0 + JEU_MM
                mq.ajouter(*actionneur(f"{nom_a}_{cote}", acts[nom_a], cm, lat, 1, tib))
                y_man = cm[1] + s * (La / 2.0 + e / 2.0)
                # biellette dimensionnée (flambage, traction, axes en double cisaillement) sous l'effort de crête de
                # l'actionneur ramené au rayon de manivelle ; deux passes, le rayon latéral dépendant du diamètre
                d_rod = 0.6 * D_tb
                for _ in range(2):
                    r_ax = 0.3 * d_rod
                    y_rod = y_man + s * (e / 2.0 + JEU_MM + d_rod / 2.0)
                    if levier == "arriere":
                        r_c = 0.5 * Da
                        y_rod = s * max(s * y_rod, s * (y_rod_min + s * d_rod / 2.0))
                        haut_b = np.array([cm[0] - r_c, y_rod, cm[2]])
                        bas_b = np.array([A[0] - r_c, y_rod, A[2]])
                    else:
                        y_rod = s * max(s * y_rod, s * (y_rod_min + s * d_rod / 2.0), s * (y_rod_prec + s * (d_rod + JEU_MM)))
                        r_c = abs(y_rod - A[1])
                        haut_b = np.array([cm[0] + r_c, y_rod, cm[2]])
                        bas_b = np.array([haut_b[0], y_rod, A[2]])
                    effort = _couple_crete(acts[nom_a]) * 1000.0 / r_c
                    d_rod, r_ax = dimensionner_biellette(effort, float(np.linalg.norm(bas_b - haut_b)))
                if k == 0:
                    mq.hypotheses.append(f"biellette de {nom_a} : tube d'acier Ø{d_rod:.1f} mm (paroi 0,15 Ø), axes Ø{2 * r_ax:.1f} mm, "
                                         f"pour {effort:.0f} N (crête de l'actionneur au rayon de manivelle {r_c:.0f} mm) ; "
                                         "flambage d'Euler × 3, traction et cisaillement des axes × 2, acier S355")
                y_rod_prec = y_rod
                man = flasque(np.array([cm[0], y_man, cm[2]]), np.array([haut_b[0], y_man, haut_b[2]]), 0.5 * D_tb + 6.0, e, lat)
                # axe de la manivelle jusqu'à l'œil de la biellette
                l_ax = abs(y_rod - y_man) + d_rod / 2.0
                man = man.fuse(cylindre(2 * r_ax, l_ax, np.array([haut_b[0], (y_man + y_rod + s * d_rod / 2.0) / 2.0, haut_b[2]]), y_ax))
                mq.ajouter(Piece(f"manivelle_{nom_a}_{cote}", man.clean(), tib, alu, "structure"))
                # biellette : tube entre deux œils (bague d'épaisseur d_rod alésée au diamètre de l'axe)
                bl = f"biellette_{nom_a}_{cote}"
                v_b = (bas_b - haut_b) / np.linalg.norm(bas_b - haut_b)
                corps_b = tube(d_rod, PAROI_BIELLETTE * d_rod, haut_b + v_b * 0.9 * d_rod, bas_b - v_b * 0.9 * d_rod)
                for pt in (haut_b, bas_b):
                    corps_b = corps_b.fuse(cylindre(2.0 * d_rod, d_rod, pt, y_ax) - cylindre(2 * r_ax, d_rod + 2, pt, y_ax))
                mq.ajouter(Piece(f"biellette_{nom_a}_{cote}", corps_b.clean(), bl, "acier", "sortie"))
                mq.liaisons.append(Liaison("rotule", tib, bl, haut_b, y_ax))
                mq.liaisons.append(Liaison("rotule", bl, pied, bas_b, y_ax))
                # levier du pied : montant de la semelle à l'œil bas, avec son axe
                yl = y_rod + s * (d_rod / 2.0 + JEU_MM / 2.0 + e / 2.0)
                lev = flasque(np.array([bas_b[0], yl, bas_b[2]]), np.array([bas_b[0], yl, z_sem + e / 2.0 + d_rod]),
                              2.0 * d_rod, e, lat)
                lev = lev.fuse(cylindre(2 * r_ax, abs(yl - y_rod) + d_rod / 2.0,
                                        np.array([bas_b[0], (yl + y_rod - s * d_rod / 2.0) / 2.0, bas_b[2]]), y_ax))
                # pied du levier : patte sur la semelle
                lev = lev.fuse(pave((2.0 * d_rod, abs(yl - A[1]) + e / 2.0, e),
                                    np.array([bas_b[0], (yl + A[1]) / 2.0, z_sem + e]), rayon=0.8))
                mq.ajouter(Piece(f"levier_{nom_a}_{cote}", lev.clean(), pied, alu, "structure"))
            # carénage du tibia : sous les moteurs de cheville, jusqu'au-dessus de la chape ; il habille la flasque et
            # le tube (côté intérieur), les biellettes restent dehors, côté extérieur des moteurs
            ec = EPAISSEUR_CARTER_MM
            ligne = E - pk_in
            car = _carenage_segment(f"carenage_tibia_{cote}", pk_in, E, pos, c + JEU_MM, lat,
                                    -(e / 2.0 + D_tb + JEU_MM + ec), e / 2.0 + JEU_MM + ec,
                                    max(0.8 * Dk, 0.62 * Dk * 0.8 + 2 * (JEU_MM + ec), D_tb + 2 * (JEU_MM + ec)), tib)
            if car is not None and float(np.linalg.norm(ligne)) > pos + c:
                mq.ajouter(car)
            # polygone d'appui : le contour oblong du patin (demi-cercles échantillonnés tous les 15°)
            ang_t = np.radians(np.arange(90, 271, 15))
            ang_p = np.radians(np.arange(-90, 91, 15))
            mq.appuis.append([(p_talon[0] + Wp / 2.0 * math.cos(a), A[1] + Wp / 2.0 * math.sin(a)) for a in ang_t]
                             + [(p_pointe[0] + Wp / 2.0 * math.cos(a), A[1] + Wp / 2.0 * math.sin(a)) for a in ang_p])
        else:
            r_pied = 0.8 * D_tb
            pa = np.array([A[0], y_fl, A[2]]) + z_ * r_pied
            mq.ajouter(Piece(f"flasque_tibia_{cote}", flasque(pk_in, pk_in + (pa - pk_in) * 0.35, 0.62 * Dk * 0.8, e, lat),
                             tib, alu, "structure"))
            t0 = pk_in - lat * (e / 2.0 + D_tb / 2.0)
            t1 = pa - lat * (e / 2.0 + D_tb / 2.0)
            mq.ajouter(Piece(f"tube_tibia_{cote}", tube(D_tb, p_tb, t0, t1), tib, alu, "structure"))
            from build123d import Location, Solid
            mq.ajouter(Piece(f"pied_{cote}", Solid.make_sphere(r_pied).moved(Location(_v(t1))), tib, "caoutchouc", "semelle"))
            ang = np.linspace(0, 2 * math.pi, 12, endpoint=False)
            mq.appuis.append([(t1[0] + 0.3 * r_pied * math.cos(a), t1[1] + 0.3 * r_pied * math.sin(a)) for a in ang])
    return {"sommets": sommets}


# --------------------------------------------------------------------------- bras et pinces

def _poser_bras(mq: Maquette, bras: dict[str, Any], mains: dict[str, Any] | None, racine: str,
                epaules: list[tuple[np.ndarray, int]], vers_bout: np.ndarray, avant: np.ndarray) -> None:
    """Bras série du calcul : axe 1 (lacet) au-dessus de l'épaule, axes de tangage aux longueurs de segment ; les
    sorties alternent de côté pour qu'un segment se boulonne sur la sortie d'un axe et le carter du suivant."""
    acts = sorted([c for c in bras.get("composants") or [] if c.get("axe")], key=lambda c: c["axe"])
    longs = [float(x) for x in bras.get("longueurs_segments_mm") or []]
    lacet = len(acts) == len(longs) + 1
    pince = next((c for c in (mains or {}).get("composants") or []), None)
    lin = 0.25
    for h in bras.get("hypotheses") or []:
        if "g/mm" in h:
            try:
                lin = float(h.split(" g/mm")[0].split()[-1].replace(",", "."))
            except ValueError:
                pass
    if bras.get("masse_lineique_g_mm"):
        lin = float(bras["masse_lineique_g_mm"])       # relevée au besoin par la vérification du profilé
    # profilé carré d'aluminium de la masse linéique du calcul : côté c, paroi c/15
    aire = lin / MASSE_VOLUMIQUE["aluminium 6061-T6"]
    c_prof = math.sqrt(aire / (4 / 15 - 4 / 225))
    mq.hypotheses.append(f"segments de bras : profilé carré aluminium {c_prof:.1f} mm, paroi {c_prof / 15:.1f} mm "
                         f"(masse linéique {lin:g} g/mm du dimensionnement)")
    z_ = np.array([0.0, 0.0, 1.0])
    u = np.asarray(vers_bout, float) / np.linalg.norm(vers_bout)
    e = 6.0
    alu = "aluminium 6061-T6"
    for k, (S, s) in enumerate(epaules):
        cote = "G" if s > 0 else "D"
        lat = np.array([0.0, float(s), 0.0])
        corps_prec = racine
        idx = 0
        cote_carter = 1.0                       # côté (le long de lat) du carter de l'axe courant
        if lacet:
            D1, L1 = _env_cyl(acts[0])
            D2, L2 = _env_cyl(acts[1])
            c1 = S - u * (D2 / 2 + 2 * JEU_MM + e + L1 / 2)
            enf = f"bras_lacet_{cote}"
            pcs = actionneur(f"bras_axe1_{cote}", acts[0], c1, u, 1, corps_prec)
            pcs[1].corps = enf
            mq.ajouter(*pcs)
            mq.liaisons.append(Liaison("bras_axe1", corps_prec, enf, c1, u))
            # étrier : disque sous la sortie de l'axe 1, montant extérieur jusqu'au carter de l'axe 2
            p_out = c1 + u * (L1 / 2 + e / 2)
            y_m = S + lat * (L2 / 2 + e / 2)
            disque = flasque(p_out, np.array([p_out[0], y_m[1], p_out[2]]), 0.62 * D1, e, u)
            mont = flasque(np.array([S[0], y_m[1], p_out[2] + u[2] * (0.25 * D2 - e / 2)]), y_m, 0.5 * D2, e, lat)
            mq.ajouter(Piece(f"etrier_epaule_{cote}", disque.fuse(mont).clean(), enf, alu, "structure"))
            corps_prec = enf
            idx = 1
        P = S.copy()
        for j, L in enumerate(longs):
            a = acts[idx + j]
            D, La = _env_cyl(a)
            enf = f"bras_seg{j + 1}_{cote}"
            sortie = -cote_carter                 # sortie du côté opposé au carter tenu par le segment précédent
            pcs = actionneur(f"bras_axe{idx + j + 1}_{cote}", a, P, lat, int(sortie), corps_prec)
            pcs[1].corps = enf
            mq.ajouter(*pcs)
            mq.liaisons.append(Liaison(f"bras_axe{idx + j + 1}", corps_prec, enf, P.copy(), lat))
            Q = P + u * L
            # segment : flasques sur la sortie de cet axe et sur le carter du suivant, profilé dimensionné
            nxt = acts[idx + j + 1] if idx + j + 1 < len(acts) else pince
            Ln = _env_cyl(nxt)[1] if nxt is not None else La
            yP = P + lat * sortie * (La / 2 + e / 2)
            yQ = Q + lat * sortie * (Ln / 2 + e / 2)
            yQ = np.array([yQ[0], yP[1], yQ[2]])
            fl = flasque(yP, yQ, 0.5 * min(D, _env_cyl(nxt)[0] if nxt else D), e, lat)
            p0 = yP + lat * sortie * (e / 2 + c_prof / 2) + u * (D / 2 * 0.0)
            p1 = yQ + lat * sortie * (e / 2 + c_prof / 2)
            prof = pave((L, c_prof, c_prof), (p0 + p1) / 2, x_dir=u, z_dir=avant)
            prof = prof - pave((L + 2, c_prof - 2 * c_prof / 15, c_prof - 2 * c_prof / 15), (p0 + p1) / 2, x_dir=u, z_dir=avant)
            mq.ajouter(Piece(f"segment_bras{j + 1}_{cote}", fl.fuse(prof).clean(), enf, alu, "structure"))
            # carénage du segment entre les deux tambours, du côté de la flasque et du profilé
            Dn = _env_cyl(nxt)[0] if nxt is not None else D
            ec = EPAISSEUR_CARTER_MM
            car = _carenage_segment(f"carenage_bras{j + 1}_{cote}", P, Q, D / 2.0 + JEU_MM, Dn / 2.0 + JEU_MM, lat * sortie,
                                    -min(La, Ln) / 2.0 + JEU_MM, max(La, Ln) / 2.0 + e + c_prof + JEU_MM + ec,
                                    max(min(D, Dn), c_prof + 2 * (JEU_MM + ec)), enf)
            if car is not None:
                mq.ajouter(car)
            corps_prec = enf
            cote_carter = sortie
            P = Q
        # main au bout du dernier segment
        if pince is not None:
            _poser_main(mq, pince, mains, P, lat, u, avant, corps_prec, cote, cote_carter, c_prof, e)


def _poser_main(mq: Maquette, pince: dict[str, Any], mains: dict[str, Any] | None, P: np.ndarray, lat: np.ndarray,
                u: np.ndarray, avant: np.ndarray, corps_prec: str, cote: str, sigma: float, c_prof: float, e: float) -> None:
    """Main à l'échelle de la stature, au point de serrage du dimensionnement.

    L'actionneur de pince est l'articulation des doigts (axe latéral). La paume est une coque portée par l'avant-bras :
    coaxiale à l'actionneur en bas (les doigts tournent autour sans jamais la toucher), ouverte en haut où entre
    l'avant-bras, large au moins comme une main humaine (0,051 H) ; le pouce, fixe, en fait partie. Les doigts (une
    palette) sont tenus par un moyeu sur la sortie de l'actionneur, qui traverse la joue de la paume ; leur pulpe est
    au bras de levier du dimensionnement. Fermeture balayée jusqu'à un jeu du pouce."""
    H = float(mq.hauteur_attendue_mm or 0.0)
    Dg, Lg = _env_cyl(pince)
    geo = (mains or {}).get("geometrie") or {}
    r = float(geo.get("bras_levier_mm") or (bras_levier_main_humaine(H) if H else 30.0))
    e_c = EPAISSEUR_CARTER_MM
    alu = "aluminium 6061-T6"
    main = f"main_{cote}"
    sortie = -sigma
    pcs = actionneur(f"pince_{cote}", pince, P, lat, int(sortie), corps_prec)
    pcs[1].corps = main
    mq.ajouter(*pcs)
    R_i = Dg / 2.0 + JEU_MM
    R_o = R_i + e_c
    # creux : côté carter, la flasque et le profilé de l'avant-bras entrent par le haut ; côté sortie, l'actionneur
    t_a = -sigma * (Lg / 2.0 + JEU_MM)
    t_b = sigma * (Lg / 2.0 + e + c_prof + JEU_MM)
    larg_main = max(abs(t_b - t_a) + 2 * e_c, LARGEUR_MAIN * H)
    t_c = (t_a + t_b) / 2.0
    t_a, t_b = t_c - sigma * (larg_main / 2.0 - e_c), t_c + sigma * (larg_main / 2.0 - e_c)
    r_doigt = R_o + JEU_MM                                   # rayon de la racine des doigts
    L_doigt = max(2.0 * (r - r_doigt), 0.25 * LONGUEUR_MAIN * H, 20.0)   # pulpe au milieu du doigt
    # la pulpe reste sur le doigt : si l'actionneur est trop gros pour serrer au rayon du calcul, le serrage se fait
    # au milieu du doigt, plus loin, et le dit (le couple de serrage disponible baisse dans le même rapport)
    r_calc = r
    r = min(max(r, r_doigt + 0.3 * L_doigt), r_doigt + 0.7 * L_doigt)
    if abs(r - r_calc) > 0.5:
        mq.hypotheses.append(f"main {cote} : actionneur de {Dg:.0f} mm, serrage à {r:.0f} mm de l'articulation au lieu de "
                             f"{r_calc:.0f} mm (force de serrage × {r_calc / r:.2f})")
    h_haut = max(R_o, LONGUEUR_MAIN * H - (r_doigt + L_doigt))
    C = P + lat * t_c
    ext = cylindre(2 * R_o, larg_main, C, lat).fuse(pave((h_haut, 2 * R_o, larg_main), C - u * h_haut / 2.0, x_dir=u, z_dir=lat))
    intr = cylindre(2 * R_i, larg_main - 2 * e_c, C, lat).fuse(
        pave((h_haut + 2.0, 2 * R_i, larg_main - 2 * e_c), C - u * (h_haut + 2.0) / 2.0, x_dir=u, z_dir=lat))
    paume = ext - intr
    # passage du moyeu dans la joue côté sortie
    d_moyeu = 0.62 * Dg
    t_joue = t_a - sigma * e_c / 2.0
    paume = paume - cylindre(d_moyeu + 2 * JEU_MM, 3 * e_c, P + lat * t_joue, lat)
    # pouce fixe en face de la pulpe, au jeu d'ouverture ; pont depuis la face avant de la paume
    e_f = max(e, 0.12 * LARGEUR_MAIN * H)
    e_p = 3.0                                                # pulpe en caoutchouc
    ouv = float(geo.get("ouverture_mm") or 0.5 * LARGEUR_MAIN * H)
    x_pouce = e_f / 2.0 + e_p + ouv                          # face arrière du pouce (le long de avant)
    l_pouce = 0.4 * larg_main
    bas_pouce = r + 0.25 * L_doigt
    pouce = pave((bas_pouce + h_haut / 2.0, e_f, l_pouce), C + u * (bas_pouce - h_haut / 2.0) / 2.0 + avant * (x_pouce + e_f / 2.0),
                 x_dir=u, z_dir=lat, rayon=2.0)
    x0 = R_o - 1.0
    pont = pave((h_haut / 2.0, x_pouce + e_f - x0, l_pouce), C - u * h_haut / 4.0 + avant * (x0 + x_pouce + e_f) / 2.0,
                x_dir=u, z_dir=lat, rayon=2.0)
    mq.ajouter(Piece(f"carter_main_{cote}", paume.fuse(pouce).fuse(pont).clean(), corps_prec, "PETG", "carter"))
    mq.ajouter(Piece(f"pulpe_pouce_{cote}", pave((0.6 * L_doigt, e_p, 0.9 * l_pouce), C + u * r + avant * (x_pouce - e_p / 2.0),
                                                 x_dir=u, z_dir=lat, rayon=1.0), corps_prec, "caoutchouc", "semelle"))
    # doigts : moyeu sur la sortie, joue extérieure, palette sous la paume
    t_s = sigma * -1.0
    t_moy0, t_moy1 = t_s * Lg / 2.0, t_a + t_s * (e_c + JEU_MM)
    moyeu = cylindre(d_moyeu, abs(t_moy1 - t_moy0), P + lat * (t_moy0 + t_moy1) / 2.0, lat)
    t_j = t_moy1 + t_s * e / 2.0
    joue = flasque(P + lat * t_j, P + lat * t_j + u * (r_doigt + e_f), d_moyeu, e, lat)
    t_lo, t_hi = sorted([t_b + sigma * e_c, t_j + t_s * e / 2.0])
    palette = pave((L_doigt, e_f, t_hi - t_lo), P + u * (r_doigt + L_doigt / 2.0) + lat * (t_lo + t_hi) / 2.0,
                   x_dir=u, z_dir=lat, rayon=2.0)
    # moyeu et joue usinés (ils transmettent le couple) ; doigts imprimés, comme les coques (la masse au bout du bras
    # se paie dans tous les actionneurs en amont, jusqu'aux genoux)
    mq.ajouter(Piece(f"moyeu_doigts_{cote}", moyeu.fuse(joue).clean(), main, alu, "structure"))
    pulpe = pave((0.6 * L_doigt, e_p, 0.9 * (t_hi - t_lo)), P + u * r + lat * (t_lo + t_hi) / 2.0 + avant * (e_f / 2.0 + e_p / 2.0),
                 x_dir=u, z_dir=lat, rayon=1.0)
    # quatre doigts : la palette est fendue depuis le bout sur les trois quarts de sa longueur (phalanges solidaires,
    # même serrage) ; la pulpe suit les fentes
    n_d = 4
    fente = 0.08 * (t_hi - t_lo)
    pas_d = (t_hi - t_lo) / n_d
    for i in range(1, n_d):
        t_f = t_lo + i * pas_d
        cen_f = P + u * (r_doigt + L_doigt - 0.75 * L_doigt / 2.0 + 1.0) + lat * t_f
        coupe = pave((0.75 * L_doigt + 2.0, e_f + 2 * e_p + 4.0, fente), cen_f, x_dir=u, z_dir=lat)
        palette, pulpe = palette - coupe, pulpe - coupe
    mq.ajouter(Piece(f"doigts_{cote}", palette, main, "PETG", "structure"))
    mq.ajouter(Piece(f"pulpe_doigts_{cote}", pulpe, main, "caoutchouc", "semelle"))
    # fermeture : le bout des doigts avance jusqu'à un jeu du pouce
    rho = math.hypot(r_doigt + L_doigt, e_f / 2.0 + e_p)
    theta = math.degrees(math.asin(min(1.0, max(0.0, ouv - JEU_MM) / rho)))
    sens = float(np.sign(np.dot(np.cross(lat, u), avant))) or 1.0
    mq.liaisons.append(Liaison("pince", corps_prec, main, P.copy(), lat, tuple(sorted([0.0, sens * theta])),
                               "fermeture des doigts jusqu'au pouce (ouverture du cahier ou ½ largeur de main)"))
    mq.hypotheses.append(f"main {cote} : {LONGUEUR_MAIN * H:.0f} × {larg_main:.0f} mm, doigts de {L_doigt:.0f} mm, serrage à "
                         f"{r:.0f} mm de leur articulation, ouverture {ouv:.0f} mm")


# --------------------------------------------------------------------------- rangement de l'électronique

def ranger_en_etageres(articles: list[tuple[str, list[float]]], largeur: float, profondeur: float,
                       jeu: float = JEU_MM) -> tuple[list[tuple[str, np.ndarray, list[float]]], float]:
    """Range des pavés (posés à plat, plus grande face en bas) en rangées sur des étagères de largeur × profondeur.
    Rend [(nom, centre local (x, y, z au-dessus du fond), dims posées)] et la hauteur totale occupée."""
    poses = []
    z = 0.0
    restants = sorted(articles, key=lambda a: -sorted(a[1])[2] * sorted(a[1])[1])
    while restants:
        x = -profondeur / 2.0
        y = -largeur / 2.0
        h_et = 0.0
        prof_rangee = 0.0
        pris = []
        for nom, dims in restants:
            a, b, c = sorted(dims, reverse=True)       # c : épaisseur (posé à plat)
            for (dx, dy) in ((b, a), (a, b)):
                if y + dy <= largeur / 2.0 + 1e-6 and x + dx <= profondeur / 2.0 + 1e-6:
                    poses.append((nom, np.array([x + dx / 2.0, y + dy / 2.0, z + c / 2.0]), [dx, dy, c]))
                    y += dy + jeu
                    prof_rangee = max(prof_rangee, dx)
                    h_et = max(h_et, c)
                    pris.append((nom, dims))
                    break
            else:
                # rangée suivante sur la même étagère
                x2 = x + prof_rangee + jeu
                for (dx, dy) in ((b, a), (a, b)):
                    if dy <= largeur + 1e-6 and x2 + dx <= profondeur / 2.0 + 1e-6:
                        x, y, prof_rangee = x2, -largeur / 2.0, 0.0
                        poses.append((nom, np.array([x + dx / 2.0, y + dy / 2.0, z + c / 2.0]), [dx, dy, c]))
                        y += dy + jeu
                        prof_rangee = dx
                        h_et = max(h_et, c)
                        pris.append((nom, dims))
                        break
        if not pris:
            raise ValueError(f"{restants[0][0]} ({restants[0][1]}) ne tient pas dans {largeur:.0f} × {profondeur:.0f} mm")
        restants = [r for r in restants if r not in pris]
        z += h_et + jeu
    return poses, z


# --------------------------------------------------------------------------- humanoïde et robots à pattes

# --------------------------------------------------------------------------- organes d'usage dans la coque

MARGE_ACCES_MM = 4.0       # bord d'ouverture ↔ congé ou autre ouverture
JEU_TRAPPE_MM = 5.0        # batterie ↔ bord de la trappe, par côté (doigts et sangle)


def _face_organe(o: dict[str, Any]) -> tuple[list[float], str] | None:
    return cat.face_organe(o)


def _percer_acces(mq: "Maquette", d: dict[str, Any], coque, corps: str, centre: np.ndarray, dims: tuple[float, float, float],
                  rayon: float, e_c: float, faces: dict[str, Any], cible_batterie: tuple[np.ndarray, np.ndarray] | None):
    """Découpe dans la coque les organes d'usage du dossier, discrets : trappe batterie face à la batterie, ports de
    charge, d'équilibrage et de programmation et commande regroupés sous un capot de service, arrêt d'urgence seul
    visible. `faces` : {"trappe", "service", "arret"} → normale sortante (axe du repère). Chaque ouverture tient dans la
    partie plane de sa face (hors congés), sans en chevaucher une autre ; sinon le contrôle d'accès échoue."""
    organes = d.get("organes_usage") or []
    if not organes:
        return coque
    occupe: dict[tuple, list[tuple[float, float, float, float]]] = {}

    def repere(n):
        n = np.asarray(n, float)
        v = np.array([0.0, 0.0, 1.0]) if abs(n[2]) < 0.5 else np.array([1.0, 0.0, 0.0])
        u = np.cross(v, n)
        demi = lambda a: float(abs(np.dot(a, [dims[0], dims[1], dims[2]])) / 2)
        return u, v, demi(u) - rayon - MARGE_ACCES_MM, demi(v) - rayon - MARGE_ACCES_MM, demi(n)

    def placer(n, l, h, prefere: np.ndarray | None, vers_haut: float, essai: bool = False):
        u, v, du, dv, dn = repere(n)
        cle = tuple(np.round(n, 3))
        libres = occupe.setdefault(cle, [])
        if l > 2 * du or h > 2 * dv:
            return None
        cu0 = float(np.dot(prefere - centre, u)) if prefere is not None else 0.0
        cv0 = float(np.dot(prefere - centre, v)) if prefere is not None else vers_haut * (dv - h / 2)
        pas = 2.0
        essais = sorted(((cu, cv) for cu in np.arange(-du + l / 2, du - l / 2 + 1e-6, pas)
                         for cv in np.arange(-dv + h / 2, dv - h / 2 + 1e-6, pas)),
                        key=lambda q: (q[0] - cu0) ** 2 + (q[1] - cv0) ** 2)
        for cu, cv in essais:
            if all(abs(cu - a) >= (l + al) / 2 + MARGE_ACCES_MM or abs(cv - b) >= (h + ah) / 2 + MARGE_ACCES_MM
                   for a, b, al, ah in libres):
                if not essai:
                    libres.append((cu, cv, l, h))
                return centre + n * dn + u * cu + v * cv, u, v
        return None

    def ouvrir(nom, fonction, ref, n, l, h, forme, prefere=None, vers_haut=-1.0, capot=None):
        nonlocal coque
        pose = placer(n, l, h, prefere, vers_haut)
        entree = {"fonction": fonction, "ref": ref, "ouverture_mm": [round(l, 1), round(h, 1)], "normale": [float(x) for x in n],
                  "corps": corps, "sous": capot, "ok": pose is not None}
        if pose is None:
            mq.acces.append(entree)
            return None
        c, u, v = pose
        if forme == "rond":
            coque = coque - cylindre(l, 3 * e_c, c, n)
        else:
            coque = coque - pave((3 * e_c, l, h), c, x_dir=n, z_dir=v)
        entree["centre_mm"] = [round(float(x), 2) for x in c]
        entree["axes_u_v"] = [[float(x) for x in u], [float(x) for x in v]]
        mq.acces.append(entree)
        return c, u, v

    par = {o["organe"]: o for o in organes}
    # trappe batterie : face à la batterie ; couvercle dans l'ouverture, au jeu près
    if "trappe d'accès batterie" in par and "trappe" in faces:
        # la batterie sort perpendiculairement à la face : l'ouverture vaut ses deux cotes dans le plan de la face (+ jeu) ;
        # faces essayées dans l'ordre de préférence, la première où l'ouverture tient l'emporte
        r = None
        for n in faces["trappe"]:
            if cible_batterie is not None:
                cb, db = cible_batterie
                u_, v_, *_ = repere(n)
                l, h = (float(abs(np.dot(u_, db))) + 2 * JEU_TRAPPE_MM, float(abs(np.dot(v_, db))) + 2 * JEU_TRAPPE_MM)
            else:
                cb = None
                (l, h), _ = _face_organe(par["trappe d'accès batterie"])
            if placer(n, l, h, cb, -1.0, essai=True) is not None:
                r = ouvrir("trappe_batterie", "trappe_batterie", "", n, l, h, "rect", prefere=cb)
                break
        if r is None:
            mq.acces.append({"fonction": "trappe_batterie", "ref": "", "ouverture_mm": _face_organe(par["trappe d'accès batterie"])[0],
                             "corps": corps, "sous": None, "ok": False})
        if r:
            l, h = mq.acces[-1]["ouverture_mm"]
            c, u, v = r
            mq.ajouter(Piece("trappe_batterie", pave((e_c, l - 2 * JEU_MM, h - 2 * JEU_MM), c - n * e_c / 2,
                                                     x_dir=n, z_dir=v, rayon=0.4 * e_c), corps, "PETG", "carter"))
    # panneau de service : les ports regroupés sous un même capot
    service = [o for o in organes if o["organe"] in ("port de charge", "prise d'équilibrage", "port de programmation",
                                                      "commande marche/arrêt")]
    if service and "service" in faces:
        n = faces["service"]
        tailles = [(o, *_face_organe(o)) for o in service if _face_organe(o)]
        l_p = sum(t[1][0] for t in tailles) + MARGE_ACCES_MM * (len(tailles) + 1)
        h_p = max(t[1][1] for t in tailles) + 2 * MARGE_ACCES_MM
        r = ouvrir("capot_service", "capot_service", "", n, l_p, h_p, "rect", vers_haut=-1.0)
        if r:
            c, u, v = r
            mq.ajouter(Piece("capot_service", pave((e_c, l_p - 2 * JEU_MM, h_p - 2 * JEU_MM), c - n * e_c / 2, x_dir=n, z_dir=v,
                                                   rayon=0.4 * e_c), corps, "PETG", "carter"))
            x = -l_p / 2 + MARGE_ACCES_MM
            fonctions = {"port de charge": "charge", "prise d'équilibrage": "charge", "port de programmation": "programmation",
                         "commande marche/arrêt": "interrupteur"}
            for o, (lo, ho), forme in tailles:
                mq.acces.append({"fonction": fonctions[o["organe"]], "organe": o["organe"], "ref": o.get("ref"),
                                 "ouverture_mm": [round(lo, 1), round(ho, 1)], "forme": forme, "normale": [float(q) for q in n],
                                 "centre_mm": [round(float(q), 2) for q in c + u * (x + lo / 2)], "corps": corps,
                                 "sous": "capot_service", "ok": True})
                x += lo + MARGE_ACCES_MM
    # arrêt d'urgence : seule pièce visible, tête rouge sur collerette jaune (IEC 60204-1 § 10.7)
    if "arrêt d'urgence" in par and "arret" in faces:
        cote = cat.TETE_ARRET_URGENCE_MM[0] + 2 * MARGE_ACCES_MM
        # première face (ordre de préférence) où la tête tient dans la partie plane
        n = next((f for f in faces["arret"] if placer(f, cote, cote, None, 1.0, essai=True) is not None), faces["arret"][0])
        r = ouvrir("arret_urgence", "arret_urgence", par["arrêt d'urgence"]["ref"], n, cote, cote, "rect", vers_haut=1.0)
        if r:
            c, u, v = r
            mq.acces[-1]["ouverture_mm"] = [cat.TROU_ARRET_URGENCE_MM] * 2
            # le perçage réel est le trou Ø22 : on referme le carré réservé et on ne perce que le trou
            coque = coque.fuse(pave((e_c, cat.TETE_ARRET_URGENCE_MM[0] + 2 * MARGE_ACCES_MM,
                                     cat.TETE_ARRET_URGENCE_MM[0] + 2 * MARGE_ACCES_MM), c - n * e_c / 2, x_dir=n, z_dir=v))
            coque = coque - cylindre(cat.TROU_ARRET_URGENCE_MM, 3 * e_c, c, n)
            D, saillie = cat.TETE_ARRET_URGENCE_MM
            mq.ajouter(Piece("arret_urgence_collerette", cylindre(D + 8.0, 2.0, c + n * 1.0, n), corps, "PETG",
                             "signal_jaune", "achete", par["arrêt d'urgence"]["ref"], masse_g=5.0))
            mq.ajouter(Piece("arret_urgence", cylindre(D, saillie - 2.0, c + n * (2.0 + (saillie - 2.0) / 2), n), corps, "PETG",
                             "signal_rouge", "achete", par["arrêt d'urgence"]["ref"], masse_g=40.0))
    return coque



# Débattements fonctionnels des articulations que le dimensionnement ne borne pas, balayés par `verifier` (symétriques,
# pour couvrir les deux sens). Marche humaine (Perry, Gait Analysis, 2e éd.) : rotation de hanche ±8° en ligne droite,
# portée à un virage de 90° en quatre pas (±22,5°) ; cheville en tangage −20° / +10° à plat, +25° en montée de marche ;
# sous-talienne ±10°. Bras : zone de manipulation devant le corps, ±90° sur chaque axe depuis le bras pendant.
DEBATTEMENTS_FONCTIONNELS = {
    "hanche_lacet": (22.5, "virage de 90° en quatre pas (rotation de hanche, Perry)"),
    "cheville_tangage": (25.0, "montée de marche (dorsiflexion, Perry)"),
    "cheville_roulis": (10.0, "sous-talienne en marche (Perry)"),
    "bras_axe1": (90.0, "zone de manipulation devant le corps"),
    "bras_axe2": (90.0, "zone de manipulation devant le corps"),
    "bras_axe3": (90.0, "zone de manipulation devant le corps"),
    "bras_axe4": (90.0, "zone de manipulation devant le corps"),
    "bras_axe5": (90.0, "zone de manipulation devant le corps"),
    "bras_axe6": (90.0, "zone de manipulation devant le corps"),
}


def _poser_debattements(mq: "Maquette", g: dict[str, Any]) -> None:
    """Plages des liaisons que la construction laisse sans plage. Roulis de hanche : deux fois l'angle qui porte le
    bassin au-dessus du pied d'appui (atan(demi-écart des hanches / hauteur hanche-cheville)), pour le pas de côté et
    le rattrapage ; au moins 10° (marche humaine, Perry)."""
    ecart = float(g.get("ecart_hanches_mm") or 0.0)
    hc = float(g.get("hanche_cheville_mm") or 0.0)
    roulis = max(10.0, 2.0 * math.degrees(math.atan2(ecart / 2.0, hc))) if hc > 0 else 10.0
    table = {**DEBATTEMENTS_FONCTIONNELS,
             "hanche_roulis": (roulis, "deux fois le report du bassin sur le pied d'appui (au moins 10°, Perry)")}
    for li in mq.liaisons:
        if li.plage_deg is None and li.nom in table:
            a, source = table[li.nom]
            li.plage_deg = (-a, a)
            li.source = source


def maquette_depuis_dossier(d: dict[str, Any]) -> Maquette:
    mq = _maquette_brute(d)
    _poser_debattements(mq, _sous_systeme(d, "locomotion_pattes")["geometrie"])
    return mq


def _maquette_brute(d: dict[str, Any]) -> Maquette:
    pattes = _sous_systeme(d, "locomotion_pattes")
    if pattes is None or not pattes.get("geometrie"):
        raise ValueError("mise en volume : le dossier n'a pas de locomotion sur pattes dimensionnée (les autres "
                         "machines passent par le moteur d'assemblages)")
    bras = _sous_systeme(d, "articulation")
    mains = _sous_systeme(d, "prehension")
    g = pattes["geometrie"]
    H = float(g["hauteur_mm"])
    bip = bool(g["bipede"])
    mq = Maquette(d.get("titre") or "robot")
    mq.hauteur_attendue_mm = H
    avant = np.array([1.0, 0.0, 0.0])
    z_ = np.array([0.0, 0.0, 1.0])
    acts = _actionneurs_de_patte(pattes)
    Dp, Lp = _env_cyl(acts["hanche_tangage"])
    # électronique et énergie à loger dans le corps
    loges: list[tuple[str, dict[str, Any]]] = []
    for ss in d.get("sous_systemes") or []:
        if ss.get("fonction") in ("energie_electricite", "commande", "perception"):
            for c in ss.get("composants") or []:
                if c.get("enveloppe_mm"):
                    for q in range(int(c.get("quantite") or 1)):
                        loges.append((f"{c['role']}#{q + 1}", c))
    if bip:
        z_a = WINTER["malleole"] * H
        z_h = z_a + float(g["hanche_cheville_mm"])
        e = float(g["ecart_hanches_mm"]) / 2.0
        hanches = [(np.array([0.0, s * e, z_h]), s) for s in (1, -1)]
        mq.hypotheses.append("hauteurs d'épaule (0,818 H), de menton (0,870 H) et d'œil (0,936 H), largeur d'épaules "
                             "(0,259 H) : mêmes tables anthropométriques (Winter) que le dimensionnement des jambes ; "
                             "tronc au moins aussi profond qu'une poitrine humaine (0,14 H)")
        haut = _poser_jambes(mq, pattes, "tronc", hanches, avant)
        # bassin : sous les carters de lacet (ou de roulis) des deux hanches
        z_bassin = max(c[2] + (L / 2 if abs(a[2]) > 0.5 else D / 2) for c, a, D, L, *_ in haut["sommets"])
        z_epaule = WINTER["epaule"] * H
        y_epaule = WINTER["largeur_epaules"] * H / 2.0
        larg_hanches = max(abs(c[1]) + (D / 2 if abs(a[2]) > 0.5 else L / 2) for c, a, D, L, *_ in haut["sommets"])
        # bras d'abord : le tronc s'arrête à un jeu de leur pièce la plus intérieure (aucune largeur supposée)
        acts_b = sorted([c for c in (bras or {}).get("composants") or [] if c.get("axe")], key=lambda c: c["axe"])
        D1, L1 = _env_cyl(acts_b[0]) if acts_b else (0.0, 0.0)
        D2, L2 = _env_cyl(acts_b[1]) if len(acts_b) > 1 else (D1, L1)
        epaules = [(np.array([0.0, s * y_epaule, z_epaule]), s) for s in (1, -1)]
        n_avant = len(mq.pieces)
        if bras:
            _poser_bras(mq, bras, mains, "tronc", epaules, -z_, avant)
            demi_tronc = min(min(abs(p.forme.bounding_box().min.Y), abs(p.forme.bounding_box().max.Y))
                             for p in mq.pieces[n_avant:] if p.forme.bounding_box().min.Y > 0) - JEU_MM
        else:
            demi_tronc = y_epaule
        # capteurs tournés vers l'extérieur : caméra derrière la visière, capteurs de distance en façade ; le reste
        # (batterie, cartes) est rangé en étagères dans le tronc
        a_loger = [(n, c) for n, c in loges if c.get("categorie") != "camera" and "distance" not in (c.get("role") or "")]
        cameras = [(n, c) for n, c in loges if c.get("categorie") == "camera"]
        facade = [(n, c) for n, c in loges if "distance" in (c.get("role") or "") and c.get("categorie") != "camera"]
        e_c = EPAISSEUR_CARTER_MM
        largeur_int = 2 * demi_tronc - 2 * e_c - 2 * JEU_MM
        art = [(n, [float(x) for x in c["enveloppe_mm"]]) for n, c in a_loger]
        # coins arrondis de la coque : un pavé rangé doit rester à l'intérieur du congé (retrait r (1 − 1/√3) par face)
        # profondeur : ce que demandent les articles, et au moins la profondeur de poitrine humaine (0,14 H, ANSUR II)
        prof_int = max(Dp + 2 * JEU_MM, max(sorted(a[1], reverse=True)[1] for a in art) + 2 * JEU_MM,
                       PROFONDEUR_POITRINE * H - 2 * EPAISSEUR_CARTER_MM)
        r_t = min(0.18 * (prof_int + 2 * e_c), 30.0)
        retrait = (r_t - e_c) * (1 - 1 / math.sqrt(3)) + JEU_MM / 2
        for _ in range(12):
            try:
                poses, h_occ = ranger_en_etageres(art, largeur_int - 2 * retrait, prof_int - 2 * retrait)
                break
            except ValueError:
                prof_int *= 1.15
                r_t = min(0.18 * (prof_int + 2 * e_c), 30.0)
                retrait = (r_t - e_c) * (1 - 1 / math.sqrt(3)) + JEU_MM / 2
        # le tronc couvre l'axe de tangage d'épaule ; l'axe 1 au-dessus est coiffé par une épaulière
        z_haut_tronc = z_epaule + D2 / 2 + JEU_MM + e_c
        z_menton_ = WINTER["menton"] * H
        if z_haut_tronc > z_menton_:
            raise ValueError(f"épaules ({z_haut_tronc:.0f} mm) au-dessus du menton ({z_menton_:.0f} mm) : actionneurs d'épaule trop gros pour la stature")
        z_bas_tronc = z_bassin + 6.0
        h_int = z_haut_tronc - z_bas_tronc - 2 * e_c - 2 * retrait
        if h_occ > h_int:
            raise ValueError(f"électronique ({h_occ:.0f} mm de haut) plus haute que le tronc ({h_int:.0f} mm)")
        prof_ext = prof_int + 2 * e_c
        larg_ext = 2 * demi_tronc
        h_tronc = z_haut_tronc - z_bas_tronc
        c_tronc = np.array([0.0, 0.0, z_bas_tronc + h_tronc / 2])
        ext = pave((prof_ext, larg_ext, h_tronc), c_tronc, rayon=r_t)
        intr = pave((prof_ext - 2 * e_c, larg_ext - 2 * e_c, h_tronc - 2 * e_c), c_tronc, rayon=r_t - e_c)
        coque = ext - intr
        # plaque de bassin (6 mm) : reçoit les étages de hanche ; le tronc pose dessus
        # (dans la ceinture de bassin, qui la cache et rejoint le tronc)
        dims_b = (max(prof_ext - 2 * (e_c + JEU_MM), Dp + 20), 2 * larg_hanches + 20, 6.0)
        bassin = pave(dims_b, np.array([0, 0, z_bassin + 3.0]), rayon=2.0)
        # allégée : un cadre de 20 mm (appui du tronc), une semelle autour de chaque lacet (vissée sur son carter) et
        # une traverse au milieu ; le reste est évidé
        lacets_b = [p for p in mq.pieces if p.nom.startswith("hanche_lacet_") and p.nom.endswith("_carter")]
        if lacets_b:
            cadre = 20.0
            poche = pave((dims_b[0] - 2 * cadre, dims_b[1] - 2 * cadre, 10.0), np.array([0, 0, z_bassin + 3.0]), rayon=8.0)
            for pl in lacets_b:
                bb = pl.forme.bounding_box()
                c_l = np.array([(bb.min.X + bb.max.X) / 2, (bb.min.Y + bb.max.Y) / 2, z_bassin + 3.0])
                poche = poche - cylindre(max(bb.max.X - bb.min.X, bb.max.Y - bb.min.Y) + 2 * cadre, 12.0, c_l, z_)
            poche = poche - pave((dims_b[0], cadre, 12.0), np.array([0, 0, z_bassin + 3.0]))
            bassin = bassin - poche
        mq.ajouter(Piece("plaque_bassin", bassin, "tronc", "aluminium 6061-T6", "structure"))
        # ceinture de bassin : coque fixe autour des lacets de hanche, de la plaque jusqu'au-dessus des coques de roulis
        # (qui tournent avec le lacet) ; largeur au moins celle d'un bassin humain (0,191 H), profondeur du tronc
        lacets = [p for p in mq.pieces if p.nom.startswith("hanche_lacet_") and p.nom.endswith("_carter")]
        coques_r = [p for p in mq.pieces if p.nom.startswith("carter_roulis_")]
        if lacets:
            z_bas_b = max(min(p.forme.bounding_box().min.Z for p in lacets),
                          max((p.forme.bounding_box().max.Z for p in coques_r), default=-1e9) + JEU_MM)
            if z_bas_tronc - z_bas_b > 2 * e_c:
                larg_b = max(2 * (larg_hanches + 10 + JEU_MM + e_c), WINTER["largeur_hanches"] * H)
                h_b = z_bas_tronc - z_bas_b
                cen_b = np.array([0.0, 0.0, (z_bas_b + z_bas_tronc) / 2.0])
                r_b = min(r_t, 0.45 * h_b)
                ceinture = (pave((prof_ext, larg_b, h_b), cen_b, rayon=r_b)
                            - pave((prof_ext - 2 * e_c, larg_b - 2 * e_c, h_b + 2.0), cen_b, rayon=max(0.5, r_b - e_c)))
                mq.ajouter(Piece("carter_bassin", ceinture, "tronc", "PETG", "carter"))
        # électronique rangée dans le tronc, batterie la plus basse (centre de gravité bas)
        z0 = z_bas_tronc + e_c + retrait
        etg_z = sorted({round(float(p[1][2] - p[2][2] / 2), 3) for p in poses})
        for z_et in etg_z[1:]:
            mq.ajouter(Piece(f"etagere_{z_et:.0f}", pave((prof_int - 2 * retrait, largeur_int - 2 * retrait, 2.0), np.array([0, 0, z0 + z_et - JEU_MM / 2]),
                                                         rayon=0.8), "tronc", "aluminium 6061-T6", "structure"))
        for nom, cl, dims in poses:
            c = dict(loges)[nom]
            cen = np.array([cl[0], cl[1], z0 + cl[2]])
            mq.ajouter(Piece(_nom_sur(nom), pave(dims, cen), "tronc", "PETG", "visiere", "achete", c.get("ref", ""),
                             masse_g=float(c.get("masse_g") or 0.0), categorie=c.get("categorie"), dims_catalogue=dims,
                             repere=(cen, (1, 0, 0), (0, 0, 1))))
        # capteurs de distance : contre la face avant du tronc, en bas, répartis symétriquement ; fenêtre dans la coque
        for i, (nom, c) in enumerate(facade):
            dims = sorted([float(x) for x in c["enveloppe_mm"]], reverse=True)
            y_c = (i - (len(facade) - 1) / 2) * (largeur_int / max(len(facade), 1))
            # sur la partie plane de la face avant (hors congés de la coque)
            cen = np.array([prof_ext / 2 - e_c - dims[2] / 2 - 0.5, y_c, z_bas_tronc + r_t + JEU_MM + dims[0] / 2])
            mq.ajouter(Piece(_nom_sur(nom), pave((dims[2], dims[1], dims[0]), cen), "tronc", "PETG", "visiere", "achete",
                             c.get("ref", ""), masse_g=float(c.get("masse_g") or 0.0)))
            coque = coque - pave((3 * e_c, 0.6 * dims[1], 0.6 * dims[0]), cen + avant * (dims[2] / 2 + e_c))
        # organes d'usage : trappe batterie, capot de service et arrêt d'urgence dans le dos (hors du regard, hors des
        # bras qui travaillent devant), le haut du dos pour l'arrêt d'urgence, le bas pour les ports
        batt = next(((cl, dims) for nom, cl, dims in poses if (dict(loges)[nom].get("categorie") or "").startswith("batterie")), None)
        cible = (np.array([batt[0][0], batt[0][1], z0 + batt[0][2]]), np.array(batt[1], float)) if batt else None
        coque = _percer_acces(mq, d, coque, "tronc", c_tronc, (prof_ext, larg_ext, h_tronc), r_t, e_c,
                              {"trappe": [-avant], "service": -avant, "arret": [-avant]}, cible)
        # épaulières : montant posé sur le haut du tronc (dans son emprise), coiffe sur le carter de l'axe 1 ; elles
        # portent le bras et font partie de la coque
        if bras:
            for S, s in epaules:
                c1 = S + z_ * (D2 / 2 + 2 * JEU_MM + 6.0 + L1 / 2)
                z1 = c1[2] + L1 / 2
                h_c = 0.35 * D1
                y_in = demi_tronc - 0.12 * larg_ext
                y_out = abs(S[1]) + D1 / 2 + e_c
                # coiffe en demi-ellipsoïde (galbe d'un deltoïde) posée sur le carter de l'axe 1, dans l'emprise de
                # l'ancien pavé : demi-axes = demi-largeur et demi-portée de la coiffe, hauteur h_c ; elle se soude au
                # montant qu'elle recouvre côté tronc
                from build123d import Solid as _S, scale as _scale, Location as _Loc
                a_x, a_y = (D1 + 2 * e_c) / 2, (y_out - y_in) / 2
                dome = _scale(_S.make_sphere(1.0), by=(a_x, a_y, h_c)).moved(_Loc((0.0, s * (y_in + y_out) / 2, z1)))
                dome = dome & pave((2 * a_x + 2, 2 * a_y + 2, h_c + 1), np.array([0, s * (y_in + y_out) / 2, z1 + (h_c + 1) / 2]))
                coiffe = dome
                mont = pave((D1 + 2 * e_c, demi_tronc - y_in, z1 + h_c - z_haut_tronc + e_c),
                            np.array([0, s * (y_in + demi_tronc) / 2, (z_haut_tronc - e_c + z1 + h_c) / 2]), rayon=0.3 * h_c)
                coque = coque.fuse(coiffe.fuse(mont)).clean()
        mq.ajouter(Piece("carter_tronc", coque, "tronc", "PETG", "carter"))
        # cou et tête : menton à 0,870 H, sommet à H ; caméra à hauteur d'œil, haut-parleur à la bouche
        z_menton = WINTER["menton"] * H
        h_tete = H - z_menton
        l_tete = RAPPORT_TETE * h_tete
        cou = tube(0.3 * l_tete, 3.0, np.array([0, 0, z_haut_tronc]), np.array([0, 0, z_menton]))
        mq.ajouter(Piece("cou", cou, "tronc", "aluminium 6061-T6", "structure"))
        # gaine du cou au diamètre d'un cou humain (borné par la tête qu'il porte), autour du tube porteur
        d_cou = min(DIAMETRE_COU * H, 0.8 * l_tete, 0.8 * prof_ext)
        if d_cou > 0.3 * l_tete + 2 * (JEU_MM + e_c):
            mq.ajouter(Piece("carter_cou", tube(d_cou, e_c, np.array([0, 0, z_haut_tronc]), np.array([0, 0, z_menton])),
                             "tronc", "PETG", "carter"))
        c_tete = np.array([0.0, 0.0, z_menton + h_tete / 2])
        tete_ext = pave((0.85 * h_tete, l_tete, h_tete), c_tete, rayon=0.3 * l_tete)
        tete_int = pave((0.85 * h_tete - 2 * e_c, l_tete - 2 * e_c, h_tete - 2 * e_c), c_tete, rayon=0.3 * l_tete - e_c)
        visiere = pave((4.0, 0.8 * l_tete, 0.28 * h_tete), np.array([0.85 * h_tete / 2 - 1.0, 0, WINTER["oeil"] * H]),
                       rayon=1.5)
        mq.ajouter(Piece("carter_tete", (tete_ext - tete_int) - visiere, "tronc", "PETG", "carter"))
        mq.ajouter(Piece("visiere", visiere, "tronc", "PETG", "visiere"))
        for i, (nom, c) in enumerate(cameras):
            dims = [float(x) for x in c["enveloppe_mm"]]
            fx, fy, fz = sorted(dims)[0], sorted(dims)[2], sorted(dims)[1]
            y_c = (i - (len(cameras) - 1) / 2) * (0.6 * l_tete / max(len(cameras), 1))
            cen = np.array([0.85 * h_tete / 2 - 4.0 - JEU_MM - fx / 2, y_c, WINTER["oeil"] * H])
            # le modèle détaillé de caméra regarde vers −Y : repère tourné pour qu'il regarde vers l'avant (+x)
            mq.ajouter(Piece(_nom_sur(nom), pave((fx, fy, fz), cen), "tronc", "PETG", "visiere", "achete", c.get("ref", ""),
                             masse_g=float(c.get("masse_g") or 0.0)))
        mq.hypotheses.append("caméra derrière la visière à hauteur d'œil ; capteurs de distance en façade basse du tronc")
        return mq
    # ----- quadrupède / hexapode : corps au niveau des hanches, pattes aux coins
    n = int(g["nombre_pattes"])
    paires = n // 2
    h = float(g["hanche_cheville_mm"])
    r_pied = 0.8 * float(pattes["segments"]["tibia"]["diametre_mm"])
    z_h = h + r_pied
    l = float(g["longueur_segment_mm"])
    # écartement longitudinal : deux pattes voisines ne se touchent pas au débattement de hanche (foulée projetée)
    acts_r0 = _env_cyl(acts["hanche_roulis"]) if "hanche_roulis" in acts else (0.0, 0.0)
    pas_long = (2 * l * math.sin(math.radians(float(g["debattement_hanche_deg"]) / 2)) * 2 + Dp + 2 * JEU_MM
                + (Dp / 2 + float(g["epaisseur_semelle_mm"]) + 2 * JEU_MM + acts_r0[1] if acts_r0[1] else 0.0))
    art = [(nm, [float(x) for x in c["enveloppe_mm"]]) for nm, c in loges]
    acts_r = _env_cyl(acts["hanche_roulis"]) if "hanche_roulis" in acts else (0.0, 0.0)
    larg_int = max(sorted(a[1], reverse=True)[1] for a in art) + 2 * JEU_MM
    # trappe batterie dessous : la partie plane du dessous (hors congés) doit laisser sortir la batterie à plat
    batts = [a[1] for (nm, c), a in zip(loges, art) if (c.get("categorie") or "").startswith("batterie")]
    if batts and any(o["organe"] == "trappe d'accès batterie" for o in d.get("organes_usage") or []):
        b2 = max(sorted(b, reverse=True)[1] for b in batts)
        larg_int = max(larg_int, b2 + 2 * (JEU_TRAPPE_MM + R_COQUE_CORPS + MARGE_ACCES_MM - EPAISSEUR_CARTER_MM))
    long_int = max((paires - 1) * pas_long, max(sorted(a[1], reverse=True)[0] for a in art) + 2 * JEU_MM)
    # retrait des coins arrondis de la coque (rayon au plus R_COQUE_CORPS) : un pavé rangé reste dans le congé
    ret = (R_COQUE_CORPS - EPAISSEUR_CARTER_MM) * (1 - 1 / math.sqrt(3)) + JEU_MM / 2
    for _ in range(20):
        try:
            poses, h_occ = ranger_en_etageres(art, larg_int - 2 * ret, long_int - 2 * ret)
            break
        except ValueError:
            larg_int *= 1.1
    e_c = EPAISSEUR_CARTER_MM
    h_corps = max(h_occ + 2 * e_c + 2 * ret, acts_r[0] + 2 * JEU_MM + 2 * e_c)
    demi_l = larg_int / 2 + e_c
    xs = [(-(paires - 1) / 2 + i) * pas_long for i in range(paires)]
    hanches = []
    for x in xs:
        for s in (1, -1):
            y = demi_l + JEU_MM + acts_r[1] + JEU_MM + Lp / 2 if acts_r[1] else demi_l + JEU_MM + Lp / 2
            hanches.append((np.array([x, s * (y + 0.0), z_h]), s))
    # hanche (et roulis, sur le même axe y) entièrement dehors du corps : rien de mobile ne frôle la coque
    y_h = demi_l + JEU_MM + max(acts_r[0] / 2, Lp / 2)
    hanches = [(np.array([p[0], s * y_h, p[2]]), s) for p, s in hanches]
    _poser_jambes(mq, pattes, "corps", hanches, avant)
    c_corps = np.array([0.0, 0.0, z_h])
    long_ext = long_int + 2 * e_c + acts_r[0]
    ext = pave((long_ext, 2 * demi_l, h_corps), c_corps, rayon=min(0.15 * h_corps, R_COQUE_CORPS))
    intr = pave((long_ext - 2 * e_c, 2 * demi_l - 2 * e_c, h_corps - 2 * e_c), c_corps,
                rayon=max(0.5, min(0.15 * h_corps, R_COQUE_CORPS) - e_c))
    coque = ext - intr
    for pc in [p for p in mq.pieces if p.corps == "corps"]:
        coque = coque - pc.forme
    # organes d'usage : trappe batterie dessous (entre les pattes), ports et arrêt d'urgence à l'arrière (dessus s'il n'y
    # tient pas : la tête ajoute alors sa saillie à la hauteur)
    z0_ = z_h - h_corps / 2 + e_c + ret
    batt = next(((cl, dims) for nom, cl, dims in poses if (dict(loges)[nom].get("categorie") or "").startswith("batterie")), None)
    cible = (np.array([batt[0][0], batt[0][1], z0_ + batt[0][2]]), np.array(batt[1], float)) if batt else None
    coque = _percer_acces(mq, d, coque, "corps", c_corps, (long_ext, 2 * demi_l, h_corps), min(0.15 * h_corps, R_COQUE_CORPS),
                          e_c, {"trappe": [np.array([0.0, 0.0, -1.0]), -avant, np.array([0.0, 1.0, 0.0])], "service": -avant,
                               "arret": [-avant, np.array([0.0, 0.0, 1.0])]}, cible)
    mq.ajouter(Piece("carter_corps", coque, "corps", "PETG", "carter"))
    z0 = z_h - h_corps / 2 + e_c + ret
    for nom, cl, dims in poses:
        c = dict(loges)[nom]
        cen = np.array([cl[0], cl[1], z0 + cl[2]])
        mq.ajouter(Piece(_nom_sur(nom), pave(dims, cen), "corps", "PETG", "visiere", "achete", c.get("ref", ""),
                         masse_g=float(c.get("masse_g") or 0.0), categorie=c.get("categorie"), dims_catalogue=dims,
                         repere=(cen, (1, 0, 0), (0, 0, 1))))
    mq.hauteur_attendue_mm = H
    mq.hypotheses.append("pattes espacées de 2 × la course du pied au débattement de hanche + Ø de l'actionneur")
    return mq


def _nom_sur(nom: str) -> str:
    import re
    import unicodedata
    t = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_]+", "_", t).strip("_")[:60]


# --------------------------------------------------------------------------- contrôles

def verifier(mq: Maquette, pas_deg: float = 5.0) -> dict[str, Any]:
    from shapely.geometry import MultiPoint, Point
    out: dict[str, Any] = {"controles": []}

    def ctrl(nom, ok, valeur=None, seuil=None, detail=""):
        out["controles"].append({"controle": nom, "ok": bool(ok), "valeur": valeur, "seuil": seuil, "detail": detail})

    # 1. interpénétrations entre corps distincts (repos) ; deux corps liés peuvent se toucher sans se pénétrer
    conflits = []
    P = mq.pieces
    for i in range(len(P)):
        for j in range(i + 1, len(P)):
            a, b = P[i], P[j]
            if a.corps == b.corps or not _boites_se_touchent(a.forme, b.forme):
                continue
            v = volume_commun(a.forme, b.forme)
            if v > 1.0:
                conflits.append({"a": a.nom, "b": b.nom, "volume_mm3": round(v, 1)})
    # une coque (carter) contient : rien ne la traverse, pas même une pièce du même corps
    for i in range(len(P)):
        for j in range(len(P)):
            a, b = P[i], P[j]
            if i == j or a.corps != b.corps or a.teinte != "carter" or b.teinte == "carter":
                continue
            if not _boites_se_touchent(a.forme, b.forme):
                continue
            v = volume_commun(a.forme, b.forme)
            if v > 1.0:
                conflits.append({"a": a.nom, "b": b.nom, "volume_mm3": round(v, 1)})
    ctrl("aucune interpénétration entre corps distincts au repos, rien ne traverse une coque", not conflits, len(conflits), 0,
         "; ".join(f"{c['a']} × {c['b']} ({c['volume_mm3']} mm³)" for c in conflits[:8]))
    out["interferences"] = conflits
    # 2. débattements : chaque liaison balayée sur sa plage ; le sous-arbre mobile ne touche que son parent direct
    for li in mq.liaisons:
        if not li.plage_deg:
            continue
        mobiles_c = mq.descendants(li.enfant)
        # corps passifs (biellettes à rotules) accrochés au sous-arbre mobile : ils suivent en partie le mouvement, ni
        # fixes ni solidaires ; leur course est vérifiée par leur dimensionnement (flambage, angle de rotule)
        passifs = {x for l2 in mq.liaisons if l2.nom == "rotule"
                   for x, y in ((l2.parent, l2.enfant), (l2.enfant, l2.parent)) if y in mobiles_c and x not in mobiles_c}
        mobiles = [p for p in P if p.corps in mobiles_c]
        # le sous-arbre balayé est confronté à la chaîne qui le porte, jusqu'à la racine (tronc) : les autres membres
        # sont mobiles et commandés (leur évitement mutuel relève de la commande et de la simulation dynamique), une
        # pose au repos arbitraire de l'autre jambe ou du bras ne dit rien de leur position réelle
        parents = {l2.enfant: l2.parent for l2 in mq.liaisons if l2.nom != "rotule"}
        porteurs, c_ = set(), li.parent
        while c_ is not None and c_ not in porteurs:
            porteurs.add(c_)
            c_ = parents.get(c_)
        # le corps parent est confronté aussi (carénages, flasques), sauf l'actionneur de la liaison elle-même, dont
        # la sortie tourne contre le carter
        cote_li = li.enfant.rsplit("_", 1)[-1]
        propre = f"{li.nom}_{cote_li}_"
        fixes = [p for p in P if p.corps in porteurs and p.corps not in passifs
                 and (p.corps != li.parent or not p.nom.startswith(propre))]
        from build123d import Axis
        ax = Axis(tuple(map(float, li.point)), tuple(map(float, li.axe)))
        pire = None
        lo, hi = li.plage_deg
        angles = sorted(set([*np.arange(0.0, hi + 1e-9, pas_deg), hi, *np.arange(0.0, lo - 1e-9, -pas_deg), lo]))
        pt, axe = np.asarray(li.point, float), np.asarray(li.axe, float)
        boites_fixes = [_boite(f.forme) for f in fixes]
        for ang in angles:
            if abs(ang) < 1e-9:
                continue
            for m in mobiles:
                bm = _boite_tournee(_boite(m.forme), pt, axe, float(ang))
                proches = [f for f, bf in zip(fixes, boites_fixes) if not _boites_disjointes(bm, bf)]
                if not proches:
                    continue
                fm = m.forme.rotate(ax, float(ang))       # (sa boîte optimale coûterait plus que l'intersection)
                for f in proches:
                    v = volume_commun(fm, f.forme)
                    if v > 1.0:
                        pire = pire or {"angle_deg": round(float(ang), 1), "mobile": m.nom, "fixe": f.nom, "volume_mm3": round(v, 1)}
            if pire:
                break
        ctrl(f"débattement {li.nom} ({li.enfant}) de {lo:+.0f}° à {hi:+.0f}° sans collision", pire is None,
             None if pire is None else pire["angle_deg"], [lo, hi], li.source + ("" if pire is None else
                                                                                  f" ; collision {pire}"))
    # 3. appuis au sol, centre de gravité, hauteur
    zmin = min(p.forme.bounding_box().min.Z for p in P)
    zmax = max(p.forme.bounding_box().max.Z for p in P)
    masses = [(p, p.masse()) for p in P]
    M = sum(m for _, m in masses)
    G = sum(np.array(tuple(p.forme.center())) * m for p, m in masses) / M
    out["masse_maquette_g"] = round(M, 1)
    out["centre_de_gravite_mm"] = [round(float(x), 1) for x in G]
    plus_bas = [p.nom for p in P if p.forme.bounding_box().min.Z < zmin + 0.5]
    ctrl("le robot repose sur ses pieds (plus bas point sous une semelle)", all("patin" in n or "pied" in n for n in plus_bas),
         round(zmin, 2), None, ", ".join(plus_bas[:6]))
    if mq.appuis:
        poly = MultiPoint([pt for a in mq.appuis for pt in a]).convex_hull
        marge = poly.exterior.distance(Point(G[0], G[1])) * (1 if poly.contains(Point(G[0], G[1])) else -1)
        ctrl("centre de gravité dans le polygone d'appui (marge, mm)", marge > 0, round(float(marge), 1), 0.0,
             f"CdG à ({G[0]:.0f}, {G[1]:.0f}, {G[2]:.0f}) mm")
    if mq.hauteur_attendue_mm:
        ecart = (zmax - zmin) - mq.hauteur_attendue_mm
        ctrl("hauteur totale = hauteur du cahier (écart ≤ 2 %, mm)", abs(ecart) <= 0.02 * mq.hauteur_attendue_mm,
             round(zmax - zmin, 1), mq.hauteur_attendue_mm)
    for a in mq.acces:
        if a.get("sous") is None:
            ctrl(f"organe d'usage « {a['fonction']} » percé dans la coque (partie plane, sans chevauchement)", a["ok"],
                 a.get("ouverture_mm"), None, a.get("ref") or "")
    out["masse_fabriquee_g"] = round(sum(m for p, m in masses if p.origine == "fabrique"), 1)
    out["ok"] = all(c["ok"] for c in out["controles"])
    return out


# --------------------------------------------------------------------------- export et rendus

def _maillage(forme, tol: float = 0.08):
    import trimesh
    v, t = forme.tessellate(tol, 0.25)
    m = trimesh.Trimesh(np.array([tuple(p) for p in v]), np.array(t), process=True)
    m.merge_vertices()
    return m


def _maillage_detaille(p: Piece):
    """Modèle détaillé de la catégorie (batterie souple, carte avec composants, caméra) posé dans l'enveloppe."""
    if not p.categorie or p.dims_catalogue is None:
        return None
    try:
        from application import engineering_composants as comp
        from application.engineering_assembly import vers_trimesh
        if p.categorie not in comp.CATEGORIES:
            return None
        parties = comp.CATEGORIES[p.categorie][1](list(p.dims_catalogue))
    except Exception:  # noqa: BLE001
        return None
    import trimesh
    c = np.asarray(p.repere[0], float)
    ms = []
    for s, mat in parties:
        if s is None or s.is_empty():
            continue
        m = vers_trimesh(s)
        m.apply_translation(c)
        col = np.array([*comp.MATIERES_RENDU[mat]["couleur"], 255], dtype=np.uint8)
        m.visual = trimesh.visual.ColorVisuals(m, face_colors=np.tile(col, (len(m.faces), 1)))
        ms.append(m)
    return ms or None


def exporter_maquette(mq: Maquette, dossier: Path, nom: str = "robot") -> dict[str, Any]:
    from application import engineering_formats as fm
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    objets, formes = [], {}
    for p in mq.pieces:
        objets.append(fm.objet(p.nom, _maillage(p.forme), TEINTES[p.teinte], p.matiere, origine=p.origine,
                               reference=p.reference, corps=p.corps))
        formes[p.nom] = p.forme.wrapped
    res = fm.exporter(objets, dossier, nom=nom, formes_exactes=formes,
                      formats=("step", "stl", "3mf", "obj", "glb", "usda"))
    # glTF de présentation : composants du commerce détaillés (matières multiples)
    import trimesh
    sc = trimesh.Scene()
    for p, o in zip(mq.pieces, objets):
        det = _maillage_detaille(p)
        if det:
            for k, m in enumerate(det):
                m = m.copy()
                m.apply_transform(fm._Z_VERS_Y)
                m.apply_scale(0.001)
                sc.add_geometry(m, node_name=f"{p.nom}_{k}")
            continue
        m = o["maillage"].copy()
        rgba = (np.array([*o["couleur"], 1.0]) * 255).astype(np.uint8)
        m.visual = trimesh.visual.ColorVisuals(m, face_colors=np.tile(rgba, (len(m.faces), 1)))
        m.apply_transform(fm._Z_VERS_Y)
        m.apply_scale(0.001)
        sc.add_geometry(m, node_name=p.nom)
    pres = dossier / f"{nom}_presentation.glb"
    pres.write_bytes(sc.export(file_type="glb"))
    res["fichiers"]["glb_presentation"] = str(pres)
    return res


VUES_RENDU = {"face_trois_quarts": (-1.0, -0.35, -0.8), "profil": (0.0, -0.05, -1.0), "dos_trois_quarts": (1.0, -0.3, 0.8),
              "face": (-1.0, -0.05, 0.0)}


def _binaire_f3d() -> str | None:
    import shutil
    from application.engineering_assembly_export import F3D
    return str(F3D) if F3D.is_file() else shutil.which("f3d")


def rendre(glb: Path, dossier: Path, resolution=(1200, 1500)) -> dict[str, str]:
    """Rendus de contrôle f3d : le binaire du poste s'il existe (celui qui fait foi, AGENTS.md), sinon la
    bibliothèque Python (contexte OSMesa hors écran). Un échec est rendu dans `erreur`, jamais tu."""
    import subprocess
    out: dict[str, str] = {}
    dossier = Path(dossier)
    exe = _binaire_f3d()
    if exe:
        for nom, direc in VUES_RENDU.items():
            ch = dossier / f"rendu_{nom}.png"
            cmd = [exe, str(glb), f"--output={ch}", f"--camera-direction={','.join(str(x) for x in direc)}",
                   f"--resolution={resolution[0]},{resolution[1]}", "--up=+Y", "--ambient-occlusion=true",
                   "--anti-aliasing=true", "--tone-mapping=true", "--grid=false", "--axis=false", "--filename=false",
                   "--bg-color=0.86,0.88,0.91", "--progress=false"]
            r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=300, check=False)
            if ch.is_file():
                out[nom] = str(ch)
            else:
                out[f"{nom}_erreur"] = (r.stderr or b"").decode(errors="replace")[-300:] or f"code {r.returncode}"
        if any(not k.endswith("_erreur") for k in out):
            return out
    try:
        import f3d
    except Exception as e:  # noqa: BLE001 — ImportError ou bibliothèque partagée incompatible
        out["erreur"] = f"aucun rendu : binaire f3d absent ou en échec, module Python f3d indisponible ({e})"[:400]
        return out
    try:
        f3d.Log.set_verbose_level(f3d.Log.VerboseLevel.QUIET)
    except Exception:  # noqa: BLE001
        pass
    for nom, direc in VUES_RENDU.items():
        try:
            try:
                eng = f3d.Engine.create(True)
            except Exception:  # noqa: BLE001
                eng = f3d.Engine.create_osmesa()
            for k, v in (("render.background.color", [0.86, 0.88, 0.91]), ("render.effect.antialiasing.enable", True),
                         ("render.effect.antialiasing.mode", "ssaa"), ("render.effect.ambient_occlusion", True),
                         ("render.effect.tone_mapping", True), ("scene.up_direction", "+Y"), ("ui.filename", False),
                         ("ui.loader_progress", False), ("render.grid.enable", False), ("render.hdri.ambient", True)):
                try:               # options selon la version de libf3d : une option absente est ignorée
                    eng.options[k] = v
                except Exception:  # noqa: BLE001
                    pass
            eng.scene.add(str(glb))
            cam = eng.window.camera
            cam.reset_to_bounds()
            pos, foc = np.array(cam.position), np.array(cam.focal_point)
            dist = float(np.linalg.norm(pos - foc))
            v = np.array(direc, float)
            v /= np.linalg.norm(v)
            cam.position = tuple(foc - v * dist)
            cam.view_up = (0.0, 1.0, 0.0)
            cam.reset_to_bounds()
            eng.window.size = resolution
            ch = dossier / f"rendu_{nom}.png"
            eng.window.render_to_image().save(str(ch))
            out[nom] = str(ch)
        except Exception as e:  # noqa: BLE001 — un rendu raté n'empêche pas la livraison des fichiers
            out[f"{nom}_erreur"] = str(e)[:200]
    return out


def reboucler_sur_maquette(d: dict[str, Any], tours: int = 5, tolerance: float = 0.01) -> tuple[dict[str, Any], Maquette, list]:
    """Boucle d'ingénieur : la maquette donne la masse réelle de la structure (pièces fabriquées), qui remplace
    l'estimation du dimensionnement ; on redimensionne, on reconstruit, jusqu'à ce que la masse ne bouge plus (écart
    ≤ `tolerance` de la masse totale). Les segments déjà comptés par le dimensionnement ne le sont pas deux fois."""
    from application import engineering_conception as ec
    historique = []
    mq = maquette_depuis_dossier(d)
    for _ in range(tours):
        fab = sum(p.masse() for p in mq.pieces if p.origine == "fabrique")
        seg = sum(float(ss.get("masse_segments_g") or 0.0) for ss in d.get("sous_systemes") or [])
        m_struct = max(0.0, fab - seg)
        historique.append({"masse_structure_dossier_g": round(float(d.get("masse_structure_g") or 0.0), 1),
                           "masse_structure_maquette_g": round(m_struct, 1), "masse_totale_g": d.get("masse_totale_g"),
                           "conforme": d.get("conforme")})
        if abs(m_struct - float(d.get("masse_structure_g") or 0.0)) <= tolerance * float(d.get("masse_totale_g") or 1.0):
            break
        d2 = ec.concevoir_projet(d["cahier_des_charges"], masse_structure_mesuree_g=m_struct)
        if not d2.get("faisable"):
            historique.append({"arret": "redimensionné sur la masse mesurée, le projet n'est plus faisable",
                               "ecarts": d2.get("ecarts")})
            d = d2
            break
        d = d2
        mq = maquette_depuis_dossier(d)
    return d, mq, historique


def poses_cartes(mq: "Maquette", ref_commande: str | None = None) -> list[dict[str, Any]]:
    """Pose de chaque carte électronique dans le repère de la maquette (mm), pour le chantier cartes : centre, normale
    (plus petite cote de l'enveloppe), axe x (plus grande cote), et le bord de la carte tourné vers l'ouverture
    « programmation » du même corps (là où doit sortir le connecteur USB). `commande` marque la carte du
    microcontrôleur du brochage (`ref_commande`), celle que la carte de commande routée remplace."""
    poses = []
    for p in mq.pieces:
        if p.categorie != "carte_electronique" or p.dims_catalogue is None or p.repere is None:
            continue
        dims = [float(x) for x in p.dims_catalogue]
        c = np.asarray(p.repere[0], float)
        ordre = sorted(range(3), key=lambda i: dims[i])
        e = np.eye(3)
        ax_n, ax_x = e[ordre[0]], e[ordre[2]]
        ax_y = np.cross(ax_n, ax_x)
        pose = {"piece": p.nom, "reference": p.reference, "corps": p.corps, "commande": bool(ref_commande) and p.reference == ref_commande,
                "centre_mm": [round(float(q), 2) for q in c], "normale": [float(q) for q in ax_n],
                "axe_x": [float(q) for q in ax_x], "taille_mm": [round(dims[ordre[2]], 1), round(dims[ordre[1]], 1)],
                "epaisseur_enveloppe_mm": round(dims[ordre[0]], 1), "vers_programmation": None}
        port = next((a for a in mq.acces if a.get("fonction") == "programmation" and a.get("corps") == p.corps
                     and a.get("centre_mm")), None)
        if port:
            dv = np.asarray(port["centre_mm"], float) - c
            # bord le plus proche de la direction du port, dans le plan de la carte
            bords = {"+x": ax_x, "-x": -ax_x, "+y": ax_y, "-y": -ax_y}
            nom_b, vb = max(bords.items(), key=lambda kv: float(kv[1] @ dv))
            pose["vers_programmation"] = {"bord": nom_b, "direction": [round(float(q), 4) for q in vb],
                                          "port_centre_mm": port["centre_mm"], "distance_mm": round(float(np.linalg.norm(dv)), 1)}
        poses.append(pose)
    return poses


def mettre_en_volume(d: dict[str, Any], dossier: Path, *, rendre_f3d: bool = True, nom: str | None = None,
                     reboucler: bool = True) -> dict[str, Any]:
    historique = []
    if reboucler:
        d, mq, historique = reboucler_sur_maquette(d)
    else:
        mq = maquette_depuis_dossier(d)
    nom = nom or _nom_sur((d.get("titre") or "robot").lower())
    dossier = Path(dossier)
    exp = exporter_maquette(mq, dossier, nom)
    ver = verifier(mq)
    # la maquette rend sa masse au dimensionnement : maquette + charge utile ≈ masse bouclée du dossier
    charge = float((d.get("cahier_des_charges") or {}).get("charge_utile_kg") or 0.0) * 1000.0
    if d.get("masse_totale_g"):
        m_d = float(d["masse_totale_g"])
        m_m = ver["masse_maquette_g"] + charge
        ecart = (m_m - m_d) / m_d
        ver["controles"].append({"controle": "masse de la maquette + charge utile = masse bouclée du dossier (écart ≤ 10 %)",
                                 "ok": abs(ecart) <= 0.10, "valeur": round(m_m, 1), "seuil": round(m_d, 1),
                                 "detail": f"écart {100 * ecart:+.1f} % (fils et visserie non modélisés)"})
    # faisceau : longueurs mesurées sur la maquette, chute de tension par branche (sections relevées si besoin)
    from application import engineering_faisceau as fs
    fa = fs.faisceau(d, mq)
    ko_f = [b["vers"] for b in fa.get("branches") or [] if not b["ok"]]
    ver["controles"].append({"controle": "faisceau : chute de tension ≤ 3 % sur chaque branche, longueurs mesurées sur la maquette",
                             "ok": bool(fa.get("branches")) and not ko_f, "valeur": fa.get("cuivre_m"), "seuil": None,
                             "detail": ("; ".join(ko_f) or f"{len(fa.get('branches') or [])} branches, "
                                        f"{fa.get('cuivre_m')} m de cuivre, sections relevées : "
                                        f"{', '.join(fa.get('sections_augmentees') or []) or 'aucune'}")[:300]})
    ver["controles"].append({"controle": "dossier toujours conforme une fois redimensionné sur la masse de la maquette",
                             "ok": bool(d.get("conforme")), "valeur": len(historique), "seuil": None,
                             "detail": "; ".join(d.get("ecarts") or [])[:300]})
    ver["ok"] = all(c["ok"] for c in ver["controles"])
    rapport = {"schema": "aurora.mise_en_volume.v1", "titre": mq.titre, "pieces": len(mq.pieces),
               "corps": sorted({p.corps for p in mq.pieces}), "liaisons": [li.nom + " → " + li.enfant for li in mq.liaisons],
               "hypotheses": mq.hypotheses, "verification": ver, "fichiers": exp["fichiers"],
               "masse_structure_dossier_g": d.get("masse_structure_g"), "rebouclage": historique,
               "conception_conforme": d.get("conforme"), "resume_conception": d.get("resume"), "faisceau": fa,
               "nomenclature_3d": [{"piece": p.nom, "corps": p.corps, "origine": p.origine, "matiere": p.matiere,
                                    "reference": p.reference, "masse_g": round(p.masse(), 1)} for p in mq.pieces]}
    if rendre_f3d:
        rapport["rendus"] = rendre(Path(exp["fichiers"]["glb_presentation"]), dossier)
    d["acces"] = mq.acces
    rapport["acces"] = mq.acces
    d["pose_cartes"] = rapport["pose_cartes"] = poses_cartes(mq, next((ss["brochage"].get("microcontroleur")
                                                                   for ss in d.get("sous_systemes") or [] if ss.get("brochage")), None))
    rapport["conception"] = d
    from application import engineering_conception as ec
    rapport["fichiers"]["dossier_reboucle"] = ec.ecrire_dossier(d, dossier / "dossier_reboucle")
    (dossier / "mise_en_volume.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    rapport["fichiers"]["rapport"] = str(dossier / "mise_en_volume.json")
    return rapport


def main() -> int:
    import argparse
    a = argparse.ArgumentParser(description="Mettre en volume un robot à pattes depuis son dossier de conception")
    a.add_argument("conception", help="conception.json écrit par engineering_conception")
    a.add_argument("--sortie", required=True)
    a.add_argument("--sans-rendu", action="store_true")
    args = a.parse_args()
    d = json.loads(Path(args.conception).read_text(encoding="utf-8"))
    r = mettre_en_volume(d, Path(args.sortie), rendre_f3d=not args.sans_rendu)
    print(json.dumps({"ok": r["verification"]["ok"], "controles": r["verification"]["controles"], "fichiers": r["fichiers"]},
                     ensure_ascii=False, indent=2, default=str))
    return 0 if r["verification"]["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
