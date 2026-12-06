"""Catalogue de composants du commerce pour la conception d'ingénieur (`engineering_conception`).

Chaque article porte une référence réelle, ses grandeurs de fiche et sa source. `verifie` dit si les chiffres ont
été relus sur la fiche du fabricant ou d'un distributeur (URL dans `source`) ; sinon ils viennent de fiches connues
mais non relues ici, et le dossier de conception les marque « à revérifier ». Rien n'est propre à un sujet : ce sont
des familles de composants que le dimensionnement compare par le calcul.

Unités : mm, g, V, A, N·m, tr/min, W, Wh, mAh.
"""
from __future__ import annotations

from typing import Any

G = 9.80665
KGCM = 0.0980665          # 1 kg·cm en N·m

# --------------------------------------------------------------------------- propulsion par rotors
# Essais au banc du fabricant : (gaz %, courant A, tr/min, poussée g) à la tension d'essai, hélice donnée.
MOTEURS_BRUSHLESS: list[dict[str, Any]] = [
    {"ref": "T-Motor F60 Pro V 2207.5 1950KV", "kv": 1950, "masse_g": 33.9, "enveloppe_mm": [28.0, 33.0],
     "stator": "2207.5", "poles": 14, "cellules": [4, 6], "courant_max_A": 49.3, "courant_vide_A": 1.1, "arbre_mm": 4.0,
     "trous": {"vis": "M3", "entraxe_mm": [16.0, 16.0], "nombre": 4, "profondeur_mm": 4.0, "degagement_central_mm": 8.0},
     "essais": [
         {"helice": "T-Motor T5147 tripale", "tension_V": 25.2, "cellules": 6, "points": [
             (20, 2.6, 11979, 257.8), (40, 8.6, 18222, 635.8), (60, 17.6, 22540, 996.7),
             (80, 30.5, 27582, 1559.5), (100, 49.3, 31401, 1990.4)]},
         {"helice": "T-Motor T51466 tripale", "tension_V": 25.2, "cellules": 6, "points": [
             (20, 2.4, 12682, 254.8), (40, 8.5, 19262, 639.2), (60, 16.1, 23495, 981.0),
             (80, 28.2, 28763, 1530.8), (100, 46.9, 33163, 1958.3)]}],
     "source": "https://www.ligpower.com/product/f60prov-kv1950-fpv-motor.html", "verifie": True},
    {"ref": "T-Motor F60 Pro V 2207.5 2550KV", "kv": 2550, "masse_g": 33.3, "enveloppe_mm": [28.0, 33.0],
     "stator": "2207.5", "poles": 14, "cellules": [4, 4], "courant_max_A": 50.7, "courant_vide_A": 1.6, "arbre_mm": 4.0,
     "trous": {"vis": "M3", "entraxe_mm": [16.0, 16.0], "nombre": 4, "profondeur_mm": 4.0, "degagement_central_mm": 8.0},
     "essais": [
         {"helice": "T-Motor T5147 tripale", "tension_V": 16.8, "cellules": 4, "points": [
             (20, 2.9, 10441, 188.3), (40, 9.2, 16163, 492.1), (60, 18.3, 20173, 783.9),
             (80, 31.6, 24339, 1199.9), (100, 50.7, 28250, 1629.4)]},
         {"helice": "T-Motor T51466 tripale", "tension_V": 16.8, "cellules": 4, "points": [
             (20, 2.9, 11249, 192.6), (40, 9.2, 17276, 496.7), (60, 16.9, 21242, 779.9),
             (80, 29.0, 25404, 1151.2), (100, 47.6, 29502, 1610.7)]}],
     "source": "https://www.ligpower.com/product/f60prov-kv1950-fpv-motor.html", "verifie": True},
    {"ref": "T-Motor MN3110 KV700", "kv": 700, "masse_g": 99.0, "enveloppe_mm": [37.7, 28.5],
     "stator": "3110", "poles": 14, "cellules": [3, 4], "courant_max_A": 21.0, "courant_vide_A": 0.3, "arbre_mm": 4.0,
     "resistance_ohm": 0.092, "trous": None,
     "essais": [
         {"helice": "T-Motor 11x3.7 carbone", "tension_V": 11.1, "cellules": 3, "points": [
             (50, 1.8, 3900, 280), (65, 3.0, 4600, 380), (75, 4.3, 5500, 500), (85, 5.6, 6000, 600), (100, 6.9, 6400, 700)]},
         {"helice": "T-Motor 12x4 carbone", "tension_V": 11.1, "cellules": 3, "points": [
             (50, 2.1, 3600, 320), (65, 3.7, 4500, 500), (75, 5.3, 5000, 630), (85, 7.2, 5700, 780), (100, 8.9, 6100, 890)]},
         {"helice": "T-Motor 13x4.4 carbone", "tension_V": 11.1, "cellules": 3, "points": [
             (50, 2.4, 3500, 320), (65, 4.3, 4500, 480), (75, 6.3, 5000, 680), (85, 8.5, 5600, 880), (100, 10.2, 6000, 980)]},
         {"helice": "T-Motor 10x3.3 carbone", "tension_V": 14.8, "cellules": 4, "points": [
             (50, 2.3, 5500, 320), (65, 3.5, 6500, 430), (75, 5.0, 7100, 560), (85, 6.8, 8000, 700), (100, 8.1, 8600, 800)]},
         {"helice": "T-Motor 11x3.7 carbone", "tension_V": 14.8, "cellules": 4, "points": [
             (50, 2.6, 4900, 350), (65, 4.7, 6000, 560), (75, 6.5, 6900, 720), (85, 9.0, 7600, 880), (100, 10.0, 8100, 1030)]},
         {"helice": "T-Motor 12x4 carbone", "tension_V": 14.8, "cellules": 4, "points": [
             (50, 3.2, 4800, 420), (65, 6.2, 5700, 790), (75, 8.5, 6500, 930), (85, 11.6, 7200, 1190), (100, 14.0, 7600, 1290)]}],
     "source": "https://www.ligpower.com/product/mn3110-kv700-motor-navigator-type.html", "verifie": True},
]

# Hélices des essais ci-dessus : diamètre et pas en pouces ; masse de fiche (estimée si non relue).
HELICES: dict[str, dict[str, Any]] = {
    "T-Motor T5147 tripale": {"diametre_pouces": 5.1, "pas_pouces": 4.7, "pales": 3, "masse_g": 4.6, "reference": "5147",
                              "masse_verifiee": False},
    "T-Motor T51466 tripale": {"diametre_pouces": 5.1, "pas_pouces": 4.66, "pales": 3, "masse_g": 4.4, "reference": "51466",
                               "masse_verifiee": False},
    "T-Motor 10x3.3 carbone": {"diametre_pouces": 10.0, "pas_pouces": 3.3, "pales": 2, "masse_g": 10.0, "reference": "10x3.3",
                               "masse_verifiee": False},
    "T-Motor 11x3.7 carbone": {"diametre_pouces": 11.0, "pas_pouces": 3.7, "pales": 2, "masse_g": 12.0, "reference": "11x3.7",
                               "masse_verifiee": False},
    "T-Motor 12x4 carbone": {"diametre_pouces": 12.0, "pas_pouces": 4.0, "pales": 2, "masse_g": 14.0, "reference": "12x4",
                             "masse_verifiee": False},
    "T-Motor 13x4.4 carbone": {"diametre_pouces": 13.0, "pas_pouces": 4.4, "pales": 2, "masse_g": 17.0, "reference": "13x4.4",
                               "masse_verifiee": False},
}

# Variateurs (ESC) : courant continu par voie, cellules admises.
ESC: list[dict[str, Any]] = [
    {"ref": "T-Motor AIR 20A 3-4S", "voies": 1, "courant_A": 20, "cellules": [3, 4], "masse_g": 11, "enveloppe_mm": [42, 20, 6],
     "protocole": "PWM", "source": "https://www.ligpower.com/product/air-20a-4s-esc.html", "verifie": False},
    {"ref": "T-Motor AIR 40A 2-6S", "voies": 1, "courant_A": 40, "cellules": [2, 6], "masse_g": 26, "enveloppe_mm": [55, 25, 8],
     "protocole": "PWM", "source": "https://www.ligpower.com/product/air-40a-6s-esc.html", "verifie": False},
    {"ref": "SpeedyBee BLS 50A 4-en-1", "voies": 4, "courant_A": 50, "cellules": [3, 6], "masse_g": 14, "enveloppe_mm": [41.6, 45.6, 8],
     "protocole": "DShot", "trous": {"vis": "M3", "entraxe_mm": [30.5, 30.5], "nombre": 4}, "source": "fiche SpeedyBee", "verifie": False},
    {"ref": "T-Motor F55A Pro II 4-en-1", "voies": 4, "courant_A": 55, "cellules": [3, 6], "masse_g": 16, "enveloppe_mm": [42, 44, 7],
     "protocole": "DShot", "trous": {"vis": "M3", "entraxe_mm": [30.5, 30.5], "nombre": 4}, "source": "fiche T-Motor", "verifie": False},
]

# --------------------------------------------------------------------------- énergie
# Éléments Li-ion cylindriques (packs nSmP assemblés) : grandeurs de fiche des fabricants.
CELLULES_LI_ION: list[dict[str, Any]] = [
    {"ref": "Molicel INR-21700-P42A", "format": "21700", "capacite_mAh": 4200, "courant_max_A": 45, "masse_g": 70.0,
     "tension_nominale_V": 3.6, "tension_max_V": 4.2, "enveloppe_mm": [21.7, 70.2], "source": "fiche Molicel P42A", "verifie": False},
    {"ref": "Samsung INR21700-50S", "format": "21700", "capacite_mAh": 5000, "courant_max_A": 25, "masse_g": 72.0,
     "tension_nominale_V": 3.6, "tension_max_V": 4.2, "enveloppe_mm": [21.7, 70.6], "source": "fiche Samsung SDI 50S", "verifie": False},
    {"ref": "LG INR18650-MJ1", "format": "18650", "capacite_mAh": 3500, "courant_max_A": 10, "masse_g": 47.0,
     "tension_nominale_V": 3.635, "tension_max_V": 4.2, "enveloppe_mm": [18.4, 65.1], "source": "fiche LG Chem MJ1", "verifie": False},
    {"ref": "Samsung INR18650-30Q", "format": "18650", "capacite_mAh": 3000, "courant_max_A": 15, "masse_g": 48.0,
     "tension_nominale_V": 3.6, "tension_max_V": 4.2, "enveloppe_mm": [18.4, 65.0], "source": "fiche Samsung SDI 30Q", "verifie": False},
]

# Packs LiPo relus (calent la densité d'énergie des packs à fort débit) ; les autres capacités sont des tailles
# usuelles du commerce, masse estimée par la densité mesurée de leur classe de débit.
LIPO_RELUS: list[dict[str, Any]] = [
    {"ref": "Tattu R-Line V4 6S 1550 mAh 130C", "cellules": 6, "capacite_mAh": 1550, "c": 130, "masse_g": 242,
     "enveloppe_mm": [76, 44, 38], "connecteur": "XT60", "source": "https://www.progressiverc.com/products/tattu-r-line-v4-6s-1550mah-130c",
     "verifie": True},
    {"ref": "Tattu R-Line V4 6S 1300 mAh 130C", "cellules": 6, "capacite_mAh": 1300, "c": 120, "masse_g": 200,
     "enveloppe_mm": [78, 39, 38], "connecteur": "XT60", "source": "https://www.progressiverc.com/products/tattu-r-line-v4-6s-1300mah-130c",
     "verifie": True},
]
LIPO_CAPACITES_mAh = [450, 650, 850, 1000, 1300, 1550, 1800, 2200, 3000, 4000, 5000, 6000, 8000, 10000, 12000, 16000, 22000]
# Densité d'énergie (Wh/kg) par classe de débit : 6S 1550 et 1300 relus = 142 et 144 Wh/kg ; packs d'endurance
# (≤ 25C) plus denses (fiches de packs « 10C-25C » du commerce, non relues ici).
LIPO_DENSITE_Wh_kg = [(100, 143.0), (50, 155.0), (25, 170.0), (0, 180.0)]
LIPO_C_SERIES = [130, 75, 25, 15]

# Alimentations secteur Mean Well LRS (tension, courant) : séries du fabricant.
ALIMENTATIONS_SECTEUR: list[dict[str, Any]] = [
    {"ref": f"Mean Well LRS-{p}-{v}", "tension_V": v, "courant_A": round(p / v, 1), "puissance_W": p,
     "masse_g": m, "enveloppe_mm": e, "source": "catalogue Mean Well LRS", "verifie": False}
    for p, v, m, e in [(50, 12, 190, [99, 82, 30]), (100, 12, 340, [129, 97, 30]), (150, 12, 500, [159, 97, 30]),
                       (100, 24, 340, [129, 97, 30]), (150, 24, 500, [159, 97, 30]), (350, 24, 760, [215, 115, 30]),
                       (50, 5, 190, [99, 82, 30])]
]

# --------------------------------------------------------------------------- motoréducteurs à courant continu
def _pololu(ratio, rpm, stall_kgcm, ref, gamme):
    return {"ref": f"Pololu {ratio}:1 {gamme} ({ref})", "rapport": ratio, "tension_V": 12.0, "vitesse_vide_tr_min": rpm,
            "couple_bloque_Nm": round(stall_kgcm * KGCM, 4), **GAMMES_POLOLU[gamme]}


GAMMES_POLOLU = {
    "37Dx57L mm 12V": {"courant_vide_A": 0.2, "courant_bloque_A": 5.5, "couple_continu_max_Nm": round(10 * KGCM, 4),
                       "masse_g": 190, "enveloppe_mm": [37.0, 57.0], "arbre_mm": 6.0,
                       "trous": {"vis": "M3", "diametre_cercle_mm": 31.0, "nombre": 6, "profondeur_mm": 3.0, "degagement_central_mm": 12.0},
                       "source": "https://www.pololu.com/category/271/12v-37d-metal-gearmotors", "verifie": True},
    "25D HP 12V": {"courant_vide_A": 0.25, "courant_bloque_A": 5.0, "couple_continu_max_Nm": round(4 * KGCM, 4),
                   "couple_intermittent_max_Nm": round(8 * KGCM, 4), "masse_g": 100, "enveloppe_mm": [25.0, 52.0], "arbre_mm": 4.0,
                   "trous": {"vis": "M3", "diametre_cercle_mm": 18.0, "nombre": 2, "profondeur_mm": 3.0, "degagement_central_mm": 8.0},
                   "source": "https://www.pololu.com/category/186/12v-high-power-hp-25d-mm-gearmotors", "verifie": True},
}
MOTOREDUCTEURS: list[dict[str, Any]] = [
    _pololu(6.3, 1600, 3.0, "#4747", "37Dx57L mm 12V"), _pololu(10, 1000, 4.9, "#4748", "37Dx57L mm 12V"),
    _pololu(19, 530, 8.5, "#4741", "37Dx57L mm 12V"), _pololu(30, 330, 14, "#4742", "37Dx57L mm 12V"),
    _pololu(50, 200, 21, "#4743", "37Dx57L mm 12V"), _pololu(70, 150, 27, "#4744", "37Dx57L mm 12V"),
    _pololu(100, 100, 34, "#4745", "37Dx57L mm 12V"), _pololu(131, 76, 45, "#4746", "37Dx57L mm 12V"),
    _pololu(150, 67, 49, "#2829", "37Dx57L mm 12V"),
    _pololu(4.4, 2200, 1.7, "#3201", "25D HP 12V"), _pololu(9.7, 1000, 3.9, "#3202", "25D HP 12V"),
    _pololu(20.4, 500, 7.4, "#3203", "25D HP 12V"), _pololu(34, 300, 11, "#3204", "25D HP 12V"),
    _pololu(47, 220, 15, "#3205", "25D HP 12V"), _pololu(75, 130, 22, "#3206", "25D HP 12V"),
    _pololu(99, 100, 29, "#3207", "25D HP 12V"),
]
# goBILDA 5203 Yellow Jacket (planétaire, 12 V) : 19.2:1 relu sur la fiche ServoCity ; les autres rapports suivent la
# série publiée (non relus ici). Pas de couple continu publié : la règle des 35 % du blocage s'applique.
for _r, _rpm, _kgcm, _ia, _m, _v in [(13.7, 435, 18.7, 9.2, 430, False), (19.2, 312, 24.3, 9.2, 437, True), (26.9, 223, 33.9, 9.2, 445, False),
                                     (50.9, 117, 68.4, 9.2, 470, False), (71.2, 84, 93.6, 9.2, 480, False), (99.5, 60, 133.2, 9.2, 490, False)]:
    MOTOREDUCTEURS.append({"ref": f"goBILDA 5203 Yellow Jacket {_r}:1 12V", "rapport": _r, "tension_V": 12.0, "vitesse_vide_tr_min": _rpm,
                           "couple_bloque_Nm": round(_kgcm * KGCM, 4), "courant_vide_A": 0.25, "courant_bloque_A": _ia,
                           "couple_continu_max_Nm": round(0.35 * _kgcm * KGCM, 4), "masse_g": _m, "enveloppe_mm": [38.0, 110.0],
                           "arbre_mm": 8.0, "trous": None, "verifie": _v,
                           "source": "https://www.servocity.com/5203-series-yellow-jacket-planetary-gear-motor-19-2-1-ratio-24mm-length-8mm-rex-shaft-312-rpm-3-3-5v-encoder/"
                           if _v else "série goBILDA 5203 (non relue)"})

# Masse de 37D relue (#4743 : 190 g) ; masse des 25D HP non affichée sur la page : estimée à 100 g.
for _m in MOTOREDUCTEURS:
    if "25D" in _m["ref"]:
        _m["masse_verifiee"] = False

# --------------------------------------------------------------------------- moteurs pas à pas
PAS_A_PAS: list[dict[str, Any]] = [
    {"ref": "StepperOnline 17HS19-2004S1 (NEMA 17)", "couple_maintien_Nm": 0.59, "courant_A": 2.0, "resistance_ohm": 1.6,
     "inductance_mH": 3.0, "masse_g": 390, "enveloppe_mm": [42.3, 42.3, 48.0], "arbre_mm": 5.0, "pas_deg": 1.8,
     "trous": {"vis": "M3", "entraxe_mm": [31.0, 31.0], "nombre": 4, "profondeur_mm": 4.5, "degagement_central_mm": 22.0},
     "source": "https://omc-stepperonline.com/nema-17-bipolar-59ncm-84oz-in-2a-42x48mm-4-wires-w-1m-cable-and-connector.html",
     "verifie": True},
    {"ref": "17HS4401 (NEMA 17, 40 mm)", "couple_maintien_Nm": 0.40, "courant_A": 1.7, "resistance_ohm": 1.5,
     "inductance_mH": 2.8, "masse_g": 280, "enveloppe_mm": [42.3, 42.3, 40.0], "arbre_mm": 5.0, "pas_deg": 1.8,
     "trous": {"vis": "M3", "entraxe_mm": [31.0, 31.0], "nombre": 4, "profondeur_mm": 4.5, "degagement_central_mm": 22.0},
     "source": "fiche 17HS4401 (générique)", "verifie": False},
    {"ref": "StepperOnline 23HP22-2804S (NEMA 23)", "couple_maintien_Nm": 1.20, "courant_A": 2.8, "resistance_ohm": 0.9,
     "inductance_mH": 2.6, "masse_g": 722, "enveloppe_mm": [57.0, 57.0, 56.0], "arbre_mm": 6.35, "pas_deg": 1.8,
     "trous": {"vis": "M5", "entraxe_mm": [47.14, 47.14], "nombre": 4, "profondeur_mm": 5.0, "degagement_central_mm": 38.1},
     "source": "https://www.omc-stepperonline.com/p-series-nema-23-bipolar-1-8deg-1-26nm-178-4oz-in-2-8a-2-5v-57x57x56mm-4-wires.html",
     "verifie": True},
]

# Réducteurs planétaires montés sur pas à pas (rendement par étage ≈ 0,9 ; couple de sortie admissible de fiche).
REDUCTEURS_PLANETAIRES: list[dict[str, Any]] = [
    {"ref": f"Réducteur planétaire NEMA 17 {r}:1", "pour": "NEMA 17", "rapport": r, "rendement": 0.9 if r < 10 else 0.81,
     "couple_sortie_max_Nm": c, "masse_g": m, "longueur_mm": l, "source": "série StepperOnline PG (non relue)", "verifie": False}
    for r, c, m, l in [(5.18, 3.0, 180, 30), (13.73, 4.0, 220, 38), (26.85, 5.0, 230, 38), (51, 5.0, 260, 46)]
] + [
    {"ref": f"Réducteur planétaire NEMA 23 {r}:1", "pour": "NEMA 23", "rapport": r, "rendement": 0.9 if r < 10 else 0.81,
     "couple_sortie_max_Nm": c, "masse_g": m, "longueur_mm": l, "source": "série StepperOnline PG (non relue)", "verifie": False}
    for r, c, m, l in [(4, 8.0, 500, 40), (10, 12.0, 600, 55), (20, 15.0, 650, 55)]
]

# --------------------------------------------------------------------------- servomoteurs
SERVOS: list[dict[str, Any]] = [
    {"ref": "TowerPro SG90", "tension_couple_V": 4.8, "couple_bloque_Nm": round(1.8 * KGCM, 3), "tension_V": [4.8, 6.0], "vitesse_s_60deg": 0.10,
     "courant_bloque_A": 0.65, "masse_g": 9, "enveloppe_mm": [22.2, 11.8, 31.0], "resolution_deg": 1.0, "signal": "pwm",
     "source": "fiche TowerPro SG90", "verifie": False},
    {"ref": "TowerPro MG90S", "tension_couple_V": 4.8, "couple_bloque_Nm": round(2.0 * KGCM, 3), "tension_V": [4.8, 6.0], "vitesse_s_60deg": 0.10,
     "courant_bloque_A": 0.7, "masse_g": 13.4, "enveloppe_mm": [22.8, 12.2, 28.5], "resolution_deg": 1.0, "signal": "pwm",
     "source": "fiche TowerPro MG90S", "verifie": False},
    {"ref": "TowerPro MG996R", "tension_couple_V": 4.8, "couple_bloque_Nm": round(9.4 * KGCM, 3), "tension_V": [4.8, 6.6], "vitesse_s_60deg": 0.17,
     "courant_bloque_A": 2.5, "masse_g": 55, "enveloppe_mm": [40.7, 19.7, 42.9], "resolution_deg": 1.0, "signal": "pwm",
     "source": "fiche TowerPro MG996R", "verifie": False},
    {"ref": "DSServo DS3218MG", "tension_couple_V": 5.0, "couple_bloque_Nm": round(19.3 * KGCM, 3), "tension_V": [4.8, 6.8], "vitesse_s_60deg": 0.16,
     "courant_bloque_A": 2.5, "masse_g": 60, "enveloppe_mm": [40.0, 20.0, 40.5], "resolution_deg": 0.5, "signal": "pwm",
     "source": "fiche DSServo DS3218", "verifie": False},
    {"ref": "Feetech STS3215 (7,4 V)", "tension_couple_V": 7.4, "couple_bloque_Nm": round(19.5 * KGCM, 3), "tension_V": [6.0, 8.4], "vitesse_s_60deg": 0.22,
     "courant_bloque_A": 2.7, "masse_g": 55, "enveloppe_mm": [45.2, 24.7, 35.0], "resolution_deg": 0.088, "signal": "uart_bus",
     "source": "fiche Feetech STS3215", "verifie": False},
    {"ref": "ROBOTIS Dynamixel XL430-W250-T", "tension_couple_V": 12.0, "couple_bloque_Nm": 1.5, "tension_V": [6.5, 12.0], "vitesse_s_60deg": round(60 / (61 * 6), 3),
     "courant_bloque_A": 1.4, "masse_g": 57.2, "enveloppe_mm": [28.5, 34.0, 46.5], "resolution_deg": 0.088, "signal": "uart_bus",
     "source": "e-manual ROBOTIS XL430-W250", "verifie": False},
    {"ref": "ROBOTIS Dynamixel XM430-W350-T", "tension_couple_V": 12.0, "couple_bloque_Nm": 4.1, "tension_V": [10.0, 14.8], "vitesse_s_60deg": round(60 / (46 * 6), 3),
     "courant_bloque_A": 2.3, "masse_g": 82, "enveloppe_mm": [28.5, 46.5, 34.0], "resolution_deg": 0.088, "signal": "uart_bus",
     "source": "e-manual ROBOTIS XM430-W350", "verifie": False},
]

# Résistance entre phases (mΩ) et constante moteur Km = Kt / √R (N·m/√W, côté moteur) des fiches CubeMars : les pertes
# cuivre valent (couple moteur / Km)² (relevé le 06/12/2026).
_FICHE_CUBEMARS = "https://www.cubemars.com/images/file/20230703/1688352405877552.pdf"
RESISTANCE_KM = {
    "AK60-6 V3.0 KV140": (202.0, 0.17, _FICHE_CUBEMARS + " (ligne Ke 7,5 V/krpm, soit KV ≈ 140)"),
    "AK80-9 KV100": (170.0, 0.25, _FICHE_CUBEMARS),
    "AK70-10 KV100": (272.0, 0.24, "https://www.cubemars.com/product/ak70-10-kv100-robotic-actuator.html"),
    "AK80-8 KV60": (430.0, 0.30, "https://www.cubemars.com/product/ak80-8-kv60-robotic-actuator.html"),
    "AK10-9 V3.0 KV60": (248.0, 0.32, "https://www.cubemars.com/product/ak10-9-v3-0-kv60-robotic-actuator.html"),
    "AK80-64 KV80": (220.0, 0.29, "https://www.cubemars.com/product/ak80-64-kv80-robotic-actuator.html"),
}

# Actionneurs robotiques à quasi prise directe (moteur sans balais + réducteur planétaire + contrôleur, bus CAN).
ACTIONNEURS_ROBOTIQUES: list[dict[str, Any]] = [
    {"ref": f"CubeMars {n}", "couple_nominal_Nm": cn, "couple_crete_Nm": cc, "vitesse_vide_tr_min": vv, "vitesse_nominale_tr_min": vn,
     "courant_nominal_A": i_n, "courant_crete_A": i_c, "tension_V": [24.0, 52.0], "tension_nominale_V": 48.0, "rapport": r,
     "masse_g": m, "enveloppe_mm": e, "signal": "can", "source": src, "verifie": v,
     "resistance_phase_phase_mohm": RESISTANCE_KM[n][0], "km_Nm_racine_W": RESISTANCE_KM[n][1],
     "source_electrique": RESISTANCE_KM[n][2]}
    for n, cn, cc, vv, vn, i_n, i_c, r, m, e, src, v in [
        ("AK60-6 V3.0 KV140", 3.0, 9.0, 600, 490, 3.8, 11.2, 6, 380, [79.0, 43.0], "https://www.cubemars.com/images/file/20230703/1688352405877552.pdf", True),
        ("AK80-9 KV100", 9.0, 18.0, 533, 390, 10.3, 22.3, 9, 485, [98.0, 38.5], "https://www.cubemars.com/es/product/ak80-9-kv100-robotic-actuator.html", True),
        ("AK70-10 KV100", 8.3, 24.8, 480, 310, 7.2, 23.2, 10, 621, [89.0, 50.25], "https://www.cubemars.com/product/ak70-10-kv100-robotic-actuator.html", True),
        ("AK80-8 KV60", 10.0, 25.0, 360, 243, 6.9, 21.0, 8, 575, [98.0, 43.9], "https://www.cubemars.com/product/ak80-8-kv60-robotic-actuator.html", True),
        ("AK10-9 V3.0 KV60", 18.0, 53.0, 320, 235, 10.7, 31.9, 9, 940, [98.0, 61.7], "https://www.cubemars.com/images/file/20230703/1688352405877552.pdf", True),
        ("AK80-64 KV80", 48.0, 120.0, 75, 48, 7.0, 19.0, 64, 850, [98.0, 61.9], "https://www.cubemars.com/product/ak80-64-kv80-robotic-actuator.html", True),
    ]
]
# AK60-6 V3 : vitesse à vide non publiée, prise à 1,22 × la vitesse nominale (rapport des autres AK relus).
# Étages de réduction externes (bielle ou courroie crantée) ajoutables à un actionneur : (rapport, rendement).
# 4:1 en un étage : courroie crantée 15/60 dents ou bielle de genou, courant sur les humanoïdes (rendement de
# courroie crantée ≈ 0,95) ; au-delà, un deuxième étage coûte plus de masse et de jeu qu'un actionneur plus gros.
ETAGES_EXTERNES = [(1.0, 1.0), (2.0, 0.95), (3.0, 0.95), (4.0, 0.95)]

# --------------------------------------------------------------------------- transmissions linéaires
TRANSMISSIONS_LINEAIRES: list[dict[str, Any]] = [
    {"ref": "Vis trapézoïdale Tr8x8 + écrou laiton", "type": "vis", "pas_mm": 8.0, "diametre_mm": 8.0, "rendement": 0.45,
     "frottement": 0.12, "masse_g_par_m": 390, "source": "géométrie normalisée, rendement de vis trapézoïdale bronze/acier", "verifie": False},
    {"ref": "Vis trapézoïdale Tr8x2 + écrou laiton", "type": "vis", "pas_mm": 2.0, "diametre_mm": 8.0, "rendement": 0.25,
     "frottement": 0.12, "masse_g_par_m": 390, "source": "idem", "verifie": False},
    {"ref": "Vis à billes SFU1204", "type": "vis", "pas_mm": 4.0, "diametre_mm": 12.0, "rendement": 0.9, "frottement": 0.005,
     "masse_g_par_m": 750, "source": "série SFU (HIWIN-compatible)", "verifie": False},
    {"ref": "Vis à billes SFU1605", "type": "vis", "pas_mm": 5.0, "diametre_mm": 16.0, "rendement": 0.9, "frottement": 0.005,
     "masse_g_par_m": 1350, "source": "série SFU (HIWIN-compatible)", "verifie": False},
    {"ref": "Courroie GT2 6 mm + poulie 20 dents", "type": "courroie", "rayon_mm": 20 * 2.0 / (2 * 3.141592653589793),
     "rendement": 0.95, "effort_max_N": 120.0, "masse_g_par_m": 8, "source": "pas 2 mm, 20 dents : Ø primitif 12,73 mm", "verifie": True},
]

# --------------------------------------------------------------------------- roues
ROUES: list[dict[str, Any]] = [
    {"ref": f"Roue {d} mm caoutchouc moyeu 6 mm", "diametre_mm": d, "largeur_mm": l, "masse_g": m, "charge_max_kg": c,
     "source": "tailles usuelles (Pololu, ServoCity)", "verifie": False}
    for d, l, m, c in [(65, 26, 30, 2.0), (80, 10, 40, 3.0), (90, 10, 45, 3.0), (100, 30, 90, 6.0), (125, 35, 160, 10.0),
                       (152, 40, 240, 15.0), (200, 50, 450, 30.0)]
]

# --------------------------------------------------------------------------- pilotes de moteurs
PILOTES_CC: list[dict[str, Any]] = [
    {"ref": "Pololu DRV8833 double pont", "voies": 2, "courant_A": 1.2, "courant_crete_A": 2.0, "tension_V": [2.7, 10.8],
     "masse_g": 1.5, "enveloppe_mm": [20.3, 12.7, 3], "signaux": {"pwm": 4}, "signaux_noms": {"pwm": ["IN1", "IN2"]}, "source": "pololu.com #2130", "verifie": False},
    {"ref": "SparkFun TB6612FNG double pont", "voies": 2, "courant_A": 1.2, "courant_crete_A": 3.2, "tension_V": [4.5, 13.5],
     "masse_g": 2, "enveloppe_mm": [20.3, 20.3, 3], "signaux": {"pwm": 2, "gpio": 5}, "signaux_noms": {"pwm": ["PWM"], "gpio": ["IN1", "IN2", "STBY"]}, "source": "fiche Toshiba TB6612FNG", "verifie": False},
    {"ref": "Pololu Dual VNH5019", "voies": 2, "courant_A": 12.0, "courant_crete_A": 30.0, "tension_V": [5.5, 24.0],
     "masse_g": 18, "enveloppe_mm": [56, 50, 10], "signaux": {"pwm": 2, "gpio": 6, "adc": 2}, "signaux_noms": {"pwm": ["PWM"], "gpio": ["INA", "INB", "EN"], "adc": ["CS"]}, "source": "pololu.com #2507", "verifie": False},
    {"ref": "Cytron MDD10A double pont", "voies": 2, "courant_A": 10.0, "courant_crete_A": 30.0, "tension_V": [5.0, 30.0],
     "masse_g": 40, "enveloppe_mm": [84, 62, 15], "signaux": {"pwm": 2, "gpio": 2}, "signaux_noms": {"pwm": ["PWM"], "gpio": ["DIR"]}, "source": "fiche Cytron MDD10A", "verifie": False},
    {"ref": "BTS7960 (IBT-2) pont simple", "voies": 1, "courant_A": 15.0, "courant_crete_A": 43.0, "tension_V": [5.5, 27.0],
     "masse_g": 66, "enveloppe_mm": [50, 50, 43], "signaux": {"pwm": 2, "gpio": 2}, "signaux_noms": {"pwm": ["RPWM", "LPWM"], "gpio": ["R_EN", "L_EN"]}, "source": "fiche Infineon BTS7960 (courant continu sans ventilation limité à 15 A)",
     "verifie": False},
]
PILOTES_PAS_A_PAS: list[dict[str, Any]] = [
    {"ref": "Pololu A4988", "courant_A": 1.0, "courant_refroidi_A": 2.0, "tension_V": [8.0, 35.0], "masse_g": 1.3,
     "enveloppe_mm": [20.3, 15.2, 10], "signaux": {"gpio": 3}, "signaux_noms": {"gpio": ["STEP", "DIR", "EN_N"]}, "vref": "Vref = 8 × 0,068 × I = 0,544 × I",
     "source": "pololu.com #1182", "verifie": False},
    {"ref": "Pololu DRV8825", "courant_A": 1.5, "courant_refroidi_A": 2.2, "tension_V": [8.2, 45.0], "masse_g": 1.3,
     "enveloppe_mm": [20.3, 15.2, 10], "signaux": {"gpio": 3}, "signaux_noms": {"gpio": ["STEP", "DIR", "EN_N"]}, "vref": "Vref = I / 2", "source": "pololu.com #2133", "verifie": False},
    {"ref": "BigTreeTech TMC2209 V1.3", "courant_A": 2.0, "courant_refroidi_A": 2.0, "tension_V": [4.75, 28.0], "masse_g": 3,
     "enveloppe_mm": [20.3, 15.2, 12], "signaux": {"gpio": 3, "uart": 1}, "signaux_noms": {"gpio": ["STEP", "DIR", "EN_N"]}, "vref": "courant réglé par UART (IRUN)",
     "source": "fiche Trinamic TMC2209", "verifie": False},
    {"ref": "TB6600", "courant_A": 3.5, "courant_refroidi_A": 4.0, "tension_V": [9.0, 42.0], "masse_g": 200,
     "enveloppe_mm": [96, 71, 37], "signaux": {"gpio": 3}, "signaux_noms": {"gpio": ["STEP", "DIR", "EN_N"]}, "vref": "courant par interrupteurs DIP", "source": "fiche TB6600", "verifie": False},
]

# --------------------------------------------------------------------------- commande
# Broches utilisables avec leurs capacités (le brochage est attribué par `engineering_conception.attribuer_broches`).
def _broches(noms, *caps):
    return [{"nom": n, "caps": set(caps)} for n in noms]


# Arduino Nano et Mega : 5 V régulés sur la broche 5V (le régulateur de bord, VIN 7-12 V, est alors contourné).
# paires UART et CAN dans l'ordre [TX, RX] (broche d'émission d'abord), comme la netlist les relie ; l'UART relié au
# convertisseur USB (`uart_usb`) n'est jamais attribué : c'est la liaison de programmation et de commande
MICROCONTROLEURS: list[dict[str, Any]] = [
    {"ref": "Arduino Nano (ATmega328P)", "logique_V": 5.0, "alim_V": [5.0, 12.0], "courant_A": 0.05, "sans_fil": [],
     "masse_g": 7, "enveloppe_mm": [45, 18, 7], "calcul": 1,
     "broches": _broches(["D3", "D5", "D6", "D9", "D10", "D11"], "gpio", "pwm") + _broches(["D2", "D4", "D7", "D8", "D12", "D13"], "gpio")
     + _broches(["A0", "A1", "A2", "A3"], "gpio", "adc") + _broches(["A6", "A7"], "adc"),
     "i2c": ["A4", "A5"], "uart": [], "uart_objets": [], "uart_usb": ["D1", "D0"], "spi": ["D13", "D11", "D12"],
     "pio": {"platform": "atmelavr", "board": "nanoatmega328"}, "source": "docs.arduino.cc Nano", "verifie": False},
    {"ref": "Raspberry Pi Pico W (RP2040)", "logique_V": 3.3, "alim_V": [1.8, 5.5], "courant_A": 0.1, "sans_fil": ["wifi", "ble"],
     "masse_g": 4, "enveloppe_mm": [51, 21, 4], "calcul": 2,
     "trous": {"vis": "M2", "entraxe_mm": [47.0, 11.4], "nombre": 4},
     "broches": _broches([f"GP{i}" for i in [2, 3, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22]], "gpio", "pwm")
     + _broches(["GP26", "GP27", "GP28"], "gpio", "pwm", "adc"),
     "i2c": ["GP4", "GP5"], "uart": [["GP0", "GP1"], ["GP8", "GP9"]], "uart_objets": ["Serial1", "Serial2"], "spi": ["GP18", "GP19", "GP16"], "i2s_libre": "consecutives",
     "pio": {"platform": "https://github.com/maxgerhardt/platform-raspberrypi.git", "board": "rpipicow", "core": "earlephilhower"}, "source": "datasheet Raspberry Pi Pico W", "verifie": False},
    {"ref": "Espressif ESP32-DevKitC V4 (WROOM-32E)", "logique_V": 3.3, "alim_V": [5.0, 5.0], "courant_A": 0.25, "sans_fil": ["wifi", "ble"],
     "masse_g": 9, "enveloppe_mm": [55, 28, 13], "calcul": 3, "can": 1,
     "broches": _broches([f"GPIO{i}" for i in [4, 13, 14, 16, 17, 18, 19, 23, 25, 26, 27, 32, 33]], "gpio", "pwm")
     + _broches([f"GPIO{i}" for i in [32, 33]], "adc") + _broches([f"GPIO{i}" for i in [34, 35, 36, 39]], "adc"),
     "i2c": ["GPIO21", "GPIO22"], "uart": [["GPIO17", "GPIO16"], ["GPIO26", "GPIO27"]], "uart_objets": ["Serial2", "Serial1"], "uart_usb": ["GPIO1", "GPIO3"], "adc_bits": 12, "spi": ["GPIO18", "GPIO23", "GPIO19"], "i2s_libre": True,
     "pio": {"platform": "espressif32", "board": "esp32dev"}, "source": "docs.espressif.com ESP32-DevKitC", "verifie": False},
    {"ref": "Arduino Mega 2560 Rev3", "montage": "entretoises", "logique_V": 5.0, "alim_V": [5.0, 12.0], "courant_A": 0.08, "sans_fil": [],
     "masse_g": 37, "enveloppe_mm": [101.5, 53.3, 15], "calcul": 1,
     "trous": {"vis": "M3", "entraxe_mm": [82.5, 48.3], "nombre": 4},
     "broches": _broches([f"D{i}" for i in list(range(2, 14)) + [44, 45, 46]], "gpio", "pwm")
     + _broches([f"D{i}" for i in range(22, 44)], "gpio") + _broches([f"A{i}" for i in range(16)], "gpio", "adc"),
     "i2c": ["D20", "D21"], "uart": [["D18", "D19"], ["D16", "D17"], ["D14", "D15"]], "uart_objets": ["Serial1", "Serial2", "Serial3"], "spi": ["D52", "D51", "D50"],
     "pio": {"platform": "atmelavr", "board": "megaatmega2560"},
     "source": "docs.arduino.cc Mega 2560",
     "verifie": False},
    {"ref": "PJRC Teensy 4.1 (i.MX RT1062, 600 MHz)", "logique_V": 3.3, "alim_V": [3.6, 5.5], "courant_A": 0.1, "sans_fil": [],
     "masse_g": 11, "enveloppe_mm": [61, 18, 5], "calcul": 4, "can": 3,
     "broches": _broches([f"D{i}" for i in [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 18, 19, 24, 25, 28, 29, 33, 36, 37]], "gpio", "pwm")
     + _broches([f"A{i}" for i in range(10, 18)], "gpio", "adc"),
     "i2c": ["D18", "D19"], "uart": [["D1", "D0"], ["D8", "D7"], ["D14", "D15"], ["D17", "D16"], ["D20", "D21"], ["D24", "D25"]],
     "uart_objets": ["Serial1", "Serial2", "Serial3", "Serial4", "Serial5", "Serial6"],
     "bus_can": [["D22", "D23"], ["D1", "D0"], ["D31", "D30"]], "bus_can_objets": ["CAN1", "CAN2", "CAN3"], "spi": ["D13", "D11", "D12"],
     "i2s": ["D4", "D3", "D2"], "i2s_reservees": ["D33"], "i2s_objet": "AudioOutputI2S2",
     # I2S2 (BCLK2 4, LRCLK2 3, OUT2 2, MCLK2 33 sortie forcée) : I2S1 sort MCLK1 sur 23, la broche RX de CAN1
     "pio": {"platform": "teensy", "board": "teensy41"}, "source": "pjrc.com/store/teensy41.html", "verifie": False},
    {"ref": "NVIDIA Jetson Orin Nano Super (kit de développement)", "montage": "entretoises", "logique_V": 3.3, "alim_V": [9.0, 20.0], "courant_A": 2.1,
     "sans_fil": ["wifi", "ble"], "masse_g": 176, "enveloppe_mm": [103, 90, 35], "calcul": 20, "vision": True,
     "broches": _broches([f"GPIO{i}" for i in [7, 11, 12, 13, 15, 16, 18, 19, 21, 22, 23, 24, 26, 29, 31, 32, 33, 35, 36, 37, 38, 40]], "gpio")
     + _broches(["GPIO32", "GPIO33"], "pwm"),
     "i2c": ["GPIO3", "GPIO5"], "uart": [["GPIO8", "GPIO10"]], "source": "fiche NVIDIA Jetson Orin Nano Super (25 W max)", "verifie": False},
    {"ref": "Raspberry Pi 5 (4 Go)", "montage": "entretoises", "logique_V": 3.3, "alim_V": [5.0, 5.0], "courant_A": 3.0, "sans_fil": ["wifi", "ble"],
     "masse_g": 46, "enveloppe_mm": [85, 56, 17], "calcul": 10, "vision": True,
     "trous": {"vis": "M2.5", "entraxe_mm": [58.0, 49.0], "nombre": 4},
     "broches": _broches([f"GPIO{i}" for i in [4, 5, 6, 12, 13, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27]], "gpio", "pwm"),
     "i2c": ["GPIO2", "GPIO3"], "uart": [["GPIO14", "GPIO15"]], "source": "datasheet Raspberry Pi 5", "verifie": False},
]
CONTROLEURS_DE_VOL: list[dict[str, Any]] = [
    {"ref": "SpeedyBee F405 V4 (contrôleur de vol)", "montage": "entretoises", "gyro": "ICM-42688-P", "sorties_moteur": 8, "uart": 6, "cellules": [3, 6], "bec_5V_A": 2.0,
     "uarts": ["UART1", "UART2", "UART3", "UART6"], "uart_recepteur": "UART2",
     "uart_reservees": {"UART4": "Bluetooth intégré", "UART5": "télémétrie des variateurs"},
     "masse_g": 10.5, "enveloppe_mm": [41.6, 39.4, 7.8], "trous": {"vis": "M3", "entraxe_mm": [30.5, 30.5], "nombre": 4},
     "source": "fiche SpeedyBee F405 V4", "verifie": False},
    {"ref": "Matek H743-SLIM V3 (contrôleur de vol)", "montage": "entretoises", "gyro": "ICM-42688-P", "sorties_moteur": 12, "uart": 7, "cellules": [2, 8], "bec_5V_A": 2.0,
     "uarts": ["UART1", "UART2", "UART3", "UART4", "UART6", "UART8"], "uart_recepteur": "UART6",
     "uart_reservees": {"UART7": "télémétrie des variateurs (RX seul)"},
     "masse_g": 8, "enveloppe_mm": [36, 36, 7], "trous": {"vis": "M3", "entraxe_mm": [30.5, 30.5], "nombre": 4},
     "source": "mateksys.com H743-SLIM", "verifie": False},
]
EXTENSIONS: dict[str, dict[str, Any]] = {
    "pwm16": {"ref": "Adafruit PCA9685 16 voies PWM (I2C)", "masse_g": 9, "enveloppe_mm": [62.5, 25.4, 3], "courant_A": 0.01,
              "source": "adafruit.com #815", "verifie": False},
    "bus_servo": {"ref": "Adaptateur de bus série (TTL demi-duplex, ex. Waveshare Bus Servo Adapter)", "masse_g": 10,
                  "enveloppe_mm": [42, 33, 10], "courant_A": 0.02, "source": "fiche Waveshare", "verifie": False},
    "recepteur_radio": {"ref": "Récepteur ExpressLRS 2,4 GHz (ex. RadioMaster RP1)", "masse_g": 1, "enveloppe_mm": [18, 11, 3],
                        "courant_A": 0.05, "source": "fiche RadioMaster RP1", "verifie": False},
    "transceiver_can": {"ref": "Émetteur-récepteur CAN SN65HVD230 (3,3 V)", "masse_g": 2, "enveloppe_mm": [21, 13, 3], "courant_A": 0.01,
                        "source": "fiche TI SN65HVD230", "verifie": False},
    "can_spi": {"ref": "Contrôleur CAN MCP2515 + émetteur-récepteur (SPI, 3,3 V)", "masse_g": 6, "enveloppe_mm": [40, 28, 10],
                "courant_A": 0.02, "quartz_MHz": 16,
                "source": "fiche Microchip MCP2515 (CAN 2.0B, 1 Mbit/s, SPI 10 MHz ; 1 Mbit/s exige le quartz de 16 MHz)", "verifie": False},
    "gnss": {"ref": "Matek M10Q-5883 (GNSS u-blox M10 + compas)", "masse_g": 8, "enveloppe_mm": [20, 20, 8], "courant_A": 0.05,
             "source": "mateksys.com M10Q-5883", "verifie": False},
}

# --------------------------------------------------------------------------- conversion d'énergie
REGULATEURS: list[dict[str, Any]] = [
    {"ref": "Pololu D24V22F5 (5 V 2,5 A)", "sortie_V": 5.0, "courant_A": 2.5, "entree_V": [5.3, 36.0], "rendement": 0.88,
     "masse_g": 3, "enveloppe_mm": [17.8, 17.8, 4], "source": "pololu.com #2858", "verifie": False},
    {"ref": "Pololu D24V50F5 (5 V 5 A)", "sortie_V": 5.0, "courant_A": 5.0, "entree_V": [6.0, 38.0], "rendement": 0.9,
     "masse_g": 7, "enveloppe_mm": [22.9, 25.4, 6], "source": "pololu.com #2851", "verifie": False},
    {"ref": "Pololu D36V50F5 (5 V 5,5 A)", "sortie_V": 5.0, "courant_A": 5.5, "entree_V": [5.5, 50.0], "rendement": 0.9,
     "masse_g": 7, "enveloppe_mm": [25.4, 25.4, 6], "source": "pololu.com famille D36V50Fx", "verifie": False},
    {"ref": "Pololu D36V50F6 (6 V 5,5 A)", "sortie_V": 6.0, "courant_A": 5.5, "entree_V": [6.5, 50.0], "rendement": 0.9,
     "masse_g": 7, "enveloppe_mm": [25.4, 25.4, 6], "source": "pololu.com famille D36V50Fx", "verifie": False},
    {"ref": "Pololu D36V50F12 (12 V 4,5 A)", "sortie_V": 12.0, "courant_A": 4.5, "entree_V": [13.0, 50.0], "rendement": 0.92,
     "masse_g": 7, "enveloppe_mm": [25.4, 25.4, 6], "source": "pololu.com famille D36V50Fx", "verifie": False},
    {"ref": "Mean Well DDR-30L-5 (5 V 6 A, entrée 18-75 V)", "sortie_V": 5.0, "courant_A": 6.0, "entree_V": [18.0, 75.0], "rendement": 0.86,
     "masse_g": 120, "enveloppe_mm": [35, 90, 54.5], "source": "https://www.meanwell.com/Upload/PDF/DDR-30/DDR-30-spec.pdf", "verifie": True},
    {"ref": "Mean Well DDR-30L-12 (12 V 2,5 A, entrée 18-75 V)", "sortie_V": 12.0, "courant_A": 2.5, "entree_V": [18.0, 75.0], "rendement": 0.89,
     "masse_g": 120, "enveloppe_mm": [35, 90, 54.5], "source": "https://www.meanwell.com/Upload/PDF/DDR-30/DDR-30-spec.pdf", "verifie": True},
    {"ref": "Module XL4016 abaisseur réglable (8 A)", "sortie_V": None, "courant_A": 8.0, "entree_V": [8.0, 40.0], "rendement": 0.9,
     "masse_g": 45, "enveloppe_mm": [65, 37, 25], "source": "fiche XLSEMI XL4016", "verifie": False},
    {"ref": "Module XL4015 abaisseur réglable (5 A)", "sortie_V": None, "courant_A": 5.0, "entree_V": [8.0, 36.0], "rendement": 0.88,
     "masse_g": 20, "enveloppe_mm": [51, 26, 14], "source": "fiche XLSEMI XL4015", "verifie": False},
    {"ref": "Régulateur linéaire AMS1117-3.3 (1 A)", "sortie_V": 3.3, "courant_A": 0.8, "entree_V": [4.5, 12.0], "rendement": None,
     "masse_g": 1, "enveloppe_mm": [10, 7, 2], "source": "fiche AMS1117", "verifie": False},
]

# --------------------------------------------------------------------------- capteurs, interfaces, communication
CAPTEURS: list[dict[str, Any]] = [
    {"ref": "HC-SR04 (ultrasons)", "mesure": "distance", "portee_m": 4.0, "precision_mm": 3.0, "tension_V": 5.0, "courant_A": 0.015,
     "signaux": {"gpio": 2}, "signaux_noms": {"gpio": ["TRIG", "ECHO"]}, "masse_g": 8.5, "enveloppe_mm": [45, 20, 15], "categorie": "capteur_ultrason", "verifie": False},
    {"ref": "ST VL53L1X (temps de vol, carte breakout)", "mesure": "distance", "portee_m": 4.0, "precision_mm": 25.0, "tension_V": 3.3,
     "courant_A": 0.02, "signaux": {"i2c": 1}, "masse_g": 1, "enveloppe_mm": [13, 18, 2], "verifie": False},
    {"ref": "Benewake TFmini-S (lidar 1D)", "mesure": "distance", "portee_m": 12.0, "precision_mm": 60.0, "tension_V": 5.0,
     "courant_A": 0.14, "signaux": {"uart": 1}, "masse_g": 5, "enveloppe_mm": [42, 15, 16], "verifie": False},
    {"ref": "Slamtec RPLIDAR A1M8 (lidar 360°)", "mesure": "cartographie", "portee_m": 12.0, "precision_mm": 10.0, "tension_V": 5.0,
     "courant_A": 0.3, "signaux": {"uart": 1}, "masse_g": 170, "enveloppe_mm": [96.8, 70.3, 55], "verifie": False},
    {"ref": "Bosch BNO085 (centrale inertielle, orientation absolue)", "mesure": "orientation", "tension_V": 3.3, "courant_A": 0.02,
     "signaux": {"i2c": 1}, "masse_g": 3, "enveloppe_mm": [25, 20, 3], "verifie": False},
    {"ref": "Bosch BME280 (température, humidité, pression)", "mesure": "temperature", "tension_V": 3.3, "courant_A": 0.001,
     "signaux": {"i2c": 1}, "masse_g": 1, "enveloppe_mm": [15, 12, 2], "autres_mesures": ["humidite", "pression"], "verifie": False},
    {"ref": "Maxim DS18B20 étanche (sonde 1-Wire)", "mesure": "temperature_liquide", "tension_V": 3.3, "courant_A": 0.0015,
     "signaux": {"gpio": 1}, "signaux_noms": {"gpio": ["ONEWIRE"]}, "masse_g": 20, "enveloppe_mm": [6, 6, 50], "verifie": False},
    {"ref": "Cellule de charge + HX711", "mesure": "force", "tension_V": 5.0, "courant_A": 0.0015, "signaux": {"gpio": 2}, "signaux_noms": {"gpio": ["DOUT", "SCK"]},
     "masse_g": 30, "enveloppe_mm": [80, 13, 13], "verifie": False},
    {"ref": "TI INA226 (courant et tension, 36 V)", "mesure": "courant", "tension_V": 3.3, "courant_A": 0.001, "signaux": {"i2c": 1},
     "masse_g": 1, "enveloppe_mm": [20, 15, 2], "verifie": False},
    {"ref": "Capteur capacitif d'humidité du sol v1.2", "mesure": "humidite_sol", "tension_V": 3.3, "courant_A": 0.005,
     "signaux": {"adc": 1}, "masse_g": 5, "enveloppe_mm": [98, 23, 4], "verifie": False},
    {"ref": "HC-SR501 (présence infrarouge)", "mesure": "presence", "portee_m": 7.0, "tension_V": 5.0, "courant_A": 0.0001,
     "signaux": {"gpio": 1}, "signaux_noms": {"gpio": ["SORTIE"]}, "masse_g": 7, "enveloppe_mm": [32, 24, 25], "verifie": False},
    {"ref": "ROHM BH1750 (éclairement)", "mesure": "lumiere", "tension_V": 3.3, "courant_A": 0.0002, "signaux": {"i2c": 1},
     "masse_g": 1, "enveloppe_mm": [18, 13, 2], "verifie": False},
    {"ref": "ams AS5600 (angle magnétique 12 bits)", "mesure": "angle", "tension_V": 3.3, "courant_A": 0.0065, "signaux": {"i2c": 1},
     "masse_g": 1, "enveloppe_mm": [23, 23, 2], "verifie": False},
    {"ref": "Interrupteur de fin de course à levier", "mesure": "fin_de_course", "tension_V": 3.3, "courant_A": 0.0,
     "signaux": {"gpio": 1}, "signaux_noms": {"gpio": ["CONTACT"]}, "masse_g": 2, "enveloppe_mm": [20, 10, 6], "verifie": False},
    {"ref": "Raspberry Pi Camera Module 3", "mesure": "image", "tension_V": 3.3, "courant_A": 0.2, "signaux": {"csi": 1},
     "masse_g": 4, "enveloppe_mm": [25, 24, 11.5], "categorie": "camera", "verifie": False},
    {"ref": "Matek M10Q-5883 (GNSS)", "mesure": "position", "tension_V": 5.0, "courant_A": 0.05, "signaux": {"uart": 1, "i2c": 1},
     "masse_g": 8, "enveloppe_mm": [20, 20, 8], "verifie": False},
]
INTERFACES: list[dict[str, Any]] = [
    {"ref": "Écran OLED SSD1306 0,96\" I2C", "role": "ecran", "tension_V": 3.3, "courant_A": 0.02, "signaux": {"i2c": 1},
     "masse_g": 3, "enveloppe_mm": [27, 27, 4], "categorie": "ecran", "verifie": False},
    {"ref": "Écran TFT ST7789 2\" SPI", "role": "ecran_couleur", "tension_V": 3.3, "courant_A": 0.06, "signaux": {"gpio": 5}, "signaux_noms": {"gpio": ["CS", "DC", "RST", "SCK", "MOSI"]},
     "masse_g": 10, "enveloppe_mm": [50, 35, 5], "categorie": "ecran", "verifie": False},
    {"ref": "Bouton poussoir 12 mm", "role": "bouton", "tension_V": 3.3, "courant_A": 0.0, "signaux": {"gpio": 1}, "signaux_noms": {"gpio": ["CONTACT"]},
     "masse_g": 2, "enveloppe_mm": [12, 12, 10], "categorie": "bouton_poussoir", "verifie": False},
    {"ref": "Amplificateur I2S MAX98357A + haut-parleur 3 W", "role": "son", "tension_V": 5.0, "courant_A": 0.6, "signaux": {"i2s": 1}, "signaux_noms": {"i2s": ["BCLK", "LRC", "DIN"]},
     "masse_g": 20, "enveloppe_mm": [40, 40, 20], "verifie": False},
    {"ref": "Ruban LED WS2812B 60 LED/m (5 V)", "role": "led", "tension_V": 5.0, "courant_A_par_led": 0.06, "courant_A": 0.0,
     "signaux": {"gpio": 1}, "signaux_noms": {"gpio": ["DONNEES"]}, "masse_g_par_led": 0.5, "enveloppe_mm": [16, 10, 3], "verifie": False},
    {"ref": "Module LoRa RFM95W 868 MHz", "role": "lora", "tension_V": 3.3, "courant_A": 0.12, "signaux": {"gpio": 6}, "signaux_noms": {"gpio": ["NSS", "RST", "DIO0", "SCK", "MOSI", "MISO"]},
     "masse_g": 2, "enveloppe_mm": [16, 16, 2], "verifie": False},
    {"ref": "Module relais 1 voie 10 A (bobine 5 V)", "role": "relais", "tension_V": 5.0, "courant_A": 0.07, "signaux": {"gpio": 1}, "signaux_noms": {"gpio": ["COMMANDE"]},
     "masse_g": 15, "enveloppe_mm": [43, 17, 19], "verifie": False},
]

# Pompes (débit à refoulement nul, hauteur max) : fiches de constructeurs, non relues ici.
POMPES: list[dict[str, Any]] = [
    {"ref": "Pompe péristaltique 12 V (ex. Kamoer NKP)", "debit_l_min": 0.1, "hauteur_max_m": 10.0, "tension_V": 12.0, "courant_A": 0.3,
     "masse_g": 90, "enveloppe_mm": [55, 32, 60], "verifie": False},
    {"ref": "Pompe à membrane 12 V (série 385)", "debit_l_min": 2.0, "hauteur_max_m": 3.0, "tension_V": 12.0, "courant_A": 0.6,
     "masse_g": 140, "enveloppe_mm": [90, 40, 35], "verifie": False},
    {"ref": "Seaflo SFDP1-030-100-21 (membrane 12 V)", "debit_l_min": 11.3, "hauteur_max_m": 70.0, "tension_V": 12.0, "courant_A": 7.0,
     "masse_g": 1700, "enveloppe_mm": [200, 110, 90], "verifie": False},
]

# --------------------------------------------------------------------------- câblage et protection
# Intensité admissible en câblage de châssis (conducteur cuivre isolé, à l'air) : table PowerStream / MIL-W-5088.
AWG: list[dict[str, Any]] = [
    {"awg": a, "section_mm2": s, "courant_A": i}
    for a, s, i in [(30, 0.051, 0.86), (28, 0.081, 1.4), (26, 0.129, 2.2), (24, 0.205, 3.5), (22, 0.326, 7.0), (20, 0.518, 11.0),
                    (18, 0.823, 16.0), (16, 1.31, 22.0), (14, 2.08, 32.0), (12, 3.31, 41.0), (10, 5.26, 55.0), (8, 8.37, 73.0)]
]
CONNECTEURS: list[dict[str, Any]] = [
    {"ref": "JST-PH 2,0 mm", "courant_A": 2.0, "usage": "signal", "face_mm": [6.0, 4.5]},
    {"ref": "Dupont 2,54 mm", "courant_A": 3.0, "usage": "signal", "face_mm": [5.1, 2.5]},
    {"ref": "JST-XH 2,5 mm", "courant_A": 3.0, "usage": "puissance", "face_mm": [7.4, 5.8]},
    {"ref": "AMASS XT30", "courant_A": 15.0, "courant_crete_A": 30.0, "usage": "puissance", "face_mm": [10.2, 5.2]},
    {"ref": "AMASS XT60", "courant_A": 30.0, "courant_crete_A": 60.0, "usage": "puissance", "face_mm": [15.8, 8.2]},
    {"ref": "AMASS XT90", "courant_A": 40.0, "courant_crete_A": 90.0, "usage": "puissance", "face_mm": [21.0, 10.8]},
]
FUSIBLES_A = [1, 2, 3, 5, 7.5, 10, 15, 20, 25, 30, 40]
INTERRUPTEURS: list[dict[str, Any]] = [
    {"ref": "Interrupteur à bascule 10 A 12 V", "courant_A": 10.0},
    {"ref": "Interrupteur à bascule 20 A 12 V", "courant_A": 20.0},
    {"ref": "Interrupteur coupe-batterie 100 A", "courant_A": 100.0},
]
# Fusibles par famille : la tension assignée en courant continu borne la tension du bus (un fusible automobile 32 V
# ne coupe pas un arc de 42 V). Masses : fusible + porte-fusible.
FUSIBLES: list[dict[str, Any]] = [
    {"famille": "fusible lame ATO", "tension_V": 32.0, "masse_g": 6.0,
     "calibres_A": [1, 2, 3, 5, 7.5, 10, 15, 20, 25, 30, 40], "source": "Littelfuse ATO (32 V CC)"},
    {"famille": "fusible boulonné MIDI", "tension_V": 32.0, "masse_g": 40.0,
     "calibres_A": [30, 40, 50, 60, 70, 80, 100, 125, 150, 175, 200], "source": "Littelfuse MIDI (32 V CC)"},
    {"famille": "fusible classe T Littelfuse JLLN", "tension_V": 125.0, "masse_g": 120.0,
     "calibres_A": [1, 3, 6, 10, 15, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80, 90, 100, 110, 125, 150, 175, 200, 225, 250,
                    300, 350, 400], "source": "Littelfuse JLLN (300 V CA / 125-160 V CC)"},
]
# Coupure électronique et anti-inversion : contrôleur de diode idéale pilotant deux MOSFET N tête-bêche (le premier
# bloque l'inversion de polarité, le second coupe sur ordre de EN ; la rampe de HGATE limite l'appel de courant).
CONTROLEURS_DIODE_IDEALE: list[dict[str, Any]] = [
    {"ref": "TI LM7480-Q1 (diode idéale, NFET tête-bêche)", "entree_V": (3.0, 65.0), "masse_g": 0.1,
     "source": "Texas Instruments LM7480-Q1, 3-65 V, EN, contrôle d'appel par HGATE",
     "empreinte": "Package_SON:WSON-12-1EP_3x3mm_P0.5mm"},
]
# MOSFET de puissance : rds_on à 25 °C ; rth_ja = jonction-ambiant sur carte (cuivre 6 cm², 2 oz).
MOSFETS_PUISSANCE: list[dict[str, Any]] = [
    {"ref": "Infineon BSC040N10NS5 (100 V, 4 mΩ, SuperSO8)", "vds_V": 100.0, "id_A": 100.0, "rds_on_ohm": 0.004,
     "rth_ja_K_W": 50.0, "masse_g": 0.2, "source": "Infineon OptiMOS 5 BSC040N10NS5",
     "empreinte": "Package_TO_SOT_SMD:TDSON-8-1"},
    {"ref": "Infineon IPT015N10N5 (100 V, 1,5 mΩ, TOLL)", "vds_V": 100.0, "id_A": 300.0, "rds_on_ohm": 0.0015,
     "rth_ja_K_W": 40.0, "masse_g": 0.6, "source": "Infineon OptiMOS 5 IPT015N10N5",
     "empreinte": "Package_TO_SOT_SMD:Infineon_PG-HSOF-8-1"},
]
# Diodes d'écrêtage (TVS 600 W, 10/1000 µs), valeurs JEDEC de la série SMBJ…A : (tension de veille, claquage mini,
# écrêtage maxi à Ipp, Ipp).
TVS_SMBJ: list[dict[str, Any]] = [
    {"ref": f"SMBJ{vwm:g}A", "vwm_V": vwm, "vbr_V": vbr, "vc_V": vc, "ipp_A": ipp, "masse_g": 0.1,
     "source": "série SMBJ (JEDEC), Littelfuse / Vishay",
     "empreinte": "Diode_SMD:D_SMB"}
    for vwm, vbr, vc, ipp in [(5.0, 6.40, 9.2, 65.2), (12, 13.3, 19.9, 30.2), (15, 16.7, 24.4, 24.6), (18, 20.0, 29.2, 20.5),
                              (24, 26.7, 38.9, 15.4), (28, 31.1, 45.4, 13.2), (33, 36.7, 53.3, 11.3), (36, 40.0, 58.1, 10.3),
                              (43, 47.8, 69.4, 8.6), (48, 53.3, 77.4, 7.8), (54, 60.0, 87.1, 6.9), (58, 64.4, 93.6, 6.4)]
]
# Condensateurs électrolytiques aluminium faible ESR (découplage du bus des pilotes) : tensions et valeurs normalisées.
CONDENSATEURS_TENSIONS_V = [16, 25, 35, 50, 63, 80, 100]
CONDENSATEURS_VALEURS_UF = [100, 220, 330, 470, 680, 1000]
ARRET_URGENCE: dict[str, Any] = {"ref": "Bouton d'arrêt d'urgence Ø22 à accrochage, contact NF (IEC 60947-5-5)",
                                 "masse_g": 45.0, "source": "bouton coup de poing normalisé (Schneider XB4/XB5, Eaton M22…)"}
# Faces d'organes d'usage (mm) : prise USB du commerce (fiche surmoulée comprise), JST-XH au pas de 2,5 mm par broche,
# trou de fixation d'un bouton d'arrêt d'urgence Ø22 et d'un interrupteur de panneau Ø12 (séries normalisées)
FACE_USB_MM = [12.0, 7.0]
PAS_JST_XH_MM = 2.5
TROU_ARRET_URGENCE_MM = 22.3
TETE_ARRET_URGENCE_MM = (40.0, 28.0)      # diamètre et saillie de la tête coup de poing
TROU_INTERRUPTEUR_MM = 12.0


def face_organe(o: dict[str, Any]) -> tuple[list[float], str] | None:
    """Ouverture (l, h) en mm et forme (« rect » ou « rond ») d'un organe d'usage du dossier, tirées des faces du
    catalogue (fiche surmoulée comprise : + 3 mm)."""
    import re as _re
    ref = o.get("ref") or ""
    if o["organe"] == "trappe d'accès batterie":
        return [float(x) for x in o["ouverture_mm"]], "rect"
    if o["organe"] == "port de charge":
        c = next((c for c in CONNECTEURS if c["ref"] == ref), None)
        return ([f + 3.0 for f in c["face_mm"]], "rect") if c and c.get("face_mm") else None
    if o["organe"] == "prise d'équilibrage":
        m = _re.search(r"(\d+) broches", ref)
        n = int(m.group(1)) if m else 2
        return [n * PAS_JST_XH_MM + 2.4 + 3.0, 5.8 + 3.0], "rect"
    if o["organe"] == "port de programmation":
        return list(FACE_USB_MM), "rect"
    if o["organe"] == "commande marche/arrêt":
        return [TROU_INTERRUPTEUR_MM] * 2, "rond"
    if o["organe"] == "arrêt d'urgence":
        return [TROU_ARRET_URGENCE_MM] * 2, "rond"
    return None


RESISTIVITE_CUIVRE = 0.0172   # Ω·mm²/m à 20 °C

# Coefficients de résistance au roulement (roue caoutchouc) par sol : valeurs de la littérature (ordre de grandeur).
RESISTANCE_ROULEMENT = {"dur": 0.015, "interieur": 0.015, "tapis": 0.04, "gravier": 0.05, "herbe": 0.10, "terre": 0.08,
                        "sable": 0.30, "neige": 0.20}


def _sources_par_defaut() -> None:
    for a in tous_les_articles():
        a.setdefault("source", "fiche du fabricant (non relue ici)")
        a.setdefault("verifie", False)


def tous_les_articles() -> list[dict[str, Any]]:
    """Tous les articles du catalogue (pour la nomenclature et les tests de cohérence)."""
    listes = [MOTEURS_BRUSHLESS, ESC, CELLULES_LI_ION, LIPO_RELUS, ALIMENTATIONS_SECTEUR, MOTOREDUCTEURS, PAS_A_PAS,
              REDUCTEURS_PLANETAIRES, SERVOS, ACTIONNEURS_ROBOTIQUES, TRANSMISSIONS_LINEAIRES, ROUES, PILOTES_CC, PILOTES_PAS_A_PAS, MICROCONTROLEURS,
              CONTROLEURS_DE_VOL, list(EXTENSIONS.values()), REGULATEURS, CAPTEURS, INTERFACES, POMPES,
              CONTROLEURS_DIODE_IDEALE, MOSFETS_PUISSANCE, TVS_SMBJ, [ARRET_URGENCE]]
    return [a for liste in listes for a in liste]


_sources_par_defaut()


# --------------------------------------------------------------------------- masse des composants achetés sans fiche

def densite_enveloppe(categorie: str | None) -> float | None:
    """Masse volumique apparente (g/cm³) de l'ENVELOPPE d'un composant de cette catégorie : médiane, sur les articles
    du catalogue, de masse / volume d'enveloppe. Un moteur sans balais pèse ≈ 1,7 g/cm³ d'enveloppe, une LiPo ≈ 1,9,
    une carte ≈ 0,8 : jamais la densité de l'acier plein. None si la catégorie n'a aucun article."""
    import math
    import statistics
    familles = {"moteur_brushless": MOTEURS_BRUSHLESS, "batterie_lipo": LIPO_RELUS, "motoreducteur": MOTOREDUCTEURS,
                "moteur_pas_a_pas": PAS_A_PAS, "servomoteur": SERVOS, "roue": ROUES,
                "carte_electronique": ESC + CONTROLEURS_DE_VOL + MICROCONTROLEURS + PILOTES_CC,
                "capteur_ultrason": [c for c in CAPTEURS if c.get("categorie") == "capteur_ultrason"],
                "camera": [c for c in CAPTEURS if c.get("categorie") == "camera"],
                "ecran": [i for i in INTERFACES if i.get("categorie") == "ecran"],
                "helice": [{"masse_g": h["masse_g"], "enveloppe_mm": [h["diametre_pouces"] * 25.4, 8.0]} for h in HELICES.values()]}
    valeurs = []
    for a in familles.get(categorie or "", []):
        e = [a["diametre_mm"], a["largeur_mm"]] if categorie == "roue" else a.get("enveloppe_mm")
        if not e or not a.get("masse_g"):
            continue
        v = math.prod(e) if len(e) == 3 else math.pi * (e[0] / 2) ** 2 * e[1]
        valeurs.append(a["masse_g"] / (v / 1000.0))
    return round(statistics.median(valeurs), 4) if valeurs else None


def noms_signaux(ref: str) -> dict[str, list[str]]:
    """Noms des signaux (dans l'ordre d'attribution des broches) d'un article du catalogue, par type de broche."""
    for nom, v in list(globals().items()):
        if nom.isupper() and isinstance(v, list):
            for a in v:
                if isinstance(a, dict) and a.get("ref") == ref and a.get("signaux_noms"):
                    return a["signaux_noms"]
    return {}
