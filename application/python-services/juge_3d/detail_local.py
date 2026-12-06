"""Détail local : le modèle reproduit-il le détail fin de la référence là où elle en a le plus ?

Pourquoi (06/12/2026) : le juge de fidélité (`fidelite`) mesure la structure et le rapport d'énergie haute fréquence
sur TOUTE la vue, à une grille de 256 pixels. Un doigt y fait 3 à 5 pixels, un ongle moins d'un : une texture qui
gomme les phalanges, les ongles, les mèches ou les poils ne bouge presque pas ces moyennes, dominées par les grands
aplats du vêtement. Le chantier textures demande un détail « atomique » ; il faut donc le mesurer là où il existe.

Méthode (aucune zone nommée, aucun sujet connu) :
1. la caméra est celle que `fidelite.mesurer` a retrouvée (rapport `pose`) ; le modèle et la référence sont ramenés
   sur une grille FINE, de la taille native de la silhouette de référence (bornée par `COTE_MAX`) : jamais plus
   fine que la référence, qui n'a pas de détail au-delà ;
2. la luminance du modèle est corrigée du gain de lumière global (même loi que `fidelite`) ;
3. l'intérieur commun est pavé de fenêtres carrées (`FENETRE` de la grille, pas d'une demi-fenêtre) ; une fenêtre
   n'est gardée que si elle est presque entièrement intérieure ;
4. les fenêtres sont classées par l'énergie haute fréquence de la RÉFÉRENCE (luminance moins son lissage d'un
   pixel) : la part `PART_DETAIL` la plus riche est celle où la référence montre du détail fin — doigts, ongles,
   coutures, mèches, fourrure, visage, quel que soit le sujet ;
5. dans chacune : corrélation des gradients fins (lissage d'un pixel) et rapport d'énergie haute fréquence
   modèle / référence. Un décalage d'un ou deux pixels de grille fine (caméra retrouvée à la fraction de pixel
   de 256 près, soit plusieurs pixels ici) suffit à annuler une corrélation de gradients fins : la corrélation
   est donc aussi lue au meilleur décalage entier dans ±`DECALAGE_MAX` pixels, ce qui mesure « le détail est-il
   là » séparément de « est-il exactement au même endroit ».

Sorties : médiane et 10e centile (les pires zones) de chaque grandeur sur les fenêtres de détail, et la liste des
fenêtres (boîte normalisée sur la grille, valeurs). Le module mesure ; il ne juge pas.

    python -m juge_3d.detail_local MODELE.glb REFERENCE.png [--rapport sortie.json] [--planche fenetres.png]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d import fidelite
from juge_3d import rendu as rendu_3d

SCHEMA = "aurora.juge-3d.detail-local.v1"
COTE_MAX = 1024          # grille fine : la silhouette de référence à sa taille native, bornée (mémoire du rendu ×3)
FENETRE = 1.0 / 16.0     # côté d'une fenêtre, en part de la grille (64 px à 1024 : une main entière, un visage)
COUVERTURE_FENETRE = 0.95
PART_DETAIL = 0.10       # part des fenêtres, les plus riches en détail fin de la référence, qui sont jugées
FENETRES_MINIMALES = 4
SIGMA_FIN = 1.0          # le détail fin est ce qu'un lissage d'un pixel de grille fine retire
DECALAGE_MAX = 3         # pixels de grille fine


def _modele(maillage: Any) -> Any:
    return maillage if isinstance(maillage, rendu_3d.ModeleTexture) else rendu_3d.charger(maillage)


def _camera(rapport_fidelite: dict[str, Any]) -> tuple[np.ndarray, str, float | None, float]:
    p = rapport_fidelite["pose"]
    distance = fidelite._distance(float(p.get("force_perspective") or 0.0))
    return (np.asarray(p["camera_depuis"], dtype=np.float64), p["verticale"], distance,
            float(p.get("roulis_deg") or 0.0))


def _gradients(l: np.ndarray, poids: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    gy, gx = np.gradient(fidelite._lisser(l, poids, SIGMA_FIN))
    return gx, gy


def _correlation(gxm: np.ndarray, gym: np.ndarray, gxr: np.ndarray, gyr: np.ndarray) -> float | None:
    produit = float((gxm * gxr + gym * gyr).sum())
    norme = float(np.sqrt((gxm ** 2 + gym ** 2).sum() * (gxr ** 2 + gyr ** 2).sum()))
    return produit / norme if norme > 0 else None


def mesurer(maillage: Any, reference_rgba: Any, rapport_fidelite: dict[str, Any] | None = None,
            planche: str | Path | None = None) -> dict[str, Any]:
    """Détail local du modèle contre la référence, sous la caméra de `rapport_fidelite` (retrouvée sinon)."""
    from scipy import ndimage

    sortie: dict[str, Any] = {"schema": SCHEMA, "mesurable": False}
    modele = _modele(maillage)
    if rapport_fidelite is None:
        rapport_fidelite = fidelite.mesurer(modele, reference_rgba, camera_libre=True)
    if not rapport_fidelite.get("pose") or "camera_depuis" not in rapport_fidelite["pose"]:
        sortie["motif"] = "caméra de la référence non retrouvée par le juge de fidélité"
        return sortie
    couleur_ref, alpha_ref, motif = fidelite.lire_reference(reference_rgba)
    if motif:
        sortie["motif"] = motif
        return sortie
    lignes, colonnes = np.nonzero(alpha_ref > 0.5)
    taille_ref = int(max(np.ptp(lignes), np.ptp(colonnes)) + 1)
    cote = int(min(COTE_MAX, taille_ref))
    sortie["grille"] = {"cote_px": cote, "taille_reference_px": taille_ref}
    position, verticale, distance, roulis = _camera(rapport_fidelite)
    vue, sur_grille = fidelite._vue_sur_grille(modele, position, verticale, cote, fidelite.SURECHANTILLONNAGE,
                                               distance, roulis)
    if sur_grille is None:
        sortie["motif"] = "le modèle ne couvre aucun pixel depuis cette caméra"
        return sortie
    cm, _, poids_m = sur_grille
    cr, _, poids_r = fidelite._ramener(couleur_ref, alpha_ref, alpha_ref, cote)
    interieur = (poids_m >= fidelite.INTERIEUR) & (poids_r >= fidelite.INTERIEUR)
    if interieur.sum() < fidelite.PIXELS_MINIMAUX:
        sortie["motif"] = "intérieur commun vide sur la grille fine"
        return sortie
    lumiere = fidelite._gain_de_lumiere(cm[interieur], cr[interieur])
    if lumiere["motif"] is None:
        cm = cm * lumiere["gain"]
    l_m = fidelite.lineaire_vers_lab(cm)[..., 0]
    l_r = fidelite.lineaire_vers_lab(cr)[..., 0]
    hf_m = l_m - fidelite._lisser(l_m, poids_m, SIGMA_FIN)
    hf_r = l_r - fidelite._lisser(l_r, poids_r, SIGMA_FIN)
    gxm, gym = _gradients(l_m, poids_m)
    gxr, gyr = _gradients(l_r, poids_r)
    # Loin des bords : le lissage d'un pixel lit deux pixels de part et d'autre.
    region = ndimage.binary_erosion(interieur, iterations=int(np.ceil(2 * SIGMA_FIN)) + 1 + DECALAGE_MAX)

    t = max(8, int(round(FENETRE * cote)))
    pas = max(1, t // 2)
    h, w = region.shape
    fenetres = []
    for y in range(0, h - t + 1, pas):
        for x in range(0, w - t + 1, pas):
            r = region[y:y + t, x:x + t]
            if r.mean() < COUVERTURE_FENETRE:
                continue
            e_r = float(np.mean(hf_r[y:y + t, x:x + t][r] ** 2))
            fenetres.append((e_r, y, x))
    if len(fenetres) < FENETRES_MINIMALES:
        sortie["motif"] = "moins de %d fenêtres entièrement intérieures" % FENETRES_MINIMALES
        return sortie
    fenetres.sort(reverse=True)
    n = max(FENETRES_MINIMALES, int(round(PART_DETAIL * len(fenetres))))
    choisies = fenetres[:n]
    lignes_sortie = []
    for e_r, y, x in choisies:
        sl = (slice(y, y + t), slice(x, x + t))
        r = region[sl]
        e_m = float(np.mean(hf_m[sl][r] ** 2))
        brut = _correlation(gxm[sl] * r, gym[sl] * r, gxr[sl] * r, gyr[sl] * r)
        meilleur = brut
        for dy in range(-DECALAGE_MAX, DECALAGE_MAX + 1):
            for dx in range(-DECALAGE_MAX, DECALAGE_MAX + 1):
                if not (dy or dx):
                    continue
                sm = (slice(y + dy, y + dy + t), slice(x + dx, x + dx + t))
                if sm[0].start < 0 or sm[1].start < 0 or sm[0].stop > h or sm[1].stop > w:
                    continue
                c = _correlation(gxm[sm] * r, gym[sm] * r, gxr[sl] * r, gyr[sl] * r)
                if c is not None and (meilleur is None or c > meilleur):
                    meilleur = c
        lignes_sortie.append({"boite": [round(x / w, 4), round(y / h, 4), round((x + t) / w, 4), round((y + t) / h, 4)],
                              "energie_reference": round(e_r, 5),
                              "rapport_hf": round(e_m / e_r, 4) if e_r > 0 else None,
                              "structure": None if brut is None else round(brut, 4),
                              "structure_recalee": None if meilleur is None else round(meilleur, 4)})

    def stats(cle: str) -> dict[str, float] | None:
        v = np.asarray([l[cle] for l in lignes_sortie if l[cle] is not None], dtype=float)
        if not len(v):
            return None
        return {"mediane": round(float(np.median(v)), 4), "centile_10": round(float(np.percentile(v, 10)), 4)}

    sortie.update({"mesurable": True, "fenetre_px": t, "fenetres_interieures": len(fenetres),
                   "fenetres_jugees": len(lignes_sortie),
                   "structure": stats("structure"), "structure_recalee": stats("structure_recalee"),
                   "rapport_hf": stats("rapport_hf"), "fenetres": lignes_sortie,
                   "lumiere_corrigee": lumiere["motif"] is None})
    if planche is not None:
        _planche(planche, cm, cr, poids_m, poids_r, lignes_sortie, t)
        sortie["planche"] = str(planche)
    return sortie


def _planche(chemin: str | Path, cm: np.ndarray, cr: np.ndarray, poids_m: np.ndarray, poids_r: np.ndarray,
             fenetres: list[dict[str, Any]], t: int) -> None:
    """Fenêtres jugées, référence à gauche et modèle à droite, rangées par structure recalée croissante."""
    from PIL import Image

    def srgb(c: np.ndarray, p: np.ndarray) -> np.ndarray:
        s = np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.clip(c, 0, None) ** (1 / 2.4) - 0.055)
        return (np.clip(s * (p[..., None] > 0.5) + (p[..., None] <= 0.5), 0, 1) * 255).astype(np.uint8)

    a, b = srgb(cr, poids_r), srgb(cm, poids_m)
    h, w = a.shape[:2]
    tri = sorted(fenetres, key=lambda f: (f["structure_recalee"] if f["structure_recalee"] is not None else -2))
    tuiles = []
    for f in tri[:24]:
        x0, y0 = int(round(f["boite"][0] * w)), int(round(f["boite"][1] * h))
        tuiles.append(np.concatenate([a[y0:y0 + t, x0:x0 + t], b[y0:y0 + t, x0:x0 + t]], 1))
    colonnes = 4
    while len(tuiles) % colonnes:
        tuiles.append(np.full_like(tuiles[0], 255))
    rangs = [np.concatenate(tuiles[i:i + colonnes], 1) for i in range(0, len(tuiles), colonnes)]
    image = Image.fromarray(np.concatenate(rangs, 0))
    image.resize((image.width * 2, image.height * 2), Image.NEAREST).save(chemin)


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="python -m juge_3d.detail_local", description=__doc__.split("\n")[0])
    a.add_argument("modele")
    a.add_argument("reference")
    a.add_argument("--rapport", default=None)
    a.add_argument("--planche", default=None)
    o = a.parse_args(sys.argv[1:] if arguments is None else arguments)
    r = mesurer(o.modele, o.reference, planche=o.planche)
    texte = json.dumps({k: v for k, v in r.items() if k != "fenetres"} if not o.rapport else r,
                       ensure_ascii=False, indent=1)
    if o.rapport:
        Path(o.rapport).write_text(texte)
    print(json.dumps({k: v for k, v in r.items() if k != "fenetres"}, ensure_ascii=False, indent=1))
    return 0 if r.get("mesurable") else 1


if __name__ == "__main__":
    raise SystemExit(main())
