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
    verdicts = json.loads((identite["run_dir"] / "journal" / "identite_verdicts.json").read_text())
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


def test_l_interrupteur_du_tri_vaut_0_par_defaut(monkeypatch):
    monkeypatch.delenv("AURORA_TRI_VISIBILITE", raising=False)
    assert pipeline.decider_tri_visibilite(lecture(voit_au_travers=OPAQUE))["demande"] is False


def test_le_drapeau_est_pose_au_lancement_du_generateur_et_la_paroi_rangee():
    corps = ast.unparse(_fonction("_run_pipeline_core"))
    i_flag = corps.index("_tr_env['AURORA_PAROI_EXTERIEURE'] = '1' if _tri_vis['demande'] else '0'")
    assert i_flag < corps.index("run_neural_process(")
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
    assert audit == [entree] and entree["mesurable"] is False and "BVH source inconnu" in entree["motif"]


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
    assert json.loads((tmp_path / "journal" / "transfert_mouvement.json").read_text())["conclusion"] == "écart médian 2°"


def test_le_bvh_source_est_rendu_par_l_etape_du_mouvement():
    assert "'source_bvh': hymotion_bvh if" in ast.unparse(_fonction("run_motion_bake"))
    corps = ast.unparse(_fonction("_run_pipeline_core"))
    assert "_bvh_source_mouvement = motion_res.get('source_bvh')" in corps
    assert corps.index("_mesurer_transfert_mouvement(") < corps.index("_juge = _juger_la_livraison_mesuree(")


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
