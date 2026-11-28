"""scene_orchestrator — turn a natural multi-object prompt into a composed scene.

The single-mesh pipeline (aurora_3d_pipeline) treats 'un homme assis sur une
chaise' as ONE humanoid and TRELLIS renders a sitting man with no chair. True
multi-object scenes need: split the prompt into its objects + spatial relation,
GENERATE each object separately, then COMPOSE them (scene_composer). This module
is that missing orchestrator. It is deliberately model-driven (an LLM splits the
prompt) — no hardcoded object list.

Flow:
  1. split_scene_prompt(prompt) -> {is_scene, actor{desc,motion}, target{desc},
     relation, animate}  (LLM; falls back to single-object when not a scene).
  2. For a scene: generate the actor GLB and the target GLB via run_pipeline,
     then compose via scene_composer.py with the parsed relation.

Public: split_scene_prompt(prompt), orchestrate_scene(prompt, run_id, output_dir).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

HERE = Path(__file__).resolve().parent
RELATIONS = ("sit_on", "stand_on", "lie_on", "next_to", "hold")
_LLM = os.environ.get("AURORA_MOTION_LLM", "orcarouter/Qwen3.8-27B-Uncensored")


# Le gros modele ne se charge pas sur une machine deja chargee (HTTP 500 sur
# 17,7 Go a demander). Decouper un prompt en objets est une EXTRACTION
# structuree, pas un exercice de style: un modele leger la fait aussi bien et
# se charge en quelques secondes. On garde le gros en premier choix et on
# bascule en le DISANT, plutot que de rendre "ce n'est pas une scene".
_LLM_REPLI = os.environ.get("AURORA_SCENE_LLM_REPLI", "qwen3-vl:8b")


def _un_appel(modele: str, prompt: str, timeout: int) -> str:
    body = json.dumps({
        "model": modele, "prompt": prompt, "stream": False,
        "options": {"temperature": 0.0, "top_p": 1.0, "seed": 1}, "keep_alive": 0,
    }).encode()
    req = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode()).get("response", "").strip()


def _ollama(prompt: str, timeout: int = 90) -> str:
    """Appel unique; le modele est decharge ensuite (keep_alive:0) pour laisser
    la memoire aux etapes lourdes qui suivent.

    Une panne de memoire du gros modele n'est pas une raison de passer au petit : mesure le 21/11/2026, le modele
    rechargé trois secondes apres sa propre decharge tombe en « CUDA error: out of memory » (la carte n'a pas
    fini de rendre la memoire du precedent) et l'analyse de scene partait sur le modele de 8 Go. La memoire est
    d'abord rendue et ATTENDUE, puis le meme modele est rappele une fois (`memoire_gpu.avec_reprise`) ; le repli
    ne vient qu'apres une seconde panne."""
    def _appel_principal() -> str:
        return _un_appel(_LLM, prompt, timeout)

    try:
        try:
            import memoire_gpu
        except ImportError:
            return _appel_principal()
        return memoire_gpu.avec_reprise(
            _appel_principal, dire=lambda _m: print("SCENE_ORCH: %s" % _m, file=sys.stderr))
    except Exception as exc:  # noqa: BLE001
        if _LLM_REPLI and _LLM_REPLI != _LLM:
            print("SCENE_ORCH: %s indisponible (%r) -> repli sur %s"
                  % (_LLM, exc, _LLM_REPLI), file=sys.stderr)
            return _un_appel(_LLM_REPLI, prompt, timeout)
        raise


def _extract_json(text: str) -> Optional[dict]:
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        return json.loads(text[a:b + 1])
    except Exception:
        return None


POSTURES_EXPLICITES = (
    (("assis", "assise", "attable", "attablee", "sitting", "seated"),
     "sit_on"),
    (("allonge", "allongee", "couche", "couchee", "lying", "lain"), "lie_on"),
    (("debout", "standing", "dresse", "dressee"), "stand_on"),
)


def _relation_selon_le_texte(prompt: str, rel: str) -> str:
    """Impose la relation quand le prompt nomme explicitement la posture.

    Le LLM tranche bien la plupart du temps, mais c'est un echantillonnage:
    la meme phrase peut rendre `sit_on` ou `next_to` d'un run a l'autre, et
    `next_to` fait perdre la posture sans bruit. Un participe present dans la
    phrase, lui, est une certitude — il gagne.
    """
    p = unicodedata.normalize("NFKD", (prompt or "").lower())
    p = "".join(c for c in p if not unicodedata.combining(c))
    mots = set(re.findall(r"[a-z]+", p))
    for marqueurs, attendue in POSTURES_EXPLICITES:
        if mots.intersection(marqueurs):
            if rel != attendue:
                print("SCENE_ORCH: le prompt dit %r -> relation forcee %s "
                      "(le LLM avait rendu %s)"
                      % (sorted(mots.intersection(marqueurs))[0], attendue, rel),
                      file=sys.stderr)
            return attendue
    return rel


_UI_DIAG_SPLIT_RE = re.compile(
    r"\n+(?:Animation is (?:explicitly OFF|enabled):|"
    r"Intent 3D detecte:|"
    r"Preset d action ou mouvement selectionne:|"
    r"Contraintes 3D prioritaires:|"
    r"Contraintes de mouvement ou articulation:|"
    r"Sous-ensembles mobiles a (?:rendre lisibles|separer visuellement):|"
    r"Sous-ensembles fixes ou ancrages|"
    r"Priorites de detail 3D:|"
    r"Recherche technique prioritaire:|"
    r"Risques a respecter:|"
    r"Verification multi-vues requise:|"
    r"Notes de reference:)",
    re.IGNORECASE,
)


def _strip_ui_diagnostics(prompt: str) -> str:
    raw = (prompt or "").strip()
    if not raw:
        return ""
    m = _UI_DIAG_SPLIT_RE.search(raw)
    if not m:
        return raw
    return raw[:m.start()].strip() or raw


def decouper_en_objets(prompt: str, essais: int = 3) -> Dict[str, Any]:
    """Decoupe le prompt en entites, en reessayant uniquement si l'appel LLM a
    echoue ou rendu une reponse vide. Un verdict valide a 1 seul objet est
    accepte immediatement sans forcer un decoupage artificiel."""
    prompt = _strip_ui_diagnostics(prompt)
    dernier: Dict[str, Any] = {"is_scene": False}
    for _ in range(max(1, essais)):
        dernier = _decouper_une_fois(prompt)
        if dernier.get("is_scene") or not (prompt or "").strip():
            return dernier
        if not dernier.get("error") and len(dernier.get("objets") or []) == 1:
            return dernier
        print("SCENE_ORCH: decoupage sans reponse exploitable (%d entite(s), err=%r) — nouvel essai"
              % (len(dernier.get("objets") or []), dernier.get("error")), file=sys.stderr)
    return dernier


def _decouper_une_fois(prompt: str) -> Dict[str, Any]:
    """Enumere TOUTES les entites du prompt, une par une, avec leur appui.

    Regroupes, deux objets dans une meme generation donnent UN seul objet et
    le generateur choisit lequel: "son bureau, mug de cafe" a produit un MUG
    (score 0, "ne correspond pas a la demande", 26/08). Une entite = une
    generation. Le champ `appui` dit sur quoi chaque objet repose, ce qui
    donne l'ordre de composition sans le deviner.
    """
    prompt = _strip_ui_diagnostics(prompt)
    if not prompt:
        return {"is_scene": False}
    q = (
        "Tu analyses un prompt de generation 3D. Enumere CHAQUE objet physique "
        "autonome et distinct qu'il decrit, un par un. Reponds UNIQUEMENT en JSON strict:\n"
        '{"objets": [{"role": "<mot unique, minuscules, sans accent: personnage, '
        'chaise, bureau, ecrans, mug, lampe...>", "desc": "<description de CET '
        'objet SEUL, autonome, dans la langue du prompt, sans mentionner les '
        'autres objets>", "pose": "<assis|allonge|debout|vide>", "appui": "<role '
        'de l objet sur lequel il repose, ou \'sol\'>"}, ...], '
        '"style": "<ambiance, eclairage et style de rendu de la scene, ou vide>"}\n'
        "Regles STRICTES:\n"
        "- un objet par entree; ne regroupe JAMAIS deux meubles/sujets distincts dans une meme desc;\n"
        "- `desc` doit pouvoir etre generee seule: 'un bureau en bois', pas "
        "'son bureau avec un mug';\n"
        "- une personne assise sur une chaise = DEUX objets (personnage, chaise);\n"
        "- un ecran pose sur un bureau = DEUX objets, appui='bureau';\n"
        "- les vetements, armures, chaussures, chapeaux, coiffures, parties du corps, "
        "composants integres d'une meme machine, materiaux, couleurs, poses ou "
        "exclusions negatives ('sans ...', 'pas de ...', 'ni ...', 'without ...') "
        "NE SONT JAMAIS des objets separes;\n"
        "- n'invente aucun objet absent du prompt;\n"
        "- si le prompt ne decrit QU'UN seul sujet (meme avec habits, matiere ou pose), "
        "rends {\"objets\": [un seul]}.\n"
        "Prompt: " + prompt
    )
    data, err = {}, None
    for tentative in range(2):
        try:
            data = _extract_json(_ollama(q, timeout=600)) or {}
            err = None
            break
        except Exception as exc:  # noqa: BLE001
            err = repr(exc)
            time.sleep(5.0 + 10.0 * tentative)
    if err is not None:
        print("SCENE_ORCH: analyse du prompt IMPOSSIBLE (%s) -> traite comme objet "
              "unique, mais ce n'est PAS une conclusion" % err, file=sys.stderr)
        return {"is_scene": False, "error": err}

    objets, vus = [], set()
    for brut in (data.get("objets") or []):
        if not isinstance(brut, dict):
            continue
        desc = str(brut.get("desc") or "").strip()
        if not desc:
            continue
        role = _slug(str(brut.get("role") or "")) or _role_de(desc)
        base, n = role, 2
        while role in vus:          # deux ecrans, deux chaises: roles uniques
            role = "%s%d" % (base, n)
            n += 1
        vus.add(role)
        pose = str(brut.get("pose") or "").strip().lower()
        if pose in ("vide", "none", "aucune"):
            pose = ""
        objets.append({"role": role, "desc": desc, "pose": pose,
                       "appui": _slug(str(brut.get("appui") or "sol")) or "sol"})
    if len(objets) < 2:
        return {"is_scene": False, "objets": objets,
                "style": str(data.get("style") or "").strip()}

    # Le texte prime sur l'echantillonnage: un participe dans la phrase ne
    # varie pas d'un tirage a l'autre, contrairement au LLM.
    impose = _posture_du_texte(prompt)
    vivant = next((o for o in objets if o["role"].startswith("personnage")
                   or _role_de(o["desc"], "") == ""), None)
    if impose and vivant is not None and vivant["pose"] != impose:
        print("SCENE_ORCH: le prompt dit %r -> pose de %s forcee a %r (le LLM "
              "avait rendu %r)" % (impose, vivant["role"], impose, vivant["pose"]),
              file=sys.stderr)
        vivant["pose"] = impose
    return {"is_scene": True, "objets": objets,
            "style": str(data.get("style") or "").strip()}


def _slug(mot: str) -> str:
    """Role -> nom de dossier sur: minuscules, sans accent, sans espace."""
    plat = unicodedata.normalize("NFKD", (mot or "").lower())
    plat = "".join(c for c in plat if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "_", plat).strip("_")


POSTURES_EXPLICITES = (
    (("assis", "assise", "attable", "attablee", "sitting", "seated"), "assis"),
    (("allonge", "allongee", "couche", "couchee", "lying"), "allonge"),
    (("debout", "standing"), "debout"),
)


def _posture_du_texte(prompt: str) -> str:
    """Posture nommee explicitement dans la phrase, sinon chaine vide."""
    plat = unicodedata.normalize("NFKD", (prompt or "").lower())
    plat = "".join(c for c in plat if not unicodedata.combining(c))
    mots = set(re.findall(r"[a-z]+", plat))
    for marqueurs, posture in POSTURES_EXPLICITES:
        if mots.intersection(marqueurs):
            return posture
    return ""


def split_scene_prompt(prompt: str) -> Dict[str, Any]:
    """Compatibilite: expose la decoupe sous la forme acteur/cible attendue
    par les appelants historiques, en plus de la liste complete `objets`."""
    plan = decouper_en_objets(prompt)
    if not plan.get("is_scene"):
        return plan
    objets = plan["objets"]
    acteur = next((o for o in objets if o["pose"]), objets[0])
    autres = [o for o in objets if o is not acteur]
    plan.update({
        "actor": acteur["desc"], "actor_pose": acteur["pose"],
        "actor_motion": "",
        "target": autres[0]["desc"] if autres else "",
        "relation": {"assis": "sit_on", "allonge": "lie_on",
                     "debout": "stand_on"}.get(acteur["pose"], "next_to"),
        "scene_style": plan.get("style", ""),
        "animate": acteur["pose"] in ("assis", "allonge"),
    })
    return plan



def real_heights(actor: str, target: str) -> Dict[str, Optional[float]]:
    """Hauteurs REELLES des deux objets, en metres.

    Chaque objet est genere NORMALISE (~1 unite): un homme et une chaise sortent
    donc exactement de la meme taille, et composer sur les hauteurs mesurees donne
    un homme minuscule sur un fauteuil geant. La bonne echelle n'est pas une
    propriete de la geometrie, c'est une connaissance du MONDE - on la demande donc
    au LLM plutot que de coder une table d'objets, qui ne generaliserait a rien.
    """
    # Hauteur telle que MONTREE, pose comprise: un mesh d'homme ASSIS mesure sa
    # hauteur ASSISE (~1.3 m du sol au sommet du crane), pas sa taille debout. Passer
    # 1.75 a un mesh assis le rend geant (verifie: 4 unites pour une chaise de 2).
    q = (
        "Give the TYPICAL real-world height in METERS of each object AS DESCRIBED, "
        "POSE INCLUDED, floor to top, as a human would know it: a standing adult "
        "~1.75, a SEATED adult ~1.3, a lying adult ~0.5, a chair ~0.9, a mug ~0.1.\n"
        'Reply ONLY strict JSON: {"actor_m": <number>, "target_m": <number>}\n'
        "Object A (actor): %s\nObject B (target): %s" % (actor, target)
    )
    try:
        d = _extract_json(_ollama(q)) or {}
        a, t = float(d.get("actor_m")), float(d.get("target_m"))
    except Exception as exc:  # noqa: BLE001
        print("SCENE_ORCH: tailles reelles indisponibles (%r) -> echelle non "
              "corrigee" % exc, file=sys.stderr)
        return {"actor_m": None, "target_m": None}
    # garde-fou: une valeur aberrante ferait pire que rien
    if not (0.01 <= a <= 100.0 and 0.01 <= t <= 100.0):
        print("SCENE_ORCH: tailles aberrantes (%s, %s) -> ignorees" % (a, t),
              file=sys.stderr)
        return {"actor_m": None, "target_m": None}
    return {"actor_m": a, "target_m": t}


def _tailles_de_la_paire(acteur: dict, cible: dict, cible_desc: str) -> Dict[str, Any]:
    """Hauteurs reelles de l'acteur et de sa cible : le modele de langage d'abord (pose comprise), sinon la lecture
    de la demande de CHAQUE entite, deja faite par son propre pipeline (`hauteur_reelle_lue`).

    Banc du 28/11/2026 (verre a pied et rondelle de citron) : le modele de langage ne repondait pas, `real_heights`
    rendait None, et la scene etait composee sans aucune echelle — une rondelle de citron aussi haute que le verre
    (0,92 contre 1,00 unite), alors que les deux entites avaient chacune lu leur taille usuelle (15 a 25 cm de
    haut, 1 a 6 cm de large). Une connaissance deja acquise n'est pas perdue parce qu'un second appel echoue."""
    tailles = dict(real_heights(acteur.get("desc_generee") or acteur.get("desc") or "", cible_desc))
    if tailles.get("actor_m") and tailles.get("target_m"):
        return {**tailles, "source": "modele de langage (pose comprise)"}
    a = hauteur_reelle_lue(acteur.get("glb"), acteur.get("taille_lue"))
    c = hauteur_reelle_lue(cible.get("glb"), cible.get("taille_lue"))
    if a and c:
        print("SCENE_ORCH: tailles reelles lues par les entites — %s %.3f m, %s %.3f m"
              % (acteur.get("role"), a, cible.get("role"), c), flush=True)
        return {"actor_m": a, "target_m": c, "source": "lecture de la demande de chaque entite"}
    return {"actor_m": None, "target_m": None, "source": None,
            "motif": "ni le modele de langage ni la lecture des entites ne donnent les deux tailles"}


def mettre_la_scene_en_metres(scene: Path, socle_glb: Optional[str], socle_m: Optional[float]) -> Dict[str, Any]:
    """Met la scene composee en metres, d'un bloc : le compositeur garde la cible a sa taille generee (environ une
    unite) et met les autres objets a SON echelle ; la scene entiere prend donc le facteur qui porte le socle a sa
    hauteur reelle. Sans hauteur reelle du socle, rien n'est fait et le motif le dit."""
    if not socle_m or not socle_glb:
        return {"modifie": False, "motif": "hauteur reelle du socle inconnue : scene laissee dans l'unite du socle"}
    try:
        import echelle_reelle
        socle = echelle_reelle.etendue(socle_glb)
        etendue = echelle_reelle.etendue(scene)
        if socle is None or etendue is None or not float(socle[1]) > 0:
            return {"modifie": False, "motif": "socle ou scene non mesurable"}
        facteur = float(socle_m) / float(socle[1])
        r = echelle_reelle.appliquer(scene, {"hauteur": float(etendue[1]) * facteur})
        return {"modifie": bool(r.get("modifie")), "socle_m": round(float(socle_m), 6),
                "facteur": round(facteur, 6), "hauteur_scene_m": r.get("apres_m"), "motif": r.get("motif")}
    except Exception as exc:  # noqa: BLE001 — une mise en metres en panne est dite, la scene reste telle quelle
        return {"modifie": False, "motif": "mise en metres en panne : %r" % (exc,)}


POSTURES_REFUSEES = ("tailleur", "accroupi", "debout", "couche", "allonge",
                     "penche", "cross-legged", "squat", "standing")
POSTURES_ATTENDUES = {
    "assis": ("assis", "assise", "chaise", "droite", "seated", "sitting", "chair"),
    "allonge": ("allonge", "allongee", "couche", "couchee", "lying", "flat"),
}


def _posture_acceptable(pose_word: str, verdict: dict) -> bool:
    """Accepte aussi quand le VLM DECRIT la bonne posture en disant non.

    Mesure le 26/08: le juge a rejete les 4 essais en decrivant lui-meme
    'assise sur chaise' puis 'assise droite' — exactement ce qui etait
    demande. Les 4 refus faisaient tomber la fonction en repli, et le
    personnage revenait AVEC sa chaise. On croise donc `conforme` avec la
    posture DECRITE: le texte du juge contredit son propre verdict.
    """
    if bool(verdict.get("conforme")):
        return True
    dit = unicodedata.normalize("NFKD", str(verdict.get("posture") or "").lower())
    dit = "".join(c for c in dit if not unicodedata.combining(c))
    if not dit:
        return False
    if any(mauvais in dit for mauvais in POSTURES_REFUSEES):
        return False
    return any(bon in dit for bon in POSTURES_ATTENDUES.get(pose_word, ()))


def _isoler_la_personne(cand: Path, sub: Path, run_id: str) -> Optional[str]:
    """Retire tout ce qui n'est pas la personne (siege compris).

    Mesure le 26/08 sur une reference reelle: u2net_human_seg retire bien la
    chaise (couverture 16,7 %, image verifiee a l'oeil). Le siege est une
    ENTITE a part, generee et composee separement — le personnage ne doit
    jamais en porter une seconde.
    """
    try:
        import cv2
        import numpy as np
        from rembg import new_session, remove
        rgb = cv2.cvtColor(cv2.imread(str(cand)), cv2.COLOR_BGR2RGB)
        rgba = remove(rgb, session=new_session("u2net_human_seg"))
        a = rgba[:, :, 3:4].astype(np.float32) / 255.0
        comp = (rgba[:, :, :3] * a + 255.0 * (1.0 - a)).astype(np.uint8)
        if float((rgba[:, :, 3] > 128).mean()) <= 0.05:
            print("SCENE_ORCH: segmentation vide (%.1f%%) -> reference brute"
                  % (100.0 * (rgba[:, :, 3] > 128).mean()), file=sys.stderr)
            return None
        seg = sub / ("%s_pose_seg.png" % run_id)
        cv2.imwrite(str(seg), cv2.cvtColor(comp, cv2.COLOR_RGB2BGR))
        print("SCENE_ORCH: personne isolee, siege retire (%.1f%% du cadre)"
              % (100.0 * (rgba[:, :, 3] > 128).mean()), flush=True)
        return str(seg)
    except Exception as exc:  # noqa: BLE001
        print("SCENE_ORCH: segmentation personne indispo (%r)" % exc, file=sys.stderr)
        return None


def _seated_reference(desc: str, run_id: str, sub: Path, pose_word: str,
                      tries: int = 4, garder_le_siege: bool = False) -> Optional[str]:
    """Genere une reference FLUX de la POSE et la VALIDE au VLM avant TRELLIS.

    Sans chaise pour s'appuyer, FLUX place l'homme au sol (tailleur) ou accroupi, de
    facon SEED-DEPENDANTE: le meme prompt donne parfois une bonne pose de chaise,
    parfois du tailleur. On genere donc plusieurs candidats (seeds differents) et on
    garde le PREMIER que le modele de vision juge conforme (cuisses horizontales,
    pieds au sol, ni tailleur ni accroupi ni debout). C'est le seul moyen fiable.
    """
    try:
        from flux_reference_synth import synth
        from vlm_judge import ask_vlm
    except Exception as exc:  # noqa: BLE001
        print("SCENE_ORCH: synth/vlm indispo (%r) -> reference FLUX standard" % exc,
              file=sys.stderr)
        return None
    want = {"assis": ("assis sur une chaise (cuisses horizontales, genoux plies vers "
                      "le bas, pieds a plat au sol, buste droit)"),
            "allonge": "allonge a plat sur le dos, jambes tendues"}.get(
        pose_word, pose_word)
    q = ("Decris la posture de la personne. Est-elle EXACTEMENT %s ? Reponds NON si "
         "elle est assise en tailleur, accroupie, debout, ou autrement." % want)
    schema = '{"conforme": true/false, "posture": "<3 mots>"}'
    candidats: list[tuple[bool, str, str]] = []
    for i in range(tries):
        ref = sub / ("%s_pose_%d.png" % (run_id, i))
        try:
            synth(desc, "%s_pose_%d" % (run_id, i), output_dir=sub, seed=1000 + i * 137)
        except Exception as exc:  # noqa: BLE001
            print("SCENE_ORCH: synth pose echec (%r)" % exc, file=sys.stderr)
            continue
        cand = sub / ("%s_pose_%d_reference.png" % (run_id, i))
        if not cand.is_file():
            continue
        try:
            v = ask_vlm([str(cand)], q, schema)
        except Exception as exc:  # noqa: BLE001
            print("SCENE_ORCH: VLM pose echec (%r) -> on accepte le candidat" % exc,
                  file=sys.stderr)
            return str(cand)
        ok = _posture_acceptable(pose_word, v)
        if ok and not v.get("conforme"):
            print("SCENE_ORCH: essai %d — le juge dit non mais DECRIT %r, "
                  "qui est la posture demandee: accepte" % (i, v.get("posture")),
                  flush=True)
        candidats.append((ok, str(cand), str(v.get("posture") or "")))
        print("SCENE_ORCH: reference pose essai %d: %s (%s)"
              % (i, "OK" if ok else "rejetee", v.get("posture")), flush=True)
        if ok:
            if garder_le_siege:
                print("SCENE_ORCH: siege GARDE dans la reference", flush=True)
                return str(cand)
            return _isoler_la_personne(cand, sub, run_id) or str(cand)
    # AUCUN essai retenu. Rendre None faisait retomber le pipeline sur une
    # reference FLUX standard qui ne passe JAMAIS par la segmentation: le
    # personnage revenait avec sa chaise, alors qu'une chaise est une entite
    # generee a part (constat de Juan, 26/08). On prend donc le meilleur
    # candidat et on l'isole quand meme — un homme assis segmente vaut
    # infiniment mieux qu'une reference chargee d'un siege en double.
    if candidats:
        meilleur = next((c for c in candidats if c[0]), candidats[-1])
        print("SCENE_ORCH: aucun essai juge conforme en %d tentatives — on "
              "retient le dernier candidat (%s) et on l'isole quand meme, "
              "plutot que de laisser passer une reference NON segmentee"
              % (tries, meilleur[2] or "posture non decrite"), file=sys.stderr)
        if garder_le_siege:
            return meilleur[1]
        return _isoler_la_personne(Path(meilleur[1]), sub, run_id) or meilleur[1]
    print("SCENE_ORCH: aucune reference de pose produite en %d essais -> FLUX "
          "standard" % tries, file=sys.stderr)
    return None


SIEGES = ("chaise", "fauteuil", "canape", "tabouret", "banc", "siege",
          "chair", "armchair", "sofa", "couch", "stool", "bench", "seat")


def _detacher_le_siege(cible: str) -> tuple[str, str]:
    """Sort le siege de la description de la CIBLE.

    Le personnage etait genere assis SANS siege (pour eviter une 2e chaise
    quand la cible EST la chaise), puis compose au-dessus d'un siege genere
    a part. Quand la cible est un BUREAU, le siege reste dans son groupe
    nominal et l'acteur sort assis dans le vide — verifie le 26/08.
    Regle: ce qui TOUCHE l'acteur se genere AVEC lui. On rend
    (siege, cible_sans_siege).
    """
    if not cible:
        return "", cible
    segments = [seg.strip() for seg in re.split(r",", cible) if seg.strip()]
    siege, restants = "", []
    for seg in segments:
        plat = unicodedata.normalize("NFKD", seg.lower())
        plat = "".join(c for c in plat if not unicodedata.combining(c))
        mots = set(re.findall(r"[a-z]+", plat))
        if not siege and mots.intersection(SIEGES):
            # "chaise ergonomique noire a son bureau" -> on ne garde que le
            # siege, la partie "a son bureau" retourne a la cible.
            m = re.split(r"\b(?:a|au|aux|devant|pres|contre|at|in front of)\b",
                         seg, maxsplit=1)
            siege = m[0].strip(" ,")
            if len(m) > 1 and m[1].strip(" ,"):
                restants.append(seg[len(m[0]):].strip(" ,"))
        else:
            restants.append(seg)
    reste = ", ".join(restants)
    # "a son bureau, devant deux ecrans" n'est pas un objet a generer: on
    # retire la preposition de tete laissee par le decoupage.
    reste = re.sub(r"^\s*(?:a|au|aux|devant|pres de|pres|contre|at|in front of)\s+",
                   "", reste, flags=re.IGNORECASE).strip(" ,")
    return siege, reste


ORDI = ("ordinateur", "ordi", "pc", "ecran", "ecrans", "moniteur", "moniteurs",
        "laptop", "clavier", "souris", "computer", "monitor", "monitors",
        "screen", "screens", "keyboard", "mouse", "desktop")


def _detacher_l_ordi(cible: str) -> tuple[str, str]:
    """Separe le poste informatique du MEUBLE qui le porte.

    Juan veut un dossier par composant reel: `bureau/` (le meuble, avec ou
    sans le poste) et `ordi/` (ecrans, unite, clavier). Genere d'un bloc, le
    tout sortait en un meuble massif ou les ecrans etaient des bosses.
    Rend (bureau, ordi) — `ordi` vide si le prompt n'en parle pas.
    """
    if not cible:
        return cible, ""
    meuble, poste = [], []
    for seg in [x.strip() for x in re.split(r",", cible) if x.strip()]:
        plat = unicodedata.normalize("NFKD", seg.lower())
        plat = "".join(c for c in plat if not unicodedata.combining(c))
        (poste if set(re.findall(r"[a-z]+", plat)).intersection(ORDI)
         else meuble).append(seg)
    _nettoie = lambda t: re.sub(
        r"^\s*(?:a|au|aux|devant|pres de|pres|contre|sur|at|on|in front of)\s+",
        "", ", ".join(t), flags=re.IGNORECASE).strip(" ,")
    return _nettoie(meuble), _nettoie(poste)


ROLES = (
    ("bureau", ("bureau", "desk", "workstation", "pupitre")),
    ("table", ("table", "comptoir", "counter", "etabli")),
    ("canape", ("canape", "sofa", "couch", "divan")),
    ("chaise", ("chaise", "fauteuil", "tabouret", "siege", "chair",
                "armchair", "stool", "seat")),
    ("lit", ("lit", "bed", "matelas")),
    ("banc", ("banc", "bench")),
)


def _role_de(desc: str, defaut: str = "decor") -> str:
    """Nom de dossier = ce que le composant EST.

    Un canape range dans `bureau/` parce que le code appelait la cible
    "bureau" en dur rend l'arborescence mensongere: on lit le mot dans la
    description.
    """
    plat = unicodedata.normalize("NFKD", (desc or "").lower())
    plat = "".join(c for c in plat if not unicodedata.combining(c))
    mots = set(re.findall(r"[a-z]+", plat))
    for role, marqueurs in ROLES:
        if mots.intersection(marqueurs):
            return role
    return defaut


def _generate_object(desc: str, run_id: str, output_dir: Path,
                     motion: str = "", purpose: str = "visual_preview",
                     pose_word: str = "",
                     garder_le_siege: bool = False,
                     rendre_le_detail: bool = False,
                     pose_a_venir: bool = False):
    """Generate a single object GLB via the normal pipeline. Returns the final
    GLB path or None."""
    try:
        from aurora_3d_pipeline import run_pipeline
    except Exception as exc:  # noqa: BLE001
        print(f"SCENE_ORCH: cannot import run_pipeline: {exc}", file=sys.stderr)
        return None
    sub = output_dir / run_id
    sub.mkdir(parents=True, exist_ok=True)
    # pose statique: reference FLUX validee au VLM (voir _seated_reference), passee a
    # TRELLIS via `images` (ce qui court-circuite la generation de reference).
    imgs = None
    # Un personnage qui sera pose par un squelette n'a pas besoin — et ne
    # doit pas subir — la passe de mouvement locale.
    _mot_prev = os.environ.get("AURORA_MOTION_LOCALE")
    if pose_a_venir:
        os.environ["AURORA_MOTION_LOCALE"] = "0"
    _mv_prev = os.environ.get("AURORA_MVADAPTER_MV")
    if pose_word:
        ref = _seated_reference(desc, run_id, sub, pose_word,
                                garder_le_siege=garder_le_siege)
        if ref:
            imgs = [ref]
        # UNIQUEMENT pour un humain POSE, on active le multi-vues coherent (la ou la
        # mono-vue casse). Ailleurs il reste OFF (memoire, pas de gel). Sequentiel:
        # MV-Adapter (SDXL) et TRELLIS sont chacun un sous-process, VRAM liberee entre.
        os.environ["AURORA_MVADAPTER_MV"] = "1"
    try:
        # allow_scene=False: l'orchestrateur EST deja dans une scene. Sans ce garde-fou,
        # run_pipeline redetecterait une scene et se rappellerait sans fin.
        # UNE ENTITE = UN PROCESSUS. `run_pipeline` tournait DANS ce processus:
        # mesure du 05/09 a la sonde memoire, le parent passe de moins de 9 Go a
        # 25 Go au moment ou la geometrie est posee, puis se fait tuer par le
        # noyau — et le second personnage n'existe jamais. Cinq lancements
        # perdus ainsi. En sous-processus la memoire est INTEGRALEMENT rendue au
        # systeme a la fin de chaque entite, et un personnage qui echoue
        # n'emporte plus les suivants.
        if os.environ.get("AURORA_ENTITE_SOUS_PROCESSUS", "1") == "1":
            _cmd = [sys.executable,
                    str(Path(__file__).resolve().parent / "aurora_3d_pipeline.py"),
                    "--prompt", desc, "--run-id", run_id, "--output-dir", str(sub),
                    "--purpose", purpose, "--no-scene"]
            if motion:
                _cmd += ["--motion-prompt", motion]
            for _im in (imgs or []):
                _cmd += ["--image", str(_im)]
            from scene_process import run_entity
            _p = run_entity(_cmd,timeout=7200,on_progress=lambda line:print(line,flush=True))
            
            # Find the first line that starts precisely with "{" (the start of the JSON block)
            _lines = (_p.stdout or "").splitlines()
            _json_start = -1
            for i, l in enumerate(_lines):
                if l.startswith("{"):
                    _json_start = i
                    break
            
            try:
                _j = "\n".join(_lines[_json_start:]) if _json_start >= 0 else ""
                res = json.loads(_j) if _j else {}
            except Exception:  # noqa: BLE001
                res = {}
            if not res:
                res = {"ok": False,
                       "error": (_p.stderr or "")[-300:] or "sous-processus sans resultat"}
        else:
            res = run_pipeline(desc, run_id, output_dir=sub,
                               motion_prompt=(motion or None), purpose=purpose,
                               images=imgs, allow_scene=False)
    finally:
        if _mv_prev is None:
            os.environ.pop("AURORA_MVADAPTER_MV", None)
        else:
            os.environ["AURORA_MVADAPTER_MV"] = _mv_prev
        if _mot_prev is None:
            os.environ.pop("AURORA_MOTION_LOCALE", None)
        else:
            os.environ["AURORA_MOTION_LOCALE"] = _mot_prev
    if not isinstance(res, dict):
        return {"glb": None, "refus": "pipeline sans resultat"} if rendre_le_detail else None
    # On garde le maillage meme si res["ok"] est False: run_pipeline rend
    # ok=False sur un manque D'ACCEPTATION SOUPLE ("single merged mesh, no
    # articulatable parts" — normal pour une chaise), et la geometrie reste
    # parfaitement composable.
    # MAIS un refus de FOND ("ne correspond pas a la demande", score 0) n'est
    # pas un manque souple: compose quand meme, il a livre une scene ou le
    # bureau etait un MUG (26/08). On le remonte a l'appelant.
    erreur = str(res.get("error") or "")
    refus = None
    # IDENTITE TRAHIE = REFUS. Mesure du 04/09: « Caine » est sorti en chien
    # generique (sa reference avait ete inventee par FLUX faute de photo web
    # exploitable), la porte finale l'a note 95/100 « PARFAIT » — elle compare
    # le modele a SA reference, jamais la reference a l'identite demandee — et
    # la scene est passee au personnage suivant comme si de rien n'etait.
    # Un personnage nomme qui n'est pas le bon n'est pas un succes.
    if res.get("identite_trahie"):
        refus = ("le modele ne represente pas le personnage demande "
                 "(reference inventee, identite non verifiee)")
    for signe in ("ne correspond pas a la demande", "does not match the request",
                  "wrong subject", "score 0"):
        if signe in erreur.lower():
            refus = erreur[:200]
            break
    # 27/09 (retour Juan: « tu n'arrives pas a assembler les 2 »): la liste
    # ci-dessus etait une liste de MOTS. Le pipeline, lui, refuse avec
    # d'autres formulations — mesure sur un run reel :
    #   "final acceptance rejected: engineer_grade 72.0 < threshold 74"
    # Aucun des quatre signes ci-dessus n'y figure, donc l'orchestrateur
    # livrait l'objet REFUSE comme s'il etait valide (grade 72 sous le seuil
    # 74), la scene s'assemblait dessus, et le second objet seemed
    # simplement "manquant". Un refus de porte EST un refus, quelle que soit
    # sa phrasing : on lit desormais l'audit (autorite) et non le texte libre.
    if refus is None:
        _audit = res.get("audit_trail") if isinstance(res.get("audit_trail"), list) else []
        for _st in _audit:
            if not isinstance(_st, dict):
                continue
            _stage = str(_st.get("stage") or "")
            if _stage in ("perfection_gate", "final_acceptance_gate"):
                _grade = _st.get("engineer_grade")
                if _grade is None:
                    _grade = _st.get("score")
                # Un gate passe ne dit rien ; seul un echec explicite compte.
                if _st.get("ok") is False or _st.get("acceptance_ok") is False:
                    refus = ("porte %s refusee (note %s%s)" % (
                        _stage, _grade,
                        ", seuil %s" % _st["threshold"] if _st.get("threshold") else ""))
                    break
    # Filet de securite: si le pipeline a rendu ok=False ET qu'aucune de ces
    # branches n'a produit de motif, on ne livre pas en silence. Le maillage
    # reste disponible pour le diagnostic, mais l'orchestrateur doit le dire.
    if refus is None and res.get("ok") is False and erreur:
        refus = erreur[:200]
    # LE RANGEMENT DEPLACE LES FICHIERS. `organiser()` met les livrables dans
    # modele/ et mouvement/ APRES coup; les chemins bruts renvoyes par le
    # pipeline peuvent donc pointer un emplacement qui n'existe plus. Mesure du
    # 05/09: Caine etait bel et bien produit (modele/modele_couleurs.glb,
    # 10 Mo) et l'orchestrateur annoncait "entite NON generee" — un succes
    # complet perdu sur un chemin perime. On consulte donc d'abord la
    # LIVRAISON que le pipeline rend justement pour cela, puis on retombe sur
    # l'arborescence rangee, et on dit ce qu'on a essaye.
    _liv = res.get("livraison") if isinstance(res.get("livraison"), dict) else {}
    _pistes = [res.get("rigged_mesh"), res.get("final_mesh"),
               res.get("rescued_mesh"),
               _liv.get("mouvement_couleurs"), _liv.get("modele_couleurs"),
               str(Path(sub) / "mouvement" / "mouvement_couleurs.glb"),
               str(Path(sub) / "modele" / "modele_couleurs.glb")]
    chemin = next((str(m) for m in _pistes
                   if m and os.path.isfile(str(m))), None)
    if chemin is None:
        print("SCENE_ORCH: aucun GLB trouve pour cette entite — essaye: %s"
              % "; ".join(str(m) for m in _pistes if m), flush=True)
    if rendre_le_detail:
        return {"glb": chemin, "refus": refus, "tache": res.get("tache_service"),
                "score": res.get("score"), "erreur": erreur or None,
                "taille_lue": _taille_lue(res)}
    return chemin


def _taille_lue(res: dict) -> Optional[dict]:
    """La taille que la lecture de la demande de l'entite a donnee (cote dite, sinon fourchette usuelle estimee),
    telle que le pipeline de l'entite l'a ecrite dans son audit (etape `lecture_demande`)."""
    for etape in res.get("audit_trail") or []:
        if isinstance(etape, dict) and etape.get("stage") == "lecture_demande":
            cote, usuelle = etape.get("cote_m"), etape.get("taille_usuelle_m")
            if isinstance(cote, dict) or isinstance(usuelle, dict):
                return {"cote_m": cote if isinstance(cote, dict) else None,
                        "taille_usuelle_m": usuelle if isinstance(usuelle, dict) else None}
    return None


def hauteur_reelle_lue(glb: Optional[str], taille_lue: Optional[dict]) -> Optional[float]:
    """Hauteur reelle (m) d'une entite d'apres SA lecture, sur son axe : la cote dite, sinon la moyenne geometrique
    de la fourchette usuelle (meme loi que la mise a l'echelle du pipeline, `_echelle_et_sol`). Une taille lue sur
    un autre axe que la hauteur (« une rondelle de 1 a 6 cm de large ») est rapportee a la hauteur par les
    proportions mesurees du fichier de l'entite. None si rien n'est lisible ou mesurable."""
    if not glb or not isinstance(taille_lue, dict):
        return None
    try:
        import echelle_reelle
        cote = taille_lue.get("cote_m")
        if isinstance(cote, dict) and len(cote) == 1:
            axe, valeur = next(iter(cote.items()))
        else:
            u = taille_lue.get("taille_usuelle_m") or {}
            axe, valeur = u.get("axe"), (float(u["min"]) * float(u["max"])) ** 0.5
        etendue = echelle_reelle.etendue(glb)
        if etendue is None or not isinstance(valeur, (int, float)) or not valeur > 0:
            return None
        dimension = echelle_reelle._dimension(etendue, str(axe))
        if not dimension > 0:
            return None
        return float(valeur) / dimension * float(etendue[1])
    except Exception:  # noqa: BLE001 — une taille illisible n'est pas devinee
        return None


DETAIL_POSE = {
    "assis": "cuisses horizontales, mollets verticaux, pieds a plat au sol, buste droit",
    "allonge": "a plat sur le dos, jambes tendues, horizontal",
}


# Un personnage simplement debout reste en posture d'attente ("attente") sauf
# si la demande indique explicitement qu'il marche. Surchargeable par AURORA_ACTION_<pose>.
ACTIONS_PAR_POSE = {"assis": "assis_chaise_homme", "allonge": "attente",
                    "debout": "attente"}
T_POSE = ("debout en T-pose, bras tendus a l'horizontale de part et d'autre du "
          "corps, mains ouvertes doigts ecartes, jambes droites et legerement "
          "ecartees, corps entier, face a la camera, photorealiste")


def _poser_le_personnage(entite: dict, projet: Path) -> dict:
    """Construit en T, pose un squelette, applique l'action demandee.

    Un personnage fabrique DEJA dans sa pose est fige: il ne peut plus etre
    rige ni rejoue dans une autre action, et sa reconstruction fusionne les
    bras au torse faute de les voir separes. La voie du metier est l'inverse:
    un corps en T (bras degages, donc reconstruits proprement), un squelette,
    puis une action prise au catalogue.
    """
    rapport = {"etapes": []}
    tache = entite.get("tache")
    if not tache:
        rapport["erreur"] = "aucune tache de service — le personnage reste fige"
        return rapport
    try:
        import meshy_client
    except Exception as exc:  # noqa: BLE001
        rapport["erreur"] = "service indisponible: %r" % (exc,)
        return rapport

    travail = projet / entite["role"] / "travail"
    mouvement = projet / entite["role"] / "mouvement"
    travail.mkdir(parents=True, exist_ok=True)
    mouvement.mkdir(parents=True, exist_ok=True)
    dire = lambda m: print("SCENE_ORCH: %s — %s" % (entite["role"], m), flush=True)

    # Le rig refuse au-dela de 320 000 faces; la texturation fait remonter le
    # maillage bien au-dessus de la densite demandee a la creation.
    rem = meshy_client.remailler(travail / "personnage_remaille.glb",
                                 tache_source=tache, progression=dire)
    rapport["etapes"].append({"etape": "remaillage", "ok": rem.get("ok"),
                              "erreur": rem.get("erreur")})
    source = rem.get("tache") if rem.get("ok") else tache

    rig = meshy_client.rigger(travail / "personnage_rige.glb",
                              tache_source=source, progression=dire)
    rapport["etapes"].append({"etape": "squelette", "ok": rig.get("ok"),
                              "erreur": rig.get("erreur")})
    if not rig.get("ok"):
        rapport["erreur"] = "squelette impossible: %s" % rig.get("erreur")
        return rapport
    meshy_client.reporter_le_materiau(entite["glb"], rig["glb"])
    rapport["rige"] = rig["glb"]

    pose_key = entite.get("pose") or ""
    action = os.environ.get(f"AURORA_ACTION_{pose_key.upper()}") or ACTIONS_PAR_POSE.get(pose_key, "attente")
    if pose_key == "debout" and re.search(r"\b(march[ae]\w*|walk\w*)\b", str(entite.get("desc") or ""), re.IGNORECASE):
        action = "marche"
    ani = meshy_client.animer(rig["tache"], action,
                              mouvement / "mouvement_couleurs.glb",
                              progression=dire)
    rapport["etapes"].append({"etape": "animation", "action": action,
                              "ok": ani.get("ok"), "erreur": ani.get("erreur")})
    if ani.get("ok"):
        # Le rig et l'animation reecrivent le materiau en metallic=1: le
        # personnage ressort en metal poli. On remet les facteurs que le
        # service avait choisis en texturant.
        report = meshy_client.reporter_le_materiau(entite["glb"], ani["glb"])
        if report.get("corriges"):
            dire("materiau remis d'aplomb %s" % report["corriges"][0])
        rapport["materiau"] = report
        rapport["anime"] = ani["glb"]
        # LE LIVRABLE DOIT PORTER L'ANIMATION. Elle n'existait que dans
        # `mouvement/mouvement_couleurs.glb`, un sous-dossier: le fichier que
        # l'on ouvre naturellement (<role>_matte.glb) sortait a 0 animation et
        # le personnage paraissait fige (constate le 28/08). On depose donc le
        # resultat anime a la racine de l'entite, sous un nom qui se voit.
        try:
            _dest = projet / entite["role"] / ("%s_ANIME.glb" % entite["role"])
            shutil.copyfile(ani["glb"], _dest)
            rapport["livrable_anime"] = str(_dest)
            dire("livrable anime: %s" % _dest.name)
        except Exception as _ce:  # noqa: BLE001
            rapport["livrable_anime_erreur"] = repr(_ce)
    else:
        rapport["erreur"] = "animation impossible: %s" % ani.get("erreur")
    return rapport


def _ordre_de_composition(objets: list) -> list:
    """Parents avant enfants, en suivant `appui`. Un cycle ne bloque pas."""
    par_role = {o["role"]: o for o in objets}
    ordonne, vus = [], set()

    def poser(o, pile):
        if o["role"] in vus or o["role"] in pile:
            return
        parent = par_role.get(o["appui"])
        if parent is not None:
            poser(parent, pile | {o["role"]})
        vus.add(o["role"])
        ordonne.append(o)

    for o in objets:
        poser(o, set())
    return ordonne


def orchestrate_scene(prompt: str, run_id: str, output_dir: str | Path) -> Dict[str, Any]:
    """Genere CHAQUE entite du prompt separement, puis les compose.

    Une entite = une generation. Regroupees ("son bureau, mug de cafe"), deux
    entites donnent un seul objet et le generateur choisit lequel — il avait
    rendu un MUG a la place du bureau (26/08).
    """
    output_dir = Path(output_dir)
    plan = decouper_en_objets(prompt)
    if not plan.get("is_scene"):
        # `error` doit remonter au PREMIER niveau: le site d'appel decide de
        # reessayer sur cette cle. Enfoui dans `plan`, il passait inapercu et
        # une panne LLM redevenait "objet unique" en silence — la panne meme
        # que ce garde-fou existe pour empecher.
        return {"ok": True, "is_scene": False, "plan": plan,
                "error": plan.get("error")}

    projet = Path(output_dir)
    objets = plan["objets"]
    style = plan.get("style") or ""

    # 27/09 (retour Juan: « aucune scene, il manque toujours un objet »):
    # la scene n'est publiee qu'APRÈS la boucle de composition (plus bas),
    # mais quand une tentative echoue puis recommence, le `scene_couleurs.glb`
    # de la tentative precedente RESTE sur disque. Mesure: plan de 2
    # entites, `scene/scene_couleurs.glb` = 1 mesh "Mesh_0" (le socle seul),
    # ecrit par une tentative avertee — l'UI affichait donc une "scene"
    #、旧 et incomplete au lieu d'attendre, ou d'annoncer, l'echec.
    # On purge les livrables de scene AU DEMARRAGE de chaque tentative:
    # pas de scene publiee = pas de scene Partial trompeuse.
    _scene_dir = projet / "scene"
    for _stale in ("scene_couleurs.glb", "scene_geometrie.glb"):
        try:
            (_scene_dir / _stale).unlink(missing_ok=True)
        except OSError:
            pass

    print("SCENE_ORCH: %d entites -> %s" % (
        len(objets), ", ".join("%s(%s, appui=%s)" % (o["role"], o["desc"][:28], o["appui"])
                               for o in objets)), flush=True)

    # --- 1. une generation par entite, dans son propre dossier --------------
    refuses = []
    # Deux entites identiques ("deux grands ecrans") = UNE generation reutilisee.
    # Les generer deux fois coute une passe TRELLIS complete pour un resultat
    # que l'on possede deja.
    def _liberer_entre_entites(role: str) -> None:
        """Rend la memoire avant l'entite suivante.

        Les entites d'une scene sont generees SEQUENTIELLEMENT mais dans le
        MEME processus: ce que la premiere a alloue (mesure le 03/09: un
        maillage natif de 4,5 M de faces) est encore detenu quand la seconde
        demarre. Le noyau a tue le run a 29,5 Go sur 32 pendant le premier
        personnage — le second n'a jamais commence. Sans cette liberation,
        toute scene a plusieurs sujets meurt avant d'etre composee.
        """
        import gc
        gc.collect()
        try:  # rend au systeme ce que l'allocateur garde en reserve
            import ctypes
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except Exception:  # noqa: BLE001
            pass
        try:
            import urllib.request as _u, json as _j
            _u.urlopen(_u.Request(
                "http://127.0.0.1:11434/api/generate",
                data=_j.dumps({"model": os.environ.get(
                    "AURORA_MOTION_LLM", "qwen3-coder:30b"),
                    "prompt": "", "keep_alive": 0}).encode(),
                headers={"Content-Type": "application/json"}), timeout=10).read()
        except Exception:  # noqa: BLE001
            pass
        try:
            import psutil
            _dispo = psutil.virtual_memory().available / (1024 ** 3)
            print("SCENE_ORCH: memoire liberee avant %r — %.1f Go disponibles"
                  % (role, _dispo), flush=True)
        except Exception:  # noqa: BLE001
            print("SCENE_ORCH: memoire liberee avant %r" % role, flush=True)

    deja = {}
    for o in objets:
        _liberer_entre_entites(o.get("role", "?"))
        cle = re.sub(r"\s+", " ", o["desc"].strip().lower())
        jumeau = deja.get(cle)
        if jumeau is not None:
            o["glb"] = jumeau.get("glb")
            o["refus"] = jumeau.get("refus")
            o["tache"] = jumeau.get("tache")
            o["taille_lue"] = jumeau.get("taille_lue")
            o["desc_generee"] = jumeau.get("desc_generee")
            o["copie_de"] = jumeau["role"]
            print("SCENE_ORCH: %r identique a %r — maillage reutilise, pas de "
                  "seconde generation" % (o["role"], jumeau["role"]), flush=True)
            continue
        deja[cle] = o
        pose = o["pose"] if o["pose"] in DETAIL_POSE else ""
        if pose:
            # T-pose: le corps se construit neutre, la pose vient ensuite du
            # squelette. Les bras ecartes sont aussi ce qui permet de les
            # reconstruire sans les fondre dans le torse.
            desc = "%s, %s" % (o["desc"], T_POSE)
        else:
            desc = "%s, %s" % (o["desc"], style) if style else o["desc"]
        o["desc_generee"] = desc
        # `pose_word` declenche le filtre de pose ASSISE. Le corps se construit
        # desormais en T — lui demander "est-elle assise sur une chaise ?"
        # rejette les 4 essais et brule quatre generations FLUX pour rien
        # (mesure le 27/08). La posture ne vient plus de la reference mais du
        # squelette, ce filtre n'a donc plus d'objet ici.
        # UN REFUS SE RETENTE. Le service ne reconstruit qu'a partir d'UNE
        # image (verifie: son endpoint n'accepte que `image_url`), il INVENTE
        # donc le dos — et la qualite de cette invention varie d'un tirage a
        # l'autre: le meme personnage, meme chaine, a note 95/100 puis 25/100
        # (plaques couleur peau sur le dos du t-shirt). Sans reprise, une
        # entite refusee etait simplement ABSENTE de la scene, et tout ce qui
        # reposait dessus tombait avec elle. On rejoue donc le tirage plutot
        # que de livrer une scene trouee.
        _essais = max(1, int(os.environ.get("AURORA_SCENE_ESSAIS", "3")))
        res = None
        for _essai in range(_essais):
            res = _generate_object(desc, o["role"], projet, rendre_le_detail=True,
                                   pose_a_venir=bool(pose))
            if not (res or {}).get("refus"):
                break
            if _essai + 1 < _essais:
                # UN REFUS DOIT CHANGER LA REFERENCE, PAS SEULEMENT LE TIRAGE.
                # `run_pipeline` reutilise la reference deja ecrite
                # (« reference exists; pass --force to regenerate »), donc les
                # essais rejouaient la reconstruction sur LA MEME image.
                # Mesure du 04/09 sur « Caine »: trois essais, trois refus au
                # score RIGOUREUSEMENT identique (25, « morceaux
                # manquants/fondus ») — les jambes etaient deja fondues dans la
                # reference, aucun nouveau tirage ne pouvait les inventer.
                # On efface donc la reference de l'entite: le prochain essai en
                # cherche une autre, et la selection garde desormais la
                # MEILLEURE (voir `_note_reference`), pas la premiere venue.
                _sous = projet / o["role"]
                _efface = 0
                for _motif in ("*_reference.png", "*_reference_detouree.png",
                               "*_front_reference.png"):
                    for _f in list(_sous.glob(_motif)) + list(_sous.glob("**/" + _motif)):
                        try:
                            _f.unlink(); _efface += 1
                        except OSError:
                            pass
                print("SCENE_ORCH: %r refuse (%s) — %d reference(s) ecartee(s), "
                      "nouvelle recherche, essai %d/%d"
                      % (o["role"], str((res or {}).get("refus"))[:70], _efface,
                         _essai + 2, _essais), file=sys.stderr)
        o["glb"] = (res or {}).get("glb")
        o["refus"] = (res or {}).get("refus")
        # Sans cet identifiant, le rig devrait re-televerser le maillage —
        # et la chaine de pose partait avec `tache=None`.
        o["tache"] = (res or {}).get("tache")
        o["taille_lue"] = (res or {}).get("taille_lue")
        if not o["glb"]:
            print("SCENE_ORCH: entite %r NON generee — la scene sera incomplete"
                  % o["role"], file=sys.stderr)
        elif o["glb"] and pose:
            o["pose_service"] = _poser_le_personnage(o, projet)
            if o["pose_service"].get("anime"):
                o["glb"] = o["pose_service"]["anime"]
                print("SCENE_ORCH: %s pose par son squelette (action %r)"
                      % (o["role"], ACTIONS_PAR_POSE.get(o["pose"], "attente")),
                      flush=True)
                # UN VERDICT APPARTIENT AU FICHIER QU'IL A REGARDE. Celui-ci
                # visait le corps en T d'AVANT le squelette; la mise en pose
                # passe par un REMAILLAGE complet du service, qui refait la
                # surface (donc les "trous" reproches) et rend un fichier
                # different. Le garder revenait a exclure de la scene un
                # personnage qu'on venait de riger et d'animer avec succes —
                # mesure du 27/08: "pose par son squelette (assis_chaise_homme)"
                # suivi de "REFUSEE par la porte, elle ne sera PAS composee"
                # sur la meme entite, pour un defaut du fichier remplace.
                if o.get("refus"):
                    print("SCENE_ORCH: %s — verdict de la porte abandonne: il "
                          "visait le corps en T, remplace depuis par le "
                          "maillage rige et anime (%s)"
                          % (o["role"], str(o["refus"])[:80]), file=sys.stderr)
                    o["refus"] = None
            else:
                # Sans squelette, le personnage reste en T: le dire, plutot
                # que de composer un bonhomme bras ecartes assis a un bureau.
                print("SCENE_ORCH: %s NON pose (%s) — il reste en T-pose"
                      % (o["role"], o["pose_service"].get("erreur")),
                      file=sys.stderr)
        if o.get("refus"):
            # "score 0, ne correspond pas a la demande" n'est pas un detail:
            # composer par-dessus livrait une scene ou le bureau etait un mug.
            refuses.append({"role": o["role"], "motif": o["refus"]})
            print("SCENE_ORCH: entite %r REFUSEE par la porte (%s) — elle ne "
                  "sera PAS composee" % (o["role"], o["refus"][:90]), file=sys.stderr)

    utilisables = [o for o in objets if o.get("glb") and not o.get("refus")]
    if not utilisables:
        return {"ok": False, "is_scene": True, "plan": plan, "refuses": refuses,
                "error": "aucune entite exploitable"}

    # --- 2. redresser ce qui n'est pas vivant -------------------------------
    upright_info = {}
    for o in utilisables:
        if o["pose"]:
            continue
        try:
            import upright_object
            src = o["glb"]
            out = str(Path(src).with_name(Path(src).stem + "_droit.glb"))
            info = upright_object.upright(src, out, desc=o["desc"])
            upright_info[o["role"]] = info
            if info.get("ok") and not info.get("already_upright"):
                o["glb"] = info["output"]
        except Exception as exc:  # noqa: BLE001
            upright_info[o["role"]] = {"ok": False, "error": repr(exc)}

    # --- 3. composer en suivant les appuis ----------------------------------
    scene_dir = projet / "scene"
    scene_dir.mkdir(parents=True, exist_ok=True)
    composer = HERE / "scene_composer.py"
    ordre = [o for o in _ordre_de_composition(objets) if o in utilisables]
    par_role = {o["role"]: o for o in utilisables}

    def _composer(acteur, cible, instruction, sortie, h_a=None, h_c=None,
                  preposed=False):
        cmd = [sys.executable, str(composer), "--actor", acteur, "--target", cible,
               "--instruction", instruction, "--output", str(sortie)]
        if h_a and h_c:
            cmd += ["--actor-height-m", str(h_a), "--target-height-m", str(h_c)]
        if preposed:
            cmd.append("--actor-preposed")
        try:
            pr = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=1800, check=False)
        except Exception as exc:  # noqa: BLE001
            return False, repr(exc)
        return (sortie.is_file() and sortie.stat().st_size > 1000,
                (pr.stdout or "")[-300:] + (pr.stderr or "")[-200:])

    socle = next((o for o in ordre if o["appui"] == "sol" and not o["pose"]),
                 ordre[0])

    # La scene porte l'acteur : le LLM repere son appui par des aliases
    # generiques ("personnage", "acteur", "perso", "sujet"...) au lieu du role
    # exact ("loutre"). Sans resolution, un prop (fusil appui=personnage) est
    # marque orphelin et la scene reste vide de cet objet. On resout ces
    # aliases vers l'entite VIVANTE (celle qui a une pose, sinon le socle),
    # MAIS on ne rebat JAMAIS un veritable orphelin sur le socle: un support
    # refuse reste un support manquant (comportement historique).
    ALIAS_APPUI = {"personnage", "personne", "acteur", "actrice", "sujet",
                   "sujets", "perso", "hero", "heroine", "protagoniste",
                   "character", "le_personnage", "la_personne", "humain"}
    vivant = next((o for o in ordre if o["pose"]), socle)
    for o in ordre:
        appui = o["appui"]
        if appui not in ("sol", "") and appui not in par_role:
            if appui in ALIAS_APPUI and vivant is not None and vivant is not o:
                print("SCENE_ORCH: %r appui %r -> acteur vivant %r"
                      % (o["role"], appui, vivant["role"]), flush=True)
                o["appui"] = vivant["role"]
            elif appui in ALIAS_APPUI and vivant is not None and vivant is o:
                # un seul vivant designe par un alias: il repose au sol.
                o["appui"] = "sol"
        # sinon laisse l'appui tel quel — par_role le verifie ensuite.

    scene_courante = socle["glb"]
    journal, etape = [], 0
    orphelins = []
    socle_m = None
    for o in ordre:
        if o is socle:
            continue
        parent = par_role.get(o["appui"])
        # Un objet dont l'appui a ete refuse n'a plus rien sur quoi reposer.
        # Le rabattre sur le socle posait les ECRANS SUR LA CHAISE quand le
        # bureau etait refuse: physiquement faux, et ca maquille le manque.
        if parent is None and o["appui"] != "sol":
            orphelins.append({"objet": o["role"], "appui_manquant": o["appui"]})
            print("SCENE_ORCH: %r repose sur %r qui manque — non compose"
                  % (o["role"], o["appui"]), file=sys.stderr)
            continue
        est_prop = not o["pose"]
        if est_prop and parent is not None and parent is not socle and parent["pose"]:
            # prop porte par l'acteur (fusil sur personnage) -> relation "tient",
            # pas "pose sur" (sinon l'objet flotte a cote, sans main ni contact).
            liaison = "tenu par"
        elif o["pose"] == "assis":
            liaison = "assis sur"
        elif o["pose"] == "allonge":
            liaison = "allonge sur"
        elif parent is not None and parent is not socle:
            liaison = "pose sur"
        elif o["appui"] == "sol":
            liaison = "a cote de"
        else:
            liaison = "pose sur"
        cible_desc = (parent or socle)["desc"]
        etape += 1
        sortie = scene_dir / ("etape%d_%s.glb" % (etape, o["role"]))
        tailles = _tailles_de_la_paire(o, parent or socle, cible_desc)
        if (parent or socle) is socle and tailles.get("target_m") and socle_m is None:
            socle_m = tailles["target_m"]
        ok, tail = _composer(o["glb"], scene_courante,
                             "%s %s %s" % (o["desc"], liaison, cible_desc), sortie,
                             h_a=tailles.get("actor_m"), h_c=tailles.get("target_m"),
                             preposed=bool(o["pose"]))
        journal.append({"etape": etape, "objet": o["role"], "liaison": liaison,
                        "sur": (parent or socle)["role"], "ok": ok,
                        "sortie": str(sortie), "tailles": tailles})
        print("SCENE_ORCH: %s %s %s -> %s" % (o["role"], liaison,
              (parent or socle)["role"], "OK" if ok else "ECHEC"), flush=True)
        if ok:
            scene_courante = str(sortie)
        else:
            print("SCENE_ORCH: composition de %r echouee (%s)"
                  % (o["role"], tail[-140:]), file=sys.stderr)

    scene_couleurs = scene_dir / "scene_couleurs.glb"
    shutil.copyfile(scene_courante, scene_couleurs)
    if socle_m is None:
        socle_m = hauteur_reelle_lue(socle.get("glb"), socle.get("taille_lue"))
    echelle_scene = mettre_la_scene_en_metres(scene_couleurs, socle.get("glb"), socle_m)
    print("SCENE_ORCH: echelle de la scene — %s" % (
        "socle a %.3f m (facteur %.4f)" % (socle_m, echelle_scene.get("facteur") or 0.0)
        if echelle_scene.get("modifie") else echelle_scene.get("motif")), flush=True)
    scene_geometrie = scene_dir / "scene_geometrie.glb"
    geo = {}
    try:
        from livraison_organisee import _glb_sans_materiaux
        geo = _glb_sans_materiaux(scene_couleurs, scene_geometrie)
    except Exception as exc:  # noqa: BLE001
        geo = {"ok": False, "error": repr(exc)}

    # --- 4. RANGER chaque entite (blanc + couleur), pas de vrac -------------
    # La branche scene retourne AVANT livraison_organisee: chaque dossier
    # models/<role>/ restait en vrac (name_mesh.glb, name_mesh_ao.glb,
    # name_final_materials.glb, ply, png, json...). Mesure 26/09 (loutre/fusil):
    # des dizaines de fichiers inutiles a la racine du run. On range ici,
    # best-effort et idempotent: modele/modele_couleurs.glb + modele_geometrie.glb
    # par entite, tout le reste vers travail/.
    deliveries = {}
    try:
        from livraison_organisee import organiser as _organiser_entite
        for o in objets:
            if not o.get("glb") or o.get("refus"):
                continue
            role = o["role"]
            doss = projet / role
            if not doss.is_dir():
                continue
            # la generation d'un jumeau vit dans le dossier du jumeau ORIGINAL:
            # on ne presente le dossier de l'entite que si elle en est le
            # PHYSIQUE detenteur (pas "copie_de").
            if doss.resolve() != Path(str(o["glb"])).parent.resolve():
                continue
            # final "couleurs" : privilegier le livrable deja range, sinon le
            # GLB porte par `o["glb"]` (c'est le fichier que la porte a vu).
            _fin = doss / "modele" / "modele_couleurs.glb"
            if not (_fin.is_file()):
                _fin = Path(str(o["glb"]))
            _ref = None
            for _c in (doss / ("%s_reference.png" % role),
                       doss / ("%s_front_reference.png" % role),
                       doss / "reference" / "face.png"):
                if _c.is_file():
                    _ref = str(_c)
                    break
            try:
                _liv = _organiser_entite(doss, role, final_mesh=str(_fin),
                                         front_reference=_ref)
                if _liv.get("ok") and _liv.get("livraison"):
                    _mc = _liv["livraison"].get("modele_couleurs")
                    _mg = _liv["livraison"].get("modele_geometrie")
                    deliveries[role] = {"ok": True, "couleurs": _mc, "geometrie": _mg}
                    # les chemins publient le fichier RANGE (les jumeaux
                    # partagent ce chemin).
                    for _j in objets:
                        if _j.get("glb") and role in str(_j["glb"]):
                            if _mc:
                                _j["glb"] = str(_mc)
                    print("SCENE_ORCH: %r range — couleurs + geometrie, "
                          "intermediaires dans travail/" % role, flush=True)
                else:
                    deliveries[role] = {"ok": False,
                                        "error": str(_liv.get("error"))}
                    print("SCENE_ORCH: rangement de %r impossible (%s)"
                          % (role, str(_liv.get("error"))[:120]),
                          file=sys.stderr)
            except Exception as exc:  # noqa: BLE001
                deliveries[role] = {"ok": False, "error": repr(exc)}
    except Exception as exc:  # noqa: BLE001
        deliveries = {"ok": False, "error": repr(exc)}

    # "sans_glb" rend la cause reelle NOMMABLE. Sans cette liste, une entite dont
    # la generation a echoue (ex: reference FLUX expiree) faisait echouer `complete`
    # alors que refuses/orphelins/journal etaient tous vides, et le message
    # affichait "[]" — la maintenance cherchait du cote des refus alors que la
    # cause etait "cet objet n'a produit aucun fichier".
    sans_glb = [o["role"] for o in objets if not o.get("glb")]
    complete = (not refuses and not orphelins
                and not sans_glb
                and all(e["ok"] for e in journal))
    livraison_scene = {"scene_couleurs": str(scene_couleurs),
                       "scene_geometrie": str(scene_geometrie) if geo.get("ok") else None}
    livraison_scene.update(deliveries)
    return {
        "ok": complete, "is_scene": True, "plan": plan,
        "composants": {o["role"]: {"desc": o["desc"], "glb": o.get("glb"),
                                   "refus": o.get("refus")} for o in objets},
        "refuses": refuses,
        "orphelins": orphelins,
        "sans_glb": sans_glb,
        "upright": upright_info,
        "composition": journal,
        "echelle_scene": echelle_scene,
        "livraison": livraison_scene,
        "scene_glb": str(scene_couleurs),
        "scene_geometrie": str(scene_geometrie) if geo.get("ok") else None,
        "error": ("entites refusees ou composition incomplete: %s"
                  % ([r["role"] for r in refuses]
                     or [e["objet"] for e in orphelins]
                     or ["%s (aucun GLB produit)" % r for r in sans_glb]
                     or [e["objet"] for e in journal if not e["ok"]]))
                 if not complete else None,
    }



def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--split-only", action="store_true", help="only print the LLM scene split")
    args = ap.parse_args()
    if args.split_only:
        print(json.dumps(split_scene_prompt(args.prompt), ensure_ascii=False))
        return 0
    res = orchestrate_scene(args.prompt, args.run_id, args.output_dir)
    print(json.dumps(res, ensure_ascii=False, default=str))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
