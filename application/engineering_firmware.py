"""Firmware de base généré depuis le brochage du dossier de conception (projet PlatformIO).

Pour chaque microcontrôleur temps réel du dossier, `generer` écrit un projet PlatformIO complet :

- `platformio.ini` : plateforme et carte tirées du catalogue (`pio`), bibliothèques nécessaires (WDT_T4 sur Teensy, FlexCAN_T4 étant
  livré avec son framework, Servo hors Teensy et RP2040) ;
- `include/broches.h` : une constante par broche attribuée, nommée d'après le composant et le rôle du signal (`roles` du
  brochage : PWM, IN1, STEP, DIR, EN_N, TRIG…), avec le libellé du brochage en commentaire ;
- `src/main.cpp` : initialisation de chaque bus (I2C avec inventaire des adresses au démarrage, SPI, CAN intégré ou MCP2515 à
  quartz de 16 MHz, UART matériels, PCA9685, I2S), moteurs à courant continu (sens + PWM, rapport cyclique plafonné à la
  valeur du dossier quand le moteur est sous-volté), pilotes pas à pas (impulsions non bloquantes), servos, entrées
  analogiques et logiques publiées en télémétrie, chien de garde matériel et arrêt sûr ;
- `PROTOCOLE.md` : le protocole série du calculateur principal (ou d'un terminal) vers la carte.

Sûreté : la carte démarre désarmée ; elle s'arme sur la commande `A` et se désarme seule si aucune commande valable n'arrive
pendant `DELAI_SECURITE_MS` (sorties au repos : PWM à 0, validations des pilotes coupées, servos relâchés, impulsions des pas
à pas arrêtées ; les actionneurs CAN cessent de recevoir des consignes et appliquent leur propre délai de sécurité). Le
chien de garde matériel redémarre la carte si la boucle se bloque. L'arrêt d'urgence reste matériel (chaîne EN du
contrôleur de protection), le firmware ne le remplace pas.

`verifier_compilation` compile le projet : `pio run` quand PlatformIO et ses paquets sont disponibles, sinon, pour les
cartes AVR, avr-g++ sur le cœur Arduino installé (`arduino-core-avr`) ; ailleurs la compilation est déclarée non vérifiée.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

from application import engineering_catalogue as cat

VERSION = "1"
DELAI_SECURITE_MS = 200        # sans commande valable pendant ce délai, la carte se désarme (5 consignes perdues à 25 Hz)
CHIEN_DE_GARDE_MS = 1000       # boucle bloquée plus longtemps : redémarrage matériel
TELEMETRIE_MS = 20             # 50 Hz
DEBIT_SERIE_USB = 115200
DEBIT_BUS_SERVO = 1_000_000    # bus série demi-duplex des servos (Dynamixel, Feetech : 1 Mbit/s par défaut)
DEBIT_UART = 115200            # lidars et GNSS : débit usuel des fiches (TFmini-S 115 200, M10Q 115 200)
SERVO_REPOS_US = 1500
ENTREES = {"ECHO", "DOUT", "INT", "DIO0", "SORTIE", "CONTACT", "ONEWIRE", "MISO"}
ENTREES_TIRAGE = {"CONTACT", "ONEWIRE", "INT"}          # entrée avec tirage interne au +
# registres CNF1-3 du MCP2515 (fiche Microchip, tableau des temps de bit), par quartz et débit
MCP2515_CNF = {(16, 1_000_000): (0x00, 0xD0, 0x82), (16, 500_000): (0x00, 0xF0, 0x86), (16, 250_000): (0x41, 0xF1, 0x85),
               (8, 500_000): (0x00, 0x90, 0x82), (8, 250_000): (0x00, 0xB1, 0x85)}


def _ident(texte: str, maxi: int = 28) -> str:
    t = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    t = re.sub(r"\(.*?\)", "", t)
    t = re.sub(r"[^A-Za-z0-9]+", "_", t).strip("_").upper()
    return (t[:maxi].rstrip("_") or "X")


def _numero(nom: str) -> str:
    """Nom de broche du catalogue → expression Arduino (D13 → 13, A0 → A0, GP18 → 18, GPIO18 → 18)."""
    m = re.fullmatch(r"(?:D|GP|GPIO)(\d+)", nom)
    if m:
        return m.group(1)
    if re.fullmatch(r"A\d+", nom):
        return nom
    raise ValueError(f"broche inconnue : {nom}")


def _commandes(d: dict[str, Any]) -> list[dict[str, Any]]:
    return [ss for ss in d.get("sous_systemes") or [] if ss.get("brochage")]


def _mcu(ref: str) -> dict[str, Any] | None:
    return next((m for m in cat.MICROCONTROLEURS if m["ref"] == ref), None)


def _plafonds(d: dict[str, Any]) -> dict[str, float]:
    """Rapport cyclique maximal par composant piloté (moteur sous-volté), tiré des pilotes du dossier."""
    out = {}
    for ss in d.get("sous_systemes") or []:
        for c in ss.get("composants") or []:
            role = c.get("role") or ""
            if role.startswith("pilote de ") and c.get("rapport_cyclique_max"):
                out[role[len("pilote de "):]] = float(c["rapport_cyclique_max"])
    return out


# --------------------------------------------------------------------------- modèle intermédiaire

def _modele(d: dict[str, Any], ss: dict[str, Any]) -> dict[str, Any]:
    b = ss["brochage"]
    mcu = _mcu(b["microcontroleur"])
    if mcu is None or not mcu.get("pio"):
        raise ValueError(f"pas de cible PlatformIO pour {b['microcontroleur']}")
    plafonds = _plafonds(d)
    noms_pris: dict[str, int] = {}

    def nommer(base: str) -> str:
        n = noms_pris.get(base, 0)
        noms_pris[base] = n + 1
        return base if n == 0 else f"{base}_{n + 1}"

    m: dict[str, Any] = {"mcu": mcu, "constantes": [], "sorties": [], "entrees": [], "analogiques": [], "can": [],
                         "uarts": [], "moteurs": [], "pas": [], "i2c": None, "spi": None, "i2s": None, "pca9685": None,
                         "ecarts": [], "plafonds": {}, "vbat": None, "noeuds_can": []}
    pont = next((o for o in d.get("organes_usage") or [] if o["organe"] == "mesure de la tension batterie"), None)
    groupes: dict[tuple[str, int], dict[str, str]] = {}
    for ligne in b["table"]:
        t = ligne.get("type")
        roles = ligne.get("roles") or []
        if t == "i2c":
            m["i2c"] = {"sda": _numero(ligne["broches"][0]), "scl": _numero(ligne["broches"][1]),
                        "attendus": len(ligne.get("composants") or []) + (1 if "PCA9685" in ligne["usage"] else 0)}
            continue
        if t == "pca9685":
            m["pca9685"] = {"voies": int(ligne.get("voies") or 16), "composants": ligne.get("composants") or []}
            continue
        if t == "spi":
            m["spi"] = {"broches": [_numero(x) for x in ligne["broches"]], "materiel": ligne.get("materiel", True)}
            continue
        broches = ligne["broches"]
        comp = ligne.get("composant") or ""
        base = _ident(comp) + (f"_{ligne['indice']}" if ligne.get("indice") and t not in ("can",) else "")
        if t == "can":
            k = int(ligne.get("indice") or len(m["can"]) + 1)
            info = ligne.get("can") or {}
            bus = {"indice": k, "controleur": info.get("controleur", "natif"), "objet": ligne.get("objet"),
                   "debit": int(info.get("debit_bit_s") or 1_000_000), "noeuds": info.get("noeuds_max")}
            for r, x in zip(roles, broches):
                nom = nommer(f"CAN{k}_{r}")
                m["constantes"].append((nom, _numero(x), ligne["usage"]))
                bus[r.lower()] = nom
            m["can"].append(bus)
            # ordre des nœuds tracé sur la maquette (faisceau) : identifiant 1…n le long de la chaîne
            trace = next((x for x in ((d.get("faisceau") or {}).get("bus_can") or {}).get("bus") or []
                          if x.get("indice") == k), None)
            if trace:
                for i, piece in enumerate(trace["ordre"], 1):
                    m["noeuds_can"].append({"bus": k, "id": i, "piece": piece,
                                            "nom": nommer("NOEUD_" + _ident(piece.removesuffix("_carter")))})
            continue
        if t == "i2s":
            noms = []
            for r, x in zip(roles, broches):
                nom = nommer(f"{base}_{r}")
                m["constantes"].append((nom, _numero(x), ligne["usage"]))
                noms.append(nom)
            m["i2s"] = {"objet": ligne.get("objet"), "noms": noms}
            continue
        if t in ("uart", "bus_servo"):
            noms = []
            for r, x in zip(roles, broches):
                nom = nommer(f"{'BUS_SERVO' if t == 'bus_servo' else base}_{r}")
                m["constantes"].append((nom, _numero(x), ligne["usage"]))
                noms.append(nom)
            m["uarts"].append({"objet": ligne.get("objet"), "tx": noms[0], "rx": noms[1], "usage": ligne["usage"],
                               "debit": DEBIT_BUS_SERVO if t == "bus_servo" else DEBIT_UART})
            continue
        if t not in ("pwm", "adc", "gpio") or len(broches) != 1:
            m["ecarts"].append(f"ligne du brochage non prise en charge : {ligne['usage']}")
            continue
        role = roles[0] if roles else t.upper()
        nom = nommer(f"{base}_{role}")
        m["constantes"].append((nom, _numero(broches[0]), ligne["usage"]))
        groupes.setdefault((comp, int(ligne.get("indice") or 1)), {})[role] = nom
        if t == "adc":
            m["analogiques"].append({"nom": nom, "libelle": ligne["usage"]})
            if role == "VBAT" and pont:
                # tension batterie = lecture × Vréf / pleine échelle × (R1 + R2) / R2 ; désarmement sous la tension minimale
                m["vbat"] = {"nom": nom, "gain": (pont["r1_kohm"] + pont["r2_kohm"]) / pont["r2_kohm"],
                             "vref_mV": round(1000 * float(mcu["logique_V"])), "pleine_echelle": (1 << int(mcu.get("adc_bits") or 10)) - 1,
                             "min_mV": round(1000 * float(pont["tension_min_V"])), "max_mV": round(1000 * float(pont["tension_max_V"]))}
        elif t == "pwm":
            if ligne.get("nature") == "servo":
                m["sorties"].append({"nom": nom, "type": "servo", "repos": SERVO_REPOS_US, "libelle": ligne["usage"]})
            else:
                plaf = plafonds.get(comp, 1.0)
                m["sorties"].append({"nom": nom, "type": "pwm", "repos": 0, "max_pm": int(round(1000 * plaf)),
                                     "libelle": ligne["usage"]})
                if plaf < 1.0:
                    m["plafonds"][comp] = plaf
        else:
            if role in ENTREES:
                m["entrees"].append({"nom": nom, "tirage": role in ENTREES_TIRAGE, "libelle": ligne["usage"]})
            elif re.fullmatch(r"GPIO\d+", role):
                # rôle inconnu : entrée haute impédance (une sortie forcée pourrait court-circuiter l'appareil)
                m["entrees"].append({"nom": nom, "tirage": False, "libelle": ligne["usage"] + " (rôle inconnu : entrée)"})
                m["ecarts"].append(f"rôle du signal inconnu ({ligne['usage']}) : broche laissée en entrée")
            else:
                repos = 1 if role.endswith("_N") else 0          # validation active à l'état bas : repos = haut
                m["sorties"].append({"nom": nom, "type": "gpio", "repos": repos, "libelle": ligne["usage"]})
    # moteurs à courant continu et pas à pas, regroupés par composant et exemplaire
    for (comp, q), r in groupes.items():
        if "STEP" in r and "DIR" in r:
            m["pas"].append({"nom": f"{_ident(comp)}_{q}", "step": r["STEP"], "dir": r["DIR"], "en_n": r.get("EN_N")})
        elif "PWM" in r and ("IN1" in r or "INA" in r or "DIR" in r):
            m["moteurs"].append({"nom": f"{_ident(comp)}_{q}", "pwm": r["PWM"], "a": r.get("IN1") or r.get("INA") or r["DIR"],
                                 "b": r.get("IN2") or r.get("INB"), "valid": r.get("STBY") or r.get("EN"),
                                 "genre": "sens_pwm"})
        elif "RPWM" in r and "LPWM" in r:
            m["moteurs"].append({"nom": f"{_ident(comp)}_{q}", "pwm": r["RPWM"], "a": r["LPWM"], "b": None,
                                 "valid": r.get("R_EN"), "valid2": r.get("L_EN"), "genre": "deux_pwm"})
        elif "IN1" in r and "IN2" in r and {r["IN1"], r["IN2"]} <= {s["nom"] for s in m["sorties"] if s["type"] == "pwm"}:
            # pont à deux entrées PWM (DRV8833) : avant sur IN1, arrière sur IN2
            m["moteurs"].append({"nom": f"{_ident(comp)}_{q}", "pwm": r["IN1"], "a": r["IN2"], "b": None,
                                 "valid": None, "genre": "deux_pwm"})
    for mo in m["moteurs"]:
        comp = next((c for (c, q), r in groupes.items() if f"{_ident(c)}_{q}" == mo["nom"]), "")
        mo["max_pm"] = int(round(1000 * plafonds.get(comp, 1.0)))
    if b.get("manques"):
        m["ecarts"].append("brochage incomplet : " + ", ".join(b["manques"]))
    return m


# --------------------------------------------------------------------------- génération du code

def _platformio_ini(m: dict[str, Any], env: str) -> str:
    mcu, pio = m["mcu"], m["mcu"]["pio"]
    libs = []
    plateforme = pio["platform"]
    teensy = plateforme == "teensy"
    # Teensy : FlexCAN_T4 est livré avec le framework (framework-arduinoteensy/libraries) ; WDT_T4 n'est pas au registre
    # PlatformIO, il se prend à sa source (compilation vérifiée sur le PC le 06/12, Teensy 4.1)
    if teensy:
        libs.append("https://github.com/tonton81/WDT_T4.git")
    servos = any(s["type"] == "servo" for s in m["sorties"])
    if servos and plateforme == "atmelavr":
        libs.append("arduino-libraries/Servo")
    if servos and plateforme == "espressif32":
        libs.append("madhephaestus/ESP32Servo")
    lignes = [f"; projet généré par Aurora (engineering_firmware v{VERSION}) depuis le brochage du dossier",
              f"; carte : {mcu['ref']}", "", f"[env:{env}]", f"platform = {plateforme}", f"board = {pio['board']}",
              "framework = arduino", f"monitor_speed = {DEBIT_SERIE_USB}"]
    if pio.get("core"):
        lignes.append(f"board_build.core = {pio['core']}")
    if teensy:
        lignes.append("build_flags = -D USB_SERIAL")
    if libs:
        lignes.append("lib_deps =")
        lignes += [f"  {x}" for x in libs]
    return "\n".join(lignes) + "\n"


def _broches_h(m: dict[str, Any], titre: str) -> str:
    out = ["// Broches du microcontrôleur, générées depuis le brochage du dossier de conception (ne pas modifier à la main).",
           f"// {titre} — {m['mcu']['ref']}", "#pragma once", "#include <Arduino.h>", ""]
    if m["i2c"]:
        out += [f"constexpr uint8_t I2C_SDA = {m['i2c']['sda']};", f"constexpr uint8_t I2C_SCL = {m['i2c']['scl']};"]
    if m["spi"]:
        for r, x in zip(("SCK", "MOSI", "MISO"), m["spi"]["broches"]):
            out.append(f"constexpr uint8_t SPI_{r} = {x};")
    for nom, num, libelle in m["constantes"]:
        out.append(f"constexpr uint8_t {nom} = {num};  // {libelle}")
    if m.get("noeuds_can"):
        out += ["", "// Nœuds CAN : identifiant à programmer dans chaque actionneur (ordre de la chaîne sur la maquette)",
                "struct NoeudCan { uint8_t bus; uint8_t id; };"]
        out += [f"constexpr NoeudCan {n['nom']} = {{{n['bus']}, {n['id']}}};  // {n['piece']}" for n in m["noeuds_can"]]
    return "\n".join(out) + "\n"


def _mcp2515_cpp(m: dict[str, Any]) -> str:
    quartz = int(cat.EXTENSIONS["can_spi"].get("quartz_MHz") or 16)
    debits = {b["debit"] for b in m["can"] if b["controleur"] == "mcp2515"}
    if not debits:
        return ""
    debit = debits.pop()
    cnf = MCP2515_CNF.get((quartz, debit))
    if cnf is None:
        m["ecarts"].append(f"MCP2515 : pas de réglage de temps de bit pour {quartz} MHz à {debit} bit/s")
        cnf = (0, 0, 0)
    return f"""
// ---- MCP2515 (CAN sur SPI), pilote minimal d'après la fiche Microchip DS20001801 ; quartz {quartz} MHz, {debit} bit/s
class Mcp2515 {{
 public:
  explicit Mcp2515(uint8_t cs) : cs_(cs) {{}}
  bool begin() {{
    pinMode(cs_, OUTPUT); digitalWrite(cs_, HIGH);
    select(); SPI.transfer(0xC0); deselect();            // RESET
    delay(5);
    ecrire(0x2A, 0x{cnf[0]:02X}); ecrire(0x29, 0x{cnf[1]:02X}); ecrire(0x28, 0x{cnf[2]:02X});   // CNF1, CNF2, CNF3
    ecrire(0x60, 0x60); ecrire(0x70, 0x60);              // RXB0CTRL, RXB1CTRL : tout recevoir (filtres coupés)
    ecrire(0x2B, 0x00);                                  // CANINTE : interruptions de réception lues par scrutation
    ecrire(0x0F, 0x00);                                  // CANCTRL : mode normal
    delay(2);
    return (lire(0x0E) & 0xE0) == 0x00;                  // CANSTAT : mode normal atteint
  }}
  bool envoyer(uint32_t id, const uint8_t* data, uint8_t len) {{
    if (lire(0x30) & 0x08) return false;                 // TXB0 encore occupé
    len = len > 8 ? 8 : len;
    ecrire(0x31, (uint8_t)(id >> 3)); ecrire(0x32, (uint8_t)((id & 0x07) << 5));
    ecrire(0x35, len);
    for (uint8_t i = 0; i < len; i++) ecrire(0x36 + i, data[i]);
    select(); SPI.transfer(0x81); deselect();            // RTS TXB0
    return true;
  }}
  bool recevoir(uint32_t& id, uint8_t* data, uint8_t& len) {{
    uint8_t intf = lire(0x2C);
    for (uint8_t k = 0; k < 2; k++) {{
      if (!(intf & (1 << k))) continue;
      uint8_t base = k ? 0x70 : 0x60;
      id = ((uint32_t)lire(base + 1) << 3) | (lire(base + 2) >> 5);
      len = lire(base + 5) & 0x0F; if (len > 8) len = 8;
      for (uint8_t i = 0; i < len; i++) data[i] = lire(base + 6 + i);
      modifier(0x2C, 1 << k, 0);
      return true;
    }}
    return false;
  }}
 private:
  uint8_t cs_;
  void select() {{ SPI.beginTransaction(SPISettings(10000000, MSBFIRST, SPI_MODE0)); digitalWrite(cs_, LOW); }}
  void deselect() {{ digitalWrite(cs_, HIGH); SPI.endTransaction(); }}
  void ecrire(uint8_t reg, uint8_t v) {{ select(); SPI.transfer(0x02); SPI.transfer(reg); SPI.transfer(v); deselect(); }}
  uint8_t lire(uint8_t reg) {{ select(); SPI.transfer(0x03); SPI.transfer(reg); uint8_t v = SPI.transfer(0); deselect(); return v; }}
  void modifier(uint8_t reg, uint8_t masque, uint8_t v) {{
    select(); SPI.transfer(0x05); SPI.transfer(reg); SPI.transfer(masque); SPI.transfer(v); deselect();
  }}
}};
"""


def _main_cpp(m: dict[str, Any], titre: str, n_cartes: int) -> str:
    pio = m["mcu"]["pio"]["platform"]
    teensy, esp32, avr = pio == "teensy", pio == "espressif32", pio == "atmelavr"
    rp2040 = "raspberrypi" in pio
    L: list[str] = []
    a = L.append
    a(f"// Firmware de base généré par Aurora (engineering_firmware v{VERSION}) depuis le dossier « {titre} ».")
    a(f"// Carte : {m['mcu']['ref']}. Protocole série : voir PROTOCOLE.md.")
    a("#include <Arduino.h>")
    a('#include "broches.h"')
    if m["i2c"] or m["pca9685"]:
        a("#include <Wire.h>")
    if m["spi"]:
        a("#include <SPI.h>")
    servos = [s for s in m["sorties"] if s["type"] == "servo"]
    if servos:
        a("#include <ESP32Servo.h>" if esp32 else "#include <Servo.h>")
    natifs = [b for b in m["can"] if b["controleur"] == "natif"]
    mcps = [b for b in m["can"] if b["controleur"] == "mcp2515"]
    if teensy:
        if natifs:
            a("#include <FlexCAN_T4.h>")
        a("#include <Watchdog_t4.h>")
        if m["i2s"] and m["i2s"].get("objet"):
            a("#include <Audio.h>")
    elif esp32:
        a("#include <esp_task_wdt.h>")
        if natifs:
            a("#include <driver/twai.h>")
    elif avr:
        a("#include <avr/wdt.h>")
    a("")
    a(f"constexpr uint32_t DELAI_SECURITE_MS = {DELAI_SECURITE_MS};")
    a(f"constexpr uint32_t CHIEN_DE_GARDE_MS = {CHIEN_DE_GARDE_MS};")
    a(f"constexpr uint32_t TELEMETRIE_MS = {TELEMETRIE_MS};")
    if n_cartes > 1:
        a("#ifndef CARTE_ID")
        a("#define CARTE_ID 0   // plusieurs cartes identiques : passer -D CARTE_ID=n dans build_flags")
        a("#endif")
    else:
        a("#define CARTE_ID 0")
    a("")
    # ---- tables des sorties et entrées
    a("struct Sortie { uint8_t broche; uint8_t type; int16_t repos; int16_t max_pm; };   // type : 0 logique, 1 PWM, 2 servo")
    if m["sorties"]:
        a("const Sortie SORTIES[] = {")
        for s in m["sorties"]:
            ty = {"gpio": 0, "pwm": 1, "servo": 2}[s["type"]]
            a(f"  {{{s['nom']}, {ty}, {s['repos']}, {s.get('max_pm', 1000)}}},   // {s['libelle']}")
        a("};")
    else:
        a("const Sortie SORTIES[] = {{255, 0, 0, 0}};")
    a(f"constexpr uint8_t N_SORTIES = {len(m['sorties'])};")
    entrees = m["entrees"]
    a("const uint8_t ENTREES[] = {" + (", ".join(e["nom"] for e in entrees) or "255") + "};")
    a(f"constexpr uint8_t N_ENTREES = {len(entrees)};")
    a("const uint8_t ANALOGIQUES[] = {" + (", ".join(x["nom"] for x in m["analogiques"]) or "255") + "};")
    a(f"constexpr uint8_t N_ANALOGIQUES = {len(m['analogiques'])};")
    if servos:
        a(f"Servo servos[{len(servos)}];")
    a("")
    # moteurs CC
    a("struct MoteurCC { uint8_t pwm; uint8_t a; uint8_t b; uint8_t valid; uint8_t valid2; uint8_t genre; int16_t max_pm; };")
    a("// genre 0 : sens (a, b) + PWM ; genre 1 : deux PWM (avant sur pwm, arrière sur a)")
    if m["moteurs"]:
        a("const MoteurCC MOTEURS[] = {")
        for mo in m["moteurs"]:
            g = 0 if mo["genre"] == "sens_pwm" else 1
            a(f"  {{{mo['pwm']}, {mo['a']}, {mo['b'] or 255}, {mo.get('valid') or 255}, {mo.get('valid2') or 255}, {g}, "
              f"{mo['max_pm']}}},   // {mo['nom']}" + (f" (rapport cyclique plafonné à {mo['max_pm'] / 10:.1f} %)" if mo['max_pm'] < 1000 else ""))
        a("};")
    else:
        a("const MoteurCC MOTEURS[] = {{255, 255, 255, 255, 255, 0, 0}};")
    a(f"constexpr uint8_t N_MOTEURS = {len(m['moteurs'])};")
    # pas à pas
    a("struct PasAPas { uint8_t step; uint8_t dir; uint8_t en_n; };")
    if m["pas"]:
        a("const PasAPas PAS[] = {")
        for p in m["pas"]:
            a(f"  {{{p['step']}, {p['dir']}, {p['en_n'] or 255}}},   // {p['nom']}")
        a("};")
    else:
        a("const PasAPas PAS[] = {{255, 255, 255}};")
    a(f"constexpr uint8_t N_PAS = {len(m['pas'])};")
    a("struct EtatPas { int32_t restant; uint32_t periode_us; uint32_t dernier_us; bool haut; };")
    a(f"EtatPas etat_pas[{max(1, len(m['pas']))}];")
    a("")
    # UART
    uarts = m["uarts"]
    for k, u in enumerate(uarts):
        if not u["objet"]:
            m["ecarts"].append(f"{u['usage']} : pas d'UART matériel libre (port série logiciel non généré)")
    uarts_ok = [u for u in uarts if u["objet"] and not (u["objet"] == "Serial")]
    for u in uarts:
        if u["objet"] == "Serial":
            m["ecarts"].append(f"{u['usage']} : l'UART matériel est celui de l'USB ; port partagé, non piloté par le firmware")
    a("HardwareSerial* const UARTS[] = {" + (", ".join(f"&{u['objet']}" for u in uarts_ok) or "nullptr") + "};")
    a(f"constexpr uint8_t N_UARTS = {len(uarts_ok)};")
    a("")
    # CAN
    for b in natifs:
        if teensy and b["objet"]:
            a(f"FlexCAN_T4<{b['objet']}, RX_SIZE_256, TX_SIZE_64> can{b['indice']};   // bus CAN n° {b['indice']}")
        elif not esp32:
            m["ecarts"].append(f"bus CAN n° {b['indice']} : contrôleur intégré non pris en charge sur {m['mcu']['ref']}")
    if len([b for b in natifs if esp32]) > 1:
        m["ecarts"].append("ESP32 : un seul contrôleur TWAI ; seul le premier bus CAN intégré est initialisé")
    if mcps:
        L.append(_mcp2515_cpp(m))
        for b in mcps:
            a(f"Mcp2515 can{b['indice']}({b['cs']});   // bus CAN n° {b['indice']}")
    if m["pca9685"]:
        a("")
        a("// ---- PCA9685 (16 voies PWM sur I2C, adresse 0x40), servos à 50 Hz")
        a("constexpr uint8_t PCA9685_ADR = 0x40;")
        a("void pca_ecrire(uint8_t reg, uint8_t v) { Wire.beginTransmission(PCA9685_ADR); Wire.write(reg); Wire.write(v); Wire.endTransmission(); }")
        a("void pca_debut() {")
        a("  pca_ecrire(0x00, 0x10);                     // MODE1 : sommeil (le prédiviseur ne s'écrit qu'en sommeil)")
        a("  pca_ecrire(0xFE, 121);                      // PRE_SCALE = round(25 MHz / (4096 × 50 Hz)) − 1")
        a("  pca_ecrire(0x00, 0x20); delay(1);           // réveil, auto-incrément")
        a("}")
        a("void pca_voie(uint8_t voie, uint16_t largeur_us) {   // 0 : voie coupée (servo relâché)")
        a("  uint16_t n = largeur_us ? (uint16_t)((uint32_t)largeur_us * 4096UL / 20000UL) : 0;")
        a("  Wire.beginTransmission(PCA9685_ADR); Wire.write(0x06 + 4 * voie);")
        a("  Wire.write(0); Wire.write(0); Wire.write(n & 0xFF); Wire.write(n ? (n >> 8) : 0x10); Wire.endTransmission();")
        a("}")
        a(f"constexpr uint8_t N_VOIES_PCA = {m['pca9685']['voies']};")
    if teensy and m["i2s"] and m["i2s"].get("objet"):
        a("")
        a(f"// ---- son : {m['i2s']['objet']} (bibliothèque Audio de PJRC), bip de signalisation")
        a("AudioSynthWaveformSine bip;")
        a(f"{m['i2s']['objet']} sortie_son;")
        a("AudioConnection cordon_g(bip, 0, sortie_son, 0);")
        a("AudioConnection cordon_d(bip, 0, sortie_son, 1);")
        a("uint32_t fin_bip_ms = 0;")
    elif m["i2s"]:
        m["ecarts"].append("I2S : broches réservées, pilote audio à brancher sur cette carte (bip non généré)")
    if teensy:
        a("WDT_T4<WDT1> chien;")
    a("")
    vb = m["vbat"]
    if vb:
        a(f"// mesure de la batterie : pont diviseur ×{vb['gain']:.3f}, Vréf {vb['vref_mV']} mV, pleine échelle {vb['pleine_echelle']}")
        a(f"constexpr uint32_t VBAT_MIN_MV = {vb['min_mV']};   // tension minimale du bus (coupure de décharge)")
        a("constexpr uint32_t VBAT_DUREE_BASSE_MS = 1000;      // sous le minimum plus longtemps : désarmement")
        a("uint32_t vbat_mV = 0; uint32_t vbat_basse_depuis_ms = 0;")
        a("void mesurer_batterie() {")
        a(f"  uint32_t brut = (uint32_t)analogRead({vb['nom']}) * {vb['vref_mV']}UL / {vb['pleine_echelle']}UL;")
        a(f"  uint32_t v = (uint32_t)(brut * {vb['gain']:.4f}f);")
        a("  vbat_mV = vbat_mV ? (vbat_mV * 7 + v) / 8 : v;     // filtre du premier ordre (8 échantillons)")
        a("}")
    a("bool arme = false;")
    a("uint32_t derniere_commande_ms = 0;")
    a("uint32_t derniere_telemetrie_ms = 0;")
    a("char ligne[160];")
    a("uint8_t n_ligne = 0;")
    a("")
    # ---- fonctions
    a("void ecrire_sortie(uint8_t i, int32_t v) {")
    a("  const Sortie& s = SORTIES[i];")
    a("  if (s.type == 0) { digitalWrite(s.broche, v ? HIGH : LOW); return; }")
    if servos:
        a("  if (s.type == 2) {")
        a("    uint8_t k = 0; for (uint8_t j = 0; j < i; j++) if (SORTIES[j].type == 2) k++;")
        a("    if (v <= 0) { servos[k].detach(); return; }")
        a("    if (!servos[k].attached()) servos[k].attach(s.broche);")
        a("    servos[k].writeMicroseconds(constrain(v, 500, 2500));")
        a("    return;")
        a("  }")
    a("  v = constrain(v, 0, (int32_t)s.max_pm);       // rapport cyclique en pour mille, plafonné par le dossier")
    a("  analogWrite(s.broche, (int)(v * 255L / 1000L));")
    a("}")
    a("")
    a("void moteur(uint8_t k, int32_t consigne) {      // consigne en pour mille, signe = sens")
    a("  if (k >= N_MOTEURS) return;")
    a("  const MoteurCC& m = MOTEURS[k];")
    a("  int32_t v = constrain(consigne, -(int32_t)m.max_pm, (int32_t)m.max_pm);")
    a("  int duty = (int)((v < 0 ? -v : v) * 255L / 1000L);")
    a("  if (m.valid != 255) digitalWrite(m.valid, HIGH);")
    a("  if (m.valid2 != 255) digitalWrite(m.valid2, HIGH);")
    a("  if (m.genre == 0) {")
    a("    digitalWrite(m.a, v >= 0 ? HIGH : LOW);")
    a("    if (m.b != 255) digitalWrite(m.b, v >= 0 ? LOW : HIGH);")
    a("    analogWrite(m.pwm, duty);")
    a("  } else {")
    a("    analogWrite(m.pwm, v >= 0 ? duty : 0);")
    a("    analogWrite(m.a, v < 0 ? duty : 0);")
    a("  }")
    a("}")
    a("")
    a("void pas(uint8_t k, int32_t n, uint32_t frequence_hz) {")
    a("  if (k >= N_PAS || frequence_hz == 0) return;")
    a("  digitalWrite(PAS[k].dir, n >= 0 ? HIGH : LOW);")
    a("  if (PAS[k].en_n != 255) digitalWrite(PAS[k].en_n, LOW);")
    a("  etat_pas[k].restant = n < 0 ? -n : n;")
    a("  etat_pas[k].periode_us = 500000UL / frequence_hz;   // demi-période : un front montant par pas")
    a("}")
    a("")
    a("void avancer_pas() {")
    a("  uint32_t t = micros();")
    a("  for (uint8_t k = 0; k < N_PAS; k++) {")
    a("    EtatPas& e = etat_pas[k];")
    a("    if (!e.restant || t - e.dernier_us < e.periode_us) continue;")
    a("    e.dernier_us = t;")
    a("    e.haut = !e.haut;")
    a("    digitalWrite(PAS[k].step, e.haut ? HIGH : LOW);")
    a("    if (!e.haut) e.restant--;")
    a("  }")
    a("}")
    a("")
    a("void arret_sur() {                               // état de repos de toutes les sorties (arrêt de catégorie 0)")
    a("  arme = false;")
    a("  for (uint8_t k = 0; k < N_PAS; k++) { etat_pas[k].restant = 0; if (PAS[k].en_n != 255) digitalWrite(PAS[k].en_n, HIGH); }")
    a("  for (uint8_t i = 0; i < N_SORTIES; i++) ecrire_sortie(i, SORTIES[i].type == 2 ? 0 : SORTIES[i].repos);")
    if m["pca9685"]:
        a("  for (uint8_t v = 0; v < N_VOIES_PCA; v++) pca_voie(v, 0);")
    a("}")
    a("")
    # CAN envoi / réception
    a("bool can_envoyer(uint8_t bus, uint32_t id, const uint8_t* data, uint8_t len) {")
    for b in natifs:
        if teensy and b["objet"]:
            a(f"  if (bus == {b['indice']}) {{ CAN_message_t f; f.id = id; f.len = len; memcpy(f.buf, data, len); return can{b['indice']}.write(f) > 0; }}")
    if esp32 and natifs:
        b = natifs[0]
        a(f"  if (bus == {b['indice']}) {{ twai_message_t f = {{}}; f.identifier = id; f.data_length_code = len; memcpy(f.data, data, len);")
        a("    return twai_transmit(&f, 0) == ESP_OK; }")
    for b in mcps:
        a(f"  if (bus == {b['indice']}) return can{b['indice']}.envoyer(id, data, len);")
    a("  (void)bus; (void)id; (void)data; (void)len;")
    a("  return false;")
    a("}")
    a("")
    a("void publier_trame(uint8_t bus, uint32_t id, const uint8_t* data, uint8_t len) {")
    a("  Serial.print(F(\"c \")); Serial.print(bus); Serial.print(' '); Serial.print(id, HEX); Serial.print(' ');")
    a("  for (uint8_t i = 0; i < len; i++) { if (data[i] < 16) Serial.print('0'); Serial.print(data[i], HEX); }")
    a("  Serial.println();")
    a("}")
    a("")
    a("void lire_can() {")
    for b in natifs:
        if teensy and b["objet"]:
            a(f"  {{ CAN_message_t f; while (can{b['indice']}.read(f)) publier_trame({b['indice']}, f.id, f.buf, f.len); }}")
    if esp32 and natifs:
        a(f"  {{ twai_message_t f; while (twai_receive(&f, 0) == ESP_OK) publier_trame({natifs[0]['indice']}, f.identifier, f.data, f.data_length_code); }}")
    for b in mcps:
        a(f"  if (digitalRead({b['int']}) == LOW) {{ uint32_t id; uint8_t d[8], n; while (can{b['indice']}.recevoir(id, d, n)) publier_trame({b['indice']}, id, d, n); }}")
    a("}")
    a("")
    a("uint8_t hex_vers_octets(const char* s, uint8_t* out, uint8_t maxi) {")
    a("  uint8_t n = 0;")
    a("  while (s[0] && s[1] && n < maxi) {")
    a("    char h[3] = {s[0], s[1], 0};")
    a("    out[n++] = (uint8_t)strtoul(h, nullptr, 16);")
    a("    s += 2;")
    a("  }")
    a("  return n;")
    a("}")
    a("")
    # interprète
    a("void executer(char* c) {")
    a("  char* arg = c + 1; while (*arg == ' ') arg++;")
    a("  char* fin;")
    a("  switch (c[0]) {")
    a("    case 'H': break;")
    a("    case 'A': arme = true; break;")
    a("    case 'D': arret_sur(); break;")
    a("    case 'S': { long i = strtol(arg, &fin, 10); long v = strtol(fin, nullptr, 10);")
    a("      if (!arme || i < 0 || i >= N_SORTIES) { Serial.println(F(\"! S refusée\")); return; }")
    a("      ecrire_sortie((uint8_t)i, v); break; }")
    a("    case 'M': { long k = strtol(arg, &fin, 10); long v = strtol(fin, nullptr, 10);")
    a("      if (!arme) { Serial.println(F(\"! désarmé\")); return; }")
    a("      moteur((uint8_t)k, v); break; }")
    a("    case 'P': { long k = strtol(arg, &fin, 10); long n = strtol(fin, &fin, 10); unsigned long f = strtoul(fin, nullptr, 10);")
    a("      if (!arme) { Serial.println(F(\"! désarmé\")); return; }")
    a("      pas((uint8_t)k, n, f); break; }")
    if m["pca9685"]:
        a("    case 'V': { long v = strtol(arg, &fin, 10); long us = strtol(fin, nullptr, 10);")
        a("      if (!arme || v < 0 || v >= N_VOIES_PCA) { Serial.println(F(\"! V refusée\")); return; }")
        a("      pca_voie((uint8_t)v, (uint16_t)constrain(us, 500, 2500)); break; }")
    a("    case 'C': { long bus = strtol(arg, &fin, 10); unsigned long id = strtoul(fin, &fin, 16); while (*fin == ' ') fin++;")
    a("      uint8_t d[8]; uint8_t n = hex_vers_octets(fin, d, 8);")
    a("      if (!arme || !can_envoyer((uint8_t)bus, id, d, n)) { Serial.println(F(\"! C refusée\")); return; }")
    a("      break; }")
    a("    case 'U': { long k = strtol(arg, &fin, 10); while (*fin == ' ') fin++;")
    a("      uint8_t d[64]; uint8_t n = hex_vers_octets(fin, d, 64);")
    a("      if (k < 0 || k >= N_UARTS || !UARTS[k]) { Serial.println(F(\"! U refusée\")); return; }")
    a("      UARTS[k]->write(d, n); break; }")
    if teensy and m["i2s"] and m["i2s"].get("objet"):
        a("    case 'B': { long f = strtol(arg, &fin, 10); long ms = strtol(fin, nullptr, 10);")
        a("      bip.frequency(constrain(f, 100, 8000)); bip.amplitude(0.3); fin_bip_ms = millis() + constrain(ms, 1, 2000); break; }")
    a("    default: Serial.println(F(\"! commande inconnue\")); return;")
    a("  }")
    a("  derniere_commande_ms = millis();")
    a("}")
    a("")
    a("void lire_serie() {")
    a("  while (Serial.available()) {")
    a("    char ch = (char)Serial.read();")
    a("    if (ch == '\\r') continue;")
    a("    if (ch == '\\n') { ligne[n_ligne] = 0; if (n_ligne) executer(ligne); n_ligne = 0; }")
    a("    else if (n_ligne < sizeof(ligne) - 1) ligne[n_ligne++] = ch;")
    a("  }")
    a("  for (uint8_t k = 0; k < N_UARTS; k++) {")
    a("    if (!UARTS[k] || !UARTS[k]->available()) continue;")
    a("    Serial.print(F(\"u \")); Serial.print(k); Serial.print(' ');")
    a("    while (UARTS[k]->available()) { uint8_t o = UARTS[k]->read(); if (o < 16) Serial.print('0'); Serial.print(o, HEX); }")
    a("    Serial.println();")
    a("  }")
    a("}")
    a("")
    a("void telemetrie() {")
    a("  Serial.print(F(\"T \")); Serial.print(millis()); Serial.print(F(\" arme=\")); Serial.print(arme ? 1 : 0);")
    a("  for (uint8_t i = 0; i < N_ANALOGIQUES; i++) { Serial.print(F(\" a\")); Serial.print(i); Serial.print('='); Serial.print(analogRead(ANALOGIQUES[i])); }")
    a("  for (uint8_t i = 0; i < N_ENTREES; i++) { Serial.print(F(\" e\")); Serial.print(i); Serial.print('='); Serial.print(digitalRead(ENTREES[i])); }")
    if vb:
        a("  Serial.print(F(\" vbat_mV=\")); Serial.print(vbat_mV);")
    a("  Serial.println();")
    a("}")
    a("")
    if m["i2c"]:
        a("void inventaire_i2c() {                          // adresses présentes sur le bus, comparées au nombre attendu")
        a("  uint8_t n = 0;")
        a("  Serial.print(F(\"I2C\"));")
        a("  for (uint8_t adr = 0x08; adr < 0x78; adr++) {")
        a("    Wire.beginTransmission(adr);")
        a("    if (Wire.endTransmission() == 0) { Serial.print(' '); Serial.print(adr, HEX); n++; }")
        a("  }")
        a(f"  Serial.print(F(\" attendus={m['i2c']['attendus']} trouves=\")); Serial.println(n);")
        a("}")
        a("")
    # ---- setup
    a("void setup() {")
    a(f"  Serial.begin({DEBIT_SERIE_USB});")
    a("  for (uint8_t i = 0; i < N_SORTIES; i++) {")
    a("    if (SORTIES[i].type == 2) continue;          // servo : aucune impulsion tant que la carte n'est pas armée")
    a("    pinMode(SORTIES[i].broche, OUTPUT);")
    a("  }")
    a("  for (uint8_t k = 0; k < N_MOTEURS; k++) {")
    a("    pinMode(MOTEURS[k].pwm, OUTPUT); pinMode(MOTEURS[k].a, OUTPUT);")
    a("    if (MOTEURS[k].b != 255) pinMode(MOTEURS[k].b, OUTPUT);")
    a("  }")
    a("  for (uint8_t k = 0; k < N_PAS; k++) { pinMode(PAS[k].step, OUTPUT); pinMode(PAS[k].dir, OUTPUT); if (PAS[k].en_n != 255) pinMode(PAS[k].en_n, OUTPUT); }")
    for e in entrees:
        a(f"  pinMode({e['nom']}, {'INPUT_PULLUP' if e['tirage'] else 'INPUT'});")
    a("  arret_sur();")
    if m["i2c"] or m["pca9685"]:
        if esp32 or rp2040:
            if rp2040:
                a("  Wire.setSDA(I2C_SDA); Wire.setSCL(I2C_SCL);")
                a("  Wire.begin();")
            else:
                a("  Wire.begin(I2C_SDA, I2C_SCL);")
        else:
            a("  Wire.begin();")
        a("  Wire.setClock(400000);")
    if m["spi"]:
        if rp2040:
            a("  SPI.setSCK(SPI_SCK); SPI.setTX(SPI_MOSI); SPI.setRX(SPI_MISO);")
            a("  SPI.begin();")
        elif esp32:
            a("  SPI.begin(SPI_SCK, SPI_MISO, SPI_MOSI);")
        else:
            a("  SPI.begin();")
    for u in uarts_ok:
        if esp32:
            a(f"  {u['objet']}.begin({u['debit']}, SERIAL_8N1, {u['rx']}, {u['tx']});   // {u['usage']}")
        elif rp2040:
            a(f"  {u['objet']}.setTX({u['tx']}); {u['objet']}.setRX({u['rx']}); {u['objet']}.begin({u['debit']});   // {u['usage']}")
        else:
            a(f"  {u['objet']}.begin({u['debit']});   // {u['usage']}")
    for b in natifs:
        if teensy and b["objet"]:
            a(f"  can{b['indice']}.begin(); can{b['indice']}.setBaudRate({b['debit']});")
    if esp32 and natifs:
        b = natifs[0]
        debit = {1_000_000: "TWAI_TIMING_CONFIG_1MBITS()", 500_000: "TWAI_TIMING_CONFIG_500KBITS()",
                 250_000: "TWAI_TIMING_CONFIG_250KBITS()"}.get(b["debit"], "TWAI_TIMING_CONFIG_1MBITS()")
        a(f"  {{ twai_general_config_t g = TWAI_GENERAL_CONFIG_DEFAULT((gpio_num_t){b['tx']}, (gpio_num_t){b['rx']}, TWAI_MODE_NORMAL);")
        a(f"    twai_timing_config_t t = {debit}; twai_filter_config_t f = TWAI_FILTER_CONFIG_ACCEPT_ALL();")
        a("    if (twai_driver_install(&g, &t, &f) != ESP_OK || twai_start() != ESP_OK) Serial.println(F(\"! CAN intégré absent\")); }")
    for b in mcps:
        a(f"  pinMode({b['int']}, INPUT_PULLUP);")
        a(f"  if (!can{b['indice']}.begin()) Serial.println(F(\"! MCP2515 du bus {b['indice']} ne répond pas\"));")
    if m["pca9685"]:
        a("  pca_debut();")
        a("  for (uint8_t v = 0; v < N_VOIES_PCA; v++) pca_voie(v, 0);")
    if teensy and m["i2s"] and m["i2s"].get("objet"):
        a("  AudioMemory(8);")
        a("  bip.frequency(880); bip.amplitude(0.3); fin_bip_ms = millis() + 150;   // bip de démarrage")
    # chien de garde
    if teensy:
        a("  { WDT_timings_t w; w.timeout = CHIEN_DE_GARDE_MS / 1000.0f; chien.begin(w); }")
    elif esp32:
        a("#if ESP_ARDUINO_VERSION_MAJOR >= 3")
        a("  { esp_task_wdt_config_t w = {CHIEN_DE_GARDE_MS, 0, true}; esp_task_wdt_reconfigure(&w); }")
        a("#else")
        a("  esp_task_wdt_init(CHIEN_DE_GARDE_MS / 1000, true);")
        a("#endif")
        a("  esp_task_wdt_add(NULL);")
    elif avr:
        a("  wdt_enable(WDTO_1S);")
    elif rp2040:
        a("  rp2040.wdt_begin(CHIEN_DE_GARDE_MS);")
    a("  Serial.print(F(\"I \")); Serial.print(F(\"" + _ident(titre, 40) + "\")); Serial.print(F(\" carte=\")); Serial.print(CARTE_ID);")
    a(f"  Serial.println(F(\" firmware=v{VERSION}\"));")
    if m["i2c"]:
        a("  inventaire_i2c();")
    a("}")
    a("")
    a("void loop() {")
    if teensy:
        a("  chien.feed();")
    elif esp32:
        a("  esp_task_wdt_reset();")
    elif avr:
        a("  wdt_reset();")
    elif rp2040:
        a("  rp2040.wdt_reset();")
    a("  lire_serie();")
    a("  lire_can();")
    a("  avancer_pas();")
    a("  uint32_t t = millis();")
    a("  if (arme && t - derniere_commande_ms > DELAI_SECURITE_MS) { arret_sur(); Serial.println(F(\"! délai de sécurité : désarmé\")); }")
    if teensy and m["i2s"] and m["i2s"].get("objet"):
        a("  if (fin_bip_ms && (int32_t)(t - fin_bip_ms) >= 0) { bip.amplitude(0); fin_bip_ms = 0; }")
    if vb:
        a("  mesurer_batterie();")
        a("  if (vbat_mV < VBAT_MIN_MV) { if (!vbat_basse_depuis_ms) vbat_basse_depuis_ms = t | 1;")
        a("    else if (arme && t - vbat_basse_depuis_ms > VBAT_DUREE_BASSE_MS) { arret_sur(); Serial.println(F(\"! batterie basse : désarmé\")); } }")
        a("  else vbat_basse_depuis_ms = 0;")
    a("  if (t - derniere_telemetrie_ms >= TELEMETRIE_MS) { derniere_telemetrie_ms = t; telemetrie(); }")
    a("}")
    return "\n".join(L) + "\n"


def _protocole_md(m: dict[str, Any], titre: str) -> str:
    L = [f"# Protocole série du firmware — {titre}", "",
         f"Carte : {m['mcu']['ref']}. Liaison USB à {DEBIT_SERIE_USB} bauds, une commande par ligne (ASCII, fin `\\n`).", "",
         "## Sûreté", "",
         f"- La carte démarre **désarmée**. `A` l'arme ; `D` la désarme. Sans commande valable pendant {DELAI_SECURITE_MS} ms, "
         "elle se désarme seule (sorties au repos, validations des pilotes coupées, servos relâchés).",
         f"- Chien de garde matériel : {CHIEN_DE_GARDE_MS} ms.",
         "- L'arrêt d'urgence est matériel (chaîne EN du contrôleur de protection) ; le firmware ne le remplace pas.", "",
         "## Commandes", "", "| Commande | Effet |", "|---|---|",
         "| `H` | battement de cœur (maintient l'armement) |", "| `A` / `D` | armer / désarmer |"]
    if m["sorties"]:
        L.append("| `S <i> <v>` | sortie i : logique 0/1, PWM en pour mille (plafonné), servo en µs (0 = relâché) |")
    if m["moteurs"]:
        L.append("| `M <k> <v>` | moteur CC k, consigne −1000…1000 pour mille (signe = sens, plafonnée) |")
    if m["pas"]:
        L.append("| `P <k> <n> <f>` | pas à pas k : n pas (signe = sens) à f pas/s |")
    if m["pca9685"]:
        L.append("| `V <voie> <µs>` | voie du PCA9685 (servo, 500…2500 µs) |")
    if m["can"]:
        L.append("| `C <bus> <id hex> <octets hex>` | trame CAN standard (11 bits) sur le bus n° bus |")
    if m["uarts"]:
        L.append("| `U <k> <octets hex>` | octets bruts vers l'UART k |")
    if m["i2s"] and m["mcu"]["pio"]["platform"] == "teensy":
        L.append("| `B <Hz> <ms>` | bip sur le haut-parleur |")
    L += ["", "## Messages de la carte", "", "- `I <projet> carte=<n> firmware=v<n>` au démarrage, puis `I2C <adresses> attendus=<n> trouves=<n>`.",
          f"- `T <ms> arme=<0|1> a<i>=<lecture brute> e<i>=<0|1>" + (" vbat_mV=<mV>" if m["vbat"] else "") + f"` toutes les {TELEMETRIE_MS} ms."
         + (f" Sous {m['vbat']['min_mV']} mV pendant 1 s, la carte se désarme (« ! batterie basse »)." if m["vbat"] else ""),
          "- `c <bus> <id> <octets>` : trame CAN reçue ; `u <k> <octets>` : octets reçus sur l'UART k ; `! …` : refus ou alerte.", ""]
    def table(titre_t, lignes):
        if lignes:
            L.extend([f"## {titre_t}", "", "| Indice | Constante | Ligne du brochage |", "|---|---|---|"])
            L.extend(f"| {k} | `{n}` | {lib} |" for k, (n, lib) in enumerate(lignes))
            L.append("")
    table("Sorties (`S`)", [(s["nom"], s["libelle"] + (f" — plafond {s['max_pm'] / 10:.1f} %" if s.get("max_pm", 1000) < 1000 else "")) for s in m["sorties"]])
    table("Moteurs CC (`M`)", [(mo["nom"], f"PWM `{mo['pwm']}`, sens `{mo['a']}`" + (f" / `{mo['b']}`" if mo.get("b") else "")
                               + (f", plafond {mo['max_pm'] / 10:.1f} %" if mo["max_pm"] < 1000 else "")) for mo in m["moteurs"]])
    table("Pas à pas (`P`)", [(p["nom"], f"STEP `{p['step']}`, DIR `{p['dir']}`" + (f", EN_N `{p['en_n']}`" if p.get("en_n") else "")) for p in m["pas"]])
    table("Entrées analogiques (`a<i>`)", [(x["nom"], x["libelle"]) for x in m["analogiques"]])
    table("Entrées logiques (`e<i>`)", [(e["nom"], e["libelle"]) for e in m["entrees"]])
    table("UART (`U`)", [(u["objet"] or "—", u["usage"]) for u in m["uarts"] if u["objet"] and u["objet"] != "Serial"])
    if m["can"]:
        L += ["## Bus CAN", "", "| Bus | Contrôleur | Débit | Nœuds |", "|---|---|---|---|"]
        L += [f"| {b['indice']} | {b['objet'] or b['controleur']} | {b['debit']} bit/s | ≤ {b['noeuds']} |" for b in m["can"]]
        L += ["", "Les trames des actionneurs suivent le protocole de leur fabricant ; le firmware les relaie sans les interpréter "
              "(le calculateur principal ou un module dédié fabrique les consignes).", ""]
        if m.get("noeuds_can"):
            L += ["### Nœuds (ordre de la chaîne, de la carte au bout du membre)", "",
                  "Programmer cet identifiant dans chaque actionneur avant le montage ; la terminaison de 120 Ω va sur le "
                  "dernier nœud de chaque bus.", "", "| Bus | Id | Actionneur (pièce de la maquette) | Constante |", "|---|---|---|---|"]
            L += [f"| {n['bus']} | {n['id']} | {n['piece']} | `{n['nom']}` |" for n in m["noeuds_can"]]
            L.append("")
    if m["ecarts"]:
        L += ["## Limites", ""] + [f"- {e}" for e in m["ecarts"]] + [""]
    return "\n".join(L)


def generer(d: dict[str, Any]) -> list[dict[str, Any]]:
    """Un projet PlatformIO par sous-système de commande à brochage : {env, mcu, fichiers {chemin: texte}, ecarts}."""
    projets = []
    titre = d.get("titre") or "projet"
    for ss in _commandes(d):
        m = _modele(d, ss)
        env = m["mcu"]["pio"]["board"]
        n_cartes = int(ss.get("microcontroleurs_temps_reel") or 1)
        fichiers = {"platformio.ini": _platformio_ini(m, env), "include/broches.h": _broches_h(m, titre),
                    "src/main.cpp": _main_cpp(m, titre, n_cartes)}
        fichiers["PROTOCOLE.md"] = _protocole_md(m, titre)
        projets.append({"env": env, "mcu": m["mcu"]["ref"], "sous_systeme": ss.get("id") or ss.get("fonction"),
                        "cartes": n_cartes, "fichiers": fichiers, "ecarts": m["ecarts"],
                        "sorties": len(m["sorties"]), "moteurs": len(m["moteurs"]), "pas_a_pas": len(m["pas"]),
                        "bus_can": len(m["can"]), "plafonds": m["plafonds"]})
    return projets


# --------------------------------------------------------------------------- contrôleur de vol (Betaflight)

MIXEURS = {3: "TRI", 4: "QUADX", 6: "HEX6X", 8: "OCTOFLATX"}
# seuils par élément (centivolts) : LiPo 3,30 V coupure, 3,50 V alerte ; Li-ion 2,80 et 3,00 V (fiches des éléments)
SEUILS_CELLULE = {"lipo": (430, 330, 350), "li-ion": (420, 280, 300)}
# DShot600 suppose une boucle gyroscopique à 8 kHz (ICM-42688-P, MPU-6000) ; DShot300 sinon (BMI270 à 3,2 kHz)
GYROS_8K = ("ICM-42688-P", "MPU-6000")


def generer_controleur_de_vol(d: dict[str, Any]) -> dict[str, Any] | None:
    """Configuration Betaflight (lignes CLI) tirée du dossier d'un multirotor : mixeur, protocole moteur, pôles,
    seuils de batterie par élément, récepteur, GNSS et procédure de perte de liaison."""
    sss = d.get("sous_systemes") or []
    cmd = next((ss for ss in sss if ss.get("controleur")), None)
    vol = next((ss for ss in sss if ss.get("fonction") == "vol_multirotor"), None)
    if cmd is None or vol is None:
        return None
    fc = {**(next((f for f in cat.CONTROLEURS_DE_VOL if f["ref"] == cmd["controleur"].get("ref")), {}) or {}),
          **cmd["controleur"]}
    comps = [c for ss in sss for c in ss.get("composants") or []]
    moteur = next((c for c in comps if c.get("role") == "moteur de propulsion"), {})
    esc = next((c for c in comps if "ESC" in (c.get("role") or "")), {})
    esc = {**(next((e for e in cat.ESC if e["ref"] == esc.get("ref")), {}) or {}), **esc}     # fiche du catalogue
    batt = next((c for c in comps if c.get("role") == "batterie"), {})
    gnss = any("GNSS" in (c.get("ref") or "") for c in comps)
    rx = next((c for c in comps if c.get("role") == "récepteur radio"), {})
    notes = []
    n_rot = int(vol.get("rotors") or moteur.get("quantite") or 4)
    mixeur = MIXEURS.get(n_rot)
    if mixeur is None:
        notes.append(f"{n_rot} rotors : pas de mixeur Betaflight standard, mixeur personnalisé à écrire")
    proto = (esc.get("protocole") or "").upper()
    if proto == "DSHOT":
        proto_bf = "DSHOT600" if fc.get("gyro") in GYROS_8K else "DSHOT300"
    else:
        proto_bf = "PWM"
        notes.append(f"variateur {esc.get('ref')} sans DShot : protocole PWM (étalonner les variateurs avant le premier vol)")
    chimie = "lipo" if "LiPo" in (batt.get("ref") or "") else "li-ion"
    vmax, vmin, valerte = SEUILS_CELLULE[chimie]
    lignes = [f"# Configuration Betaflight générée par Aurora (engineering_firmware v{VERSION}) — {d.get('titre') or ''}",
              f"# contrôleur : {fc['ref']} ; variateur : {esc.get('ref')} ; moteurs : {moteur.get('ref')} ; batterie : {batt.get('ref')}",
              "# coller dans l'onglet CLI du Configurator, puis vérifier le sens des moteurs (onglet Moteurs, hélices démontées)"]
    if mixeur:
        lignes.append(f"mixer {mixeur}")
    lignes.append(f"set motor_pwm_protocol = {proto_bf}")
    poles = (next((m for m in cat.MOTEURS_BRUSHLESS if m["ref"] == moteur.get("ref")), {}) or {}).get("poles")
    if poles:
        lignes.append(f"set motor_poles = {poles}")
    else:
        notes.append("nombre de pôles du moteur inconnu au catalogue : motor_poles laissé par défaut (14)")
    # la CLI de Betaflight ne lit les commentaires qu'en début de ligne
    lignes += ["# dshot_bidir à passer à ON seulement si le variateur a un firmware bidirectionnel (Bluejay, AM32)",
               "set dshot_bidir = OFF"]
    lignes += [f"set vbat_max_cell_voltage = {vmax}", f"set vbat_min_cell_voltage = {vmin}",
               f"set vbat_warning_cell_voltage = {valerte}"]
    if "ExpressLRS" in (rx.get("ref") or "") or "CRSF" in (rx.get("ref") or ""):
        lignes.append("set serialrx_provider = CRSF")
    elif rx:
        notes.append(f"récepteur {rx.get('ref')} : protocole série à choisir à la main")
    # ports série : depuis Betaflight 2026.12 (MSP 1.49), « serial » est en lecture seule ; chaque fonction a son
    # réglage <fonction>_uart (rx_uart, gps_uart…). Récepteur sur le port que le fabricant lui destine, GNSS sur le
    # premier port libre qui n'est pas réservé (Bluetooth, télémétrie des variateurs).
    libres = [u for u in fc.get("uarts") or [] if u not in (fc.get("uart_reservees") or {})]
    uart_rx = fc.get("uart_recepteur") if rx else None
    if rx and uart_rx:
        lignes.append(f"set rx_uart = {uart_rx}")
    elif rx:
        notes.append(f"port série du récepteur à choisir (set rx_uart = UARTn) : ports de {fc['ref']} inconnus au catalogue")
    gaz = next((c["valeur"] for c in vol.get("calculs") or [] if c.get("grandeur") == "gaz en stationnaire"), None)
    if gnss:
        uart_gps = next((u for u in libres if u != uart_rx), None)
        lignes += ["feature GPS", "set gps_provider = UBLOX"]
        if uart_gps:
            lignes += [f"set gps_uart = {uart_gps}", "set gps_baud = 115200"]
        else:
            notes.append("aucun port série libre pour le GNSS : set gps_uart à choisir")
        lignes.append("set failsafe_procedure = GPS-RESCUE")
    else:
        lignes.append("set failsafe_procedure = DROP")
    if gaz is not None:
        # gaz de vol stationnaire du dossier (courbe d'essai du moteur) en µs (1000 → 2000) ; la perte de liaison
        # descend à 5 % sous le stationnaire (≈ 1 m/s), à confirmer au premier vol (onglet Blackbox)
        stat = int(round(1000 + 10 * gaz))
        lignes.append(f"set failsafe_throttle = {max(1000, stat - 50)}")
        if gnss:
            lignes.append(f"set gps_rescue_throttle_hover = {stat}")
        notes.append(f"gaz de stationnaire calculé {gaz:.0f} % ({stat} µs) : vérifier au premier vol et corriger "
                     "failsafe_throttle (descente ≈ 1 m/s)" + (" et gps_rescue_throttle_hover" if gnss else ""))
    elif gnss:
        notes.append("gaz de stationnaire absent du dossier : gps_rescue_throttle_hover à régler après le premier vol")
    lignes += ["set failsafe_delay = 15", "save"]
    doc = [f"# Contrôleur de vol — {d.get('titre') or ''}", "", f"Carte : {fc['ref']} ; firmware : Betaflight.", "",
           "`betaflight_cli.txt` se colle dans l'onglet CLI. Réglages tirés du dossier : mixeur selon le nombre de rotors, "
           "protocole moteur selon le variateur et le gyroscope, pôles du moteur, seuils de batterie par élément "
           f"({chimie} : coupure {vmin / 100:.2f} V, alerte {valerte / 100:.2f} V), récepteur, GNSS et procédure de perte de liaison.",
           "", "## À faire à la main", ""] + [f"- {n}" for n in notes] + [""]
    return {"env": "betaflight", "mcu": fc["ref"], "sous_systeme": cmd.get("id"), "cartes": 1, "ecarts": notes,
            "fichiers": {"betaflight_cli.txt": "\n".join(lignes) + "\n", "CONTROLEUR_DE_VOL.md": "\n".join(doc)},
            "sorties": 0, "moteurs": n_rot, "pas_a_pas": 0, "bus_can": 0, "plafonds": {}}


def ecrire(d: dict[str, Any], dossier: Path) -> list[dict[str, Any]]:
    """Écrit chaque projet dans dossier/firmware[_n]/ et renvoie leur description (sans le texte des fichiers)."""
    out = []
    projets = generer(d)
    fc = generer_controleur_de_vol(d)
    if fc:
        projets.append(fc)
    for k, p in enumerate(projets):
        racine = Path(dossier) / ("firmware" if len(projets) == 1 else f"firmware_{k + 1}")
        for chemin, texte in p["fichiers"].items():
            f = racine / chemin
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(texte, encoding="utf-8")
        out.append({**{k_: v for k_, v in p.items() if k_ != "fichiers"}, "dossier": str(racine)})
    return out


# --------------------------------------------------------------------------- compilation

CŒUR_AVR = Path("/usr/share/arduino/hardware/arduino/avr")
CARTES_AVR = {"nanoatmega328": ("atmega328p", "standard", "16000000L", "AVR_NANO"),
              "megaatmega2560": ("atmega2560", "mega", "16000000L", "AVR_MEGA2560")}


def _compiler_avr(racine: Path, board: str) -> dict[str, Any]:
    mmcu, variante, f_cpu, carte = CARTES_AVR[board]
    gpp, gcc = shutil.which("avr-g++"), shutil.which("avr-gcc")
    if not (gpp and gcc and CŒUR_AVR.exists()):
        return {"ok": None, "outil": None, "detail": "ni PlatformIO ni avr-g++ + cœur Arduino AVR disponibles"}
    coeur = CŒUR_AVR / "cores" / "arduino"
    libs = [CŒUR_AVR / "libraries" / n / "src" for n in ("Wire", "SPI")]
    inc = [f"-I{coeur}", f"-I{CŒUR_AVR / 'variants' / variante}", f"-I{racine / 'include'}"]
    inc += [f"-I{x}" for x in libs] + [f"-I{libs[0] / 'utility'}"]
    commun = [f"-mmcu={mmcu}", f"-DF_CPU={f_cpu}", "-DARDUINO=10819", f"-DARDUINO_{carte}", "-DARDUINO_ARCH_AVR", "-Os",
              "-ffunction-sections", "-fdata-sections", "-w"]
    sources = [racine / "src" / "main.cpp"] + sorted(coeur.glob("*.c")) + sorted(coeur.glob("*.cpp")) + sorted(coeur.glob("*.S"))
    sources += [f for lib in libs for f in sorted(lib.rglob("*.c*"))]
    with tempfile.TemporaryDirectory() as tmp:
        objets = []
        for k, src in enumerate(sources):
            obj = Path(tmp) / f"{k}.o"
            outil = gpp if src.suffix == ".cpp" else gcc
            extra = ["-std=gnu++11", "-fno-exceptions", "-fno-threadsafe-statics"] if src.suffix == ".cpp" else (
                ["-x", "assembler-with-cpp"] if src.suffix == ".S" else ["-std=gnu11"])
            r = subprocess.run([outil, "-c", *commun, *extra, *inc, str(src), "-o", str(obj)], capture_output=True, text=True)
            if r.returncode:
                return {"ok": False, "outil": "avr-g++", "detail": (r.stderr or r.stdout)[-2000:], "source": str(src)}
            objets.append(str(obj))
        elf = Path(tmp) / "firmware.elf"
        r = subprocess.run([gcc, f"-mmcu={mmcu}", "-Os", "-Wl,--gc-sections", *objets, "-o", str(elf), "-lm"],
                           capture_output=True, text=True)
        if r.returncode:
            return {"ok": False, "outil": "avr-gcc (édition de liens)", "detail": (r.stderr or r.stdout)[-2000:]}
        taille = subprocess.run(["avr-size", "-A", str(elf)], capture_output=True, text=True).stdout
        flash = sum(int(x.split()[1]) for x in taille.splitlines() if x.startswith((".text", ".data")))
        ram = sum(int(x.split()[1]) for x in taille.splitlines() if x.startswith((".data", ".bss")))
    limites = {"atmega328p": (30720, 2048), "atmega2560": (253952, 8192)}[mmcu]
    ok = flash <= limites[0] and ram <= 0.75 * limites[1]          # 25 % de RAM laissés à la pile
    return {"ok": ok, "outil": "avr-g++ (cœur Arduino AVR)", "flash_octets": flash, "ram_octets": ram,
            "detail": f"flash {flash}/{limites[0]} o, RAM statique {ram}/{limites[1]} o (≤ 75 %)"}


def verifier_compilation(racine: Path) -> dict[str, Any]:
    """Compile le projet : PlatformIO s'il est installé et joignable, sinon avr-g++ pour les cartes AVR."""
    racine = Path(racine)
    if not (racine / "platformio.ini").exists():
        return {"ok": None, "outil": None, "detail": "configuration de contrôleur de vol : rien à compiler"}
    ini = (racine / "platformio.ini").read_text(encoding="utf-8")
    board = re.search(r"^board = (\S+)", ini, re.M).group(1)
    pio = shutil.which("pio") or shutil.which("platformio")
    if pio:
        try:
            r = subprocess.run([pio, "run", "-d", str(racine)], capture_output=True, text=True, timeout=1800)
            if r.returncode == 0:
                return {"ok": True, "outil": "PlatformIO", "detail": r.stdout[-600:]}
            if "HTTPClientError" not in r.stdout + r.stderr and "Could not resolve" not in r.stdout + r.stderr:
                return {"ok": False, "outil": "PlatformIO", "detail": (r.stdout + r.stderr)[-2000:]}
        except subprocess.TimeoutExpired:
            pass
    if board in CARTES_AVR:
        return _compiler_avr(racine, board)
    return {"ok": None, "outil": None, "detail": f"compilation non vérifiée ici pour {board} (PlatformIO et ses paquets requis)"}
