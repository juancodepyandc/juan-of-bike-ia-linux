"""Lanceur du banc : il rejoue la commande d'un utilisateur, range ce que le pipeline annonce et mesure ce qui est livré.

Le pipeline est remplacé ici par un faux processus ; aucune génération, aucun GPU.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from banc_3d import lanceur  # noqa: E402


def _cube_glb(chemin: Path) -> None:
    import trimesh

    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes(trimesh.creation.box(extents=(1, 1, 1)).export(file_type="glb"))


def test_le_corpus_est_lisible_et_chaque_creneau_est_jouable():
    corpus = lanceur.charger_corpus()
    assert corpus["schema"] == "aurora.banc-3d.v1" and len(corpus["creneaux"]) >= 15
    connues = set(corpus["exigences"])
    for creneau in corpus["creneaux"]:
        assert creneau["livrable"] in lanceur.ANIMATION, creneau["id"]
        assert creneau["entree"] in {"texte", "photo", "photos_rendues"}, creneau["id"]
        assert set(creneau["exigences"]) <= connues, creneau["id"]
        assert len(creneau["sujets"]) >= 1


def test_le_sujet_change_a_chaque_tour_et_revient():
    creneau = {"sujets": [{"demande": "a"}, {"demande": "b"}, {"demande": "c"}]}
    assert [lanceur.sujet_du_tour(creneau, t)["demande"] for t in range(4)] == ["a", "b", "c", "a"]


def test_la_commande_est_celle_d_un_utilisateur(tmp_path):
    creneau = {"livrable": "anime"}
    cmd = lanceur.commande(creneau, {"demande": "un lynx qui trotte", "images": ["/p/a.png", "/p/b.png"]},
                           "essai_t0", tmp_path, python="/py")
    assert cmd[:2] == ["/py", str(lanceur.PIPELINE)]
    assert cmd[cmd.index("--prompt") + 1] == "un lynx qui trotte"
    assert cmd[cmd.index("--animation") + 1] == "on" and "--max-precision" in cmd
    assert [cmd[i + 1] for i, v in enumerate(cmd) if v == "--image"] == ["/p/a.png", "/p/b.png"]
    assert lanceur.commande({"livrable": "statique"}, {"demande": "x", "images": []}, "r", tmp_path)[
        lanceur.commande({"livrable": "statique"}, {"demande": "x", "images": []}, "r", tmp_path).index("--animation") + 1] == "off"


def test_l_annonce_du_pipeline_est_sa_derniere_ligne_json():
    sortie = 'PROGRESS:shape:calcul\n{"ok": true, "final_mesh": "/a.glb"}\nbruit\n{"ok": false, "error": "refus"}\n'
    assert lanceur.resultat_du_pipeline(sortie) == {"ok": False, "error": "refus"}
    assert lanceur.resultat_du_pipeline("rien de lisible\n{pas du json") is None


def test_une_photo_absente_n_est_pas_un_succes(tmp_path):
    creneau = {"id": "photo", "entree": "photo", "livrable": "statique", "exigences": [],
               "sujets": [{"images": ["Inputs/banc_3d/absente_%d.jpg" % 0], "demande": "x"}]}
    bilan = lanceur.jouer_un_creneau(creneau, 0, tmp_path, essais=1, delai_s=10)
    assert bilan["ok"] is False and bilan["etat"] == "entree_absente" and "absente" in bilan["erreur"]


@pytest.mark.parametrize("annonce,livre,etat,ok", [
    ({"ok": True, "final_mesh": "x"}, True, "annonce_ok", True),
    ({"ok": False, "error": "porte: refus"}, True, "annonce_refus", False),
    ({"ok": True}, False, "annonce_ok", False),          # annoncé réussi mais rien de livré : pas un succès
    (None, False, "sans_annonce", False),
])
def test_le_bilan_distingue_ce_qui_est_annonce_de_ce_qui_est_livre(tmp_path, monkeypatch, annonce, livre, etat, ok):
    creneau = {"id": "objet", "entree": "texte", "livrable": "statique", "exigences": ["volume_ferme"],
               "sujets": [{"demande": "un objet"}]}

    def faux_pipeline(cmd, **options):
        run = Path(cmd[cmd.index("--output-dir") + 1]) / cmd[cmd.index("--run-id") + 1]
        if livre:
            _cube_glb(run / "modele" / "modele_couleurs.glb")
        assert options["env"]["AURORA_PERFECTION_ESSAIS"] == "2"
        sortie = "PROGRESS:shape:ok\n" + (json.dumps(annonce) if annonce is not None else "plantage")
        return subprocess.CompletedProcess(cmd, 0 if annonce else 1, sortie, "")

    monkeypatch.setattr(lanceur.subprocess, "run", faux_pipeline)
    monkeypatch.setattr(lanceur, "planche", lambda glb, sortie, cote=640: {"ok": True, "planche": str(sortie)})
    bilan = lanceur.jouer_un_creneau(creneau, 0, tmp_path, essais=2, delai_s=10)
    assert bilan["etat"] == etat and bilan["ok"] is ok
    if livre:
        assert bilan["verdict"]["verdict"] == "accepte"
        assert bilan["verdict"]["exigences"] == {"statique": {"volume_ferme": "tenue"}}
        assert bilan["modele_principal"].endswith("modele/modele_couleurs.glb") and bilan["fichier_anime"] is None
        assert (tmp_path / "objet_t0" / "banc_verdict.json").is_file()
    else:
        assert bilan["verdict"]["verdict"] == "refuse" and "aucun modèle livré" in bilan["verdict"]["resume"]
    assert json.loads((tmp_path / "objet_t0_resultat.json").read_text(encoding="utf-8")) == annonce


def test_rejuger_remesure_sans_rien_generer(tmp_path, monkeypatch):
    def interdit(*_, **__):
        raise AssertionError("rejuger ne lance aucun pipeline")

    monkeypatch.setattr(lanceur.subprocess, "run", interdit)
    monkeypatch.setattr(lanceur, "planche", lambda glb, sortie, cote=640: {"ok": True})
    _cube_glb(tmp_path / "objet_t0" / "modele" / "modele_couleurs.glb")
    (tmp_path / "objet_t0_bilan.json").write_text(json.dumps(
        {"creneau": "objet_multi_matieres", "run_id": "objet_t0", "tour": 0, "etat": "annonce_ok", "mesures": {}}),
        encoding="utf-8")
    bilans = lanceur.rejuger(tmp_path, lanceur.charger_corpus())
    etats = bilans[0]["verdict"]["exigences"]["statique"]
    assert len(bilans) == 1 and etats["volume_ferme"] == "tenue" and etats["sans_fragment"] == "tenue"
    # un cube nu n'a ni matières par zone ni transparence : l'exigence du créneau est manquée, et c'est dit
    assert bilans[0]["verdict"]["verdict"] == "refuse" and etats["matieres_par_zone"] == "manquee"
    relu = json.loads((tmp_path / "objet_t0_bilan.json").read_text(encoding="utf-8"))
    assert relu["verdict"]["exigences"]["statique"]["volume_ferme"] == "tenue"


def test_le_contexte_donne_au_verdict_la_reference_detouree_la_verite_et_sa_cote(tmp_path):
    from PIL import Image

    run = tmp_path / "objet_t0"
    _cube_glb(run / "modele" / "modele_couleurs.glb")
    (run / "reference").mkdir(parents=True)
    Image.new("RGB", (8, 8), (200, 10, 10)).save(run / "reference" / "face.png")          # fond plein : pas de silhouette
    livres = lanceur.fichiers_livres(run)
    creneau = {"id": "objet", "exigences": [], "attentes": {"squelette_attendu": "humanoide"}}
    contexte = lanceur.contexte_du_creneau(run, creneau, livres)
    assert contexte == {"squelette_attendu": "humanoide"}
    detouree = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    detouree.paste((200, 10, 10, 255), (2, 2, 6, 6))
    detouree.save(run / "reference" / "objet_t0_mesh_volume_vue_face.png")
    _cube_glb(tmp_path / "_entrees" / "objet_t0" / "verite.glb")
    contexte = lanceur.contexte_du_creneau(run, creneau, lanceur.fichiers_livres(run))
    assert contexte["reference"].endswith("_vue_face.png") and contexte["verite"].endswith("verite.glb")
    assert contexte["plus_grande_dimension_m"] > 0
    assert contexte["cote_m"] == {"hauteur": lanceur.hauteur_de_la_verite(tmp_path / "_entrees" / "objet_t0" / "verite.glb")}


def test_la_demande_du_banc_annonce_la_hauteur_que_le_juge_exige():
    """Des photos rendues ne montrent pas l'échelle : la demande dit la hauteur, la lecture la valide comme cote, et
    c'est cette même valeur que le contexte du juge attend."""
    import lecture_demande

    demande = lanceur.demande_verite(0.827)
    assert demande.startswith(lanceur.DEMANDE_VERITE) and "82,7 cm" in demande
    cote, raison = lecture_demande._valider_cote(
        {"valeur": "82,7", "unite": "cm", "axe": "hauteur", "justification": "haut de 82,7 cm"}, demande)
    assert cote == {"hauteur": 0.827} and not raison


def test_un_verrou_orphelin_ne_bloque_pas_et_un_verrou_vivant_si(tmp_path, monkeypatch):
    import os

    monkeypatch.setattr(lanceur, "charger_corpus", lambda: {"creneaux": []})
    (tmp_path / "banc.verrou").write_text("999999999", encoding="utf-8")       # aucun processus ne porte ce numéro
    assert lanceur.main(["--sortie", str(tmp_path)]) == 0
    assert not (tmp_path / "banc.verrou").exists()
    (tmp_path / "banc.verrou").write_text(str(os.getpid()), encoding="utf-8")   # ce processus-ci est bien vivant
    assert lanceur.main(["--sortie", str(tmp_path)]) == 2


def test_une_scene_a_plusieurs_sujets_est_trouvee_dans_son_dossier(tmp_path):
    run = tmp_path / "duo_t0"
    _cube_glb(run / "scene" / "scene_couleurs.glb")
    _cube_glb(run / "scene" / "scene_geometrie.glb")
    _cube_glb(run / "premier" / "modele" / "modele_couleurs.glb")
    livres = lanceur.fichiers_livres(run)
    assert lanceur._modele_principal(livres).endswith("scene/scene_couleurs.glb")


def test_synthese_du_banc_compte_separement_annonces_verdicts_et_rendus():
    bilans = [
        {"creneau": "a", "etat": "annonce_ok", "verdict": {"verdict": "refuse"}},
        {"creneau": "b", "etat": "annonce_ok", "verdict": {"verdict": "accepte"}},
        {"creneau": "c", "etat": "annonce_refus", "verdict": {"verdict": "accepte"},
         "mesures": {"planche": {"ok": True}}},
        {"creneau": "d", "verdict": {"verdict": "incomplet"}},
        {"creneau": "e"},
    ]
    synthese = lanceur.synthese_du_banc(bilans, tour=1)
    assert synthese["annonces_ok"] == 2
    assert synthese["acceptes_et_rendus"] == 1
    assert synthese["verdicts"] == {"accepte": 2, "refuse": 1, "incomplet": 1, "non_mesure": 1}
