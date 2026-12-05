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
            grid_size, bbox_min, bbox_size = self._compute_box_stat(bounds, octree_resolution)
            # La grille décodée est `linspace(min, max, n + 1)` (`generate_dense_grid_points`) : l'indice i est à
            # i / n de la boîte. L'extracteur d'origine divise par n + 1 et rétrécit l'objet de n / (n + 1)
            # (0,1 % à 1024) ; la correspondance exacte est employée ici.
            uniques = uniques / (np.asarray(grid_size, dtype=np.float64) - 1.0) * bbox_size + bbox_min
            torch.cuda.empty_cache()
            return uniques, f

    return TranchesMC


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


def _repere_normalise(chemin: str, echelle: float) -> dict:
    """Centre et facteur de `normalize_mesh` sur le maillage tel que le chargeur d'UltraShape le lit."""
    import numpy as np
    import trimesh

    m = trimesh.load(chemin, force="mesh", merge_primitives=True)
    lo, hi = np.asarray(m.bounds, dtype=np.float64)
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
    repere = _repere_normalise(args.mesh, args.scale)
    chargeur = SharpEdgeSurfaceLoader(num_sharp_points=204800, num_uniform_points=204800)
    surface = chargeur(args.mesh, normalize_scale=args.scale).to("cuda", dtype=torch.float16)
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
