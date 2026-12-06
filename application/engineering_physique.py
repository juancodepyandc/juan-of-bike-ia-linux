"""Validation physique d'un assemblage conçu : est-ce que l'objet fonctionnera une fois fabriqué et monté ?

Outils qu'Aurora appelle elle-même sur chaque conception (via `engineering_assembly_pipeline.calculer`) et dont elle
exploite les résultats : chaque échec revient au modèle local sous forme d'un écart ET d'un remède chiffré (épaisseur à
donner, masse à retirer, pièce à déplacer de tant de millimètres), comme le reste du vérificateur.

1. Masses réalistes : un composant du commerce n'est pas un bloc plein de sa matière (un moteur brushless de Ø28×30 mm
   pèse ~35 g, pas 140 g d'acier ; une hélice de 4 pouces ~3 g). Densités apparentes mesurées sur des pièces du
   commerce, masse déclarée par la lecture prioritaire (`masse_kg`).
2. Contexte de service déduit de la conception, jamais du sujet : engin volant (pièces tournantes portantes), objet
   fixé à un support existant (mur, plafond, établi…), objet posé au sol.
3. Engin volant : poussée maximale estimée par la théorie de la quantité de mouvement (puissance du moteur, disque de
   l'hélice, vitesse en bout de pale bornée), rapport poussée/poids, gaz au stationnaire, écart du centre de gravité au
   centre de poussée, autonomie (énergie de la batterie / puissance de stationnaire).
4. Résistance : éléments finis de TOUT l'assemblage (engineering_fem : voxels, hexaèdres à modes incompatibles), pièces
   liées entre elles, charges déduites de la fonction (poussée maximale et atterrissage dur pour un engin volant,
   poids propre et charges d'usage normatives ou déclarées sinon). Coefficient de sécurité de chaque pièce fabriquée,
   flèche relative, et efforts dans chaque liaison vissée comparés à la capacité des vis (traction, cisaillement,
   arrachement du filet dans la matière hôte).
"""
from __future__ import annotations

import math
import time
from typing import Any

import numpy as np

from application import engineering_standards as normes
from application.engineering_assembly import Piece, boite_englobante, vers_trimesh, volume

G = 9.81
RHO_AIR = 1.225                       # kg/m³, air standard au niveau de la mer
SECURITE_STATIQUE = 2.0               # coefficient de sécurité visé sur la limite de la matière (charges de service)
SECURITE_VIS = 2.0
LIAISONS_SEMI_RIGIDES = True          # vis : collé dans le cône de pression, contact unilatéral ailleurs (sinon tout collé)
# frottement sec au contact de deux faces serrées (la plus faible des deux familles) : acier non traité 0,2 (coefficient
# de glissement de la classe D, EN 1090-2 tableau 18), bois sur bois 0,4, polymères et composites 0,3
FROTTEMENT_SEC = {"metal": 0.2, "bois": 0.4, "polymere": 0.3, "composite": 0.3}
RAIDEUR_INTERFACE = 10.0              # ressort d'interface par nœud = 10 × E h (pénalité : interpénétration < 1 % de h)
FLECHE_RELATIVE_MAX = 1.0 / 100.0     # flèche / longueur de la pièce sous charges de service (au-delà : trop souple)
POUSSEE_POIDS_MIN = 2.0               # règle des multirotors : en dessous, plus de réserve pour manœuvrer ni contrer le vent
# poussée/poids minimale selon la mission lue dans la demande (Webiano, « Thrust-to-weight ratio », tableaux « typical
# ratios by drone category » et « decision guide » : course 10:1 à 15:1, freestyle 6:1 à 10:1, FPV cinéma 3:1 à 5:1,
# vent côtier ou de montagne 3:1 ou plus, gros porteurs et agricoles 1,6:1 à 2:1 ; guide de conception heavy-lift :
# 1,8 à 2,2 × la masse au décollage). Valeur basse de chaque fourchette ; sans mission reconnue : 2:1.
POUSSEE_POIDS_PAR_USAGE = (           # motifs (mots entiers, préfixes notés \w*) → minimum, libellé
    (r"course|racing|racer", 10.0, "course"),
    (r"freestyle|voltige|acrobat\w*", 6.0, "freestyle / voltige"),
    (r"cinewhoop|fpv", 3.0, "FPV cinéma"),
    (r"vents?|rafales?|venteux|c[oô]tier|montagnes?|littoral", 3.0, "vol par vent fort"),
    (r"agricole|[ée]pandage|pulv[ée]ris\w*|heavy[- ]lift|gros porteur|charges? lourdes?|transport de charges?",
     1.8, "gros porteur"),
)
GAZ_STATIONNAIRE_MAX = 0.5
ECART_CG_RELATIF_MAX = 0.10           # écart CG / centre de poussée ≤ 10 % du rayon des rotors (différentiel de gaz)
FACTEUR_ATTERRISSAGE = 4.0            # atterrissage dur d'un petit drone : 4 g (règle de conception des petits UAV)
FACTEUR_USAGE = 2.0                   # poids propre + charges de service, majorés pour les chocs d'usage d'un objet posé

# Densité apparente (g/cm³ de l'enveloppe déclarée) des composants du commerce, mesurée sur des articles courants :
# moteur brushless 2306 (Ø28×32 mm, 33 g), LiPo 4S 1500 mAh (75×35×35 mm, 190 g), servo SG90 (23×12×29, 9 g) et
# MG996R (40×20×43, 55 g), NEMA 17 (42×42×40, 280 g), roulement 608 (Ø22×7, 12 g), roue 1/10 pneu compris (Ø110×45,
# 80 g), caméra FPV (19×19×20, 6 g), HC-SR04 (45×20×15, 8,5 g), carte de vol (30×30×5, 7 g), motoréducteur TT.
DENSITE_APPARENTE = {"moteur_brushless": 1.9, "batterie_lipo": 2.05, "servomoteur": 1.4, "moteur_pas_a_pas": 4.0,
                     "roulement": 4.5, "roue": 0.25, "camera": 0.9, "capteur_ultrason": 0.65, "carte_electronique": 1.0,
                     "motoreducteur": 1.6, "joystick": 0.8, "antenne": 0.6, "ecran": 1.2, "interrupteur": 0.9,
                     "bouton_poussoir": 0.9}
MASSE_SURFACIQUE_HELICE = 0.028       # g/cm² de D² : 4 po ≈ 2,9 g, 5 po ≈ 4,5 g, 10 po ≈ 18 g (hélices plastique)
PUISSANCE_MASSIQUE_MOTEUR = 8.0       # W/g, puissance électrique continue max d'un moteur brushless de modélisme
FIGURE_MERITE = 0.55                  # rendement d'une hélice de modélisme au point fixe (0,5 à 0,65)
RENDEMENT_ELEC = 0.80                 # moteur + variateur
VITESSE_BOUT_PALE_MAX = 190.0         # m/s (≈ Mach 0,55) : au-delà le rendement s'effondre et le bruit explose
ENERGIE_MASSIQUE_LIPO = 0.150         # Wh/g d'un pack LiPo complet
DECHARGE_UTILE = 0.80                 # on ne vide pas une LiPo sous 20 %

# Charges d'usage normatives d'une pièce PORTEUSE quand la lecture n'en déclare aucune (ordres de grandeur des essais
# statiques de mobilier, EN 1730 table 1000 N, EN 1728 assise 1300 N, EN 16122 tablette 1,5 kg/dm²). Reconnue par le
# rôle écrit dans son nom ou sa fonction, jamais par le sujet de la demande.
ROLES_PORTEURS = (
    (("plateau", "dessus de table", "table"), {"force_n": 1000.0, "nature": "charge verticale d'usage d'une table (EN 1730)"}),
    (("assise", "siege", "banc", "tabouret", "marche"), {"force_n": 1300.0, "nature": "personne assise (EN 1728)"}),
    (("tablette", "etagere", "rayon"), {"pression_n_m2": 1470.0, "nature": "tablette chargée à 1,5 kg/dm² (EN 16122)"}),
)
# Impression FDM courante : 3 périmètres de 0,4 mm (et autant en dessus / dessous), remplissage 20 % (réglage par
# défaut des slicers libres PrusaSlicer et Cura, 15 à 20 %)
PAROIS_FDM_MM = 1.2
REMPLISSAGE_FDM = 0.20
CATEGORIES_ACTIVES = ("moteur", "servo", "motoreducteur", "batterie", "carte", "capteur", "camera", "helice", "ecran",
                      "esc", "controleur", "pompe", "verin", "actionneur")
# Pièces de l'environnement (non fabriquées, infiniment raides) auxquelles l'objet est fixé
ROLES_ENVIRONNEMENT = ("mur", "cloison", "plafond", "sol", "etabli", "plan_de_travail", "poutre_existante", "chassis_existant")


def _slug(t: Any) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    return "".join(c if c.isalnum() else "_" for c in t)


def donnee_de_lecture(graphe: dict[str, Any], p: Piece) -> dict[str, Any]:
    par_id = {d["id"]: d for d in graphe.get("pieces", [])}
    return par_id.get(p.id) or par_id.get(p.base_id or "") or {}


def est_environnement(p: Piece, d: dict[str, Any] | None = None) -> bool:
    texte = f" {_slug(p.base_id or p.id)} {_slug(p.nom)} {_slug((d or {}).get('fonction'))} "
    return p.origine != "fabrique" and p.categorie is None and any(f"_{r}_" in f"_{texte}_".replace(" ", "_")
                                                                   for r in ROLES_ENVIRONNEMENT)


def masse_g(p: Piece, d: dict[str, Any] | None = None) -> tuple[float, str]:
    """Masse réaliste d'une pièce et sa provenance."""
    d = d or {}
    if d.get("masse_g"):
        return float(d["masse_g"]), "déclarée par la lecture"
    if (p.parametres or {}).get("masse_g"):
        return float(p.parametres["masse_g"]), "fiche du composant"
    art = article_du_catalogue(p)
    if art and art.get("masse_g"):
        return float(art["masse_g"]), f"catalogue : {art['ref']}"
    solide = p.final if p.final is not None else p.solide
    v_cm3 = volume(solide) * 1e-3 if solide is not None else 0.0
    if p.origine == "achete" and p.categorie == "helice":
        D_cm = float(p.dims[0]) / 10.0
        return MASSE_SURFACIQUE_HELICE * D_cm ** 2, "hélice du commerce (0,028 g/cm² × D²)"
    if p.origine == "achete":
        try:
            from application.engineering_catalogue import densite_enveloppe
            dc = densite_enveloppe(p.categorie)
        except Exception:  # noqa: BLE001
            dc = None
        if dc:
            env = np.prod(p.taille_locale()) * 1e-3 if p.forme in ("bloc",) else v_cm3
            return float(env) * dc, f"densité d'enveloppe mesurée sur le catalogue ({p.categorie}, {dc:.2f} g/cm³)"
    if p.origine == "achete" and p.categorie in DENSITE_APPARENTE:
        env = np.prod(p.taille_locale()) * 1e-3 if p.forme in ("bloc",) else v_cm3
        return float(env) * DENSITE_APPARENTE[p.categorie], f"densité apparente d'un {p.categorie} du commerce"
    if p.procede == "impression_fdm" and solide is not None:
        # une pièce imprimée en dépôt de fil n'est pas pleine : parois (périmètres, dessus, dessous) puis remplissage
        try:
            aire = float(vers_trimesh(solide).area)
        except Exception:  # noqa: BLE001
            aire = 0.0
        v = v_cm3 * 1e3
        coque = min(v, aire * PAROIS_FDM_MM)
        v_eff = (coque + REMPLISSAGE_FDM * (v - coque)) * 1e-3
        return v_eff * normes.MATIERES[p.matiere]["densite"], (
            f"impression FDM : parois {PAROIS_FDM_MM:g} mm + remplissage {REMPLISSAGE_FDM * 100:.0f} % "
            f"({normes.MATIERES[p.matiere]['nom']})")
    return v_cm3 * normes.MATIERES[p.matiere]["densite"], f"volume × densité ({normes.MATIERES[p.matiere]['nom']})"


def masses(pieces: dict[str, Piece], graphe: dict[str, Any]) -> dict[str, Any]:
    from application.engineering_assembly import vers_trimesh
    m, c, prov = {}, {}, {}
    for p in pieces.values():
        d = donnee_de_lecture(graphe, p)
        if est_environnement(p, d):
            continue
        m[p.id], prov[p.id] = masse_g(p, d)
        solide = p.final if p.final is not None else p.solide
        mesh = vers_trimesh(solide)
        c[p.id] = np.asarray(mesh.center_mass if mesh.is_volume else mesh.bounds.mean(axis=0), dtype=float)
    total = float(sum(m.values()))
    cg = sum(c[k] * m[k] for k in m) / max(total, 1e-9)
    return {"masses_g": m, "centres": c, "provenance": prov, "total_g": total, "cg": cg}


# --------------------------------------------------------------------------- contexte de service

def rotors_portants(pieces: dict[str, Piece]) -> list[Piece]:
    from application.engineering_composants import TOURNANTES
    return [p for p in pieces.values() if p.categorie in TOURNANTES and p.origine == "achete"
            and (p.forme in ("cylindre", "tube")) and getattr(p, "axe", "z") == "z"]


def est_actif(pieces) -> bool:
    """Objet actif : il porte un actionneur, une source d'énergie ou de l'électronique (pas un meuble passif)."""
    vals = pieces.values() if isinstance(pieces, dict) else pieces
    return any(q.origine != "fabrique" and str(q.categorie or "").startswith(CATEGORIES_ACTIVES) for q in vals)


def fixations_exterieures(pieces: dict[str, Piece], graphe: dict[str, Any]) -> list[Piece]:
    """Pièces FABRIQUÉES qui déclarent des trous de fixation (« fixation_exterieure » de la lecture) : ces trous ne
    servent aucune liaison de l'assemblage (le moteur usine les siens), ils fixent l'objet à un support qui n'est pas
    modélisé (« fixé au mur par deux vis »). L'objet est alors tenu par eux, pas posé."""
    return [p for p in pieces.values() if p.origine == "fabrique" and not p.est_quincaillerie
            and isinstance(donnee_de_lecture(graphe, p).get("fixation_exterieure"), dict)]


def contexte_de_service(pieces: dict[str, Piece], graphe: dict[str, Any]) -> dict[str, Any]:
    ctx = _contexte(pieces, graphe)
    ctx["actif"] = est_actif(pieces)
    return ctx


def _contexte(pieces: dict[str, Piece], graphe: dict[str, Any]) -> dict[str, Any]:
    env = [p.id for p in pieces.values() if est_environnement(p, donnee_de_lecture(graphe, p))]
    rot = rotors_portants(pieces)
    fabriquees = [p for p in pieces.values() if p.origine == "fabrique" and not p.est_quincaillerie]
    if not fabriquees:
        return {"type": "aucun", "raison": "aucune pièce fabriquée : assemblage de composants du commerce seuls"}
    # engin volant : au moins deux rotors portants (multirotor, coaxial) ou un rotor portant et une autre hélice
    # (rotor de queue) ; un seul rotor sans anticouple est un banc moteur, pas un engin
    autres_helices = [p for p in pieces.values() if p.categorie == "helice" and p not in rot]
    if (len(rot) >= 2 or (len(rot) == 1 and autres_helices)) and not env:
        return {"type": "vol", "rotors": [p.id for p in rot],
                "raison": f"{len(rot)} pièce(s) tournante(s) portante(s) d'axe vertical : engin volant"}
    if env:
        return {"type": "fixe", "environnement": env, "raison": f"fixé à {', '.join(env)} (support existant)"}
    fix = [p.id for p in fixations_exterieures(pieces, graphe)]
    if fix:
        return {"type": "fixe", "environnement": [], "fixations": fix,
                "raison": f"fixé à un support extérieur (mur, plafond, bâti) par les trous de {', '.join(fix)}"}
    return {"type": "sol", "raison": "objet posé : appuis au point le plus bas"}


# --------------------------------------------------------------------------- engin volant

def _moteur_de(rotor: Piece, pieces: dict[str, Piece], resultats) -> Piece | None:
    from application.engineering_composants import MOTEURS
    for r in resultats:
        if rotor.id in r.entre:
            for x in r.entre:
                q = pieces.get(x)
                if q is not None and q.id != rotor.id and q.categorie in MOTEURS:
                    return q
    proches = [q for q in pieces.values() if q.categorie in MOTEURS]
    if not proches:
        return None
    return min(proches, key=lambda q: float(np.linalg.norm(np.asarray(q.centre)[:2] - np.asarray(rotor.centre)[:2])))


def _cle_ref(texte: str) -> str:
    import re
    import unicodedata
    t = unicodedata.normalize("NFKD", str(texte or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9.]+", " ", t).strip()


def article_du_catalogue(p: Piece | None) -> dict[str, Any] | None:
    """Article du catalogue relu (engineering_catalogue) que désigne la référence d'un composant acheté : tous les mots
    de la référence du catalogue (hors la marque) se retrouvent dans la sienne. None sinon (pas de devinette)."""
    if p is None or p.origine != "achete" or not (p.reference or p.nom):
        return None
    try:
        from application.engineering_catalogue import tous_les_articles
    except Exception:  # noqa: BLE001
        return None
    cle = set(_cle_ref(f"{p.reference} {p.nom}").split())
    meilleur, score = None, 0
    for a in tous_les_articles():
        mots = [m for m in _cle_ref(a.get("ref", "")).split() if any(c.isdigit() for c in m)]
        if mots and all(m in cle for m in mots) and len(mots) > score:
            meilleur, score = a, len(mots)
    return meilleur


def _essai_mesure(article: dict[str, Any] | None, rotor: Piece) -> tuple[float, dict[str, Any]] | None:
    """Poussée maximale MESURÉE au banc (essai du fabricant) de ce moteur avec l'hélice la plus proche de celle-ci
    (diamètre et pas à 10 % près) ; None sans essai comparable."""
    if not article or not article.get("essais"):
        return None
    try:
        from application.engineering_catalogue import HELICES
    except Exception:  # noqa: BLE001
        return None
    D_po = float(rotor.dims[0]) / 25.4
    best = None
    for e in article["essais"]:
        h = HELICES.get(e.get("helice"), {})
        if not h:
            continue
        ecart = abs(h["diametre_pouces"] - D_po) / D_po
        if ecart <= 0.10 and (best is None or ecart < best[0]):
            best = (ecart, e)
    if best is None:
        return None
    e = best[1]
    t_g = max(pt[3] for pt in e["points"])
    return t_g * G / 1000.0, {"source": f"essai au banc : {article['ref']} avec {e['helice']} à {e.get('tension_V')} V",
                              "poussee_mesuree_g": round(t_g)}


def poussee_max_n(rotor: Piece, moteur: Piece | None, m_moteur_g: float | None) -> tuple[float, dict[str, Any]]:
    """Poussée statique maximale d'un rotor (N) : min(limite du moteur, limite de l'hélice).

    Moteur : P_elec = puissance massique × masse du moteur (ou kv × tension déclarés) ; P_arbre = 0,8 P_elec ;
    théorie de la quantité de mouvement au point fixe : T = (FM · P_arbre · √(2ρA))^(2/3).
    Hélice : vitesse de rotation bornée par la vitesse en bout de pale, T = C_T ρ n² D⁴ avec C_T fonction du pas."""
    from application.engineering_composants import pas_de_designation, rapport_pas_diametre
    par = {**(moteur.parametres if moteur is not None else {}), **(rotor.parametres or {})}
    hyp: dict[str, Any] = {}
    if par.get("poussee_max_g"):
        return float(par["poussee_max_g"]) * G / 1000.0, {"source": "poussée déclarée"}
    mesure = _essai_mesure(article_du_catalogue(moteur), rotor)
    if mesure is not None:
        return mesure
    D = float(rotor.dims[0]) / 1000.0
    A = math.pi * D ** 2 / 4.0
    pas_mm = par.get("pas_mm") or pas_de_designation(rotor.reference, float(rotor.dims[0])) \
        or rapport_pas_diametre(float(rotor.dims[0])) * float(rotor.dims[0])
    rapport = float(pas_mm) / float(rotor.dims[0])
    pales = int(par.get("nombre_pales") or 2)
    ct = (0.045 + 0.09 * rapport) * (1.0 + 0.15 * (pales - 2))
    n_bout = VITESSE_BOUT_PALE_MAX / (math.pi * D)
    if par.get("kv") and (par.get("tension_v") or par.get("cellules")):
        tension = float(par.get("tension_v") or 3.7 * float(par["cellules"]))
        n_bout = min(n_bout, 0.8 * float(par["kv"]) * tension / 60.0)
        hyp["regime"] = "kv × tension × 0,8 en charge"
    t_helice = ct * RHO_AIR * n_bout ** 2 * D ** 4
    hyp.update(diametre_mm=round(D * 1000, 1), pas_mm=round(float(pas_mm), 1), C_T=round(ct, 3),
               regime_tr_min=round(n_bout * 60), poussee_limite_helice_g=round(t_helice / G * 1000))
    if par.get("puissance_w"):
        p_elec = float(par["puissance_w"])
        hyp["puissance"] = "déclarée"
    elif m_moteur_g:
        p_elec = PUISSANCE_MASSIQUE_MOTEUR * m_moteur_g
        hyp["puissance"] = f"{PUISSANCE_MASSIQUE_MOTEUR:g} W/g × {m_moteur_g:.0f} g de moteur"
    else:
        return t_helice, {**hyp, "source": "limite de l'hélice seule (aucun moteur relié)"}
    t_moteur = (FIGURE_MERITE * RENDEMENT_ELEC * p_elec * math.sqrt(2 * RHO_AIR * A)) ** (2.0 / 3.0)
    hyp.update(puissance_elec_w=round(p_elec), poussee_limite_moteur_g=round(t_moteur / G * 1000))
    return min(t_moteur, t_helice), hyp


def poussee_poids_min(demande: str) -> tuple[float, str]:
    """Rapport poussée/poids minimal pour la mission que dit la demande, et son libellé. Une mission agile ou un vol par
    vent fort l'emporte (le plus exigeant) ; un rapport chiffré par la demande prime sur tout ; un gros porteur seul abaisse le minimum ; sinon la règle générale 2:1."""
    import re
    t = (demande or "").lower()
    dit = re.search(r"(?:pouss[ée]e\s*/\s*poids|thrust[- ]to[- ]weight|t\s*/\s*w)\D{0,25}?(\d+(?:[.,]\d+)?)(?:\s*:\s*1)?", t)
    if dit and 1.0 < float(dit.group(1).replace(",", ".")) <= 30.0:   # un rapport chiffré par la demande prime
        return float(dit.group(1).replace(",", ".")), "exigence de la demande"
    trouves = [(v, nom) for motif, v, nom in POUSSEE_POIDS_PAR_USAGE if re.search(rf"\b(?:{motif})\b", t)]
    agiles = [x for x in trouves if x[0] >= POUSSEE_POIDS_MIN]
    if agiles:
        return max(agiles)
    if trouves:
        return min(trouves)
    return POUSSEE_POIDS_MIN, "règle générale des multirotors"


def bilan_de_vol(pieces: dict[str, Piece], resultats, mass: dict[str, Any], demande: str = "") -> dict[str, Any]:
    rot = rotors_portants(pieces)
    if not rot:
        return {"ok": True, "applicable": False}
    poids_n = mass["total_g"] * G / 1000.0
    rotors = []
    for r in rot:
        mot = _moteur_de(r, pieces, resultats)
        T, hyp = poussee_max_n(r, mot, mass["masses_g"].get(mot.id) if mot is not None else None)
        rotors.append({"rotor": r.id, "moteur": mot.id if mot else None, "poussee_max_n": T, "hypotheses": hyp,
                       "centre": np.asarray(r.centre, dtype=float)})
    t_tot = sum(x["poussee_max_n"] for x in rotors)
    rapport = t_tot / max(poids_n, 1e-9)
    gaz = 1.0 / rapport if rapport > 0 else float("inf")
    # centre de poussée (rotors identiques, même régime) et écart au CG dans le plan
    cp = np.mean([x["centre"][:2] for x in rotors], axis=0)
    rayon = float(np.mean([np.linalg.norm(x["centre"][:2] - cp) for x in rotors])) if len(rotors) > 1 else 0.0
    ecart = mass["cg"][:2] - cp
    ecart_rel = float(np.linalg.norm(ecart) / rayon) if rayon > 1e-6 else 0.0
    # autonomie : puissance de stationnaire (quantité de mouvement) / énergie utile des batteries
    batteries = [p for p in pieces.values() if p.categorie == "batterie_lipo"]
    e_wh = sum(mass["masses_g"].get(b.id, 0.0) for b in batteries) * ENERGIE_MASSIQUE_LIPO
    p_stat = 0.0
    for x in rotors:
        D = float(pieces[x["rotor"]].dims[0]) / 1000.0
        A = math.pi * D ** 2 / 4.0
        t = poids_n / len(rotors)
        p_stat += t ** 1.5 / math.sqrt(2 * RHO_AIR * A) / FIGURE_MERITE / RENDEMENT_ELEC
    autonomie_min = 60.0 * DECHARGE_UTILE * e_wh / p_stat if p_stat > 0 and e_wh > 0 else None
    defauts = []
    seuil, usage = poussee_poids_min(demande)
    if rapport < seuil:
        defauts.append("poussee_poids")
    if ecart_rel > ECART_CG_RELATIF_MAX:
        defauts.append("equilibre")
    if not batteries:
        defauts.append("sans_batterie")
    return {"ok": not defauts, "applicable": True, "defauts": defauts, "masse_totale_g": round(mass["total_g"], 1),
            "poussee_totale_g": round(t_tot / G * 1000), "poussee_poids": round(rapport, 2),
            "gaz_stationnaire": round(gaz, 2), "centre_poussee_mm": [round(float(v), 1) for v in cp],
            "centre_gravite_mm": [round(float(v), 1) for v in mass["cg"]],
            "ecart_cg_mm": [round(float(v), 1) for v in ecart], "ecart_cg_relatif": round(ecart_rel, 3),
            "rayon_rotors_mm": round(rayon, 1), "puissance_stationnaire_w": round(p_stat, 1),
            "energie_batterie_wh": round(e_wh, 1), "autonomie_min": None if autonomie_min is None else round(autonomie_min, 1),
            "rotors": [{k: (v if k != "centre" else [round(float(c), 1) for c in v]) for k, v in x.items()
                        if k != "poussee_max_n"} | {"poussee_max_g": round(x["poussee_max_n"] / G * 1000)} for x in rotors],
            "seuils": {"poussee_poids_min": seuil, "usage": usage, "ecart_cg_relatif_max": ECART_CG_RELATIF_MAX}}


# --------------------------------------------------------------------------- éléments finis de l'assemblage

def _module(p: Piece) -> float:
    return float(normes.MATIERES[p.matiere]["module"])


SUR_ECHANTILLONNAGE = 4               # 4³ points par maille : fraction pleine (cellules finies), épaisseurs non arrondies
MAILLES_DANS_L_EPAISSEUR = 2.5        # cible ; le sous-modèle arrondit à un nombre entier de mailles (tests_agi/test_engineering_physique.py)


def _pas_de_grille(pieces: list[Piece], budget: int) -> float:
    """Pas des voxels : 2,5 mailles dans l'épaisseur de la pièce fabriquée la plus mince (pour la flexion), borné par le
    budget de mailles (la précision n'est jamais réduite en silence : le pas retenu est consigné)."""
    epaisseurs = []
    for p in pieces:
        if p.origine != "fabrique":
            continue
        if p.forme == "bac" and p.paroi:
            epaisseurs.append(float(p.paroi))
        elif p.forme == "equerre":
            epaisseurs.append(float(p.dims[3]))
        elif p.forme == "tube":
            epaisseurs.append(0.5 * (float(p.dims[0]) - float(p.dims[1])))
        else:
            epaisseurs.append(float(min(p.taille_locale())))
    e = min(epaisseurs) if epaisseurs else 5.0
    v = sum(volume(p.final if p.final is not None else p.solide) for p in pieces)
    h_budget = (v / budget) ** (1.0 / 3.0) if v > 0 else 1.0
    return float(max(0.4, min(e / MAILLES_DANS_L_EPAISSEUR, 6.0), h_budget))


def _faces_libres_dessus(M, et: int) -> np.ndarray:
    """Mailles de l'étiquette `et` dont la face du dessus est libre (surface où l'on pose une charge)."""
    lab = M.lab
    e = M.elems[M.mat == et]
    i, j, k = e.T
    dessus = np.full(len(e), True)
    m = k + 1 < lab.shape[2]
    dessus[m] = lab[i[m], j[m], k[m] + 1] < 0
    return np.nonzero(M.mat == et)[0][dessus]


def _face_de_fixation(M, et: int, cg: np.ndarray) -> dict[str, Any]:
    """Face libre par laquelle une pièce à trous de fixation s'appuie sur son support extérieur : parmi ses six faces,
    celle dont la normale s'éloigne du reste de l'objet (le mur est derrière la plaque, pas sous la tablette) et qui
    offre le plus de surface libre. Rend ses nœuds, son centre, sa normale sortante."""
    lab = M.lab
    idx = np.nonzero(M.mat == et)[0]
    e = M.elems[idx]
    centre_piece = M.origine + (e.mean(axis=0) + 0.5) * M.h
    meilleur = None
    for a in range(3):
        for sgn in (1, -1):
            v = e.copy()
            v[:, a] += sgn
            dedans = (v[:, a] >= 0) & (v[:, a] < lab.shape[a])
            libre = np.full(len(e), True)
            libre[dedans] = lab[tuple(v[dedans].T)] < 0
            if not libre.any():
                continue
            nrm = np.zeros(3)
            nrm[a] = sgn
            eloigne = float(np.dot(nrm, np.asarray(cg, dtype=float) - centre_piece)) < 0
            score = (eloigne, int(libre.sum()))
            if meilleur is None or score > meilleur[0]:
                meilleur = (score, idx[libre], a, sgn, nrm)
    _, els, a, sgn, nrm = meilleur
    nds = np.unique(M.noeuds[els].ravel())
    coord = M.xyz[nds, a]
    nds = nds[np.isclose(coord, coord.max() if sgn > 0 else coord.min())]
    pts = M.xyz[nds]
    return {"noeuds": nds, "centre": pts.mean(axis=0), "normale": nrm, "points": pts}


def controle_fixation_exterieure(p: Piece, trous: dict[str, Any], face: dict[str, Any],
                                 mass: dict[str, Any]) -> dict[str, Any]:
    """Efforts dans les vis qui fixent l'objet à son support extérieur, par la statique du corps rigide : le poids
    majoré (FACTEUR_USAGE) au centre de gravité tire les vis (composante qui décolle la face) et fait basculer la
    pièce autour du bord comprimé de la face d'appui — les vis, au centre de la face, retiennent ce moment avec le
    bras de levier centre → bord. Le cisaillement est la composante du poids dans le plan de la face. La cheville du
    support (béton, brique, plaque de plâtre) n'est pas connue : l'effort d'arrachement qu'elle doit tenir est rendu."""
    n = max(int(trous.get("nombre") or 1), 1)
    d = float(str(trous.get("vis", "M6")).upper().lstrip("M").split("X")[0] or 6)
    W = FACTEUR_USAGE * mass["total_g"] * G / 1000.0
    F = np.array([0.0, 0.0, -W])
    nrm = face["normale"]
    r = np.asarray(mass["cg"], dtype=float) - face["centre"]
    Mo = np.cross(r, F)
    Mp = Mo - np.dot(Mo, nrm) * nrm                    # moment qui fait pivoter la face hors de son plan
    decolle = max(0.0, -float(np.dot(F, nrm)))        # composante qui éloigne la pièce du support
    if np.linalg.norm(Mp) > 1e-9:
        u = np.cross(nrm, Mp / np.linalg.norm(Mp))     # direction du bras de levier dans le plan de la face
        bras = float(np.max(np.abs((face["points"] - face["centre"]) @ u)))
    else:
        bras = 1.0
    traction = (decolle + float(np.linalg.norm(Mp)) / max(bras, 1e-6)) / n
    cisaillement = float(np.linalg.norm(F - np.dot(F, nrm) * nrm)) / n
    rm = normes.CLASSES.get("8.8", 800.0)
    As = normes.SECTION_RESISTANTE.get(d, math.pi * (0.8 * d) ** 2 / 4)
    capa_t, capa_c = As * 0.9 * rm, As * 0.6 * rm
    securite = 1.0 / max(math.hypot(traction / capa_t, cisaillement / capa_c), 1e-12)
    return {"liaison": f"fixation_{p.id}", "entre": [p.id, "support extérieur"], "vis": n, "d_mm": d,
            "traction_par_vis_n": round(traction, 1), "cisaillement_par_vis_n": round(cisaillement, 1),
            "capacite_traction_n": round(capa_t), "capacite_filet_n": None, "securite": round(securite, 2),
            "ok": securite >= SECURITE_VIS, "bras_de_levier_mm": round(bras, 1),
            "arrachement_requis_cheville_n": round(traction * SECURITE_VIS),
            "methode": "statique du corps rigide : poids majoré au centre de gravité, basculement autour du bord "
                       "comprimé de la face d'appui ; la cheville doit tenir l'arrachement requis"}


def _assise(M, bas: np.ndarray, cg: np.ndarray, h: float) -> np.ndarray:
    """Appuis d'un objet posé : ses points les plus bas, s'ils l'assoient. Une carène, une quille ou un fond courbe ne
    touchent le sol que sur une ligne ou un point qui ne tient pas le centre de gravité : l'objet s'incline jusqu'à
    reposer sur une assise qui l'entoure. On élargit donc la bande d'appui (par pas d'une maille, jusqu'au quart de la
    hauteur) jusqu'à ce que l'enveloppe des appuis contienne le centre de gravité en plan, sans quoi le calcul
    tournerait autour d'une charnière (mécanisme)."""
    from shapely.geometry import MultiPoint, Point

    def assoit(nds) -> bool:
        if len(nds) < 3:
            return False
        poly = MultiPoint([tuple(p) for p in M.xyz[nds, :2]]).convex_hull
        return poly.area > 0 and poly.buffer(-0.5 * h).contains(Point(float(cg[0]), float(cg[1])))
    if assoit(bas):
        return bas
    z = M.xyz[:, 2]
    zmin = float(z[bas].min()) if len(bas) else float(z.min())
    hauteur = float(z.max() - zmin)
    tol = h
    while tol <= 0.25 * hauteur:
        nds = np.nonzero(z <= zmin + tol + 1e-6)[0]
        if assoit(nds):
            return nds
        tol *= 1.5
    return bas


def resistance(pieces: dict[str, Piece], graphe: dict[str, Any], resultats, contexte: dict[str, Any],
               mass: dict[str, Any], vol: dict[str, Any], *, budget_mailles: int = 40_000) -> dict[str, Any]:
    """Éléments finis de la structure fabriquée. Les composants du commerce (moteurs, batteries, hélices, roues…) ne
    sont pas des solides pleins de leur enveloppe : ils sont portés comme CHARGES (leur poids, leur inertie, la poussée
    d'un rotor) sur les nœuds où ils touchent la pièce fabriquée qui les porte, à travers leurs liaisons."""
    from application.engineering_fem import Modele, appuis_isostatiques, resoudre, solveur_direct_disponible, voxeliser
    t0 = time.time()
    liste = [p for p in pieces.values() if not p.est_quincaillerie and (p.final is not None or p.solide is not None)]
    env = set(contexte.get("environnement") or [])
    structure = [p for p in liste if p.origine == "fabrique" or p.id in env]
    if not structure:
        return {"ok": True, "applicable": False, "raison": "aucune pièce fabriquée"}
    fabriquees = [p for p in structure if p.id not in env]
    h = _pas_de_grille(fabriquees, budget_mailles)
    solides = [p.final if p.final is not None else p.solide for p in liste]
    lab_tout, origine, frac = voxeliser(solides, h, sur=SUR_ECHANTILLONNAGE)
    idx_tout = {p.id: i for i, p in enumerate(liste)}
    _centres: dict[int, np.ndarray] = {}

    def centre_etiquette(i: int) -> np.ndarray:
        if i not in _centres:
            vx = np.argwhere(lab_tout == i)
            _centres[i] = origine + (vx.mean(axis=0) + 0.5) * h if len(vx) else origine
        return _centres[i]
    porte = np.array([p.origine != "fabrique" and p.id not in env for p in liste])
    lab = lab_tout.copy()
    lab[(lab >= 0) & porte[np.clip(lab, 0, None)]] = -1
    # étiquettes de la structure seule, dans l'ordre de `liste` (les portées gardent leur indice mais n'ont pas de maille)
    E = np.array([1e7 if p.id in env else _module(p) for p in liste])
    vols = np.bincount(lab[lab >= 0].ravel(), weights=frac[lab >= 0].ravel(), minlength=len(liste)) * h ** 3
    rho = np.array([(mass["masses_g"].get(p.id, 0.0) / (v * 1e-3)) if v > 0 else 0.0 for p, v in zip(liste, vols)])
    # modèle d'ensemble : sert au CHEMINEMENT des efforts ; une maille presque vide garde au moins 30 % de raideur
    # (sinon le système est trop mal conditionné pour le gradient conjugué) — les contraintes fines viennent ensuite
    # des sous-modèles de chaque pièce
    M = Modele(lab, origine, h, E, rho, frac=np.where(frac > 0, np.maximum(frac, PHI_MIN_ENSEMBLE), 0.0)).preparer()
    phi_vrai = frac[tuple(M.elems.T)]
    if M.ne == 0:
        return {"ok": True, "applicable": False, "raison": "aucune maille"}
    # liaisons vissées semi-rigides : les nœuds communs de deux pièces fabriquées vissées sont dédoublés, puis reliés
    # par des ressorts (collés dans le cône de pression sous chaque vis, contact unilatéral ailleurs)
    # les ressorts d'interface (pénalités de contact, raideur de vis) rendent le système trop mal conditionné pour le
    # multigrille (gradient conjugué au plafond d'itérations, test du drone > 45 min sous macOS) : sans solveur direct
    # pour cette taille, les liaisons restent collées et le rapport le dit
    semi = LIAISONS_SEMI_RIGIDES and solveur_direct_disponible(3 * M.nn)
    souples = _dedoubler_liaisons_vissees(M, liste, idx_tout, resultats, porte, h) if semi else []
    K, _ = M.rigidite()
    nn = M.nn
    n_grille = np.array(lab.shape) + 1
    poids_cle = np.array([n_grille[1] * n_grille[2], n_grille[2], 1])
    m_el = rho[M.mat] * phi_vrai * h ** 3 * 1e-6                   # kg par maille (fraction pleine réelle)

    # groupes portés : composants du commerce reliés entre eux par leurs liaisons (hélice → moteur), et les nœuds de
    # la structure qu'ils touchent (coins communs de leurs voxels et des voxels fabriqués)
    parent = {p.id: p.id for p in liste if porte[idx_tout[p.id]]}

    def trouver(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for r in resultats:
        ps = [x for x in r.entre if x in parent]
        for a, b in zip(ps, ps[1:]):
            parent[trouver(b)] = trouver(a)
    groupes: dict[str, list[str]] = {}
    for x in parent:
        groupes.setdefault(trouver(x), []).append(x)
    contact: dict[str, np.ndarray] = {}
    for g, membres in groupes.items():
        els = np.argwhere(np.isin(lab_tout, [idx_tout[x] for x in membres]))
        if len(els) == 0:
            contact[g] = np.array([], dtype=int)
            continue
        cles = np.unique(((els[:, None, :] + COINS_GRILLE[None]) @ poids_cle).ravel())
        pos = np.searchsorted(M.cle_noeuds, cles)
        pos = np.clip(pos, 0, len(M.cle_noeuds) - 1)
        contact[g] = pos[M.cle_noeuds[pos] == cles]
    cas: list[dict[str, Any]] = []

    def charge_noeuds(nds: np.ndarray, force: np.ndarray, f: np.ndarray) -> None:
        if len(nds) == 0:
            return
        np.add.at(f, 3 * nds[:, None] + np.arange(3)[None], np.tile(force / len(nds), (len(nds), 1)))

    def elements_noeuds(elements: np.ndarray) -> np.ndarray:
        return M.noeuds[elements].ravel()

    centres_el = M.centres()

    def equilibrer(f: np.ndarray) -> dict[str, float]:
        """Relâchement inertiel exact d'un corps libre : f contient les charges extérieures (poussées, réaction du
        sol) ; on en déduit l'accélération du corps rigide (translation a0 = F/m, rotation α = I⁻¹·M au centre de
        gravité) et chaque masse reçoit sa force d'inertie −m·(a0 + α × r). L'ensemble est alors en équilibre."""
        Fx = f.reshape(-1, 3)
        pts_m = [m_el]
        pts_r = [centres_el]
        g_noeuds = []
        for g, membres in groupes.items():
            mg = sum(mass["masses_g"].get(x, 0.0) for x in membres) / 1000.0
            if mg <= 0 or len(contact[g]) == 0:
                continue
            cgg = sum(mass["centres"][x] * mass["masses_g"].get(x, 0.0) for x in membres) / (mg * 1000.0)
            pts_m.append(np.array([mg]))
            pts_r.append(cgg[None])
            g_noeuds.append(contact[g])
        mm = np.concatenate(pts_m)
        rr = np.concatenate(pts_r)
        mt = float(mm.sum())
        cg = (mm[:, None] * rr).sum(axis=0) / mt
        r = rr - cg
        F = Fx.sum(axis=0)
        Mo = np.cross(M.xyz - cg, Fx).sum(axis=0)
        I = np.eye(3) * float(np.sum(mm * np.sum(r ** 2, axis=1))) - (mm[:, None] * r).T @ r
        a0 = F / mt
        alpha = np.linalg.solve(I + np.eye(3) * 1e-12 * np.trace(I), Mo)
        acc = a0[None] + np.cross(alpha[None], r)
        fi = -mm[:, None] * acc
        ne = len(m_el)
        for k in range(8):
            np.add.at(f, 3 * M.noeuds[:, k][:, None] + np.arange(3)[None], fi[:ne] / 8.0)
        for j, nds in enumerate(g_noeuds):
            charge_noeuds(nds, fi[ne + j], f)
        Fx = f.reshape(-1, 3)
        return {"acceleration_m_s2": float(np.linalg.norm(a0)), "residu_force_n": float(np.linalg.norm(Fx.sum(axis=0))),
                "residu_moment_nmm": float(np.linalg.norm(np.cross(M.xyz - cg, Fx).sum(axis=0))),
                "_champ": (a0, alpha, cg)}

    def acceleration(f: np.ndarray, a: np.ndarray) -> None:
        """Force d'inertie −m·a (a en m/s², poids compris) sur la structure et sur chaque groupe porté."""
        for k in range(8):
            np.add.at(f, 3 * M.noeuds[:, k][:, None] + np.arange(3)[None], -(m_el[:, None] * a[None]) / 8.0)
        for g, membres in groupes.items():
            m = sum(mass["masses_g"].get(x, 0.0) for x in membres) / 1000.0
            charge_noeuds(contact[g], -m * a, f)

    # appuis : les points les plus bas de l'objet entier ; s'ils appartiennent à un composant porté (batterie sous un
    # drone), l'appui passe par ses nœuds de contact avec la structure
    occupes = np.argwhere(lab_tout >= 0)
    kmin = occupes[:, 2].min()
    plus_bas = set(lab_tout[tuple(occupes[occupes[:, 2] == kmin].T)].tolist())
    zmin = M.xyz[:, 2].min()
    bas = []
    for et in plus_bas:
        pid = liste[et].id
        if porte[et]:
            bas.extend(contact[trouver(pid)].tolist())
        else:
            nds = np.unique(elements_noeuds(np.nonzero(M.mat == et)[0]))
            bas.extend(nds[M.xyz[nds, 2] <= M.xyz[nds, 2].min() + 1e-6].tolist())
    bas = np.unique(np.asarray(bas, dtype=int)) if bas else np.nonzero(M.xyz[:, 2] <= zmin + 1e-6)[0]
    bas = _assise(M, bas, np.asarray(mass["cg"], dtype=float), h)
    gz = np.array([0.0, 0.0, -G])
    if contexte["type"] == "vol":
        t_tot = vol["poussee_totale_g"] * G / 1000.0
        m_tot = mass["total_g"] / 1000.0
        f = np.zeros(3 * nn)
        for r in vol.get("rotors", []):
            g = trouver(r["rotor"]) if r["rotor"] in parent else None
            if g is not None:
                charge_noeuds(contact[g], np.array([0, 0, r["poussee_max_g"] * G / 1000.0]), f)
        bilan1 = equilibrer(f)
        appuis = appuis_isostatiques(M.xyz)
        cas.append({"nom": "poussée maximale (tous les moteurs à fond)", "f": f, "fixes": np.array([], dtype=int),
                    "ressort": 0.0, "service": True, "appuis_libres": appuis, "equilibre": bilan1, "champ": bilan1.pop("_champ")})
        # atterrissage dur : réaction du sol de n fois le poids répartie sur les points bas, inertie partout
        f2 = np.zeros(3 * nn)
        charge_noeuds(bas, np.array([0.0, 0.0, FACTEUR_ATTERRISSAGE * m_tot * G]), f2)
        bilan2 = equilibrer(f2)
        # situation ACCIDENTELLE : résistance seulement, pas de critère de flèche (EN 1990 §6.4.3.3 : la flèche
        # est un état limite de service, vérifiée sous les charges de service)
        cas.append({"nom": f"atterrissage dur ({FACTEUR_ATTERRISSAGE:g} g sur les points bas)", "f": f2,
                    "fixes": np.array([], dtype=int), "ressort": 0.0, "service": False, "appuis_libres": appuis, "appuis": bas,
                    "equilibre": bilan2, "champ": bilan2.pop("_champ")})
    else:
        f = np.zeros(3 * nn)
        acceleration(f, FACTEUR_USAGE * -gz)
        declarees = graphe.get("charges") or []
        appliquees = []
        for c in declarees:
            cibles = [p for p in liste if (p.base_id or p.id) == c["sur"]]
            for p in cibles:
                et = idx_tout[p.id]
                nds = contact[trouver(p.id)] if porte[et] else np.unique(elements_noeuds(_faces_libres_dessus(M, et)))
                charge_noeuds(nds, FACTEUR_USAGE * c["force_n"] / len(cibles) * np.asarray(c["direction"], dtype=float), f)
            appliquees.append({**c, "majoration": FACTEUR_USAGE})
        # charges normatives de MOBILIER (table, assise, tablette) : seulement pour un objet passif. Un engin qui porte
        # un actionneur, une source d'énergie ou de l'électronique n'est pas un meuble : son « plateau » est un châssis
        actif = est_actif(liste)
        if not declarees and not actif:
            for p in structure:
                if p.id in env:
                    continue
                texte = f"_{_slug(p.base_id or p.id)}_{_slug(p.nom)}_{_slug(donnee_de_lecture(graphe, p).get('fonction'))}_"
                for mots, regle in ROLES_PORTEURS:
                    if any(f"_{w.replace(' ', '_')}_" in texte for w in mots):
                        els = _faces_libres_dessus(M, idx_tout[p.id])
                        F = regle["force_n"] if "force_n" in regle else regle["pression_n_m2"] * len(els) * (h * 1e-3) ** 2
                        charge_noeuds(np.unique(elements_noeuds(els)), np.array([0.0, 0.0, -F]), f)
                        appliquees.append({"sur": p.id, "force_n": round(F, 1), "nature": regle["nature"]})
                        break
        if contexte["type"] == "fixe":
            fx = np.unique(M.noeuds[np.isin(M.mat, [idx_tout[e] for e in env])].ravel())
            for pid in contexte.get("fixations") or []:
                fx = np.union1d(fx, _face_de_fixation(M, idx_tout[pid], mass["cg"])["noeuds"])
            nom = "poids propre et charges de service, fixé au support"
        else:
            fx = bas
            nom = "poids propre et charges de service, posé au sol"
        cas.append({"nom": nom.replace("poids propre et charges de service", f"poids propre × {FACTEUR_USAGE:g} et charges de service"), "f": f, "fixes": np.concatenate([3 * fx + d for d in range(3)]),
                    "ressort": 0.0, "charges": appliquees,
                    "champ": (FACTEUR_USAGE * -gz, np.zeros(3), np.zeros(3))})
    # résolution de chaque cas, enveloppe des contraintes par pièce
    noeuds_piece: dict[int, np.ndarray] = {}
    appuis_piece: dict[int, np.ndarray] = {}
    sig_env = np.zeros((nn, len(liste)))
    depl_env = np.zeros(nn)
    infos = []
    efforts: dict[str, dict[str, Any]] = {}
    solutions: dict[int, np.ndarray] = {}
    groupes_cas: dict[tuple, list[int]] = {}
    for i, c in enumerate(cas):                    # cas de même matrice résolus ensemble
        groupes_cas.setdefault((c["fixes"].tobytes(), c["ressort"], c.get("appuis_libres") is not None), []).append(i)
    infos_resolution: dict[int, dict[str, Any]] = {}
    actifs_cas: dict[int, list[np.ndarray]] = {}
    if souples:
        # contact unilatéral : chaque cas a son propre ensemble de contacts fermés (itération d'ensemble actif)
        for i, c in enumerate(cas):
            u, inf, actifs = _resoudre_avec_contacts(K, c, M, souples)
            solutions[i], infos_resolution[i], actifs_cas[i] = u, inf, actifs
    else:
        for ids in groupes_cas.values():
            U, inf = resoudre(K, np.stack([cas[i]["f"] for i in ids], axis=1), cas[ids[0]]["fixes"], M.xyz,
                              ressort=cas[ids[0]]["ressort"], appuis=cas[ids[0]].get("appuis_libres"))
            for k, i in enumerate(ids):
                solutions[i] = U[:, k]
                infos_resolution[i] = {**inf, **({"iterations": inf["iterations"][k], "residu_relatif": inf["residu_relatif"][k]}
                                                 if isinstance(inf.get("iterations"), list) else {})}
                if inf.get("converge") is False:
                    infos_resolution[i]["alerte"] = "résolution itérative non convergée : installer pypardiso (direct)"
    interface = np.unique(np.concatenate([np.concatenate([L["orig"], L["copie"]]) for L in souples])) if souples else np.array([], dtype=int)
    for i, c in enumerate(cas):
        u, info = solutions[i], infos_resolution[i]
        vm = np.nan_to_num(M.contraintes(u), nan=0.0)
        sig_env = np.maximum(sig_env, vm)
        uu = u.reshape(-1, 3)
        for p in structure:                        # flèche PROPRE de chaque pièce : son mouvement de corps rigide retiré
            et = idx_tout[p.id]
            nds = noeuds_piece.setdefault(et, np.unique(M.noeuds[M.mat == et].ravel()))
            if et not in appuis_piece:             # nœuds partagés avec une autre pièce de la structure
                autres = np.unique(M.noeuds[M.mat != et].ravel())
                appuis_piece[et] = np.isin(nds, autres) | np.isin(nds, interface)
            if len(nds) >= 4 and c.get("service", True):   # flèche : cas de service seulement
                depl_env[nds] = np.maximum(depl_env[nds], _deformation_propre(M.xyz[nds], uu[nds], appuis_piece[et]))
        infos.append({"cas": c["nom"], "service": c.get("service", True), **info, **({"charges": c["charges"]} if c.get("charges") else {}),
                      **({"equilibre": {k: round(v, 4) for k, v in c["equilibre"].items()}} if c.get("equilibre") else {})})
        ef = _efforts_aux_liaisons(M, u, liste, idx_tout, resultats, c["f"], contact, trouver, parent, centre_etiquette)
        for L, actif in zip(souples, actifs_cas.get(i, [])):
            ef[L["liaison"]] = _effort_liaison_souple(M, u, L, actif, centre_etiquette(L["b"]))
        for lid, F in ef.items():
            if lid not in efforts:                 # enveloppe des cas : chaque composante à son maximum
                efforts[lid] = dict(F)
            else:
                for k, v in F.items():
                    a = efforts[lid].get(k)
                    if isinstance(v, dict) or isinstance(a, dict):
                        efforts[lid][k] = v if v is not None else a
                        continue
                    efforts[lid][k] = v if a is None else (a if v is None else max(a, v))
    # appuis : singularité ponctuelle écartée de la contrainte maximale (Saint-Venant, une maille)
    exclus = np.zeros(nn, dtype=bool)
    for c in cas:
        if len(c["fixes"]):
            exclus[np.unique(c["fixes"] // 3)] = True
        if c.get("appuis") is not None:
            exclus[c["appuis"]] = True
    pieces_res = []
    from application.engineering_fem import element
    K0, _ = element(M.nu)
    ddl_el = (3 * M.noeuds[:, :, None] + np.arange(3)[None, None]).reshape(M.ne, 24)
    for p in fabriquees:
        et = idx_tout[p.id]
        els = np.nonzero(M.mat == et)[0]
        nds = np.unique(M.noeuds[els].ravel())
        if len(nds) == 0:
            continue
        garde = ~exclus[nds] if np.any(~exclus[nds]) else np.ones(len(nds), dtype=bool)
        s_ = sig_env[nds, et]
        k = int(np.argmax(np.where(garde, s_, -1.0)))
        smax = float(s_[k])
        adm = normes.resistance_effective(p.matiere, p.procede)
        L = float(max(p.taille_locale()))
        fleche = float(np.max(depl_env[nds]))
        r = {"piece": p.id, "contrainte_max_mpa": round(smax, 2), "limite_mpa": round(adm, 1),
             "fleche_mm": round(fleche, 3), "point_critique_mm": [round(float(v), 1) for v in M.xyz[nds[k]]],
             "modele": "ensemble", "pas_mm": round(h, 3)}
        e_p = _epaisseur_piece(p)
        sec_g = adm / smax if smax > 1e-9 else float("inf")
        fiable = h <= e_p / MAILLES_DANS_L_EPAISSEUR + 1e-9
        if not fiable or sec_g < 2.0 * SECURITE_STATIQUE or fleche / max(L, 1e-9) > 0.5 * FLECHE_RELATIVE_MAX:
            # sous-modèle fin de la pièce, chargé par les efforts que ses voisines lui transmettent dans chaque cas
            tractions = []
            for i, c in enumerate(cas):
                u = solutions[i]
                f_int = np.zeros(3 * nn)
                fe = (u[ddl_el[els]] @ K0) * M.raideurs()[els][:, None]
                np.add.at(f_int, ddl_el[els].ravel(), fe.ravel())
                a0, alpha, cg = c["champ"]
                fb = -m_el[els, None] * (a0[None] + np.cross(alpha[None], centres_el[els] - cg)) / 8.0
                for kk in range(8):
                    np.add.at(f_int, 3 * M.noeuds[els, kk][:, None] + np.arange(3)[None], -fb)
                tractions.append(f_int.reshape(-1, 3)[nds])
            fin = sous_modele(p, M.xyz[nds], tractions, [c["champ"] for c in cas], rho[et], h,
                              exclus_ensemble=M.xyz[nds[exclus[nds]]],
                              appuis_ensemble=M.xyz[nds[appuis_piece[et]]] if et in appuis_piece else None,
                              service=[c.get("service", True) for c in cas])
            if fin is not None:
                smax, fleche = fin["contrainte_max_mpa"], fin["fleche_mm"]
                r.update(contrainte_max_mpa=round(smax, 2), fleche_mm=round(fleche, 3),
                         point_critique_mm=fin["point_critique_mm"], modele="sous-modèle fin", pas_mm=fin["pas_mm"],
                         mailles_fines=fin["mailles"], desequilibre_interfaces=fin["desequilibre"])
        securite = adm / smax if smax > 1e-9 else float("inf")
        r.update(securite=round(securite, 2) if math.isfinite(securite) else None,
                 fleche_relative=round(fleche / L, 5) if L > 0 else 0.0,
                 ok=securite >= SECURITE_STATIQUE and fleche / max(L, 1e-9) <= FLECHE_RELATIVE_MAX)
        pieces_res.append(r)
    vis = controle_vis(pieces, resultats, efforts)
    for pid in contexte.get("fixations") or []:
        vis["liaisons"].append(controle_fixation_exterieure(
            pieces[pid], donnee_de_lecture(graphe, pieces[pid])["fixation_exterieure"],
            _face_de_fixation(M, idx_tout[pid], mass["cg"]), mass))
    vis["liaisons"].sort(key=lambda x: x["securite"])
    vis["ok"] = all(x["ok"] for x in vis["liaisons"])
    return {"ok": all(r["ok"] for r in pieces_res) and vis["ok"], "applicable": True, "contexte": contexte,
            "pas_voxel_mm": round(h, 3), "mailles": int(M.ne), "noeuds": int(nn), "cas": infos,
            "pieces": sorted(pieces_res, key=lambda r: (r["securite"] or 1e9)), "vis": vis,
            "composants_portes": {g: m for g, m in groupes.items()},
            "seuils": {"securite_min": SECURITE_STATIQUE, "fleche_relative_max": FLECHE_RELATIVE_MAX},
            "liaisons_vissees": "semi-rigides (cône de pression, contact avec frottement)" if semi else (
                "collées : pas de solveur direct pour cette taille (installer pypardiso)" if LIAISONS_SEMI_RIGIDES
                else "collées"),
            "methode": "éléments finis voxels de la structure fabriquée, hexaèdres à 8 nœuds à modes incompatibles, "
                       "pièces liées aux interfaces, composants du commerce portés comme charges",
            "duree_s": round(time.time() - t0, 1)}


def _deformation_propre(x: np.ndarray, u: np.ndarray, appui: np.ndarray | None = None) -> np.ndarray:
    """|u − (a + ω × (x − c))| : déplacement moins un mouvement rigide (translation + petite rotation).

    Le mouvement rigide est ajusté au sens des moindres carrés sur les nœuds d'APPUI de la pièce (ceux qu'elle partage
    avec ses voisines) : la flèche se mesure par rapport à ce qui la tient, comme au comparateur. Ajusté sur toute la
    pièce, il absorberait une part de la flèche (une poutre bi-encastrée perd ≈ 40 % de sa flèche). Sans appui
    exploitable (moins de trois nœuds non alignés), l'ajustement se fait sur toute la pièce."""
    c = x.mean(axis=0)
    r = x - c
    n = len(x)
    A = np.zeros((3 * n, 6))
    A[0::3, 0] = A[1::3, 1] = A[2::3, 2] = 1.0
    # ω × r = (ωy rz − ωz ry, ωz rx − ωx rz, ωx ry − ωy rx)
    A[0::3, 4], A[0::3, 5] = r[:, 2], -r[:, 1]
    A[1::3, 3], A[1::3, 5] = -r[:, 2], r[:, 0]
    A[2::3, 3], A[2::3, 4] = r[:, 1], -r[:, 0]
    lignes = slice(None)
    if appui is not None and int(np.count_nonzero(appui)) >= 3:
        sel = np.repeat(np.asarray(appui, dtype=bool), 3)
        if np.linalg.matrix_rank(A[sel], tol=1e-6 * max(float(np.abs(r).max()), 1.0)) == 6:
            lignes = sel
    sol, *_ = np.linalg.lstsq(A[lignes], u.ravel()[lignes], rcond=None)
    return np.linalg.norm((u.ravel() - A @ sol).reshape(-1, 3), axis=1)


PHI_MIN_ENSEMBLE = 0.3
PHI_MIN_FIN = 0.1
BUDGET_SOUS_MODELE = 120_000


def _epaisseur_piece(p: Piece) -> float:
    if p.forme == "bac" and p.paroi:
        return float(p.paroi)
    if p.forme == "equerre":
        return float(p.dims[3])
    if p.forme == "tube":
        return 0.5 * (float(p.dims[0]) - float(p.dims[1]))
    return float(min(p.taille_locale()))


def sous_modele(p: Piece, x_ens: np.ndarray, tractions: list[np.ndarray], champs: list[tuple], rho_g_cm3: float,
                h_ens: float, exclus_ensemble: np.ndarray | None = None,
                appuis_ensemble: np.ndarray | None = None, service: list[bool] | None = None) -> dict[str, Any] | None:
    """Calcul fin d'une pièce seule (2,5 mailles dans son épaisseur), chargée dans chaque cas par :
    - ses forces de volume (poids, inertie : même champ d'accélération que le calcul d'ensemble) ;
    - les efforts que lui transmettent ses voisines, pris aux nœuds du calcul d'ensemble (forces internes de la pièce
      moins ses forces de volume), regroupés en zones d'interface connexes ; chaque zone est reportée sur les nœuds de
      surface fins voisins avec la même résultante et le même moment (répartition linéaire).
    Appuis isostatiques : la pièce est un corps libre en équilibre, leurs réactions ne mesurent que l'écart
    de discrétisation (rendu dans `desequilibre`)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    from application.engineering_fem import Modele, appuis_isostatiques, resoudre, solveur_direct_disponible, voxeliser
    solide = p.final if p.final is not None else p.solide
    e = _epaisseur_piece(p)
    v = volume(solide)
    hf = float(max(0.25, e / MAILLES_DANS_L_EPAISSEUR, (v / BUDGET_SOUS_MODELE) ** (1.0 / 3.0)))
    if e >= hf:                     # un nombre entier de mailles dans l'épaisseur : pas de couche partielle en peau
        hf = e / max(1, round(e / hf))   # (arrondi au plus proche : jamais plus de mailles que le budget n'en permet)
    for _ in range(4):
        lab, o, frac = voxeliser([solide], hf, sur=SUR_ECHANTILLONNAGE)
        n_mailles = int(np.count_nonzero(lab >= 0))
        if n_mailles <= 1.25 * BUDGET_SOUS_MODELE:
            break
        # coque ou pièce très découpée : les mailles de bord partiellement pleines dépassent le budget estimé sur le
        # volume ; le nombre de mailles d'une coque varie comme 1/h² (au plus 1/h³) — pas agrandi en conséquence
        hf *= (n_mailles / BUDGET_SOUS_MODELE) ** 0.5
    Mf = Modele(lab, o, hf, np.array([_module(p)]), np.array([rho_g_cm3]),
                frac=np.where(frac > 0, np.maximum(frac, PHI_MIN_FIN), 0.0)).preparer()
    if Mf.ne == 0:
        return None
    phi = frac[tuple(Mf.elems.T)]
    m_el = rho_g_cm3 * phi * hf ** 3 * 1e-6
    cen = Mf.centres()
    Kf, _ = Mf.rigidite()
    # nœuds de surface fins (portés par moins de 8 mailles pleines)
    occ = np.bincount(Mf.noeuds.ravel(), minlength=Mf.nn)
    surface = np.nonzero(occ < 8)[0]
    arbre = cKDTree(Mf.xyz[surface])
    F = np.zeros((3 * Mf.nn, len(tractions)))
    deseq = []
    zones_chargees: list[np.ndarray] = []
    for i, (t, (a0, alpha, cg)) in enumerate(zip(tractions, champs)):
        f = F[:, i]
        fb = -m_el[:, None] * (a0[None] + np.cross(alpha[None], cen - cg))
        for k in range(8):
            np.add.at(f, 3 * Mf.noeuds[:, k][:, None] + np.arange(3)[None], fb / 8.0)
        tn = np.linalg.norm(t, axis=1)
        fort = tn > 1e-3 * max(float(tn.max()), 1e-12)
        actifs = np.nonzero(fort)[0]                       # efforts concentrés : regroupés en zones d'interface
        # efforts faibles mais RÉPARTIS (appui au sol sur toute une face, poids d'une batterie posée…) : un par un sur
        # le nœud de surface fin le plus proche — sans eux la somme des efforts transmis ne vaudrait plus la résultante
        faibles = np.nonzero(~fort & (tn > 0))[0]
        if len(faibles):
            _, j = arbre.query(x_ens[faibles])
            np.add.at(f, 3 * surface[j][:, None] + np.arange(3)[None], t[faibles])
        if len(actifs):
            # zones connexes de nœuds chargés (voisins à moins d'une maille et demie d'ensemble)
            arbre_e = cKDTree(x_ens[actifs])
            paires = np.array(sorted(arbre_e.query_pairs(1.5 * h_ens)), dtype=int).reshape(-1, 2)
            g = coo_matrix((np.ones(len(paires)), (paires[:, 0], paires[:, 1])), shape=(len(actifs), len(actifs)))
            _, comp = connected_components(g, directed=False)
            for zone in np.unique(comp):
                sel = actifs[comp == zone]
                xz, tz = x_ens[sel], t[sel]
                R = tz.sum(axis=0)
                c = xz.mean(axis=0)
                Mo = np.cross(xz - c, tz).sum(axis=0)
                proches = set()
                for lst in arbre.query_ball_point(xz, 0.75 * h_ens + hf):
                    proches.update(lst)
                if not proches:
                    _, j = arbre.query(c)
                    proches = {int(j)}
                cibles = surface[sorted(proches)]
                r = Mf.xyz[cibles] - Mf.xyz[cibles].mean(axis=0)
                cf = Mf.xyz[cibles].mean(axis=0)
                Mo_f = Mo + np.cross(c - cf, R)               # moment ramené au centre de la zone fine
                Ig = np.eye(3) * float(np.sum(r ** 2)) - r.T @ r
                omega = np.linalg.lstsq(Ig, Mo_f, rcond=None)[0] if len(cibles) >= 3 else np.zeros(3)
                fz = R[None] / len(cibles) + np.cross(omega[None], r)
                np.add.at(f, 3 * cibles[:, None] + np.arange(3)[None], fz)
                zones_chargees.append(Mf.xyz[cibles])
        Fx = f.reshape(-1, 3)
        deseq.append(float(np.linalg.norm(Fx.sum(axis=0))))
    appuis = appuis_isostatiques(Mf.xyz)
    U, _ = resoudre(Kf, F, np.array([], dtype=int), Mf.xyz, appuis=appuis)
    U = U.reshape(3 * Mf.nn, -1)
    sig = np.zeros(Mf.nn)
    depl = np.zeros(Mf.nn)
    appui_fin = None
    if appuis_ensemble is not None and len(appuis_ensemble):
        d, _ = cKDTree(appuis_ensemble).query(Mf.xyz)
        appui_fin = d <= 0.75 * h_ens + hf
    for i in range(U.shape[1]):
        sig = np.maximum(sig, np.nan_to_num(Mf.contraintes(U[:, i])[:, 0], nan=0.0))
        if service is None or service[i]:
            depl = np.maximum(depl, _deformation_propre(Mf.xyz, U[:, i].reshape(-1, 3), appui_fin))
    # singularités : points d'appui isostatiques et nœuds fins proches des appuis du calcul d'ensemble
    exclus = np.zeros(Mf.nn, dtype=bool)
    exclus[np.unique(appuis // 3)] = True
    if exclus_ensemble is not None and len(exclus_ensemble):
        d, _ = cKDTree(exclus_ensemble).query(Mf.xyz)
        exclus |= d <= 0.75 * h_ens + hf
    for nd in np.unique(appuis // 3):
        exclus |= np.linalg.norm(Mf.xyz - Mf.xyz[nd], axis=1) <= 2.5 * hf
    # bord d'une zone d'interface : la contrainte élastique y est singulière (elle croît sans fin quand la maille
    # s'affine) ; on la lit à une maille et demie de la zone, là où elle vaut la contrainte nominale de la section
    if zones_chargees:
        d, _ = cKDTree(np.concatenate(zones_chargees)).query(Mf.xyz)
        exclus |= d <= 1.5 * hf
    k = int(np.argmax(np.where(~exclus, sig, -1.0)))
    total = max(float(np.abs(F).sum()), 1e-9)
    return {"contrainte_max_mpa": float(sig[k]), "fleche_mm": float(depl.max()),
            "point_critique_mm": [round(float(x), 1) for x in Mf.xyz[k]], "pas_mm": round(hf, 3), "mailles": int(Mf.ne),
            "desequilibre": round(max(deseq) / (total / max(U.shape[1], 1)), 5)}


COINS_GRILLE = np.array([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)], dtype=np.int64)


def _resume_effort(x: np.ndarray, fc: np.ndarray, vers: np.ndarray | None = None) -> dict[str, Any]:
    """Résultante, moment et décomposition à l'interface des forces `fc` appliquées SUR la pièce porteuse en `x`.

    `vers` : un point du côté de l'autre pièce. La normale est orientée vers lui, si bien que R·n > 0 veut dire que
    l'autre pièce TIRE la porteuse (la liaison s'ouvre : seules les vis tiennent) et R·n < 0 qu'elle l'APPUIE
    (compression portée par le contact des faces, pas par les vis)."""
    R = fc.sum(axis=0)
    c = x.mean(axis=0)
    Mo = np.cross(x - c, fc).sum(axis=0)
    if len(x) >= 3:
        _, _, vt = np.linalg.svd(x - c, full_matrices=False)
        n = vt[-1]
    else:
        n = np.array([0.0, 0.0, 1.0])
    if vers is not None and float((np.asarray(vers) - c) @ n) < 0:
        n = -n
    plan = (x - c) - np.outer((x - c) @ n, n)
    rayon = float(np.sqrt(np.mean(np.sum(plan ** 2, axis=1)))) if len(x) > 1 else 0.0
    rn = float(R @ n)
    fn = fc @ n
    return {"resultante_n": float(np.linalg.norm(R)), "normale_n": abs(rn),
            # somme des seules forces nodales qui OUVRENT la liaison (flexion comprise : le côté tendu) — le côté
            # comprimé appuie face contre face ; c'est ce que les vis doivent retenir
            "ouverture_n": float(np.sum(np.clip(fn, 0.0, None))) if vers is not None else None,
            "traction_n": max(rn, 0.0) if vers is not None else abs(rn),
            "compression_n": max(-rn, 0.0) if vers is not None else 0.0,
            "tangentielle_n": float(np.linalg.norm(R - rn * n)),
            "moment_flexion_nmm": float(np.linalg.norm(Mo - (Mo @ n) * n)), "rayon_interface_mm": rayon}


def _efforts_aux_liaisons(M, u, liste, idx, resultats, f_ext, contact, trouver, parent,
                          centre_de=None) -> dict[str, dict[str, Any]]:
    """Effort transmis par chaque liaison.

    Entre deux pièces fabriquées : somme des forces internes des mailles de la 1re sur les nœuds qu'elle partage avec la
    2e. Entre un composant porté et sa pièce porteuse : la charge appliquée par le composant sur ses nœuds de contact
    (poids, inertie, poussée). Résultante, part normale et tangentielle à l'interface, moment autour de son centre."""
    from application.engineering_fem import element
    K0, _ = element(M.nu)
    ddl = (3 * M.noeuds[:, :, None] + np.arange(3)[None, None]).reshape(M.ne, 24)
    sortie: dict[str, dict[str, Any]] = {}
    noeuds_de: dict[int, np.ndarray] = {}
    fext = f_ext.reshape(-1, 3)
    for r in resultats:
        if len(r.entre) < 2 or r.entre[0] not in idx or r.entre[1] not in idx:
            continue
        portes = [x for x in r.entre[:2] if x in parent]
        if len(portes) == 2:
            continue                                         # deux composants du commerce : pas de pièce à calculer
        if len(portes) == 1:
            nds = contact[trouver(portes[0])]
            if len(nds):
                sortie[r.id] = _resume_effort(M.xyz[nds], fext[nds], centre_de(idx[portes[0]]) if centre_de else None)
            continue
        a, b = idx[r.entre[0]], idx[r.entre[1]]
        for x in (a, b):
            if x not in noeuds_de:
                noeuds_de[x] = np.unique(M.noeuds[M.mat == x].ravel())
        communs = np.intersect1d(noeuds_de[a], noeuds_de[b])
        if len(communs) == 0:
            continue
        ea = np.nonzero(M.mat == a)[0]
        fe = (u[ddl[ea]] @ K0) * M.raideurs()[ea][:, None]
        f = np.zeros(3 * M.nn)
        np.add.at(f, ddl[ea].ravel(), fe.ravel())
        sortie[r.id] = _resume_effort(M.xyz[communs], f.reshape(-1, 3)[communs], centre_de(b) if centre_de else None)
    return sortie


def _vis_de(r) -> list:
    """Les vis d'une liaison (pas ses écrous, inserts ni rondelles, dont l'identifiant porte aussi « vis_ »)."""
    autres = ("insert", "ecrou", "rondelle", "goupille")
    return [q for q in r.quincaillerie if (q.article or {}).get("d") and q.nom
            and "vis" in _slug(q.nom + " " + q.id)
            and not any(w in _slug(q.nom) or q.id.rsplit("_", 2)[-2:-1] == [w] for w in autres)]


def _dedoubler_liaisons_vissees(M, liste, idx, resultats, porte, h: float) -> list[dict[str, Any]]:
    """Dédouble les nœuds communs de chaque paire de pièces FABRIQUÉES reliées par des vis (modifie M en place) et rend
    la description des ressorts d'interface. Une interface non plane (goupille, emboîtement) reste collée.

    Cône de pression (VDI 2230, Rötscher) : sous la tête, la pièce serrée est comprimée dans un cône de demi-angle 30°
    qui part de l'appui de la tête (≈ 1,8 d) ; à l'interface il couvre un disque de diamètre 1,8 d + 2 L_k tan 30°, L_k
    l'épaisseur serrée (la plus mince des deux pièces le long de la normale). Dans ce disque, les pièces sont tenues
    (collées) ; ailleurs, elles s'appuient l'une sur l'autre mais peuvent se séparer (contact unilatéral, sans
    frottement : prudent)."""
    from application.engineering_assembly import boite_englobante
    sortie = []
    noeuds_de: dict[int, np.ndarray] = {}
    # toutes les vis d'une même paire de pièces ensemble (une lecture peut poser une liaison par vis : sans ce
    # regroupement, la première liaison dédoublerait toute l'interface et ne tiendrait que par sa propre vis)
    paires: dict[tuple[int, int], tuple[Any, list]] = {}
    for r in resultats:
        vis = _vis_de(r)
        if not vis or len(r.entre) < 2 or r.entre[0] not in idx or r.entre[1] not in idx:
            continue
        a, b = idx[r.entre[0]], idx[r.entre[1]]
        if porte[a] or porte[b] or a == b:
            continue
        cle = (a, b) if (b, a) not in paires else (b, a)
        r0, vs = paires.get(cle, (r, []))
        paires[cle] = (r0, vs + list(vis))
    for (a, b), (r, vis) in paires.items():
        for x in (a, b):
            noeuds_de[x] = np.unique(M.noeuds[M.mat == x].ravel())
        communs = np.intersect1d(noeuds_de[a], noeuds_de[b])
        # un nœud commun qui porte aussi une troisième pièce (couple moteur collé aux deux) reste collé : le dédoubler
        # couperait cette troisième pièce de l'une des deux
        tiers = np.unique(M.noeuds[(M.mat != a) & (M.mat != b)].ravel())
        communs = np.setdiff1d(communs, tiers)
        if len(communs) < 4:
            continue
        X = M.xyz[communs]
        c0 = X.mean(axis=0)
        _, sv, vt = np.linalg.svd(X - c0, full_matrices=False)
        n = vt[-1]
        if sv[-1] / math.sqrt(len(X)) > 0.5 * h:            # interface non plane : laissée collée
            continue
        if (M.xyz[noeuds_de[b]].mean(axis=0) - M.xyz[noeuds_de[a]].mean(axis=0)) @ n < 0:
            n = -n
        ep = [float(np.ptp(M.xyz[noeuds_de[x]] @ n)) for x in (a, b)]
        d = float(vis[0].article["d"])
        L_k = max(min(ep), h)
        rayon = 0.5 * (1.8 * d + 2 * L_k * math.tan(math.radians(30.0)))
        colle = np.zeros(len(communs), dtype=bool)
        k_ax_n = np.zeros(len(communs))                  # raideur de la vis rapportée à chaque nœud de son cône
        k_lat_n = np.zeros(len(communs))
        k_ax, k_lat = _raideur_vis(d, L_k, [liste[a], liste[b]])
        for q in vis:
            sol = q.final if q.final is not None else q.solide
            if sol is None:
                continue
            bb = np.asarray(boite_englobante(sol))
            centre = bb.mean(axis=0)
            axe = np.zeros(3)
            axe[int(np.argmax(bb[1] - bb[0]))] = 1.0
            rel = X - centre
            dist = np.linalg.norm(rel - np.outer(rel @ axe, axe), axis=1)
            proche = dist <= max(rayon, 0.75 * h)
            if not proche.any():                          # vis hors de l'interface voxelisée : son nœud le plus proche
                proche[int(np.argmin(dist))] = True
            colle |= proche
            k_ax_n[proche] += k_ax / proche.sum()
            k_lat_n[proche] += k_lat / proche.sum()
        copie = np.arange(M.nn, M.nn + len(communs))
        M.xyz = np.vstack([M.xyz, X])
        corr = np.arange(M.nn)                            # M.nn a déjà grandi : table de correspondance des nœuds
        corr[communs] = copie
        els_b = M.mat == b
        M.noeuds[els_b] = corr[M.noeuds[els_b]]
        noeuds_de[b] = np.unique(M.noeuds[els_b].ravel())
        k = RAIDEUR_INTERFACE * float(min(M.E[a], M.E[b])) * h
        t1 = np.cross(n, [1.0, 0, 0] if abs(n[0]) < 0.9 else [0, 1.0, 0])
        t1 /= np.linalg.norm(t1)
        sortie.append({"liaison": r.id, "a": a, "b": b, "orig": communs, "copie": copie, "n": n, "t": (t1, np.cross(n, t1)),
                       "colle": colle, "k": k, "k_ax": k_ax_n, "k_lat": k_lat_n,
                       "mu": min(FROTTEMENT_SEC.get(normes.MATIERES.get(liste[x].matiere, {}).get("famille"), 0.2) for x in (a, b)),
                       "raideur_vis_n_mm": {"axiale": round(k_ax), "laterale": round(k_lat)},
                       "rayon_cone_mm": round(rayon, 2), "noeuds_colles": int(colle.sum()), "noeuds_contact": int((~colle).sum())})
    return sortie


def _ressorts_par_noeud(L, etat):
    """Raideurs (normale, tangentielle) par nœud d'interface. Normale : face fermée = contact (pénalité), face ouverte
    = la vis seule (raideur axiale dans son cône, rien ailleurs). Tangentielle : la vis, plus le frottement d'une face
    fermée : pénalité tant qu'elle adhère, raideur sécante μ |Fn| / glissement quand elle glisse (toujours positive :
    le système reste défini positif)."""
    ferme = etat["ferme"]
    kn = np.where(ferme, L["k"], L["k_ax"])
    kt = L["k_lat"] + np.where(ferme, etat["kt_frottement"], 0.0)
    return kn, kt


def _raideur_ressorts(nn: int, souples, actifs):
    import scipy.sparse as sp
    li, co, va = [], [], []
    for L, etat in zip(souples, actifs):
        i, j = L["orig"], L["copie"]
        kn, kt = _ressorts_par_noeud(L, etat)
        for kk, e in ((kn, L["n"]), (kt, L["t"][0]), (kt, L["t"][1])):
            garde = kk > 0
            if not garde.any():
                continue
            x_i, x_j, kv = i[garde], j[garde], kk[garde]
            P = np.outer(e, e)
            for (x, y, sgn) in ((x_i, x_i, 1), (x_j, x_j, 1), (x_i, x_j, -1), (x_j, x_i, -1)):
                for p_ in range(3):
                    for q_ in range(3):
                        if abs(P[p_, q_]) > 1e-15:
                            li.append(3 * x + p_)
                            co.append(3 * y + q_)
                            va.append(sgn * P[p_, q_] * kv)
    if not li:
        return sp.csr_matrix((3 * nn, 3 * nn))
    return sp.coo_matrix((np.concatenate(va), (np.concatenate(li), np.concatenate(co))), shape=(3 * nn, 3 * nn)).tocsr()


def _raideur_vis(d: float, L_k: float, pieces_reliees) -> tuple[float, float]:
    """Raideur axiale et latérale (N/mm) d'une vis. Dans le bois : module de glissement K_ser = ρm^1,5 d / 23
    (EN 1995-1-1 tableau 7.1, vis), pris aussi en axial (même ordre de grandeur que la raideur d'arrachement). Sinon :
    tige d'acier E A_s / L_k en axial, et en latéral le serrage par frottement, rigide avant glissement (pénalité)."""
    bois = [p for p in pieces_reliees if normes.MATIERES.get(p.matiere, {}).get("famille") == "bois"]
    if bois:
        rho = min(normes.MATIERES[p.matiere]["densite"] for p in bois) * 1000.0
        k = rho ** 1.5 * d / 23.0
        return k, k
    As = normes.SECTION_RESISTANTE.get(d, math.pi * (0.8 * d) ** 2 / 4)
    return 210000.0 * As / max(L_k, d), RAIDEUR_INTERFACE * 210000.0 * d


def _resoudre_avec_contacts(K, c, M, souples, iterations: int = 40):
    """Contact unilatéral avec frottement de Coulomb : une face s'ouvre si les pièces se séparent (écart normal > 0),
    se referme si elles s'interpénètrent ; une face fermée adhère tant que son effort tangentiel reste sous μ |Fn|,
    sinon elle glisse et ne transmet que μ |Fn| (raideur sécante μ |Fn| / glissement, amortie par moyenne géométrique
    pour les nœuds qui oscillent). Convergence jugée sur ce que la liaison TRANSMET : ensemble des faces ouvertes stable
    (à 0,5 % des nœuds près) et efforts normal et tangentiel de chaque liaison stables à 1 % — la raideur sécante d'un
    nœud qui ne glisse presque pas n'a pas de sens physique et ne doit pas retenir le calcul."""
    from application.engineering_fem import resoudre
    actifs = [{"ferme": np.ones(len(L["orig"]), dtype=bool), "kt_frottement": np.full(len(L["orig"]), L["k"]),
               "adhere": np.ones(len(L["orig"]), dtype=bool)} for L in souples]
    histo = []
    precedent = None
    cache_amg: dict[str, Any] = {}              # hiérarchie multigrille gardée d'une itération de contact à l'autre
    n_noeuds = max(sum(len(L["orig"]) for L in souples), 1)
    converge = False
    sens = [np.zeros(len(L["orig"])) for L in souples]
    bascules = [np.zeros(len(L["orig"]), dtype=int) for L in souples]
    for it in range(iterations):
        U, inf = resoudre(K + _raideur_ressorts(M.nn, souples, actifs), c["f"], c["fixes"], M.xyz,
                          ressort=c["ressort"], appuis=c.get("appuis_libres"), cache=cache_amg)
        uu = U.reshape(-1, 3)
        change = 0
        nouveaux, bilan = [], []
        for idx, (L, e) in enumerate(zip(souples, actifs)):
            du = uu[L["copie"]] - uu[L["orig"]]
            dn = du @ L["n"]
            glis = np.linalg.norm(du - np.outer(dn, L["n"]), axis=1)
            ferme = dn <= 0.0
            # une face qui bascule sans cesse entre ouverte et fermée est à la frontière du contact (écart nul à la
            # précision du calcul) : au-delà de deux bascules elle reste fermée, sans quoi l'ensemble actif oscille
            bascules[idx] += ferme != e["ferme"]
            ferme = np.where(bascules[idx] > 2, True, ferme)
            fn = np.where(ferme, np.maximum(-L["k"] * dn, 0.0), 0.0)
            kn, kt_eff = _ressorts_par_noeud(L, e)
            bilan.append((float(np.sum(np.abs(kn * dn))), float(np.sum(kt_eff * glis))))
            cible = np.where(ferme, np.minimum(L["k"], L["mu"] * fn / np.maximum(glis, 1e-12)), 0.0)
            plancher = 1e-6 * L["k"]
            # mise à jour directe (sécante) ; moyenne géométrique seulement là où le sens de la correction s'inverse
            d_log = np.log(np.maximum(cible, plancher) / np.maximum(e["kt_frottement"], plancher))
            oscille = np.sign(d_log) * sens[idx] < 0
            kt = np.where(oscille, np.sqrt(np.maximum(e["kt_frottement"], plancher) * np.maximum(cible, plancher)),
                          np.maximum(cible, plancher))
            sens[idx] = np.sign(d_log)
            kt = np.where(ferme, kt, L["k"])                  # une face qui se referme repart adhérente
            change += int(np.sum(ferme != e["ferme"]))
            nouveaux.append({"ferme": ferme, "kt_frottement": kt, "adhere": cible >= L["k"] * (1 - 1e-9)})
        histo.append(change)
        stable = precedent is not None and all(
            abs(a - b) <= 0.01 * max(abs(b), 1e-9) + 1e-6 and abs(x - y) <= 0.01 * max(abs(y), abs(b) * 1e-3, 1e-9) + 1e-6
            for (a, x), (b, y) in zip(bilan, precedent))
        precedent = bilan
        if change <= 0.005 * n_noeuds and stable:
            converge = True
            break
        actifs = nouveaux
    inf = {**inf, "contact_iterations": len(histo), "contact_converge": converge,
           "faces_ouvertes": int(sum(int(np.sum(~a["ferme"])) for a in actifs)),
           "faces_glissantes": int(sum(int(np.sum(a["ferme"] & ~a["adhere"])) for a in actifs))}
    return U, inf, actifs


def _effort_liaison_souple(M, u, L, etat, vers) -> dict[str, Any]:
    """Efforts transmis par les ressorts d'interface et le frottement, appliqués SUR la pièce a ; `traction_vis_n` :
    ce que tirent les vis là où les faces se sont ouvertes (seules les vis tiennent en traction), levier compris."""
    uu = u.reshape(-1, 3)
    du = uu[L["copie"]] - uu[L["orig"]]
    n, (t1, t2) = L["n"], L["t"]
    kn, kt = _ressorts_par_noeud(L, etat)
    dn = du @ n
    F = np.outer(kn * dn, n) + np.outer(kt * (du @ t1), t1) + np.outer(kt * (du @ t2), t2)
    r = _resume_effort(M.xyz[L["orig"]], F, vers)
    r["traction_vis_n"] = float(np.sum(np.where(~etat["ferme"], L["k_ax"] * np.clip(dn, 0.0, None), 0.0)))
    r["semi_rigide"] = {"rayon_cone_mm": L["rayon_cone_mm"], "noeuds_sous_vis": L["noeuds_colles"],
                        "raideur_vis_n_mm": L["raideur_vis_n_mm"], "frottement": L["mu"],
                        "faces_ouvertes": int(np.sum(~etat["ferme"])),
                        "faces_glissantes": int(np.sum(etat["ferme"] & ~etat.get("adhere", etat["ferme"])))}
    return r


def arrachement_filet(hote: Piece, d: float, prise: float) -> float:
    """Effort axial (N) qui arrache le filet d'une vis de diamètre d (mm) en prise sur `prise` mm dans la pièce hôte.

    Bois : EN 1995-1-1 (Eurocode 5) §8.7.2, f_ax,k = 0,52 d^-0,5 l_ef^-0,1 ρk^0,8 (N/mm², ρk en kg/m³), F = f_ax,k·d·l_ef.
    Autres matières (filet taraudé ou autotaraudeur) : cisaillement du filet sur le cylindre π·d·prise, la moitié de
    la surface travaillant (règle usuelle de longueur en prise)."""
    m = normes.MATIERES[hote.matiere]
    if m["famille"] == "bois":
        l_ef = max(prise, d)
        rho = m["densite"] * 1000.0
        return 0.52 * d ** -0.5 * l_ef ** -0.1 * rho ** 0.8 * d * l_ef
    return math.pi * d * prise * 0.5 * normes.resistance_effective(hote.matiere, hote.procede, "cisaillement")


def controle_vis(pieces: dict[str, Piece], resultats, efforts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Chaque liaison vissée : effort par vis (traction = somme des forces nodales qui OUVRENT l'interface, divisée
    par le nombre de vis — la part qui appuie les faces l'une contre l'autre passe par le contact ; à défaut, normale/n
    + moment/(n·r) —, cisaillement = tangentielle/n)
    comparé à la capacité de la vis (section résistante × limite de sa classe) et à l'arrachement de son filet dans la
    pièce taraudée (cisaillement de la matière hôte sur π·d·longueur en prise·0,5)."""
    res = []
    for r in resultats:
        F = efforts.get(r.id)
        vis = _vis_de(r)
        if not F or not vis:
            continue
        n = len(vis)
        d = float(vis[0].article["d"])
        r_int = max(F["rayon_interface_mm"], d)
        if F.get("traction_vis_n") is not None:
            # liaison semi-rigide : effort réellement porté par les cônes de pression des vis (effet de levier compris)
            traction = F["traction_vis_n"] / n
        elif F.get("ouverture_n") is not None:
            # interface de contact : les vis retiennent les forces nodales qui ouvrent la liaison (flexion comprise)
            traction = F["ouverture_n"] / n
        else:
            traction = F.get("traction_n", F["normale_n"]) / n + F["moment_flexion_nmm"] / (n * r_int)
        cisaillement = F["tangentielle_n"] / n
        classe = str(vis[0].article.get("classe") or "8.8")
        rm = normes.CLASSES.get(classe, 400.0)
        As = normes.SECTION_RESISTANTE.get(d, math.pi * (0.8 * d) ** 2 / 4)
        capa_t = As * 0.9 * rm
        capa_c = As * 0.6 * rm
        # filet dans la pièce hôte (non traversée par un écrou) : la plus faible des deux pièces reliées
        hotes = [pieces[x] for x in r.entre if x in pieces and pieces[x].origine == "fabrique"]
        prise = float(vis[0].article.get("longueur") or 2 * d) * 0.5
        arrachement = min((arrachement_filet(h, d, prise) for h in hotes), default=float("inf"))
        ecrou = any("ecrou" in _slug(q.id) or "insert" in _slug(q.id) for q in r.quincaillerie)
        capa_filet = float("inf") if ecrou else arrachement
        sollicitation = math.hypot(traction / capa_t, cisaillement / capa_c)
        securite = min(1.0 / max(sollicitation, 1e-12), capa_filet / max(traction, 1e-9))
        res.append({"liaison": r.id, "entre": list(r.entre), "vis": n, "d_mm": d, "traction_par_vis_n": round(traction, 1),
                    "cisaillement_par_vis_n": round(cisaillement, 1), "capacite_traction_n": round(capa_t),
                    "capacite_filet_n": None if not math.isfinite(capa_filet) else round(capa_filet),
                    "securite": round(securite, 2), "ok": securite >= SECURITE_VIS})
    return {"ok": all(x["ok"] for x in res), "liaisons": sorted(res, key=lambda x: x["securite"])}


# --------------------------------------------------------------------------- tout

def analyser(calcul: dict[str, Any]) -> dict[str, Any]:
    pieces, graphe, resultats = calcul["pieces"], calcul["graphe"], calcul["resultats"]
    mass = masses(pieces, graphe)
    contexte = contexte_de_service(pieces, graphe)
    vol = (bilan_de_vol(pieces, resultats, mass, calcul.get("demande") or "") if contexte["type"] == "vol"
           else {"ok": True, "applicable": False})
    try:
        struct = resistance(pieces, graphe, resultats, contexte, mass, vol)
    except Exception as exc:  # noqa: BLE001 — la validation ne fait jamais tomber la conception : panne dite telle quelle
        import traceback
        struct = {"ok": True, "applicable": False, "panne": repr(exc)[:300],
                  "trace": traceback.format_exc()[-1500:]}
    return {"contexte": contexte, "masse_totale_g": round(mass["total_g"], 1),
            "centre_gravite_mm": [round(float(v), 1) for v in mass["cg"]],
            "masses_g": {k: round(v, 2) for k, v in mass["masses_g"].items()}, "provenance_masses": mass["provenance"],
            "vol": vol, "resistance": struct}


# --------------------------------------------------------------------------- écarts et remèdes pour le modèle

COTES_AXES = {(0, 1): "droite", (0, -1): "gauche", (1, 1): "arriere", (1, -1): "avant", (2, 1): "dessus", (2, -1): "dessous"}


def _arrondi_sup(x: float, pas: float = 0.5) -> float:
    return math.ceil(x / pas - 1e-9) * pas


def _epaisseur_de_lecture(p: Piece, d: dict[str, Any]) -> tuple[str, int | None, float] | None:
    """(champ à changer, indice dans dimensions_mm, valeur actuelle) de l'épaisseur qui travaille en flexion."""
    dims = list(d.get("dims") or p.dims)
    if p.forme == "bac":
        return "paroi_mm", None, float(d.get("paroi") or p.paroi or 2.0)
    if p.forme == "equerre":
        return "dimensions_mm", 3, float(dims[3])
    if p.forme == "tube":
        return "dimensions_mm", 0, float(dims[0])
    if p.forme == "cylindre":
        return "dimensions_mm", 0, float(dims[0])
    i = int(np.argmin(dims[:3]))
    return "dimensions_mm", i, float(dims[i])


def _nouvelle_epaisseur(p: Piece, valeur: float, facteur: float) -> float:
    cible = valeur * facteur
    fam = normes.MATIERES[p.matiere]["famille"]
    if fam == "bois":
        return float(next((e for e in normes.EPAISSEURS_PANNEAU_BOIS if e >= cible - 1e-9), _arrondi_sup(cible, 1.0)))
    if p.procede in ("tolerie", "decoupe_plaque"):
        table = normes.EPAISSEURS_TOLE if p.procede == "tolerie" else normes.EPAISSEURS_PLAQUE
        return float(next((e for e in table if e >= cible - 1e-9), _arrondi_sup(cible, 1.0)))
    return _arrondi_sup(cible, 0.4 if normes.PROCEDES[p.procede]["imprime"] else 0.5)


def ecarts_physiques(calcul: dict[str, Any], nom) -> tuple[list[str], list[str]]:
    """(écarts, remèdes chiffrés) de la validation physique, dans les noms de la lecture (`nom(pid)`)."""
    from application.engineering_assembly_checks import _est_habillage
    pieces, graphe, controles = calcul["pieces"], calcul["graphe"], calcul["controles"]
    ecarts: list[str] = []
    remedes: list[str] = []

    def base(pid: str) -> str:
        p = pieces.get(pid)
        return (p.base_id or p.id) if p is not None else pid

    vu: set[str] = set()
    res = controles.get("resistance") or {}
    for r in res.get("pieces", []) if res.get("applicable") else []:
        if r["ok"] or base(r["piece"]) in vu:
            continue
        vu.add(base(r["piece"]))
        p = pieces[r["piece"]]
        d = donnee_de_lecture(graphe, p)
        ep = _epaisseur_de_lecture(p, d)
        cas = " ; ".join(c["cas"] for c in res.get("cas", []))
        s = r["securite"] or 0.0
        if s >= SECURITE_STATIQUE:              # flèche : cas de service seulement (les accidentels n'y comptent pas)
            cas = " ; ".join(c["cas"] for c in res.get("cas", []) if c.get("service", True))
        if s < SECURITE_STATIQUE:
            facteur = math.sqrt(SECURITE_STATIQUE / max(s, 1e-6)) * 1.05      # flexion : σ ∝ 1/e²
            texte = (f"{nom(r['piece'])} ne tient pas : contrainte {r['contrainte_max_mpa']:.0f} MPa en "
                     f"({', '.join(f'{v:.0f}' for v in r['point_critique_mm'])}) mm pour une limite de {r['limite_mpa']:.0f} MPa "
                     f"({normes.MATIERES[p.matiere]['nom']}, {normes.PROCEDES[p.procede]['nom']}) : sécurité {s:.2f} au lieu "
                     f"de {SECURITE_STATIQUE:g} (cas : {cas})")
        else:
            facteur = (r["fleche_relative"] / FLECHE_RELATIVE_MAX) ** (1.0 / 3.0) * 1.05   # raideur : ∝ e³
            texte = (f"{nom(r['piece'])} plie trop : flèche {r['fleche_mm']:.1f} mm sur {max(p.taille_locale()):.0f} mm "
                     f"(1/{1 / max(r['fleche_relative'], 1e-9):.0f}, au plus 1/{1 / FLECHE_RELATIVE_MAX:.0f}) (cas : {cas})")
        ecarts.append(texte)
        if ep:
            champ, i, v = ep
            nv = _nouvelle_epaisseur(p, v, facteur)
            ou = f"{champ}[{i}]" if i is not None else champ
            besoin = r["contrainte_max_mpa"] * SECURITE_STATIQUE / normes.FACTEUR_PROCEDE_RESISTANCE.get(p.procede, 1.0)
            plus = sorted((k for k, m in normes.MATIERES.items() if m["famille"] == normes.MATIERES[p.matiere]["famille"]
                           and m["resistance"] >= besoin and k != p.matiere), key=lambda k: normes.MATIERES[k]["densite"])
            remedes.append(f"épaissis {base(r['piece'])} de {v:g} à {nv:g} mm ({ou})"
                           + (f", ou prends une matière plus résistante ({', '.join(plus[:2])})" if plus and s < SECURITE_STATIQUE else "")
                           + (" , ou ajoute une nervure / un appui sous le point critique" if p.forme != "bac" else ""))
    for v in (res.get("vis") or {}).get("liaisons", []) if res.get("applicable") else []:
        if v["ok"]:
            continue
        s = max(v["securite"], 1e-6)
        filet = v.get("capacite_filet_n") and v["capacite_filet_n"] < v["capacite_traction_n"] and \
            v["traction_par_vis_n"] * SECURITE_VIS > v["capacite_filet_n"]
        entre = ", ".join(dict.fromkeys(base(x) for x in v["entre"]))
        ecarts.append(f"les {v['vis']} vis M{v['d_mm']:g} de la liaison entre {entre} sont trop chargées : "
                      f"{v['traction_par_vis_n']:.0f} N de traction et {v['cisaillement_par_vis_n']:.0f} N de cisaillement par vis "
                      f"(sécurité {s:.2f} au lieu de {SECURITE_VIS:g})" + (" : le filet s'arrache de la matière" if filet else ""))
        n_req = math.ceil(v["vis"] * SECURITE_VIS / s)
        d_req = next((d for d in sorted(normes.SECTION_RESISTANTE) if normes.SECTION_RESISTANTE[d] >=
                      normes.SECTION_RESISTANTE.get(v["d_mm"], 1.0) * SECURITE_VIS / s), None)
        if n_req <= 2 * v["vis"] + 2:
            remedes.append(f"liaison entre {entre} : passe à {n_req} vis" + (f" ou à des vis M{d_req:g}" if d_req else "")
                           + (" ; ou un écrou ou un insert taraudé (type boulon_ecrou) au lieu d'un filet dans la matière"
                              if filet else ""))
        else:
            # des dizaines de vis ne sont pas une solution : la liaison doit changer de nature ou de géométrie
            remedes.append(f"liaison entre {entre} : il faudrait {n_req} vis, la liaison ne convient pas — pose la pièce "
                           "en appui sur l'autre (la charge passe par contact, pas par les vis), ajoute une équerre ou un "
                           "tasseau sous elle, ou des boulons traversants (boulon_ecrou)")
    vol = controles.get("vol") or {}
    if vol.get("applicable") and not vol["ok"]:
        if "poussee_poids" in vol["defauts"]:
            seuil = vol["seuils"]["poussee_poids_min"]
            ratio = seuil / max(vol["poussee_poids"], 1e-6)
            m_max = vol["poussee_totale_g"] / seuil
            r0 = vol["rotors"][0]
            hyp = r0["hypotheses"]
            limite_helice = hyp.get("poussee_limite_helice_g", 1e9) <= hyp.get("poussee_limite_moteur_g", 1e9)
            D = hyp.get("diametre_mm") or 0.0
            D_req = D * (ratio ** (0.5 if limite_helice else 1.5))
            ecarts.append(f"l'engin ne volera pas correctement : poussée maximale {vol['poussee_totale_g']} g pour "
                          f"{vol['masse_totale_g']:.0f} g, rapport poussée/poids {vol['poussee_poids']:.2f} au lieu de "
                          f"{seuil:g} au moins pour {vol['seuils'].get('usage', 'un multirotor')} (gaz au stationnaire "
                          f"{vol['gaz_stationnaire'] * 100:.0f} %)")
            lourdes = sorted(((m, k) for k, m in calcul["physique"]["masses_g"].items()
                              if pieces.get(k) is not None and pieces[k].origine == "fabrique"), reverse=True)[:2]
            remedes.append(f"allège l'engin d'au moins {vol['masse_totale_g'] - m_max:.0f} g (≤ {m_max:.0f} g au total"
                           + (f" ; les plus lourdes : {', '.join(f'{base(k)} {m:.0f} g' for m, k in lourdes)} — matière moins "
                              "dense ou épaisseurs réduites là où la sécurité le permet" if lourdes else "") + ")"
                           + (f", ou des hélices de Ø{D_req:.0f} mm au lieu de Ø{D:.0f} (écarte les moteurs en conséquence)"
                              if D else "")
                           + ("" if limite_helice else ", ou des moteurs plus puissants (plus gros stator)"))
        if "equilibre" in vol["defauts"]:
            dx, dy = vol["ecart_cg_mm"][:2]
            mobiles = sorted(((m, k) for k, m in calcul["physique"]["masses_g"].items() if pieces.get(k) is not None
                              and pieces[k].origine == "achete" and pieces[k].categorie not in ("helice", "moteur_brushless")),
                             reverse=True)
            ecarts.append(f"le centre de gravité est décalé de {math.hypot(dx, dy):.0f} mm du centre de poussée "
                          f"({vol['ecart_cg_relatif'] * 100:.0f} % du rayon des rotors, au plus {ECART_CG_RELATIF_MAX * 100:.0f} %) : "
                          "l'engin penche et sature ses moteurs d'un côté")
            if mobiles:
                m, k = mobiles[0]
                M = vol["masse_totale_g"]
                parts = []
                for i, dv in ((0, dx), (1, dy)):
                    if abs(dv) > 0.5:
                        parts.append(f"{abs(dv) * M / m:.0f} mm vers « {COTES_AXES[(i, -1 if dv > 0 else 1)]} »")
                remedes.append(f"déplace {base(k)} ({m:.0f} g) de {' et '.join(parts)} pour ramener le centre de gravité "
                               "sous le centre de poussée, ou recentre les rotors autour du centre de gravité")
        if "sans_batterie" in vol["defauts"]:
            ecarts.append("aucune source d'énergie : un engin volant a besoin d'une batterie")
            remedes.append("ajoute une batterie_lipo (categorie batterie_lipo) sous le centre des rotors, fixée par sangle")
    imp = controles.get("imprimabilite") or {}
    for r in imp.get("pieces", []) if imp.get("applicable") else []:
        if r["ok"] or base(r["piece"]) in vu or _est_habillage(pieces, r["piece"]):
            continue
        vu.add(base(r["piece"]))
        b = base(r["piece"])
        if "plateau" in r["defauts"]:
            L = max(r["encombrement_mm"])
            n = math.ceil(L / (min(normes_plateau()) * 0.95))
            ecarts.append(f"{b} ({' × '.join(f'{x:.0f}' for x in r['encombrement_mm'])} mm) ne tient sur le plateau d'une "
                          f"imprimante courante ({' × '.join(f'{x:.0f}' for x in normes_plateau())} mm) dans aucune orientation")
            remedes.append(f"scinde {b} en {n} pièces d'au plus {L / n:.0f} mm reliées entre elles (vis ou queue d'aronde), "
                           "ou change son procédé (découpe de plaque, usinage)")
        if "supports" in r["defauts"]:
            ecarts.append(f"{b} demande {r['volume_support_mm3'] / 1000:.1f} cm³ de supports même dans sa meilleure orientation "
                          f"(« {r['orientation']} », {r['support_relatif'] * 100:.0f} % de son volume) : surplombs au-delà de 45°")
            remedes.append(f"pose {b} à plat sur sa plus grande face ou scinde-la en deux pièces sans surplomb ; "
                           "un dessous en pente ≤ 45° ou un chanfrein supprime le support")
        if "paroi_mince" in r["defauts"]:
            ecarts.append(f"{b} a des parois de {r.get('epaisseur_parois_minces_mm') or r['epaisseur_min_mm']:.2f} mm "
                          f"({r['part_sous_paroi_min'] * 100:.1f} % de sa surface), sous le minimum du procédé "
                          f"({r['paroi_min_mm']:g} mm) : elles ne s'impriment pas")
            remedes.append(f"épaissis les parois de {b} à au moins {_arrondi_sup(r['paroi_min_mm'] * 1.5, 0.4):g} mm")
        if "slicer" in r["defauts"]:
            ecarts.append(f"le slicer refuse {b} : {str(r.get('slicer', {}).get('erreur'))[:160]}")
    rou = controles.get("roulage") or {}
    if rou.get("applicable") and not rou["ok"]:
        for k, dz in rou.get("roues_en_l_air", {}).items():
            ecarts.append(f"{base(k)} ne touche pas le sol ({dz:.1f} mm au-dessus des autres roues) : le véhicule boite")
            remedes.append(f"abaisse le support de {base(k)} de {dz:.1f} mm (même cote que les autres roues)")
        if rou.get("pieces_au_sol"):
            g = rou.get("garde_au_sol_mm") or 0.0
            manque = GARDE_AU_SOL_MIN_MM_ROULAGE - g
            ecarts.append(f"{', '.join(sorted({base(x) for x in rou['pieces_au_sol']}))} frotte au sol (garde au sol {g:.1f} mm, "
                          f"il en faut {GARDE_AU_SOL_MIN_MM_ROULAGE:g})")
            remedes.append(f"remonte ces pièces de {manque:.0f} mm ou prends des roues de diamètre +{2 * manque:.0f} mm")
        if "basculement" in rou.get("defauts", []):
            ecarts.append(f"le centre de gravité sort du polygone des roues de {-rou['marge_basculement_mm']:.0f} mm : il bascule")
            remedes.append("écarte les roues ou ramène les pièces lourdes entre les essieux")
    stab = controles.get("stabilite") or {}
    if stab.get("exigee") and not stab["ok"]:
        marge = stab.get("marge_stabilite_mm") or 0.0
        ecarts.append(f"l'objet bascule au repos : son centre de gravité sort de sa base d'appui de {-marge:.0f} mm")
        remedes.append(f"élargis la base d'au moins {2 * (-marge + 5):.0f} mm du côté du centre de gravité, ou abaisse les "
                       "pièces lourdes")
    return ecarts, list(dict.fromkeys(remedes))


GARDE_AU_SOL_MIN_MM_ROULAGE = 5.0


def normes_plateau() -> tuple[float, ...]:
    from application.engineering_fabrication import PLATEAU_MM
    return PLATEAU_MM


def valider(calcul: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Contrôles physiques ajoutés à `calcul['controles']` (et l'analyse complète dans `calcul['physique']`)."""
    from application.engineering_fabrication import imprimabilite, roulage
    phys = analyser(calcul)
    calcul["physique"] = phys
    cg = np.asarray(phys["centre_gravite_mm"], dtype=float)
    try:
        imp = imprimabilite(calcul["pieces"])
    except Exception as exc:  # noqa: BLE001
        imp = {"ok": True, "applicable": False, "panne": repr(exc)[:300]}
    return {"resistance": phys["resistance"], "vol": phys["vol"], "imprimabilite": imp,
            "roulage": roulage(calcul["pieces"], cg)}
