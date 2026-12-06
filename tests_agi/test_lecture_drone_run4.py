"""Run réel n° 4 du drone (05/12/2026) : quatre bras déclarés contre les flancs du châssis, tours 2 et 3 identiques,
4e tour perdu sur un délai dépassé.

Lois vérifiées :
- couronnes_rayonnantes : des pièces rayonnantes posées contre les flancs d'une même pièce partent de son centre en
  couronne régulière (bras en X), et la loi du jeu des rotors s'applique à cette couronne ;
- le départ des bras contourne l'empreinte réelle des pièces posées sur la même face, alignées sur un bord comprises ;
- les écarts nomment les exemplaires (« helice n° 1 … et helice n° 3 … »), pas « helice et helice » ;
- une lecture revenue inchangée après un écart reçoit un remède chiffré, pas le même constat ;
- un délai dépassé du modèle relance une fois le même tour, sans le compter dans les réparations.
"""
from __future__ import annotations

import copy
import io
import json
import math
import socket
import sys
import urllib.error
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

np = pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application import engineering_requirements as exigences  # noqa: E402
from application.engineering_assembly_pipeline import calculer, verifier_fidele  # noqa: E402
from application.engineering_composants import jeu_rotor  # noqa: E402

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "lecture_drone_run4_bras_lateraux.json").read_text(encoding="utf-8"))


def _sans_radial(lecture: dict) -> dict:
    """La même lecture sans la déclaration rayonnante : bras contre les flancs, hélices serrées (axes à 100 mm)."""
    lecture = copy.deepcopy(lecture)
    for p in lecture["pieces"]:
        if isinstance(p.get("position"), dict):
            p["position"].pop("radial", None)
    return lecture


@pytest.fixture(scope="module")
def drone():
    return calculer(copy.deepcopy(FIXTURE["lecture"]))


def test_bras_lateraux_rayonnent_en_X_et_drone_conforme(drone):
    r = drone
    rates = {k: v.get("ok") for k, v in r["controles"].items() if isinstance(v, dict) and v.get("ok") is not True}
    assert not rates, rates
    bras = [p for p in r["pieces"].values() if p.id.startswith("bras_")]
    assert sorted(round(p.orientation_deg % 360) for p in bras) == [45, 135, 225, 315]
    centre = np.asarray(r["pieces"]["chassis_central"].centre, dtype=float)[:2]
    helices = [p for p in r["pieces"].values() if p.categorie == "helice"]
    assert len(helices) == 4
    rayons = [float(np.linalg.norm(np.asarray(h.centre, dtype=float)[:2] - centre)) for h in helices]
    assert max(rayons) - min(rayons) < 0.1                      # couronne régulière
    D = helices[0].dims[0]
    voisins = 2.0 * rayons[0] * math.sin(math.pi / 4)
    assert voisins >= D + jeu_rotor(D) - 1e-6                    # loi du jeu des rotors appliquée à la couronne
    assert any("couronne régulière" in str(d.get("decision")) for d in r["decisions"])


def test_bras_partent_hors_de_la_batterie_alignee_sur_un_bord(drone):
    """La batterie « x max » occupe le bord du dessus : les bras qui y rayonnent la contournent (aucune collision)."""
    r = drone
    assert not r["controles"]["interferences"]["collisions"]
    assert r["controles"]["pieces_fixees"]["ok"] is True


def test_ecarts_nomment_les_exemplaires_et_remede_chiffre():
    lecture = _sans_radial(FIXTURE["lecture"])
    verifier = verifier_fidele(FIXTURE.get("demande", ""))
    ecart = verifier(copy.deepcopy(lecture))
    assert ecart and "helice et helice" not in ecart
    assert "helice n° 1 (centre en x=" in ecart and "helice n° 3" in ecart
    remede = verifier.remede(copy.deepcopy(lecture))
    assert remede and "45°, 135°, 225°, 315°" in remede and "(bras en X)" in remede
    D = 254.0
    rho = math.ceil((D + jeu_rotor(D)) / (2.0 * math.sin(math.pi / 4)))
    assert f"au moins {rho} mm du centre" in remede
    assert f"d'au moins {math.ceil(D + jeu_rotor(D))} mm" in remede and "aujourd'hui 100 mm" in remede


def test_lecture_repetee_recoit_le_remede_et_pas_le_meme_constat():
    lecture = {"titre": "t", "pieces": [{"id": "a", "forme": "bloc", "dimensions_mm": [10, 10, 10]}], "liaisons": []}
    envoyes: list[list[dict]] = []

    def interroger(messages):
        envoyes.append(messages)
        return json.dumps(lecture)

    constat = "helice n° 1 et helice n° 3 se pénètrent"

    def verifier(_):
        return constat
    verifier.remede = lambda _: "place les 4 helice en couronne régulière : orientations radiales à 45°, 135°, 225°, 315°"
    journal: list[dict] = []
    r = exigences.lire_exigences("un drone", interroger=interroger, verifier=verifier, reparations=2, journal=journal)
    assert r["ok"] is False and len(envoyes) == 3
    premier, second = envoyes[1][-1]["content"], envoyes[2][-1]["content"]
    assert constat in premier and "remède" not in premier          # 1er écart : le constat
    assert "45°, 135°, 225°, 315°" in second and constat not in second   # lecture répétée : le remède chiffré
    assert journal[1].get("remede")


def test_lecture_inchangee_meme_si_le_message_differe_est_vue_comme_repetee():
    lecture = {"titre": "t", "pieces": [{"id": "a", "forme": "bloc", "dimensions_mm": [10, 10, 10]}], "liaisons": []}
    envoyes: list[list[dict]] = []
    messages_ecart = iter(["écart A", "écart B", "écart C"])

    def interroger(messages):
        envoyes.append(messages)
        return json.dumps(lecture)

    def verifier(_):
        return next(messages_ecart)
    verifier.remede = lambda _: "déplace a de 12 mm vers « droite »"
    exigences.lire_exigences("x", interroger=interroger, verifier=verifier, reparations=2)
    assert len(envoyes) == 3 and "écart A" in envoyes[1][-1]["content"]
    assert "12 mm" in envoyes[2][-1]["content"] and "écart B" not in envoyes[2][-1]["content"]


class _Reponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_delai_depasse_relance_le_tour_une_fois_avec_la_repartition_retenue(monkeypatch):
    corps: list[dict] = []
    reponses: list = [urllib.error.URLError(socket.timeout("timed out")), json.dumps({"assemblage": False})]

    def ouvrir(requete, timeout=None):
        corps.append(json.loads(requete.data.decode("utf-8")))
        suivante = reponses.pop(0)
        if isinstance(suivante, Exception):
            raise suivante
        return _Reponse(json.dumps({"message": {"content": suivante}}).encode("utf-8"))

    monkeypatch.setattr(exigences.urllib.request, "urlopen", ouvrir)
    monkeypatch.setattr(exigences, "_REPARTITION_RETENUE", {"m": 31})
    journal: list[dict] = []
    r = exigences.lire_exigences("une boîte", interroger=lambda m: exigences._interroger("m", m), reparations=0,
                                 journal=journal)
    assert r["ok"] is True and r["tours"] == 1                     # le tour relancé ne compte pas (0 réparation permise)
    assert [c["options"].get("num_gpu") for c in corps] == [31, 31]
    assert journal[0].get("delai_depasse") is True


def test_second_delai_depasse_au_meme_tour_est_rapporte():
    def interroger(_):
        raise TimeoutError("timed out")
    r = exigences.lire_exigences("x", interroger=interroger, reparations=3)
    assert r["ok"] is False and "timed out" in r["raison"]


def test_une_vraie_panne_n_est_pas_relancee():
    appels = []

    def interroger(_):
        appels.append(1)
        raise RuntimeError("Ollama HTTP 500 : model not found")
    r = exigences.lire_exigences("x", interroger=interroger, reparations=3)
    assert r["ok"] is False and len(appels) == 1
