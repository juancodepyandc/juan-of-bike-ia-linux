"""Firmware de base généré depuis le brochage (engineering_firmware)."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from application import engineering_conception as ec
from application import engineering_firmware as fw

BANC = json.loads((Path(__file__).resolve().parent / "fixtures" / "banc_conception.json").read_text(encoding="utf-8"))


def _dossier(cas_id: str) -> dict:
    cas = next(c for c in BANC["demandes"] if c["id"] == cas_id)
    return ec.concevoir_projet(cas["cahier"])


def test_chaque_broche_du_brochage_a_sa_constante():
    for cas in BANC["demandes"]:
        d = ec.concevoir_projet(cas["cahier"])
        for ss, p in zip([s for s in d["sous_systemes"] if s.get("brochage")], fw.generer(d)):
            h = p["fichiers"]["include/broches.h"]
            nums = set(re.findall(r"= (\w+);", h))
            for ligne in ss["brochage"]["table"]:
                if ligne.get("type") == "pca9685":
                    continue
                for b in ligne["broches"]:
                    assert fw._numero(b) in nums, (cas["id"], b, ligne["usage"])


def test_humanoide_cinq_bus_can_et_son():
    p = fw.generer(_dossier("humanoide"))[0]
    main = p["fichiers"]["src/main.cpp"]
    assert p["env"] == "teensy41" and p["bus_can"] == 5
    assert main.count("FlexCAN_T4<CAN") == 3 and main.count("Mcp2515 can") == 2
    assert "AudioOutputI2S2" in main and "WDT_T4" in main
    ini = p["fichiers"]["platformio.ini"]
    # FlexCAN_T4 vient du framework Teensy ; WDT_T4 de sa source (absent du registre PlatformIO)
    assert "FlexCAN_T4" not in ini and "github.com/tonton81/WDT_T4" in ini


def test_moteurs_et_arret_sur():
    p = fw.generer(_dossier("rover_tout_terrain"))[0]
    main = p["fichiers"]["src/main.cpp"]
    assert p["moteurs"] == 4
    # démarrage désarmé, délai de sécurité, chien de garde
    assert "bool arme = false;" in main and "DELAI_SECURITE_MS" in main and "wdt_enable" in main
    assert "arret_sur();" in main.split("void setup()")[1]


def test_pas_a_pas_validation_active_bas():
    p = fw.generer(_dossier("table_tracante"))[0]
    assert p["pas_a_pas"] >= 1
    h = p["fichiers"]["include/broches.h"]
    assert "_EN_N" in h and "_STEP" in h and "_DIR" in h


def test_uart_usb_jamais_attribue():
    for cas in BANC["demandes"]:
        d = ec.concevoir_projet(cas["cahier"])
        for ss in d["sous_systemes"]:
            for ligne in (ss.get("brochage") or {}).get("table") or []:
                if ligne.get("type") in ("uart", "bus_servo"):
                    assert ligne.get("objet") not in (None, "Serial"), (cas["id"], ligne)


@pytest.mark.skipif(not (shutil.which("avr-g++") and fw.CŒUR_AVR.exists()) and not shutil.which("pio"),
                    reason="ni avr-g++ + cœur Arduino AVR, ni PlatformIO")
def test_firmware_avr_compile(tmp_path):
    for cas_id in ("suiveur_ligne", "rover_tout_terrain"):
        d = _dossier(cas_id)
        for p in fw.ecrire(d, tmp_path / cas_id):
            r = fw.verifier_compilation(Path(p["dossier"]))
            assert r["ok"], (cas_id, r)


def test_mesure_batterie_branchee_et_convertie():
    d = _dossier("rover_tout_terrain")
    pont = next(o for o in d["organes_usage"] if o["organe"] == "mesure de la tension batterie")
    ligne = next(l for s in d["sous_systemes"] for l in (s.get("brochage") or {}).get("table") or [] if l.get("roles") == ["VBAT"])
    assert ligne["broches"] == [pont["broche"]]
    main = fw.generer(d)[0]["fichiers"]["src/main.cpp"]
    assert "VBAT_MIN_MV" in main and "vbat_mV" in main
    # pleine charge ramenée sous 3,0 V par le pont, quelle que soit la Vréf de la carte
    assert pont["tension_adc_max_V"] <= 3.0


def test_configuration_betaflight_du_drone(tmp_path):
    d = _dossier("drone_photo")
    fc = fw.generer_controleur_de_vol(d)
    cli = fc["fichiers"]["betaflight_cli.txt"]
    assert "mixer QUADX" in cli and "set motor_poles = 14" in cli
    assert "set motor_pwm_protocol = DSHOT600" in cli         # variateur DShot, gyroscope ICM-42688-P à 8 kHz
    assert "set vbat_min_cell_voltage = 330" in cli          # LiPo : 3,30 V par élément
    assert "set serialrx_provider = CRSF" in cli             # ExpressLRS
    assert "set failsafe_procedure = GPS-RESCUE" in cli and "feature GPS" in cli
    assert "set rx_uart = UART" in cli and "set gps_uart = UART" in cli      # réglages par fonction (2026.12)
    assert "\nserial " not in cli                                          # « serial » en lecture seule
    rx = cli.split("set rx_uart = ")[1].split()[0]
    assert rx != cli.split("set gps_uart = ")[1].split()[0]
    assert "set gps_rescue_throttle_hover = 1" in cli and "set failsafe_throttle = 1" in cli
    assert all("#" not in l for l in cli.splitlines() if not l.startswith("#"))   # pas de commentaire en fin de ligne
    assert cli.rstrip().endswith("save")
    f = ec.ecrire_dossier(d, tmp_path)
    assert (Path(f["firmware"]) / "betaflight_cli.txt").exists()
