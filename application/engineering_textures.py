"""Textures procédurales des états de surface d'un assemblage (glTF) : tissage carbone, métal brossé, couches FDM.

Chaque état de surface est une texture de couleur (niveaux de gris qui modulent la teinte de la livrée) et une carte
de normales calculées depuis un champ de hauteur physique (bombé des mèches d'un sergé 2/2, sillons d'un brossage,
cordons d'une impression). Les coordonnées de texture sont projetées en millimètres réels (projection cubique selon
la normale dominante), si bien qu'une mèche de carbone mesure ses 3 mm sur toutes les pièces, quelle que soit leur
taille : aucune échelle propre à un objet.

Tout est déterministe (graine fixe) : deux exports du même assemblage sont identiques octet pour octet.
"""
from __future__ import annotations

import io
import math
from functools import lru_cache

import numpy as np

# Période d'une texture (mm réels couverts par l'image entière) et intensité de son relief
PERIODE_MM = {"carbone": 12.0, "brosse": 30.0, "impression": 4.0, "bois": 60.0}
ECHELLE_NORMALE = {"carbone": 0.8, "brosse": 0.35, "impression": 0.6, "bois": 0.3}
TAILLE = 512


def _flou_1d(x: np.ndarray, rayon: int, axe: int) -> np.ndarray:
    if rayon <= 0:
        return x
    k = np.exp(-0.5 * (np.arange(-3 * rayon, 3 * rayon + 1) / rayon) ** 2)
    k /= k.sum()
    return np.apply_along_axis(lambda v: np.convolve(np.pad(v, 3 * rayon, mode="wrap"), k, mode="valid"), axe, x)


def _champs(etat: str) -> tuple[np.ndarray, np.ndarray]:
    """(couleur 0-1, hauteur 0-1) d'un état de surface, image carrée raccordable (bords qui se répètent)."""
    rng = np.random.default_rng(20261205)
    n = TAILLE
    y, x = np.mgrid[0:n, 0:n] / n
    if etat == "carbone":
        # sergé 2/2 : 4 mèches par période et par sens ; une mèche de chaîne passe dessus 2 fois, dessous 2 fois,
        # décalée d'une mèche à chaque rang (diagonale caractéristique)
        k = 4
        i = np.floor(x * k).astype(int)
        j = np.floor(y * k).astype(int)
        chaine_dessus = ((i - j) % 4) < 2
        fx, fy = (x * k) % 1.0, (y * k) % 1.0
        # bombé d'une mèche en travers de sa largeur, aplati aux croisements le long de sa longueur
        travers = np.where(chaine_dessus, np.sin(math.pi * fx), np.sin(math.pi * fy))
        long_ = np.where(chaine_dessus, np.sin(math.pi * fy), np.sin(math.pi * fx)) ** 0.35
        h = travers ** 0.6 * (0.55 + 0.45 * long_)
        # filaments : stries fines le long de la mèche
        stries = rng.random((n, n))
        stries = np.where(chaine_dessus, _flou_1d(stries, 6, 0), _flou_1d(stries, 6, 1))
        stries = (stries - stries.mean()) / (stries.std() + 1e-9)
        couleur = 0.30 + 0.55 * h ** 1.5 + 0.06 * stries
        return np.clip(couleur, 0.0, 1.0), np.clip(h + 0.04 * stries, 0.0, 1.2)
    if etat == "brosse":
        bruit = rng.random((n, n))
        sillons = _flou_1d(bruit, 24, 1)                     # longs selon x (sens du brossage)
        sillons = (sillons - sillons.mean()) / (sillons.std() + 1e-9)
        couleur = 0.93 + 0.035 * sillons
        return np.clip(couleur, 0.0, 1.0), 0.5 + 0.12 * sillons
    if etat == "impression":
        # cordons de 0,2 mm : 20 couches par période de 4 mm, profil arrondi, léger flottement
        couches = 20
        f = (y * couches + 0.02 * np.sin(2 * math.pi * x * 3)) % 1.0
        h = np.sin(math.pi * f) ** 0.5
        couleur = 0.9 + 0.1 * h
        return couleur, h
    if etat == "bois":
        cernes = np.sin(2 * math.pi * (y * 9 + 0.15 * np.sin(2 * math.pi * x * 2) + 0.05 * _flou_1d(rng.random((n, n)), 8, 1)))
        couleur = 0.82 + 0.12 * cernes
        return couleur, 0.5 + 0.1 * cernes
    raise KeyError(etat)


def _normales(h: np.ndarray, force: float) -> np.ndarray:
    dx = (np.roll(h, -1, axis=1) - np.roll(h, 1, axis=1)) * 0.5 * force * TAILLE / 64.0
    dy = (np.roll(h, -1, axis=0) - np.roll(h, 1, axis=0)) * 0.5 * force * TAILLE / 64.0
    n = np.stack([-dx, dy, np.ones_like(h)], axis=-1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return (n * 0.5 + 0.5)


def _png(rgb: np.ndarray) -> bytes:
    from PIL import Image
    tampon = io.BytesIO()
    Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8)).save(tampon, format="PNG", optimize=True)
    return tampon.getvalue()


@lru_cache(maxsize=8)
def images(etat: str) -> tuple[bytes, bytes]:
    """(PNG de couleur, PNG de normales) d'un état de surface."""
    couleur, h = _champs(etat)
    return _png(np.repeat(couleur[..., None], 3, axis=-1)), _png(_normales(h, ECHELLE_NORMALE[etat]))


def coordonnees(sommets_mm: np.ndarray, normales: np.ndarray, etat: str, axe_long: np.ndarray | None = None) -> np.ndarray:
    """Coordonnées de texture en projection cubique (mm réels / période). Une face regarde selon son axe dominant ;
    la texture se pose dans le plan des deux autres. Pour les couches d'impression, v suit toujours la hauteur."""
    P = np.asarray(sommets_mm, dtype=float)
    N = np.abs(np.asarray(normales, dtype=float))
    dom = np.argmax(N, axis=1)
    per = PERIODE_MM[etat]
    uv = np.zeros((len(P), 2))
    for k, (iu, iv) in enumerate(((1, 2), (0, 2), (0, 1))):
        sel = dom == k
        uv[sel, 0] = P[sel, iu]
        uv[sel, 1] = P[sel, iv]
    if etat == "impression":
        # les couches sont horizontales : sur les flancs, v = z ; sur le dessus, motif de remplissage (u, v plan)
        flanc = dom != 2
        uv[flanc, 1] = P[flanc, 2]
    return (uv / per).astype(np.float32)
