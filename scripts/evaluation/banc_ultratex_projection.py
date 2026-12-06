#!/usr/bin/env python3
"""Banc : les six vues d'albédo d'UltraTex, reprojetées sur le maillage, améliorent-elles le modèle, vue par vue ?

Pourquoi (06/12/2026) : UltraTex (MIT) rend six vues d'albédo à 2048 depuis le G-buffer du maillage
(`ultratex_entree.preparer`) ; rien ne les ramenait encore sur la texture. Ce banc les reporte, puis juge le résultat
contre les SEULES images qui font foi (la référence et les vues de contrôle données), jamais contre les vues
d'UltraTex elles-mêmes (ce serait se juger soi-même).

Caméras : exactes, celles du G-buffer. Les poses `pose/00k.npy` (caméra → monde, OpenGL, repère Blender, maillage
centré sur sa boîte et ramené à une diagonale 1) donnent la direction et la verticale ; repassées en glTF
(x, z, −y), et la distance en rayons de l'objet (`distance × diagonale / rayon`). Le détourage de chaque vue est la
couverture du G-buffer (`position/00k.webp`, alpha), à la taille de la tuile. La sortie d'UltraTex est une grille
2 × 3 (vues 0 à 5 en lignes).

Règle d'adoption (celle du banc de super-résolution, `banc_super_resolution_vues.comparer`) : aucune vue de contrôle
ne perd au-delà du bruit (structure −0,001, ΔE +0,3) et l'accord global monte. Le détail local
(`juge_3d.detail_local`) est mesuré en plus sur la référence, avant et après.

    python scripts/evaluation/banc_ultratex_projection.py MODELE.glb GBUFFER/ SORTIE/ ULTRATEX.png \
        --rapport-entree ultratex_entree.json --vue face:REF.png --vue dos:VUE.png:0,0,-1 ...
    python scripts/evaluation/banc_ultratex_projection.py MODELE.glb GBUFFER/ SORTIE/ --rapport-entree ultratex_entree.json --verifier-cameras

`--verifier-cameras` vérifie, avant toute génération, que le moteur de la projection redonne sous ces caméras les
PROPRES vues d'albédo du G-buffer (recouvrement ≈ 1, écart de couleur de quelques niveaux) ; sinon les caméras (ou
leur sens) sont fausses.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE / "application" / "python-services"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

VUES = 6
GRILLE = (2, 3)
GLTF_DEPUIS_BLENDER = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]])


def cameras(gbuffer: Path, normalisation: dict[str, Any], rayon: float) -> list[dict[str, Any]]:
    """Caméras du juge (direction depuis le centre, verticale nommée et roulis, distance en rayons) des six poses du
    G-buffer. Le juge ne nomme que les verticales Y et Z : on prend celle qui n'est pas parallèle au regard (vues
    du dessus et du dessous : Z), puis le roulis qui ramène son « droite » sur celui de la pose."""
    from juge_3d import rendu

    sortie = []
    for k in range(VUES):
        pose = np.load(gbuffer / "pose" / ("%03d.npy" % k))
        position = GLTF_DEPUIS_BLENDER @ pose[:, 3]
        droite_pose = GLTF_DEPUIS_BLENDER @ pose[:, 0]
        depuis = position / np.linalg.norm(position)
        verticale = max(("Y", "Z"), key=lambda n: np.linalg.norm(np.cross(depuis, rendu._verticale(n))))
        _, droite, haut = rendu.axes_de_camera(depuis, verticale, 0.0)
        roulis = float(np.degrees(np.arctan2(droite_pose @ haut, droite_pose @ droite)))
        distance = float(np.linalg.norm(position)) * float(normalisation["diagonale"])
        _, d2, h2 = rendu.axes_de_camera(depuis, verticale, roulis)
        assert np.allclose(d2, droite_pose, atol=1e-6) and np.allclose(h2, GLTF_DEPUIS_BLENDER @ pose[:, 1], atol=1e-6)
        sortie.append({"depuis": depuis.round(9).tolist(), "verticale": verticale, "roulis_deg": round(roulis, 6),
                       "distance_relative": round(distance / rayon, 6)})
    return sortie


def tuiles(grille_png: Path | None, gbuffer: Path, source: str = "albedo") -> list[np.ndarray]:
    """Les six vues RGBA : couleurs de la grille d'UltraTex (ou du G-buffer), alpha = couverture du G-buffer."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    grille = np.asarray(Image.open(grille_png).convert("RGB")) if grille_png else None
    vues = []
    for k in range(VUES):
        couverture = Image.open(gbuffer / "position" / ("%03d.webp" % k)).convert("RGBA")
        if grille is not None:
            h, w = grille.shape[0] // GRILLE[0], grille.shape[1] // GRILLE[1]
            ligne, colonne = divmod(k, GRILLE[1])
            rgb = grille[ligne * h:(ligne + 1) * h, colonne * w:(colonne + 1) * w]
        else:
            rgb = np.asarray(Image.open(gbuffer / source / ("%03d.webp" % k)).convert("RGB"))
        alpha = np.asarray(couverture.resize((rgb.shape[1], rgb.shape[0]), Image.BILINEAR))[..., 3]
        rgba = np.dstack([rgb, alpha]).astype(np.uint8)
        rgba[alpha == 0, :3] = 0
        vues.append(rgba)
    return vues


def _vues_controle(specs: list[str]) -> list[dict[str, Any]]:
    vues = []
    for i, s in enumerate(specs):
        m = s.split(":")
        camera = None
        if len(m) > 2:
            camera = {"depuis": [float(t) for t in m[2].split(",")], "verticale": "Y", "roulis_deg": 0.0,
                      "distance_relative": None, "chercher": True}
        elif i:
            raise SystemExit("seule la première vue (la référence) peut omettre sa direction : %r" % s)
        # Le banc de super-résolution attend aussi une image agrandie : ici, l'origine fait les deux.
        vues.append({"nom": m[0], "origine": m[1], "agrandie": m[1], "camera": camera})
    return vues


def verifier_cameras(glb: Path, gbuffer: Path, cams: list[dict[str, Any]], cote: int = 1024) -> list[dict[str, Any]]:
    """Le moteur de la projection (`texture_reference_hd._rendre_dans_la_vue`), sous les caméras calculées, doit
    redonner les vues d'albédo du G-buffer : recouvrement des silhouettes et écart moyen de couleur (sRGB, sur 255).

    On n'utilise pas ici le juge de fidélité : il affine encore la pose et la lumière (06/12/2026 : élévation
    −7,5° retrouvée sur la face, structure 0,71 pour une caméra pourtant exacte), alors que ce test vérifie la
    caméra telle que la projection va l'employer. Mesuré le 06/12/2026 sur le personnage : recouvrement 0,994 à
    0,998, écart 1,3 à 3,6 sur les six vues."""
    import texture_reference_hd as thd
    from juge_3d import rendu
    from PIL import Image

    modele = rendu.charger(glb)
    sortie = []
    for k, (cam, img) in enumerate(zip(cams, tuiles(None, gbuffer))):
        img = np.asarray(Image.fromarray(img).resize((cote, cote), Image.BILINEAR))
        alpha = img[..., 3] > 127
        r = thd._rendre_dans_la_vue(modele, cam, alpha.shape, alpha.astype(float))
        commun = r["couvert"] & alpha
        albedo = thd._lineaire_vers_srgb(r["albedo"]) * 255.0
        sortie.append({"vue": k, "recouvrement": round(float(commun.sum() / (r["couvert"] | alpha).sum()), 4),
                       "ecart_couleur": round(float(np.abs(albedo[commun] - img[..., :3][commun]).mean()), 2)})
        print(json.dumps(sortie[-1]), flush=True)
    return sortie


def main(arguments: list[str] | None = None) -> int:
    import banc_super_resolution_vues as banc
    import texture_reference_hd as thd
    from juge_3d import rendu

    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("modele")
    a.add_argument("gbuffer")
    a.add_argument("sortie")
    a.add_argument("ultratex", nargs="?", help="grille 2 × 3 rendue par UltraTex (absente avec --verifier-cameras)")
    a.add_argument("--rapport-entree", required=True, help="ultratex_entree.json (normalisation du maillage)")
    a.add_argument("--vue", action="append", default=[], metavar="NOM:IMAGE[:X,Y,Z]")
    a.add_argument("--verifier-cameras", action="store_true")
    o = a.parse_args(arguments)
    glb, gbuffer, dossier = Path(o.modele), Path(o.gbuffer), Path(o.sortie)
    dossier.mkdir(parents=True, exist_ok=True)
    normalisation = json.loads(Path(o.rapport_entree).read_text())["normalisation"]
    cams = cameras(gbuffer, normalisation, rendu.charger(glb).rayon())
    rapport: dict[str, Any] = {"schema": "aurora.banc-ultratex-projection.v1", "modele": str(glb),
                               "gbuffer": str(gbuffer), "ultratex": o.ultratex, "cameras": cams}
    fichier = dossier / "rapport.json"

    def ecrire() -> None:
        fichier.write_text(json.dumps(rapport, ensure_ascii=False, indent=1, default=str))

    if o.verifier_cameras:
        rapport["verification_cameras"] = verifier_cameras(glb, gbuffer, cams)
        ecrire()
        return 0
    if not o.ultratex or not o.vue:
        raise SystemExit("ULTRATEX.png et au moins une --vue de contrôle sont requis")
    controle = _vues_controle(o.vue)
    rapport["vues_controle"] = controle
    rapport["avant"] = banc.juger(glb, controle)
    ecrire()
    vues = [thd.Vue(img, dict(cam), "ultratex_%d" % k) for k, (img, cam) in enumerate(zip(tuiles(Path(o.ultratex), gbuffer), cams))]
    apres_glb = dossier / ("%s_ultratex.glb" % glb.stem)
    t0 = time.time()
    r = thd.projeter_controle(glb, vues, apres_glb)
    rapport["projection"] = {"ecrit": apres_glb.is_file(), "duree_s": round(time.time() - t0, 1),
                             "controle": r.get("controle"), "pannes": r.get("pannes")}
    ecrire()
    if not apres_glb.is_file():
        rapport["decision"] = {"issue": "refuse", "motif": "projection non écrite"}
        ecrire()
        return 1
    rapport["apres"] = banc.juger(apres_glb, controle)
    comp = banc.comparer(rapport["avant"], rapport["apres"])
    rapport["comparaison"] = comp
    from juge_3d import detail_local

    ref = controle[0]["origine"]
    rapport["detail_local"] = {cle: {k: v for k, v in detail_local.mesurer(g, ref).items() if k != "fenetres"}
                               for cle, g in (("avant", glb), ("apres", apres_glb))}
    rapport["decision"] = {"issue": "adopte" if comp["adopte"] else "refuse"}
    ecrire()
    rendus = dossier / "rendus_f3d"
    rendus.mkdir(exist_ok=True)
    rapport["rendus_f3d"] = {"avant": banc.planches(glb, rendus), "apres": banc.planches(apres_glb, rendus)}
    ecrire()
    print(json.dumps({"decision": rapport["decision"], "comparaison": comp}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
