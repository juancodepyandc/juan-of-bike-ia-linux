"""Un vaporisateur pulvérise des GOUTTELETTES, pas un gaz : spray lagrangien couplé à l'air eulérien.

17/11/2026, Juan : « le pchit du parfum est mal fait ». La brume de la veille était un gaz injecté dans un petit
cône : à la résolution d'une grille, ce jet laminaire se roulait en anneau de tourbillon (le « beignet »),
détaché de la buse, relié à elle par une tige ténue. Un vrai vaporisateur fait autre chose :
- la pompe chasse une DOSE de liquide (quelques dizaines de mg) en une fraction de seconde ; la buse à
  tourbillon la brise en gouttelettes (loi log-normale, diamètre médian en volume de quelques dizaines de µm)
  lancées à grande vitesse dans un cône dont la paroi est plus chargée que l'axe (cône creux) ;
- chaque goutte est freinée par l'air (traînée de Stokes corrigée de Schiller-Naumann, temps de relaxation
  τ = ρ_l d² / (18 µ f(Re)) : quelques millisecondes pour une goutte de 30 µm) et ENTRAÎNE l'air qu'elle
  traverse (la quantité de mouvement perdue par la goutte est rendue à l'air) : c'est le spray qui crée son jet
  d'air, pas l'inverse ;
- l'air turbulent disperse les gouttes (vitesse de fluctuation vue par chaque goutte : processus
  d'Ornstein-Uhlenbeck, temps lagrangien de l'ordre de 20 ms) ; la gravité tire les plus grosses ;
- les gouttes s'évaporent (loi du d² : d² = d₀² − K t) : le nuage pâlit puis disparaît ;
- ce que l'on VOIT est le coefficient d'extinction des gouttes, Σ Q_ext · π d²/4 par unité de volume
  (Q_ext ≈ 2 pour une goutte grande devant la longueur d'onde) : un cône blanc et dense contre la buse pendant
  le jet, un nuage léger qui dérive et s'efface ensuite — sans réglage d'opacité arbitraire.
Les gouttes sont des particules de calcul (chacune porte un nombre de gouttes réelles qui conserve la dose) ;
l'air est la grille MAC du solveur de gaz (`monde.gaz` : projection exacte, bords ouverts, confinement).
Sortie : le même volume animé que les gaz (`gaz.VolumeAnime`, extinction en m⁻¹ codée en racine).
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import ndimage

from monde import emetteurs, gaz

AIR_MASSE_VOLUMIQUE = 1.204        # kg/m³ (20 °C)
AIR_VISCOSITE = 1.81e-5            # Pa·s
Q_EXTINCTION = 2.0                 # efficacité d'extinction d'une goutte grande devant la longueur d'onde
DIAMETRE_MIN = 2.5e-6              # m : en dessous, la goutte est évaporée (invisible)
SOUS_PAS_GOUTTES_MAX = 48
LISSAGE_CELLULES = 0.9             # noyau de l'estimation de densité des gouttes (en cellules)
STRIES = 6                         # échantillons le long de la strie d'une goutte rapide
TAU_VISIBLE = 0.02                 # épaisseur optique projetée en dessous de laquelle un nuage est invisible


@dataclass(frozen=True)
class Pulverisation:
    """Un pulvérisateur à pompe : ordres de grandeur physiques mesurés (voir les sources du maître § 1.44)."""
    description: str
    demi_angle_deg: float          # demi-angle du cône de pulvérisation
    creux: float                   # 0 : cône plein ; 1 : toutes les gouttes sur la paroi (buse à tourbillon)
    vitesse: float                 # m/s, vitesse des gouttes à la sortie de la buse
    dv50: float                    # m, diamètre médian EN VOLUME des gouttes
    sigma_geo: float               # écart-type géométrique de la loi log-normale
    dose: float                    # kg de liquide par pression
    masse_volumique: float         # kg/m³ du liquide (parfum : éthanol et eau)
    evaporation: float             # m²/s, constante de la loi du d² (éthanol refroidi par son évaporation)
    debut_s: float                 # instant où le poussoir commence à descendre (et le jet à sortir)
    duree_s: float                 # durée de la descente = durée du jet (rien ne sort pendant le maintien)
    course_m: float                # enfoncement du poussoir
    particules: int                # particules de calcul
    turbulence: float              # fluctuation vue par une goutte, en fraction de la vitesse de l'air
    temps_lagrangien_s: float      # mémoire de cette fluctuation
    battement_deg: float = 0.0     # battement de la nappe autour du cône moyen (écart-type)
    ovalite: float = 1.0           # rapport Dmax/Dmin du motif de pulvérisation
    non_volatil: float = 0.0       # fraction non volatile du liquide : résidu de diamètre d0·φ^(1/3)
    crachat_s: float = 0.0         # début du jet avant la pression d'atomisation : grosses gouttes
    fin_grosses: float = 0.0       # fraction finale du jet où la pression retombe : grosses gouttes
    maintien_s: float = 0.2        # poussoir tenu en bas (rien ne sort), avant le retour du ressort


# Valeurs mesurées sur des pompes à précompression à insert tourbillon (parfum et pompes nasales de même
# mécanique ; sources dans le maître § 1.44) : dose 70-140 µL (80-94 mg mesurés), nappe à 15-26 m/s au nez et
# demi-angle 30-40° près de la buse, battement ±8,65°, motif ovale 1,1-1,3, Dv50 35-44 µm (σg 1,6-1,8) en phase
# stable, crachat de grosses gouttes les 8 premières ms et en fin de course, course 6-8 mm parcourue en
# 55-140 ms (le jet ne sort QUE pendant la descente), maintien 105-624 ms, éthanol : K ≈ 5·10⁻⁹ m²/s au bulbe
# humide, 5 % de matières non volatiles (résidu 0,37 d0).
PULVERISATIONS: dict[str, Pulverisation] = {
    "brume": Pulverisation("vaporisateur de parfum à pompe", demi_angle_deg=32.0, creux=0.65, vitesse=18.0,
                           dv50=40e-6, sigma_geo=1.7, dose=8.0e-5, masse_volumique=800.0, evaporation=5.0e-9,
                           debut_s=0.10, duree_s=0.09, course_m=0.007, particules=56000, turbulence=0.12,
                           temps_lagrangien_s=0.02, battement_deg=6.0, ovalite=1.2, non_volatil=0.05,
                           crachat_s=0.008, fin_grosses=0.25, maintien_s=0.22),
}
POSE_S = 1.0 / 60.0                # temps de pose (obturateur à 180° à 30 i/s) : une goutte rapide est une strie


def _directions(rng: np.random.Generator, n: int, d: np.ndarray, p: "Pulverisation") -> np.ndarray:
    """Directions dans un cône ; la part `creux` des gouttes est rejetée vers la paroi (cône creux d'une buse à
    tourbillon), le reste remplit le cône (uniforme en angle solide) ; la nappe bat autour du cône moyen et son
    motif est ovale (jamais une symétrie de révolution parfaite)."""
    u, v = emetteurs._base_orthonormee(d)
    c_max = math.cos(math.radians(p.demi_angle_deg))
    c_paroi = math.cos(math.radians(0.7 * p.demi_angle_deg))
    paroi = rng.uniform(size=n) < p.creux
    cos_t = np.where(paroi, rng.uniform(c_max, c_paroi, n), rng.uniform(c_max, 1.0, n))
    sin_t = np.sqrt(np.maximum(0.0, 1.0 - cos_t * cos_t))
    phi = rng.uniform(0.0, 2.0 * math.pi, n)
    transverse = np.cos(phi)[:, None] * u + (np.sin(phi) / max(1.0, p.ovalite))[:, None] * v
    dirs = cos_t[:, None] * d + sin_t[:, None] * transverse
    if p.battement_deg > 0:
        dirs += math.tan(math.radians(p.battement_deg)) * rng.normal(size=(n, 2)) @ np.stack([u, v])
    return dirs / np.linalg.norm(dirs, axis=1, keepdims=True)


def _eparpiller(champ: np.ndarray, coords: np.ndarray, valeurs: np.ndarray) -> None:
    """Répartit `valeurs` aux 8 nœuds voisins de chaque point (poids trilinéaires), dans `champ` à plat."""
    forme = np.array(champ.shape)
    i0 = np.floor(coords).astype(np.int64)
    f = (coords - i0).astype(np.float32)
    plat = champ.reshape(-1)
    for dx in (0, 1):
        wx = f[0] if dx else 1.0 - f[0]
        for dy in (0, 1):
            wy = f[1] if dy else 1.0 - f[1]
            for dz in (0, 1):
                wz = f[2] if dz else 1.0 - f[2]
                ii, jj, kk = i0[0] + dx, i0[1] + dy, i0[2] + dz
                ok = (ii >= 0) & (ii < forme[0]) & (jj >= 0) & (jj < forme[1]) & (kk >= 0) & (kk < forme[2])
                if not ok.any():
                    continue
                index = (ii[ok] * forme[1] + jj[ok]) * forme[2] + kk[ok]
                plat += np.bincount(index, weights=(wx * wy * wz * valeurs)[ok], minlength=plat.size).astype(plat.dtype)


def boite_initiale(p: Pulverisation, d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Boîte d'une pré-simulation : portée balistique de la plus grosse goutte freinée + dérive du nuage."""
    d_gros = p.dv50 * p.sigma_geo ** 2
    reynolds = AIR_MASSE_VOLUMIQUE * p.vitesse * d_gros / AIR_VISCOSITE
    tau = p.masse_volumique * d_gros ** 2 / (18.0 * AIR_VISCOSITE * (1.0 + 0.15 * reynolds ** 0.687))
    portee = max(0.25, 2.5 * p.vitesse * tau + 0.3)
    largeur = portee * math.tan(math.radians(p.demi_angle_deg)) + 0.12
    coins = []
    u, v = emetteurs._base_orthonormee(d)
    for a in (-0.05, portee):
        for su in (-1, 1):
            for sv in (-1, 1):
                coins.append(a * d + largeur * (su * u + sv * v))
    coins = np.asarray(coins)
    return np.minimum(coins.min(axis=0), -0.05) - np.array([0.0, 0.08, 0.0]), np.maximum(coins.max(axis=0), 0.05)


def simuler(type_: str, *, direction=(0.0, 0.2, 1.0), graine: int = 0, resolution: int | None = None,
            nom: str = "pulverisation", duree_s: float | None = None, boite: tuple | None = None) -> gaz.VolumeAnime:
    """Spray du pulvérisateur `type_` à taille réelle, buse en (0, 0, 0) : volume animé bouclé (une pression)."""
    p = PULVERISATIONS[type_]
    loi = emetteurs.LOIS[type_]
    milieu = gaz.MILIEUX[type_]
    n_max = int(resolution or os.environ.get("AURORA_GAZ_RESOLUTION") or gaz.RESOLUTION_DEFAUT)
    d = np.asarray(direction, dtype=np.float64)
    d /= np.linalg.norm(d) or 1.0
    pre = n_max <= gaz.RESOLUTION_PRE
    if boite is not None:
        mn, mx = (np.asarray(b, dtype=np.float64) for b in boite)
    elif not pre:
        essai = simuler(type_, direction=tuple(d), graine=graine, resolution=gaz.RESOLUTION_PRE, duree_s=duree_s)
        bas, haut = (np.asarray(b, dtype=np.float64) for b in essai.boite)
        marge = 0.12 * (haut - bas).max()
        mn, mx = np.minimum(bas - marge, -0.02), np.maximum(haut + marge, 0.02)
    else:
        mn, mx = boite_initiale(p, d)
    h = float((mx - mn).max() / n_max)
    n = tuple(int(max(8, math.ceil((mx[a] - mn[a]) / h))) for a in range(3))
    g = gaz._Grille(n, h)
    coin = mn.astype(np.float64)
    taille = np.asarray(n, dtype=np.float64) * h

    rng = np.random.default_rng(graine)
    fps = emetteurs.IMAGES_PAR_SECONDE
    boucle = float(duree_s or loi.duree_boucle)
    n_images = int(round(boucle * fps))
    vent = np.asarray(loi.vent, dtype=np.float64)
    gravite = np.array([0.0, -9.81, 0.0])
    u = np.full(g.formes["u"], vent[0], np.float32)
    v = np.full(g.formes["v"], vent[1], np.float32)
    w = np.full(g.formes["w"], vent[2], np.float32)

    # gouttes : naissance étalée sur la durée du jet, direction dans le cône, vitesse et diamètre tirés
    N = max(2000, p.particules // (6 if pre else 1))
    naissance = p.debut_s + (np.arange(N) + rng.uniform(size=N)) / N * p.duree_s
    dirs = _directions(rng, N, d, p)
    vitesse0 = p.vitesse * np.exp(rng.normal(0.0, 0.18, N))
    # avant la pression d'atomisation (crachat) et quand elle retombe en fin de course : grosses gouttes
    age_jet = naissance - p.debut_s
    gros = np.where(age_jet < p.crachat_s, 3.0, np.where(age_jet > (1.0 - p.fin_grosses) * p.duree_s, 1.8, 1.0))
    # Chaque parcelle transporte la même fraction de la dose. Échantillonner en volume évite que les
    # grosses gouttes du démarrage et de l'arrêt raflent l'essentiel de la masse à cause du facteur d³.
    diametre = np.clip(gros * p.dv50 * np.exp(math.log(p.sigma_geo) * rng.normal(size=N)), 4e-6, 4e-4)
    masse_unitaire = p.masse_volumique * math.pi / 6.0 * diametre ** 3
    reelles = (p.dose / N) / masse_unitaire
    pos = np.zeros((N, 3))
    vel = dirs * vitesse0[:, None]
    fluct = np.zeros((N, 3))
    d2 = diametre ** 2
    d2_residu = (diametre * p.non_volatil ** (1.0 / 3.0)) ** 2 if p.non_volatil > 0 else np.zeros(N)
    nee = np.zeros(N, bool)
    morte = np.zeros(N, bool)

    def coord_grille(points: np.ndarray) -> np.ndarray:
        return ((points - coin) / h).T

    def pas_gouttes(t0: float, dt: float, sources: list[list], part: float) -> None:
        nouvelles = (~nee) & (naissance <= t0 + dt)
        if nouvelles.any():
            nee[nouvelles] = True                              # nées à la buse, elles partent à ce pas
            pos[nouvelles] = 0.0
        actives = np.flatnonzero(nee & ~morte)
        if not len(actives):
            return
        duree_active = np.minimum(dt, t0 + dt - naissance[actives])
        P = pos[actives]
        gc = coord_grille(P)
        air = g.vitesse(u, v, w, gc).T * h
        dia = np.sqrt(d2[actives])
        # turbulence PLUS FINE QUE LA GRILLE seulement (la grille résout déjà les grands tourbillons) : intensité
        # en fraction de la vitesse de l'air, mémoire d'un tourbillon de la taille d'une cellule (h / σ)
        sigma = p.turbulence * np.linalg.norm(air - vent, axis=1) + 0.01
        memoire = np.clip(1.5 * h / (sigma + 0.05), 0.002, p.temps_lagrangien_s)
        a = np.exp(-duree_active / memoire)
        fluct[actives] = fluct[actives] * a[:, None] + (sigma * np.sqrt(1.0 - a * a))[:, None] * rng.normal(size=(len(actives), 3))
        vue = air + fluct[actives]
        V = vel[actives]
        rel = np.linalg.norm(vue - V, axis=1)
        reynolds = AIR_MASSE_VOLUMIQUE * rel * dia / AIR_VISCOSITE
        tau = p.masse_volumique * dia * dia / (18.0 * AIR_VISCOSITE * (1.0 + 0.15 * reynolds ** 0.687))
        temps = duree_active[:, None]
        Vn = (V + temps * (vue / tau[:, None] + gravite)) / (1.0 + duree_active / tau)[:, None]
        masse = reelles[actives] * p.masse_volumique * math.pi / 6.0 * dia ** 3
        gain = masse[:, None] * (Vn - V - gravite * temps)
        # l'air reçoit ce que les gouttes perdent par traînée (il est entraîné par le spray) ; la masse des gouttes
        # présentes borne l'échange (couplage implicite : l'air ne dépasse jamais les gouttes qui le poussent)
        for axe, cle in enumerate(("u", "v", "w")):
            dec = g.decalages[cle]
            sources[axe].append((np.stack([gc[k] - dec[k] for k in range(3)]), -gain[:, axe], masse * part))
        vel[actives] = Vn
        pos[actives] = P + Vn * temps
        d2[actives] = np.maximum(d2_residu[actives], d2[actives] - p.evaporation * duree_active)
        rel_coin = pos[actives] - coin
        dehors = np.any(rel_coin < 0.0, axis=1) | np.any(rel_coin >= taille, axis=1)
        morte[actives[(d2[actives] < DIAMETRE_MIN ** 2) | dehors]] = True

    def extinction(instant: float) -> np.ndarray:
        champ = np.zeros(g.formes["c"], np.float32)
        actives = np.flatnonzero(nee & ~morte)
        if len(actives):
            # La pose n'enregistre que la fraction de temps où la goutte existe. En particulier une strie
            # projetée vers le passé ne peut pas dépasser la naissance de la goutte à la buse.
            pose = np.minimum(POSE_S, instant - naissance[actives])
            section = reelles[actives] * Q_EXTINCTION * math.pi / 4.0 * d2[actives] * (pose / POSE_S) / h ** 3
            V = vel[actives]
            deplacement = V * pose[:, None]
            rapides = np.linalg.norm(deplacement, axis=1) > h
            points, poids = [pos[actives[~rapides]]], [section[~rapides]]
            if rapides.any():
                k = STRIES
                for i in range(k):
                    points.append(pos[actives[rapides]] - deplacement[rapides] * (i / (k - 1)))
                    poids.append(section[rapides] / k)
            gc = coord_grille(np.concatenate(points))
            _eparpiller(champ, gc - 0.5, np.concatenate(poids))
            # estimation de densité par noyau : chaque particule de calcul représente des milliers de gouttes
            # réparties autour d'elle, pas un grain dans une cellule
            champ = ndimage.gaussian_filter(champ, LISSAGE_CELLULES, mode="constant").astype(np.float32)
        return champ

    images: list[np.ndarray] = []
    suivi: list[tuple] = []                                    # par image : air max (m/s), gouttes en vol, goutte max
    t = 0.0
    dernier = np.zeros(g.formes["c"], np.float32)
    sigma_ref = 1.0
    for f in range(n_images):
        fin = f / fps
        while t < fin - 1e-9:
            vmax_air = max(float(np.abs(u).max()), float(np.abs(v).max()), float(np.abs(w).max()), 1e-3)
            dt = min(fin - t, max(gaz.CFL * h / vmax_air, (1.0 / fps) / gaz.SOUS_PAS_MAX))
            actives = nee & ~morte
            en_vol = np.linalg.norm(vel[actives], axis=1).max() if actives.any() else 0.0
            if (naissance <= t + dt).any() and not nee.all():
                en_vol = max(en_vol, p.vitesse * 1.5)
            k = int(np.clip(math.ceil(en_vol * dt / (0.7 * h)), 1, SOUS_PAS_GOUTTES_MAX))
            sources: list[list] = [[], [], []]
            for s in range(k):
                pas_gouttes(t + s * dt / k, dt / k, sources, 1.0 / k)
            masse_air = AIR_MASSE_VOLUMIQUE * h ** 3
            for champ, cle, morceaux in zip((u, v, w), ("u", "v", "w"), sources):   # un éparpillement par pas d'air
                if not morceaux:
                    continue
                coords = np.concatenate([c for c, _, _ in morceaux], axis=1)
                quantite = np.zeros(g.formes[cle], np.float64)
                gouttes = np.zeros(g.formes[cle], np.float64)
                _eparpiller(quantite, coords, np.concatenate([x for _, x, _ in morceaux]))
                _eparpiller(gouttes, coords, np.concatenate([m for _, _, m in morceaux]))
                champ += (quantite / (masse_air + gouttes)).astype(np.float32)
            # l'air n'est mis en mouvement que par les gouttes : il ne peut pas aller plus vite qu'elles
            borne = 1.05 * p.vitesse
            for champ, axe in ((u, 0), (v, 1), (w, 2)):
                np.clip(champ, vent[axe] - borne, vent[axe] + borne, out=champ)
            presence = np.clip(dernier / sigma_ref, 0.0, 1.0)
            fx, fy, fz = gaz._confinement(g, u, v, w, presence, milieu.confinement)
            gx, gy, gz = gaz._vers_faces(fx, fy, fz)
            u += dt * gx
            v += dt * gy
            w += dt * gz
            nouveaux = []
            for cle, champ in (("u", u), ("v", v), ("w", w)):
                q = g.positions[cle]
                k1 = g.vitesse(u, v, w, q)
                k2 = g.vitesse(u, v, w, q - 0.5 * dt * k1)
                nouveaux.append(g.echantillon(champ, cle, q - dt * k2))
            u[...], v[...], w[...] = nouveaux
            gaz._projeter(g, u, v, w, dt)
            t += dt
        dernier = extinction(fin)
        sigma_ref = max(sigma_ref * 0.5, float(np.quantile(dernier[dernier > 0], 0.9)) if (dernier > 0).any() else 1.0)
        images.append(dernier.copy())
        vivantes = nee & ~morte
        suivi.append((round(max(float(np.abs(u).max()), float(np.abs(v).max()), float(np.abs(w).max())), 2),
                      int(vivantes.sum()),
                      round(float(np.linalg.norm(vel[vivantes], axis=1).max()) if vivantes.any() else 0.0, 2)))

    images, _ = gaz._boucler(images, [], n_images, False)
    images, coin = _recadrer(images, coin, h)
    mesures = gaz._mesurer(images, coin, h, d, False)
    mesures.update(_mesures_spray(images, coin, h, d, p, fps))
    mesures["gouttes_evaporees"] = round(float(morte.mean()), 4)
    mesures["vitesse_air_max_m_s"] = max(x[0] for x in suivi)
    mesures["suivi"] = suivi
    volume = gaz._quantifier(nom, type_, coin, h, fps, images, [], mesures)
    volume.direction = tuple(float(c) for c in d)
    volume.nature = "gouttelettes"                             # le viewer choisit la diffusion de Mie et pas de bruit
    return volume


def _recadrer(images: list[np.ndarray], coin: np.ndarray, h: float) -> tuple[list[np.ndarray], np.ndarray]:
    """La boîte livrée couvre ce qui se VOIT : là où l'épaisseur optique projetée (le long de chaque axe, lissée
    sur quelques cellules pour qu'une goutte isolée ne compte pas) dépasse 2 % à un instant de la boucle. Le
    résidu non volatil, dilué, et les rares grosses gouttes qui retombent n'agrandissent plus la boîte ni ne
    diluent la résolution du nuage."""
    forme = np.array(images[0].shape)
    lo, hi = forme.copy(), np.zeros(3, int)
    for im in images:
        for axe in range(3):
            tau = ndimage.gaussian_filter(im.sum(axis=axe) * h, 2.0)
            visible = np.argwhere(tau > TAU_VISIBLE)
            if not len(visible):
                continue
            autres = [a for a in range(3) if a != axe]
            for k, a in enumerate(autres):
                lo[a] = min(lo[a], int(visible[:, k].min()))
                hi[a] = max(hi[a], int(visible[:, k].max()) + 1)
    if np.any(hi <= lo):
        return images, coin
    lo = np.maximum(lo - 2, 0)
    hi = np.minimum(hi + 2, forme)
    tranche = tuple(slice(int(a), int(b)) for a, b in zip(lo, hi))
    return [im[tranche].copy() for im in images], coin + h * lo.astype(np.float64)


def _mesures_spray(images: list[np.ndarray], coin: np.ndarray, h: float, d: np.ndarray, p: Pulverisation,
                   fps: int) -> dict[str, Any]:
    """Ce qu'un œil mesure d'un pchit : épaisseur optique du cône vu de côté à 3 cm de la buse pendant le jet,
    demi-angle du cône (85 % de l'extinction autour de l'axe dans les 6 premiers cm), et instant où le nuage
    n'est plus relié à la buse (moins de 5 % de l'extinction à moins de 6 cm)."""
    from scipy import ndimage
    forme = images[0].shape
    idx = np.indices(forme, dtype=np.float32).reshape(3, -1).T
    pos = coin + (idx + 0.5) * h
    le_long = pos @ d
    radial = np.linalg.norm(pos - np.outer(le_long, d), axis=1)
    pres = (le_long > 0.0) & (le_long < 0.06)
    cone = (le_long > 0.02) & (le_long < 0.06)                 # loin du noyau de lissage de la buse
    u_, _ = emetteurs._base_orthonormee(d)
    s_ = np.linspace(-0.06, 0.06, 121)
    ligne = 0.03 * d[None, :] + s_[:, None] * u_[None, :]
    coords = ((ligne - coin) / h - 0.5).T
    pendant = range(int(p.debut_s * fps) + 1, min(len(images), int((p.debut_s + p.duree_s) * fps) + 2))
    angles, epaisseurs = [], []
    for i in pendant:
        m = images[i].reshape(-1)
        zone = cone & (m > 0)
        if zone.sum() >= 4:
            rapport = radial[zone] / np.maximum(le_long[zone], 1e-4)
            ordre = np.argsort(rapport)
            cumul = np.cumsum(m[zone][ordre])
            angles.append(math.degrees(math.atan(float(rapport[ordre][np.searchsorted(cumul, 0.85 * cumul[-1])]))))
        valeurs = ndimage.map_coordinates(images[i], coords, order=1, mode="constant", cval=0.0)
        epaisseurs.append(float(np.trapezoid(valeurs, s_)))
    relie = [float(im.reshape(-1)[pres].sum() / (im.sum() or 1.0)) for im in images]
    fin_jet = int((p.debut_s + p.duree_s) * fps)
    detache = next((i / fps for i in range(fin_jet, len(images)) if relie[i] < 0.05), None)
    return {"demi_angle_mesure_deg": round(float(np.median(angles)), 2) if angles else None,
            "epaisseur_optique_cone": round(max(epaisseurs, default=0.0), 3),
            "detachement_s": None if detache is None else round(detache, 3)}
