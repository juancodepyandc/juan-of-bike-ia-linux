"""Netlist électrique d'un dossier de conception : chaque composant, chaque broche logique, chaque réseau.

Le dossier (`engineering_conception.concevoir_projet`) décide déjà la source, la protection, la coupure, les rails et
leurs régulateurs (cascade comprise), les pilotes, le microcontrôleur et l'attribution de ses broches. Ce module en
tire la liste des connexions, sans rien redécider :

- arbre d'alimentation : batterie → fusible → anti-inversion et coupure électroniques (EN par l'interrupteur et
  l'arrêt d'urgence) → bus, écrêtage et découplage du bus ; chaque rail depuis son régulateur, son rail amont ou la
  carte de commande ; chaque charge sur son rail (ou sur le bus), toutes les masses sur GND ;
- signaux : chaque ligne du brochage devient un réseau par broche du microcontrôleur, relié aux appareils que la ligne
  nomme (bus I2C et SPI partagés, bus CAN répartis entre les actionneurs CAN, au plus ce que la ligne annonce) ; un
  moteur piloté reçoit ses signaux sur son pilote et ses phases depuis lui.

Les broches sont logiques (VIN, GND, SDA, CANH…) : ce sont des modules du commerce, pas des puces nues. Sortie au
format netlist KiCad (« export » version E), importable dans Pcbnew pour placer et router une carte de distribution.

Contrôles : aucun réseau à une seule broche (fil en l'air), chaque composant alimenté et à la masse, chaque rail tiré
d'une source, chaque ligne du brochage reliée à au moins un appareil.
"""
from __future__ import annotations

import re
from typing import Any

GND = "GND"
BUS = "VBUS"


def _nom_rail(rail: str) -> str:
    """« 3.3V#2 » → « +3V3_2 » (nom de réseau KiCad usuel)."""
    base, _, branche = rail.partition("#")
    v = base.split(":")[-1].rstrip("V")
    nom = "+" + v.replace(".", "V") + ("" if "." in v else "V")
    return nom + (f"_{branche}" if branche else "")


class _Netlist:
    def __init__(self) -> None:
        self.composants: list[dict[str, Any]] = []
        self.reseaux: dict[str, list[tuple[str, str]]] = {}
        self._compte: dict[str, int] = {}

    def composant(self, prefixe: str, valeur: str, role: str, broches: list[str]) -> dict[str, Any]:
        self._compte[prefixe] = self._compte.get(prefixe, 0) + 1
        c = {"ref": f"{prefixe}{self._compte[prefixe]}", "valeur": valeur, "role": role, "broches": list(broches)}
        self.composants.append(c)
        return c

    def relier(self, reseau: str, c: dict[str, Any], broche: str) -> None:
        if broche not in c["broches"]:
            c["broches"].append(broche)
        noeud = (c["ref"], broche)
        if noeud not in self.reseaux.setdefault(reseau, []):
            self.reseaux[reseau].append(noeud)


def _consommateurs(d: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for ss in d.get("sous_systemes") or [] for c in ss.get("consommateurs") or [] if not c.get("_rail_derive")]


def _alimente(n: _Netlist, inst: dict[str, Any]) -> bool:
    return any((inst["ref"], "VCC") in nds for nds in n.reseaux.values())


def construire(d: dict[str, Any]) -> dict[str, Any]:
    """Netlist du dossier : {"composants", "reseaux", "verifications", "ecarts"}."""
    a = d.get("architecture_electrique") or {}
    n = _Netlist()
    ecarts: list[str] = []
    # ---- source, protection, coupure, bus
    bt = n.composant("BT", a.get("source") or "source", "source d'énergie", ["+", "-"])
    n.relier(GND, bt, "-")
    amont = (bt, "+")
    p = a.get("protection") or {}
    fus = p.get("fusible_A")
    if fus:
        f = n.composant("F", f"{p.get('famille') or 'fusible'} {fus:g} A", "protection", ["1", "2"])
        n.relier("VBAT", amont[0], amont[1])
        n.relier("VBAT", f, "1")
        amont = (f, "2")
    prot = {x["fonction"]: x for x in a.get("protections") or []}
    entree = "VBAT_PROT" if fus else "VBAT"
    au = prot.get("arrêt d'urgence")
    ctl = prot.get("anti-inversion et coupure")
    if ctl:
        # diode idéale : un MOSFET (source côté batterie) bloque l'inversion, l'autre (source côté bus) coupe sur EN ;
        # drains communs ; l'interrupteur et l'arrêt d'urgence ne portent que le courant de EN
        n.relier(entree, amont[0], amont[1])
        # broches et numéros de la fiche TI (WSON-12 DRR, 3 × 3 mm, pas 0,5 mm)
        u = n.composant("U", ctl["ref"], "anti-inversion et coupure",
                        ["DGATE", "A", "VSNS", "SW", "OV", "EN", "GND", "HGATE", "OUT", "VS", "CAP", "C"])
        u["empreinte"] = ctl.get("empreinte")
        u["numeros"] = {b: str(i + 1) for i, b in enumerate(u["broches"])}
        n.relier(entree, u, "A")
        n.relier(entree, u, "VS")              # alimentation du contrôleur, côté batterie
        cp = n.composant("C", "100 nF 100 V X7R", "pompe de charge du contrôleur (CAP ↔ VS)", ["1", "2"])
        cp["empreinte"] = "Capacitor_SMD:C_0603_1608Metric"
        n.relier("LM_CAP", u, "CAP")
        n.relier("LM_CAP", cp, "1")
        n.relier(entree, cp, "2")
        cv = n.composant("C", "100 nF 100 V X7R", "découplage de VS du contrôleur (VS ↔ GND)", ["1", "2"])
        cv["empreinte"] = "Capacitor_SMD:C_0603_1608Metric"
        cv["decouple"] = [u["ref"]]
        n.relier(entree, cv, "1")
        n.relier(GND, cv, "2")
        n.relier(GND, u, "OV")                 # seuil de surtension non utilisé : la diode d'écrêtage protège le bus
        # interrupteur interne VSNS–SW non utilisé (le pont diviseur des organes d'usage mesure la batterie) : la fiche
        # TI (tableau 6-1) demande alors de relier VSNS et SW ensemble à VS, jamais de les laisser en l'air
        n.relier(entree, u, "VSNS")
        n.relier(entree, u, "SW")
        n.relier("Q_MID", u, "C")
        n.relier(BUS, u, "OUT")
        n.relier(GND, u, "GND")
        for cote, grille, source in (("anti-inversion", "DGATE", entree), ("coupure", "HGATE", BUS)):
            n.relier(grille, u, grille)
            for _ in range(int(ctl.get("mosfets_par_branche") or 1)):
                q = n.composant("Q", ctl["mosfet"], f"MOSFET de {cote}", ["G", "D", "S"])
                q["empreinte"] = ctl.get("empreinte_mosfet")
                n.relier(grille, q, "G")
                n.relier("Q_MID", q, "D")
                n.relier(source, q, "S")
        sw = n.composant("SW", a.get("coupure") or "interrupteur de commande", "interrupteur de commande", ["1", "2"])
        n.relier(entree, sw, "1")
        if au:
            es = n.composant("SW", au["ref"], "arrêt d'urgence", ["1", "2"])
            n.relier("EN_ARM", sw, "2")
            n.relier("EN_ARM", es, "1")
            n.relier("EN", es, "2")
        else:
            n.relier("EN", sw, "2")
        n.relier("EN", u, "EN")
        r = n.composant("R", "100 kΩ", "rappel de EN à la masse (coupé si l'interrupteur s'ouvre)", ["1", "2"])
        r["empreinte"] = "Resistor_SMD:R_0603_1608Metric"     # quelques µW sous la tension du bus
        n.relier("EN", r, "1")
        n.relier(GND, r, "2")
    else:
        # alimentation secteur : interrupteur puis arrêt d'urgence en série dans le courant
        net = entree
        for role, ref in (("coupure générale", a.get("coupure")), ("arrêt d'urgence", (au or {}).get("ref"))):
            if ref:
                sw = n.composant("SW", ref, role, ["1", "2"])
                n.relier(net, amont[0], amont[1])
                n.relier(net, sw, "1")
                amont, net = (sw, "2"), "VBUS_ARM"
        n.relier(BUS, amont[0], amont[1])
    if prot.get("écrêtage du bus"):
        d_ = n.composant("D", prot["écrêtage du bus"]["ref"], "écrêtage du bus", ["K", "A"])
        d_["empreinte"] = prot["écrêtage du bus"].get("empreinte")
        n.relier(BUS, d_, "K")
        n.relier(GND, d_, "A")
    dec = prot.get("découplage du bus")
    condos = []
    for _ in range(int((dec or {}).get("nombre") or 0)):
        c_ = n.composant("C", dec["valeur"], "découplage du bus", ["+", "-"])
        n.relier(BUS, c_, "+")
        n.relier(GND, c_, "-")
        condos.append(c_)
    # ---- appareils : une instance par unité ; le microcontrôleur d'abord (il peut fournir le 3,3 V)
    commande = next((ss for ss in d.get("sous_systemes") or [] if ss.get("microcontroleur")), None)
    mcu_ref = (commande or {}).get("microcontroleur", {}).get("ref") if commande else None
    instances: dict[str, list[dict[str, Any]]] = {}
    for c in _consommateurs(d):
        prefixe = "M" if c.get("pilote") or c.get("signaux", {}).get("can") else ("U" if c["nom"] == mcu_ref else "A")
        passif = float(c.get("courant_crete_A") or 0.0) <= 0.0 and not c.get("pilote")
        for k in range(int(c.get("quantite") or 1)):
            # contact passif (bouton, fin de course) : une borne sur l'entrée (rappel interne), l'autre à la masse
            # moteur piloté : ses seules bornes sont ses phases, reliées au pilote plus bas
            inst = n.composant("S" if passif else prefixe, c["nom"], c["nom"],
                               [] if c.get("pilote") else ["GND"] if passif else ["VCC", "GND"])
            inst["_c"] = c
            instances.setdefault(c["nom"], []).append(inst)
            if not c.get("pilote"):
                n.relier(GND, inst, "GND")
    mcu = (instances.get(mcu_ref) or [None])[0]
    # ---- rails : régulateur, rail amont ou carte de commande
    regs = {comp["role"]: comp for comp in a.get("composants") or []}
    mentions: dict[str, int] = {}
    for r in a.get("rails") or []:
        for nom in r.get("charges") or []:
            mentions[nom] = mentions.get(nom, 0) + 1
    for r in a.get("rails") or []:
        net = _nom_rail(r["rail"])
        src = r.get("source") or ""
        if "carte de commande" in src and mcu is not None:
            n.relier(net, mcu, "3V3_OUT")
        elif "BEC" in src:
            fc = next((i for nom, li in instances.items() for i in li if "contrôleur de vol" in nom.lower()), None)
            if fc is not None:
                n.relier(net, fc, "BEC_5V")
            else:
                ecarts.append(f"rail {r['rail']} : contrôleur de vol introuvable pour son BEC")
        else:
            comp = next((v for k, v in regs.items() if k.startswith(f"régulateur du rail {r['rail']}")), None)
            if comp is None:
                ecarts.append(f"rail {r['rail']} : aucun régulateur au dossier")
                continue
            u = n.composant("U", comp["ref"], f"régulateur du rail {r['rail']}", ["VIN", "GND", "VOUT"])
            n.relier(GND, u, "GND")
            m = re.search(r"sur le rail (\S+)$", src)
            n.relier(_nom_rail(m.group(1)) if m else BUS, u, "VIN")
            n.relier(net, u, "VOUT")
        for nom in [x for x in r.get("charges") or [] if not x.startswith("rail ")]:   # « rail … (via …) » : étage aval
            # une unité par mention (deux capteurs identiques peuvent être sur deux branches d'un même rail)
            # (un rail non partagé ne nomme qu'une fois une charge en plusieurs exemplaires : il les porte tous)
            libres = [i for i in instances.get(nom, []) if not _alimente(n, i)]
            if not libres:
                ecarts.append(f"rail {r['rail']} : charge « {nom} » absente des consommateurs du dossier")
            for i in libres if mentions.get(nom, 0) <= 1 else libres[:1]:
                n.relier(net, i, "VCC")
    # ---- charges du bus et moteurs pilotés
    pilotes = [comp for ss in d.get("sous_systemes") or [] for comp in ss.get("composants") or []
               if comp.get("role", "").startswith("pilote de ")]
    pilote_de: dict[str, list[dict[str, Any]]] = {}
    for p in pilotes:
        nom = p["role"][len("pilote de "):]
        for k in range(int(p.get("quantite") or 1)):
            u = n.composant("U", p["ref"], p["role"], ["VM", "GND"])
            n.relier(BUS, u, "VM")
            n.relier(GND, u, "GND")
            pilote_de.setdefault(nom, []).append(u)
    for nom, insts in instances.items():
        for i, inst in enumerate(insts):
            c = inst["_c"]
            alim = any((inst["ref"], "VCC") in nds for nds in n.reseaux.values())
            if c.get("pilote"):
                pl = pilote_de.get(nom) or []
                if not pl:
                    ecarts.append(f"{nom} : piloté ({c['pilote']}) sans pilote au dossier")
                    continue
                voies = -(-len(insts) // len(pl))             # voies par pilote (plafond)
                u, voie = pl[min(len(pl) - 1, i // voies)], i % voies + 1
                phases = ["A", "B", "C", "D"] if c["pilote"] == "pas_a_pas" else ["+", "-"]
                for ph in phases:
                    n.relier(f"{inst['ref']}_{ph}", u, f"OUT{voie}{ph}")
                    n.relier(f"{inst['ref']}_{ph}", inst, f"M{ph}")
            elif c.get("rail") == "bus" and not alim:
                n.relier(BUS, inst, "VCC")
    # ---- signaux du brochage
    table = ((commande or {}).get("brochage") or {}).get("table") or []
    if table and mcu is None:
        ecarts.append("brochage sans microcontrôleur parmi les charges")
    can_libres = [i for li in instances.values() for i in li if (i["_c"].get("signaux") or {}).get("can")]
    ponts_spi = [i for nom, li in instances.items() for i in li if "MCP2515" in nom]
    adaptateurs = [i for nom, li in instances.items() for i in li if "bus série" in nom.lower()]
    servos_bus = [i for li in instances.values() for i in li if (i["_c"].get("signaux") or {}).get("uart_bus")]
    transc = [i for nom, li in instances.items() for i in li if "SN65HVD230" in nom]
    # plusieurs cartes temps réel : chacune répète les bus CAN (et le SPI de ses contrôleurs) ; le reste sur la n° 1
    cartes = instances.get(mcu_ref) or []
    n_can = sum(1 for l in table if l["usage"].startswith("bus CAN"))
    travaux = [(0, l) for l in table] + [(j, l) for j in range(1, len(cartes)) for l in table
                                         if l["usage"].startswith(("bus CAN", "SPI"))]
    spi_de: dict[int, list[dict[str, Any]]] = {}
    for j, ligne in travaux if mcu is not None else []:
        mcu = cartes[j]
        suffixe = f"{j + 1}" if len(cartes) > 1 else ""
        usage, broches = ligne["usage"], ligne["broches"]
        cibles = [i for nom, li in instances.items() for i in li if nom in usage and i not in cartes]
        if usage.startswith("bus I2C"):
            for b, sig in zip(broches, ("SDA", "SCL")):
                n.relier(f"I2C_{sig}", mcu, b)
                for i in cibles:
                    n.relier(f"I2C_{sig}", i, sig)
        elif usage.startswith("SPI"):
            for b, sig in zip(broches, ("SCK", "MOSI", "MISO")):
                n.relier(f"SPI{suffixe}_{sig}", mcu, b)
                for i in spi_de.get(j, []):
                    n.relier(f"SPI{suffixe}_{sig}", i, sig)
        elif usage.startswith("bus CAN"):
            k = re.search(r"n° (\d+)", usage)
            k = (int(k.group(1)) if k else 1) + j * n_can
            cap = re.search(r"jusqu'à (\d+)", usage)
            cap = int(cap.group(1)) if cap else len(can_libres)
            via_spi = "MCP2515" in usage
            pont = (ponts_spi.pop(0) if via_spi and ponts_spi else
                    transc.pop(0) if not via_spi and transc else None)
            if pont is None:
                ecarts.append(f"bus CAN n° {k} : aucun contrôleur ou émetteur-récepteur pour le relier")
                continue
            if via_spi:
                spi_de.setdefault(j, []).append(pont)
                for b, sig in zip(broches, ("CS", "INT")):
                    n.relier(f"CAN{k}_{sig}", mcu, b)
                    n.relier(f"CAN{k}_{sig}", pont, sig)
            else:
                for b, sig in zip(broches, ("TX", "RX")):
                    n.relier(f"CAN{k}_{sig}", mcu, b)
                    n.relier(f"CAN{k}_{sig}", pont, "D" if sig == "TX" else "R")
            for sig in ("CANH", "CANL"):
                n.relier(f"CAN{k}_{sig[3:]}", pont, sig)
            for act in can_libres[:cap]:
                for sig in ("CANH", "CANL"):
                    n.relier(f"CAN{k}_{sig[3:]}", act, sig)
            can_libres = can_libres[cap:]
        elif ligne.get("roles") == ["VBAT"]:
            # pont diviseur des organes d'usage, pris sur le bus (après la coupure : aucun courant tiré batterie au repos),
            # filtré par 100 nF pour l'échantillonneur de l'ADC
            pont = next((o for o in d.get("organes_usage") or [] if o["organe"] == "mesure de la tension batterie"), None)
            if pont is None:
                ecarts.append(f"{usage} : pas de pont diviseur dans les organes d'usage")
                continue
            for role, val, a_, b_ in (("haut", f"{pont['r1_kohm']:g} kΩ", BUS, "VBAT_MES"),
                                      ("bas", f"{pont['r2_kohm']:g} kΩ", "VBAT_MES", GND)):
                r = n.composant("R", val, f"pont de mesure de la batterie ({role})", ["1", "2"])
                r["empreinte"] = "Resistor_SMD:R_0603_1608Metric"
                n.relier(a_, r, "1")
                n.relier(b_, r, "2")
            cf = n.composant("C", "100 nF 16 V X7R", "filtre de la mesure de la batterie", ["1", "2"])
            cf["empreinte"] = "Capacitor_SMD:C_0603_1608Metric"
            n.relier("VBAT_MES", cf, "1")
            n.relier(GND, cf, "2")
            n.relier("VBAT_MES", mcu, broches[0])
        elif "bus série" in usage:
            if not adaptateurs:
                ecarts.append(f"{usage} : aucun adaptateur de bus série au dossier")
                continue
            ad = adaptateurs[0]
            for b, sig in zip(broches, ("TX", "RX")):
                n.relier(f"SERIE_{sig}", mcu, b)
                n.relier(f"SERIE_{sig}", ad, "RX" if sig == "TX" else "TX")
            for sv in servos_bus:
                n.relier("SERVO_DATA", sv, "DATA")
            n.relier("SERVO_DATA", ad, "DATA")
        else:
            m = re.match(r"(\w+) (.+?)(?: n° (\d+))?$", usage)
            if not m or not cibles:
                ecarts.append(f"broches {', '.join(broches)} ({usage}) : aucun appareil nommé à relier")
                continue
            sig, nom, num = m.group(1), m.group(2), int(m.group(3) or 1)
            if nom in pilote_de:                          # un moteur piloté reçoit ses signaux sur son pilote
                pl, insts = pilote_de[nom], instances.get(nom) or [None]
                cible = pl[min(len(pl) - 1, (num - 1) // -(-len(insts) // len(pl)))]
            else:
                li = instances.get(nom) or cibles
                cible = li[min(num, len(li)) - 1]
            for b in broches:
                reseau = f"{sig}_{cible['ref']}_{b}"
                n.relier(reseau, mcu, b)
                n.relier(reseau, cible, f"{sig}{sum(1 for x in cible['broches'] if x.startswith(sig)) + 1}")
    if can_libres:
        ecarts.append(f"{len(can_libres)} actionneurs CAN sans bus : {', '.join(sorted({i['valeur'] for i in can_libres}))[:200]}")
    # ---- découplage : chaque condensateur du bus sert les charges à découpage du bus (pilotes, actionneurs), réparties
    servis = [c["ref"] for c in n.composants if c["ref"][0] in "MU" and c["role"].startswith(("pilote de", "actionneur", "axe"))
              and any((c["ref"], b) in n.reseaux.get(BUS, []) for b in ("VCC", "VM"))]
    servis += [c["ref"] for c in n.composants if c["role"].startswith("pilote de") and c["ref"] not in servis
               and any(r == c["ref"] for r, _ in n.reseaux.get(BUS, []))]
    for k, c_ in enumerate(condos):
        c_["decouple"] = servis[k::len(condos)] if servis else []
    # ---- contrôles
    flottants = sorted(k for k, v in n.reseaux.items() if len(v) < 2)
    sans_alim = [c["ref"] for c in n.composants if "VCC" in c["broches"]
                 and not any((c["ref"], "VCC") in v for v in n.reseaux.values())]
    sans_masse = [c["ref"] for c in n.composants if "GND" in c["broches"] and (c["ref"], "GND") not in n.reseaux[GND]]
    verifs = [
        {"critere": "netlist : aucun réseau à une seule broche (fil en l'air)", "valeur": len(flottants), "seuil": 0,
         "sens": "<=", "unite": "", "ok": not flottants, "detail": ", ".join(flottants[:8])},
        {"critere": "netlist : chaque composant alimenté et à la masse", "valeur": len(sans_alim) + len(sans_masse),
         "seuil": 0, "sens": "<=", "unite": "", "ok": not sans_alim and not sans_masse,
         "detail": ", ".join(sans_alim + sans_masse)[:200]},
        {"critere": "netlist : chaque rail et chaque ligne du brochage reliés", "valeur": len(ecarts), "seuil": 0,
         "sens": "<=", "unite": "", "ok": not ecarts, "detail": " ; ".join(ecarts)[:300]},
    ]
    for c in n.composants:
        c.pop("_c", None)
    return {"composants": n.composants, "reseaux": n.reseaux, "verifications": verifs, "ecarts": ecarts}


def _q(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def kicad(net: dict[str, Any], titre: str = "") -> str:
    """Netlist au format KiCad (export version E) : composants avec leur valeur, réseaux avec broche et fonction."""
    numeros = {c["ref"]: {b: str(i + 1) for i, b in enumerate(c["broches"])} for c in net["composants"]}
    lignes = ['(export (version "E")', f'  (design (source {_q(titre)}) (tool "AuroraIA engineering_netlist"))', "  (components"]
    for c in net["composants"]:
        lignes.append(f'    (comp (ref {_q(c["ref"])}) (value {_q(c["valeur"][:120])}) (footprint {_q(c.get("empreinte") or "")}) '
                      f'(property (name "role") (value {_q(c["role"][:120])})))')
    lignes += ["  )", "  (nets"]
    for code, (nom, noeuds) in enumerate(sorted(net["reseaux"].items()), 1):
        lignes.append(f"    (net (code {_q(code)}) (name {_q(nom)})")
        for ref, b in noeuds:
            lignes.append(f"      (node (ref {_q(ref)}) (pin {_q(numeros[ref][b])}) (pinfunction {_q(b)}))")
        lignes.append("    )")
    lignes += ["  )", ")", ""]
    return "\n".join(lignes)


# --------------------------------------------------------------------------- netlist neutre (contrat avec les cartes)

_SORTIES = {"VOUT", "3V3_OUT", "BEC_5V", "+"}
_ENTREES_ALIM = {"VCC", "VIN", "VM"}


def _broche_moteur(nom: str) -> bool:
    """Phase d'un moteur (M+, M-, MA…MD) ; pas MISO ni MOSI."""
    return re.fullmatch(r"M(\+|-|[A-D])", nom) is not None


def _type_broche(nom: str) -> str:
    if nom in _SORTIES:
        return "power_out"
    if nom in _ENTREES_ALIM or nom in ("GND", "-"):
        return "power_in"
    if nom in ("1", "2", "K", "A", "G", "D", "S", "+") or nom.startswith(("OUT", "M+", "M-", "MA", "MB", "MC", "MD")):
        return "passive"
    return "bidir"


def neutre(net: dict[str, Any], d: dict[str, Any]) -> dict[str, Any]:
    """Netlist neutre, contrat de `engineering_pcb*` (cartes routées) : composants et broches typées avec leur courant,
    réseaux avec classe (puissance, signal, haute_vitesse, masse), tension et courants continu et de crête, qui servent
    à dimensionner les pistes (IPC-2152)."""
    a = d.get("architecture_electrique") or {}
    v_bus = (a.get("tension_bus_V") or [0, 0, 0])
    i_bus = (float(a.get("courant_moyen_A") or 0.0), float(a.get("courant_crete_A") or 0.0))
    par_nom = {c["nom"]: c for c in _consommateurs(d)}
    rails = {_nom_rail(r["rail"]): r for r in a.get("rails") or []}
    courant_broche: dict[tuple[str, str], tuple[float, float]] = {}
    for c in net["composants"]:
        src = par_nom.get(c["valeur"])
        for b in c["broches"]:
            if src and (b == "VCC" or _broche_moteur(b)):
                courant_broche[(c["ref"], b)] = (float(src.get("courant_moyen_A") or 0.0), float(src.get("courant_crete_A") or 0.0))
    reseaux = []
    for nom, noeuds in sorted(net["reseaux"].items()):
        if nom == GND:
            classe, tension, ic = "masse", 0.0, i_bus
        elif nom in (BUS, "VBAT", "VBAT_PROT", "Q_MID") or nom == "VBUS_ARM":
            classe, tension, ic = "puissance", float(v_bus[-1]), i_bus
        elif nom in rails:
            r = rails[nom]
            classe, tension, ic = "puissance", float(r["tension_V"]), (float(r["courant_A"]) * 0.6, float(r["courant_A"]))
        elif any(courant_broche.get(nd) for nd in noeuds):
            moy = max(courant_broche.get(nd, (0, 0))[0] for nd in noeuds)
            cr = max(courant_broche.get(nd, (0, 0))[1] for nd in noeuds)
            classe, tension, ic = "puissance", float(v_bus[-1]), (moy, cr)
        elif nom in ("EN", "EN_ARM", "DGATE", "HGATE"):
            classe, tension, ic = "signal", float(v_bus[-1]) + (12.0 if nom.endswith("GATE") else 0.0), (0.001, 0.01)
        else:
            classe = "haute_vitesse" if nom.startswith("CAN") and nom.endswith(("_H", "_L")) else "signal"
            tension, ic = 3.3, (0.01, 0.02)
        r_net = {"nom": nom, "classe": classe, "tension_V": round(tension, 2), "courant_cont_A": round(ic[0], 3),
                 "courant_crete_A": round(ic[1], 3), "noeuds": [[ref, b] for ref, b in noeuds]}
        if classe == "haute_vitesse":
            r_net["impedance_ohm"] = 120.0          # paire différentielle CAN (ISO 11898)
        reseaux.append(r_net)
    composants = []
    for c in net["composants"]:
        extra = {k: c[k] for k in ("empreinte", "decouple") if c.get(k)}
        composants.append({**extra, "ref": c["ref"], "valeur": c["valeur"], "role": c["role"], "reference_catalogue": c["valeur"],
                           "broches": [{"num": (c.get("numeros") or {}).get(b, str(i + 1)), "nom": b,
                                        "type_elec": "no_connect" if b in (c.get("non_connectees") or []) else _type_broche(b),
                                        "courant_A": round(courant_broche.get((c["ref"], b), (0.0, 0.0))[1], 3)}
                                       for i, b in enumerate(c["broches"])]})
    # les nœuds désignent les broches par leur numéro
    num = {c["ref"]: {b["nom"]: b["num"] for b in c["broches"]} for c in composants}
    for r in reseaux:
        r["noeuds"] = [[ref, num[ref][b]] for ref, b in r["noeuds"]]
    return {"schema": "aurora.netlist.v1", "titre": d.get("titre"), "composants": composants, "nets": reseaux,
            "verifications": net["verifications"]}
