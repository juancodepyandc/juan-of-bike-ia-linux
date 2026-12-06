"""Style, finition et habillage d'un assemblage : ce qui fait passer d'un montage d'enveloppes à un objet fini.

Trois étapes, toutes générales (aucune règle propre à un sujet), appliquées par `engineering_assembly_pipeline.calculer`
AVANT les contrôles : tout ce qu'elles ajoutent ou retirent est donc vérifié comme le reste (solides fermés,
interférences, ligaments, gamme de montage, stabilité).

1. `choisir_style` : une LIVRÉE (couleurs et finitions par rôle de pièce) et des intentions (habiller ou non, alléger
   ou non), lues dans la demande et la lecture (champ `style`), sinon déduites de la nature de l'objet.
2. `habiller` : CARÉNAGE. Quand des composants achetés (batterie, électronique…) sont posés à nu sur une pièce porteuse
   plate d'un engin (véhicule, drone, robot…), une coque fabriquée les couvre : superellipsoïde ajusté au contour du
   porteur, hauteur calculée pour loger chaque composant avec son jeu, voûtes découpées au passage des pièces qui
   sortent (bras, colonnes, volumes balayés des rotors), bossages de fixation. Elle devient une vraie pièce avec une
   vraie liaison vissée, conçue par le moteur de liaisons.
3. `alleger` : ALLÈGEMENT des pièces plates fabriquées (plaques, bras) : poches traversantes hors des zones d'appui et
   des perçages, nervures de largeur constante, congés au rayon de l'outil. C'est la silhouette d'une pièce usinée ou
   découpée réelle, et un vrai gain de masse (consigné).

La livrée n'altère jamais la matière déclarée : un aluminium reste un aluminium (anodisé dans la teinte du style),
un composite reste un composite (tissage carbone), un polymère prend la teinte de la livrée.
"""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

import numpy as np

from application import engineering_standards as normes
from application.engineering_assembly import Piece, boite_englobante, manifold, volume

# --------------------------------------------------------------------------- styles

# Livrées : couleur sRGB, métallicité et rugosité par rôle. « structure » = pièces porteuses fabriquées, « coque » =
# carénage, « accent » = pièces de liaison fabriquées (supports, pattes) et bandeau de la coque.
STYLES: dict[str, dict[str, Any]] = {
    "grand_public": {
        "nom": "grand public caréné", "habiller": True, "carene_complet": True, "alleger": True,
        "mots": ("grand public", "photo", "video", "camera", "elegant", "design", "epure", "premium", "luxe", "haut de gamme",
                 "carene", "carenage", "coque", "carrosserie", "capot", "style", "beau", "realiste", "fidele"),
        "livree": {"coque": ((232, 233, 235), 0.0, 0.32), "structure": ((52, 54, 58), 0.0, 0.45),
                   "accent": ((72, 74, 80), 0.3, 0.4), "bandeau": ((38, 40, 44), 0.0, 0.3)},
    },
    "course": {
        "nom": "course", "habiller": True, "alleger": True,
        "mots": ("course", "racing", "racer", "fpv", "freestyle", "sport", "rapide", "vitesse", "competition", "rallye",
                 "drift", "buggy"),
        "livree": {"coque": ((214, 38, 30), 0.0, 0.28), "structure": ((22, 22, 24), 0.0, 0.4),
                   "accent": ((214, 38, 30), 0.6, 0.35), "bandeau": ((18, 18, 20), 0.0, 0.3)},
    },
    "industriel": {
        "nom": "industriel robuste", "habiller": True, "carene_complet": True, "alleger": False,
        "mots": ("industriel", "robuste", "chantier", "agricole", "inspection", "tout terrain", "militaire", "renforce",
                 "utilitaire", "transport", "livraison", "rover"),
        "livree": {"coque": ((236, 178, 24), 0.0, 0.42), "structure": ((40, 42, 44), 0.2, 0.5),
                   "accent": ((30, 30, 32), 0.0, 0.55), "bandeau": ((26, 26, 28), 0.0, 0.5)},
    },
    "technique": {
        "nom": "technique", "habiller": False, "alleger": True,
        "mots": ("prototype", "banc", "atelier", "chassis nu", "cadre nu", "squelette", "ouvert", "kit"),
        "livree": {"coque": ((200, 202, 206), 0.0, 0.4), "structure": ((44, 46, 50), 0.0, 0.45),
                   "accent": ((28, 98, 196), 0.6, 0.35), "bandeau": ((20, 20, 22), 0.0, 0.4)},
    },
}

# Nature d'objet qui porte naturellement un carénage : engins (véhicules, aéronefs, robots, appareils embarqués).
_ENGINS = ("drone", "quadri", "hexa", "octo", "multirotor", "avion", "aile", "helicoptere", "voiture", "vehicule",
           "camion", "buggy", "kart", "moto", "bateau", "navire", "sous marin", "rover", "robot", "telecommande",
           "teleguide", "radiocommande", "rc", "engin", "char", "chenille", "tondeuse", "aspirateur")


_AERIENS = ("avion", "planeur", "motoplaneur", "hydravion", "trainer", "warbird", "jet", "chasseur", "biplan",
            "monoplan", "cessna", "piper", "avion rc", "aeromodele")

_NAUTIQUES = ("bateau", "navire", "vedette", "voilier", "hors bord", "barque", "kayak", "catamaran", "trimaran",
              "hydroglisseur", "jet ski", "remorqueur", "chalutier", "yacht", "canot", "pirogue")


def _texte(*xs: Any) -> str:
    t = " ".join(str(x or "") for x in xs)
    t = unicodedata.normalize("NFKD", t.lower()).encode("ascii", "ignore").decode()
    return " " + re.sub(r"[^a-z0-9]+", " ", t) + " "


def est_engin(demande: str, exigences: dict[str, Any] | None = None) -> bool:
    ex = exigences or {}
    t = _texte(demande, ex.get("titre"), " ".join(str(f) for f in ex.get("fonctions") or []))
    return any(f" {m} " in t or f" {m}s " in t for m in _ENGINS + _NAUTIQUES)


def choisir_style(demande: str = "", exigences: dict[str, Any] | None = None) -> dict[str, Any]:
    """Style de l'objet : celui que la lecture nomme (`style`), sinon celui dont le vocabulaire domine la demande,
    sinon « grand public » pour un engin (on l'habille) et « technique » pour le reste (on ne carène pas un meuble)."""
    ex = exigences or {}
    nomme = ex.get("style")
    if isinstance(nomme, dict):
        nomme = nomme.get("nom") or nomme.get("style")
    cle = None
    if isinstance(nomme, str):
        t = _texte(nomme).strip().replace(" ", "_")
        cle = t if t in STYLES else None
        if cle is None:
            cle = _par_vocabulaire(_texte(nomme))
    t = _texte(demande, ex.get("titre"))
    negations = ("sans coque", "sans carenage", "chassis nu", "cadre nu", "squelette")
    # « un châssis de drone », « le cadre d'un robot » : l'objet demandé est la structure elle-même, pas l'engin habillé
    structure_seule = re.match(r"^ (?:(?:un|une|le|la|l|les|des|d) )?(?:chassis|cadre|frame|ossature|squelette|structure) ",
                               _texte(demande)) is not None
    sans = structure_seule or any(f" {m} " in t for m in negations)
    if cle is None:
        # une exclusion (« sans coque ») ne compte pas comme le mot « coque » d'un style caréné
        t_pos = t
        for m in negations:
            t_pos = t_pos.replace(f" {m} ", " ")
        cle = _par_vocabulaire(t_pos) or ("technique" if sans else None)
    engin = est_engin(demande, ex)
    if cle is None:
        cle = "grand_public" if engin else "technique"
    style = {"cle": cle, **STYLES[cle], "engin": engin}
    # « sans coque » prime sur tout : la demande l'exclut explicitement
    if sans:
        style["habiller"] = False
    # l'allègement sert la masse d'un engin (vol, autonomie, inertie) ou une demande explicite ; un panneau de
    # boîtier ou de meuble ajouré perdrait sa fonction (poussière, rigidité, aspect)
    allege = any(f" {m} " in t for m in ("allege", "allegee", "leger", "legere", "ajoure", "ajouree", "evide", "evidee"))
    style["alleger"] = bool(style["alleger"] and (engin or allege))
    style["habiller"] = bool(style["habiller"] and engin)
    # un engin qui flotte : sa coque de dessous est une carène (sections en V, étrave), toujours présente
    style["nautique"] = any(f" {m} " in t or f" {m}s " in t for m in _NAUTIQUES)
    # un engin qui vole a un fuselage : sa coque de dessous est un fuseau (nez arrondi, queue effilée)
    style["aerien"] = not style["nautique"] and any(f" {m} " in t or f" {m}s " in t for m in _AERIENS)
    return style


def _par_vocabulaire(t: str) -> str | None:
    scores = {k: sum(1 for m in s["mots"] if f" {m} " in t) for k, s in STYLES.items()}
    meilleur = max(scores, key=lambda k: scores[k])
    return meilleur if scores[meilleur] > 0 else None


def role(p: Piece, pieces: dict[str, Piece] | None = None) -> str | None:
    """Rôle de livrée d'une pièce fabriquée : coque, structure (porteuse, plate ou longue) ou accent (petite pièce)."""
    if p.origine != "fabrique":
        return None
    if (p.parametres or {}).get("habillage") in ("coque", "trappe"):
        return "coque"                    # une trappe est découpée dans la coque : même teinte, même grain
    t = np.sort(p.taille_locale())
    if t[0] <= 0.35 * t[1] or t[2] >= 3.0 * t[1]:
        return "structure"
    return "accent"


def finition(p: Piece, style: dict[str, Any] | None) -> dict[str, Any] | None:
    """Aspect de rendu d'une pièce fabriquée selon la livrée, dans le respect de sa matière déclarée :
    {couleur sRGB, metal, rugosite, texture (carbone | brosse | impression | bois | None)}."""
    if not style or p.origine != "fabrique":
        return None
    r = role(p)
    if r is None:
        return None
    couleur, metal, rugo = style["livree"][r]
    m = normes.MATIERES.get(p.matiere, {})
    fam = m.get("famille")
    if p.matiere == "carbone":
        # le tissage carbone se montre, la livrée ne colore que la coque (peinte) ; vernis brillant
        if r == "coque":
            return {"couleur": couleur, "metal": metal, "rugosite": rugo, "texture": None}
        return {"couleur": (92, 92, 98), "metal": 0.0, "rugosite": 0.2, "texture": "carbone"}
    if fam == "metal":
        # anodisation / laquage dans la teinte de la livrée ; le métal reste métal (reflets), finition brossée
        return {"couleur": couleur, "metal": max(0.75, metal), "rugosite": max(0.28, rugo - 0.05), "texture": "brosse"}
    if fam == "bois":
        return {"couleur": m.get("couleur", couleur), "metal": 0.0, "rugosite": 0.6, "texture": "bois"}
    texture = "impression" if p.procede.startswith("impression_fdm") else None
    return {"couleur": couleur, "metal": 0.0 if fam == "polymere" else metal, "rugosite": rugo, "texture": texture}


# --------------------------------------------------------------------------- outils 2D (sections dans le plan XY)

def _section_xy(solide, z: float):
    return solide.slice(float(z))


def _projection_xy(solide):
    return solide.project()


def _cs_vide(cs) -> bool:
    return cs is None or cs.is_empty() or cs.area() < 1e-6


def _ouverture(cs, r: float):
    """Ouverture morphologique : supprime les languettes plus fines que 2r et arrondit les coins convexes au rayon r."""
    m3 = manifold()
    return cs.offset(-r, m3.JoinType.Round, 2.0, 24).offset(r, m3.JoinType.Round, 2.0, 24)


def _bande(p0, p1, largeur: float):
    """Bande droite de largeur donnée entre deux points du plan (nervure)."""
    m3 = manifold()
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    u = p1 - p0
    n = np.array([-u[1], u[0]]) / max(np.linalg.norm(u), 1e-9) * largeur / 2.0
    pts = [p0 + n, p1 + n, p1 - n, p0 - n]
    aire = sum(a_[0] * b_[1] - b_[0] * a_[1] for a_, b_ in zip(pts, pts[1:] + pts[:1]))
    if aire < 0:
        pts = pts[::-1]                  # contour direct : un contour indirect serait lu comme un trou
    return m3.CrossSection([[tuple(map(float, q)) for q in pts]])


# --------------------------------------------------------------------------- propulsion d'un véhicule

# Véhicules terrestres (roues ou chenilles) ; les engins nautiques (_NAUTIQUES) et aériens (_AERIENS) ont leurs mots
_TERRESTRES = ("voiture", "vehicule", "camion", "buggy", "kart", "moto", "rover", "char", "tondeuse", "aspirateur",
               "robot mobile", "robot a roues", "robot roulant", "tracteur", "trottinette", "chariot")
_MULTIROTORS = ("drone", "quadri", "quadrirotor", "hexa", "hexarotor", "octo", "multirotor", "helicoptere")
# organe qui transforme la puissance d'un moteur en poussée ou en traction, selon le milieu
PROPULSEURS = {"eau": {"helice"}, "air": {"helice"}, "sol": {"roue"}}
MOTEURS_DE_PROPULSION = {"moteur_brushless", "moteur_pas_a_pas", "motoreducteur"}


def milieu_de_deplacement(demande: str, exigences: dict[str, Any] | None = None) -> str | None:
    """Milieu où l'objet demandé se déplace (« eau », « air », « sol »), ou None si ce n'est pas un véhicule."""
    ex = exigences or {}
    # « un châssis de drone », « cadre de voiture » : la structure seule, pas le véhicule qui se déplace
    for texte in (demande, ex.get("titre")):
        if texte and re.match(r"^ (?:(?:un|une|le|la|l|les|des|d) )?(?:chassis|cadre|frame|ossature|squelette|structure) ",
                              _texte(texte)):
            return None
    t = _texte(demande, ex.get("titre"))
    a = lambda mots: any(f" {m} " in t or f" {m}s " in t for m in mots)
    if a(_NAUTIQUES):
        return "eau"
    if a(_AERIENS) or a(_MULTIROTORS):
        return "air"
    if a(_TERRESTRES):
        return "sol"
    return None


RHO_EAU_G_MM3 = 1.0e-3          # eau douce, 1 g/cm³ (bassin, étang : le cas défavorable pour l'enfoncement)


def flottaison(pieces: dict[str, Piece], masse_g: float) -> dict[str, Any] | None:
    """Ligne de flottaison au repos par le principe d'Archimède : la carène (enveloppe convexe des coques et du pont
    qui les ferme) s'enfonce jusqu'à déplacer son poids d'eau. Rend le plan d'eau (z, mm), le tirant d'eau, le
    franc-bord et le volume immergé, ou None sans coque. Recherche par dichotomie sur la hauteur du plan d'eau."""
    m3 = manifold()
    coques = [p for p in pieces.values() if (p.parametres or {}).get("habillage") and p.final is not None]
    if not coques or masse_g <= 0:
        return None
    fermes = coques + [p for p in pieces.values() if p.final is not None and not p.est_quincaillerie
                       and any(c.id in (p.id,) or (c.position or {}).get("par_rapport_a") == p.id for c in coques)]
    pts = np.concatenate([np.asarray(p.final.to_mesh().vert_properties, dtype=float)[:, :3] for p in fermes])
    carene_ = m3.Manifold.hull_points([tuple(map(float, q)) for q in pts])
    b = boite_englobante(carene_)
    cible = masse_g / RHO_EAU_G_MM3

    def immerge(z: float) -> float:
        if z <= b[0][2]:
            return 0.0
        pave = m3.Manifold.cube((float(b[1][0] - b[0][0]) + 2, float(b[1][1] - b[0][1]) + 2, float(z - b[0][2]) + 1)) \
            .translate((float(b[0][0]) - 1, float(b[0][1]) - 1, float(b[0][2]) - 1))
        return volume(carene_ ^ pave)

    if immerge(float(b[1][2])) < cible:
        return {"coule": True, "volume_carene_mm3": round(immerge(float(b[1][2])), 0), "deplacement_requis_mm3": round(cible, 0)}
    lo, hi = float(b[0][2]), float(b[1][2])
    for _ in range(40):
        mi = 0.5 * (lo + hi)
        lo, hi = (mi, hi) if immerge(mi) < cible else (lo, mi)
    zw = 0.5 * (lo + hi)
    return {"coule": False, "plan_eau_z_mm": round(zw, 2), "tirant_eau_mm": round(zw - float(b[0][2]), 2),
            "franc_bord_mm": round(float(b[1][2]) - zw, 2), "volume_immerge_mm3": round(cible, 0),
            "reserve_flottabilite": round(immerge(float(b[1][2])) / cible - 1.0, 3)}


def controle_propulsion(pieces: dict[str, Piece], demande: str, exigences: dict[str, Any] | None = None,
                        masse_g: float | None = None) -> dict[str, Any]:
    """Un véhicule motorisé doit avoir l'organe qui transforme la puissance de son moteur en déplacement dans son
    milieu : hélice pour un bateau ou un aéronef, roues (ou chenilles) au sol. Un moteur sans propulseur ne fait pas
    avancer l'engin. Un véhicule sans moteur (planeur, voilier, remorque) n'est pas concerné.

    Sur l'eau, l'hélice doit en plus être entièrement sous la ligne de flottaison au repos (flottaison) : une hélice
    qui brasse l'air ne pousse pas ; et la coque doit porter le poids (pas de naufrage au repos)."""
    milieu = milieu_de_deplacement(demande, exigences)
    moteurs = sorted(p.base_id or p.id for p in pieces.values() if p.categorie in MOTEURS_DE_PROPULSION)
    if milieu is None or not moteurs:
        return {"ok": True, "applicable": False, "milieu": milieu}
    attendus = PROPULSEURS[milieu]
    propulseurs = sorted({p.base_id or p.id for p in pieces.values() if p.categorie in attendus})
    ok = bool(propulseurs)
    eau = None
    if ok and milieu == "eau" and masse_g:
        eau = flottaison(pieces, float(masse_g))
        if eau is not None:
            if eau.get("coule"):
                ok = False
                eau["remede"] = (f"la carène ne déplace que {eau['volume_carene_mm3'] / 1000:.0f} cm³ pour "
                                 f"{eau['deplacement_requis_mm3'] / 1000:.0f} cm³ requis : l'engin coule ; agrandis la coque ou allège-le")
            else:
                zw = eau["plan_eau_z_mm"]
                hors = [p.base_id or p.id for p in pieces.values() if p.categorie in attendus and p.final is not None
                        and float(boite_englobante(p.final)[1][2]) > zw - 1e-6]
                eau["helices_hors_eau"] = sorted(set(hors))
                if hors:
                    ok = False
                    haut = max(float(boite_englobante(pieces[h].final)[1][2]) for h in hors if h in pieces) if any(h in pieces for h in hors) else zw
                    eau["remede"] = (f"{', '.join(sorted(set(hors)))} dépasse la ligne de flottaison (plan d'eau z = {zw:.1f} mm, "
                                     f"tirant d'eau {eau['tirant_eau_mm']:.1f} mm) de {haut - zw:.1f} mm : elle brasserait l'air ; "
                                     "abaisse l'arbre (arbre incliné, chaise plus basse) ou prends une hélice plus petite")
    nom = {"eau": "une hélice marine (catégorie helice) sur l'arbre du moteur, qui sort de la coque sous la flottaison",
           "air": "une hélice (catégorie helice) sur l'arbre du moteur",
           "sol": "des roues (catégorie roue) entraînées par le moteur"}[milieu]
    if propulseurs and eau is not None:
        return {"ok": ok, "applicable": True, "milieu": milieu, "moteurs": sorted(set(moteurs)), "propulseurs": propulseurs,
                "flottaison": eau, **({} if ok else {"remede": eau["remede"]})}
    return {"ok": ok, "applicable": True, "milieu": milieu, "moteurs": sorted(set(moteurs)), "propulseurs": propulseurs,
            **({} if ok else {"remede": f"le moteur {', '.join(sorted(set(moteurs)))} n'entraîne aucun propulseur : "
                                        f"ce véhicule ne peut pas avancer ; ajoute {nom}"})}


# --------------------------------------------------------------------------- pilotage : transmission et direction

# Pièces de transmission par lesquelles un mouvement passe d'un moteur à un propulseur ou d'un servo à une surface
_TRANSMISSION = ("arbre", "axe", "pignon", "couronne", "poulie", "courroie", "differentiel", "cardan", "biellette",
                 "tringle", "palonnier", "guignol", "meche", "renvoi", "chape", "rotule", "fusee", "porte fusee")
_ORIENTABLES = ("gouvernail", "safran", "gouverne", "aileron", "profondeur", "direction", "volet")
LIAISONS_RIGIDES = {"vis", "boulon_ecrou", "colle", "soudure", "sangle", "aimant", "clip", "loquet", "queue_aronde"}
# Pilotage exigé (refus) ou seulement constaté : constaté tant que les lectures de test des engins à roues, du bateau
# et de l'avion ne sont pas toutes refaites avec leur chaîne cinématique (voir docs/chantiers/objets-realistes)
PILOTAGE_EXIGE = False


def _est_transmission(q: Piece) -> bool:
    t = _texte(q.nom, q.id.replace("_", " "))
    return _est_arbre(q) or any(f" {m} " in t or f" {m}s " in t for m in _TRANSMISSION)


def controle_pilotage(pieces: dict[str, Piece], resultats, demande: str,
                      exigences: dict[str, Any] | None = None) -> dict[str, Any]:
    """Un véhicule qu'on pilote doit (1) transmettre la puissance de chaque moteur de propulsion à un propulseur (roue,
    hélice) par une chaîne réelle de pièces liées (arbre, accouplement, pignons, roue emmanchée sur l'arbre du
    motoréducteur), et non par le seul châssis qui les porte tous deux ; (2) pouvoir tourner, par l'un des trois
    moyens réels :
    - différentiel : au moins deux moteurs de propulsion dont les propulseurs entraînés sont écartés latéralement
      (char, robot, multirotor) ;
    - surface orientable (safran, gouverne) articulée (pivot, charnière) et reliée à un servomoteur par une chaîne de
      transmission (palonnier, tringle, guignol) ;
    - roues directrices : roue portée par une pièce articulée (pivot de fusée) reliée à un servomoteur par des
      biellettes.
    Rend ok, le détail et un remède par manque."""
    milieu = milieu_de_deplacement(demande, exigences)
    moteurs = [p for p in pieces.values() if p.categorie in MOTEURS_DE_PROPULSION and not p.est_quincaillerie]
    if milieu is None or not moteurs:
        return {"ok": True, "applicable": False, "milieu": milieu}
    voisins: dict[str, list[tuple[str, str]]] = {}
    for r in resultats or []:
        ids = [x for x in r.entre if x in pieces]
        for a in ids:
            for b in ids:
                if a != b:
                    voisins.setdefault(a, []).append((b, r.type))

    def atteints(depart: str, but, passage) -> set[str]:
        """Pièces `but` atteintes depuis `depart` en ne traversant que des pièces `passage` (chaîne de transmission)."""
        vus, pile, trouves = {depart}, [depart], set()
        while pile:
            x = pile.pop()
            for y, _t in voisins.get(x, []):
                if y in vus:
                    continue
                vus.add(y)
                if but(pieces[y]):
                    trouves.add(y)
                elif passage(pieces[y]):
                    pile.append(y)
        return trouves
    attendus = PROPULSEURS[milieu]
    est_prop = lambda q: q.categorie in attendus
    entraines = {m.id: sorted(atteints(m.id, est_prop, _est_transmission)) for m in moteurs}
    sans = [m for m, props in entraines.items() if not props]
    transmission = {"ok": not sans, "entraines": entraines}
    remedes = []
    if sans:
        nom = {"sol": "la roue motrice sur l'arbre de sortie du motoréducteur (emmanchement) ou une transmission "
                      "(pignon et couronne, courroie crantée) jusqu'à l'essieu",
               "eau": "l'hélice sur un arbre accouplé au moteur", "air": "l'hélice sur l'arbre du moteur"}[milieu]
        transmission["remede"] = (f"{', '.join(sans)} n'entraîne aucun propulseur : il est seulement fixé au châssis ; "
                                  f"relie-le à son propulseur ({nom})")
        remedes.append(transmission["remede"])
    moyens = []
    # différentiel : propulseurs entraînés par des moteurs distincts, écartés latéralement (x : latéral, −Y : avant)
    centres = {m: [float(np.mean(boite_englobante(pieces[p].final if pieces[p].final is not None else pieces[p].solide), axis=0)[0])
                   for p in props] for m, props in entraines.items() if props}
    if len(centres) >= 2:
        moy = sorted(float(np.mean(v)) for v in centres.values())
        tout = np.concatenate([np.asarray(boite_englobante(p.final if p.final is not None else p.solide))[:, 0]
                               for p in pieces.values() if not p.est_quincaillerie and (p.final is not None or p.solide is not None)])
        largeur = float(tout.max() - tout.min())
        if moy[-1] - moy[0] >= 0.3 * largeur:
            moyens.append({"moyen": "différentiel", "moteurs": sorted(centres)})
    # surfaces orientables et roues directrices, braquées par un servomoteur
    servos = [p for p in pieces.values() if p.categorie == "servomoteur"]
    articulees = {}
    for r in resultats or []:
        if r.type in ("pivot", "charniere", "rotule"):
            for x in r.entre:
                articulees.setdefault(x, set()).update(y for y in r.entre if y != x)
    for p in pieces.values():
        t = _texte(p.nom, p.id.replace("_", " "))
        orientable = any(f" {m} " in t for m in _ORIENTABLES) and p.id in articulees
        porte_roue = (milieu == "sol" and p.id in articulees and p.categorie is None
                      and any(pieces[y].categorie == "roue" for y in articulees[p.id] if y in pieces)
                      and any(pieces[y].categorie is None and pieces[y].categorie != "roue" for y in articulees[p.id] if y in pieces))
        if not (orientable or porte_roue):
            continue
        braquee = [s.id for s in servos if p.id in atteints(s.id, lambda q, i=p.id: q.id == i, _est_transmission)]
        if braquee:
            moyens.append({"moyen": "roue directrice" if porte_roue else "surface orientable", "piece": p.id, "servos": braquee})
    direction = {"ok": bool(moyens), "moyens": moyens}
    if not moyens:
        direction["remede"] = {
            "sol": "l'engin ne peut pas tourner : monte les roues avant sur des fusées en pivot d'axe vertical, braquées par "
                   "un servomoteur et des biellettes (épure d'Ackermann), ou entraîne chaque côté par son propre moteur "
                   "(virage par différentiel)",
            "eau": "l'engin ne peut pas tourner : ajoute un safran profilé derrière l'hélice, sur une mèche en pivot qui "
                   "traverse la coque par une jaumière, braqué par un servomoteur via un palonnier et une tringle",
            "air": "l'engin ne peut pas être dirigé : articule ses gouvernes (profondeur, direction ou ailerons) en charnière "
                   "sur les plans fixes, chacune braquée par un servomoteur via un guignol et une tringle"}[milieu]
        remedes.append(direction["remede"])
    conforme = transmission["ok"] and direction["ok"]
    return {"ok": conforme or not PILOTAGE_EXIGE, "conforme": conforme, "exige": PILOTAGE_EXIGE, "applicable": True,
            "milieu": milieu, "transmission": transmission, "direction": direction, "remedes": remedes}


# --------------------------------------------------------------------------- galbe des surfaces portantes

# Une aile, un empennage, une dérive, un safran ou une quille de bateau réels ne sont pas des planches : leur section
# est un profil (bord d'attaque arrondi, épaisseur maximale vers 30 % de la corde, bord de fuite effilé). Mots de la
# pièce (nom, fonction, identifiant) qui la désignent comme surface portante ou stabilisatrice.
_PORTANTES = ("aile", "aileron", "empennage", "stabilisateur", "stab", "derive", "gouverne", "profondeur", "volet",
              "plan fixe", "canard", "winglet", "safran", "quille", "foil", "hydrofoil", "voilure")


def est_portante(p: Piece) -> bool:
    """Le nom ou l'identifiant désigne la surface ; la fonction ne compte que si elle EST la portance (« porter les
    ailes » décrit un fuselage, pas une aile)."""
    t = _texte(p.nom, p.id.replace("_", " "))
    f = _texte(p.fonction).strip()
    return any(f" {m} " in t or f" {m}s " in t for m in _PORTANTES) \
        or re.match(r"^(?:assurer la |fournir la |creer la )?(?:portance|sustentation)\b", f) is not None


def profil_aile(porteur: bool, n: int = 64) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Profil de corde 1 (abscisse 0 au bord d'attaque) et d'épaisseur maximale 1 : loi d'épaisseur NACA 4 chiffres,
    points resserrés aux bords (répartition en cosinus). `porteur` : intrados plat de 30 % de la corde au bord de fuite
    et nez relevé de 30 % de l'épaisseur (famille Clark Y, aile et stabilisateur posés à plat) ; sinon symétrique et
    centré (dérive, safran, quille). Rend (x, extrados, intrados), ordonnées entre 0 et 1 (porteur) ou ±0,5."""
    x = (1.0 - np.cos(np.linspace(0.0, math.pi, n))) / 2.0
    yt = 0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4
    e = yt / yt.max()
    if porteur:
        bas = 0.3 * np.clip(1.0 - x / 0.3, 0.0, 1.0) ** 2
        return x, np.minimum(bas + e, 1.0), bas
    return x, e / 2.0, -e / 2.0


def _section_profil(c: float, t: float, porteur: bool, partie: str = "profil", e_min: float = 0.0):
    """Section du profil dans le plan (corde, épaisseur), centrée sur la boîte c × t, bord d'attaque vers −corde.
    `partie` : « profil », « sous » (entre la face inférieure de la boîte et l'intrados) ou « sur » (entre l'extrados
    et la face supérieure) : ces deux bandes servent de méplats d'appui là où une pièce voisine porte."""
    m3 = manifold()
    x, haut, bas = profil_aile(porteur)
    z0 = -t / 2.0 if porteur else 0.0
    u = -c / 2.0 + x * c
    zh, zb = z0 + haut * t, z0 + bas * t
    # bord de fuite tronqué à l'épaisseur minimale imprimable ou usinable (un bord de fuite réel n'est jamais un fil)
    zh = np.maximum(zh, np.minimum(zb + e_min, z0 + t if porteur else t / 2.0))
    if not porteur:
        zb = np.minimum(zb, -(zh - zb) / 2.0)
        zh = -zb
    if partie == "profil":
        pts = list(zip(u[::-1], zh[::-1])) + list(zip(u[1:], zb[1:]))
    elif partie == "sous":
        pts = list(zip(u, zb)) + [(c / 2.0, -t / 2.0 - 0.01), (-c / 2.0, -t / 2.0 - 0.01)]
    else:
        pts = list(zip(u[::-1], zh[::-1])) + [(-c / 2.0, t / 2.0 + 0.01), (c / 2.0, t / 2.0 + 0.01)]
    pts = [(float(a), float(b)) for a, b in pts]
    if _aire_signee(pts) < 0:
        pts = pts[::-1]
    return m3.CrossSection([pts]).simplify(1e-4)


def _repere_profil(p: Piece) -> tuple[np.ndarray, float, float, float] | None:
    """Repère monde du profil (x corde, y envergure, z épaisseur, centré sur la pièce) et ses trois longueurs ; None
    si la pièce n'a pas les proportions d'une surface (épaisseur au plus 25 % de la corde)."""
    tl = p.taille_locale()
    ordre = np.argsort(tl)                     # épaisseur, corde, envergure
    ie, ic, isp = int(ordre[0]), int(ordre[1]), int(ordre[2])
    t, c, L = float(tl[ie]), float(tl[ic]), float(tl[isp])
    if t > 0.25 * c or t < 2.0:
        return None
    # bord d'attaque vers l'avant (−Y local) quand la corde suit Y, sinon vers −X
    P = np.zeros((3, 3))
    P[ic, 0], P[isp, 1], P[ie, 2] = 1.0, 1.0, 1.0
    if np.linalg.det(P) < 0:
        P[isp, 1] = -1.0
    M = np.eye(4)
    M[:3, :3] = P
    return p.repere() @ M, t, c, L


def galber(pieces: dict[str, Piece], style: dict[str, Any], decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """Section profilée pour les surfaces portantes fabriquées (ailes, empennages, dérives, safrans, quilles) :
    intrados plat pour une surface posée à plat, profil symétrique pour une surface dressée. Tout ce qui s'appuie
    sur une face (pièce voisine, tête de vis, écrou, composant) et les perçages gardent un méplat à pleine épaisseur
    sous leur empreinte élargie : ni appui ni filet ne perd de matière. Rend le bilan par pièce."""
    bilan: dict[str, Any] = {}
    if not style.get("engin"):
        return bilan
    m3 = manifold()
    for p in sorted(pieces.values(), key=lambda q: q.id):
        if p.origine != "fabrique" or p.final is None or p.forme != "bloc" or (p.parametres or {}).get("habillage"):
            continue
        if not est_portante(p):
            continue
        rep = _repere_profil(p)
        if rep is None:
            continue
        T, t, c, L = rep
        porteur = abs(float(T[2, 2])) > 0.9          # épaisseur verticale : surface posée à plat
        inv = np.linalg.inv(T)
        loc = p.final.transform(inv[:3, :4])
        boite_loc = m3.Manifold.cube((c + 2.0, L + 2.0, t), True)

        def prisme(sec):
            # section du plan (corde, épaisseur) extrudée sur l'envergure : (X, Y, Z) → (x = X, y = L/2 − Z, z = Y)
            return m3.Manifold.extrude(sec, L + 4.0).transform(
                np.array([[1.0, 0, 0, 0], [0, 0, -1.0, L / 2.0 + 2.0], [0, 1.0, 0, 0]]))

        # épaisseur minimale du procédé, avec une marge : la mesure se fait sur un maillage facetté
        e_min = 1.3 * float(normes.PROCEDES.get(p.procede, {}).get("paroi_min", 1.0))
        profil = prisme(_section_profil(c, t, porteur, e_min=e_min))
        marge = 1.0 + 0.15 * t
        meplats = []
        for face, partie in ((1.0, "sur"), (-1.0, "sous")):
            tranche = m3.Manifold.cube((c + 2.0, L + 2.0, 0.3), True).translate((0.0, 0.0, face * (t / 2.0 + 0.1)))
            empreintes = []
            for q in pieces.values():
                if q.id == p.id or q.final is None or q.final.is_empty() or (q.parametres or {}).get("habillage"):
                    continue
                contact = q.final.transform(inv[:3, :4]) ^ tranche
                if not contact.is_empty() and volume(contact) > 1e-4:
                    empreintes.append(contact.project())
            if p.usinages is not None and not p.usinages.is_empty():
                trous = p.usinages.transform(inv[:3, :4]) ^ boite_loc
                if not trous.is_empty():
                    empreintes.append(trous.project())
            if empreintes:
                zone = m3.CrossSection.batch_boolean(empreintes, m3.OpType.Add).offset(marge, m3.JoinType.Round, 2.0, 24)
                colonne = m3.Manifold.extrude(zone, t + 2.0).translate((0.0, 0.0, -t / 2.0 - 1.0))
                meplats.append(colonne ^ prisme(_section_profil(c, t, porteur, partie, e_min=e_min)))
        forme = m3.Manifold.batch_boolean([profil] + meplats, m3.OpType.Add) if meplats else profil
        # bouts libres arrondis en plan (saumons) : coins adoucis au quart de la corde ; un bout qui s'appuie sur une
        # pièce (emplanture d'une dérive, d'une aile en deux parties) garde son contour droit, comme sous un appui
        r = min(0.25 * c, 0.08 * L)
        plan = _ouverture(m3.CrossSection.square([c, L], True), r)
        for sens in (1.0, -1.0):
            bout = m3.Manifold.cube((c + 2.0, 0.3, t + 2.0), True).translate((0.0, sens * (L / 2.0 + 0.1), 0.0))
            if any(not (q.final.transform(inv[:3, :4]) ^ bout).is_empty() for q in pieces.values()
                   if q.id != p.id and q.final is not None and not q.final.is_empty()
                   and not (q.parametres or {}).get("habillage")):
                plan = plan + m3.CrossSection.square([c, L / 2.0], True).translate((0.0, sens * L / 4.0))
        if meplats:
            plan = plan + m3.Manifold.batch_boolean(meplats, m3.OpType.Add).project()
        forme = forme ^ m3.Manifold.extrude(plan, t + 2.0).translate((0.0, 0.0, -t / 2.0 - 1.0))
        apres = (loc ^ forme).simplify(1e-3)
        v0, v1 = volume(loc), volume(apres)
        if apres.is_empty() or v1 < 0.3 * v0 or v1 > 0.995 * v0:
            continue
        p.final = apres.transform(T[:3, :4])
        p.parametres = {**(p.parametres or {}), "galbe": "intrados plat" if porteur else "symétrique"}
        bilan[p.id] = {"profil": p.parametres["galbe"], "epaisseur_relative": round(t / c, 3),
                       "matiere_retiree": round(1.0 - v1 / v0, 3), "meplats": len(meplats)}
    if bilan:
        decisions.append({"sujet": "galbe", "decision": f"{len(bilan)} surface(s) portante(s) profilée(s)",
                          "raison": "aile, empennage, dérive ou safran réels ont une section profilée (bord d'attaque "
                                    "arrondi, bord de fuite effilé) : "
                                    + ", ".join(f"{k} {v['profil']} {round(100 * v['epaisseur_relative'], 1)} %"
                                                for k, v in bilan.items())
                                    + " ; méplats à pleine épaisseur sous chaque appui et perçage"})
    return bilan


# --------------------------------------------------------------------------- allègement des pièces plates

PROCEDES_POCHES = ("usinage", "decoupe_plaque", "impression_fdm", "impression_sls", "impression_resine", "moulage")


def _plate(p: Piece) -> bool:
    t = p.taille_locale()
    return p.forme == "bloc" and float(t[2]) <= 0.35 * float(min(t[0], t[1])) and float(t[2]) >= 1.0


def _zones_d_appui(p: Piece, pieces: dict[str, Piece], marge: float):
    """Empreintes (plan XY) de tout ce qui touche la pièce plate, élargies de la marge : appuis, têtes de vis,
    écrous, colonnes, composants posés. Les perçages de la pièce elle-même s'y ajoutent."""
    m3 = manifold()
    b = boite_englobante(p.final)
    zones = []
    for q in pieces.values():
        if q.id == p.id or q.final is None or q.final.is_empty():
            continue
        bq = boite_englobante(q.final)
        if np.any(bq[0] > b[1] + 1.0) or np.any(bq[1] < b[0] - 1.0):
            continue
        zones.append(_projection_xy(q.final))
    if p.usinages is not None and not p.usinages.is_empty():
        zones.append(_projection_xy(p.usinages ^ _boite_de(b, 0.5)))
    if not zones:
        return None
    return m3.CrossSection.batch_boolean(zones, m3.OpType.Add).offset(marge, m3.JoinType.Round, 2.0, 24)


def _boite_de(b: np.ndarray, marge: float):
    m3 = manifold()
    t = (b[1] - b[0]) + 2 * marge
    return m3.Manifold.cube(t.tolist(), True).translate(((b[0] + b[1]) / 2.0).tolist())


def motif_de_nervures(p: Piece, contour, largeur: float):
    """Nervures de la pièce : un bras (pièce longue) porte des nervures transversales en treillis (N alternés), une
    plaque un treillis triangulé à ±60° ; pas réglé sur la largeur utile pour des poches aux proportions d'usinage."""
    m3 = manifold()
    t = p.taille_locale()
    ang = math.radians(p.orientation_deg)
    u = np.array([math.cos(ang), math.sin(ang)])          # axe local x dans le plan monde
    v = np.array([-u[1], u[0]])
    c = np.asarray(p.centre[:2], float)
    L, W = float(t[0]), float(t[1])
    if W > L:
        L, W, u, v = W, L, v, -u
    bandes = []
    if L >= 2.6 * W:
        # treillis Warren le long du bras : diagonales alternées, pas ≈ largeur utile
        utile = max(W - 2 * largeur, 1.0)
        n = max(2, int(round(L / max(1.25 * utile, 1.0))))
        xs = np.linspace(-L / 2, L / 2, n + 1)
        for k in range(n):
            y0, y1 = (-W / 2, W / 2) if k % 2 == 0 else (W / 2, -W / 2)
            bandes.append(_bande(c + xs[k] * u + y0 * v, c + xs[k + 1] * u + y1 * v, largeur))
        # nervure médiane : rigidité en flexion dans le plan
    else:
        # plaque : treillis triangulé (trois familles de lignes à 0°, +60°, −60°)
        pas = max(min(L, W) / 3.0, 4.0 * largeur)
        R = math.hypot(L, W)
        for a in (0.0, 60.0, -60.0):
            ra = math.radians(a)
            d = math.cos(ra) * u + math.sin(ra) * v
            nrm = np.array([-d[1], d[0]])
            for k in range(-int(R / pas) - 1, int(R / pas) + 2):
                o = c + k * pas * nrm
                bandes.append(_bande(o - R * d, o + R * d, largeur))
    if not bandes:
        return None
    return m3.CrossSection.batch_boolean(bandes, m3.OpType.Add)


def alleger(pieces: dict[str, Piece], style: dict[str, Any], decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """Poches traversantes dans les pièces plates fabriquées, hors appuis et perçages. Rend le bilan par pièce."""
    bilan: dict[str, Any] = {}
    if not style.get("alleger"):
        return bilan
    m3 = manifold()
    for p in pieces.values():
        if p.origine != "fabrique" or p.final is None or not _plate(p) or p.procede not in PROCEDES_POCHES:
            continue
        if normes.MATIERES.get(p.matiere, {}).get("famille") == "bois":
            continue
        if (p.parametres or {}).get("habillage") or (p.parametres or {}).get("galbe"):
            continue
        t = p.taille_locale()
        e = float(t[2])
        b = boite_englobante(p.final)
        zc = float((b[0][2] + b[1][2]) / 2.0)
        contour = _section_xy(p.final, zc)
        if _cs_vide(contour):
            continue
        plein = m3.CrossSection.batch_boolean([poly for poly in [contour]], m3.OpType.Add)
        # rayon d'outil (congé des poches) et largeur de nervure : proportionnels à l'épaisseur, bornés par la fabrication
        w = float(min(t[0], t[1]))
        r_outil = max(1.0, min(3.0, 0.5 * e, 0.12 * w))
        nervure = max(1.5, min(5.0, 0.8 * e, 0.18 * w))
        bord = max(nervure, 0.12 * w)
        marge = max(2.0, e, nervure)
        interieur = plein.offset(-bord, m3.JoinType.Round, 2.0, 24)
        appuis = _zones_d_appui(p, pieces, marge)
        libre = interieur - appuis if appuis is not None else interieur
        motif = motif_de_nervures(p, plein, nervure)
        if motif is not None:
            libre = libre - motif
        libre = _ouverture(libre, r_outil)
        # poches trop petites pour valoir un passage d'outil : écartées
        polys = [m3.CrossSection([poly]) for poly in libre.to_polygons()]
        a_min = max(12.0 * r_outil * r_outil, 0.01 * float(t[0] * t[1]))
        polys = [q for q in polys if q.area() >= a_min]
        if not polys:
            continue
        libre = m3.CrossSection.batch_boolean(polys, m3.OpType.Add)
        poches = m3.Manifold.extrude(libre, e + 2.0).translate((0.0, 0.0, float(b[0][2]) - 1.0))
        apres = p.final - poches
        if apres.is_empty() or len(apres.decompose()) != 1:
            continue
        v0, v1 = volume(p.final), volume(apres)
        gain = 1.0 - v1 / max(v0, 1e-9)
        if gain < 0.04:
            continue
        p.final = apres
        p.usinages = poches if p.usinages is None else (p.usinages + poches)
        bilan[p.id] = {"poches": len(polys), "masse_retiree_pct": round(100.0 * gain, 1), "nervure_mm": round(nervure, 1),
                       "rayon_outil_mm": round(r_outil, 1)}
    if bilan:
        moy = sum(x["masse_retiree_pct"] for x in bilan.values()) / len(bilan)
        decisions.append({"sujet": "allègement", "decision": f"{len(bilan)} pièce(s) plate(s) évidée(s), "
                          f"{moy:.0f} % de matière retirée en moyenne",
                          "raison": "poches traversantes hors des appuis et perçages (marge ≥ épaisseur), nervures en "
                                    "treillis, congés au rayon d'outil : silhouette d'une pièce découpée réelle et "
                                    "masse en moins ; contrôles refaits sur la pièce évidée"})
    return bilan


# --------------------------------------------------------------------------- détourage arrondi

def _protegees(p: Piece, pieces: dict[str, Piece], marge: float):
    """Ce qu'un détourage ne doit jamais entamer : empreintes (plan XY) de la quincaillerie et des composants qui
    touchent la pièce, et ses propres perçages, élargies de la marge. Les pièces fabriquées voisines sont jugées à part
    (surface d'appui conservée)."""
    m3 = manifold()
    b = boite_englobante(p.final)
    zones = []
    for q in pieces.values():
        if q.id == p.id or q.final is None or q.final.is_empty() or q.origine == "fabrique":
            continue
        bq = boite_englobante(q.final)
        if np.any(bq[0] > b[1] + 1.0) or np.any(bq[1] < b[0] - 1.0):
            continue
        zones.append(_projection_xy(q.final))
    if p.usinages is not None and not p.usinages.is_empty():
        zones.append(_projection_xy(p.usinages ^ _boite_de(b, 0.5)))
    if not zones:
        return None
    return m3.CrossSection.batch_boolean(zones, m3.OpType.Add).offset(marge, m3.JoinType.Round, 2.0, 24)


def _appuis_fabriques(p: Piece, pieces: dict[str, Piece]) -> list[Any]:
    """Empreintes (plan XY) des pièces fabriquées qui touchent la pièce."""
    b = boite_englobante(p.final)
    out = []
    for q in pieces.values():
        if q.id == p.id or q.origine != "fabrique" or q.final is None or q.final.is_empty():
            continue
        if (q.parametres or {}).get("habillage"):
            continue
        bq = boite_englobante(q.final)
        if np.any(bq[0] > b[1] + 0.05) or np.any(bq[1] < b[0] - 0.05):
            continue
        out.append(_projection_xy(q.final))
    return out


def _aire_signee(poly) -> float:
    q = np.asarray(poly, float)
    return 0.5 * float(np.sum(q[:, 0] * np.roll(q[:, 1], -1) - np.roll(q[:, 0], -1) * q[:, 1]))


def _pleine(cs):
    """Section sans ses trous : réunion des seuls contours extérieurs (sens direct)."""
    m3 = manifold()
    ext = [m3.CrossSection([poly]) for poly in cs.to_polygons() if _aire_signee(poly) > 0]
    return m3.CrossSection.batch_boolean(ext, m3.OpType.Add) if ext else cs


def detourer(pieces: dict[str, Piece], style: dict[str, Any], decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """Coins arrondis au détourage des pièces fabriquées (plaques, barres, blocs posés à plat) : une pièce découpée,
    fraisée, imprimée ou moulée réelle n'a pas d'angle vif en plan (sécurité, amorce de fissure, aspect). Le rayon suit
    la taille de la pièce ; un coin n'est arrondi que s'il n'entame ni perçage, ni quincaillerie, ni composant, et que
    chaque appui sur une pièce voisine garde au moins 95 % de sa surface. Les contrôles sont refaits sur la pièce
    détourée."""
    bilan: dict[str, Any] = {}
    if not style.get("alleger"):
        return bilan
    m3 = manifold()
    candidats: dict[str, tuple[float, Any, np.ndarray, np.ndarray]] = {}
    for p in pieces.values():
        if p.origine != "fabrique" or p.final is None or p.forme != "bloc" or (p.parametres or {}).get("habillage") \
                or (p.parametres or {}).get("galbe"):
            continue
        b = boite_englobante(p.final)
        t = b[1] - b[0]
        w = float(min(t[0], t[1]))
        if w < 4.0:
            continue
        zc = float((b[0][2] + b[1][2]) / 2.0)
        contour = _section_xy(p.final, zc)
        proj = _projection_xy(p.final)
        if _cs_vide(contour) or abs(contour.area() - proj.area()) > 0.05 * proj.area():
            continue                      # section variable en hauteur : pas une pièce détourée à plat
        proj = _pleine(proj).simplify(0.005)   # seul le contour extérieur se détoure : les perçages restent tels quels
        protegees = _protegees(p, pieces, max(1.0, 0.1 * w))
        appuis = [(a, (a ^ proj).area()) for a in _appuis_fabriques(p, pieces)]
        r = max(1.0, min(12.0, 0.18 * w))
        retenu = None
        while r >= 1.0:
            arrondi = _ouverture(proj, r)
            enleve = proj - arrondi
            if enleve.area() < 1e-3:
                break
            ok = protegees is None or (enleve ^ protegees).area() < 0.5
            ok = ok and all(a0 < 1e-6 or (a ^ arrondi).area() >= 0.95 * a0 for a, a0 in appuis)
            if ok:
                retenu = (r, enleve)
                break
            r *= 0.6
        if retenu is None:
            continue
        candidats[p.id] = (retenu[0], proj, b, t)
    # les instances d'une même pièce (motif) gardent le même rayon : le plus petit admis parmi elles
    groupes: dict[str, float] = {}
    for pid, (r, *_r) in candidats.items():
        g = pieces[pid].base_id or pid
        groupes[g] = min(r, groupes.get(g, r))
    for pid, (_r0, proj, b, t) in candidats.items():
        p = pieces[pid]
        r = groupes[p.base_id or pid]
        # outil = couronne autour de la pièce moins le contour arrondi élargi de 0,02 mm : il ne frôle jamais les côtés
        # droits (aucune face confondue, aucune lamelle), seuls les coins tombent
        outil = proj.offset(2.0, m3.JoinType.Miter, 2.0) - _ouverture(proj, r).offset(0.02, m3.JoinType.Round, 2.0, 24)
        coupe = m3.Manifold.extrude(outil, float(t[2]) + 2.0).translate((0.0, 0.0, float(b[0][2]) - 1.0))
        apres = p.final - coupe
        if apres.is_empty() or len(apres.decompose()) != 1:
            continue
        p.final = apres
        bilan[p.id] = {"rayon_mm": round(r, 1)}
    if bilan:
        rs = sorted({x["rayon_mm"] for x in bilan.values()})
        decisions.append({"sujet": "détourage", "decision": f"{len(bilan)} pièce(s) aux coins arrondis "
                          f"(rayons {', '.join(f'{x:g}' for x in rs)} mm)",
                          "raison": "aucune pièce découpée ou fraisée réelle n'a d'angle vif en plan ; coins gardés vifs "
                                    "là où ils portent un perçage, de la quincaillerie, un composant ou un appui"})
    return bilan


# --------------------------------------------------------------------------- carénage

JEU_COQUE = 3.0          # jeu entre la coque et ce qu'elle couvre (vibrations, câbles, tolérance de moulage)
ROULANTES = {"roue"}     # leur passage de roue garde le débattement (braquage, suspension) : 8 % du diamètre
JOUR_LEVRE = 0.4         # jour entre la lèvre de la coque et le porteur : la coque s'appuie sur ses seuls bossages
# Composants qu'on manipule, qu'on regarde ou qui regardent dehors : la coque ne les recouvre pas, elle s'ouvre sur
# eux (fenêtre d'écran, passage de manche, de bouton, d'antenne, d'objectif), dans le sens où ils travaillent.
AFFLEURANTES_DESSUS = {"joystick", "ecran", "interrupteur", "bouton_poussoir", "antenne"}
AFFLEURANTES_AVANT = {"camera", "capteur_ultrason"}      # visent l'avant de leur repère (−Y local)


def _epaisseur_coque(procede: str) -> float:
    """Paroi d'une coque selon le procédé : 2 mm injecté ou imprimé FDM (deux à trois cordons), 1,6 mm en résine/SLS."""
    return {"impression_resine": 1.6, "impression_sls": 1.6}.get(procede, 2.0)


def _matiere_coque(graphe: dict[str, Any], porteur: Piece) -> tuple[str, str]:
    """Matière et procédé de la coque : le polymère et le procédé de la lecture s'ils en sont, sinon ABS moulé."""
    for p in graphe.get("pieces", []):
        if p.get("origine") == "fabrique" and normes.MATIERES.get(p.get("matiere"), {}).get("famille") == "polymere" \
                and str(p.get("procede", "")).startswith(("impression", "moulage")):
            return p["matiere"], p["procede"]
    return "abs", "moulage"


def _local(porteur: Piece, sens: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """Repère local d'une face du porteur (sens +1 : face supérieure, −1 : face inférieure ; z local sortant de la
    face, origine au centre de la face, axes du contour) : matrices monde→local et local→monde."""
    from application.engineering_assembly import rotation_z, translation
    b = boite_englobante(porteur.solide)
    o = np.array([porteur.centre[0], porteur.centre[1], b[1][2] if sens > 0 else b[0][2]])
    M = translation(o) @ rotation_z(porteur.orientation_deg)
    if sens < 0:
        M = M @ np.diag([1.0, -1.0, -1.0, 1.0])
    return np.linalg.inv(M), M


def _coins_locaux(b: np.ndarray, Minv: np.ndarray) -> np.ndarray:
    pts = np.array([[x, y, z, 1.0] for x in (b[0][0], b[1][0]) for y in (b[0][1], b[1][1]) for z in (b[0][2], b[1][2])])
    return (Minv @ pts.T).T[:, :3]


# Tube d'étambot (stern tube) : alésage au jeu tournant de l'usinage, garni de graisse marine ; paroi de 2,5 mm ;
# il dépasse de la peau intérieure de 3 diamètres d'arbre (au moins 12 mm) pour guider l'arbre et retenir la graisse.
JEU_ETAMBOT = 0.15
PAROI_ETAMBOT = 2.5


# Sources de chaleur qu'une coque fermée doit aérer : moteurs sans balais et pas à pas, et les cartes de puissance
# (variateur/ESC, driver de moteur, régulateur, alimentation, chargeur) reconnues à leur nom ou à leur fonction.
CHAUDES = {"moteur_brushless", "moteur_pas_a_pas"}
_MOTS_PUISSANCE = ("variateur", "esc", "driver", "pont en h", "regulateur", "alimentation", "chargeur", "convertisseur",
                   "controleur moteur", "contrôleur moteur", "puissance")
FENTE_LARGEUR = 2.0          # mm : laisse passer l'air, arrête un doigt et la plupart des vis tombées
FENTE_PAS = 4.0


def est_source_de_chaleur(q: Piece) -> bool:
    if q.categorie in CHAUDES:
        return True
    t = _texte(q.nom, q.fonction, q.id.replace("_", " "))
    return q.categorie == "carte_electronique" and any(f" {m} " in t for m in _MOTS_PUISSANCE)


def aerations(coque, sens: int, couverts: list[str], pieces: dict[str, Piece], nautique: bool,
              paroi: float) -> tuple[list, list[dict[str, Any]]]:
    """Fentes d'aération d'une coque en face de chaque source de chaleur qu'elle couvre (est_source_de_chaleur).

    Face la plus discrète : une coque de dessous s'ouvre vers le bas (sous le composant) ; une coque de dessus par le
    flanc le plus proche du composant (jamais le dessus, la face qu'on regarde). Une carène ou un fuseau n'est jamais
    percé (eau, écoulement) : leur aération passe par le pont ou l'écoutille. Une fente qui rencontrerait une autre
    pièce ou un bossage (plus de matière que la paroi) est abandonnée."""
    m3 = manifold()
    if nautique:
        return [], []
    bc = boite_englobante(coque)
    portee = float(np.linalg.norm(bc[1] - bc[0])) + 10.0
    fentes, bilan = [], []
    for x in couverts:
        q = pieces[x]
        if q.solide is None or not est_source_de_chaleur(q):
            continue
        bq = boite_englobante(q.solide)
        cq = 0.5 * (bq[0] + bq[1])
        cote = 1.0 if cq[0] >= 0.5 * (bc[0][0] + bc[1][0]) else -1.0
        flancs = [(np.array([cote, 0.0, 0.0]), "flanc " + ("droit" if cote > 0 else "gauche"), 1, 2),
                  (np.array([0.0, 1.0, 0.0]), "arrière", 0, 2),
                  (np.array([-cote, 0.0, 0.0]), "flanc " + ("gauche" if cote > 0 else "droit"), 1, 2)]
        # de la plus discrète à la plus visible ; le dessus d'une coque de dessus en dernier recours, jamais l'avant
        candidats = ([(np.array([0.0, 0.0, -1.0]), "dessous", 1, 0)] + flancs) if sens < 0 else \
            flancs + [(np.array([0.0, 0.0, 1.0]), "dessus", 1, 0)]
        for u, face, axe_long, axe_pas in candidats:
            k = int(np.argmax(np.abs(u)))
            depart = (bq[1][k] if u[k] > 0 else bq[0][k]) + u[k] * 0.5 * JEU_COQUE
            L = 0.7 * float(bq[1][axe_long] - bq[0][axe_long])
            W = 0.7 * float(bq[1][axe_pas] - bq[0][axe_pas])
            n = min(int(W // FENTE_PAS) + 1, 8)
            if L < 6.0 or n < 2:
                continue
            retenues = []
            for i in range(n):
                c = cq.copy()
                c[axe_pas] += (i - (n - 1) / 2.0) * FENTE_PAS
                taille = np.zeros(3)
                taille[axe_long], taille[axe_pas], taille[k] = L, FENTE_LARGEUR, portee
                c[k] = depart + u[k] * portee / 2.0
                prisme = m3.Manifold.cube(tuple(float(t) for t in taille), True).translate(tuple(float(v) for v in c))
                if any(p.id != q.id and p.solide is not None and not (p.solide ^ prisme).is_empty()
                       for p in pieces.values() if not p.est_quincaillerie):
                    continue
                v = volume(coque ^ prisme)
                # seulement la paroi (oblique comprise) : un bossage, une lèvre ou une nervure donnerait plus de matière
                if v < 1e-6 or v > L * FENTE_LARGEUR * paroi * 3.0:
                    continue
                retenues.append(prisme)
            # une grille d'au moins 2 fentes, et au moins la moitié de ce qui était prévu : sinon la face suivante
            if len(retenues) >= max(2, n // 2):
                fentes.extend(retenues)
                bilan.append({"piece": q.id, "fentes": len(retenues), "largeur_mm": FENTE_LARGEUR, "longueur_mm": L,
                              "face": face})
                break
    return fentes, bilan


def joint_de_carene(coque, sens: int) -> dict[str, Any]:
    """Cordon d'étanchéité du plan de joint carène / pont : mousse EPDM adhésive à cellules fermées, posée sur la
    lèvre et comprimée d'environ 30 % par les vis. Longueur : périmètre de la lèvre (tranche juste sous le plan)."""
    b = boite_englobante(coque)
    longueur = 0.0
    # la lèvre est sous le sommet des bossages (jour d'assise) : la plus grande tranche des 6 premiers millimètres
    for dz in np.arange(0.3, 6.0, 0.5):
        z = float(b[1][2]) - dz if sens < 0 else float(b[0][2]) + dz
        for c in coque.slice(z).to_polygons():
            c = np.asarray(c, dtype=float)
            if len(c) > 2:
                longueur = max(longueur, float(np.sum(np.linalg.norm(np.roll(c, -1, axis=0) - c, axis=1))))
    return {"designation": "cordon EPDM adhésif à cellules fermées 3 × 2 mm", "longueur_mm": round(longueur, 0),
            "compression": 0.3}

# Organes d'usage du dossier regroupés sur un panneau de service (charge, équilibrage, programmation, marche/arrêt)
ORGANES_PANNEAU = ("port de charge", "prise d'équilibrage", "port de programmation", "commande marche/arrêt")
MARGE_PORT = 4.0             # mm entre deux ouvertures et autour du panneau


def ports_de_service(coque, sens: int, couverts: list[str], pieces: dict[str, Piece], nautique: bool, paroi: float,
                     organes: list[dict[str, Any]]) -> tuple[list, list[dict[str, Any]]]:
    """Ouvertures des organes d'usage dans la paroi la plus discrète d'une coque, en face du composant servi (la
    batterie qu'on charge, sinon la carte qu'on programme) : arrière, puis flancs, puis dessous ; jamais l'avant ni le
    dessus (l'arrêt d'urgence seul va dessus, visible). Comme une fente d'aération, une ouverture n'est retenue que si
    elle ne traverse que la paroi et ne rencontre aucune autre pièce. Une carène n'est jamais percée sous l'eau : son
    panneau passe par le pont."""
    from application import engineering_catalogue as cat
    m3 = manifold()
    if not organes or nautique:
        return [], []
    cibles = [pieces[x] for x in couverts if pieces[x].solide is not None]
    servi = next((q for q in cibles if q.categorie in A_ATTEINDRE), None) or \
        next((q for q in cibles if q.categorie == "carte_electronique"), None)
    if servi is None:
        return [], []
    bc = boite_englobante(coque)
    portee = float(np.linalg.norm(bc[1] - bc[0])) + 10.0
    bq = boite_englobante(servi.solide)
    cq = 0.5 * (bq[0] + bq[1])
    trous, bilan = [], []

    def essayer(u, axe_long, axe_pas, l, h, centre_long=None, forme="rect"):
        k = int(np.argmax(np.abs(u)))
        c = cq.copy()
        if centre_long is not None:
            c[axe_long] = centre_long
        depart = (bq[1][k] if u[k] > 0 else bq[0][k]) + u[k] * 0.5 * JEU_COQUE
        taille = np.zeros(3)
        taille[axe_long], taille[axe_pas], taille[k] = l, h, portee
        c[k] = depart + u[k] * portee / 2.0
        if forme == "rond":            # perçage rond (interrupteur, arrêt d'urgence) d'axe u
            prisme = m3.Manifold.cylinder(portee, l / 2.0, l / 2.0, 48, True)
            prisme = prisme.rotate((0.0, 90.0, 0.0) if k == 0 else (90.0, 0.0, 0.0) if k == 1 else (0.0, 0.0, 0.0))
            prisme = prisme.translate(tuple(float(v) for v in c))
        else:
            prisme = m3.Manifold.cube(tuple(float(t) for t in taille), True).translate(tuple(float(v) for v in c))
        if any(p.solide is not None and not (p.solide ^ prisme).is_empty()
               for p in pieces.values() if not p.est_quincaillerie):
            return None
        v = volume(coque ^ prisme)
        if v < 1e-6 or v > l * h * paroi * 3.0:
            return None
        paroi_c = c.copy()
        # centre sur la face extérieure de la paroi : premier point de la coque le long de u, depuis le composant
        bi = boite_englobante(coque ^ prisme)
        paroi_c[k] = bi[1][k] if u[k] > 0 else bi[0][k]
        return prisme, paroi_c

    candidats = [(np.array([0.0, 1.0, 0.0]), "arrière", 0, 2), (np.array([1.0, 0.0, 0.0]), "flanc droit", 1, 2),
                 (np.array([-1.0, 0.0, 0.0]), "flanc gauche", 1, 2)] + \
        ([(np.array([0.0, 0.0, -1.0]), "dessous", 1, 0)] if sens < 0 else [])
    panneau = [(o, *cat.face_organe(o)) for o in organes if o["organe"] in ORGANES_PANNEAU and cat.face_organe(o)]
    if panneau:
        l_tot = sum(t[1][0] for t in panneau) + MARGE_PORT * (len(panneau) - 1)
        for u, face, axe_long, axe_pas in candidats:
            ok_all, res = True, []
            x = cq[axe_long] - l_tot / 2.0
            for o, (l, h), forme in panneau:
                r = essayer(u, axe_long, axe_pas, l, h, centre_long=x + l / 2.0, forme=forme)
                if r is None:
                    ok_all = False
                    break
                res.append((o, l, h, forme, r))
                x += l + MARGE_PORT
            if ok_all:
                for o, l, h, forme, (prisme, c) in res:
                    trous.append(prisme)
                    bilan.append({"fonction": o["organe"], "ref": o.get("ref"), "ouverture_mm": [round(l, 1), round(h, 1)],
                                  "forme": forme, "centre_mm": [round(float(v), 2) for v in c], "normale": [float(v) for v in u],
                                  "face": face, "piece_servie": servi.id, "ok": True})
                break
        else:
            bilan += [{"fonction": o["organe"], "ref": o.get("ref"), "ouverture_mm": [round(l, 1), round(h, 1)],
                       "piece_servie": servi.id, "ok": False} for o, (l, h), _ in panneau]
    au = next((o for o in organes if o["organe"] == "arrêt d'urgence"), None)
    if au is not None and sens > 0:
        # emplacement réservé et vérifié (paroi seule, rien dessous) ; le perçage Ø22 n'est fait que lorsque le bouton
        # est modélisé dans l'assemblage, pour ne jamais livrer un trou nu
        d = cat.TROU_ARRET_URGENCE_MM
        r = essayer(np.array([0.0, 0.0, 1.0]), 0, 1, d, d, forme="rond")
        bilan.append({"fonction": "arrêt d'urgence", "ref": au.get("ref"), "ouverture_mm": [d, d], "forme": "rond",
                      "normale": [0.0, 0.0, 1.0], "face": "dessus", "piece_servie": servi.id, "ok": r is not None,
                      "percage": "au montage (bouton non modélisé)",
                      **({"centre_mm": [round(float(v), 2) for v in r[1]]} if r is not None else {})})
    return trous, bilan


# Liaisons qu'on défait sans casser (une coque ou une trappe qu'on dépose pour atteindre ce qu'elle couvre)
LIAISONS_DEMONTABLES = {"vis", "boulon_ecrou", "clip", "aimant", "sangle", "loquet", "charniere", "fournisseur",
                        "ecrou_arbre"}
# Composants qu'on doit pouvoir atteindre en usage : la batterie (débrancher, charger, remplacer)
A_ATTEINDRE = {"batterie_lipo"}


def controle_acces(pieces: dict[str, Piece], resultats) -> dict[str, Any]:
    """Chaque point de service reste accessible à l'utilisateur, sans rien casser.

    - Batterie : soit à l'air libre, soit sous des coques qu'on dépose (toutes leurs liaisons démontables) ; et
      elle-même tenue par une liaison démontable (sangle, vis, clip) pour être remplacée.
    - Composant affleurant (manche, écran, interrupteur, bouton, caméra) : son ouverture dans la coque existe (le
      rayon de sa face d'usage sort sans toucher de coque).
    - Source de chaleur enfermée dans une coque non nautique : la coque porte des aérations face à elle.
    Rend ok, la liste des points et un remède par point manquant."""
    coques = [p for p in pieces.values() if (p.parametres or {}).get("habillage") == "coque"]
    par_piece: dict[str, list[Any]] = {}
    for r in resultats or []:
        for x in r.entre:
            par_piece.setdefault(x, []).append(r)
    demontable = lambda pid: all(r.type in LIAISONS_DEMONTABLES for r in par_piece.get(pid, []))
    points, manques = [], []
    for q in pieces.values():
        if q.est_quincaillerie or q.final is None:
            continue
        sous = [c for c in coques if q.id in (c.parametres.get("couverts") or [])]
        if q.categorie in A_ATTEINDRE:
            # une trappe clipsée en face de la batterie dispense de déposer la coque qui la porte
            trappes = [t for t in pieces.values() if (t.parametres or {}).get("habillage") == "trappe"
                       and q.id in (t.parametres.get("couverts") or []) and demontable(t.id) and par_piece.get(t.id)]
            if trappes:
                portees = {t.parametres["coque"] for t in trappes}
                sous = [c for c in sous if c.id not in portees] + trappes
            fermees = [c.id for c in sous if not demontable(c.id)]
            # une carène qu'on dépose doit refermer étanche : cordon au plan de joint
            sans_joint = [c.id for c in sous if c.parametres.get("forme") == "carene" and not c.parametres.get("joint")]
            fermees += sans_joint
            ok = not fermees and demontable(q.id)
            acces = "à l'air libre" if not sous else ", ".join(
                ("ouverture sans outil de " if c.parametres.get("habillage") == "trappe" else "dépose de ") + c.id
                for c in sous)
            points.append({"piece": q.id, "service": "remplacer et charger", "acces": acces, "ok": ok})
            if not ok:
                manques.append(f"{q.id} : inaccessible ({'coque non démontable ' + ', '.join(fermees) if fermees else 'fixée à demeure'})"
                               " ; fixe la coque par vis ou clips, ou ménage une trappe, et tiens la batterie par une sangle")
        if q.categorie in AFFLEURANTES_DESSUS | AFFLEURANTES_AVANT and sous:
            if q.categorie in AFFLEURANTES_DESSUS:
                u = np.array([0.0, 0.0, 1.0])
            else:
                u = -np.asarray(q.repere())[:3, 1]
            b = boite_englobante(q.final)
            c = 0.5 * (b[0] + b[1])
            k = int(np.argmax(np.abs(u)))
            c[k] = b[1][k] if u[k] > 0 else b[0][k]
            libre = True
            for co in sous:
                bb = boite_englobante(co.final)
                fin = c + u * (float(np.linalg.norm(bb[1] - bb[0])) + 10.0)
                if co.final.ray_cast(tuple(map(float, c + u * 0.01)), tuple(map(float, fin))):
                    libre = False
            points.append({"piece": q.id, "service": "manœuvrer ou voir", "acces": "ouverture de la coque", "ok": libre})
            if not libre:
                manques.append(f"{q.id} : sa face d'usage est fermée par la coque ; ouvre la coque en face de lui")
        if est_source_de_chaleur(q) and sous:
            aere = [c.id for c in sous if c.parametres.get("forme") in ("carene", "fuseau")
                    or any(a["piece"] == q.id for a in c.parametres.get("aerations") or [])]
            ok = len(aere) == len(sous)
            points.append({"piece": q.id, "service": "évacuer sa chaleur", "acces": "aérations" if ok else "aucune", "ok": ok})
            if not ok:
                manques.append(f"{q.id} chauffe enfermé sans aération : rapproche-le d'une paroi libre (dessous, flanc) "
                               "pour que la coque y porte des fentes")
    # organes d'usage percés dans les coques (ports, marche/arrêt, arrêt d'urgence) : liste `acces` du dossier
    organes = [dict(p, coque=c.id) for c in coques for p in (c.parametres.get("ports") or [])]
    for o in organes:
        points.append({"piece": o.get("piece_servie"), "service": o["fonction"], "acces": o.get("face") or "aucune",
                       "ok": o["ok"]})
        if not o["ok"]:
            manques.append(f"{o['fonction']} : aucune paroi libre de la coque en face de {o.get('piece_servie')} ; "
                           "rapproche ce composant d'un flanc ou de l'arrière de la coque")
    return {"ok": not manques, "points": points, "organes": organes, **({"remedes": manques} if manques else {})}


def _est_arbre(q: Piece) -> bool:
    """Arbre de transmission fabriqué : cylindre plein, élancé (longueur ≥ 6 diamètres)."""
    return q.origine == "fabrique" and q.forme == "cylindre" and q.categorie is None \
        and float(q.dims[-1]) >= 6.0 * float(q.dims[0])


def tube_etambot(coque, enveloppe, q: Piece, pieces: dict[str, Piece]) -> dict[str, Any] | None:
    """Tube d'étambot d'un arbre q qui traverse la coque : renfort tubulaire autour de l'arbre, de la peau extérieure
    vers l'intérieur, et son alésage. `enveloppe` : la carène pleine (pour ne pas dépasser dehors)."""
    from application.engineering_assembly import _segments_sur_axe, rotation_z
    from application.engineering_mates import cyl_entre
    k = "xyz".index(q.axe)
    u = rotation_z(q.orientation_deg)[:3, :3] @ np.eye(3)[k]
    c = np.asarray(q.centre, dtype=float)
    L, D = float(q.dims[-1]), float(q.dims[0])
    segs = _segments_sur_axe(coque, c, u, float(c @ u) - L, float(c @ u) + L)
    t0, t1 = float(c @ u) - L / 2.0, float(c @ u) + L / 2.0
    murs = [(a, b) for a, b in segs if b > t0 - 1e-6 and a < t1 + 1e-6]
    if not murs:
        return None
    a, b = min(murs, key=lambda m: abs(0.5 * (m[0] + m[1]) - float(c @ u)) * -1.0)   # la paroi la plus loin du milieu
    sens = 1.0 if 0.5 * (a + b) > float(c @ u) else -1.0           # du milieu de l'arbre vers la paroi
    dedans = (a if sens > 0 else b) - sens * max(12.0, 3.0 * D)
    dehors = b if sens > 0 else a
    pt = lambda x: c + u * (x - float(c @ u))
    r_a = D / 2.0 + JEU_ETAMBOT
    tube = cyl_entre(pt(dedans), pt(dehors), r_a + PAROI_ETAMBOT) ^ enveloppe
    # le tube ne doit toucher aucune autre pièce (chaise, moteur) : raccourci sinon
    for p in pieces.values():
        if p.id != q.id and p.solide is not None and not (p.solide ^ tube).is_empty():
            return None
    alesage = cyl_entre(pt(dedans - sens * 1.0), pt(dehors + sens * 5.0), r_a)
    return {"tube": tube, "alesage": alesage, "diametre_arbre_mm": D, "alesage_mm": round(2 * r_a, 2),
            "longueur_mm": round(abs(dehors - dedans), 1)}


def _sommets_locaux(solide, jeu: float, Minv: np.ndarray) -> np.ndarray:
    """Sommets de l'enveloppe convexe d'une pièce élargie du jeu, dans le repère local de la coque. Pour une carène ou
    un fuseau (sections en V ou en U), les coins de la boîte englobante d'une pièce ronde (moteur, roue, arbre)
    tombent hors de la pièce là où le fond se relève : la coque se creusait pour loger du vide (run du 06/12 : 4 mm de
    creux et de tirant d'eau de trop sous un moteur Ø28). L'enveloppe convexe suffit : le volume intérieur est convexe."""
    m3 = manifold()
    pts = np.asarray(m3.Manifold.hull(solide).to_mesh().vert_properties, dtype=float)[:, :3]
    # élargie du jeu dans 26 directions unitaires (et non aux coins d'un cube, qui gonflent de jeu·√3 en diagonale)
    dirs = np.array([(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if (x, y, z) != (0, 0, 0)], dtype=float)
    dirs = dirs / np.linalg.norm(dirs, axis=1)[:, None] / math.cos(math.radians(22.5))
    pts = (pts[:, None, :] + jeu * dirs[None, :, :]).reshape(-1, 3)
    pts = np.asarray(m3.Manifold.hull_points(pts.tolist()).to_mesh().vert_properties, dtype=float)[:, :3]
    return (Minv @ np.c_[pts, np.ones(len(pts))].T).T[:, :3]


def galbe(v, profile: bool = True):
    """Galbe longitudinal d'une coque : hauteur relative selon v = y/b (−1 = avant, face avant −Y du repère de
    conception). Nez abaissé de 35 %, poupe de 12 % : silhouette en goutte qui donne un sens à l'objet. Fonction
    concave : la forme reste convexe en z/H, et sa plus grande valeur sur une boîte est en un coin."""
    v = np.clip(np.asarray(v, dtype=float), -1.0, 1.0)
    if not profile:
        return np.ones_like(v)
    return 1.0 - 0.35 * ((1.0 - v) / 2.0) ** 2 - 0.12 * ((1.0 + v) / 2.0) ** 4


def superellipsoide(a: float, b: float, H: float, n: float, m: float, z_bas: float = 0.0, anneaux: int = 22,
                    secteurs: int = 96, profile: bool = False):
    """Dôme superellipsoïdal fermé : |x/a|^n + |y/b|^n + (z/H)^m ≤ 1 pour z ≥ 0, prolongé à section constante jusqu'à
    z_bas (< 0). n règle la carrure du plan (2 ellipse, 4 rectangle adouci), m l'arrondi du sommet."""
    import trimesh
    m3 = manifold()
    phi = np.linspace(0.0, 2 * math.pi, secteurs, endpoint=False)
    c, s = np.cos(phi), np.sin(phi)
    ux = np.sign(c) * np.abs(c) ** (2.0 / n)
    uy = np.sign(s) * np.abs(s) ** (2.0 / n)
    # anneaux resserrés vers le sommet (là où la courbure est forte)
    t = np.sin(np.linspace(0.0, math.pi / 2, anneaux)) ** 1.0
    zs = H * t[:-1]
    echelles = (1.0 - (zs / H) ** m) ** (1.0 / n)
    sommets = [np.stack([a * ux, b * uy, np.full_like(ux, z_bas)], axis=1)]
    for z, k in zip(zs, echelles):
        sommets.append(np.stack([a * k * ux, b * k * uy, np.full_like(ux, z)], axis=1))
    V = np.concatenate(sommets + [np.array([[0.0, 0.0, H], [0.0, 0.0, z_bas]])])
    if profile:
        haut = V[:, 2] > 0
        V[haut, 2] = V[haut, 2] * galbe(V[haut, 1] / b)
    S = secteurs
    nb = len(sommets)
    i_haut, i_bas = len(V) - 2, len(V) - 1
    F = []
    for r in range(nb - 1):
        for j in range(S):
            a0, a1 = r * S + j, r * S + (j + 1) % S
            b0, b1 = a0 + S, a1 + S
            F += [[a0, a1, b1], [a0, b1, b0]]
    for j in range(S):
        F.append([(nb - 1) * S + j, (nb - 1) * S + (j + 1) % S, i_haut])
        F.append([(j + 1) % S, j, i_bas])
    msh = trimesh.Trimesh(V, np.array(F), process=True)
    if msh.volume < 0:
        msh.invert()
    return m3.Manifold(m3.Mesh(vert_properties=np.asarray(msh.vertices, np.float32),
                               tri_verts=np.asarray(msh.faces, np.uint32)))


# --------------------------------------------------------------------------- carène (engin nautique)
# Coque de dessous d'un bateau : sections en V à bouchains (angle de relevé ≈ 20°), muraille verticale, étrave effilée
# vers l'avant, tableau arrière droit. Repère local de la face de dessous : z vers le bas (profondeur), avant en +y
# (le retournement de la face inverse y). Largeur et creux relatifs concaves le long de y : la carène est convexe,
# ses coins suffisent à vérifier qu'une boîte y loge (comme pour le dôme).

def carene_profil(v, entree: float = 0.15):
    """(largeur relative, creux relatif) à la station v = y/b (−1 tableau arrière, +1 étrave). `entree` : station où
    l'étrave commence à s'effiler (0,15 fine, 0,75 avant plein de vedette ou de remorqueur)."""
    v = np.clip(np.asarray(v, dtype=float), -1.0, 1.0)
    t = np.clip((v - entree) / (1.0 - entree), 0.0, 1.0)
    largeur = np.sqrt(np.maximum(1.0 - t ** 2, 0.0)) * 0.97 + 0.03
    creux = 1.0 - 0.55 * np.clip((v - 0.35) / 0.65, 0.0, 1.0) ** 2 - 0.08 * np.clip(-v - 0.6, 0.0, 1.0) / 0.4
    return largeur, creux


_SECTION_V = ((0.0, 1.0), (0.80, 0.56), (1.0, 0.34), (1.0, 0.0))     # (|x|/w, z/d) : quille, bouchain, muraille, pont
# Angle de relevé du fond (deadrise) d'une carène en V, de la quille au bouchain : 20° est celui des coques en V
# profond de vedettes (Hunt) ; il ne dépend pas du creux. Avec un bouchain à hauteur RELATIVE fixe, une coque qui
# doit s'approfondir (moteur bas dans l'axe) voyait son V se raidir jusqu'à 45°+ et son tirant d'eau fuir devant
# l'hélice. Bouchain borné entre 45 % et 90 % du creux (fond presque plat d'une coque très creuse et étroite exclu).
RELEVE_FOND_DEG = 20.0
BOUCHAIN_REL = (0.45, 0.90)


def bouchain_relatif(w: float, d: float) -> float:
    """Hauteur relative (z/d) du bouchain d'une section de demi-largeur w et de creux d au relevé RELEVE_FOND_DEG."""
    u1 = _SECTION_V[1][0]
    z = 1.0 - u1 * float(w) * math.tan(math.radians(RELEVE_FOND_DEG)) / max(float(d), 1e-6)
    return float(min(max(z, BOUCHAIN_REL[0]), BOUCHAIN_REL[1]))


def section_v(w: float, d: float) -> tuple[tuple[float, float], ...]:
    (u0, z0), (u1, _), (u2, z2), fin = _SECTION_V
    return ((u0, z0), (u1, bouchain_relatif(w, d)), (u2, min(z2, bouchain_relatif(w, d) - 0.05)), fin)


def carene_fond(u, z1: float | None = None):
    """Profondeur relative du fond (z/d) à la distance relative u = |x|/w de l'axe ; z1 : hauteur relative du
    bouchain (bouchain_relatif), celle de _SECTION_V par défaut."""
    u = np.clip(np.asarray(u, dtype=float), 0.0, 1.0)
    (u0, z0), (u1, z1_), (u2, z2) = _SECTION_V[:3]
    z1 = z1_ if z1 is None else float(z1)
    z2 = min(z2, z1 - 0.05)
    return np.where(u <= u1, z0 + (z1 - z0) * u / u1, z1 + (z2 - z1) * (u - u1) / max(u2 - u1, 1e-9))


def fuseau_profil(v, entree: float = 0.65):
    """(largeur relative, creux relatif) d'un fuselage à la station v = y/b (+1 nez, −1 queue) : nez arrondi en
    ellipse à partir de la station `entree` jusqu'au capot (65 % de la largeur, 60 % du creux : le couple moteur et
    l'hélice s'y montent), queue effilée sur toute la moitié arrière (cône de queue qui garde 40 % de la largeur et
    45 % du creux, là où l'empennage s'attache)."""
    v = np.clip(np.asarray(v, dtype=float), -1.0, 1.0)
    t = np.clip((v - entree) / (1.0 - entree), 0.0, 1.0)
    nez = np.sqrt(np.maximum(1.0 - t ** 2, 0.0))
    q = np.clip((-v - 0.05) / 0.95, 0.0, 1.0)
    largeur = np.minimum(0.65 + 0.35 * nez, 1.0 - 0.6 * q ** 1.5)
    creux = np.minimum(0.6 + 0.4 * nez, 1.0 - 0.55 * q ** 1.3)
    return largeur, creux


# section en U d'un fuselage : demi-superellipse d'exposant 2,5 (flancs pleins, ventre arrondi), de la quille au bord
_N_U = 2.5
_SECTION_U = tuple((round(float(np.sin(th)) ** (2.0 / _N_U), 6), round(float(np.cos(th)) ** (2.0 / _N_U), 6))
                   for th in np.linspace(0.0, math.pi / 2.0, 10))


def fuseau_fond(u):
    """Profondeur relative du ventre (z/d) à la distance relative u = |x|/w de l'axe."""
    u = np.clip(np.asarray(u, dtype=float), 0.0, 1.0)
    return np.maximum(1.0 - u ** _N_U, 0.0) ** (1.0 / _N_U)


def profil_de(genre: str):
    return fuseau_profil if genre == "fuseau" else carene_profil


def fond_de(genre: str):
    return fuseau_fond if genre == "fuseau" else carene_fond


def carene(a: float, b: float, D: float, z_haut: float = 0.0, stations: int = 36, entree: float = 0.15,
           genre: str = "carene", retrait: float = 0.0):
    """Carène fermée (ou fuseau, `genre`) : demi-largeur a, demi-longueur b, creux D, bord à z_haut (repère local,
    z vers le bas). `retrait` : surface décalée vers l'intérieur d'autant à chaque station (peau intérieure d'une
    paroi d'épaisseur constante, même là où la forme s'effile)."""
    m3 = manifold()
    vs = np.linspace(-1.0, 1.0, stations)
    sections = []
    profil = profil_de(genre)
    for v in vs:
        lw, kd = profil(v, entree)
        w, d = max(a * float(lw) - retrait, 0.3), max(D * float(kd) - retrait, 0.5)
        # relevé du fond constant (carène) : le bouchain de la peau extérieure à cette station, la peau intérieure
        # (retrait) gardant le même bouchain en absolu, donc des parois parallèles
        section = _SECTION_U if genre == "fuseau" else section_v(w + retrait, d + retrait)
        pts = [(sx * w * u, b * v, z_haut + (d - z_haut) * zr if zr > 0 else z_haut)
               for (u, zr) in section for sx in ((-1, 1) if u > 0 else (1,))]
        sections.append(pts)
    morceaux = [m3.Manifold.hull_points([list(map(float, q)) for q in s0 + s1]) for s0, s1 in zip(sections, sections[1:])]
    return m3.Manifold.batch_boolean(morceaux, m3.OpType.Add)


def _hull_dilate(solide, d: float):
    """Enveloppe convexe d'un solide élargie de d (somme avec un cube) : gabarit de découpe autour d'un passage."""
    m3 = manifold()
    pts = np.asarray(solide.to_mesh().vert_properties)[:, :3]
    decal = np.array([[x, y, z] for x in (-d, d) for y in (-d, d) for z in (-d, d)])
    tous = (pts[:, None, :] + decal[None, :, :]).reshape(-1, 3)
    return m3.Manifold.hull_points(tous.tolist())


def _touche_la_face(R: Piece, sens: int, pieces: dict[str, Piece]) -> bool:
    """Quelque chose repose sur cette face du porteur, même en partie (racine d'un bras, tête de vis)."""
    bR = boite_englobante(R.solide)
    z_face = bR[1][2] if sens > 0 else bR[0][2]
    for q in pieces.values():
        if q.id == R.id or q.solide is None:
            continue
        bq = boite_englobante(q.solide)
        appui = bq[0][2] if sens > 0 else bq[1][2]
        if abs(appui - z_face) <= 1.0 and np.all(bq[0][:2] < bR[1][:2]) and np.all(bq[1][:2] > bR[0][:2]):
            return True
    return False


def _poses_sur_face(R: Piece, sens: int, pieces: dict[str, Piece], seulement_achetes: bool) -> list[str]:
    """Pièces posées sur une face du porteur (contact à 1 mm près, centre dans son contour), puis celles empilées
    sur elles, de proche en proche."""
    from application.engineering_composants import TOURNANTES
    bR = boite_englobante(R.solide)
    z_face = bR[1][2] if sens > 0 else bR[0][2]
    poses = []
    for q in pieces.values():
        if q.id == R.id or q.solide is None or q.categorie in TOURNANTES:
            continue
        if seulement_achetes and q.origine != "achete":
            continue
        bq = boite_englobante(q.solide)
        appui = bq[0][2] if sens > 0 else bq[1][2]
        c = (bq[0][:2] + bq[1][:2]) / 2.0
        if abs(appui - z_face) <= 1.0 and np.all(c > bR[0][:2]) and np.all(c < bR[1][:2]):
            poses.append(q.id)
    couverts = set(poses)
    for _ in range(4):
        for q in pieces.values():
            if q.id in couverts or q.id == R.id or q.solide is None or q.categorie in TOURNANTES:
                continue
            bq = boite_englobante(q.solide)
            for x in list(couverts):
                bx = boite_englobante(pieces[x].solide)
                appui = bq[0][2] if sens > 0 else bq[1][2]
                dessus = bx[1][2] if sens > 0 else bx[0][2]
                if abs(appui - dessus) <= 1.0 and np.all(bq[0][:2] >= bx[0][:2] - 1) and np.all(bq[1][:2] <= bx[1][:2] + 1):
                    couverts.add(q.id)
    return sorted(couverts)


def _coque_sur_face(R: Piece, sens: int, couverts: list[str], pieces: dict[str, Piece], matiere: str, procede: str,
                    decisions: list[dict[str, Any]], puits: bool = False, forme: str = "dome",
                    organes: list[dict[str, Any]] | None = None, coquille: dict[str, Any] | None = None):
    # coquille : seconde coque d'un boîtier en coquille ({"au_dela": creux de la coque d'en face, "eviter": [(point
    # monde, rayon)]}) : ses bossages traversent le porteur et la place libre est vérifiée aussi au-delà de lui
    # puits=False : vis montées depuis la face opposée du porteur ; leur tête et la clé y ont besoin de place libre
    """Coque d'une face du porteur. Rend (solide monde, paramètres) ou None (raison consignée)."""
    from application.engineering_assembly import matrice_vers_3x4, solide_de_forme
    from application.engineering_composants import TOURNANTES, jeu_rotor
    m3 = manifold()
    nom_face = "dessus" if sens > 0 else "dessous"
    profile = sens > 0                       # le galbe se lit de dessus ; une coque de dessous reste symétrique
    Minv, M = _local(R, sens)
    tR = R.taille_locale()
    e = _epaisseur_coque(procede)
    jeu = JEU_COQUE
    a = float(tR[0]) / 2.0 - 0.5
    b = float(tR[1]) / 2.0 - 0.5
    # hauteur intérieure : chaque coin de chaque pièce couverte (élargie du jeu) sous la surface intérieure. La
    # fonction de forme est convexe : son maximum sur une boîte est atteint en un coin, les coins suffisent.
    choix = None
    # plan d'abord inscrit dans le contour du porteur ; si ce qu'il faut couvrir en déborde, la coque déborde aussi
    # (carrosserie plus large que le châssis), jusqu'à +35 %, les roues et bras y taillant leurs passages
    nautique = forme in ("carene", "fuseau")          # coque lissée par stations (carène, fuselage)
    prof, fond = profil_de(forme), fond_de(forme)
    creux_min = {"carene": 0.45, "fuseau": 0.3}.get(forme, 0.16)
    # carène, fuseau : le « n » de l'essai est la station d'entrée de l'étrave ou du nez (de fine à pleine)
    entrees = (0.15, 0.35, 0.55, 0.75) if forme == "carene" else (0.45, 0.6, 0.75, 0.85)
    essais = [(n_, f) for f in (1.0, 1.06, 1.12, 1.2, 1.28, 1.35)
              for n_ in (entrees if nautique else (4.0, 5.0, 6.5, 8.0))]
    a0, b0 = a, b

    def plan(px, py, ai, bi, n):
        """Mesure du plan (< 1 dedans) : superellipse du dôme, ou demi-largeur de la carène à cette station."""
        if nautique:
            if abs(py) >= bi:
                return 2.0
            # peau intérieure à paroi constante : demi-largeur a·l(v) − e (ai = a − e ici)
            return abs(px) / max((ai + e) * float(prof(py / bi, n)[0]) - e, 1e-6)
        return abs(px / ai) ** n + abs(py / bi) ** n

    def hauteur_requise(px, py, pz, ai, bi, n, m, s_):
        if nautique:
            # creux intérieur H·k(v) − e : la hauteur totale H = H_i + e doit loger le coin
            lw, kd = prof(py / bi, n)
            kd = max(float(kd), 1e-6)
            if forme != "carene":
                return (pz / max(float(fond(s_)), 1e-6) + e) / kd - e
            # carène à relevé de fond constant : le bouchain dépend du creux, point fixe (converge en quelques pas)
            w_ext = (ai + e) * float(lw)
            H = (pz / max(float(fond(s_)), 1e-6) + e) / kd - e
            for _ in range(30):
                z1 = bouchain_relatif(w_ext, (H + e) * kd)
                H_n = (pz / max(float(fond(s_, z1)), 1e-6) + e) / kd - e
                if abs(H_n - H) < 1e-3:
                    break
                H = H_n
            return H_n
        return pz / ((1.0 - s_) ** (1.0 / m) * float(galbe(py / bi, profile)))

    valides = []
    for n, f in essais:
        a, b = a0 * f, b0 * f
        m = 2.4
        ai, bi = a - e, b - e
        H_i = 0.0
        for x in couverts:
            if pieces[x].categorie in AFFLEURANTES_DESSUS | AFFLEURANTES_AVANT:
                continue
            bx = boite_englobante(pieces[x].solide)
            bx = np.array([bx[0] - jeu, bx[1] + jeu])
            for (px, py, pz) in (_sommets_locaux(pieces[x].solide, jeu, Minv) if nautique else _coins_locaux(bx, Minv)):
                if pz <= 0:
                    continue
                s_ = plan(px, py, ai, bi, n)
                if s_ >= 0.985:
                    H_i = None
                    break
                H_i = max(H_i, hauteur_requise(px, py, pz, ai, bi, n, m, s_))
            if H_i is None:
                break
        if H_i is not None:
            # les composants affleurants tombent de préférence dans le plan de la coque : elle les entoure d'une
            # vraie ouverture (cadre d'écran, puits de manche) au lieu d'une encoche dans son bord
            dehors = 0
            for x in couverts:
                if pieces[x].categorie not in AFFLEURANTES_DESSUS | AFFLEURANTES_AVANT:
                    continue
                bx = boite_englobante(pieces[x].solide)
                bx = np.array([bx[0] - jeu, bx[1] + jeu])
                if any(plan(px, py, ai, bi, n) >= 0.985 for px, py, _pz in _coins_locaux(bx, Minv)):
                    dehors += 1
            h_min = creux_min * min(2 * a, 2 * b)   # une carène a du creux (stabilité, flottaison)
            # une carène ferme le pont : elle en garde le plan tant qu'elle peut (plus creuse plutôt que plus large)
            valides.append((dehors, f if nautique else 0.0, n if nautique else 0.0, a * b * max(H_i, h_min), a, b, n, m,
                            H_i))
    # la plus compacte des coques qui logent tout (volume englobant minimal) : ni tour, ni galette
    if valides:
        _, _, _, _, a, b, n, m, H_i = min(valides)
        choix = (n, m, H_i)
    else:
        a, b = a0, b0
        decisions.append({"sujet": "carénage", "decision": f"pas de coque {nom_face} {R.id}",
                          "raison": "ce qui y est posé déborde du contour du porteur : une coque à ce contour ne le "
                                    "loge pas avec son jeu"})
        return None
    n, m, H_i = choix
    H_i = max(H_i, creux_min * min(2 * a, 2 * b))   # ni feuille sans raideur, ni carène sans creux
    H = H_i + e
    # la coque repose sur ses bossages : sa lèvre garde un jour d'assise au-dessus du porteur (pas de double appui)
    if nautique:
        ext = carene(a, b, H, z_haut=JOUR_LEVRE, entree=n, genre=forme)
        inte = carene(a, b - e, H, z_haut=-2.0, entree=n, genre=forme, retrait=e)
    else:
        ext = superellipsoide(a, b, H, n, m, z_bas=JOUR_LEVRE, profile=profile)
        inte = superellipsoide(a - e, b - e, H_i, n, m, z_bas=-2.0, profile=profile)
    coque_l = ext - inte
    # bossages de fixation : sur les diagonales, au plus près de la paroi, hors de tout ce qui occupe la face
    # bossage : colonne pleine du porteur à la peau ; vissée depuis l'extérieur (puits), elle loge une tête M3 ISO 4762
    # (Ø5,5 + jeu) dans un puits à fond plat entouré d'une paroi de 2 mm
    r_puits = 3.3
    d_boss = max(2 * (r_puits + 2.0) if puits else 9.0, 0.07 * min(2 * a, 2 * b))
    r_b = d_boss / 2.0
    t_R = float(tR[2])
    obstacles = []
    for q in pieces.values():
        if q.id == R.id or q.solide is None:
            continue
        loc = _coins_locaux(boite_englobante(q.solide), Minv)
        lo, hi = loc.min(axis=0), loc.max(axis=0)
        # face opposée : avec des vis montées de ce côté (pas de puits), tout ce qui l'occupe sur la longueur d'une
        # vis et de sa clé gêne ; sinon seul ce qui pénètre dans le porteur (vis de l'autre coque) compte
        bas_utile = -t_R - 45.0 if not puits else -t_R + 0.5
        if coquille is not None:
            if (q.parametres or {}).get("habillage") == "coque":
                continue                 # la coque d'en face : seuls ses bossages comptent (« eviter »)
            bas_utile = -t_R - float(coquille["au_dela"])
        if hi[2] < bas_utile or lo[2] > H + 1.0:
            continue
        obstacles.append((lo, hi))
    for pt, r_ev in (coquille or {}).get("eviter", []):
        c_ = (Minv @ np.r_[np.asarray(pt, dtype=float), 1.0])[:3]
        obstacles.append((c_ - r_ev, c_ + r_ev))
    # face cachée : place réservée à la trappe de batterie et à sa feuillure (aucun bossage dedans)
    if nom_face == "dessous" and forme != "carene":
        emp = _empreinte_trappe(pieces, couverts, Minv, procede)
        if emp is not None:
            r0_, r1_ = emp[0] - LEVRE_TRAPPE, emp[1] + LEVRE_TRAPPE
            obstacles.append((np.array([r0_[0], r0_[1], -1e3]), np.array([r1_[0], r1_[1], 1e3])))

    def libre(px: float, py: float) -> bool:
        for lo, hi in obstacles:
            if lo[0] - r_b - jeu < px < hi[0] + r_b + jeu and lo[1] - r_b - jeu < py < hi[1] + r_b + jeu:
                return False
        # le bossage s'appuie tout entier sur le porteur (la coque peut déborder de son contour, pas ses appuis)
        if abs(px) + r_b + 1.0 > float(tR[0]) / 2.0 or abs(py) + r_b + 1.0 > float(tR[1]) / 2.0:
            return False
        ai, bi = a - e - r_b, b - e - r_b
        return ai > 0 and bi > 0 and plan(px, py, ai, bi, n) <= 1.0

    # candidats : anneaux homothétiques du contour intérieur, du bord vers le centre ; on retient d'abord le plus près
    # de la paroi, puis à chaque fois le candidat libre le plus éloigné des bossages déjà pris (répartition uniforme),
    # à rayon égal on préfère la périphérie (bras de levier contre l'arrachement)
    cands = []
    ang = np.linspace(0.0, 2 * math.pi, 96, endpoint=False) + math.pi / 4
    for f in np.linspace(0.97, 0.35, 32):
        for t in ang:
            c, s_ = math.cos(t), math.sin(t)
            if nautique:            # anneaux qui suivent le pont effilé vers l'étrave
                py = f * (b - e) * s_
                px = f * (a - e) * float(prof(s_ * f, n)[0]) * c
            else:
                px = f * (a - e) * np.sign(c) * abs(c) ** (2.0 / n)
                py = f * (b - e) * np.sign(s_) * abs(s_) ** (2.0 / n)
            if libre(px, py):
                cands.append((float(px), float(py), float(f)))
    bossages: list[tuple[float, float]] = []
    if cands:
        bossages.append(max(cands, key=lambda c: (round(c[2], 3), -abs(abs(c[0]) / a - abs(c[1]) / b)))[:2])
        while len(bossages) < 4:
            meilleur_c, score = None, -1.0
            for px, py, f in cands:
                dmin = min(math.hypot(px - u, py - v) for u, v in bossages)
                if dmin < 2.5 * d_boss:
                    continue
                sc = dmin * (0.6 + 0.4 * f)
                if sc > score:
                    meilleur_c, score = (px, py), sc
            if meilleur_c is None:
                break
            bossages.append(meilleur_c)
    if len(bossages) < 3:
        decisions.append({"sujet": "carénage", "decision": f"pas de coque {nom_face} {R.id}",
                          "raison": "pas de place libre pour trois bossages de fixation"})
        return None
    # le bossage se fond dans le milieu de la paroi, jamais dans sa peau : une colonne tangente à la surface
    # extérieure y laisserait des lamelles (maillage ouvert)
    ame = carene(a, b - 0.5 * e, H, z_haut=0.0, entree=n, genre=forme, retrait=0.5 * e) if nautique else \
        superellipsoide(a - 0.5 * e, b - 0.5 * e, H - 0.5 * e, n, m, z_bas=0.0, profile=profile)
    puits_l = []
    for px, py in bossages:
        boss = m3.Manifold.cylinder(H, r_b, r_b, 48, False).translate((px, py, 0.0))
        coque_l = coque_l + (boss ^ ame)
        if coquille is not None:
            # colonne qui traverse le porteur (percé à son passage) jusqu'à sa face opposée
            coque_l = coque_l + m3.Manifold.cylinder(t_R + 0.5, r_b, r_b, 48, False).translate((px, py, -t_R))
        if puits:
            # fond plat du puits : sous le point le plus bas de la peau au-dessus du puits, moins une paroi
            ang = np.linspace(0, 2 * math.pi, 32, endpoint=False)
            zs = []
            for x_, y_ in zip(px + r_b * np.cos(ang), py + r_b * np.sin(ang)):
                if nautique:
                    lw, kd = prof(y_ / b, n)
                    u_ = abs(x_) / (a * float(lw))
                    zs.append(H * float(kd) * float(fond(u_, bouchain_relatif(a * float(lw), H * float(kd)))
                                                    if forme == "carene" else fond(u_)))
                else:
                    s_ = abs(x_ / a) ** n + abs(y_ / b) ** n
                    zs.append(H * max(0.0, 1.0 - s_) ** (1.0 / m) * float(galbe(y_ / b, profile)))
            # boîtier en coquille : puits profond, tête près du porteur (vis courte, comme une manette du commerce)
            z_fond = 4.0 if coquille is not None else max(4.0, min(zs) - 1.0)
            puits_l.append(m3.Manifold.cylinder(H + 2.0 - z_fond, r_puits, r_puits, 40, False).translate((px, py, z_fond)))
    if puits_l:
        coque_l = coque_l - m3.Manifold.batch_boolean(puits_l, m3.OpType.Add)
    coque = coque_l.transform(matrice_vers_3x4(M))
    # voûtes : ce qui traverse la paroi (bras, têtes de vis, sangles, volumes balayés des rotors) y taille son passage
    passages = []
    tubes: list[Piece] = []
    bc = boite_englobante(coque)
    for q in pieces.values():
        if q.id == R.id or q.solide is None:
            continue
        s_ = solide_de_forme(q) if q.categorie in TOURNANTES else q.solide
        bq = boite_englobante(s_)
        if np.any(bq[0] > bc[1]) or np.any(bq[1] < bc[0]) or (s_ ^ coque).is_empty():
            continue
        marge = jeu_rotor(float(q.dims[0])) if q.categorie in TOURNANTES else (
            max(jeu, 0.08 * float(q.dims[0])) if q.categorie in ROULANTES else jeu)
        if nautique and _est_arbre(q):
            # arbre qui sort d'une carène : tube d'étambot, pas une lumière ouverte sous la flottaison
            tubes.append(q)
            continue
        for mo in (s_ ^ _boite_de(bc, 1.0)).decompose():
            passages.append(_hull_dilate(mo, marge))
    # ouvertures des composants affleurants : leur empreinte prolongée vers le dehors (normale de la face ou avant
    # du composant) jusqu'au-delà de la coque, élargie du jeu
    portee = float(np.linalg.norm(bc[1] - bc[0])) + 10.0
    for x in couverts:
        q = pieces[x]
        if q.categorie in AFFLEURANTES_DESSUS:
            u = np.array([0.0, 0.0, float(sens)])
        elif q.categorie in AFFLEURANTES_AVANT:
            u = -np.asarray(q.repere())[:3, 1]
        else:
            continue
        colonne = m3.Manifold.batch_hull([q.solide, q.solide.translate(tuple(float(v) for v in u * portee))])
        passages.append(_hull_dilate(colonne ^ _boite_de(bc, 1.0), jeu))
    if passages:
        coque = coque - m3.Manifold.batch_boolean(passages, m3.OpType.Add)
    etambots = []
    for q in tubes:
        t = tube_etambot(coque, ext.transform(matrice_vers_3x4(M)), q, pieces)
        if t is not None:
            coque = (coque + t["tube"]) - t["alesage"]
            etambots.append({"arbre": q.id, **{k: v for k, v in t.items() if k not in ("tube", "alesage")}})
    if etambots:
        decisions.append({"sujet": "carénage", "decision": "tube d'étambot : " + " ; ".join(
            f"{t['arbre']} Ø{t['diametre_arbre_mm']:g}, alésage Ø{t['alesage_mm']:g} sur {t['longueur_mm']:.0f} mm" for t in etambots),
            "raison": "un arbre qui traverse la carène sous la flottaison passe dans un tube d'étambot ajusté, garni de "
                      "graisse marine, et non dans une lumière ouverte : sinon l'eau entre et la coque coule"})
    # aérations : fentes dans la paroi la plus discrète en face de chaque source de chaleur couverte
    fentes, aerees = aerations(coque, sens, couverts, pieces, nautique, e)
    if fentes:
        coque = coque - m3.Manifold.batch_boolean(fentes, m3.OpType.Add)
        decisions.append({"sujet": "carénage", "decision": "aérations : " + " ; ".join(
            f"{a['piece']} ({a['fentes']} fentes {a['largeur_mm']:g} × {a['longueur_mm']:.0f} mm, {a['face']})" for a in aerees),
            "raison": "un composant qui chauffe (variateur, moteur) enfermé dans une coque doit évacuer sa chaleur : "
                      "fentes face à lui, sur la face la moins visible (dessous, sinon flanc), jamais sur une carène"})
    # organes d'usage du dossier (ports de charge et de programmation, marche/arrêt, arrêt d'urgence)
    trous, ports = ports_de_service(coque, sens, couverts, pieces, nautique, e, organes or [])
    if trous:
        coque = coque - m3.Manifold.batch_boolean(trous, m3.OpType.Add)
        decisions.append({"sujet": "carénage", "decision": "organes d'usage : " + " ; ".join(
            f"{p['fonction']} ({p.get('ref') or ''}, {p['ouverture_mm'][0]:g} × {p['ouverture_mm'][1]:g} mm, {p.get('face')})"
            for p in ports if p["ok"]),
            "raison": "charger, programmer et mettre en marche sans démonter : ouvertures sur la face la moins visible, "
                      "en face du composant servi ; l'arrêt d'urgence seul sur le dessus"})
    # les arêtes quasi confondues (paroi intérieure qui rejoint la lèvre, voûtes tangentes) laissent des triangles
    # d'aire nulle : on les fond au micromètre, sans changer la forme
    coque = coque.simplify(1e-3)
    if len(coque.decompose()) != 1:
        decisions.append({"sujet": "carénage", "decision": f"pas de coque {nom_face} {R.id}",
                          "raison": "les passages des pièces traversantes la coupent en plusieurs morceaux"})
        return None
    for q in pieces.values():
        if q.id != R.id and q.solide is not None and volume(coque ^ q.solide) > 0.01:
            decisions.append({"sujet": "carénage", "decision": f"pas de coque {nom_face} {R.id}",
                              "raison": f"elle couperait {q.id}"})
            return None
    monde = [((M @ np.array([px, py, -t_R if coquille is not None else 0.0, 1.0]))[:3]).tolist() for px, py in bossages]
    return coque, {"face": nom_face, "forme": forme, "a": a, "b": b, "H": H, "n": n, "m": m, "paroi": e, "bossages": bossages,
                   "bossages_monde": monde, "axe_monde": (M[:3, 2]).tolist(), "r_bossage": r_b,
                   "d_bossage": d_boss, "voutes": len(passages), "couverts": couverts, "aerations": aerees, "ports": ports}


def habiller(graphe: dict[str, Any], pieces: dict[str, Piece], style: dict[str, Any],
             decisions: list[dict[str, Any]], fixer=None) -> list[dict[str, Any]]:
    """Crée le carénage d'un engin (coques fabriquées) et leurs liaisons vissées au porteur ; rend les liaisons à
    concevoir (liste vide si rien n'est à habiller).

    Porteur : la pièce plate fabriquée qui porte le plus de composants achetés posés sur une de ses faces. Cette face
    reçoit une coque ; l'autre face aussi quand le style carène complètement et qu'elle porte quelque chose (une coque
    de chaque côté donne un corps fermé). Une coque n'est créée que si elle loge tout ce qu'elle couvre avec son jeu,
    ne coupe aucune pièce et reste d'un seul tenant ; sinon rien n'est ajouté et la raison est consignée."""
    if not style.get("habiller"):
        return []
    structure = {k: p for k, p in pieces.items() if not p.est_quincaillerie and p.solide is not None}
    meilleur, score = None, 0.0
    for R in structure.values():
        if R.origine != "fabrique" or not _plate(R):
            continue
        for sens in (1, -1):
            v = sum(volume(pieces[x].solide) for x in _poses_sur_face(R, sens, structure, True))
            if v > score:
                meilleur, score = R, v
    if meilleur is None:
        return []
    R = meilleur
    matiere, procede = _matiere_coque(graphe, R)
    # un véhicule à roues garde son dessous libre (garde au sol, trains roulants) : pas de coque sous le porteur
    roulant = any(q.categorie in ROULANTES for q in structure.values())
    nautique = bool(style.get("nautique"))
    dessous = "carene" if nautique else ("fuseau" if style.get("aerien") else "dome")
    faces = [sens for sens in (1, -1) if (nautique and sens < 0) or not (roulant and sens < 0) and (_poses_sur_face(R, sens, structure, True)
             or (style.get("carene_complet") and _touche_la_face(R, sens, pieces)))]
    # une seule coque : vis montées depuis la face libre du porteur, têtes cachées. Deux coques (corps fermé) : cette
    # face est sous l'autre coque, chaque coque est donc vissée depuis son propre extérieur (têtes en lamage)
    tete_porteur = len(faces) == 1
    if len(faces) == 2:
        # corps fermé : chaque coque vissée depuis son extérieur, filets dans le porteur. Un porteur trop mince pour
        # tenir un filet (plaque de 3 mm en polymère) ne le permet pas : on garde alors une seule coque, sur la face
        # qui porte le plus, vissée depuis la face libre (têtes sous le porteur, filets dans les bossages)
        liaisons = _poser_coques(graphe, pieces, R, faces, False, matiere, procede, decisions, fixer, dessous)
    if len(faces) == 2 and liaisons is None:
        faces = [-1] if nautique else [max(faces, key=lambda sens: sum(volume(pieces[x].solide)
                                                                       for x in _poses_sur_face(R, sens, structure, True)))]
        decisions.append({"sujet": "carénage", "decision": f"une seule coque sur {R.id}",
                          "raison": f"{R.nom} est trop mince pour tenir le filet des vis de deux coques ; la coque "
                                    "de la face la plus chargée est vissée depuis la face libre"})
        liaisons = _poser_coques(graphe, pieces, R, faces, True, matiere, procede, decisions, fixer, dessous) or []
        if liaisons and not nautique:
            # boîtier en coquille : la seconde coque se visse dans la première, à travers le porteur
            liaisons += _coquille(graphe, pieces, R, -faces[0], matiere, procede, decisions, fixer)
    elif len(faces) != 2:
        liaisons = _poser_coques(graphe, pieces, R, faces, True, matiere, procede, decisions, fixer, dessous) or []
    if liaisons and not nautique:
        liaisons += trappes_de_batterie(graphe, pieces, liaisons, decisions, fixer)
    return liaisons


def _coquille(graphe: dict[str, Any], pieces: dict[str, Piece], R: Piece, sens: int, matiere: str, procede: str,
              decisions: list[dict[str, Any]], fixer) -> list[dict[str, Any]]:
    """Seconde coque d'un boîtier en coquille (porteur trop mince pour tenir un filet) : ses bossages traversent le
    porteur (percé au passage) et rejoignent des colonnes ajoutées à la première coque ; chaque vis entre par un puits
    de la seconde coque (tête cachée sur la face d'appui de l'objet) et se visse dans la colonne de la première.
    C'est la construction des radiocommandes, manettes et boîtiers du commerce. Rend la liaison, ou [] (rien posé)."""
    m3 = manifold()
    haut = next((p for p in pieces.values() if (p.parametres or {}).get("habillage") == "coque"
                 and p.parametres.get("porteur") == R.id), None)
    if haut is None:
        return []
    tout = _poses_sur_face(R, sens, pieces, False)
    if not tout:
        return []
    eviter = [(pt, float(haut.parametres["r_bossage"]) + JEU_COQUE) for pt in haut.parametres.get("bossages_monde", [])]
    res = _coque_sur_face(R, sens, tout, pieces, matiere, procede, decisions, puits=True, forme="dome",
                          organes=graphe.get("organes_usage"), coquille={"au_dela": float(haut.parametres["H"]), "eviter": eviter})
    if res is None:
        return []
    coque, par = res
    # colonnes de la première coque, de la face du porteur jusqu'à sa peau, à l'aplomb des bossages de la seconde
    r_b = float(par["r_bossage"])
    haut_dir = -np.asarray(par["axe_monde"], dtype=float)
    portee = float(haut.parametres["H"]) + 20.0
    from application.engineering_mates import cyl_entre
    colonnes = []
    for pt in par["bossages_monde"]:
        p0 = np.asarray(pt, dtype=float)
        # la colonne s'arrête au milieu de la paroi qu'elle rencontre (jamais tangente à la peau : maillage fermé)
        coups = sorted(float(h.distance) * portee for h in haut.solide.ray_cast(tuple(map(float, p0 + haut_dir * 0.5)),
                                                                               tuple(map(float, p0 + haut_dir * portee))))
        if len(coups) < 2:
            decisions.append({"sujet": "carénage", "decision": "pas de boîtier en coquille",
                              "raison": f"aucune paroi de {haut.id} au-dessus d'un bossage"})
            return []
        fin = 0.5 + 0.5 * (coups[0] + coups[1])
        colonnes.append(cyl_entre(p0, p0 + haut_dir * fin, r_b))
    colonnes_u = m3.Manifold.batch_boolean(colonnes, m3.OpType.Add)
    for q in pieces.values():
        if q.id in (R.id, haut.id) or q.solide is None:
            continue
        if volume(colonnes_u ^ q.solide) > 0.01:
            decisions.append({"sujet": "carénage", "decision": "pas de boîtier en coquille",
                              "raison": f"une colonne de vissage de {haut.id} couperait {q.id}"})
            return []
    pid = f"coque_{par['face']}"
    while pid in pieces:
        pid += "_"
    bc = boite_englobante(coque)
    coq = Piece(id=pid, nom=f"Coque {par['face']}", forme="bac", dims=[2 * par["a"], 2 * par["b"], par["H"]],
                matiere=matiere, procede=procede, origine="fabrique",
                fonction="fermer le boîtier en coquille et protéger les composants", paroi=par["paroi"], fond=par["paroi"],
                ouverture="dessous" if sens > 0 else "dessus", orientation_deg=R.orientation_deg)
    coq.centre = (bc[0] + bc[1]) / 2.0
    coq.solide = coque
    coq.arrondi = False
    coq.parametres = {"habillage": "coque", "porteur": R.id, **par, "visiere": False, "coquille": haut.id}
    ancien = haut.solide
    haut.solide = haut.solide + colonnes_u
    pieces[pid] = coq
    graphe.setdefault("pieces", []).append({"id": pid, "nom": coq.nom, "fonction": coq.fonction, "forme": "bac",
                                           "dims": coq.dims, "matiere": matiere, "procede": procede,
                                           "origine": "fabrique", "reference": ""})
    jeu_trou = 0.3
    liaison = {"id": f"vis_{pid}_{haut.id}", "type": "vis", "entre": [haut.id, pid], "demontable": True,
               "nombre": len(par["bossages"]), "_tete": pid,
               "_coquille": {"porteur": R.id, "trous": [[list(map(float, pt)), (haut_dir * -1.0).tolist(), r_b + jeu_trou]
                                                          for pt in par["bossages_monde"]], "epaisseur": float(R.taille_locale()[2])},
               "justification": "boîtier en coquille : vis entrant par les puits de la coque d'appui, au travers du porteur, "
                                "dans les colonnes de l'autre coque (têtes cachées, démontable)"}
    graphe["liaisons"].append(liaison)
    if fixer is not None and not fixer(liaison):
        haut.solide = ancien
        return []
    decisions.append({"sujet": "carénage", "decision": f"boîtier en coquille : {pid} vissée dans {haut.id} au travers de {R.id}",
                      "raison": f"{R.nom} est trop mince pour tenir un filet : {len(par['bossages'])} vis entrent par les puits "
                                f"de {pid} (têtes cachées), traversent {R.id} percé au passage et se vissent dans des colonnes "
                                f"de {haut.id} ; {len(par['couverts'])} pièce(s) couverte(s), plus rien n'est à nu"})
    return [liaison]


def _poser_coques(graphe: dict[str, Any], pieces: dict[str, Piece], R: Piece, faces: list[int], tete_porteur: bool,
                  matiere: str, procede: str, decisions: list[dict[str, Any]], fixer,
                  dessous: str = "dome") -> list[dict[str, Any]] | None:
    """Pose et fixe une coque par face. Rend les liaisons, ou None si une fixation a échoué en corps fermé (les coques
    déjà posées sont alors retirées, pour un nouvel essai)."""
    from application.engineering_composants import TOURNANTES
    liaisons = []
    posees: list[tuple[str, dict[str, Any]]] = []
    # un engin qui se déplace (rotors, roues) a un « nez » : pare-brise ou fenêtre de capteurs. Un appareil tenu en main
    # (radiocommande, boîtier) n'en a pas
    mobile = any(q.categorie in TOURNANTES | ROULANTES for q in pieces.values())
    for sens in faces:
        tout = _poses_sur_face(R, sens, pieces, False)
        res = _coque_sur_face(R, sens, tout, pieces, matiere, procede, decisions, puits=not tete_porteur,
                              organes=graphe.get("organes_usage"),
                              forme=dessous if sens < 0 else "dome")
        if res is None:
            continue
        coque, par = res
        pid = f"coque_{par['face']}"
        while pid in pieces:
            pid += "_"
        bc = boite_englobante(coque)
        coq = Piece(id=pid, nom=f"Coque {par['face']}", forme="bac", dims=[2 * par["a"], 2 * par["b"], par["H"]],
                    matiere=matiere, procede=procede, origine="fabrique",
                    fonction="protéger et profiler les composants embarqués", paroi=par["paroi"], fond=par["paroi"],
                    ouverture="dessous" if sens > 0 else "dessus", orientation_deg=R.orientation_deg)
        coq.centre = (bc[0] + bc[1]) / 2.0
        coq.solide = coque
        coq.arrondi = False
        coq.parametres = {"habillage": "coque", "porteur": R.id, **{k: v for k, v in par.items()},
                          "visiere": mobile}
        pieces[pid] = coq
        graphe.setdefault("pieces", []).append({"id": pid, "nom": coq.nom, "fonction": coq.fonction, "forme": "bac",
                                               "dims": coq.dims, "matiere": matiere, "procede": procede,
                                               "origine": "fabrique", "reference": ""})
        liaison = {"id": f"vis_{pid}_{R.id}", "type": "vis", "entre": [R.id, pid], "demontable": True,
                   "nombre": len(par["bossages"]), "_tete": R.id if tete_porteur else pid,
                   "justification": "coque vissée par ses bossages, vis montées depuis la face extérieure du porteur : "
                                    "démontable pour accéder aux composants"}
        graphe["liaisons"].append(liaison)
        if fixer is not None and not fixer(liaison):
            if not tete_porteur:
                for pid_, dec in posees:
                    _retirer_coque(graphe, pieces, pid_)
                    decisions.remove(dec)
                return None
            continue
        liaisons.append(liaison)
        decisions.append({"sujet": "carénage", "decision": f"coque {par['face']} en {normes.MATIERES[matiere]['nom']} sur {R.id}",
                          "raison": f"{len(par['couverts'])} pièce(s) couverte(s) ; "
                                    + ("carène en V à bouchains, " if par.get("forme") == "carene" else
                                       "fuselage en fuseau (nez arrondi, queue effilée), " if par.get("forme") == "fuseau" else
                                       f"superellipsoïde n={par['n']:g}, m={par['m']:g}, ")
                                    + f"hauteur {par['H']:.1f} mm (jeu {JEU_COQUE:g} mm, paroi "
                                    f"{par['paroi']:g} mm), {len(par['bossages'])} bossages Ø{par['d_bossage']:.1f}, "
                                    f"{par['voutes']} voûte(s) de passage"})
        posees.append((pid, decisions[-1]))
        if par.get("forme") == "carene":
            coq.parametres["joint"] = joint_de_carene(coque, sens)
            j = coq.parametres["joint"]
            decisions.append({"sujet": "carénage", "decision": f"joint d'étanchéité au plan de joint de {pid} : {j['designation']}, "
                                                              f"{j['longueur_mm'] / 10:.0f} cm",
                              "raison": "la carène se dépose pour atteindre la batterie et l'électronique (vis au-dessus de "
                                        "la flottaison, dans des puits fermés) ; le plan de joint avec le pont reçoit un cordon "
                                        "adhésif compressé par les vis, sinon les embruns et l'eau embarquée entrent"})
        if par.get("forme") in ("carene", "fuseau"):
            _pont_au_plan_de_carene(R, par, sens, decisions, pieces)
    return liaisons


def _pont_au_plan_de_carene(R: Piece, par: dict[str, Any], sens: int, decisions: list[dict[str, Any]],
                            pieces: dict[str, Piece] | None = None) -> None:
    """Le pont d'un bateau suit le plan de sa carène (étrave effilée), la poutre d'un fuselage celui du fuseau (nez,
    queue) : la plaque est détourée au contour du bord de la coque, elle n'en déborde pas, sauf sous ce qui s'y
    appuie (empennage, vis, composant), qui garde son assise."""
    from application.engineering_assembly import matrice_vers_3x4
    m3 = manifold()
    a, b = float(par["a"]), float(par["b"])
    vs = np.linspace(-1.0, 1.0, 81)
    genre = par.get("forme", "carene")
    lw = profil_de(genre)(vs, float(par["n"]))[0]
    bord = [(float(a * w), float(b * v)) for v, w in zip(vs, lw)]
    contour = bord + [(-x, y) for x, y in reversed(bord)]
    sec = m3.CrossSection([contour])
    if sec.area() < 0:
        sec = m3.CrossSection([contour[::-1]])
    t = float(R.taille_locale()[2])
    _Minv, M = _local(R, sens)
    prisme = m3.Manifold.extrude(sec, 3.0 * t + 2.0).translate((0.0, 0.0, -2.0 * t - 1.0)).transform(matrice_vers_3x4(M))
    if pieces is not None:
        bR = boite_englobante(R.solide)
        appuis = []
        for q in pieces.values():
            if q.id == R.id or q.solide is None or (q.parametres or {}).get("habillage"):
                continue
            bq = boite_englobante(q.solide)
            if np.any(bq[0] > bR[1] + 0.5) or np.any(bq[1] < bR[0] - 0.5):
                continue
            appuis.append(q.solide.project())
        if appuis:
            zone = m3.CrossSection.batch_boolean(appuis, m3.OpType.Add).offset(2.0, m3.JoinType.Round, 2.0, 24)
            prisme = prisme + m3.Manifold.extrude(zone, float(bR[1][2] - bR[0][2]) + 2.0).translate(
                (0.0, 0.0, float(bR[0][2]) - 1.0))
    avant = volume(R.solide)
    R.solide = R.solide ^ prisme
    quoi = "la poutre suit le bord du fuseau (nez, queue)" if genre == "fuseau" else "le pont suit le plat-bord (étrave effilée)"
    decisions.append({"sujet": "carénage", "decision": f"{R.id} détouré au plan de la {'coque' if genre == 'fuseau' else 'carène'}",
                      "raison": f"{quoi} : {100 * (1 - volume(R.solide) / avant):.0f} % de plaque en moins, "
                                "rien ne déborde de la coque hors des appuis"})


def _retirer_coque(graphe: dict[str, Any], pieces: dict[str, Piece], pid: str) -> None:
    """Retire une coque posée, sa liaison et sa quincaillerie (vis de ses bossages)."""
    lid = next((l["id"] for l in graphe["liaisons"] if pid in l.get("entre", [])), None)
    for k in [k for k, q in pieces.items() if k == pid or (lid and str(q.liaison or "").startswith(f"{lid}_"))]:
        del pieces[k]
    graphe["liaisons"] = [l for l in graphe["liaisons"] if pid not in l.get("entre", [])]
    graphe["pieces"] = [p for p in graphe["pieces"] if p.get("id") != pid]


def concevoir_fixation_coque(liaison: dict[str, Any], pieces: dict[str, Piece]) -> list[Any]:
    """Vis de la coque, une par bossage : têtes sur la face extérieure du porteur (accessibles coque posée), filets
    dans les bossages. Chaque vis est dimensionnée comme toute vis (`engineering_mates.liaison_vis`) : diamètre,
    longueur normalisée, mode de filetage selon la matière de la coque, distances au bord du bossage."""
    from application.engineering_assembly import ErreurConception, interfaces
    from application.engineering_mates import liaison_vis
    R, coque = pieces[liaison["entre"][0]], pieces[liaison["entre"][1]]
    if liaison.get("_coquille"):
        return _fixation_coquille(liaison, R, coque, pieces)
    if liaison.get("_trappe"):
        return _fixation_trappe(liaison, R, coque, pieces)
    appuis = [i for i in interfaces(R, coque) if i.ecart <= 1e-3]
    if not appuis:
        raise ErreurConception(f"{liaison['id']} : la coque ne repose pas sur {R.nom}")
    resultats = []
    tete_coque = liaison.get("_tete") == coque.id
    for k, itf in enumerate(sorted(appuis, key=lambda i: tuple(np.round(i.monde(*i.polygone.centroid.coords[0]), 1)))):
        sous = {**liaison, "id": f"{liaison['id']}_{k + 1}", "nombre": 1}
        if tete_coque:
            itf_c = next((j for j in interfaces(coque, R) if j.ecart <= 1e-3 and
                          j.polygone.centroid.distance(j.polygone.centroid) == 0.0 and
                          np.linalg.norm(j.monde(*j.polygone.centroid.coords[0]) -
                                         itf.monde(*itf.polygone.centroid.coords[0])) < 0.5), None)
            if itf_c is None:
                raise ErreurConception(f"{liaison['id']} : bossage {k + 1} sans appui")
            resultats.append(liaison_vis(sous, coque, R, itf_c, pieces))
        else:
            resultats.append(liaison_vis(sous, R, coque, itf, pieces))
    return resultats
    return resultats


def _fixation_coquille(liaison: dict[str, Any], haut: Piece, bas: Piece, pieces: dict[str, Piece]) -> list[Any]:
    """Vis d'un boîtier en coquille : une par bossage, tête dans le puits de la coque d'appui (`bas`), filet dans la
    colonne de l'autre coque (`haut`) ; le porteur est percé au passage des bossages (jeu de 0,3 mm)."""
    from application.engineering_assembly import ErreurConception, interfaces
    from application.engineering_mates import cyl_entre, liaison_vis
    info = liaison["_coquille"]
    appuis = [i for i in interfaces(bas, haut) if i.ecart <= 1e-3]
    if len(appuis) < len(info["trous"]):
        raise ErreurConception(f"{liaison['id']} : {len(appuis)} appui(s) entre les coques pour {len(info['trous'])} bossages")
    resultats = []
    for k, itf in enumerate(sorted(appuis, key=lambda i: tuple(np.round(i.monde(*i.polygone.centroid.coords[0]), 1)))):
        # le puits de la coque d'appui est taillé pour une tête M3 ISO 4762 (Ø5,5 + jeu)
        sous = {**liaison, "id": f"{liaison['id']}_{k + 1}", "nombre": 1, "_diametres": [2.5, 3.0]}
        resultats.append(liaison_vis(sous, bas, haut, itf, pieces))
    t = float(info["epaisseur"])
    for pt, axe, r in info["trous"]:
        p0, a = np.asarray(pt, dtype=float), np.asarray(axe, dtype=float)
        resultats[0].retirer(info["porteur"], cyl_entre(p0 - a * 0.5, p0 + a * (t + 0.5), r))
    return resultats


# --------------------------------------------------------------------------- trappe de batterie

LEVRE_TRAPPE = 3.0        # feuillure sous le bord de l'ouverture : la trappe y repose sur tout son pourtour
LARGEUR_CROCHET_TRAPPE = 8.0
EPAISSEUR_CROCHET_MAX = 2.0   # crochet de trappe : au-delà, la place prise sur l'ouverture dépasse le gain de tenue


def _boite(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float):
    m3 = manifold()
    return m3.Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def _empreinte_trappe(pieces: dict[str, Piece], couverts: list[str], Minv: np.ndarray, procede: str):
    """Ouverture d'une trappe de batterie dans le repère local d'une face du porteur : rectangle (r0, r1) qui découvre
    la batterie et sa sangle, élargi sur les deux petits côtés pour loger les crochets et leur flèche. Rend
    (r0, r1, axe des crochets, batteries) ou None (rien à changer sous cette coque)."""
    batteries = [pieces[i] for i in couverts if i in pieces and pieces[i].categorie in A_ATTEINDRE]
    if not batteries:
        return None
    pc = normes.PROCEDES[procede]
    jeu = pc["clip"] or 0.3
    h = max(pc["paroi_min"], 1.5 * pc["detail_min"], EPAISSEUR_CROCHET_MAX)
    ids_b = {b.id for b in batteries}
    # l'ouverture découvre aussi la sangle de la batterie (il faut l'ouvrir pour sortir la batterie)
    tenues = batteries + [q for q in pieces.values() if q.est_quincaillerie and q.solide is not None and q.liaison
                          and str((q.article or {}).get("norme", "")).startswith("sangle")
                          and any(b in q.liaison for b in ids_b)]
    coins = np.concatenate([_coins_locaux(boite_englobante(b.solide), Minv) for b in tenues])
    bmin, bmax = coins.min(axis=0), coins.max(axis=0)
    L = LEVRE_TRAPPE
    axe = 0 if bmax[0] - bmin[0] >= bmax[1] - bmin[1] else 1
    marge_c = 0.5 + 1.0 + h + jeu + L          # flèche du crochet (≤ 1 mm) + crochet + jeu + feuillure
    r0, r1 = bmin[:2] - 1.0 - L, bmax[:2] + 1.0 + L
    r0[axe], r1[axe] = bmin[axe] - marge_c, bmax[axe] + marge_c
    return r0, r1, axe, batteries


def _decoupe_trappe(coque_l, r0, r1, ext: np.ndarray, bas: float, haut: float, jeu: float, e: float, ep_min: float):
    """Ouverture et panneau de la trappe, chants au plus près de la normale à la peau.

    Un chant vertical dans une paroi inclinée de θ fait avec la peau un angle de 90° − θ : une arête en lame, sous la
    paroi minimale du procédé (fragile, et refusée par le contrôle d'imprimabilité). De chaque côté de l'ouverture
    (pente g de la peau extérieure, comptée vers l'extérieur) :
    - g ≤ 0 (la peau redescend vers l'extérieur) : le chant suit la normale à la peau, il s'évase vers l'extérieur
      (dépouille), la trappe entre toujours droit et ses deux arêtes sont franches ;
    - g > 0 : la normale ferait une contre-dépouille (la trappe ne rentrerait plus), le chant reste dans l'axe
      d'approche et l'arête vive du panneau est abattue par un méplat de hauteur c, avec c·cotθ ≥ ep_min (épaisseur
      lue depuis le chant) et e/cosθ − c ≥ ep_min (épaisseur lue sous le méplat) ; sans c possible, arête laissée.
    `ext` : peau extérieure relevée sur une grille 9 × 9 (indice x, indice y) couvrant r0..r1."""
    m3 = manifold()
    r0 = np.asarray(r0, dtype=float)
    r1 = np.asarray(r1, dtype=float)
    pas = (r1[:2] - r0[:2]) / 8.0
    # (axe, côté, pente vers l'extérieur, peau au bord le long du côté)
    cotes = []
    for axe in (0, 1):
        bord0 = ext[0, :] if axe == 0 else ext[:, 0]
        bord1 = ext[8, :] if axe == 0 else ext[:, 8]
        vois0 = ext[1, :] if axe == 0 else ext[:, 1]
        vois1 = ext[7, :] if axe == 0 else ext[:, 7]
        cotes.append((axe, -1, float(np.mean(bord0 - vois0)) / pas[axe], bord0))
        cotes.append((axe, +1, float(np.mean(bord1 - vois1)) / pas[axe], bord1))

    def prisme(retrait: float):
        sommets = []
        for z in (bas, haut):
            lim = {}
            for axe, cote, g, bord in cotes:
                x = float(r1[axe] if cote > 0 else r0[axe]) - cote * retrait
                if g <= 0.0:
                    x += cote * (-g) * (z - float(np.mean(bord)))
                lim[(axe, cote)] = x
            for x in (lim[(0, -1)], lim[(0, 1)]):
                for y in (lim[(1, -1)], lim[(1, 1)]):
                    sommets.append((x, y, z))
        return m3.Manifold.hull_points(sommets)
    ouverture = prisme(0.0)
    panneau = coque_l ^ prisme(jeu)
    for axe, cote, g, bord in cotes:
        if g <= 0.0:
            continue
        cos_t = 1.0 / math.sqrt(1.0 + g * g)
        c = ep_min * g + 0.05
        if e / cos_t - c < ep_min:
            continue
        x = float(r1[axe] if cote > 0 else r0[axe]) - cote * jeu
        larg = c / g + 0.5
        a0, a1 = sorted((x - cote * larg, x + cote * 1.0))
        # méplat qui suit la peau le long du côté : prisme dont le dessous passe c sous l'arête, d'un seul tenant
        ts = np.linspace(float(r0[1 - axe]), float(r1[1 - axe]), 9)
        ts[0] -= 1.0
        ts[-1] += 1.0
        pts = []
        for t, zb in zip(ts, bord):
            for a in (a0, a1):
                for z in (float(zb) - c, haut + 1.0):
                    pts.append((a, float(t), z) if axe == 0 else (float(t), a, z))
        meplat = m3.Manifold.hull_points(pts)
        panneau = panneau - meplat
    return ouverture, panneau


def trappes_de_batterie(graphe: dict[str, Any], pieces: dict[str, Piece], liaisons: list[dict[str, Any]],
                        decisions: list[dict[str, Any]], fixer) -> list[dict[str, Any]]:
    """Trappe de batterie : une batterie qu'on change souvent ne se sort pas en dévissant le boîtier. Toute coque vissée
    posée sur la face cachée de l'objet (dessous) qui couvre une batterie reçoit, en face d'elle, une ouverture fermée
    par une trappe découpée dans sa propre paroi : la trappe repose sur une feuillure, deux crochets en porte-à-faux
    la retiennent sous des gâches de la coque, une encoche au bord permet de l'ouvrir à l'ongle. C'est la porte de pile
    des télécommandes, manettes et jouets. Rend les liaisons (clip) créées."""
    from application.engineering_assembly import matrice_vers_3x4
    from application.engineering_mates import mat, proc
    m3 = manifold()
    vissees = {l["entre"][1] for l in liaisons if l.get("type") == "vis"} | {l["entre"][0] for l in liaisons
                                                                            if l.get("type") == "vis"}
    nouvelles = []
    for coque in [p for p in list(pieces.values()) if (p.parametres or {}).get("habillage") == "coque"]:
        par = coque.parametres
        if par.get("face") != "dessous" or par.get("forme") == "carene" or coque.id not in vissees:
            continue
        R = pieces.get(par.get("porteur"))
        if R is None:
            continue
        sens = 1 if float(np.asarray(par["axe_monde"])[2]) > 0 else -1
        Minv, M = _local(R, sens)
        emp = _empreinte_trappe(pieces, par.get("couverts") or [], Minv, coque.procede)
        if emp is None:
            continue
        r0, r1, axe, batteries = emp
        eps = mat(coque)["clip"]
        if not eps:
            decisions.append({"sujet": "carénage", "decision": f"pas de trappe dans {coque.id}",
                              "raison": f"{mat(coque)['nom']} ne supporte pas la flexion d'un crochet"})
            continue
        pc = proc(coque)
        jeu = pc["clip"] or 0.3
        e = float(par["paroi"])
        h = max(pc["paroi_min"], 1.5 * pc["detail_min"], 1.2)
        L = LEVRE_TRAPPE
        # paroi au droit de l'ouverture : peaux intérieure et extérieure relevées par rayons (la trappe épouse le galbe)
        coque_l = coque.solide.transform(matrice_vers_3x4(Minv))
        cb = boite_englobante(coque_l)
        portee = float(cb[1][2]) + 10.0
        depart = 0.5

        def peaux(x: float, y: float):
            coups = sorted(float(t.distance) * (portee - depart) for t in coque_l.ray_cast((x, y, depart), (x, y, portee)))
            # la paroi du fond est la dernière traversée (un rayon parti dans un bossage n'en voit que la sortie)
            return (coups[-2] + depart, coups[-1] + depart) if len(coups) >= 2 else None
        grille = [peaux(float(x), float(y)) for x in np.linspace(r0[0], r1[0], 9) for y in np.linspace(r0[1], r1[1], 9)]
        if any(g is None for g in grille):
            decisions.append({"sujet": "carénage", "decision": f"pas de trappe dans {coque.id}",
                              "raison": "l'ouverture en face de la batterie déborderait de la paroi (bord de la coque)"})
            continue
        # aucun bossage ni puits de vis dans l'ouverture ou sa feuillure
        r_b = float(par.get("r_bossage") or 0.0)
        bos = [(Minv @ np.r_[np.asarray(pt, dtype=float), 1.0])[:2] for pt in par.get("bossages_monde") or []]
        if any(max(r0[0] - L - bx, 0.0, bx - r1[0] - L) ** 2 + max(r0[1] - L - by, 0.0, by - r1[1] - L) ** 2
               < (r_b + 0.5) ** 2 for bx, by in bos):
            decisions.append({"sujet": "carénage", "decision": f"pas de trappe dans {coque.id}",
                              "raison": "un bossage de vissage tombe dans l'ouverture en face de la batterie"})
            continue
        # galbe : pente de la peau au plus 35° sur l'ouverture, pour que la trappe entre droit et repose sur sa feuillure
        ext = np.array([g[1] for g in grille]).reshape(9, 9)
        pas = (np.asarray(r1[:2]) - np.asarray(r0[:2])) / 8.0
        pente = max(float(np.abs(np.diff(ext, axis=0)).max() / pas[0]), float(np.abs(np.diff(ext, axis=1)).max() / pas[1]))
        if pente > math.tan(math.radians(35.0)):
            decisions.append({"sujet": "carénage", "decision": f"pas de trappe dans {coque.id}",
                              "raison": f"paroi trop galbée en face de la batterie (pente {math.degrees(math.atan(pente)):.0f}°)"})
            continue
        # le prisme de découpe part juste sous la peau intérieure la plus basse de l'anneau (jamais dans le porteur)
        bas = max(0.5, min(g[0] for g in grille) - 0.3)
        ouverture, panneau = _decoupe_trappe(coque_l, r0, r1, ext, bas, float(ext.max()) + 1.0, jeu, e,
                                             1.1 * pc["paroi_min"])
        # feuillure : la paroi décalée d'une épaisseur vers l'intérieur, sur un anneau de ±L autour du bord
        anneau = (_boite(r0[0] - L, r1[0] + L, r0[1] - L, r1[1] + L, bas, portee)
                  - _boite(r0[0] + L, r1[0] - L, r0[1] + L, r1[1] - L, bas - 1.0, portee + 1.0))
        feuillure = ((coque_l ^ _boite(r0[0] - L, r1[0] + L, r0[1] - L, r1[1] + L, bas, portee)).translate((0.0, 0.0, -e))
                     ^ anneau) - (coque_l ^ ouverture)
        # encoche d'ouverture à l'ongle, à cheval sur le bord, côté du premier crochet
        mil = 0.5 * (r0 + r1)
        q_enc = [0.0, 0.0]
        q_enc[axe] = float(r1[axe])
        q_enc[1 - axe] = float(mil[1 - axe])
        pe = peaux(q_enc[0], q_enc[1])
        # creusée sans descendre sous la paroi minimale du procédé (la trappe reste imprimable)
        c_enc = np.array([q_enc[0], q_enc[1], pe[1] + 6.0 - max(0.0, min(1.0, e - pc["paroi_min"] - 0.1))])
        d_enc = np.zeros(3)
        d_enc[1 - axe] = 6.0
        from application.engineering_mates import cyl_entre
        encoche = cyl_entre(c_enc - d_enc, c_enc + d_enc, 6.0)
        coque_n = coque_l - ouverture + feuillure - encoche
        panneau = panneau - encoche
        monde = matrice_vers_3x4(M)
        feuillure_w = feuillure.transform(monde)
        gene = [q.id for q in pieces.values() if q.id not in (coque.id,) and q.solide is not None
                and volume(feuillure_w ^ q.solide) > 0.01]
        if gene:
            decisions.append({"sujet": "carénage", "decision": f"pas de trappe dans {coque.id}",
                              "raison": f"la feuillure de l'ouverture couperait {', '.join(gene)}"})
            continue
        ancien = coque.solide
        coque.solide = coque_n.transform(monde)
        tid = f"trappe_{coque.id}"
        tp = panneau.transform(monde)
        bt = boite_englobante(tp)
        trappe = Piece(id=tid, nom=f"Trappe de batterie de {coque.nom.lower()}", forme="plaque",
                       dims=[float(r1[0] - r0[0] - 2 * jeu), float(r1[1] - r0[1] - 2 * jeu), e],
                       matiere=coque.matiere, procede=coque.procede, origine="fabrique",
                       fonction="fermer l'accès à la batterie, ouverte sans outil", orientation_deg=R.orientation_deg)
        trappe.centre = (bt[0] + bt[1]) / 2.0
        trappe.solide = tp
        trappe.arrondi = False
        trappe.parametres = {"habillage": "trappe", "coque": coque.id, "porteur": R.id, "face": par["face"],
                             "couverts": [b.id for b in batteries], "paroi": e}
        pieces[tid] = trappe
        graphe.setdefault("pieces", []).append({"id": tid, "nom": trappe.nom, "fonction": trappe.fonction,
                                               "forme": "plaque", "dims": trappe.dims, "matiere": coque.matiere,
                                               "procede": coque.procede, "origine": "fabrique", "reference": ""})
        liaison = {"id": f"clip_{tid}", "type": "clip", "entre": [coque.id, tid], "demontable": True, "nombre": 2,
                   "_trappe": {"M": M.tolist(), "axe": axe, "r0": r0.tolist(), "r1": r1.tolist(), "e": e,
                               "h": h, "jeu": jeu, "levre": L},
                   "justification": "trappe de batterie : changer la batterie sans outil ni dépose du boîtier"}
        graphe["liaisons"].append(liaison)
        if fixer is not None and not fixer(liaison):
            coque.solide = ancien
            continue
        nouvelles.append(liaison)
        decisions.append({"sujet": "carénage", "decision": f"trappe de batterie clipsée dans {coque.id}",
                          "raison": f"{', '.join(b.id for b in batteries)} se change sans outil : ouverture "
                                    f"{r1[0] - r0[0]:.0f}×{r1[1] - r0[1]:.0f} mm en face d'elle sur la face cachée, "
                                    f"trappe sur feuillure de {L:.0f} mm, deux crochets et une encoche à l'ongle"})
    return nouvelles


def _fixation_trappe(liaison: dict[str, Any], coque: Piece, trappe: Piece, pieces: dict[str, Piece]) -> list[Any]:
    """Deux crochets en porte-à-faux sous la trappe (un par petit côté), becs à 45° qui passent sous des gâches de la
    coque : la trappe se clipse en la poussant et s'ouvre en tirant à l'encoche. Longueur de crochet la plus grande
    que l'espace libre permet, contre-dépouille bornée par la déformation admissible de la matière (ε ≤ 0,7 ε adm,
    usage répété) : ε = 1,5 y h / l²."""
    from application.engineering_assembly import ErreurConception, matrice_vers_3x4
    from application.engineering_mates import Resultat, mat
    m3 = manifold()
    info = liaison["_trappe"]
    M = np.asarray(info["M"], dtype=float)
    monde = matrice_vers_3x4(M)
    axe, r0, r1 = int(info["axe"]), np.asarray(info["r0"]), np.asarray(info["r1"])
    e, h_min, jeu, L = (float(info[k]) for k in ("e", "h", "jeu", "levre"))
    eps = float(mat(trappe)["clip"])
    E = float(mat(trappe)["module"])
    b = LARGEUR_CROCHET_TRAPPE
    autres = [q for q in pieces.values() if q.id not in (coque.id, trappe.id) and q.solide is not None]
    mil = 0.5 * (r0 + r1)
    r = Resultat(f"{liaison['id']}_1", "clip", [trappe.id, coque.id])
    calculs = []
    panneau_l = trappe.solide.transform(matrice_vers_3x4(np.linalg.inv(M)))
    pb = boite_englobante(panneau_l)
    enveloppe_l = coque.solide.hull().transform(matrice_vers_3x4(np.linalg.inv(M)))

    def dessous(x: float, y: float) -> float | None:
        """Peau intérieure de la trappe (son dessous) à l'aplomb de (x, y), repère local."""
        z0, z1 = float(pb[0][2]) - 1.0, float(pb[1][2]) + 1.0
        coups = [float(t.distance) * (z1 - z0) + z0 for t in panneau_l.ray_cast((x, y, z0), (x, y, z1))]
        return min(coups) if coups else None
    # positions candidates le long du côté : au milieu, puis de part et d'autre (sangle, câble au milieu)
    demi = 0.5 * float(r1[1 - axe] - r0[1 - axe]) - L - b / 2.0 - 1.0
    decalages = [0.0] + [s_ * k for k in (6.0, 10.0, 14.0, 18.0, 22.0) if k <= demi for s_ in (1.0, -1.0)]
    for cote in (+1, -1):
        bord = float(r1[axe] if cote > 0 else r0[axe])
        f = bord - cote * (L + jeu)                       # face extérieure du crochet (côté gâche)
        retenu = None
        for dec in decalages:
            c_w = float(mil[1 - axe]) + dec
            pts = []
            for o in (0.0, -EPAISSEUR_CROCHET_MAX):
                for w in (-b / 2.0, 0.0, b / 2.0):
                    q = [0.0, 0.0]
                    q[axe], q[1 - axe] = f + cote * o, c_w + w
                    pts.append(dessous(q[0], q[1]))
            if any(z is None for z in pts):
                continue
            zi = min(pts)
            for l in (14.0, 12.0, 10.0, 8.0):
                # contre-dépouille de 1 mm, puis crochet le plus épais que la déformation admet (tenue ∝ h² ε)
                y = 1.0
                h = min(EPAISSEUR_CROCHET_MAX, 0.7 * eps * l * l / (1.5 * y))
                if h < h_min:
                    h = h_min
                    y = min(1.0, 0.7 * eps * l * l / (1.5 * h))
                if y < 0.4:
                    continue
                lip = y / math.tan(math.radians(30.0))
                d_ret = l - lip
                D_c = d_ret - y + jeu                         # dessous de la gâche, sur la face de retenue à 45°
                if D_c < e + 1.0:
                    continue

                def boite_axe(o0, o1, d0, d1, w):
                    """Boîte en coordonnées (o : vers l'extérieur du côté, d : profondeur sous la peau intérieure)."""
                    a0, a1 = sorted((f + cote * o0, f + cote * o1))
                    lo = [(0.0, 0.0), (0.0, 0.0)]
                    lo[axe] = (a0, a1)
                    lo[1 - axe] = (c_w - w / 2.0, c_w + w / 2.0)
                    return _boite(lo[0][0], lo[0][1], lo[1][0], lo[1][1], zi - d1, zi - d0)
                poutre = boite_axe(-h, 0.0, -0.4, l, b)
                pts3 = []
                for (o, d) in ((-0.01, d_ret - y), (y, d_ret), (-0.01, l)):
                    for w in (-b / 2.0, b / 2.0):
                        p = [0.0, 0.0, zi - d]
                        p[axe] = f + cote * o
                        p[1 - axe] = c_w + w
                        pts3.append(tuple(p))
                bec = m3.Manifold.hull_points(pts3)
                gache = boite_axe(jeu, jeu + 2 * L, e - 0.2, D_c, b + 4.0)
                # la gâche monte jusqu'à la paroi, hors de l'ouverture, sans sortir de l'enveloppe de la coque :
                # sur une coque galbée la feuillure peut passer plus haut que le dessous de la trappe au crochet
                colonne = boite_axe(L + jeu, jeu + 2 * L, -(e + 2.0 * L + 5.0), D_c, b + 4.0) ^ enveloppe_l
                gache = gache + colonne
                crochet_w = (poutre + bec).transform(monde)
                gache_w = gache.transform(monde)
                if len((coque.solide + gache_w).decompose()) > len(coque.solide.decompose()):
                    continue
                if any(volume(crochet_w ^ q.solide) > 0.01 or volume(gache_w ^ q.solide) > 0.01 for q in autres):
                    continue
                retenu = (l, h, y, lip, crochet_w, bec.transform(monde), gache_w)
                break
            if retenu is not None:
                break
        if retenu is None:
            raise ErreurConception(f"{liaison['id']} : pas d'espace libre sous la trappe pour un crochet")
        l, h, y, lip, crochet_w, bec_w, gache_w = retenu
        res = normes.clip_cantilever(l, h, b, y, E, 30.0, 0.4)
        calculs.append({"longueur_mm": round(l, 2), "epaisseur_mm": round(h, 2), "largeur_mm": b,
                        "contre_depouille_mm": round(y, 2), "deformation": round(res["deformation"], 4),
                        "deformation_admissible": eps, "effort_emboitement_N": round(res["effort_emboitement_N"], 1),
                        "nombre": 1, "angle_retenue_deg": 45.0})
        r.ajouter(trappe.id, crochet_w)
        r.elastiques.append({"piece": trappe.id, "solide": bec_w, "contre": coque.id, "liaison": r.id})
        r.ajouter(coque.id, gache_w)
    approche = M[:3, 2] / np.linalg.norm(M[:3, 2])
    r.contraintes.append({"piece": trappe.id, "par_rapport_a": coque.id, "approche": approche.tolist(), "exacte": True})
    r.calculs.update({"crochets": calculs, "methode": "poutre encastrée de section constante : ε = 1,5 y h / l²",
                      "feuillure_mm": L, "ouverture_mm": [round(float(r1[0] - r0[0]), 1), round(float(r1[1] - r0[1]), 1)]})
    r.decisions.append({"sujet": liaison["id"], "decision": "2 crochets à bec 45° sous des gâches de la coque",
                        "raison": f"{mat(trappe)['nom']} admet ε = {eps:.1%} ; ε calculée "
                                  f"{max(c['deformation'] for c in calculs):.2%} (≤ 70 % pour un usage répété)"})
    r.etapes.append(f"Poser {trappe.nom} dans son ouverture et la pousser jusqu'au déclic des deux crochets "
                    "(ouverture : tirer à l'encoche).")
    return [r]


# --------------------------------------------------------------------------- arêtes adoucies

# Rayon d'arête cassée selon le procédé : chanfrein/congé d'ébavurage en usinage, rayon naturel de la buse en FDM,
# moule dépouillé et arrondi en moulage. Plafonné au quart de la plus petite cote (la forme ne change pas).
RAYON_ARETE_3D = {"usinage": 0.8, "decoupe_plaque": 0.5, "impression_fdm": 1.2, "impression_sls": 1.0,
                  "impression_resine": 0.8, "moulage": 1.5, "tolerie": 0.5}


def arete_cassee(p: Piece):
    """Solide de rendu d'une pièce fabriquée en bloc aux arêtes cassées (rayon d'ébavurage du procédé, au plus le
    quart de la plus petite cote), ou None. Cosmétique comme le filetage au noyau : la pièce d'ingénierie (contrôles,
    STL, masses) garde ses arêtes vives, l'écart est de l'ordre du dixième de millimètre cube par arête."""
    from application.engineering_assembly import matrice_vers_3x4
    from application.engineering_composants import _coussin
    if p.origine != "fabrique" or p.forme != "bloc" or p.final is None or (p.parametres or {}).get("habillage"):
        return None
    r0 = RAYON_ARETE_3D.get(p.procede)
    if not r0:
        return None
    t = p.taille_locale()
    r = min(r0, 0.25 * float(min(t)))
    if r < 0.3:
        return None
    enveloppe = _coussin(float(t[0]), float(t[1]), float(t[2]), r).transform(matrice_vers_3x4(p.repere()))
    apres = p.final ^ enveloppe
    if apres.is_empty() or len(apres.decompose()) != len(p.final.decompose()):
        return None
    return apres


def parties_de_rendu_fabriquee(p: Piece) -> list[tuple[Any, dict[str, Any]]] | None:
    """Coque bicolore : bandeau de la livrée sur la partie basse (lèvre et flancs), teinte principale au-dessus. Même
    géométrie que la pièce, seule la matière d'aspect change. None pour une pièce d'une seule teinte."""
    par = p.parametres or {}
    livree = par.get("livree")
    if par.get("habillage") != "coque" or not livree or p.final is None:
        return None
    m3 = manifold()
    b = boite_englobante(p.final)
    H = float(par.get("H", b[1][2] - b[0][2]))
    haut = par.get("face") == "dessus"
    z_lim = (b[0][2] + 0.30 * H) if haut else (b[1][2] - 0.30 * H)
    if par.get("forme") == "carene":
        # carène : œuvres mortes à la teinte de la coque, œuvres vives (sous la flottaison, 45 % du creux) à la
        # teinte sombre du bandeau, comme une peinture antisalissure
        z_eau = b[0][2] + 0.45 * H
        t = (b[1] - b[0]) + 4.0
        vives = m3.Manifold.cube([float(t[0]), float(t[1]), float(z_eau - b[0][2] + 2.0)], False) \
            .translate((float(b[0][0] - 2.0), float(b[0][1] - 2.0), float(b[0][2] - 2.0)))
        aspect = lambda cle: {"couleur": tuple(livree[cle][0]), "metal": float(livree[cle][1]), "rugosite": float(livree[cle][2])}
        morceaux = [(p.final - vives, aspect("coque")), (p.final ^ vives, aspect("bandeau"))]
        return [(s_.simplify(1e-3), asp) for s_, asp in morceaux if not s_.is_empty()] or None
    t = (b[1] - b[0]) + 4.0
    bas = m3.Manifold.cube([float(t[0]), float(t[1]), float(abs(z_lim - (b[0][2] - 2.0)) if haut else abs(b[1][2] + 2.0 - z_lim))], False)
    bas = bas.translate((float(b[0][0] - 2.0), float(b[0][1] - 2.0), float(b[0][2] - 2.0) if haut else float(z_lim)))
    bandeau = p.final ^ bas
    principal = p.final - bas
    aspect = lambda cle: {"couleur": tuple(livree[cle][0]), "metal": float(livree[cle][1]), "rugosite": float(livree[cle][2])}
    morceaux = [(principal, aspect("coque")), (bandeau, aspect("bandeau"))]
    if haut and par.get("b") and par.get("a") and par.get("visiere", True):
        # visière : verre fumé sur le haut du nez (avant = −Y du repère de conception), fenêtre des capteurs d'un
        # engin, pare-brise d'un véhicule ; découpée dans le repère de la coque, matière d'aspect seulement
        from application.engineering_assembly import matrice_vers_3x4, rotation_z, translation
        a_, b_ = float(par["a"]), float(par["b"])
        Mloc = translation([p.centre[0], p.centre[1], b[0][2]]) @ rotation_z(p.orientation_deg)
        zone = m3.Manifold.cube([1.7 * a_, 0.75 * b_, 2.0 * H], False).translate((-0.85 * a_, -1.05 * b_, 0.42 * H))
        zone = zone.transform(matrice_vers_3x4(Mloc))
        visiere = principal ^ zone
        if not visiere.is_empty():
            morceaux = [(principal - zone, aspect("coque")), (visiere, {"couleur": (16, 20, 26), "metal": 0.0,
                                                                       "rugosite": 0.04, "texture": None}),
                        (bandeau, aspect("bandeau"))]
    sortie = [(s_.simplify(1e-3), asp) for s_, asp in morceaux if not s_.is_empty()]
    return sortie or None
