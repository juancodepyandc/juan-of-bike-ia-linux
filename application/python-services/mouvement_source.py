"""mouvement_source — choisir la SOURCE d'un mouvement avant de la transférer au personnage.

28/11/2026. Demande : « une escrimeuse qui salue puis se met en garde ». Le générateur texte→mouvement (MoMask, appelé
par rigify_autorig._apply_mia_motion) rendait un BVH où le personnage MARCHE 3,7 m et où le cou, l'épaule, le bras
et l'avant-bras gauches tournent de 160 à 170° en une image (images 185 à 188). Le pipeline prenait le premier
tirage sans le regarder. Le transfert est fidèle (transfert_mouvement.py) : le défaut livré est celui de la source.

CAUSE MESURÉE DU SAUT (juge_3d/source_mouvement.py, sur le fichier du banc) : pendant ces images, la direction des
os (ce que les positions des articulations montrent) ne change que de 12 à 31° par image ; la rotation de 170° est
une TORSION autour de l'os lui-même. MoMask génère des positions d'articulations ; son convertisseur en BVH retrouve
les rotations par cinématique inverse (visualization/joints2bvh.py), et une position ne fixe pas la torsion d'un os
qui n'a qu'un enfant : elle est choisie image par image, et elle bascule d'un demi-tour. Le transfert, fidèle,
reporte cette bascule sur la peau.

CE QUE CE MODULE FAIT, pour une demande :
  1. Lit la demande (contrat de lecture_demande.py : mouvement, mouvement_en) et en tire la SUITE D'ACTIONS par le
     modèle de langage local (`suite_d_actions`) — aucune liste de mots : la phrase est comprise, pas reconnue.
  2. Obtient PLUSIEURS candidats : plusieurs tirages (graines différentes) de chaque générateur installé et
     autorisé (`generateurs_installes`) ; et, quand la phrase enchaîne plusieurs actions, chaque action générée
     seule puis les segments raccordés (`raccorder`).
  3. Mesure chaque candidat seul (juge_3d/source_mouvement.mesurer), répare ce qui se répare sans rien inventer
     (`reparer_torsions`), juge le respect de la phrase sur la planche du squelette par le modèle de vision local
     avec ses témoins (juge_3d/source_mouvement.juger_phrase), écarte les défauts francs, classe le reste
     (`classer`), et rend le meilleur avec le tableau complet — ou dit qu'aucun ne tient, avec le moins mauvais et
     ses défauts.

LOI DE RÉPARATION RETENUE (« balancement pur des os à un enfant », `reparer_torsions(loi="balancement_pur")`)
  Une torsion qui bascule d'un demi-tour sans qu'aucune position d'articulation ne saute PROUVE que les torsions de
  la source sont choisies (cinématique inverse), pas mesurées. Alors, pour chaque os qui n'a qu'un enfant, sa
  rotation relative à son parent devient le balancement pur (arc minimal) qui amène son axe de repos sur la
  direction que la source lui donne, sur tout le clip : la torsion relative, que les positions ne déterminent pas,
  est la torsion nulle. Les os à plusieurs enfants gardent leur repère (leurs enfants le fixent), les extrémités
  leur rotation relative à leur parent. Toutes les positions d'articulations sont conservées (mesuré sur le banc :
  0,0 m d'écart) : rien de ce que la source détermine n'est inventé.
  Mesure du 28/11/2026 sur le BVH du banc (escrimeuse, MoMask « _ik ») : 163,8° par image → 48,5° au plus, aucun
  saut restant, 0,0 m de déplacement d'articulation, torsion relative maximale 177,3° (pied droit, dans la source
  elle-même) → 0°.
LOIS ÉCARTÉES PAR LA MESURE (`comparer_reparations`, même fichier) :
  - continuité de la torsion (retirer la torsion des seuls pas fautifs et porter la correction à la suite) : plus
    de saut et 0,0 m, mais la torsion que la cinématique inverse avait laissé dériver AVANT la bascule est gardée
    jusqu'à la fin du clip — 178,4° de torsion relative au genou gauche, hors de toute amplitude humaine ;
  - interpolation sphérique bornée sur les seules images fautives : plus de saut, mais les articulations bougent de
    25,9 cm (elle remplace aussi la direction des os, qui était juste) : elle invente une position.

PHRASE QUI ENCHAÎNE DES ACTIONS : deux voies, mesurées l'une contre l'autre et contre la phrase entière.
  - RACCORD DE SEGMENTS (`raccorder`, tout générateur) : chaque action générée seule ; chaque segment est posé sur le
    sol du premier, tourné autour de la verticale et translaté pour commencer où et dans la direction où le précédent
    finit ; l'écart de pose au raccord est résorbé sur le début du segment suivant par une décroissance en cosinus
    (« inertialisation », Bollo, GDC 2016 : transitions de 0,2 à 0,5 s) ; le segment précédent n'est jamais modifié.
  - SUITE LATENTE (`GenerateurMotionStreamer.generer_suite`) : MotionStreamer est autorégressif et causal ; chaque
    action conditionne la suite des latents, les latents déjà générés restant le préfixe (la façon dont la
    démonstration de flux des auteurs enchaîne deux textes), et le décodeur causal rend un seul clip continu. Le
    modèle de flux entraîné pour cela (BABEL) n'est pas sur le disque : c'est le modèle texte→mouvement qui s'y prête.
  La mesure dit si l'une ou l'autre saute, glisse ou dérive.

CONVERSION DE MOTIONSTREAMER (`GenerateurMotionStreamer.convertir`) : sa représentation à 272 dimensions porte les
  rotations locales de chaque articulation ; elles sont écrites telles quelles sur le squelette de MoMask (variante
  « rotations » : aucune cinématique inverse, donc aucune torsion choisie), après vérification que les articulations
  retombent sur les positions que le générateur a lui-même rendues (`choisir_convention_rotations`) ; les variantes
  « ik » et « brut » passent par la cinématique inverse de MoMask, pour comparaison.

Tout appel à un modèle (langage, vision, génération) est un paramètre injectable : les tests n'en chargent aucun.
Une étape qui ne peut pas conclure le DIT (motif) ; elle ne passe jamais pour un succès et ne bascule jamais en
silence sur un générateur plus faible.

Usage (voir `main`) :
    python mouvement_source.py actions --lecture LECTURE.json --sortie ACTIONS.json
    python mouvement_source.py generer --actions ACTIONS.json --generateur momask --graines 1 2 --dossier D
    python mouvement_source.py mesurer --dossier D
    python mouvement_source.py juger --dossier D --actions ACTIONS.json
    python mouvement_source.py choisir --dossier D --actions ACTIONS.json
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

import numpy as np

SCHEMA = "aurora.mouvement-source.v1"

EXTERNES = Path.home() / ".local" / "share" / "auroraia" / "external"
CONDA = Path(os.environ.get("AURORA_MOMASK_CONDA") or Path.home() / ".local" / "opt" / "miniforge3" / "bin" / "conda")
MOTIONSTREAMER = Path(os.environ.get("AURORA_MOTIONSTREAMER_HOME") or EXTERNES / "MotionStreamer")
MOTIONSTREAMER_ENV = os.environ.get("AURORA_MOTIONSTREAMER_ENV") or "mstream"
MOMASK = Path(os.environ.get("AURORA_MOMASK_HOME") or EXTERNES / "momask-codes")
MOMASK_ENV = os.environ.get("AURORA_MOMASK_ENV") or "momask"
OLLAMA = os.environ.get("AURORA_OLLAMA_URL", "http://127.0.0.1:11434")

# Définitions et bornes, avec leur origine.
IMAGES_INTERPOLEES_MAX = 4      # images : au-delà, une interpolation n'est plus la réparation d'un saut isolé mais
#                                 l'invention d'un mouvement (0,2 s à 20 images/s, la durée d'un clignement)
FONDU_S = 0.5                   # s : résorption de l'écart de pose à un raccord (Bollo, « Inertialization », GDC 2016 :
#                                 transitions de 0,2 à 0,5 s ; la borne haute, la plus douce)
LONGUEUR_DU_PAS = 0.413         # × taille : longueur d'un pas de marche (règle d'étalonnage des podomètres : 0,413 × la
#                                 taille chez la femme, 0,415 chez l'homme). Un mouvement « sur place » qui finit à plus
#                                 d'un pas de son départ s'est déplacé.
DEPLACEMENT_FRANC = 2.0         # pas : au-delà de deux pas (une foulée) sans que la demande le dise, le sujet marche
INVENTION = 1e-5                # × taille : une réparation qui déplace une articulation de plus que cela invente une
#                                 position (le BVH écrit six décimales : 1e-6 m, soit 6e-7 taille ; ×16 de marge)
REPARATION_PASSES = 3           # passes de réparation au plus : une bascule étalée sur deux images en demande deux
ECART_CONVENTION_M = 0.05      # m : une convention de matrice juste reproduit les positions du générateur à l'écart
#                                 de longueur d'os près entre son squelette et celui de MoMask (centimètres) ; une
#                                 fausse retourne des membres entiers (dizaines de centimètres)
VARIANTES_DEPUIS_POSITIONS = ("ik", "brut")   # BVH écrits depuis des positions par la cinématique inverse de MoMask
VOIES_COMPLETES = ("phrase", "segments", "suite_latente")   # candidats qui portent toute la demande (une action
#                                 seule, voie « actionK », n'en est qu'un morceau : elle ne sert qu'au raccord)
DELAI_VISION_S = 270.0          # s : chargement à froid du modèle de vision compris (mesure du 21/11/2026,
#                                 identite_visuelle.DELAI_VISION_FROID_S)
BANDE_DISTANCE_PHRASE = 0.1    # unité de l'évaluateur de HumanML3D : écart de « MM-Dist » qui sépare les méthodes
#                                 publiées (MoMask 2,958, T2M-GPT 3,118, vrai 2,974 : Guo et al., CVPR 2024, tableau 1) ;
#                                 en dessous, deux candidats sont à égalité de fidélité à la phrase
DELAI_TEXTE_S = 240.0           # s : lecture_demande.DELAI_S (27B chargé à froid sur une carte occupée)


def _sm():
    from juge_3d import source_mouvement as sm
    return sm


def _tm():
    import transfert_mouvement as tm
    return tm


def _ecrire_json(chemin: str | Path, donnees: Any) -> None:
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_suffix(chemin.suffix + ".tmp")
    tmp.write_text(json.dumps(donnees, ensure_ascii=False, indent=1, default=_json_defaut), encoding="utf-8")
    os.replace(tmp, chemin)


def _json_defaut(v: Any) -> Any:
    if isinstance(v, (np.floating,)):
        return float(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, np.ndarray):
        return v.tolist()
    return str(v)


# --------------------------------------------------------------------------- lecture de la demande

def texte_du_mouvement(lecture: dict[str, Any]) -> dict[str, Any]:
    """Le mouvement demandé, tel que le contrat de lecture le donne : le premier sujet qui en porte un (son
    `mouvement_en`, phrase de capture de mouvement en anglais ; son `mouvement` en français), à défaut le mouvement
    de la demande entière. Rend aussi le motif quand il n'y en a pas."""
    if not isinstance(lecture, dict) or lecture.get("source") == "indisponible":
        return {"texte_en": "", "texte": "", "motif": "lecture de la demande indisponible (%s)" % (
            (lecture or {}).get("raison") if isinstance(lecture, dict) else "absente")}
    for s in lecture.get("sujets") or []:
        if isinstance(s, dict) and str(s.get("mouvement_en") or "").strip():
            return {"texte_en": " ".join(str(s["mouvement_en"]).split()),
                    "texte": " ".join(str(s.get("mouvement") or lecture.get("mouvement") or "").split()), "motif": None}
    fr = " ".join(str(lecture.get("mouvement") or "").split())
    if fr:
        return {"texte_en": "", "texte": fr, "motif": "la lecture ne donne pas le mouvement en anglais"}
    return {"texte_en": "", "texte": "", "motif": "la demande ne décrit aucun mouvement"}


CONSIGNE_ACTIONS = (
    "You read the description of a motion performed by one person, and you list its SUCCESSIVE actions in the "
    "order they happen. One action per entry, as a short English phrase with \"a person\" as the actor, in the "
    "present tense, keeping the words of the description. A description of a single action gives a list of one. "
    "Do not add any action the description does not state.\n"
    "Also tell whether the description says or implies that the person ends up somewhere else on the floor than "
    "where it started (\"deplacement\": true), or stays in place (false).\n"
    'Reply ONLY with JSON: {"actions": ["..."], "deplacement": true | false, "justification": "..."}\n'
    "Description: "
)


def _interroger_texte_par_defaut(texte: str) -> str:
    """Le modèle de langage local du pipeline (celui de lecture_demande), réponse JSON, par memoire_gpu.avec_reprise."""
    import lecture_demande
    import memoire_gpu
    try:
        from llm_disponible import resoudre_modele
        modele = resoudre_modele(lecture_demande.MODELE_SOUHAITE, "texte", bavard=False)
    except Exception:  # noqa: BLE001 — sans résolveur, le modèle souhaité
        modele = lecture_demande.MODELE_SOUHAITE

    def appel() -> str:
        corps = json.dumps({"model": modele, "stream": False, "format": "json", "think": False,
                            "options": {"temperature": 0.0, "num_predict": 400},
                            "messages": [{"role": "user", "content": texte}]}).encode("utf-8")
        req = urllib.request.Request(OLLAMA + "/api/chat", data=corps, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=DELAI_TEXTE_S) as rep:
            msg = json.loads(rep.read().decode("utf-8")).get("message") or {}
            return str(msg.get("content") or "")

    return memoire_gpu.avec_reprise(appel)


def suite_d_actions(lecture: dict[str, Any], *, interroger: Callable[[str], str] | None = None) -> dict[str, Any]:
    """Les actions successives du mouvement demandé, et si la demande déplace le sujet. `interroger(texte) -> str`
    est le modèle de langage (injecté pour les tests). Une réponse hors contrat ou un modèle absent rendent
    `source: indisponible` et une seule action (la phrase entière), jamais une suite inventée."""
    m = texte_du_mouvement(lecture)
    sortie: dict[str, Any] = {"schema": SCHEMA + ".actions", "texte_en": m["texte_en"], "texte": m["texte"],
                              "actions": [], "deplacement": None, "source": "indisponible", "motif": m["motif"]}
    base = m["texte_en"] or m["texte"]
    if not base:
        return sortie
    sortie["actions"] = [base]
    interroger = interroger or _interroger_texte_par_defaut
    try:
        brut = interroger(CONSIGNE_ACTIONS + base)
    except Exception as exc:  # noqa: BLE001 — modèle injoignable : dit, la phrase entière reste la seule action
        sortie["motif"] = "modèle de langage indisponible (%s: %s)" % (type(exc).__name__, str(exc)[:200])
        return sortie
    try:
        lu = json.loads(brut) if isinstance(brut, str) else brut
    except ValueError:
        debut, fin = str(brut).find("{"), str(brut).rfind("}")
        try:
            lu = json.loads(str(brut)[debut:fin + 1]) if debut >= 0 < fin else None
        except ValueError:
            lu = None
    actions = lu.get("actions") if isinstance(lu, dict) else None
    if not isinstance(actions, list) or not actions or not all(isinstance(a, str) and a.strip() for a in actions):
        sortie["motif"] = "réponse du modèle hors contrat : %s" % str(brut)[:200]
        sortie["reponse_modele"] = str(brut)[:1000]
        return sortie
    dep = lu.get("deplacement")
    sortie.update({"actions": [" ".join(a.split()) for a in actions][:8],
                   "deplacement": dep if isinstance(dep, bool) else None,
                   "justification": str(lu.get("justification") or "")[:300], "source": "modele", "motif": None,
                   "reponse_modele": str(brut)[:1000]})
    return sortie


# --------------------------------------------------------------------------- générateurs

def _corriger_cadence_bvh(chemin: str | Path, cadence: float) -> None:
    """Réécrit la ligne « Frame Time: » d'un BVH (le convertisseur de MoMask l'écrit toujours à 1/20 s)."""
    p = Path(chemin)
    lignes = p.read_text(encoding="utf-8").splitlines(True)
    for i, l in enumerate(lignes):
        if l.strip().startswith("Frame Time:"):
            lignes[i] = "Frame Time: %.6f\n" % (1.0 / cadence)
            break
    p.write_text("".join(lignes), encoding="utf-8")


class GenerateurMoMask:
    """MoMask (HumanML3D, masques sur VQ-VAE), par momask_generate.generate_motions. Un appel rend `nombre` tirages
    d'une même graine ; chaque tirage donne deux BVH : « ik » (pieds recalés au sol par le convertisseur) et « brut »."""

    nom = "momask"
    cadence = 20.0      # images/s des BVH de MoMask (frametime 1/20 de son convertisseur)

    def __init__(self, generer: Callable[..., dict] | None = None, processeur: bool = False):
        self._generer = generer
        # sur processeur, MoMask (quelques centaines de Mo de poids) ne touche pas la carte : son run_gen lit
        # gpu_id = -1 comme « cpu », et la carte est masquée au processus (CUDA_VISIBLE_DEVICES vide)
        self.processeur = bool(processeur)

    def disponible(self) -> tuple[bool, str]:
        if self._generer is not None:
            return True, ""
        if not (MOMASK / "run_gen.py").is_file():
            return False, "MoMask absent (%s)" % MOMASK
        if not CONDA.is_file():
            return False, "conda absent (%s)" % CONDA
        return True, ""

    def generer(self, texte: str, graine: int, nombre: int, dossier: str | Path,
                duree_s: float | None = None) -> dict[str, Any]:
        dossier = Path(dossier)
        dossier.mkdir(parents=True, exist_ok=True)
        gen = self._generer
        if gen is None:
            import momask_generate
            gen = momask_generate.generate_motions
        ext = "aurora_source_%d_%d" % (os.getpid(), int(time.time() * 1000) % 10_000_000)
        longueur = int(round(duree_s * self.cadence)) if duree_s else 0
        t0 = time.time()
        masque = os.environ.get("CUDA_VISIBLE_DEVICES")
        if self.processeur:
            os.environ["CUDA_VISIBLE_DEVICES"] = ""
        try:
            r = gen(texte, ext=ext, repeat_times=max(1, int(nombre)), gpu_id=-1 if self.processeur else 0,
                    timeout_s=1800 if self.processeur else 900, seed=int(graine), motion_length=longueur)
        finally:
            if self.processeur:
                if masque is None:
                    os.environ.pop("CUDA_VISIBLE_DEVICES", None)
                else:
                    os.environ["CUDA_VISIBLE_DEVICES"] = masque
        if not r.get("ok"):
            return {"ok": False, "motif": "MoMask : %s" % r.get("error"), "candidats": [],
                    "duree_s": round(time.time() - t0, 1)}
        cands = []
        for c in r.get("candidats", r.get("candidates", [])):
            ik = Path(c["bvh_ik"])
            brut = ik.with_name(ik.name.replace("_ik.bvh", ".bvh"))
            for variante, src in (("ik", ik), ("brut", brut)):
                if not src.is_file():
                    continue
                dst = dossier / ("momask_g%d_t%d_%s.bvh" % (graine, int(c.get("index", 0)), variante))
                shutil.copyfile(src, dst)
                cands.append({"generateur": self.nom, "graine": int(graine), "tirage": int(c.get("index", 0)),
                              "variante": variante, "bvh": str(dst), "texte": texte,
                              "dispositif": "processeur" if self.processeur else "carte"})
        return {"ok": bool(cands), "motif": None if cands else "MoMask n'a rendu aucun BVH", "candidats": cands,
                "duree_s": round(time.time() - t0, 1)}


# Programme exécuté par l'interpréteur de l'environnement de MotionStreamer, dans son dossier (ses chemins sont
# relatifs). Il charge l'encodeur de texte (sentence-T5-XXL) SUR LA CARTE en bfloat16 (sur processeur, ses 9,7 Go en
# float32 dépassent la mémoire vive permise), encode tous les textes, le décharge, puis génère chaque travail.
_PROGRAMME_MOTIONSTREAMER = r'''
import functools, json, sys, time
import numpy as np
import torch
torch.load = functools.partial(torch.load, weights_only=False)
spec = json.load(open(sys.argv[1], encoding="utf-8"))
sys.argv = [sys.argv[0], "--resume-pth", spec["tae"], "--resume-trans", spec["transformeur"]]
import options.option_transformer as option_trans
args = option_trans.get_args_parser()
from models.llama_model import LLaMAHF, LLaMAHFConfig
import models.tae as tae
from sentence_transformers import SentenceTransformer
from visualization.recover_visualize import recover_from_local_position, accumulate_rotations
from utils.face_z_align_util import rotation_6d_to_matrix
dev = torch.device(spec.get("dispositif", "cuda"))
torch.set_num_threads(int(spec.get("fils", 4)))
if dev.type == "cpu":
    # l'échantillonneur de diffusion des auteurs écrit « .cuda() » en dur (models/diffusion/gaussian_diffusion.py) :
    # sur processeur, ce déplacement reste sur place (la carte est de toute façon masquée au processus)
    torch.Tensor.cuda = lambda self, *a, **k: self
t0 = time.time()
t5 = SentenceTransformer(spec["encodeur"], device=str(dev), model_kwargs={"torch_dtype": torch.bfloat16})
t5.eval()
textes = sorted({t for j in spec["travaux"] for t in j["textes"]} | {""})
with torch.no_grad():
    plongements = {t: t5.encode(t, convert_to_tensor=True).float().cpu().numpy() for t in textes}
del t5
if dev.type == "cuda":
    torch.cuda.empty_cache()
print("MSTREAM_TEXTES %d %.1fs" % (len(textes), time.time() - t0), flush=True)
net = tae.Causal_HumanTAE(hidden_size=args.hidden_size, down_t=args.down_t, stride_t=args.stride_t,
                          depth=args.depth, dilation_growth_rate=args.dilation_growth_rate, activation="relu",
                          latent_dim=args.latent_dim, clip_range=[-30, 20])
config = LLaMAHFConfig.from_name("Normal_size")
config.block_size = 78
trans = LLaMAHF(config, args.num_diffusion_head_layers, args.latent_dim, dev)
ck = torch.load(args.resume_pth, map_location="cpu")
net.load_state_dict(ck["net"], strict=True)
net.eval().to(dev)
ck = torch.load(args.resume_trans, map_location="cpu")
trans.load_state_dict({(".".join(k.split(".")[1:]) if k.split(".")[0] == "module" else k): v
                       for k, v in ck["trans"].items()}, strict=True)
trans.eval().to(dev)
del ck
ref = torch.from_numpy(np.load("reference_end_latent_t2m_272.npy")).to(dev)
moy = np.load("humanml3d_272/mean_std/Mean.npy")
ect = np.load("humanml3d_272/mean_std/Std.npy")
vide = torch.from_numpy(plongements[""]).float().unsqueeze(0).to(dev)
nj = 22
def suite_latente(liste):
    # Échantillonnage autorégressif de sample_for_eval_CFG_inference (CFG 4, seuil de fin 0,1), étendu à une SUITE de
    # textes comme le fait la démonstration de flux des auteurs (sample_for_eval_CFG_babel_inference_new_demo) : le
    # texte suivant conditionne la suite des latents, les latents déjà générés restant le préfixe causal. Chaque texte
    # a sa part égale du contexte du modèle (78 latents) ; après le premier, la fin n'est acceptée qu'après 10 latents
    # (même règle que la démonstration des auteurs : « k > 10 »).
    xs = None
    bornes = []
    for i, t in enumerate(liste):
        feat = torch.from_numpy(plongements[t]).float().to(dev)
        plafond = int(config.block_size * (i + 1) / len(liste))
        k = 0
        while (0 if xs is None else xs.shape[1]) < plafond:
            x = [] if xs is None else xs
            c = trans.forward_inference(x, feat)[:, -1, :]
            e = trans.forward(x, vide)[:, -1, :]
            z = trans.diff_loss.sample(torch.cat([c, e], dim=0), temperature=1.0, cfg=4.0)
            z = z.chunk(2, dim=0)[0].unsqueeze(0)
            fin = float(torch.sqrt(torch.sum((z - ref) ** 2))) < 0.1
            if fin and (i == 0 or k > 10):
                break
            xs = z if xs is None else torch.cat((xs, z), dim=1)
            k += 1
        bornes.append(0 if xs is None else int(xs.shape[1]))
    return xs, bornes
for job in spec["travaux"]:
    t1 = time.time()
    torch.manual_seed(int(job["graine"]))
    np.random.seed(int(job["graine"]))
    with torch.no_grad():
        lat, bornes = suite_latente(job["textes"])
        if lat is None:
            print("MSTREAM_VIDE %s" % job["sortie"], flush=True)
            continue
        m = net.forward_decoder(lat).squeeze(0).detach().cpu().numpy()
    x = m * ect + moy
    positions = np.asarray(recover_from_local_position(x, nj)).reshape(-1, nj, 3)
    nf = x.shape[0]
    rot = rotation_6d_to_matrix(torch.from_numpy(x[:, 8 + 6 * nj:8 + 12 * nj]).reshape(nf, -1, 6)).numpy()
    cap = accumulate_rotations(rotation_6d_to_matrix(torch.from_numpy(x[:, 2:8])).numpy())
    inv = np.transpose(cap, (0, 2, 1))
    rot[:, 0] = np.matmul(inv, rot[:, 0])
    vit = np.zeros((nf, 3))
    vit[:, 0] = x[:, 0]
    vit[:, 2] = x[:, 1]
    vit[1:] = np.matmul(inv[:-1], vit[1:, :, None]).squeeze(-1)
    tr = np.cumsum(vit, axis=0)
    tr[:, 1] = x[:, 8:8 + 3 * nj].reshape(nf, nj, 3)[:, 0, 1]
    # un latent du TAE causal vaut 4 images (down_t = 2, stride_t = 2) : fin de chaque texte en images
    np.savez(job["sortie"], positions=positions, rotations=rot, translation=tr, cadence=float(spec["cadence"]),
             texte=" | ".join(job["textes"]), graine=int(job["graine"]), bornes_images=np.asarray(bornes) * 4)
    print("MSTREAM_OK %s %d images %.1fs" % (job["sortie"], nf, time.time() - t1), flush=True)
print("MSTREAM_FIN %.1fs" % (time.time() - t0), flush=True)
if dev.type == "cuda":
    # coût mesuré sur la carte : plus grande mémoire allouée par ce processus (encodeur de texte compris)
    print("MSTREAM_CARTE_MAX_GO %.2f" % (torch.cuda.max_memory_allocated() / 1024 ** 3), flush=True)
'''

# Programme exécuté par l'interpréteur de l'environnement de MoMask, dans son dossier : conversion des sorties de
# MotionStreamer en BVH sur le squelette de MoMask (celui que le transfert lit déjà), de deux façons :
#   - « ik », « brut » : depuis les POSITIONS, par la cinématique inverse de MoMask (pieds recalés ou non) ;
#   - « rotations » : depuis les ROTATIONS que MotionStreamer génère lui-même (sa représentation à 272 dimensions les
#     porte) : aucune cinématique inverse, donc aucune torsion choisie. Les deux conventions de matrice (lignes ou
#     colonnes) sont écrites ; la mesure garde celle qui reproduit les positions du générateur.
_PROGRAMME_CONVERSION = r'''
import json, sys
import numpy as np
spec = json.load(open(sys.argv[1], encoding="utf-8"))
from visualization.joints2bvh import Joint2BVHConvertor
from visualization.Quaternions import Quaternions
import visualization.BVH_mod as BVH
conv = Joint2BVHConvertor()
# ordre des articulations : l'articulation k du BVH écrit est l'articulation re_order[k] du générateur (SMPL)
print("ORDRE_DES_ARTICULATIONS " + json.dumps([int(x) for x in conv.re_order]), flush=True)
for job in spec["travaux"]:
    d = np.load(job["npz"])
    pos = np.asarray(d["positions"], dtype=np.float64)
    cad = float(d["cadence"])
    s = job["sorties"]
    if "ik" in s:
        conv.convert(pos, s["ik"], iterations=10, foot_ik=True)
    if "brut" in s:
        conv.convert(pos, s["brut"], iterations=10, foot_ik=False)
    for cle, transposer in (("rotations", False), ("rotations_t", True)):
        if cle not in s:
            continue
        r = np.asarray(d["rotations"], dtype=np.float64)[:, conv.re_order]
        if transposer:
            r = np.swapaxes(r, -1, -2)
        anim = conv.template.copy()
        anim.rotations = Quaternions.from_transforms(r)
        anim.positions = anim.positions[0:1].repeat(len(r), axis=0)
        anim.positions[:, 0] = np.asarray(d["translation"], dtype=np.float64)
        BVH.save(s[cle], anim, names=anim.names, frametime=1.0 / cad, order="zyx", quater=True)
    print("CONVERSION_OK", job["npz"], flush=True)
'''


def _executer_dans_env(env: str, dossier: Path, programme: str, spec: dict[str, Any], journal: Path,
                       delai_s: float) -> tuple[int, str]:
    """Lance `programme` par l'interpréteur de l'environnement conda `env`, dans `dossier`. Un travail marqué
    `dispositif: cpu` ne voit pas la carte (CUDA_VISIBLE_DEVICES vide)."""
    journal.parent.mkdir(parents=True, exist_ok=True)
    chemin_spec = journal.with_suffix(".spec.json")
    _ecrire_json(chemin_spec, spec)
    cmd = [str(CONDA), "run", "-n", env, "--no-capture-output", "python", "-c", programme, str(chemin_spec)]
    environnement = {**os.environ, "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS", "4"),
                     "TOKENIZERS_PARALLELISM": "false"}
    if spec.get("dispositif") == "cpu":
        environnement["CUDA_VISIBLE_DEVICES"] = ""
    import resource
    t0 = time.time()
    try:
        p = subprocess.run(cmd, cwd=str(dossier), capture_output=True, text=True, timeout=delai_s, env=environnement)
        texte = (p.stdout or "") + "\n" + (p.stderr or "")
        code = p.returncode
    except subprocess.TimeoutExpired as exc:
        texte = "délai dépassé (%ds)\n%s" % (delai_s, (exc.stdout or "") if isinstance(exc.stdout, str) else "")
        code = -1
    # coût mesuré : durée et plus grande mémoire vive résidente d'un processus enfant (ru_maxrss, en kio sous Linux)
    pic = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024.0 / 1024.0
    texte += "\nAURORA_COUT duree_s=%.1f memoire_vive_max_go=%.2f code=%s\n" % (time.time() - t0, pic, code)
    journal.write_text(texte, encoding="utf-8")
    return code, texte


class GenerateurMotionStreamer:
    """MotionStreamer (ICCV 2025, licence MIT ; modèle t2m sur HumanML3D en représentation à 272 dimensions, 30
    images/s), dans son environnement conda à part. Jamais branché avant le 28/11/2026. Chaque tirage donne jusqu'à
    trois BVH sur le squelette de MoMask : « rotations » (les rotations du générateur, sans cinématique inverse),
    « ik » et « brut » (depuis ses positions, par la cinématique inverse de MoMask)."""

    nom = "motionstreamer"
    cadence = 30.0      # images/s de la représentation à 272 dimensions (HumanML3D retraité à 30 images/s)

    def __init__(self, executer: Callable[..., tuple[int, str]] | None = None,
                 variantes: tuple[str, ...] = ("rotations", "ik", "brut"), processeur: bool = False):
        self._executer = executer or _executer_dans_env
        self.variantes = variantes
        # sur processeur : encodeur de texte en bfloat16 et modèle de mouvement sans la carte (coût mesuré au banc)
        self.processeur = bool(processeur)

    def disponible(self) -> tuple[bool, str]:
        manque = [p for p in (MOTIONSTREAMER / "Experiments" / "t2m_model" / "latest.pth",
                              MOTIONSTREAMER / "Causal_TAE" / "net_last.pth",
                              MOTIONSTREAMER / "sentencet5-xxl" / "model.safetensors",
                              MOMASK / "visualization" / "joints2bvh.py") if not p.is_file()]
        if manque:
            return False, "MotionStreamer incomplet : %s" % ", ".join(str(p) for p in manque)
        if not CONDA.is_file():
            return False, "conda absent (%s)" % CONDA
        return True, ""

    def generer_lot(self, travaux: list[dict[str, Any]], dossier: str | Path) -> dict[str, Any]:
        """Génère plusieurs (texte ou suite de textes, graine) en un seul chargement des modèles, puis convertit en BVH.
        `travaux` : [{texte | textes, graine, cle}]. Sous le verrou de la carte, préférer `generer_latents` seul (carte)
        puis `convertir` (processeur) hors du verrou."""
        t0 = time.time()
        g = self.generer_latents(travaux, dossier)
        if not g["ok"]:
            return {**g, "candidats": []}
        r = self.convertir(g["travaux"], dossier)
        r["duree_s"] = round(time.time() - t0, 1)
        r["journal"] = g.get("journal")
        return r

    def generer_latents(self, travaux: list[dict[str, Any]], dossier: str | Path) -> dict[str, Any]:
        """La part qui tient la carte : génération des clips (positions et rotations du générateur, en .npz). Écrit
        `dossier/travaux_motionstreamer.json` pour la conversion."""
        dossier = Path(dossier)
        dossier.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        jobs = []
        for w in travaux:
            base = "motionstreamer_%s_g%d" % (w.get("cle", "phrase"), int(w["graine"]))
            textes = [str(x) for x in (w.get("textes") or [w["texte"]])]
            jobs.append({"textes": textes, "texte": " | ".join(textes), "graine": int(w["graine"]),
                         "sortie": str(dossier / (base + ".npz")), "base": base, "cle": w.get("cle", "phrase")})
        spec = {"travaux": [{k: j[k] for k in ("textes", "graine", "sortie")} for j in jobs],
                "tae": "Causal_TAE/net_last.pth", "transformeur": "Experiments/t2m_model/latest.pth",
                "encodeur": "sentencet5-xxl/", "cadence": self.cadence,
                "dispositif": "cpu" if self.processeur else "cuda",
                "fils": int(os.environ.get("OMP_NUM_THREADS", "4"))}
        for j in jobs:
            Path(j["sortie"]).unlink(missing_ok=True)
        code, texte = self._executer(MOTIONSTREAMER_ENV, MOTIONSTREAMER, _PROGRAMME_MOTIONSTREAMER, spec,
                                     dossier / "journal_motionstreamer.txt", 3000.0)
        faits = [j for j in jobs if Path(j["sortie"]).is_file()]
        manques = [j["base"] for j in jobs if not Path(j["sortie"]).is_file()]
        _ecrire_json(dossier / "travaux_motionstreamer.json", faits)
        out = {"ok": bool(faits), "travaux": faits, "manques": manques, "code": code,
               "duree_s": round(time.time() - t0, 1), "journal": str(dossier / "journal_motionstreamer.txt"),
               "motif": None if faits else "MotionStreamer n'a rien produit (code %s) : %s" % (code, texte[-600:])}
        if faits and manques:
            out["motif"] = "travaux sans sortie : %s" % ", ".join(manques)
        return out

    def convertir(self, faits: list[dict[str, Any]], dossier: str | Path) -> dict[str, Any]:
        """La part sur processeur : chaque .npz en BVH sur le squelette de MoMask (variantes « rotations », « ik »,
        « brut »). Une convention de rotations qui ne reproduit pas les positions du générateur est dite (`refus`)."""
        dossier = Path(dossier)
        t0 = time.time()
        conv = []
        for j in faits:
            sorties = {v: str(dossier / ("%s_%s.bvh" % (j["base"], v))) for v in self.variantes if v != "rotations"}
            if "rotations" in self.variantes:
                sorties["rotations"] = str(dossier / ("%s_rotations.bvh" % j["base"]))
                sorties["rotations_t"] = str(dossier / ("%s_rotations_t.bvh" % j["base"]))
            conv.append({"npz": j["sortie"], "sorties": sorties})
        code2, texte2 = self._executer(MOMASK_ENV, MOMASK, _PROGRAMME_CONVERSION, {"travaux": conv},
                                       dossier / "journal_conversion.txt", 1800.0)
        ordre = None
        for ligne in (texte2 or "").splitlines():
            if ligne.startswith("ORDRE_DES_ARTICULATIONS "):
                try:
                    ordre = [int(x) for x in json.loads(ligne.split(" ", 1)[1])]
                except (ValueError, TypeError):
                    ordre = None
        cands, refus = [], []
        for j, c in zip(faits, conv):
            for v in ("ik", "brut"):
                if v in c["sorties"] and Path(c["sorties"][v]).is_file():
                    _corriger_cadence_bvh(c["sorties"][v], self.cadence)
            bornes = None
            try:
                d = np.load(j["sortie"])
                bornes = [int(x) for x in d["bornes_images"]] if "bornes_images" in d.files else None
            except (OSError, ValueError, KeyError):
                bornes = None
            commun = {"generateur": self.nom, "graine": j["graine"], "tirage": 0, "texte": j["texte"], "cle": j["cle"],
                      "bornes_images": bornes}
            if "rotations" in c["sorties"]:
                choix = choisir_convention_rotations(j["sortie"], c["sorties"]["rotations"], c["sorties"]["rotations_t"],
                                                     ordre=ordre)
                if choix.get("bvh"):
                    cands.append({**commun, "variante": "rotations", "bvh": choix["bvh"], "convention": choix})
                else:
                    refus.append({"travail": j["base"], "variante": "rotations", "motif": choix.get("motif"),
                                  "ecarts": choix.get("ecarts")})
            for v in ("ik", "brut"):
                if v in c["sorties"] and Path(c["sorties"][v]).is_file():
                    cands.append({**commun, "variante": v, "bvh": c["sorties"][v]})
        return {"ok": bool(cands), "motif": None if cands else "conversion en BVH impossible (code %s) : %s" % (
            code2, texte2[-600:]), "candidats": cands, "refus": refus, "duree_s": round(time.time() - t0, 1)}

    def generer(self, texte: str, graine: int, nombre: int, dossier: str | Path,
                duree_s: float | None = None) -> dict[str, Any]:
        travaux = [{"texte": texte, "graine": int(graine) + k} for k in range(max(1, int(nombre)))]
        return self.generer_lot(travaux, dossier)

    def generer_suite(self, textes: list[str], graine: int, dossier: str | Path) -> dict[str, Any]:
        """Une suite d'actions dans le modèle même (`suite_latente` du programme) : un seul clip."""
        return self.generer_lot([{"textes": list(textes), "graine": int(graine), "cle": "suite"}], dossier)


def choisir_convention_rotations(npz: str | Path, bvh_lignes: str | Path, bvh_colonnes: str | Path, *,
                                 ordre: list[int] | None = None) -> dict[str, Any]:
    """Des deux BVH écrits depuis les rotations du générateur (matrices lues en lignes ou en colonnes), garde celui
    dont les articulations retombent sur les positions que le générateur a lui-même rendues. Rend l'écart de chacun
    (mètres, médiane et maximum) ; si aucun ne reproduit les positions à la longueur près d'un os, le dit.
    `ordre[k]` : l'articulation du générateur qu'est l'articulation k du BVH (le convertisseur le dit) ; à défaut,
    l'appariement se fait au plus proche à la première image, et le rapport le dit."""
    tm = _tm()
    d = np.load(npz)
    cible = np.asarray(d["positions"], dtype=np.float64)
    ecarts = {}
    for cle, chemin in (("lignes", bvh_lignes), ("colonnes", bvh_colonnes)):
        if not Path(chemin).is_file():
            continue
        b = tm.lire_bvh(chemin)
        cin = tm.cinematique_bvh(b)
        # le canal de position de la racine porte la position ABSOLUE du bassin (convention de MoMask, que suit
        # l'import BVH de Blender) ; le lecteur y ajoute le décalage de la racine : on le retire pour comparer
        pos = cin["positions"] - np.asarray(b["decalages"][b["parents"].index(-1)])[None, None]
        # articulation k du BVH (squelette de MoMask) ↔ articulation du générateur (SMPL) : l'ordre que le
        # convertisseur a employé ; à défaut, la plus proche à la première image (moins sûr : dit dans le rapport)
        if ordre is not None and len(ordre) == pos.shape[1] and max(ordre) < cible.shape[1]:
            appariement = np.asarray(ordre, dtype=int)
            par = "ordre du convertisseur"
        else:
            p0, c0 = pos[0], cible[0]
            appariement = np.linalg.norm(p0[:, None] - c0[None], axis=2).argmin(axis=1)
            par = "plus proche à la première image (ordre du convertisseur inconnu)"
        e = np.linalg.norm(pos - cible[:, appariement], axis=2)
        ecarts[cle] = {"bvh": str(chemin), "ecart_moyen_m": round(float(np.mean(e)), 5),
                       "ecart_median_m": round(float(np.median(e)), 5),
                       "ecart_max_m": round(float(e.max()), 4), "bijectif": bool(len(set(appariement.tolist())) == len(appariement)),
                       "appariement": par}
    if not ecarts:
        return {"bvh": None, "motif": "aucun BVH de rotations écrit", "ecarts": {}}
    meilleure = min(ecarts, key=lambda k: ecarts[k]["ecart_moyen_m"])
    # le squelette du BVH n'a pas exactement les longueurs d'os du générateur : un écart de l'ordre d'une différence
    # de longueur d'os (quelques centimètres) est attendu ; une convention fausse retourne des membres entiers
    ok = ecarts[meilleure]["ecart_moyen_m"] < ECART_CONVENTION_M and ecarts[meilleure]["bijectif"]
    return {"bvh": ecarts[meilleure]["bvh"] if ok else None, "convention": meilleure, "ecarts": ecarts,
            "motif": None if ok else "aucune convention ne reproduit les positions du générateur (écart moyen %.3f m)"
            % ecarts[meilleure]["ecart_moyen_m"]}


class GenerateurHYMotion:
    """HY-Motion 1.0 (gardé par décision de l'utilisateur pour son usage personnel ; sa licence exclut l'UE), par
    hymotion_generate.generate puis hymotion_to_bvh. Son encodeur de texte (Qwen3-8B) tient 16 Go de mémoire vive
    sur processeur : `disponible` le dit quand la mémoire vive libre ne le permet pas."""

    nom = "hymotion"
    cadence = 30.0

    def __init__(self, memoire_vive_max_go: float | None = None):
        self.memoire_vive_max_go = memoire_vive_max_go

    def disponible(self) -> tuple[bool, str]:
        try:
            import hymotion_generate
        except Exception as exc:  # noqa: BLE001
            return False, "hymotion_generate illisible : %s" % exc
        ok, pourquoi = hymotion_generate.available()
        if not ok:
            return False, pourquoi
        if self.memoire_vive_max_go is not None and self.memoire_vive_max_go < 16.0 \
                and os.environ.get("AURORA_HYMOTION_FORCE_CUDA") != "1":
            return False, ("l'encodeur de texte de HY-Motion (Qwen3-8B sur processeur) demande 16 Go de mémoire vive, "
                           "au-delà des %.0f Go permis ici" % self.memoire_vive_max_go)
        return True, ""

    def generer(self, texte: str, graine: int, nombre: int, dossier: str | Path,
                duree_s: float | None = None) -> dict[str, Any]:
        import hymotion_generate
        dossier = Path(dossier)
        t0 = time.time()
        r = hymotion_generate.generate(texte, str(dossier / "hymotion_brut"), duration=duree_s or 4.0,
                                       seeds=max(1, int(nombre)))
        if not r.get("ok"):
            return {"ok": False, "motif": "HY-Motion : %s" % r.get("error"), "candidats": [],
                    "duree_s": round(time.time() - t0, 1)}
        cands = []
        for k, f in enumerate(sorted(x for x in r.get("files", []) if x.endswith(".npz"))):
            # hymotion_to_bvh écrit le BVH depuis les POSITIONS des articulations par la cinématique inverse de MoMask
            # (visualization/joints2bvh.py) : ses torsions sont choisies, pas celles du modèle — variante « ik »
            sortie = dossier / ("hymotion_g%d_t%d_ik.bvh" % (graine, k))
            p = subprocess.run([sys.executable, str(Path(__file__).with_name("hymotion_to_bvh.py")), "--npz", f,
                                "--output", str(sortie), "--fps", "30"], capture_output=True, text=True, timeout=600)
            if sortie.is_file():
                cands.append({"generateur": self.nom, "graine": int(graine), "tirage": k, "variante": "ik",
                              "bvh": str(sortie), "texte": texte})
        rot = self.convertir_rotations([{"npz": f, "graine": int(graine), "tirage": k, "texte": texte}
                                        for k, f in enumerate(sorted(x for x in r.get("files", [])
                                                                     if x.endswith(".npz")))], dossier)
        cands += rot["candidats"]
        return {"ok": bool(cands), "motif": None if cands else "conversion HY-Motion → BVH impossible",
                "candidats": cands, "refus": rot["refus"], "duree_s": round(time.time() - t0, 1)}

    def convertir_rotations(self, tirages: list[dict[str, Any]], dossier: str | Path) -> dict[str, Any]:
        """Variante « rotations » : les rotations LOCALES que HY-Motion génère (ses poses axe-angle SMPL-X, lissées
        sur S³ comme pour la variante « ik ») écrites telles quelles sur le squelette de MoMask, sans cinématique
        inverse, donc sans torsion choisie. Les deux conventions de matrice sont écrites ; on garde celle dont les
        articulations retombent sur celles que le modèle SMPL-X rend pour ces mêmes poses
        (`choisir_convention_rotations`), sinon la variante est refusée et le refus dit l'écart."""
        dossier = Path(dossier)
        travaux, cands, refus = [], [], []
        for t in tirages:
            base = dossier / ("hymotion_g%d_t%d" % (t["graine"], t["tirage"]))
            try:
                r = rotations_hymotion(t["npz"], str(base) + "_rotations.npz", cadence=self.cadence)
            except (OSError, ValueError, KeyError, ImportError) as exc:
                refus.append({"travail": base.name, "variante": "rotations", "motif": "npz illisible : %s" % exc})
                continue
            travaux.append({"npz": r, "sorties": {"rotations": str(base) + "_rotations.bvh",
                                                  "rotations_t": str(base) + "_rotations_t.bvh"},
                            "tirage": t})
        if not travaux:
            return {"candidats": cands, "refus": refus}
        code, texte = _executer_dans_env(MOMASK_ENV, MOMASK, _PROGRAMME_CONVERSION,
                                         {"travaux": [{"npz": w["npz"], "sorties": w["sorties"]} for w in travaux],
                                          "dispositif": "cpu"},
                                         dossier / "journal_conversion_rotations.txt", 1800.0)
        ordre = None
        for ligne in (texte or "").splitlines():
            if ligne.startswith("ORDRE_DES_ARTICULATIONS "):
                try:
                    ordre = [int(x) for x in json.loads(ligne.split(" ", 1)[1])]
                except (ValueError, TypeError):
                    ordre = None
        for w in travaux:
            t = w["tirage"]
            choix = choisir_convention_rotations(w["npz"], w["sorties"]["rotations"], w["sorties"]["rotations_t"],
                                                 ordre=ordre)
            if choix.get("bvh"):
                cands.append({"generateur": self.nom, "graine": int(t["graine"]), "tirage": int(t["tirage"]),
                              "variante": "rotations", "bvh": choix["bvh"], "texte": t["texte"],
                              "convention": choix})
            else:
                refus.append({"travail": Path(w["npz"]).name, "variante": "rotations", "motif": choix.get("motif"),
                              "ecarts": choix.get("ecarts"), "code_conversion": code})
        return {"candidats": cands, "refus": refus}


def rotations_hymotion(npz: str | Path, sortie: str | Path, *, cadence: float = 30.0) -> str:
    """Sortie brute de HY-Motion (poses axe-angle SMPL-X (T,156), trans, betas) → npz du convertisseur de rotations :
    `rotations` (T,22,3,3) locales dans l'ordre de SMPL, `positions` (T,22,3) des articulations que SMPL-X rend pour
    ces poses (la référence de la vérification), `translation` (T,3) position absolue du bassin (convention de
    MoMask), `cadence`. Même lissage S³ que hymotion_to_bvh (les deux variantes partent des mêmes poses)."""
    import torch
    import smplx as _smplx
    import hymotion_to_bvh as h2b
    d = np.load(npz, allow_pickle=True)
    poses = np.asarray(d["poses"], dtype=np.float32)
    trans = np.asarray(d["trans"], dtype=np.float32)
    betas = np.asarray(d["betas"], dtype=np.float32).reshape(1, -1)[:, :10]
    if poses.ndim != 2 or poses.shape[1] < 66 or len(poses) < 2:
        raise ValueError("poses attendues (T≥2, ≥66), reçu %s" % (poses.shape,))
    poses, trans, locales = h2b._smooth_poses_s3(poses, trans)
    n = len(poses)
    corps = _smplx.create(str(h2b.SMPLX_DIR), model_type="smplx", gender="neutral", use_pca=False,
                          flat_hand_mean=True, batch_size=n)
    with torch.no_grad():
        o = corps(betas=torch.from_numpy(np.repeat(betas, n, axis=0)),
                  global_orient=torch.from_numpy(poses[:, 0:3]), body_pose=torch.from_numpy(poses[:, 3:66]),
                  transl=torch.from_numpy(trans))
    positions = o.joints.numpy()[:, :22].astype(np.float64)
    sortie = str(sortie)
    Path(sortie).parent.mkdir(parents=True, exist_ok=True)
    np.savez(sortie, positions=positions, rotations=np.asarray(locales[:, :22], dtype=np.float64),
             translation=positions[:, 0].copy(), cadence=float(cadence))
    return sortie


def generateurs_installes(memoire_vive_max_go: float | None = None) -> dict[str, Any]:
    """Les générateurs texte→mouvement installés, chacun avec sa disponibilité et son motif."""
    out = {}
    for g in (GenerateurMoMask(), GenerateurMotionStreamer(), GenerateurHYMotion(memoire_vive_max_go)):
        ok, pourquoi = g.disponible()
        out[g.nom] = {"generateur": g, "disponible": ok, "motif": pourquoi or None}
    return out


# --------------------------------------------------------------------------- écriture d'un BVH

def ecrire_bvh(modele: dict[str, Any], locales: np.ndarray, positions_racine: np.ndarray, chemin: str | Path,
               pas_s: float | None = None) -> None:
    """Écrit un BVH du squelette de `modele` (un BVH lu par transfert_mouvement.lire_bvh) avec des rotations locales
    (T, J, 3, 3) et la position de la racine (T, 3) : en-tête recopié tel quel, canaux recalculés dans l'ordre de
    chaque articulation (angles déroulés dans le temps : chaque canal reste continu d'une image à l'autre)."""
    tm = _tm()
    texte = Path(modele["chemin"]).read_text(encoding="utf-8", errors="replace")
    entete = texte[:texte.index("MOTION")]
    t_n = len(locales)
    colonnes = []
    racine = modele["parents"].index(-1)
    for j, canaux in enumerate(modele["canaux"]):
        rot = [c[0].upper() for c in canaux if c.lower().endswith("rotation")]
        angles = None
        if len(rot) == 3:
            angles = tm.euler_depuis_matrice(locales[:, j], "".join(rot))
            angles = np.degrees(np.unwrap(np.radians(angles), axis=0))
        k = 0
        for c in canaux:
            if c.lower().endswith("position"):
                axe = "XYZ".index(c[0].upper())
                if j == racine:
                    # convention du lecteur (transfert_mouvement.cinematique_bvh) : position = décalage + canal
                    colonnes.append(positions_racine[:, axe] - modele["decalages"][j][axe])
                else:
                    # un canal de position hors de la racine est recopié tel quel (aucune loi ici ne le change)
                    colonnes.append(_colonne_d_origine(modele, j, c, t_n))
            elif c.lower().endswith("rotation"):
                colonnes.append(angles[:, k] if angles is not None else np.zeros(t_n))
                k += 1
    valeurs = np.stack(colonnes, axis=1)
    pas = float(modele["pas_s"] if pas_s is None else pas_s)
    lignes = [entete, "MOTION\n", "Frames: %d\n" % t_n, "Frame Time: %.6f\n" % pas]
    lignes += [" ".join("%.6f" % x for x in ligne) + "\n" for ligne in valeurs]
    Path(chemin).parent.mkdir(parents=True, exist_ok=True)
    Path(chemin).write_text("".join(lignes), encoding="utf-8")


def _colonne_d_origine(modele: dict[str, Any], j: int, canal: str, t_n: int) -> np.ndarray:
    col = sum(len(c) for c in modele["canaux"][:j]) + modele["canaux"][j].index(canal)
    m = modele["mouvement"]
    return m[:, col] if len(m) == t_n else np.zeros(t_n)


def _fk(modele: dict[str, Any], locales: np.ndarray, positions_racine: np.ndarray) -> np.ndarray:
    """Positions (T, J, 3) des articulations par la cinématique directe du BVH `modele`."""
    parents, dec = modele["parents"], modele["decalages"]
    t_n, j_n = locales.shape[:2]
    w = np.empty_like(locales)
    pos = np.zeros((t_n, j_n, 3))
    for j in _tm().ordre_parent_d_abord(parents):
        p = parents[j]
        if p < 0:
            w[:, j] = locales[:, j]
            pos[:, j] = positions_racine
        else:
            w[:, j] = w[:, p] @ locales[:, j]
            pos[:, j] = pos[:, p] + np.einsum("tab,b->ta", w[:, p], dec[j])
    return pos


def _racine_position(modele: dict[str, Any], cin: dict[str, np.ndarray]) -> np.ndarray:
    racine = modele["parents"].index(-1)
    return cin["positions"][:, racine]


# --------------------------------------------------------------------------- réparation

LOIS_DE_TORSION = ("balancement_pur", "continuite_de_la_torsion")


def torsions_locales(chemin_ou_bvh: str | Path | dict[str, Any]) -> dict[str, Any]:
    """Torsion de chaque os à un enfant relativement à son parent (décomposition balancement-torsion de sa rotation
    locale autour de son axe de repos) : plus grande valeur absolue sur le clip, et à la dernière image, en degrés.
    Une torsion relative de plus d'un demi-tour entre deux segments d'un membre est hors de toute amplitude humaine
    (pronation et supination de l'avant-bras : 80° chacune, Norkin & White 2016) : la mesure le montre."""
    tm = _tm()
    b = chemin_ou_bvh if isinstance(chemin_ou_bvh, dict) else tm.lire_bvh(chemin_ou_bvh)
    cin = tm.cinematique_bvh(b)
    loc = tm.locales_depuis_monde(cin["rotations"], b["parents"])
    out = {}
    for j, n in enumerate(b["noms"]):
        enf = [k for k, q in enumerate(b["parents"]) if q == j]
        if len(enf) != 1 or np.linalg.norm(b["decalages"][enf[0]]) <= 1e-12:
            continue
        tw = np.degrees(np.abs(tm.torsion(loc[:, j], b["decalages"][enf[0]])))
        out[n] = {"max_deg": round(float(tw.max()), 2), "derniere_image_deg": round(float(tw[-1]), 2)}
    pire = max(out.items(), key=lambda kv: kv[1]["max_deg"]) if out else (None, {"max_deg": None})
    return {"par_os": out, "max_deg": pire[1]["max_deg"], "os_du_max": pire[0]}


def reparer_torsions(chemin: str | Path, sortie: str | Path, *, mesure: dict[str, Any] | None = None,
                     loi: str = "balancement_pur", depuis_positions: bool = False) -> dict[str, Any]:
    """Répare les sauts que l'instrument dit faits de torsions seules (aucune position d'articulation ne saute).

    `balancement_pur` (loi retenue) : une torsion qui bascule d'un demi-tour sans que rien ne bouge prouve que les
    torsions de la source sont CHOISIES (cinématique inverse depuis des positions), pas mesurées. Pour chaque os à un
    seul enfant, la rotation relative à son parent devient le balancement pur qui amène son axe de repos sur la
    direction que la source lui donne (arc minimal, torsion relative nulle), sur tout le clip ; les os à plusieurs
    enfants gardent leur repère monde (leurs enfants le fixent), les extrémités leur rotation relative au parent.
    `continuite_de_la_torsion` (loi comparée) : seuls les pas des os en cause, dans les fenêtres des événements,
    perdent leur torsion ; la correction est portée aux images suivantes.
    Les deux conservent toutes les positions d'articulations (mesuré : `ecart_positions_max_m`). Un saut visible dans
    les positions n'est pas réparé : c'est dit.
    `depuis_positions` : le BVH a été écrit depuis des POSITIONS par une cinématique inverse (le générateur le dit :
    variantes « ik » et « brut ») ; ses torsions ne sont alors jamais des données, et le balancement pur s'applique
    même sans saut, dès qu'une torsion relative dépasse l'amplitude humaine."""
    tm, sm = _tm(), _sm()
    rapport: dict[str, Any] = {"loi": loi, "source": str(chemin), "sortie": None, "repare": False, "motif": None}
    if loi not in LOIS_DE_TORSION:
        rapport["motif"] = "loi inconnue : %s" % loi
        return rapport
    try:
        b = tm.lire_bvh(chemin)
    except (OSError, ValueError) as exc:
        rapport["motif"] = "BVH illisible : %s" % exc
        return rapport
    avant = mesure or sm.mesurer(chemin)
    rapport["avant"] = _resume_mesure(avant)
    evs = (avant.get("mesures") or {}).get("sauts", {}).get("evenements", [])
    reparables = [e for e in evs if e["torsion_seule"]]
    rapport["non_reparables"] = [e for e in evs if not e["torsion_seule"]]
    torsions_hors = ((avant.get("mesures") or {}).get("torsions") or {}).get("hors_amplitude") or []
    preuve = bool(reparables) or (depuis_positions and loi == "balancement_pur" and bool(torsions_hors))
    if not preuve:
        rapport["motif"] = ("aucun saut à réparer" if not evs else
                            "les sauts se voient dans les positions des articulations : les réparer inventerait")
        return rapport
    rapport["preuve"] = ("saut de torsion seule" if reparables else
                         "BVH écrit depuis des positions, torsion relative hors amplitude (%s)" % ", ".join(torsions_hors))
    cin = tm.cinematique_bvh(b)
    w = cin["rotations"].copy()
    parents = b["parents"]
    enfants = [[k for k, q in enumerate(parents) if q == j] for j in range(len(parents))]
    pas = float(b["pas_s"])
    palier = math.radians(sm.PALIER_VITESSE_ANGULAIRE * pas)
    t_n = len(w)
    touches: dict[str, list[int]] = {}
    if loi == "balancement_pur":
        for j in tm.ordre_parent_d_abord(parents):
            p = parents[j]
            if len(enfants[j]) != 1 or p < 0:
                continue
            r = np.asarray(b["decalages"][enfants[j][0]], dtype=np.float64)
            if np.linalg.norm(r) <= sm.EPS_DIRECTION:
                continue
            direction = np.einsum("tba,tb->ta", w[:, p], np.einsum("tab,b->ta", cin["rotations"][:, j], r))
            w[:, j] = w[:, p] @ tm.arc_minimal(np.broadcast_to(r, direction.shape), direction)
            touches[b["noms"][j]] = [0, t_n - 1]
    else:
        # fenêtre d'un événement : de l'image qui précède son premier pas fautif à celle qui suit son dernier
        fenetres = [(max(1, e["images"][0] - 1), min(t_n - 1, e["images"][1] + 1)) for e in reparables]
        for _ in range(REPARATION_PASSES):
            change = False
            for j in tm.ordre_parent_d_abord(parents):
                if len(enfants[j]) != 1:
                    continue
                r = np.asarray(b["decalages"][enfants[j][0]], dtype=np.float64)
                if np.linalg.norm(r) <= sm.EPS_DIRECTION:
                    continue
                r = r / np.linalg.norm(r)
                origine = w[:, j].copy()
                marche = np.swapaxes(origine[:-1], -1, -2) @ origine[1:]
                tau = tm.torsion(marche, r)
                angle = tm.angle_de_rotation(marche)
                # un os est en cause dans un événement si l'un de ses pas y est trop rapide (sa torsion ou le pas
                # entier) ; alors tous ses pas de l'événement perdent leur torsion (une bascule s'étale sur plusieurs
                # images : −48°, −168°, −45°, −22° de suite sur le banc), la correction étant portée à la suite
                en_cause = np.zeros(t_n, dtype=bool)
                for e0, e1 in fenetres:
                    rapide = (np.abs(tau[e0 - 1:e1]) > palier) | (angle[e0 - 1:e1] > palier)
                    if rapide.any():
                        en_cause[e0:e1 + 1] = True
                delta = 0.0
                for t in range(1, t_n):
                    if en_cause[t] and abs(float(tau[t - 1])) > 0.0:
                        delta -= float(tau[t - 1])
                        touches.setdefault(b["noms"][j], []).append(t)
                        change = True
                    if delta:
                        w[t, j] = origine[t] @ tm.rotation_axe_angle(r, delta)
            if not change:
                break
    # extrémités : elles gardent leur rotation relative au parent (réparé)
    locales_src = tm.locales_depuis_monde(cin["rotations"], parents)
    for j in tm.ordre_parent_d_abord(parents):
        if not enfants[j] and parents[j] >= 0:
            w[:, j] = w[:, parents[j]] @ locales_src[:, j]
    locales = tm.locales_depuis_monde(w, parents)
    racine_pos = _racine_position(b, cin)
    pos = _fk(b, locales, racine_pos)
    ecart = float(np.max(np.linalg.norm(pos - cin["positions"], axis=2)))
    ecrire_bvh(b, locales, racine_pos, sortie)
    apres = sm.mesurer(sortie)
    relu = tm.cinematique_bvh(tm.lire_bvh(sortie))
    ecart_relu = float(np.max(np.linalg.norm(relu["positions"] - cin["positions"], axis=2)))
    rapport["torsions_avant"] = torsions_locales(b)
    rapport["torsions_apres"] = torsions_locales(sortie)
    rapport.update({"sortie": str(sortie), "repare": True, "os_touches": {k: sorted(set(v)) for k, v in touches.items()},
                    "images_touchees": sorted({t for v in touches.values() for t in v}),
                    "ecart_positions_max_m": round(ecart, 9),
                    "ecart_positions_relu_max_m": round(ecart_relu, 6),
                    "apres": _resume_mesure(apres), "comparaison": tm.comparer_bvh(chemin, sortie)})
    rapport["comparaison"] = {k: rapport["comparaison"].get(k) for k in ("mesurable", "global_deg", "os_touches")}
    if apres.get("mesures", {}).get("sauts", {}).get("evenements"):
        rapport["motif"] = "des sauts restent après réparation"
    return rapport


def reparer_par_interpolation(chemin: str | Path, sortie: str | Path, *,
                              mesure: dict[str, Any] | None = None) -> dict[str, Any]:
    """Loi comparée : interpolation sphérique des rotations LOCALES des os sautés, sur les seules images de chaque
    événement (bornée à IMAGES_INTERPOLEES_MAX), entre la dernière image juste avant et la première juste après."""
    tm, sm = _tm(), _sm()
    rapport: dict[str, Any] = {"loi": "interpolation_spherique_bornee", "source": str(chemin), "sortie": None,
                               "repare": False, "motif": None}
    b = tm.lire_bvh(chemin)
    avant = mesure or sm.mesurer(chemin)
    rapport["avant"] = _resume_mesure(avant)
    evs = (avant.get("mesures") or {}).get("sauts", {}).get("evenements", [])
    if not evs:
        rapport["motif"] = "aucun saut à réparer"
        return rapport
    cin = tm.cinematique_bvh(b)
    loc = tm.locales_depuis_monde(cin["rotations"], b["parents"]).copy()
    t_n = len(loc)
    refuses = []
    from juge_3d.mouvement import _matrices_rotation, _slerp
    for e in evs:
        a, z = e["images"][0], e["images"][1]            # images d'arrivée des pas fautifs
        if z - a + 1 > IMAGES_INTERPOLEES_MAX or a - 1 < 0 or z + 1 >= t_n:
            refuses.append({"images": e["images"], "motif": "fenêtre de %d images (au plus %d)" % (
                z - a + 1, IMAGES_INTERPOLEES_MAX)})
            continue
        for nom in e["articulations"]:
            j = b["noms"].index(nom)
            q0 = tm.quaternion(loc[a - 1, j])
            q1 = tm.quaternion(loc[z + 1, j])
            q0, q1 = q0[[1, 2, 3, 0]], q1[[1, 2, 3, 0]]     # (x, y, z, w) pour _slerp
            s = np.arange(1, z - a + 2, dtype=np.float64) / (z - a + 2)
            q = _slerp(np.ascontiguousarray(np.broadcast_to(q0, (len(s), 4))),
                       np.ascontiguousarray(np.broadcast_to(q1, (len(s), 4))), s)
            loc[a:z + 1, j] = _matrices_rotation(q)
    racine_pos = _racine_position(b, cin)
    pos = _fk(b, loc, racine_pos)
    ecart = np.linalg.norm(pos - cin["positions"], axis=2)
    ecrire_bvh(b, loc, racine_pos, sortie)
    apres = sm.mesurer(sortie)
    rapport["torsions_apres"] = torsions_locales(sortie)
    rapport.update({"sortie": str(sortie), "repare": True, "refuses": refuses,
                    "ecart_positions_max_m": round(float(ecart.max()), 5),
                    "ecart_positions_max_sur_taille": round(float(ecart.max()) / sm.taille(sm.lire(chemin)), 5),
                    "apres": _resume_mesure(apres)})
    if apres.get("mesures", {}).get("sauts", {}).get("evenements"):
        rapport["motif"] = "des sauts restent après interpolation"
    return rapport


def comparer_reparations(chemin: str | Path, dossier: str | Path) -> dict[str, Any]:
    """Les trois lois de réparation sur le même fichier, mesurées avant/après. Une loi n'est retenue que si elle ne
    laisse aucun saut et ne déplace aucune articulation (au-delà de INVENTION × taille : sinon elle invente) ; entre
    celles-là, celle dont la plus grande torsion relative entre deux segments est la plus petite."""
    dossier = Path(dossier)
    stem = Path(chemin).stem
    sm = _sm()
    mesure = sm.mesurer(chemin)
    lois = {loi: reparer_torsions(chemin, dossier / ("%s_%s.bvh" % (stem, loi)), mesure=mesure, loi=loi)
            for loi in LOIS_DE_TORSION}
    lois["interpolation_spherique_bornee"] = reparer_par_interpolation(
        chemin, dossier / ("%s_interpolation.bvh" % stem), mesure=mesure)

    def tient(r: dict[str, Any]) -> bool:
        return bool(r.get("repare")) and not (r.get("apres") or {}).get("sauts_restants")

    h = sm.taille(sm.lire(chemin))
    tenues = [r for r in lois.values() if tient(r) and (r.get("ecart_positions_max_m") or 0.0) <= INVENTION * h]
    retenue = min(tenues, key=lambda r: (r.get("torsions_apres") or {}).get("max_deg") or 0.0)["loi"] \
        if tenues else None
    tableau = {k: {"repare": r.get("repare"), "sauts_restants": (r.get("apres") or {}).get("sauts_restants"),
                   "angle_max_par_image_deg": (r.get("apres") or {}).get("angle_max_par_image_deg"),
                   "ecart_positions_max_m": r.get("ecart_positions_max_m"),
                   "torsion_relative_max_deg": (r.get("torsions_apres") or {}).get("max_deg"),
                   "os_de_la_torsion_max": (r.get("torsions_apres") or {}).get("os_du_max"), "motif": r.get("motif")}
               for k, r in lois.items()}
    return {"fichier": str(chemin), "avant": {**_resume_mesure(mesure), "torsions": torsions_locales(chemin)},
            "lois": lois, "tableau": tableau, "loi_retenue": retenue,
            "motif": None if retenue else ("aucune loi ne répare ce fichier sans laisser de saut ni déplacer une "
                                           "articulation de plus de %.0e × la taille" % INVENTION)}


def _resume_mesure(r: dict[str, Any]) -> dict[str, Any]:
    m = r.get("mesures") or {}
    s = m.get("sauts") or {}
    return {"utilisable": r.get("utilisable"), "motif": r.get("motif"),
            "defauts": [{k: d.get(k) for k in ("type", "gravite", "images", "articulations", "detail")}
                        for d in r.get("defauts", [])],
            "sauts_restants": len(s.get("evenements") or []), "angle_max_par_image_deg": s.get("angle_max_deg"),
            "image_du_max": s.get("image_du_max"), "articulation_du_max": s.get("articulation_du_max")}


# --------------------------------------------------------------------------- raccord de segments

def _lacet(r: np.ndarray, haut: np.ndarray) -> np.ndarray:
    return _tm().torsion(r, haut)


def raccorder(segments: list[str | Path], sortie: str | Path, *, fondu_s: float = FONDU_S) -> dict[str, Any]:
    """Enchaîne des BVH du même squelette (un par action, dans l'ordre). Chaque segment est tourné autour de la
    verticale et translaté horizontalement pour commencer où et vers où le précédent finit ; l'écart de pose au
    raccord (rotations locales, hauteur de la racine) est résorbé sur `fondu_s` secondes du segment suivant par une
    décroissance en cosinus. Rend le rapport (raccords, écarts résorbés, images) ou le motif d'un refus."""
    tm, sm = _tm(), _sm()
    from juge_3d.mouvement import _matrices_rotation, _slerp
    rapport: dict[str, Any] = {"segments": [str(s) for s in segments], "sortie": None, "fait": False, "motif": None,
                               "raccords": []}
    if len(segments) < 2:
        rapport["motif"] = "un seul segment : rien à raccorder"
        return rapport
    lus = []
    for s in segments:
        try:
            lus.append(tm.lire_bvh(s))
        except (OSError, ValueError) as exc:
            rapport["motif"] = "segment illisible (%s) : %s" % (s, exc)
            return rapport
    a0 = lus[0]
    for b in lus[1:]:
        if b["noms"] != a0["noms"] or b["parents"] != a0["parents"] or not np.allclose(b["decalages"], a0["decalages"]):
            rapport["motif"] = "segments de squelettes différents : un raccord demande le même squelette"
            return rapport
        if abs(float(b["pas_s"]) - float(a0["pas_s"])) > 1e-9:
            rapport["motif"] = "segments de cadences différentes (%.4f s / %.4f s)" % (a0["pas_s"], b["pas_s"])
            return rapport
    haut = sm.HAUT
    racine = a0["parents"].index(-1)
    cin0 = tm.cinematique_bvh(a0)
    loc = tm.locales_depuis_monde(cin0["rotations"], a0["parents"])
    rac = cin0["positions"][:, racine].copy()
    # sol de chaque segment : hauteur médiane du point le plus bas du corps (même définition que l'instrument). Les
    # segments sont posés sur le MÊME sol ; sinon le corps monte ou descend d'un segment à l'autre (dérive verticale)
    sol0 = float(np.median((cin0["positions"] @ haut).min(axis=1)))
    pas = float(a0["pas_s"])
    n_fondu = max(1, int(round(fondu_s / pas)))
    for k, b in enumerate(lus[1:], start=1):
        cin = tm.cinematique_bvh(b)
        lb = tm.locales_depuis_monde(cin["rotations"], b["parents"]).copy()
        pb = cin["positions"][:, racine].copy()
        sol_b = float(np.median((cin["positions"] @ haut).min(axis=1)))
        pb = pb + (sol0 - sol_b) * haut
        # lacet : le segment commence dans la direction où le précédent finit
        d = float(_lacet(loc[-1, racine], haut) - _lacet(lb[0, racine], haut))
        r_lacet = tm.rotation_axe_angle(haut, d)
        lb[:, racine] = r_lacet @ lb[:, racine]
        hor0 = pb[0] - (pb[0] @ haut) * haut
        pb = (pb - hor0) @ r_lacet.T
        fin = rac[-1] - (rac[-1] @ haut) * haut
        pb = pb + fin
        # écart de pose au raccord, résorbé sur le début du segment
        ecart_rot = np.swapaxes(lb[0], -1, -2) @ loc[-1]          # lb0 · E = la_fin  → E = lb0ᵀ · la_fin
        ecart_deg = np.degrees(tm.angle_de_rotation(ecart_rot))
        ecart_h = float((rac[-1] - pb[0]) @ haut)
        poids = 0.5 * (1.0 + np.cos(np.pi * np.arange(n_fondu) / n_fondu))   # 1 au raccord → 0
        q_e = tm.quaternion(ecart_rot)[:, [1, 2, 3, 0]]                      # (J, 4) x y z w
        ident = np.tile(np.array([0.0, 0.0, 0.0, 1.0]), (len(q_e), 1))
        for i in range(min(n_fondu, len(lb))):
            lb[i] = lb[i] @ _matrices_rotation(_slerp(ident, q_e, np.full(len(q_e), poids[i])))
            pb[i] = pb[i] + poids[i] * ecart_h * haut
        rapport["raccords"].append({"apres_image": int(len(loc) - 1), "segment": k, "lacet_deg": round(math.degrees(d), 2),
                                    "sol_recale_m": round(sol0 - sol_b, 4),
                                    "ecart_pose_max_deg": round(float(ecart_deg.max()), 2),
                                    "ecart_hauteur_m": round(ecart_h, 4), "fondu_images": n_fondu})
        loc = np.concatenate([loc, lb[1:]], axis=0)
        rac = np.concatenate([rac, pb[1:]], axis=0)
    ecrire_bvh(a0, loc, rac, sortie)
    rapport.update({"sortie": str(sortie), "fait": True, "images": int(len(loc)), "fondu_s": fondu_s})
    return rapport


# --------------------------------------------------------------------------- choix

def _cout(mesure: dict[str, Any]) -> float:
    """Coût des défauts notables (sans dimension : chaque grandeur rapportée à son seuil de notabilité)."""
    sm = _sm()
    m = mesure.get("mesures") or {}
    c = 0.0
    v = ((m.get("sol") or {}).get("glissement") or {}).get("vitesse_moyenne_tailles_s")
    if v:
        c += v / sm.GLISSEMENT_NOTABLE
    tr = m.get("tremblement") or {}
    if tr.get("mesurable"):
        c += tr["part_au_dessus_de_6hz"] / sm.TREMBLEMENT_NOTABLE
    f = m.get("figees") or {}
    c += 10.0 * float(f.get("part") or 0.0)
    c += len((m.get("amplitudes") or {}).get("hors_amplitude") or [])
    return round(c, 4)


def defauts_francs(candidat: dict[str, Any], actions: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Défauts qui écartent un candidat : ceux de l'instrument, le déplacement que la demande ne fait pas, et la
    phrase non respectée quand le juge de vision a séparé ses témoins."""
    sm = _sm()
    mesure = candidat.get("mesure") or {}
    out = [d for d in mesure.get("defauts", []) if d.get("gravite") == "franc"]
    rac = (mesure.get("mesures") or {}).get("racine") or {}
    net = rac.get("deplacement_net_sur_taille")
    if actions and actions.get("deplacement") is False and net is not None \
            and net > DEPLACEMENT_FRANC * LONGUEUR_DU_PAS:
        out.append({"type": "deplacement_non_demande", "gravite": "franc", "valeur": net,
                    "detail": "le sujet finit à %.2f tailles de son départ (%.1f pas) ; la demande le garde sur place"
                              % (net, net / LONGUEUR_DU_PAS)})
    # la même loi dans l'autre sens : une demande qui déplace le sujet (« marche droit devant ») et un sujet qui finit
    # à moins d'un pas de son départ ne se sont pas rencontrés (une marche sur place n'est pas une marche)
    if actions and actions.get("deplacement") is True and net is not None and net < LONGUEUR_DU_PAS:
        out.append({"type": "deplacement_absent", "gravite": "franc", "valeur": net,
                    "detail": "la demande déplace le sujet ; il finit à %.2f taille de son départ (moins d'un pas)"
                              % net})
    ph = candidat.get("phrase") or {}
    if ph.get("verdict") == "ne_respecte_pas":
        out.append({"type": "phrase_non_respectee", "gravite": "franc", "detail": ph.get("motif")})
    return out


def classer(candidats: list[dict[str, Any]], actions: dict[str, Any] | None = None) -> dict[str, Any]:
    """Écarte les candidats à défaut franc, classe les autres (phrase respectée d'abord, puis non jugée ; puis le
    coût des défauts notables), et rend le meilleur — ou dit qu'aucun ne tient, avec le moins mauvais."""
    rang_phrase = {"respecte": 0, "non_juge": 1, None: 1, "ne_respecte_pas": 2}
    tableau = []
    for c in candidats:
        francs = defauts_francs(c, actions)
        mesure = c.get("mesure") or {}
        ligne = {k: c.get(k) for k in ("id", "generateur", "graine", "tirage", "variante", "bvh", "texte", "voie",
                                       "repare_depuis")}
        rac = (mesure.get("mesures") or {}).get("racine") or {}
        sauts = (mesure.get("mesures") or {}).get("sauts") or {}
        ligne.update({"mesurable": mesure.get("mesurable"), "francs": [d["type"] for d in francs],
                      "detail_francs": [d.get("detail") for d in francs],
                      "notables": [d["type"] for d in mesure.get("defauts", []) if d.get("gravite") == "notable"],
                      "cout": _cout(mesure), "phrase": (c.get("phrase") or {}).get("verdict"),
                      "phrase_motif": (c.get("phrase") or {}).get("motif"),
                      "deplacement_net_sur_taille": rac.get("deplacement_net_sur_taille"),
                      "chemin_sur_taille": rac.get("chemin_horizontal_sur_taille"),
                      "saut_max_deg": sauts.get("angle_max_deg"),
                      "distance_phrase": (c.get("correspondance") or {}).get("distance"),
                      "duree_s": (mesure.get("description") or {}).get("duree_s")})
        tableau.append(ligne)
    # Phrase qui enchaîne plusieurs actions, respect non vu : la voie « segments » passe devant. Chacun de ses
    # morceaux est la réponse du générateur à UNE action seule, raccordés dans l'ordre demandé : chaque action y est
    # portée par construction, ce qu'aucun tirage de la phrase entière ne garantit. Observé le 28/11/2026 sur les
    # planches de l'escrimeuse (demande_1/planches_regard) : MoMask et MotionStreamer, phrase entière ou suite
    # latente, saluent et ne se mettent pas en garde ; les deux raccords saluent PUIS prennent une garde.
    enchaine = bool(actions) and len(actions.get("actions") or []) > 1
    for l in tableau:
        l["rang_de_voie"] = 0 if (enchaine and l.get("voie") == "segments") else 1
    tenus = [l for l in tableau if l["mesurable"] and not l["francs"]]
    # Distance texte↔mouvement (évaluateur de HumanML3D), par bandes de BANDE_DISTANCE_PHRASE : deux candidats dans
    # la même bande sont départagés par le coût de leurs défauts ; un candidat sans distance passe après.
    def bande(l: dict[str, Any]) -> float:
        d = l.get("distance_phrase")
        return math.inf if d is None else math.floor(d / BANDE_DISTANCE_PHRASE)
    tenus.sort(key=lambda l: (rang_phrase.get(l["phrase"], 1), 0 if l["phrase"] == "respecte" else l["rang_de_voie"],
                              bande(l), l["cout"]))
    sortie: dict[str, Any] = {"schema": SCHEMA + ".choix", "candidats": len(tableau), "tenus": len(tenus),
                              "tableau": tableau,
                              "loi_de_classement": "phrase respectée, puis non jugée ; à phrase non vue et actions "
                                                   "enchaînées, la voie « segments » d'abord ; puis la distance "
                                                   "texte↔mouvement par bandes ; puis le coût des défauts notables" if enchaine else
                                                   "phrase respectée, puis non jugée ; puis la distance texte↔mouvement "
                                                   "par bandes ; puis le coût des défauts notables"}
    if tenus:
        sortie.update({"meilleur": tenus[0], "aucun_ne_tient": False, "motif": None,
                       "phrase_verifiee": tenus[0]["phrase"] == "respecte",
                       "classement": [l["id"] for l in tenus]})
        if tenus[0]["phrase"] != "respecte":
            sortie["motif"] = "le meilleur candidat n'a pas été vu respecter la phrase (%s)" % (
                tenus[0]["phrase_motif"] or "non jugé")
            if tenus[0].get("distance_phrase") is not None:
                # La vision n'a pas tranché, mais le classement a lu la distance texte↔mouvement de l'évaluateur de
                # HumanML3D : le dire, plutôt que de réclamer un modèle d'appariement qui a servi. Mesuré le 06/12/2026
                # sur les 5 demandes du banc : chaque phrase est la plus proche de son propre gagnant (5/5, écart de
                # ×5 à ×10), là où le juge de vision acceptait 35 % des planches des autres demandes.
                sortie["motif"] += " ; choisi par la distance texte↔mouvement de l'évaluateur de HumanML3D (%.3f)" % (
                    tenus[0]["distance_phrase"])
        return sortie
    mesurables = [l for l in tableau if l["mesurable"]] or tableau
    sortie["phrase_verifiee"] = False
    if not mesurables:
        sortie.update({"meilleur": None, "aucun_ne_tient": True, "moins_mauvais": None,
                       "motif": "aucun candidat"})
        return sortie
    pire = min(mesurables, key=lambda l: (len(l["francs"]), rang_phrase.get(l["phrase"], 1), l["cout"]))
    sortie.update({"meilleur": None, "aucun_ne_tient": True, "moins_mauvais": pire,
                   "motif": "aucun candidat ne tient ; le moins mauvais (%s) porte : %s" % (
                       pire["id"], "; ".join(x for x in pire["detail_francs"] if x) or ", ".join(pire["francs"]))})
    return sortie


# --------------------------------------------------------------------------- vision

def vision_par_defaut(images: list[str], question: str) -> Any:
    """Le modèle de vision local du pipeline (vlm_judge.ask_vlm), par memoire_gpu.avec_reprise."""
    import memoire_gpu
    import vlm_judge
    delai = float(os.environ.get("AURORA_VISION_DELAI_S") or DELAI_VISION_S)
    return memoire_gpu.avec_reprise(lambda: vlm_judge.ask_vlm(images, question, timeout=delai))


def fiabilite_du_juge(planches: dict[str, dict[str, Any]], actions: dict[str, dict[str, Any]], dossier: str | Path,
                      vision: Callable[[list[str], str], Any]) -> dict[str, Any]:
    """Matrice d'appariement : la planche de chaque demande jugée contre les actions de chaque demande. Un juge qui
    sépare voit les actions de SA demande sur sa planche (diagonale, jugée avec ses témoins figé et inversé) et ne
    les voit pas sur les planches des AUTRES demandes (hors diagonale, une question chacune).
    `planches[d]` : {"source": chemin BVH}. Rend la matrice, les taux d'acceptation et le verdict."""
    sm = _sm()
    dossier = Path(dossier)
    matrice: dict[str, dict[str, Any]] = {}
    rendus = {d: sm.planche(p["source"], dossier / d / ("%s_planche.png" % d)) for d, p in planches.items()}
    for d_planche, p in planches.items():
        matrice[d_planche] = {}
        for d_actions, a in actions.items():
            texte = a.get("texte_en") or a.get("texte")
            acts = a.get("actions") or []
            if d_planche == d_actions:
                r = sm.juger_phrase(p["source"], texte, acts, dossier / d_planche, vision=vision, nom=d_planche)
                matrice[d_planche][d_actions] = {
                    "toutes_vues": (r.get("candidat") or {}).get("toutes_vues"), "verdict": r.get("verdict"),
                    "juge_separe": r.get("juge_separe"), "temoins": r.get("temoins"), "motif": r.get("motif"),
                    "lecture": r.get("lecture"), "reponses": r.get("reponses")}
                continue
            q = sm.question_phrase(texte, acts, len(rendus[d_planche]["instants_images"]))
            try:
                brut = vision([rendus[d_planche]["planche"], rendus[d_planche]["profil"], rendus[d_planche]["dessus"]], q)
            except Exception as exc:  # noqa: BLE001 - une vision en panne : la cellule n'est pas jugée
                matrice[d_planche][d_actions] = {"toutes_vues": None, "erreur": "%s: %s" % (type(exc).__name__, exc)}
                continue
            lue = sm._lire_reponse(brut, len(acts), len(rendus[d_planche]["instants_images"]))
            matrice[d_planche][d_actions] = {"toutes_vues": sm._toutes_vues(lue), "lecture": lue, "reponse": brut}
    diag = [matrice[d][d]["toutes_vues"] for d in matrice if d in matrice[d]]
    hors = [matrice[x][y]["toutes_vues"] for x in matrice for y in matrice[x] if x != y]
    acc_diag = sum(1 for v in diag if v is True) / max(1, len(diag))
    acc_hors = sum(1 for v in hors if v is True) / max(1, len(hors))
    temoins_tenus = all(bool(matrice[d][d].get("juge_separe")) for d in matrice if d in matrice[d])
    separe = acc_hors == 0.0 and acc_diag > 0.0 and temoins_tenus
    return {"schema": SCHEMA + ".fiabilite", "matrice": matrice, "acceptation_diagonale": round(acc_diag, 3),
            "acceptation_hors_diagonale": round(acc_hors, 3), "temoins_tenus": temoins_tenus, "separe": separe,
            "motif": None if separe else (
                "le juge de vision accepte %.0f %% des planches d'AUTRES demandes (et %.0f %% des siennes ; témoins "
                "figé et inversé %s) : il ne sépare pas les mouvements ; il faudrait un modèle d'appariement "
                "texte/mouvement" % (100 * acc_hors, 100 * acc_diag, "tenus" if temoins_tenus else "non tenus"))}


def fiabilite_comparative(planches: dict[str, dict[str, Any]], textes: dict[str, str], dossier: str | Path,
                          vision: Callable[[list[str], str], Any], ordres: int = 2) -> dict[str, Any]:
    """Fiabilité du juge de vision en CHOIX FORCÉ (ajout du 06/12/2026) : la planche de chaque demande est jugée
    contre les phrases de toutes les demandes, sous `ordres` permutations circulaires. Le juge sépare s'il désigne
    la phrase de sa demande pour TOUTES les planches et sous tous les ordres (exactitude 1 ; hasard = 1/n)."""
    sm = _sm()
    dossier = Path(dossier)
    noms = list(planches)
    lignes, justes, total = {}, 0, 0
    for d in noms:
        rendu = sm.planche(planches[d]["source"], dossier / d / ("%s_planche.png" % d))
        ordre_textes = [d] + [x for x in noms if x != d]
        r = sm.choisir_phrase(rendu, [textes[x] for x in ordre_textes], vision, ordres=ordres)
        r["choix_demandes"] = [None if c is None else ordre_textes[c] for c in r["choix"]]
        lignes[d] = r
        justes += sum(1 for c in r["choix"] if c == 0)
        total += len(r["choix"])
    exactitude = justes / max(1, total)
    separe = total > 0 and justes == total
    return {"schema": SCHEMA + ".fiabilite_comparative", "lignes": lignes, "exactitude": round(exactitude, 3),
            "hasard": round(1.0 / max(1, len(noms)), 3), "ordres": ordres, "separe": separe,
            "motif": None if separe else "choix forcé juste %d fois sur %d (hasard : %.0f %%)" % (
                justes, total, 100.0 / max(1, len(noms)))}


# --------------------------------------------------------------------------- orchestration

def mesurer_candidats(candidats: list[dict[str, Any]], dossier: str | Path, *, reparer: bool = True,
                      appuis: bool = True) -> list[dict[str, Any]]:
    """Mesure chaque candidat ; ajoute la version réparée d'un candidat dont les seuls défauts francs sont des sauts
    de torsion (réparation sans invention), comme un candidat de plus (`repare_depuis`).

    `appuis` (05/12/2026) : chaque candidat passe ensuite par le verrouillage des appuis (appuis_mouvement.py :
    pieds plantés pendant leurs appuis, sol tenu, cinématique inverse à deux os, rien d'autre ne bouge que la descente
    du bassin quand une cible est hors de portée). Quand le même juge l'adopte (aucun défaut franc ni charnière à
    rebours ajoutés, glissement qui ne monte pas), c'est le fichier nettoyé qui est classé, jugé sur la phrase et
    livré : le classement porte sur ce qui sera transféré. La source reste dans `bvh_avant_appuis` et le rapport
    dans `appuis`."""
    sm = _sm()
    dossier = Path(dossier)
    out = []
    for i, c in enumerate(candidats):
        c = dict(c)
        c.setdefault("id", Path(c["bvh"]).stem)
        c["mesure"] = sm.mesurer(c["bvh"])
        out.append(c)
        francs = [d for d in c["mesure"].get("defauts", []) if d.get("gravite") == "franc"]
        depuis_positions = c.get("variante") in VARIANTES_DEPUIS_POSITIONS
        vrille = any(d["type"] == "torsion_relative" for d in c["mesure"].get("defauts", []))
        sauts_de_torsion = bool(francs) and all(d["type"] == "saut" and d.get("torsion_seule") for d in francs)
        if reparer and (sauts_de_torsion or (depuis_positions and vrille and not francs)):
            sortie = dossier / "repares" / (Path(c["bvh"]).stem + "_repare.bvh")
            rep = reparer_torsions(c["bvh"], sortie, mesure=c["mesure"], depuis_positions=depuis_positions)
            c["reparation"] = {k: rep.get(k) for k in ("repare", "motif", "preuve", "images_touchees", "os_touches",
                                                       "ecart_positions_max_m", "ecart_positions_relu_max_m")}
            if rep.get("repare"):
                r = dict(c)
                r.pop("reparation", None)
                r.update({"id": c["id"] + "_repare", "bvh": rep["sortie"], "repare_depuis": c["id"],
                          "mesure": sm.mesurer(rep["sortie"])})
                out.append(r)
    if appuis:
        import appuis_mouvement
        for c in out:
            sortie = dossier / "appuis" / (Path(c["bvh"]).stem + "_appuis.bvh")
            try:
                rap = appuis_mouvement.nettoyer_appuis(c["bvh"], sortie)
            except Exception as exc:  # noqa: BLE001 - le candidat reste tel quel, la panne est dite
                rap = {"fait": False, "adopte": False, "motif": "%s: %s" % (type(exc).__name__, exc)}
            c["appuis"] = {k: rap.get(k) for k in ("fait", "adopte", "motif", "verrous", "avant", "apres",
                                                     "descente_bassin_max_sur_taille", "residu_max_sur_taille",
                                                     "ecart_hors_membres_max_sur_taille")}
            if rap.get("adopte"):
                c["bvh_avant_appuis"] = c["bvh"]
                c["bvh"] = rap["sortie"]
                c["mesure"] = sm.mesurer(rap["sortie"])
    return out


def _tenter_generation(generer: Callable[..., dict], *arguments: Any) -> dict:
    """Une panne d'un moteur ne retire pas les autres candidats au classement."""
    try:
        return generer(*arguments)
    except Exception as erreur:  # le rapport conserve le motif fourni par le moteur
        return {"ok": False, "motif": f"{type(erreur).__name__}: {erreur}", "candidats": []}


def choisir_la_source(demande: str, dossier: str | Path, *, lire: Callable[[str], dict] | None = None,
                      interroger_texte: Callable[[str], str] | None = None,
                      vision: Callable[[list[str], str], Any] | None = None,
                      generateurs: list[Any] | None = None, graines: tuple[int, ...] = (1, 2),
                      tirages: int = 2, segments: bool = True,
                      lecture: dict[str, Any] | None = None, evaluateur_phrase: Any | None = None) -> dict[str, Any]:
    """De la demande au BVH source choisi. Rend le rapport complet (lecture, actions, candidats, mesures, jugements,
    classement) et l'écrit dans `dossier/choix.json`. `meilleur.bvh` est le fichier à transférer ; quand aucun
    candidat ne tient, `meilleur` est None et `moins_mauvais` dit lequel et pourquoi. `lecture` : le contrat de
    lecture_demande déjà lu par l'appelant (le pipeline l'a) ; sans lui, la demande est relue."""
    dossier = Path(dossier)
    t0 = time.time()
    if lecture is None:
        if lire is None:
            import lecture_demande
            lire = lecture_demande.lire_demande
        lecture = lire(demande)
    actions = suite_d_actions(lecture, interroger=interroger_texte)
    rapport: dict[str, Any] = {"schema": SCHEMA, "demande": demande, "lecture": {
        k: lecture.get(k) for k in ("source", "mouvement", "sujets")} if isinstance(lecture, dict) else None,
        "actions": actions, "generateurs": {}, "segments": []}
    texte = actions.get("texte_en") or actions.get("texte")
    if not texte:
        rapport.update({"meilleur": None, "motif": actions.get("motif") or "aucun mouvement demandé"})
        _ecrire_json(dossier / "choix.json", rapport)
        return rapport
    if generateurs is None:
        generateurs = [v["generateur"] for v in generateurs_installes().values()]
    candidats: list[dict[str, Any]] = []
    for g in generateurs:
        ok, pourquoi = g.disponible()
        rapport["generateurs"][g.nom] = {"disponible": ok, "motif": pourquoi or None, "appels": []}
        if not ok:
            continue
        for graine in graines:
            r = _tenter_generation(g.generer, texte, graine, tirages, dossier / g.nom / "phrase")
            rapport["generateurs"][g.nom]["appels"].append({k: r.get(k) for k in ("ok", "motif", "duree_s")})
            for c in r.get("candidats", []):
                c["voie"] = "phrase"
                c["id"] = "%s_phrase_%s" % (g.nom, Path(c["bvh"]).stem)
                candidats.append(c)
        if segments and len(actions.get("actions") or []) > 1:
            par_action = []
            for k, a in enumerate(actions["actions"]):
                r = _tenter_generation(g.generer, a, graines[0], 1, dossier / g.nom / ("action_%d" % (k + 1)))
                rapport["generateurs"][g.nom]["appels"].append({k2: r.get(k2) for k2 in ("ok", "motif", "duree_s")})
                cs = [c for c in r.get("candidats", []) if c["variante"] in ("rotations", "ik")]
                par_action.append(cs[0]["bvh"] if cs else None)
            if all(par_action):
                sortie = dossier / g.nom / "segments" / "raccord.bvh"
                rr = raccorder(par_action, sortie)
                rapport["segments"].append({"generateur": g.nom, **{k: rr.get(k) for k in ("fait", "motif", "raccords")}})
                if rr.get("fait"):
                    candidats.append({"generateur": g.nom, "graine": graines[0], "tirage": 0, "variante": "segments",
                                      "bvh": rr["sortie"], "texte": " | ".join(actions["actions"]), "voie": "segments",
                                      "id": "%s_segments" % g.nom})
            else:
                rapport["segments"].append({"generateur": g.nom, "fait": False,
                                            "motif": "une action n'a pas été générée"})
            if hasattr(g, "generer_suite"):
                for graine in graines:
                    r = _tenter_generation(g.generer_suite, actions["actions"], graine, dossier / g.nom / "suite")
                    rapport["generateurs"][g.nom]["appels"].append({k: r.get(k) for k in ("ok", "motif", "duree_s")})
                    for c in r.get("candidats", []):
                        c["voie"] = "suite_latente"
                        c["id"] = "%s_suite_%s" % (g.nom, Path(c["bvh"]).stem)
                        candidats.append(c)
    mesures = mesurer_candidats(candidats, dossier)
    # distance texte↔mouvement de l'évaluateur de HumanML3D (juge_3d/phrase_mouvement.py) : chaque candidat
    # utilisable contre la phrase entière ; sans évaluateur installé, le motif est rendu et rien n'est classé par elle
    rapport["correspondance"] = _correspondance(mesures, texte, evaluateur_phrase)
    for c in mesures:
        if c["mesure"].get("utilisable"):
            c["phrase"] = _sm().juger_phrase(c["bvh"], texte, actions.get("actions") or [], dossier / "planches",
                                             vision=vision, nom=c["id"])
    choix = classer(mesures, actions)
    rapport.update({"choix": choix, "meilleur": choix.get("meilleur"), "motif": choix.get("motif"),
                    "duree_s": round(time.time() - t0, 1),
                    "audit": [{k: c.get(k) for k in ("id", "generateur", "variante", "voie", "bvh", "repare_depuis",
                                                     "reparation", "bvh_avant_appuis", "appuis")} for c in mesures]})
    _ecrire_json(dossier / "choix.json", rapport)
    return rapport


def _correspondance(candidats: list[dict[str, Any]], texte: str, evaluateur: Any | None) -> dict[str, Any]:
    """Distance de chaque candidat utilisable à la phrase (évaluateur de HumanML3D), écrite dans le candidat."""
    from juge_3d import phrase_mouvement as pm
    utiles = {c["id"]: c["bvh"] for c in candidats if (c.get("mesure") or {}).get("utilisable")}
    if not utiles:
        return {"mesurable": False, "motif": "aucun candidat utilisable"}
    try:
        r = pm.classer_par_la_phrase(utiles, texte, evaluateur)
    except Exception as exc:  # noqa: BLE001 - un évaluateur en panne ne retire aucun candidat
        r = {"mesurable": False, "motif": "%s: %s" % (type(exc).__name__, exc)}
    if r.get("mesurable"):
        for c in candidats:
            if c["id"] in r["distance"]:
                c["correspondance"] = {"distance": r["distance"][c["id"]], "rang": r["rang"][c["id"]]}
    return r


# --------------------------------------------------------------------------- ligne de commande

def construire_raccords(index: list[dict[str, Any]], dossier: Path) -> list[dict[str, Any]]:
    """Pour chaque générateur et chaque variante dont toutes les actions (voies « action1 », « action2 »…) ont été
    générées seules, le candidat « segments » : les actions raccordées dans l'ordre (`raccorder`)."""
    voies = sorted({c["voie"] for c in index if str(c.get("voie", "")).startswith("action")},
                   key=lambda v: int(v[len("action"):]))
    nouveaux = []
    if len(voies) < 2:
        return nouveaux
    for gen in sorted({c["generateur"] for c in index}):
        for var in sorted({c["variante"] for c in index if c["generateur"] == gen}):
            parts = []
            for v in voies:
                cs = [c for c in index if c["generateur"] == gen and c["variante"] == var and c["voie"] == v]
                parts.append(cs[0] if cs else None)
            if not all(parts):
                continue
            sortie = dossier / gen / "segments" / ("%s_segments_%s.bvh" % (gen, var))
            r = raccorder([c["bvh"] for c in parts], sortie)
            journal = {k: r.get(k) for k in ("fait", "motif", "raccords", "images")}
            if r.get("fait"):
                nouveaux.append({"generateur": gen, "graine": parts[0].get("graine"), "tirage": 0, "variante": var,
                                 "bvh": r["sortie"], "texte": " | ".join(str(c.get("texte")) for c in parts),
                                 "voie": "segments", "id": "%s_segments_%s" % (gen, var), "raccord": journal})
    return nouveaux


def bilan(dossiers: list[Path]) -> dict[str, Any]:
    """Tableau du banc : pour chaque demande (dossier avec choix.json) et chaque (générateur, voie, variante), le
    nombre de candidats, ceux qui tiennent, les défauts francs rencontrés, la phrase jugée ; et par générateur, sur
    toutes les demandes."""
    lignes = []
    for d in dossiers:
        f = d / "choix.json"
        if not f.is_file():
            continue
        choix = json.loads(f.read_text(encoding="utf-8"))
        for l in choix.get("tableau", []):
            lignes.append({"demande": d.name, **l})
    par: dict[str, dict[str, Any]] = {}
    for l in lignes:
        cle = "%s | %s | %s" % (l["generateur"], l.get("voie"), "réparé" if l.get("repare_depuis") else l["variante"])
        e = par.setdefault(cle, {"candidats": 0, "tiennent": 0, "francs": {}, "phrase": {}, "demandes": set()})
        e["candidats"] += 1
        e["tiennent"] += int(l["mesurable"] and not l["francs"])
        e["demandes"].add(l["demande"])
        for x in l["francs"]:
            e["francs"][x] = e["francs"].get(x, 0) + 1
        e["phrase"][str(l.get("phrase"))] = e["phrase"].get(str(l.get("phrase")), 0) + 1
    for e in par.values():
        e["demandes"] = sorted(e["demandes"])
    return {"schema": SCHEMA + ".bilan", "lignes": lignes, "par_generateur": dict(sorted(par.items()))}


def _indexer_motionstreamer(index: list[dict[str, Any]], candidats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ajoute à l'index les candidats de MotionStreamer (voie tirée de leur clé ; un candidat déjà indexé sous le même
    fichier est remplacé)."""
    nouveaux = {str(c["bvh"]) for c in candidats}
    out = [c for c in index if str(c.get("bvh")) not in nouveaux]
    for c in candidats:
        c = dict(c)
        c["voie"] = {"phrase": "phrase", "suite": "suite_latente"}.get(c.get("cle"), c.get("cle"))
        c["id"] = Path(c["bvh"]).stem
        out.append(c)
    return out


def _lister_candidats(dossier: Path) -> list[dict[str, Any]]:
    index = dossier / "candidats.json"
    if index.is_file():
        return json.loads(index.read_text(encoding="utf-8"))
    return []


def main(arguments: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Choisir la source d'un mouvement (plusieurs candidats, mesurés, jugés).")
    sous = ap.add_subparsers(dest="etape", required=True)
    s = sous.add_parser("actions", help="suite d'actions d'une demande lue (contrat de lecture_demande)")
    s.add_argument("--lecture", required=True)
    s.add_argument("--sortie", required=True)
    s = sous.add_parser("generer", help="candidats d'un générateur (sous le verrou de la carte)")
    s.add_argument("--actions", required=True)
    s.add_argument("--generateur", required=True, choices=["momask", "motionstreamer", "hymotion"])
    s.add_argument("--graines", type=int, nargs="+", default=[1])
    s.add_argument("--tirages", type=int, default=2)
    s.add_argument("--dossier", required=True)
    s.add_argument("--segments", action="store_true", help="générer aussi chaque action seule")
    s.add_argument("--processeur", action="store_true",
                   help="MoMask ou MotionStreamer sur processeur (la carte n'est pas touchée : aucun verrou)")
    s.add_argument("--sans-conversion", action="store_true",
                   help="MotionStreamer : génération seule (carte) ; la conversion se fait par l'étape « convertir »")
    s.add_argument("--memoire-vive-go", type=float, default=6.0,
                   help="HY-Motion : mémoire vive permise ; 16 Go ou plus laissent son encodeur Qwen3-8B en bfloat16 sur "
                        "le processeur (pleine précision) au lieu de le refuser")
    s.add_argument("--duree-s", type=float, default=None,
                   help="HY-Motion : durée du clip en secondes (sans elle : 4 s)")
    s = sous.add_parser("convertir", help="convertir en BVH les sorties de MotionStreamer d'un dossier (processeur)")
    s.add_argument("--dossier", required=True)
    s = sous.add_parser("convertir-hymotion",
                        help="variante « rotations » de HY-Motion depuis ses sorties brutes déjà faites (processeur)")
    s.add_argument("--dossier", required=True)
    s = sous.add_parser("mesurer", help="mesurer (et réparer) les candidats d'un dossier")
    s.add_argument("--dossier", required=True)
    s = sous.add_parser("juger", help="juger la phrase sur les candidats utilisables (sous le verrou de la carte)")
    s.add_argument("--dossier", required=True)
    s.add_argument("--actions", required=True)
    s.add_argument("--tous", action="store_true", help="juger aussi les candidats à défaut franc")
    s.add_argument("--meilleurs", type=int, default=0,
                   help="ne juger que les K premiers du classement par la mesure (0 : tous les utilisables)")
    s = sous.add_parser("fiabilite", help="matrice d'appariement planches × demandes (sous le verrou)")
    s.add_argument("--plan", required=True, help="JSON {demande: {source: BVH, actions: ACTIONS.json}}")
    s.add_argument("--dossier", required=True)
    s = sous.add_parser("fiabilite_comparative", help="exactitude du choix forcé planche → phrase (sous le verrou)")
    s.add_argument("--plan", required=True, help="JSON {demande: {source: BVH, actions: ACTIONS.json}}")
    s.add_argument("--dossier", required=True)
    s = sous.add_parser("plan", help="plan de la matrice de fiabilité : le meilleur candidat mesuré de chaque demande")
    s.add_argument("dossiers", nargs="+")
    s.add_argument("--sortie", required=True)
    s = sous.add_parser("choisir", help="classer les candidats mesurés et jugés")
    s.add_argument("--dossier", required=True)
    s.add_argument("--actions", required=True)
    s.add_argument("--fiabilite", help="fiabilite.json : un juge qui ne sépare pas rend la phrase « non jugé »")
    s.add_argument("--correspondance", action="store_true",
                   help="distance texte↔mouvement de l'évaluateur de HumanML3D (processeur) avant le classement")
    s = sous.add_parser("bilan", help="tableau par générateur et par voie sur plusieurs demandes")
    s.add_argument("dossiers", nargs="+")
    s.add_argument("--sortie", required=True)
    s = sous.add_parser("reparer", help="comparer les deux lois de réparation sur un BVH")
    s.add_argument("bvh")
    s.add_argument("--dossier", required=True)
    s = sous.add_parser("raccorder", help="enchaîner des BVH du même squelette")
    s.add_argument("segments", nargs="+")
    s.add_argument("--sortie", required=True)
    a = ap.parse_args(arguments)

    if a.etape == "actions":
        lecture = json.loads(Path(a.lecture).read_text(encoding="utf-8"))
        r = suite_d_actions(lecture)
        _ecrire_json(a.sortie, r)
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["source"] == "modele" else 2
    if a.etape == "generer":
        actions = json.loads(Path(a.actions).read_text(encoding="utf-8"))
        texte = actions.get("texte_en") or actions.get("texte")
        dossier = Path(a.dossier)
        if not texte:
            # sans mouvement lu, aucun générateur n'est appelé (un texte vide ferait générer un mouvement quelconque)
            motif = "aucun mouvement à générer : %s" % (actions.get("motif") or "suite d'actions vide")
            _ecrire_json(dossier / ("generation_%s.json" % a.generateur), {"generateur": a.generateur, "appels": [],
                                                                            "motif": motif})
            print(json.dumps({"motif": motif}, ensure_ascii=False))
            return 2
        g = {"momask": lambda: GenerateurMoMask(processeur=a.processeur),
             "motionstreamer": lambda: GenerateurMotionStreamer(processeur=a.processeur),
             "hymotion": lambda: GenerateurHYMotion(a.memoire_vive_go)}[a.generateur]()
        ok, pourquoi = g.disponible()
        index = _lister_candidats(dossier)
        journal = {"generateur": g.nom, "disponible": ok, "motif": pourquoi or None, "appels": []}
        if ok:
            if isinstance(g, GenerateurMotionStreamer):
                travaux = [{"texte": texte, "graine": gr, "cle": "phrase"} for gr in a.graines]
                if a.segments and len(actions.get("actions") or []) > 1:
                    travaux += [{"texte": x, "graine": a.graines[0], "cle": "action%d" % (k + 1)}
                                for k, x in enumerate(actions["actions"])]
                    # la suite des actions dans le modèle même : chaque action conditionne la suite des latents
                    travaux += [{"textes": list(actions["actions"]), "graine": gr, "cle": "suite"} for gr in a.graines]
                if a.sans_conversion:
                    # la carte seule sous le verrou ; la conversion en BVH (processeur) se fait hors du verrou
                    r = g.generer_latents(travaux, dossier / g.nom)
                    journal["appels"].append({k: r.get(k) for k in ("ok", "motif", "duree_s", "manques")})
                else:
                    r = g.generer_lot(travaux, dossier / g.nom)
                    journal["appels"].append({k: r.get(k) for k in ("ok", "motif", "duree_s", "refus")})
                    index = _indexer_motionstreamer(index, r.get("candidats", []))
            else:
                for gr in a.graines:
                    r = (g.generer(texte, gr, a.tirages, dossier / g.nom, duree_s=a.duree_s)
                         if isinstance(g, GenerateurHYMotion) else g.generer(texte, gr, a.tirages, dossier / g.nom))
                    journal["appels"].append({k: r.get(k) for k in ("ok", "motif", "duree_s")})
                    for c in r.get("candidats", []):
                        c["voie"] = "phrase"
                        c["id"] = Path(c["bvh"]).stem
                        index.append(c)
                if a.segments and len(actions.get("actions") or []) > 1:
                    for k, x in enumerate(actions["actions"]):
                        r = g.generer(x, a.graines[0], 1, dossier / g.nom / ("action%d" % (k + 1)))
                        journal["appels"].append({k2: r.get(k2) for k2 in ("ok", "motif", "duree_s")})
                        for c in r.get("candidats", []):
                            c["voie"] = "action%d" % (k + 1)
                            c["id"] = "%s_action%d" % (Path(c["bvh"]).stem, k + 1)
                            index.append(c)
        vus: dict[str, dict[str, Any]] = {}
        for c in index:                                   # un fichier régénéré remplace son entrée
            vus[str(c.get("bvh"))] = c
        _ecrire_json(dossier / "candidats.json", list(vus.values()))
        _ecrire_json(dossier / ("generation_%s.json" % g.nom), journal)
        print(json.dumps(journal, ensure_ascii=False))
        return 0 if ok and any(x.get("ok") for x in journal["appels"]) else 2
    if a.etape == "convertir":
        dossier = Path(a.dossier)
        g = GenerateurMotionStreamer()
        faits = json.loads((dossier / g.nom / "travaux_motionstreamer.json").read_text(encoding="utf-8"))
        r = g.convertir(faits, dossier / g.nom)
        index = _indexer_motionstreamer(_lister_candidats(dossier), r.get("candidats", []))
        _ecrire_json(dossier / "candidats.json", index)
        _ecrire_json(dossier / "conversion_motionstreamer.json", {k: r.get(k) for k in ("ok", "motif", "refus", "duree_s")}
                     | {"candidats": [Path(c["bvh"]).stem for c in r.get("candidats", [])]})
        print(json.dumps({k: r.get(k) for k in ("ok", "motif", "duree_s")} | {"refus": len(r.get("refus") or []),
                                                                               "candidats": len(r.get("candidats", []))},
                         ensure_ascii=False))
        return 0 if r.get("ok") else 2
    if a.etape == "convertir-hymotion":
        dossier = Path(a.dossier)
        g = GenerateurHYMotion()
        index = _lister_candidats(dossier)
        # tirage k = k-ième .npz brut dans l'ordre des noms (même règle que GenerateurHYMotion.generer) ; graine et
        # texte repris des candidats « ik » déjà indexés pour ce tirage
        ik = {int(c.get("tirage", 0)): c for c in index if c.get("generateur") == g.nom and c.get("variante") == "ik"}
        bruts = sorted((dossier / g.nom / "hymotion_brut").glob("*.npz"))
        tirages = [{"npz": str(f), "graine": int(ik[k]["graine"]), "tirage": k, "texte": ik[k].get("texte")}
                   for k, f in enumerate(bruts) if k in ik]
        r = g.convertir_rotations(tirages, dossier / g.nom)
        for c in r["candidats"]:
            c["voie"] = "phrase"
            c["id"] = Path(c["bvh"]).stem
        vus = {str(c.get("bvh")): c for c in index + r["candidats"]}
        _ecrire_json(dossier / "candidats.json", list(vus.values()))
        _ecrire_json(dossier / "conversion_hymotion.json", {"refus": r["refus"], "candidats": [
            {"id": c["id"], "convention": c["convention"]} for c in r["candidats"]]})
        print(json.dumps({"candidats": len(r["candidats"]), "refus": len(r["refus"])}, ensure_ascii=False))
        return 0 if r["candidats"] else 2
    if a.etape == "mesurer":
        dossier = Path(a.dossier)
        cands = [c for c in _lister_candidats(dossier) if c.get("voie") != "segments"]
        cands += construire_raccords(cands, dossier)
        _ecrire_json(dossier / "candidats.json", cands)
        mesures = mesurer_candidats([c for c in cands if c.get("voie") in VOIES_COMPLETES], dossier)
        _ecrire_json(dossier / "mesures.json", mesures)
        print(json.dumps([{k: c.get(k) for k in ("id",)} | {"utilisable": c["mesure"].get("utilisable"),
                                                           "motif": c["mesure"].get("motif")} for c in mesures],
                         ensure_ascii=False))
        return 0
    if a.etape == "juger":
        import memoire_gpu
        dossier = Path(a.dossier)
        actions = json.loads(Path(a.actions).read_text(encoding="utf-8"))
        mesures = json.loads((dossier / "mesures.json").read_text(encoding="utf-8"))
        memoire_avant_vision = memoire_gpu.faire_place(dire=lambda m: print("memoire:", m, flush=True))
        texte = actions.get("texte_en") or actions.get("texte")
        # les K premiers du classement par la mesure seule (phrase non encore jugée) : la vision coûte deux à trois
        # questions par candidat ; un candidat écarté par la mesure ne remonte pas par la phrase
        retenus = None
        if a.meilleurs > 0:
            retenus = set(classer(mesures, actions).get("classement", [])[:a.meilleurs])
        for c in mesures:
            if retenus is not None and c["id"] not in retenus:
                continue
            if c["mesure"].get("utilisable") or a.tous:
                c["phrase"] = _sm().juger_phrase(c["bvh"], texte, actions.get("actions") or [], dossier / "planches",
                                                 vision=vision_par_defaut, nom=c["id"])
                print(c["id"], c["phrase"].get("verdict"), c["phrase"].get("motif"), flush=True)
        _ecrire_json(dossier / "mesures.json", mesures)
        _ecrire_json(dossier / "memoire_avant_vision.json", memoire_avant_vision)
        return 0
    if a.etape in ("fiabilite", "fiabilite_comparative"):
        import memoire_gpu
        plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))
        memoire_avant_vision = memoire_gpu.faire_place(dire=lambda m: print("memoire:", m, flush=True))
        actions = {d: json.loads(Path(v["actions"]).read_text(encoding="utf-8")) for d, v in plan.items()}
        if a.etape == "fiabilite_comparative":
            textes = {d: x.get("texte_en") or x.get("texte") for d, x in actions.items()}
            r = fiabilite_comparative({d: {"source": v["source"]} for d, v in plan.items()}, textes, a.dossier,
                                      vision_par_defaut)
            r["memoire"] = memoire_avant_vision
            import vlm_judge
            r["modele"] = vlm_judge.modele_sans_reflexion(os.environ.get("AURORA_VISION_MODEL",
                                                                         vlm_judge.DEFAULT_MODEL))
            _ecrire_json(Path(a.dossier) / "fiabilite_comparative.json", r)
            print(json.dumps({k: r[k] for k in ("exactitude", "hasard", "separe", "motif", "modele")},
                             ensure_ascii=False))
            return 0
        r = fiabilite_du_juge({d: {"source": v["source"]} for d, v in plan.items()}, actions, a.dossier,
                              vision_par_defaut)
        r["memoire"] = memoire_avant_vision
        _ecrire_json(Path(a.dossier) / "fiabilite.json", r)
        print(json.dumps({k: r[k] for k in ("acceptation_diagonale", "acceptation_hors_diagonale", "separe", "motif")},
                         ensure_ascii=False))
        return 0
    if a.etape == "choisir":
        dossier = Path(a.dossier)
        actions = json.loads(Path(a.actions).read_text(encoding="utf-8"))
        mesures = json.loads((dossier / "mesures.json").read_text(encoding="utf-8"))
        if a.fiabilite:
            try:
                fi = json.loads(Path(a.fiabilite).read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                # fiabilité non mesurée : le juge n'a pas fait la preuve qu'il sépare, la phrase n'est pas jugée
                fi = {"separe": False, "motif": "fiabilité du juge de vision non mesurée (%s)" % exc}
            if not fi.get("separe"):
                for c in mesures:
                    c["phrase"] = {"verdict": "non_juge", "motif": fi.get("motif")}
        correspondance = None
        if a.correspondance:
            texte = actions.get("texte_en") or actions.get("texte")
            correspondance = _correspondance(mesures, texte, None) if texte else {
                "mesurable": False, "motif": "aucun texte de demande"}
            _ecrire_json(dossier / "mesures.json", mesures)
        choix = classer(mesures, actions)
        if correspondance is not None:
            choix["correspondance"] = correspondance
        _ecrire_json(dossier / "choix.json", choix)
        print(json.dumps({k: choix.get(k) for k in ("candidats", "tenus", "aucun_ne_tient", "phrase_verifiee", "motif")} |
                         {"meilleur": (choix.get("meilleur") or {}).get("id"),
                          "moins_mauvais": (choix.get("moins_mauvais") or {}).get("id")}, ensure_ascii=False))
        return 0
    if a.etape == "plan":
        plan = {}
        for d in a.dossiers:
            d = Path(d)
            actions = json.loads((d / "actions.json").read_text(encoding="utf-8"))
            mesures = json.loads((d / "mesures.json").read_text(encoding="utf-8"))
            c = classer(mesures, actions)
            choisi = c.get("meilleur") or c.get("moins_mauvais")
            if choisi:
                plan[d.name] = {"source": choisi["bvh"], "actions": str(d / "actions.json"), "candidat": choisi["id"],
                                "tient": bool(c.get("meilleur")),
                                "phrase_verifiee": c["phrase_verifiee"]}
        _ecrire_json(a.sortie, plan)
        print(json.dumps(plan, ensure_ascii=False, indent=1))
        return 0 if plan else 2
    if a.etape == "bilan":
        r = bilan([Path(d) for d in a.dossiers])
        _ecrire_json(a.sortie, r)
        print(json.dumps(r["par_generateur"], ensure_ascii=False, indent=1))
        return 0
    if a.etape == "reparer":
        r = comparer_reparations(a.bvh, a.dossier)
        _ecrire_json(Path(a.dossier) / (Path(a.bvh).stem + "_reparations.json"), r)
        print(json.dumps({"loi_retenue": r["loi_retenue"], "motif": r["motif"], "tableau": r["tableau"],
                          "avant": {k: r["avant"].get(k) for k in ("sauts_restants", "angle_max_par_image_deg")}
                          | {"torsion_relative_max_deg": r["avant"]["torsions"]["max_deg"]}},
                         ensure_ascii=False, indent=1))
        return 0
    if a.etape == "raccorder":
        r = raccorder(a.segments, a.sortie)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0 if r.get("fait") else 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
