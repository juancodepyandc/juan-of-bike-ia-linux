"""Moteur de raffinage de forme UltraShape-1.0, exécuté dans son environnement à part.

Ce fichier tourne sous le Python de `~/.local/share/auroraia/envs/ultrashape` (appelé par `raffinage_ultrashape.py`,
jamais importé par le pipeline). Il charge le code d'UltraShape-1.0 SANS le modifier et remplace trois dépendances
natives que la carte (RTX 5070 Ti, Blackwell sm_120) et l'environnement n'ont pas, par des équivalents exacts :

1. `flash_attn.flash_attn_varlen_func` (attention croisée à longueurs variables du DiT, quand le masque d'image a du
   remplissage) : la même attention, séquence par séquence, par `torch.nn.functional.scaled_dot_product_attention`.
   Mathématiquement identique (softmax(QKᵀ/√d)·V sur les seuls jetons valides) ; seule la vitesse diffère.
2. `cubvh.sparse_marching_cubes` (extraction de la surface à la résolution d'octree) : l'extracteur du VAE est
   remplacé, par le point d'extension que le code prévoit (`pipeline.vae.surface_extractor`), par les marching cubes
   de scikit-image (Lewiner 2003) appliqués tranche par tranche sur les seuls cubes dont les huit coins sont
   connus — la règle même de `get_sparse_valid_voxels` d'UltraShape. Les sommets des plans partagés entre deux
   tranches sont identiques au bit près (même interpolation des mêmes valeurs) et sont soudés.
3. `jaxtyping` (annotations de types seulement) : des noms indiçables sans effet.

L'encodeur d'image DINOv2-large est construit depuis sa configuration (architecture publiée de
facebook/dinov2-large) : ses poids sont dans le point de contrôle d'UltraShape (`conditioner`, chargé en strict),
rien n'est téléchargé. Le chargement strict refuse toute configuration fausse.

Sortie : un GLB raffiné et un rapport JSON (`aurora.ultrashape-moteur.v1`) avec les réglages réellement employés,
la durée, la mémoire de la carte, l'orientation mesurée. Toute impossibilité est rendue avec son motif.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import types
from pathlib import Path

SCHEMA = "aurora.ultrashape-moteur.v1"

# Architecture publiée de facebook/dinov2-large (Oquab et al. 2023, ViT-L/14) ; la résolution d'entrée est fixée
# par la configuration d'UltraShape (image_size 1022), les plongements de position sont interpolés par DINOv2.
DINOV2_LARGE = {
    "model_type": "dinov2", "hidden_size": 1024, "num_hidden_layers": 24, "num_attention_heads": 16,
    "mlp_ratio": 4, "patch_size": 14, "image_size": 518, "num_channels": 3, "qkv_bias": True,
    "layerscale_value": 1.0, "drop_path_rate": 0.0, "use_swiglu_ffn": False, "hidden_act": "gelu",
    "layer_norm_eps": 1e-6, "hidden_dropout_prob": 0.0, "attention_probs_dropout_prob": 0.0,
    "initializer_range": 0.02,
}
TRANCHE = 64          # plans de la grille par tranche des marching cubes (≈ 270 Mo par tranche à 1025²)


def attention_varlen(q, k, v, cu_seqlens_q, cu_seqlens_k, max_seqlen_q=None, max_seqlen_k=None,
                     dropout_p=0.0, softmax_scale=None, causal=False, **_):
    """Même contrat que `flash_attn.flash_attn_varlen_func` (jetons empilés (total, têtes, d), bornes cumulées) :
    softmax(QKᵀ·échelle)·V séquence par séquence, par la SDPA de PyTorch."""
    import torch
    import torch.nn.functional as F

    if dropout_p:
        raise ValueError("substitut de flash_attn : dropout non pris en charge (inférence seulement)")
    sortie = torch.empty_like(q)
    cq, ck = cu_seqlens_q.tolist(), cu_seqlens_k.tolist()
    for i in range(len(cq) - 1):
        qi = q[cq[i]:cq[i + 1]].transpose(0, 1)[None]
        ki = k[ck[i]:ck[i + 1]].transpose(0, 1)[None]
        vi = v[ck[i]:ck[i + 1]].transpose(0, 1)[None]
        o = F.scaled_dot_product_attention(qi, ki, vi, is_causal=causal, scale=softmax_scale)
        sortie[cq[i]:cq[i + 1]] = o[0].transpose(0, 1)
    return sortie


def _substituts() -> None:
    # transformers, diffusers et xformers sondent `flash_attn` à l'import : ils sont chargés AVANT l'injection, ils
    # constatent son absence (vraie) et ne l'emploient jamais ; seul le DiT d'UltraShape l'importe, par son nom.
    import diffusers.models.attention  # noqa: F401
    import transformers  # noqa: F401
    try:
        import xformers.ops  # noqa: F401
    except ImportError:
        pass

    cubvh = types.ModuleType("cubvh")

    def _absent(*_a, **_k):
        raise RuntimeError("cubvh absent : l'extracteur par tranches d'Aurora doit être employé")

    cubvh.sparse_marching_cubes = _absent
    sys.modules.setdefault("cubvh", cubvh)

    jt = types.ModuleType("jaxtyping")

    class _Annotation:
        def __class_getitem__(cls, _):
            return cls

    for nom in ("Bool", "Complex", "Float", "Inexact", "Int", "Integer", "Num", "Shaped", "UInt"):
        setattr(jt, nom, type(nom, (_Annotation,), {}))
    sys.modules.setdefault("jaxtyping", jt)

    # Le substitut n'est visible que le temps d'importer le DiT d'UltraShape (qui lie le nom à l'import), puis il
    # est retiré : transformers et diffusers sondent `flash_attn` paresseusement et doivent le voir absent. Sa
    # spécification sans distribution installée le fait de toute façon juger indisponible par leurs sondes.
    import importlib.machinery

    fa = types.ModuleType("flash_attn")
    fa.__spec__ = importlib.machinery.ModuleSpec("flash_attn", None)
    fa.flash_attn_varlen_func = attention_varlen
    sys.modules["flash_attn"] = fa
    try:
        import ultrashape.models.denoisers.dit_mask  # noqa: F401
    finally:
        sys.modules.pop("flash_attn", None)


def indices_vers_boite(indices, forme_grille, bbox_min, bbox_size):
    """Indices (fractionnaires) de la grille décodée → coordonnées dans la boîte.

    La grille finale de FlashVDM n'a pas `octree_resolution` intervalles : sa première résolution est arrondie
    à un multiple de 4 moins 1 (63), puis doublée, soit 1 008 intervalles pour une demande de 1 024
    (`FlashVDMVolumeDecoding.__call__`), chaque niveau étant `bbox_min + i · bbox_size / profondeur`. L'extracteur
    d'origine divise par `octree_resolution + 1` : l'objet sortait rétréci de 1,6 % vers le coin `bbox_min`
    (mesuré le 05/12/2026 sur le fauteuil : centre décalé de −0,018, étendue × 0,979 dans le repère normalisé).
    La taille réelle de la grille, `forme − 1` intervalles, donne la correspondance exacte."""
    import numpy as np

    intervalles = np.asarray(forme_grille[-3:], dtype=np.float64) - 1.0
    return np.asarray(indices, dtype=np.float64) / intervalles * np.asarray(bbox_size) + np.asarray(bbox_min)


def recaler_grille_supposee(sommets, intervalles_supposes, intervalles_reels, bbox_min):
    """Corrige, dans le repère normalisé, des sommets convertis avec `intervalles_supposes` au lieu des
    `intervalles_reels` de la grille (sorties produites avant `indices_vers_boite`) : transformation affine exacte
    autour de `bbox_min`."""
    import numpy as np

    b = np.asarray(bbox_min, dtype=np.float64)
    return b + (np.asarray(sommets, dtype=np.float64) - b) * (intervalles_supposes / intervalles_reels)


def resolution_finale_flashvdm(octree_resolution: int, min_resolution: int = 63, mini_grid_num: int = 4) -> int:
    """Nombre d'intervalles de la grille finale de `FlashVDMVolumeDecoding` pour une demande donnée (même calcul)."""
    resolutions = []
    r = octree_resolution
    if r < min_resolution:
        resolutions.append(r)
    while r >= min_resolution:
        resolutions.append(r)
        r = r // 2
    resolutions.reverse()
    premiere = round(resolutions[0] / mini_grid_num) * mini_grid_num - 1
    return premiere * 2 ** (len(resolutions) - 1)


def _extracteur_par_tranches(base):
    """Sous-classe de l'extracteur d'UltraShape : marching cubes de scikit-image, tranche par tranche."""
    import numpy as np
    import torch
    from skimage import measure

    class TranchesMC(base):
        def run(self, grid_logit, *, mc_level, bounds, octree_resolution, **kwargs):
            n = int(grid_logit.shape[0])
            sommets, faces, decalage = [], [], 0
            for debut in range(0, n - 1, TRANCHE):
                fin = min(debut + TRANCHE, n - 1)
                bloc = grid_logit[debut:fin + 1].detach().float().cpu().numpy()
                connu = np.isfinite(bloc)
                cube = (connu[:-1, :-1, :-1] & connu[1:, :-1, :-1] & connu[:-1, 1:, :-1] & connu[:-1, :-1, 1:]
                        & connu[:-1, 1:, 1:] & connu[1:, :-1, 1:] & connu[1:, 1:, :-1] & connu[1:, 1:, 1:])
                if not cube.any():
                    continue
                bas, haut = np.nanmin(bloc), np.nanmax(bloc)
                if not (bas < mc_level < haut):
                    continue
                # Les inconnues sont remplies d'une valeur quelconque, puis les triangles des cubes dont un coin
                # était inconnu sont retirés : la règle exacte d'UltraShape (`get_sparse_valid_voxels`). Le masque
                # de scikit-image ne la reproduit pas (mesuré le 05/12/2026 : arêtes libres aux plans de tranche
                # et nappe parasite au bord de la bande décodée).
                valeurs = np.where(connu, bloc, haut + 1.0).astype(np.float32)
                v, f, _, _ = measure.marching_cubes(valeurs, mc_level, method="lewiner")
                if len(f) == 0:
                    continue
                # Un triangle appartient au cube qui contient son centroïde (ses sommets sont sur les arêtes de
                # ce cube).
                c = np.floor(v[f].mean(axis=1)).astype(np.int64)
                c = np.minimum(np.maximum(c, 0), np.array(cube.shape) - 1)
                f = f[cube[c[:, 0], c[:, 1], c[:, 2]]]
                utilises, f = np.unique(f, return_inverse=True)
                f = f.reshape(-1, 3)
                v = v[utilises]
                v[:, 0] += debut
                sommets.append(v.astype(np.float64))
                faces.append(f.astype(np.int64) + decalage)
                decalage += len(v)
                del bloc, connu, cube, valeurs
            if not sommets:
                return None
            v = np.concatenate(sommets)
            f = np.concatenate(faces)
            # Soudure des plans partagés : mêmes valeurs, même interpolation → coordonnées identiques au bit près.
            uniques, inverse = np.unique(v, axis=0, return_inverse=True)
            f = inverse.reshape(-1)[f]
            f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
            _, bbox_min, bbox_size = self._compute_box_stat(bounds, octree_resolution)
            uniques = indices_vers_boite(uniques, grid_logit.shape, bbox_min, bbox_size)
            torch.cuda.empty_cache()
            return uniques, f

    return TranchesMC


def _dilater_par_tranches(grille, rayon: int, torch, tranche: int = 32):
    """`grille > 0` après `rayon` dilatations par le noyau 3³ de uns d'UltraShape (`dilate`, Conv3d) : sur des
    valeurs positives, une somme de voisins est > 0 ssi le maximum l'est, et deux noyaux 3³ font un cube 5³. Calculé
    par tranches de `tranche` plans (plus un halo de `rayon`) pour ne jamais tenir la grille en flottants."""
    import torch.nn.functional as F

    n = grille.shape[0]
    sortie = torch.zeros(grille.shape, dtype=torch.bool, device=grille.device)
    for debut in range(0, n, tranche):
        bas, haut = max(0, debut - rayon), min(n, debut + tranche + rayon)
        bloc = grille[bas:haut].to(torch.float32)[None, None]
        bloc = F.max_pool3d(bloc, 2 * rayon + 1, stride=1, padding=rayon)[0, 0]
        sortie[debut:debut + tranche] = bloc[debut - bas:debut - bas + min(tranche, n - debut)] > 0
    return sortie


def _decodage_econome(module, torch, np):
    """Copie de `FlashVDMVolumeDecoding.__call__` (volume_decoders.py) aux mêmes valeurs, sans les tenseurs à la
    taille de la grille fine.

    L'original rassemble tous les points proches de la surface du niveau suivant (indices, coordonnées, clé de
    cellule triée : 1,3 Go pour le seul tri, 8,5 Go occupés sur la carte au décodage du fauteuil, 05/12/2026).
    Ici : la grille des points à interroger est un tableau de booléens (dilatation exacte par maximum, par
    tranches) ; les 6³ cellules de requête, monotones sur chaque axe, sont des boîtes de cette grille, parcourues
    dans l'ordre croissant de leur clé comme après le tri ; les paquets passés au décodeur ont les mêmes
    compositions (cellule, effectif) que l'original, et la grille finale de logits attend sur le processeur, où
    l'extracteur par tranches la lit."""
    import torch.nn as nn
    from einops import repeat
    from tqdm import tqdm

    def appel(self, latents, geo_decoder, bounds=1.01, num_chunks=10000, mc_level=0.0, octree_resolution=None,
              min_resolution=63, mini_grid_num=4, enable_pbar=True, **kwargs):
        processor = self.processor
        geo_decoder.set_cross_attention_processor(processor)
        device, dtype = latents.device, latents.dtype
        resolutions = []
        if octree_resolution < min_resolution:
            resolutions.append(octree_resolution)
        while octree_resolution >= min_resolution:
            resolutions.append(octree_resolution)
            octree_resolution = octree_resolution // 2
        resolutions.reverse()
        resolutions[0] = round(resolutions[0] / mini_grid_num) * mini_grid_num - 1
        for i, _ in enumerate(resolutions[1:]):
            resolutions[i + 1] = resolutions[0] * 2 ** (i + 1)
        if isinstance(bounds, float):
            bounds = [-bounds, -bounds, -bounds, bounds, bounds, bounds]
        bbox_min = np.array(bounds[0:3])
        bbox_max = np.array(bounds[3:6])
        bbox_size = bbox_max - bbox_min
        xyz_samples, grid_size, _ = module.generate_dense_grid_points(
            bbox_min=bbox_min, bbox_max=bbox_max, octree_resolution=resolutions[0], indexing="ij")
        dilate = nn.Conv3d(1, 1, 3, padding=1, bias=False, device=device, dtype=dtype)
        dilate.weight = torch.nn.Parameter(torch.ones(dilate.weight.shape, dtype=dtype, device=device))
        grid_size = np.array(grid_size)
        # 1. premier niveau, dense : identique à l'original
        xyz_samples = torch.from_numpy(xyz_samples).to(device, dtype=dtype)
        batch_size = latents.shape[0]
        mini_grid_size = xyz_samples.shape[0] // mini_grid_num
        xyz_samples = xyz_samples.view(mini_grid_num, mini_grid_size, mini_grid_num, mini_grid_size,
                                       mini_grid_num, mini_grid_size, 3).permute(0, 2, 4, 1, 3, 5, 6).reshape(
            -1, mini_grid_size * mini_grid_size * mini_grid_size, 3)
        batch_logits = []
        num_batchs = max(num_chunks // xyz_samples.shape[1], 1)
        for start in tqdm(range(0, xyz_samples.shape[0], num_batchs), desc="FlashVDM Volume Decoding",
                          disable=not enable_pbar):
            queries = xyz_samples[start: start + num_batchs, :]
            batch = queries.shape[0]
            batch_latents = repeat(latents.squeeze(0), "p c -> b p c", b=batch)
            processor.topk = True
            if queries.shape[1] > num_chunks:
                sous = [geo_decoder(queries=queries[:, a:a + num_chunks, :], latents=batch_latents)
                        for a in range(0, queries.shape[1], num_chunks)]
                logits = torch.cat(sous, dim=1)
            else:
                logits = geo_decoder(queries=queries, latents=batch_latents)
            batch_logits.append(logits)
        grid_logits = torch.cat(batch_logits, dim=0).reshape(
            mini_grid_num, mini_grid_num, mini_grid_num, mini_grid_size, mini_grid_size, mini_grid_size
        ).permute(0, 3, 1, 4, 2, 5).contiguous().view((batch_size, grid_size[0], grid_size[1], grid_size[2]))
        del xyz_samples, batch_logits
        # 2. niveaux suivants
        query_grid_num = 6
        for profondeur in resolutions[1:]:
            finale = profondeur == resolutions[-1]
            n = profondeur + 1
            resolution = bbox_size / profondeur
            g = grid_logits.squeeze(0)
            proches = module.extract_near_surface_volume_fn(g, mc_level)
            proches = (proches > 0) | (g.abs() < 0.95)          # `curr_points += …` puis `curr_points > 0`
            if not finale:                                       # expand_num = 1 : deux dilatations
                proches = _dilater_par_tranches(proches, 2, torch)
            depart = torch.zeros((n, n, n), dtype=torch.bool, device=device)
            cx, cy, cz = torch.where(proches)
            depart[cx * 2, cy * 2, cz * 2] = True
            del proches, cx, cy, cz
            points = _dilater_par_tranches(depart, 1 if not finale else 2, torch)
            del depart
            torch.cuda.empty_cache()
            # coordonnées : même expression que l'original, indice par indice sur chaque axe
            ids = torch.arange(n, device=device, dtype=torch.int64).unsqueeze(1).expand(n, 3)
            coords = (ids * torch.tensor(resolution, dtype=torch.float32, device=device)
                      + torch.tensor(bbox_min, dtype=torch.float32, device=device))
            occupe = [points.any(dim=(1, 2)), points.any(dim=(0, 2)), points.any(dim=(0, 1))]
            bornes = [(int(torch.nonzero(o)[0]), int(torch.nonzero(o)[-1])) for o in occupe]
            min_val = torch.stack([coords[bornes[a][0], a] for a in range(3)])
            max_val = torch.stack([coords[bornes[a][1], a] for a in range(3)])
            cellule = torch.floor((coords - min_val) / (max_val - min_val) * (query_grid_num - 0.001)).long()
            plages = []                                          # par axe : indices de chaque valeur de cellule
            for a in range(3):
                lo, hi = bornes[a]
                ca = cellule[lo:hi + 1, a].cpu().numpy()
                plages.append({int(v): (lo + int(np.argmax(ca == v)), lo + len(ca) - int(np.argmax(ca[::-1] == v)))
                               for v in np.unique(ca)})
            if finale:
                suivante = torch.full((n, n, n), -10000., dtype=dtype, device="cpu")
            else:
                suivante = torch.full((n, n, n), -10000., dtype=dtype, device=device)
            tampon, morceaux, remplis = [[], []], [], 0

            def vider():
                processor.topk = tampon
                requetes = torch.cat([
                    torch.stack([coords[m[:, 0], 0], coords[m[:, 1], 1], coords[m[:, 2], 2]], dim=1)
                    for m in morceaux]).unsqueeze(0)
                logits = geo_decoder(queries=requetes, latents=latents).squeeze(0).squeeze(-1).to(dtype)
                ip = torch.cat(morceaux)
                if finale:
                    ip, logits = ip.cpu(), logits.cpu()
                suivante[ip[:, 0], ip[:, 1], ip[:, 2]] = logits

            for ax in sorted(plages[0]):
                for ay in sorted(plages[1]):
                    for az in sorted(plages[2]):
                        (x0, x1), (y0, y1), (z0, z1) = plages[0][ax], plages[1][ay], plages[2][az]
                        ip = torch.nonzero(points[x0:x1, y0:y1, z0:z1])
                        if not len(ip):
                            continue
                        ip += torch.tensor([x0, y0, z0], device=device)
                        cle = ax * query_grid_num ** 2 + ay * query_grid_num + az
                        reste, pris = len(ip), 0
                        while reste > 0:
                            place = num_chunks - remplis
                            if place <= 0:
                                vider()
                                tampon, morceaux, remplis = [[], []], [], 0
                                place = num_chunks
                            prendre = min(reste, place)
                            tampon[0].append(cle)
                            tampon[1].append(prendre)
                            morceaux.append(ip[pris:pris + prendre])
                            remplis += prendre
                            reste -= prendre
                            pris += prendre
            if remplis > 0:
                vider()
            del points, coords, cellule
            grid_logits = suivante.unsqueeze(0)
            torch.cuda.empty_cache()
        grid_logits[grid_logits == -10000.] = float("nan")
        return grid_logits

    module.FlashVDMVolumeDecoding.__call__ = torch.no_grad()(appel)


def _etape(nom: str) -> None:
    """Jalon dans le journal : mémoire résidente et pic, pour situer une panne de mémoire."""
    import resource

    try:
        rss = int(open("/proc/self/statm").read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2 ** 30
    except OSError:
        rss = float("nan")
    pic = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2 ** 20
    print("[ultrashape] %-28s rss %.2f Go  pic %.2f Go" % (nom, rss, pic), flush=True)


ATTENTE_CARTE_S = 900.0   # un modèle d'Ollama inactif se décharge après 5 min ; trois fois cette durée au plus
MARGE_CARTE_GO = 2.0      # activations du DiT et du décodeur, au-delà des poids fp16


def _attendre_la_carte(besoin_octets: int, delai_s: float = ATTENTE_CARTE_S) -> dict:
    """Attend que la carte ait `besoin_octets` libres. Un autre processus (Ollama, ComfyUI) qui l'occupe hors du
    verrou de carte faisait échouer le transfert des poids (« CUDA out of memory », 05/12/2026)."""
    import subprocess

    def mesure_libre() -> int:
        # Lue par nvidia-smi (NVML) et non par CUDA : sur une carte pleine, la création même du contexte CUDA
        # échoue (« out of memory » dans `mem_get_info`, 05/12/2026).
        sortie = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits",
                                 "--id=%s" % os.environ.get("CUDA_VISIBLE_DEVICES", "0").split(",")[0]],
                                capture_output=True, text=True, check=True, timeout=30).stdout
        return int(float(sortie.strip().splitlines()[0]) * 2 ** 20)

    debut = time.monotonic()
    while True:
        libre = mesure_libre()
        if libre >= besoin_octets:
            return {"ok": True, "attente_s": round(time.monotonic() - debut, 1), "libre_go": round(libre / 2 ** 30, 2)}
        if time.monotonic() - debut > delai_s:
            return {"ok": False, "attente_s": round(time.monotonic() - debut, 1),
                    "libre_go": round(libre / 2 ** 30, 2), "besoin_go": round(besoin_octets / 2 ** 30, 2)}
        time.sleep(10.0)


def _tranche(valeur, i: int, n: int):
    """L'élément i d'un lot de n (tenseurs, dictionnaires et listes de tenseurs) ; le reste est rendu tel quel."""
    import torch

    if isinstance(valeur, torch.Tensor) and valeur.dim() > 0 and valeur.shape[0] == n:
        return valeur[i:i + 1]
    if isinstance(valeur, dict):
        return {k: _tranche(v, i, n) for k, v in valeur.items()}
    if isinstance(valeur, (list, tuple)):
        return type(valeur)(_tranche(v, i, n) for v in valeur)
    return valeur


def _sauts_sur_le_processeur(dit, torch) -> None:
    """Copie fidèle de `RefineDiT.forward` (dit_mask.py, l. 602-640) où les activations de saut de la première moitié
    des blocs attendent sur le processeur (copie asynchrone en mémoire épinglée) au lieu de la carte : dix tenseurs de
    32 769 × 2 048 en fp16, 1,3 Go, qui manquaient au RoPE des blocs suivants (05/12/2026). Mêmes valeurs, même
    ordre des opérations ; seul le lieu de stockage change."""
    from ultrashape.models.denoisers.dit_mask import precompute_freqs_cis_3d_interpolated

    def forward(x, t, contexts, **kwargs):
        cond = contexts['main']
        t = dit.t_embedder(t, condition=kwargs.get('guidance_cond'))
        x = dit.x_embedder(x)
        c = t
        head_dim = dit.blocks[0].attn1.head_dim
        num_cond_tokens = c.shape[1] if c.dim() == 3 else 1
        device = x.device
        cond_cos = torch.ones(x.shape[0], num_cond_tokens, head_dim, device=device)
        cond_sin = torch.zeros(x.shape[0], num_cond_tokens, head_dim, device=device)
        voxel_cond = kwargs.get('voxel_cond')
        rotary_cos_vox, rotary_sin_vox = precompute_freqs_cis_3d_interpolated(
            head_dim, voxel_cond, current_res=dit.voxel_query_res)
        rotary_cos = torch.cat([cond_cos, rotary_cos_vox], dim=1)
        rotary_sin = torch.cat([cond_sin, rotary_sin_vox], dim=1)
        x = torch.cat([c, x], dim=1)
        sauts = []
        for layer, block in enumerate(dit.blocks):
            skip_value = None if layer <= dit.depth // 2 else sauts.pop().to(device, non_blocking=True)
            x = block(x, c, cond, rotary_cos=rotary_cos, rotary_sin=rotary_sin, skip_value=skip_value)
            if layer < dit.depth // 2:
                tampon = torch.empty(x.shape, dtype=x.dtype, device="cpu", pin_memory=x.is_cuda)
                tampon.copy_(x, non_blocking=True)
                sauts.append(tampon)
        return dit.final_layer(x)

    dit.forward = forward


def _un_element_a_la_fois(dit, torch) -> None:
    """Le guidage sans classifieur passe conditionné et non conditionné en un lot de deux (2 × 32 768 jetons et dix
    activations de saut de 268 Mo) : carte dépassée le 05/12/2026. Chaque élément du lot est indépendant (attention
    et mélange d'experts jeton par jeton à l'inférence), les deux passent l'un après l'autre et sont recollés."""
    d_forward = dit.forward

    def forward(x, t, contexts, **kwargs):
        n = x.shape[0]
        if n == 1:
            return d_forward(x, t, contexts, **kwargs)
        sorties = [d_forward(_tranche(x, i, n), _tranche(t, i, n), _tranche(contexts, i, n),
                             **{k: _tranche(v, i, n) for k, v in kwargs.items()}) for i in range(n)]
        return torch.cat(sorties, dim=0)

    dit.forward = forward


def _repere_normalise(maillage, echelle: float) -> dict:
    """Centre et facteur de `normalize_mesh` sur le maillage remis au chargeur d'UltraShape."""
    import numpy as np

    lo, hi = np.asarray(maillage.bounds, dtype=np.float64)
    return {"centre": (lo + hi) / 2.0, "facteur": 2.0 * echelle / float((hi - lo).max())}


def raffiner(args: argparse.Namespace) -> dict:
    debut = time.monotonic()
    rapport: dict = {"schema": SCHEMA, "ok": False, "entree": {"maillage": args.mesh, "image": args.image}}
    racine = Path(args.racine).resolve()
    sys.path.insert(0, str(racine))
    _substituts()
    import numpy as np
    import torch
    from omegaconf import OmegaConf
    from PIL import Image

    from ultrashape.models.autoencoders import surface_extractors as se
    from ultrashape.pipelines import UltraShapePipeline
    from ultrashape.surface_loaders import SharpEdgeSurfaceLoader
    from ultrashape.utils import voxelize_from_point
    from ultrashape.utils.misc import instantiate_from_config

    if not torch.cuda.is_available():
        rapport["motif"] = "carte graphique indisponible"
        return rapport
    image = Image.open(args.image)
    if image.mode != "RGBA" or image.getchannel("A").getextrema()[0] == 255:
        rapport["motif"] = "image sans silhouette (canal alpha) : UltraShape exige une référence détourée"
        return rapport
    config = OmegaConf.load(args.config)
    enc = config.model.params.conditioner_config.params.main_image_encoder.kwargs
    enc["config"] = dict(DINOV2_LARGE)
    config.model.params.vae_config.params.num_latents = args.num_latents
    config.model.params.dit_cfg.params.input_size = args.num_latents
    p = config.model.params
    _etape("debut")
    vae = instantiate_from_config(p.vae_config)
    _etape("vae instancie")
    # Le DiT (5,68 Go en bf16 dans le point de contrôle) instancié en fp32 occupait 11,4 Go de mémoire vive avant
    # tout chargement : processus tué sous le plafond de 10 Go (mesuré le 05/12/2026). Il est construit sans
    # mémoire (device « meta ») puis reçoit directement les tenseurs projetés du point de contrôle
    # (`assign=True`) ; il n'a aucun buffer non persistant (vérifié), rien ne reste donc sans valeur. L'état final est
    # celui de la référence : le constructeur du pipeline convertit tous les modules en fp16 sur la carte
    # (bf16 → fp16 direct ou par fp32 : même arrondi, la conversion bf16 → fp32 étant exacte).
    with torch.device("meta"):
        dit = instantiate_from_config(p.dit_cfg)
    _etape("dit instancie")
    conditioner = instantiate_from_config(p.conditioner_config)
    _etape("conditionneur instancie")
    scheduler = instantiate_from_config(p.scheduler_cfg)
    processeur = instantiate_from_config(p.image_processor_cfg)
    # Point de contrôle projeté en mémoire (mmap) : chargé d'un bloc, ses 7,5 Go fp32 s'ajoutaient aux modules
    # déjà instanciés et dépassaient le plafond de 10 Go (processus tué, mesuré le 05/12/2026). Projeté, il reste
    # dans le cache de pages, récupérable, et seuls les paramètres des modules occupent la mémoire anonyme.
    poids = torch.load(args.ckpt, map_location="cpu", weights_only=False, mmap=True)
    for nom, module in (("vae", vae), ("dit", dit), ("conditioner", conditioner)):
        module.load_state_dict(poids[nom], strict=True, assign=module is dit)
    restes = [n for n, t in list(dit.named_parameters()) + list(dit.named_buffers()) if t.is_meta]
    if restes:
        raise RuntimeError("DiT : tenseurs sans valeur après chargement : %s" % restes[:5])
    _etape("poids charges")
    del poids
    for module in (vae, dit, conditioner):
        module.eval()
    if hasattr(vae, "enable_flashvdm_decoder"):
        vae.enable_flashvdm_decoder()
    import ultrashape.models.autoencoders.volume_decoders as decodeurs_de_volume
    _decodage_econome(decodeurs_de_volume, torch, np)
    vae.surface_extractor = _extracteur_par_tranches(se.SurfaceExtractor)()
    poids_fp16 = sum(t.numel() * 2 for m in (vae, dit, conditioner) for t in list(m.parameters()) + list(m.buffers()))
    carte = _attendre_la_carte(int(poids_fp16 + MARGE_CARTE_GO * 2 ** 30), args.attente_carte_s)
    rapport["carte"] = carte
    _etape("carte %s" % ("libre" if carte["ok"] else "occupee"))
    if not carte["ok"]:
        rapport["motif"] = ("carte graphique occupée par un autre processus : %.1f Go libres, %.1f Go nécessaires "
                            "après %.0f s d'attente" % (carte["libre_go"], carte["besoin_go"], carte["attente_s"]))
        return rapport
    # Les modules vont sur la carte en fp16 tenseur par tenseur, AVANT le constructeur : celui-ci convertit d'abord
    # le dtype sur le processeur (copie fp16 complète, 10,3 Go de mémoire vive mesurés le 05/12/2026 avec le
    # déchargement), et `enable_model_cpu_offload` faisait passer le pipeline sur le processeur (`self.device` =
    # cpu : bruit initial refusé par le générateur de la carte). L'état final est celui du script de référence :
    # tout en fp16 sur la carte.
    for module in (vae, dit, conditioner):
        module.to(device="cuda", dtype=torch.float16)
    _etape("modules sur la carte")
    _sauts_sur_le_processeur(dit, torch)
    _un_element_a_la_fois(dit, torch)
    # Le conditionneur (DINOv2) ne sert qu'une fois, avant la diffusion : il quitte la carte après son dernier usage
    # (`unconditional_embedding`, qui crée ses zéros sur le device de ses propres paramètres).
    d_incond = conditioner.unconditional_embedding

    def incond_puis_liberer(*a, **k):
        sortie = d_incond(*a, **k)
        conditioner.to("cpu")
        torch.cuda.empty_cache()
        return sortie

    conditioner.unconditional_embedding = incond_puis_liberer
    pipeline = UltraShapePipeline(vae=vae, model=dit, scheduler=scheduler, conditioner=conditioner,
                                  image_processor=processeur)
    # Le VAE ne sert qu'au décodage final (`_export`) : il attend sur le processeur pendant la diffusion.
    vae.to("cpu")
    torch.cuda.empty_cache()
    d_export = pipeline._export

    def exporter_avec_le_vae(*a, **k):
        # Le décodage alloue la grille 1025³ (1,9 Go) : le DiT, fini, quitte la carte avant (05/12/2026 : la diffusion
        # complète passait, le décodage manquait de place avec les 5,7 Go du DiT encore présents). Il ne resservira
        # pas : ses poids sont abandonnés (device meta) plutôt que recopiés en mémoire vive, où ils dépassaient le
        # plafond de 10 Go (5e essai du 05/12/2026, tué à la fin de la diffusion).
        dit.to("meta")
        torch.cuda.empty_cache()
        vae.to("cuda")
        return d_export(*a, **k)

    pipeline._export = exporter_avec_le_vae
    # `__call__` reprend un extracteur par son nom (`mc_algo`) ; le nôtre est installé par le point d'extension.
    pipeline.set_surface_extractor = lambda _algo: None
    _etape("pipeline pret")
    torch.cuda.reset_peak_memory_stats()

    np.random.seed(args.seed)                     # l'échantillonnage de surface d'UltraShape tire dans numpy
    # Le maillage est lu dans ses vraies coordonnées monde (`glb_monde`) : le chargeur de trimesh ignore les nœuds
    # au-dessus d'un nœud « world », dont l'échelle réelle du livrable (buste de lion rendu 6,6 fois trop grand).
    import glb_monde

    entree = glb_monde.maillage_monde(args.mesh)
    repere = _repere_normalise(entree, args.scale)
    chargeur = SharpEdgeSurfaceLoader(num_sharp_points=204800, num_uniform_points=204800)
    surface = chargeur(entree.copy(), normalize_scale=args.scale).to("cuda", dtype=torch.float16)
    del entree
    _, voxels = voxelize_from_point(surface[:, :, :3], args.num_latents,
                                    resolution=p.vae_config.params.voxel_query_res)
    generateur = torch.Generator("cuda").manual_seed(args.seed)
    with torch.autocast(device_type="cuda", dtype=torch.bfloat16):
        maillages, _ = pipeline(image=image, voxel_cond=voxels, generator=generateur, box_v=1.0, mc_level=0.0,
                                octree_resolution=args.octree_res, num_inference_steps=args.steps,
                                num_chunks=args.chunk_size)
    maillage = maillages[0]
    if maillage is None or len(getattr(maillage, "faces", [])) == 0:
        rapport["motif"] = "aucune surface extraite"
        return rapport
    volume = float(maillage.volume) if maillage.is_volume else None
    retourne = volume is not None and volume < 0
    if retourne:
        maillage.invert()
    # UltraShape travaille dans le cube normalisé de `normalize_mesh` (centre de la boîte à l'origine, plus grande
    # dimension à 2 × échelle) : la sortie est replacée dans le repère et à la taille du maillage d'entrée.
    maillage.apply_scale(1.0 / repere["facteur"])
    maillage.apply_translation(repere["centre"])
    sortie = Path(args.sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    maillage.export(str(sortie))
    rapport.update({
        "ok": True, "sortie": str(sortie),
        "reglages": {"pas": args.steps, "latents": args.num_latents, "octree": args.octree_res,
                     "morceaux": args.chunk_size, "echelle": args.scale, "graine": args.seed,
                     "dechargement_processeur": False, "extracteur": "marching cubes Lewiner par tranches",
                     "attention_croisee": "SDPA par séquence (substitut exact de flash_attn varlen)"},
        "maillage": {"sommets": int(len(maillage.vertices)), "faces": int(len(maillage.faces)),
                     "volume_ferme": bool(maillage.is_volume), "orientation_retournee": bool(retourne),
                     "boite": np.asarray(maillage.bounds).round(6).tolist()},
        "repere_entree": {"centre": [round(float(x), 6) for x in repere["centre"]],
                          "facteur_normalisation": round(float(repere["facteur"]), 9)},
        "memoire_carte_max_mo": round(torch.cuda.max_memory_allocated() / 2 ** 20, 1),
        "duree_s": round(time.monotonic() - debut, 1)})
    return rapport


def main(arguments: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--racine", required=True, help="code UltraShape-1.0")
    ap.add_argument("--config", required=True)
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--image", required=True, help="référence détourée (RGBA)")
    ap.add_argument("--mesh", required=True, help="maillage grossier")
    ap.add_argument("--sortie", required=True, help="GLB raffiné")
    ap.add_argument("--rapport", required=True, help="rapport JSON")
    ap.add_argument("--steps", type=int, default=50)
    ap.add_argument("--num-latents", type=int, default=32768)
    ap.add_argument("--octree-res", type=int, default=1024)
    ap.add_argument("--chunk-size", type=int, default=8000)
    ap.add_argument("--scale", type=float, default=0.99)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--attente-carte-s", type=float, default=ATTENTE_CARTE_S,
                    help="attente au plus de la place sur la carte (autre processus hors du verrou)")
    args = ap.parse_args(arguments)
    try:
        rapport = raffiner(args)
    except Exception as erreur:  # noqa: BLE001 - toute panne est rendue avec son motif, jamais tue
        import traceback
        rapport = {"schema": SCHEMA, "ok": False, "motif": "%s: %s" % (type(erreur).__name__, erreur),
                   "trace": traceback.format_exc()[-4000:]}
    Path(args.rapport).write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: rapport.get(k) for k in ("ok", "motif", "sortie", "duree_s")}, ensure_ascii=False))
    return 0 if rapport.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
