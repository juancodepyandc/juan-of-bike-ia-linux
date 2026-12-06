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
                if s * p > 60:
                    ecartes.append({"ref": f"{cellule['ref']} {s}S", "raison": f"{s}S{p}P : pack de plus de 60 éléments"})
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
    tw_min = float(p.get("poussee_poids_min") or 2.0)
    autonomie = float(p.get("autonomie_min") or 0.0)
    charge = float(p.get("charge_utile_kg") or 0.0) * 1000.0
    d_max = p.get("diametre_helice_max_pouces")
    masse_struct_mesuree = p.get("masse_structure_mesuree_g")
    masse_max = float(p.get("masse_max_g") or 0.0) or None
    ss = sous_systeme(p.get("id", "vol"), "vol_multirotor")
    if not p.get("poussee_poids_min"):
        ss["hypotheses"].append("rapport poussée/poids minimal 2 (vol stable avec réserve de manœuvre et de vent)")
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
    """Tension vue par un moteur CC : celle du bus quand elle est dans sa plage d'emploi (80 à 110 % de sa tension),
    sinon 90 % de sa tension (le bus sera choisi pour elle : `fenetre_bus` l'impose ensuite)."""
    vn = m["tension_V"]
    return tension_bus if tension_bus and 0.8 * vn <= tension_bus <= 1.1 * vn else 0.9 * vn


def dimensionner_roulage(p: dict[str, Any], masse_totale_g: float, tension_bus: float = 12.0) -> dict[str, Any]:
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
    ss["consommateurs"].append(consommateur("motoréducteur de traction", n_mot, (0.0, mot["tension_V"] * 1.1), i_c, i_p,
                                            {"pwm": 1, "gpio": 1}, pilote="cc"))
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
            for mot in cat.PAS_A_PAS:
                for red in cat.REDUCTEURS_PLANETAIRES:
                    if ("NEMA 17" in mot["ref"]) != (red["pour"] == "NEMA 17"):
                        continue
                    t_sortie = min(0.7 * mot["couple_maintien_Nm"] * red["rapport"] * red["rendement"], red["couple_sortie_max_Nm"])
                    vit = 600.0 / red["rapport"] * 6.0                  # 600 tr/min moteur (sous la vitesse de coin) → °/s
                    if t_sortie >= tau and vit >= vitesse and mot["pas_deg"] / 16 / red["rapport"] <= res_max:
                        # « couple bloqué » équivalent : le critère commun (50 % du bloqué ≥ requis) devient t_sortie ≥ requis
                        act = {"ref": f"{mot['ref']} + {red['ref']}", "masse_g": mot["masse_g"] + red["masse_g"],
                               "couple_bloque_Nm": 2 * t_sortie, "resolution_deg": mot["pas_deg"] / 16 / red["rapport"],
                               "enveloppe_mm": [mot["enveloppe_mm"][0], mot["enveloppe_mm"][1], mot["enveloppe_mm"][2] + red["longueur_mm"]],
                               "trous": mot["trous"], "source": mot["source"], "verifie": False, "pas_a_pas": mot,
                               "vitesse_s_60deg": 60.0 / vit}
                        break
                if act:
                    break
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
            ss["faisable"] = False
            ss["ecart"] = f"axe de lacet : {tau_l:.2f} N·m, aucun servo"
            return ss
        choix.insert(0, {"k": -1, "act": base, "masse_g": base["masse_g"], "tau": tau_l, "l": 0.0})
        ss["calculs"].append(calcul("couple de l'axe de lacet", tau_l, "N·m", "J α × 1,5 + frottement"))
    resolution = max(c["act"].get("resolution_deg", 1.0) for c in choix)
    erreur_bout = portee * 1000 * math.radians(resolution) * (len(choix) ** 0.5)
    for i, c in enumerate(choix, 1):
        a = c["act"]
        ss["composants"].append(composant(f"actionneur de l'axe {i}", a, 1, "servomoteur" if "pas_a_pas" not in a else "moteur_pas_a_pas",
                                          axe=i, couple_requis_Nm=round(c["tau"], 3)))
        ss["calculs"].append(calcul(f"couple requis axe {i}", c["tau"], "N·m", "g × Σ m_i d_i × 1,5 (bras tendu)"))
        ss["verifications"].append(verif(f"axe {i} : 50 % du couple bloqué ≥ couple requis (N·m)", 0.5 * a["couple_bloque_Nm"], c["tau"]))
        if "pas_a_pas" in a:
            ss["consommateurs"].append(consommateur(f"axe {i} (pas à pas)", 1, (8.0, 48.0), 0.7 * a["pas_a_pas"]["courant_A"],
                                                    a["pas_a_pas"]["courant_A"], {"gpio": 3}, pilote="pas_a_pas",
                                                    **puissance_pas_a_pas(a["pas_a_pas"], c["tau"], math.radians(vitesse) / (2 * math.pi))))
        else:
            sig = "uart_bus" if a.get("signal") == "uart_bus" else "pwm"
            ss["consommateurs"].append(consommateur(f"servo axe {i} ({a['ref']})", 1, tuple(a["tension_V"]),
                                                    0.3 * a["courant_bloque_A"], a["courant_bloque_A"], {sig: 1}, rail="servo",
                                                    tension_nominale_V=a.get("tension_couple_V")))
    ss["longueurs_segments_mm"] = [round(l * 1000, 1) for l in longueurs]
    ss["calculs"].append(calcul("erreur de position au bout", erreur_bout, "mm", "L × résolution × √n"))
    if precision:
        ss["verifications"].append(verif("erreur au bout ≤ précision demandée (mm)", erreur_bout, float(precision), "<="))
    ss["masse_segments_g"] = round(lin * portee * 1000, 1)
    return ss


def dimensionner_prehension(p: dict[str, Any]) -> dict[str, Any]:
    """Pince : couple = F r / η × 1,5 (η 0,7 pour une transmission à biellette), tenu à 50 % du blocage du servo."""
    ss = sous_systeme(p.get("id", "prehension"), "prehension")
    f = float(p.get("force_N") or 10.0)
    r = float(p.get("bras_levier_mm") or 30.0) / 1000.0
    if not p.get("force_N"):
        ss["hypotheses"].append("force de serrage 10 N (non fixée)")
    tau = f * r / 0.7 * 1.5
    s = next((s for s in sorted(cat.SERVOS, key=lambda s: s["masse_g"]) if 0.5 * s["couple_bloque_Nm"] >= tau), None)
    if s is None:
        ss["faisable"], ss["ecart"] = False, f"pince : {tau:.2f} N·m, aucun servo"
        return ss
    ss["composants"].append(composant("servo de pince", s, 1, "servomoteur"))
    ss["calculs"].append(calcul("couple de serrage requis", tau, "N·m", "F r / η × 1,5"))
    ss["verifications"].append(verif("50 % du couple bloqué ≥ couple requis (N·m)", 0.5 * s["couple_bloque_Nm"], tau))
    sig = "uart_bus" if s.get("signal") == "uart_bus" else "pwm"
    ss["consommateurs"].append(consommateur("servo de pince", 1, tuple(s["tension_V"]), 0.3 * s["courant_bloque_A"],
                                            s["courant_bloque_A"], {sig: 1}, rail="servo",
                                            tension_nominale_V=s.get("tension_couple_V")))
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
    ss["consommateurs"].append(consommateur("motoréducteur", q, (0.0, mot["tension_V"] * 1.1), pc["courant_A"],
                                            point_moteur_cc(mot, 2 * tau, tension_moteur(mot, tension_bus))["courant_A"], {"pwm": 1, "gpio": 1}, pilote="cc"))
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
                                            pm["courant_A"], pm["courant_A"] * 1.5, {"pwm": 1}, pilote="cc"))
    return ss


def dimensionner_eclairage(p: dict[str, Any]) -> dict[str, Any]:
    ss = sous_systeme(p.get("id", "eclairage"), "eclairage")
    n = int(p.get("nombre_led") or 30)
    ruban = next(i for i in cat.INTERFACES if i["role"] == "led")
    ss["composants"].append(composant("ruban LED adressable", {**ruban, "masse_g": ruban["masse_g_par_led"] * n}, 1, None, nombre_led=n))
    i_max = n * ruban["courant_A_par_led"]
    ss["calculs"].append(calcul("courant maximal (blanc plein)", i_max, "A", "n × 60 mA"))
    ss["consommateurs"].append(consommateur("ruban LED", 1, (4.5, 5.3), i_max * 0.3, i_max, {"gpio": 1}, rail="5V"))
    return ss


DIMENSIONNEURS: dict[str, Callable[..., dict[str, Any]]] = {
    "vol_multirotor": dimensionner_vol, "roulage": dimensionner_roulage, "translation": dimensionner_translation,
    "articulation": dimensionner_articulation, "prehension": dimensionner_prehension, "rotation_continue": dimensionner_rotation,
    "pompage": dimensionner_pompage, "eclairage": dimensionner_eclairage,
}
