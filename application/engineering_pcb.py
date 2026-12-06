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
    {"famille": "porte-fusible 5×20 mm", "courant_max_A": 10.0, "lib": "Fuse",
     "empreinte": "Fuseholder_Clip-5x20mm_Bel_FC-203-22_Lateral_P17.80x5.00mm_D1.17mm_Horizontal",
     "source": "Bel FC-203-22 (fusibles 5×20 jusqu'à 10 A)", "verifie": False},
    {"famille": "porte-fusible lame mini", "courant_max_A": 30.0, "lib": "Fuse", "empreinte": "Fuseholder_Blade_Mini_Keystone_3568",
     "source": "Keystone 3568 (fusibles lame mini, 30 A)", "verifie": False},
    {"famille": "porte-fusible lame ATO", "courant_max_A": 40.0, "lib": "Fuse", "empreinte": "Fuseholder_Blade_ATO_Littelfuse_Pudenz_2_Pin",
     "source": "Littelfuse Pudenz (fusibles ATO, 40 A)", "verifie": False},
]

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
        m = re.match(r"fusible ([\d.,]+) ?A", c["valeur"])
        if m:
            cal = float(m.group(1).replace(",", "."))
            ph = next((p for p in PORTE_FUSIBLES if p["courant_max_A"] >= cal), None)
            if ph is None:
                ecarts.append(f"{c['ref']} : aucun porte-fusible de carte pour {cal:g} A (fusible sur le faisceau)")
                continue
            empreintes.append({"ref": c["ref"], "type": "bibliotheque", "lib": ph["lib"], "empreinte": ph["empreinte"],
                               "valeur": c["valeur"], "role": c["role"], "source": ph["source"],
                               "broches": {b["num"]: b["num"] for b in pins}, "bord": False})
            continue
        if liste in _LISTES_EMBARQUEES:
            env = (art or {}).get("enveloppe_mm") or [max(10.0, 2.54 * (len(pins) // 2 + 1)), 10.0, 3.0]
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
           marge: float, poids_reseau: dict[str, float], graine: int = 1, iterations: int = 20000) -> dict[str, Any]:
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
            porte[(rn, str(num_nl) if e["type"] != "module" else str(num_fp))] = e["ref"]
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
        """Position aléatoire sur le bord, angle tel que l'ouverture regarde vers l'extérieur."""
        cote = rnd.randrange(4)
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

    def cout() -> float:
        c = 0.0
        for wgt, fps in nets:
            xs = [pos[f][0] for f in fps]
            ys = [pos[f][1] for f in fps]
            c += wgt * (max(xs) - min(xs) + max(ys) - min(ys))
        pen = sum(chevauchement(a, b) for i, a in enumerate(refs) for b in refs[i + 1:]) + sum(hors(a) for a in refs)
        return c + 1000.0 * pen

    c_act = cout()
    t0 = max(largeur, hauteur)
    for k in range(iterations):
        t = t0 * (1 - k / iterations) + 1e-3
        r = rnd.choice(mobiles)
        ancien = list(pos[r])
        if par_ref[r]["bord"]:
            pos[r] = sur_bord(r) if rnd.random() < 0.3 else [ancien[0] + rnd.gauss(0, t / 3) * (ancien[2] in (0.0, 180.0)),
                                                              ancien[1] + rnd.gauss(0, t / 3) * (ancien[2] in (90.0, 270.0)), ancien[2]]
        else:
            if rnd.random() < 0.1:
                pos[r] = [ancien[0], ancien[1], (ancien[2] + 90.0) % 180.0]
            else:
                pos[r] = [ancien[0] + rnd.gauss(0, t / 3), ancien[1] + rnd.gauss(0, t / 3), ancien[2]]
        c_new = cout()
        if c_new <= c_act or rnd.random() < math.exp(-(c_new - c_act) / max(t, 1e-6)):
            c_act = c_new
        else:
            pos[r] = ancien
    pen = sum(chevauchement(a, b) for i, a in enumerate(refs) for b in refs[i + 1:]) + sum(hors(a) for a in refs)
    pas = EXIGENCES_DEFAUT["pas_grille_mm"]
    return {"positions": {r: (round(p[0] / pas) * pas, round(p[1] / pas) * pas, p[2]) for r, p in pos.items()},
            "cout": c_act, "penalite": pen}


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
    (sortie / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    script = Path(__file__).with_name("engineering_pcb_kicad.py")
    env = {**os.environ, "PYTHONPATH": ""}
    r = subprocess.run([py, "-I", str(script), str(sortie / "plan.json"), str(sortie)], capture_output=True, text=True,
                       timeout=delai_s, env=env)
    (sortie / "kicad.log").write_text(r.stdout + "\n" + r.stderr)
    mes = sortie / "mesures.json"
    if r.returncode != 0 or not mes.exists():
        raise RuntimeError(f"échec du sous-processus KiCad ({r.returncode}) : {r.stderr[-2000:]}")
    return json.loads(mes.read_text())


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
            # chute de tension : borne haute = toute la longueur routée du réseau parcourue par tout le courant
            r = sum(calc.resistance_piste(p["longueur_mm"], p["largeur_mm"], o, ex["temperature_ambiante_C"] + dT) for p in m["pistes"])
            chutes.append((100 * r * i / cl["tension_V"], net))
    if pires:
        dT, net, w, i = max(pires)
        crit("échauffement de la piste la plus sollicitée (K)", dT, ex["echauffement_K"], "<=",
             "IPC-2221B/2152 sur la largeur réellement posée", f"{net} : {w:.3f} mm pour {i:.2f} A")
    if chutes:
        pct, net = max(chutes)
        crit("chute de tension sur la carte, pire réseau (%)", pct, ex["chute_max_pct"], "<=",
             "R = ρ L / (w t) sur les pistes posées, courant total (borne haute)", net)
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
                    essais_max: int = 4, graine: int = 1) -> dict[str, Any]:
    """Netlist neutre → carte routée, vérifiée, avec ses fichiers de fabrication. Boucle jusqu'à un verdict conforme
    (la carte grandit de 20 % en surface, puis passe à 4 couches) ou jusqu'à essais_max."""
    ex = {**EXIGENCES_DEFAUT, **(exigences or {})}
    imp = implanter(netlist)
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
        plan.update(mes.get("plan_complete") or {})
        verdict = juger(plan, mes, ex)
        historique.append({"essai": essai, "empilement": emp_nom, "echelle_surface": echelle, "conforme": verdict["conforme"],
                           "echecs": [c["critere"] for c in verdict["criteres"] if not c["ok"]], "dossier": str(d)})
        if verdict["conforme"]:
            break
        echecs = " ".join(historique[-1]["echecs"])
        chute = next((c for c in verdict["criteres"] if c["critere"].startswith("chute") and not c["ok"]), None)
        if chute and not ("manquantes" in echecs or "DRC" in echecs):
            # R ∝ 1/w : chaque réseau trop résistif est élargi du rapport (chute mesurée / chute admise), marge de 5 %
            el = dict(ex.get("elargir") or {})
            for net, pct in chute["par_reseau"].items():
                if pct > ex["chute_max_pct"]:
                    el[net] = el.get(net, 1.0) * pct / ex["chute_max_pct"] * 1.05
            ex["elargir"] = el
            continue
        if "manquantes" in echecs or "DRC" in echecs:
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
    (sortie / "rapport_carte.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1))
    return rapport


def main() -> int:
    import argparse
    a = argparse.ArgumentParser(description="Netlist aurora.netlist.v1 → carte routée prête à fabriquer")
    a.add_argument("netlist")
    a.add_argument("--sortie", required=True)
    a.add_argument("--graine", type=int, default=1)
    a.add_argument("--essais", type=int, default=4)
    o = a.parse_args()
    r = concevoir_carte(json.loads(Path(o.netlist).read_text()), Path(o.sortie), graine=o.graine, essais_max=o.essais)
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
