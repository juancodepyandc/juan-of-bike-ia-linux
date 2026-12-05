"""momask_plongements — plongements texte et mouvement de l'évaluateur de HumanML3D, lancé DANS l'environnement de MoMask.

Ce programme est exécuté par juge_3d/phrase_mouvement.py avec l'interpréteur de l'environnement conda de MoMask et
le dossier de MoMask pour dossier courant (son code et ses points de contrôle s'y importent tels quels). Il ne
réimplémente rien : les vecteurs de 263 dimensions sont ceux de `utils.motion_process.process_file` (la chaîne de
préparation de HumanML3D), les mots passent par `utils.word_vectorizer.WordVectorizer` (GloVe et catégories de
HumanML3D), et l'évaluateur est `models.t2m_eval_wrapper.EvaluatorModelWrapper` (Guo et al., CVPR 2022, le juge de
toutes les publications texte→mouvement depuis : R-précision, distance texte-mouvement « MM-Dist »).

Le squelette cible de la préparation est celui du gabarit BVH de MoMask (visualization/data/template.bvh, les
proportions de HumanML3D) : chaque mouvement est d'abord ramené à ces proportions par `uniform_skeleton`.

Entrée (--spec JSON) : {"mouvements": [{"id": str, "npy": chemin (T, 22, 3) à 20 images/s, ordre SMPL}],
                        "textes": [str], "sortie": chemin JSON, "appareil": "cpu" | "cuda"}
Sortie : {"ok": bool, "motif": str|None, "mouvements": {id: [512]}, "textes": [[512]], "jetons": [[str]],
          "images_utilisees": {id: int}}
"""
from __future__ import annotations

import json
import sys
import traceback
from os.path import join as pjoin
from pathlib import Path

MAX_IMAGES = 196            # images : longueur maximale vue par l'évaluateur (EvaluatorModelWrapper.max_motion_length)
UNITE = 4                   # images : l'encodeur de mouvement travaille par blocs de 4 (opt.unit_length)
MAX_MOTS = 20               # mots : longueur maximale d'une phrase (opt.max_text_len)
SEUIL_PIEDS = 0.002         # m²/image : seuil de contact des pieds de HumanML3D (process_file(…, 0.002))
REORDRE_INV = [0, 1, 5, 9, 2, 6, 10, 3, 7, 11, 4, 8, 12, 14, 18, 13, 15, 19, 16, 20, 17, 21]   # gabarit → SMPL


def _jetons(nlp, phrase: str) -> list[str]:
    """Préparation des phrases de HumanML3D (text_process.process_text) : lemmes des noms et verbes sauf « left »,
    mots non alphabétiques retirés, chaque mot suivi de sa catégorie."""
    doc = nlp(phrase.replace("-", ""))
    out = []
    for t in doc:
        w = t.text
        if not w.isalpha():
            continue
        if t.pos_ in ("NOUN", "VERB") and w != "left":
            out.append("%s/%s" % (t.lemma_, t.pos_))
        else:
            out.append("%s/%s" % (w, t.pos_))
    return out


def main() -> int:
    spec = json.loads(Path(sys.argv[sys.argv.index("--spec") + 1]).read_text(encoding="utf-8"))
    sortie = Path(spec["sortie"])
    try:
        import numpy as np
        import torch
        import spacy
        import utils.motion_process as mp
        from common.skeleton import Skeleton
        from models.t2m_eval_wrapper import EvaluatorModelWrapper
        from utils.get_opt import get_opt
        from utils.paramUtil import t2m_kinematic_chain, t2m_raw_offsets
        from utils.word_vectorizer import WordVectorizer
        from visualization.joints2bvh import Joint2BVHConvertor

        appareil = torch.device(spec.get("appareil") or "cpu")
        # préparation de HumanML3D : constantes du module (motion_process.__main__ pour « t2m »)
        mp.l_idx1, mp.l_idx2 = 5, 8
        mp.fid_r, mp.fid_l = [8, 11], [7, 10]
        mp.face_joint_indx = [2, 1, 17, 16]
        mp.r_hip, mp.l_hip = 2, 1
        mp.joints_num = 22
        mp.n_raw_offsets = torch.from_numpy(t2m_raw_offsets)
        mp.kinematic_chain = t2m_kinematic_chain
        conv = Joint2BVHConvertor()
        import visualization.Animation as Animation
        repos = Animation.positions_global(conv.template)[0][REORDRE_INV]          # (22, 3), ordre SMPL
        mp.tgt_offsets = Skeleton(mp.n_raw_offsets, mp.kinematic_chain, "cpu").get_offsets_joints(
            torch.from_numpy(np.asarray(repos, dtype=np.float32)))
        opt = get_opt(pjoin("checkpoints", "t2m", "Comp_v6_KLD005", "opt.txt"), appareil)
        moyenne = np.load(pjoin("checkpoints", "t2m", "Comp_v6_KLD005", "meta", "mean.npy"))
        ecart = np.load(pjoin("checkpoints", "t2m", "Comp_v6_KLD005", "meta", "std.npy"))
        evaluateur = EvaluatorModelWrapper(opt)
        mots = WordVectorizer(pjoin(".", "glove"), "our_vab")
        nlp = spacy.load("en_core_web_sm")

        plong_m, utilisees = {}, {}
        for m in spec["mouvements"]:
            pos = np.load(m["npy"]).astype(np.float64)
            vec = mp.process_file(pos, SEUIL_PIEDS)[0]
            n = min(len(vec), MAX_IMAGES) // UNITE * UNITE
            if n < UNITE:
                raise ValueError("mouvement %s trop court pour l'évaluateur (%d images)" % (m["id"], len(vec)))
            # un clip plus long que 196 images est vu sur ses 196 premières (c'est le protocole) : le rapport le dit
            x = (vec[:n] - moyenne) / ecart
            e = evaluateur.get_motion_embeddings(torch.from_numpy(x[None]).float(), torch.tensor([n]))
            plong_m[m["id"]] = e[0].cpu().numpy().tolist()
            utilisees[m["id"]] = int(n)
        plong_t, jetons_tous = [], []
        for phrase in spec["textes"]:
            jetons = _jetons(nlp, phrase)
            if len(jetons) < MAX_MOTS:
                jetons = ["sos/OTHER"] + jetons + ["eos/OTHER"]
                longueur = len(jetons)
                jetons = jetons + ["unk/OTHER"] * (MAX_MOTS + 2 - longueur)
            else:
                jetons = ["sos/OTHER"] + jetons[:MAX_MOTS] + ["eos/OTHER"]
                longueur = len(jetons)
            we, po = zip(*(mots[j] for j in jetons))
            we = torch.from_numpy(np.asarray(we, dtype=np.float32))[None]
            po = torch.from_numpy(np.asarray(po, dtype=np.float32))[None]
            with torch.no_grad():
                t = evaluateur.text_encoder(we.to(appareil), po.to(appareil), torch.tensor([longueur]))
            plong_t.append(t[0].cpu().numpy().tolist())
            jetons_tous.append(jetons[:longueur])
        out = {"ok": True, "motif": None, "mouvements": plong_m, "textes": plong_t, "jetons": jetons_tous,
               "images_utilisees": utilisees}
    except Exception as exc:  # noqa: BLE001 - la panne est rendue telle quelle au juge
        out = {"ok": False, "motif": "%s: %s" % (type(exc).__name__, exc), "trace": traceback.format_exc()[-3000:]}
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(json.dumps(out), encoding="utf-8")
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
