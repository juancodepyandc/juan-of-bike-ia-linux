#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stablemotion_nettoyage — passe de correction physique d'un clip humanoïde par StableMotion, jugée avant adoption.

StableMotion (Mu et al., arXiv 2505.03154, code et poids MIT : github.com/Murrol/StableMotion) est un modèle de
diffusion (DiT, 36 M paramètres, AMASS à 20 images/s) entraîné sur des mouvements corrompus non appariés : il repère
lui-même les images défectueuses (canal d'étiquette, passe de détection) puis les repeint par inpainting en gardant
les bonnes (passe de réparation). Les défauts appris sont ceux des captures et des générations : pénétration du sol,
tremblement, patinage des pieds, sauts de pose.

Chaîne (aucune donnée de sujet, aucun nom d'articulation : la correspondance est topologique et géométrique) :
1. lecture du BVH, cinématique directe, 22 articulations rangées dans l'ordre de SMPL par la topologie d'un humanoïde
   (bassin à trois enfants : deux jambes de quatre os, un tronc qui porte cou-tête et deux bras de quatre os ;
   gauche et droite lus sur la géométrie du repos : la gauche est du côté haut × avant, l'avant donné par les pieds) ;
2. passage en Z vers le haut, mise à l'échelle du SMPL neutre (hauteur cheville-tête au repos), et rotations SMPL
   par cinématique inverse à torsion minimale : un os à un enfant prend la plus petite rotation qui aligne son
   segment de repos sur le segment mesuré, un os à plusieurs enfants l'alignement de Kabsch de ses segments ;
3. traits « globsmplrifke » du dépôt, par fenêtres de 5 s (la longueur d'entraînement), détection puis réparation ;
4. retour au squelette du clip : chaque segment garde sa longueur et prend la direction réparée ; la racine suit la
   trajectoire réparée ; BVH réécrit au gabarit de MoMask (même cinématique inverse que la voie vidéo) ;
5. le juge des sources mesure avant et après ; le clip réparé n'est adopté que s'il n'empire aucune mesure
   (défauts francs, pénétration, tremblement, glissement, saut de pose, temps en l'air des sauts) et en améliore une.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = "aurora.stablemotion-nettoyage.v1"
HAUT = np.array([0.0, 1.0, 0.0])          # vertical +Y : convention du BVH et de glTF 2.0
STABLEMOTION = Path(os.environ.get("AURORA_STABLEMOTION_HOME")
                    or Path.home() / ".local" / "share" / "auroraia" / "external" / "StableMotion")
POINT_DE_CONTROLE = os.environ.get("AURORA_STABLEMOTION_POIDS") or "save/stablemotion/ema001000000.pt"
CADENCE = 20.0                            # images/s : AMASS ré-échantillonné du modèle (args.json, data_dir *_20.0_fps*)
FENETRE = 100                             # images : longueur des extraits d'entraînement (umin_s = umax_s = 5 s à 20 i/s)
RECOUVREMENT = 20                         # images : fondu entre deux fenêtres (1 s : plus long que tout défaut corrigé)
SEUIL_DETECTION = 0.5                     # étiquette décodée au-dessus : image défectueuse (ProbDetTh du dépôt)
GRAINE = 10                               # graine du dépôt (args.json) : un même clip donne le même résultat
CANDIDATS = 5                             # réparations tirées par fenêtre (run_cleanup_selection : forward_rp_times)
EVALS_DETECTION = 25                      # bruits moyennés par détection rapide (run_cleanup_selection : eval_times)
# 22 premières articulations de SMPL : parent de chacune (smpl_neutral_nobetas_24J.npz, « parents »)
PARENTS_SMPL22 = [-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19]
PIEDS_SMPL = (7, 8, 10, 11)               # chevilles et orteils dans l'ordre de SMPL
TOLERANCE_MESURE = 1e-4                   # écart relatif en dessous duquel deux mesures sont égales (arrondi du juge)
TOLERANCE_SAUT_DEG = 1.0                  # ° : arrondi des angles écrits dans un BVH (même tolérance que les appuis)
EPS = 1e-9


def _tm():
    import transfert_mouvement as tm
    return tm


def _sm():
    from juge_3d import source_mouvement as sm
    return sm


# --------------------------------------------------------------------------------------------------------------------
# 1. correspondance topologique vers l'ordre de SMPL
# --------------------------------------------------------------------------------------------------------------------
def _enfants(parents: list[int]) -> list[list[int]]:
    return [[k for k, q in enumerate(parents) if q == j] for j in range(len(parents))]


def _sous_arbre(j: int, enfants: list[list[int]]) -> list[int]:
    out, pile = [j], list(enfants[j])
    while pile:
        k = pile.pop()
        out.append(k)
        pile.extend(enfants[k])
    return out


def _chaine(j: int, enfants: list[list[int]], n: int) -> list[int] | None:
    """Chaîne linéaire de `n` articulations à partir de j (chacune a un seul enfant, la dernière aucun)."""
    out = [j]
    while len(out) < n:
        if len(enfants[out[-1]]) != 1:
            return None
        out.append(enfants[out[-1]][0])
    return out if not enfants[out[-1]] else None


def correspondance_smpl(parents: list[int], repos: np.ndarray) -> tuple[list[int] | None, str | None]:
    """Indices du clip rangés dans l'ordre des 22 articulations de SMPL, ou (None, motif)."""
    if len(parents) != len(PARENTS_SMPL22):
        return None, "squelette de %d articulations : le modèle connaît le corps de SMPL (22)" % len(parents)
    enfants = _enfants(parents)
    racines = [j for j, p in enumerate(parents) if p < 0]
    if len(racines) != 1 or len(enfants[racines[0]]) != 3:
        return None, "racine absente ou sans trois enfants (deux jambes et un tronc)"
    r = racines[0]
    tailles = {c: len(_sous_arbre(c, enfants)) for c in enfants[r]}
    jambes = [c for c in enfants[r] if tailles[c] == 4]
    troncs = [c for c in enfants[r] if tailles[c] == 13]
    if len(jambes) != 2 or len(troncs) != 1:
        return None, "les enfants de la racine ne forment pas deux jambes de quatre os et un tronc"
    jb = [_chaine(c, enfants, 4) for c in jambes]
    t1 = troncs[0]
    if len(enfants[t1]) != 1 or len(enfants[enfants[t1][0]]) != 1:
        return None, "tronc sans trois vertèbres en chaîne"
    t2 = enfants[t1][0]
    t3 = enfants[t2][0]
    if len(enfants[t3]) != 3:
        return None, "la dernière vertèbre ne porte pas cou et deux bras"
    tailles3 = {c: len(_sous_arbre(c, enfants)) for c in enfants[t3]}
    cous = [c for c in enfants[t3] if tailles3[c] == 2]
    bras = [c for c in enfants[t3] if tailles3[c] == 4]
    if len(cous) != 1 or len(bras) != 2:
        return None, "la dernière vertèbre ne porte pas un cou-tête et deux bras de quatre os"
    cou = _chaine(cous[0], enfants, 2)
    br = [_chaine(c, enfants, 4) for c in bras]
    if None in jb or None in br or cou is None:
        return None, "un membre n'est pas une chaîne linéaire"
    repos = np.asarray(repos, dtype=np.float64)
    # avant : des chevilles vers les orteils au repos, à plat ; gauche : haut × avant (SMPL : Y haut, face +Z, gauche +X)
    avant = sum(repos[c[3]] - repos[c[2]] for c in jb)
    avant = avant - (avant @ HAUT) * HAUT
    if np.linalg.norm(avant) < EPS:
        return None, "pieds sans direction avant au repos"
    gauche = np.cross(HAUT, avant / np.linalg.norm(avant))

    def ordonner(paire: list[list[int]]) -> tuple[list[int], list[int]] | None:
        a, b = paire
        da, db = (repos[a[0]] - repos[r]) @ gauche, (repos[b[0]] - repos[r]) @ gauche
        if da * db >= 0:
            # les clavicules partent parfois du même point : le côté est alors lu sur le bout du membre
            da, db = (repos[a[-1]] - repos[r]) @ gauche, (repos[b[-1]] - repos[r]) @ gauche
            if da * db >= 0:
                return None
        return (a, b) if da > db else (b, a)

    oj, ob = ordonner(jb), ordonner(br)
    if oj is None or ob is None:
        return None, "gauche et droite indiscernables au repos"
    (jg, jd), (bg, bd) = oj, ob
    ordre = [r, jg[0], jd[0], t1, jg[1], jd[1], t2, jg[2], jd[2], t3, jg[3], jd[3], cou[0], bg[0], bd[0], cou[1],
             bg[1], bd[1], bg[2], bd[2], bg[3], bd[3]]
    # contrôle : l'ordre trouvé reproduit la hiérarchie de SMPL
    pos = {j: i for i, j in enumerate(ordre)}
    for i, j in enumerate(ordre):
        attendu = PARENTS_SMPL22[i]
        if (parents[j] < 0) != (attendu < 0) or (attendu >= 0 and pos.get(parents[j]) != attendu):
            return None, "hiérarchie incompatible avec SMPL à l'articulation %d" % j
    return ordre, None


# --------------------------------------------------------------------------------------------------------------------
# 2. rotations SMPL par cinématique inverse à torsion minimale
# --------------------------------------------------------------------------------------------------------------------
def _yz(p: np.ndarray) -> np.ndarray:
    """Y vers le haut → Z vers le haut (rotation de +90° autour de X : (x, y, z) → (x, −z, y))."""
    return np.stack([p[..., 0], -p[..., 2], p[..., 1]], axis=-1)


def _zy(p: np.ndarray) -> np.ndarray:
    return np.stack([p[..., 0], p[..., 2], -p[..., 1]], axis=-1)


def _arc(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Plus petite rotation (T,3,3) qui porte les directions a sur b (T,3)."""
    a = a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), EPS)
    b = b / np.maximum(np.linalg.norm(b, axis=-1, keepdims=True), EPS)
    v = np.cross(a, b)
    c = np.sum(a * b, -1)
    s = np.linalg.norm(v, axis=-1)
    k = np.zeros(a.shape[:-1] + (3, 3))
    k[..., 0, 1], k[..., 0, 2], k[..., 1, 2] = -v[..., 2], v[..., 1], -v[..., 0]
    k = k - np.swapaxes(k, -1, -2)
    f = np.where(s > 1e-8, (1 - c) / np.maximum(s * s, 1e-16), 0.5)
    r = np.eye(3) + k + (k @ k) * f[..., None, None]
    # directions opposées : demi-tour autour d'un axe perpendiculaire à a
    oppose = (s <= 1e-8) & (c < 0)
    if np.any(oppose):
        ax = np.cross(a[oppose], np.array([1.0, 0.0, 0.0]))
        petit = np.linalg.norm(ax, axis=-1) < 1e-6
        ax[petit] = np.cross(a[oppose][petit], np.array([0.0, 1.0, 0.0]))
        ax /= np.linalg.norm(ax, axis=-1, keepdims=True)
        r[oppose] = 2 * ax[:, :, None] * ax[:, None, :] - np.eye(3)
    return r


def _kabsch(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Rotation (T,3,3) qui aligne au mieux les directions a (K,3) sur b (T,K,3)."""
    a = a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), EPS)
    b = b / np.maximum(np.linalg.norm(b, axis=-1, keepdims=True), EPS)
    h = np.einsum("ki,tkj->tij", a, b)
    u, _, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(np.swapaxes(vt, -1, -2) @ np.swapaxes(u, -1, -2)))
    m = np.ones(u.shape[:-1])
    m[..., -1] = d
    return np.swapaxes(vt, -1, -2) @ (m[..., :, None] * np.swapaxes(u, -1, -2))


def _cinematique(globales: np.ndarray, j_repos: np.ndarray, parents: list[int], racine: np.ndarray) -> np.ndarray:
    """Positions (T,J,3) d'après les rotations monde (T,J,3,3) et le repos SMPL ; la racine à `racine` (T,3)."""
    t_n, j_n = globales.shape[:2]
    p = np.zeros((t_n, j_n, 3))
    p[:, 0] = racine
    for j in range(1, j_n):
        q = parents[j]
        p[:, j] = p[:, q] + np.einsum("tij,j->ti", globales[:, q], j_repos[j] - j_repos[q])
    return p


def rotations_smpl(cible: np.ndarray, j_repos: np.ndarray, parents24: list[int]) -> np.ndarray:
    """Rotations monde (T,24,3,3) qui portent le repos SMPL sur les 22 articulations `cible` (T,22,3), Z haut."""
    t_n = len(cible)
    enfants = _enfants(parents24[:22])
    g = np.tile(np.eye(3), (t_n, 24, 1, 1))
    for j in range(22):
        e = enfants[j]
        heritee = g[:, parents24[j]] if parents24[j] >= 0 else np.tile(np.eye(3), (t_n, 1, 1))
        if not e:
            g[:, j] = heritee                     # bout de membre : aucune mesure, rotation locale nulle
        elif len(e) == 1:
            de = np.einsum("tij,j->ti", heritee, j_repos[e[0]] - j_repos[j])
            g[:, j] = _arc(de, cible[:, e[0]] - cible[:, j]) @ heritee
        else:
            g[:, j] = _kabsch(np.stack([j_repos[k] - j_repos[j] for k in e]),
                              np.stack([cible[:, k] - cible[:, j] for k in e], axis=1))
    for j in (22, 23):                            # mains : rotation locale nulle sous le poignet
        g[:, j] = g[:, parents24[j]]
    return g


def _locales(g: np.ndarray, parents24: list[int]) -> np.ndarray:
    loc = g.copy()
    for j in range(1, g.shape[1]):
        loc[:, j] = np.swapaxes(g[:, parents24[j]], -1, -2) @ g[:, j]
    return loc


# --------------------------------------------------------------------------------------------------------------------
# 3. modèle : chargement, traits, détection et réparation
# --------------------------------------------------------------------------------------------------------------------
class Modele:
    def __init__(self, appareil: str = "cpu") -> None:
        import types
        import torch
        if str(STABLEMOTION) not in sys.path:
            sys.path.insert(0, str(STABLEMOTION))
        from utils.model_util import create_model_and_diffusion  # dépôt StableMotion
        from utils.normalizer import Normalizer
        from data_loaders.amasstools import globsmplrifke_feats as feats
        args = json.loads((STABLEMOTION / Path(POINT_DE_CONTROLE).parent / "args.json").read_text())
        self.args = types.SimpleNamespace(**args)
        self.torch = torch
        self.feats = feats
        if appareil == "auto":
            appareil = "cuda" if torch.cuda.is_available() else "cpu"
        self.appareil = appareil
        modele, self.diffusion = create_model_and_diffusion(self.args)
        etat = torch.load(str(STABLEMOTION / POINT_DE_CONTROLE), map_location="cpu")
        # poids EMA (ema_pytorch) : clés préfixées « ema_model. » ; les tampons inutilisés du dépôt restent ignorés
        etat = {k[len("ema_model."):]: v for k, v in etat.items() if k.startswith("ema_model.")}
        manquants = modele.load_state_dict(etat, strict=False).missing_keys
        if manquants:
            raise RuntimeError("poids StableMotion incomplets : %s" % manquants[:5])
        self.modele = modele.to(appareil).eval()
        self.norm = Normalizer(base_dir=str(STABLEMOTION / self.args.normalizer_dir))
        self.norm.add_label_channel()
        smpl = np.load(STABLEMOTION / "data_loaders" / "amasstools" / "smpl_neutral_nobetas_24J.npz")
        self.j_repos = np.asarray(smpl["J"], dtype=np.float64)
        self.parents24 = [int(x) for x in smpl["parents"]]

    # ---- traits d'une fenêtre (convention du chargeur AMASS du dépôt : articulations = FK + trans)
    def traits(self, g: np.ndarray, racine: np.ndarray) -> tuple[Any, dict[str, Any]]:
        torch = self.torch
        loc = _locales(g, self.parents24)
        poses = _matrice_vers_axe(loc[:, :22]).reshape(len(g), 66)
        joints = _cinematique(g, self.j_repos, self.parents24, racine)
        trans = racine - self.j_repos[0]
        d = {"poses": torch.tensor(poses, dtype=torch.float64), "trans": torch.tensor(trans, dtype=torch.float64),
             "joints": torch.tensor(joints, dtype=torch.float64)}
        x = self.feats.smpldata_to_alignglobsmplrifkefeats(d).to(torch.float32)
        # repère de la fenêtre, pour défaire la canonisation (sol, origine du plan, cap de la 1re image)
        cap = _cap_zyx(loc[0, 0])
        repere = {"sol": float(joints[:, :, 2].min()), "origine": joints[0, 0, :2].copy(), "cap": cap}
        return x, repere

    def decoder(self, x: Any, repere: dict[str, Any]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Traits (N,232) → (24 articulations (N,24,3), rotations monde (N,24,3,3), racine (N,3)) dans le repère du
        clip, par cinématique des rotations réparées."""
        d = self.feats.globsmplrifkefeats_to_smpldata(x)
        poses = d["poses"].detach().cpu().double().numpy().reshape(len(x), 22, 3)
        trans = d["trans"].detach().cpu().double().numpy()
        loc = np.tile(np.eye(3), (len(x), 24, 1, 1))
        loc[:, :22] = _axe_vers_matrice(poses)
        rz = _rot_z(repere["cap"])
        loc[:, 0] = rz @ loc[:, 0]
        g = loc.copy()
        for j in range(1, 24):
            g[:, j] = g[:, self.parents24[j]] @ loc[:, j]
        racine = np.einsum("ij,tj->ti", rz, np.c_[trans[:, :2], np.zeros(len(trans))])
        racine[:, :2] += repere["origine"]
        racine[:, 2] = trans[:, 2] + repere["sol"]
        # le chargeur place la racine à trans + J0 ; trans décodé est la racine elle-même (sol retiré)
        return _cinematique(g, self.j_repos, self.parents24, racine), g, racine

    def nettoyer(self, lots: list[Any], connues: list[np.ndarray] | None = None,
                 voie: str = "ensemble") -> list[dict[str, Any]]:
        """Détection puis réparation sur des fenêtres de traits (N_i,232), selon le dépôt (sample/fix_globsmpl.py).

        voie « ensemble » (celle des meilleurs résultats publiés, `--ensemble --enable_sits`, run_cleanup_selection) :
        détection rapide moyennée sur EVALS_DETECTION passes à un pas, CANDIDATS réparations tirées en parallèle
        avec inpainting doux (SITS : chaque image est repeinte à partir d'un pas de diffusion qui croît avec la
        confiance de la détection, donc sans bord net entre images gardées et images repeintes), puis le modèle
        réévalue chaque candidat et garde celui où il voit le moins d'images défectueuses.
        voie « simple » : une détection complète puis une réparation à masque net (`vanilla` du dépôt).
        `connues` : images de chaque fenêtre déjà réparées (recouvrement avec la fenêtre précédente) ; jamais
        repeintes, elles servent de contexte et deux fenêtres se raccordent sans fondu."""
        torch = self.torch
        torch.manual_seed(GRAINE)
        np.random.seed(GRAINE)
        n = [len(x) for x in lots]
        n_max = max(n)
        b = len(lots)
        dev = self.appareil
        x = torch.zeros(b, n_max, 233)
        for i, xi in enumerate(lots):
            x[i, :len(xi)] = self.norm(torch.cat([xi, torch.zeros(len(xi), 1)], -1))
        x = x.transpose(1, 2).to(dev)
        longueur = torch.tensor(n, device=dev)
        attention = (torch.arange(n_max, device=dev)[None] < longueur[:, None])
        c = x.shape[1]
        connu = torch.zeros(b, n_max, dtype=torch.bool)
        if connues is not None:
            for i, ci in enumerate(connues):
                if ci is not None:
                    connu[i, :len(ci)] = torch.as_tensor(ci)
        connu = connu.to(dev)

        def kw_detection(mouvement: Any, rep: int = 1) -> dict[str, Any]:
            entree = mouvement.clone()
            entree[:, -1] = 1.0                     # canal d'étiquette corrompu : c'est lui que le modèle repeint
            garde = torch.ones_like(entree).bool()
            garde[:, -1] = False
            att, lon = attention.repeat(rep, 1), longueur.repeat(rep)
            return {"y": {"inpainting_mask": garde, "inpainted_motion": entree},
                    "inpaint_cond": (~garde) & att.unsqueeze(-2), "length": lon, "attention_mask": att}

        def kw_reparation(mauvaises: Any, rep: int = 1) -> dict[str, Any]:
            garde = (~mauvaises).unsqueeze(1).expand(-1, c, -1).clone()
            garde[:, -1] = True
            entree = x.repeat(rep, 1, 1).clone()
            entree[:, -1] = -1.0
            att, lon = attention.repeat(rep, 1), longueur.repeat(rep)
            return {"y": {"inpainting_mask": garde, "inpainted_motion": entree},
                    "inpaint_cond": (~garde) & att.unsqueeze(-2), "length": lon, "attention_mask": att}

        def etiquette_rapide(kw: dict[str, Any], nb: int) -> Any:
            """Canal d'étiquette prédit en un pas (t = dernier pas), moyenné sur `nb` bruits (dépôt : eval_times)."""
            t = torch.full((nb,), self.args.diffusion_steps - 1, device=dev)
            somme = 0
            for _ in range(EVALS_DETECTION):
                bruit = torch.randn_like(kw["y"]["inpainted_motion"])
                xx = torch.where(kw["inpaint_cond"], bruit, kw["y"]["inpainted_motion"])
                somme = somme + self.modele(xx, t, **kw)
            return somme / EVALS_DETECTION

        def dilater(etiq: Any, lon: Any) -> Any:
            m = etiq.clone()
            m[:, 1:] |= etiq[:, :-1]
            m[:, :-1] |= etiq[:, 1:]
            for i, li in enumerate(lon.tolist()):
                m[i, li - 1:] = False
            return m

        echantillon = self.diffusion.p_sample_loop
        with torch.no_grad():
            if voie == "simple":
                det = echantillon(self.modele, (b, c, n_max), clip_denoised=False, model_kwargs=kw_detection(x),
                                  progress=False)
                etiq = (self.norm.inverse(det.transpose(1, 2).cpu())[..., -1] > SEUIL_DETECTION).to(dev)
                mauvaises = dilater(etiq, longueur) & ~connu
                kw = kw_reparation(mauvaises)
                fix = echantillon(self.modele, (b, c, n_max), clip_denoised=False, model_kwargs=kw, progress=False,
                                  init_image=kw["y"]["inpainted_motion"])
            else:
                k = CANDIDATS
                kwd = kw_detection(x.repeat(k, 1, 1), k)
                brut = etiquette_rapide(kwd, b * k)
                etiq = (self.norm.inverse(brut.transpose(1, 2).cpu())[..., -1] > SEUIL_DETECTION).to(dev)
                mauvaises_k = dilater(etiq, longueur.repeat(k)) & ~connu.repeat(k, 1)
                kw = kw_reparation(mauvaises_k, k)
                # SITS : pas de départ par image d'après la confiance (étiquette normalisée −1 sûre … +1 défectueuse)
                ts = torch.clip(brut[:, [-1]] + 0.5, 0.0, 1.0)
                ts = torch.ceil(torch.sin(ts * torch.pi * 0.5) * self.args.diffusion_steps).long()
                ts = ts.expand(-1, c, -1).clone()
                ts[connu.repeat(k, 1).unsqueeze(1).expand(-1, c, -1)] = 0     # images connues : jamais repeintes
                fix_k = echantillon(self.modele, (b * k, c, n_max), clip_denoised=False, model_kwargs=kw,
                                    progress=False, init_image=kw["y"]["inpainted_motion"], soft_inpaint_ts=ts)
                # auto-évaluation : le modèle relit chaque candidat ; on garde celui où il voit le moins de défauts
                note = etiquette_rapide(kw_detection(fix_k, k), b * k)[:, -1]
                note = ((note > 0.0) & attention.repeat(k, 1)).sum(-1).reshape(k, b)
                choix = torch.argmin(note, dim=0)
                fix = fix_k.reshape(k, b, c, n_max)[choix, torch.arange(b, device=dev)]
                mauvaises = mauvaises_k.reshape(k, b, n_max)[choix, torch.arange(b, device=dev)]
        sortie = self.norm.inverse(fix.transpose(1, 2).cpu())[..., :-1]
        return [{"traits": sortie[i, :li], "mauvaises": mauvaises[i, :li].cpu().numpy().astype(bool)}
                for i, li in enumerate(n)]


def _axe_vers_matrice(v: np.ndarray) -> np.ndarray:
    th = np.linalg.norm(v, axis=-1, keepdims=True)
    k = v / np.maximum(th, EPS)
    kx = np.zeros(v.shape[:-1] + (3, 3))
    kx[..., 0, 1], kx[..., 0, 2], kx[..., 1, 2] = -k[..., 2], k[..., 1], -k[..., 0]
    kx = kx - np.swapaxes(kx, -1, -2)
    s, c = np.sin(th)[..., None], np.cos(th)[..., None]
    return np.eye(3) + s * kx + (1 - c) * (kx @ kx)


def _matrice_vers_axe(r: np.ndarray) -> np.ndarray:
    from scipy.spatial.transform import Rotation
    forme = r.shape[:-2]
    return Rotation.from_matrix(r.reshape(-1, 3, 3)).as_rotvec().reshape(forme + (3,))


def _cap_zyx(r: np.ndarray) -> float:
    """Angle autour de Z de la décomposition ZYX (même convention que matrix_to_euler_angles(…, "ZYX"))."""
    return float(np.arctan2(r[1, 0], r[0, 0]))


def _rot_z(a: float) -> np.ndarray:
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


# --------------------------------------------------------------------------------------------------------------------
# 4. clip complet
# --------------------------------------------------------------------------------------------------------------------
def _fenetres(n: int) -> list[tuple[int, int]]:
    if n <= FENETRE:
        return [(0, n)]
    pas = FENETRE - RECOUVREMENT
    debuts = list(range(0, n - FENETRE + 1, pas))
    if debuts[-1] + FENETRE < n:
        debuts.append(n - FENETRE)
    return [(d, d + FENETRE) for d in debuts]


def _reechantillonner(p: np.ndarray, pas: float, cible: float) -> np.ndarray:
    t = np.arange(len(p)) * pas
    tn = np.arange(0.0, t[-1] + 1e-9, 1.0 / cible)
    plat = p.reshape(len(p), -1)
    return np.stack([np.interp(tn, t, plat[:, k]) for k in range(plat.shape[1])], 1).reshape((len(tn),) + p.shape[1:])


def reparer_positions(pos: np.ndarray, parents: list[int], repos: np.ndarray, modele: Modele, *,
                      sans_diffusion: bool = False, voie: str = "ensemble") -> dict[str, Any]:
    """Positions (T,22,3) Y haut à 20 images/s → positions réparées au même squelette (mêmes longueurs de segments)."""
    ordre, motif = correspondance_smpl(parents, repos)
    if ordre is None:
        return {"ok": False, "motif": motif}
    p = pos[:, ordre]
    r = np.asarray(repos, dtype=np.float64)[ordre]
    j = modele.j_repos
    # échelle : hauteur cheville → tête au repos (SMPL neutre / clip)
    h_smpl = j[15, 1] - min(j[7, 1], j[8, 1])
    h_clip = (r[15] - r[[7, 8]].min(0)) @ HAUT
    if h_clip <= EPS:
        return {"ok": False, "motif": "squelette sans hauteur au repos"}
    s = float(h_smpl / h_clip)
    cible = _yz(p * s)
    g = rotations_smpl(cible, j, modele.parents24)
    fen = _fenetres(len(p))
    smpl = np.zeros((len(p), 24, 3))
    mauvaises = np.zeros(len(p), bool)
    fait = 0                                       # images déjà réparées (fenêtres précédentes)
    for a, b in fen:
        gw, rw = g[a:b].copy(), cible[a:b, 0].copy()
        connues = np.zeros(b - a, bool)
        if fait > a:
            # recouvrement : la fenêtre part des images déjà réparées, gardées telles quelles
            connues[:fait - a] = True
            gw[:fait - a], rw[:fait - a] = g_rep[a:fait], r_rep[a:fait]
        x, rep = modele.traits(gw, rw)
        if sans_diffusion:
            ri = {"traits": x, "mauvaises": np.zeros(len(x), bool)}
        else:
            ri = modele.nettoyer([x], [connues], voie=voie)[0]
        q, gq, rq = modele.decoder(ri["traits"], rep)
        if fait == 0:
            g_rep, r_rep = np.zeros_like(g), np.zeros_like(cible[:, 0])
        k = max(fait - a, 0)
        smpl[a + k:b], g_rep[a + k:b], r_rep[a + k:b] = q[k:], gq[k:], rq[k:]
        mauvaises[a:b] |= ri["mauvaises"]
        fait = b
    # retour au squelette du clip : la CORRECTION est transférée, pas la pose SMPL. Chaque segment du clip tourne de
    # la plus petite rotation qui porte son segment SMPL d'entrée sur son segment SMPL réparé, et garde sa longueur ;
    # la racine se déplace du déplacement réparé. Un squelette aux proportions éloignées de SMPL (bassin, clavicules
    # alignés par Kabsch) est ainsi rendu tel quel là où rien n'est repeint.
    entree = _zy(_cinematique(g, j, modele.parents24, cible[:, 0])[:, :22]) / s
    f = _zy(smpl[:, :22]) / s
    sortie = np.zeros_like(p)
    sortie[:, 0] = p[:, 0] + (f[:, 0] - entree[:, 0])
    for i in range(1, 22):
        q = PARENTS_SMPL22[i]
        rot = _arc(entree[:, i] - entree[:, q], f[:, i] - f[:, q])
        sortie[:, i] = sortie[:, q] + np.einsum("tij,tj->ti", rot, p[:, i] - p[:, q])
    inverse = np.empty(22, int)
    inverse[np.asarray(ordre)] = np.arange(22)
    return {"ok": True, "positions": sortie[:, inverse], "positions_smpl": sortie, "echelle": s,
            "images_reparees": int(mauvaises.sum()), "part_reparee": round(float(mauvaises.mean()), 4),
            "fenetres": len(fen)}


def temps_en_l_air(pos: np.ndarray, parents: list[int], repos: np.ndarray, pas: float) -> float | None:
    """Part des images où aucun pied ne touche le sol (sol et tolérance de contact des appuis)."""
    import appuis_mouvement as am
    ordre, _ = correspondance_smpl(parents, repos)
    if ordre is None:
        return None
    h = float(np.ptp(np.asarray(repos) @ HAUT))
    sol = _sm().hauteur_du_sol(pos, pas, h)
    pieds = pos[:, [ordre[k] for k in PIEDS_SMPL]] @ HAUT
    return round(float((pieds.min(1) > sol + am.CONTACT * h).mean()), 4)


def _resume(m: dict[str, Any], air: float | None) -> dict[str, Any]:
    import appuis_mouvement as am
    r = am._resume(m)
    r["temps_en_l_air"] = air
    return r


def _pire(avant: dict[str, Any], apres: dict[str, Any]) -> list[str]:
    """Mesures que le candidat empire (ensemble de défauts francs, pénétration, tremblement, glissement, saut, air)."""
    pires = []
    if set(apres["francs"]) - set(avant["francs"]):
        pires.append("défauts francs nouveaux : %s" % sorted(set(apres["francs"]) - set(avant["francs"])))
    for cle in ("penetration_max_sur_taille", "tremblement", "glissement_tailles_s", "glissement_p95_tailles_s"):
        a, b = avant.get(cle), apres.get(cle)
        if a is not None and b is not None and b > a * (1 + TOLERANCE_MESURE) + TOLERANCE_MESURE:
            pires.append("%s %.5f → %.5f" % (cle, a, b))
    a, b = avant.get("saut_max_deg"), apres.get("saut_max_deg")
    if a is not None and b is not None and b > a + TOLERANCE_SAUT_DEG:
        pires.append("saut_max_deg %.1f → %.1f" % (a, b))
    a, b = avant.get("temps_en_l_air"), apres.get("temps_en_l_air")
    if a is not None and b is not None and b < a - TOLERANCE_MESURE:
        # un saut aplati est un mouvement perdu, même si le sol est mieux tenu
        pires.append("temps_en_l_air %.4f → %.4f (saut écrasé)" % (a, b))
    return pires


def _meilleur(avant: dict[str, Any], apres: dict[str, Any]) -> list[str]:
    mieux = []
    if set(avant["francs"]) - set(apres["francs"]):
        mieux.append("défauts francs levés : %s" % sorted(set(avant["francs"]) - set(apres["francs"])))
    for cle in ("penetration_max_sur_taille", "tremblement", "glissement_tailles_s", "glissement_p95_tailles_s"):
        a, b = avant.get(cle), apres.get(cle)
        if a is not None and b is not None and b < a * (1 - TOLERANCE_MESURE) - TOLERANCE_MESURE:
            mieux.append("%s %.5f → %.5f" % (cle, a, b))
    return mieux


def _kabsch_variable(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Rotation (T,3,3) qui aligne au mieux les directions a (T,K,3) sur b (T,K,3), image par image."""
    a = a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), EPS)
    b = b / np.maximum(np.linalg.norm(b, axis=-1, keepdims=True), EPS)
    h = np.einsum("tki,tkj->tij", a, b)
    u, _, vt = np.linalg.svd(h)
    v, ut = np.swapaxes(vt, -1, -2), np.swapaxes(u, -1, -2)
    m = np.ones(u.shape[:-1])
    m[..., -1] = np.sign(np.linalg.det(v @ ut))
    return v @ (m[..., :, None] * ut)


def ecrire_sur_squelette(b: dict[str, Any], rotations: np.ndarray, positions: np.ndarray, nouvelles: np.ndarray,
                         sortie: Path, pas_s: float) -> None:
    """Réécrit le BVH `b` pour que ses articulations passent par `nouvelles` (T,J,3), segments de longueurs du BVH.

    Chaque articulation garde la rotation de la source (`rotations` monde, `positions`, mêmes images), corrigée de
    la plus petite rotation qui porte son segment prédit sur le segment voulu (alignement de Kabsch quand elle a
    plusieurs enfants) : la torsion de la source est conservée, et un clip inchangé est réécrit à l'identique."""
    tm = _tm()
    import mouvement_source as ms
    parents = list(b["parents"])
    enfants = _enfants(parents)
    loc = tm.locales_depuis_monde(rotations, parents)
    w = np.empty_like(rotations)
    for j in tm.ordre_parent_d_abord(parents):
        q = parents[j]
        heritee = rotations[:, j] if q < 0 else w[:, q] @ loc[:, j]
        e = enfants[j]
        if not e:
            w[:, j] = heritee
            continue
        # direction de chaque segment enfant sous la rotation héritée, et direction voulue
        dec = [np.asarray(b["decalages"][k], dtype=np.float64) for k in e]
        predit = np.stack([np.einsum("tij,j->ti", heritee, d) for d in dec], axis=1)
        voulu = np.stack([nouvelles[:, k] - nouvelles[:, j] for k in e], axis=1)
        if len(e) == 1:
            w[:, j] = tm.arc_minimal(predit[:, 0], voulu[:, 0]) @ heritee
        else:
            w[:, j] = _kabsch_variable(predit, voulu) @ heritee
    racine = parents.index(-1)
    ms.ecrire_bvh(b, tm.locales_depuis_monde(w, parents), nouvelles[:, racine], sortie, pas_s=pas_s)


def calculer_reparation(pos: np.ndarray, pas: float, parents: list[int], repos: np.ndarray, modele: Modele, *,
                        voie: str = "ensemble", sans_diffusion: bool = False) -> dict[str, Any]:
    """Partie lourde (le modèle) : positions réparées aux instants de la source. Rend {ok, nouvelles, rep, …}."""
    out: dict[str, Any] = {"ok": False}
    pos20 = pos
    if abs(pas - 1.0 / CADENCE) > 1e-6:
        pos20 = _reechantillonner(pos, pas, CADENCE)
        out["reechantillonne"] = "%.3f → %.0f images/s pour le modèle ; correction rendue à la cadence source" % (
            1.0 / pas, CADENCE)
    rep = reparer_positions(pos20, parents, repos, modele, sans_diffusion=sans_diffusion, voie=voie)
    if not rep.get("ok"):
        out["motif"] = rep.get("motif")
        return out
    out["reparation"] = {k: v for k, v in rep.items() if k not in ("positions", "positions_smpl", "ok")}
    if not sans_diffusion and rep["images_reparees"] == 0:
        out["motif"] = "aucune image jugée défectueuse par le modèle : clip laissé tel quel"
        return out
    if pos20 is not pos:
        # la correction (et non le clip) est rejouée sur les instants de la source : une image non repeinte reste
        # exactement la sienne, et le juge compare deux clips à la même cadence
        t20 = np.arange(len(pos20)) / CADENCE
        ts = np.arange(len(pos)) * pas
        delta = (rep["positions"] - pos20).reshape(len(pos20), -1)
        nouvelles = pos + np.stack([np.interp(ts, t20, delta[:, k]) for k in range(delta.shape[1])],
                                   1).reshape(pos.shape)
    else:
        nouvelles = rep["positions"]
    out.update({"ok": True, "nouvelles": nouvelles, "rep": rep})
    return out


def enregistrer_reparation(r: dict[str, Any], chemin: Path) -> None:
    """Réparation calculée ailleurs (machine distante) : npz des positions + json des informations."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    info = {k: v for k, v in r.items() if k not in ("nouvelles", "rep")}
    if r.get("ok"):
        np.savez_compressed(chemin.with_suffix(".npz"), nouvelles=r["nouvelles"],
                            positions_smpl=r["rep"]["positions_smpl"])
    chemin.with_suffix(".json").write_text(json.dumps(info, ensure_ascii=False, default=str), encoding="utf-8")


def lire_reparation(chemin: Path) -> dict[str, Any] | None:
    j = chemin.with_suffix(".json")
    if not j.is_file():
        return None
    r = json.loads(j.read_text(encoding="utf-8"))
    if r.get("ok"):
        z = np.load(chemin.with_suffix(".npz"))
        r["nouvelles"] = z["nouvelles"]
        r["rep"] = {"positions_smpl": z["positions_smpl"], **r.get("reparation", {})}
    return r


def phrase_de_la_demande(chemin: str | Path) -> str | None:
    """Phrase anglaise de la demande qui a produit ce clip : actions.json écrit par mouvement_source à la racine de
    la demande (« texte_en »), cherché dans les dossiers parents."""
    for d in list(Path(chemin).resolve().parents)[:5]:
        f = d / "actions.json"
        if f.is_file():
            try:
                t = json.loads(f.read_text(encoding="utf-8")).get("texte_en")
            except (OSError, ValueError):
                return None
            return t if isinstance(t, str) and t.strip() else None
    return None


def _livre(bvh: Path, appuis: bool, cible: Path) -> tuple[Path, dict[str, Any], dict[str, Any] | None]:
    """Ce que la chaîne livrerait de `bvh` : le BVH aux appuis plantés s'ils sont adoptés, sinon le BVH lui-même ;
    avec son résumé de mesures (temps en l'air compris) et le rapport des appuis."""
    tm, sm = _tm(), _sm()
    ap = None
    livre = bvh
    if appuis:
        import appuis_mouvement as am
        ap = am.nettoyer_appuis(bvh, cible)
        if ap.get("adopte") and ap.get("sortie"):
            livre = Path(ap["sortie"])
    b = tm.lire_bvh(livre)
    c = tm.cinematique_bvh(b)
    resume = _resume(sm.mesurer(livre), temps_en_l_air(c["positions"], list(b["parents"]), c["positions_repos"],
                                                       float(b["pas_s"])))
    return livre, resume, ({k: ap.get(k) for k in ("adopte", "motif", "sortie")} if ap else None)


def nettoyer_bvh(chemin: str | Path, sortie: str | Path, *, modele: Modele | None = None, appareil: str = "cpu",
                 sans_diffusion: bool = False, ecrire_bvh: Any = None, appuis: bool = True,
                 voie: str = "ensemble", phrase: str | None = None,
                 reparation: dict[str, Any] | None = None) -> dict[str, Any]:
    """BVH humanoïde → BVH réparé par StableMotion, adopté seulement s'il n'empire aucune mesure du juge.

    `appuis` (par défaut) : on compare ce que la chaîne livre — les appuis plantés de la source contre les appuis
    plantés du clip réparé — puisque la pose des pieds au sol passe après cette étape dans tous les parcours.
    `phrase` (anglais) : le modèle peut prendre un geste voulu pour un défaut et le remplacer (banc du 06/12/2026 :
    une révérence entière repeinte, la tête déplacée de 16 cm) ; le clip réparé doit alors rester au moins aussi
    proche de la phrase de la demande selon l'évaluateur texte↔mouvement de HumanML3D (juge_3d.phrase_mouvement).
    Sans phrase connue, le garde est dit absent dans le rapport."""
    tm, sm = _tm(), _sm()
    sortie = Path(sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    rapport: dict[str, Any] = {"schema": SCHEMA, "source": str(chemin), "sortie": None, "fait": False,
                               "adopte": False, "motif": None}
    t0 = time.time()
    try:
        b = tm.lire_bvh(chemin)
    except (OSError, ValueError) as exc:
        rapport["motif"] = "BVH illisible : %s" % exc
        return rapport
    cin = tm.cinematique_bvh(b)
    pos, repos, parents, pas = cin["positions"], cin["positions_repos"], list(b["parents"]), float(b["pas_s"])
    if len(pos) < 3 or not pas > 0:
        rapport["motif"] = "clip trop court"
        return rapport
    ordre, motif = correspondance_smpl(parents, repos)
    if ordre is None:
        rapport["motif"] = motif
        return rapport
    base, rapport["avant"], rapport["appuis_avant"] = _livre(Path(chemin), appuis, sortie.with_name(sortie.stem + "_source_appuis.bvh"))
    if reparation is None:
        reparation = calculer_reparation(pos, pas, parents, repos, modele or Modele(appareil), voie=voie,
                                         sans_diffusion=sans_diffusion)
    rapport["voie"] = voie
    rapport.update({k: v for k, v in reparation.items() if k in ("reechantillonne", "reparation", "motif")})
    if not reparation.get("ok"):
        return rapport
    rep, nouvelles = reparation["rep"], reparation["nouvelles"]
    candidat = sortie.with_name(sortie.stem + "_candidat.bvh")
    if ecrire_bvh is not None:
        ecrit = ecrire_bvh(rep["positions_smpl"], candidat)
        if not ecrit.get("ok"):
            rapport["motif"] = ecrit.get("motif")
            return rapport
    else:
        ecrire_sur_squelette(b, cin["rotations"], cin["positions"], nouvelles, candidat, pas)
    rapport["fait"] = True
    livre, apres, rapport["appuis_apres"] = _livre(candidat, appuis, sortie.with_name(sortie.stem + "_candidat_appuis.bvh"))
    rapport["apres"] = apres
    pires, mieux = _pire(rapport["avant"], apres), _meilleur(rapport["avant"], apres)
    phrase = phrase or phrase_de_la_demande(chemin)
    if phrase and not pires:
        from juge_3d import phrase_mouvement as pm
        c = pm.classer_par_la_phrase({"avant": str(base), "apres": str(livre)}, phrase)
        rapport["phrase"] = {"texte": phrase, **{k: c.get(k) for k in ("mesurable", "distance", "motif")}}
        if not c.get("mesurable"):
            pires.append("phrase non mesurable : %s" % c.get("motif"))
        elif c["distance"]["apres"] > c["distance"]["avant"]:
            pires.append("s'éloigne de la phrase « %s » (%.3f → %.3f)" % (phrase, c["distance"]["avant"],
                                                                         c["distance"]["apres"]))
    elif not phrase:
        rapport["phrase"] = {"texte": None, "motif": "aucune phrase de demande connue : sens du geste non vérifié"}
    rapport["empire"], rapport["ameliore"] = pires, mieux
    if pires:
        rapport["motif"] = "refusé : " + " ; ".join(pires)
    elif not mieux:
        rapport["motif"] = "refusé : aucune mesure améliorée"
    else:
        import shutil
        shutil.copyfile(livre, sortie)
        rapport["adopte"] = True
        rapport["sortie"] = str(sortie)
    rapport["livre_sans_stablemotion"] = str(base)
    rapport["duree_s"] = round(time.time() - t0, 1)
    (sortie.with_suffix(".stablemotion.json")).write_text(json.dumps(rapport, ensure_ascii=False, indent=1,
                                                                     default=str), encoding="utf-8")
    return rapport


def banc(fichiers: list[str], dossier: str | Path, *, appareil: str = "cpu", sans_diffusion: bool = False,
         voie: str = "ensemble", reparer_seulement: bool = False, reparations: str | Path | None = None) -> dict:
    """Banc. `reparer_seulement` : seule la partie lourde (positions réparées en npz), pour une machine distante ;
    `reparations` : dossier de ces npz, relus ici à la place du modèle (écriture et juges sur le poste)."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    modele = None if reparations else Modele(appareil)
    lignes = []
    racine = Path(os.path.commonpath([str(Path(f).parent) for f in fichiers])) if fichiers else Path(".")
    for f in fichiers:
        # nom aplati depuis la racine commune : deux demandes ont des clips de même nom
        nom = Path(f).relative_to(racine).with_suffix("").as_posix().replace("/", "__") + "_stablemotion.bvh"
        if reparer_seulement:
            tm = _tm()
            try:
                b = tm.lire_bvh(f)
                cin = tm.cinematique_bvh(b)
                ordre, motif = correspondance_smpl(list(b["parents"]), cin["positions_repos"])
                r = (calculer_reparation(cin["positions"], float(b["pas_s"]), list(b["parents"]),
                                         cin["positions_repos"], modele, voie=voie, sans_diffusion=sans_diffusion)
                     if ordre is not None else {"ok": False, "motif": motif})
            except Exception as exc:  # noqa: BLE001
                r = {"ok": False, "motif": "%s: %s" % (type(exc).__name__, exc)}
            enregistrer_reparation(r, dossier / Path(nom).with_suffix(""))
            print(json.dumps({"source": Path(f).name, "ok": r.get("ok"), "motif": r.get("motif")},
                             ensure_ascii=False), flush=True)
            continue
        try:
            pre = lire_reparation(Path(reparations) / Path(nom).with_suffix("")) if reparations else None
            if reparations and pre is None:
                raise FileNotFoundError("réparation absente du dossier %s" % reparations)
            r = nettoyer_bvh(f, dossier / nom, modele=modele, sans_diffusion=sans_diffusion, voie=voie,
                             reparation=pre)
        except Exception as exc:  # noqa: BLE001 - une source en échec est rapportée, le banc continue
            r = {"source": f, "fait": False, "adopte": False, "motif": "%s: %s" % (type(exc).__name__, exc)}
        lignes.append({k: r.get(k) for k in ("source", "fait", "adopte", "motif", "avant", "apres", "reparation",
                                             "empire", "ameliore", "appuis_avant", "appuis_apres", "phrase")})
        print(json.dumps({"source": Path(f).name, "adopte": r.get("adopte"), "motif": r.get("motif")},
                         ensure_ascii=False), flush=True)
    if reparer_seulement:
        return {"reparer_seulement": True, "fichiers": len(fichiers)}
    faits = [x for x in lignes if x["fait"]]

    def med(cle: str, cote: str) -> float | None:
        v = [x[cote][cle] for x in faits if x.get(cote) and x[cote].get(cle) is not None]
        return round(float(np.median(v)), 5) if v else None

    bilan = {"schema": SCHEMA + ".banc", "fichiers": len(lignes), "faits": len(faits),
             "adoptes": sum(1 for x in lignes if x["adopte"]), "sans_diffusion": sans_diffusion, "voie": voie,
             "medianes": {c: {"avant": med(c, "avant"), "apres": med(c, "apres")}
                          for c in ("penetration_max_sur_taille", "tremblement", "glissement_tailles_s",
                                    "glissement_p95_tailles_s", "saut_max_deg", "temps_en_l_air")},
             "lignes": lignes}
    (dossier / "banc.json").write_text(json.dumps(bilan, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return bilan


def main(arguments: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("sources", nargs="+", help="BVH, ou dossiers de BVH")
    ap.add_argument("--sortie", required=True, help="dossier de sortie")
    ap.add_argument("--appareil", default="auto", help="auto : la carte graphique si elle est là")
    ap.add_argument("--sans-diffusion", action="store_true", help="aller-retour seul (contrôle de la conversion)")
    ap.add_argument("--voie", choices=("ensemble", "simple"), default="ensemble")
    ap.add_argument("--reparer-seulement", action="store_true", help="partie lourde seule (machine distante)")
    ap.add_argument("--reparations", default=None, help="dossier des réparations calculées ailleurs")
    a = ap.parse_args(arguments)
    fichiers = []
    for s in a.sources:
        p = Path(s)
        fichiers += sorted(str(x) for x in p.rglob("*.bvh")
                           # l'autre convention de matrice qu'écrit mouvement_source n'est pas un candidat (appuis)
                           if not x.name.endswith("_rotations_t.bvh")) if p.is_dir() else [str(p)]
    bilan = banc(fichiers, a.sortie, appareil=a.appareil, sans_diffusion=a.sans_diffusion, voie=a.voie,
                 reparer_seulement=a.reparer_seulement, reparations=a.reparations)
    print(json.dumps({k: v for k, v in bilan.items() if k != "lignes"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
