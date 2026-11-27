#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Contre-preuves du chantier « la référence dessinée garde l'identité des ancres, suit la pose, est vérifiée »
(21/11/2026). Chaque test décrit un cas général que la correction de l'écrivain ne couvre pas encore.

Aucun modèle n'est appelé : FLUX, le modèle de vision et le juge d'identité sont des faux injectés
(même montage que `test_reference_identite_action.py`). Un test qui échoue AUJOURD'HUI est une preuve de
défaut ; il passera quand la loi générale correspondante sera écrite.
"""
from __future__ import annotations

import inspect
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

RACINE = Path(__file__).resolve().parents[1]
SERVICES = RACINE / "application" / "python-services"
if str(SERVICES) not in sys.path:
    sys.path.insert(0, str(SERVICES))

import anatomie_vues_3d as av3d  # noqa: E402
import reference_identite as ri  # noqa: E402

ANATOMIE_BANC = {
    "espece_ou_archetype_observe_en": "Viking cartoon character",
    "profil_facial_type": "visage_plat",
    "accessoires_et_marques_en": "gray helmet with white winged crest",
    "est_cartoon_2d_plat": True,
    "angle_vue_ancre": "trois_quarts",
    "palette_zones_en": "head: light skin, yellow hair; nose/face: light skin; cheeks/marks: none",
    "exact_nombre_forme_appendices_dorsaux_en": "none (back and rear are completely smooth)",
    "appendices_medians_dos_en": "none (back and rear are completely smooth)",
    "vetements_presents": True,
    "a_appendice_dorsal_saillant": False,
}

# Créature sans bras ni jambes (le module `anatomie_vues_3d` est né pour les créatures : museau, nageoires).
ANATOMIE_SANS_MEMBRES = {
    "espece_ou_archetype_observe_en": "marine mammal",
    "profil_facial_type": "museau_allonge",
    "morphologie_espece_en": "torpedo-shaped body with two pectoral fins, no arms and no legs",
    "est_cartoon_2d_plat": False,
    "a_des_doigts_visibles": False,
    "vetements_presents": False,
    "a_appendice_dorsal_saillant": True,
    "exact_nombre_forme_appendices_dorsaux_en": "one single curved dorsal fin",
    "appendices_medians_dos_en": "one single curved dorsal fin",
}

# Repères de repos du pipeline (aurora_3d_pipeline.REST_POSE_CUES, lus le 21/11/2026) : ils couvrent déjà tout
# plan du corps (« every limb, fin, wing or tail ... for a biped »).
REPERES_REPOS_PIPELINE = (
    "at rest in a neutral rigging pose before any movement starts: body straight and symmetric, every limb, "
    "fin, wing or tail held slightly away from the body (arms about 45 degrees from the torso and legs slightly "
    "apart for a biped), nothing touching or crossing, no action, no motion blur, "
    "full body entirely visible from head to feet, front view, isolated on clean neutral background")

SUJET_ACTION = {"nom": "Asterix", "nomme": True, "nature": "personnage", "nature_en": "character",
                "clause": "Asterix qui brandit son glaive", "mouvement": "brandit son glaive",
                "mouvement_en": "a person brandishes his sword overhead"}


def _contrat(sujet: dict, style: dict | None = None) -> dict:
    return {"schema": ri.SCHEMA_CONTRAT, "source": "llm", "demande": "Asterix qui brandit son glaive",
            "sujets": [dict(sujet)], "style": dict(style or {})}


def _dossier(ancres: list[str]) -> dict:
    return {"schema": ri.SCHEMA_DOSSIER, "demande": "Asterix qui brandit son glaive",
            "sujets": [{"index": 0, "nom": "Asterix", "etabli": True, "ancres": ancres,
                        "attributs": {"source": "non_evalue"}}]}


def _ancre(chemin: Path) -> str:
    arr = np.full((256, 256, 3), 255, dtype=np.uint8)
    arr[40:220, 90:166] = (20, 20, 20)
    arr[60:90, 100:156] = (240, 210, 60)
    Image.fromarray(arr, "RGB").save(chemin)
    return str(chemin)


def _verdict(statut: str, axes=()) -> dict:
    return {"schema": "aurora.juge-identite.v1", "verdict": statut, "axes_refuses": list(axes),
            "raison": None if statut == "accepte" else "Refusé : " + ", ".join(axes),
            "sujets": [{"index": 0, "raisons": [f"axe {a}" for a in axes]}]}


@pytest.fixture
def moteurs(tmp_path, monkeypatch):
    """Faux FLUX, faux détourage, faux modèle de vision ; ComfyUI et Ollama ne sont jamais touchés."""
    import flux_reference_synth
    import vlm_judge

    monkeypatch.setattr(av3d, "assurer_comfyui", lambda **k: True)
    monkeypatch.setattr(av3d, "decharger_ollama_vram", lambda *a, **k: 0)
    monkeypatch.setattr(av3d, "liberer_comfyui_vram", lambda *a, **k: True)

    def detourage(im):
        rgb = np.asarray(im.convert("RGB"))
        alpha = np.where(rgb.min(axis=2) < 245, 255, 0).astype(np.uint8)
        return np.dstack([rgb, alpha])

    monkeypatch.setattr(av3d, "_extract_rgba_cutout", detourage)
    etat = {"flux": [], "pose": [], "reponses_pose": []}

    def faux_flux(prompt, run_id, *, output_dir, **kwargs):
        etat["flux"].append({"prompt": prompt, "run_id": run_id, **kwargs})
        arr = np.full((1024, 896, 3), 255, dtype=np.uint8)
        k = len(etat["flux"])
        arr[150:900, 300:600] = (10 * k, 40, 200 - 10 * k)
        out = Path(output_dir) / f"{run_id}_reference.png"
        Image.fromarray(arr, "RGB").save(out)
        return {"ok": True, "reference_path": str(out)}

    monkeypatch.setattr(flux_reference_synth, "synth", faux_flux)

    def faux_vlm(images, question, schema_hint="", model=None, timeout=120):
        etat["pose"].append({"question": question, "schema": schema_hint})
        if etat["reponses_pose"]:
            return etat["reponses_pose"].pop(0)
        cles = [c.split('"')[1] for c in schema_hint.strip("{}").split(",")]
        return {c: True for c in cles}

    monkeypatch.setattr(vlm_judge, "ask_vlm", faux_vlm)
    etat["ancres"] = [_ancre(tmp_path / "a1.png"), _ancre(tmp_path / "a2.png")]
    return etat


# ── 1. Le style demandé fixe le médium : la nouvelle consigne l'ignore ───────────────────────────────────────
def test_la_consigne_d_identite_par_image_suit_le_style_du_contrat(tmp_path, moteurs):
    """Le contrat dit `style.cible = photo` ; le juge d'identité noterait l'axe « style » contre ce contrat
    (`juge_identite._description_style`) et `prompt_reference_identite` écrit le médium demandé. La consigne
    d'identité par l'image, elle, écrit « stylised 3D animated-feature » dès que les ancres sont des dessins :
    le dessin est refusé pour son style et la correction (« the requested rendering medium ») ne dit rien.
    Mémoire « le style demandé fixe le médium » : réaliste OU animation selon la DEMANDE, jamais selon l'ancre."""
    style = {"cible": "photo", "texte": "photorealistic rendering"}
    contrat = _contrat(SUJET_ACTION, style)
    dossier = _dossier(moteurs["ancres"][:1])
    verificateur = ri.verificateur_identite(contrat, dossier, 0, juger=lambda *a, **k: _verdict("accepte"))
    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    options = {}
    params = inspect.signature(av3d.synthetiser_face_3d_canonique).parameters
    for nom in ("style", "contrat_style"):
        if nom in params:
            options[nom] = style
    if "contrat" in params:
        options["contrat"] = contrat
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True,
        pose={**pose, "style": style}, verifier_identite=verificateur, **options)
    assert res["ok"] is True
    positif = moteurs["flux"][0]["prompt"]
    assert "animated-feature" not in positif, "le médium des ancres (dessin) a été écrit contre la demande « photo »"
    assert "photorealistic" in positif.lower(), "le style demandé par le contrat n'atteint pas la consigne"


# ── 2. Les corrections ne s'accumulent pas : un axe réparé se redégrade au rendu suivant ─────────────────────
def test_les_corrections_acceptees_ne_sont_pas_oubliees_au_rendu_suivant(tmp_path, moteurs):
    """Essai 0 : identité refusée. Essai 1 : identité acceptée grâce à la correction, mais pose refusée.
    Essai 2 : la correction d'identité DISPARAÎT du prompt (`corrections` est recalculée à chaque essai depuis le
    seul dernier verdict) alors que les mégapixels renforcés, eux, restent : l'identité, tout juste réparée, peut
    se redégrader. Les deux dérives sont dites au rendu suivant."""
    tout_vrai = {"vue_lisible": True, "corps_entier": True, "action_executee": True,
                 "objets_de_l_action_visibles": True}
    moteurs["reponses_pose"].extend([
        dict(tout_vrai),
        {**tout_vrai, "action_executee": False},   # essai 1 : pose non exécutée
    ])
    verdicts = [_verdict("refuse", ["identite"]), _verdict("accepte"), _verdict("accepte")]
    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True, pose=pose,
        verifier_identite=lambda image: verdicts.pop(0), essais_identite=3)
    assert res["ok"] is True and len(moteurs["flux"]) == 3
    troisieme = moteurs["flux"][2]
    assert troisieme["reference_megapixels"] == av3d.MEGAPIXELS_ANCRES_RENFORCEES
    assert "the character must clearly perform" in troisieme["prompt"]
    assert av3d.CORRECTIONS_PAR_AXE["identite"] in troisieme["prompt"], (
        "la correction qui venait de réparer l'identité a disparu du troisième rendu")


# ── 3. Pose de repos : une formule de bipède écrite pour tout plan du corps ──────────────────────────────────
def test_pose_de_repos_ne_demande_pas_des_bras_a_un_sujet_sans_bras(tmp_path):
    """En repos (animation), `_phrase_pose` écrit toujours « both arms angled diagonally ... feet flat on the
    ground », puis ajoute les repères du pipeline qui, eux, sont valables pour tout plan du corps
    (« every limb, fin, wing or tail ... for a biped »). La consigne dit donc à FLUX de dessiner des bras et
    des pieds à un sujet sans membres, en contradiction avec sa propre clause « same body plan ». L'ancienne
    synthèse reprenait la description de l'analyse (nageoires) ; le texte en dur la remplace par un bipède."""
    pose = {"mode": "repos", "reperes_repos": REPERES_REPOS_PIPELINE, "action": "", "action_en": ""}
    positif, _ = av3d._construire_prompt_identite_par_image(ANATOMIE_SANS_MEMBRES, 2, pose)
    assert "feet flat on the ground" not in positif
    assert "both arms angled" not in positif


def test_controle_de_pose_de_repos_ne_refuse_pas_un_sujet_sans_bras(tmp_path, monkeypatch):
    """La question de pose de repos du modèle de vision exige « both arms lowered diagonally ... legs slightly
    apart » : un sujet sans bras est refusé à chaque essai (statut `refuse`, aucune référence). La question doit
    suivre le contrat de repos du pipeline (tout membre, nageoire, aile ou queue écarté du corps)."""
    import vlm_judge

    vus = []

    def faux_vlm(images, question, schema_hint="", model=None, timeout=120):
        vus.append(question)
        return {"vue_lisible": True, "corps_entier": True, "pose_de_repos": True}

    monkeypatch.setattr(vlm_judge, "ask_vlm", faux_vlm)
    monkeypatch.setattr(av3d, "decharger_ollama_vram", lambda *a, **k: 0)
    image = tmp_path / "c.png"
    arr = np.zeros((256, 256, 4), dtype=np.uint8)
    arr[40:220, 90:166] = (30, 30, 30, 255)
    Image.fromarray(arr, "RGBA").save(image)
    pose = {"mode": "repos", "reperes_repos": REPERES_REPOS_PIPELINE, "action": "", "action_en": ""}
    av3d.verifier_pose_demandee(image, pose, work_dir=tmp_path / "w")
    question_repos = next(q for q in vus if "pose_de_repos" in q)
    assert "both arms" not in question_repos


# ── 4. Négation dorsale : la borne de longueur retirée laisse passer une affirmation ────────────────────────
@pytest.mark.parametrize("reponse", [
    "No dorsal fin on the back itself. A row of bony plates runs along the spine.",
    "none of the usual spikes; instead one long central ridge from nape to tail",
    "Sans nageoire dorsale ; une crête épaisse court le long de l'épine du dos",
])
def test_une_reponse_negative_suivie_d_une_affirmation_reste_un_appendice(reponse):
    """Loi du writer : « une réponse qui commence par une négation vaut absence sauf si une conjonction de
    contraste suit ». Une affirmation introduite par un point, un point-virgule, « instead » ou « une » ne porte
    aucune des conjonctions listées : l'appendice réel est ignoré, la vue de dos le refuse (même défaut inverse
    que celui corrigé). L'ancienne borne de longueur (40) les classait « saillant »."""
    assert av3d._has_salient_dorsal_appendage(reponse) is True


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
# Seconde relecture (21/11/2026, après les correctifs de la première série ci-dessus)
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
TOUT_VRAI_ACTION = {"vue_lisible": True, "corps_entier": True, "action_executee": True,
                    "objets_de_l_action_visibles": True}


# ── 5. Les corrections du DERNIER refus sont tronquées par le plafond, contre la docstring ───────────────────
def test_le_plafond_ne_retire_jamais_les_plaintes_du_dernier_refus():
    """`_cumuler_corrections` promet : « celles dont le juge vient de se plaindre ne sont jamais retirées ».
    Or `[:plafond]` s'applique à la liste `nouvelles + précédentes` : dès qu'un seul refus porte plus de
    `PLAFOND_CORRECTIONS` plaintes, les dernières plaintes du JUGE sont coupées (et le commentaire du plafond
    affirme que « 7 axes + 4 questions de pose ne s'accumulent jamais tous » : un seul rendu le peut)."""
    nouvelles = [f"plainte_{k}" for k in range(av3d.PLAFOND_CORRECTIONS + 2)]
    cumul = av3d._cumuler_corrections(["ancienne"], nouvelles)
    manquantes = [n for n in nouvelles if n not in cumul]
    assert not manquantes, f"plaintes du dernier refus retirées : {manquantes}"


def test_un_refus_d_identite_et_de_pose_n_ecarte_pas_la_correction_de_pose(tmp_path, moteurs):
    """Trois axes d'identité refusés + les quatre questions de pose refusées : 7 corrections pour un plafond de
    6. Les corrections d'identité passent d'abord, c'est donc la correction de l'OBJET de l'action (le glaive,
    la moitié de la demande) qui saute du rendu suivant."""
    moteurs["reponses_pose"].append({k: False for k in TOUT_VRAI_ACTION})
    verdicts = [_verdict("refuse", ["identite", "plan_du_corps", "vetement"]), _verdict("accepte")]
    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True, pose=pose,
        verifier_identite=lambda image: verdicts.pop(0), essais_identite=2)
    assert res["ok"] is True and len(moteurs["flux"]) == 2
    second = moteurs["flux"][1]["prompt"]
    assert "every object this action involves fully visible and held as the action requires" in second


# ── 6. Négation dorsale : la virgule et « and » ne séparent pas, la régression « > 40 caractères » revient ──
@pytest.mark.parametrize("reponse", [
    "No dorsal fin, a row of three spikes along the spine",
    "no fin and a row of plates along the spine",
    "none, only a long ridge down the middle",
    "no fin on the back, three spikes on the nape",
    "Sans nageoire dorsale, une crête épaisse court le long de l'épine",
])
def test_negation_suivie_d_une_chose_posee_apres_virgule_ou_et_reste_un_appendice(reponse):
    """`_RX_SEPARATEUR_PROPOSITION` ne contient ni la virgule ni « and/et » : la phrase reste UNE proposition,
    `propositions[1:]` est vide et la réponse vaut « absence ». L'ancien code (borne 40) classait « No dorsal fin,
    a row of three spikes along the spine » (52 caractères) saillant : le correctif RÉINTRODUIT le défaut inverse
    de celui qu'il corrige, avec la ponctuation la plus courante d'une réponse de modèle de vision."""
    assert av3d._has_salient_dorsal_appendage(reponse) is True


@pytest.mark.parametrize("reponse", [
    "Not applicable (smooth back)",
    "Not present on this subject",
    "Absent",
])
def test_reponse_d_absence_sans_les_mots_none_no_est_une_absence(reponse):
    """La loi annonce « une réponse qui commence par une négation vaut absence » ; la classe fermée
    `_RX_REPONSE_NEGATIVE` ne connaît ni « not », ni « absent » : ces réponses déclenchent la vue de dos
    « appendice absent » que le correctif devait supprimer."""
    assert av3d._has_salient_dorsal_appendage(reponse) is False


# ── 7. Vues dérivées : miroir 90° ↔ 270° appliqué à une pose d'action asymétrique ───────────────────────────
@pytest.fixture
def banc_multivues(tmp_path, monkeypatch, moteurs):
    """Faux MV-Adapter (v2/v3/v4 écrites), faux contrôle des vues, faux FLUX : seule la logique de
    `generer_multivues_anatomiques_3d` tourne."""
    import types

    capture = {"mv": [], "synth_vue": []}
    module = types.ModuleType("mvadapter_multiview")

    def generate(front_png, out_dir, stem, text="", pose_desc="", **kwargs):
        capture["mv"].append({"text": text, "pose_desc": pose_desc, **kwargs})
        for k, couleur in ((2, (200, 60, 60)), (3, (60, 200, 60)), (4, (60, 60, 200))):
            arr = np.zeros((1024, 1024, 4), dtype=np.uint8)
            arr[150:900, 380:560] = (*couleur, 255)
            arr[150:300, 560:700] = (*couleur, 255)   # un bras / un objet d'un seul côté
            Image.fromarray(arr, "RGBA").save(Path(out_dir) / f"{stem}_v{k}.png")
        return {"ok": True}

    module.generate = generate
    monkeypatch.setitem(sys.modules, "mvadapter_multiview", module)
    monkeypatch.setattr(av3d, "attendre_vram_libre", lambda *a, **k: 0)

    ok = {"ok": True, "est_vue_profil": True, "volume_torse_museau_epais": True, "meme_personnage_et_pose": True,
          "silhouette_coherente_sans_artefact": True, "est_vue_dos_180": True,
          "pas_de_visage_ou_yeux_dans_le_dos": True, "appendice_dorsal_conforme": True, "raisons": []}
    ko = {**ok, "ok": False, "est_vue_profil": False, "raisons": ["pas_vue_profil_90"]}

    def verifier_vue(view, face, ancres, role, anatomie, *, work_dir, pose=None):
        return dict(ko if role == "profil_90" else ok)

    monkeypatch.setattr(av3d, "_verifier_vue_derivee_vlm", verifier_vue)

    def synth_vue(*args, **kwargs):
        capture["synth_vue"].append(args[5] if len(args) > 5 else kwargs.get("role"))
        return None, {"ok": False, "raisons": ["faux"]}

    monkeypatch.setattr(av3d, "_synthetiser_vue_flux_orthographique", synth_vue)
    face = tmp_path / "face.png"
    arr = np.zeros((1024, 1024, 4), dtype=np.uint8)
    arr[150:900, 380:560] = (30, 30, 30, 255)
    Image.fromarray(arr, "RGBA").save(face)
    capture["face"] = face
    capture["ancres"] = moteurs["ancres"]
    return capture


def _multivues(banc, tmp_path, pose, anatomie=None):
    return av3d.generer_multivues_anatomiques_3d(
        banc["face"], banc["ancres"], anatomie or {"est_cartoon_2d_plat": True, "a_appendice_dorsal_saillant": False},
        tmp_path / "mv", "s0", pose=pose, identite_par_image=True)


def test_le_miroir_des_profils_reste_permis_pour_une_pose_symetrique(tmp_path, banc_multivues):
    """Témoin : en pose de repos (symétrique), copier le profil 270° en miroir est légitime."""
    res = _multivues(banc_multivues, tmp_path, {"mode": "repos", "reperes_repos": "at rest", "action": "",
                                                "action_en": ""})
    assert res["enrichissements"]["profil_90"].get("source") == "symetrie_miroir_profil_270"


def test_une_pose_d_action_asymetrique_n_est_pas_reflechie_en_miroir(tmp_path, banc_multivues):
    """Le correctif fait entrer une pose d'ACTION (glaive brandi d'un seul côté) dans les vues dérivées mais
    garde `symetrique = anatomie.get('symetrie_bilaterale', True)` : le profil 90° est fabriqué par miroir du
    270°, c'est-à-dire un personnage qui tient le glaive de l'AUTRE main. Les 6 vues envoyées à TRELLIS se
    contredisent. Le miroir ne vaut que pour une pose symétrique."""
    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    assert pose["mode"] == "action"
    res = _multivues(banc_multivues, tmp_path, pose)
    source = (res["enrichissements"].get("profil_90") or {}).get("source")
    assert source != "symetrie_miroir_profil_270", "profil 90° = miroir du 270° pour une action tenue d'un côté"


# ── 8. Texte envoyé à MV-Adapter : le médium des ancres écrit contre le style demandé ───────────────────────
def test_le_texte_mvadapter_n_ecrit_pas_le_medium_des_ancres(tmp_path, banc_multivues):
    """En identité par l'image, le médium se lit sur la vue de face (dessinée dans le style DEMANDÉ et jugée).
    La correction des vues FLUX l'a compris (« rendering medium and shading of reference image 1 ») mais le
    texte MV-Adapter garde `clay_hint` (« smooth matte painted clay-toon maquette ») dès que l'analyse des
    ancres dit « dessin 2D » (valeur par défaut VRAIE quand la clé est absente) : un contrat `photo` reçoit un
    texte « clay-toon »."""
    _multivues(banc_multivues, tmp_path, ri.pose_de_reference(SUJET_ACTION, animation=False),
               anatomie={"est_cartoon_2d_plat": True})
    texte = banc_multivues["mv"][0]["text"]
    assert "clay-toon" not in texte and "maquette" not in texte, texte


# ── 9. Une action DEMANDÉE mais écartée ne doit pas sortir en succès muet ───────────────────────────────────
def test_action_ecartee_est_portee_par_le_verdict_que_le_pipeline_ecrit(tmp_path, moteurs):
    """« lance son chapeau » : `pose_de_reference` écarte toute la clause (chose portée), dessine une pose
    neutre, et `synthetiser_face_3d_canonique` rend `ok: True, statut: accepte`. L'écart n'est que dans une
    liste `avertissements` que ni le `verdict` ni l'instruction d'intégration (« n'accepter que ok ») ne lisent :
    la livraison statique ne contient pas l'action demandée et le journal d'identité écrit « accepte »."""
    sujet = {**SUJET_ACTION, "mouvement": "lance son chapeau en l'air", "mouvement_en": "throws his hat"}
    pose = ri.pose_de_reference(sujet, animation=False)
    assert pose.get("action_ecartee")
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True, pose=pose,
        verifier_identite=lambda i: _verdict("accepte"))
    dit_dans_le_verdict = bool((res.get("verdict") or {}).get("action_ecartee"))
    assert res["ok"] is False or dit_dans_le_verdict, (
        "action demandée non dessinée : ok=True et un verdict qui ne le dit pas")


# ── 10. La preuve en ligne de commande compte « auto » comme statique, le pipeline non ──────────────────────
def test_expliquer_consigne_run_suit_la_regle_animer_du_pipeline(tmp_path):
    """`aurora_3d_pipeline._reference_par_identite` : `animer = animation == 'on' or (animation == 'auto' and un
    sujet porte un mouvement)`. `expliquer_consigne_run` teste `animation == 'on'` seulement : sur un run
    « auto » avec mouvement, la preuve écrite affirme une pose d'ACTION là où le pipeline pose le repos du rig."""
    import json

    run = tmp_path / "run"
    (run / "journal").mkdir(parents=True)
    (run / "journal" / "identite_verdicts.json").write_text(json.dumps([
        {"sujets": {"0": {"anatomie": ANATOMIE_BANC, "face_verdict": {}}}, "verdict": "accepte"}]), encoding="utf-8")
    (run / "journal" / "audit.json").write_text(json.dumps([
        {"stage": "lecture_demande", "animation": "auto", "sujet": "Asterix", "mouvement": "brandit son glaive"}]),
        encoding="utf-8")
    sortie = av3d.expliquer_consigne_run(run)
    assert sortie["pose"]["mode"] == "repos"


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
# Troisième relecture (21/11/2026, après les correctifs des deux séries précédentes)
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
MODIFICATION = {"texte": "avec la peau verte", "texte_en": "with green skin"}


# ── 11. Une modification d'apparence demandée est ignorée, puis combattue par la correction ────────────────
def _verificateur_avec_modification(moteurs, verdicts):
    sujet = {**SUJET_ACTION, "modifications": dict(MODIFICATION)}
    contrat = _contrat(sujet)
    dossier = _dossier(moteurs["ancres"][:1])
    return sujet, ri.verificateur_identite(contrat, dossier, 0, juger=lambda *a, **k: verdicts.pop(0))


def test_une_modification_demandee_est_ecrite_dans_la_consigne_d_identite_par_image(tmp_path, moteurs):
    """Le juge d'identité EXISTANT exige la modification (`juge_identite._question` : « MODIFICATION DEMANDÉE ...
    DOIT être présente sur le CANDIDAT », et `vetement_ajoute` est vrai si elle est omise) et
    `prompt_reference_identite` l'écrit (« applying the requested appearance modification »). La consigne
    d'identité par l'image, elle, dit « nothing removed and nothing added; only the rendering medium changes »
    et n'a aucun paramètre pour la modification : le contrat porte « peau verte », le dessin n'en saura rien et
    sera refusé par le juge à chaque essai. Le verificateur expose pourtant `sous_contrat` avec la modification."""
    verdicts = [_verdict("accepte")]
    sujet, verificateur = _verificateur_avec_modification(moteurs, verdicts)
    assert verificateur.sous_contrat["sujets"][0]["modifications"] == MODIFICATION
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True,
        pose=ri.pose_de_reference(sujet, animation=False), verifier_identite=verificateur, essais_identite=1)
    positif = moteurs["flux"][0]["prompt"]
    assert "green skin" in positif or res["ok"] is False and not moteurs["flux"][1:], (
        "la modification d'apparence demandée n'est pas dans la consigne : « nothing added » la contredit")


def test_la_correction_de_vetement_ne_combat_pas_la_modification_demandee(tmp_path, moteurs):
    """`CORRECTIONS_PAR_AXE['vetement']` = « nothing that the reference images do not show » : refusée sur l'axe
    « vetement » parce que la modification MANQUE (la question du juge couvre l'omission), la correction renvoyée
    à FLUX interdit précisément ce que la demande veut."""
    verdicts = [_verdict("refuse", ["vetement"]), _verdict("accepte")]
    sujet, verificateur = _verificateur_avec_modification(moteurs, verdicts)
    av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True,
        pose=ri.pose_de_reference(sujet, animation=False), verifier_identite=verificateur, essais_identite=2)
    second = moteurs["flux"][1]["prompt"]
    assert av3d.CORRECTIONS_PAR_AXE["vetement"] not in second or "green skin" in second, (
        "après un refus « vetement » sur un sujet à modification demandée, la consigne interdit tout ajout")


# ── 12. Noms propres : le filtre reçu par le constructeur n'est pas appliqué à la pose ──────────────────────
def test_un_nom_propre_de_la_pose_n_atteint_pas_la_consigne_d_identite_par_image():
    """Le constructeur reçoit `noms` (les noms de TOUS les sujets du contrat, posés par
    `verificateur_identite.noms`) mais ne les applique qu'au style (`rendu_demande`). Un contrat à deux sujets
    dont l'action nomme l'autre (« frappe Obelix ») : `pose_de_reference` appelé sans `noms` (comme le propose
    le compte rendu, `pose_de_reference(_suj_m, animation=animer)`) garde « Obelix », et le nom part dans
    la consigne FLUX alors que `prompt_reference_identite` retire les noms de tous les sujets."""
    sujet = {**SUJET_ACTION, "mouvement": "frappe Obelix", "mouvement_en": "a person hits Obelix"}
    pose = ri.pose_de_reference(sujet, animation=False)
    positif, _ = av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, pose, noms=["Asterix", "Obelix"])
    assert "obelix" not in positif.lower()


# ── 13. Le cadre original est effacé par le détourage avant le contrôle « corps entier » ─────────────────────
def test_un_rendu_coupe_par_le_cadre_n_est_pas_accepte_parce_que_le_detourage_le_recadre(tmp_path, moteurs,
                                                                                         monkeypatch):
    """`detourer_et_centrer_rgba` recadre sur la boîte du sujet et ajoute 8 % de marge : le contrôle « corps
    entier » (un seul vote de vision) et le juge (`_verifier_non_troncature_entier`, qui ne détecte qu'une
    coupe à plat large) travaillent sur une image où rien ne touche plus le bord. Un glaive brandi qui sort par
    le haut du rendu brut (la moitié de la demande : « objets de l'action tenus et entièrement visibles »)
    passe donc. Une mesure déterministe sur le rendu BRUT (premier plan en contact avec le bord) manque."""
    import flux_reference_synth

    def flux_coupe(prompt, run_id, *, output_dir, **kwargs):
        moteurs["flux"].append({"prompt": prompt, "run_id": run_id, **kwargs})
        arr = np.full((1024, 896, 3), 255, dtype=np.uint8)
        arr[150:900, 300:600] = (30, 40, 200)       # le corps, entier
        arr[0:150, 440:460] = (120, 120, 120)       # la lame : sort par le haut du cadre
        out = Path(output_dir) / f"{run_id}_reference.png"
        Image.fromarray(arr, "RGB").save(out)
        return {"ok": True, "reference_path": str(out)}

    monkeypatch.setattr(flux_reference_synth, "synth", flux_coupe)
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True,
        pose=ri.pose_de_reference(SUJET_ACTION, animation=False),
        verifier_identite=lambda i: _verdict("accepte"), essais_identite=2)
    assert res["ok"] is False, "le rendu brut touche le bord haut du cadre (lame coupée) et passe pour accepté"


# ── 14. Un style passé vide efface le style que porte le juge ──────────────────────────────────────────────
def test_un_style_vide_laisse_le_style_du_juge(tmp_path, moteurs):
    """Docstring : `style` « à défaut, celui que porte le juge ». `style={}` (ce que rend `contrat.get('style')
    or {}`) n'est pas un style : il écrase pourtant celui du contrat que le juge appliquera à l'axe « style »."""
    style = {"cible": "photo", "texte": "photorealistic rendering"}
    contrat = _contrat(SUJET_ACTION, style)
    verificateur = ri.verificateur_identite(contrat, _dossier(moteurs["ancres"][:1]), 0,
                                            juger=lambda *a, **k: _verdict("accepte"))
    av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True,
        pose=ri.pose_de_reference(SUJET_ACTION, animation=False), verifier_identite=verificateur, style={})
    assert "photorealistic" in moteurs["flux"][0]["prompt"].lower()


# ── 15. La consigne affirme que seul le médium change, puis demande une autre pose ──────────────────────────
@pytest.mark.parametrize("pose", [
    ri.pose_de_reference(SUJET_ACTION, animation=False),
    {"mode": "repos", "reperes_repos": REPERES_REPOS_PIPELINE, "action": "", "action_en": ""},
], ids=["action", "repos"])
def test_la_consigne_ne_dit_pas_que_seul_le_medium_change_quand_la_pose_change(pose):
    """Les ancres du banc montrent le personnage bras le long du corps : la pose du contrat (action ou repos
    de rig) DOIT différer. « same ... silhouette ... only the rendering medium changes » dit le contraire dans
    la même consigne, et c'est la phrase que FLUX peut suivre en recopiant la pose de l'ancre (le défaut de
    départ : debout, bras baissés, sans glaive)."""
    positif, _ = av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, pose)
    assert "only the rendering medium changes" not in positif


# ── 16. Négation dorsale : la loi « déterminant indéfini » se trompe dans les deux sens ─────────────────────
@pytest.mark.parametrize("reponse", [
    "None, the back is smooth with a flat profile",
    "none; the character has a smooth back and a rounded silhouette",
    "No dorsal fin, a smooth rounded back",
    "Aucun appendice, le dos est lisse avec une surface uniforme",
    "There is no dorsal fin",
    "The back is smooth, no fin",
])
def test_une_glose_de_l_absence_avec_un_indefini_reste_une_absence(reponse):
    """Même défaut que celui du banc (la vue de dos refusée « appendice absent »), avec les tournures les plus
    courantes d'un modèle de vision : « with a flat profile », « has a smooth back », « , a smooth rounded
    back ». La loi lit tout « a » / « une » hors attribut (`is a`, `like a`) comme une chose posée ; « with a »,
    « has a » et l'apposition ne sont pas des attributs de la liste fermée. Une réponse qui ne COMMENCE pas par
    la négation (« There is no… », « The back is smooth, no fin ») n'est pas reconnue du tout."""
    assert av3d._has_salient_dorsal_appendage(reponse) is False


@pytest.mark.parametrize("reponse", [
    "No dorsal fin on the back itself. Bony plates run along the spine.",
    "No dorsal fin but spikes run along the spine",
    "No fin; instead there are long spikes along the spine",
    "Sans nageoire dorsale ; des piquants courent le long de l'épine",
])
def test_une_negation_suivie_de_pluriels_nus_ou_de_des_reste_un_appendice(reponse):
    """Les affirmations les plus fréquentes sont des PLURIELS sans déterminant (« plates », « spikes ») ou
    « des » (absent de la liste fermée : `un|une|deux|…|plusieurs|quelques`). Sur ces réponses, l'ancienne borne
    de longueur (40) rendait « saillant » (ce sont des phrases de plus de 40 caractères) : le correctif les
    classe absence, la vue de dos est alors générée sans l'appendice réel."""
    assert av3d._has_salient_dorsal_appendage(reponse) is True


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
# Quatrième relecture (21/11/2026, après les correctifs des trois séries précédentes)
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
def _verificateur_du_vrai_juge(tmp_path, moteurs, questions: list, sujet: dict | None = None):
    """Le vrai `juge_identite.juger_reference` derrière `verificateur_identite`, avec un faux vote (qui note les
    questions posées) : seul le texte que le juge poserait au modèle de vision est observé. Le cliquet est écrit
    dans `tmp_path` (jamais celui du dépôt)."""
    contrat = _contrat(sujet or SUJET_ACTION)
    dossier = _dossier(moteurs["ancres"][:1])

    def voter(images, question):
        questions.append(question)
        return {"meme_personnage": True, "plan_du_corps_conforme": True, "vetement_ajoute": False,
                "nature_conforme": True}

    return ri.verificateur_identite(contrat, dossier, 0, decouper=lambda *a: [],
                                    embarquer=lambda c: np.ones((len(c), 4)), voter=voter,
                                    chemin_cliquet=str(tmp_path / "cliquet_contre.json"))


# ── 14. L'objet de l'action est un « accessoire qu'AUCUNE ancre ne montre » pour le juge d'identité ────────
def test_le_juge_d_identite_sait_que_l_objet_de_l_action_n_est_pas_un_accessoire_parasite(tmp_path, moteurs):
    """Le correctif exige un glaive TENU (`CLAUSE_OBJETS_DE_L_ACTION`, question « objets_de_l_action_visibles »)
    et juge ensuite le dessin avec le juge d'identité existant. Or la question de ce juge sur l'axe `vetement`
    est « le CANDIDAT porte-t-il un vêtement ou un accessoire qu'AUCUNE ancre ne montre ? » et elle ne lit ni
    `mouvement` ni `mouvement_en` (`juge_identite._sujets` ne les recopie pas) : les ancres d'un personnage
    sans glaive ne montrent jamais le glaive. Le dessin correct (l'action demandée) est donc un candidat à
    refuser sur l'axe `vetement` ; seule `modifications` est exemptée. Mesure : la question réellement posée
    par le vrai juge, pour le sous-contrat que construit `verificateur_identite`, ne mentionne ni l'action ni
    son objet."""
    questions: list[str] = []
    verificateur = _verificateur_du_vrai_juge(tmp_path, moteurs, questions)
    candidat = _ancre(tmp_path / "candidat.png")
    verdict = verificateur(candidat)
    assert verdict["verdict"] == "accepte" and questions, verdict
    q = questions[0].lower()
    assert any(mot in q for mot in ("glaive", "sword", "brandit", "brandish")), (
        "la question « accessoire qu'aucune ancre ne montre » ignore l'action demandée : le glaive tenu est "
        "refusé comme ajout parasite")


def test_la_correction_de_vetement_ne_retire_pas_l_objet_de_l_action(tmp_path, moteurs):
    """Conséquence du défaut précédent : un refus `vetement` sur le dessin au glaive renvoie à FLUX
    « nothing that the reference images do not show » (`CORRECTIONS_PAR_AXE['vetement']`), formule qui lui
    ordonne de retirer le glaive que la même consigne exige tenu (`CLAUSE_OBJETS_DE_L_ACTION`). La boucle se
    contredit : consigne « tenu et entièrement visible » + correction « rien que les ancres ne montrent »."""
    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    verdicts = [_verdict("refuse", ["vetement"]), _verdict("accepte")]
    av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True, pose=pose,
        verifier_identite=lambda i: verdicts.pop(0), essais_identite=2)
    second = moteurs["flux"][1]["prompt"]
    corrections = second.split("CRITICAL CORRECTIONS:", 1)[1]
    assert av3d.CORRECTIONS_PAR_AXE["vetement"] not in corrections or "sword" in corrections.lower(), (
        "après un refus « vetement » sur une action à objet tenu, la correction interdit ce que la consigne exige")


# ── 15. Négation placée APRÈS le nom : la loi dorsale ne lit que les négations qui précèdent ─────────────
@pytest.mark.parametrize("reponse", [
    "dorsal fin absent",
    "The tail is absent and there is no fin",
    "No fins; tail not visible",
    "fin is missing",
    "a dorsal fin is not present",
    "Neither fin nor spikes",
    "neither a fin nor a crest",
])
def test_une_negation_apres_le_nom_vaut_absence(reponse):
    """`_affirme_un_appendice` ne cherche une négation que dans ce qui PRÉCÈDE le nom (`proposition[:m.start()]`)
    et `_RX_NEGATION` ne connaît ni « neither » ni « nor ». « dorsal fin absent », « fin is missing », « tail
    not visible » (négation après le nom) et « Neither fin nor spikes » valent donc « saillant ». Ce sont les
    tournures les plus naturelles d'un modèle de vision qui répond à « quels appendices ? » sur un dos lisse."""
    assert av3d._has_salient_dorsal_appendage(reponse) is False


@pytest.mark.parametrize("reponse", [
    "No dorsal fin, but a row of osteoderms along the back",
    "none, except a bony keel running down the back",
    "no fin, but bristles along the spine",
])
def test_un_appendice_hors_de_la_liste_fermee_reste_un_appendice(reponse):
    """La loi dit « une chose est posée quand une proposition AFFIRME un nom de cette classe » : la classe est
    une liste fermée de ~40 mots. Dès qu'une réponse contient une négation, un appendice dont le nom n'est pas
    dans la liste (ostéodermes, quille, soies) est lu « absent » : la vue de dos est générée lisse. Sans
    négation, la même réponse vaut « saillant » (`_has_salient_dorsal_appendage` rend True par défaut) : le
    verdict dépend de la présence d'un « no » ailleurs dans la phrase, pas de ce que porte le dos."""
    assert av3d._has_salient_dorsal_appendage(reponse) is True


def test_le_texte_mvadapter_respecte_le_booleen_dorsal_de_la_vision(tmp_path, banc_multivues):
    """L'analyse enregistre `a_appendice_dorsal_saillant` = booléen de la vision, qui « prime » sur le texte
    (docstring de la loi dorsale). `generer_multivues_anatomiques_3d` relit pourtant le TEXTE seul pour écrire
    « back has … » dans la consigne MV-Adapter : une réponse « dorsal fin absent » avec booléen faux écrit
    « back has dorsal fin absent », c'est-à-dire l'appendice que la vision vient de nier."""
    anat = {"est_cartoon_2d_plat": True, "a_appendice_dorsal_saillant": False,
            "exact_nombre_forme_appendices_dorsaux_en": "dorsal fin absent",
            "appendices_medians_dos_en": "dorsal fin absent"}
    _multivues(banc_multivues, tmp_path, ri.pose_de_reference(SUJET_ACTION, animation=False), anatomie=anat)
    texte = banc_multivues["mv"][0]["text"]
    assert "back has" not in texte, texte


# ── 16. La question de profil exige un museau conique à tout personnage ──────────────────────────────────
def test_le_controle_du_profil_n_exige_pas_un_museau_a_un_visage_plat(tmp_path, moteurs, monkeypatch):
    """Les vues dérivées du chemin « identité par l'image » (nouveau) passent par `_verifier_vue_derivee_vlm`,
    dont la question 2 est « thick rounded 3D depth in torso AND protruding conical muzzle/snout (NOT flat
    like cardboard) », posée sans condition. Pour un personnage `profil_facial_type = visage_plat` (humain,
    grand nez, aucun museau : le sujet du banc), un profil FIDÈLE est refusé `profil_trop_plat` à chaque essai.
    Le texte de la question ne dépend d'aucun relevé de l'anatomie."""
    import vlm_judge
    vues = tmp_path / "vues"
    vues.mkdir()
    arr = np.zeros((256, 256, 4), dtype=np.uint8)
    arr[40:220, 90:166] = (30, 30, 30, 255)
    for nom in ("profil.png", "face.png"):
        Image.fromarray(arr, "RGBA").save(vues / nom)
    questions: list[str] = []

    def faux_vlm(images, question, schema_hint="", model=None, timeout=120):
        questions.append(question)
        return {}

    monkeypatch.setattr(vlm_judge, "ask_vlm", faux_vlm)
    av3d._verifier_vue_derivee_vlm(
        vues / "profil.png", vues / "face.png", moteurs["ancres"], "profil_90",
        {**ANATOMIE_BANC, "profil_facial_type": "visage_plat"}, work_dir=vues / "_w",
        pose=ri.pose_de_reference(SUJET_ACTION, animation=False))
    assert questions and "conical muzzle" not in questions[0], (
        "profil d'un visage plat jugé contre « protruding conical muzzle/snout »")


# ── 17. Cadrage « buste » du contrat : la loi dessine et exige un corps entier ───────────────────────────
def test_un_cadrage_buste_du_contrat_n_est_pas_force_en_corps_entier(tmp_path, moteurs):
    """Le contrat porte `cadrage` ∈ {entier, buste} (lu par `juge_identite._sujets`, qui ne vérifie la
    non-troncature QUE pour « entier »). La consigne d'identité par l'image écrit toujours « single centered
    whole character … from its highest point to its lowest point » et `verifier_pose_demandee` pose toujours
    « corps_entier » : une demande cadrée en buste (portrait) est dessinée en pied, puis refusée par le
    contrôle de pose si le modèle respecte le buste, trois rendus FLUX perdus avant le repli. Le constructeur
    et le contrôle ne reçoivent pas le cadrage, que porte pourtant `verificateur.sous_contrat`."""
    sujet = {**SUJET_ACTION, "mouvement": "", "mouvement_en": "", "cadrage": "buste"}
    questions: list[str] = []
    verificateur = _verificateur_du_vrai_juge(tmp_path, moteurs, questions, sujet)
    assert verificateur.sous_contrat["sujets"][0]["cadrage"] == "buste"
    av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True,
        pose=ri.pose_de_reference(sujet, animation=False), verifier_identite=verificateur, essais_identite=1)
    positif = moteurs["flux"][0]["prompt"].lower()
    question_pose = moteurs["pose"][0]["question"] if moteurs["pose"] else ""
    assert "highest point to its lowest" not in positif and "corps_entier" not in question_pose, (
        "cadrage « buste » demandé : la consigne exige le personnage entier et le contrôle de pose le vérifie")


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
# Cinquième relecture (22/11/2026, après les correctifs des quatre séries précédentes)
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
import re  # noqa: E402


def _pose_repos_du_pipeline(sujet: dict) -> dict:
    """Le contrat de repos tel que l'orchestrateur le donnera : repères `REST_POSE_CUES` du pipeline."""
    pose = ri.pose_de_reference(sujet, animation=True)
    pose["reperes_repos"] = REPERES_REPOS_PIPELINE
    return pose


# ── 18. Repères de repos du pipeline contre le cadrage « buste » et contre la vue trois-quarts ──────────────
def test_les_reperes_de_repos_du_pipeline_ne_contredisent_pas_un_cadrage_buste():
    """La consigne d'instruction donnée à l'orchestrateur est de passer `REST_POSE_CUES` en `reperes_repos`.
    Ces repères (lus dans `aurora_3d_pipeline`) contiennent « full body entirely visible from head to feet »,
    « front view » et « isolated on clean neutral background ». `_phrase_pose` les recopie tels quels : avec un
    contrat `cadrage = buste` et une animation, la MÊME consigne écrit « bust portrait … head and shoulders » et
    « full body entirely visible from head to feet » ; avec ou sans buste elle écrit « front view » à côté de
    « gentle ~22-degree front three-quarter view ». Le docstring de `POSE_REPOS_GENERIQUE_EN` promet une pose
    « sans le cadrage ni la vue qu'écrit déjà la consigne » ; cette promesse tombe dès que l'appelant passe ses
    repères, ce que le pipeline fera."""
    sujet = {**SUJET_ACTION, "cadrage": "buste"}
    positif, _ = av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, _pose_repos_du_pipeline(sujet))
    bas = positif.lower()
    assert "bust portrait" in bas
    assert "head to feet" not in bas and "full body entirely visible" not in bas, (
        "buste demandé ET « full body entirely visible from head to feet » dans la même consigne")


def test_les_reperes_de_repos_du_pipeline_ne_contredisent_pas_la_vue_trois_quarts():
    positif, _ = av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, _pose_repos_du_pipeline(SUJET_ACTION))
    sans_trois_quarts = re.sub(r"front three-quarter view", "", positif.lower())
    assert "three-quarter" in positif.lower()
    assert "front view" not in sans_trois_quarts, (
        "la consigne demande une vue trois-quarts ET « front view » (repères de repos recopiés tels quels)")


def test_la_correction_de_repos_ne_demande_pas_le_corps_entier_a_un_buste(tmp_path, moteurs):
    """Même cause, côté boucle : un refus `pose_de_repos` renvoie à FLUX les repères du pipeline comme
    correction. Pour un buste, cette correction exige « full body entirely visible from head to feet »."""
    sujet = {**SUJET_ACTION, "cadrage": "buste"}
    moteurs["reponses_pose"] = [{"vue_lisible": True, "buste_entier": True, "pose_de_repos": False}]
    av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True,
        pose=_pose_repos_du_pipeline(sujet), verifier_identite=lambda i: _verdict("accepte"), essais_identite=2)
    assert len(moteurs["flux"]) == 2
    corrections = moteurs["flux"][1]["prompt"].split("CRITICAL CORRECTIONS:", 1)[1].lower()
    assert "head to feet" not in corrections and "full body" not in corrections


# ── 19. Contrôle de pose de repos d'un buste : il exige des membres hors du cadre ────────────────────────────
def test_le_controle_de_repos_d_un_buste_n_exige_pas_des_membres_ecartes_du_corps(tmp_path, moteurs):
    """Un buste montre la tête et les épaules. `verifier_pose_demandee` pose en repos « every limb, fin, wing or
    tail held slightly away from the body, nothing touching or crossing » : jamais visible sur un buste. Le
    modèle de vision répond false, l'essai est refusé pour une pose qu'aucun buste ne peut montrer, et trois
    rendus FLUX sont perdus. La question de cadrage a été adaptée au buste, pas celle de la pose."""
    sujet = {**SUJET_ACTION, "cadrage": "buste"}
    pose = ri.pose_de_reference(sujet, animation=True)
    img = Path(moteurs["ancres"][0])
    av3d.verifier_pose_demandee(img, pose, work_dir=tmp_path / "w")
    question = moteurs["pose"][0]["question"].lower()
    assert "buste_entier" in question
    assert "held slightly away from the body" not in question, (
        "buste : le contrôle de pose de repos exige des membres écartés du corps, invisibles par définition")


# ── 20. Négatif par défaut de FLUX contre le buste ───────────────────────────────────────────────────────
def test_le_negatif_d_un_buste_ne_nie_pas_le_cadrage_demande():
    """`flux_reference_synth.NEGATIF_PAR_DEFAUT` nie « partial view, close-up, truncated body, cut off ». La
    consigne d'un buste demande exactement une vue partielle serrée coupée sous la poitrine. Le constructeur
    ajoute « cropped head » mais garde les négations du cadrage contraire : le négatif et le positif se battent."""
    pose = ri.pose_de_reference({**SUJET_ACTION, "mouvement": "", "mouvement_en": "", "cadrage": "buste"},
                                animation=False)
    positif, negatif = av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, pose)
    assert "bust portrait" in positif
    nie = [m for m in ("close-up", "truncated body", "partial view", "cut off") if m in negatif]
    assert not nie, f"buste demandé, négatif qui nie : {nie}"


# ── 21. Une action sur un sujet sans membres ────────────────────────────────────────────────────────────────
def test_une_action_n_exige_pas_des_membres_a_un_sujet_qui_n_en_a_pas():
    """La même classe de défaut que la pose de repos (déjà corrigée) subsiste en pose d'ACTION : `_phrase_pose`
    écrit en dur « whole-body pose … limbs clearly readable and separated from the body ». Un dauphin qui
    « saute hors de l'eau » reçoit une consigne qui exige des membres séparés du corps, dans la même phrase que
    « exactly the body plan of the reference images »."""
    sujet = {"nom": "Flipper", "nomme": True, "nature": "dauphin", "nature_en": "dolphin",
             "clause": "Flipper qui saute", "mouvement": "saute hors de l'eau",
             "mouvement_en": "the dolphin leaps out of the water"}
    pose = ri.pose_de_reference(sujet, animation=False)
    assert pose["mode"] == "action"
    positif, _ = av3d._construire_prompt_identite_par_image(ANATOMIE_SANS_MEMBRES, 2, pose)
    morceaux = [m for m in re.split(r"[;]|, (?=[a-z])", positif) if "limb" in m]
    non_conditionnels = [m for m in morceaux if "it has" not in m and "reference image" not in m]
    assert not non_conditionnels, f"membres exigés sans condition à un sujet sans membres : {non_conditionnels}"


# ── 22. Vues dérivées : le négatif nie le médium demandé ─────────────────────────────────────────────────────
def test_les_vues_flux_derivees_ne_nient_pas_le_medium_demande(tmp_path, moteurs):
    """Le style demandé fixe le médium : la vue de face est dessinée en `photo` pour des ancres dessinées.
    `_synthetiser_vue_flux_orthographique` ne reçoit PAS le style ; en identité par l'image elle écrit au
    positif « rendering medium of reference image 1 » (correct) mais garde au négatif les marques du médium
    d'ORIGINE (« 2D flat cartoon, black ink outlines » toujours ; « realistic animal fur strands …
    photorealistic hair fibers » dès que `est_cartoon_2d_plat`) : le négatif interdit le médium que la face
    vérifiée porte. Le paramètre `style` (cible + texte, comme `synthetiser_face_3d_canonique`) n'existe pas."""
    face = moteurs["ancres"][0]
    av3d._synthetiser_vue_flux_orthographique(
        face, moteurs["ancres"], {"est_cartoon_2d_plat": True, "a_appendice_dorsal_saillant": False},
        tmp_path / "v", "s0", "dos_180", face_y_range=None, max_essais=1, pose=None, identite_par_image=True,
        style={"cible": "photo", "texte": "photorealistic"})
    negatif = moteurs["flux"][-1]["negative_prompt"].lower()
    assert "photorealistic" not in negatif


# ── 23. Un échec de rendu en fin de boucle est compté comme un refus de l'identité ──────────────────────────
def test_les_essais_sans_rendu_ne_sont_pas_comptes_comme_des_essais_juges(tmp_path, moteurs, monkeypatch):
    """Essai 1 : rendu refusé par le juge. Essais 2 et 3 : FLUX en échec (aucun rendu). Le motif écrit
    « refusée contre les ancres après 3 essai(s) » : deux de ces trois essais n'ont rien produit ni jugé. Le
    pipeline écrira cette phrase comme preuve d'un écart d'identité mesuré trois fois."""
    import flux_reference_synth
    vrai = flux_reference_synth.synth
    appels = {"n": 0}

    def flux_qui_tombe(prompt, run_id, **kw):
        appels["n"] += 1
        return vrai(prompt, run_id, **kw) if appels["n"] == 1 else {"ok": False, "error": "OOM"}

    monkeypatch.setattr(flux_reference_synth, "synth", flux_qui_tombe)
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True,
        pose=ri.pose_de_reference(SUJET_ACTION, animation=False),
        verifier_identite=lambda i: _verdict("refuse", ["identite"]), essais_identite=3)
    assert res["ok"] is False
    assert "après 3 essai" not in res["motif"], res["motif"]
