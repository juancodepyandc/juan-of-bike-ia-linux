"""Le juge mesuré au bout du pipeline : exigences déduites de la demande, réparation, décision."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import juge_livraison  # noqa: E402
from juge_3d import seuils, verdict  # noqa: E402
from test_fragments_flottants import CORPS, ECLAT, _ecrire, _fusion  # noqa: E402


@pytest.fixture(autouse=True)
def cliquet_a_part(monkeypatch, tmp_path):
    """Aucun test n'écrit dans le cliquet réel."""
    monkeypatch.setattr(seuils, "ETAT", tmp_path / "cliquet_de_test.json")
    return tmp_path / "cliquet_de_test.json"


def test_les_exigences_viennent_des_faits_de_la_demande():
    exigences, contexte = juge_livraison.exigences_de_la_demande(
        sujet_unique=True, forme_attendue="volume", texture=True, reference="ref.png", fichier_anime=False)
    assert exigences == ["fichier_valide", "sans_fragment", "volume_ferme", "texture_360", "fidelite_reference"]
    assert contexte == {"reference": "ref.png"}
    exigences, contexte = juge_livraison.exigences_de_la_demande(
        sujet_unique=False, forme_attendue="plaque", texture=False, reference=None, fichier_anime=True,
        mouvement_demande=True, squelette_attendu="humanoide", cote_m={"hauteur": 0.15})
    assert exigences == ["fichier_valide", "rig_complet", "mouvement_juste", "echelle_reelle"]
    assert contexte == {"squelette_attendu": "humanoide", "doigts_attendus": True, "visage_attendu": True,
                        "cote_m": {"hauteur": 0.15}}
    # une forme inconnue n'exige pas un volume ; un quadrupède n'attend ni doigts ni visage humain
    exigences, contexte = juge_livraison.exigences_de_la_demande(
        sujet_unique=True, forme_attendue="inconnue", texture=False, reference=None, fichier_anime=True,
        squelette_attendu="quadrupede")
    assert "volume_ferme" not in exigences and contexte == {"squelette_attendu": "quadrupede"}


def test_un_fragment_est_retire_avant_le_jugement_et_la_livraison_acceptee_nourrit_le_cliquet(tmp_path, cliquet_a_part):
    modele = _ecrire(tmp_path / "modele.glb", [[_fusion(CORPS, ECLAT)]])
    dits = []
    r = juge_livraison.juger_la_livraison(modele, None, ["fichier_valide", "sans_fragment", "volume_ferme"],
                                          journal=tmp_path / "journal" / "verdict_mesure.json", dire=dits.append)
    assert r["verdict"] == "accepte" and r["manques"] == [] and r["regenerable"] is False
    fragments = next(x for x in r["reparations"] if x["reparation"] == "fragments_flottants")
    assert fragments["modifie"] is True and fragments["fragments_flottants"] == 1
    assert any("fragment" in d for d in dits)
    assert r["etats"] == {"statique": {"fichier_valide": "tenue", "sans_fragment": "tenue", "volume_ferme": "tenue"}}
    journal = json.loads((tmp_path / "journal" / "verdict_mesure.json").read_text(encoding="utf-8"))
    assert journal["verdict"] == "accepte" and "detail" in journal
    assert "solidite.interieur_visible" in json.loads(cliquet_a_part.read_text(encoding="utf-8"))["echantillons"]


def test_sans_reparation_le_fragment_fait_refuser_et_un_refus_ne_nourrit_rien(tmp_path, cliquet_a_part):
    modele = _ecrire(tmp_path / "modele.glb", [[_fusion(CORPS, ECLAT)]])
    r = juge_livraison.juger_la_livraison(modele, None, ["sans_fragment"], reparer=False)
    assert r["verdict"] == "refuse" and r["controles_manques"] == 1
    assert r["manques"][0]["cle"] == "solidite.fragments_flottants" and r["manques"][0]["instrument"] == "solidite"
    assert r["regenerable"] is True                      # un autre tirage peut ne pas laisser d'éclat
    assert not cliquet_a_part.exists()


def test_un_fichier_livre_est_allege_de_ses_images_inutilisees_avant_le_jugement(tmp_path):
    from test_fichier_allege import _glb, _image

    couleur = _image(1)
    modele = _glb(tmp_path / "modele.glb", [couleur, _image(2, 30000), couleur],
                  [{"source": 0}, {"source": 1}, {"source": 2}],
                  [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 2}}}])
    avant = modele.stat().st_size
    dits = []
    r = juge_livraison.juger_la_livraison(modele, None, ["fichier_valide"], dire=dits.append)
    allege = next(x for x in r["reparations"] if x["reparation"] == "fichier_allege")
    assert allege["modifie"] is True and allege["fichier"] == "statique"
    assert allege["octets"]["avant"] == avant and allege["octets"]["apres"] < avant and modele.stat().st_size < avant
    # la même passe nomme ce qui n'avait pas de nom (le texte du fichier grandit de quelques octets)
    nomme = next(x for x in r["reparations"] if x["reparation"] == "fichier_nomme")
    assert nomme["modifie"] is True and nomme["nommes"]["materials"] == ["matiere_0"]
    assert any("allégé" in d for d in dits)
    # sans réparation, le fichier n'est pas touché
    intact = _glb(tmp_path / "intact.glb", [couleur, _image(2, 30000)], [{"source": 0}, {"source": 1}],
                  [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}])
    octets = intact.read_bytes()
    assert juge_livraison.juger_la_livraison(intact, None, ["fichier_valide"], reparer=False)["reparations"] == []
    assert intact.read_bytes() == octets


def _faux_verdict(instruments):
    def juger(statique, anime, exigences, **k):
        manques = [{"fichier": "anime", "exigence": "x", "cle": i + ".x", "instrument": i, "statut": "manque"}
                   for i in instruments]
        return {"verdict": "refuse" if manques else "accepte", "resume": "", "manques": manques, "non_jugees": [],
                "fichiers": {}}
    return juger


@pytest.mark.parametrize("instruments,attendu", [
    (["fidelite"], True), (["solidite", "texture"], True), (["matiere"], False), (["transparence"], False),
    (["echelle"], False),                   # une échelle fausse ne se tire pas au sort
    (["rig"], False),                       # un rig qui déchire déchirera au tirage suivant
    (["fidelite", "rig"], False),           # regénérer ne lèverait pas le défaut du système
    ([], False),
])
def test_un_refus_ne_merite_un_autre_tirage_que_si_tout_ce_qui_manque_depend_du_tirage(monkeypatch, instruments, attendu):
    monkeypatch.setattr(verdict, "juger_une_livraison", _faux_verdict(instruments))
    r = juge_livraison.juger_la_livraison("a.glb", "b.glb", ["rig_complet"], reparer=False)
    assert r["regenerable"] is attendu and r["controles_manques"] == len(instruments)


def test_la_reference_detouree_est_rendue_telle_quelle_ou_detouree_par_l_outil_du_pipeline(tmp_path, monkeypatch):
    import volume_multivues

    detouree = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    detouree.paste((200, 30, 30, 255), (4, 4, 12, 12))
    detouree.save(tmp_path / "deja.png")
    assert juge_livraison.reference_detouree(tmp_path / "deja.png", tmp_path / "x.png") == (str(tmp_path / "deja.png"), None)
    Image.new("RGB", (16, 16), (240, 240, 240)).save(tmp_path / "pleine.png")
    monkeypatch.setattr(volume_multivues, "detourer", lambda chemin: detouree)
    rendu, motif = juge_livraison.reference_detouree(tmp_path / "pleine.png", tmp_path / "reference" / "face_detouree.png")
    assert rendu == str(tmp_path / "reference" / "face_detouree.png") and motif is None
    assert Image.open(rendu).mode == "RGBA"


def test_une_reference_sans_silhouette_rend_son_motif(tmp_path, monkeypatch):
    import volume_multivues

    Image.new("RGB", (16, 16), (240, 240, 240)).save(tmp_path / "pleine.png")
    monkeypatch.setattr(volume_multivues, "detourer", lambda chemin: Image.new("RGBA", (16, 16), (9, 9, 9, 255)))
    assert juge_livraison.reference_detouree(tmp_path / "pleine.png", tmp_path / "y.png") == (
        None, "le détourage n'a rien séparé du fond")

    def panne(chemin):
        raise RuntimeError("modèle de détourage absent")

    monkeypatch.setattr(volume_multivues, "detourer", panne)
    chemin, motif = juge_livraison.reference_detouree(tmp_path / "pleine.png", tmp_path / "z.png")
    assert chemin is None and "modèle de détourage absent" in motif
    assert juge_livraison.reference_detouree(None, tmp_path / "z.png") == (None, "aucune image de référence")
    chemin, motif = juge_livraison.reference_detouree(tmp_path / "absente.png", tmp_path / "z.png")
    assert chemin is None and "introuvable" in motif


def test_les_usages_dits_par_la_demande_deviennent_des_exigences():
    assert juge_livraison.exigences_d_usage([{"usage": "impression", "justification": "a imprimer"},
                                             {"usage": "web"}, {"usage": "jeu"}, {"usage": "impression"}]) == [
        "imprimable", "pret_jeu"]
    assert juge_livraison.exigences_d_usage(None) == []
    exigences, _ = juge_livraison.exigences_de_la_demande(
        sujet_unique=True, forme_attendue="volume", texture=False, reference=None, fichier_anime=False,
        usages=[{"usage": "film"}])
    assert exigences[-1] == "pret_film"


def test_une_scene_ou_un_assemblage_passent_aussi_devant_le_juge():
    exigences, contexte = juge_livraison.exigences_d_une_autre_voie(scene=True, assemblage=False)
    assert exigences == ["fichier_valide", "scene_coherente"] and contexte == {}
    exigences, contexte = juge_livraison.exigences_d_une_autre_voie(
        scene=False, assemblage=True, cote_m={"largeur": 0.2}, usages=[{"usage": "impression"}])
    assert exigences == ["fichier_valide", "mecanisme_juste", "echelle_reelle", "imprimable"]
    assert contexte == {"cote_m": {"largeur": 0.2}}
