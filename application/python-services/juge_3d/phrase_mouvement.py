"""Le mouvement suit-il la phrase ? Mesuré par l'évaluateur texte↔mouvement de HumanML3D, avec sa propre fiabilité.

05/12/2026. Constat sur le disque de Juan : sur les 5 demandes du banc du 28/11, le respect de la phrase vaut
« non jugé » partout (le juge de vision sur planche, juge_3d.source_mouvement.juger_phrase, n'a jamais rendu de
verdict, et sa fiabilité n'a jamais été mesurée). Le choix de la source se faisait donc sur la seule qualité
physique : un mouvement propre qui ne fait pas ce qui est demandé pouvait gagner.

L'instrument de référence de la discipline est l'évaluateur de Guo et al. (« Generating Diverse and Natural 3D Human
Motions from Text », CVPR 2022) : un encodeur de texte et un encodeur de mouvement entraînés par contraste sur
HumanML3D, qui placent une phrase et un mouvement dans le même espace de 512 dimensions. Toutes les publications
texte→mouvement depuis s'y mesurent (R-précision, « MM-Dist ») : MoMask, MotionStreamer, HY-Motion. Ce module
l'emploie tel que publié, par le code de MoMask lui-même (momask_plongements.py, lancé dans son environnement).

Mesures :
- `distances` : distance euclidienne entre chaque mouvement et chaque phrase (la « MM-Dist » publiée ; HumanML3D
  vrai : 2,97 en moyenne sur la base de test, MoMask 2,96 — Guo et al. 2024, tableau 1).
- `rang` d'une phrase pour un mouvement parmi un ensemble de phrases (la R-précision publiée en est la moyenne,
  rang 1 à 3 parmi 32).
- `fiabilite` : sur un banc de demandes (un mouvement choisi par demande), la matrice mouvement × phrase ; le juge
  SÉPARE si chaque mouvement est plus proche de sa phrase que de toutes les autres plus souvent que le hasard ne le
  permet (test exact de rang : probabilité d'au moins k rangs 1 sur n parmi m phrases au hasard < 5 %). Un juge qui ne
  sépare pas ne conclut rien : ses distances classent, elles ne prouvent pas.

Le squelette doit être humanoïde à 22 articulations aux noms du gabarit de MoMask (sorties de MoMask,
MotionStreamer converti, HY-Motion converti : tous passent par visualization/joints2bvh.py) : sinon « non mesurable »,
dit. Un clip est rééchantillonné à 20 images/s (cadence de HumanML3D) et vu sur ses 196 premières images au plus
(protocole de l'évaluateur) ; c'est rendu dans `limites`.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

import numpy as np

SCHEMA = "aurora.juge-3d.phrase-mouvement.v1"

CADENCE = 20.0                      # images/s : cadence de HumanML3D (Guo et al. 2022)
MAX_IMAGES = 196                    # images : longueur maximale vue par l'évaluateur
# Gabarit BVH de MoMask (visualization/data/template.bvh), dans l'ordre du fichier, et l'ordre SMPL attendu par la
# préparation de HumanML3D (joints2bvh.re_order_inv)
GABARIT = ["Hips", "LeftUpLeg", "LeftLeg", "LeftFoot", "LeftToe", "RightUpLeg", "RightLeg", "RightFoot", "RightToe",
           "Spine", "Spine1", "Spine2", "Neck", "Head", "LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand",
           "RightShoulder", "RightArm", "RightForeArm", "RightHand"]
REORDRE_INV = [0, 1, 5, 9, 2, 6, 10, 3, 7, 11, 4, 8, 12, 14, 18, 13, 15, 19, 16, 20, 17, 21]
RISQUE_HASARD = 0.05                # risque du test exact de séparation (convention statistique usuelle)

EXTERNES = Path.home() / ".local" / "share" / "auroraia" / "external"
MOMASK = Path(os.environ.get("AURORA_MOMASK_HOME") or EXTERNES / "momask-codes")
MOMASK_ENV = os.environ.get("AURORA_MOMASK_ENV") or "momask"
CONDA = Path(os.environ.get("AURORA_MOMASK_CONDA") or Path.home() / ".local" / "opt" / "miniforge3" / "bin" / "conda")
FICHIERS_EVALUATEUR = (
    "checkpoints/t2m/text_mot_match/model/finest.tar",
    "checkpoints/t2m/Comp_v6_KLD005/opt.txt",
    "checkpoints/t2m/Comp_v6_KLD005/meta/mean.npy",
    "checkpoints/t2m/Comp_v6_KLD005/meta/std.npy",
    "glove/our_vab_data.npy",
    "glove/our_vab_words.pkl",
    "glove/our_vab_idx.pkl",
)


class NonMesurable(ValueError):
    pass


def positions_humanml3d(chemin: str | Path) -> tuple[np.ndarray, list[str]]:
    """Positions (T, 22, 3) en mètres, ordre SMPL, à 20 images/s, d'un BVH au gabarit de MoMask. Lève NonMesurable."""
    from juge_3d import source_mouvement as sm
    try:
        s = sm.lire(chemin)
    except sm.SourceIllisible as exc:
        raise NonMesurable(str(exc)) from exc
    index = {n: i for i, n in enumerate(s["noms"])}
    manquants = [n for n in GABARIT if n not in index]
    if manquants:
        raise NonMesurable("squelette hors du gabarit de HumanML3D (manquent : %s)" % ", ".join(manquants[:6]))
    pos = s["positions"][:, [index[n] for n in GABARIT]][:, REORDRE_INV]
    limites = []
    pas = float(s["pas_s"])
    t = np.arange(len(pos)) * pas
    if abs(1.0 / pas - CADENCE) > 1e-3:
        tn = np.arange(0.0, t[-1] + 1e-9, 1.0 / CADENCE)
        pos = np.stack([np.stack([np.interp(tn, t, pos[:, j, k]) for k in range(3)], axis=1)
                        for j in range(pos.shape[1])], axis=1)
        limites.append("rééchantillonné de %.1f à %.0f images/s (interpolation linéaire des positions)"
                       % (1.0 / pas, CADENCE))
    if len(pos) > MAX_IMAGES:
        limites.append("l'évaluateur voit les %d premières images sur %d (%.1f s sur %.1f s)"
                       % (MAX_IMAGES, len(pos), MAX_IMAGES / CADENCE, len(pos) / CADENCE))
    return pos.astype(np.float32), limites


class EvaluateurMoMask:
    """L'évaluateur de HumanML3D par le code de MoMask, dans son environnement conda."""

    nom = "humanml3d_guo2022"

    def __init__(self, appareil: str = "cpu"):
        self.appareil = appareil

    def disponible(self) -> tuple[bool, str]:
        manquants = [f for f in FICHIERS_EVALUATEUR if not (MOMASK / f).is_file()]
        if manquants:
            return False, ("évaluateur de HumanML3D absent de %s (manquent : %s ; prepare/download_evaluator.sh et "
                           "prepare/download_glove.sh de MoMask les installent)" % (MOMASK, ", ".join(manquants)))
        if not CONDA.is_file():
            return False, "conda introuvable (%s)" % CONDA
        return True, ""

    def plonger(self, mouvements: dict[str, np.ndarray], textes: list[str]) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="aurora_phrase_") as d:
            d = Path(d)
            spec = {"mouvements": [], "textes": list(textes), "sortie": str(d / "sortie.json"),
                    "appareil": self.appareil}
            for k, (i, p) in enumerate(mouvements.items()):
                f = d / ("m%d.npy" % k)
                np.save(f, p)
                spec["mouvements"].append({"id": i, "npy": str(f)})
            (d / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
            prog = Path(__file__).resolve().parent.parent / "momask_plongements.py"
            env = dict(os.environ, PYTHONPATH=str(MOMASK), CUDA_VISIBLE_DEVICES=os.environ.get(
                "CUDA_VISIBLE_DEVICES", "" if self.appareil == "cpu" else "0"))
            p = subprocess.run([str(CONDA), "run", "--no-capture-output", "-n", MOMASK_ENV, "python", str(prog),
                                "--spec", str(d / "spec.json")], cwd=str(MOMASK), env=env, capture_output=True,
                               text=True, timeout=1800)
            f = d / "sortie.json"
            if not f.is_file():
                return {"ok": False, "motif": "l'évaluateur n'a rien écrit (code %d) : %s"
                                              % (p.returncode, (p.stderr or p.stdout)[-1500:])}
            return json.loads(f.read_text(encoding="utf-8"))


def _p_au_moins(k: int, n: int, m: int) -> float:
    """Probabilité d'au moins k rangs 1 sur n mouvements quand chacun choisit sa phrase au hasard parmi m."""
    p = 1.0 / m
    return float(sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1)))


def mesurer(bvhs: dict[str, str | Path], textes: list[str], evaluateur: Any | None = None) -> dict[str, Any]:
    """Distances (mouvement × phrase) et rangs. `bvhs` : id → chemin. Rend aussi les mouvements non mesurables."""
    evaluateur = evaluateur or EvaluateurMoMask()
    rapport: dict[str, Any] = {"schema": SCHEMA, "evaluateur": getattr(evaluateur, "nom", None), "mesurable": False,
                               "motif": None, "textes": list(textes), "non_mesurables": {}, "limites": {}}
    ok, pourquoi = evaluateur.disponible()
    if not ok:
        rapport["motif"] = pourquoi
        return rapport
    positions = {}
    for i, b in bvhs.items():
        try:
            positions[i], rapport["limites"][i] = positions_humanml3d(b)
        except NonMesurable as exc:
            rapport["non_mesurables"][i] = str(exc)
    if not positions or not textes:
        rapport["motif"] = "aucun mouvement mesurable" if not positions else "aucune phrase"
        return rapport
    r = evaluateur.plonger(positions, list(textes))
    if not r.get("ok"):
        rapport["motif"] = r.get("motif")
        return rapport
    t = np.asarray(r["textes"], dtype=np.float64)
    distances, rangs = {}, {}
    for i, e in r["mouvements"].items():
        d = np.linalg.norm(t - np.asarray(e, dtype=np.float64)[None], axis=1)
        distances[i] = [round(float(x), 4) for x in d]
        ordre = np.argsort(d, kind="stable")
        rangs[i] = [int(np.nonzero(ordre == k)[0][0]) + 1 for k in range(len(textes))]
    rapport.update({"mesurable": True, "distances": distances, "rangs": rangs, "jetons": r.get("jetons"),
                    "images_utilisees": r.get("images_utilisees")})
    return rapport


def fiabilite(mouvement_de_la_demande: dict[str, str | Path], texte_de_la_demande: dict[str, str],
              evaluateur: Any | None = None) -> dict[str, Any]:
    """Le juge sépare-t-il les demandes ? Chaque mouvement contre toutes les phrases du banc : le rang de SA phrase.
    Sépare si le nombre de rangs 1 est improbable au hasard (test exact, RISQUE_HASARD)."""
    ids = [d for d in mouvement_de_la_demande if d in texte_de_la_demande]
    textes = [texte_de_la_demande[d] for d in ids]
    m = mesurer({d: mouvement_de_la_demande[d] for d in ids}, textes, evaluateur)
    out: dict[str, Any] = {"schema": SCHEMA + ".fiabilite", "demandes": ids, "mesure": m, "separe": False,
                           "motif": m.get("motif")}
    if not m.get("mesurable"):
        return out
    rangs_propres = {d: m["rangs"][d][k] for k, d in enumerate(ids) if d in m["rangs"]}
    n, nb = len(rangs_propres), len(textes)
    k = sum(1 for v in rangs_propres.values() if v == 1)
    p = _p_au_moins(k, n, nb) if n and nb > 1 else 1.0
    out.update({"rangs_propres": rangs_propres, "rangs_1": k, "mouvements": n, "phrases": nb,
                "p_hasard": round(p, 5), "separe": bool(n >= 2 and nb >= 2 and p < RISQUE_HASARD)})
    out["motif"] = None if out["separe"] else (
        "%d rang(s) 1 sur %d parmi %d phrases : probabilité %.3f au hasard (il faut moins de %.2f)"
        % (k, n, nb, p, RISQUE_HASARD))
    return out


def classer_par_la_phrase(bvhs: dict[str, str | Path], texte: str, evaluateur: Any | None = None) -> dict[str, Any]:
    """Distance de chaque candidat à la phrase demandée (plus petite = plus fidèle), et son rang parmi les candidats."""
    m = mesurer(bvhs, [texte], evaluateur)
    if not m.get("mesurable"):
        return {"mesurable": False, "motif": m.get("motif"), "non_mesurables": m.get("non_mesurables")}
    d = {i: v[0] for i, v in m["distances"].items()}
    ordre = sorted(d, key=lambda i: d[i])
    return {"mesurable": True, "evaluateur": m["evaluateur"], "distance": d,
            "rang": {i: k + 1 for k, i in enumerate(ordre)}, "non_mesurables": m["non_mesurables"],
            "limites": m["limites"], "jetons": (m.get("jetons") or [None])[0]}


def main(arguments: list[str] | None = None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="distance texte↔mouvement (évaluateur de HumanML3D)")
    p.add_argument("--texte", action="append", required=True)
    p.add_argument("bvh", nargs="+")
    p.add_argument("--appareil", default="cpu")
    a = p.parse_args(arguments)
    r = mesurer({Path(b).stem: b for b in a.bvh}, a.texte, EvaluateurMoMask(a.appareil))
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r.get("mesurable") else 1


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    raise SystemExit(main())
