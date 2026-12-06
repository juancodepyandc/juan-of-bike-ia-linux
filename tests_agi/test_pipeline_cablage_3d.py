"""Câblage dans le pipeline 3D des lois écrites et prouvées hors de lui (chantier du 21/11/2026).

Un test par point, à réponse connue, sans carte graphique ni réseau : les moteurs (synthèse de face, juge
d'identité, mise à l'échelle, instrument de fidélité) sont des faux injectés, ou de vrais modules purement
numériques (`echelle_reelle` sur un petit GLB écrit par le test, registre des seuils du juge).

  1. référence d'identité avec action : la pose de l'action est demandée, jugée, et le VRAI verdict est écrit ;
     un refus de la synthèse est dit et n'est jamais un succès ;
  3. la lecture complète de la demande est écrite au journal dès qu'elle est connue ;
  4. l'échelle est dite quand elle ne s'applique pas, et s'applique sur les voies hors du cœur ;
  5. la pose au sol suit l'échelle, fichier entier ;
  6. le drapeau du tri de visibilité n'est posé que si le sujet est opaque ET l'interrupteur vaut 1 ;
  7. la cible de triangles de l'usage « jeu » est lue au registre du juge, pas recopiée ;
  8. la fidélité du transfert du mouvement est mesurée et rangée dans l'audit, ou son absence est dite.

Preuves écrites sous application/output/3d/juge/pipeline_cablage/20261121/.
"""
from __future__ import annotations

import ast
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "application" / "python-services"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import aurora_3d_pipeline as pipeline  # noqa: E402
import anatomie_vues_3d  # noqa: E402
import echelle_reelle  # noqa: E402
import identite_visuelle  # noqa: E402
import reference_identite  # noqa: E402
from test_fragments_flottants import _ecrire, _sphere  # noqa: E402

PREUVES = ROOT / "application" / "output" / "3d" / "juge" / "pipeline_cablage" / "20261121"
SOURCE = SERVICES / "aurora_3d_pipeline.py"


def _ecrire_preuve(nom: str, contenu) -> None:
    PREUVES.mkdir(parents=True, exist_ok=True)
    (PREUVES / nom).write_text(json.dumps(contenu, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def _fonction(nom: str) -> ast.FunctionDef:
    arbre = ast.parse(SOURCE.read_text(encoding="utf-8"))
    return next(n for n in ast.walk(arbre) if isinstance(n, ast.FunctionDef) and n.name == nom)


def lecture(demande="un objet", *, mouvement="", sujets=None, usages=None, cote_m=None, taille_usuelle_m=None,
            voit_au_travers=None, source="llm"):
    """Un contrat de lecture tel que lecture_demande le rend (champs du 21/11/2026 compris)."""
    return {
        "schema": "aurora.lecture-demande.v2", "source": source, "demande": demande, "sujet": demande,
        "sujet_en": demande, "mouvement": mouvement, "exemplaires": 1, "corps_articule": bool(sujets),
        "conception": False,
        "sujets": sujets or [{"nom": None, "nomme": False, "nature": demande, "nature_en": demande, "clause": demande,
                              "mouvement": mouvement, "mouvement_en": "", "cadrage": None, "modifications": None}],
        "style": {"texte": "", "cible": None, "construction": None, "justification": ""},
        "lieu": {"type": None, "justification": ""}, "usages": usages or [], "cote_m": cote_m,
        "taille_usuelle_m": taille_usuelle_m,
        "voit_au_travers": voit_au_travers or {"present": None, "justification": "", "justifie": False},
        "reponse_modele": '{"sujet": "%s"}' % demande,
    }


# ── 1. Référence d'identité avec action ──────────────────────────────────────────────────────────────────────────

ASTERIX = lecture("Asterix qui brandit son glaive", mouvement="brandit son glaive", sujets=[
    {"nom": "Asterix", "nomme": True, "nature": "guerrier gaulois", "nature_en": "Gaulish warrior",
     "clause": "Asterix qui brandit son glaive", "mouvement": "brandit son glaive",
     "mouvement_en": "a person brandishes a sword", "cadrage": None, "modifications": None}])


def _png(chemin: Path) -> str:
    from PIL import Image
    chemin.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (96, 128), (200, 120, 40, 255)).save(chemin)
    return str(chemin)


@pytest.fixture
def identite(tmp_path, monkeypatch):
    """Dossier d'identité établi (une ancre réelle sur le disque), synthèse de face et juges remplacés par des faux."""
    ancre = _png(tmp_path / "ancres" / "asterix_0.png")
    dossier = {"schema": "aurora.identite-visuelle.v1",
               "sujets": [{"index": 0, "nom": "Asterix", "etabli": True, "ancres": [ancre], "retenues": []}]}
    monkeypatch.setattr(identite_visuelle, "etablir", lambda *a, **k: dossier)
    monkeypatch.setattr(pipeline, "_doit_normaliser_anatomie_3d", lambda *a, **k: True)
    monkeypatch.setattr(pipeline, "_assurer_comfyui", lambda *a, **k: False)
    monkeypatch.setattr(anatomie_vues_3d, "analyser_anatomie_et_vue_sujet",
                        lambda *a, **k: {"angle_vue_ancre": "face", "est_cartoon_2d_plat": False})
    # Ancre déjà de face : sans action, rien à normaliser (c'est la pose qui doit déclencher la synthèse).
    monkeypatch.setattr(anatomie_vues_3d, "necessite_normalisation_3d", lambda anat: False)
    monkeypatch.setattr(anatomie_vues_3d, "detourer_et_centrer_rgba",
                        lambda src, dst, **k: shutil.copyfile(src, dst) and {"bords_touches": []})

    def composer(decoupes, destination):
        shutil.copyfile(decoupes[0], destination)
        return {"ok": True, "reference_path": str(destination)}
    monkeypatch.setattr(reference_identite, "composer_reference_depuis_decoupes", composer)
    appels: dict = {"synthese": [], "multivues": []}

    def multivues(face, ancres, anat, out, stem, **k):
        appels["multivues"].append(k)
        return {"ok": True, "extra_views": [], "verdicts": []}
    monkeypatch.setattr(anatomie_vues_3d, "generer_multivues_anatomiques_3d", multivues)
    run_dir = tmp_path / "run_asterix"
    work = run_dir / "work"
    work.mkdir(parents=True)
    return {"dossier": dossier, "appels": appels, "work": work, "run_dir": run_dir}


def _synthese_acceptee(appels, work, *, statut="accepte", essais=2):
    def synth(ancres, anat, out, stem, **k):
        appels["synthese"].append(k)
        face = _png(Path(out) / f"{stem}_face_3d.png")
        journal = [{"essai": i, "seed": 137 + 7919 * i, "positif": "…", "identite": {"verdict": "refuse"}}
                   for i in range(essais - 1)] + [{"essai": essais - 1, "identite": {"verdict": "accepte"}}]
        return {"ok": True, "statut": statut, "face_3d_png": face, "y_range": [0, 127], "essais": journal,
                "verdict": {"ok": True, "identite": {"verdict": "accepte"}, "pose": {"statut": "accepte"}},
                "pose": k.get("pose"), **({"motif": "action écartée"} if statut == "accepte_sans_action" else {})}
    return synth


def test_la_pose_de_l_action_est_demandee_jugee_et_le_vrai_verdict_ecrit(identite, monkeypatch):
    monkeypatch.setattr(anatomie_vues_3d, "synthetiser_face_3d_canonique",
                        _synthese_acceptee(identite["appels"], identite["work"], essais=3))
    audit: list = []
    res = pipeline._reference_par_identite(json.loads(json.dumps(ASTERIX)), "run_asterix", identite["work"],
                                           "off", audit)
    _ecrire_preuve("identite_action_acceptee.json", {"resultat": res, "audit": audit,
                                                     "appels": identite["appels"]})
    assert res["ok"] is True and res["mode_reference"] == "anatomie_vues_3d"
    k = identite["appels"]["synthese"][0]
    # l'ancre était déjà de face : c'est la pose d'ACTION qui a déclenché la synthèse, en identité par l'image
    assert k["identite_par_image"] is True and k["pose"]["mode"] == "action"
    assert "brandishes a sword" in k["pose"]["action_en"]
    juge = k["verifier_identite"]
    assert callable(juge) and juge.pose["mode"] == "action"
    assert "brandishes a sword" in juge.contrat_juge["sujets"][0]["modifications"]["texte_en"]
    assert identite["appels"]["multivues"][0]["pose"]["mode"] == "action"
    assert identite["appels"]["multivues"][0]["identite_par_image"] is True
    # le VRAI nombre d'essais (3, lu au journal) et le statut, pas « 1 » ni « accepte » d'office
    ri = next(e for e in audit if e.get("stage") == "reference_identite")
    assert ri["essais"] == 3 and ri["statut"] == "accepte"
    verdicts = json.loads((identite["run_dir"] / "journal" / "identite_verdicts.json").read_text(encoding="utf-8"))
    assert verdicts[0]["essai"] == 3 and len(verdicts[0]["journal_essais"][0]["essais"]) == 3
    assert (identite["run_dir"] / "journal" / "anatomie_vues_3d_essais.json").is_file()


def test_une_action_non_dessinee_est_dite_accepte_sans_action(identite, monkeypatch):
    monkeypatch.setattr(anatomie_vues_3d, "synthetiser_face_3d_canonique",
                        _synthese_acceptee(identite["appels"], identite["work"], statut="accepte_sans_action",
                                           essais=1))
    audit: list = []
    res = pipeline._reference_par_identite(json.loads(json.dumps(ASTERIX)), "run_asterix", identite["work"],
                                           "off", audit)
    ri = next(e for e in audit if e.get("stage") == "reference_identite")
    assert res["ok"] is True and ri["statut"] == "accepte_sans_action" and ri["motif"]


def test_animation_appliquee_la_reference_est_en_pose_de_repos_de_rig(identite, monkeypatch):
    monkeypatch.setattr(anatomie_vues_3d, "necessite_normalisation_3d", lambda anat: True)
    monkeypatch.setattr(anatomie_vues_3d, "synthetiser_face_3d_canonique",
                        _synthese_acceptee(identite["appels"], identite["work"]))
    audit: list = []
    pipeline._reference_par_identite(json.loads(json.dumps(ASTERIX)), "run_asterix", identite["work"], "on", audit)
    pose = identite["appels"]["synthese"][0]["pose"]
    assert pose["mode"] == "repos" and pose["reperes_repos"] == pipeline.REST_POSE_CUES
    # le juge ne réclame pas le glaive d'une pose qui ne le dessine pas
    juge = identite["appels"]["synthese"][0]["verifier_identite"]
    assert "sword" not in json.dumps(juge.contrat_juge["sujets"][0].get("modifications") or {})


def test_un_refus_de_la_synthese_est_dit_et_jamais_un_succes(identite, monkeypatch):
    def refuse(ancres, anat, out, stem, **k):
        identite["appels"]["synthese"].append(k)
        return {"ok": False, "statut": "refuse", "face_3d_png": None, "essais": [{"essai": 0}, {"essai": 1}],
                "motif": "référence dessinée refusée contre les ancres après 2 essai(s) jugé(s) : moustache absente"}
    monkeypatch.setattr(anatomie_vues_3d, "synthetiser_face_3d_canonique", refuse)
    audit: list = []
    res = pipeline._reference_par_identite(json.loads(json.dumps(ASTERIX)), "run_asterix", identite["work"],
                                           "off", audit)
    _ecrire_preuve("identite_action_refusee.json", {"resultat": res, "audit": audit})
    refus = next(e for e in audit if e.get("stage") == "anatomie_vues_3d")
    assert refus["ok"] is False and refus["statut"] == "refuse" and "moustache" in refus["motif"]
    assert refus["essais"] == 2
    assert not identite["appels"]["multivues"]            # le sujet refusé n'entre pas dans la composition
    assert res["ok"] is False                               # la chaîne suivante n'a pas pu conclure : c'est dit
    assert not any(e.get("stage") == "reference_identite" and e.get("ok") for e in audit)


def test_la_regle_animer_est_celle_de_reference_identite():
    corps = ast.unparse(_fonction("_reference_par_identite"))
    assert "reference_identite.animation_appliquee(" in corps
    assert 'animation == "auto" and any(' not in corps


# ── 3. Lecture complète au journal ───────────────────────────────────────────────────────────────────────────────

def test_la_lecture_complete_est_ecrite_au_journal_des_qu_elle_est_connue(tmp_path, monkeypatch):
    lu = lecture("un verre a pied rempli de limonade", usages=[{"usage": "jeu", "justification": "jeu"}],
                 taille_usuelle_m={"axe": "hauteur", "min": 0.15, "max": 0.2},
                 voit_au_travers={"present": True, "justification": "verre", "justifie": True})
    lu["conception"] = True
    vu: dict = {}

    def assemblage(demande, run_id, output_dir, audit, started_at):
        vu["audit"] = list(audit)
        return {"ok": False, "audit_trail": audit}
    monkeypatch.setattr(pipeline, "_conception_assemblage", assemblage)
    run_id = "run_lecture_journal"
    work = tmp_path / run_id / "work"
    pipeline._LECTURES_DEMANDE.pop(run_id, None)
    try:
        pipeline._run_pipeline_core("un verre a pied rempli de limonade", run_id, output_dir=work, contrat=lu,
                                    animation="off")
    finally:
        pipeline._LECTURES_DEMANDE.pop(run_id, None)
    ecrit = json.loads((tmp_path / run_id / "journal" / "lecture.json").read_text(encoding="utf-8"))
    etape = next(e for e in vu["audit"] if e.get("stage") == "lecture_demande")
    _ecrire_preuve("lecture_au_journal.json", {"lecture": ecrit, "etape": etape})
    assert ecrit["reponse_modele"] == lu["reponse_modele"] and ecrit["taille_usuelle_m"]["max"] == 0.2
    for champ in ("usages", "cote_m", "taille_usuelle_m", "voit_au_travers", "style"):
        assert champ in etape
    assert etape["journal"] == str(tmp_path / run_id / "journal" / "lecture.json")


# ── 4 et 5. Échelle puis pose au sol ─────────────────────────────────────────────────────────────────────────────

def _decentre(tmp_path, nom="decentre.glb"):
    s, f = _sphere(1.0, (0, 0, 0), 12, 24)
    s = s * np.array([0.5, 1.5, 0.25]) + np.array([0.3, 0.7, -0.4])     # ni à l'échelle, ni posé, ni centré
    return _ecrire(tmp_path / nom, [[(s, f)]])


def test_la_cote_puis_la_pose_au_sol_sur_le_fichier_livre(tmp_path):
    fichier = _decentre(tmp_path)
    audit: list = []
    pipeline._echelle_et_sol({"modele_couleurs": str(fichier)}, None, None, lecture(cote_m={"hauteur": 0.15}), audit)
    bas, haut = echelle_reelle._emprise(fichier)
    _ecrire_preuve("echelle_puis_sol.json", {"audit": audit, "bas": bas.tolist(), "haut": haut.tolist()})
    assert [e["stage"] for e in audit] == ["echelle_reelle", "pose_au_sol"]
    assert audit[1]["ok"] is True and audit[1]["fichiers"]["modele_couleurs"]["modifie"] is True
    assert bas[1] == pytest.approx(0.0, abs=1e-5) and haut[1] == pytest.approx(0.15, rel=1e-4)
    assert 0.5 * (bas[0] + haut[0]) == pytest.approx(0.0, abs=1e-5)


def test_la_pose_au_sol_vient_apres_l_echelle(tmp_path, monkeypatch):
    fichier = _decentre(tmp_path)
    ordre: list = []
    monkeypatch.setattr(echelle_reelle, "appliquer", lambda f, c, *a: ordre.append("echelle") or {"modifie": True})
    monkeypatch.setattr(echelle_reelle, "poser_au_sol", lambda f, *a: ordre.append("sol") or {"modifie": True})
    pipeline._echelle_et_sol({"modele_couleurs": str(fichier)}, None, None,
                             lecture(taille_usuelle_m={"axe": "hauteur", "min": 1.5, "max": 1.9}), [])
    assert ordre == ["echelle", "sol"]


@pytest.mark.parametrize("cas,options,lu,attendu", [
    ("sans_cote_ni_estimation", {}, lecture(), "aucune taille usuelle"),
    ("photo", {"photo_utilisateur": True}, lecture(taille_usuelle_m={"axe": "hauteur", "min": 1, "max": 2}), "photo"),
    ("sans_lecture", {}, {"source": "indisponible"}, "aucune lecture valide"),
    ("scene", {"scene": True}, lecture(taille_usuelle_m={"axe": "hauteur", "min": 1, "max": 2}), "scène composée"),
    ("assemblage", {"assemblage": True}, lecture(), "assemblage"),
])
def test_l_echelle_absente_est_dite(tmp_path, cas, options, lu, attendu):
    fichier = _decentre(tmp_path, cas + ".glb")
    audit: list = []
    pipeline._echelle_et_sol({"modele_couleurs": str(fichier)}, None, None, lu, audit, **options)
    echelle = next(e for e in audit if e["stage"] == "echelle_reelle")
    assert echelle["skipped"] is True and echelle["applique"] is False and attendu in echelle["motif"]
    # le fichier entier est quand même posé au sol (une scène d'un bloc)
    assert next(e for e in audit if e["stage"] == "pose_au_sol")["ok"] is True


def test_une_piece_de_scene_n_est_ni_mise_a_l_echelle_ni_posee_seule(tmp_path):
    fichier = _decentre(tmp_path)
    octets = fichier.read_bytes()
    audit: list = []
    pipeline._echelle_et_sol({"modele_couleurs": str(fichier)}, None, None, lecture(cote_m={"hauteur": 0.15}), audit,
                             piece_de_scene=True)
    assert fichier.read_bytes() == octets
    assert all(e["skipped"] for e in audit) and {e["stage"] for e in audit} == {"echelle_reelle", "pose_au_sol"}


def test_les_voies_hors_du_coeur_passent_par_l_echelle_et_le_sol(tmp_path, monkeypatch):
    fichier = _decentre(tmp_path, "scene.glb")
    run_id = "run_scene_hors_coeur"
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda prompt, rid, **o: {
        "ok": True, "is_scene": True, "final_mesh": str(fichier), "livraison": {"scene_couleurs": str(fichier)},
        "audit_trail": []})
    pipeline._LECTURES_DEMANDE[run_id] = lecture("un homme assis sur une chaise")
    try:
        res = pipeline.run_pipeline("un homme assis sur une chaise", run_id, output_dir=tmp_path / run_id / "work")
    finally:
        pipeline._LECTURES_DEMANDE.pop(run_id, None)
    etapes = {e["stage"]: e for e in res["audit_trail"]}
    _ecrire_preuve("voie_scene.json", res["audit_trail"])
    assert "scène composée" in etapes["echelle_reelle"]["motif"]
    assert etapes["pose_au_sol"]["portee"].startswith("scène entière") and etapes["pose_au_sol"]["ok"] is True
    assert echelle_reelle._emprise(fichier)[0][1] == pytest.approx(0.0, abs=1e-5)


@pytest.mark.parametrize("vide", [False, True])
def test_une_scene_sans_fichier_ne_peut_pas_etre_livree(tmp_path, monkeypatch, vide):
    fichier = tmp_path / "scene.glb"
    if vide:
        fichier.touch()
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda *args, **options: {
        "ok": True, "is_scene": True, "final_mesh": str(fichier), "audit_trail": [],
    })
    resultat = pipeline.run_pipeline("une scène", "scene_absente", output_dir=tmp_path)
    assert not resultat["ok"] and not resultat["regenerable"]
    assert "absent ou vide" in resultat["error"]
    assert any(e["stage"] == "livraison_scene" and not e["ok"] for e in resultat["audit_trail"])


def test_la_maquette_annoncee_doit_exister_meme_si_la_scene_complete_existe(tmp_path, monkeypatch):
    fichier = _decentre(tmp_path, "scene.glb")
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda *args, **options: {
        "ok": True, "is_scene": True, "final_mesh": str(fichier), "audit_trail": [],
        "livraison": {"scene_couleurs": str(tmp_path / "maquette.glb"), "scene_visite": str(fichier)},
    })
    resultat = pipeline.run_pipeline("une scène", "maquette_absente", output_dir=tmp_path)
    assert not resultat["ok"]
    assert "scene_couleurs" in resultat["error"]


@pytest.mark.parametrize("mode,ok", [("decide", False), ("avis", True)])
def test_panne_du_juge_scene_respecte_le_mode(tmp_path, monkeypatch, mode, ok):
    import juge_livraison

    fichier = _decentre(tmp_path, "scene.glb")
    monkeypatch.setenv("AURORA_JUGE_MESURE", mode)
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda *args, **options: {
        "ok": True, "is_scene": True, "final_mesh": str(fichier), "audit_trail": [],
    })

    def panne(*args, **kwargs):
        raise RuntimeError("instrument en panne")

    monkeypatch.setattr(juge_livraison, "juger_la_livraison", panne)
    resultat = pipeline.run_pipeline("une scène", "scene_juge_panne", output_dir=tmp_path)
    assert resultat["ok"] is ok
    audit = next(e for e in resultat["audit_trail"] if e["stage"] == "juge_mesure")
    assert not audit["ok"] and "instrument en panne" in audit["error"]


def test_une_scene_incomplete_dans_le_juge_ne_compte_pas_comme_acceptee(tmp_path, monkeypatch):
    import juge_livraison

    fichier = _decentre(tmp_path, "scene.glb")
    monkeypatch.setenv("AURORA_JUGE_MESURE", "decide")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda *args, **options: {
        "ok": True, "is_scene": True, "final_mesh": str(fichier), "audit_trail": [],
    })
    monkeypatch.setattr(juge_livraison, "juger_la_livraison", lambda *args, **kwargs: {
        "verdict": "incomplet", "resume": "exigence non jugée",
    })
    resultat = pipeline.run_pipeline("une scène", "scene_jugement_incomplet", output_dir=tmp_path)
    assert resultat["juge"]["verdict"] == "incomplet"
    audit = next(e for e in resultat["audit_trail"] if e["stage"] == "juge_mesure")
    assert audit["verdict"] == "incomplet" and not audit["ok"]


def test_la_voie_principale_appelle_l_echelle_et_le_sol_avant_le_juge():
    corps = ast.unparse(_fonction("_run_pipeline_core"))
    i_sol = corps.index("_echelle_et_sol(_liv_dict")
    i_juge = corps.index("_juge = _juger_la_livraison_mesuree(")
    assert i_sol < i_juge and "_mettre_a_la_cote(_liv_dict" not in corps


# ── 6. Tri de visibilité ─────────────────────────────────────────────────────────────────────────────────────────

OPAQUE = {"present": False, "justification": "", "justifie": False}
TRANSPARENT = {"present": True, "justification": "verre", "justifie": True}


@pytest.mark.parametrize("vat,interrupteur,source,attendu", [
    (OPAQUE, "1", "llm", True),
    (OPAQUE, "0", "llm", False),
    (TRANSPARENT, "1", "llm", False),
    ({"present": None, "justification": "", "justifie": False}, "1", "llm", False),
    (OPAQUE, "1", "indisponible", False),
])
def test_le_tri_n_est_demande_que_si_opaque_et_interrupteur_a_1(vat, interrupteur, source, attendu):
    decision = pipeline.decider_tri_visibilite(lecture(voit_au_travers=vat, source=source), interrupteur)
    assert decision["demande"] is attendu and decision["raison"]


def test_l_interrupteur_du_tri_vaut_1_par_defaut(monkeypatch):
    # 06/12/2026 : défaut mesuré (deux lois en 1536, application/output/3d/juge/paroi/20261206/deux_lois_a100/)
    monkeypatch.delenv("AURORA_TRI_VISIBILITE", raising=False)
    assert pipeline.decider_tri_visibilite(lecture(voit_au_travers=OPAQUE))["demande"] is True
    assert pipeline.decider_tri_visibilite(lecture(voit_au_travers=TRANSPARENT))["demande"] is False


def test_le_drapeau_est_pose_au_lancement_du_generateur_et_la_paroi_rangee():
    corps = ast.unparse(_fonction("_run_pipeline_core"))
    i_flag = corps.index("_tr_env['AURORA_PAROI_EXTERIEURE'] = '1' if _tri_vis['demande'] else '0'")
    assert i_flag < corps.index("run_neural_process(_tr_cmd, env=_single_tr_env")
    assert "'stage': 'tri_visibilite'" in corps and "'paroi': _tr.get('paroi')" in corps
    # les tirages par personnage héritent de l'environnement du générateur
    assert "_mc_env = {**_tr_env" in corps


# ── 7. Usage jeu ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_la_cible_jeu_est_lue_au_registre_du_juge():
    from juge_3d import controles  # noqa: F401
    from juge_3d import seuils
    cible = pipeline.cible_triangles_usage(lecture(usages=[{"usage": "jeu", "justification": "jeu"}]))
    _ecrire_preuve("cible_usage_jeu.json", cible)
    assert cible["cible"] == int(seuils.valeur("jeu.triangles")) and cible["cle"] == "jeu.triangles"
    assert cible["origine"] == seuils.BASE["jeu.triangles"][2]


def test_sans_usage_jeu_rien_ne_change():
    assert pipeline.cible_triangles_usage(lecture(usages=[{"usage": "impression", "justification": "x"}])) is None
    assert pipeline.cible_triangles_usage(lecture()) is None


def test_un_registre_illisible_est_dit(monkeypatch):
    from juge_3d import seuils

    def illisible(cle, etat=None):
        raise KeyError(cle)
    monkeypatch.setattr(seuils, "valeur", illisible)
    cible = pipeline.cible_triangles_usage(lecture(usages=[{"usage": "jeu", "justification": "jeu"}]))
    assert cible["cible"] is None and "illisible" in cible["motif"]


def test_la_cible_va_a_la_variable_du_generateur():
    corps = ast.unparse(_fonction("_run_pipeline_core"))
    assert "_tr_env['AURORA_TRELLIS2_DECIMATION'] = str(int(_cible_usage['cible']))" in corps
    assert "'stage': 'cible_usage'" in corps


# ── 8. Fidélité du transfert du mouvement ────────────────────────────────────────────────────────────────────────

def test_sans_bvh_source_la_fidelite_non_mesuree_est_dite(tmp_path):
    audit: list = []
    entree = pipeline._mesurer_transfert_mouvement(None, str(tmp_path / "anime.glb"), tmp_path, audit)
    assert audit == [entree] and entree["mesurable"] is False and "aucun BVH source lisible" in entree["motif"]


def test_la_fidelite_est_mesuree_et_rangee(tmp_path, monkeypatch):
    import transfert_mouvement
    bvh = tmp_path / "source.bvh"
    bvh.write_text("HIERARCHY\n")
    glb = tmp_path / "anime.glb"
    glb.write_bytes(b"glTF")
    rapport = {"schema": "x", "mesurable": True, "motif": None, "conclusion": "écart médian 2°",
               "temps": {"rapport_des_durees": 1.0}, "par_le_temps": {"global": {"rotation_deg": {"mediane": 2.0}},
                                                                       "racine": {}}, "limites": []}
    vu: list = []
    monkeypatch.setattr(transfert_mouvement, "mesurer_fidelite", lambda b, g, **k: vu.append((b, g)) or rapport)
    audit: list = []
    entree = pipeline._mesurer_transfert_mouvement(str(bvh), str(glb), tmp_path, audit)
    assert vu == [(str(bvh), str(glb))]
    assert entree["mesurable"] is True and entree["global"]["rotation_deg"]["mediane"] == 2.0
    assert json.loads((tmp_path / "journal" / "transfert_mouvement.json").read_text(encoding="utf-8"))["conclusion"] == "écart médian 2°"


def test_le_bvh_source_est_rendu_par_l_etape_du_mouvement():
    mouvement = ast.unparse(_fonction("run_motion_bake"))
    assert "rapport_rig.get('source_bvh')" in mouvement
    assert "'source_bvh': source_bvh if" in mouvement
    corps = ast.unparse(_fonction("_run_pipeline_core"))
    assert "_bvh_source_mouvement = motion_res.get('source_bvh')" in corps
    assert corps.index("_mesurer_transfert_mouvement(") < corps.index("_juge = _juger_la_livraison_mesuree(")


@pytest.mark.parametrize("retarget_reussi", [True, False])
def test_momask_ne_declare_sa_source_qu_apres_retarget(tmp_path, monkeypatch, retarget_reussi):
    import momask_generate
    import rigify_autorig

    bvh = tmp_path / "source.bvh"
    bvh.write_text("clip", encoding="utf-8")
    monkeypatch.setattr(momask_generate, "generate_motions", lambda *args, **kwargs: {
        "ok": True, "candidates": [{"bvh_ik": str(bvh)}],
    })
    monkeypatch.setattr(rigify_autorig, "_motion_to_english", lambda texte: texte)

    def retarget(entree, source, sortie, **kwargs):
        assert source == str(bvh)
        return retarget_reussi, "résultat du transfert"

    monkeypatch.setattr(rigify_autorig, "_retarget_bvh_on_mia", retarget)
    ok, _, source = rigify_autorig._apply_mia_motion("rig.glb", "anime.glb", "wave")
    assert ok is retarget_reussi
    assert source == (str(bvh) if retarget_reussi else None)


def test_la_selection_mesuree_remet_un_bvh_existant_et_le_rapport(tmp_path, monkeypatch):
    import mouvement_source

    lecture = {"mouvement": "un geste dérivé"}
    monkeypatch.setitem(pipeline._LECTURES_DEMANDE, "run", lecture)
    bvh = tmp_path / "choisi.bvh"
    bvh.write_text("clip", encoding="utf-8")

    def selection(demande, dossier, *, lecture, vision):
        assert demande == "geste demandé"
        assert vision is mouvement_source.vision_par_defaut
        assert lecture == {"mouvement": "geste demandé"}
        dossier.mkdir(exist_ok=True)
        (dossier / "choix.json").write_text("{}", encoding="utf-8")
        return {"meilleur": {"bvh": str(bvh)}, "choix": {"phrase_verifiee": False}}

    monkeypatch.setattr(mouvement_source, "choisir_la_source", selection)
    source, rapport = pipeline._selectionner_source_mouvement("geste demandé", "run", tmp_path, motion_derive=False)
    assert source == str(bvh)
    assert Path(rapport["rapport"]).is_file()
    assert rapport["phrase_verifiee"] is False
    bvh.unlink()
    source, rapport = pipeline._selectionner_source_mouvement("geste demandé", "run", tmp_path, motion_derive=False)
    assert source is None and rapport["ok"] is False


# ── pièce de scène : marque propre, jamais lue dans allow_scene=False (réparation du 27/11/2026) ─────────────────

def test_l_orchestrateur_du_pipeline_marque_ses_pieces_puis_retire_la_marque(monkeypatch):
    """La marque est posée pendant l'appel à l'orchestrateur (ses pièces l'héritent, en sous-processus ou non), et
    retirée au retour : le run parent n'est pas une pièce."""
    monkeypatch.delenv(pipeline.MARQUE_PIECE_DE_SCENE, raising=False)
    vu: dict = {}

    def orchestrer(prompt, run_id, output_dir):
        vu["pendant"] = pipeline._est_piece_de_scene()
        return {"is_scene": False}
    pipeline._orchestrer_la_scene(orchestrer, "une scène", "r", Path("."))
    assert vu["pendant"] is True and pipeline._est_piece_de_scene() is False


def test_une_piece_marquee_par_l_orchestrateur_est_laissee_a_l_ensemble(tmp_path, monkeypatch):
    run_id = "run_piece_marquee"
    (tmp_path / run_id / "modele").mkdir(parents=True)
    fichier = _decentre(tmp_path / run_id / "modele", "modele_couleurs.glb")
    octets = fichier.read_bytes()
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    monkeypatch.setenv(pipeline.MARQUE_PIECE_DE_SCENE, "1")
    monkeypatch.setattr(pipeline, "_run_pipeline_core", lambda prompt, rid, **o: {
        "ok": True, "final_mesh": str(fichier), "livraison": {"modele_couleurs": str(fichier)}, "audit_trail": []})
    pipeline._LECTURES_DEMANDE[run_id] = lecture("une chaise de 90 cm", cote_m={"hauteur": 0.9})
    try:
        res = pipeline.run_pipeline("une chaise de 90 cm", run_id, output_dir=tmp_path / run_id / "work",
                                    allow_scene=False)
    finally:
        pipeline._LECTURES_DEMANDE.pop(run_id, None)
    etapes = {e["stage"]: e for e in res["audit_trail"]}
    assert etapes["echelle_reelle"]["skipped"] and "pièce d'une scène" in etapes["echelle_reelle"]["motif"]
    assert etapes["pose_au_sol"]["skipped"] and fichier.read_bytes() == octets
    journal = json.loads((tmp_path / run_id / "journal" / "audit.json").read_text(encoding="utf-8"))
    assert [e["stage"] for e in journal] == [e["stage"] for e in res["audit_trail"]]


# ── 9. Budget des usages et pièces rattachées (vague du 28/11/2026) ──────────────────────────────────────────────
#
# Banc de nuit du 28/11 : la lanterne et le personnage riggé, demandés sans usage dit, livrés à 560 280 et 626 110
# triangles contre 135 000 pour un moteur de jeu ; le levier de mèche de la lanterne flottait à 1,5 mm du corps.
# Preuves : application/output/3d/juge/livraison/20261128/tests/.

import io  # noqa: E402

import budget_d_usage  # noqa: E402
import fragments_flottants  # noqa: E402
from juge_3d import fichier as instrument_fichier  # noqa: E402
from juge_3d import solidite  # noqa: E402
from monde import animation_gltf, glb_lecture  # noqa: E402
from PIL import Image  # noqa: E402

PREUVES_28 = ROOT / "application" / "output" / "3d" / "juge" / "livraison" / "20261128" / "tests"


def _preuve_28(nom: str, contenu) -> None:
    PREUVES_28.mkdir(parents=True, exist_ok=True)
    (PREUVES_28 / nom).write_text(json.dumps(contenu, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def _sphere_atlas(paralleles=60, meridiens=120, *, ilots_par_face=False):
    """Sphère unité ouverte aux pôles, normales, atlas (u = longitude, v = colatitude, couture à φ = 2π) ou un îlot
    d'atlas par face (toutes les arêtes sont des coutures)."""
    theta = np.linspace(0.08, np.pi - 0.08, paralleles + 1)
    phi = np.linspace(0.0, 2 * np.pi, meridiens + 1)
    t, p = np.meshgrid(theta, phi, indexing="ij")
    pos = np.stack([np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)], axis=-1).reshape(-1, 3)
    uv = np.stack([p / (2 * np.pi), t / np.pi], axis=-1).reshape(-1, 2)
    faces = []
    for i in range(paralleles):
        for j in range(meridiens):
            a = i * (meridiens + 1) + j
            b, c = a + 1, a + meridiens + 1
            faces += [(a, b, c), (b, c + 1, c)]
    faces = np.asarray(faces, np.int64)
    if not ilots_par_face:
        return pos, pos.copy(), uv, faces
    # chaque face reçoit trois sommets à elle, dans sa propre case de l'atlas
    cotes = int(np.ceil(np.sqrt(len(faces))))
    case = 1.0 / cotes
    k = np.arange(len(faces))
    x0, y0 = (k % cotes) * case, (k // cotes) * case
    uv_f = np.stack([np.stack([x0 + 0.1 * case, y0 + 0.1 * case], 1), np.stack([x0 + 0.9 * case, y0 + 0.1 * case], 1),
                     np.stack([x0 + 0.1 * case, y0 + 0.9 * case], 1)], axis=1).reshape(-1, 2)
    pos_f = pos[faces.reshape(-1)]
    return pos_f, pos_f.copy(), uv_f, np.arange(3 * len(faces)).reshape(-1, 3)


def _glb_texture(chemin, pos, normales, uv, faces_par_prim, image, *, peau=True):
    """GLB à la main : primitives partageant les mêmes accesseurs (matières par zone), texture, peau à deux os."""
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 1]}],
            "nodes": [{"mesh": 0, "name": "corps"}, {"name": "racine_os", "children": [2]}, {"name": "os_haut"}],
            "meshes": [{"name": "sujet", "primitives": []}], "accessors": [], "bufferViews": [], "buffers": [{}],
            "materials": [], "samplers": [{"wrapS": 33071, "wrapT": 33071}]}
    binaire = bytearray()

    def vue(octets: bytes, cible=None) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        v = {"buffer": 0, "byteOffset": len(binaire), "byteLength": len(octets)}
        if cible:
            v["target"] = cible
        binaire.extend(octets)
        gltf["bufferViews"].append(v)
        return len(gltf["bufferViews"]) - 1

    def acc(valeurs, ct, type_, bornes=False, cible=34962):
        v = np.ascontiguousarray(valeurs)
        a = {"bufferView": vue(v.tobytes(), cible), "componentType": ct, "count": int(len(v)), "type": type_}
        if bornes:
            a["min"], a["max"] = v.min(axis=0).tolist(), v.max(axis=0).tolist()
        gltf["accessors"].append(a)
        return len(gltf["accessors"]) - 1

    tampon = io.BytesIO()
    Image.fromarray(image).save(tampon, "PNG")
    gltf["images"] = [{"bufferView": vue(tampon.getvalue()), "mimeType": "image/png"}]
    gltf["textures"] = [{"source": 0, "sampler": 0}]
    attributs = {"POSITION": acc(pos.astype(np.float32), 5126, "VEC3", True),
                 "NORMAL": acc(normales.astype(np.float32), 5126, "VEC3"),
                 "TEXCOORD_0": acc(uv.astype(np.float32), 5126, "VEC2")}
    if peau:
        w = np.clip((pos[:, 1] + 1.0) / 2.0, 0, 1)
        joints = np.zeros((len(pos), 4), np.uint8)
        joints[:, 1] = 1
        poids = np.zeros((len(pos), 4), np.float32)
        poids[:, 0], poids[:, 1] = 1.0 - w, w
        attributs["JOINTS_0"] = acc(joints, 5121, "VEC4")
        attributs["WEIGHTS_0"] = acc(poids, 5126, "VEC4")
        ibm = np.tile(np.eye(4, dtype=np.float32).reshape(1, 16), (2, 1))
        gltf["skins"] = [{"joints": [1, 2], "inverseBindMatrices": acc(ibm, 5126, "MAT4", cible=None)}]
        gltf["nodes"][0]["skin"] = 0
    for r, faces in enumerate(faces_par_prim):
        gltf["materials"].append({"name": "zone_%d" % r, "pbrMetallicRoughness": {
            "baseColorTexture": {"index": 0}, "metallicFactor": 0.1 * r, "roughnessFactor": 0.5}})
        gltf["meshes"][0]["primitives"].append({
            "attributes": dict(attributs), "material": r, "mode": 4,
            "indices": acc(faces.reshape(-1).astype(np.uint32), 5125, "SCALAR", cible=34963)})
    animation_gltf._ecrire(Path(chemin), gltf, binaire)
    return Path(chemin)


def _lignes_par_primitive(chemin):
    """Pour chaque primitive : l'ensemble des sommets dessinés (octets de tous leurs attributs) et le matériau."""
    gltf, binaire = glb_lecture.lire(chemin)
    sortie = []
    for prim in gltf["meshes"][0]["primitives"]:
        faces = budget_d_usage._brut(gltf, binaire, prim["indices"]).reshape(-1)
        colonnes = []
        for nom in sorted(prim["attributes"]):
            brut = np.ascontiguousarray(budget_d_usage._brut(gltf, binaire, prim["attributes"][nom]))
            colonnes.append(brut.view(np.uint8).reshape(len(brut), -1))
        lignes = np.concatenate(colonnes, axis=1)[np.unique(faces)]
        sortie.append(({bytes(l) for l in lignes}, prim.get("material"), sorted(prim["attributes"])))
    return sortie


def _image_octets(chemin, i_image=0):
    gltf, binaire = glb_lecture.lire(chemin)
    v = gltf["bufferViews"][gltf["images"][i_image]["bufferView"]]
    return bytes(binaire[v["byteOffset"]:v["byteOffset"] + v["byteLength"]])


def _deux_zones(faces, pos):
    haut = pos[faces].mean(axis=1)[:, 1] > 0.3
    return [faces[haut], faces[~haut]]


def test_un_fichier_au_dessus_du_budget_le_tient_en_gardant_sommets_coutures_matieres_et_peau(tmp_path):
    pos, nor, uv, faces = _sphere_atlas()
    image = np.zeros((128, 128, 3), np.uint8)
    image[..., 0] = np.linspace(0, 255, 128)[None, :]
    image[..., 1] = np.linspace(0, 255, 128)[:, None]
    source = _glb_texture(tmp_path / "sujet.glb", pos, nor, uv, _deux_zones(faces, pos), image)
    source.chmod(0o644)
    avant = _lignes_par_primitive(source)
    budget = len(faces) // 4
    rapport = budget_d_usage.tenir(source, budget, tmp_path / "jeu.glb")
    # droits du fichier remplacé gardés (comparés à la source : Windows ne connaît que lecture seule ou non)
    assert (tmp_path / "jeu.glb").stat().st_mode & 0o777 == source.stat().st_mode & 0o777
    mesure = instrument_fichier.mesurer(tmp_path / "jeu.glb")["contenu"]["triangles_dessines"]
    apres = _lignes_par_primitive(tmp_path / "jeu.glb")
    gltf, binaire = glb_lecture.lire(tmp_path / "jeu.glb")
    triangles = []
    for prim in gltf["meshes"][0]["primitives"]:
        p = glb_lecture.accesseur(gltf, binaire, prim["attributes"]["POSITION"])
        f = budget_d_usage._brut(gltf, binaire, prim["indices"]).reshape(-1, 3).astype(np.int64)
        triangles.append(p[f])
    t = np.concatenate(triangles)
    centres = t.mean(axis=1)
    ecart = float(np.abs(1.0 - np.linalg.norm(centres, axis=1)).max())
    _preuve_28("budget_exact_sphere.json", {"rapport": rapport, "triangles_mesures_par_le_juge": mesure,
                                           "faces_avant": int(len(faces)), "ecart_radial_max_des_centres": ecart})
    assert rapport["atteint"] is True and rapport["palier"] == "exact"
    assert mesure <= budget
    assert len(apres) == len(avant) == 2
    for (l_av, mat_av, noms_av), (l_ap, mat_ap, noms_ap) in zip(avant, apres):
        assert mat_ap == mat_av and noms_ap == noms_av           # chaque zone garde sa matière et ses attributs
        assert l_ap <= l_av                                      # aucun sommet inventé : octets d'origine
        assert len(l_ap) < len(l_av)
    assert _image_octets(tmp_path / "jeu.glb") == _image_octets(source)   # la texture, octet pour octet
    assert ecart < 0.02                                          # la silhouette : surface à moins de 1 % du rayon


def test_quand_les_coutures_retiennent_tout_l_atlas_est_refait_et_la_texture_recuite(tmp_path):
    pos, nor, uv, faces = _sphere_atlas(24, 48, ilots_par_face=True)
    taille = 512
    image = np.zeros((taille, taille, 3), np.uint8)
    hauteur = pos.reshape(-1, 3, 3).mean(axis=1)[:, 1]
    cotes = int(np.ceil(np.sqrt(len(faces))))
    case = taille / cotes
    for k, y in enumerate(hauteur):                              # rouge = hauteur du centre de la face
        x0, y0 = int((k % cotes) * case), int((k // cotes) * case)
        image[y0:int(y0 + case) + 1, x0:int(x0 + case) + 1, 0] = int(round((y + 1) / 2 * 255))
    image[..., 2] = 90
    source = _glb_texture(tmp_path / "ilots.glb", pos, nor, uv, _deux_zones(faces, pos), image)
    avant = _lignes_par_primitive(source)
    budget = len(faces) // 4
    rapport = budget_d_usage.tenir(source, budget, tmp_path / "jeu.glb")
    gltf, binaire = glb_lecture.lire(tmp_path / "jeu.glb")
    recuite = np.asarray(Image.open(io.BytesIO(_image_octets(tmp_path / "jeu.glb"))).convert("RGB")).astype(float)
    rng = np.random.default_rng(3)
    erreurs = []
    for prim in gltf["meshes"][0]["primitives"]:
        p = glb_lecture.accesseur(gltf, binaire, prim["attributes"]["POSITION"])
        t = glb_lecture.accesseur(gltf, binaire, prim["attributes"]["TEXCOORD_0"])
        f = budget_d_usage._brut(gltf, binaire, prim["indices"]).reshape(-1, 3).astype(np.int64)
        b = rng.dirichlet([2, 2, 2], size=len(f))
        point = np.einsum("ij,ijk->ik", b, p[f])
        tex = np.einsum("ij,ijk->ik", b, t[f])
        ix = np.clip((tex[:, 0] * taille).astype(int), 0, taille - 1)
        iy = np.clip((tex[:, 1] * taille).astype(int), 0, taille - 1)
        attendu = (point[:, 1] / np.linalg.norm(point, axis=1) + 1) / 2 * 255
        erreurs.append(np.abs(recuite[iy, ix, 0] - attendu))
    erreurs = np.concatenate(erreurs)
    apres = _lignes_par_primitive(tmp_path / "jeu.glb")
    peau_gardee = []
    for (l_av, _, noms_av), (l_ap, _, noms_ap) in zip(avant, apres):
        # les attributs hors atlas (position, normale, articulations, poids) sont ceux de sommets d'origine
        def sans_atlas(lignes, noms):
            tailles = {"JOINTS_0": 4, "NORMAL": 12, "POSITION": 12, "TANGENT": 16, "TEXCOORD_0": 8, "WEIGHTS_0": 16}
            garder, d = [], 0
            for n in noms:
                if not n.startswith("TEXCOORD") and n != "TANGENT":
                    garder.append(slice(d, d + tailles[n]))
                d += tailles[n]
            return {b"".join(l[s] for s in garder) for l in lignes}
        peau_gardee.append(sans_atlas(l_ap, noms_ap) <= sans_atlas(l_av, noms_av))
    _preuve_28("budget_recuisson_ilots.json", {"rapport": rapport, "erreur_rouge_moyenne": float(erreurs.mean()),
                                              "erreur_rouge_p95": float(np.percentile(erreurs, 95)),
                                              "sommets_d_origine_par_zone": peau_gardee})
    assert rapport["paliers"][0]["palier"] == "exact" and rapport["paliers"][0]["faces_apres_reduction"] > budget
    assert rapport["atteint"] is True and rapport["palier"] == "recuisson"
    assert instrument_fichier.mesurer(tmp_path / "jeu.glb")["contenu"]["triangles_dessines"] <= budget
    assert [m for _, m, _ in apres] == [0, 1] and all(peau_gardee)
    assert float(erreurs.mean()) < 8.0 and float(np.percentile(erreurs, 95)) < 20.0


def _livraison_dense(dossier: Path, n=60) -> dict:
    pos, nor, uv, faces = _sphere_atlas(n, 2 * n)
    image = np.full((64, 64, 3), 128, np.uint8)
    for sous_dossier in ("modele", "mouvement"):
        (dossier / sous_dossier).mkdir(parents=True, exist_ok=True)
    statique = _glb_texture(dossier / "modele" / "modele_couleurs.glb", pos, nor, uv, _deux_zones(faces, pos), image,
                            peau=False)
    anime = _glb_texture(dossier / "mouvement" / "mouvement_couleurs.glb", pos, nor, uv, _deux_zones(faces, pos),
                         image)
    return {"modele_couleurs": str(statique), "mouvement_couleurs": str(anime)}


@pytest.fixture
def budget_reduit(monkeypatch):
    """Le budget du jeu reste lu par `cible_triangles_usage` ; le test le ramène à l'échelle de ses petits fichiers."""
    vrai = pipeline.cible_triangles_usage

    def cible(lu):
        c = vrai(lu)
        return None if c is None else {**c, "cible": 3000}
    monkeypatch.setattr(pipeline, "cible_triangles_usage", cible)
    return 3000


def test_sans_usage_dit_la_livraison_sert_les_quatre_usages_et_tient_le_budget_du_jeu(tmp_path, budget_reduit):
    assert pipeline.usages_servis(lecture())["usages"] == ["web", "jeu", "impression", "film"]
    livraison = _livraison_dense(tmp_path)
    audit: list = []
    pipeline._tenir_les_usages(livraison, None, None, lecture(), audit)
    etape = audit[-1]
    comptes = {cle: budget_d_usage.compter(chemin)["triangles_dessines"] for cle, chemin in livraison.items()}
    _preuve_28("pipeline_budget_sans_usage.json", {"audit": audit, "comptes": comptes})
    assert etape["stage"] == "budget_usage" and etape["ok"] is True and etape["usages_dits"] is False
    assert set(etape["fichiers"]) == {"modele_couleurs", "mouvement_couleurs"}
    assert all(c <= budget_reduit for c in comptes.values())
    assert not any(k.endswith("_dense") for k in livraison)       # aucun usage dense DIT : pas d'exemplaire dense


def test_precision_maximale_preserve_le_natif_et_fournit_la_variante_jeu(tmp_path, budget_reduit, monkeypatch):
    livraison = _livraison_dense(tmp_path)
    avant = {cle: Path(chemin).read_bytes() for cle, chemin in livraison.items()}
    monkeypatch.setenv("AURORA_NATIVE_PRECISION", "1")
    audit = []
    pipeline._tenir_les_usages(livraison, None, None, lecture(), audit)
    assert audit[-1]["ok"]
    for cle, octets in avant.items():
        assert Path(livraison[cle]).read_bytes() == octets
        variante = livraison[cle + "_jeu"]
        assert budget_d_usage.compter(variante)["triangles_dessines"] <= budget_reduit


def test_le_film_dit_avec_le_jeu_garde_un_exemplaire_dense(tmp_path, budget_reduit):
    livraison = _livraison_dense(tmp_path)
    avant = budget_d_usage.compter(livraison["modele_couleurs"])["triangles_dessines"]
    audit: list = []
    lu = lecture(usages=[{"usage": "jeu", "justification": ""}, {"usage": "film", "justification": ""}])
    pipeline._tenir_les_usages(livraison, None, None, lu, audit)
    assert audit[-1]["ok"] is True
    assert budget_d_usage.compter(livraison["modele_couleurs"])["triangles_dessines"] <= budget_reduit
    assert budget_d_usage.compter(livraison["modele_couleurs_dense"])["triangles_dessines"] == avant


def test_un_usage_sans_budget_laisse_le_fichier_intact(tmp_path, budget_reduit):
    livraison = _livraison_dense(tmp_path)
    octets = Path(livraison["modele_couleurs"]).read_bytes()
    audit: list = []
    pipeline._tenir_les_usages(livraison, None, None, lecture(usages=[{"usage": "film", "justification": ""}]), audit)
    assert audit[-1]["skipped"] is True and Path(livraison["modele_couleurs"]).read_bytes() == octets


def _rangs_d_appel(fonction: str, noms: tuple) -> dict:
    rangs: dict = {}
    for n in ast.walk(_fonction(fonction)):
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") in noms:
            rangs.setdefault(n.func.id, n.lineno)
    return rangs


def test_le_budget_puis_le_rattachement_entre_l_echelle_et_le_juge_sur_toutes_les_voies():
    """Le rattachement porte sur la géométrie que le juge mesurera : APRÈS la réduction, qui peut écarter de
    quelques millièmes de diagonale une pièce posée juste au contact (verre de la lanterne, 28/11)."""
    coeur = _rangs_d_appel("_run_pipeline_core", ("_echelle_et_sol", "_rattacher_les_pieces", "_tenir_les_usages",
                                                  "_juger_la_livraison_mesuree"))
    assert coeur["_echelle_et_sol"] < coeur["_tenir_les_usages"] < coeur["_rattacher_les_pieces"] \
        < coeur["_juger_la_livraison_mesuree"]
    autres = _rangs_d_appel("run_pipeline", ("_echelle_et_sol", "_rattacher_les_pieces", "_tenir_les_usages"))
    assert autres["_echelle_et_sol"] < autres["_tenir_les_usages"] < autres["_rattacher_les_pieces"]


def test_l_export_reste_dense_quand_le_film_est_dit_avec_le_jeu():
    coeur = ast.unparse(_fonction("_run_pipeline_core"))
    assert "usages_a_densite_propre(_lecture_gen)" in coeur
    assert pipeline.usages_a_densite_propre(lecture(usages=[{"usage": "jeu"}, {"usage": "film"}])) == ["film"]
    assert pipeline.usages_a_densite_propre(lecture()) == []


CORPS = _sphere(1.0, (0, 0, 0), 24, 48)


def _fusion(*pieces):
    sommets, faces, decalage = [], [], 0
    for s, f in pieces:
        sommets.append(s)
        faces.append(f + decalage)
        decalage += len(s)
    return np.concatenate(sommets), np.concatenate(faces)


def _positions(chemin):
    gltf, binaire = glb_lecture.lire(chemin)
    return glb_lecture.accesseur(gltf, binaire, gltf["meshes"][0]["primitives"][0]["attributes"]["POSITION"])


def test_une_piece_detachee_de_peu_est_rattachee_d_un_bloc_sans_rien_retirer(tmp_path):
    levier = _sphere(0.08, (0.0, 1.0 + 0.025 + 0.08, 0.0), 8, 12)  # 2,5 cm du corps : au-delà du contact du juge
    source = _ecrire(tmp_path / "sujet.glb", [[_fusion(CORPS, levier)]])
    avant = solidite.mesurer(source)["morceaux"]
    assert avant["flottants"] == 1
    p_av = _positions(source)
    image = _image_octets(source)
    source.chmod(0o644)
    rapport = fragments_flottants.rattacher(source, tmp_path / "rattache.glb")
    assert (tmp_path / "rattache.glb").stat().st_mode & 0o777 == source.stat().st_mode & 0o777
    apres = solidite.mesurer(tmp_path / "rattache.glb")["morceaux"]
    p_ap = _positions(tmp_path / "rattache.glb")
    delta = p_ap - p_av
    n_corps = len(CORPS[0])
    _preuve_28("rattacher_levier.json", {"rapport": rapport, "avant": avant, "apres": apres})
    assert rapport["modifie"] is True and rapport["grappes_rattachees"] == 1
    assert apres["flottants"] == 0 and apres["nombre"] == avant["nombre"]   # rien de retiré, la pièce touche
    assert np.allclose(delta[:n_corps], 0.0)                                # le corps ne bouge pas
    assert np.allclose(delta[n_corps:], delta[n_corps], atol=1e-6)         # translation d'un bloc
    assert float(np.linalg.norm(delta[n_corps])) < 0.03
    assert _image_octets(tmp_path / "rattache.glb") == image
    assert len(lecture_maillage(tmp_path / "rattache.glb").faces) == len(lecture_maillage(source).faces)


def lecture_maillage(chemin):
    from juge_3d import maillage
    return maillage.lire(chemin)


def test_un_debris_lointain_n_est_pas_deplace(tmp_path):
    eclat = _sphere(0.04, (0.0, 1.5, 0.0))
    source = _ecrire(tmp_path / "eclat.glb", [[_fusion(CORPS, eclat)]])
    octets = source.read_bytes()
    rapport = fragments_flottants.rattacher(source)
    assert rapport["modifie"] is False and rapport["grappes"][0]["rattachee"] is False
    assert source.read_bytes() == octets


def test_un_debris_part_meme_quand_le_fichier_porte_une_inclusion(tmp_path):
    """Avant le 28/11 : une inclusion dans le corps (disque pris dans le verre d'une lanterne) bloquait tout
    retrait — « les débris ne sont pas séparables d'elles »."""
    dedans = _sphere(0.1, (0.2, 0.1, -0.3))
    eclat = _sphere(0.04, (0.0, 1.5, 0.0))
    source = _ecrire(tmp_path / "ambre.glb", [[_fusion(CORPS, dedans, eclat)]])
    avant = solidite.mesurer(source)["morceaux"]
    assert avant["inclus"] == 1 and avant["flottants"] == 1
    rapport = fragments_flottants.retirer(source, tmp_path / "repare.glb")
    apres = solidite.mesurer(tmp_path / "repare.glb")["morceaux"]
    _preuve_28("retirer_avec_inclusion.json", {"rapport": rapport, "avant": avant, "apres": apres})
    assert rapport["modifie"] is True and rapport["faces_retirees"] == len(eclat[1])
    assert apres["flottants"] == 0 and apres["inclus"] == 1


def test_le_pipeline_rattache_les_pieces_d_un_sujet_unique_seulement(tmp_path):
    levier = _sphere(0.08, (0.0, 1.105, 0.0), 8, 12)
    fichier = _ecrire(tmp_path / "modele_couleurs.glb", [[_fusion(CORPS, levier)]])
    octets = fichier.read_bytes()
    audit: list = []
    pipeline._rattacher_les_pieces({"modele_couleurs": str(fichier)}, None, None, audit, sujet_unique=False)
    assert audit[-1]["skipped"] is True and fichier.read_bytes() == octets
    dense = shutil.copy2(fichier, tmp_path / "modele_couleurs_dense.glb")   # exemplaire dense d'un usage dit
    pipeline._rattacher_les_pieces({"modele_couleurs": str(fichier), "modele_couleurs_dense": str(dense)}, None, None,
                                   audit, sujet_unique=True)
    assert audit[-1]["ok"] is True and audit[-1]["fichiers"]["modele_couleurs"]["modifie"] is True
    assert audit[-1]["fichiers"]["modele_couleurs_dense"]["modifie"] is True
    assert solidite.mesurer(fichier)["morceaux"]["flottants"] == 0
    assert solidite.mesurer(dense)["morceaux"]["flottants"] == 0


def test_la_reduction_garde_les_sommets_d_appui_de_deux_pieces_qui_se_touchent(tmp_path, monkeypatch):
    """Deux pièces à 0,46 % de la diagonale l'une de l'autre (le contact du juge est 0,5 %) : la paire de sommets
    les plus proches survit à la réduction, octet pour octet, et l'écart géométrique des pièces ne grandit pas.
    Contre-épreuve dans le même test : sans appui (sommets fixes retirés), la réduction emporte ces sommets."""
    from scipy.spatial import cKDTree

    d = np.array([0.5, 0.8, 0.3]) / np.linalg.norm([0.5, 0.8, 0.3])
    corps = _sphere(1.0, (0, 0, 0), 60, 120)
    piece = _sphere(0.2, d * (1.0 + 0.0165 + 0.2), 30, 60)
    source = _ecrire(tmp_path / "deux.glb", [[_fusion(corps, piece)]], texture=False)
    budget = (len(corps[1]) + len(piece[1])) // 20

    def ecart(sommets_a, sommets_b):
        return float(cKDTree(sommets_b).query(sommets_a, k=1)[0].min())

    def appui(chemin):
        p = _positions(chemin).astype(np.float64)
        dans_corps = np.abs(np.linalg.norm(p, axis=1) - 1.0) < 1e-4    # les sommets du corps sont sur la sphère unité
        return p[dans_corps], p[~dans_corps]

    pa, pb = appui(source)
    ecart_dense = ecart(pb, pa)
    sorties = {}
    for loi in (True, False):
        if not loi:
            vrai = budget_d_usage._Maillage.contacts

            def sans_appui(self, _vrai=vrai):
                c = dict(_vrai(self))
                c["fixe"] = np.zeros_like(c["fixe"])
                return c
            monkeypatch.setattr(budget_d_usage._Maillage, "contacts", sans_appui)
        r = budget_d_usage.tenir(source, budget, tmp_path / ("r_%s.glb" % loi))
        assert r["atteint"] is True, r
        qa, qb = appui(tmp_path / ("r_%s.glb" % loi))
        sorties[loi] = {"ecart": ecart(qb, qa), "contacts": r["paliers"][-1].get("contacts"),
                        "triangles": r["triangles_apres"]}
    _preuve_28("appui_des_pieces.json", {"ecart_dense": ecart_dense, "avec_appui": sorties[True],
                                       "sans_appui": sorties[False]})
    assert sorties[True]["contacts"][0]["morceaux"] == 2 and sorties[True]["contacts"][0]["paires_en_contact"] == 2
    assert sorties[True]["ecart"] <= ecart_dense * (1 + 1e-6)          # l'appui ne s'écarte pas
    assert sorties[False]["ecart"] > ecart_dense * 1.01                 # contre-épreuve : sans appui, il s'écarte


def test_les_faces_degenerees_d_un_maillage_suivi_ne_comptent_pas_comme_fixes(tmp_path):
    """Pôles soudés d'une sphère UV : 2 × méridiens faces d'aire nulle. Avant le 28/11, elles étaient comptées comme
    « fixes » ET retirées à la récriture : le fichier vérifié dessinait moins que le compte de la réduction et la
    loi refusait d'écrire (« ne dessine pas ce que la réduction a laissé »)."""
    s, f = _sphere(1.0, (0, 0, 0), 40, 80)
    source = _ecrire(tmp_path / "poles.glb", [[(s, f)]], texture=False)
    budget = len(f) // 4
    rapport = budget_d_usage.tenir(source, budget, tmp_path / "jeu.glb")
    assert rapport["paliers"][0]["faces_degenerees_retirees"] == 2 * 80
    assert rapport["modifie"] is True and rapport["atteint"] is True, rapport.get("motif")
    assert rapport["triangles_apres"] == instrument_fichier.mesurer(tmp_path / "jeu.glb")["contenu"]["triangles_dessines"]
    assert rapport["triangles_apres"] <= budget


# ── Réparation du 28/11/2026 après la contre-épreuve ─────────────────────────────────────────────────────────────
#
#   avancement : les lignes du moteur de styles vont sur la sortie standard pendant le cœur (le pont la lit au fil) ;
#   images     : une image identique ne s'écrit qu'une fois dans une scène du moteur « monde » (banc du matin :
#                atelier de luthier refusé pour 32 copies exactes) ;
#   exemplaires: la cote d'un sujet vaut pour UN exemplaire, mesuré parmi les ensembles séparés par du vide ;
#   scène      : tailles lues par chaque entité quand le modèle de langage ne répond pas, scène mise en mètres par
#                son socle (banc du matin : verre et rondelle de citron, écart de cote 5,34).

PREUVES_REPARATION = ROOT / "application" / "output" / "3d" / "juge" / "livraison" / "20261128" / "reparation"


def _preuve_reparation(nom: str, contenu) -> None:
    PREUVES_REPARATION.mkdir(parents=True, exist_ok=True)
    (PREUVES_REPARATION / nom).write_text(json.dumps(contenu, ensure_ascii=False, indent=1, default=str),
                                          encoding="utf-8")


def test_les_lignes_d_avancement_du_moteur_de_styles_vont_sur_la_sortie_standard_pendant_le_coeur(
        tmp_path, monkeypatch, capsys):
    import universal_style_engine

    def coeur(prompt, rid, **o):
        universal_style_engine.dire_avancement("PROGRESS:style:ligne du moteur pendant le cœur")
        return {"ok": False, "error": "faux cœur", "audit_trail": []}
    monkeypatch.setattr(pipeline, "_run_pipeline_core", coeur)
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    pipeline.run_pipeline("un objet", "run_avancement", output_dir=tmp_path / "run_avancement" / "work")
    universal_style_engine.dire_avancement("PROGRESS:style:ligne hors du pipeline")
    sortie = capsys.readouterr()
    assert "PROGRESS:style:ligne du moteur pendant le cœur" in sortie.out
    assert "ligne du moteur pendant le cœur" not in sortie.err
    # hors du pipeline, l'émetteur est rendu : la ligne repart sur la sortie d'erreur (contrat du moteur)
    assert "ligne hors du pipeline" in sortie.err and "ligne hors du pipeline" not in sortie.out


def _scene_a_matieres_partagees():
    from monde import geometrie as g
    from monde.ir import Instance, Noeud, Objet, Partie, Pose, Scene
    # deux teintes d'une même matière (banc du matin : tissu beige et vert sauge, papiers de six couleurs) : leurs
    # cartes de relief et d'aspérité sont les mêmes octets, que trimesh écrit une fois par matériau
    objets = [Objet("chaise_%d" % i, "chaise", [Partie(g.boite(0.4, 0.4, 0.45), "tissu:beige", "assise"),
                                                  Partie(g.sphere(0.1, y=0.6), "tissu:vert_sauge", "boule")],
                    0.4, 0.4, 0.7) for i in range(2)]
    return Scene(Noeud("piece", instances=[Instance(o, Pose(x=float(i))) for i, o in enumerate(objets)]))


def test_une_image_identique_ne_s_ecrit_qu_une_fois_dans_une_scene_du_moteur_monde(tmp_path, monkeypatch):
    from juge_3d import fichier as instrument
    from monde import export_gltf

    stats = export_gltf.exporter(_scene_a_matieres_partagees(), tmp_path / "scene.glb", resolution=32)
    copies = instrument.mesurer(tmp_path / "scene.glb")["poids_mort"]["images_en_double"]["copies_en_trop"]
    # contre-épreuve : sans la loi, trimesh écrit une image par matériau d'objet, mêmes octets
    monkeypatch.setattr(export_gltf, "_une_image_une_fois", lambda chemin: {"modifie": False})
    export_gltf.exporter(_scene_a_matieres_partagees(), tmp_path / "sans_loi.glb", resolution=32)
    copies_sans = instrument.mesurer(tmp_path / "sans_loi.glb")["poids_mort"]["images_en_double"]["copies_en_trop"]
    _preuve_reparation("images_une_fois_scene.json", {"copies_avec_la_loi": copies, "copies_sans_la_loi": copies_sans,
                                                    "allegement": stats.get("allegement")})
    assert copies_sans > 0
    assert copies == 0 and stats["allegement"]["modifie"] is True


def test_la_cote_d_un_exemplaire_met_chaque_exemplaire_a_la_cote(tmp_path):
    groupe = [_sphere(0.5, (x, 0.5, 0), 12, 24) for x in (-1.5, 0.0, 1.5)]
    fichier = _ecrire(tmp_path / "trois.glb", [[g] for g in groupe], texture=False)
    r = echelle_reelle.appliquer(fichier, {"largeur": 0.5}, exemplaires=3)
    largeurs = [float(e[0]) for e in echelle_reelle.ensembles(fichier)]
    _preuve_reparation("exemplaires_a_la_cote.json", {"rapport": r, "largeurs_apres_m": largeurs})
    assert r["modifie"] is True and r["exemplaires"]["ensembles_separes"] == 3
    assert largeurs == pytest.approx([0.5, 0.5, 0.5], rel=1e-3)


def test_des_exemplaires_qui_se_touchent_ne_sont_pas_mis_a_la_cote_et_c_est_dit(tmp_path):
    groupe = [_sphere(0.5, (x, 0.5, 0), 12, 24) for x in (-0.9, 0.0, 0.9)]      # sphères qui se recouvrent
    fichier = _ecrire(tmp_path / "colles.glb", [[g] for g in groupe], texture=False)
    audit: list = []
    pipeline._echelle_et_sol({"modele_couleurs": str(fichier)}, None, None,
                             {**lecture("trois boules", cote_m={"largeur": 0.5}), "exemplaires": 3}, audit)
    etape = next(e for e in audit if e["stage"] == "echelle_reelle")
    assert etape["ok"] is False and "exemplaire" in etape["fichiers"]["modele_couleurs"]["motif"]
    assert etape["exemplaires"] == 3
    # seule la pose au sol a pu toucher le fichier : la largeur du groupe est restée la sienne (3 × 0,9 m de pas)
    assert float(echelle_reelle.etendue(fichier)[0]) == pytest.approx(2.8, rel=1e-3)


def test_le_juge_ne_recoit_pas_la_cote_d_un_exemplaire_pour_le_fichier_entier():
    coeur = ast.unparse(_fonction("_run_pipeline_core"))
    assert "_exemplaires_lus(_lecture_fin) > 1" in coeur
    autres = ast.unparse(_fonction("run_pipeline"))
    assert "_exemplaires_lus(lecture) > 1" in autres


def test_la_scene_prend_les_tailles_lues_par_ses_entites_quand_le_modele_de_langage_ne_repond_pas(tmp_path,
                                                                                                  monkeypatch):
    import scene_orchestrator as so

    verre = _ecrire(tmp_path / "verre.glb", [[_sphere(0.5, (0, 0.5, 0), 12, 24)]], texture=False)
    s, f = _sphere(0.5, (0, 0.5, 0), 12, 24)
    rondelle = _ecrire(tmp_path / "rondelle.glb", [[(s * np.array([1.0, 0.9, 1.0]), f)]], texture=False)
    monkeypatch.setattr(so, "real_heights", lambda a, c: {"actor_m": None, "target_m": None})
    acteur = {"role": "verre", "desc": "un verre", "glb": str(verre),
              "taille_lue": {"cote_m": None, "taille_usuelle_m": {"axe": "hauteur", "min": 0.15, "max": 0.25}}}
    cible = {"role": "rondelle", "desc": "une rondelle", "glb": str(rondelle),
             "taille_lue": {"cote_m": None, "taille_usuelle_m": {"axe": "largeur", "min": 0.01, "max": 0.06}}}
    tailles = so._tailles_de_la_paire(acteur, cible, "une rondelle")
    assert tailles["source"] == "lecture de la demande de chaque entite"
    assert tailles["actor_m"] == pytest.approx((0.15 * 0.25) ** 0.5, rel=1e-3)
    assert tailles["target_m"] == pytest.approx((0.01 * 0.06) ** 0.5 * 0.9, rel=1e-3)   # largeur → hauteur
    # le compositeur garde la cible (le socle) à sa taille générée : la scène entière prend le facteur du socle
    scene = tmp_path / "scene.glb"
    shutil.copy2(rondelle, scene)
    r = so.mettre_la_scene_en_metres(scene, str(rondelle), tailles["target_m"])
    assert r["modifie"] is True
    assert float(echelle_reelle.etendue(scene)[1]) == pytest.approx(tailles["target_m"], rel=1e-3)
    assert so.mettre_la_scene_en_metres(scene, str(rondelle), None)["modifie"] is False


def test_les_tailles_lues_des_entites_du_banc_du_matin_mettent_le_verre_dans_sa_plage():
    """Rejeu sur les vrais fichiers du banc du 28/11 (recipient_liquide) : avec les tailles que chaque entité avait
    lues, la plus grande dimension de la scène est celle du verre et tombe dans la plage plausible du banc."""
    import scene_orchestrator as so

    base = ROOT / "application" / "output" / "3d" / "banc" / "20261128_matin" / "recipient_liquide_t0"
    verre, rondelle = base / "verre" / "modele" / "matieres_couleurs.glb", base / "rondelle" / "modele" / \
        "modele_couleurs_droit.glb"
    if not (verre.is_file() and rondelle.is_file()):
        pytest.skip("fichiers du banc du matin absents")
    lu = {k: json.loads((base / k / "journal" / "lecture.json").read_text(encoding="utf-8")) for k in ("verre",
                                                                                                      "rondelle")}
    h = {k: so.hauteur_reelle_lue(str(p), {"cote_m": lu[k].get("cote_m"),
                                          "taille_usuelle_m": lu[k].get("taille_usuelle_m")})
         for k, p in (("verre", verre), ("rondelle", rondelle))}
    etendue = {k: echelle_reelle.etendue(p) for k, p in (("verre", verre), ("rondelle", rondelle))}
    dims_m = {k: (np.asarray(etendue[k]) * h[k] / float(etendue[k][1])).tolist() for k in h}
    plus_grande = max(max(v) for v in dims_m.values())
    _preuve_reparation("recipient_liquide_tailles_lues.json", {
        "hauteurs_m": h, "dimensions_m": dims_m, "plus_grande_m": plus_grande, "plage_du_banc_m": [0.15, 0.26],
        "sans_les_tailles": {"scene_couleurs_etendue": echelle_reelle.etendue(base / "scene" / "scene_couleurs.glb")
                             .tolist()}})
    assert 0.15 <= plus_grande <= 0.26


def test_demarrage_comfy_ne_bloque_pas_la_sonde_directe(monkeypatch):
    import threading
    import urllib.request
    import comfy_client

    debut = threading.Event()
    terminer = threading.Event()
    fin = threading.Event()
    appels = []

    def demarrage(req, *, timeout):
        appels.append((req.get_method(), req.full_url))
        debut.set()
        try:
            terminer.wait(5)
            raise TimeoutError("pont encore occupé")
        finally:
            fin.set()

    monkeypatch.setattr(urllib.request, "urlopen", demarrage)
    monkeypatch.setattr(comfy_client, "check_comfy_health", lambda: {"online": debut.is_set()})
    try:
        assert pipeline._assurer_comfyui(delai_s=1)
        assert not fin.is_set()
        assert appels == [("POST", "http://127.0.0.1:3001/api/comfyui/start")]
    finally:
        terminer.set()
        assert fin.wait(2)


def test_moteur_de_repli_hunyuan_publie_sa_progression():
    moteur = next(noeud for noeud in ast.walk(_fonction("_run_pipeline_core"))
                  if isinstance(noeud, ast.FunctionDef) and noeud.name == "_run_hunyuan3d_engine")
    assert any(isinstance(appel.func, ast.Name) and appel.func.id == "run_neural_process"
               and any(arg.arg == "timeout" for arg in appel.keywords)
               for appel in ast.walk(moteur) if isinstance(appel, ast.Call))


@pytest.mark.parametrize("classement", [None, {"error": "offline"}, {"ok": False, "tags": {"back": "profil.png"}}])
def test_multivue_ne_deduit_pas_les_angles_de_l_ordre_des_photos(classement):
    assert pipeline._vues_des_images_fournies(["face.png", "profil.png"], classement) == {"front": "face.png"}


def test_multivue_ne_reutilise_pas_la_reference_comme_autre_angle():
    vues = pipeline._vues_des_images_fournies(["face.png", "profil.png"], {
        "ok": True, "tags": {"back": "face.png", "left": "profil.png", "right": "profil.png", "top": "inconnue.png"},
    })
    assert vues == {"front": "face.png", "left": "profil.png"}
