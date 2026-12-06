"""Contrôles d'un assemblage, mesurés sur les solides construits — jamais recopiés du concepteur.

  - chaque pièce est un solide fermé d'un seul tenant ;
  - aucune interférence au repos, sauf celles qu'une liaison a voulues (ajustement serré), et
    leur volume mesuré doit correspondre à celui que la liaison annonçait ;
  - la quincaillerie appartient à sa norme (diamètre, longueur de série, plage commercialisée) ;
  - il reste de la matière autour de chaque trou (ligament) ;
  - une gamme de montage existe : chaque pièce rejoint sa place par une translation balayée
    sans traverser les pièces déjà posées, chaque vis reste accessible à l'outil à son étape ;
  - le débattement de chaque charnière est mesuré par collision en faisant tourner la pièce ;
  - masse, centre de gravité et stabilité au repos.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from application import engineering_standards as normes
from application.engineering_assembly import (ErreurConception, Piece, boite_englobante, rotation_axe, translation,
                                              matrice_vers_3x4, union, volume, vers_trimesh)

TOL_VOLUME = 0.02          # mm³ : en dessous, contact numérique
TYPES_VERROU = ("aimant", "loquet")


# --------------------------------------------------------------------------- construction

def construire(pieces: dict[str, Piece], resultats) -> None:
    ajouts: dict[str, list] = {}
    retraits: dict[str, list] = {}
    for r in resultats:
        for pid, solides in r.ajouts.items():
            ajouts.setdefault(pid, []).extend(solides)
        for pid, solides in r.retraits.items():
            retraits.setdefault(pid, []).extend(solides)
    for p in pieces.values():
        if p.est_quincaillerie:
            p.final = p.solide
            continue
        s = union([p.solide] + ajouts.get(p.id, []))
        if retraits.get(p.id):
            p.usinages = union(retraits[p.id])
            s = s - p.usinages
        p.final = s


def deplacer(solide, M: np.ndarray):
    return solide.transform(matrice_vers_3x4(M))


# --------------------------------------------------------------------------- solides

def controle_solides(pieces: dict[str, Piece]) -> list[dict[str, Any]]:
    import manifold3d
    sortie = []
    for p in pieces.values():
        s = p.final
        statut = s.status()
        morceaux = len(s.decompose()) if not s.is_empty() else 0
        m = vers_trimesh(s) if not s.is_empty() else None
        ferme = bool(m is not None and m.is_volume)
        sortie.append({"piece": p.id, "ferme": ferme and statut == manifold3d.Error.NoError and morceaux == 1,
                       "morceaux": morceaux, "volume_mm3": round(volume(s), 3), "faces": int(s.num_tri()),
                       "genre": int(s.genus()) if not s.is_empty() else None})
    return sortie


# --------------------------------------------------------------------------- interférences

def registre(resultats) -> dict[tuple[str, str], dict[str, Any]]:
    reg: dict[tuple[str, str], dict[str, Any]] = {}
    for r in resultats:
        for e in r.interferences:
            cle = tuple(sorted(e["pieces"]))
            item = reg.setdefault(cle, {"volume_attendu_mm3": 0.0, "nature": e["nature"], "liaisons": set()})
            item["volume_attendu_mm3"] += float(e["volume_attendu_mm3"])
            item["liaisons"].add(e["liaison"])
    return reg


def _chevauchent(ba: np.ndarray, bb: np.ndarray, marge: float = 0.0) -> bool:
    return bool(np.all(ba[0] - marge <= bb[1]) and np.all(bb[0] - marge <= ba[1]))


def controle_interferences(pieces: dict[str, Piece], reg: dict) -> dict[str, Any]:
    ids = list(pieces)
    boites = {i: boite_englobante(pieces[i].final) for i in ids}
    voulues, collisions, ecarts = [], [], []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if not _chevauchent(boites[a], boites[b]):
                continue
            v = volume(pieces[a].final ^ pieces[b].final)
            cle = tuple(sorted((a, b)))
            attendu = reg.get(cle)
            if attendu:
                va = attendu["volume_attendu_mm3"]
                item = {"pieces": list(cle), "volume_mm3": round(v, 4), "attendu_mm3": round(va, 4),
                        "nature": attendu["nature"]}
                if abs(v - va) <= max(0.45 * va, 0.05):
                    voulues.append(item)
                else:
                    ecarts.append(item)
            elif v > TOL_VOLUME:
                collisions.append({"pieces": list(cle), "volume_mm3": round(v, 4)})
    return {"ok": not collisions and not ecarts, "collisions": collisions, "voulues": voulues,
            "ecarts_au_registre": ecarts, "tolerance_mm3": TOL_VOLUME}


# --------------------------------------------------------------------------- quincaillerie

def controle_quincaillerie(pieces: dict[str, Piece]) -> dict[str, Any]:
    articles, ecarts = [], []
    for p in pieces.values():
        if not p.article or p.origine == "procede":
            continue
        e = normes.verifier_quincaillerie(p.article)
        articles.append(p.article["designation"])
        if e:
            ecarts.append({"piece": p.id, "designation": p.article["designation"], "ecarts": e})
    return {"ok": not ecarts, "articles": len(articles), "ecarts": ecarts}


# --------------------------------------------------------------------------- ligaments

def controle_ligaments(pieces: dict[str, Piece], resultats) -> dict[str, Any]:
    from application.engineering_mates import cyl_entre, ligament_min
    defauts, essais = [], 0
    for r in resultats:
        for t in r.trous:
            p = pieces.get(t["piece"])
            if p is None or p.est_quincaillerie or t.get("noeud") or p.origine == "achete":
                continue                          # les trous d'un composant acheté sont ceux de son fabricant
            axe = np.asarray(t["axe"], dtype=float)
            c = np.asarray(t["centre"], dtype=float)
            de, a = float(t.get("de", 0.0)), float(t.get("a", 0.0))
            if not t.get("traversant") and not t.get("noeud") and not t.get("debouchant"):
                # fond d'un trou borgne : il doit rester de la matière au-delà (un logement ne perce pas la pièce)
                fond = c + axe * (a + 0.2)
                essais += 1
                if not bool(vers_trimesh(p.final).contains([fond])[0]):
                    defauts.append({"piece": p.id, "liaison": t["liaison"], "defaut": "trou borgne débouchant",
                                    "profondeur_mm": round(a, 2)})
            if t.get("traversant") or a - de < 0.6 or t.get("bossage"):
                continue
            rayon = float(t["rayon"])
            e = 0.5 * ligament_min(p, 2 * rayon)
            p0, p1 = c + axe * (de + 0.3), c + axe * (a - 0.3)
            anneau = cyl_entre(p0, p1, rayon + e) - cyl_entre(p0 - axe, p1 + axe, rayon + 0.02)
            plein = volume(anneau)
            if plein <= 0:
                continue
            essais += 1
            # matière de la pièce avant usinage de ce trou : solide final + son propre trou
            present = volume(anneau ^ (p.final + cyl_entre(p0, p1, rayon + 0.02)))
            if present < 0.9 * plein:
                defauts.append({"piece": p.id, "liaison": t["liaison"], "rayon_mm": round(rayon, 2),
                                "ligament_exige_mm": round(e, 2), "matiere_presente": round(present / plein, 3)})
    return {"ok": not defauts, "trous_controles": essais, "defauts": defauts}


# --------------------------------------------------------------------------- corps rigides et cinématique

def corps_rigides(pieces: dict[str, Piece], resultats) -> dict[str, Any]:
    parent = {p: p for p in pieces}

    def trouver(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def unir(a, b):
        ra, rb = trouver(a), trouver(b)
        if ra != rb:
            parent[rb] = ra

    charnieres = [r for r in resultats if r.cinematique]
    differes = []
    for r in resultats:
        if r.cinematique or r.type in TYPES_VERROU:
            continue
        if r.type == "clip":
            differes.append(r)
            continue
        for x, y in zip(r.entre, r.entre[1:]):
            unir(x, y)
    for r in differes:
        a, b = r.entre
        lie = any({trouver(c.cinematique["fixe"]), trouver(c.cinematique["mobile"])} == {trouver(a), trouver(b)} for c in charnieres)
        if not lie:
            unir(a, b)
    for p in pieces.values():
        if p.est_quincaillerie and p.hote in pieces:
            unir(p.hote, p.id)
    corps: dict[str, list[str]] = {}
    for p in pieces:
        corps.setdefault(trouver(p), []).append(p)
    articulations = []
    for c in charnieres:
        cf, cm = trouver(c.cinematique["fixe"]), trouver(c.cinematique["mobile"])
        if cf == cm:
            raise ErreurConception(f"{c.id} : la pièce articulée est aussi fixée rigidement à son support")
        articulations.append({**c.cinematique, "liaison": c.id, "corps_fixe": cf, "corps_mobile": cm})
    return {"corps": corps, "racine_de": {p: trouver(p) for p in pieces}, "articulations": articulations}


def pieces_flottantes(pieces: dict[str, Piece], resultats, racine: str) -> list[str]:
    voisins: dict[str, set[str]] = {p: set() for p in pieces}
    for r in resultats:
        for x in r.entre:
            for y in r.entre:
                if x != y:
                    voisins[x].add(y)
    for p in pieces.values():
        if p.est_quincaillerie and p.hote in pieces:
            voisins[p.id].add(p.hote)
            voisins[p.hote].add(p.id)
    vus, pile = {racine}, [racine]
    while pile:
        x = pile.pop()
        for y in voisins[x]:
            if y not in vus:
                vus.add(y)
                pile.append(y)
    return sorted(p for p in pieces if p not in vus)


def _ouvert(p: Piece):
    return p.pose_defaite if getattr(p, "pose_defaite", None) is not None else p.final


def balayage_charnieres(pieces: dict[str, Piece], cinematique: dict[str, Any], reg: dict, pas_deg: float = 2.0) -> list[dict[str, Any]]:
    sortie = []
    for art in cinematique["articulations"]:
        mobiles = set(cinematique["corps"][art["corps_mobile"]])
        # tout le sous-arbre porté par le corps mobile bouge avec lui
        obstacles = [p for p in pieces.values() if p.id not in mobiles]
        # un organe de fermeture pivotant (patte, levier, crochet de loquet) est balayé DÉFAIT : c'est la position
        # qu'il a quand on ouvre ; s'il gêne l'ouverture dans cette position, le balayage le voit
        mob = union([_ouvert(pieces[i]) for i in mobiles])
        fixe = union([_ouvert(p) for p in obstacles])
        axe, pivot = np.asarray(art["axe"]), np.asarray(art["pivot"])
        demande = float(art["amplitude_demandee_deg"])
        limite = min(180.0, demande + 5.0)
        libre, collision = 0.0, None
        theta = pas_deg
        reference = volume(mob ^ fixe)              # interférences voulues déjà présentes au repos
        while theta <= limite + 1e-9:
            M = rotation_axe(axe, math.radians(theta), pivot)
            v = volume(deplacer(mob, M) ^ fixe)
            if v > reference + max(0.05, TOL_VOLUME):
                collision = {"angle_deg": round(theta, 2), "volume_mm3": round(v - reference, 3)}
                break
            libre = theta
            theta += pas_deg
        retenue = min(demande, libre if collision else demande)
        if collision:
            retenue = max(0.0, min(demande, libre - 1.0))
        sortie.append({"liaison": art["liaison"], "amplitude_demandee_deg": demande, "amplitude_libre_deg": round(libre, 2),
                       "amplitude_retenue_deg": round(retenue, 2), "bornee_par_collision": collision is not None and retenue < demande,
                       "premiere_collision": collision})
        art["amplitude_retenue_deg"] = round(retenue, 2)
        art["bornee_par_collision"] = collision is not None and retenue < demande
    return sortie


# --------------------------------------------------------------------------- gamme de montage

def _etendue(solide, u: np.ndarray) -> tuple[float, float]:
    m = solide.to_mesh64()
    v = np.asarray(m.vert_properties, dtype=float)[:, :3] @ u
    return float(v.min()), float(v.max())


def _trajet_libre(groupe, obstacles, autorise: dict[str, float], u: np.ndarray, elastiques_contre: set[str],
                  noms_obstacles: list[str], course: float | None = None, tout=None,
                  etendue_tout=None) -> tuple[bool, dict[str, Any]]:
    """Le groupe part de +D·u et rejoint sa place ; échantillonnage plus fin que les épaisseurs.

    Une pièce de structure vient de l'extérieur de tout ce qui est déjà posé ; un petit article
    (vis, tourillon, aimant) est amené à la main dans l'espace libre : sa course est sa propre
    longueur selon l'axe, plus 2 mm.
    """
    if not obstacles:
        return True, {"distance_mm": 0.0, "echantillons": 0}
    tout = union(obstacles) if tout is None else tout
    gmin, gmax = _etendue(groupe["solide"], u)
    omin, omax = etendue_tout(u) if etendue_tout is not None else _etendue(tout, u)
    D = course if course is not None else max(2.0, omax - gmin + 2.0)
    epaisseur = max(0.6, min(gmax - gmin, 6.0))
    pas = max(0.3, min(2.0, 0.45 * epaisseur))
    n = int(math.ceil(D / pas))
    if n > 600:
        pas = D / 600.0
        n = 600
    for k in range(n, 0, -1):
        dist = k * pas
        M = translation(u * dist)
        v = volume(deplacer(groupe["solide"], M) ^ tout)
        if v <= TOL_VOLUME:
            continue
        # détail par obstacle : serrage voulu ou bec de clip toléré
        for nom, obs in zip(noms_obstacles, obstacles):
            solide = groupe["solide_sans_becs"] if nom in elastiques_contre else groupe["solide"]
            vv = volume(deplacer(solide, M) ^ obs)
            if vv <= TOL_VOLUME:
                continue
            if vv > autorise.get(nom, 0.0) * 1.35 + 0.05:
                return False, {"bloque_par": nom, "a_mm": round(dist, 2), "volume_mm3": round(vv, 3)}
    return True, {"distance_mm": round(D, 2), "pas_mm": round(pas, 3), "echantillons": n}


NORMES_PREMONTEES = ("aimant N42", "insert à chaud", "pièce rapportée")
NORMES_VIS = ("ISO 4762", "ISO 10642", "ISO 7380", "ISO 4017", "DIN 7997")
NORMES_SOUPLES = ("sangle auto-agrippante",)      # se posent ouvertes et se referment : aucun trajet rectiligne
# s'ouvrent à la pince pour passer sur l'arbre et se referment dans leur gorge : le trajet se vérifie anneau OUVERT,
# c'est-à-dire à l'alésage du diamètre de l'arbre (la gorge ne se traverse pas à l'état libre)
NORMES_EXPANSIBLES = ("DIN 471",)


RAISONS_SOUS_ENSEMBLE = ("trajet d'insertion bloqué", "outil sans accès")


def _est_habillage(pieces: dict[str, Piece], pid: str) -> bool:
    p = pieces.get(pid)
    return bool(p is not None and (p.parametres or {}).get("habillage"))


def gamme_de_montage(pieces: dict[str, Piece], resultats, racine: str, reg: dict, budget: int = 400,
                     poses_gravite: frozenset[str] | set[str] = frozenset()) -> dict[str, Any]:
    """Ordre de montage réalisable ; recourt aux sous-ensembles quand une fixation est inaccessible une fois en place.

    Un atelier visse le moteur sur son support AVANT de coller le support sur le bras : si la tête d'une fixation
    est barrée par une pièce posée plus tôt (trajet ou outil), les pièces de sa liaison sont prémontées à l'établi
    (avec leurs fixations internes, outil contrôlé sans les autres pièces), puis le sous-ensemble entier rejoint sa
    place par une translation libre. La gamme gardée est celle qui laisse le moins de blocages.
    """
    gamme = _gamme(pieces, resultats, racine, reg, budget, [], poses_gravite)
    if gamme["ok"]:
        return gamme
    par_liaison = {r.id: r for r in resultats}
    groupes: list[set[str]] = []
    for b in gamme["blocages"]:
        q = pieces.get(b.get("piece") or "")
        if q is None or not q.est_quincaillerie or b["raison"] not in RAISONS_SOUS_ENSEMBLE:
            continue
        r = par_liaison.get(q.liaison or "")
        if r is None:
            continue
        membres = {x for x in r.entre if x in pieces and not pieces[x].est_quincaillerie and x != racine}
        if len(membres) < 2:
            continue
        for g in [g for g in groupes if g & membres]:
            membres |= g
            groupes.remove(g)
        groupes.append(membres)
    if not groupes:
        return gamme
    autre = _gamme(pieces, resultats, racine, reg, budget, [frozenset(g) for g in groupes], poses_gravite)
    if len(autre["blocages"]) <= len(gamme["blocages"]):
        return autre
    return gamme


def _gamme(pieces: dict[str, Piece], resultats, racine: str, reg: dict, budget: int,
           sous_ensembles: list[frozenset], poses_gravite: frozenset[str] | set[str] = frozenset()) -> dict[str, Any]:
    """Ordre de montage réalisable, trouvé par recherche avec retour arrière.

    Après chaque pièce de structure, la quincaillerie dont toutes les pièces sont posées est mise en
    place (dans l'ordre de son groupe : rondelle, vis, rondelle, écrou). Les aimants et inserts se
    prémontent dans leur pièce avant elle ; un tourillon entre dans la première pièce posée de sa
    liaison, du côté de la seconde.
    """
    from application.engineering_assembly import interface_principale
    structure = [p for p in pieces.values() if not p.est_quincaillerie]
    quinc = [p for p in pieces.values() if p.est_quincaillerie]
    par_liaison = {r.id: r for r in resultats}
    voisins: dict[str, list] = {p.id: [] for p in structure}
    for r in resultats:
        for x in r.entre:
            for y in r.entre:
                if x != y and x in voisins and y in voisins:
                    voisins[x].append((y, r))
    # objet porté posé par gravité (aucune liaison) : il se monte en s'appuyant sur les pièces qu'il touche
    if poses_gravite:
        from types import SimpleNamespace
        for pid in poses_gravite:
            if pid not in voisins or voisins[pid]:
                continue
            for q in structure:
                if q.id == pid:
                    continue
                itf = interface_principale(pieces[q.id], pieces[pid], solide_a=pieces[q.id].final, solide_b=pieces[pid].final)
                if itf is not None and itf.ecart <= 1e-3:
                    appui = SimpleNamespace(id=f"appui_{pid}_{q.id}", type="appui", entre=[q.id, pid], contraintes=[],
                                            elastiques=[])
                    voisins[pid].append((q.id, appui))
                    voisins[q.id].append((pid, appui))
    contraintes: dict[str, list] = {}
    for r in resultats:
        for c in r.contraintes:
            contraintes.setdefault(c["piece"], []).append(c)
    elastiques: dict[str, list] = {}
    for r in resultats:
        for e in r.elastiques:
            elastiques.setdefault(e["piece"], []).append(e)
    centre_base = boite_englobante(pieces[racine].final).mean(axis=0)
    premonte = {q.id for q in quinc if (q.article or {}).get("norme") in NORMES_PREMONTEES}
    # goupilles et tourillons d'un emmanchement : ils entrent dans la première pièce posée, vers l'autre. Une rondelle
    # rattachée à un emmanchement (rondelle d'appui d'un arbre emmanché) n'est pas une cheville : elle s'enfile.
    chevilles = {q.id for q in quinc if q.liaison in par_liaison and par_liaison[q.liaison].type == "emmanchement"
                 and (q.article or {}).get("norme") != "ISO 7089"}
    cache_trajets: dict[tuple, tuple] = {}
    # union des pièces posées et son étendue par direction : calculées une fois par ensemble de pièces posées (la
    # recherche teste de nombreux trajets contre le même ensemble)
    cache_unions: dict[tuple, Any] = {}
    cache_etendues: dict[tuple, tuple[float, float]] = {}

    def union_posee(ids):
        cle = tuple(sorted(ids))
        if cle not in cache_unions:
            cache_unions[cle] = union([pieces[i].final for i in ids])
        return cle, cache_unions[cle]

    def etendue_posee(cle, u):
        k = cle + (tuple(np.round(u, 6)),)
        if k not in cache_etendues:
            cache_etendues[k] = _etendue(cache_unions[cle], u)
        return cache_etendues[k]
    cache_contacts: dict[tuple, Any] = {}
    compteur = {"essais": 0}

    def contact(y: str, pid: str):
        """Interface de contact entre deux pièces telles que construites (bossages et nœuds compris)."""
        cle = (y, pid)
        if cle not in cache_contacts:
            itf = interface_principale(pieces[y], pieces[pid], solide_a=pieces[y].final, solide_b=pieces[pid].final)
            cache_contacts[cle] = itf if itf is not None and itf.ecart <= 1e-3 else None
        return cache_contacts[cle]

    def solide_groupe(ids):
        s = union([pieces[i].final for i in ids])
        becs = [e["solide"] for i in ids for e in elastiques.get(i, [])]
        return {"solide": s, "solide_sans_becs": s - union(becs) if becs else s}

    def autorises(ids):
        a: dict[str, float] = {}
        for (x, y), e in reg.items():
            if x in ids:
                a[y] = a.get(y, 0.0) + e["volume_attendu_mm3"]
            if y in ids:
                a[x] = a.get(x, 0.0) + e["volume_attendu_mm3"]
        return a

    def essayer(poses, ids, directions, court=False, solides=None):
        obstacles_ids = [i for i in poses if i not in ids]
        cle_base = (tuple(sorted(ids)), tuple(sorted(obstacles_ids)), bool(solides))
        g = None
        dernier = None
        for u in directions:
            cle = cle_base + (tuple(np.round(u, 6)),)
            if cle not in cache_trajets:
                compteur["essais"] += 1
                if g is None:
                    g = solide_groupe(ids)
                    if solides:                      # forme que prend la pièce pendant sa pose (anneau ouvert)
                        s_pose = union([solides.get(i, pieces[i].final) for i in ids])
                        g = {"solide": s_pose, "solide_sans_becs": s_pose}
                contre = {e["contre"] for i in ids for e in elastiques.get(i, [])}
                course = None
                if court:
                    lo, hi = _etendue(g["solide"], u)
                    course = hi - lo + 2.0
                cle_u, tout = union_posee(obstacles_ids) if obstacles_ids else (None, None)
                cache_trajets[cle] = _trajet_libre(g, [pieces[i].final for i in obstacles_ids], autorises(ids), u,
                                                   contre, obstacles_ids, course, tout=tout,
                                                   etendue_tout=(lambda v, c=cle_u: etendue_posee(c, v)) if cle_u else None)
            ok, info = cache_trajets[cle]
            if ok:
                return u, info
            dernier = info
        return None, dernier

    def poser_quincaillerie(etat):
        poses, etapes = etat["poses"], etat["etapes"]
        progres = True
        while progres:
            progres = False
            for q in quinc:
                if q.id in poses or q.id in premonte:
                    continue
                r = par_liaison.get(q.liaison)
                if r is None:
                    continue
                art = q.article or {}
                if any((o.article or {}).get("groupe") == art.get("groupe") and (o.article or {}).get("rang", 0) < art.get("rang", 0)
                       and o.id not in poses for o in quinc):
                    continue
                if q.id in chevilles:
                    deja = [x for x in r.entre if x in poses]
                    if len(deja) != 1:
                        continue
                    autre = [x for x in r.entre if x != deja[0]][0]
                    centre_q = np.mean(boite_englobante(q.final), axis=0)
                    sens = np.asarray(pieces[autre].centre) - centre_q
                    u = np.asarray(q.approche) * (1 if float(np.dot(q.approche, sens)) >= 0 else -1)
                    dirs = [u]
                elif not all(x in poses for x in r.entre):
                    continue
                elif art.get("norme") in NORMES_SOUPLES:
                    poses.append(q.id)
                    etat["approches"][q.id] = np.asarray(q.approche, dtype=float).tolist()
                    etat["support"][q.id] = q.hote
                    etapes.append({"pieces": [q.id], "type": "fixation", "approche": etat["approches"][q.id], "liaison": r.id,
                                   "texte": f"Enfiler la {art.get('designation')} dans ses fentes et la refermer en tension."})
                    progres = True
                    continue
                elif art.get("norme") in NORMES_EXPANSIBLES:
                    hote = pieces.get(q.hote)
                    ouvert = q.final
                    if hote is not None and hote.forme == "cylindre":
                        from application.engineering_assembly import _axe_tige, cylindre
                        a_h, k_h = _axe_tige(hote)
                        ouvert = q.final - cylindre(float(hote.dims[0]) / 2.0 + 0.01, float(hote.taille_locale()[k_h]) + 2.0,
                                                    a_h, hote.centre)
                    u = np.asarray(q.approche, dtype=float)
                    u_ok, info = essayer(poses, [q.id], [u], court=True, solides={q.id: ouvert})
                    if u_ok is None:
                        etat["blocages"].append({"piece": q.id, "raison": "trajet d'insertion bloqué (anneau ouvert)", **(info or {})})
                        u_ok = u
                    poses.append(q.id)
                    etat["approches"][q.id] = u_ok.tolist()
                    etat["support"][q.id] = q.hote
                    etapes.append({"pieces": [q.id], "type": "fixation", "approche": u_ok.tolist(), "liaison": r.id, "trajet": info,
                                   "texte": f"Ouvrir à la pince l'{art.get('designation')} et la refermer dans sa gorge."})
                    progres = True
                    continue
                elif r.type == "soudure":
                    poses.append(q.id)
                    etat["approches"][q.id] = [0.0, 0.0, 0.0]
                    etat["support"][q.id] = q.hote
                    etapes.append({"pieces": [q.id], "type": "soudure", "texte": f"Souder : {art.get('designation')}.",
                                   "approche": None, "liaison": r.id})
                    progres = True
                    continue
                else:
                    u = np.asarray(q.approche, dtype=float)
                    dirs = [u, -u] if r.type == "charniere" else [u]
                u_ok, info = essayer(poses, [q.id], dirs, court=True)
                if u_ok is None:
                    etat["blocages"].append({"piece": q.id, "raison": "trajet d'insertion bloqué", **(info or {})})
                    u_ok = dirs[0]
                acces = None
                if art.get("norme") in NORMES_VIS:
                    acces = acces_outil(q, [pieces[i].final for i in poses], u_ok,
                                        tout=union_posee(poses)[1] if poses else None)
                    if not acces["ok"]:
                        etat["blocages"].append({"piece": q.id, "raison": "outil sans accès", **acces})
                poses.append(q.id)
                etat["approches"][q.id] = u_ok.tolist()
                etat["support"][q.id] = q.hote if q.hote in poses else r.entre[0]
                etapes.append({"pieces": [q.id], "type": "fixation", "texte": f"Mettre en place : {art.get('designation') or q.nom}.",
                               "approche": u_ok.tolist(), "trajet": info, "acces_outil": acces, "liaison": r.id})
                progres = True

    def directions(pid, poses):
        exact, glisse, demi = [], [], []
        for c in contraintes.get(pid, []):
            if c["par_rapport_a"] not in poses:
                continue
            if c.get("approche") is not None:
                exact.append(np.asarray(c["approche"], dtype=float))
            if c.get("glissement") is not None:
                s_ = np.asarray(c["glissement"], dtype=float)
                glisse.append([s_, -s_])
        for y, r in voisins[pid]:
            if y in poses:
                itf = contact(y, pid)
                if itf is not None:
                    demi.append(itf.normale)
        if exact:
            u = exact[0]
            if any(float(e @ u) < 0.999 for e in exact[1:]):
                return []                        # deux emmanchements dans des sens contraires : impasse
            dirs = [u]
        elif glisse:
            dirs = glisse[0]
        else:
            # normales de contact, axes propres de la pièce (un bras à 45° glisse le long de sa longueur), axes du monde
            from application.engineering_assembly import rotation_z
            Rp = rotation_z(pieces[pid].orientation_deg)[:3, :3]
            dirs = list(demi) + [Rp[:, i] * sg for i in (0, 1) for sg in (1, -1)] + \
                [np.eye(3)[i] * sg for i in (2, 0, 1) for sg in (1, -1)]
        uniques = []
        for d in dirs:
            if not any(float(d @ e) > 0.999 for e in uniques):
                uniques.append(d)
        # d'abord la direction qui éloigne la pièce de la pièce de base : geste naturel (on apporte la pièce de
        # l'extérieur de ce qui est monté) et vue éclatée lisible ; un bras rayonnant glisse le long de lui-même
        dehors = np.asarray(pieces[pid].centre, dtype=float) - centre_base
        if np.linalg.norm(dehors) > 1e-6:
            dehors = dehors / np.linalg.norm(dehors)
            uniques.sort(key=lambda d: -float(d @ dehors))
        return [d for d in uniques if all(float(d @ h) >= -1e-6 for h in demi)]

    def copie(etat):
        return {"poses": list(etat["poses"]), "etapes": list(etat["etapes"]), "approches": dict(etat["approches"]),
                "support": dict(etat["support"]), "blocages": list(etat["blocages"]), "restant": set(etat["restant"])}

    groupe_de = {m: g for g in sous_ensembles for m in g}

    def monter_sous_ensemble(etat, groupe, liens, echecs):
        """Prémontage à l'établi (seules les pièces du groupe font obstacle), puis le groupe entier rejoint sa place."""
        ordre_banc = sorted(groupe, key=lambda m: (-volume(pieces[m].final), m))
        assise = ordre_banc[0]
        banc = {"poses": [assise] + [q.id for q in quinc if q.id in premonte and q.hote == assise],
                "approches": {assise: [0.0, 0.0, 0.0]}, "support": {}, "blocages": [], "restant": set(),
                "etapes": []}
        for qid in banc["poses"][1:]:
            banc["approches"][qid] = np.asarray(pieces[qid].approche).tolist()
            banc["support"][qid] = assise
        a_poser = [m for m in ordre_banc[1:]]
        while a_poser:
            avance = False
            for m in list(a_poser):
                appuis = [y for (y, _) in voisins[m] if y in banc["poses"] and contact(y, m) is not None]
                if not appuis:
                    continue
                dirs = directions(m, banc["poses"])
                ids = [m] + [q.id for q in quinc if q.id in premonte and q.hote == m]
                u, info = essayer(banc["poses"], ids, dirs) if dirs else (None, None)
                if u is None:
                    echecs.append({"piece": m, "raison": "sous-ensemble : pièce impossible à prémonter", **(info or {})})
                    return None
                principal = max(appuis, key=lambda y: volume(pieces[y].final))
                banc["poses"].extend(ids)
                for i in ids:
                    banc["approches"][i] = u.tolist()
                    banc["support"][i] = principal if i == m else m
                types = sorted({r.type for (y, r) in voisins[m] if y in banc["poses"]})
                banc["etapes"].append({"pieces": [m], "type": "piece", "approche": u.tolist(), "trajet": info,
                                       "sous_ensemble": True,
                                       "texte": f"À l'établi, monter {pieces[m].nom} sur {pieces[principal].nom} ({', '.join(types)})."})
                a_poser.remove(m)
                avance = True
            if not avance:
                echecs.append({"pieces": sorted(a_poser), "raison": "sous-ensemble sans appui interne"})
                return None
        poser_quincaillerie(banc)
        if banc["blocages"]:
            echecs.append({"pieces": sorted(groupe), "raison": "sous-ensemble : fixation interne bloquée",
                           "blocages": banc["blocages"]})
            return None
        dirs, vus_d = [], []
        for m in sorted(groupe):
            if any(y in etat["poses"] and contact(y, m) is not None for (y, _) in voisins[m]):
                for d in directions(m, etat["poses"]):
                    if not any(float(d @ e) > 0.999 for e in vus_d):
                        vus_d.append(d)
                        dirs.append(d)
        ids = list(banc["poses"])
        u, info = essayer(etat["poses"], ids, dirs) if dirs else (None, None)
        if u is None:
            echecs.append({"pieces": sorted(groupe), "raison": "sous-ensemble : aucune translation libre vers sa place",
                           **(info or {})})
            return None
        suite = copie(etat)
        noms = ", ".join(pieces[m].nom for m in ordre_banc)
        suite["etapes"].append({"pieces": [], "type": "sous_ensemble", "approche": None, "sous_ensemble": True,
                                "texte": f"Prémonter à l'établi le sous-ensemble : {noms} (fixations accessibles avant pose)."})
        for e in banc["etapes"]:
            suite["etapes"].append(dict(e, sous_ensemble=True,
                                        texte=e["texte"] if e["texte"].startswith("À l'établi") else
                                        "À l'établi, " + e["texte"][:1].lower() + e["texte"][1:]))
        appuis = [y for (y, r) in liens if y in etat["poses"]]
        principal = max(appuis, key=lambda y: volume(pieces[y].final))
        types = sorted({r.type for (_, r) in liens})
        suite["etapes"].append({"pieces": [assise], "type": "piece", "approche": u.tolist(), "trajet": info,
                                "texte": f"Monter le sous-ensemble ({noms}) sur {pieces[principal].nom} ({', '.join(types)})."})
        suite["poses"].extend(ids)
        for i in ids:
            suite["approches"][i] = banc["approches"].get(i, u.tolist())
            suite["support"][i] = banc["support"].get(i, assise)
        # le groupe arrive d'un bloc : son assise s'écarte selon la direction du groupe, au-delà de la pièce qui le porte
        suite["approches"][assise] = u.tolist()
        suite["support"][assise] = principal
        for m in groupe:
            suite["restant"].discard(m)
        poser_quincaillerie(suite)
        return suite

    meilleur = {"etat": None}

    def recherche(etat):
        if meilleur["etat"] is None or len(etat["poses"]) > len(meilleur["etat"]["poses"]):
            meilleur["etat"] = etat
        if not etat["restant"]:
            return etat
        if compteur["essais"] > budget:
            return None
        candidats = []
        vus_groupes = set()
        for pid in etat["restant"]:
            groupe = groupe_de.get(pid)
            if groupe is not None and groupe <= etat["restant"]:
                if groupe in vus_groupes:
                    continue
                vus_groupes.add(groupe)
                liens = [(y, r) for m in groupe for (y, r) in voisins[m] if y in etat["poses"] and contact(y, m) is not None]
                if liens:
                    bas = min(float(boite_englobante(pieces[m].final)[0][2]) for m in groupe)
                    candidats.append((round(bas, 0), -len(liens), -sum(volume(pieces[m].final) for m in groupe),
                                      "~" + "+".join(sorted(groupe)), groupe, liens))
                continue
            liens = [(y, r) for (y, r) in voisins[pid] if y in etat["poses"]]
            # une pièce se monte en s'appuyant sur une pièce déjà posée : jamais « en l'air »
            if liens and any(contact(y, pid) is not None for y in {y for y, _ in liens}):
                candidats.append((round(float(boite_englobante(pieces[pid].final)[0][2]), 0), -len(liens),
                                  -volume(pieces[pid].final), pid, None, liens))
        # un carénage (engineering_style.habiller) se pose en dernier : il couvre des fixations qu'il faut serrer avant ;
        # sinon de bas en haut (on pose sur ce qui est déjà en place), puis la plus liée, puis la plus grosse
        candidats.sort(key=lambda c: (_est_habillage(pieces, c[3]),) + tuple(c[:4]))
        echecs = []
        for _, _, _, pid, groupe, liens in candidats:
            if groupe is not None:
                suite = monter_sous_ensemble(etat, groupe, liens, echecs)
                if suite is None:
                    continue
                fin = recherche(suite)
                if fin is not None:
                    return fin
                continue
            dirs = directions(pid, etat["poses"])
            if not dirs:
                echecs.append({"piece": pid, "raison": "emmanchements dans des sens contraires"})
                continue
            ids = [pid] + [q.id for q in quinc if q.id in premonte and q.hote == pid]
            u, info = essayer(etat["poses"], ids, dirs)
            if u is None:
                echecs.append({"piece": pid, "raison": "aucune translation libre", "directions_essayees": len(dirs), **(info or {})})
                continue
            suite = copie(etat)
            for qid in ids[1:]:
                suite["etapes"].append({"pieces": [qid], "type": "premontage", "approche": np.asarray(pieces[qid].approche).tolist(),
                                        "texte": f"Prémonter dans {pieces[pid].nom} : {pieces[qid].article['designation']}.",
                                        "liaison": pieces[qid].liaison})
            suite["poses"].extend(ids)
            for i in ids:
                suite["approches"][i] = u.tolist()
            appuis = [y for y, _ in liens if contact(y, pid) is not None]
            principal = max(appuis, key=lambda y: volume(pieces[y].final))
            suite["support"][pid] = principal
            for qid in ids[1:]:
                suite["support"][qid] = pid
            types = sorted({r.type for _, r in liens})
            suite["etapes"].append({"pieces": [pid], "type": "piece", "approche": u.tolist(), "trajet": info,
                                    "texte": f"Monter {pieces[pid].nom} sur {pieces[principal].nom} ({', '.join(types)})."})
            suite["restant"].discard(pid)
            poser_quincaillerie(suite)
            fin = recherche(suite)
            if fin is not None:
                return fin
        etat["echecs"] = echecs
        return None

    depart = {"poses": [racine], "approches": {racine: [0.0, 0.0, 0.0]}, "support": {}, "blocages": [],
              "restant": {p.id for p in structure} - {racine},
              "etapes": [{"pieces": [racine], "type": "base", "texte": f"Poser {pieces[racine].nom} (pièce de base).", "approche": None}]}
    for q in quinc:
        if q.id in premonte and q.hote == racine:
            depart["poses"].append(q.id)
            depart["approches"][q.id] = np.asarray(q.approche).tolist()
            depart["support"][q.id] = racine
            depart["etapes"].append({"pieces": [q.id], "type": "premontage", "approche": depart["approches"][q.id],
                                     "texte": f"Prémonter dans {pieces[racine].nom} : {q.article['designation']}.", "liaison": q.liaison})
    poser_quincaillerie(depart)
    fin = recherche(depart)
    etat = fin if fin is not None else meilleur["etat"]
    blocages = list(etat["blocages"])
    if fin is None:
        blocages.append({"pieces": sorted(etat["restant"]), "raison": "montage bloqué : aucune pièce restante ne peut rejoindre sa place",
                         "essais": etat.get("echecs", []), "recherche": compteur["essais"]})
    for q in quinc:
        if q.id not in etat["poses"]:
            blocages.append({"piece": q.id, "raison": "fixation jamais posée (ses pièces ne sont pas toutes montées)"})
    for i, e in enumerate(etat["etapes"]):
        e["numero"] = i + 1
    # un article prémonté sort de son logement selon son propre axe dans la vue éclatée
    propres = {q.id: np.asarray(q.approche, dtype=float).tolist() for q in quinc if q.id in premonte}
    return {"ok": not blocages, "ordre": etat["poses"], "etapes": etat["etapes"], "blocages": blocages,
            "support": etat["support"], "approches": etat["approches"], "approches_propres": propres,
            "trajets_calcules": compteur["essais"]}


def acces_outil(q: Piece, obstacles, u: np.ndarray, tout=None) -> dict[str, Any]:
    """Rayons depuis la tête vers l'extérieur : la clé ou le tournevis doit passer sur 40 mm."""
    b = boite_englobante(q.final)
    centre = b.mean(axis=0)
    gmin, gmax = _etendue(q.final, u)
    depart = centre + u * (gmax - float(centre @ u) + 0.05)
    longueur = 40.0
    if not obstacles:
        return {"ok": True, "longueur_mm": longueur}
    tout = union(obstacles) if tout is None else tout
    hits = tout.ray_cast(tuple(map(float, depart)), tuple(map(float, depart + u * longueur)))
    if hits:
        return {"ok": False, "obstacle_a_mm": round(float(hits[0].distance) * longueur, 2), "longueur_mm": longueur}
    return {"ok": True, "longueur_mm": longueur}


# --------------------------------------------------------------------------- vue éclatée

def vecteurs_eclates(pieces: dict[str, Piece], gamme: dict[str, Any]) -> dict[str, np.ndarray]:
    """Vue éclatée : chaque pièce s'écarte selon sa direction de montage, au-delà de la pièce qui la
    porte, et assez loin pour que sa boîte ne recouvre aucune pièce déjà écartée (lisibilité)."""
    tout = np.array([boite_englobante(p.final) for p in pieces.values()])
    diag = float(np.linalg.norm(tout[:, 1].max(axis=0) - tout[:, 0].min(axis=0)))
    marge = 0.02 * diag
    ecarts: dict[str, np.ndarray] = {}
    boites: dict[str, np.ndarray] = {}

    def recouvre(b: np.ndarray, autre: np.ndarray) -> bool:
        return bool(np.all(b[0] < autre[1] + marge) and np.all(autre[0] < b[1] + marge))

    # le support d'abord : un article prémonté apparaît avant son hôte dans la gamme mais s'écarte AVEC lui
    ordre, places = [], set()
    restants = list(gamme["ordre"])
    while restants:
        avance = False
        for pid in list(restants):
            sup = gamme["support"].get(pid)
            if sup is None or sup in places or sup not in restants:
                ordre.append(pid)
                places.add(pid)
                restants.remove(pid)
                avance = True
        if not avance:
            ordre.extend(restants)
            break
    for pid in ordre:
        p = pieces[pid]
        propre = (gamme.get("approches_propres") or {}).get(pid)
        u = np.asarray(propre if propre is not None else (gamme["approches"].get(pid) or [0, 0, 0]), dtype=float)
        support = gamme["support"].get(pid)
        base = ecarts.get(support, np.zeros(3))
        b0 = boite_englobante(p.final)
        if not np.any(u):
            ecarts[pid] = base.copy()
            boites[pid] = b0 + base
            continue
        lo, hi = _etendue(p.final, u)
        dist = (hi - lo) * (0.9 if p.est_quincaillerie else 0.5) + (0.06 if p.est_quincaillerie else 0.18) * diag
        voisins = [q for q in boites if q != support and q != p.hote and
                   (not p.est_quincaillerie or pieces[q].est_quincaillerie or q not in (p.hote, support))]
        for _ in range(80):
            e = base + u * dist
            b = b0 + e
            if not any(recouvre(b, boites[q]) for q in voisins if not (p.est_quincaillerie and q == p.hote)):
                break
            dist += 0.05 * diag
        ecarts[pid] = e
        boites[pid] = b
    for pid in pieces:
        ecarts.setdefault(pid, np.zeros(3))
    return ecarts


# --------------------------------------------------------------------------- masse et stabilité

def masse_piece(p: Piece) -> float:
    """Masse d'une pièce (g). Pièce fabriquée : volume × masse volumique de sa matière. Composant acheté : sa masse de
    fiche quand la conception la donne (`parametres.masse_g`), sinon la masse volumique apparente de l'enveloppe de sa
    catégorie mesurée sur le catalogue (un moteur ou une batterie ne sont pas des blocs d'acier plein)."""
    par = p.parametres or {}
    if p.origine == "achete":
        if par.get("masse_g"):
            return float(par["masse_g"])
        from application.engineering_catalogue import densite_enveloppe
        d = densite_enveloppe(p.categorie)
        if d:
            return volume(p.final) * d * 1e-3
    return volume(p.final) * normes.MATIERES[p.matiere]["densite"] * 1e-3


def masse_et_stabilite(pieces: dict[str, Piece], masses_g: dict[str, float] | None = None,
                       mobiles: set[str] | frozenset = frozenset()) -> dict[str, Any]:
    """Masse, centre de gravité et marge de stabilité au repos. `masses_g` : masses retenues par la validation physique
    (engineering_physique, qui ajoute les masses déclarées et les hélices) ; sinon `masse_piece`. Les pièces `mobiles`
    (portées par un pivot, une glissière) comptent dans la masse mais ne sont pas des appuis : une poulie qui dépasse
    sous le socle tourne, l'objet ne repose pas sur elle."""
    from shapely.geometry import MultiPoint, Point
    masses, centres = [], []
    for p in pieces.values():
        m = masses_g[p.id] if masses_g and p.id in masses_g else masse_piece(p)
        mesh = vers_trimesh(p.final)
        masses.append(m)
        centres.append(np.asarray(mesh.center_mass if mesh.is_volume else mesh.bounds.mean(axis=0)))
    total = float(sum(masses))
    cg = np.sum([c * m for c, m in zip(centres, masses)], axis=0) / max(total, 1e-9)
    porteuses = [p for p in pieces.values() if p.id not in mobiles] or list(pieces.values())
    zmin = min(boite_englobante(p.final)[0][2] for p in porteuses)
    appuis = []
    for p in porteuses:
        mesh = vers_trimesh(p.final)
        bas = mesh.vertices[mesh.vertices[:, 2] <= zmin + 0.3]
        appuis.extend(bas[:, :2].tolist())
    polygone = MultiPoint(appuis).convex_hull if len(appuis) >= 3 else None
    marge = None
    if polygone is not None and polygone.area > 0:
        q = Point(float(cg[0]), float(cg[1]))
        marge = polygone.exterior.distance(q) * (1 if polygone.contains(q) else -1)
    return {"masse_totale_g": round(total, 1), "centre_gravite_mm": [round(float(x), 2) for x in cg],
            "stable_au_repos": marge is not None and marge > 0, "marge_stabilite_mm": None if marge is None else round(marge, 2),
            "masses_g": {p.id: round(m, 2) for p, m in zip(pieces.values(), masses)}}


# --------------------------------------------------------------------------- volumes balayés

def controle_volumes_balayes(pieces: dict[str, Piece], resultats) -> dict[str, Any]:
    """Une pièce tournante (hélice) réserve son volume balayé élargi du jeu radial : aucune autre pièce ni aucun autre
    volume balayé n'y entre, hors les pièces et articles de ses propres liaisons (moteur porteur, écrou d'arbre)."""
    import copy as _copy
    from application.engineering_assembly import conflits_de_rotors, solide_de_forme, _chevauchent
    from application.engineering_composants import TOURNANTES, jeu_rotor
    paires = conflits_de_rotors(pieces)
    deja = {frozenset(c["pieces"]) for c in paires}
    touches = []
    for p in pieces.values():
        if p.est_quincaillerie or p.categorie not in TOURNANTES or p.forme not in ("cylindre", "tube"):
            continue
        jeu = jeu_rotor(p.dims[0])
        e = _copy.copy(p)
        e.dims = list(p.dims)
        e.dims[0] = float(p.dims[0]) + 2.0 * jeu
        balaye = solide_de_forme(e)
        liaisons = {r.id for r in resultats if p.id in r.entre}
        exempts = {x for r in resultats if r.id in liaisons for x in r.entre} | {
            q.id for q in pieces.values() if q.est_quincaillerie and q.liaison in liaisons}
        bp = boite_englobante(balaye)
        for q in pieces.values():
            if q.id == p.id or q.id in exempts or frozenset((p.id, q.id)) in deja or q.categorie in TOURNANTES:
                continue
            s = q.final if q.final is not None else q.solide
            if s is None or not _chevauchent(bp, boite_englobante(s)):
                continue
            v = volume(balaye ^ s)
            if v > TOL_VOLUME:
                touches.append({"piece": p.id, "gene": q.id, "volume_mm3": round(v, 2), "jeu_mm": round(jeu, 2)})
    return {"ok": not paires and not touches, "paires": paires, "obstacles": touches,
            "regle_jeu": "jeu radial = max(3 mm, R/10) — règle de conception (flexion, battement, tolérance)"}
