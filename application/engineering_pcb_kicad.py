"""Exécution KiCad d'un plan de carte (`engineering_pcb`) : s'exécute sous le Python de KiCad (module pcbnew).

    python3 engineering_pcb_kicad.py plan.json dossier_sortie

Étapes : empreintes (bibliothèque KiCad ou module généré), dimensions mesurées, placement (recuit de
`engineering_pcb.placer`), contour, trous de fixation, plans et coulées, classes de réseaux (.kicad_pro), export
Specctra, routage Freerouting, relecture de la session, remplissage des zones, DRC, puis exports de fabrication
(kicad-cli : Gerber, perçage, positions, STEP, SVG) et mesures (mesures.json) pour le juge.
Compatible KiCad 7, 8 et 9 (API pcbnew SWIG).
"""
from __future__ import annotations

import csv
import fnmatch
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import pcbnew

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))
from application import engineering_pcb as pcb  # noqa: E402  (pur Python, sans dépendance)

MM = pcbnew.FromMM


def V(x: float, y: float):
    return pcbnew.VECTOR2I(MM(x), MM(y))


def dossier_empreintes() -> Path:
    for k in ("KICAD9_FOOTPRINT_DIR", "KICAD8_FOOTPRINT_DIR", "KICAD7_FOOTPRINT_DIR", "KICAD_FOOTPRINT_DIR"):
        if os.environ.get(k) and Path(os.environ[k]).exists():
            return Path(os.environ[k])
    for p in ("/usr/share/kicad/footprints", "/usr/local/share/kicad/footprints", "/app/share/kicad/footprints"):
        if Path(p).exists():
            return Path(p)
    raise RuntimeError("bibliothèque d'empreintes KiCad introuvable")


# --------------------------------------------------------------------------- empreintes

def empreinte_module(b, e: dict) -> "pcbnew.FOOTPRINT":
    """Module du commerce sur deux barrettes au pas de 2,54 mm le long de son grand côté, contour = enveloppe."""
    fp = pcbnew.FOOTPRINT(b)
    fp.SetFPID(pcbnew.LIB_ID("Aurora_Modules", re.sub(r"[^A-Za-z0-9_.-]+", "_", e["valeur"])[:60]))
    if e.get("pastilles"):
        return _module_reel(fp, e)
    L, H = max(e["enveloppe_mm"]), min(e["enveloppe_mm"])
    nums = list(e["broches"].keys())
    par_rangee = math.ceil(len(nums) / 2)
    pas = 2.54
    long_rangee = (par_rangee - 1) * pas
    L = max(L, long_rangee + 2 * pas)
    H = max(H, 2 * pas + 2.54)
    y_r = H / 2 - 1.27
    for k, num in enumerate(nums):
        rangee, i = divmod(k, par_rangee)
        pad = pcbnew.PAD(fp)
        pad.SetNumber(str(num))
        pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
        pad.SetShape(pcbnew.PAD_SHAPE_RECT if k == 0 else pcbnew.PAD_SHAPE_CIRCLE)
        pad.SetSize(pcbnew.VECTOR2I(MM(1.7), MM(1.7)))
        pad.SetDrillSize(pcbnew.VECTOR2I(MM(1.0), MM(1.0)))
        pad.SetLayerSet(pad.PTHMask())
        local = V(-long_rangee / 2 + i * pas, -y_r if rangee == 0 else y_r)
        pad.SetPosition(local)
        if hasattr(pad, "SetPos0"):
            pad.SetPos0(local)              # KiCad 7 : position locale explicite
        fp.Add(pad)
    for couche, marge in ((pcbnew.F_CrtYd, 0.25), (pcbnew.F_Fab, 0.0), (pcbnew.F_SilkS, 0.12)):
        r = pcbnew.FP_SHAPE(fp) if hasattr(pcbnew, "FP_SHAPE") else pcbnew.PCB_SHAPE(fp)   # KiCad 7 : FP_SHAPE
        r.SetShape(pcbnew.SHAPE_T_RECT)
        r.SetLayer(couche)
        r.SetStart(V(-L / 2 - marge, -H / 2 - marge))
        r.SetEnd(V(L / 2 + marge, H / 2 + marge))
        r.SetWidth(MM(0.05 if couche == pcbnew.F_CrtYd else 0.12))
        if hasattr(r, "SetLocalCoord"):
            r.SetLocalCoord()
        fp.Add(r)
    return fp


def _module_reel(fp, e: dict):
    """Module au brochage du fabricant : pastilles traversantes aux positions réelles, contour = corps (accès vers −y)."""
    for q in e["pastilles"]:
        pad = pcbnew.PAD(fp)
        pad.SetNumber(q["num"])
        pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
        pad.SetShape(pcbnew.PAD_SHAPE_RECT if q["num"] == "1" else pcbnew.PAD_SHAPE_CIRCLE)
        d = e.get("diametre_pastille", 1.7)
        pad.SetSize(pcbnew.VECTOR2I(MM(d), MM(d)))
        pad.SetDrillSize(pcbnew.VECTOR2I(MM(e.get("pas_percage", 1.0)), MM(e.get("pas_percage", 1.0))))
        pad.SetLayerSet(pad.PTHMask())
        local = V(q["x"], q["y"])
        pad.SetPosition(local)
        if hasattr(pad, "SetPos0"):
            pad.SetPos0(local)
        fp.Add(pad)
    w, h = e["enveloppe_mm"]
    for couche, marge in ((pcbnew.F_CrtYd, 0.25), (pcbnew.F_Fab, 0.0), (pcbnew.F_SilkS, 0.12)):
        r = pcbnew.FP_SHAPE(fp) if hasattr(pcbnew, "FP_SHAPE") else pcbnew.PCB_SHAPE(fp)
        r.SetShape(pcbnew.SHAPE_T_RECT)
        r.SetLayer(couche)
        r.SetStart(V(-w / 2 - marge, -h / 2 - marge))
        r.SetEnd(V(w / 2 + marge, h / 2 + marge))
        r.SetWidth(MM(0.05 if couche == pcbnew.F_CrtYd else 0.12))
        if hasattr(r, "SetLocalCoord"):
            r.SetLocalCoord()
        fp.Add(r)
    return fp


def charger(b, e: dict, lib: Path):
    if e["type"] == "module":
        fp = empreinte_module(b, e)
    else:
        base = Path(e["lib_dir"]) if e.get("lib_dir") else lib     # empreinte générée : sa bibliothèque à elle
        fp = pcbnew.FootprintLoad(str(base / f"{e['lib']}.pretty"), e["empreinte"])
        if fp is None:
            raise RuntimeError(f"empreinte {e['lib']}:{e['empreinte']} absente")
        fp.SetFPID(pcbnew.LIB_ID(e["lib"], e["empreinte"]))
    fp.SetReference(e["ref"])
    fp.SetValue(e["valeur"][:60])
    fp.Value().SetLayer(pcbnew.F_Fab)       # la valeur va sur le plan d'assemblage, pas sur la sérigraphie (IPC-7351)
    return fp


def boite(fp) -> tuple[float, float, float, float]:
    """Encombrement (largeur, hauteur) et décalage du centre de la boîte par rapport à l'origine, à angle nul : la
    cour (courtyard) si elle existe, sinon les pastilles et le contour."""
    xs, ys = [], []
    for it in fp.GraphicalItems():
        if it.GetLayer() in (pcbnew.F_CrtYd, pcbnew.B_CrtYd):
            r = it.GetBoundingBox()          # référence interne : on lit, on ne modifie jamais (Merge corrompt la mémoire)
            xs += [r.GetLeft(), r.GetRight()]
            ys += [r.GetTop(), r.GetBottom()]
    if not xs:
        r = fp.GetBoundingBox(False, False)
        xs, ys = [r.GetLeft(), r.GetRight()], [r.GetTop(), r.GetBottom()]
    pos = fp.GetPosition()
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    return pcbnew.ToMM(int(w)), pcbnew.ToMM(int(h)), pcbnew.ToMM(int(cx - pos.x)), pcbnew.ToMM(int(cy - pos.y))


# --------------------------------------------------------------------------- session Specctra

def lire_ses(chemin: Path) -> dict:
    """Lit les fils et vias d'une session Freerouting (.ses). Coordonnées Specctra : y inversé ; résolution lue."""
    t = chemin.read_text(encoding="utf-8")
    m = re.search(r"\(routes\s*\(resolution\s+(\w+)\s+(\d+)\)", t)
    unite, res = (m.group(1), int(m.group(2))) if m else ("um", 10)
    f = {"um": 1e-3, "mm": 1.0, "mil": 0.0254, "inch": 25.4}[unite] / res
    out = {"fils": [], "vias": []}
    i = t.find("(network_out")
    for mnet in re.finditer(r'\(net\s+("(?:[^"\\]|\\.)*"|\S+)(.*?)(?=\n\s*\(net\s|\Z)', t[i:], re.S):
        nom = mnet.group(1).strip('"')
        corps = mnet.group(2)
        for w in re.finditer(r"\(path\s+(\S+)\s+([\d.]+)\s+([-\d.\s]+)\)", corps):
            nums = [float(x) for x in w.group(3).split()]
            pts = [(nums[k] * f, -nums[k + 1] * f) for k in range(0, len(nums) - 1, 2)]
            out["fils"].append({"net": nom, "couche": w.group(1), "largeur": float(w.group(2)) * f, "points": pts})
        for v in re.finditer(r'\(via\s+("(?:[^"\\]|\\.)*"|\S+)\s+([-\d.]+)\s+([-\d.]+)', corps):
            out["vias"].append({"net": nom, "padstack": v.group(1).strip('"'),
                                "x": float(v.group(2)) * f, "y": -float(v.group(3)) * f})
    return out


def largeurs_classes_dsn(texte: str) -> dict[str, float]:
    """Largeur (mm) de la classe de chaque réseau, lue dans le DSN exporté (largeurs de classe en µm)."""
    larg: dict[str, float] = {}
    for m in re.finditer(r"\(class\s+(\S+)((?:\s+(?!\()\S+)*)\s*(.*?)\(width\s+([\d.]+)\)", texte, re.S):
        w = float(m.group(4)) / 1000.0
        for net in m.group(2).split():
            larg[net.strip('"')] = w
    return larg


def poser_routes(b, ses: dict, couches: dict[str, int]) -> None:
    nets = b.GetNetsByName()
    for w in ses["fils"]:
        net = nets[w["net"]] if nets.has_key(w["net"]) else None
        for a, c in zip(w["points"], w["points"][1:]):
            t = pcbnew.PCB_TRACK(b)
            t.SetStart(V(*a))
            t.SetEnd(V(*c))
            t.SetWidth(MM(w["largeur"]))
            t.SetLayer(couches[w["couche"]])
            if net:
                t.SetNet(net)
            b.Add(t)
    for v in ses["vias"]:
        m = re.search(r"_(\d+):(\d+)_um", v["padstack"])
        d, trou = (int(m.group(1)) / 1000, int(m.group(2)) / 1000) if m else (0.6, 0.3)
        via = pcbnew.PCB_VIA(b)
        via.SetPosition(V(v["x"], v["y"]))
        via.SetWidth(MM(d))
        via.SetDrill(MM(trou))
        via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        if nets.has_key(v["net"]):
            via.SetNet(nets[v["net"]])
        b.Add(via)


# --------------------------------------------------------------------------- projet (.kicad_pro) : classes

def ecrire_projet(chemin: Path, plan: dict) -> None:
    classes = {}
    motifs = []
    for net, nom in plan["classes_kicad"].items():
        cl = plan["regles"]["classes"][net]
        classes[nom] = {"name": nom, "track_width": round(cl["largeur_mm"], 4), "clearance": round(cl["isolement_mm"], 4),
                        "via_diameter": round(cl["via_diametre_mm"], 4), "via_drill": round(cl["via_trou_mm"], 4),
                        "diff_pair_width": round(cl["largeur_mm"], 4), "diff_pair_gap": round(cl.get("paire_ecart_mm") or cl["isolement_mm"], 4),
                        "diff_pair_via_gap": 0.25, "microvia_diameter": 0.3, "microvia_drill": 0.1, "wire_width": 6, "bus_width": 12,
                        "line_style": 0, "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)"}
        motifs.append({"netclass": nom, "pattern": net.replace("[", "?").replace("]", "?").replace("*", "?")})
    rg = plan["regles"]
    defaut = {**next(iter(classes.values())), "name": "Default", "track_width": rg["piste_min_mm"]} if classes else {}
    pro = {"meta": {"filename": chemin.name, "version": 1},
           "net_settings": {"meta": {"version": 3}, "classes": [defaut] + list(classes.values()), "netclass_patterns": motifs},
           "board": {"design_settings": {"rules": {}}}}
    chemin.write_text(json.dumps(pro, indent=1), encoding="utf-8")


def ecrire_regles_drc(chemin: Path, plan: dict) -> None:
    """Règles DRC propres à la carte (.kicad_dru) : nombre minimal de rayons d'un raccord thermique, calculé pour que
    les rayons portent le courant de la classe (IPC-2221B sur la section d'un rayon), au lieu de la valeur par défaut."""
    ex = plan["exigences"]
    t = pcb.calc.epaisseur_cuivre_mm(plan["empilement"]["cuivre_oz"][0])
    lignes = ["(version 1)"]
    vus = set()
    for net, nom in plan["classes_kicad"].items():
        if nom in vus:
            continue
        vus.add(nom)
        cl = plan["regles"]["classes"][net]
        rayon = max(0.5, cl["isolement_mm"])
        i_rayon = pcb.calc.courant_admissible(rayon * t, ex["echauffement_K"])
        n = max(1, math.ceil(cl["courant_A"] / i_rayon))
        lignes.append(f'(rule "rayons_{nom}" (condition "A.NetClass == \'{nom}\'") (constraint min_resolved_spokes (min {min(n, 4)})))')
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")


def reglages_conception(b, plan: dict) -> None:
    fab = pcb.calc.FABRICANTS[plan["exigences"]["fabricant"]]
    ds = b.GetDesignSettings()
    rg = plan["regles"]
    ds.m_TrackMinWidth = MM(rg["piste_min_mm"])
    ds.m_MinClearance = MM(rg["espace_min_mm"])
    ds.m_ViasMinSize = MM(fab["via_trou_min_mm"] + 2 * fab["via_couronne_min_mm"])
    ds.m_MinThroughDrill = MM(fab["trou_min_mm"])
    ds.m_ViasMinAnnularWidth = MM(fab["via_couronne_min_mm"])
    ds.m_HoleToHoleMin = MM(fab["trou_trou_min_mm"])
    ds.m_CopperEdgeClearance = MM(fab["bord_cuivre_min_mm"])
    ds.m_SolderMaskMinWidth = MM(fab["masque_pont_min_mm"])
    ds.SetCopperLayerCount(plan["empilement"]["couches"])
    b.SetCopperLayerCount(plan["empilement"]["couches"])
    if plan["empilement"]["couches"] == 4:
        # couches internes déclarées « plans » : le routeur n'y pose pas de pistes, il s'y raccorde par des vias
        for l in (pcbnew.In1_Cu, pcbnew.In2_Cu):
            b.SetLayerType(l, pcbnew.LT_POWER)
    ds.SetBoardThickness(MM(plan["empilement"]["epaisseur_mm"]))


# --------------------------------------------------------------------------- zones

def zone(b, net, couche, x0, y0, x1, y1, priorite=0, isolement=0.3):
    z = pcbnew.ZONE(b)
    z.SetLayer(couche)
    z.SetNet(net)
    z.SetAssignedPriority(priorite) if hasattr(z, "SetAssignedPriority") else z.SetPriority(priorite)
    z.SetLocalClearance(MM(isolement))
    z.SetMinThickness(MM(0.25))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetThermalReliefGap(MM(0.5))
    z.SetThermalReliefSpokeWidth(MM(max(0.5, isolement)))   # même rayon que dans ecrire_regles_drc
    ol = z.Outline()
    ol.NewOutline()
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        ol.Append(MM(x), MM(y))
    b.Add(z)
    return z


# --------------------------------------------------------------------------- mesures

def lire_drc(chemin: Path) -> dict:
    t = chemin.read_text(encoding="utf-8") if chemin.exists() else ""
    erreurs, exemples, non_co = 0, [], 0
    section = None
    for bloc in re.split(r"\n(?=\[)|\n(?=\*\* Found)", t):
        if bloc.startswith("** Found") and "unconnected" in bloc:
            section = "uc"
        elif bloc.startswith("** Found") and "DRC violations" in bloc:
            section = "drc"
        elif bloc.startswith("** Found"):
            section = "autre"
        if not bloc.startswith("["):
            continue
        if "Severity: error" in bloc:
            if section == "uc":
                non_co += 1
            elif section in ("drc", "autre"):
                erreurs += 1
                if len(exemples) < 12:
                    exemples.append(" ".join(bloc.split("\n")[0:1] + [l.strip() for l in bloc.split("\n")[2:4]]))
    return {"erreurs": erreurs, "non_connectes": non_co, "exemples": exemples}


def mesurer(b, couches_idx: dict[int, int]) -> dict:
    """Géométrie posée, par réseau : pistes (extrémités, largeur, couche), vias, pastilles (position, rayon utile,
    couches, référence et numéro) : de quoi résoudre le réseau résistif de chaque alimentation."""
    reseaux: dict[str, dict] = {}
    mm = pcbnew.ToMM
    for t in b.GetTracks():
        n = t.GetNetname()
        r = reseaux.setdefault(n, {"pistes": [], "vias": 0, "via_pos": [], "pastilles": []})
        if t.GetClass() == "PCB_VIA":
            r["vias"] += 1
            r["via_pos"].append([mm(t.GetPosition().x), mm(t.GetPosition().y), mm(t.GetDrillValue())])
        else:
            r["pistes"].append({"largeur_mm": mm(t.GetWidth()), "longueur_mm": mm(t.GetLength()),
                                "couche": couches_idx.get(t.GetLayer(), 0),
                                "a": [mm(t.GetStart().x), mm(t.GetStart().y)], "b": [mm(t.GetEnd().x), mm(t.GetEnd().y)]})
    for fp in b.GetFootprints():
        for pad in fp.Pads():
            n = pad.GetNetname()
            if not n:
                continue
            r = reseaux.setdefault(n, {"pistes": [], "vias": 0, "via_pos": [], "pastilles": []})
            sz = pad.GetSize()
            tht = pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH
            r["pastilles"].append({"ref": fp.GetReference(), "num": pad.GetNumber(),
                                   "x": mm(pad.GetPosition().x), "y": mm(pad.GetPosition().y),
                                   "rayon": mm(max(sz.x, sz.y)) / 2, "couches": "toutes" if tht else
                                   [couches_idx.get(pcbnew.F_Cu if pad.IsOnLayer(pcbnew.F_Cu) else pcbnew.B_Cu, 0)]})
    return reseaux


def hors_contour(b, tolerance_mm: float = 0.05) -> list[str]:
    """Empreintes dont le corps (sans les textes) déborde du contour de la carte : un composant posé dans le vide
    ne se fabrique pas, même si le DRC ne voit rien (ses pastilles peuvent être loin du bord)."""
    bb = b.GetBoardEdgesBoundingBox()
    x0, y0, x1, y1 = (pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()))
    fautifs = []
    for fp in b.GetFootprints():
        r = fp.GetBoundingBox(False, False)
        l, t, rr, bo = (pcbnew.ToMM(v) for v in (r.GetLeft(), r.GetTop(), r.GetRight(), r.GetBottom()))
        if l < x0 - tolerance_mm or t < y0 - tolerance_mm or rr > x1 + tolerance_mm or bo > y1 + tolerance_mm:
            fautifs.append(fp.GetReference())
    return fautifs


def acces_au_bord(b, plan: dict) -> list[dict]:
    """Pour chaque module à port d'accès (USB…) : distance entre le bout « accès » de son corps et le bord de la carte
    vers lequel il regarde (0 = affleurant), et si ce bord est bien celui que le port regarde."""
    bb = b.GetBoardEdgesBoundingBox()
    x0, y0, x1, y1 = (pcbnew.ToMM(v) for v in (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()))
    out = []
    fps = {f.GetReference(): f for f in b.GetFootprints()}
    for e in plan["empreintes"]:
        if not e.get("acces") or e["ref"] not in fps:
            continue
        f = fps[e["ref"]]
        a = math.radians(f.GetOrientationDegrees())
        # direction du port (−y local) après rotation KiCad (sens trigonométrique, y vers le bas)
        dx, dy = -math.sin(a), -math.cos(a)
        h = e["enveloppe_mm"][1]
        px = pcbnew.ToMM(f.GetPosition().x) + dx * h / 2
        py = pcbnew.ToMM(f.GetPosition().y) + dy * h / 2
        bords = {(-1, 0): px - x0, (1, 0): x1 - px, (0, -1): py - y0, (0, 1): y1 - py}
        cote = (round(dx), round(dy))
        nom_bord = {(-1, 0): "-x", (1, 0): "+x", (0, -1): "+y", (0, 1): "-y"}.get(cote)
        out.append({"ref": e["ref"], "acces": e["acces"], "bord": nom_bord, "distance_bord_mm": round(bords.get(cote, float("inf")), 2),
                    "vers_exterieur": cote in bords and bords[cote] == min(bords.values())})
    return out


def distances_decouplage(b, liens: list[dict]) -> list[dict]:
    """Distance posée entre la pastille du condensateur et celle du composant servi sur le réseau découplé (bord à
    bord, à vol d'oiseau : borne basse de la longueur de la liaison réelle)."""
    fps = {f.GetReference(): f for f in b.GetFootprints()}
    out = []
    for li in liens:
        fc, fs = fps.get(li["condensateur"]), fps.get(li["servi"])
        if not fc or not fs:
            continue
        pc = [p for p in fc.Pads() if p.GetNetname() == li["reseau"]]
        ps = [p for p in fs.Pads() if p.GetNetname() == li["reseau"]]
        if not pc or not ps:
            continue

        def r(p):
            return pcbnew.ToMM(min(p.GetSize().x, p.GetSize().y)) / 2

        d = min(max(0.0, math.hypot(pcbnew.ToMM(a.GetPosition().x - c.GetPosition().x),
                                    pcbnew.ToMM(a.GetPosition().y - c.GetPosition().y)) - r(a) - r(c)) for a in pc for c in ps)
        out.append(dict(li, distance_mm=round(d, 3)))
    return out


# --------------------------------------------------------------------------- chaîne

def principal(plan_path: Path, sortie: Path) -> None:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    lib = dossier_empreintes()
    nc = plan["empilement"]["couches"]
    ex = plan["exigences"]
    fab = pcb.calc.FABRICANTS[ex["fabricant"]]
    b = pcbnew.BOARD()
    reglages_conception(b, plan)
    # réseaux
    nets = {}
    for n in plan["netlist"]["nets"]:
        ni = pcbnew.NETINFO_ITEM(b, n["nom"])
        b.Add(ni)
        nets[n["nom"]] = ni
    noeud_net = {(r, str(num)): n["nom"] for n in plan["netlist"]["nets"] for r, num in n["noeuds"]}
    # empreintes
    fps = {}
    for e in plan["empreintes"]:
        fp = charger(b, e, lib)
        b.Add(fp)
        fps[e["ref"]] = fp
        rn = e.get("ref_netlist", e["ref"])
        for pad in fp.Pads():
            num_nl = e["broches"].get(pad.GetNumber()) if e["type"] != "module" or e.get("pastilles") else pad.GetNumber()
            if num_nl is not None and (rn, str(num_nl)) in noeud_net:
                pad.SetNet(nets[noeud_net[(rn, str(num_nl))]])
        w, h, dx, dy = boite(fp)
        e["boite_mm"] = [w, h]
        e["decalage_mm"] = [dx, dy]
    # réseaux qu'aucune piste ne peut porter : la largeur de classe dépasse la plus grande pastille du réseau, la piste
    # ne pourrait pas s'y raccorder ; ils deviennent des plans ou des surfaces de cuivre
    pad_max: dict[str, float] = {}
    n_pads: dict[str, int] = {}
    for fp in fps.values():
        for pad in fp.Pads():
            n = pad.GetNetname()
            if n:
                n_pads[n] = n_pads.get(n, 0) + 1
                sz = pad.GetSize()
                pad_max[n] = max(pad_max.get(n, 0.0), pcbnew.ToMM(min(sz.x, sz.y)))
    classes = plan["regles"]["classes"]
    plans_requis = sorted((n for n, c in classes.items() if n in pad_max and c["largeur_mm"] > pad_max[n] and c["courant_A"] > 0),
                          key=lambda n: (-classes[n]["courant_A"], -n_pads.get(n, 0)))   # le plan va au réseau le plus ramifié
    # trous de fixation M3 (ISO 273 moyen : 3,2 mm) aux quatre coins, hors zone de placement
    trou = pcbnew.FootprintLoad(str(lib / "MountingHole.pretty"), "MountingHole_3.2mm_M3")
    tw = boite(trou)[0] if trou else 6.4
    # surface de la carte : somme des encombrements (avec isolement) / densité, agrandie à chaque reprise
    iso = plan["regles"]["isolement"]["retenu_mm"]
    marge = max(iso, fab["bord_cuivre_min_mm"]) + 0.5
    s = sum((e["boite_mm"][0] + marge) * (e["boite_mm"][1] + marge) for e in plan["empreintes"])
    densite = 0.45
    aire = s / densite * plan.get("echelle_surface", 1.0)
    cote_min = max(max(e["boite_mm"]) for e in plan["empreintes"]) + 2 * tw
    largeur = max(cote_min, math.sqrt(aire * 1.3))
    hauteur = max(cote_min, aire / largeur)
    # périmètre : tous les connecteurs déportés tiennent sur les bords, entre les trous des coins
    # un élément de bord est posé ouverture vers l'extérieur : à angle nul, il occupe boite[0] le long du bord et
    # boite[1] en profondeur. Aux coins, la profondeur des connecteurs des deux côtés et les trous se disputent la place.
    bord = sum(e["boite_mm"][0] + marge for e in plan["empreintes"] if e.get("bord"))
    prof = max([e["boite_mm"][1] for e in plan["empreintes"] if e.get("bord") and e["type"] != "module"] + [tw])
    perimetre_utile = 2 * (largeur + hauteur) - 8 * (prof + marge)
    if bord > perimetre_utile:
        k = (bord + 8 * (prof + marge)) / (2 * (largeur + hauteur))
        largeur, hauteur = largeur * k, hauteur * k
    largeur, hauteur = math.ceil(largeur), math.ceil(hauteur)
    gnd = next((n for n in nets if n.upper() in ("GND", "MASSE", "0V")), None)
    # décidé avant le placement (inutile de placer une carte 2 couches qui ne peut pas exister)
    if nc == 2 and [n for n in plans_requis if n != gnd]:
        # un réseau de puissance trop large pour des pistes : il faut un plan interne, donc 4 couches
        (sortie / "mesures.json").write_text(json.dumps({"passer_4_couches": True, "plans_requis": plans_requis,
                                                          "carte_mm": [largeur, hauteur]}), encoding="utf-8")
        return
    coins = [(tw / 2 + 0.5, tw / 2 + 0.5), (largeur - tw / 2 - 0.5, tw / 2 + 0.5),
             (tw / 2 + 0.5, hauteur - tw / 2 - 0.5), (largeur - tw / 2 - 0.5, hauteur - tw / 2 - 0.5)]
    empreintes_place = [dict(e) for e in plan["empreintes"]]
    for k, (x, y) in enumerate(coins):
        empreintes_place.append({"ref": f"H{k + 1}", "type": "trou", "bord": False, "fixe": (x, y), "boite_mm": [tw, tw], "broches": {}})
    pp = plan["exigences"].get("poids_placement") or {}
    poids = {n: (1.0 + 4.0 * c["largeur_mm"]) * pp.get(n, 1.0) for n, c in plan["regles"]["classes"].items()}
    liens = pcb.liens_decouplage(plan["empreintes"], plan["empilement"], classes, plan["netlist"])
    for li in liens:
        # pastilles du réseau découplé, dans le repère de l'empreinte, relatives au centre de sa boîte : [x, y, rayon]
        for cle, ref in (("pastilles_condensateur", li["condensateur"]), ("pastilles_servi", li["servi"])):
            fp = fps[ref]
            dx, dy = next(e["decalage_mm"] for e in plan["empreintes"] if e["ref"] == ref)
            li[cle] = [[pcbnew.ToMM(p.GetPosition().x - fp.GetPosition().x) - dx,
                        pcbnew.ToMM(p.GetPosition().y - fp.GetPosition().y) - dy,
                        pcbnew.ToMM(min(p.GetSize().x, p.GetSize().y)) / 2]
                       for p in fp.Pads() if p.GetNetname() == li["reseau"]]
    meilleur = None
    for g in range(3):
        p = pcb.placer(empreintes_place, plan["netlist"], largeur, hauteur, marge=marge, poids_reseau=poids,
                       graine=plan.get("graine", 1) * 10 + g, iterations=max(8000, 600 * len(empreintes_place)),
                       liens=liens)
        if meilleur is None or (p["penalite"], p["cout"]) < (meilleur["penalite"], meilleur["cout"]):
            meilleur = p
    if meilleur["penalite"] > 1e-6:
        # aucune place légale (chevauchement ou débord) : inutile de router, la carte doit grandir
        (sortie / "mesures.json").write_text(json.dumps({"placement_illegal": True, "penalite": meilleur["penalite"],
                                                          "conflits": meilleur.get("conflits"),
                                                          "empreintes_place": empreintes_place,
                                                          "carte_mm": [largeur, hauteur]}), encoding="utf-8")
        return
    for e in plan["empreintes"]:
        x, y, ang = meilleur["positions"][e["ref"]]
        fp = fps[e["ref"]]
        fp.SetOrientationDegrees(ang)
        # la boîte est centrée sur (x, y) : on retire le décalage tourné
        dx, dy = e["decalage_mm"]
        c, s_ = math.cos(math.radians(ang)), math.sin(math.radians(ang))
        fp.SetPosition(V(x - (dx * c + dy * s_), y - (-dx * s_ + dy * c)))
    for k, (x, y) in enumerate(coins):
        if trou:
            h = pcbnew.FootprintLoad(str(lib / "MountingHole.pretty"), "MountingHole_3.2mm_M3")
            h.SetFPID(pcbnew.LIB_ID("MountingHole", "MountingHole_3.2mm_M3"))
            h.SetReference(f"H{k + 1}")
            h.SetPosition(V(x, y))
            b.Add(h)
    # contour
    for (x0, y0), (x1, y1) in (((0, 0), (largeur, 0)), ((largeur, 0), (largeur, hauteur)), ((largeur, hauteur), (0, hauteur)), ((0, hauteur), (0, 0))):
        sh = pcbnew.PCB_SHAPE(b)
        sh.SetShape(pcbnew.SHAPE_T_SEGMENT)
        sh.SetLayer(pcbnew.Edge_Cuts)
        sh.SetStart(V(x0, y0))
        sh.SetEnd(V(x1, y1))
        sh.SetWidth(MM(0.1))
        b.Add(sh)
    # plans : masse partout ; en 4 couches In1 = masse pleine, In2 = réseau de puissance le plus chargé
    couches = [pcbnew.F_Cu] + ([pcbnew.In1_Cu, pcbnew.In2_Cu] if nc == 4 else []) + [pcbnew.B_Cu]
    bc = fab["bord_cuivre_min_mm"]
    plans = {}
    if nc == 4:
        puis = next((n for n in plans_requis if n != gnd), None) or max(
            (n for n in classes if n != gnd), key=lambda n: classes[n]["courant_A"], default=None)
        if gnd:
            zone(b, nets[gnd], pcbnew.In1_Cu, bc, bc, largeur - bc, hauteur - bc, 0, iso)
            plans[gnd] = "In1.Cu"
        if puis:
            zone(b, nets[puis], pcbnew.In2_Cu, bc, bc, largeur - bc, hauteur - bc, 0, iso)
            plans[puis] = "In2.Cu"
        # autres réseaux trop larges : surface de cuivre sur les deux faces externes, rectangle englobant leurs
        # pastilles élargi de la demi-largeur de classe (priorité au-dessus des coulées de masse)
        for n in plans_requis:
            if n in plans:
                continue
            xs, ys = [], []
            for fp in fps.values():
                for pad in fp.Pads():
                    if pad.GetNetname() == n:
                        xs.append(pcbnew.ToMM(pad.GetPosition().x))
                        ys.append(pcbnew.ToMM(pad.GetPosition().y))
            d = classes[n]["largeur_mm"] / 2
            for l in (pcbnew.F_Cu, pcbnew.B_Cu):
                zone(b, nets[n], l, max(bc, min(xs) - d), max(bc, min(ys) - d), min(largeur - bc, max(xs) + d),
                     min(hauteur - bc, max(ys) + d), 2, iso)
            plans[n] = "surfaces F.Cu + B.Cu"
    for n in plans:
        # le raccord d'un plan aux pastilles se fait par une piste de la largeur de la pastille
        if n in pad_max and classes[n]["largeur_mm"] > pad_max[n]:
            classes[n]["largeur_mm"] = max(plan["regles"]["piste_min_mm"], round(0.9 * pad_max[n], 3))
    plan["classes_kicad"] = {n: pcb._nom_classe(c) for n, c in classes.items()}
    base = sortie / "carte"
    # le projet (classes de réseaux) s'écrit APRÈS l'enregistrement, qui réécrit un .kicad_pro vide, et se relit dans
    # un processus neuf (KiCad garde en mémoire le projet ouvert pour ce chemin)
    b.Save(str(base.with_suffix(".kicad_pcb")))
    ecrire_projet(base.with_suffix(".kicad_pro"), plan)
    ecrire_regles_drc(base.with_suffix(".kicad_dru"), plan)
    etat = {"largeur": largeur, "hauteur": hauteur, "plans": plans, "gnd": gnd, "iso": iso, "bc": bc, "liens_decouplage": liens,
            "placement": {"cout": meilleur["cout"], "penalite": meilleur["penalite"]}}
    (sortie / "etape1.json").write_text(json.dumps(etat), encoding="utf-8")
    r = subprocess.run([sys.executable, "-I", __file__, "--suite", str(plan_path), str(sortie)])
    if r.returncode:
        raise SystemExit(r.returncode)


def suite(plan_path: Path, sortie: Path) -> None:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    etat = json.loads((sortie / "etape1.json").read_text(encoding="utf-8"))
    largeur, hauteur, plans, gnd, iso, bc = (etat[k] for k in ("largeur", "hauteur", "plans", "gnd", "iso", "bc"))
    nc = plan["empilement"]["couches"]
    base = sortie / "carte"
    b = pcbnew.LoadBoard(str(base.with_suffix(".kicad_pcb")))
    couches = [pcbnew.F_Cu] + ([pcbnew.In1_Cu, pcbnew.In2_Cu] if nc == 4 else []) + [pcbnew.B_Cu]
    # routage
    dsn, ses = base.with_suffix(".dsn"), base.with_suffix(".ses")
    pcbnew.ExportSpecctraDSN(b, str(dsn))
    journal = ""
    if plan.get("freerouting"):
        with open(sortie / "freerouting.log", "w", encoding="utf-8") as jl:
            try:
                subprocess.run(plan["freerouting"] + ["-de", str(dsn), "-do", str(ses), "-mp", "100", "--gui.enabled=false"],
                               stdout=jl, stderr=subprocess.STDOUT, timeout=int(plan.get("delai_routage_s", 1800)))
            except subprocess.TimeoutExpired:
                jl.write("\n[aurora] délai de routage dépassé : session partielle\n")
    noms_couches = {b.GetLayerName(l): l for l in couches}
    if ses.exists():
        fils = lire_ses(ses)
        # le routeur peut rétrécir une piste pour passer entre deux obstacles : on lui rend la largeur de sa classe
        # (IPC, calculée sur le courant). Si elle n'a plus la place, le DRC le dit et la boucle agrandit la carte.
        larg = largeurs_classes_dsn(dsn.read_text(encoding="utf-8"))
        retablies = 0
        for w in fils["fils"]:
            cible = larg.get(w["net"], 0.0)
            if w["largeur"] < cible - 1e-4:
                w["largeur"], retablies = cible, retablies + 1
        etat["pistes_retablies"] = retablies
        poser_routes(b, fils, noms_couches)
    # coulées de masse sur les couches externes, après routage
    if gnd:
        for l in (pcbnew.F_Cu, pcbnew.B_Cu):
            zone(b, b.GetNetsByName()[gnd], l, bc, bc, largeur - bc, hauteur - bc, 0, iso)
        # la masse conduit par ses coulées (deux faces pleines) : ses pistes ne sont que des raccourcis en parallèle
        plans.setdefault(gnd, "coulées F.Cu + B.Cu")
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    b.Save(str(base.with_suffix(".kicad_pcb")))
    rpt = sortie / "drc.rpt"
    pcbnew.WriteDRCReport(b, str(rpt), pcbnew.EDA_UNITS_MILLIMETRES, True)
    idx = {l: i for i, l in enumerate(couches)}
    mesures = {"drc": lire_drc(rpt), "reseaux": mesurer(b, idx), "hors_contour": hors_contour(b), "acces": acces_au_bord(b, plan), "decouplage": distances_decouplage(b, etat.get("liens_decouplage") or []), "pistes_retablies": etat.get("pistes_retablies", 0), "carte_mm": [largeur, hauteur],
               "plan_complete": {"plans": plans}, "placement": etat["placement"]}
    mesures["fichiers"] = exporter(b, base, sortie, plan)
    (sortie / "mesures.json").write_text(json.dumps(mesures, ensure_ascii=False, indent=1), encoding="utf-8")


def exporter(b, base: Path, sortie: Path, plan: dict) -> dict:
    """Fichiers de fabrication : Gerber + perçage Excellon, positions (pick-and-place), nomenclature, STEP, SVG."""
    pcbf = str(base.with_suffix(".kicad_pcb"))
    fab = sortie / "fabrication"
    fab.mkdir(exist_ok=True)
    out = {"kicad_pcb": pcbf}
    cli = "kicad-cli"
    internes = [b.GetLayerName(l) for l in (pcbnew.In1_Cu, pcbnew.In2_Cu)] if plan["empilement"]["couches"] == 4 else []
    couches_fab = ",".join(["F.Cu"] + internes + ["B.Cu", "F.Mask", "B.Mask", "F.Paste", "B.Paste", "F.SilkS", "B.SilkS", "Edge.Cuts"])
    cmds = {
        "gerber": [cli, "pcb", "export", "gerbers", "--output", str(fab) + "/", "--layers", couches_fab, pcbf],
        "percage": [cli, "pcb", "export", "drill", "--output", str(fab) + "/", "--format", "excellon", "--generate-map",
                    "--map-format", "pdf", pcbf],
        "positions": [cli, "pcb", "export", "pos", "--output", str(fab / "positions.csv"), "--format", "csv", "--units", "mm", pcbf],
        "step": [cli, "pcb", "export", "step", "--output", str(sortie / "carte.step"), "--subst-models", pcbf],
        "svg_dessus": [cli, "pcb", "export", "svg", "--output", str(sortie / "pistes_dessus.svg"), "--layers",
                       "F.Cu,F.SilkS,F.Mask,Edge.Cuts", "--exclude-drawing-sheet", "--page-size-mode", "2", pcbf],
        "svg_dessous": [cli, "pcb", "export", "svg", "--output", str(sortie / "pistes_dessous.svg"), "--layers",
                        "B.Cu,B.SilkS,B.Mask,Edge.Cuts", "--mirror", "--exclude-drawing-sheet", "--page-size-mode", "2", pcbf],
    }
    for k, c in cmds.items():
        r = subprocess.run(c, capture_output=True, text=True, timeout=600)
        out[k] = {"ok": r.returncode == 0, "journal": (r.stdout + r.stderr)[-600:]}
    # nomenclature (BOM) regroupée par valeur et empreinte
    groupes: dict[tuple[str, str], list[str]] = {}
    for fp in b.GetFootprints():
        groupes.setdefault((fp.GetValue(), str(fp.GetFPID().GetUniStringLibId())), []).append(fp.GetReference())
    with open(fab / "nomenclature.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Références", "Quantité", "Valeur", "Empreinte"])
        for (val, emp), refs in sorted(groupes.items(), key=lambda kv: kv[1][0]):
            w.writerow([" ".join(sorted(refs)), len(refs), val, emp])
    out["nomenclature"] = str(fab / "nomenclature.csv")
    # archive à envoyer au fabricant : Gerber + perçage
    import zipfile
    with zipfile.ZipFile(sortie / "fabrication_gerber.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(fab.iterdir()):
            if f.suffix.lower() in (".gtl", ".gbl", ".g1", ".g2", ".gts", ".gbs", ".gtp", ".gbp", ".gto", ".gbo", ".gm1", ".drl", ".gbrjob") \
                    or re.search(r"In\d_Cu", f.name):
                z.write(f, f.name)
    out["archive_fabricant"] = str(sortie / "fabrication_gerber.zip")
    out["dossier_fabrication"] = str(fab)
    return out


if __name__ == "__main__":
    if sys.argv[1] == "--suite":
        suite(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        principal(Path(sys.argv[1]), Path(sys.argv[2]))
