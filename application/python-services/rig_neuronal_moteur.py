"""Moteur SkinTokens / TokenRig exécuté dans SON environnement (sous-processus de `rig_neuronal`).

Ce fichier ne s'exécute PAS dans l'environnement de l'application : `rig_neuronal.rigger` le lance avec le
Python de l'environnement dédié (`~/.local/share/auroraia/envs/skintokens`), répertoire courant = racine de la
copie de SkinTokens (le code du moteur y lit `experiments/…` et `models/Qwen3-0.6B` en chemins relatifs).

Entrée (`--entree`, .npz écrit par `rig_neuronal`) :
    sommets (N, 3) float32 — maillage SOUDÉ, en repère monde glTF (Y vers le haut) ;
    faces   (F, 3) int64   — triangles sur les sommets soudés.

Ce que fait le moteur, sans aucune règle propre à un sujet :
1. passe du repère glTF (Y vers le haut) au repère Blender (Z vers le haut), celui dans lequel les données
   d'entraînement ont été lues (chargeur Blender du dépôt d'origine) ;
2. applique la transformation de prédiction du point de contrôle (cube [-1, 1], normales unitaires,
   échantillonnage de surface) et en déduit la similitude exacte entre repère d'origine et repère normalisé ;
3. génère, par le modèle autorégressif, la séquence squelette puis jetons de peau ;
4. évalue le champ de poids du décodeur (FSQ-CVAE) DIRECTEMENT aux sommets d'origine : le décodeur est une
   attention croisée point par point (requête = position + normale d'un point de surface, clés = jetons du
   squelette et de la forme), il se lit en tout point de la surface. Aucun report d'échantillons vers les
   sommets n'est alors nécessaire ; les poids aux échantillons sont rendus aussi, pour mesurer ce qu'aurait coûté
   le report par plus proches voisins du dépôt d'origine ;
5. rend articulations (repère glTF d'origine), parents, noms, poids creux (8 plus fortes influences par
   sommet et somme totale) et mesures (durées, mémoire graphique).

Sortie : `--sortie` (.npz) et `--sortie`.json (rapport). Code de retour 0 si un rig complet a été produit,
2 sinon ; le motif est toujours écrit dans le rapport.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

import numpy as np

# glTF (Y vers le haut) -> Blender (Z vers le haut) : (x, y, z) -> (x, -z, y). Matrice orthogonale.
GLTF_VERS_BLENDER = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])
INFLUENCES_RENDUES = 8


def _ecrire_rapport(chemin: Path, rapport: dict) -> None:
    chemin.with_suffix(".json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")


def _creux(poids: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Les k plus fortes influences de chaque ligne (indices, valeurs) et la somme totale de la ligne."""
    k = min(k, poids.shape[1])
    idx = np.argpartition(-poids, kth=k - 1, axis=1)[:, :k]
    val = np.take_along_axis(poids, idx, axis=1)
    ordre = np.argsort(-val, axis=1)
    return (np.take_along_axis(idx, ordre, axis=1).astype(np.int32),
            np.take_along_axis(val, ordre, axis=1).astype(np.float32),
            poids.sum(axis=1).astype(np.float32))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--entree", required=True)
    ap.add_argument("--sortie", required=True)
    ap.add_argument("--ckpt", default="experiments/articulation_xl_quantization_256_token_4/grpo_1400.ckpt")
    ap.add_argument("--classe", default="articulation")
    ap.add_argument("--graine", type=int, default=0)
    ap.add_argument("--faisceaux", type=int, default=10)
    ap.add_argument("--top_k", type=int, default=5)
    ap.add_argument("--top_p", type=float, default=0.95)
    ap.add_argument("--temperature", type=float, default=1.0)
    ap.add_argument("--penalite_repetition", type=float, default=2.0)
    ap.add_argument("--longueur_max", type=int, default=2048)
    ap.add_argument("--points_par_lot", type=int, default=32768)
    ap.add_argument("--os_par_lot", type=int, default=8)
    a = ap.parse_args(argv)

    sortie = Path(a.sortie)
    rapport: dict = {"ok": False, "motif": None, "durees_s": {}, "parametres": vars(a).copy()}
    t0 = time.perf_counter()
    try:
        import torch
        if not torch.cuda.is_available():
            rapport["motif"] = "aucune carte graphique CUDA visible par le moteur"
            _ecrire_rapport(sortie, rapport)
            return 2
        sys.path.insert(0, os.getcwd())
        from src.model.tokenrig import TokenRig, decode  # noqa: E402
        from src.data.transform import Transform  # noqa: E402
        from src.rig_package.info.asset import Asset  # noqa: E402

        np.random.seed(a.graine)
        import random
        random.seed(a.graine)
        torch.manual_seed(a.graine)
        torch.cuda.manual_seed_all(a.graine)

        donnees = np.load(a.entree)
        sommets = np.asarray(donnees["sommets"], dtype=np.float64)
        faces = np.asarray(donnees["faces"], dtype=np.int64)
        rapport["entree"] = {"sommets": int(len(sommets)), "faces": int(len(faces))}

        # 1. repère Blender
        p_b = sommets @ GLTF_VERS_BLENDER.T
        asset = Asset(vertices=p_b.astype(np.float32), faces=faces.astype(np.int32))
        asset.build_normals()

        # 2. modèle et transformation de prédiction du point de contrôle
        t = time.perf_counter()
        modele = TokenRig.load_from_system_checkpoint(checkpoint_path=a.ckpt)
        modele = modele.to("cuda").eval()
        rapport["durees_s"]["chargement"] = round(time.perf_counter() - t, 2)
        rapport["memoire_apres_chargement_mio"] = round(torch.cuda.memory_allocated() / 2**20, 1)

        # Nomenclature : le tokenizer du dépôt reçoit `order_config` mais ne construit jamais l'ordre des parties,
        # si bien que les noms sont toujours `bone_i`. L'ordre est construit ici depuis le point de contrôle ;
        # les noms d'un gabarit (VRoid, Mixamo) ne sont posés que si le modèle a émis les jetons de partie
        # correspondants et assez d'os (sinon `bone_i`, motif rendu).
        rapport["nomenclature"] = None
        cfg_ordre = (modele.tokenizer_config or {}).get("order_config")
        if cfg_ordre and getattr(modele.tokenizer, "order", None) is None:
            try:
                from src.data.order import Order  # noqa: E402
                modele.tokenizer.order = Order.parse(**cfg_ordre)
                rapport["nomenclature"] = "gabarits " + ", ".join(sorted(cfg_ordre.get("skeleton_path", {})))
            except Exception as exc:
                rapport["nomenclature"] = f"ordre des parties illisible : {exc}"

        transformation = Transform.parse(**modele.transform_config["predict_transform"])
        avant = asset.vertices.astype(np.float64).copy()
        transformation.apply(asset)
        apres = asset.vertices.astype(np.float64)
        # similitude apres = s·avant + c (affine du dépôt : translation puis échelle uniforme)
        etendue_avant = avant.max(0) - avant.min(0)
        etendue_apres = apres.max(0) - apres.min(0)
        axe = int(np.argmax(etendue_avant))
        s = float(etendue_apres[axe] / etendue_avant[axe])
        c = (apres - s * avant).mean(0)
        residu = float(np.abs(apres - (s * avant + c)).max())
        if residu > 1e-4:
            rapport["motif"] = f"transformation de prédiction non affine-uniforme (résidu {residu:.3g})"
            _ecrire_rapport(sortie, rapport)
            return 2
        rapport["normalisation"] = {"echelle": s, "decalage": c.tolist(), "residu": residu}

        ech_v = torch.from_numpy(np.asarray(asset.sampled_vertices, dtype=np.float32)).cuda()
        ech_n = torch.from_numpy(np.asarray(asset.sampled_normals, dtype=np.float32)).cuda()
        rapport["echantillons"] = int(ech_v.shape[0])

        # 3. génération
        torch.cuda.reset_peak_memory_stats()
        t = time.perf_counter()
        with torch.no_grad():
            res = modele.generate(
                vertices=ech_v, normals=ech_n, cls=a.classe, return_decode_dict=True,
                max_length=a.longueur_max, top_k=a.top_k, top_p=a.top_p, temperature=a.temperature,
                repetition_penalty=a.penalite_repetition, num_return_sequences=1, num_beams=a.faisceaux,
                do_sample=True,
            )
        torch.cuda.synchronize()
        rapport["durees_s"]["generation"] = round(time.perf_counter() - t, 2)
        ids = res.output_ids
        rapport["jetons"] = int(ids.shape[0])

        # 4a. poids aux échantillons (chemin du dépôt d'origine)
        t = time.perf_counter()
        def decoder():
            with torch.no_grad(), torch.autocast(device_type="cuda", dtype=torch.bfloat16):   # comme dans generate()
                return decode(cond=res.cond, cond_latents=res.cond_latents, inputs_ids=ids,
                              tokenizer=modele.tokenizer, tokens_per_skin=modele.tokens_per_skin, vae=modele.vae)
        try:
            d = decoder()
        except AssertionError as exc:          # gabarit de noms plus long que le squelette généré
            modele.tokenizer.order = None
            rapport["nomenclature"] = f"noms du gabarit non posés ({exc})"
            d = decoder()
        sortie_squelette = d["detokenize_output"]
        if d["skin_pred"] is None:
            rapport["motif"] = ("séquence incomplète : le modèle a rendu un squelette de "
                                f"{sortie_squelette.J} os sans tous ses jetons de peau ({rapport['jetons']} jetons, "
                                f"longueur maximale {a.longueur_max})")
            _ecrire_rapport(sortie, rapport)
            return 2
        poids_ech = d["skin_pred"].float().clamp_min(0).cpu().numpy()
        J = int(sortie_squelette.J)

        # 4b. champ de poids évalué aux sommets d'origine (même décodeur, autres points de requête)
        inv_v = torch.from_numpy(apres.astype(np.float32)).cuda()
        inv_n = torch.from_numpy(np.asarray(asset.vertex_normals, dtype=np.float32)).cuda()
        requetes = torch.cat([inv_v, inv_n], dim=-1)
        ou_eos = int(torch.where(ids == modele.tokenizer.eos)[0][0])
        jetons_peau = ids[ou_eos + 1: ou_eos + 1 + J * modele.tokens_per_skin]
        vae = modele.vae
        cond_lat = res.cond_latents.unsqueeze(0)
        n = requetes.shape[0]
        poids = torch.zeros((n, J), dtype=torch.float32)
        with torch.no_grad(), torch.autocast(device_type="cuda", dtype=torch.bfloat16):
            for j0 in range(0, J, a.os_par_lot):
                j1 = min(J, j0 + a.os_par_lot)
                b = j1 - j0
                ind = (jetons_peau[j0 * modele.tokens_per_skin: j1 * modele.tokens_per_skin]
                       - modele.tokenizer.vocab_size).unsqueeze(0)
                z = vae.model.FSQ.indices_to_codes(ind).reshape(b, modele.tokens_per_skin, -1)
                if vae.sample_tokens != vae.compress_tokens:
                    z = vae.up_perceiver(z)
                zz = vae.model.post_quant(torch.cat([z, cond_lat.repeat(b, 1, 1)], dim=1))
                cache = None
                for i0 in range(0, n, a.points_par_lot):
                    q = requetes[i0: i0 + a.points_par_lot].unsqueeze(0).repeat(b, 1, 1).to(zz.dtype)
                    q = torch.cat([vae.model.embedder(q[..., :3]), q[..., 3:]], dim=-1)
                    logits, cache = vae.model.decoder(zz, q, cache)
                    poids[i0: i0 + q.shape[1], j0:j1] = logits[..., 0].float().permute(1, 0).cpu()
        torch.cuda.synchronize()
        rapport["durees_s"]["champ_aux_sommets"] = round(time.perf_counter() - t, 2)
        rapport["memoire_pic_alloue_mio"] = round(torch.cuda.max_memory_allocated() / 2**20, 1)
        rapport["memoire_pic_reserve_mio"] = round(torch.cuda.max_memory_reserved() / 2**20, 1)

        # 5. retour au repère glTF d'origine
        def vers_origine(p: np.ndarray) -> np.ndarray:
            return ((np.asarray(p, dtype=np.float64) - c) / s) @ GLTF_VERS_BLENDER  # inverse = transposée

        articulations = vers_origine(sortie_squelette.joints)
        ech_origine = vers_origine(ech_v.cpu().numpy())
        idx, val, tot = _creux(poids.numpy(), INFLUENCES_RENDUES)
        e_idx, e_val, e_tot = _creux(poids_ech, INFLUENCES_RENDUES)
        noms = list(sortie_squelette.joint_names or [f"bone_{i}" for i in range(J)])
        np.savez(
            sortie,
            articulations=articulations.astype(np.float64),
            parents=np.asarray(sortie_squelette.parents, dtype=np.int32),
            noms=np.asarray(noms),
            poids_idx=idx, poids_val=val, poids_somme=tot,
            echantillons=ech_origine.astype(np.float32),
            ech_idx=e_idx, ech_val=e_val, ech_somme=e_tot,
        )
        rapport.update({
            "ok": True,
            "os": J,
            "classe_demandee": a.classe,
            "classe_rendue": sortie_squelette.cls,
            "noms_du_gabarit": int(sum(1 for x in noms if not str(x).startswith("bone_"))),
            "racines": int(sum(1 for p in sortie_squelette.parents if p < 0)),
        })
        rapport["durees_s"]["total"] = round(time.perf_counter() - t0, 2)
        _ecrire_rapport(sortie, rapport)
        return 0
    except Exception as exc:  # le rapport porte toujours le motif
        rapport["motif"] = f"{type(exc).__name__}: {exc}"
        rapport["trace"] = traceback.format_exc()[-4000:]
        try:
            import torch
            if torch.cuda.is_available():
                rapport["memoire_pic_reserve_mio"] = round(torch.cuda.max_memory_reserved() / 2**20, 1)
        except Exception:
            pass
        rapport["durees_s"]["total"] = round(time.perf_counter() - t0, 2)
        _ecrire_rapport(sortie, rapport)
        return 2


if __name__ == "__main__":
    sys.exit(main())
