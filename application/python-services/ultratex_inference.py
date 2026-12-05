"""Inférence UltraTex (albédo ou métal/rugosité) sur une carte de 16 Go, sans quantification.

UltraTex (dépôt officiel, MIT) a été écrit pour une H100 de 80 Go : il charge l'encodeur de texte Qwen3-8B (16,4 Go)
sur la carte, puis y envoie le DiT FLUX.2-klein-base-9B entier (18,2 Go en bf16). Ce lanceur garde exactement ses
poids, son échantillonneur (`train_flux2.inference`, appelé tel quel) et ses réglages, et ne change que l'endroit
où vivent les poids :

1. le texte est encodé sur le processeur, une fois par invite distincte, puis l'encodeur est libéré : il n'occupe
   jamais la carte et ne coexiste jamais avec le DiT en mémoire vive ;
2. le DiT est chargé en mémoire vive, sa LoRA y est fusionnée (comme le fait le dépôt), puis ses blocs sont placés
   sur la carte autant que la mémoire le permet après la réserve des activations ; les autres passent de la
   mémoire vive à la carte juste avant leur calcul et leur copie sur la carte est jetée juste après (le poids maître
   reste en mémoire vive : aucune recopie retour). Calcul en bf16 exact, résultats identiques au placement d'origine ;
3. guidage sans classifieur : quand l'invite est vide (cas de l'image seule, le défaut d'UltraTex), les deux moitiés
   du lot sont identiques, donc la prédiction guidée vaut la prédiction conditionnelle (u + g(c − u) = c). Le DiT
   n'est alors appelé que sur une moitié et le résultat est dupliqué : même valeur, moitié moins de mémoire et de
   calcul. Le lanceur le vérifie à chaque pas (égalité exacte des moitiés) et calcule le lot entier sinon ;
4. si la carte manque quand même de mémoire, le lanceur rejoue l'inférence entière (même graine, donc même tirage)
   avec deux fois moins de blocs résidents, jusqu'à zéro.

À lancer avec l'environnement d'UltraTex (`~/venvs/ultratex`) et la racine du dépôt dans PYTHONPATH, sous le verrou
des calculs lourds. Les chemins des poids viennent des variables du dépôt : KLEIN_9B_BASE_MODEL_PATH,
AE_MODEL_PATH, QWEN3_8B_PATH.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import resource
import sys
import time
from pathlib import Path
from typing import Any

MODELE = "flux.2-klein-base-9b"


def _gio(octets: float) -> float:
    return round(octets / 2 ** 30, 2)


def _rss_pic_gio() -> float:
    return _gio(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024)


class TexteEnCache:
    """Remplace l'encodeur de texte : rend les plongements calculés d'avance, dans l'ordre demandé."""

    def __init__(self, plongements: dict[str, Any], appareil):
        self.plongements = {k: v.to(appareil) for k, v in plongements.items()}

    def __call__(self, textes):
        import torch

        return torch.cat([self.plongements[t] for t in textes], dim=0)


def encoder_textes(textes: list[str]) -> dict[str, Any]:
    """Qwen3-8B sur le processeur, en bf16 (son type d'origine), libéré aussitôt."""
    import torch
    from ultratex.backbones.flux2 import text_encoder as module_texte

    # Le dépôt charge avec `torch_dtype=None` : selon la version de transformers, ce serait du float32 (32,8 Go).
    # On impose le bf16 des poids publiés.
    origine = module_texte.AutoModelForCausalLM

    class _EnBf16:
        @staticmethod
        def from_pretrained(*a, **k):
            k.pop("torch_dtype", None)
            k["dtype"] = torch.bfloat16
            return origine.from_pretrained(*a, **k)

    module_texte.AutoModelForCausalLM = _EnBf16
    try:
        encodeur = module_texte.load_qwen3_embedder(variant="8B", device="cpu")
    finally:
        module_texte.AutoModelForCausalLM = origine
    if next(encodeur.model.parameters()).dtype != torch.bfloat16:
        raise RuntimeError("encodeur de texte pas en bf16")
    encodeur.requires_grad_(False).eval()
    with torch.no_grad():
        sortie = {t: encodeur([t]).to(torch.bfloat16).cpu() for t in dict.fromkeys(textes)}
    del encodeur
    gc.collect()
    return sortie


class Dechargement:
    """Blocs du DiT : résidents sur la carte ou amenés depuis la mémoire vive le temps de leur calcul."""

    def __init__(self, dit, appareil):
        self.dit = dit
        self.appareil = appareil
        self.blocs = list(dit.double_blocks) + list(dit.single_blocks)
        self.maitres = [{n: p.data for n, p in b.named_parameters()} | {n: t for n, t in b.named_buffers()}
                        for b in self.blocs]
        self.residents: set[int] = set()
        self.octets_amenes = 0
        for i, bloc in enumerate(self.blocs):
            origine = bloc.forward_kv_extract

            def enveloppe(*a, _i=i, _origine=origine, **k):
                if _i not in self.residents:
                    self._poser(_i, sur_carte=True)
                try:
                    return _origine(*a, **k)
                finally:
                    if _i not in self.residents:
                        self._poser(_i, sur_carte=False)

            bloc.forward_kv_extract = enveloppe

    def taille(self, i: int) -> int:
        return sum(t.numel() * t.element_size() for t in self.maitres[i].values())

    def _poser(self, i: int, sur_carte: bool) -> None:
        bloc = self.blocs[i]
        for nom, p in list(bloc.named_parameters()) + list(bloc.named_buffers()):
            maitre = self.maitres[i][nom]
            if sur_carte:
                p.data = maitre.to(self.appareil, non_blocking=True)
                self.octets_amenes += maitre.numel() * maitre.element_size()
            else:
                p.data = maitre

    def placer(self, nombre_residents: int) -> None:
        """Les `nombre_residents` premiers blocs sur la carte, les autres en mémoire vive."""
        import torch

        voulus = set(range(min(nombre_residents, len(self.blocs))))
        for i in sorted(self.residents - voulus):
            self._poser(i, sur_carte=False)
        for i in sorted(voulus - self.residents):
            self._poser(i, sur_carte=True)
        self.residents = voulus
        gc.collect()
        torch.cuda.empty_cache()

    def residents_possibles(self, reserve_octets: int) -> int:
        import torch

        libre = torch.cuda.mem_get_info()[0] - reserve_octets
        n = 0
        for i in range(len(self.blocs)):
            libre -= self.taille(i)
            if libre < 0:
                break
            n += 1
        return n


class DitSansDoublonCfg:
    """Appelle le DiT sur une moitié du lot quand les deux moitiés sont exactement égales (invite vide)."""

    def __init__(self, modele):
        self.modele = modele
        self.appels = 0
        self.appels_divises = 0

    def __getattr__(self, nom):
        return getattr(self.modele, nom)

    def __call__(self, *, x, x_ids, timesteps, ctx, ctx_ids, guidance):
        import torch

        self.appels += 1
        n = x.shape[0]
        if n % 2 == 0:
            h = n // 2
            if all(torch.equal(t[:h], t[h:]) for t in (x, x_ids, timesteps, ctx, ctx_ids)):
                self.appels_divises += 1
                moitie = self.modele(x=x[:h], x_ids=x_ids[:h], timesteps=timesteps[:h], ctx=ctx[:h],
                                     ctx_ids=ctx_ids[:h], guidance=None if guidance is None else guidance[:h])
                return torch.cat([moitie, moitie], dim=0)
        return self.modele(x=x, x_ids=x_ids, timesteps=timesteps, ctx=ctx, ctx_ids=ctx_ids, guidance=guidance)


class _Accelerateur:
    """Ce que `train_flux2.inference` lit de l'objet Accelerator : l'appareil et le rang."""

    def __init__(self, appareil):
        self.device = appareil
        self.process_index = 0


def executer(a: argparse.Namespace) -> dict[str, Any]:
    import torch
    from PIL import Image
    from safetensors.torch import load_file

    import inference_flux2 as inf
    from ultratex.backbones.flux2.model import configure_sparse_attention
    from ultratex.backbones.flux2.util import load_ae, load_flow_model

    debut = time.time()
    appareil = torch.device("cuda")
    rapport: dict[str, Any] = {"schema": "aurora.ultratex-inference.v1", "tache": a.tache,
                               "eval_json": a.eval_json, "resolution": a.resolution, "pas": a.pas,
                               "guidage": a.guidage, "graine": a.graine, "etapes": {}}
    args = inf.InferenceArgs(task=a.tache, eval_data_json=a.eval_json, resolution=a.resolution,
                             inference_num_steps=a.pas, guidance=a.guidage, seed=a.graine, num_workers=0,
                             max_samples=1, decoder_ckpt=a.decodeur, resume_from_checkpoint=a.lora,
                             project_dir=a.sortie)
    entraineur = inf.get_trainer(args.task)
    fichier_lora, _ = inf.checkpoint_file_and_step(args.resume_from_checkpoint)
    jeu = inf.build_dataset(args)
    indexe = inf.IndexedDataset(jeu)
    lot = indexe.collate_fn([indexe[0]])

    t = time.time()
    textes = encoder_textes(sorted(set(list(lot["txt"]) + [""])))
    rapport["etapes"]["texte_s"] = round(time.time() - t, 1)
    rapport["ram_pic_apres_texte_gio"] = _rss_pic_gio()

    t = time.time()
    torch.manual_seed(args.seed)
    dit = load_flow_model(args.model_name, device="cpu")
    ae = load_ae(args.model_name, device="cpu")
    entraineur.load_decoder_checkpoint(ae, args.decoder_ckpt)
    ae.requires_grad_(False).eval().to(appareil)
    configure_sparse_attention(enabled=args.sparse_attention, head_dim=dit.hidden_size // dit.num_heads,
                               topk=args.sparse_attention_topk, blkq=args.sparse_attention_blkq,
                               blkk=args.sparse_attention_blkk)
    modele = entraineur.apply_lora(dit, args)
    etat = load_file(str(fichier_lora), device="cpu")
    incompatible = modele.load_state_dict(etat, strict=False)
    if list(incompatible.unexpected_keys) or [k for k in incompatible.missing_keys if "lora_" in k]:
        raise RuntimeError("LoRA incompatible avec le DiT : %s" % (list(incompatible.unexpected_keys)[:5],))
    if not all(torch.isfinite(v).all() for v in etat.values()):
        raise ValueError("LoRA non finie : %s" % fichier_lora)
    del etat
    modele.merge_adapter(safe_merge=True)
    modele.requires_grad_(False).eval()
    base = modele.get_base_model()
    # Tout ce qui n'est pas un bloc va sur la carte (plongements, modulations, couche finale : ~0,5 Go).
    for nom, enfant in base.named_children():
        if nom not in ("double_blocks", "single_blocks"):
            enfant.to(appareil)
    if any(p.device.type != "cuda" for nom, p in base.named_parameters(recurse=False)):
        raise RuntimeError("paramètre de premier niveau du DiT resté en mémoire vive")
    dechargement = Dechargement(base, appareil)
    rapport["etapes"]["chargement_s"] = round(time.time() - t, 1)
    rapport["ram_pic_apres_chargement_gio"] = _rss_pic_gio()

    noir = Image.new("RGB", (args.resolution, args.resolution), (0, 0, 0))
    with torch.no_grad():
        fond = ae.encode(jeu.transform(noir).unsqueeze(0).to(appareil).to(torch.float32)).repeat(1, 1, 2, 3)

    texte = TexteEnCache(textes, appareil)
    enveloppe = DitSansDoublonCfg(modele)
    residents = dechargement.residents_possibles(int(a.reserve_gio * 2 ** 30)) if a.residents is None \
        else a.residents
    essais = []
    while True:
        dechargement.placer(residents)
        torch.cuda.reset_peak_memory_stats()
        t = time.time()
        try:
            resultat = entraineur.inference(lot, enveloppe, texte, ae, _Accelerateur(appareil), seed=args.seed,
                                            resolution=args.resolution, background=fond,
                                            guidance=args.guidance,
                                            remove_background=args.inference_remove_background,
                                            drop_background_tokens=args.inference_drop_background_tokens,
                                            num_steps=args.inference_num_steps)
            essais.append({"blocs_residents": residents, "duree_s": round(time.time() - t, 1),
                           "carte_pic_gio": _gio(torch.cuda.max_memory_allocated())})
            break
        except torch.OutOfMemoryError as erreur:
            essais.append({"blocs_residents": residents, "duree_s": round(time.time() - t, 1),
                           "panne": "OutOfMemoryError: %s" % str(erreur).splitlines()[0][:200]})
            gc.collect()
            torch.cuda.empty_cache()
            if residents == 0:
                rapport["essais"] = essais
                raise
            residents //= 2
    rapport["essais"] = essais
    rapport["blocs"] = {"total": len(dechargement.blocs), "residents": residents,
                        "amenes_gio_par_inference": _gio(dechargement.octets_amenes)}
    rapport["cfg"] = {"appels": enveloppe.appels, "appels_sur_une_moitie": enveloppe.appels_divises}

    sortie = Path(a.sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    identifiant = inf.safe_id(str(lot["id"][0]))
    brut = sortie / ("%s_%s.png" % (identifiant, a.tache))
    resultat.save(brut, format="PNG")
    cible = "albedo" if a.tache == "albedo" else "roughness_metallic"
    planche = inf.make_eval_composite(lot["image_dir"][0], resultat, lot["render_path"][0], args.resolution,
                                      "bump_normal_world", cible)
    chemin_planche = sortie / ("%s_%s_planche.png" % (identifiant, a.tache))
    planche.save(chemin_planche, format="PNG")
    rapport.update({"resultat": str(brut), "planche": str(chemin_planche), "taille": list(resultat.size),
                    "ram_pic_gio": _rss_pic_gio(), "duree_s": round(time.time() - debut, 1)})
    (sortie / ("%s_%s.json" % (identifiant, a.tache))).write_text(json.dumps(rapport, ensure_ascii=False,
                                                                             indent=1))
    return rapport


def main(arguments: list[str] | None = None) -> int:
    racine = Path(os.environ.get("ULTRATEX_RACINE", Path.home() / "AuroraIA/modele/external/UltraTex"))
    analyse = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    analyse.add_argument("eval_json")
    analyse.add_argument("sortie")
    analyse.add_argument("--tache", choices=("albedo", "mr"), default="albedo")
    analyse.add_argument("--resolution", type=int, default=2048)
    analyse.add_argument("--pas", type=int, default=25)
    analyse.add_argument("--guidage", type=float, default=4.0)
    analyse.add_argument("--graine", type=int, default=42)
    analyse.add_argument("--reserve-gio", type=float, default=7.0,
                         help="mémoire de carte gardée pour les activations avant de placer des blocs résidents")
    analyse.add_argument("--residents", type=int, default=None, help="nombre de blocs résidents imposé")
    analyse.add_argument("--lora", default=None)
    analyse.add_argument("--decodeur", default=None)
    a = analyse.parse_args(arguments)
    a.lora = a.lora or str(racine / ("checkpoints/flux2/lora" if a.tache == "albedo" else
                                     "checkpoints/flux2_mr/lora"))
    a.decodeur = a.decodeur or str(racine / "checkpoints/flux2/decoder.pt")
    a.eval_json, a.sortie = str(Path(a.eval_json).resolve()), str(Path(a.sortie).resolve())
    for variable in ("KLEIN_9B_BASE_MODEL_PATH", "AE_MODEL_PATH", "QWEN3_8B_PATH"):
        if not os.environ.get(variable) or not Path(os.environ[variable]).exists():
            raise SystemExit("variable %s absente ou chemin introuvable" % variable)
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    sys.path.insert(0, str(racine))
    os.chdir(racine)
    print(json.dumps(executer(a), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
