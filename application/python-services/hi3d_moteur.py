"""Moteur Hi3D v1.0 (raffinage de forme d'un maillage grossier, Sparc3D) : exécuté par le Python de son environnement à part.

    ~/.local/share/auroraia/envs/hi3d/bin/python hi3d_moteur.py --racine <Hi3Dv1.0> --modele <dossier des poids>
        --image <ref RGBA> --mesh <grossier.glb> --sortie <raffine.glb> --rapport <moteur.json>

Hi3D v1.0 (hi3d-official, Hi3D Open License 1.0, octobre 2026) reprend la représentation de Sparc3D : les voxels
occupés par le maillage grossier reçoivent chacun un latent de 32 canaux échantillonné par un transformeur creux
(flot, 25 pas de Heun par passe), conditionné par DINOv2-large (756 px, 2 917 jetons) et CLIP ViT-L/14 sur l'image ;
un VAE creux qui s'élague lui-même décode une SDF, FlexiCubes en extrait la surface. Échelle de passes (docs/pipeline.md) :
64³ → 512³ (`transformer_512`), 128³ → 1024³ et 192³ → 1536³ (`transformer_1024`) ; chaque passe repart de la surface
extraite de la précédente. Ici :

- flash-attn n'est pas installé (aucune roue pour la RTX 5070 Ti, sm_120) : les deux points d'entrée de Hi3D
  (`full_attn._flash_attn`, `blocks._flash_attn`, appelés à la construction du VAE et à chaque attention) rendent un
  module fait des substituts vérifiés de `direct3d_substituts` (mêmes fonctions, pas de réécriture). Il n'est PAS
  placé dans `sys.modules` : transformers et diffusers sondent `find_spec("flash_attn")` et chargeraient des
  sous-modules absents (constaté avec UltraShape le 05/12/2026) ; le chargement paresseux de Hi3D rend inutile
  l'injection temporaire d'`installer()` ;
- l'attention complète des voxels (une seule séquence de 80 000 à 110 000 jetons) n'a droit qu'aux noyaux de
  PyTorch qui ne forment pas la matrice d'attention (flash, efficace) : le noyau « math » la formerait (des
  centaines de Go) ; s'il est le seul possible, la panne est rendue avec son motif au lieu d'un remplissage muet ;
- la sortie n'est ni décimée ni normalisée : `_postprocess_mesh` garde seulement le tri des débris du modèle
  (composantes de moins de 0,5 % des faces, la plus grande toujours gardée), sans `pyfqmr` (cible de 1 ou 2 M de
  faces) ni recentrage à rayon 1 : le juge mesure la surface telle que le modèle la rend ;
- chaque passe recentre la surface sur sa boîte englobante et la met à l'échelle de sa plus grande dimension
  (`MeshVoxelizer`), puis le décodeur la replace selon le centre et le rayon de SES voxels décodés
  (`Point._build_matrix`, dépendant des données) : la chaîne n'est pas relevée terme à terme ; la surface est
  ramenée au repère et à la taille du maillage d'entrée par la même loi que `raffinage_geometrie.recaler_sur`
  (homothétie qui égale la plus grande dimension des boîtes, centres confondus), et les deux boîtes sont rendues ;
- un modèle à la fois sur la carte (`--memoire un-a-la-fois`, défaut) : le conditionneur (DINOv2 + CLIP, fp32, sert
  une seule fois) est abandonné après son calcul ; le transformeur d'une passe quitte la carte avant le décodage
  (vers la mémoire vive s'il resservira — `transformer_1024` entre les passes 128³ et 192³ —, sinon abandonné).
  `--memoire offload` emploie à la place `Sparc3DPipeline.enable_sequential_cpu_offload` (crochets d'Accelerate,
  module par module) : il matérialise les deux transformeurs en mémoire vive (2 × 3 675 679 280 octets de fichier).
  Aucun des deux n'établit de taille de carte minimale (docs/pipeline.md : les traits décodés restent sur la carte ;
  le 1536³ n'est validé que sur une H20 de 96 Go).

Toute panne est rendue dans le rapport JSON avec son motif et la dernière étape atteinte.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import types
from pathlib import Path

SCHEMA = "aurora.hi3d-moteur.v1"
RESOLUTIONS = (512, 1024, 1536)          # sparc3d_pipeline.OUTPUT_RESOLUTIONS (relu à l'exécution)
ENCODEUR_DINO = "facebook/dinov2-large"
ENCODEUR_CLIP = "openai/clip-vit-large-patch14"


def module_flash_attn():
    """Module `flash_attn` fait des substituts de `direct3d_substituts` (les trois fonctions que Hi3D appelle)."""
    import direct3d_substituts as ds

    fa = types.ModuleType("flash_attn")
    fa.flash_attn_qkvpacked_func = ds.flash_attn_qkvpacked_func
    fa.flash_attn_varlen_qkvpacked_func = ds.flash_attn_varlen_qkvpacked_func
    fa.flash_attn_varlen_kvpacked_func = ds.flash_attn_varlen_kvpacked_func
    return fa


def brancher_flash_attn() -> types.ModuleType:
    """Les deux points d'entrée paresseux de Hi3D rendent le substitut ; `sys.modules` n'est pas touché."""
    import sparc3d.models.autoencoders.blocks as blocs
    import sparc3d.nn.sparse.attention.full_attn as attention

    fa = module_flash_attn()
    attention._flash_attn = lambda: fa
    blocs._flash_attn = lambda: fa
    return fa


def attention_sans_matrice():
    """Contexte qui interdit le noyau « math » de `scaled_dot_product_attention` (il forme la matrice N × N)."""
    from torch.nn.attention import SDPBackend, sdpa_kernel

    return sdpa_kernel([SDPBackend.FLASH_ATTENTION, SDPBackend.EFFICIENT_ATTENTION])


def sans_decimation(postprocess) -> callable:
    """`_postprocess_mesh` réduit au tri des débris du modèle : ni `pyfqmr`, ni recentrage à rayon 1."""
    def traiter(mesh, *, target_face_count):  # noqa: ARG001 - la cible de faces est volontairement ignorée
        return postprocess._filter_components(postprocess.validate_mesh(mesh), postprocess.COMPONENT_FACE_RATIO)
    return traiter


def ramener_au_repere(v, boite_entree):
    """Homothétie uniforme qui égale la plus grande dimension des boîtes, puis centres confondus (loi de
    `raffinage_geometrie.recaler_sur`). Rend (sommets, facteur, decalage)."""
    import numpy as np

    lo_e, hi_e = np.asarray(boite_entree[0], float), np.asarray(boite_entree[1], float)
    lo, hi = v.min(0), v.max(0)
    axe = int(np.argmax(hi_e - lo_e))
    facteur = float((hi_e - lo_e)[axe] / max(float((hi - lo)[axe]), 1e-30))
    decalage = (lo_e + hi_e) / 2 - (lo + hi) / 2 * facteur
    return v * facteur + decalage, facteur, decalage


def un_modele_a_la_fois(pipeline, structure_finale: int, journal) -> None:
    """Place un seul grand modèle à la fois sur la carte (voir l'en-tête). Les méthodes sont enveloppées sur
    l'instance, le code de Hi3D n'est pas modifié."""
    import torch

    carte = torch.device("cuda", torch.cuda.current_device())
    meta = torch.device("meta")
    conditionneur = pipeline.conditioner

    def conditionner(image):
        conditionneur.to(carte)
        sortie = conditionneur(image)
        conditionneur.to(meta)
        torch.cuda.empty_cache()
        journal("conditionnement fait, encodeurs abandonnes")
        return sortie

    d_echant, d_decode = pipeline._sample_latents, pipeline._decode_latents

    def echantillonner(transformer, condition, coords, structure_resolution, *reste, **options):
        transformer.to(carte)
        journal("passe %d^3 : %d voxels, transformeur sur la carte (%.2f Go alloues)"
                % (structure_resolution, int(coords.shape[0]), torch.cuda.memory_allocated() / 2 ** 30))
        with attention_sans_matrice():
            return d_echant(transformer, condition, coords, structure_resolution, *reste, **options)

    def decoder(latents, structure_resolution):
        t = pipeline.transformer_512 if structure_resolution == 64 else pipeline.transformer_1024
        # La passe 64³ est la seule qui emploie transformer_512 ; transformer_1024 resert pour la passe 192³ quand
        # 1536 est demandé : il attend alors en mémoire vive, sinon il est abandonné.
        t.to("cpu" if (structure_resolution != 64 and structure_resolution < structure_finale) else meta)
        torch.cuda.empty_cache()
        journal("decodage %d^3 (%.2f Go alloues)" % (structure_resolution, torch.cuda.memory_allocated() / 2 ** 30))
        with attention_sans_matrice():
            return d_decode(latents, structure_resolution)

    pipeline.conditioner = conditionner
    pipeline._sample_latents, pipeline._decode_latents = echantillonner, decoder
    pipeline.vae.to(carte)
    pipeline._device = carte


def octets(module) -> int:
    return sum(t.numel() * t.element_size() for t in module.parameters())


def raffiner(args: argparse.Namespace) -> dict:
    debut = time.monotonic()
    etapes: list[str] = []
    rapport: dict = {"schema": SCHEMA, "ok": False, "entree": {"maillage": args.mesh, "image": args.image},
                     "etapes": etapes}
    sys.path.insert(0, str(Path(args.racine).resolve()))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from direct3d_moteur import fermeture_et_volume
    from ultrashape_moteur import _attendre_la_carte, _etape

    def jalon(nom: str) -> None:
        etapes.append(nom)
        _etape(nom)

    import numpy as np
    import torch
    import trimesh
    from PIL import Image

    import sparc3d
    import sparc3d.sparcubes.postprocess as postprocess
    from sparc3d import Sparc3DPipeline
    from sparc3d.pipelines import sparc3d_pipeline as module_pipeline

    rapport["sparc3d"] = getattr(sparc3d, "__version__", "?")
    if tuple(module_pipeline.OUTPUT_RESOLUTIONS) != RESOLUTIONS or args.resolution not in RESOLUTIONS:
        rapport["motif"] = "résolution %d hors de l'échelle du code (%s)" % (
            args.resolution, ", ".join(map(str, module_pipeline.OUTPUT_RESOLUTIONS)))
        return rapport
    image = Image.open(args.image)
    if image.mode != "RGBA" or image.getchannel("A").getextrema()[0] == 255:
        rapport["motif"] = "image sans silhouette (canal alpha) : la référence doit être détourée"
        return rapport
    import glb_monde                              # coordonnées monde vraies (voir glb_monde : nœud « world »)

    maillage_entree = glb_monde.maillage_monde(args.mesh)
    boite_entree = np.asarray(maillage_entree.bounds, dtype=np.float64)
    jalon("entrees lues (%d faces)" % len(maillage_entree.faces))

    fa = brancher_flash_attn()
    rapport["flash_attn"] = "substituts de direct3d_substituts (%s)" % ", ".join(
        n for n in dir(fa) if n.startswith("flash_attn"))
    structure_finale = module_pipeline.STRUCTURE_RESOLUTIONS[RESOLUTIONS.index(args.resolution)]

    def progression(e) -> None:
        if e.step == 1 or e.step == e.num_inference_steps or e.step % 5 == 0:
            print("[hi3d] passe %d/%d (%d^3) pas %d/%d" % (e.pass_index + 1, e.num_passes, e.structure_resolution,
                                                          e.step, e.num_inference_steps), flush=True)

    # Poids lus sur le processeur, clés et formes vérifiées strictement par le chargeur de Hi3D (load_state_dict
    # strict) ; `transformer_1024` reste paresseux jusqu'à la passe 128³ (dossier local complet exigé).
    pipeline = Sparc3DPipeline.from_pretrained(args.modele, local_files_only=True, dino_model_id=args.dino,
                                               clip_model_id=args.clip, progress_callback=progression)
    pipeline._postprocess_mesh = sans_decimation(postprocess)
    jalon("poids charges sur le processeur")

    if not torch.cuda.is_available():
        rapport["motif"] = "carte graphique indisponible (arrêt après le chargement des poids sur le processeur)"
        return rapport
    # Besoin minimal avant de commencer : le plus grand modèle seul (transformer_1024 a la même architecture et la
    # même taille de fichier que transformer_512) plus le VAE et une marge pour les traits ; l'attente ne prédit
    # pas le pic réel, qui dépend du nombre de voxels décodés.
    besoin = max(octets(pipeline.transformer_512), octets(pipeline.conditioner)) + octets(pipeline.vae)
    carte = _attendre_la_carte(int(besoin + args.marge_carte_go * 2 ** 30), args.attente_carte_s)
    rapport["carte"] = carte
    if not carte["ok"]:
        rapport["motif"] = ("carte graphique occupée par un autre processus : %.1f Go libres, %.1f Go nécessaires "
                            "après %.0f s d'attente" % (carte["libre_go"], carte["besoin_go"], carte["attente_s"]))
        return rapport
    jalon("carte libre")
    torch.cuda.reset_peak_memory_stats()
    if args.memoire == "offload":
        pipeline.enable_sequential_cpu_offload("cuda")
    else:
        un_modele_a_la_fois(pipeline, structure_finale, jalon)
    with attention_sans_matrice():
        sortie_t = pipeline(image, maillage_entree, resolution=args.resolution, num_inference_steps=args.steps,
                            seed=args.seed)
    jalon("generation finie")
    v = np.asarray(sortie_t.mesh.vertices, dtype=np.float64)
    f = np.asarray(sortie_t.mesh.faces, dtype=np.int64)
    del sortie_t, pipeline
    import gc
    gc.collect()
    torch.cuda.empty_cache()
    if len(f) == 0:
        rapport["motif"] = "aucune surface extraite"
        return rapport
    v, facteur, decalage = ramener_au_repere(v, boite_entree)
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
        "reglages": {"resolution": args.resolution, "structure_finale": structure_finale, "pas": args.steps,
                     "graine": args.seed, "decimation": None, "memoire": args.memoire,
                     "encodeurs": {"dino": args.dino, "clip": args.clip},
                     "attention": "SDPA groupée par longueurs (substitut de flash-attn), noyaux flash/efficace seuls"},
        "recalage": {"loi": "plus grande dimension des boîtes, centres confondus", "facteur": round(facteur, 9),
                     "decalage": [round(float(x), 6) for x in decalage]},
        "maillage": {"sommets": int(len(maillage.vertices)), "faces": int(len(maillage.faces)),
                     "volume_ferme": bool(etat["volume_ferme"]), "orientation_retournee": bool(retourne),
                     "boite": np.asarray(maillage.bounds).round(6).tolist(),
                     "boite_entree": boite_entree.round(6).tolist()},
        "memoire_carte_max_mo": round(torch.cuda.max_memory_allocated() / 2 ** 20, 1),
        "duree_s": round(time.monotonic() - debut, 1)})
    return rapport


def main(arguments: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--racine", required=True, help="code Hi3Dv1.0 (paquet sparc3d)")
    ap.add_argument("--modele", required=True, help="dossier local des poids (model_index.json, transformer_*, vae)")
    ap.add_argument("--dino", default=ENCODEUR_DINO, help="DINOv2-large (identifiant du cache ou dossier)")
    ap.add_argument("--clip", default=ENCODEUR_CLIP, help="CLIP ViT-L/14 (identifiant du cache ou dossier)")
    ap.add_argument("--image", required=True, help="référence détourée (RGBA)")
    ap.add_argument("--mesh", required=True, help="maillage grossier")
    ap.add_argument("--sortie", required=True)
    ap.add_argument("--rapport", required=True)
    ap.add_argument("--resolution", type=int, default=max(RESOLUTIONS), choices=RESOLUTIONS,
                    help="512 : une passe ; 1024 : deux ; 1536 : trois (défaut, le plus haut que le code accepte)")
    ap.add_argument("--steps", type=int, default=25, help="pas du planificateur par passe (défaut de Hi3D : 25)")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--memoire", choices=("un-a-la-fois", "offload"), default="un-a-la-fois")
    ap.add_argument("--marge-carte-go", type=float, default=3.0)
    ap.add_argument("--attente-carte-s", type=float, default=900.0)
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
