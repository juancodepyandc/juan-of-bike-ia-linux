"""Validation dynamique d'un robot à pattes bipède conçu par engineering_conception : il marche, ou non, dans un
simulateur multicorps (MuJoCo), avec SES actionneurs (couple de crête, vitesse, couple continu) et SES masses.

Le modèle est construit à partir du sous-système « locomotion_pattes » (segments, pieds, actionneurs choisis) et de la
masse totale du projet ; rien n'est propre à un robot. La marche suit la méthode classique des humanoïdes de recherche :
- plan de pas (longueur de pas = vitesse × durée de pas, la durée tirée de la foulée de la conception) ;
- trajectoire du centre de masse par commande à pré-visée du ZMP sur le pendule inversé linéaire (Kajita 2003) ;
- cinématique inverse des jambes (moindres carrés amortis sur les jacobiens du simulateur) ;
- asservissement articulaire dont le couple est borné, à chaque pas de temps, par l'enveloppe couple-vitesse réelle de
  l'actionneur (crête jusqu'à la vitesse nominale, puis décroissance linéaire jusqu'à la vitesse à vide).

Mesures rendues : chute ou non, distance parcourue, couples de crête et efficaces (RMS) et vitesses par articulation,
échauffement en régime établi (ΔT / ΔT nominal = (couple efficace / couple continu)², le couple continu d'un actionneur
étant sa limite thermique), puissance électrique (mécanique + pertes Joule + veille) et coût de transport. Une seconde
simulation, aux couples illimités, sépare une faiblesse des actionneurs d'une limite de la commande.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

G = 9.81
RENDEMENT_ETAGE_PLANETAIRE = 0.95     # par étage de planétaire (fiches de réducteurs : 0,95 à 0,97)
PERTES_PAR_KM = True                  # pertes cuivre par la constante moteur publiée ; False : rendement nominal (majorant)
RENDEMENT_ACTIONNEUR_NOMINAL = 0.80    # actionneurs robotiques à réducteur au point nominal (fiches CubeMars : 75 à 85 %)
VEILLE_ACTIONNEUR_W = 2.0              # même hypothèse que le dimensionnement (pilote et codeur alimentés)
PAS_SIMULATION_S = 0.001
DUREE_DOUBLE_APPUI = 0.2               # part du pas en double appui (marche humaine : ≈ 20 % du pas)
NOMBRE_DE_PAS = 10
# déroulé du pied (marche humaine, Perry & Burnfield, « Gait Analysis » : attaque par le talon pied relevé, centre de
# pression qui avance du talon aux têtes métatarsiennes pendant l'appui, décollage sur la pointe talon levé). Les angles
# sont ceux d'un robot à pied rigide, plus prudents que l'humain (≈ 20° à l'attaque, ≈ 20 à 30° au décollage).
DEROULE_PIED = True
TANGAGE_ATTAQUE_DEG = 8.0             # pointe relevée à la pose du talon
TANGAGE_DECOLLAGE_DEG = 15.0          # talon levé au décollage, le pied pivote sur sa pointe
CENTRE_PRESSION_DEBUT = 0.30          # fraction de la semelle depuis le talon, début et fin du simple appui
CENTRE_PRESSION_FIN = 0.65
# escalier : marche normale (loi de Blondel 2h + g ≈ 0,63 m ; logement : h ≤ 17-18 cm, g ≥ 28 cm)
HAUTEUR_MARCHE_M = 0.17
GIRON_M = 0.29
DUREE_PAS_ESCALIER_S = 0.9
GARDE_NEZ_DE_MARCHE_M = 0.04          # le pied passe 4 cm au-dessus du nez de marche
PASSES_FILTRE_DYNAMIQUE = 3
# stabilisateur d'assiette : la hanche de la jambe d'appui ramène le bassin à plat (moitié de l'inclinaison mesurée,
# amortie sur 0,1 s) ; celle de la jambe libre compense l'inclinaison pour garder le pied parallèle au sol.
# Réglage retenu au banc (marche tenue de 0,3 à 1 m/s, durées de pas 0,505 à 0,52 s ; sans lui, chute en roulis)
GAIN_ASSIETTE = 0.5
AMORTISSEMENT_ASSIETTE_S = 0.1
ITERATIONS_RECHERCHE_VITESSE = 4      # dichotomie sur [0, v] : précision v / 16
IMAGES_PAR_S_FILM = 30.0
TOURS_REBOUCLAGE = 4                   # conceptions successives sur les mesures de marche
MARGE_COUPLE = 1.2                     # marge de couple de crête au choix d'un actionneur
FLEXION_GENOU_REPOS_DEG = 35.0        # genoux fléchis à l'arrêt : marche accroupie des humanoïdes, loin de la jambe tendue (singulière)
RETOUR_POINT_DE_CAPTURE = True        # couple de cheville qui ramène le bassin sur sa consigne (dérive des pas)
POIDS_VITESSE_CAPTURE = 1.0
GAIN_POINT_DE_CAPTURE = 0.2           # déplacement du ZMP / écart du point de capture
PORTEE_JAMBE = 0.97                    # part de la jambe tendue utilisable (marge avant la singularité du genou)


def _actionneur(ref: str, tension_bus: float) -> dict[str, Any] | None:
    from application.engineering_dimensionnement import candidats_actionneurs
    return next((a for a in candidats_actionneurs(tension_bus) if a["ref"] == ref), None)


# --------------------------------------------------------------------------- modèle

def modele_bipede(ss: dict[str, Any], masse_totale_g: float, hauteur_m: float, tension_bus: float = 48.0,
                  bras: dict[str, Any] | None = None) -> dict[str, Any]:
    """MJCF d'un bipède à 6 articulations par jambe tiré de la conception, et la fiche de chaque actionneur. Avec
    bras (bras_du_dossier) : deux bras articulés aux épaules, actionneurs aux articulations, main et charge au bout."""
    seg = ss["segments"]
    l = seg["longueur_mm"] / 1000.0
    pied_l, pied_w = (x / 1000.0 for x in (seg.get("pied_mm") or [0.152 * hauteur_m * 1000, 0.055 * hauteur_m * 1000]))
    H = hauteur_m
    demi_hanches = 0.05 * H
    h_cheville = 0.039 * H                                      # Winter : malléole à 0,039 H
    acts: dict[str, dict[str, Any]] = {}
    for c in ss["composants"]:
        if c.get("articulation"):
            a = _actionneur(c["ref"], tension_bus)
            if a is not None:
                acts[c["articulation"]] = a
    m_act = {k: a["masse_g"] / 1000.0 for k, a in acts.items()}
    m_tube = {k: seg[k]["masse_g"] * 1.4 / 1000.0 for k in ("cuisse", "tibia")}
    m_pied = 2.7e3 * pied_l * pied_w * 0.006 + 0.1                # plaque d'aluminium de 6 mm + semelle
    M = masse_totale_g / 1000.0
    # masse d'une jambe sous la hanche : cuisse (tube + actionneur de genou à son bout), tibia (tube + actionneurs de
    # cheville à son bout), pied ; actionneurs de hanche portés par le bassin
    m_cuisse = m_tube["cuisse"] + m_act.get("genou", 0.0)
    m_tibia = m_tube["tibia"] + m_act.get("cheville_tangage", 0.0) + m_act.get("cheville_roulis", 0.0)
    m_jambe = m_cuisse + m_tibia + m_pied
    xml_bras, m_bras_mobile, info_bras = ("", "") , 0.0, None
    if bras is not None:
        xml_bras, m_bras_mobile, info_bras = _xml_bras(bras, H, 2 * l + h_cheville, tension_bus)
        acts.update(info_bras["actionneurs"])
    m_haut = M - 2 * m_jambe - 2 * m_bras_mobile
    if m_haut <= 0:
        raise ValueError("masse des jambes supérieure à la masse totale")
    # haut du corps (tronc, bras, tête, batterie, actionneurs de hanche) : centre de masse à 0,147 H au-dessus des hanches
    # (corps humain : centre de masse à 0,55 H, jambes 32 % de la masse vers 0,28 H)
    z_cdm_haut = 0.147 * H
    tronc = (0.12 * H, 0.2 * H, 0.35 * H)

    def inertie_boite(m, a, b, c):
        return (m * (b * b + c * c) / 12, m * (a * a + c * c) / 12, m * (a * a + b * b) / 12)

    def inertie_cylindre(m, r, L):
        return (m * (3 * r * r + L * L) / 12, m * (3 * r * r + L * L) / 12, m * r * r / 2)

    r_tube = seg["cuisse"]["diametre_mm"] / 2000.0
    ic = inertie_cylindre(m_cuisse, r_tube, l)
    it = inertie_cylindre(m_tibia, r_tube, l)
    ip = inertie_boite(m_pied, pied_l, pied_w, 0.03)
    ih = inertie_boite(m_haut, *tronc)
    lim = {k: a["couple_crete_Nm"] for k, a in acts.items()}
    frot = 1.0

    def jambe(cote: str, y: float) -> str:
        s = cote
        return f"""
      <body name="hanche_lacet_{s}" pos="0 {y:.4f} 0">
        <inertial pos="0 0 0" mass="0.05" diaginertia="1e-4 1e-4 1e-4"/>
        <joint name="hanche_lacet_{s}" axis="0 0 1" range="-0.6 0.6" damping="0.5" armature="0.02"/>
        <body name="hanche_roulis_{s}">
          <inertial pos="0 0 0" mass="0.05" diaginertia="1e-4 1e-4 1e-4"/>
          <joint name="hanche_roulis_{s}" axis="1 0 0" range="-0.6 0.6" damping="0.5" armature="0.02"/>
          <body name="cuisse_{s}">
            <inertial pos="0 0 {-0.6 * l:.4f}" mass="{m_cuisse:.4f}" diaginertia="{ic[0]:.5f} {ic[1]:.5f} {ic[2]:.5f}"/>
            <joint name="hanche_tangage_{s}" axis="0 1 0" range="-1.6 1.2" damping="0.5" armature="0.05"/>
            <geom type="capsule" fromto="0 0 0 0 0 {-l:.4f}" size="{r_tube:.4f}" contype="0" conaffinity="0" rgba=".6 .6 .65 1"/>
            <body name="tibia_{s}" pos="0 0 {-l:.4f}">
              <inertial pos="0 0 {-0.75 * l:.4f}" mass="{m_tibia:.4f}" diaginertia="{it[0]:.5f} {it[1]:.5f} {it[2]:.5f}"/>
              <joint name="genou_{s}" axis="0 1 0" range="-0.05 2.4" damping="0.5" armature="0.05"/>
              <geom type="capsule" fromto="0 0 0 0 0 {-l:.4f}" size="{r_tube:.4f}" contype="0" conaffinity="0" rgba=".6 .6 .65 1"/>
              <body name="cheville_{s}" pos="0 0 {-l:.4f}">
                <inertial pos="0 0 0" mass="0.05" diaginertia="1e-4 1e-4 1e-4"/>
                <joint name="cheville_tangage_{s}" axis="0 1 0" range="-1.0 1.0" damping="0.5" armature="0.05"/>
                <body name="pied_{s}">
                  <inertial pos="{0.25 * pied_l:.4f} 0 {-h_cheville:.4f}" mass="{m_pied:.4f}" diaginertia="{ip[0]:.5f} {ip[1]:.5f} {ip[2]:.5f}"/>
                  <joint name="cheville_roulis_{s}" axis="1 0 0" range="-0.6 0.6" damping="0.5" armature="0.02"/>
                  <geom name="semelle_{s}" type="box" pos="{0.25 * pied_l:.4f} 0 {-h_cheville + 0.005:.4f}" size="{pied_l / 2:.4f} {pied_w / 2:.4f} 0.005" friction="{frot} 0.02 0.001" rgba=".2 .2 .2 1"/>
                  <site name="pied_{s}" pos="0 0 0"/>
                </body>
              </body>
            </body>
          </body>
        </body>
      </body>"""

    noms = ["hanche_lacet", "hanche_roulis", "hanche_tangage", "genou", "cheville_tangage", "cheville_roulis"]
    # asservissement de position implicite (stable avec de petites inerties distales) ; son couple est borné à chaque
    # pas par l'enveloppe couple-vitesse de l'actionneur (actuator_forcerange mis à jour pendant la simulation)
    def servo(n, s):
        a = acts.get(n)
        kp = a["couple_crete_Nm"] / math.radians(3.0)
        kv = 0.05 * kp
        return (f'    <general name="{n}_{s}" joint="{n}_{s}" gainprm="{kp:.3f}" biastype="affine" '
                f'biasprm="0 {-kp:.3f} {-kv:.3f}" forcelimited="true" forcerange="{-a["couple_crete_Nm"]:.3f} {a["couple_crete_Nm"]:.3f}"/>')
    moteurs = "\n".join(servo(n, s) for s in ("g", "d") for n in noms)
    if info_bras is not None:
        moteurs += "\n" + "\n".join(servo(n, s) for s in ("g", "d") for n in info_bras["articulations"])
    xml = f"""<mujoco model="bipede">
  <compiler angle="radian"/>
  <option timestep="{PAS_SIMULATION_S}" gravity="0 0 -9.81" integrator="implicitfast"/>
  <worldbody>
    <geom name="sol" type="plane" size="50 50 0.1" friction="{frot} 0.02 0.001"/>
    <body name="bassin" pos="0 0 {2 * l + h_cheville:.4f}">
      <freejoint name="racine"/>
      <inertial pos="0 0 {z_cdm_haut:.4f}" mass="{m_haut:.4f}" diaginertia="{ih[0]:.4f} {ih[1]:.4f} {ih[2]:.4f}"/>
      <geom type="box" pos="0 0 {z_cdm_haut:.4f}" size="{tronc[0] / 2:.4f} {tronc[1] / 2:.4f} {tronc[2] / 2:.4f}" contype="0" conaffinity="0" rgba=".7 .7 .75 .6"/>
      <site name="bassin"/>{jambe("g", demi_hanches)}{jambe("d", -demi_hanches)}{xml_bras[0]}{xml_bras[1]}
    </body>
  </worldbody>
  <actuator>
{moteurs}
  </actuator>
</mujoco>"""
    return {"xml": xml, "actionneurs": acts, "articulations": noms, "l": l, "h_cheville": h_cheville,
            "demi_hanches": demi_hanches, "pied": (pied_l, pied_w), "masse_kg": M, "masse_jambe_kg": m_jambe,
            "limites": lim, "bras": info_bras, "masse_robot_kg": M, "hauteur_m": H}


# --------------------------------------------------------------------------- bras

# Épaule (Winter, Biomechanics and Motor Control of Human Movement, fig. 4.1) : hauteur 0,818 H, largeur biacromiale 0,259 H
HAUTEUR_EPAULE = 0.818
DEMI_LARGEUR_EPAULES = 0.1295


def bras_du_dossier(dossier: dict[str, Any], tension_bus: float = 48.0) -> dict[str, Any] | None:
    """Bras d'un dossier de conception (sous-système « articulation » à deux bras, segments et actionneurs par axe) et
    mains (« prehension ») : ce qu'il faut pour les simuler. None si le projet n'a pas deux bras d'actionneurs connus."""
    ss = next((s for s in dossier.get("sous_systemes", []) if s.get("fonction") == "articulation"
               and s.get("longueurs_segments_mm") and int(s.get("quantite") or 1) == 2), None)
    if ss is None:
        return None
    q = 2
    longueurs = [float(x) / 1000.0 for x in ss["longueurs_segments_mm"]]
    axes = sorted((c for c in ss.get("composants", []) if c.get("axe")), key=lambda c: c["axe"])
    if len(axes) not in (len(longueurs), len(longueurs) + 1):
        return None
    fiches = [_actionneur(c["ref"], tension_bus) for c in axes]
    if any(f is None for f in fiches):
        return None
    cdc = dossier.get("cahier_des_charges", {})
    par = next((f.get("parametres", {}) for f in cdc.get("fonctions", []) if f.get("id") == ss["id"]), {})
    mains = next((s for s in dossier.get("sous_systemes", []) if s.get("fonction") == "prehension"), None)
    m_main = 0.0
    if mains is not None:
        m_main = sum(float(c.get("masse_g") or 0.0) * float(c.get("quantite") or 1) for c in mains.get("composants", [])) / q / 1000.0
    return {"id": ss["id"], "longueurs_m": longueurs, "lacet": len(axes) == len(longueurs) + 1, "actionneurs": fiches,
            "masse_segments_kg": float(ss.get("masse_segments_g") or 0.0) / q / 1000.0, "masse_main_kg": m_main,
            "charge_kg": float(par.get("charge_kg") or 0.0), "vitesse_deg_s": float(par.get("vitesse_deg_s") or 90.0),
            "id_mains": mains["id"] if mains else None}


def _xml_bras(b: dict[str, Any], H: float, z_hanches: float, tension_bus: float) -> tuple[tuple[str, str], float, dict]:
    """MJCF des deux bras accrochés au bassin (corps qui porte le tronc). Axe de lacet (z) à l'épaule s'il existe, puis
    un axe de tangage (y) par segment ; l'actionneur de chaque axe est porté par le segment qui le précède (celui du
    premier axe par le tronc) ; main et charge au bout du dernier segment. Bras pendant à q = 0 ; angle négatif = vers
    l'avant. Rend les deux XML, la masse mobile d'un bras (hors charge) et les fiches des actionneurs."""
    L = b["longueurs_m"]
    fiches = b["actionneurs"]
    lacet = b["lacet"]
    noms = [f"bras{i + 1}" for i in range(len(fiches))]
    m_act = [f["masse_g"] / 1000.0 for f in fiches]
    m_lin = b["masse_segments_kg"] / max(sum(L), 1e-9)
    r = 0.025
    z_ep = HAUTEUR_EPAULE * H - z_hanches
    y_ep = DEMI_LARGEUR_EPAULES * H
    mobile = 0.0

    def inertiel(masses: list[tuple[float, float]]) -> str:
        """Masses ponctuelles ou réparties le long de -z : [(masse, z)] → élément inertial (cylindre fin équivalent)."""
        mt = sum(mm for mm, _ in masses) or 1e-3
        zc = sum(mm * z for mm, z in masses) / mt
        iz = sum(mm * (z - zc) ** 2 for mm, z in masses) + mt * r * r / 4 + 1e-4     # cylindre : Ix = Iy ≥ Iz / 2
        ir = mt * r * r / 2 + 1e-5
        return f'<inertial pos="0 0 {zc:.4f}" mass="{mt:.4f}" diaginertia="{iz:.5f} {iz:.5f} {ir:.5f}"/>'

    def chaine(s: str) -> str:
        nonlocal mobile
        mobile = 0.0
        tangages = noms[1:] if lacet else noms
        idx = 1 if lacet else 0                 # actionneur porté par le corps courant : celui de l'axe suivant
        out, ferme = "", ""
        if lacet:
            m_e = m_act[1] if len(m_act) > 1 else 0.0
            mobile += m_e
            out += (f'\n      <body name="epaule_{s}" pos="0 {y_ep if s == "g" else -y_ep:.4f} {z_ep:.4f}">'
                    f'\n        {inertiel([(m_e, 0.0)])}'
                    f'\n        <joint name="{noms[0]}_{s}" axis="0 0 1" range="-1.6 1.6" damping="0.3" armature="0.02"/>')
            ferme = "\n      </body>" + ferme
            pos = "0 0 0"
        else:
            pos = f"0 {y_ep if s == 'g' else -y_ep:.4f} {z_ep:.4f}"
        for i, (n, li) in enumerate(zip(tangages, L)):
            suivant = idx + i + 1
            m_bout = m_act[suivant] if suivant < len(m_act) else b["masse_main_kg"] + b.get("charge_portee_kg", 0.0)
            m_seg = m_lin * li
            mobile += m_seg + (m_act[suivant] if suivant < len(m_act) else b["masse_main_kg"])
            plage = "-3.0 0.8" if i == 0 else ("-2.6 0.05" if i == 1 else "-1.8 1.8")
            out += (f'\n      <body name="{n}_{s}" pos="{pos}">'
                    f'\n        {inertiel([(m_seg, -li / 2), (m_bout, -li)])}'
                    f'\n        <joint name="{n}_{s}" axis="0 1 0" range="{plage}" damping="0.3" armature="0.02"/>'
                    f'\n        <geom type="capsule" fromto="0 0 0 0 0 {-li:.4f}" size="{r:.4f}" contype="0" conaffinity="0" rgba=".55 .6 .7 1"/>')
            ferme = "\n      </body>" + ferme
            pos = f"0 0 {-li:.4f}"
        out += (f'\n      <site name="main_{s}" pos="{pos}"/>'
                f'\n      <geom type="sphere" pos="{pos}" size="0.04" contype="0" conaffinity="0" rgba=".3 .3 .35 1"/>')
        return out + ferme

    xg, xd = chaine("g"), chaine("d")
    return (xg, xd), mobile, {"articulations": noms, "actionneurs": dict(zip(noms, fiches)), "lacet": lacet,
                              "longueurs_m": L, "charge_kg": b.get("charge_portee_kg", 0.0),
                              "vitesse_deg_s": b["vitesse_deg_s"], "epaule": (z_ep, y_ep)}


# --------------------------------------------------------------------------- planification de la marche

def previsee_zmp(zmp_ref: np.ndarray, zc: float, dt: float, horizon_s: float = 1.6) -> np.ndarray:
    """Centre de masse (position) qui suit le ZMP de référence : commande à pré-visée du pendule inversé linéaire
    (Kajita et al., ICRA 2003). zmp_ref : (N,) ; renvoie (N,)."""
    from scipy.linalg import solve_discrete_are
    A = np.array([[1, dt, dt * dt / 2], [0, 1, dt], [0, 0, 1]])
    B = np.array([[dt ** 3 / 6], [dt * dt / 2], [dt]])
    C = np.array([[1, 0, -zc / G]])
    Qe, R = 1.0, 1e-6
    # système augmenté (erreur intégrée)
    Ab = np.block([[np.eye(1), C @ A], [np.zeros((3, 1)), A]])
    Bb = np.vstack([C @ B, B])
    Q = np.zeros((4, 4))
    Q[0, 0] = Qe
    P = solve_discrete_are(Ab, Bb, Q, R * np.eye(1))
    K = np.linalg.solve(R + Bb.T @ P @ Bb, Bb.T @ P @ Ab)
    Ki, Kx = K[0, 0], K[0, 1:]
    Ac = Ab - Bb @ K
    n_prev = int(horizon_s / dt)
    I = np.zeros((4, 1))
    I[0, 0] = 1.0
    Xp = -Ac.T @ P @ I
    Gd = np.zeros(n_prev)
    Gd[0] = -Ki
    for j in range(1, n_prev):
        Gd[j] = float((np.linalg.solve(R + Bb.T @ P @ Bb, Bb.T) @ Xp)[0, 0])
        Xp = Ac.T @ Xp
    N = len(zmp_ref)
    ref = np.concatenate([zmp_ref, np.full(n_prev, zmp_ref[-1])])
    x = np.array([zmp_ref[0], 0.0, 0.0])
    e = 0.0
    out = np.zeros(N)
    for k in range(N):
        y = float((C @ x)[0])
        e += y - ref[k]
        u = -Ki * e - Kx @ x - Gd[1:] @ ref[k + 1:k + n_prev]
        x = A @ x + (B * u).ravel()
        out[k] = x[0]
    return out


def avec_escalier(m: dict[str, Any], hauteur: float = HAUTEUR_MARCHE_M, giron: float = GIRON_M,
                  n_marches: int = NOMBRE_DE_PAS + 2, sens: str = "montee") -> dict[str, Any]:
    """Le même robot devant un escalier droit. Montée : la première contremarche est placée pour que chaque pas pose le
    talon 2 cm après la contremarche (pas = giron). Descente : le robot part du palier haut, pointe des pieds 2 cm
    avant le premier nez de marche ; chaque pas pose le pied sur la marche suivante, talon sur la marche."""
    pied_l = m["pied"][0]
    if pied_l + 0.02 > giron:
        raise ValueError(f"pied de {pied_l * 1000:.0f} mm : trop long pour un giron de {giron * 1000:.0f} mm")
    if sens == "descente":
        x0 = 0.75 * pied_l + 0.02
        H = n_marches * hauteur
        boites = [f'    <geom name="palier" type="box" pos="{(x0 - 5) / 2:.4f} 0 {H / 2:.4f}" size="{(x0 + 5) / 2:.4f} 1 '
                  f'{H / 2:.4f}" rgba=".55 .5 .45 1"/>']
        boites += [f'    <geom name="marche_{k}" type="box" pos="{x0 + (k - 0.5) * giron:.4f} 0 {(n_marches - k) * hauteur / 2:.4f}" '
                   f'size="{giron / 2:.4f} 1 {(n_marches - k) * hauteur / 2:.4f}" rgba=".55 .5 .45 1"/>'
                   for k in range(1, n_marches)]
        boites = "\n".join(boites)
    else:
        x0 = giron - (0.25 * pied_l + 0.02)
        boites = "\n".join(
            f'    <geom name="marche_{k}" type="box" pos="{x0 + (k - 1) * giron + (n_marches - k + 1) * giron / 2 + 0.5:.4f} 0 '
            f'{k * hauteur / 2:.4f}" size="{(n_marches - k + 1) * giron / 2 + 0.5:.4f} 1 {k * hauteur / 2:.4f}" '
            f'rgba=".55 .5 .45 1"/>' for k in range(1, n_marches + 1))
    xml = m["xml"].replace('<geom name="sol"', boites + '\n    <geom name="sol"', 1)
    return {**m, "xml": xml, "escalier": {"hauteur_m": hauteur, "giron_m": giron, "n_marches": n_marches, "x0_m": x0,
                                          "sens": sens}}


def hauteur_sol(m: dict[str, Any], x) -> np.ndarray:
    """Hauteur du sol (m) sous l'abscisse x de la cheville : 0 sans escalier."""
    e = m.get("escalier")
    x = np.asarray(x, dtype=float)
    if not e:
        return np.zeros_like(x)
    k = np.clip(np.floor((x - e["x0_m"]) / e["giron_m"]) + 1, 0, e["n_marches"])
    if e.get("sens") == "descente":
        return (e["n_marches"] - k) * e["hauteur_m"]
    return k * e["hauteur_m"]


def plan_de_marche(m: dict[str, Any], v: float, T_pas: float, zc: float, dt: float, n_pas: int = NOMBRE_DE_PAS):
    """Pas alternés (gauche d'abord), ZMP au centre du pied d'appui, double appui interpolé ; trajectoires des pieds
    (montée en sinus, avance en cosinus) et du centre de masse (pré-visée du ZMP)."""
    w = m["demi_hanches"]
    s = v * T_pas
    pied_l = m["pied"][0]
    lever = max(0.03, 0.4 * m["h_cheville"] + 0.02)
    t_init, t_fin = 1.0, 1.5
    pas = []                                  # (temps de début, côté qui bouge, x départ, x arrivée)
    x_pieds = {"g": 0.0, "d": 0.0}
    t = t_init
    for k in range(n_pas + 1):
        cote = "g" if k % 2 == 0 else "d"
        # le pied qui balance avance d'une foulée (deux pas) ; le premier et le dernier, d'un seul pas
        pas_k = s if k == 0 else (2 * s if k < n_pas else s)
        if k == n_pas:
            # le dernier pas ramène le pied à côté de l'autre
            autre = x_pieds["d" if cote == "g" else "g"]
            pas_k = autre - x_pieds[cote]
        pas.append((t, cote, x_pieds[cote], x_pieds[cote] + pas_k))
        x_pieds[cote] += pas_k
        t += T_pas
    T_tot = t + t_fin
    N = int(T_tot / dt)
    ts = np.arange(N) * dt
    pieds = {c: np.zeros((N, 3)) for c in ("g", "d")}
    for c, y in (("g", w), ("d", -w)):
        pieds[c][:, 1] = y
    zmp = np.zeros((N, 2))
    t_ds = DUREE_DOUBLE_APPUI * T_pas
    t_ss = T_pas - t_ds
    centre_pied = 0.25 * pied_l              # le centre de la semelle est en avant de la cheville
    # positions des pieds au cours du temps
    xg = np.zeros(N)
    xd = np.zeros(N)
    zg = np.full(N, float(hauteur_sol(m, 0.0)))       # pieds posés au départ (palier haut d'une descente)
    zd = zg.copy()
    cur = {"g": 0.0, "d": 0.0}
    for (t0, cote, xa, xb) in pas:
        i0 = int((t0 + t_ds) / dt)
        i1 = int((t0 + T_pas) / dt)
        X = xg if cote == "g" else xd
        Z = zg if cote == "g" else zd
        X[:i0] = np.where(np.arange(i0) * dt >= 0, X[:i0], X[:i0])
        ph = np.clip((ts[i0:i1] - (t0 + t_ds)) / t_ss, 0, 1)
        za, zb = float(hauteur_sol(m, xa)), float(hauteur_sol(m, xb))
        if zb > za + 1e-6:
            # montée : le pied se lève d'abord au-dessus du nez de marche, avance ensuite, puis se pose
            monte = np.clip(ph / 0.35, 0, 1)
            avance = np.clip((ph - 0.35) / 0.5, 0, 1)
            X[i0:i1] = xa + (xb - xa) * (1 - np.cos(np.pi * avance)) / 2
            haut = zb + GARDE_NEZ_DE_MARCHE_M
            Z[i0:i1] = np.where(ph < 0.85, za + (haut - za) * (1 - np.cos(np.pi * monte)) / 2,
                                zb + (haut - zb) * (1 + np.cos(np.pi * (ph - 0.85) / 0.15)) / 2)
        elif zb < za - 1e-6:
            # descente : le pied se lève un peu, avance au-dessus de sa marche jusqu'au-delà du nez, puis descend
            avance = np.clip(ph / 0.6, 0, 1)
            descend = np.clip((ph - 0.5) / 0.5, 0, 1)
            X[i0:i1] = xa + (xb - xa) * (1 - np.cos(np.pi * avance)) / 2
            garde = GARDE_NEZ_DE_MARCHE_M
            Z[i0:i1] = np.where(ph < 0.5, za + garde * np.sin(np.pi * np.clip(ph / 0.5, 0, 1) / 2),
                                zb + (za + garde - zb) * (1 + np.cos(np.pi * descend)) / 2)
        else:
            X[i0:i1] = xa + (xb - xa) * (1 - np.cos(np.pi * ph)) / 2
            Z[i0:i1] = za + (zb - za) * (1 - np.cos(np.pi * ph)) / 2 + lever * np.sin(np.pi * ph)
        X[i1:] = xb
        Z[i1:] = zb
        cur[cote] = xb
    # avant son premier pas, chaque pied reste à 0
    pieds["g"][:, 0], pieds["d"][:, 0] = xg, xd
    pieds["g"][:, 2], pieds["d"][:, 2] = zg, zd
    appuis = {c: np.ones(N, dtype=bool) for c in ("g", "d")}
    tangage = {c: np.zeros(N) for c in ("g", "d")}
    for (t0, cote, xa, xb) in pas:
        i0, i1 = int((t0 + t_ds) / dt), int((t0 + T_pas) / dt)
        appuis[cote][i0:i1] = False
    if DEROULE_PIED and not m.get("escalier"):
        th_off, th_on = math.radians(TANGAGE_DECOLLAGE_DEG), math.radians(TANGAGE_ATTAQUE_DEG)
        for k, (t0, cote, xa, xb) in enumerate(pas):
            if abs(xb - xa) < 1e-6 or k == len(pas) - 1:
                continue                                  # pas sur place, dernier pas qui ramène le pied : à plat
            ia, i0, i1 = int(t0 / dt), int((t0 + t_ds) / dt), int((t0 + T_pas) / dt)
            i2 = min(N, i1 + int(t_ds / dt))
            th = tangage[cote]
            # fin d'appui (double appui) : le talon se lève, le pied pivote sur sa pointe
            th[ia:i0] = th_off * (1 - np.cos(np.pi * (ts[ia:i0] - t0) / max(t_ds, 1e-9))) / 2
            # balancement : de pointe basse à pointe relevée
            ph = np.clip((ts[i0:i1] - (t0 + t_ds)) / t_ss, 0, 1)
            th[i0:i1] = th_off + (-th_on - th_off) * (1 - np.cos(np.pi * ph)) / 2
            # attaque du talon puis mise à plat pendant le double appui suivant
            th[i1:i2] = -th_on * (1 + np.cos(np.pi * (ts[i1:i2] - (t0 + T_pas)) / max(t_ds, 1e-9))) / 2
        arriere, avant = 0.25 * pied_l, 0.75 * pied_l   # talon et pointe de la semelle depuis la cheville
        for c in ("g", "d"):
            th = tangage[c]
            dx = np.where(th > 0, avant * (1 - np.cos(th)), -arriere * (1 - np.cos(th)))
            dz = np.where(th > 0, avant * np.sin(th), -arriere * np.sin(th))
            pieds[c][:, 0] += dx
            pieds[c][:, 2] += dz
    # ZMP : entre les pieds au repos, sur le pied d'appui en simple appui, glissant en double appui
    zmp[:, 0] = (xg + xd) / 2 + centre_pied
    zmp[:, 1] = 0.0
    for (t0, cote, xa, xb) in pas:
        appui = "d" if cote == "g" else "g"
        ya = -w if appui == "d" else w
        i_a, i0, i1 = int(t0 / dt), int((t0 + t_ds) / dt), int((t0 + T_pas) / dt)
        x_appui = (xd if appui == "d" else xg)[i0] + (
            pied_l * (CENTRE_PRESSION_DEBUT - 0.25) if DEROULE_PIED and not m.get("escalier") and abs(xb - xa) > 1e-6
            else centre_pied)
        prec = zmp[i_a - 1].copy() if i_a > 0 else np.array([centre_pied, 0.0])
        ph = (ts[i_a:i0] - t0) / max(t_ds, 1e-9)
        zmp[i_a:i0, 0] = prec[0] + (x_appui - prec[0]) * ph
        zmp[i_a:i0, 1] = prec[1] + (ya - prec[1]) * ph
        if DEROULE_PIED and not m.get("escalier") and abs(xb - xa) > 1e-6:
            # le centre de pression avance du talon vers les têtes métatarsiennes pendant le simple appui
            base = (xd if appui == "d" else xg)[i0] - 0.25 * pied_l
            ph = np.clip((ts[i0:i1] - (t0 + t_ds)) / t_ss, 0, 1)
            zmp[i0:i1, 0] = base + pied_l * (CENTRE_PRESSION_DEBUT + (CENTRE_PRESSION_FIN - CENTRE_PRESSION_DEBUT) * ph)
        else:
            zmp[i0:i1, 0] = x_appui
        zmp[i0:i1, 1] = ya
    # retour au milieu des pieds à la fin
    i_f = int((pas[-1][0] + T_pas) / dt)
    fin = np.array([(xg[-1] + xd[-1]) / 2 + centre_pied, 0.0])
    n_r = int(t_ds / dt)
    if i_f < N:
        a = zmp[i_f - 1].copy()
        k = np.arange(N - i_f)
        r = np.clip(k / max(n_r, 1), 0, 1)[:, None]
        zmp[i_f:] = a + (fin - a) * r
    cdm = np.stack([previsee_zmp(zmp[:, 0], zc, dt), previsee_zmp(zmp[:, 1], zc, dt)], axis=1)
    return {"t": ts, "pieds": pieds, "zmp": zmp, "cdm": cdm, "pas": pas, "longueur_pas_m": s, "lever_m": lever,
            "tangage_pieds": tangage, "appuis": appuis,
            "distance_prevue_m": float(cur["g"] + cur["d"]) / 2}


# --------------------------------------------------------------------------- cinématique inverse

class CinematiqueInverse:
    def __init__(self, model, mujoco):
        self.mj = mujoco
        self.m = model
        self.d = mujoco.MjData(model)
        # site à la cheville : les cibles sont les points d'appui prévus + h_cheville (la semelle est h_cheville dessous)
        self.sites = {c: model.site(f"pied_{c}").id for c in ("g", "d")}
        self.dofs = {c: [model.joint(f"{n}_{c}").dofadr[0] for n in ("hanche_lacet", "hanche_roulis", "hanche_tangage",
                                                                       "genou", "cheville_tangage", "cheville_roulis")]
                     for c in ("g", "d")}
        self.qadr = {c: [model.joint(f"{n}_{c}").qposadr[0] for n in ("hanche_lacet", "hanche_roulis", "hanche_tangage",
                                                                        "genou", "cheville_tangage", "cheville_roulis")]
                     for c in ("g", "d")}

    def resoudre(self, bassin: np.ndarray, cibles: dict[str, np.ndarray], q0: np.ndarray, iterations: int = 6,
                 tangages: dict[str, float] | None = None) -> np.ndarray:
        mj, m, d = self.mj, self.m, self.d
        d.qpos[:] = q0
        d.qpos[0:3] = bassin
        d.qpos[3:7] = [1, 0, 0, 0]
        jp = np.zeros((3, m.nv))
        jr = np.zeros((3, m.nv))
        for _ in range(iterations):
            mj.mj_kinematics(m, d)
            mj.mj_comPos(m, d)
            err_max = 0.0
            for c in ("g", "d"):
                sid = self.sites[c]
                e_p = cibles[c] - d.site_xpos[sid]
                R = d.site_xmat[sid].reshape(3, 3)
                # pied sans lacet ni roulis, au tangage voulu (déroulé) : erreur d'orientation = ½ Σ rᵢ × cᵢ
                th = (tangages or {}).get(c, 0.0)
                ct, st = math.cos(th), math.sin(th)
                Rc = np.array([[ct, 0, st], [0, 1, 0], [-st, 0, ct]])
                e_r = 0.5 * (np.cross(R[:, 0], Rc[:, 0]) + np.cross(R[:, 1], Rc[:, 1]) + np.cross(R[:, 2], Rc[:, 2]))
                mj.mj_jacSite(m, d, jp, jr, sid)
                cols = self.dofs[c]
                J = np.vstack([jp[:, cols], jr[:, cols]])
                e = np.concatenate([e_p, e_r])
                err_max = max(err_max, float(np.abs(e_p).max()))
                dq = J.T @ np.linalg.solve(J @ J.T + 1e-6 * np.eye(6), e)
                for k, a in enumerate(self.qadr[c]):
                    d.qpos[a] += dq[k]
            if err_max < 1e-5:
                break
        mj.mj_kinematics(m, d)
        mj.mj_comPos(m, d)
        return d.qpos.copy()

    def centre_de_masse(self, q: np.ndarray) -> np.ndarray:
        self.d.qpos[:] = q
        self.mj.mj_kinematics(self.m, self.d)
        self.mj.mj_comPos(self.m, self.d)
        return self.d.subtree_com[1].copy()


# --------------------------------------------------------------------------- simulation

def _enveloppe(a: dict[str, Any], omega_deg_s: np.ndarray, echelle: float) -> np.ndarray:
    """Couple disponible (N·m) à la vitesse donnée : crête jusqu'à la vitesse nominale, puis linéaire jusqu'à 0 à vide."""
    w = np.abs(omega_deg_s)
    w_nom, w_vide = a["vitesse_nominale_deg_s"], a["vitesse_vide_deg_s"]
    frac = np.clip((w_vide - w) / max(w_vide - w_nom, 1e-9), 0.0, 1.0)
    return echelle * a["couple_crete_Nm"] * np.where(w <= w_nom, 1.0, frac)


def simuler_marche(m: dict[str, Any], v: float, T_pas: float, *, limites_reelles: bool = True,
                   n_pas: int = NOMBRE_DE_PAS, images_par_s: float | None = None) -> dict[str, Any]:
    import mujoco
    model = mujoco.MjModel.from_xml_string(m["xml"])
    data = mujoco.MjData(model)
    ik = CinematiqueInverse(model, mujoco)
    l, hc = m["l"], m["h_cheville"]
    cibles0 = {"g": np.array([0, m["demi_hanches"], hc]), "d": np.array([0, -m["demi_hanches"], hc])}
    dt = PAS_SIMULATION_S

    noms_bras = [f"{n}_{c}" for c in ("g", "d") for n in (m.get("bras") or {}).get("articulations", [])]
    qadr_b = np.array([model.joint(n).qposadr[0] for n in noms_bras], dtype=int)
    dadr_b = np.array([model.joint(n).dofadr[0] for n in noms_bras], dtype=int)

    def posture(theta):
        q0 = model.qpos0.copy()
        for n, a in (m.get("posture_bras") or {}).items():       # bras tenus (le long du corps ou en portage)
            q0[model.joint(n).qposadr[0]] = a
        for c in ("g", "d"):                          # genou plié au départ : jambe tendue = jacobien singulier
            q0[model.joint(f"hanche_tangage_{c}").qposadr[0]] = -theta / 2
            q0[model.joint(f"genou_{c}").qposadr[0]] = theta
            q0[model.joint(f"cheville_tangage_{c}").qposadr[0]] = -theta / 2
        z = 2 * l * math.cos(theta / 2) + hc
        qq = ik.resoudre(np.array([0, 0, z]), cibles0, q0, iterations=40)
        return z, qq, ik.centre_de_masse(qq)

    # hauteur du bassin : genoux fléchis à l'arrêt (FLEXION_GENOU_REPOS_DEG) ; en marche, le bassin descend là où les pieds sont écartés
    # (double appui, comme le centre de masse humain) juste assez pour que la jambe atteigne le pied le plus éloigné
    # (hanche-cheville ≤ 97 % de la jambe tendue). Hauteur du pendule = hauteur moyenne ; le filtre dynamique corrige
    # l'effet de la montée et de la descente sur le ZMP.
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    theta0 = math.radians(FLEXION_GENOU_REPOS_DEG)
    z_haut, q, cdm0 = posture(theta0)
    zc = float(cdm0[2])
    larg = max(3, int(0.25 * T_pas / dt))
    for _ in range(3):
        plan = plan_de_marche(m, v, T_pas, zc, dt, n_pas)
        # chaque pied borne la hauteur du bassin (portée de la jambe depuis la hauteur du pied : sur un escalier, le
        # bassin monte avec le pied le plus bas) ; au repos, genoux fléchis de 20° au-dessus du pied le plus bas
        z_brut = z_haut + np.minimum(plan["pieds"]["g"][:, 2], plan["pieds"]["d"][:, 2])
        for c, y in (("g", m["demi_hanches"]), ("d", -m["demi_hanches"])):
            dx = plan["pieds"][c][:, 0] - (plan["cdm"][:, 0] - cdm0[0])
            dy = plan["pieds"][c][:, 1] - (plan["cdm"][:, 1] - cdm0[1] + y)
            z_brut = np.minimum(z_brut, plan["pieds"][c][:, 2] + hc + np.sqrt(
                np.maximum((PORTEE_JAMBE * 2 * l) ** 2 - dx ** 2 - dy ** 2, (0.5 * l) ** 2)))
        # érosion puis moyenne glissante de même largeur : lisse sans jamais dépasser la hauteur atteignable
        z_bassin = uniform_filter1d(minimum_filter1d(z_brut, 2 * larg + 1, mode="nearest"), 2 * larg + 1, mode="nearest")
        zc_nouveau = float(cdm0[2]) - float(np.mean(z_haut - z_bassin))
        if abs(zc_nouveau - zc) < 1e-3:
            break
        zc = zc_nouveau
    z_appui = np.minimum(plan["pieds"]["g"][:, 2], plan["pieds"]["d"][:, 2])
    res_flexion_deg = math.degrees(2 * math.acos(min(1.0, (float((z_bassin - z_appui).min()) - hc) / (2 * l))))
    N = len(plan["t"])
    # écart bassin − centre de masse, mis à jour sur la posture planifiée
    ecart = np.array([0.0 - cdm0[0], 0.0 - cdm0[1]])
    noms = [f"{n}_{c}" for c in ("g", "d") for n in m["articulations"]]
    qadr = np.array([model.joint(n).qposadr[0] for n in noms])
    dadr = np.array([model.joint(n).dofadr[0] for n in noms])
    acts = [m["actionneurs"].get(n[:-2]) for n in noms]
    acts_b = [m["actionneurs"].get(n[:-2]) for n in noms_bras]
    nl = len(noms)
    echelle = 1.0 if limites_reelles else 20.0
    if not limites_reelles:
        # robot aux actionneurs suffisants : la raideur d'asservissement ne doit pas rester celle d'un actionneur faible
        # (raideur = crête / 3°) ; plancher = couple d'appui d'une jambe fléchie, m g l, sur 3°
        plancher = m["masse_kg"] * G * l / math.radians(3.0)
        g = np.maximum(model.actuator_gainprm[:nl, 0], plancher)       # jambes seulement
        model.actuator_gainprm[:nl, 0] = g
        model.actuator_biasprm[:nl, 1] = -g
        model.actuator_biasprm[:nl, 2] = -0.05 * g
    kp = model.actuator_gainprm[:, 0].copy()
    kv = -model.actuator_biasprm[:, 2].copy()
    # trajectoire articulaire planifiée
    def trajectoire(cible_cdm):
        Q = np.zeros((N, len(noms)))
        B = np.zeros((N, 3))
        e = ecart.copy()
        qk = q.copy()
        for k in range(N):
            cdm = cible_cdm[k]
            bassin = np.array([cdm[0] + e[0], cdm[1] + e[1], z_bassin[k]])
            cib = {c: plan["pieds"][c][k] + np.array([0, 0, hc]) for c in ("g", "d")}
            qk = ik.resoudre(bassin, cib, qk, iterations=3 if k else 40,     # départ : posture convergée
                             tangages={c: plan["tangage_pieds"][c][k] for c in ("g", "d")})
            # recalage continu bassin − centre de masse (constante de temps 0,1 s : pas de saut de consigne)
            e += (dt / 0.1) * (cdm - ik.d.subtree_com[1][:2])
            Q[k], B[k] = qk[qadr], bassin
        return Q, B

    def zmp_multicorps(Q, B):
        """ZMP du mouvement planifié, corps entier (dynamique inverse sans contact) : le modèle du pendule ignore
        l'inertie des jambes, qui compte à grande vitesse."""
        mi = mujoco.MjModel.from_xml_string(m["xml"])
        mi.opt.disableflags |= mujoco.mjtDisableBit.mjDSBL_CONTACT
        di = mujoco.MjData(mi)
        qpos = np.zeros((N, mi.nq))
        qpos[:] = q
        qpos[:, 0:3] = B
        qpos[:, 3:7] = [1, 0, 0, 0]
        qpos[:, qadr] = Q
        vel = np.zeros((N, mi.nv))
        vel[:, 0:3] = _derivee(B, dt)
        vel[:, dadr] = _derivee(Q, dt)
        acc = _derivee(vel, dt)
        z = np.zeros((N, 2))
        for k in range(N):
            di.qpos[:], di.qvel[:], di.qacc[:] = qpos[k], vel[k], acc[k]
            mujoco.mj_inverse(mi, di)
            F, T = di.qfrc_inverse[0:3], di.qfrc_inverse[3:6]
            o = B[k] - np.array([0.0, 0.0, z_appui[k]])      # ZMP sur le plan de la marche qui porte le robot
            fz = max(F[2], 1e-6)
            z[k] = [o[0] - (T[1] + o[2] * F[0]) / fz, o[1] + (T[0] - o[2] * F[1]) / fz]
        return z

    # filtre dynamique (Nishiwaki) : le centre de masse est corrigé par la pré-visée de l'écart de ZMP du corps entier
    cible_cdm = plan["cdm"].copy()
    ecart_zmp_mm = []
    for passe in range(PASSES_FILTRE_DYNAMIQUE + 1):
        Q, B = trajectoire(cible_cdm)
        if passe == PASSES_FILTRE_DYNAMIQUE:
            break
        err = plan["zmp"] - zmp_multicorps(Q, B)
        err[: int(0.2 / dt)] = 0.0                    # bord de la dérivée lissée, robot immobile
        ecart_zmp_mm.append(round(1000 * float(np.abs(err).max()), 1))
        cible_cdm = cible_cdm + np.stack([previsee_zmp(err[:, 0], zc, dt), previsee_zmp(err[:, 1], zc, dt)], axis=1)
    Qd = _derivee(Q, dt)
    Bd = _derivee(B, dt)
    omega0 = math.sqrt(G / zc)
    # simulation
    jambes = {c: (noms.index(f"hanche_roulis_{c}"), noms.index(f"hanche_tangage_{c}")) for c in ("g", "d")}
    chevilles = {c: noms.index(f"cheville_tangage_{c}") for c in ("g", "d")}
    appui = plan["appuis"]
    data.qpos[:] = q
    data.qpos[qadr] = Q[0]
    data.qpos[0:3] = B[0]                             # bassin à sa consigne (palier haut d'une descente compris)
    mujoco.mj_forward(model, data)
    couples = np.zeros((N, len(noms)))
    vitesses = np.zeros((N, len(noms)))
    puissance = np.zeros((N, len(noms)))
    chute_t = None
    hauteur0 = float(data.qpos[2])
    sat = np.zeros(len(noms))
    x_hist = np.zeros(N)
    nb = len(noms_bras)
    q_bras = q[qadr_b].copy()
    couples_b = np.zeros((N, nb))
    vitesses_b = np.zeros((N, nb))
    images: list[np.ndarray] = []
    for k in range(N):
        wj = data.qvel[dadr]
        tmax = _enveloppe_vec(acts, np.degrees(wj), echelle)
        model.actuator_forcerange[:nl, 0] = -tmax
        model.actuator_forcerange[:nl, 1] = tmax
        if nb:
            tb = _enveloppe_vec(acts_b, np.degrees(data.qvel[dadr_b]), echelle)
            model.actuator_forcerange[nl:, 0] = -tb
            model.actuator_forcerange[nl:, 1] = tb
            data.ctrl[nl:] = q_bras + data.qfrc_bias[dadr_b] / kp[nl:]
        # consigne : position planifiée, avance de vitesse et compensation de gravité et de Coriolis
        ff = data.qfrc_bias[dadr]
        qd = Q[k].copy()
        # stabilisateur d'assiette
        ka, kd = GAIN_ASSIETTE, GAIN_ASSIETTE * AMORTISSEMENT_ASSIETTE_S
        qw = data.qpos[3:7]
        roul = math.atan2(2 * (qw[0] * qw[1] + qw[2] * qw[3]), 1 - 2 * (qw[1] ** 2 + qw[2] ** 2))
        tang = math.asin(max(-1.0, min(1.0, 2 * (qw[0] * qw[2] - qw[3] * qw[1]))))
        wx, wy = data.qvel[3], data.qvel[4]
        for c, (jr, jt) in jambes.items():
            if appui[c][k]:
                qd[jr] += ka * roul + kd * wx
                qd[jt] += ka * tang + kd * wy
            else:
                qd[jr] -= roul
                qd[jt] -= tang
        if RETOUR_POINT_DE_CAPTURE and m.get("escalier"):
            # stratégie de cheville : le bassin en avance (ou en retard) sur sa consigne, vitesse comprise (point de
            # capture, ξ = e + ė / ω), est ramené par un couple de cheville qui déplace le ZMP d'une part de ξ sous
            # les pieds d'appui (bornée au tiers de la semelle). Sur un escalier seulement : les marches sont fixes,
            # une dérive de quelques centimètres par pas s'y accumule et pose les pieds au bord des marches ; à plat,
            # la dérive est sans effet et le retour rend la marche des robots lourds moins robuste
            xi = (data.qpos[0] - B[k][0]) + POIDS_VITESSE_CAPTURE * (data.qvel[0] - Bd[k][0]) / omega0
            xi = max(-m["pied"][0] / 3, min(m["pied"][0] / 3, xi))
            portes = [c for c in ("g", "d") if appui[c][k]]
            for c in portes:
                j = chevilles[c]
                qd[j] += GAIN_POINT_DE_CAPTURE * m["masse_kg"] * G * xi / len(portes) / kp[j]
        data.ctrl[:nl] = qd + (kv[:nl] * Qd[k] + ff) / kp[:nl]
        mujoco.mj_step(model, data)
        tau = data.actuator_force[:nl].copy()
        if nb:
            couples_b[k] = data.actuator_force[nl:]
            vitesses_b[k] = data.qvel[dadr_b]
        sat += np.abs(tau) >= tmax - 1e-6
        couples[k], vitesses[k] = tau, data.qvel[dadr]
        x_hist[k] = data.qpos[0]
        if images_par_s and k % max(1, int(round(1.0 / (images_par_s * dt)))) == 0:
            images.append(data.qpos.copy())
        puissance[k] = tau * data.qvel[dadr]
        R = data.xmat[1].reshape(3, 3)
        # chute : bassin descendu sous 70 % de sa hauteur de départ au-dessus du plan d'appui prévu, ou tronc penché
        if data.qpos[2] - z_appui[k] < 0.7 * (hauteur0 - z_appui[0]) or R[2, 2] < math.cos(math.radians(35)):
            chute_t = k * dt
            break
    n = k + 1
    x_final = float(data.qpos[0])
    x_hist = x_hist[:k + 1]
    # régime établi : du 2e pas à l'avant-dernier
    i0 = int((plan["pas"][1][0]) / dt)
    i1 = min(n, int((plan["pas"][-1][0]) / dt))
    reg = slice(i0, max(i0 + 1, i1))
    i_pose = int(0.3 / dt)                 # 0,3 s de pose au sol écartés des crêtes (contact initial)
    res = {"limites_reelles": limites_reelles, "flexion_genou_max_deg": round(res_flexion_deg, 1), "ecart_zmp_multicorps_mm": ecart_zmp_mm, "chute": chute_t is not None, "instant_chute_s": chute_t,
           "duree_simulee_s": round(n * dt, 3), "distance_m": round(x_final, 3),
           "distance_prevue_m": round(plan["distance_prevue_m"], 3), "longueur_pas_m": round(plan["longueur_pas_m"], 3),
           # vitesse en régime établi (du 2e pas à l'avant-dernier), mesurée sur le bassin
           "vitesse_moyenne_m_s": round(float(x_hist[reg.stop - 1] - x_hist[reg.start]) / max((reg.stop - 1 - reg.start) * dt, 1e-9), 3)
           if chute_t is None else None,
           "articulations": {}}
    for j, nom in enumerate(noms):
        cj, wj = couples[reg, j], vitesses[reg, j]
        res["articulations"][nom] = {
            "couple_crete_Nm": round(float(np.abs(couples[i_pose:n, j]).max()) if n > i_pose else 0.0, 2),
            # crête utile : 99,5e centile (les chocs de pose d'un pied rigide sur un sol rigide durent < 1 ms et
            # sont absorbés en réalité par la semelle et l'élasticité de la transmission)
            "couple_crete_utile_Nm": round(float(np.percentile(np.abs(couples[i_pose:n, j]), 99.5)) if n > i_pose else 0.0, 2),
            "couple_efficace_Nm": round(float(np.sqrt(np.mean(cj ** 2))) if len(cj) else 0.0, 2),
            "vitesse_max_deg_s": round(float(np.degrees(np.abs(vitesses[:n, j]).max())), 1),
            "saturation_part": round(float(sat[j] / n), 4)}
    t_marche = plan["pas"][-1][0] + T_pas - plan["pas"][0][0]
    if images_par_s:
        res["_images_qpos"] = np.array(images)
    res["_series"] = {"couples": np.hstack([couples[:n], couples_b[:n]]), "vitesses": np.hstack([vitesses[:n], vitesses_b[:n]]),
                      "puissance": puissance[:n], "regime": reg, "noms": noms + noms_bras}
    if nb:
        res["bras"] = _releve_bras(noms_bras, couples_b[:n], vitesses_b[:n], acts_b, slice(i_pose, n))
    return res


def _releve_bras(noms: list[str], couples: np.ndarray, vitesses: np.ndarray, acts: list[dict], fen: slice) -> dict[str, Any]:
    """Par articulation de bras : crête utile (99,5e centile), couple efficace, vitesse maximale, part du temps en
    saturation, comparés à la fiche de l'actionneur."""
    out = {}
    for j, nom in enumerate(noms):
        a = acts[j]
        c = np.abs(couples[fen, j]) if couples[fen].size else np.zeros(1)
        cr = a["couple_crete_Nm"]
        out[nom] = {"couple_crete_utile_Nm": round(float(np.percentile(c, 99.5)), 2),
                    "couple_efficace_Nm": round(float(np.sqrt(np.mean(c ** 2))), 2),
                    "vitesse_max_deg_s": round(float(np.degrees(np.abs(vitesses[fen, j]).max())) if c.size > 1 else 0.0, 1),
                    "saturation_part": round(float(np.mean(c >= cr - 1e-6)), 4),
                    "couple_crete_actionneur_Nm": round(cr, 1), "couple_continu_actionneur_Nm": round(a["couple_continu_Nm"], 1)}
    return out


def _derivee(X: np.ndarray, dt: float) -> np.ndarray:
    """Dérivée lissée (Savitzky-Golay, fenêtre 31 ms) : la cinématique inverse pas à pas laisse un bruit que la
    différence finie amplifie."""
    from scipy.signal import savgol_filter
    n = min(31, len(X) - (1 - len(X) % 2))
    return savgol_filter(X, n, 3, deriv=1, delta=dt, axis=0) if n > 4 else np.gradient(X, dt, axis=0)


def _enveloppe_vec(acts, omega_deg_s, echelle):
    return np.array([_enveloppe(a, np.array([w]), echelle)[0] for a, w in zip(acts, omega_deg_s)])


# --------------------------------------------------------------------------- bras : prise, levée et portage

HAUTEUR_PLAN_DE_TRAVAIL = 0.53          # plan de travail de cuisine 90 cm pour 1,70 m (NF D 61-001 / stature)
PORTEE_BRAS_UTILE = 0.9                 # part de la longueur du bras utilisée à la prise (marge avant le bras tendu)
MAINTIEN_AVANT_S = 0.5
MAINTIEN_APRES_S = 1.0
MARGE_ZMP_MIN_MM = 20.0                 # ZMP à au moins 2 cm du bord du polygone d'appui


def ik_bras(model, mujoco, cote: str, noms: list[str], cible_epaule: np.ndarray, q0: np.ndarray,
            q_nominal: np.ndarray, iterations: int = 200) -> tuple[np.ndarray, float]:
    """Angles d'un bras qui portent la main (site main_<côté>) à la cible donnée dans le repère de l'épaule (bassin à
    l'origine, droit). Moindres carrés amortis ; la redondance (plus d'axes que 3) ramène vers la posture nominale.
    Rend les angles et l'erreur restante (m)."""
    d = mujoco.MjData(model)
    d.qpos[:] = q0
    d.qpos[0:3] = 0.0
    d.qpos[3:7] = [1, 0, 0, 0]
    adr = [model.joint(f"{n}_{cote}").qposadr[0] for n in noms]
    dof = [model.joint(f"{n}_{cote}").dofadr[0] for n in noms]
    bas = np.array([model.jnt_range[model.joint(f"{n}_{cote}").id][0] for n in noms])
    haut = np.array([model.jnt_range[model.joint(f"{n}_{cote}").id][1] for n in noms])
    sid = model.site(f"main_{cote}").id
    corps = model.jnt_bodyid[model.joint(f"{noms[0]}_{cote}").id]       # le corps qui porte le premier axe
    jp = np.zeros((3, model.nv))
    mujoco.mj_kinematics(model, d)
    epaule = d.xpos[corps].copy()
    cible = epaule + cible_epaule
    err = 1.0
    for _ in range(iterations):
        mujoco.mj_kinematics(model, d)
        mujoco.mj_comPos(model, d)
        e = cible - d.site_xpos[sid]
        err = float(np.linalg.norm(e))
        if err < 1e-5:
            break
        mujoco.mj_jacSite(model, d, jp, None, sid)
        J = jp[:, dof]
        Jp = J.T @ np.linalg.inv(J @ J.T + 1e-4 * np.eye(3))
        q = d.qpos[adr]
        dq = Jp @ e + (np.eye(len(adr)) - Jp @ J) @ (0.2 * (q_nominal - q))
        d.qpos[adr] = np.clip(q + dq, bas, haut)
    return d.qpos[adr].copy(), err


def postures_de_manipulation(m: dict[str, Any], model, mujoco, z_epaule_abs: float) -> dict[str, Any]:
    """Postures de prise (main au plan de travail devant le robot, bras presque tendu) et de portage (main devant, à
    hauteur du coude), pour les deux bras ; et la durée de la levée qui respecte la vitesse articulaire demandée
    (profil à secousse minimale : vitesse de crête = 1,875 × amplitude / durée)."""
    b = m["bras"]
    R = sum(b["longueurs_m"])
    H = m["hauteur_m"]
    noms = b["articulations"]
    q0 = model.qpos0.copy()
    nominal = np.array([0.0] * (1 if b["lacet"] else 0) + [-0.3, -1.2] + [-0.3] * (len(noms) - (3 if b["lacet"] else 2)))
    nominal = nominal[:len(noms)]
    # main au plan de travail ; si le bras n'y descend pas (plus de 80 % de sa portée utile à la verticale), le robot
    # fléchit les genoux de la différence (bornée à un tiers de la jambe) et se relève en levant
    dz_p = min(z_epaule_abs - HAUTEUR_PLAN_DE_TRAVAIL * H, 0.8 * PORTEE_BRAS_UTILE * R)
    flexion = min(max(z_epaule_abs - HAUTEUR_PLAN_DE_TRAVAIL * H - dz_p, 0.0), 2 * m["l"] / 3)
    dx_p = math.sqrt(max((PORTEE_BRAS_UTILE * R) ** 2 - dz_p ** 2, 0.0))
    cibles = {"prise": np.array([dx_p, 0.0, -dz_p]), "portage": np.array([0.5 * R, 0.0, -0.35 * R])}
    out: dict[str, Any] = {"cibles_epaule_m": {k: [round(float(x), 3) for x in v] for k, v in cibles.items()},
                           "hauteur_prise_m": round(z_epaule_abs - dz_p - flexion, 3), "flexion_m": flexion}
    for nom, c in cibles.items():
        qs, errs = {}, []
        for cote in ("g", "d"):
            q, e = ik_bras(model, mujoco, cote, noms, c, q0, nominal)
            qs[cote] = q
            errs.append(e)
        out[nom] = qs
        out[f"erreur_{nom}_mm"] = round(1000 * max(errs), 1)
    amp = max(float(np.abs(out["portage"][c] - out["prise"][c]).max()) for c in ("g", "d"))
    out["duree_levee_s"] = round(max(0.3, 1.875 * amp / math.radians(b["vitesse_deg_s"])), 3)
    return out


def simuler_manipulation(m: dict[str, Any], *, limites_reelles: bool = True,
                         images_par_s: float | None = None) -> dict[str, Any]:
    """Prise d'une charge sur un plan de travail et levée jusqu'à la posture de portage, debout, pieds à plat : bras
    asservis sur une trajectoire à secousse minimale (vitesse articulaire demandée), le bassin recule ou avance pour que
    le centre de masse du corps entier (charge comprise) reste au-dessus du milieu des pieds ; ZMP corps entier
    (dynamique inverse) comparé au polygone d'appui ; simulation MuJoCo avec les couples bornés par l'enveloppe des
    actionneurs : chute, couples des bras et des jambes, écart de la main à sa trajectoire."""
    import mujoco
    model = mujoco.MjModel.from_xml_string(m["xml"])
    data = mujoco.MjData(model)
    ik = CinematiqueInverse(model, mujoco)
    l, hc = m["l"], m["h_cheville"]
    pied_l, pied_w = m["pied"]
    dt = PAS_SIMULATION_S
    b = m["bras"]
    noms = [f"{n}_{c}" for c in ("g", "d") for n in m["articulations"]]
    noms_b = [f"{n}_{c}" for c in ("g", "d") for n in b["articulations"]]
    qadr = np.array([model.joint(n).qposadr[0] for n in noms])
    dadr = np.array([model.joint(n).dofadr[0] for n in noms])
    qadr_b = np.array([model.joint(n).qposadr[0] for n in noms_b])
    dadr_b = np.array([model.joint(n).dofadr[0] for n in noms_b])
    nl = len(noms)
    cibles0 = {"g": np.array([0, m["demi_hanches"], hc]), "d": np.array([0, -m["demi_hanches"], hc])}
    theta = math.radians(FLEXION_GENOU_REPOS_DEG)
    q0 = model.qpos0.copy()
    for c in ("g", "d"):
        q0[model.joint(f"hanche_tangage_{c}").qposadr[0]] = -theta / 2
        q0[model.joint(f"genou_{c}").qposadr[0]] = theta
        q0[model.joint(f"cheville_tangage_{c}").qposadr[0]] = -theta / 2
    z_b = 2 * l * math.cos(theta / 2) + hc
    poses = postures_de_manipulation(m, model, mujoco, z_b + b["epaule"][0])
    A0 = np.concatenate([poses["prise"]["g"], poses["prise"]["d"]])
    A1 = np.concatenate([poses["portage"]["g"], poses["portage"]["d"]])
    T = poses["duree_levee_s"]
    n0, n1, n2 = int(MAINTIEN_AVANT_S / dt), int(T / dt), int(MAINTIEN_APRES_S / dt)
    N = n0 + n1 + n2
    s_ = np.concatenate([np.zeros(n0), np.linspace(0, 1, n1), np.ones(n2)])
    s_ = 10 * s_ ** 3 - 15 * s_ ** 4 + 6 * s_ ** 5
    A = A0 + s_[:, None] * (A1 - A0)
    # milieu du polygone d'appui (semelles de x = −0,25 à +0,75 longueur de pied autour de la cheville)
    centre = np.array([0.25 * pied_l, 0.0])
    Q = np.zeros((N, nl))
    B = np.zeros((N, 3))
    mains_prevues = np.zeros((N, 2, 3))
    bassin = np.array([0.0, 0.0, z_b])
    z_bassin = z_b - poses["flexion_m"] * (1.0 - s_)
    qk = q0.copy()
    sid = [model.site(f"main_{c}").id for c in ("g", "d")]
    for k in range(N):
        qk[qadr_b] = A[k]
        bassin[2] = z_bassin[k]
        for _ in range(3 if k else 12):
            qk = ik.resoudre(bassin, cibles0, qk, iterations=3)
            bassin[:2] += centre - ik.d.subtree_com[1][:2]
        Q[k], B[k] = qk[qadr], bassin
        mains_prevues[k] = [ik.d.site_xpos[i] for i in sid]
    Qd, Ad, Bd = _derivee(Q, dt), _derivee(A, dt), _derivee(B, dt)
    # ZMP corps entier du mouvement prévu (dynamique inverse sans contact)
    mi = mujoco.MjModel.from_xml_string(m["xml"])
    mi.opt.disableflags |= mujoco.mjtDisableBit.mjDSBL_CONTACT
    di = mujoco.MjData(mi)
    zmp = np.zeros((N, 2))
    vel = np.zeros(model.nv)
    acc_Q, acc_A, acc_B = _derivee(Qd, dt), _derivee(Ad, dt), _derivee(Bd, dt)
    for k in range(N):
        di.qpos[:] = qk
        di.qpos[0:3], di.qpos[3:7] = B[k], [1, 0, 0, 0]
        di.qpos[qadr], di.qpos[qadr_b] = Q[k], A[k]
        vel[:] = 0.0
        vel[0:3], vel[dadr], vel[dadr_b] = Bd[k], Qd[k], Ad[k]
        di.qvel[:] = vel
        vel[:] = 0.0
        vel[0:3], vel[dadr], vel[dadr_b] = acc_B[k], acc_Q[k], acc_A[k]
        di.qacc[:] = vel
        mujoco.mj_inverse(mi, di)
        F, Tq = di.qfrc_inverse[0:3], di.qfrc_inverse[3:6]
        o = B[k]
        fz = max(F[2], 1e-6)
        zmp[k] = [o[0] - (Tq[1] + o[2] * F[0]) / fz, o[1] + (Tq[0] - o[2] * F[1]) / fz]
    xmin, xmax = -0.25 * pied_l, 0.75 * pied_l
    ymax = m["demi_hanches"] + pied_w / 2
    marge = np.minimum.reduce([zmp[:, 0] - xmin, xmax - zmp[:, 0], ymax - np.abs(zmp[:, 1])])
    # simulation
    acts = [m["actionneurs"][n[:-2]] for n in noms]
    acts_b = [m["actionneurs"][n[:-2]] for n in noms_b]
    echelle = 1.0 if limites_reelles else 20.0
    kp = model.actuator_gainprm[:, 0].copy()
    kv = -model.actuator_biasprm[:, 2].copy()
    data.qpos[:] = qk
    data.qpos[0:3], data.qpos[3:7] = B[0], [1, 0, 0, 0]
    data.qpos[qadr], data.qpos[qadr_b] = Q[0], A[0]
    mujoco.mj_forward(model, data)
    # pose au sol : le robot est placé pieds au contact (hauteur de la semelle) avant de commencer
    jambes = {c: (noms.index(f"hanche_roulis_{c}"), noms.index(f"hanche_tangage_{c}")) for c in ("g", "d")}
    hauteur0 = float(data.qpos[2])
    cl = np.zeros((N, nl))
    cb = np.zeros((N, len(noms_b)))
    vb = np.zeros((N, len(noms_b)))
    err_main = np.zeros(N)
    chute_t = None
    images: list[np.ndarray] = []
    for k in range(N):
        tl = _enveloppe_vec(acts, np.degrees(data.qvel[dadr]), echelle)
        tb = _enveloppe_vec(acts_b, np.degrees(data.qvel[dadr_b]), echelle)
        model.actuator_forcerange[:, 0] = -np.concatenate([tl, tb])
        model.actuator_forcerange[:, 1] = np.concatenate([tl, tb])
        qd = Q[k].copy()
        qw = data.qpos[3:7]
        roul = math.atan2(2 * (qw[0] * qw[1] + qw[2] * qw[3]), 1 - 2 * (qw[1] ** 2 + qw[2] ** 2))
        tang = math.asin(max(-1.0, min(1.0, 2 * (qw[0] * qw[2] - qw[3] * qw[1]))))
        ka, kd = GAIN_ASSIETTE, GAIN_ASSIETTE * AMORTISSEMENT_ASSIETTE_S
        for c, (jr, jt) in jambes.items():
            qd[jr] += ka * roul + kd * data.qvel[3]
            qd[jt] += ka * tang + kd * data.qvel[4]
        data.ctrl[:nl] = qd + (kv[:nl] * Qd[k] + data.qfrc_bias[dadr]) / kp[:nl]
        data.ctrl[nl:] = A[k] + (kv[nl:] * Ad[k] + data.qfrc_bias[dadr_b]) / kp[nl:]
        mujoco.mj_step(model, data)
        cl[k] = data.actuator_force[:nl]
        cb[k], vb[k] = data.actuator_force[nl:], data.qvel[dadr_b]
        # écart de la main à sa trajectoire, dans le repère du bassin (le bassin lui-même suit sa consigne)
        dp = (data.qpos[0:3] - B[k])
        err_main[k] = max(float(np.linalg.norm((data.site_xpos[i] - dp) - mains_prevues[k][j])) for j, i in enumerate(sid))
        if images_par_s and k % max(1, int(round(1.0 / (images_par_s * dt)))) == 0:
            images.append(data.qpos.copy())
        R = data.xmat[1].reshape(3, 3)
        if data.qpos[2] < 0.7 * hauteur0 or R[2, 2] < math.cos(math.radians(35)):
            chute_t = k * dt
            break
    n = k + 1
    fen = slice(int(0.3 / dt), n)
    bras = _releve_bras(noms_b, cb[:n], vb[:n], acts_b, fen)
    jamb = _releve_bras(noms, cl[:n], np.zeros((n, nl)), acts, fen)
    res = {"limites_reelles": limites_reelles, "chute": chute_t is not None, "instant_chute_s": chute_t,
           "charge_par_main_kg": b["charge_kg"], "hauteur_prise_m": poses["hauteur_prise_m"],
           "cibles_main_epaule_m": poses["cibles_epaule_m"], "duree_levee_s": T,
           "erreur_posture_mm": max(poses["erreur_prise_mm"], poses["erreur_portage_mm"]),
           "marge_zmp_min_mm": round(1000 * float(marge.min()), 1),
           "recul_bassin_mm": round(1000 * float(B[:, 0].min()), 1),
           "ecart_main_max_mm": round(1000 * float(err_main[int(0.3 / dt):n].max()) if n > int(0.3 / dt) else 0.0, 1),
           "bras": bras, "jambes": {k: {c: v[c] for c in ("couple_crete_utile_Nm", "saturation_part",
                                                           "couple_crete_actionneur_Nm")} for k, v in jamb.items()},
           "posture_portage": {f"{n}_{c}": float(a) for c in ("g", "d") for n, a in zip(b["articulations"], poses["portage"][c])}}
    if images_par_s:
        res["_images_qpos"] = np.array(images)
    return res


def manipuler(dossier: dict[str, Any], m_nu: dict[str, Any], v: float, T_pas: float, puissance_autres_W: float,
              energie_Wh: float | None) -> dict[str, Any] | None:
    """Manipulation avec les bras de la conception : prise et levée de la charge utile (charge_kg par main), puis
    marche en la portant à la vitesse demandée (ou la plus haute tenue). Écarts : chute, saturation d'un axe de bras
    plus de 2 % du temps, échauffement d'un axe au maintien en portage, ZMP à moins de 2 cm du bord des pieds, marche
    chargée qui tombe ; avec le remède chiffré (actionneur, contrepoids, vitesse)."""
    b = bras_du_dossier(dossier)
    if b is None or not b["charge_kg"]:
        return None
    ss = next(s for s in dossier["sous_systemes"] if s.get("fonction") == "locomotion_pattes")
    b["charge_portee_kg"] = b["charge_kg"]
    m = modele_bipede(ss, dossier["masse_totale_g"], m_nu["hauteur_m"], bras=b)
    m["hauteur_m"] = m_nu["hauteur_m"]
    m["masse_kg"] = m["masse_robot_kg"] + 2 * b["charge_kg"]
    lev = simuler_manipulation(m)
    ecarts, remedes, avertissements = [], [], []
    if lev["chute"]:
        ecarts.append(f"le robot tombe à {lev['instant_chute_s']:.1f} s en levant {2 * b['charge_kg']:g} kg")
    for nom, a in lev["bras"].items():
        if nom.endswith("_g") and a["saturation_part"] > 0.02:
            ecarts.append(f"{nom[:-2]} sature {100 * a['saturation_part']:.0f} % du temps à la levée")
            remedes.append(f"{nom[:-2]} : actionneur d'au moins {a['couple_crete_utile_Nm'] * MARGE_COUPLE:.0f} N·m de crête")
    if lev["marge_zmp_min_mm"] < MARGE_ZMP_MIN_MM:
        ecarts.append(f"ZMP à {lev['marge_zmp_min_mm']:.0f} mm du bord des pieds pendant la levée "
                      f"(au moins {MARGE_ZMP_MIN_MM:.0f} mm)")
        remedes.append("pieds plus longs, levée plus lente ou charge tenue plus près du corps")
    # portage en marchant : bras en posture de portage, charge dans les mains
    m["posture_bras"] = lev["posture_portage"]
    marche = simuler_marche(m, v, T_pas, limites_reelles=True)
    v_tenue = v
    if marche["chute"]:
        bas, haut, ok_r = 0.0, v, None
        for _ in range(ITERATIONS_RECHERCHE_VITESSE):
            essai = 0.5 * (bas + haut)
            r = simuler_marche(m, essai, T_pas, limites_reelles=True)
            if r["chute"]:
                haut = essai
            else:
                bas, ok_r = essai, r
        v_tenue = bas if ok_r is not None else 0.0
        # porter plus lentement qu'on ne marche à vide est admis (avertissement) ; ne pas pouvoir marcher chargé, non
        (ecarts if v_tenue <= 0 else avertissements).append(f"en portant {2 * b['charge_kg']:g} kg le bipède tombe à {marche['instant_chute_s']:.1f} s à "
                      f"{v:g} m/s ; vitesse tenue chargé : {v_tenue:.2f} m/s")
        (remedes if v_tenue <= 0 else avertissements).append(
            f"limite la vitesse en portant à {v_tenue:.2f} m/s, ou actionneurs de jambes plus forts")
        marche = ok_r if ok_r is not None else marche
    bilan = None
    if not marche["chute"]:
        bilan = thermique_et_energie(m, marche, v_tenue, puissance_autres_W, energie_Wh)
        bilan["vitesse_m_s"] = round(v_tenue, 3)
        for nom, t in bilan["thermique"].items():
            if not t["ok"] and nom.endswith("_g"):
                ecarts.append(f"{nom[:-2]} chauffe en portant : couple efficace {t['couple_efficace_Nm']:.1f} N·m pour "
                              f"{t['couple_continu_Nm']:.1f} continus")
                remedes.append(f"{nom[:-2]} : actionneur d'au moins {t['couple_efficace_Nm'] * 1.1:.0f} N·m continus")
    marche.pop("_series", None)
    return {"methode": "MuJoCo : prise au plan de travail, levée à secousse minimale à la vitesse articulaire "
                       "demandée, centre de masse recalé au-dessus des pieds, couples bornés par l'enveloppe des "
                       "actionneurs ; puis marche en portant",
            "charge_totale_kg": 2 * b["charge_kg"], "levee": lev, "vitesse_portage_m_s": round(v_tenue, 3),
            "marche_chargee": {k: marche.get(k) for k in ("chute", "instant_chute_s", "vitesse_moyenne_m_s",
                                                           "distance_m", "articulations", "bras")},
            "bilan_portage": bilan, "ok": not ecarts, "ecarts": ecarts, "remedes": remedes,
            "avertissements": avertissements}


# --------------------------------------------------------------------------- thermique et énergie

def thermique_et_energie(m: dict[str, Any], sim: dict[str, Any], v: float, puissance_autres_W: float = 0.0,
                         energie_batterie_Wh: float | None = None) -> dict[str, Any]:
    """Échauffement en régime établi et puissance électrique de la marche simulée.

    Pertes cuivre, à partir des fiches : couple côté moteur τm = τ / (N_interne η_interne N_externe η_externe), pertes
    (τm / Km)², Km = Kt / √R la constante moteur publiée (N·m/√W). Réducteur : la puissance qui le traverse perd
    (1 − η) (planétaire 0,95 par étage, un étage jusqu'à 10:1, deux au-delà ; étage externe selon le catalogue).
    Sans Km publié : résistance équivalente tirée du rendement nominal (toutes les pertes comptées en cuivre, majorant).
    Puissance absorbée : Σ max(τ ω, 0) + pertes + veille ; la puissance négative (freinage) n'est pas récupérée."""
    s = sim["_series"]
    reg = s["regime"]
    noms = s["noms"]
    therm, p_j, p_meca, p_red = {}, 0.0, 0.0, 0.0
    sources_pertes = set()
    for j, nom in enumerate(noms):
        a = m["actionneurs"][nom[:-2]]
        tau, w = s["couples"][reg, j], s["vitesses"][reg, j]
        km = a.get("km_Nm_racine_W") if PERTES_PAR_KM else None
        if km and a.get("rapport_interne"):
            n_int = float(a["rapport_interne"])
            eta_int = RENDEMENT_ETAGE_PLANETAIRE ** (1 if n_int <= 10 else 2)
            eta_ext = float(a.get("rendement_externe") or 1.0)
            tau_m = tau / (n_int * eta_int * float(a.get("rapport_externe") or 1.0) * eta_ext)
            pj = float(np.mean((tau_m / km) ** 2))
            p_red += float(np.mean(np.abs(tau * w))) * (1.0 - eta_int * eta_ext)
            sources_pertes.add("constante moteur publiée")
        else:
            kt = a["couple_continu_Nm"] / max(a["courant_nominal_A"], 1e-9)
            p_nom = a["couple_continu_Nm"] * math.radians(a["vitesse_nominale_deg_s"])
            r_eq = p_nom * (1 / RENDEMENT_ACTIONNEUR_NOMINAL - 1) / max(a["courant_nominal_A"], 1e-9) ** 2
            pj = float(np.mean(r_eq * (tau / kt) ** 2))
            sources_pertes.add("rendement nominal (majorant)")
        pm = float(np.mean(np.clip(tau * w, 0, None)))
        p_j += pj
        p_meca += pm
        t_eff = float(np.sqrt(np.mean(tau ** 2)))
        therm[nom] = {"couple_efficace_Nm": round(t_eff, 2), "couple_continu_Nm": a["couple_continu_Nm"],
                      "echauffement_relatif": round((t_eff / a["couple_continu_Nm"]) ** 2, 3),
                      "ok": t_eff <= a["couple_continu_Nm"]}
    p_veille = VEILLE_ACTIONNEUR_W * len(noms)
    p_tot = p_meca + p_j + p_red + p_veille + puissance_autres_W
    M = m["masse_kg"]
    out = {"thermique": therm, "puissance_mecanique_W": round(p_meca, 1), "pertes_joule_W": round(p_j, 1),
           "pertes_reducteurs_W": round(p_red, 1), "origine_pertes": sorted(sources_pertes),
           "veille_W": p_veille, "autres_W": round(puissance_autres_W, 1), "puissance_totale_W": round(p_tot, 1),
           "cout_de_transport": round((p_meca + p_j + p_red + p_veille) / (M * G * max(v, 1e-9)), 3),
           "cout_de_transport_actionneurs": round((p_meca + p_j + p_red) / (M * G * max(v, 1e-9)), 3)}
    if energie_batterie_Wh:
        out["autonomie_marche_min"] = round(60.0 * 0.8 * energie_batterie_Wh / max(p_tot, 1e-9), 1)
    return out


# --------------------------------------------------------------------------- validation d'un projet

def _energie_batterie_wh(c: dict[str, Any]) -> float | None:
    """Énergie nominale (Wh) d'une batterie LiPo : champs de la fiche, sinon sa désignation (« 8S 22000 mAh »)."""
    import re
    if c.get("energie_Wh"):
        return float(c["energie_Wh"])
    s, mah = c.get("cellules"), c.get("capacite_mAh")
    if not (s and mah):
        t = str(c.get("ref") or "")
        a, b = re.search(r"(\d+)\s*S\b", t), re.search(r"(\d+)\s*mAh", t)
        if not (a and b):
            return None
        s, mah = int(a.group(1)), int(b.group(1))
    return 3.7 * float(s) * float(mah) / 1000.0 * float(c.get("quantite") or 1)


def monter_escalier(m: dict[str, Any], hauteur: float = HAUTEUR_MARCHE_M, giron: float = GIRON_M,
                    n_pas: int = 6) -> dict[str, Any]:
    return franchir_escalier(m, hauteur, giron, n_pas, "montee")


def descendre_escalier(m: dict[str, Any], hauteur: float = HAUTEUR_MARCHE_M, giron: float = GIRON_M,
                       n_pas: int = 6) -> dict[str, Any]:
    """Descente marche après marche depuis un palier : le pied avance au-dessus de sa marche au-delà du nez, puis
    descend se poser à plat sur la suivante ; la jambe d'appui fléchie retient le corps (travail excentrique du genou)."""
    return franchir_escalier(m, hauteur, giron, n_pas, "descente")


def franchir_escalier(m: dict[str, Any], hauteur: float, giron: float, n_pas: int, sens: str) -> dict[str, Any]:
    """Montée d'un escalier normal (17 × 29 cm) avec les actionneurs choisis : marche après marche, pied posé à plat,
    levé au-dessus du nez de marche avant d'avancer, bassin qui monte avec le pied d'appui. Rend la chute éventuelle,
    les couples de crête utiles comparés à la crête des actionneurs et la part du temps en saturation."""
    try:
        me = avec_escalier(m, hauteur, giron, n_marches=n_pas + 2, sens=sens)
    except ValueError as exc:
        return {"ok": False, "raison": str(exc), "hauteur_marche_m": hauteur, "giron_m": giron,
                "remedes": [f"pied d'au plus {(giron - 0.02) * 1000:.0f} mm de long"]}
    T = DUREE_PAS_ESCALIER_S
    r = simuler_marche(me, giron / T, T, n_pas=n_pas, limites_reelles=True)
    r.pop("_series", None)
    z_fin = float(hauteur_sol(me, r["distance_m"]))
    franchies = z_fin if sens == "montee" else me["escalier"]["n_marches"] * hauteur - z_fin
    marches = int(round(franchies / hauteur)) if not r["chute"] else None
    couples = {}
    for nom, a in r["articulations"].items():
        if nom.endswith("_g"):
            cr = m["actionneurs"][nom[:-2]]["couple_crete_Nm"]
            couples[nom[:-2]] = {"crete_utile_Nm": a["couple_crete_utile_Nm"], "crete_actionneur_Nm": round(cr, 1),
                                 "part_saturee": a["saturation_part"]}
    sature = {k: v for k, v in couples.items() if v["part_saturee"] > 0.02}
    ok = not r["chute"]
    raison = (f"chute à {r['instant_chute_s']:.1f} s" if r["chute"] else
              f"{len(sature)} articulation(s) saturée(s) plus de 2 % du temps" if sature else "")
    remedes = [f"{k} : actionneur d'au moins {v['crete_utile_Nm'] * 1.2:.0f} N·m de crête" for k, v in sature.items()]
    return {"ok": ok, "raison": raison, "sens": sens, "hauteur_marche_m": hauteur, "giron_m": giron, "duree_pas_s": T,
            "marches_franchies": marches, **({"marches_montees": marches} if sens == "montee" else {}), "chute": r["chute"], "flexion_genou_max_deg": r["flexion_genou_max_deg"],
            "couples": couples, "saturees": sorted(sature), "remedes": remedes}


def valider_bipede(dossier: dict[str, Any]) -> dict[str, Any] | None:
    """Validation dynamique du sous-système de marche bipède d'un dossier de engineering_conception. None si le projet
    n'a pas de bipède ou si MuJoCo manque."""
    try:
        import mujoco  # noqa: F401
    except Exception:  # noqa: BLE001
        return None
    ss = next((s for s in dossier.get("sous_systemes", []) if s.get("fonction") == "locomotion_pattes"
               and s.get("segments", {}).get("pied_mm")), None)
    if ss is None or ss.get("nombre_actionneurs", 0) != 12:
        return None
    cdc = dossier.get("cahier_des_charges", {})
    par = next((f.get("parametres", {}) for f in cdc.get("fonctions", []) if f.get("id") == ss["id"]), {})
    H = float(par.get("hauteur_mm") or 1000.0) / 1000.0
    v = float(ss.get("vitesse_m_s") or 0.5)
    calc = {c["grandeur"]: c["valeur"] for c in ss.get("calculs", []) if isinstance(c, dict) and "grandeur" in c}
    T_cycle = float(calc.get("période du cycle") or 1.0)
    T_pas = T_cycle / 2
    bras = bras_du_dossier(dossier)
    m = modele_bipede(ss, dossier["masse_totale_g"], H, bras=bras)
    if bras is not None:            # bras simulés le long du corps : leur maintien est compté par la simulation
        m["posture_bras"] = {}
    autres = 0.0
    energie = None
    for s in dossier.get("sous_systemes", []):
        if s is ss:
            continue
        for c in ([] if bras is not None and s.get("id") == bras["id"] else s.get("consommateurs", [])):
            autres += float(c.get("puissance_moyenne_W") or 0.0) * float(c.get("quantite") or 1)
        for c in s.get("composants", []):
            if c.get("categorie") == "batterie_lipo":
                energie = _energie_batterie_wh(c) or energie
    reel = simuler_marche(m, v, T_pas, limites_reelles=True)
    ideal, v_validee, marche_validee = None, v, reel
    ecarts, remedes = [], []
    if reel["chute"]:
        ideal = simuler_marche(m, v, T_pas, limites_reelles=False)
        # vitesse la plus haute que le robot tient avec SES actionneurs (même cadence, pas plus courts) : dichotomie
        bas, haut, marche_validee = 0.0, v, None
        for _ in range(ITERATIONS_RECHERCHE_VITESSE):
            essai = 0.5 * (bas + haut)
            r = simuler_marche(m, essai, T_pas, limites_reelles=True)
            if r["chute"]:
                haut = essai
            else:
                bas, marche_validee = essai, r
        v_validee = bas if marche_validee is not None else 0.0
        if not ideal["chute"]:
            # la commande sait marcher à cette vitesse : ce sont les actionneurs qui manquent
            trop = [(k, a) for k, a in ideal["articulations"].items() if k.endswith("_g")
                    and max(a["couple_crete_utile_Nm"], ideal["articulations"][k[:-2] + "_d"]["couple_crete_utile_Nm"])
                    > m["actionneurs"][k[:-2]]["couple_crete_Nm"]]
            besoin = {k[:-2]: max(a["couple_crete_utile_Nm"], ideal["articulations"][k[:-2] + "_d"]["couple_crete_utile_Nm"])
                      for k, a in trop}
            if not besoin:       # aucune crête dépassée : c'est la vitesse (enveloppe couple-vitesse) qui manque
                besoin = {k[:-2]: a["couple_crete_utile_Nm"] for k, a in sorted(
                    ideal["articulations"].items(), key=lambda x: -x[1]["vitesse_max_deg_s"])[:2]}
            ecarts.append(f"le bipède tombe à {reel['instant_chute_s']:.1f} s à {v:g} m/s avec ses actionneurs (il marche "
                          f"avec des actionneurs sans limite) ; demandes : " + ", ".join(
                              f"{k} {b:.0f} N·m pour {m['actionneurs'][k]['couple_crete_Nm']:.0f} disponibles"
                              for k, b in besoin.items())
                          + f" ; vitesse tenue avec les actionneurs choisis : {v_validee:.2f} m/s")
            remedes.append("choisis pour " + ", ".join(f"{k} un actionneur d'au moins {MARGE_COUPLE * b:.0f} N·m de crête"
                                                       for k, b in besoin.items())
                           + f", ou limite la vitesse de marche à {v_validee:.2f} m/s")
        else:
            ecarts.append(f"le bipède tombe à {reel['instant_chute_s']:.1f} s à {v:g} m/s même avec des actionneurs sans "
                          f"limite (pas de {reel['longueur_pas_m'] * 100:.0f} cm toutes les {T_pas:.2f} s) ; vitesse tenue "
                          f"avec les actionneurs choisis : {v_validee:.2f} m/s")
            remedes.append(f"limite la vitesse de marche à {v_validee:.2f} m/s, ou allonge les jambes / la durée du pas")
    # bilan thermique et énergétique à la vitesse demandée si une marche l'a tenue (couples réellement demandés),
    # sinon à la vitesse tenue
    base = reel if not reel["chute"] else (ideal if ideal is not None and not ideal["chute"] else marche_validee)
    v_bilan = v if base is reel or base is ideal else v_validee
    bilan = thermique_et_energie(m, base, v_bilan, autres, energie) if base is not None else None
    if bilan is not None:
        bilan["vitesse_m_s"] = round(v_bilan, 3)
        for nom, t in bilan["thermique"].items():
            if not t["ok"] and nom.endswith("_g"):
                ecarts.append(f"{nom[:-2]} chauffe à {v_bilan:.2f} m/s : couple efficace {t['couple_efficace_Nm']:.1f} N·m "
                              f"pour {t['couple_continu_Nm']:.1f} N·m continus (échauffement × {t['echauffement_relatif']:.2f})")
                remedes.append(f"{nom[:-2]} : actionneur d'au moins {t['couple_efficace_Nm'] * 1.1:.0f} N·m continus")
        duree = float(cdc.get("autonomie_min") or 0.0)
        if duree and bilan.get("autonomie_marche_min") is not None and bilan["autonomie_marche_min"] < duree:
            besoin_wh = bilan["puissance_totale_W"] * duree / 60.0 / 0.8
            ecarts.append(f"autonomie en marche continue {bilan['autonomie_marche_min']:.0f} min pour {duree:.0f} "
                          f"demandées ({bilan['puissance_totale_W']:.0f} W mesurés en simulation)")
            remedes.append(f"batterie d'au moins {besoin_wh:.0f} Wh")
    # escalier : hauteur de marche du cahier (sinon 17 cm), giron de Blondel 2h + g = 63 cm, au moins 28 cm (logement)
    h_m = float(par.get("hauteur_marche_mm") or HAUTEUR_MARCHE_M * 1000) / 1000.0
    g_m = GIRON_M if not par.get("hauteur_marche_mm") else min(0.32, max(0.28, 0.63 - 2 * h_m))
    escalier = monter_escalier(m, h_m, g_m)
    descente = descendre_escalier(m, h_m, g_m)
    import json as _json
    if "escalier" in _json.dumps(cdc, ensure_ascii=False).lower() or par.get("hauteur_marche_mm"):
        for e, verbe in ((escalier, "monte"), (descente, "descend")):
            if not e["ok"]:
                ecarts.append(f"le bipède ne {verbe} pas l'escalier demandé : {e['raison']}")
                remedes.extend(e.get("remedes", []))
    manip = manipuler(dossier, m, v, T_pas, autres, energie) if bras is not None else None
    if manip is not None:
        ecarts.extend(f"manipulation : {e}" for e in manip["ecarts"])
        remedes.extend(manip["remedes"])
    for r in (reel, ideal, marche_validee):
        if r is not None:
            r.pop("_series", None)
    return {"escalier": escalier, "descente_escalier": descente, "manipulation": manip,
            "methode": "MuJoCo, pré-visée du ZMP, cinématique inverse, couples bornés par l'enveloppe des actionneurs",
            "vitesse_m_s": v, "duree_pas_s": round(T_pas, 3), "vitesse_validee_m_s": round(v_validee, 3),
            "marche_reelle": reel, "marche_ideale": ideal,
            "marche_validee": marche_validee if marche_validee is not reel else None, "bilan": bilan,
            "actionneurs": {k: {"ref": a["ref"], "tension_nominale_V": a.get("tension_nominale_V")} for k, a in m["actionneurs"].items()},
            "ok": not ecarts, "ecarts": ecarts, "remedes": remedes}


def appliquer_au_dossier(dossier: dict[str, Any]) -> dict[str, Any] | None:
    """Ajoute la validation dynamique au dossier de conception (en place) : section « dynamique », vérifications
    chiffrées (marche sans chute à la vitesse demandée, échauffement de chaque articulation, autonomie simulée), écarts
    et remèdes ; le verdict « conforme » en tient compte. Rien si le projet n'a pas de bipède ou si MuJoCo manque, ou
    si AURORA_SANS_DYNAMIQUE est posé (bancs rapides)."""
    import os
    if os.environ.get("AURORA_SANS_DYNAMIQUE"):
        return None
    r = valider_bipede(dossier)
    if r is None:
        return None
    ss = next(s for s in dossier["sous_systemes"] if s.get("fonction") == "locomotion_pattes")
    v = [{**_verif("marche simulée sans chute à la vitesse demandée (m/s)", r["vitesse_validee_m_s"], r["vitesse_m_s"]),
          "sous_systeme": ss["id"]}]
    b = r.get("bilan") or {}
    for nom, t in (b.get("thermique") or {}).items():
        if nom.endswith("_g"):
            v.append({**_verif(f"{nom[:-2]} : couple efficace en marche ≤ couple continu (N·m)", t["couple_efficace_Nm"],
                               t["couple_continu_Nm"], "<="), "sous_systeme": ss["id"]})
    duree = float(dossier.get("cahier_des_charges", {}).get("autonomie_min") or 0.0)
    if duree and b.get("autonomie_marche_min") is not None:
        v.append({**_verif("autonomie en marche simulée ≥ demandée (min)", b["autonomie_marche_min"], duree),
                  "sous_systeme": ss["id"]})
    mp = r.get("manipulation")
    if mp:
        bid = (bras_du_dossier(dossier) or {}).get("id", ss["id"])
        lev = mp["levee"]
        v.append({**_verif(f"levée de {mp['charge_totale_kg']:g} kg sans chute (1 = oui)", 0.0 if lev["chute"] else 1.0, 1.0),
                  "sous_systeme": bid})
        v.append({**_verif("ZMP à la levée : distance au bord des pieds (mm)", lev["marge_zmp_min_mm"], MARGE_ZMP_MIN_MM),
                  "sous_systeme": bid})
        bp = mp.get("bilan_portage") or {}
        for nom, t in (bp.get("thermique") or {}).items():
            if nom.startswith("bras") and nom.endswith("_g"):
                v.append({**_verif(f"{nom[:-2]} : couple efficace en portant ≤ couple continu (N·m)",
                                   t["couple_efficace_Nm"], t["couple_continu_Nm"], "<="), "sous_systeme": bid})
    dossier["dynamique"] = r
    dossier["verifications"] = list(dossier.get("verifications") or []) + v
    dossier["ecarts"] = list(dossier.get("ecarts") or []) + [f"dynamique : {e}" for e in r["ecarts"]]
    dossier["remedes"] = list(dossier.get("remedes") or []) + r["remedes"]
    dossier["conforme"] = bool(dossier.get("conforme")) and r["ok"] and all(x["ok"] for x in v)
    return r


def _verif(critere: str, valeur: float, seuil: float, sens: str = ">=") -> dict[str, Any]:
    from application.engineering_dimensionnement import verif
    return verif(critere, valeur, seuil, sens)


def ecrire_modele(dossier: dict[str, Any], sortie) -> dict[str, str]:
    """Écrit le modèle MuJoCo du bipède (bipede.xml, ouvrable dans le visualiseur MuJoCo) et le relevé de la marche."""
    import json
    import os
    from pathlib import Path
    ss = next((s for s in dossier.get("sous_systemes", []) if s.get("fonction") == "locomotion_pattes"
               and s.get("segments", {}).get("pied_mm")), None)
    if ss is None or not dossier.get("dynamique"):
        return {}
    cdc = dossier.get("cahier_des_charges", {})
    par = next((f.get("parametres", {}) for f in cdc.get("fonctions", []) if f.get("id") == ss["id"]), {})
    bras = bras_du_dossier(dossier)
    m = modele_bipede(ss, dossier["masse_totale_g"], float(par.get("hauteur_mm") or 1000.0) / 1000.0, bras=bras)
    if bras is not None:
        m["posture_bras"] = {}
    sortie = Path(sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "bipede.xml").write_text(m["xml"], encoding="utf-8")
    (sortie / "marche_dynamique.json").write_text(json.dumps(dossier["dynamique"], ensure_ascii=False, indent=2,
                                                             default=str), encoding="utf-8")
    out = {"mujoco": str(sortie / "bipede.xml"), "marche": str(sortie / "marche_dynamique.json")}
    # film de la marche tenue avec les actionneurs choisis (à la vitesse validée)
    r = dossier["dynamique"]
    v = r.get("vitesse_validee_m_s") or 0.0
    if v > 0 and not os.environ.get("AURORA_SANS_FILM"):
        sim = simuler_marche(m, v, r["duree_pas_s"], limites_reelles=True, images_par_s=IMAGES_PAR_S_FILM)
        f = filmer(m, sim["_images_qpos"], sortie / "marche.mp4", IMAGES_PAR_S_FILM)
        out.update({k: f[k] for k in ("film", "planche") if k in f})
        r["film"] = {"moteur": f["moteur"], "images": f["images"], "vitesse_m_s": v}
        out.update(filmer_essais(dossier, m, sortie))
    return out


def filmer_essais(dossier: dict[str, Any], m: dict[str, Any], sortie) -> dict[str, str]:
    """Films de la montée et de la descente d'escalier et de la manipulation (prise, levée) validées dans le dossier."""
    from pathlib import Path
    sortie = Path(sortie)
    r = dossier["dynamique"]
    out: dict[str, str] = {}
    for cle, sens in (("escalier", "montee"), ("descente_escalier", "descente")):
        e = r.get(cle)
        if not e or not e.get("ok"):
            continue
        me = avec_escalier(m, e["hauteur_marche_m"], e["giron_m"], n_marches=8, sens=sens)
        sim = simuler_marche(me, e["giron_m"] / e["duree_pas_s"], e["duree_pas_s"], n_pas=6, images_par_s=IMAGES_PAR_S_FILM)
        f = filmer(me, sim["_images_qpos"], sortie / f"escalier_{sens}.mp4", IMAGES_PAR_S_FILM)
        out.update({f"escalier_{sens}": f.get("film"), f"escalier_{sens}_planche": f.get("planche")})
    mp = r.get("manipulation")
    b = bras_du_dossier(dossier)
    if mp and b is not None:
        b["charge_portee_kg"] = b["charge_kg"]
        ss = next(s for s in dossier["sous_systemes"] if s.get("fonction") == "locomotion_pattes")
        mm = modele_bipede(ss, dossier["masse_totale_g"], m["hauteur_m"], bras=b)
        mm["masse_kg"] = mm["masse_robot_kg"] + 2 * b["charge_kg"]
        sim = simuler_manipulation(mm, images_par_s=IMAGES_PAR_S_FILM)
        f = filmer(mm, sim["_images_qpos"], sortie / "manipulation.mp4", IMAGES_PAR_S_FILM)
        out.update({"manipulation": f.get("film"), "manipulation_planche": f.get("planche")})
    return {k: v for k, v in out.items() if v}


def mesures_pour_conception(r: dict[str, Any]) -> dict[str, Any] | None:
    """Ce que la marche simulée a réellement demandé, pour redimensionner : par articulation (côté le plus chargé) la
    crête utile, le couple efficace et la vitesse, plus le coût de transport des actionneurs. Pris sur la marche qui a
    tenu la vitesse demandée (actionneurs choisis, sinon couples illimités)."""
    reelle_tient = not r["marche_reelle"]["chute"]
    base = r["marche_reelle"] if reelle_tient else r.get("marche_ideale")
    if base is None or base["chute"]:
        return None
    # si le robot marche avec ses actionneurs, une crête bornée par l'actionneur (saturation brève) n'est pas un besoin
    # mesuré : seuls le couple efficace (thermique) et l'énergie comptent ; la crête et la vitesse ne viennent que de
    # la marche aux couples illimités, quand celle aux actionneurs choisis est tombée
    cles = ("couple_efficace_Nm",) if reelle_tient else ("couple_crete_utile_Nm", "couple_efficace_Nm", "vitesse_max_deg_s")
    art: dict[str, dict[str, float]] = {}
    for k, a in base["articulations"].items():
        n = k[:-2]
        cur = art.setdefault(n, {c: 0.0 for c in cles})
        for c in cur:
            cur[c] = max(cur[c], float(a.get(c) or 0.0))
    out: dict[str, Any] = {"articulations": art,
                           "tension_bus_V": max(float(a.get("tension_nominale_V") or 0.0) for a in r["actionneurs"].values())}
    b = r.get("bilan")
    if b and b.get("vitesse_m_s") == r["vitesse_m_s"]:
        out["cout_de_transport_actionneurs"] = b["cout_de_transport_actionneurs"]
    return out


def reboucler(dossier: dict[str, Any], *, tours: int = TOURS_REBOUCLAGE) -> dict[str, Any]:
    """Conception → marche simulée → redimensionnement sur les mesures → nouvelle marche, jusqu'à un dossier conforme
    ou des mesures stables. Les mesures ne font que croître d'un tour à l'autre (maximum des tours) : la boucle ne peut
    pas osciller. Rend le dernier dossier, avec l'historique dans dossier["rebouclage_dynamique"]."""
    from application.engineering_conception import concevoir_projet, resume
    r = appliquer_au_dossier(dossier)
    if r is None:
        return dossier
    ss = next(s for s in dossier["sous_systemes"] if s.get("fonction") == "locomotion_pattes")
    cdc = dossier["cahier_des_charges"]
    m_struct = (dossier.get("rebouclage") or {}).get("masse_structure_mesuree_g")
    historique = [_etat(dossier, r)]
    cumul: dict[str, Any] | None = None
    for _ in range(tours):
        if dossier["conforme"] or not dossier.get("faisable", True):
            break
        mes = mesures_pour_conception(r)
        if mes is None:
            break
        if cumul is not None:
            for n, a in mes["articulations"].items():
                prev = cumul["articulations"].get(n, {})
                mes["articulations"][n] = {c: max(v, prev.get(c, 0.0)) for c, v in a.items()}
            if "cout_de_transport_actionneurs" in cumul:
                mes["cout_de_transport_actionneurs"] = max(mes.get("cout_de_transport_actionneurs", 0.0),
                                                           cumul["cout_de_transport_actionneurs"])
            if mes == cumul:
                break
        cumul = mes
        nouveau = concevoir_projet(cdc, masse_structure_mesuree_g=m_struct, mesures_dynamiques={ss["id"]: mes})
        if not nouveau.get("faisable"):
            historique.append({"faisable": False, "ecarts": nouveau.get("ecarts")})
            break
        r = appliquer_au_dossier(nouveau)
        dossier = nouveau
        if r is None:
            break
        historique.append(_etat(dossier, r))
    dossier["rebouclage_dynamique"] = historique
    dossier["resume"] = resume(dossier)
    return dossier


def _etat(d: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
    ss = next(s for s in d["sous_systemes"] if s.get("fonction") == "locomotion_pattes")
    b = r.get("bilan") or {}
    bat = next((c["ref"] for s in d["sous_systemes"] for c in s.get("composants", []) if c.get("categorie") == "batterie_lipo"), None)
    return {"conforme": d["conforme"], "masse_totale_g": d.get("masse_totale_g"), "batterie": bat,
            "actionneurs": {c["articulation"]: c["ref"] for c in ss["composants"] if c.get("articulation")},
            "vitesse_validee_m_s": r["vitesse_validee_m_s"], "autonomie_marche_min": b.get("autonomie_marche_min"),
            "ecarts": r["ecarts"]}


# --------------------------------------------------------------------------- film de la marche

def filmer(m: dict[str, Any], qpos: np.ndarray, chemin, images_par_s: float = 30.0, taille: tuple[int, int] = (960, 540)) -> dict[str, Any]:
    """Film MP4 de la marche simulée (et une planche PNG de 8 vues). Rendu MuJoCo hors écran s'il est disponible
    (MUJOCO_GL=egl/osmesa), sinon rendu logiciel des formes du modèle (ombrage de Lambert, peintre) : le film se fait
    sur n'importe quelle machine, carte graphique ou non."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path
    import mujoco
    from PIL import Image
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    model = mujoco.MjModel.from_xml_string(m["xml"])
    data = mujoco.MjData(model)
    W, H = taille
    rendu = None
    try:
        r = mujoco.Renderer(model, H, W)
        cam = mujoco.MjvCamera()
        cam.type = mujoco.mjtCamera.mjCAMERA_TRACKING
        cam.trackbodyid = 1
        cam.distance, cam.azimuth, cam.elevation = 3.0, 120.0, -15.0

        def rendu(d):
            r.update_scene(d, cam)
            return r.render()
        moteur = "MuJoCo (hors écran)"
    except Exception:  # noqa: BLE001 — pas de contexte OpenGL : rendu logiciel
        moteur = "logiciel (formes du modèle, ombrage de Lambert)"
        maillages = _maillages_geoms(model)

        def rendu(d):
            return _rendu_logiciel(model, d, maillages, W, H)
    images = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, q in enumerate(qpos):
            data.qpos[:] = q
            mujoco.mj_kinematics(model, data)
            img = rendu(data)
            Image.fromarray(img).save(Path(tmp) / f"{i:05d}.png")
            images.append(img)
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-framerate", f"{images_par_s:g}", "-i", str(Path(tmp) / "%05d.png"),
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", str(chemin)], check=True)
    sorties = {"film": str(chemin)} if chemin.exists() else {}
    if images:
        idx = np.linspace(0, len(images) - 1, 8).astype(int)
        petites = [Image.fromarray(images[i]).resize((W // 2, H // 2)) for i in idx]
        planche = Image.new("RGB", (W * 2, H))
        for j, im in enumerate(petites):
            planche.paste(im, ((j % 4) * W // 2, (j // 4) * H // 2))
        p = chemin.with_name(chemin.stem + "_planche.png")
        planche.save(p)
        sorties["planche"] = str(p)
    return {"moteur": moteur, "images": len(images), **sorties}


def _boite_quadrillee(sz, pas: float = 0.2, max_cases: int = 12) -> tuple[np.ndarray, np.ndarray]:
    """Boîte dont chaque face est découpée en cases d'au plus `pas` : l'algorithme du peintre trie des triangles de
    petite taille, sans qu'une grande face (marche, palier) passe devant une jambe qui est devant elle."""
    V: list[np.ndarray] = []
    F: list[list[int]] = []
    for a in range(3):
        b, c = (a + 1) % 3, (a + 2) % 3                                # e_b × e_c = e_a
        nb = max(1, min(max_cases, int(math.ceil(2 * sz[b] / pas))))
        nc = max(1, min(max_cases, int(math.ceil(2 * sz[c] / pas))))
        for s in (-1, 1):
            i0 = len(V)
            for i in range(nb + 1):
                for j in range(nc + 1):
                    p = np.zeros(3)
                    p[a], p[b], p[c] = s * sz[a], -sz[b] + 2 * sz[b] * i / nb, -sz[c] + 2 * sz[c] * j / nc
                    V.append(p)
            for i in range(nb):
                for j in range(nc):
                    q00 = i0 + i * (nc + 1) + j
                    q10, q01 = q00 + nc + 1, q00 + 1
                    q11 = q10 + 1
                    tri = [[q00, q10, q11], [q00, q11, q01]]                 # normale sortante pour s = +1
                    F += tri if s > 0 else [t[::-1] for t in tri]
    return np.array(V), np.array(F)


def _maillages_geoms(model) -> list[tuple[int, np.ndarray, np.ndarray]]:
    """(géométrie, sommets locaux, triangles) des boîtes, capsules, cylindres et sphères du modèle (le sol à part)."""
    out = []
    for g in range(model.ngeom):
        t, sz = model.geom_type[g], model.geom_size[g]
        if t == 6:                                                     # boîte : faces quadrillées (peintre)
            c, f = _boite_quadrillee(sz)
        elif t in (2, 3, 5):                                           # sphère, capsule, cylindre : anneaux en z
            n = 14
            r, hl = sz[0], (0.0 if t == 2 else sz[1])
            if t == 5:
                zs, rs = [-hl, -hl, hl, hl], [0.0, r, r, 0.0]
            else:
                a = np.linspace(-np.pi / 2, np.pi / 2, 7)
                zs = list(-hl + r * np.sin(a[:4])) + list(hl + r * np.sin(a[3:]))
                rs = list(r * np.cos(a[:4])) + list(r * np.cos(a[3:]))
            ang = np.linspace(0, 2 * np.pi, n, endpoint=False)
            c = np.array([[rr * np.cos(u), rr * np.sin(u), zz] for zz, rr in zip(zs, rs) for u in ang])
            f = []
            for i in range(len(zs) - 1):
                for j in range(n):
                    a0, a1 = i * n + j, i * n + (j + 1) % n
                    b0, b1 = a0 + n, a1 + n
                    f += [[a0, b0, b1], [a0, b1, a1]]
            f = np.array(f)
        else:
            continue
        out.append((g, c, f))
    return out


def _rendu_logiciel(model, data, maillages, W: int, H: int) -> np.ndarray:
    from PIL import Image, ImageDraw
    cible = data.xpos[1].copy()
    # visée aux 60 % de la hauteur du bassin au-dessus des pieds (le robot peut être sur un palier d'escalier)
    pieds = [i for i in range(model.nbody) if (model.body(i).name or "").startswith("pied_")]
    sol = min(float(data.xpos[i][2]) for i in pieds) if pieds else 0.0
    cible[2] = sol + 0.6 * (cible[2] - sol)
    az, el, dist = math.radians(120.0), math.radians(-15.0), 3.0
    avant = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])   # el < 0 : vue plongeante
    oeil = cible - avant * dist
    droite = np.cross(avant, [0, 0, 1.0])
    droite /= np.linalg.norm(droite)
    haut = np.cross(droite, avant)
    focale = 0.5 * H / math.tan(math.radians(45.0) / 2)
    lumiere = np.array([0.4, 0.3, 0.85])
    lumiere /= np.linalg.norm(lumiere)
    tris = []                                                          # (profondeur, points écran, couleur)

    def projeter(P):
        rel = P - oeil
        z = rel @ avant
        return np.stack([W / 2 + focale * (rel @ droite) / z, H / 2 - focale * (rel @ haut) / z], axis=-1), z

    # sol : damier de 0,5 m autour du robot
    pas = 0.5
    x0, y0 = math.floor(cible[0] / pas) * pas, math.floor(cible[1] / pas) * pas
    for i in range(-8, 9):
        for j in range(-6, 7):
            q = np.array([[x0 + i * pas, y0 + j * pas, 0], [x0 + (i + 1) * pas, y0 + j * pas, 0],
                          [x0 + (i + 1) * pas, y0 + (j + 1) * pas, 0], [x0 + i * pas, y0 + (j + 1) * pas, 0]])
            pts, z = projeter(q)
            if np.all(z > 0.1):
                gris = 205 if (i + j) % 2 == 0 else 180
                tris.append((float(z.mean()) + 1e3, pts, (gris, gris, gris + 5)))
    for g, c, f in maillages:
        R = data.geom_xmat[g].reshape(3, 3)
        V = c @ R.T + data.geom_xpos[g]
        rgba = model.geom_rgba[g]
        T = V[f]
        n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
        centre = T.mean(axis=1)
        visibles = np.einsum("ij,ij->i", n, centre - oeil) < 0
        pts, z = projeter(T.reshape(-1, 3))
        pts, z = pts.reshape(-1, 3, 2), z.reshape(-1, 3)
        k = 0.35 + 0.65 * np.clip(n @ lumiere, 0, 1)
        for t in np.nonzero(visibles & np.all(z > 0.1, axis=1))[0]:
            col = tuple(int(255 * min(1.0, rgba[i] * k[t])) for i in range(3))
            tris.append((float(z[t].mean()), pts[t], col))
    img = Image.new("RGB", (W, H), (236, 240, 246))
    dr = ImageDraw.Draw(img)
    for _, pts, col in sorted(tris, key=lambda x: -x[0]):
        dr.polygon([tuple(p) for p in pts], fill=col)
    return np.asarray(img)
