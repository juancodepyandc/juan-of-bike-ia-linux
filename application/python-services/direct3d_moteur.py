"""Moteur Direct3D-V3 (raffinage de forme d'un maillage grossier) : exécuté par le Python de son environnement à part.

    ~/.local/share/auroraia/envs/direct3d_v3/bin/python direct3d_moteur.py --racine <Direct3D-V3> --modele <dossier
        des poids> --image <ref RGBA> --mesh <grossier.glb> --sortie <raffine.glb> --rapport <moteur.json>

Direct3D-V3 (Wu et al., SIGGRAPH Asia 2026, MIT) débruite directement une grille SDF creuse autour du maillage
grossier (voxels coupés par la surface, regroupés en pièces de 8³), conditionnée par quatre couches de DINOv3 ViT-H+/16
sur l'image ; cascade 512 → 1024, chaque étage repart de la surface extraite du précédent. Ici :

- seules les extensions natives sont remplacées, par des équivalents vérifiés (`direct3d_substituts`) ;
- Qwen-Image-2.1-Turbo (licence de recherche, non commerciale) n'est jamais chargé : le maillage est fourni ;
- la référence est la vue détourée de la demande (RGBA) : BiRefNet n'est pas rechargé (`background_removed`) ;
- chaque étage recentre et met à l'échelle la surface dans le cube [-0,5 ; 0,5] (`mesh_patches`, × 1,9 / étendue
  × 0,5) : les transformations sont relevées étage par étage et inversées dans l'ordre, la sortie revient dans le
  repère et à la taille du maillage d'entrée ;
- aucune décimation (`target_faces=None`) : le juge mesure la surface telle que le modèle la rend.

Toute panne est rendue dans le rapport JSON avec son motif.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

SCHEMA = "aurora.direct3d-v3-moteur.v1"
ETAGES = (512, 1024, 1536)


def suivre_les_reperes(vox) -> list:
    """Remplace `mesh_patches` et `voxelize` du module de voxelisation par des enveloppes qui relèvent, à chaque
    étage, la transformation du maillage vers le cube de la grille : u = (x − centre) × facteur. Rend la liste
    (centre, facteur) remplie au fil des étages ; x = u / facteur + centre l'inverse."""
    import numpy as np

    reperes: list[tuple[np.ndarray, float]] = []
    derniere_echelle: list[float] = [1.0]
    d_patches, d_voxelize = vox.mesh_patches, vox.voxelize

    def voxelize(vertices, faces, dim, patch_size):
        # `mesh_patches` appelle voxelize(centré × échelle) : l'étendue reçue vaut 1,9 × échelle ; la dernière
        # voxelisation d'un étage est celle qu'il garde (l'échelle baisse tant que les jetons dépassent).
        lo, hi = vertices.amin(dim=0), vertices.amax(dim=0)
        derniere_echelle[0] = float((hi - lo).max()) / 1.9
        return d_voxelize(vertices, faces, dim, patch_size)

    def mesh_patches(vertices, faces, resolution, patch_size, max_tokens):
        coords = d_patches(vertices, faces, resolution, patch_size, max_tokens)
        # u = (x − centre) × 1,9 / étendue × échelle × 0,5 (le × 0,5 est dans `voxelize`, l'extraction rend u).
        lo, hi = vertices.amin(dim=0), vertices.amax(dim=0)
        centre = ((lo + hi) / 2).double().cpu().numpy()
        reperes.append((centre, 1.9 / float((hi - lo).max()) * derniere_echelle[0] * 0.5))
        return coords

    vox.mesh_patches, vox.voxelize = mesh_patches, voxelize
    return reperes


def sauts_sur_le_processeur(classe_dit) -> None:
    """Copie fidèle de `SparseDiT.forward` (sparse_dit.py, l. 260-292) où les activations de saut de la première
    moitié des blocs attendent sur le processeur (mémoire épinglée, copie asynchrone) : huit tenseurs de
    138 284 × 1 536 en fp16 (3,4 Go) à l'étage 1024 du fauteuil, qui dépassaient la carte (05/12/2026). Mêmes
    valeurs, même ordre des opérations ; seul le lieu de stockage change."""
    import torch
    from direct3d.models.sparse_atten import calc_window_partition

    def forward(self, x, index, layout, t, cond, *, return_camera=False):
        if return_camera and self.cam_decoder is None:
            raise ValueError("Camera prediction requires a checkpoint with a configured camera head.")
        x, t = x.to(cond.dtype), t.to(cond.dtype)
        t = self.t_embedder(t * self.time_factor)
        s = self.x_embedder(x)
        c = t
        window0 = calc_window_partition(index, self.window_size, 0)
        window1 = calc_window_partition(index, self.window_size, self.shift_window)
        sauts = []
        for layer, block in enumerate(self.blocks):
            skip_value = None if layer <= self.depth // 2 else sauts.pop().to(s.device, non_blocking=True)
            s = block(s, c, cond, index, layout, skip_value=skip_value, window_size=self.window_size,
                      window_cache=(window0, window1))
            if layer < self.depth // 2:
                tampon = torch.empty(s.shape, dtype=s.dtype, device="cpu", pin_memory=s.is_cuda)
                tampon.copy_(s, non_blocking=True)
                sauts.append(tampon)
        x = x.reshape(-1, self.patch_size ** 3, self.in_channels)
        x = self.decoder(x, s, index, window_cache=(window0, window1), window_size=self.window_size).squeeze(-1)
        sdf = x.clamp(-1.0, 1.0)
        if return_camera:
            return sdf, self.cam_decoder(self.cam_token, s, cond, layout)
        return sdf

    classe_dit.forward = forward


def mlp_par_blocs(classe_mlp, bloc: int) -> None:
    """Le MLP traite chaque jeton séparément : il passe par blocs de `bloc` jetons. L'étage 1024 du fauteuil
    (138 284 jetons × 6 144 en couche cachée) demandait 1,58 Go d'un coup et dépassait la carte (05/12/2026)."""
    import torch

    d_forward = classe_mlp.forward
    if getattr(d_forward, "par_blocs", False):
        return

    def forward(self, x):
        if x.shape[0] <= bloc:
            return d_forward(self, x)
        return torch.cat([d_forward(self, x[i:i + bloc]) for i in range(0, x.shape[0], bloc)], dim=0)

    forward.par_blocs = True
    classe_mlp.forward = forward


def attention_par_tetes(classe_attention, groupe: int = 2) -> None:
    """Copie de `Attention.forward` (sparse_atten.py) calculée `groupe` têtes à la fois.

    Projections, rotation, normalisation et attention fenêtrée sont toutes indépendantes d'une tête à l'autre ; la
    forme d'origine gardait ensemble le qkv complet, les q et k tournés en float32 et leurs copies empilées
    (plus de 10 Go à l'étage 1024 du fauteuil : la carte manquait de 28 Mo, 05/12/2026). Ici seule la sortie
    (N × têtes × dimension) est complète ; chaque groupe de têtes calcule les mêmes valeurs à partir des lignes
    des mêmes poids."""
    import torch
    import torch.nn.functional as F
    from direct3d.models.sparse_atten import sparse_windowed_scaled_dot_product_self_attention as fenetree

    def forward(self, x, index, window_size, window_cache):
        n, h, c = len(x), self.num_heads, self.head_dim
        moitie = h // 2
        sortie = torch.empty((n, h, c), dtype=x.dtype, device=x.device)

        def projeter(lineaire, a, b):
            biais = None if lineaire.bias is None else lineaire.bias[a * c:b * c]
            return F.linear(x, lineaire.weight[a * c:b * c], biais).reshape(n, b - a, c)

        for debut, fin, partition in ((0, moitie, window_cache[0]), (moitie, h, window_cache[1])):
            for a in range(debut, fin, groupe):
                b = min(a + groupe, fin)
                q, k = self.rope(projeter(self.to_q, a, b), projeter(self.to_k, a, b), index[..., 1:])
                qkv = torch.stack([self.q_norm(q), self.k_norm(k), projeter(self.to_v, a, b)], dim=1)
                del q, k
                sortie[:, a:b] = fenetree(qkv, window_size, partition)
                del qkv
        return self.out_proj(sortie.reshape(n, -1))

    classe_attention.forward = forward


def cubes_apres_le_debruiteur(module_mc, debruiteurs) -> None:
    """`sparse_mc_infer` (extraction de la surface et bouche-trou) une fois le débruiteur de l'étage abandonné.

    Le 05/12/2026, à la fin de l'étage 1024, son `torch.unique` manquait de place sur la carte (débruiteur de 2,5 Go
    encore présent), et le même calcul sur le processeur dépassait le plafond de 10 Go de mémoire vive (4,6 Go de
    pic mesurés pour 102 000 pièces, 138 000 ici). Le débruiteur a fini son travail quand l'extraction commence :
    il est abandonné (device meta) et l'extraction reste sur la carte. Si elle y manque encore de place, elle est
    refaite sur le processeur — même algorithme, mêmes entiers — et c'est écrit dans le journal."""
    import torch
    from ultrashape_moteur import _etape

    d_infer = module_mc.sparse_mc_infer
    if getattr(d_infer, "apres_debruiteur", False):
        return

    def infer(latent_sdf, latent_index, voxel_size, *reste, **options):
        etage = debruiteurs.get(int(voxel_size))
        if etage is not None:
            etage[1].to("meta")
        torch.cuda.empty_cache()
        # Les tampons épinglés des sauts restent dans le cache de l'allocateur hôte de PyTorch (3,4 Go de mémoire
        # vive à l'étage 1024, mesuré le 05/12/2026 : 5,4 → 9,4 Go résidents à l'extraction) : ils sont rendus.
        vider_hote = getattr(torch._C, "_host_emptyCache", None)
        if vider_hote is not None:
            vider_hote()
        _etape("extraction etage %d (carte : %.2f Go alloues)" % (voxel_size, torch.cuda.memory_allocated() / 2 ** 30))
        try:
            return d_infer(latent_sdf, latent_index, voxel_size, *reste, **options)
        except torch.OutOfMemoryError:
            torch.cuda.empty_cache()
            _etape("extraction etage %d sur le processeur (carte pleine)" % voxel_size)
            lieu = latent_sdf.device
            sommets, faces = d_infer(latent_sdf.float().cpu(), latent_index.cpu(), voxel_size, *reste, **options)
            return sommets.to(lieu), faces.to(lieu)

    infer.apres_debruiteur = True
    module_mc.sparse_mc_infer = infer


def fermeture_et_volume(sommets, faces, bloc: int = 2_000_000) -> dict:
    """Surface fermée (chaque arête partagée par exactement deux faces), orientation cohérente (chaque arête
    orientée n'apparaît qu'une fois) et volume signé (somme des produits mixtes / 6), sans la structure d'adjacence
    complète de trimesh."""
    import numpy as np

    n = np.int64(len(sommets))
    a = np.concatenate([faces[:, 0], faces[:, 1], faces[:, 2]]).astype(np.int64)
    b = np.concatenate([faces[:, 1], faces[:, 2], faces[:, 0]]).astype(np.int64)
    orientees = a * n + b
    ferme = len(np.unique(orientees)) == len(orientees)
    _, comptes = np.unique(np.minimum(a, b) * n + np.maximum(a, b), return_counts=True)
    ferme = bool(ferme and (comptes == 2).all())
    del a, b, orientees, comptes
    volume = 0.0
    for i in range(0, len(faces), bloc):
        t = sommets[faces[i:i + bloc]]
        volume += float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum()) / 6.0
    return {"volume_ferme": ferme, "volume": volume}


def raffiner(args: argparse.Namespace) -> dict:
    debut = time.monotonic()
    rapport: dict = {"schema": SCHEMA, "ok": False, "entree": {"maillage": args.mesh, "image": args.image}}
    sys.path.insert(0, str(Path(args.racine).resolve()))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import direct3d_substituts
    from ultrashape_moteur import _attendre_la_carte, _etape

    direct3d_substituts.installer()
    import numpy as np
    import torch
    import trimesh
    from PIL import Image

    import direct3d.models.sparse_atten as attention
    import direct3d.utils.voxelization as vox
    from direct3d.pipeline import Direct3DV3Pipeline

    if not torch.cuda.is_available():
        rapport["motif"] = "carte graphique indisponible"
        return rapport
    image = Image.open(args.image)
    if image.mode != "RGBA" or image.getchannel("A").getextrema()[0] == 255:
        rapport["motif"] = "image sans silhouette (canal alpha) : la référence doit être détourée"
        return rapport
    etages = tuple(e for e in ETAGES if e <= args.resolution)
    _etape("debut")
    pipeline = Direct3DV3Pipeline(args.modele, image_encoder=args.encodeur or None, torch_dtype=torch.float16,
                                  revision=None, local_files_only=True, stages=etages)
    _etape("poids charges")

    reperes = suivre_les_reperes(vox)
    mlp_par_blocs(attention.MLP, args.bloc_jetons)
    attention_par_tetes(attention.Attention, args.groupe_tetes)
    import direct3d.utils.sparse_mc as cubes_creux
    cubes_apres_le_debruiteur(cubes_creux, pipeline._denoisers)
    import direct3d.models.sparse_dit as dit_creux
    sauts_sur_le_processeur(dit_creux.SparseDiT)

    besoin = max(sum(t.numel() * t.element_size() for t in d.parameters()) for _, d in pipeline._denoisers.values())
    besoin += sum(t.numel() * t.element_size() for t in pipeline._encoder.parameters())
    carte = _attendre_la_carte(int(besoin + args.marge_carte_go * 2 ** 30), args.attente_carte_s)
    rapport["carte"] = carte
    if not carte["ok"]:
        rapport["motif"] = ("carte graphique occupée par un autre processus : %.1f Go libres, %.1f Go nécessaires "
                            "après %.0f s d'attente" % (carte["libre_go"], carte["besoin_go"], carte["attente_s"]))
        return rapport
    _etape("carte libre")
    torch.cuda.reset_peak_memory_stats()
    # Un étage à la fois sur la carte : `Direct3DV3Pipeline.to` y place tous les débruiteurs ensemble, et l'étage 1024
    # (138 284 jetons sur le fauteuil) manquait de 0,8 Go avec le 512 encore présent (mesuré le 05/12/2026).
    d_etage = pipeline._generate_stage

    # Un étage fini ne resservira pas (les étages vont croissant) : ses poids sont abandonnés (device meta) au lieu
    # d'être recopiés en mémoire vive, et l'encodeur d'image l'est après son dernier usage. Le 05/12/2026, l'étage
    # 1024 a été tué par le plafond de 10 Go de mémoire vive (8,6 Go résidents, plus les sauts de 3,4 Go).
    dernier = max(pipeline._denoisers)

    def un_etage_a_la_fois(vertices, faces, pixels, stage, *reste):
        for autre, (_, debruiteur) in pipeline._denoisers.items():
            if autre < stage:
                debruiteur.to("meta")
            elif autre != stage:
                debruiteur.to("cpu")
        if stage == dernier:
            encodeur = pipeline._encoder
            encodeur.cpu = lambda: encodeur.to("meta")
        torch.cuda.empty_cache()
        pipeline._denoisers[stage][1].to(pipeline.device)
        _etape("etage %d sur la carte" % stage)
        return d_etage(vertices, faces, pixels, stage, *reste)

    pipeline._generate_stage = un_etage_a_la_fois
    pipeline.device = torch.device("cuda", torch.cuda.current_device())
    import glb_monde                              # coordonnées monde vraies (voir glb_monde : nœud « world »)

    maillage_entree = glb_monde.maillage_monde(args.mesh)
    pas = {e: args.steps for e in etages} if args.steps else None
    guidage = {e: args.cfg for e in etages} if args.cfg is not None else None
    sortie_t = pipeline(image, maillage_entree, resolution=args.resolution, num_inference_steps=pas,
                        guidance_scale=guidage, seed=args.seed, max_tokens=args.max_tokens, target_faces=None,
                        background_removed=True)
    _etape("generation finie")
    v = np.asarray(sortie_t.vertices, dtype=np.float64)
    f = np.asarray(sortie_t.faces, dtype=np.int64)
    del sortie_t, pipeline
    import gc
    gc.collect()
    torch.cuda.empty_cache()
    for centre, facteur in reversed(reperes):
        v = v / facteur + centre
    if len(f) == 0:
        rapport["motif"] = "aucune surface extraite"
        return rapport
    # `trimesh.is_volume` sur des millions de faces dépassait le plafond de 10 Go (05/12/2026, tué après la
    # génération) : même définition (fermé, orientation cohérente), par des clés d'arêtes entières.
    etat = fermeture_et_volume(v, f)
    retourne = etat["volume_ferme"] and etat["volume"] < 0
    if retourne:
        f = f[:, ::-1].copy()
    maillage = trimesh.Trimesh(v, f, process=False)
    sortie = Path(args.sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    maillage.export(str(sortie))
    rapport.update({
        "ok": True, "sortie": str(sortie),
        "reglages": {"resolution": args.resolution, "etages": list(etages), "pas": args.steps or "défaut du modèle",
                     "guidage": args.cfg if args.cfg is not None else "défaut du modèle",
                     "max_jetons": args.max_tokens, "graine": args.seed, "decimation": None, "etages_sur_la_carte": "un à la fois", "mlp_par_blocs_de": args.bloc_jetons,
                     "encodeur": args.encodeur or "celui de model_index.json",
                     "attention": "SDPA groupée par longueurs (substitut exact de flash-attn)",
                     "voxelisation": "axes séparateurs numba (substitut exact de cudavoxelize)"},
        "reperes_etages": [{"centre": [round(float(x), 6) for x in c], "facteur": round(f, 9)} for c, f in reperes],
        "maillage": {"sommets": int(len(maillage.vertices)), "faces": int(len(maillage.faces)),
                     "volume_ferme": bool(etat["volume_ferme"]), "orientation_retournee": bool(retourne),
                     "boite": np.asarray(maillage.bounds).round(6).tolist(),
                     "boite_entree": np.asarray(maillage_entree.bounds).round(6).tolist()},
        "memoire_carte_max_mo": round(torch.cuda.max_memory_allocated() / 2 ** 20, 1),
        "duree_s": round(time.monotonic() - debut, 1)})
    return rapport


def main(arguments: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--racine", required=True, help="code Direct3D-V3")
    ap.add_argument("--modele", required=True, help="dossier local des poids (config.json, shape_transformers_*)")
    ap.add_argument("--encodeur", default="", help="DINOv3 (identifiant du cache ou dossier) ; défaut : model_index")
    ap.add_argument("--image", required=True, help="référence détourée (RGBA)")
    ap.add_argument("--mesh", required=True, help="maillage grossier")
    ap.add_argument("--sortie", required=True)
    ap.add_argument("--rapport", required=True)
    ap.add_argument("--resolution", type=int, default=1024, choices=ETAGES)
    ap.add_argument("--steps", type=int, default=0, help="0 : défaut de chaque étage (15)")
    ap.add_argument("--cfg", type=float, default=None)
    ap.add_argument("--max-tokens", type=int, default=150_000)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--marge-carte-go", type=float, default=3.0)
    ap.add_argument("--attente-carte-s", type=float, default=900.0)
    ap.add_argument("--groupe-tetes", type=int, default=2, help="têtes d'attention calculées ensemble (mémoire de carte)")
    ap.add_argument("--bloc-jetons", type=int, default=16384, help="jetons par passage du MLP (mémoire de carte)")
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
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    raise SystemExit(main())
