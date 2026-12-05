"""Style, carénage, allègement et textures des assemblages (application/engineering_style.py, engineering_textures.py).

Lois vérifiées, toutes générales :
- le style vient de la demande (vocabulaire), sinon de la nature de l'objet : un engin est caréné, un meuble non ;
- une coque loge tout ce qu'elle couvre avec son jeu, ne coupe aucune pièce, est vissée par ses bossages et passe
  les mêmes contrôles que le reste (verdict conforme) ;
- l'allègement ne retire que de la matière hors des appuis et garde la pièce d'un seul tenant ;
- les textures sont à l'échelle réelle (mm) et déterministes.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("trimesh")
pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application import engineering_style as st  # noqa: E402
from application import engineering_textures as tx  # noqa: E402
from application.engineering_assembly_pipeline import concevoir  # noqa: E402

VOITURE = json.loads((Path(__file__).parent / "fixtures" / "lecture_voiture_rc.json").read_text())
DEMANDE_VOITURE = "une voiture radiocommandée au 1/10 avec roues, moteur brushless, batterie LiPo et variateur"


@pytest.mark.parametrize("demande,cle,habille", [
    ("un drone quadrirotor avec batterie", "grand_public", True),
    ("un drone de course FPV", "course", True),
    ("un rover d'inspection robuste", "industriel", True),
    ("une étagère murale en chêne", "technique", False),
    ("un drone quadrirotor sans coque", "technique", False),
])
def test_style_lu_dans_la_demande_ou_deduit_de_la_nature(demande, cle, habille):
    s = st.choisir_style(demande, {})
    assert s["cle"] == cle and s["habiller"] is habille


def test_style_nomme_par_la_lecture_prime():
    assert st.choisir_style("un drone", {"style": "course"})["cle"] == "course"


def test_galbe_concave_et_nez_abaisse():
    v = np.linspace(-1, 1, 201)
    g = st.galbe(v)
    assert g[0] < g[-1] < 1.0 and np.all(g > 0.6)
    assert np.all(np.diff(g, 2) <= 1e-9)          # concave : la plus grande valeur sur une boîte est en un coin


def test_superellipsoide_fermee_et_dans_son_plan():
    from application.engineering_assembly import boite_englobante
    s = st.superellipsoide(50.0, 30.0, 20.0, 4.0, 2.4, profile=True)
    assert s.status().name == "NoError" and s.genus() == 0
    b = boite_englobante(s)
    assert b[1][0] <= 50.01 and b[1][1] <= 30.01 and b[1][2] <= 20.01 and b[0][2] >= -1e-6


def test_textures_deterministes_et_a_l_echelle_reelle():
    assert tx.images("carbone") == tx.images("carbone")
    P = np.array([[0.0, 0.0, 0.0], [12.0, 0.0, 0.0], [0.0, 0.0, 6.0]])
    N = np.array([[0.0, 1.0, 0.0]] * 3)                  # face qui regarde selon Y : texture dans le plan XZ
    uv = tx.coordonnees(P, N, "carbone")
    assert np.allclose(uv[1] - uv[0], [1.0, 0.0])          # 12 mm = une période de sergé (4 mèches de 3 mm)
    assert np.allclose(uv[2] - uv[0], [0.0, 0.5])


@pytest.fixture(scope="module")
def voiture(tmp_path_factory):
    dossier = tmp_path_factory.mktemp("voiture")
    return concevoir(copy.deepcopy(VOITURE), dossier, demande=DEMANDE_VOITURE, rendre_f3d=False), dossier


def test_voiture_carenee_conforme_sans_coque_dessous(voiture):
    rapport, _ = voiture
    assert rapport["verdict"] == "conforme", {k: c["ok"] for k, c in rapport["controles"].items()}
    ids = {p["id"] for p in rapport["pieces"]}
    assert "coque_dessus" in ids
    assert "coque_dessous" not in ids                     # véhicule à roues : dessous libre (garde au sol)
    vis = [p for p in rapport["pieces"] if p["id"].startswith("vis_coque_dessus")]
    assert len(vis) >= 3                                  # une vis par bossage, dimensionnée par le moteur de liaisons
    assert any(d["sujet"] == "carénage" and "coque dessus" in d["decision"] for d in rapport["decisions"])


def test_coque_loge_ce_qu_elle_couvre(voiture):
    rapport, _ = voiture
    coque = next(p for p in rapport["pieces"] if p["id"] == "coque_dessus")
    batterie = next(p for p in rapport["pieces"] if p["id"] == "batterie")
    assert coque["dimensions"][2] > batterie["dimensions"][2]
    assert rapport["controles"]["interferences"]["ok"]


def test_glb_texture_carbone_et_coque_bicolore(voiture):
    rapport, dossier = voiture
    from application.engineering_assembly_export import relire
    import struct
    glb = Path(rapport["fichiers"]["assemblage"]).read_bytes()
    n = struct.unpack("<I", glb[12:16])[0]
    doc = json.loads(glb[20:20 + n])
    noms = [i["name"] for i in doc.get("images", [])]
    assert "carbone_couleur" in noms and "carbone_normales" in noms      # châssis en composite : tissage visible
    texturees = [m for m in doc["materials"] if "normalTexture" in m]
    assert texturees
    coque = next(m for m in doc["meshes"] if m["name"] == "coque_dessus")
    assert len({p["material"] for p in coque["primitives"]}) >= 2        # teinte principale + bandeau (+ visière)
    assert relire(Path(rapport["fichiers"]["assemblage"]))


def test_coins_detoures_sans_entamer_perçages_ni_fermeture(voiture):
    rapport, _ = voiture
    assert any(d["sujet"] == "détourage" for d in rapport["decisions"])   # pièces découpées : pas d'angle vif en plan
    assert rapport["controles"]["interferences"]["ok"]
    rel = rapport["relecture_glb"]
    assert rel["maillages"] == rel["maillages_fermes"]                     # aucune lamelle ouverte au détourage


@pytest.mark.parametrize("demande", ["un châssis de drone quadrirotor avec quatre supports moteur",
                                     "le cadre d'un robot", "une structure de rover"])
def test_la_structure_seule_n_est_pas_carenee(demande):
    s = st.choisir_style(demande, {})
    assert not s["habiller"]


def test_une_voiture_avec_un_chassis_carbone_reste_carenee():
    assert st.choisir_style("une voiture RC avec un châssis en carbone", {})["habiller"]
