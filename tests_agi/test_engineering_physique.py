"""Validation physique des assemblages : réponses connues (calcul à la main) et boucle fermée défaut → remède → conforme.

- engineering_fem : élément hexaédrique à modes incompatibles (symétrique, six modes rigides), console en flexion
  comparée à la théorie des poutres, corps libre en équilibre par relâchement inertiel.
- engineering_physique : effort aux liaisons (la compression passe par le contact), vis, nuances de matière,
  vol (poussée / poids, centre de gravité), éléments finis de la structure avec remède chiffré.
- engineering_fabrication : parois minces avec tolérance, plateau d'imprimante.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
pytest.importorskip("trimesh")
m3d = pytest.importorskip("manifold3d")
pytest.importorskip("shapely")

from application import engineering_standards as normes  # noqa: E402
from application.engineering_fem import Modele, element, modes_rigides, resoudre, voxeliser  # noqa: E402
from application.engineering_physique import _resume_effort, arrachement_filet  # noqa: E402

CORPUS = json.loads((RACINE / "tests_agi" / "fixtures" / "corpus_fidelite.json").read_text())


# --------------------------------------------------------------------------- éléments finis

def test_element_symetrique_six_modes_rigides():
    K, S = element(0.3)
    assert K.shape == (24, 24) and S.shape == (8, 6, 24)
    assert np.allclose(K, K.T, atol=1e-9 * np.abs(K).max())
    valeurs = np.linalg.eigvalsh(K)
    assert int(np.sum(np.abs(valeurs) < 1e-8 * valeurs.max())) == 6


def _console(n_mailles: float):
    L, b, t, F, E = 100.0, 20.0, 5.0, 50.0, 69000.0
    h = t / n_mailles
    lab, o, frac = voxeliser([m3d.Manifold.cube([L, b, t])], h, sur=4)
    M = Modele(lab, o, h, np.array([E]), np.array([2.7]), frac=frac).preparer()
    K, _ = M.rigidite()
    x = M.xyz
    enc = np.nonzero(x[:, 0] < 1e-6)[0]
    fixes = np.concatenate([3 * enc, 3 * enc + 1, 3 * enc + 2])
    bout = np.nonzero(x[:, 0] > L - 1e-6)[0]
    f = np.zeros(3 * M.nn)
    f[3 * bout + 2] = -F / len(bout)
    u, _ = resoudre(K, f, fixes, x)
    fleche = -float(u[3 * bout + 2].mean())
    vm = M.contraintes(u)[:, 0]
    milieu = np.abs(x[:, 0] - L / 2) < h / 2 + 1e-6
    return fleche / (F * L ** 3 / (3 * E * b * t ** 3 / 12)), float(np.nanmax(vm[milieu])) / (6 * F * (L / 2) / (b * t * t))


@pytest.mark.parametrize("n", [2, 3, 4])
def test_console_en_flexion_comme_la_theorie_des_poutres(n):
    """Console 100 × 20 × 5 mm en aluminium, 50 N en bout : flèche F L³ / 3EI et contrainte 6 F x / (b t²), avec un
    nombre entier de mailles dans l'épaisseur (ce que fait le sous-modèle fin) : modes incompatibles, exact en flexion."""
    fleche, contrainte = _console(n)
    assert fleche == pytest.approx(1.0, abs=0.03)
    assert contrainte == pytest.approx(1.0, abs=0.12)


@pytest.mark.parametrize("n", [2.2, 2.5, 2.8, 3.5])
def test_console_mailles_partielles(n):
    """Couche partielle en peau (pièce non alignée sur la grille) : raideur E·φ^1,5, flèche à ±8 %."""
    fleche, _ = _console(n)
    assert fleche == pytest.approx(1.0, abs=0.08)


def test_modes_rigides_sans_energie():
    lab, o = voxeliser([m3d.Manifold.cube([30.0, 10.0, 4.0])], 2.0)
    M = Modele(lab, o, 2.0, np.array([2000.0]), np.array([1.2])).preparer()
    K, _ = M.rigidite()
    R = modes_rigides(M.xyz)
    assert np.abs(K @ R).max() < 1e-6 * np.abs(K).max()


# --------------------------------------------------------------------------- liaisons et vis

def test_compression_portee_par_le_contact_pas_par_les_vis():
    """Réponse connue : quatre nœuds d'une interface plane z = 0, 100 N appuyés (vers −z, l'autre pièce au-dessus)
    ou tirés (vers +z). Seule la traction charge les vis."""
    x = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0], [10, 10, 0]], dtype=float)
    au_dessus = np.array([5.0, 5.0, 20.0])
    appui = _resume_effort(x, np.tile([0.0, 0.0, -25.0], (4, 1)), au_dessus)
    tire = _resume_effort(x, np.tile([0.0, 0.0, 25.0], (4, 1)), au_dessus)
    assert appui["normale_n"] == pytest.approx(100.0) and appui["traction_n"] == 0.0
    assert appui["compression_n"] == pytest.approx(100.0)
    assert tire["traction_n"] == pytest.approx(100.0) and tire["compression_n"] == 0.0


def test_arrachement_eurocode5_dans_le_bois():
    """EN 1995-1-1 §8.7.2 : vis d = 4 mm, 20 mm en prise, contreplaqué ρk = densité × 1000."""
    from application.engineering_assembly import Piece
    p = Piece.__new__(Piece)
    p.matiere, p.procede = "contreplaque", "bois"
    rho = normes.MATIERES["contreplaque"]["densite"] * 1000
    attendu = 0.52 * 4 ** -0.5 * 20 ** -0.1 * rho ** 0.8 * 4 * 20
    assert arrachement_filet(p, 4.0, 20.0) == pytest.approx(attendu)


def test_nuance_d_aluminium_lue():
    """« Aluminium 7075-T6 » n'est pas un 6061 : 503 MPa au lieu de 275."""
    assert normes.resoudre_matiere("Aluminium 7075-T6") == "aluminium_7075"
    assert normes.resoudre_matiere("duralumin 2024") == "aluminium_2024"
    assert normes.resoudre_matiere("alu") == "aluminium"
    assert normes.MATIERES["aluminium_7075"]["resistance"] > 1.8 * normes.MATIERES["aluminium"]["resistance"]


# --------------------------------------------------------------------------- boucle fermée sur des conceptions

def _etagere(epaisseur: float) -> dict:
    bois = {"matiere": "contreplaque", "procede": "bois"}
    return {"assemblage": True, "pieces": [
        {"nom": "plinthe", "forme": "bloc", "dimensions_mm": [836, 250, 18], **bois, "base": True},
        {"nom": "montant_gauche", "forme": "bloc", "dimensions_mm": [18, 250, 600], **bois,
         "position": {"cote": "dessus", "centre_sur": "plinthe", "alignement": "gauche"}},
        {"nom": "montant_droit", "forme": "bloc", "dimensions_mm": [18, 250, 600], **bois,
         "position": {"cote": "dessus", "centre_sur": "plinthe", "alignement": "droite"}},
        {"nom": "tablette", "forme": "bloc", "dimensions_mm": [836, 250, epaisseur], **bois,
         "position": {"cote": "dessus", "centre_sur": "montant_gauche", "decalage_mm": [409, 0, 0]}}],
        "liaisons": [{"pieces": ["montant_gauche", "plinthe"], "type": "vis"},
                     {"pieces": ["montant_droit", "plinthe"], "type": "vis"},
                     {"pieces": ["tablette", "montant_gauche"], "type": "vis"},
                     {"pieces": ["tablette", "montant_droit"], "type": "vis"}]}


def test_etagere_trop_mince_puis_corrigee_par_son_remede():
    """Tablette de 836 mm en contreplaqué de 6 mm sous la charge normative d'une tablette (EN 16122, 314 N) : vissée
    sur ses montants (liaison semi-rigide), elle plie de 24 mm (entre la poutre bi-encastrée, 13,2 mm, et l'appui
    simple), plus que L/100 ; le remède chiffré dit l'épaisseur et la tablette corrigée passe."""
    from application.engineering_assembly_pipeline import verifier_fidele
    demande = "une étagère en contreplaqué avec une tablette entre deux montants"
    v = verifier_fidele(demande)
    mince = _etagere(6)
    ecart = v(copy.deepcopy(mince))
    assert ecart and ("tablette ne tient pas" in ecart or "tablette plie trop" in ecart)
    remede = v.remede(copy.deepcopy(mince))
    import re
    trouve = re.search(r"épaissis tablette de 6 à (\d+(?:\.\d+)?) mm", remede or "")
    assert trouve, remede
    assert v(copy.deepcopy(_etagere(float(trouve.group(1))))) is None


def _drone(modif) -> tuple[str | None, str | None]:
    from application.engineering_assembly_pipeline import verifier_fidele
    s = next(x for x in CORPUS["sujets"] if x["id"] == "drone_quadrirotor")
    lecture = copy.deepcopy(next(l["lecture"] for l in s["lectures"] if l["id"] == "run1_tour1"))
    modif(lecture)
    v = verifier_fidele(s["demande"])
    return v(copy.deepcopy(lecture)), v.remede(copy.deepcopy(lecture))


def _piece(lecture: dict, nom: str) -> dict:
    return next(p for p in lecture["pieces"] if p["nom"] == nom)


def test_drone_bras_en_pla_trop_fin_casse_avec_remede():
    def bras_pla(l):
        p = _piece(l, "bras_moteur")
        p.update(matiere="pla", procede="impression fdm", dimensions_mm=[100, 20, 1.2])
    ecart, remede = _drone(bras_pla)
    assert ecart and "bras_moteur" in ecart and ("ne tient pas" in ecart or "plie trop" in ecart)
    assert remede and "épaissis bras_moteur de 1.2 à" in remede


def test_drone_trop_lourd_ne_vole_pas():
    def lourd(l):
        _piece(l, "chassis_central")["dimensions_mm"] = [120, 120, 25]
        _piece(l, "helice")["dimensions_mm"] = [60, 3]
    ecart, remede = _drone(lourd)
    assert ecart and "ne volera pas" in ecart and "poussée/poids" in ecart
    assert remede


def test_drone_batterie_decentree_desequilibre_avec_remede():
    def batterie_dessous(l):
        p = _piece(l, "batterie_lipo")
        p["position"] = {"cote": "dessous", "centre_sur": "chassis_central", "decalage_mm": [0, 34, 0]}
        p["masse_kg"] = 0.6
    ecart, remede = _drone(batterie_dessous)
    assert ecart and "centre de gravité" in ecart
    assert remede and "batterie_lipo" in remede and "mm" in remede


def test_drone_de_reference_conforme_et_bilan_de_vol_plausible():
    from application.engineering_assembly_pipeline import calculer
    s = next(x for x in CORPUS["sujets"] if x["id"] == "drone_quadrirotor")
    c = calculer(copy.deepcopy(next(l["lecture"] for l in s["lectures"] if l["id"] == "run1_tour1")), s["demande"])
    vol, res = c["controles"]["vol"], c["controles"]["resistance"]
    assert vol["applicable"] and vol["ok"] and 2.0 <= vol["poussee_poids"] < 15
    assert 2 < vol["autonomie_min"] < 60
    assert res["applicable"] and res["ok"]
    for cas in res["cas"]:
        assert cas["residu_relatif"] < 1e-5
    for p in res["pieces"]:
        assert p.get("desequilibre_interfaces", 0.0) < 0.05, p      # les efforts transmis gardent leur résultante
    # flèche = état limite de service : la poussée maximale y compte, l'atterrissage dur (accidentel) non (EN 1990)
    assert {c["cas"].split(" (")[0]: c["service"] for c in res["cas"]} == {"poussée maximale": True, "atterrissage dur": False}


# --------------------------------------------------------------------------- fabrication

def test_paroi_mince_tolerance_et_plateau():
    from application.engineering_assembly_pipeline import calculer
    from application.engineering_fabrication import imprimabilite_piece
    pmin = normes.PROCEDES["impression_fdm"]["paroi_min"]

    def plaque(dx, dy, ep):
        return {"assemblage": True, "pieces": [{"nom": "plaque", "forme": "plaque", "dimensions_mm": [dx, dy, ep],
                                                "matiere": "pla", "procede": "impression fdm", "base": True}],
                "liaisons": []}
    a_la_cote = imprimabilite_piece(next(p for p in calculer(plaque(60, 40, pmin))["pieces"].values()
                                         if p.origine == "fabrique"))
    assert "paroi_mince" not in a_la_cote["defauts"]
    trop_fine = imprimabilite_piece(next(p for p in calculer(plaque(60, 40, 0.5 * pmin))["pieces"].values()
                                         if p.origine == "fabrique"))
    assert "paroi_mince" in trop_fine["defauts"]
    geante = imprimabilite_piece(next(p for p in calculer(plaque(400, 300, 4))["pieces"].values()
                                      if p.origine == "fabrique"))
    assert "plateau" in geante["defauts"]


def test_raideur_des_vis_eurocode5_et_acier():
    """EN 1995-1-1 tableau 7.1 : K_ser = ρm^1,5 d / 23 pour une vis dans le bois ; dans le métal, tige E A_s / L_k."""
    from application.engineering_assembly import Piece
    from application.engineering_physique import _raideur_vis
    bois, alu = Piece.__new__(Piece), Piece.__new__(Piece)
    bois.matiere, alu.matiere = "contreplaque", "aluminium"
    rho = normes.MATIERES["contreplaque"]["densite"] * 1000
    k_ax, k_lat = _raideur_vis(4.0, 18.0, [bois, alu])
    assert k_ax == pytest.approx(rho ** 1.5 * 4 / 23) and k_lat == k_ax
    k_ax, _ = _raideur_vis(5.0, 10.0, [alu, alu])
    assert k_ax == pytest.approx(210000.0 * normes.SECTION_RESISTANTE[5.0] / 10.0)


def test_liaison_vissee_semi_rigide_entre_encastrement_et_appui_simple():
    """Tablette de 6 mm vissée sur deux montants (3 vis de 2,5 mm par côté) : collée, elle est bi-encastrée (flèche
    q L⁴ / 384 E I ≈ 13,2 mm à la main) ; vissée pour de vrai (vis à la raideur de l'Eurocode 5, contact unilatéral
    hors des cônes de pression), son bord se soulève et elle plie davantage, sans atteindre l'appui simple (× 5)."""
    from application import engineering_physique as ph
    from application.engineering_assembly_pipeline import calculer
    c = calculer(_etagere(6))
    res = c["physique"]["resistance"]
    f = next(p for p in res["pieces"] if p["piece"] == "tablette")["fleche_mm"]
    assert 1.3 * 13.2 < f < 5 * 13.2
    assert all(i.get("contact_converge") for i in res["cas"])
    assert any(i.get("faces_ouvertes", 0) > 0 for i in res["cas"])
    assert ph.LIAISONS_SEMI_RIGIDES


def test_poussee_poids_selon_usage_et_exigence_chiffree():
    from application.engineering_physique import poussee_poids_min as f
    assert f("drone de course 5 pouces") == (10.0, "course")
    assert f("drone freestyle") == (6.0, "freestyle / voltige")
    assert f("drone photo en bord de mer, rafales côtières")[0] == 3.0
    assert f("drone agricole de pulvérisation")[0] == 1.8
    assert f("drone agricole en montagne")[0] == 3.0          # le vent l'emporte sur l'allègement du gros porteur
    assert f("boîtier ventilé")[0] == 2.0                     # mots entiers : « ventilé » n'est pas « vent »
    assert f("drone de course, rapport poussée/poids d'au moins 8") == (8.0, "exigence de la demande")
