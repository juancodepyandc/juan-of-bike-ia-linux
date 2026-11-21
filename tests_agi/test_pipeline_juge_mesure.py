"""Le pipeline confie la décision de livraison au juge mesuré : ce qu'il lui passe, et ce qu'il fait d'une panne."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "application" / "python-services"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import aurora_3d_pipeline as pipeline  # noqa: E402
import juge_livraison  # noqa: E402
from juge_3d import seuils  # noqa: E402
from test_fragments_flottants import CORPS, ECLAT, _ecrire, _fusion  # noqa: E402


@pytest.fixture(autouse=True)
def isole(monkeypatch, tmp_path):
    monkeypatch.setattr(seuils, "ETAT", tmp_path / "cliquet_de_test.json")
    monkeypatch.delenv("AURORA_JUGE_MESURE", raising=False)


def _juger(tmp_path, statique, anime=None, **options):
    audit = []
    base = dict(run_id="run", output_dir=tmp_path / "run", audit=audit, etre_vivant=True, sujet_unique=True,
                mouvement_demande=False, kind="object")
    base.update(options)
    (tmp_path / "run").mkdir(exist_ok=True)
    return pipeline._juger_la_livraison_mesuree(None, statique, anime, None, **base), audit


def test_un_volume_propre_est_accepte_et_le_verdict_est_ecrit_dans_le_run(tmp_path):
    modele = _ecrire(tmp_path / "modele.glb", [[_fusion(CORPS, ECLAT)]], texture=False)
    rapport, audit = _juger(tmp_path, modele)
    assert rapport["verdict"] == "accepte" and rapport["decide"] is True and rapport["mode"] == "decide"
    assert rapport["exigences"] == ["fichier_valide", "sans_fragment", "volume_ferme"]
    fragments = next(x for x in rapport["reparations"] if x["reparation"] == "fragments_flottants")
    assert fragments["modifie"] is True                            # l'éclat a été retiré avant le jugement
    journal = tmp_path / "run" / "journal" / "verdict_mesure.json"
    assert json.loads(journal.read_text(encoding="utf-8"))["verdict"] == "accepte"
    etape = next(e for e in audit if e["stage"] == "juge_mesure")
    assert etape["ok"] is True and etape["verdict"] == "accepte" and etape["journal"] == str(journal)


def test_une_feuille_est_refusee_pour_un_etre_vivant_et_merite_un_autre_tirage(tmp_path):
    x, y = np.meshgrid(np.linspace(-1, 1, 40), np.linspace(-1, 1, 40), indexing="ij")
    sommets = np.stack([x, y, 0.2 * np.sin(3 * x) * np.cos(2 * y)], axis=-1).reshape(-1, 3)
    faces = np.asarray([(i * 40 + j, i * 40 + j + 1, (i + 1) * 40 + j + 1) for i in range(39) for j in range(39)]
                       + [(i * 40 + j, (i + 1) * 40 + j + 1, (i + 1) * 40 + j) for i in range(39) for j in range(39)])
    feuille = _ecrire(tmp_path / "feuille.glb", [[(sommets, faces)]], texture=False)
    rapport, audit = _juger(tmp_path, feuille)
    assert rapport["verdict"] == "refuse" and rapport["decide"] is True and rapport["regenerable"] is True
    assert "solidite.est_un_volume" in {m["cle"] for m in rapport["manques"]}
    assert next(e for e in audit if e["stage"] == "juge_mesure")["ok"] is False


def test_la_forme_lue_a_l_etape_du_volume_dispense_un_objet_mince_d_etre_un_volume(tmp_path):
    modele = _ecrire(tmp_path / "modele.glb", [[CORPS]], texture=False)
    audit = [{"stage": "volume_mesure", "attente": {"forme": "plaque", "source": "vision"}}]
    rapport, _ = _juger(tmp_path, modele, etre_vivant=False, audit=audit)
    assert "volume_ferme" not in rapport["exigences"]
    rapport, _ = _juger(tmp_path, modele, etre_vivant=False, audit=[])
    assert "volume_ferme" in rapport["exigences"]                    # sans raison de croire le sujet mince


def test_un_fichier_anime_fait_exiger_le_rig_et_un_humanoide_ses_doigts_et_son_visage(tmp_path, monkeypatch):
    vu = {}

    def faux(statique, anime, exigences, contexte=None, **k):
        vu.update(statique=statique, anime=anime, exigences=exigences, contexte=contexte)
        return {"verdict": "accepte", "resume": "", "manques": [], "non_jugees": [], "regenerable": False,
                "controles_manques": 0}

    monkeypatch.setattr(juge_livraison, "juger_la_livraison", faux)
    modele = _ecrire(tmp_path / "modele.glb", [[CORPS]], texture=False)
    _juger(tmp_path, modele, anime=str(modele), mouvement_demande=True, kind="humanoid")
    assert vu["anime"] == str(modele) and vu["exigences"][-2:] == ["rig_complet", "mouvement_juste"]
    assert vu["contexte"] == {"squelette_attendu": "humanoide", "doigts_attendus": True, "visage_attendu": True}
    _juger(tmp_path, modele, anime=None, kind="humanoid")
    assert vu["anime"] is None and "rig_complet" not in vu["exigences"]


def test_une_panne_du_juge_est_dite_et_ne_decide_rien(tmp_path, monkeypatch):
    def panne(*a, **k):
        raise RuntimeError("instrument cassé")

    monkeypatch.setattr(juge_livraison, "juger_la_livraison", panne)
    modele = _ecrire(tmp_path / "modele.glb", [[CORPS]], texture=False)
    rapport, audit = _juger(tmp_path, modele)
    assert rapport["verdict"] == "refuse" and rapport["panne"] is True and rapport["decide"] is False
    assert "instrument cassé" in rapport["resume"]
    assert next(e for e in audit if e["stage"] == "juge_mesure")["ok"] is False


@pytest.mark.parametrize("mode,decide", [("decide", True), ("avis", False)])
def test_le_mode_dit_si_le_verdict_decide(tmp_path, monkeypatch, mode, decide):
    monkeypatch.setenv("AURORA_JUGE_MESURE", mode)
    modele = _ecrire(tmp_path / "modele.glb", [[CORPS]], texture=False)
    rapport, _ = _juger(tmp_path, modele)
    assert rapport["decide"] is decide and rapport["mode"] == mode


def test_le_juge_se_coupe_entierement(tmp_path, monkeypatch):
    monkeypatch.setenv("AURORA_JUGE_MESURE", "0")
    modele = _ecrire(tmp_path / "modele.glb", [[CORPS]], texture=False)
    rapport, audit = _juger(tmp_path, modele)
    assert rapport is None and audit == []


def test_la_cote_de_la_demande_est_appliquee_aux_fichiers_livres_puis_jugee(tmp_path):
    import echelle_reelle

    couleurs = _ecrire(tmp_path / "modele_couleurs.glb", [[CORPS]], texture=False)
    geometrie = _ecrire(tmp_path / "modele_geometrie.glb", [[CORPS]], texture=False)
    audit = []
    pipeline._mettre_a_la_cote({"modele_couleurs": str(couleurs), "modele_geometrie": str(geometrie)}, None, None,
                               {"hauteur": 0.15}, audit)
    etape = next(e for e in audit if e["stage"] == "echelle_reelle")
    assert etape["ok"] is True and set(etape["fichiers"]) == {"modele_couleurs", "modele_geometrie"}
    assert echelle_reelle.etendue(couleurs)[1] == pytest.approx(0.15, rel=1e-4)
    assert echelle_reelle.etendue(geometrie)[1] == pytest.approx(0.15, rel=1e-4)
    rapport, _ = _juger(tmp_path, couleurs, cote_m={"hauteur": 0.15})
    assert "echelle_reelle" in rapport["exigences"] and rapport["verdict"] == "accepte"
    rapport, _ = _juger(tmp_path, couleurs, cote_m={"hauteur": 0.30})
    assert rapport["verdict"] == "refuse" and rapport["regenerable"] is False     # une échelle fausse ne se tire pas au sort


def test_la_reference_est_cherchee_la_ou_la_livraison_l_a_rangee(tmp_path, monkeypatch):
    from PIL import Image

    run = tmp_path / "run"
    (run / "reference").mkdir(parents=True)
    detouree = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    detouree.paste((200, 30, 30, 255), (8, 8, 24, 24))
    detouree.save(run / "reference" / "face.png")
    vu = {}

    def faux(statique, anime, exigences, contexte=None, **k):
        vu.update(exigences=exigences, contexte=contexte)
        return {"verdict": "accepte", "resume": "", "manques": [], "non_jugees": [], "regenerable": False,
                "controles_manques": 0}

    monkeypatch.setattr(juge_livraison, "juger_la_livraison", faux)
    modele = _ecrire(tmp_path / "modele.glb", [[CORPS]], texture=False)
    audit = []
    # le chemin de travail de la référence n'existe plus : elle a été déplacée dans la livraison
    pipeline._juger_la_livraison_mesuree(None, modele, None, tmp_path / "travail" / "run_reference.png", run_id="run",
                                         output_dir=run, audit=audit, etre_vivant=True, sujet_unique=True,
                                         mouvement_demande=False, kind="object")
    assert "fidelite_reference" in vu["exigences"]
    assert vu["contexte"]["reference"] == str(run / "reference" / "face.png")
    assert not [e for e in audit if e["stage"] == "juge_reference"]


def test_une_reference_introuvable_est_dite_dans_l_audit(tmp_path, monkeypatch):
    monkeypatch.setattr(juge_livraison, "juger_la_livraison", lambda *a, **k: {
        "verdict": "accepte", "resume": "", "manques": [], "non_jugees": [], "regenerable": False, "controles_manques": 0})
    modele = _ecrire(tmp_path / "modele.glb", [[CORPS]], texture=False)
    (tmp_path / "run").mkdir()
    audit = []
    pipeline._juger_la_livraison_mesuree(None, modele, None, None, run_id="run", output_dir=tmp_path / "run",
                                         audit=audit, etre_vivant=True, sujet_unique=True, mouvement_demande=False,
                                         kind="object")
    etape = next(e for e in audit if e["stage"] == "juge_reference")
    assert etape["ok"] is False and "référence" in etape["motif"]


def test_une_echelle_estimee_est_appliquee_et_dite_estimee(tmp_path):
    import echelle_reelle

    couleurs = _ecrire(tmp_path / "modele_couleurs.glb", [[CORPS]], texture=False)
    audit = []
    pipeline._mettre_a_la_cote({"modele_couleurs": str(couleurs)}, None, None, {"hauteur": 0.335}, audit,
                               estimee={"axe": "hauteur", "min": 0.25, "max": 0.45})
    etape = next(e for e in audit if e["stage"] == "echelle_reelle")
    assert etape["ok"] is True and etape["estimee"] == {"axe": "hauteur", "min": 0.25, "max": 0.45}
    assert echelle_reelle.etendue(couleurs)[1] == pytest.approx(0.335, rel=1e-4)


@pytest.mark.parametrize("choix,attendu", [
    ("auto", ("trellis", "hunyuan3d")), (None, ("trellis", "hunyuan3d")), ("trellis", ("trellis", "hunyuan3d")),
    ("hunyuan3d", ("hunyuan3d", "trellis")), ("hunyuanworld", ("hunyuan3d", "trellis")),
])
def test_le_moteur_de_forme_ne_depend_que_d_une_demande_explicite(choix, attendu):
    assert pipeline.moteurs_de_forme(choix) == attendu


def test_aucun_mot_de_la_demande_ne_choisit_le_moteur_de_forme():
    """Banc du 21/11/2026 : « camion », « voiture », « machine », « car » (dans « carafe ») envoyaient vers un
    moteur dont la sortie était une plaque en lambeaux."""
    import inspect

    source = inspect.getsource(pipeline._run_pipeline_core)
    assert "_is_tech_or_planar" not in source and "_is_character_or_figurine" not in source
    assert "moteurs_de_forme(_engine_choice)" in source
