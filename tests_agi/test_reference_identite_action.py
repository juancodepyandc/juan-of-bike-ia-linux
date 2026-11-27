#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""La référence dessinée d'un personnage nommé garde ce que montrent les ancres, suit la pose du contrat,
et est VÉRIFIÉE contre les ancres (21/11/2026).

Banc « Asterix qui brandit son glaive », animation désactivée
(`application/output/3d/banc/20261121_suite/personnage_connu_pose_t0/`) : identité établie par les images,
mais la référence dessinée était sans moustache, debout bras le long du corps, sans glaive. Causes mesurées
dans `journal/identite_verdicts.json` : la consigne FLUX recopiait une redescription textuelle des ancres
(« nose flush on face », « relaxed natural smile », « cheeks/marks: none ») et imposait une A-pose ; la porte
de la face avait répondu `meme_personnage: false` et le pipeline écrivait quand même « accepte ».

Aucun modèle n'est appelé : FLUX, le modèle de vision et le juge d'identité sont des faux injectés.
"""
from __future__ import annotations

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

# Anatomie telle que le VLM l'a rendue sur le banc du 21/11/2026 (extraits exacts de identite_verdicts.json).
ANATOMIE_BANC = {
    "espece_ou_archetype_observe_en": "Viking cartoon character",
    "profil_facial_type": "visage_plat",
    "accessoires_et_marques_en": "gray helmet with white winged crest (top of head), black sleeveless tunic "
                                 "(chest/upper torso), green belt with yellow circular accents (waist), red trousers "
                                 "(legs), brown shoes (feet)",
    "oreilles_et_sommet_crane_en": "small rounded ears with yellow hair tufts on sides of head",
    "est_cartoon_2d_plat": True,
    "angle_vue_ancre": "trois_quarts",
    "palette_zones_en": "head: light skin, yellow hair; nose/face: light skin; cheeks/marks: none",
    "tete_face_canonique_en": "gentle 22-degree front three-quarter angle showing both eyes clearly, rounded face "
                              "(visage_plat), small ears on sides of head, no cheek marks, nose flush on face, "
                              "relaxed natural smile",
    "bras_gauche_droite_apose_en": "both arms lowered symmetrically in relaxed downward A-pose clear of hips",
    "exact_nombre_forme_appendices_dorsaux_en": "none (back and rear are completely smooth)",
    "appendices_medians_dos_en": "none (back and rear are completely smooth)",
    "vetements_presents": True,
    "a_appendice_dorsal_saillant": True,
}

SUJET_ACTION = {"nom": "Asterix", "nomme": True, "nature": "personnage", "nature_en": "character",
                "clause": "Asterix qui brandit son glaive", "mouvement": "brandit son glaive",
                "mouvement_en": "a person brandishes his sword overhead"}


def _contrat(sujet: dict) -> dict:
    return {"schema": ri.SCHEMA_CONTRAT, "source": "llm", "demande": "Asterix qui brandit son glaive",
            "sujets": [dict(sujet)], "style": {}}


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


# ── Contrat de pose ────────────────────────────────────────────────────────────────────────────────────────
def test_pose_repos_si_animation_action_si_statique_neutre_sans_action():
    repos = ri.pose_de_reference(SUJET_ACTION, animation=True)
    assert repos["mode"] == "repos" and repos["action"] == "" and repos["action_en"] == ""

    action = ri.pose_de_reference(SUJET_ACTION, animation=False)
    assert action["mode"] == "action"
    assert action["action"] == "brandit son glaive"
    # l'acteur générique du contrat (« a person ») devient le personnage dessiné
    assert action["action_en"] == "the character brandishes his sword overhead"
    assert "held" in action["objets_de_l_action"] and "fully visible" in action["objets_de_l_action"]

    neutre = ri.pose_de_reference({**SUJET_ACTION, "mouvement": "", "mouvement_en": ""}, animation=False)
    assert neutre["mode"] == "neutre"


def test_pose_retire_les_noms_et_ecarte_une_chose_portee():
    sujet = {**SUJET_ACTION, "mouvement": "Asterix brandit son glaive", "mouvement_en": "Asterix puts on a hat"}
    pose = ri.pose_de_reference(sujet, animation=False)
    assert "asterix" not in pose["action"].lower()
    assert pose["action"] == "brandit son glaive"
    # « hat » est une chose portée : jamais écrite dans le positif (§ 1.38), écart rapporté
    assert pose["action_en"] == ""
    assert any(e["champ"] == "mouvement_en" for e in pose["ecartes"])


def test_le_rendu_flux_d_identite_ecrit_l_action_et_les_objets_tenus(tmp_path):
    a = _ancre(tmp_path / "a.png")
    consigne = ri.prompt_reference_identite(_contrat(SUJET_ACTION), _dossier([a]), animation=False,
                                            rest_pose_cues="at rest")
    assert "« brandit son glaive »" in consigne["positif"]
    assert "the character brandishes his sword overhead" in consigne["positif"]
    assert ri.CLAUSE_OBJETS_DE_L_ACTION in consigne["positif"]
    anime = ri.prompt_reference_identite(_contrat(SUJET_ACTION), _dossier([a]), animation=True,
                                         rest_pose_cues="at rest in a neutral rigging pose")
    assert "brandit" not in anime["positif"] and "at rest in a neutral rigging pose" in anime["positif"]


# ── Consigne : l'identité par les pixels, jamais par une redescription ────────────────────────────────────
def test_consigne_identite_par_image_ne_redecrit_rien_des_ancres():
    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    positif, negatif = av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, pose)
    for fragment in ("nose flush", "smile", "cheeks/marks", "Viking", "helmet", "tunic", "trousers",
                     "yellow hair", "A-pose", "dorsal"):
        assert fragment.lower() not in positif.lower(), fragment
    assert "reference image 1 and reference image 2" in positif
    assert "every facial feature" in positif and "nothing removed and nothing added" in positif
    assert "the character brandishes his sword overhead" in positif and "brandit son glaive" in positif
    assert "including every held object" in positif
    assert not ri.nomme_une_chose_portee(positif)
    # l'action n'est pas une pose de repos : l'A-pose passe au négatif
    assert "A-pose" in negatif and "limbs hanging at the sides" in negatif
    assert "flat 2D drawing" in negatif  # ancres 2D : viser le volume


def test_consigne_identite_par_image_pose_de_repos_et_corrections():
    positif, negatif = av3d._construire_prompt_identite_par_image(
        ANATOMIE_BANC, 1, {"mode": "repos", "reperes_repos": "arms about 45 degrees from the torso"},
        ["the head and face must be exactly those of the reference images, every facial feature kept"])
    # en repos, la pose vient des seuls repères de l'appelant (aucune formule de bipède ajoutée)
    assert "A-pose" not in positif and "arms about 45 degrees from the torso" in positif
    assert "reference image 1" in positif and "reference image 2" not in positif
    assert positif.endswith("CRITICAL CORRECTIONS: the head and face must be exactly those of the reference "
                            "images, every facial feature kept")
    assert "action pose" in negatif


def test_reponse_dorsale_negative_vaut_absence_meme_justifiee():
    # chaîne exacte du banc : 41 caractères, ancienne borne 40 → « saillant » à tort
    assert av3d._has_salient_dorsal_appendage("none (back and rear are completely smooth)") is False
    assert av3d._has_salient_dorsal_appendage("No dorsal appendage; the back is a plain smooth surface") is False
    assert av3d._has_salient_dorsal_appendage("none on the spine, but a long striped tail") is True
    assert av3d._has_salient_dorsal_appendage("single central dorsal fin from mid-back to hips") is True


# ── Boucle dessin → vérification contre les ancres → nouvel essai ─────────────────────────────────────────
@pytest.fixture
def moteurs(tmp_path, monkeypatch):
    """Faux FLUX, faux détourage, faux modèle de vision (pose) ; ComfyUI/Ollama jamais touchés."""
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
        etat["pose"].append(question)
        if etat["reponses_pose"]:
            return etat["reponses_pose"].pop(0)
        cles = [c.split('"')[1] for c in schema_hint.strip("{}").split(",")]
        return {c: True for c in cles}

    monkeypatch.setattr(vlm_judge, "ask_vlm", faux_vlm)
    a1, a2 = _ancre(tmp_path / "a1.png"), _ancre(tmp_path / "a2.png")
    etat["ancres"] = [a1, a2]
    return etat


def _verdict(statut: str, axes=()) -> dict:
    return {"schema": "aurora.juge-identite.v1", "verdict": statut, "axes_refuses": list(axes),
            "raison": None if statut == "accepte" else "Refusé — Asterix : " + ", ".join(axes),
            "sujets": [{"index": 0, "raisons": [f"axe {a}" for a in axes]}]}


def test_identite_refusee_refait_le_dessin_avec_correction_ciblee_puis_accepte(tmp_path, moteurs):
    juges: list[str] = []
    reponses = [_verdict("refuse", ["identite"]), _verdict("accepte")]

    def juge(image):
        juges.append(image)
        return reponses.pop(0)

    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    res = av3d.synthetiser_face_3d_canonique(moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0",
                                             identite_par_image=True, pose=pose, verifier_identite=juge)
    assert res["ok"] is True and res["statut"] == "accepte" and res["mode"] == "identite_par_image"
    flux = moteurs["flux"]
    assert len(flux) == 2 and len(juges) == 2
    # ordre des essais : graines historiques, conditionnement par les DEUX ancres à chaque essai
    assert [f["seed"] for f in flux] == [137, 137 + 7919]
    assert all(f["reference_images"] == moteurs["ancres"] for f in flux)
    # identité refusée → plus de pixels d'ancre et correction par axe au rendu suivant
    assert flux[0]["reference_megapixels"] == av3d.MEGAPIXELS_ANCRES
    assert flux[1]["reference_megapixels"] == av3d.MEGAPIXELS_ANCRES_RENFORCEES
    assert "CORRECTIONS" not in flux[0]["prompt"]
    assert av3d.CORRECTIONS_PAR_AXE["identite"] in flux[1]["prompt"]
    # l'image jugée est exactement l'image livrée
    assert Path(res["face_3d_png"]).read_bytes() == Path(juges[1]).read_bytes()
    assert res["seed_retenu"] == 137 + 7919
    # le contrôle de pose a demandé l'action et l'objet de l'action
    assert any("brandishes his sword" in q and "objets_de_l_action_visibles" in q for q in moteurs["pose"])


def test_ecart_persistant_est_dit_et_ne_passe_jamais_pour_un_succes(tmp_path, moteurs):
    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True, pose=pose,
        verifier_identite=lambda image: _verdict("refuse", ["identite"]), essais_identite=3)
    assert res["ok"] is False and res["statut"] == "refuse"
    assert res["face_3d_png"] is None
    assert not (tmp_path / "out" / "s0_face_3d.png").exists()
    assert "refusée contre les ancres après 3 essai(s)" in res["motif"]
    assert len(moteurs["flux"]) == 3 and len(res["essais"]) == 3
    assert Path(res["candidat_refuse_png"]).is_file()


def test_pose_non_executee_corrige_la_pose_au_rendu_suivant(tmp_path, moteurs):
    moteurs["reponses_pose"].append({"vue_lisible": True, "corps_entier": True, "action_executee": False,
                                     "objets_de_l_action_visibles": False})
    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    res = av3d.synthetiser_face_3d_canonique(moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0",
                                             identite_par_image=True, pose=pose,
                                             verifier_identite=lambda image: _verdict("accepte"))
    assert res["ok"] is True
    second = moteurs["flux"][1]
    assert "the character must clearly perform: the character brandishes his sword overhead" in second["prompt"]
    assert "every object this action involves fully visible and held" in second["prompt"]
    # la pose seule était fausse : l'identité acceptée ne renforce pas les ancres
    assert second["reference_megapixels"] == av3d.MEGAPIXELS_ANCRES


def test_juge_muet_n_accorde_rien(tmp_path, moteurs):
    moteurs["reponses_pose"].extend(["pas du json"] * 3)
    res = av3d.synthetiser_face_3d_canonique(moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0",
                                             identite_par_image=True, pose=None,
                                             verifier_identite=lambda image: _verdict("accepte"),
                                             essais_identite=3)
    assert res["ok"] is False and res["statut"] == "indisponible" and res["face_3d_png"] is None
    assert "non vérifiée" in res["motif"]
    # sans contrat de pose : pose de repos historique contrôlée
    assert all("pose_de_repos" in q for q in moteurs["pose"])


def test_sans_juge_d_identite_aucun_dessin_ni_succes(tmp_path, moteurs):
    res = av3d.synthetiser_face_3d_canonique(moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0",
                                             identite_par_image=True, pose=None, verifier_identite=None)
    assert res["ok"] is False and res["face_3d_png"] is None
    assert "aucun juge d'identité" in res["motif"]
    assert moteurs["flux"] == []


def test_verificateur_identite_juge_le_sujet_contre_ses_ancres(tmp_path):
    a = _ancre(tmp_path / "a.png")
    autre = {"nom": "Obelix", "nomme": True, "nature": "personnage", "nature_en": "character", "mouvement": ""}
    contrat = {**_contrat(SUJET_ACTION), "sujets": [dict(SUJET_ACTION), autre]}
    dossier = {**_dossier([a]), "sujets": [_dossier([a])["sujets"][0],
                                           {"index": 1, "nom": "Obelix", "etabli": True, "ancres": [a]}]}
    appels = []

    def faux_juger(image, sous_dossier, sous_contrat, **options):
        appels.append((image, sous_dossier, sous_contrat, options))
        return _verdict("accepte")

    verifier = ri.verificateur_identite(contrat, dossier, 1, juger=faux_juger, essais_votes=3)
    assert verifier(tmp_path / "x.png")["verdict"] == "accepte"
    image, sous_dossier, sous_contrat, options = appels[0]
    assert image == str(tmp_path / "x.png") and options == {"essais_votes": 3}
    assert [s["nom"] for s in sous_contrat["sujets"]] == ["Obelix"]
    assert sous_dossier["sujets"][0]["index"] == 0 and sous_dossier["sujets"][0]["nom"] == "Obelix"
    assert sous_contrat["demande"] == sous_dossier["demande"]  # sinon le juge refuse l'entrée


def test_le_vrai_juge_d_identite_accepte_l_entree_du_verificateur(tmp_path):
    """Le sous-contrat et le sous-dossier passent l'examen d'entrée du juge existant (aucun modèle appelé :
    vision désactivée, le verdict ne peut donc pas être « accepte »)."""
    import juge_identite

    a = _ancre(tmp_path / "a.png")
    cand = _ancre(tmp_path / "cand.png")
    verifier = ri.verificateur_identite(_contrat(SUJET_ACTION), _dossier([a]), 0, vision=False,
                                        decouper=lambda image, dossier, run_id: [{"ref_path": image}],
                                        seuils={"essais_votes": 3, "votes_requis": 2, "marge_attribution_min": 0.02})
    verdict = verifier(cand)
    assert verdict["schema"] == juge_identite.SCHEMA
    assert verdict["verdict"] == "indisponible"
    assert "vision désactivée" in " ".join(verdict["sujets"][0]["raisons"])


# ── Vues dérivées : la pose de la face fait foi, aucune redescription en identité par l'image ────────────
def test_vues_derivees_gardent_l_action_et_ne_redecrivent_pas(tmp_path, moteurs, monkeypatch):
    face = tmp_path / "face.png"
    arr = np.zeros((1024, 1024, 4), dtype=np.uint8)
    arr[150:900, 350:650] = (30, 30, 30, 255)
    Image.fromarray(arr, "RGBA").save(face)
    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    assert "A-pose" not in av3d._pose_des_vues(pose, "standing upright in symmetrical front A-pose")
    assert av3d._pose_des_vues(None, "standing upright in symmetrical front A-pose") == (
        "standing upright in symmetrical front A-pose")
    chemin, _ = av3d._synthetiser_vue_flux_orthographique(
        face, moteurs["ancres"], ANATOMIE_BANC, tmp_path / "vues", "s0", "profil_90", face_y_range=(150, 899),
        max_essais=1, pose=pose, identite_par_image=True)
    prompt = moteurs["flux"][-1]["prompt"]
    negatif = moteurs["flux"][-1]["negative_prompt"]
    for fragment in ("cheeks/marks", "helmet", "nose flush", "A-pose", "smile", "no elongated dog snout"):
        assert fragment.lower() not in prompt.lower(), fragment
    assert "the same action pose as the front hero view" in prompt
    assert "nothing removed and nothing added" in prompt
    assert "raised arms" not in negatif
    assert ", ," not in prompt


# ── Relecture de la contre-preuve (21/11/2026) ─────────────────────────────────────────────────────────────
def test_style_demande_lu_une_seule_fois_pour_les_deux_chemins(tmp_path):
    a = _ancre(tmp_path / "a.png")
    style = {"cible": "photo", "texte": "photorealistic rendering"}
    lu = ri.rendu_demande(style)
    assert lu["cible"] == "photo" and lu["phrase"].startswith(ri.RENDU_PAR_CIBLE["photo"])
    consigne = ri.prompt_reference_identite({**_contrat(SUJET_ACTION), "style": style}, _dossier([a]),
                                            animation=False, rest_pose_cues="at rest")
    assert "Rendering: " + lu["phrase"] in consigne["positif"]
    assert ri.rendu_demande({})["phrase"] == "" and ri.rendu_demande(None)["cible"] is None
    # le juge porte le style de son contrat jusqu'à la synthèse
    verifier = ri.verificateur_identite({**_contrat(SUJET_ACTION), "style": style}, _dossier([a]), 0,
                                        juger=lambda *x, **k: {})
    assert verifier.style == style and "Asterix" in verifier.noms


def test_cel_2d_demande_sur_ancres_dessinees_ne_nie_pas_le_dessin():
    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    positif, negatif = av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, pose,
                                                                 style={"cible": "cel_2d"})
    assert ri.RENDU_PAR_CIBLE["cel_2d"] in positif and "animated-feature CGI model" not in positif
    assert "flat 2D drawing" not in negatif and "cel shading" not in negatif
    _, negatif_photo = av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, pose,
                                                                 style={"cible": "photo"})
    assert "cel shading" in negatif_photo and "ink outlines" in negatif_photo


def test_refus_de_style_corrige_vers_le_medium_demande(tmp_path, moteurs):
    style = {"cible": "photo"}
    verdicts = [_verdict("refuse", ["style"]), _verdict("accepte")]
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True,
        pose=ri.pose_de_reference(SUJET_ACTION, animation=False), verifier_identite=lambda i: verdicts.pop(0),
        style=style)
    assert res["ok"] is True
    second = moteurs["flux"][1]["prompt"]
    assert "the rendering medium must be exactly: " + ri.RENDU_PAR_CIBLE["photo"] in second
    assert av3d.CORRECTIONS_PAR_AXE["style"] not in second.split("CRITICAL CORRECTIONS")[0]


def test_corrections_cumulees_bornees_et_le_dernier_refus_d_abord():
    precedentes = [f"c{k}" for k in range(av3d.PLAFOND_CORRECTIONS)]
    cumul = av3d._cumuler_corrections(precedentes, ["nouvelle", "c3"])
    assert cumul[:2] == ["nouvelle", "c3"] and len(cumul) == av3d.PLAFOND_CORRECTIONS
    # la plus ancienne non réclamée (dernière de la liste héritée) sort au-delà du plafond
    assert precedentes[-1] not in cumul


def test_plafond_des_corrections_vient_de_sa_definition():
    """Le plafond compte les formules distinctes possibles (axes du juge + questions de pose + cadrage mesuré) :
    un refus complet d'identité ET de pose tient entier dans une consigne."""
    assert av3d.PLAFOND_CORRECTIONS == (len(set(av3d.CORRECTIONS_PAR_AXE.values()))
                                        + av3d.NOMBRE_QUESTIONS_POSE_MAX + 1)
    toutes = (list(dict.fromkeys(av3d.CORRECTIONS_PAR_AXE.values())) + [f"pose_{k}" for k in range(4)]
              + [av3d.CORRECTION_CADRE])
    assert av3d._cumuler_corrections([], toutes) == toutes


def test_animation_appliquee_suit_la_regle_du_pipeline():
    sujets = [{"mouvement": "brandit son glaive"}]
    assert ri.animation_appliquee("on", []) is True
    assert ri.animation_appliquee("auto", sujets) is True
    assert ri.animation_appliquee("auto", [{"mouvement": ""}]) is False
    assert ri.animation_appliquee("off", sujets) is False
    assert ri.animation_appliquee("on", sujets, architecture=True) is False


def test_juge_ou_pose_sans_identite_par_image_est_une_erreur_dite(tmp_path, moteurs):
    pose = ri.pose_de_reference(SUJET_ACTION, animation=False)
    with pytest.raises(ValueError, match="identite_par_image"):
        av3d.synthetiser_face_3d_canonique(moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", pose=pose)
    with pytest.raises(ValueError, match="identite_par_image"):
        av3d.synthetiser_face_3d_canonique(moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0",
                                           verifier_identite=lambda i: {"verdict": "accepte"})
    assert not moteurs["flux"], "aucun rendu ne doit partir sur un appel incohérent"


def test_action_ecartee_portee_par_le_statut_et_le_verdict(tmp_path, moteurs):
    sujet = {**SUJET_ACTION, "mouvement": "lance son chapeau en l'air", "mouvement_en": "throws his hat"}
    pose = ri.pose_de_reference(sujet, animation=False)
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True, pose=pose,
        verifier_identite=lambda i: {"verdict": "accepte", "axes_refuses": []})
    assert res["ok"] is True and res["statut"] == "accepte_sans_action"
    assert "non écrivable" in res["verdict"]["action_ecartee"] and res["motif"] == res["verdict"]["action_ecartee"]


def test_action_entierement_ecartee_est_dite(tmp_path, moteurs):
    sujet = {**SUJET_ACTION, "mouvement": "lance son chapeau en l'air", "mouvement_en": "throws his hat"}
    pose = ri.pose_de_reference(sujet, animation=False)
    assert pose["mode"] == "neutre" and "action demandée non écrivable" in pose["action_ecartee"]
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True, pose=pose,
        verifier_identite=lambda i: _verdict("accepte"))
    assert res["avertissements"] and "non écrivable" in res["avertissements"][0]
    assert "action_ecartee" not in ri.pose_de_reference({**SUJET_ACTION, "mouvement": "", "mouvement_en": ""},
                                                        animation=False)


@pytest.mark.parametrize("reponse,attendu", [
    ("None. The back is completely smooth.", False),
    ("aucune ; le dos est lisse de la nuque à la queue", False),
    ("none; the back looks like a smooth dome", False),
    ("No crest. No spikes either.", False),
    ("none of the usual spikes - two short horns along the spine", True),
    # Virgule et coordination séparent (seconde contre-preuve) ; une glose ou une suite de négations ne pose rien.
    ("none, the back is smooth and plain", False),
    ("no fin, no spikes and no plates", False),
    ("Not applicable", False),
    ("Absent (smooth back)", False),
    ("without any appendage, back fully smooth", False),
    ("no fin, a ridge of plates", True),
    ("aucune nageoire et une longue queue rayée", True),
])
def test_negation_dorsale_glose_contre_affirmation(reponse, attendu):
    assert av3d._has_salient_dorsal_appendage(reponse) is attendu


def test_vues_derivees_en_repos_suivent_la_face_pour_tout_plan_du_corps():
    pose = {"mode": "repos", "reperes_repos": "at rest", "action": "", "action_en": ""}
    formule = av3d._pose_des_vues(pose, "arms hanging downward along the side of the body, feet flat on ground")
    assert "front hero view" in formule and "arms" not in formule and "feet" not in formule


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
# Réparations de la troisième contre-preuve (21/11/2026)
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
def test_rendu_coupe_par_le_cadre_refait_sans_appeler_les_juges_puis_accepte(tmp_path, moteurs, monkeypatch):
    """Mesure déterministe sur le rendu BRUT : le premier rendu sort par le haut (lame), il est refusé sans
    dépenser un vote de vision ; le second reçoit la correction de cadrage et, entier, est accepté."""
    import flux_reference_synth

    def flux(prompt, run_id, *, output_dir, **kwargs):
        moteurs["flux"].append({"prompt": prompt, "run_id": run_id, **kwargs})
        arr = np.full((1024, 896, 3), 255, dtype=np.uint8)
        arr[150:900, 300:600] = (30, 40, 200)
        if len(moteurs["flux"]) == 1:
            arr[0:150, 440:460] = (120, 120, 120)
        out = Path(output_dir) / f"{run_id}_reference.png"
        Image.fromarray(arr, "RGB").save(out)
        return {"ok": True, "reference_path": str(out)}

    monkeypatch.setattr(flux_reference_synth, "synth", flux)
    juges: list[str] = []
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True,
        pose=ri.pose_de_reference(SUJET_ACTION, animation=False),
        verifier_identite=lambda i: juges.append(i) or _verdict("accepte"), essais_identite=2)
    assert res["ok"] is True and len(moteurs["flux"]) == 2 and len(juges) == 1
    assert res["essais"][0]["pose_verdict"]["bords_touches"] == ["haut"]
    assert av3d.CORRECTION_CADRE in moteurs["flux"][1]["prompt"]


def test_bords_touches_ignorent_une_moucheture_de_detourage():
    alpha = np.zeros((100, 80), dtype=np.uint8)
    alpha[20:80, 20:60] = 255
    alpha[0, 0] = 255                       # moucheture d'un pixel au coin : pas un morceau du sujet
    assert av3d._bords_touches_par_le_sujet(alpha) == []
    alpha[0:20, 38:42] = 255                # une lame de 4 px reliée au sujet : coupée par le bord haut
    assert av3d._bords_touches_par_le_sujet(alpha) == ["haut"]


def test_consigne_non_ecrivable_est_dite_avec_statut_et_motif(tmp_path, moteurs, monkeypatch):
    def leve(*a, **k):
        raise ValueError("nomme une chose portée")

    monkeypatch.setattr(av3d, "_construire_prompt_identite_par_image", leve)
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True,
        pose=ri.pose_de_reference(SUJET_ACTION, animation=False), verifier_identite=lambda i: _verdict("accepte"))
    assert res["ok"] is False and res["statut"] == "indisponible" and "non écrivable" in res["motif"]
    assert not moteurs["flux"]


def test_modification_qui_remplace_la_tenue_est_ecrite_et_exemptee_du_filet():
    """Une tenue DEMANDÉE est un choix de l'utilisateur : elle s'écrit (même exemption que
    `prompt_reference_identite`), le reste de la consigne ne nomme toujours aucune chose portée."""
    mod = {"texte": "wearing a red cape", "remplace_tenue": True}
    positif, _ = av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, None, modification=mod)
    assert "wearing a red cape" in positif and "fitted to its own body plan" in positif
    assert "nothing removed and nothing added" not in positif


def test_verificateur_ecrit_les_decoupes_de_chaque_essai_a_part(tmp_path):
    vus: list[dict] = []
    contrat = _contrat({**SUJET_ACTION, "modifications": {"texte": "avec la peau verte",
                                                          "texte_en": "with green skin"}})
    verif = ri.verificateur_identite(contrat, _dossier([str(tmp_path / "a.png")]), 0,
                                     juger=lambda img, d, c, **o: vus.append(o) or _verdict("accepte"),
                                     dossier_decoupes=str(tmp_path / "juge"), run_id="r0")
    verif(tmp_path / "s0_face3d_try0_rgba.png")
    verif(tmp_path / "s0_face3d_try1_rgba.png")
    assert vus[0]["dossier_decoupes"] != vus[1]["dossier_decoupes"]
    assert vus[1]["run_id"] == "r0_s0_face3d_try1_rgba"
    assert verif.modification == {"texte": "with green skin", "remplace_tenue": False}


def test_pose_sans_noms_retire_les_autres_sujets_et_dit_une_action_vide():
    pose = ri.pose_de_reference({**SUJET_ACTION, "mouvement": "frappe Obelix",
                                 "mouvement_en": "a person hits Obelix"}, animation=False)
    propre = ri.pose_sans_noms(pose, ["Asterix", "Obelix"])
    assert "obelix" not in (propre["action"] + propre["action_en"]).lower() and propre["mode"] == "action"
    assert ri.pose_sans_noms(propre, ["Asterix", "Obelix"]) == propre          # idempotente
    vide = ri.pose_sans_noms({**pose, "action": "Obelix", "action_en": "Obelix"}, ["Obelix"])
    assert vide["mode"] == "neutre" and "non écrivable" in vide["action_ecartee"]


def test_l_analyse_prefere_le_booleen_dorsal_au_texte_et_consigne_le_desaccord(tmp_path, monkeypatch):
    import vlm_judge

    reponse = {"exact_nombre_forme_appendices_dorsaux_en": "one single curved dorsal fin",
               "appendices_medians_dos_en": "one single curved dorsal fin", "a_appendice_dorsal_saillant": False}
    monkeypatch.setattr(vlm_judge, "ask_vlm", lambda *a, **k: dict(reponse))
    monkeypatch.setattr(av3d, "decharger_ollama_vram", lambda *a, **k: 0)
    monkeypatch.setenv("AURORA_VLM_MOCK", "1")
    anat = av3d.analyser_anatomie_et_vue_sujet([_ancre(tmp_path / "a.png")], work_dir=tmp_path / "w")
    assert anat["a_appendice_dorsal_saillant"] is False
    assert anat["a_appendice_dorsal_source"] == "booleen_vision" and anat["a_appendice_dorsal_desaccord_texte"]
    reponse.pop("a_appendice_dorsal_saillant")
    anat = av3d.analyser_anatomie_et_vue_sujet([_ancre(tmp_path / "b.png")], work_dir=tmp_path / "w")
    assert anat["a_appendice_dorsal_saillant"] is True and anat["a_appendice_dorsal_source"] == "texte_libre"


@pytest.mark.parametrize("reponse,attendu", [
    ("dorsal fin: none", False),
    ("a dorsal fin that is not visible from the front", True),
    ("none, smooth from nape to tail", False),
])
def test_negation_dorsale_portee_et_reperes(reponse, attendu):
    assert av3d._has_salient_dorsal_appendage(reponse) is attendu


# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
# Quatrième série de corrections (21/11/2026) : le juge lit la pose dessinée, la loi dorsale lit la négation
# qui suit le nom, le profil n'exige pas de museau d'un visage plat, le cadrage « buste » est suivi.
# ═════════════════════════════════════════════════════════════════════════════════════════════════════════
def test_le_juge_exige_l_objet_de_l_action_seulement_quand_la_pose_le_dessine(tmp_path, moteurs):
    """En pose d'action, le juge reçoit l'action et ses objets dans `modifications` (canal exempté de l'axe
    `vetement`) ; en pose de repos, rien n'est ajouté. Le sous-contrat de l'utilisateur n'est pas modifié, et
    `synthetiser_face_3d_canonique` repasse au juge la pose qu'il dessine (`pour_pose`)."""
    contrats_juges: list[dict] = []

    def faux_juger(image, sous_dossier, sous_contrat, **options):
        contrats_juges.append(sous_contrat)
        return _verdict("accepte")

    contrat, dossier = _contrat(SUJET_ACTION), _dossier(moteurs["ancres"][:1])
    verif = ri.verificateur_identite(contrat, dossier, 0, juger=faux_juger)
    assert verif.sous_contrat["sujets"][0].get("modifications") is None
    mods = verif.contrat_juge["sujets"][0]["modifications"]
    assert "brandit son glaive" in mods["texte"] and "sword" in mods["texte_en"]
    repos = ri.pose_de_reference(SUJET_ACTION, animation=True)
    res = av3d.synthetiser_face_3d_canonique(
        moteurs["ancres"], ANATOMIE_BANC, tmp_path / "out", "s0", identite_par_image=True, pose=repos,
        verifier_identite=verif, essais_identite=1)
    assert res["ok"] is True
    assert contrats_juges and contrats_juges[-1]["sujets"][0].get("modifications") is None, (
        "pose de repos dessinée : le juge ne doit pas exiger l'objet de l'action")


def test_le_juge_garde_la_modification_demandee_avant_l_action():
    sous = {"sujets": [{"nom": "X", "modifications": {"texte": "peau verte", "texte_en": "green skin",
                                                       "remplace_tenue": False}}]}
    pose = {"mode": "action", "action": "brandit son glaive", "action_en": "the character brandishes a sword"}
    juge = ri.contrat_du_juge(sous, pose)
    assert juge["sujets"][0]["modifications"]["texte"].startswith("peau verte ; ")
    assert juge["sujets"][0]["modifications"]["texte_en"].startswith("green skin ; ")
    assert sous["sujets"][0]["modifications"]["texte"] == "peau verte"          # copie, rien n'est modifié
    assert ri.contrat_du_juge(sous, {"mode": "repos"}) is sous


@pytest.mark.parametrize("reponse,attendu", [
    ("dorsal fin absent", False),
    ("the tail is not visible, the back is smooth", False),
    ("Neither fin nor spikes", False),
    ("No dorsal fin, but a row of osteoderms along the back", True),
    ("none, the character's back is smooth", False),
    ("a dorsal fin that is not visible from the front", True),
])
def test_loi_dorsale_negation_apres_le_nom_et_chose_hors_classe(reponse, attendu):
    assert av3d._has_salient_dorsal_appendage(reponse) is attendu


def test_le_booleen_dorsal_de_la_vision_prime_sur_le_texte():
    assert av3d._dos_saillant({"a_appendice_dorsal_saillant": False,
                               "appendices_medians_dos_en": "one single curved dorsal fin"}) is False
    assert av3d._dos_saillant({"a_appendice_dorsal_saillant": True,
                               "appendices_medians_dos_en": "none"}) is True
    assert av3d._dos_saillant({"appendices_medians_dos_en": "one single curved dorsal fin"}) is True


def test_le_profil_d_un_museau_allonge_exige_toujours_son_museau(tmp_path, moteurs, monkeypatch):
    import vlm_judge
    questions: list[str] = []
    monkeypatch.setattr(vlm_judge, "ask_vlm", lambda imgs, q, **k: questions.append(q) or {})
    arr = np.zeros((128, 128, 4), dtype=np.uint8)
    arr[20:110, 40:90] = (30, 30, 30, 255)
    for nom in ("p.png", "f.png"):
        Image.fromarray(arr, "RGBA").save(tmp_path / nom)
    res = av3d._verifier_vue_derivee_vlm(tmp_path / "p.png", tmp_path / "f.png", [], "profil_90",
                                         {"profil_facial_type": "museau_allonge"}, work_dir=tmp_path / "w")
    assert "conical muzzle" in questions[0] and res["ok"] is False      # juge muet : rien n'est accordé


def test_cadrage_buste_dans_la_consigne_et_le_controle(tmp_path, moteurs):
    pose = {**ri.pose_de_reference({**SUJET_ACTION, "cadrage": "buste"}, animation=False)}
    assert pose["cadrage"] == "buste" and pose["mode"] == "action"
    positif, negatif = av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, pose)
    assert "bust portrait" in positif and "highest point to its lowest" not in positif
    assert "upper-body pose" in positif and "cropped head" in negatif and "cropped body" not in negatif
    entier = ri.pose_de_reference(SUJET_ACTION, animation=False)
    assert "cadrage" not in entier
    assert "highest point to its lowest" in av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, entier)[0]


def test_un_buste_touche_le_bas_du_cadre_sans_etre_une_coupe(tmp_path, moteurs, monkeypatch):
    """Un buste est coupé en bas par définition : le contact du bas n'est pas refusé ; le haut, si."""
    import flux_reference_synth

    def flux_bas(prompt, run_id, *, output_dir, **kwargs):
        moteurs["flux"].append({"prompt": prompt})
        arr = np.full((1024, 896, 3), 255, dtype=np.uint8)
        arr[300:1024, 300:600] = (20, 40, 200)                     # touche le bas du cadre
        out = Path(output_dir) / f"{run_id}_reference.png"
        Image.fromarray(arr, "RGB").save(out)
        return {"ok": True, "reference_path": str(out)}

    monkeypatch.setattr(flux_reference_synth, "synth", flux_bas)
    for cadrage, attendu in (("buste", True), (None, False)):
        sujet = {**SUJET_ACTION, "mouvement": "", "mouvement_en": "", **({"cadrage": cadrage} if cadrage else {})}
        res = av3d.synthetiser_face_3d_canonique(
            moteurs["ancres"], ANATOMIE_BANC, tmp_path / f"out_{cadrage}", "s0", identite_par_image=True,
            pose=ri.pose_de_reference(sujet, animation=False), verifier_identite=lambda i: _verdict("accepte"),
            essais_identite=1)
        assert res["ok"] is attendu, (cadrage, res.get("motif"))


# ── Cinquième relecture (22/11/2026) : repères de repos réduits à la pose ────────────────────────────────────
def test_les_reperes_de_repos_gardent_la_pose_et_perdent_cadrage_vue_et_fond():
    """Les clauses de pose de l'appelant sont gardées mot pour mot (parenthèses comprises) ; les clauses de
    cadrage, de vue et de fond, que la consigne écrit elle-même, sont retirées."""
    reperes = ("at rest, body straight, every limb held slightly away from the body (arms about 45 degrees, "
               "legs apart), no action, full body entirely visible from head to feet, front view, "
               "isolated on clean neutral background")
    lu = av3d._reperes_de_pose(reperes)
    assert "(arms about 45 degrees, legs apart)" in lu and "no action" in lu
    for marque in ("head to feet", "front view", "background"):
        assert marque not in lu


def test_un_buste_au_repos_ne_demande_ni_n_exige_ce_qu_un_buste_ne_montre_pas():
    pose = {**ri.pose_de_reference({**SUJET_ACTION, "cadrage": "buste"}, animation=True),
            "reperes_repos": "every limb held slightly away from the body, full body from head to feet"}
    positif, negatif = av3d._construire_prompt_identite_par_image(ANATOMIE_BANC, 2, pose)
    assert av3d.POSE_REPOS_BUSTE_EN in positif and "away from the body" not in positif
    assert "cropped head" in negatif and "truncated body" not in negatif
