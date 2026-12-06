"""Dimensionnement physique des sous-systèmes d'un projet, par fonction technique.

Chaque fonction (voler sur rotors, rouler, translater une charge, articuler un bras, saisir, tourner, pomper) est
dimensionnée par ses lois physiques, sur TOUS les articles compatibles du catalogue (`engineering_catalogue`) : le choix
retenu est celui qui tient tous les critères chiffrés avec la plus petite masse ; chaque article écarté garde sa raison
chiffrée. Aucun cas n'est propre à un sujet : un robot, une trottinette ou un portique passent par les mêmes lois.

Chaque sous-système rend :
  composants    articles retenus (référence réelle, quantité, masse, enveloppe, trous, source)
  consommateurs charges électriques (tension admise, courant moyen et de crête, signaux de commande)
  calculs       grandeurs calculées, avec la formule et l'unité
  verifications critères chiffrés (valeur, seuil, ok)
  ecartes       articles écartés et pourquoi
  hypotheses    ce que la demande ne fixait pas et qui a été supposé
"""
from __future__ import annotations

import math
from typing import Any, Callable

from application import engineering_catalogue as cat

G = cat.G
RHO_AIR = 1.225


# --------------------------------------------------------------------------- outils communs

def _interp(x: float, xs: list[float], ys: list[float]) -> float:
    """Interpolation linéaire (extrapolation linéaire sur le premier ou le dernier segment)."""
    if len(xs) == 1:
        return ys[0]
    for i in range(1, len(xs)):
        if x <= xs[i] or i == len(xs) - 1:
            x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0) if x1 != x0 else y0
    return ys[-1]


def calcul(grandeur: str, valeur: float, unite: str, formule: str = "") -> dict[str, Any]:
    return {"grandeur": grandeur, "valeur": round(float(valeur), 4), "unite": unite, "formule": formule}


def verif(critere: str, valeur: float, seuil: float, sens: str = ">=", unite: str = "") -> dict[str, Any]:
    ok = valeur >= seuil - 1e-9 if sens == ">=" else valeur <= seuil + 1e-9
    return {"critere": critere, "valeur": round(float(valeur), 4), "seuil": round(float(seuil), 4), "sens": sens,
            "unite": unite, "ok": bool(ok)}


def composant(role: str, article: dict[str, Any], quantite: int = 1, categorie: str | None = None, **extra) -> dict[str, Any]:
    c = {"role": role, "ref": article["ref"], "quantite": int(quantite), "masse_g": float(article.get("masse_g") or 0.0),
         "enveloppe_mm": article.get("enveloppe_mm"), "trous": article.get("trous"), "categorie": categorie or article.get("categorie"),
         "source": article.get("source"), "verifie": bool(article.get("verifie"))}
    c.update(extra)
    return c


def consommateur(nom: str, quantite: int, tension_V: tuple[float, float], courant_moyen_A: float, courant_crete_A: float,
                 signaux: dict[str, int] | None = None, pilote: str | None = None, rail: str | None = None,
                 puissance_moyenne_W: float | None = None, puissance_crete_W: float | None = None,
                 tension_nominale_V: float | None = None) -> dict[str, Any]:
    """Charge électrique, par exemplaire. `rail` = tension d'alimentation imposée (« bus » = batterie directement).
    Pour une charge derrière un pilote à découpage (pas à pas), la puissance prise à l'alimentation est donnée à part :
    le courant de phase n'est pas le courant tiré sur le bus."""
    c = {"nom": nom, "quantite": int(quantite), "tension_V": [float(tension_V[0]), float(tension_V[1])],
         "courant_moyen_A": float(courant_moyen_A), "courant_crete_A": float(courant_crete_A),
         "signaux": dict(signaux or {}), "pilote": pilote, "rail": rail}
    if tension_nominale_V is not None:
        c["tension_nominale_V"] = float(tension_nominale_V)    # tension à laquelle la fiche donne ses performances
    if puissance_moyenne_W is not None:
        c["puissance_moyenne_W"] = float(puissance_moyenne_W)
        c["puissance_crete_W"] = float(puissance_crete_W if puissance_crete_W is not None else puissance_moyenne_W)
    return c


def puissance_pas_a_pas(m: dict[str, Any], couple_Nm: float, tours_s: float) -> dict[str, float]:
    """Puissance prise à l'alimentation par un pas à pas sur pilote à découpage : pertes Joule des deux phases
    (2 R I², à 70 % du courant nominal en régime, 100 % en crête) + puissance mécanique, rendement du pilote 0,85."""
    r = m.get("resistance_ohm") or 1.5
    mec = couple_Nm * 2 * math.pi * tours_s
    return {"puissance_moyenne_W": (2 * r * (0.7 * m["courant_A"]) ** 2 + mec) / 0.85,
            "puissance_crete_W": (2 * r * m["courant_A"] ** 2 + 2 * mec) / 0.85}


def sous_systeme(sid: str, fonction: str, **kw) -> dict[str, Any]:
    base = {"id": sid, "fonction": fonction, "composants": [], "consommateurs": [], "calculs": [], "verifications": [],
            "ecartes": [], "hypotheses": [], "faisable": True}
    base.update(kw)
    return base


def masse_composants(ss: dict[str, Any]) -> float:
    return sum(c["masse_g"] * c["quantite"] for c in ss.get("composants", []))


# --------------------------------------------------------------------------- énergie embarquée

def lipo(cellules: int, capacite_mAh: int, c: int | None = None) -> dict[str, Any]:
    """Pack LiPo : un pack relu s'il existe, sinon une taille usuelle dont la masse suit la densité mesurée de sa classe."""
    for p in cat.LIPO_RELUS:
        if p["cellules"] == cellules and p["capacite_mAh"] == capacite_mAh and (c is None or p["c"] >= c):
            return {**p, "type": "lipo", "tension_nominale_V": 3.7 * cellules, "tension_max_V": 4.2 * cellules,
                    "tension_min_V": 3.5 * cellules, "courant_max_A": p["c"] * capacite_mAh / 1000.0,
                    "energie_Wh": 3.7 * cellules * capacite_mAh / 1000.0, "categorie": "batterie_lipo"}
    c = c or 75
    densite = next(d for seuil, d in cat.LIPO_DENSITE_Wh_kg if c >= seuil)
    energie = 3.7 * cellules * capacite_mAh / 1000.0
    masse = energie / densite * 1000.0 + 8.0 + 2.0 * cellules            # + connecteurs et fils
    # forme des packs relus (76 × 44 × 38 mm pour 242 g) : proportions 2 : 1,16 : 1, masse volumique ≈ 1,9 g/cm³
    b = (masse / 1.9 * 1000.0 / (2 * 1.16)) ** (1 / 3)
    longueur, largeur, ep = 2 * b, 1.16 * b, b
    return {"ref": f"LiPo {cellules}S {capacite_mAh} mAh {c}C", "type": "lipo", "cellules": cellules, "capacite_mAh": capacite_mAh,
            "c": c, "masse_g": round(masse, 1), "enveloppe_mm": [round(longueur, 1), round(largeur, 1), round(ep, 1)],
            "tension_nominale_V": 3.7 * cellules, "tension_max_V": 4.2 * cellules, "tension_min_V": 3.5 * cellules,
            "courant_max_A": c * capacite_mAh / 1000.0, "energie_Wh": energie, "connecteur": None, "categorie": "batterie_lipo",
            "source": f"taille usuelle ; masse estimée à {densite:.0f} Wh/kg (densité mesurée des packs de sa classe)",
            "verifie": False}


def pack_li_ion(cellule: dict[str, Any], s: int, p: int) -> dict[str, Any]:
    n = s * p
    d, h = cellule["enveloppe_mm"]
    masse = cellule["masse_g"] * n * 1.12                                  # + nickel, BMS, gaine (≈ 12 %, packs assemblés)
    cote = math.ceil(math.sqrt(n))
    return {"ref": f"Pack Li-ion {s}S{p}P {cellule['ref']} + BMS {s}S", "type": "li_ion", "cellules": s, "paralleles": p,
            "cellule": cellule["ref"], "capacite_mAh": cellule["capacite_mAh"] * p, "masse_g": round(masse, 1),
            "enveloppe_mm": [round(d * cote + 6, 1), round(d * math.ceil(n / cote) + 6, 1), round(h + 8, 1)],
            "tension_nominale_V": cellule["tension_nominale_V"] * s, "tension_max_V": cellule["tension_max_V"] * s,
            "tension_min_V": 3.0 * s, "courant_max_A": cellule["courant_max_A"] * p,
            "energie_Wh": cellule["tension_nominale_V"] * s * cellule["capacite_mAh"] * p / 1000.0,
            "categorie": "batterie_lipo", "source": cellule["source"], "verifie": cellule.get("verifie", False)}


PROFONDEUR_DECHARGE = 0.8      # on ne vide pas un pack lithium sous 20 % (durée de vie, chute de tension)


def choisir_batterie(tension_min_V: float, tension_max_V: float, energie_Wh: float, courant_crete_A: float,
                     chimie: str = "auto") -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Batterie la plus légère dont la plage de tension tient dans [tension_min_V, tension_max_V] (charge pleine comprise),
    qui stocke `energie_Wh` utiles (profondeur de décharge 80 %) et débite `courant_crete_A`."""
    candidats, ecartes = [], []
    besoin = energie_Wh / PROFONDEUR_DECHARGE
    if chimie in ("auto", "li_ion"):
        for cellule in cat.CELLULES_LI_ION:
            for s in range(1, 15):
                if cellule["tension_max_V"] * s > tension_max_V * 1.05 or cellule["tension_nominale_V"] * s < tension_min_V:
                    continue
                e1 = cellule["tension_nominale_V"] * s * cellule["capacite_mAh"] / 1000.0
                p = max(1, math.ceil(besoin / e1), math.ceil(courant_crete_A / cellule["courant_max_A"]))
                if s * p > 240:
                    ecartes.append({"ref": f"{cellule['ref']} {s}S", "raison": f"{s}S{p}P : pack de plus de 240 éléments"})
                    continue
                candidats.append(pack_li_ion(cellule, s, p))
    if chimie in ("auto", "lipo"):
        for s in range(1, 13):
            if 4.2 * s > tension_max_V * 1.05 or 3.7 * s < tension_min_V:
                continue
            for c in cat.LIPO_C_SERIES:
                for cap in cat.LIPO_CAPACITES_mAh:
                    pk = lipo(s, cap, c)
                    if pk["energie_Wh"] >= besoin and pk["courant_max_A"] >= courant_crete_A:
                        candidats.append(pk)
                        break
    if not candidats:
        return None, ecartes
    candidats.sort(key=lambda b: (b["masse_g"], -b["energie_Wh"]))
    for b in candidats[1:4]:
        ecartes.append({"ref": b["ref"], "raison": f"plus lourde ({b['masse_g']:.0f} g contre {candidats[0]['masse_g']:.0f} g)"})
    return candidats[0], ecartes


# --------------------------------------------------------------------------- vol sur rotors

def _essai_courbes(essai: dict[str, Any]):
    pts = sorted(essai["points"], key=lambda p: p[3])
    poussee = [p[3] for p in pts]
    return poussee, [p[1] for p in pts], [p[0] for p in pts], [p[2] for p in pts]


def courant_a_poussee(t: float, poussee: list[float], courant: list[float], i0: float) -> float:
    """Courant d'essai à une poussée donnée : interpolé entre points mesurés ; sous le premier point, loi de la quantité
    de mouvement P ∝ T^1,5 (I ∝ T^1,5 à tension constante), jamais sous le courant à vide."""
    if t < poussee[0]:
        return max(i0, courant[0] * (t / poussee[0]) ** 1.5)
    return _interp(t, poussee, courant)


def masse_cadre_multirotor_g(diametre_pouces: float, rotors: int) -> float:
    """Estimation initiale de la structure (cadre carbone, visserie) : 19 g × D^1,15 pour 4 rotors (cadres 5" ≈ 120 g,
    10" ≈ 270 g), proportionnelle au nombre de bras. Remplacée par la masse mesurée de la structure conçue."""
    return 19.0 * diametre_pouces ** 1.15 * (0.5 + rotors / 8.0)


def dimensionner_vol(p: dict[str, Any], masse_autres_g: float, puissance_autres_W: float) -> dict[str, Any]:
    """Multirotor : pour chaque couple moteur × hélice essayé par le fabricant, et chaque batterie de la tension d'essai,
    boucle la masse, calcule le courant en vol stationnaire (courbe d'essai, corrigée à la tension nominale), l'autonomie,
    la poussée maximale et le rapport poussée/poids ; garde la solution la plus légère qui tient tout."""
    n = int(p.get("nombre_rotors") or 4)
    if p.get("poussee_poids_min"):
        tw_min, usage = float(p["poussee_poids_min"]), None
    else:                       # selon la mission dite par le cahier (course, freestyle, vent, gros porteur…)
        from application.engineering_physique import poussee_poids_min
        tw_min, usage = poussee_poids_min(str(p.get("mission") or ""))
    autonomie = float(p.get("autonomie_min") or 0.0)
    charge = float(p.get("charge_utile_kg") or 0.0) * 1000.0
    d_max = p.get("diametre_helice_max_pouces")
    masse_struct_mesuree = p.get("masse_structure_mesuree_g")
    masse_max = float(p.get("masse_max_g") or 0.0) or None
    ss = sous_systeme(p.get("id", "vol"), "vol_multirotor")
    if not p.get("poussee_poids_min"):
        ss["hypotheses"].append(f"rapport poussée/poids minimal {tw_min:g} ({usage} ; réserve de manœuvre et de vent)")
    meilleurs = []
    for mot in cat.MOTEURS_BRUSHLESS:
        for essai in mot["essais"]:
            hel = cat.HELICES[essai["helice"]]
            if d_max and hel["diametre_pouces"] > float(d_max) + 0.15:
                ss["ecartes"].append({"ref": f"{mot['ref']} + {essai['helice']}",
                                      "raison": f"hélice de {hel['diametre_pouces']}\" > {d_max}\" imposés"})
                continue
            s = essai["cellules"]
            v_nom = 3.7 * s
            corr_i = essai["tension_V"] / v_nom                    # même puissance mécanique : I ∝ 1/V
            corr_t = (v_nom / essai["tension_V"]) ** 2             # poussée à plein gaz ∝ tr/min² ∝ V²
            poussee, courant, gaz, tours = _essai_courbes(essai)
            t_max = poussee[-1] * corr_t
            i_max = max(courant) * corr_i
            esc = next((e for e in sorted(cat.ESC, key=lambda e: (e["masse_g"] / e["voies"], e["courant_A"]))
                        if e["courant_A"] >= max(courant) and e["cellules"][0] <= s <= e["cellules"][1]
                        and (e["voies"] == 4 and n % 4 == 0 or e["voies"] == 1)), None)
            if esc is None:
                ss["ecartes"].append({"ref": mot["ref"], "raison": f"aucun ESC du catalogue ≥ {max(courant):.0f} A en {s}S"})
                continue
            n_esc = n // esc["voies"]
            for cap in cat.LIPO_CAPACITES_mAh:
                bat = lipo(s, cap, 130 if i_max * n > 60 else 75)
                masse_struct = masse_struct_mesuree if masse_struct_mesuree else masse_cadre_multirotor_g(hel["diametre_pouces"], n)
                m = (charge + masse_autres_g + n * (mot["masse_g"] + hel["masse_g"]) + n_esc * esc["masse_g"] + bat["masse_g"]
                     + masse_struct)
                t_vol = m / n
                if t_vol > poussee[-1] * corr_t:
                    continue
                i_vol = courant_a_poussee(t_vol / corr_t, poussee, courant, mot.get("courant_vide_A", 0.0)) * corr_i
                gaz_vol = _interp(t_vol / corr_t, poussee, gaz)
                i_total = n * i_vol + puissance_autres_W / v_nom
                duree = PROFONDEUR_DECHARGE * cap / 1000.0 / i_total * 60.0
                tw = n * t_max / m
                crete = n * i_max + puissance_autres_W / v_nom
                ok = tw >= tw_min and duree >= autonomie and crete <= bat["courant_max_A"] and (masse_max is None or m <= masse_max)
                meilleurs.append({"ok": ok, "m": m, "mot": mot, "essai": essai, "hel": hel, "esc": esc, "n_esc": n_esc, "bat": bat,
                                  "i_vol": i_vol, "gaz": gaz_vol, "duree": duree, "tw": tw, "crete": crete, "t_max": t_max,
                                  "masse_struct": masse_struct, "i_max": i_max, "v_nom": v_nom})
    ok = [c for c in meilleurs if c["ok"]]
    if not ok:
        ss["faisable"] = False
        if meilleurs:
            def score(c):
                return min(c["tw"] / tw_min, c["duree"] / max(autonomie, 1e-6), (masse_max / c["m"]) if masse_max else 9.0)
            proche = max(meilleurs, key=score)
            limite = f", masse ≤ {masse_max:.0f} g" if masse_max else ""
            ss["ecart"] = (f"aucune combinaison du catalogue ne tient poussée/poids ≥ {tw_min} et {autonomie:.0f} min{limite} : la plus "
                           f"proche ({proche['mot']['ref']} + {proche['essai']['helice']}, {proche['bat']['ref']}) donne "
                           f"{proche['duree']:.1f} min, poussée/poids {proche['tw']:.2f} pour {proche['m']:.0f} g")
        else:
            ss["ecart"] = "aucun moteur du catalogue ne soulève cette masse"
        return ss
    # la plus légère ; à masse égale à 2 % près, la plus endurante
    ok.sort(key=lambda c: (c["m"], -c["duree"]))
    best = ok[0]
    for c in ok[1:]:
        if c["m"] <= best["m"] * 1.02 and c["duree"] > best["duree"]:
            best = c
    par_essai: dict[int, dict[str, Any]] = {}
    for c in meilleurs:
        if c is best or c["essai"] is best["essai"]:
            continue
        k = id(c["essai"])
        cle = (not c["ok"], c["m"] if c["ok"] else -min(c["tw"] / tw_min, c["duree"] / max(autonomie, 1e-6)))
        if k not in par_essai or cle < par_essai[k]["_cle"]:
            par_essai[k] = {**c, "_cle": cle}
    for c in sorted(par_essai.values(), key=lambda c: c["_cle"])[:6]:
        raison = (f"{c['m']:.0f} g au décollage contre {best['m']:.0f} g" if c["ok"] else
                  f"poussée/poids {c['tw']:.2f}, autonomie {c['duree']:.1f} min")
        ss["ecartes"].append({"ref": f"{c['mot']['ref']} + {c['essai']['helice']} + {c['bat']['ref']}", "raison": raison})
    mot, hel, esc, bat = best["mot"], best["hel"], best["esc"], best["bat"]
    d_mm = hel["diametre_pouces"] * 25.4
    ss["composants"] += [
        composant("moteur de propulsion", mot, n, "moteur_brushless", kv=mot["kv"]),
        composant("hélice", {"ref": best["essai"]["helice"], "masse_g": hel["masse_g"], "enveloppe_mm": [round(d_mm, 1), 8.0],
                             "source": mot["source"], "verifie": hel.get("masse_verifiee", False)}, n, "helice",
                  reference=hel["reference"], pales=hel["pales"]),
        composant("variateur (ESC)", esc, best["n_esc"], "carte_electronique"),
        composant("batterie", bat, 1, "batterie_lipo"),
    ]
    ss["batterie"] = bat
    ss["masse_structure_estimee_g"] = None if masse_struct_mesuree else round(best["masse_struct"], 1)
    ss["masse_totale_g"] = round(best["m"], 1)
    ss["calculs"] += [
        calcul("masse au décollage", best["m"], "g", "charge + autres + n·(moteur + hélice) + ESC + batterie + structure"),
        calcul("poussée par rotor en stationnaire", best["m"] / n, "g", "m / n"),
        calcul("gaz en stationnaire", best["gaz"], "%", "courbe d'essai du fabricant"),
        calcul("courant par moteur en stationnaire", best["i_vol"], "A", "courbe d'essai × V_essai / V_nominale"),
        calcul("poussée maximale par rotor", best["t_max"], "g", "poussée à 100 % × (V_nominale / V_essai)²"),
        calcul("autonomie en stationnaire", best["duree"], "min", "0,8 × C / (n·I_vol + P_autres / V) × 60"),
        calcul("courant de crête", best["crete"], "A", "n·I_max + P_autres / V"),
        calcul("diamètre du disque balayé", d_mm, "mm", "D × 25,4"),
        calcul("charge du disque", best["m"] * G / 1000.0 / (n * math.pi * (d_mm / 2000.0) ** 2), "N/m²", "m g / (n π R²)"),
    ]
    ss["verifications"] += [
        verif("rapport poussée/poids", best["tw"], tw_min),
        verif("autonomie (min)", best["duree"], autonomie, unite="min"),
        verif("courant de crête ≤ débit de la batterie", best["crete"], bat["courant_max_A"], "<=", "A"),
        verif("courant moteur à plein gaz (essai) ≤ courant continu de l'ESC", max(p_[1] for p_ in best["essai"]["points"]), esc["courant_A"], "<=", "A"),
        verif("gaz en stationnaire ≤ 65 % (réserve de commande)", best["gaz"], 65.0, "<=", "%"),
    ]
    ss["consommateurs"].append(consommateur("variateurs et moteurs de propulsion", 1, (bat["tension_min_V"], bat["tension_max_V"]),
                                            n * best["i_vol"], n * best["i_max"], {"dshot" if esc["protocole"] == "DShot" else "pwm": n},
                                            rail="bus"))
    ss["tension_bus"] = (bat["tension_min_V"], bat["tension_max_V"])
    ss["rotors"] = n
    ss["diametre_helice_mm"] = round(d_mm, 1)
    return ss


# --------------------------------------------------------------------------- moteurs à courant continu (modèle linéaire)

def point_moteur_cc(m: dict[str, Any], couple_Nm: float, tension_V: float) -> dict[str, float]:
    """Moteur CC à réducteur, droite couple-vitesse : ω = ω0 (V/Vn)(1 − τ/τs(V)), I = I0 + (Is − I0) τ/τs(V)."""
    k = tension_V / m["tension_V"]
    ts = m["couple_bloque_Nm"] * k
    is_ = m["courant_bloque_A"] * k
    w0 = m["vitesse_vide_tr_min"] * k
    frac = couple_Nm / ts if ts > 0 else 9.0
    return {"vitesse_tr_min": w0 * (1.0 - frac), "courant_A": m["courant_vide_A"] + (is_ - m["courant_vide_A"]) * max(frac, 0.0),
            "fraction_bloque": frac, "couple_bloque_Nm": ts, "courant_bloque_A": is_}


def tension_moteur(m: dict[str, Any], tension_bus: float | None) -> float:
    """Tension vue par un moteur CC : celle du bus quand elle est dans sa plage d'emploi (80 à 110 % de sa tension) ; sur
    un bus plus haut (jusqu'à 2 ×), le pilote limite le rapport cyclique et le moteur voit sa tension nominale ; sinon 90 %
    de sa tension (le bus sera choisi pour elle : `fenetre_bus` l'impose ensuite)."""
    vn = m["tension_V"]
    if tension_bus and 1.1 * vn < tension_bus <= 2.0 * vn:
        return vn
    return tension_bus if tension_bus and 0.8 * vn <= tension_bus <= 1.1 * vn else 0.9 * vn


def dimensionner_roulage(p: dict[str, Any], masse_totale_g: float, tension_bus: float = 12.0) -> dict[str, Any]:
    """Roulage. Sans nombre de roues motrices imposé, l'ingénieur essaie la propulsion sur deux roues puis sur toutes
    (adhérence en pente, sol meuble) et garde la plus légère qui tient."""
    if p.get("roues_motrices"):
        return _dimensionner_roulage_fixe(p, masse_totale_g, tension_bus)
    n_roues = int(p.get("nombre_roues") or 4)
    essais = []
    for n_mot in sorted({2 if n_roues <= 4 else n_roues, n_roues}):
        ss = _dimensionner_roulage_fixe({**p, "roues_motrices": n_mot}, masse_totale_g, tension_bus)
        ss.setdefault("hypotheses", []).append(f"{n_mot} roues motrices (choisies : non imposées)")
        essais.append(ss)
    tenus = [x for x in essais if x.get("faisable")]
    if not tenus:
        return essais[-1]
    return min(tenus, key=lambda x: sum(float(c.get("masse_g") or 0) * int(c.get("quantite") or 1) for c in x.get("composants") or []))


def _dimensionner_roulage_fixe(p: dict[str, Any], masse_totale_g: float, tension_bus: float = 12.0) -> dict[str, Any]:
    """Véhicule à roues : effort à la jante F = m g (Crr cos θ + sin θ) + m a, couple par moteur τ = F r / n_motrices,
    vitesse de rotation N = v / (π d). Pour chaque roue et chaque motoréducteur, le point de fonctionnement continu
    (plat, vitesse max) et de crête (pente max + accélération) doit tenir les limites du réducteur et du moteur."""
    ss = sous_systeme(p.get("id", "roulage"), "roulage")
    m = masse_totale_g / 1000.0
    v = float(p.get("vitesse_max_m_s") or 0.5)
    pente = math.radians(float(p.get("pente_max_deg") or 0.0))
    acc = float(p.get("acceleration_m_s2") or 0.0)
    if not p.get("acceleration_m_s2"):
        acc = v / 1.0
        ss["hypotheses"].append(f"accélération {acc:.2f} m/s² (vitesse max atteinte en 1 s)")
    if not p.get("vitesse_max_m_s"):
        ss["hypotheses"].append("vitesse maximale 0,5 m/s (non fixée)")
    if p.get("pente_max_deg"):
        ss["hypotheses"].append("la pente maximale se monte à vitesse réduite (le régime de crête est la pente ou l'accélération)")
    sol = str(p.get("sol") or "dur")
    crr = cat.RESISTANCE_ROULEMENT.get(sol, 0.03)
    n_roues = int(p.get("nombre_roues") or 4)
    n_mot = int(p.get("roues_motrices") or (2 if n_roues <= 4 else n_roues))
    d_impose = p.get("diametre_roue_mm")
    autonomie = float(p.get("autonomie_min") or 0.0)
    f_cont = m * G * crr
    # crête : la plus forte de la montée de la pente (à vitesse réduite) et de l'accélération sur le plat ; un engin ne
    # démarre pas à pleine accélération au milieu de sa pente maximale
    f_pente = m * G * (crr * math.cos(pente) + math.sin(pente))
    f_crete = max(f_pente, f_cont + m * acc)
    ss["calculs"] += [calcul("effort de roulement (plat)", f_cont, "N", f"m g Crr (Crr = {crr}, sol {sol})"),
                      calcul("effort de crête", f_crete, "N", "max(m g (Crr cos θ + sin θ), m g Crr + m a)")]
    candidats = []
    roues = [r for r in cat.ROUES if not d_impose or abs(r["diametre_mm"] - float(d_impose)) <= 0.15 * float(d_impose)]
    if not roues:
        roues = [{"ref": f"Roue {d_impose:.0f} mm", "diametre_mm": float(d_impose), "largeur_mm": 0.25 * float(d_impose),
                  "masse_g": 0.0015 * float(d_impose) ** 2.2, "charge_max_kg": 0.1 * float(d_impose), "verifie": False,
                  "source": "diamètre imposé par la demande"}]
    for roue in roues:
        r = roue["diametre_mm"] / 2000.0
        if roue["charge_max_kg"] * n_roues < m:
            ss["ecartes"].append({"ref": roue["ref"], "raison": f"charge admissible {roue['charge_max_kg'] * n_roues:.1f} kg < {m:.1f} kg"})
            continue
        n_req = v / (2 * math.pi * r) * 60.0
        tau_c = f_cont * r / n_mot
        tau_p = f_crete * r / n_mot
        for mot in cat.MOTOREDUCTEURS:
            v_m = tension_moteur(mot, tension_bus)
            pc = point_moteur_cc(mot, tau_c, v_m)
            pp = point_moteur_cc(mot, tau_p, v_m)
            raisons = []
            if pc["vitesse_tr_min"] < n_req:
                raisons.append(f"{pc['vitesse_tr_min']:.0f} tr/min < {n_req:.0f} requis")
            if tau_c > mot["couple_continu_max_Nm"]:
                raisons.append(f"couple continu {tau_c:.2f} N·m > {mot['couple_continu_max_Nm']:.2f} admis par le réducteur")
            lim_crete = mot.get("couple_intermittent_max_Nm") or 0.6 * pp["couple_bloque_Nm"]
            if tau_p > min(lim_crete, 0.6 * pp["couple_bloque_Nm"]):
                raisons.append(f"couple de crête {tau_p:.2f} N·m > {min(lim_crete, 0.6 * pp['couple_bloque_Nm']):.2f}")
            if pc["fraction_bloque"] > 0.35:
                raisons.append(f"régime continu à {pc['fraction_bloque'] * 100:.0f} % du blocage (échauffement)")
            if raisons:
                if len(ss["ecartes"]) < 40:
                    ss["ecartes"].append({"ref": f"{mot['ref']} + {roue['ref']}", "raison": " ; ".join(raisons)})
                continue
            masse = n_mot * mot["masse_g"] + n_roues * roue["masse_g"]
            candidats.append({"mot": mot, "roue": roue, "pc": pc, "pp": pp, "n_req": n_req, "tau_c": tau_c, "tau_p": tau_p,
                              "masse": masse, "rendement": tau_c * pc["vitesse_tr_min"] * 2 * math.pi / 60 / (v_m * pc["courant_A"])})
    if not candidats:
        ss["faisable"] = False
        ss["ecart"] = (f"aucun motoréducteur × roue du catalogue ne tient {v:.2f} m/s et {f_crete:.0f} N de crête "
                       f"pour {m:.1f} kg avec {n_mot} roues motrices")
        return ss
    # la plus légère ; à masse égale, le rapport dont la vitesse en charge est la plus proche de 1,3 × la vitesse requise
    # (réserve de régulation sans gaspiller la résolution de commande ni le couple)
    candidats.sort(key=lambda c: (round(c["masse"] / 10.0), abs(math.log(c["pc"]["vitesse_tr_min"] / (1.3 * c["n_req"])))))
    b = candidats[0]
    mot, roue = b["mot"], b["roue"]
    ss["composants"] += [composant("motoréducteur de traction", mot, n_mot, "motoreducteur"),
                         composant("roue", roue, n_roues, "roue", motrice=n_mot)]
    i_c, i_p = b["pc"]["courant_A"], b["pp"]["courant_A"]
    ss["calculs"] += [calcul("vitesse de rotation requise", b["n_req"], "tr/min", "v / (π d) × 60"),
                      calcul("couple continu par moteur", b["tau_c"], "N·m", "F r / n_motrices"),
                      calcul("couple de crête par moteur", b["tau_p"], "N·m", "F_crête r / n_motrices"),
                      calcul("vitesse en charge", b["pc"]["vitesse_tr_min"], "tr/min", "ω0 (1 − τ/τs)"),
                      calcul("vitesse atteinte", b["pc"]["vitesse_tr_min"] / 60 * math.pi * roue["diametre_mm"] / 1000, "m/s", "N π d"),
                      calcul("courant continu par moteur", i_c, "A", "I0 + (Is − I0) τ/τs"),
                      calcul("courant de crête par moteur", i_p, "A", "I0 + (Is − I0) τ_crête/τs"),
                      calcul("rendement moteur au régime continu", b["rendement"], "", "τ ω / (V I)")]
    ss["verifications"] += [verif("vitesse en charge ≥ vitesse demandée (tr/min)", b["pc"]["vitesse_tr_min"], b["n_req"]),
                            verif("couple continu ≤ limite du réducteur (N·m)", b["tau_c"], mot["couple_continu_max_Nm"], "<="),
                            verif("régime continu ≤ 35 % du blocage", b["pc"]["fraction_bloque"], 0.35, "<=")]
    v_m = tension_moteur(mot, tension_bus)
    # puissance électrique du moteur (V_moteur × I) : sur un bus plus haut, le pilote découpe et le bus fournit la même puissance
    ss["consommateurs"].append(consommateur("motoréducteur de traction", n_mot, (0.0, mot["tension_V"] * 1.1), i_c, i_p,
                                            {"pwm": 1, "gpio": 1}, pilote="cc", puissance_moyenne_W=v_m * i_c, puissance_crete_W=v_m * i_p))
    ss["autonomie_min"] = autonomie
    ss["vitesse_atteinte_m_s"] = b["pc"]["vitesse_tr_min"] / 60 * math.pi * roue["diametre_mm"] / 1000
    ss["tension_moteurs_V"] = mot["tension_V"]
    return ss


# --------------------------------------------------------------------------- axes linéaires (pas à pas)

def couple_pas_a_pas(m: dict[str, Any], tours_s: float, tension_V: float) -> float:
    """Couple disponible : 70 % du couple de maintien (micropas, marge de décrochage) jusqu'à la vitesse de coin
    ωc = V / (2 L I) pas/s (bobine qui n'établit plus son courant), puis en 1/ω au-delà."""
    pas_s_coin = tension_V / (2 * m["inductance_mH"] / 1000.0 * m["courant_A"])
    tours_coin = pas_s_coin / (360.0 / m["pas_deg"])
    t = 0.7 * m["couple_maintien_Nm"]
    return t if tours_s <= tours_coin else t * tours_coin / tours_s


def dimensionner_translation(p: dict[str, Any], tension_bus: float = 24.0) -> dict[str, Any]:
    """Axe linéaire : effort F = m g (vertical) ou μ m g (guidage) + m a + F_ext ; couple moteur τ = F p / (2π η) (vis)
    ou F r / η (courroie) ; vitesse de rotation v / p. Le pas à pas doit fournir 2 × ce couple à cette vitesse."""
    ss = sous_systeme(p.get("id", "translation"), "translation")
    m = float(p.get("charge_kg") or 1.0)
    course = float(p.get("course_mm") or 300.0)
    v = float(p.get("vitesse_mm_s") or 50.0) / 1000.0
    vertical = str(p.get("orientation") or "horizontale").startswith("vert")
    f_ext = float(p.get("force_N") or 0.0)
    precision = float(p.get("precision_mm") or 0.1)
    n_axes = int(p.get("quantite") or 1)
    acc = float(p.get("acceleration_m_s2") or max(0.5, v / 0.2))
    for cle, txt in (("charge_kg", "charge mobile 1 kg"), ("vitesse_mm_s", "vitesse 50 mm/s"), ("precision_mm", "précision 0,1 mm")):
        if not p.get(cle):
            ss["hypotheses"].append(txt + " (non fixée)")
    candidats = []
    for tr in cat.TRANSMISSIONS_LINEAIRES:
        mu = 0.01                                                     # guidage sur rail ou galets
        f = (m * G if vertical else mu * m * G) + m * acc + f_ext
        if tr["type"] == "vis":
            tau = f * tr["pas_mm"] / 1000.0 / (2 * math.pi * tr["rendement"])
            tours = v / (tr["pas_mm"] / 1000.0)
            resolution = tr["pas_mm"] / 3200.0
            lam = math.atan(tr["pas_mm"] / (math.pi * tr["diametre_mm"]))
            irreversible = math.tan(lam) < tr["frottement"]
        else:
            if f > tr["effort_max_N"]:
                ss["ecartes"].append({"ref": tr["ref"], "raison": f"effort {f:.0f} N > {tr['effort_max_N']:.0f} N admis par la courroie"})
                continue
            r = tr["rayon_mm"] / 1000.0
            tau = f * r / tr["rendement"]
            tours = v / (2 * math.pi * r)
            resolution = 2 * math.pi * tr["rayon_mm"] / 3200.0
            irreversible = False
        if resolution > precision:
            ss["ecartes"].append({"ref": tr["ref"], "raison": f"résolution {resolution:.3f} mm > {precision} mm demandés"})
            continue
        for mot in cat.PAS_A_PAS:
            dispo = couple_pas_a_pas(mot, tours, tension_bus)
            if dispo < 2.0 * tau:
                if len(ss["ecartes"]) < 40:
                    ss["ecartes"].append({"ref": f"{mot['ref']} + {tr['ref']}",
                                          "raison": f"couple dispo {dispo:.3f} N·m à {tours * 60:.0f} tr/min < 2 × {tau:.3f}"})
                continue
            masse = mot["masse_g"] + tr["masse_g_par_m"] * (course + 120.0) / 1000.0
            frein = vertical and not irreversible
            candidats.append({"mot": mot, "tr": tr, "tau": tau, "dispo": dispo, "tours": tours, "f": f, "masse": masse,
                              "resolution": resolution, "frein": frein, "irreversible": irreversible})
    if not candidats:
        ss["faisable"] = False
        ss["ecart"] = f"aucune transmission × pas à pas du catalogue ne tient {m} kg à {v * 1000:.0f} mm/s"
        return ss
    # à masse comparable (5 %), préférer l'axe vertical irréversible (il ne retombe pas hors tension)
    candidats.sort(key=lambda c: (c["frein"], c["masse"]))
    b = candidats[0]
    mot, tr = b["mot"], b["tr"]
    ss["composants"] += [composant("moteur pas à pas", mot, n_axes, "moteur_pas_a_pas"),
                         composant("transmission linéaire", {**tr, "masse_g": round(b["masse"] - mot["masse_g"], 1),
                                                             "enveloppe_mm": [tr.get("diametre_mm", 6.0), course + 120.0]},
                                   n_axes, None, longueur_mm=course + 120.0)]
    ss["calculs"] += [calcul("effort axial", b["f"], "N", "m g (vertical) ou μ m g + m a + F_ext"),
                      calcul("couple requis", b["tau"], "N·m", "F p / (2π η)" if tr["type"] == "vis" else "F r / η"),
                      calcul("vitesse de rotation", b["tours"] * 60, "tr/min", "v / p"),
                      calcul("couple disponible", b["dispo"], "N·m", "0,7 T_maintien, en 1/ω au-delà de V/(2 L I)"),
                      calcul("résolution au 1/16 de pas", b["resolution"], "mm", "p / 3200")]
    ss["verifications"] += [verif("marge de couple (≥ 2)", b["dispo"] / b["tau"], 2.0),
                            verif("résolution ≤ précision demandée (mm)", b["resolution"], precision, "<=")]
    if b["frein"]:
        ss["hypotheses"].append("axe vertical réversible : frein ou contrepoids nécessaire hors tension")
    elif vertical:
        ss["calculs"].append(calcul("vis irréversible", 1, "", "tan λ < μ : la charge ne fait pas tourner la vis"))
    ss["consommateurs"].append(consommateur("moteur pas à pas", n_axes, (8.0, 48.0), 0.7 * mot["courant_A"], mot["courant_A"],
                                            {"gpio": 3}, pilote="pas_a_pas", **puissance_pas_a_pas(mot, b["tau"], b["tours"])))
    ss["courant_phase_A"] = mot["courant_A"]
    return ss


# --------------------------------------------------------------------------- bras articulé

def dimensionner_articulation(p: dict[str, Any]) -> dict[str, Any]:
    """Bras série dimensionné, puis profilé des segments vérifié (`profile_de_bras`) : si la masse linéique supposée ne
    tient pas la contrainte, la fatigue ou la flèche au bout, elle est relevée et le bras redimensionné (les couples
    dépendent du poids des segments)."""
    q = dict(p)
    ss: dict[str, Any] = {}
    for _ in range(6):
        ss = _dimensionner_articulation_une_fois(q)
        prof = ss.get("profile")
        if not ss.get("faisable", True) or prof is None or prof["masse_lineique_g_mm"] <= ss["masse_lineique_g_mm"] + 1e-9:
            break
        q["masse_lineique_g_mm"] = prof["masse_lineique_g_mm"]
    if ss.get("profile") and q is not p and q.get("masse_lineique_g_mm") != p.get("masse_lineique_g_mm"):
        ss["hypotheses"].append(f"masse linéique relevée à {ss['masse_lineique_g_mm']:g} g/mm par le profilé des segments")
    return ss


def _dimensionner_articulation_une_fois(p: dict[str, Any]) -> dict[str, Any]:
    """Bras série : couple statique de chaque articulation de tangage, bras tendu à l'horizontale, de la pince à la base
    (charge, segments, actionneurs aval) × 1,5 (accélérations et frottements) ; l'actionneur doit le tenir à 50 % de son
    couple bloqué, à la vitesse demandée ; la précision au bout est L × résolution angulaire."""
    ss = sous_systeme(p.get("id", "articulation"), "articulation")
    n = max(1, int(p.get("nombre_axes") or 4))
    portee = float(p.get("portee_mm") or 300.0) / 1000.0
    charge = float(p.get("charge_kg") or 0.2)
    vitesse = float(p.get("vitesse_deg_s") or 60.0)
    precision = p.get("precision_mm")
    lin = float(p.get("masse_lineique_g_mm") or 0.25)                    # segment imprimé ou profilé léger
    if not p.get("masse_lineique_g_mm"):
        ss["hypotheses"].append("segments de 0,25 g/mm (profilé aluminium léger ou PETG imprimé à 40 %)")
    lacet = n >= 3
    # résolution angulaire exigée de chaque actionneur pour tenir la précision au bout (erreurs indépendantes : √n)
    res_max = math.degrees(float(precision) / 1000.0 / portee / math.sqrt(n)) if precision else 360.0
    tangage = n - (1 if lacet else 0)
    poids_seg = [0.45, 0.40, 0.15] if tangage == 3 else [1.0 / tangage] * tangage
    poids_seg = [w / sum(poids_seg) for w in poids_seg]
    longueurs = [portee * w for w in poids_seg]
    choix: list[dict[str, Any]] = []
    for j in reversed(range(tangage)):
        lj = longueurs[j]
        d_bout_j = sum(longueurs[j:])
        moment = charge * d_bout_j
        for k in range(j, tangage):
            moment += lin * longueurs[k] * (sum(longueurs[j:k]) + longueurs[k] / 2)     # g/mm × m = kg
        for c in choix:
            moment += c["masse_g"] / 1000.0 * (sum(longueurs[j:c["k"]]))
        tau = moment * G * 1.5
        act = None
        for s in sorted(cat.SERVOS, key=lambda s: s["masse_g"]):
            vit = 60.0 / s["vitesse_s_60deg"]
            if 0.5 * s["couple_bloque_Nm"] >= tau and vit >= vitesse * 1.2 and s["resolution_deg"] <= res_max:
                act = s
                break
            ss["ecartes"].append({"ref": s["ref"], "raison": f"axe {j + 2 if lacet else j + 1} : 50 % du blocage "
                                  f"{0.5 * s['couple_bloque_Nm']:.2f} N·m (requis {tau:.2f}), {vit:.0f}°/s (requis "
                                  f"{vitesse * 1.2:.0f}), résolution {s['resolution_deg']}° (requise {res_max:.3f}°)"})
        if act is None:
            # actionneurs robotiques (CAN) : crête ≥ couple requis (déjà × 1,5), continu ≥ couple statique
            # au-delà des servos : le plus léger des pas à pas réduits et des actionneurs robotiques (CAN), crête ≥ couple
            # requis (déjà × 1,5), continu ≥ couple statique
            rob = choisir_actionneur(tau, tau / 1.5, vitesse, vitesse / 2, [a for a in candidats_actionneurs() if a["famille"] != "servo"],
                                     resolution_max_deg=res_max, marge=1.0, ecartes=ss["ecartes"], nom=f"axe {j + 1}")
            if rob and rob["famille"] == "pas_a_pas":
                act = {**rob, "couple_bloque_Nm": 2 * rob["couple_crete_Nm"], "vitesse_s_60deg": 60.0 / rob["vitesse_vide_deg_s"],
                       "trous": rob["pas_a_pas"]["trous"]}
            elif rob:
                act = {**rob, "couple_bloque_Nm": 2 * rob["couple_crete_Nm"], "vitesse_s_60deg": 60.0 / rob["vitesse_vide_deg_s"],
                       "trous": None, "robotique": rob}
        if act is None:
            ss["faisable"] = False
            ss["ecart"] = f"axe {j + 1} : aucun actionneur du catalogue ne tient {tau:.2f} N·m à {vitesse:.0f}°/s"
            return ss
        choix.append({"k": j, "act": act, "masse_g": act["masse_g"], "tau": tau, "l": lj})
    choix.sort(key=lambda c: c["k"])
    if lacet:
        m_bras = sum(c["masse_g"] for c in choix) / 1000.0 + lin * portee + charge
        j_lacet = m_bras * (portee / 2) ** 2 / 3 + charge * portee ** 2
        alpha = math.radians(vitesse) / 0.3                                  # vitesse atteinte en 0,3 s
        tau_l = j_lacet * alpha * 1.5 + 0.05
        base = next((s for s in sorted(cat.SERVOS, key=lambda s: s["masse_g"]) if 0.5 * s["couple_bloque_Nm"] >= tau_l
                     and 60.0 / s["vitesse_s_60deg"] >= vitesse * 1.2 and s["resolution_deg"] <= res_max), None)
        if base is None:
            rob = choisir_actionneur(tau_l, tau_l / 1.5, vitesse, vitesse / 2, [a for a in candidats_actionneurs() if a["famille"] == "robotique"],
                                     resolution_max_deg=res_max, marge=1.0)
            if rob:
                base = {**rob, "couple_bloque_Nm": 2 * rob["couple_crete_Nm"], "vitesse_s_60deg": 60.0 / rob["vitesse_vide_deg_s"],
                        "trous": None, "robotique": rob}
        if base is None:
            ss["faisable"] = False
            ss["ecart"] = f"axe de lacet : {tau_l:.2f} N·m, aucun servo"
            return ss
        choix.insert(0, {"k": -1, "act": base, "masse_g": base["masse_g"], "tau": tau_l, "l": 0.0})
        ss["calculs"].append(calcul("couple de l'axe de lacet", tau_l, "N·m", "J α × 1,5 + frottement"))
    resolution = max(c["act"].get("resolution_deg", 1.0) for c in choix)
    erreur_bout = portee * 1000 * math.radians(resolution) * (len(choix) ** 0.5)
    for i, c in enumerate(choix, 1):
        a = c["act"]
        cat_a = "moteur_pas_a_pas" if "pas_a_pas" in a else ("moteur_brushless" if "robotique" in a else "servomoteur")
        ss["composants"].append(composant(f"actionneur de l'axe {i}", {k: v for k, v in a.items() if k not in ("robotique", "article")}, 1, cat_a,
                                          axe=i, couple_requis_Nm=round(c["tau"], 3)))
        ss["calculs"].append(calcul(f"couple requis axe {i}", c["tau"], "N·m", "g × Σ m_i d_i × 1,5 (bras tendu)"))
        ss["verifications"].append(verif(f"axe {i} : 50 % du couple bloqué ≥ couple requis (N·m)", 0.5 * a["couple_bloque_Nm"], c["tau"]))
        if "robotique" in a:
            ss["consommateurs"].append(consommateur_actionneur(f"axe {i} ({a['ref']})", a["robotique"], 1, c["tau"] / 1.5,
                                                               c["tau"] / 1.5 * math.radians(vitesse) * 0.3 + 2.0))
        elif "pas_a_pas" in a:
            ss["consommateurs"].append(consommateur(f"axe {i} (pas à pas)", 1, (8.0, 48.0), 0.7 * a["pas_a_pas"]["courant_A"],
                                                    a["pas_a_pas"]["courant_A"], {"gpio": 3}, pilote="pas_a_pas",
                                                    **puissance_pas_a_pas(a["pas_a_pas"], c["tau"], math.radians(vitesse) / (2 * math.pi))))
        else:
            sig = "uart_bus" if a.get("signal") == "uart_bus" else "pwm"
            ss["consommateurs"].append(consommateur(f"servo axe {i} ({a['ref']})", 1, tuple(a["tension_V"]),
                                                    0.3 * a["courant_bloque_A"], a["courant_bloque_A"], {sig: 1}, rail="servo",
                                                    tension_nominale_V=a.get("tension_couple_V")))
    ss["longueurs_segments_mm"] = [round(l * 1000, 1) for l in longueurs]
    ss["masse_lineique_g_mm"] = lin
    tol = 0.01 * portee * 1000
    if precision:
        tol = min(tol, float(precision))
    prof = profile_de_bras(longueurs, [c["tau"] for c in choix if c["k"] >= 0], tol)
    ss["profile"] = prof
    ss["calculs"].append(calcul("flèche au bout, bras tendu chargé", prof["fleche_bout_mm"], "mm",
                                "Σ (F L³/3EI + M L²/2EI) + pente × longueur en aval"))
    ss["verifications"] += [
        verif(f"segments : contrainte ≤ Re/2,5 (MPa), profilé carré {prof['cote_mm']} mm", prof["contrainte_MPa"],
              ALU_6061["limite_MPa"] / 2.5, "<=", "MPa"),
        verif("segments : sécurité de Goodman en fatigue ≥ 1,5", prof["coef_fatigue"], COEF_FATIGUE),
        verif("flèche au bout ≤ " + ("précision demandée" if precision and tol == float(precision) else "1 % de la portée")
              + " (mm)", prof["fleche_bout_mm"], tol, "<=", "mm"),
        verif("masse linéique des segments ≤ masse du calcul (g/mm)", prof["masse_lineique_g_mm"], lin, "<=", "g/mm")]
    ss["calculs"].append(calcul("erreur de position au bout", erreur_bout, "mm", "L × résolution × √n"))
    if precision:
        ss["verifications"].append(verif("erreur au bout ≤ précision demandée (mm)", erreur_bout, float(precision), "<="))
    ss["masse_segments_g"] = round(lin * portee * 1000, 1)
    q = max(1, int(p.get("quantite") or 1))
    if q > 1:          # plusieurs bras identiques (robot à deux bras)
        for c in ss["composants"] + ss["consommateurs"]:
            c["quantite"] *= q
        ss["masse_segments_g"] *= q
        ss["quantite"] = q
    return ss


# Main humaine (Winter : longueur 0,108 H ; ANSUR II : largeur 8,9 cm pour 1,76 m, soit 0,051 H). Doigt ≈ la moitié de
# la longueur de la main ; la pulpe qui serre est au milieu du doigt.
LONGUEUR_MAIN = 0.108
LARGEUR_MAIN = 0.051


def bras_levier_main_humaine(hauteur_mm: float) -> float:
    """Distance de l'articulation des doigts au point de serrage d'une main à l'échelle d'une stature (mm)."""
    return 0.5 * LONGUEUR_MAIN * hauteur_mm


def dimensionner_prehension(p: dict[str, Any]) -> dict[str, Any]:
    """Pince : couple = F r / η × 1,5 (η 0,7 pour une transmission à biellette). Servo d'abord (tenu à 50 % du blocage) ;
    au-delà, l'actionneur le plus léger de la liste commune (pas à pas réduit ou robotique) qui tient ce couple."""
    ss = sous_systeme(p.get("id", "prehension"), "prehension")
    f = float(p.get("force_N") or 10.0)
    r = float(p.get("bras_levier_mm") or 30.0) / 1000.0
    q = max(1, int(p.get("quantite") or 1))
    if not p.get("force_N"):
        ss["hypotheses"].append("force de serrage 10 N (non fixée)")
    tau = f * r / 0.7 * 1.5
    cands = candidats_actionneurs()
    a = choisir_actionneur(tau, tau / 3, 30.0, 10.0, [c for c in cands if c["famille"] == "servo"], marge=1.0, ecartes=ss["ecartes"], nom="pince")
    if a is None:
        a = choisir_actionneur(tau, tau / 3, 30.0, 10.0, [c for c in cands if c["famille"] != "servo"], marge=1.0,
                               ecartes=ss["ecartes"], nom="pince")
    if a is None:
        ss["faisable"], ss["ecart"] = False, f"pince : {tau:.2f} N·m, aucun actionneur"
        return ss
    ss["composants"].append(composant("actionneur de pince", a["article"] | {"ref": a["ref"], "masse_g": a["masse_g"]}, q,
                                      {"servo": "servomoteur", "pas_a_pas": "moteur_pas_a_pas"}.get(a["famille"], "moteur_brushless")))
    ss["calculs"].append(calcul("couple de serrage requis", tau, "N·m", "F r / η × 1,5"))
    ss["verifications"].append(verif("couple de crête disponible ≥ couple requis (N·m)", a["couple_crete_Nm"], tau))
    ss["geometrie"] = {"bras_levier_mm": r * 1000.0, "force_N": f, "ouverture_mm": p.get("ouverture_mm")}
    ss["consommateurs"].append(consommateur_actionneur("actionneur de pince", a, q, tau, 1.0))
    return ss


def dimensionner_rotation(p: dict[str, Any], tension_bus: float = 12.0) -> dict[str, Any]:
    """Rotation continue (tambour, ventilateur, broyeur…) : motoréducteur dont le point continu tient couple et vitesse."""
    ss = sous_systeme(p.get("id", "rotation"), "rotation_continue")
    n = float(p.get("vitesse_tr_min") or 60.0)
    tau = float(p.get("couple_Nm") or (float(p.get("puissance_W") or 2.0) / (n * 2 * math.pi / 60)))
    q = int(p.get("quantite") or 1)
    best = None
    for mot in sorted(cat.MOTOREDUCTEURS, key=lambda m: m["masse_g"]):
        pc = point_moteur_cc(mot, tau, tension_moteur(mot, tension_bus))
        if pc["vitesse_tr_min"] >= n and tau <= mot["couple_continu_max_Nm"] and pc["fraction_bloque"] <= 0.35:
            best = (mot, pc)
            break
        ss["ecartes"].append({"ref": mot["ref"], "raison": f"{pc['vitesse_tr_min']:.0f} tr/min à {tau:.2f} N·m"})
    if best is None:
        ss["faisable"], ss["ecart"] = False, f"aucun motoréducteur ne tient {tau:.2f} N·m à {n:.0f} tr/min"
        return ss
    mot, pc = best
    ss["ecartes"] = ss["ecartes"][-5:]
    ss["composants"].append(composant("motoréducteur", mot, q, "motoreducteur"))
    ss["calculs"] += [calcul("couple requis", tau, "N·m", "P / ω si la puissance est donnée"),
                      calcul("vitesse en charge", pc["vitesse_tr_min"], "tr/min", "ω0 (1 − τ/τs)")]
    ss["verifications"].append(verif("vitesse en charge ≥ demandée (tr/min)", pc["vitesse_tr_min"], n))
    v_m = tension_moteur(mot, tension_bus)
    i_pk = point_moteur_cc(mot, 2 * tau, v_m)["courant_A"]
    ss["consommateurs"].append(consommateur("motoréducteur", q, (0.0, mot["tension_V"] * 1.1), pc["courant_A"], i_pk, {"pwm": 1, "gpio": 1},
                                            pilote="cc", puissance_moyenne_W=v_m * pc["courant_A"], puissance_crete_W=v_m * i_pk))
    return ss


def dimensionner_pompage(p: dict[str, Any]) -> dict[str, Any]:
    """Pompe : la plus légère dont la courbe (droite entre débit à refoulement nul et hauteur max) passe au-dessus du point
    demandé ; puissance hydraulique ρ g H Q."""
    ss = sous_systeme(p.get("id", "pompage"), "pompage")
    q = float(p.get("debit_l_min") or 1.0)
    h = float(p.get("hauteur_m") or 1.0)
    best = None
    for pm in sorted(cat.POMPES, key=lambda x: x["masse_g"]):
        q_dispo = pm["debit_l_min"] * max(0.0, 1.0 - h / pm["hauteur_max_m"])
        if q_dispo >= q:
            best = (pm, q_dispo)
            break
        ss["ecartes"].append({"ref": pm["ref"], "raison": f"{q_dispo:.2f} L/min à {h} m < {q}"})
    if best is None:
        ss["faisable"], ss["ecart"] = False, f"aucune pompe ne tient {q} L/min à {h} m"
        return ss
    pm, q_dispo = best
    ss["composants"].append(composant("pompe", pm, int(p.get("quantite") or 1)))
    ss["calculs"] += [calcul("puissance hydraulique", 1000 * G * h * q / 60000.0, "W", "ρ g H Q"),
                      calcul("débit au point de fonctionnement", q_dispo, "L/min", "Q0 (1 − H/Hmax)")]
    ss["verifications"].append(verif("débit disponible ≥ demandé (L/min)", q_dispo, q))
    ss["consommateurs"].append(consommateur("pompe", int(p.get("quantite") or 1), (pm["tension_V"] * 0.9, pm["tension_V"] * 1.1),
                                            pm["courant_A"], pm["courant_A"] * 1.5, {"pwm": 1}, pilote="cc",
                                            puissance_moyenne_W=pm["tension_V"] * pm["courant_A"], puissance_crete_W=pm["tension_V"] * pm["courant_A"] * 1.5))
    return ss


def dimensionner_eclairage(p: dict[str, Any]) -> dict[str, Any]:
    ss = sous_systeme(p.get("id", "eclairage"), "eclairage")
    n = int(p.get("nombre_led") or 30)
    ruban = next(i for i in cat.INTERFACES if i["role"] == "led")
    ss["composants"].append(composant("ruban LED adressable", {**ruban, "masse_g": ruban["masse_g_par_led"] * n}, 1, None, nombre_led=n))
    i_max = n * ruban["courant_A_par_led"]
    ss["calculs"].append(calcul("courant maximal (blanc plein)", i_max, "A", "n × 60 mA"))
    ss["consommateurs"].append(consommateur("ruban LED", 1, (4.5, 5.3), i_max * 0.3, i_max, {"gpio": 1}, rail="5V"))
    ss["consommateurs"][-1].update(signaux_noms=ruban.get("signaux_noms") or {}, ref=ruban["ref"], nombre_led=n)
    return ss


# --------------------------------------------------------------------------- actionneurs : liste commune

def candidats_actionneurs(tension_bus: float | None = None) -> list[dict[str, Any]]:
    """Tous les actionneurs rotatifs du catalogue ramenés à une même fiche de sortie : couple de crête et continu, vitesse à
    vide et sous couple nominal (°/s), résolution, masse, alimentation, signal. Familles : servos (crête = 50 % du blocage,
    continu = 30 %), actionneurs robotiques CAN seuls ou suivis d'un étage externe (courroie ou bielle), pas à pas suivis
    d'un réducteur planétaire (couple utile 0,7 × maintien sous la vitesse de coin)."""
    out: list[dict[str, Any]] = []
    for s in cat.SERVOS:
        v0 = 60.0 / s["vitesse_s_60deg"]
        out.append({"ref": s["ref"], "famille": "servo", "couple_crete_Nm": 0.5 * s["couple_bloque_Nm"],
                    "couple_continu_Nm": 0.3 * s["couple_bloque_Nm"], "vitesse_vide_deg_s": v0, "vitesse_nominale_deg_s": 0.7 * v0,
                    "resolution_deg": s["resolution_deg"], "masse_g": s["masse_g"], "enveloppe_mm": s["enveloppe_mm"],
                    "tension_V": s["tension_V"], "tension_nominale_V": s.get("tension_couple_V"), "signal": s.get("signal", "pwm"),
                    "courant_crete_A": s["courant_bloque_A"], "courant_nominal_A": 0.3 * s["courant_bloque_A"],
                    "source": s["source"], "verifie": s.get("verifie", False), "article": s})
    for a in cat.ACTIONNEURS_ROBOTIQUES:
        k_v = min(1.0, (tension_bus or a["tension_nominale_V"]) / a["tension_nominale_V"])   # vitesse ∝ tension
        for r, eta in cat.ETAGES_EXTERNES:
            m_etage = 0.0 if r == 1 else 60.0 + 0.1 * a["masse_g"]      # poulies, courroie, palier (estimation)
            out.append({"ref": a["ref"] + ("" if r == 1 else f" + étage externe {r:g}:1"), "famille": "robotique",
                        "couple_crete_Nm": a["couple_crete_Nm"] * r * eta, "couple_continu_Nm": a["couple_nominal_Nm"] * r * eta,
                        "vitesse_vide_deg_s": a["vitesse_vide_tr_min"] * 6.0 / r * k_v,
                        "vitesse_nominale_deg_s": a["vitesse_nominale_tr_min"] * 6.0 / r * k_v,
                        "resolution_deg": 360.0 / 2 ** 14 / a["rapport"] / r, "masse_g": a["masse_g"] + m_etage,
                        "enveloppe_mm": [a["enveloppe_mm"][0], a["enveloppe_mm"][0], a["enveloppe_mm"][1]],
                        "tension_V": a["tension_V"], "tension_nominale_V": a["tension_nominale_V"], "signal": "can",
                        "courant_crete_A": a["courant_crete_A"], "courant_nominal_A": a["courant_nominal_A"],
                        "rapport_externe": r, "rendement_externe": eta, "rapport_interne": a["rapport"],
                        "km_Nm_racine_W": a.get("km_Nm_racine_W"),
                        "source": a["source"], "verifie": a["verifie"] and r == 1, "article": a})
    for mot in cat.PAS_A_PAS:
        for red in cat.REDUCTEURS_PLANETAIRES:
            if ("NEMA 17" in mot["ref"]) != (red["pour"] == "NEMA 17"):
                continue
            t = min(0.7 * mot["couple_maintien_Nm"] * red["rapport"] * red["rendement"], red["couple_sortie_max_Nm"])
            v = 600.0 / red["rapport"] * 6.0
            out.append({"ref": f"{mot['ref']} + {red['ref']}", "famille": "pas_a_pas", "couple_crete_Nm": t, "couple_continu_Nm": 0.8 * t,
                        "vitesse_vide_deg_s": v, "vitesse_nominale_deg_s": v, "resolution_deg": mot["pas_deg"] / 16 / red["rapport"],
                        "masse_g": mot["masse_g"] + red["masse_g"],
                        "enveloppe_mm": [mot["enveloppe_mm"][0], mot["enveloppe_mm"][1], mot["enveloppe_mm"][2] + red["longueur_mm"]],
                        "tension_V": [8.0, 48.0], "tension_nominale_V": None, "signal": "pas_a_pas",
                        "courant_crete_A": mot["courant_A"], "courant_nominal_A": 0.7 * mot["courant_A"],
                        "source": mot["source"], "verifie": False, "article": mot, "pas_a_pas": mot})
    return out


def consommateur_actionneur(nom: str, a: dict[str, Any], quantite: int, couple_crete_Nm: float, puissance_moyenne_W: float) -> dict[str, Any]:
    """Charge électrique d'un actionneur de la liste commune : courant de crête au prorata du couple de crête demandé."""
    frac = min(1.0, max(0.2, couple_crete_Nm / max(a["couple_crete_Nm"], 1e-9)))
    if a["famille"] == "robotique":
        v = a["tension_nominale_V"]
        # contrôleur intégré à découpage : la puissance tirée ne dépend pas de la tension du bus (donnée en W)
        return consommateur(nom, quantite, tuple(a["tension_V"]), puissance_moyenne_W / v, a["courant_crete_A"] * frac, {"can": 1},
                            rail="bus", tension_nominale_V=v, puissance_moyenne_W=puissance_moyenne_W,
                            puissance_crete_W=a["courant_crete_A"] * frac * v)
    if a["famille"] == "pas_a_pas":
        m = a["pas_a_pas"]
        return consommateur(nom, quantite, (8.0, 48.0), 0.7 * m["courant_A"], m["courant_A"], {"gpio": 3}, pilote="pas_a_pas",
                            puissance_moyenne_W=puissance_moyenne_W + m["courant_A"] ** 2 * m.get("resistance_ohm", 1.5) * 2 * 0.7,
                            puissance_crete_W=puissance_moyenne_W * 3 + m["courant_A"] ** 2 * m.get("resistance_ohm", 1.5) * 2)
    sig = "uart_bus" if a["signal"] == "uart_bus" else "pwm"
    return consommateur(nom, quantite, tuple(a["tension_V"]), max(0.3 * a["courant_crete_A"] * frac, puissance_moyenne_W / a["tension_V"][0]),
                        a["courant_crete_A"] * frac, {sig: 1}, rail="servo", tension_nominale_V=a.get("tension_nominale_V"))


def choisir_actionneur(couple_crete_Nm: float, couple_continu_Nm: float, vitesse_deg_s: float, vitesse_sous_charge_deg_s: float,
                       candidats: list[dict[str, Any]], resolution_max_deg: float = 360.0, marge: float = 1.2,
                       ecartes: list[dict[str, Any]] | None = None, nom: str = "") -> dict[str, Any] | None:
    """Le plus léger qui tient le couple de crête (× marge), le couple continu, la vitesse à faible charge (≤ 80 % de la
    vitesse à vide) et la vitesse sous charge (≤ vitesse au couple nominal) ; à masse égale, le plus de couple."""
    for a in sorted(candidats, key=lambda a: (a["masse_g"], -a["couple_crete_Nm"])):
        raisons = []
        if a["couple_crete_Nm"] < couple_crete_Nm * marge:
            raisons.append(f"crête {a['couple_crete_Nm']:.1f} N·m < {couple_crete_Nm * marge:.1f}")
        if a["couple_continu_Nm"] < couple_continu_Nm:
            raisons.append(f"continu {a['couple_continu_Nm']:.1f} N·m < {couple_continu_Nm:.1f}")
        if 0.8 * a["vitesse_vide_deg_s"] < vitesse_deg_s:
            raisons.append(f"80 % de la vitesse à vide {0.8 * a['vitesse_vide_deg_s']:.0f}°/s < {vitesse_deg_s:.0f}")
        if a["vitesse_nominale_deg_s"] < vitesse_sous_charge_deg_s:
            raisons.append(f"vitesse au couple nominal {a['vitesse_nominale_deg_s']:.0f}°/s < {vitesse_sous_charge_deg_s:.0f}")
        if a["resolution_deg"] > resolution_max_deg:
            raisons.append(f"résolution {a['resolution_deg']:.3f}° > {resolution_max_deg:.3f}")
        if not raisons:
            return a
        if ecartes is not None and a["couple_crete_Nm"] >= 0.5 * couple_crete_Nm:
            ecartes.append({"ref": a["ref"], "raison": f"{nom} : " + " ; ".join(raisons)})
    return None


# --------------------------------------------------------------------------- locomotion à pattes

# 6061-T6 : Re 276, Rm 310 MPa, E 68,9 GPa ; résistance à la fatigue en flexion rotative 96,5 MPa à 5·10⁸ cycles
# (ASM Handbook vol. 2 ; l'aluminium n'a pas de limite d'endurance vraie : la valeur à 5·10⁸ couvre des années de marche)
ALU_6061 = {"rho_kg_m3": 2700.0, "limite_MPa": 276.0, "rupture_MPa": 310.0, "module_GPa": 68.9, "fatigue_MPa": 96.5,
            "nom": "aluminium 6061-T6"}
COEF_FATIGUE = 1.5            # coefficient de sécurité de Goodman en fatigue
FIABILITE_FATIGUE = 0.814     # facteur de Marin ke à 99 % de fiabilité (Shigley, tableau 6-5)
FLECHE_MAX = 0.01             # flèche d'un segment ≤ 1 % de sa longueur : erreur de pose du pied tenue sous la charge


def _marin(d_m: float) -> float:
    """Facteurs de Marin d'un tube usiné en flexion (Shigley, éq. 6-19 et 6-20) : état de surface ka = 4,51 Rm^−0,265
    (usiné), dimension kb = 1,24 d^−0,107 (2,79 ≤ d ≤ 51 mm, 1,51 d^−0,157 au-delà), fiabilité ke."""
    ka = 4.51 * ALU_6061["rupture_MPa"] ** -0.265
    dm = d_m * 1000.0
    kb = 1.24 * dm ** -0.107 if dm <= 51 else 1.51 * dm ** -0.157
    return ka * min(1.0, kb) * FIABILITE_FATIGUE


def tube_flexion(moment_Nm: float, longueur_m: float, coef_securite: float = 2.5, d_min_mm: float = 20.0) -> dict[str, float]:
    """Tube rond d'aluminium 6061-T6, paroi D/10, dimensionné par le plus exigeant de trois critères :
    - statique : W = π D³ (1 − 0,8⁴) / 32 ≥ M × s / Re ;
    - fatigue : le moment va de 0 à M à chaque pas (σa = σm = σ/2), droite de Goodman σa/Se + σm/Rm ≤ 1/n, Se corrigée
      par les facteurs de Marin ;
    - raideur : flèche du segment en console sous la force équivalente M/L, δ = M L² / (3 E I) ≤ 1 % de L."""
    k_w = math.pi * (1 - 0.8 ** 4) / 32          # W = k_w D³
    k_i = math.pi * (1 - 0.8 ** 4) / 64          # I = k_i D⁴
    d_stat = (moment_Nm * coef_securite / (ALU_6061["limite_MPa"] * 1e6) / k_w) ** (1 / 3)
    d_fat = d_stat
    for _ in range(30):                          # Se dépend du diamètre (kb) : point fixe
        se = _marin(d_fat) * ALU_6061["fatigue_MPa"] * 1e6
        d_new = (moment_Nm / 2 * COEF_FATIGUE * (1 / se + 1 / (ALU_6061["rupture_MPa"] * 1e6)) / k_w) ** (1 / 3)
        if abs(d_new - d_fat) < 1e-7:
            break
        d_fat = d_new
    d_raid = (moment_Nm * longueur_m / (3 * ALU_6061["module_GPa"] * 1e9 * k_i * FLECHE_MAX)) ** 0.25
    d = max(d_min_mm / 1000.0, d_stat, d_fat, d_raid)
    d = math.ceil(d * 1e4 - 1e-9) / 1e4          # cote au dixième de millimètre supérieur : tout se calcule sur elle
    critere = max((("statique", d_stat), ("fatigue", d_fat), ("raideur", d_raid), ("minimum", d_min_mm / 1000.0)),
                  key=lambda x: x[1])[0]
    masse = ALU_6061["rho_kg_m3"] * math.pi / 4 * (d ** 2 - (0.8 * d) ** 2) * longueur_m
    sigma = moment_Nm / (k_w * d ** 3)
    se = _marin(d) * ALU_6061["fatigue_MPa"] * 1e6
    goodman = (sigma / 2) / se + (sigma / 2) / (ALU_6061["rupture_MPa"] * 1e6)
    fleche = moment_Nm * longueur_m ** 2 / (3 * ALU_6061["module_GPa"] * 1e9 * k_i * d ** 4)
    return {"diametre_mm": round(d * 1000, 1), "paroi_mm": round(d * 100, 1), "masse_g": masse * 1000.0,
            "contrainte_MPa": sigma / 1e6, "critere": critere, "endurance_corrigee_MPa": round(se / 1e6, 1),
            "goodman": round(goodman, 4), "coef_fatigue": round(1 / goodman, 2) if goodman else None,
            "fleche_mm": round(fleche * 1000, 3), "fleche_relative": round(fleche / longueur_m, 5) if longueur_m else 0.0}


def profile_de_bras(longueurs_m: list[float], couples_Nm: list[float], fleche_max_mm: float,
                    facteur_dynamique: float = 1.5) -> dict[str, Any]:
    """Profilé carré d'aluminium 6061-T6 (paroi c/15, celui que la mise en volume pose) commun aux segments d'un bras :
    cote c la plus petite qui tient, sur le segment le plus chargé, la contrainte (Re/2,5 sous le couple dynamique), la
    fatigue (moment de 0 à la crête à chaque mouvement, Goodman, Marin avec le diamètre équivalent 0,808 c) et la flèche
    au bout, bras tendu sous la charge statique (couple / facteur dynamique). Chaque segment est une console qui porte à
    son bout le moment M0 de la racine suivante et une force P = (M_racine − M0)/L (son propre poids ramené au bout, du
    côté de la sécurité) : δ = P L³/3EI + M0 L²/2EI, et sa pente P L²/2EI + M0 L/EI fait tourner tout ce qui suit."""
    e = ALU_6061["module_GPa"] * 1e9
    n = len(longueurs_m)
    m_stat = [c / facteur_dynamique for c in couples_Nm[:n]] + [0.0]

    def inertie(c):
        return (c ** 4 - (c * 13 / 15) ** 4) / 12

    def fleche(c):
        ei = e * inertie(c)
        total = 0.0
        for j in range(n):
            L = longueurs_m[j]
            m0 = m_stat[j + 1] if j + 1 < n else 0.0
            P = max(0.0, m_stat[j] - m0) / L if L > 0 else 0.0
            total += P * L ** 3 / (3 * ei) + m0 * L ** 2 / (2 * ei)
            total += (P * L ** 2 / (2 * ei) + m0 * L / ei) * sum(longueurs_m[j + 1:])
        return total * 1000.0

    m_max = max(couples_Nm) if couples_Nm else 0.0
    rm, re = ALU_6061["rupture_MPa"] * 1e6, ALU_6061["limite_MPa"] * 1e6

    def tient(c):
        w = 2 * inertie(c) / c
        sigma = m_max / w
        se = _marin(0.808 * c) * ALU_6061["fatigue_MPa"] * 1e6
        good = (sigma / 2) / se + (sigma / 2) / rm
        return sigma <= re / 2.5 and (good <= 1 / COEF_FATIGUE) and fleche(c) <= fleche_max_mm, sigma, good

    c = 0.004
    while not tient(c)[0] and c < 0.2:
        c += 0.0001
    ok, sigma, good = tient(c)
    aire = c ** 2 - (c * 13 / 15) ** 2
    lin = math.ceil(aire * ALU_6061["rho_kg_m3"] * 100 - 1e-9) / 100        # g/mm, au centième supérieur
    return {"cote_mm": round(c * 1000, 1), "paroi_mm": round(c * 1000 / 15, 2), "masse_lineique_g_mm": lin,
            "contrainte_MPa": round(sigma / 1e6, 2), "goodman": round(good, 4),
            "coef_fatigue": round(1 / good, 2) if good else 99.0, "fleche_bout_mm": round(fleche(c), 3), "tient": ok}


ARTICULATIONS_DE_PATTE = {
    6: ["hanche_lacet", "hanche_roulis", "hanche_tangage", "genou", "cheville_tangage", "cheville_roulis"],
    5: ["hanche_roulis", "hanche_tangage", "genou", "cheville_tangage", "cheville_roulis"],
    4: ["hanche_roulis", "hanche_tangage", "genou", "cheville_tangage"],
    3: ["hanche_roulis", "hanche_tangage", "genou"],
    2: ["hanche_tangage", "genou"],
}


MARGE_THERMIQUE_MESURE = 1.0              # couple continu ≥ couple efficace mesuré en marche simulée (même critère que la vérification)


def dimensionner_locomotion_pattes(p: dict[str, Any], masse_totale_g: float, tension_bus: float = 48.0) -> dict[str, Any]:
    """Marche sur pattes (bipède, quadrupède, hexapode) : géométrie anthropométrique (Winter) ou de quadrupède, cas de charge
    par articulation (appui en marche avec facteur dynamique, relevé d'accroupi, montée de marche, poussée de cheville,
    équilibre latéral, balancement de la jambe libre), vitesses angulaires tirées de la longueur de foulée d'Alexander
    (λ/h = 2,3 Fr^0,3) ; chaque articulation reçoit l'actionneur le plus léger qui tient crête, continu et vitesses ; les
    segments sont des tubes d'aluminium dimensionnés en flexion ; la masse revient dans la boucle du projet."""
    ss = sous_systeme(p.get("id", "locomotion"), "locomotion_pattes")
    hyp = ss["hypotheses"]
    n_p = max(2, int(p.get("nombre_pattes") or 2))
    bipede = n_p == 2
    M = masse_totale_g / 1000.0
    H = float(p.get("hauteur_mm") or 0.0) / 1000.0
    if H <= 0:
        H = 1.0 if bipede else 0.5
        hyp.append(f"hauteur de {H:g} m (non fixée)")
    n_art = int(p.get("articulations_par_patte") or (6 if bipede else 3))
    n_art = min(6, max(2, n_art))
    noms = ARTICULATIONS_DE_PATTE[n_art]
    if bipede and not {"cheville_tangage", "cheville_roulis"} <= set(noms):
        ss["faisable"] = False
        ss["ecart"] = (f"bipède à {n_art} articulations par jambe : sans cheville en tangage et en roulis, le centre de pression "
                       "ne peut pas être déplacé sous le pied et l'équilibre statique est impossible (au moins 5 par jambe)")
        return ss
    if bipede and "hanche_lacet" not in noms:
        hyp.append("sans lacet de hanche, le bipède ne tourne qu'en faisant glisser ses pieds (virages lents)")
    v = float(p.get("vitesse_marche_m_s") or 0.0)
    if v <= 0:
        v = 0.5 if bipede else 0.8
        hyp.append(f"vitesse de marche {v} m/s (non fixée)")
    # géométrie : hauteur de hanche au-dessus de la cheville, genou fléchi au repos de θ0
    theta0 = math.radians(20.0 if bipede else 70.0)
    if bipede:
        h = (0.530 - 0.039) * H                      # Winter : grand trochanter 0,530 H, malléole 0,039 H
        pied_l, pied_w = 0.152 * H, 0.055 * H
        demi_hanches = 0.05 * H
        hyp.append("segments du bipède tirés des proportions humaines (Winter) : hanche-cheville 0,491 H, pied 0,152 H × 0,055 H, "
                   "articulations de hanche écartées de 0,1 H ; genou fléchi de 20° en appui")
    else:
        h = 0.9 * H
        pied_l, pied_w = 0.0, 0.0
        demi_hanches = 0.0
        hyp.append("quadrupède/hexapode : hanche à 0,9 H, pattes à pied ponctuel, genou fléchi de 70° (posture usuelle des "
                   "robots à pattes : marge de débattement et absorption)")
    l = h / (2 * math.cos(theta0 / 2))               # cuisse = tibia
    if p.get("longueur_patte_mm"):
        l = float(p["longueur_patte_mm"]) / 2000.0
    if not bipede and any(n.startswith("cheville") for n in noms):
        pied_l, pied_w = 0.25 * l, 0.15 * l         # une cheville n'a de sens qu'avec un pied : petit pied plat
        hyp.append("pattes à cheville : pied plat de 0,25 × 0,15 longueur de segment")
    n_appui = 1 if bipede else n_p / 2               # bipède en simple appui ; quadrupède au trot (diagonales)
    fr = v ** 2 / (G * h)
    fr_max = 0.5 if bipede else 1.0                  # transition marche-course du bipède ; trot du quadrupède
    k_dyn = 1.5 + max(0.0, fr - 0.25) * 4.0 / 3.0
    hyp.append("pic d'effort au sol 1,5 × le poids réparti sur les pattes en appui jusqu'à Fr 0,25, puis croissant jusqu'à "
               "2,5 × à Fr 1 (impacts du trot)")
    ss["calculs"].append(calcul("nombre de Froude", fr, "", "v² / (g h)"))
    ss["calculs"].append(calcul("facteur dynamique de l'effort au sol", k_dyn, "", "1,5 + 4/3 × max(0, Fr − 0,25)"))
    ss["verifications"].append(verif(f"Froude ≤ {fr_max:g} ({'marche' if bipede else 'trot'}, allure couverte par le modèle)", fr, fr_max, "<="))
    ss["vitesse_m_s"] = v
    foulee = 2.3 * h * fr ** 0.3
    T = foulee / v
    beta = 0.6 if bipede else 0.5                    # facteur d'appui : marche bipède 0,6 ; trot 0,5
    t_vol = (1 - beta) * T
    d_hanche = 2 * math.asin(min(0.95, beta * foulee / (2 * 2 * l * math.cos(theta0 / 2))))
    # flexion de genou en phase aérienne : raccourcir la patte de 10 % de h pour dégager le pied
    c = 0.1 * h
    cos_k = max(-1.0, min(1.0, math.cos(theta0 / 2) - c / (2 * l)))
    theta_k = 2 * math.acos(cos_k)
    w_hanche = math.degrees(math.pi * d_hanche / (2 * t_vol))
    w_genou = math.degrees(math.pi * (theta_k - theta0) / t_vol)
    w_appui = math.degrees(d_hanche / (beta * T))
    ss["calculs"] += [calcul("foulée", foulee, "m", "2,3 h Fr^0,3 (Alexander)"), calcul("période du cycle", T, "s", "λ / v"),
                      calcul("débattement de hanche en appui", math.degrees(d_hanche), "°", "2 asin(β λ / 2 / longueur de patte)"),
                      calcul("vitesse de hanche en phase aérienne", w_hanche, "°/s", "π Δ / (2 t_aérien)"),
                      calcul("vitesse de genou en phase aérienne", w_genou, "°/s", "π (θk − θ0) / t_aérien"),
                      calcul("longueur de cuisse et de tibia", l * 1000, "mm", "h / (2 cos(θ0/2))")]
    F = M * G / n_appui * k_dyn
    F_stat = M * G / n_appui
    # cas de charge du genou (et de la hanche en tangage) : bras de levier l sin(θ/2) entre l'articulation et la réaction
    cas_genou = {"appui en marche": F * l * math.sin((theta0 + math.radians(15)) / 2)}
    if bipede:
        cas_genou["relevé d'accroupi (genoux à 90°, deux pattes)"] = 1.2 * M * G / 2 * l * math.sin(math.radians(45))
    else:
        cas_genou["relevé depuis le sol (genoux à 120°, toutes les pattes)"] = 1.2 * M * G / n_p * l * math.sin(math.radians(60))
    genou_max = theta_k
    if p.get("hauteur_marche_mm"):
        hm = float(p["hauteur_marche_mm"]) / 1000.0
        ck = math.cos(theta0 / 2) - hm / (2 * l)
        if ck <= 0.05:
            ss["faisable"] = False
            ss["ecart"] = f"marche de {hm * 1000:.0f} mm plus haute que ce que la patte ({2 * l * 1000:.0f} mm) peut franchir"
            return ss
        th = 2 * math.acos(ck)
        genou_max = max(genou_max, th)
        cas_genou[f"montée d'une marche de {hm * 1000:.0f} mm (genou à {math.degrees(th):.0f}°)"] = 1.2 * M * G * l * math.sin(th / 2)
    tau_genou = max(cas_genou.values())
    for k, t in cas_genou.items():
        ss["calculs"].append(calcul(f"couple de genou — {k}", t, "N·m", "F × l sin(θ/2)"))
    cont_genou = F_stat * l * math.sin((theta0 + math.radians(15)) / 2)
    besoins = {}
    besoins["genou"] = (tau_genou, cont_genou, w_genou, w_appui)
    besoins["cheville_tangage"] = (F * pied_l * 0.75, F_stat * pied_l * 0.4, w_hanche, w_appui)
    besoins["cheville_roulis"] = (F * pied_w / 2, F_stat * pied_w / 4, w_hanche * 0.5, w_appui * 0.5)
    roulis_levier = demi_hanches if bipede else 0.25 * 2 * l
    besoins["hanche_roulis"] = (F * roulis_levier, F_stat * roulis_levier * 0.5, w_hanche * 0.5, w_appui * 0.5)
    besoins["hanche_lacet"] = (0.6 * F * pied_l / 3, 0.6 * F_stat * pied_l / 6, w_hanche * 0.5, w_appui * 0.5)
    if bipede:
        hyp.append("cheville : centre de pression au bord avant du pied (0,75 × longueur) en poussée ; lacet de hanche : "
                   "frottement 0,6 au rayon équivalent L/3")
    else:
        hyp.append("abduction de hanche : pied placé à ±0,25 × longueur de patte de la verticale de la hanche")
    # mesures de la marche simulée (engineering_dynamique) d'une conception précédente : chaque besoin articulaire
    # devient au moins ce que le robot a réellement demandé (crête utile, couple efficace pour la thermique,
    # vitesse), et le coût de transport mesuré remplace l'hypothèse
    mes = p.get("mesures_dynamiques") or {}
    couples_mes = mes.get("articulations") or {}
    if couples_mes:
        hyp.append("besoins articulaires relevés au moins aux couples et vitesses mesurés en marche simulée (MuJoCo) "
                   "sur la conception précédente")

    def avec_mesure(nom, b):
        cm = couples_mes.get(nom)
        if not cm:
            return b
        return (max(b[0], float(cm.get("couple_crete_utile_Nm") or 0.0)),
                max(b[1], MARGE_THERMIQUE_MESURE * float(cm.get("couple_efficace_Nm") or 0.0)),
                max(b[2], float(cm.get("vitesse_max_deg_s") or 0.0)), b[3])
    besoins = {k: avec_mesure(k, b) for k, b in besoins.items()}
    # le bus de la conception mesurée : les premiers tours de la boucle du projet (bus provisoire bas) ne doivent pas
    # écarter les actionneurs que la mesure exige
    cands = candidats_actionneurs(max(tension_bus, float(mes.get("tension_bus_V") or 0.0)))
    choix: dict[str, dict[str, Any]] = {}
    masse_jambe = 0.0
    tubes = []
    ordre = [n for n in reversed(noms) if n != "hanche_tangage"] + (["hanche_tangage"] if "hanche_tangage" in noms else [])
    for nom in ordre:
        if nom == "hanche_tangage":
            # appui (même bras de levier que le genou en marche) ou balancement de la jambe libre (masse au milieu)
            alpha = d_hanche / 2 * (math.pi / t_vol) ** 2
            I = masse_jambe / 1000.0 * l ** 2
            balancement = masse_jambe / 1000.0 * G * l * math.sin(d_hanche / 2) + I * alpha
            besoins[nom] = avec_mesure(nom, (max(cas_genou["appui en marche"], balancement), cont_genou, w_hanche, w_appui))
            ss["calculs"].append(calcul("couple de hanche — balancement de la jambe libre", balancement, "N·m", "m g l sin(Δ/2) + I α"))
        tc, tn, w, wa = besoins[nom]
        a = choisir_actionneur(tc, tn, w, wa, cands, ecartes=ss["ecartes"], nom=nom)
        if a is None:
            ss["faisable"] = False
            ss["ecart"] = (f"{nom} : aucun actionneur ne tient {tc * 1.2:.1f} N·m de crête, {tn:.1f} N·m en continu et "
                           f"{w:.0f}°/s (robot de {M:.1f} kg, patte de {2 * l * 1000:.0f} mm)")
            return ss
        choix[nom] = {"act": a, "crete": tc, "continu": tn, "vitesse": w}
        if nom != "hanche_tangage":
            masse_jambe += a["masse_g"] if nom not in ("hanche_lacet", "hanche_roulis") else 0.0
    # segments : la cuisse porte le plus grand des couples de hanche et de genou, le tibia celui du genou et de la cheville
    t_cuisse = tube_flexion(max(choix["genou"]["crete"], choix.get("hanche_tangage", choix["genou"])["crete"]), l)
    t_tibia = tube_flexion(max(choix["genou"]["crete"], choix.get("cheville_tangage", {"crete": 0})["crete"]), l)
    m_seg = (t_cuisse["masse_g"] + t_tibia["masse_g"]) * 1.4         # tubes + flasques et chapes d'articulation (× 1,4)
    m_pied = ALU_6061["rho_kg_m3"] * pied_l * pied_w * 0.006 * 1000.0 if bipede else 30.0   # semelle de 6 mm
    ss["masse_segments_g"] = round(n_p * (m_seg + m_pied), 1)
    # géométrie retenue par le calcul : la mise en volume la reprend telle quelle (aucune cote redevinée)
    ss["geometrie"] = {"nombre_pattes": n_p, "bipede": bipede, "hauteur_mm": round(H * 1000, 1), "articulations": list(noms),
                       "genou_repos_deg": round(math.degrees(theta0), 3), "hanche_cheville_mm": round(h * 1000, 1),
                       "ecart_hanches_mm": round(2 * demi_hanches * 1000, 1), "longueur_segment_mm": round(l * 1000, 1),
                       "pied_mm": [round(pied_l * 1000, 1), round(pied_w * 1000, 1)], "cheville_dans_pied": 0.25,
                       "epaisseur_semelle_mm": 6.0, "debattement_hanche_deg": round(math.degrees(d_hanche), 2),
                       "genou_max_deg": round(math.degrees(genou_max), 2)}
    ss["segments"] = {"cuisse": t_cuisse, "tibia": t_tibia, "longueur_mm": round(l * 1000, 1), "matiere": ALU_6061["nom"],
                      "pied_mm": [round(pied_l * 1000), round(pied_w * 1000)] if bipede else None}
    ss["calculs"].append(calcul("tube de cuisse (Ø extérieur)", t_cuisse["diametre_mm"], "mm", "W = M s / Re, s = 2,5"))
    ss["verifications"].append(verif("contrainte de flexion de la cuisse ≤ Re / 2,5 (MPa)", t_cuisse["contrainte_MPa"],
                                     ALU_6061["limite_MPa"] / 2.5, "<="))
    for nom_s, t_s in (("cuisse", t_cuisse), ("tibia", t_tibia)):
        ss["verifications"].append(verif(f"fatigue du tube de {nom_s} (Goodman, 0 → crête à chaque pas) : sécurité ≥ {COEF_FATIGUE:g}",
                                         t_s["coef_fatigue"] or 0.0, COEF_FATIGUE))
        ss["verifications"].append(verif(f"flèche du tube de {nom_s} sous le couple de crête ≤ {100 * FLECHE_MAX:g} % de sa longueur (mm)",
                                         t_s["fleche_mm"], FLECHE_MAX * l * 1000.0, "<="))
    # énergie : coût de transport électrique (hypothèse) + veille de chaque actionneur
    if mes.get("cout_de_transport_actionneurs"):
        cot = float(mes["cout_de_transport_actionneurs"])
        hyp.append(f"coût de transport électrique {cot:.2f} mesuré en marche simulée (puissance mécanique + pertes Joule) "
                   "et 2 W de veille par actionneur")
    else:
        cot = 1.0
        hyp.append("coût de transport électrique 1,0 (robots marcheurs électriques publiés : 0,2 à 3) et 2 W de veille par actionneur")
    p_marche = cot * M * G * v
    n_act = n_p * len(noms)
    ss["calculs"].append(calcul("puissance de marche", p_marche, "W", "CoT × m g v"))
    for nom in noms:
        c_ = choix[nom]
        a = c_["act"]
        part = p_marche * (c_["continu"] / max(sum(choix[x]["continu"] for x in noms), 1e-9)) / n_p + 2.0
        ss["composants"].append(composant(f"actionneur {nom.replace('_', ' ')}", a["article"] | {"ref": a["ref"], "masse_g": a["masse_g"]},
                                          n_p, {"servo": "servomoteur", "pas_a_pas": "moteur_pas_a_pas"}.get(a["famille"], "moteur_brushless"),
                                          articulation=nom, couple_crete_requis_Nm=round(c_["crete"], 2),
                                          couple_continu_requis_Nm=round(c_["continu"], 2)))
        ss["verifications"].append(verif(f"{nom} : couple de crête disponible ≥ 1,2 × requis (N·m)", a["couple_crete_Nm"], 1.2 * c_["crete"]))
        ss["verifications"].append(verif(f"{nom} : couple continu disponible ≥ requis (N·m)", a["couple_continu_Nm"], c_["continu"]))
        ss["verifications"].append(verif(f"{nom} : 80 % de la vitesse à vide ≥ requise (°/s)", 0.8 * a["vitesse_vide_deg_s"], c_["vitesse"]))
        ss["consommateurs"].append(consommateur_actionneur(f"actionneur {nom.replace('_', ' ')}", a, n_p, c_["crete"], part))
        # à un instant, seules les pattes en appui portent l'effort de crête : la crête du bus en tient compte
        ss["consommateurs"][-1]["simultaneite"] = n_appui / n_p
    ss["nombre_actionneurs"] = n_act
    ss["calculs"].append(calcul("vitesse atteinte", v, "m/s", "vitesse de marche : vitesses et couples articulaires vérifiés à cette allure"))
    ss["calculs"].append(calcul("masse d'une jambe (actionneurs distaux + segments)", masse_jambe + m_seg + m_pied, "g", ""))
    return ss


DIMENSIONNEURS: dict[str, Callable[..., dict[str, Any]]] = {
    "vol_multirotor": dimensionner_vol, "roulage": dimensionner_roulage, "translation": dimensionner_translation,
    "articulation": dimensionner_articulation, "prehension": dimensionner_prehension, "rotation_continue": dimensionner_rotation,
    "pompage": dimensionner_pompage, "eclairage": dimensionner_eclairage,
    "locomotion_pattes": dimensionner_locomotion_pattes,
}
