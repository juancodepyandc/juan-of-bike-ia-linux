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

VOITURE = json.loads((Path(__file__).parent / "fixtures" / "lecture_voiture_rc.json").read_text(encoding="utf-8"))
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
    assert rapport["verdict"] == "conforme", {k: c for k, c in rapport["controles"].items() if not c["ok"]}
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


TELECOMMANDE = json.loads((Path(__file__).parent / "fixtures" / "lecture_telecommande_rc.json").read_text(encoding="utf-8"))


def test_radiocommande_coque_ouverte_sur_ses_commandes():
    """Un appareil tenu en main : coque d'une seule face (platine trop mince pour deux), ouverte au-dessus de chaque
    manche, écran et interrupteur ; aucun « pare-brise » (pas d'engin qui se déplace)."""
    from application.engineering_assembly_pipeline import calculer
    from application.engineering_assembly import boite_englobante, manifold
    calc = calculer(copy.deepcopy(TELECOMMANDE), "une radiocommande à deux manches avec écran et deux interrupteurs")
    assert all(c["ok"] for c in calc["controles"].values()), {k: c for k, c in calc["controles"].items() if not c["ok"]}
    pieces = calc["pieces"]
    coque = pieces["coque_dessus"]
    # platine trop mince pour deux coques vissées chacune dans elle : la coque du dessous ferme le boîtier en coquille
    assert pieces["coque_dessous"].parametres.get("coquille") == "coque_dessus"
    assert coque.parametres["visiere"] is False
    m3 = manifold()
    bc = boite_englobante(coque.final)
    for pid in ("manche_gauche", "manche_droit", "ecran", "inter_gauche", "inter_droit"):
        b = boite_englobante(pieces[pid].final)
        c = (b[0] + b[1]) / 2.0
        assert np.all(b[0][:2] > bc[0][:2]) and np.all(b[1][:2] < bc[1][:2])     # dans le plan de la coque
        # au droit du composant, rien de la coque au-dessus de lui : il est visible et accessible
        colonne = m3.Manifold.cube([0.5 * float(b[1][0] - b[0][0]), 0.5 * float(b[1][1] - b[0][1]), 200.0], True) \
            .translate((float(c[0]), float(c[1]), float(b[1][2]) + 100.5))
        assert (coque.final ^ colonne).is_empty(), pid


@pytest.mark.parametrize("cat,dims", [("joystick", [40, 40, 36]), ("antenne", [10, 180]), ("ecran", [60, 40, 6]),
                                      ("interrupteur", [12, 8, 25]), ("bouton_poussoir", [12, 10]),
                                      ("capteur_ultrason", [45, 15, 20]), ("motoreducteur", [70, 22, 19])])
def test_organes_de_commande_et_capteurs_dans_leur_enveloppe(cat, dims):
    from application import engineering_composants as C
    from application.engineering_assembly import boite_englobante
    parties = C.CATEGORIES[cat][1](dims)
    assert len(parties) >= 3 and all(not s.is_empty() and m in C.MATIERES_RENDU for s, m in parties)
    env = np.array(dims if len(dims) == 3 else [dims[0], dims[0], dims[1]]) / 2.0
    for s, _m in parties:
        b = boite_englobante(s)
        assert np.all(b[0] >= -env - 1e-3) and np.all(b[1] <= env + 1e-3)       # l'ingénierie reste juste
    assert C.resoudre_categorie(cat, "bloc" if len(dims) == 3 else "cylindre") == cat


def test_robot_coque_ouverte_devant_son_capteur():
    """Un capteur qui regarde devant lui (ultrasons, caméra) : la coque s'ouvre dans sa direction de visée."""
    from application.engineering_assembly_pipeline import calculer
    from application.engineering_assembly import boite_englobante, manifold
    robot = json.loads((Path(__file__).parent / "fixtures" / "lecture_robot_roues.json").read_text(encoding="utf-8"))
    calc = calculer(copy.deepcopy(robot), "un robot mobile à quatre roues avec capteur à ultrasons et batterie")
    assert all(c["ok"] for c in calc["controles"].values()), {k: c for k, c in calc["controles"].items() if not c["ok"]}
    pieces = calc["pieces"]
    coque, sonar = pieces["coque_dessus"], pieces["sonar"]
    assert coque.parametres["visiere"] is True                       # engin à roues : un nez
    b = boite_englobante(sonar.final)
    c = (b[0] + b[1]) / 2.0
    m3 = manifold()
    faisceau = m3.Manifold.cube([0.6 * float(b[1][0] - b[0][0]), 200.0, 0.6 * float(b[1][2] - b[0][2])], True) \
        .translate((float(c[0]), float(b[0][1]) - 100.5, float(c[2])))
    assert (coque.final ^ faisceau).is_empty()


def test_bateau_carene_en_v_et_pont_au_plan():
    """Un engin nautique : coque de dessous en carène (fond en V, étrave effilée), pont détouré à son plan."""
    from application.engineering_assembly_pipeline import calculer
    from application.engineering_assembly import boite_englobante
    bateau = json.loads((Path(__file__).parent / "fixtures" / "lecture_bateau_rc.json").read_text(encoding="utf-8"))
    calc = calculer(copy.deepcopy(bateau), "une vedette radiocommandée de 40 cm avec moteur et batterie")
    assert all(c["ok"] for c in calc["controles"].values()), {k: c for k, c in calc["controles"].items() if not c["ok"]}
    # 40 cm : plus long que le plateau d'une imprimante courante, le pont et la carène s'impriment en tronçons
    assert {"pont", "coque_dessous"} <= set(calc["troncons"])
    assert all(r.get("troncon_de") for r in calc["controles"]["imprimabilite"]["pieces"] if r["piece"].startswith("pont"))
    assert calc["style"]["nautique"]
    pieces = calc["pieces"]
    carene, pont = pieces["coque_dessous"], pieces["pont"]
    assert carene.parametres["forme"] == "carene"
    b = boite_englobante(carene.final)
    # fond en V : au plus bas, la carène est étroite (quille), à la flottaison elle a sa largeur
    bas = carene.final.slice(float(b[0][2]) + 0.05 * float(b[1][2] - b[0][2])).bounds()
    haut = carene.final.slice(float(b[1][2]) - 2.0).bounds()
    assert (bas[2] - bas[0]) < 0.5 * (haut[2] - haut[0])
    # pont : pas plus large que la coque à l'avant (étrave effilée), rien ne déborde
    bp = boite_englobante(pont.final)
    assert bp[0][0] >= b[0][0] - 1.0 and bp[1][0] <= b[1][0] + 1.0
    assert pont.final.slice(float((bp[0][2] + bp[1][2]) / 2)).area() < 0.95 * float((bp[1][0] - bp[0][0]) * (bp[1][1] - bp[0][1]))

    # fond en V à relevé constant (~20°) : de la quille au bouchain, le fond monte de tan 20° par mm de largeur
    tranche = carene.final.slice(float(b[0][2]) + 0.25 * float(b[1][2] - b[0][2])).bounds()
    demi = 0.5 * (tranche[2] - tranche[0])
    assert 0.2 < 0.25 * float(b[1][2] - b[0][2]) / demi < 0.65


def test_bateau_propulsion_reelle_et_flottaison():
    """Le bateau avance : moteur accouplé à un arbre qui tourne dans le palier de la chaise, traverse le tableau
    arrière, et porte l'hélice serrée par un écrou autofreiné ; l'hélice est entièrement sous la ligne de flottaison
    calculée par Archimède. Sans hélice, ou avec une hélice qui sort de l'eau, la conception est refusée avec un remède."""
    from application.engineering_assembly_pipeline import calculer
    from application.engineering_assembly import boite_englobante
    bateau = json.loads((Path(__file__).parent / "fixtures" / "lecture_bateau_rc.json").read_text(encoding="utf-8"))
    demande = "une vedette radiocommandée de 40 cm avec moteur et batterie"
    calc = calculer(copy.deepcopy(bateau), demande)
    prop = calc["controles"]["propulsion"]
    assert prop["ok"] and prop["milieu"] == "eau" and prop["propulseurs"] == ["helice"]
    eau = prop["flottaison"]
    assert not eau["coule"] and eau["reserve_flottabilite"] > 0.5 and 10.0 < eau["tirant_eau_mm"] < 80.0
    h = boite_englobante(calc["pieces"]["helice"].final)
    assert float(h[1][2]) < eau["plan_eau_z_mm"]
    types = {r.type for r in calc["resultats"]}
    assert {"ecrou_arbre", "accouplement"} <= types
    quinc = [p.article["designation"] for p in calc["pieces"].values() if p.est_quincaillerie]
    assert any("ISO 10511" in q for q in quinc)
    # la carène se dépose pour atteindre la batterie : plan de joint étanche (cordon sur tout le pourtour de la lèvre)
    joint = calc["pieces"]["coque_dessous"].parametres["joint"]
    assert joint["longueur_mm"] > 2 * 300 and "EPDM" in joint["designation"]
    assert calc["controles"]["acces"]["ok"]
    # il traverse la carène dans un tube d'étambot ajusté (pas une lumière ouverte sous la flottaison)
    assert any("tube d'étambot" in d["decision"] for d in calc["decisions"])
    # l'arbre sort de la coque par le tableau arrière : il est monté après la carène, par l'arrière
    etapes = [e["texte"] for e in calc["gamme"]["etapes"]]
    i_coque = next(i for i, t in enumerate(etapes) if "Coque dessous" in t and t.startswith("Monter"))
    i_arbre = next(i for i, t in enumerate(etapes) if "Arbre d'hélice" in t and t.startswith("Monter"))
    assert i_arbre > i_coque
    # sans hélice : refus, le remède nomme l'organe manquant
    sans = copy.deepcopy(bateau)
    sans["pieces"] = [p for p in sans["pieces"] if p["id"] != "helice"]
    sans["liaisons"] = [l for l in sans["liaisons"] if "helice" not in l["entre"]]
    refus = calculer(sans, demande)["controles"]["propulsion"]
    assert not refus["ok"] and "hélice" in refus["remede"]
    # hélice trop grande, qui sortirait de l'eau : refus
    grande = copy.deepcopy(bateau)
    h_ = next(p for p in grande["pieces"] if p["id"] == "helice")
    h_.update(dimensions_mm=[60, 8], nom="Hélice marine bipale 60 mm")
    refus = calculer(grande, demande)["controles"]["propulsion"]
    assert not refus["ok"] and "flottaison" in refus["remede"]

def test_avion_surfaces_portantes_profilees():
    """Aile, stabilisateur et dérive d'un avion : section profilée (bord d'attaque arrondi vers l'avant, épaisseur
    maximale vers 30 % de la corde, bord de fuite effilé), intrados plat pour une surface posée à plat, bouts libres
    arrondis ; le fuselage (« porte les ailes ») reste une plaque ; verdict conforme."""
    from application.engineering_assembly_pipeline import calculer
    from application.engineering_assembly import boite_englobante
    import trimesh
    avion = json.loads((Path(__file__).parent / "fixtures" / "lecture_avion_rc.json").read_text(encoding="utf-8"))
    calc = calculer(copy.deepcopy(avion), "un avion radiocommandé d'un mètre d'envergure avec moteur et batterie")
    assert all(c["ok"] for c in calc["controles"].values()), {k: c for k, c in calc["controles"].items() if not c["ok"]}
    assert set(calc["galbe"]) == {"aile", "stabilisateur", "derive"}
    assert calc["galbe"]["aile"]["profil"] == "intrados plat" and calc["galbe"]["derive"]["profil"] == "symétrique"
    pieces = calc["pieces"]
    aile = pieces["aile"]
    b = boite_englobante(aile.final)
    m = aile.final.to_mesh()
    tm = trimesh.Trimesh(m.vert_properties[:, :3], m.tri_verts)
    x = float(b[0][0]) + 0.25 * float(b[1][0] - b[0][0])          # demi-aile, loin de tout appui
    y0, c = float(b[0][1]), float(b[1][1] - b[0][1])

    def epaisseur(f):
        o = [[x, y0 + f * c, float(b[1][2]) + 10.0]]
        haut = tm.ray.intersects_location(o, [[0.0, 0.0, -1.0]])[0][:, 2]
        o[0][2] = float(b[0][2]) - 10.0
        bas = tm.ray.intersects_location(o, [[0.0, 0.0, 1.0]])[0][:, 2]
        return float(haut.max() - bas.min()), float(bas.min())

    t = float(b[1][2] - b[0][2])
    e30, bas30 = epaisseur(0.30)
    e95, bas95 = epaisseur(0.95)
    e02, _ = epaisseur(0.02)
    assert e30 > 0.95 * t                       # épaisseur maximale vers 30 % de la corde (l'avant est −Y)
    assert e95 < 0.25 * t and e02 < 0.75 * t    # bord de fuite effilé, bord d'attaque arrondi
    assert abs(bas30 - bas95) < 0.05            # intrados plat
    # bouts libres arrondis en plan : le coin avant du saumon est entamé
    coin = trimesh.Trimesh(m.vert_properties[:, :3], m.tri_verts).contains([[float(b[0][0]) + 1.0, y0 + 1.0, float(b[0][2]) + 0.5]])
    assert not coin[0]
    assert "galbe" not in (pieces["fuselage"].parametres or {})
    # fuselage : coque de dessous en fuseau, plus étroite à la queue (arrière, +Y) qu'au capot (avant, −Y)
    coque = pieces["coque_dessous"]
    assert coque.parametres["forme"] == "fuseau"
    bc = boite_englobante(coque.final)
    L = float(bc[1][1] - bc[0][1])

    def largeur(f):
        o = np.array([[float(bc[0][0]) - 50.0, float(bc[0][1]) + f * L, float(bc[0][2]) + 0.6 * float(bc[1][2] - bc[0][2])]])
        tm_c = trimesh.Trimesh(coque.final.to_mesh().vert_properties[:, :3], coque.final.to_mesh().tri_verts)
        xs = tm_c.ray.intersects_location(o, [[1.0, 0.0, 0.0]])[0][:, 0]
        return float(xs.max() - xs.min()) if len(xs) else 0.0

    assert largeur(0.95) < 0.7 * largeur(0.4)
    assert largeur(0.03) > 0.5 * largeur(0.4)
    # plus grandes que le plateau : imprimées en tronçons, chacun tenant sur le plateau, joints centrés par pions
    assert calc["controles"]["imprimabilite"]["ok"]
    assert calc["troncons"]["aile"]["troncons"] >= 4
    assert all("pions" in j for j in calc["troncons"]["aile"]["joints"])
    assert len(pieces["aile"].parametres["troncons"]) == calc["troncons"]["aile"]["troncons"]


def test_voiture_aerations_discretes_et_acces_batterie():
    """Loi générale des détails fonctionnels : la coque d'une voiture porte des fentes d'aération face au moteur et au
    variateur (sources de chaleur), jamais sur l'avant ; la batterie reste atteignable (coque vissée, batterie
    sanglée) ; le contrôle « accès » le vérifie point par point."""
    from application.engineering_assembly_pipeline import calculer
    voiture = json.loads((Path(__file__).parent / "fixtures" / "lecture_voiture_rc.json").read_text(encoding="utf-8"))
    calc = calculer(copy.deepcopy(voiture), "une voiture radiocommandée au 1/10 avec roues, moteur brushless, batterie LiPo et variateur")
    acces = calc["controles"]["acces"]
    assert acces["ok"], acces
    services = {(p["piece"], p["service"]) for p in acces["points"] if p["ok"]}
    assert {("moteur", "évacuer sa chaleur"), ("variateur", "évacuer sa chaleur"), ("batterie", "remplacer et charger")} <= services
    coque = calc["pieces"]["coque_dessus"]
    aer = coque.parametres["aerations"]
    assert {a["piece"] for a in aer} == {"moteur", "variateur"}
    assert all(a["fentes"] >= 2 and a["largeur_mm"] <= 2.0 and a["face"] != "avant" for a in aer)


def test_acces_refuse_une_batterie_collee_sous_coque():
    """Une batterie collée à demeure sous la coque ne peut être ni remplacée ni débranchée : refus avec remède."""
    from application.engineering_assembly_pipeline import calculer
    voiture = json.loads((Path(__file__).parent / "fixtures" / "lecture_voiture_rc.json").read_text(encoding="utf-8"))
    for l in voiture["liaisons"]:
        if "batterie" in l["entre"]:
            l.update(type="colle", demontable=False)
    calc = calculer(voiture, "une voiture radiocommandée au 1/10 avec roues, moteur brushless, batterie LiPo et variateur")
    acces = calc["controles"]["acces"]
    assert not acces["ok"] and any("batterie" in r for r in acces["remedes"])


def test_radiocommande_boitier_en_coquille():
    """Platine trop mince pour tenir un filet : boîtier en coquille. La coque du dessous ferme le boîtier (batterie
    et carte couvertes, plus rien à nu), ses vis entrent par des puits (têtes cachées dessous), traversent la platine
    percée au passage et se vissent dans des colonnes à inserts de la coque du dessus ; verdict conforme."""
    from application.engineering_assembly_pipeline import calculer
    rc = json.loads((Path(__file__).parent / "fixtures" / "lecture_telecommande_rc.json").read_text(encoding="utf-8"))
    calc = calculer(copy.deepcopy(rc), "une radiocommande à deux manches avec écran de télémétrie, deux interrupteurs et batterie LiPo")
    assert all(c["ok"] for c in calc["controles"].values()), {k: c["ok"] for k, c in calc["controles"].items()}
    dessous = calc["pieces"]["coque_dessous"]
    assert dessous.parametres["coquille"] == "coque_dessus"
    assert {"batterie", "carte"} <= set(dessous.parametres["couverts"])
    vis = [r for r in calc["resultats"] if r.id.startswith("vis_coque_dessous_coque_dessus")]
    assert len(vis) == len(dessous.parametres["bossages"]) >= 3
    assert all(r.entre == ["coque_dessous", "coque_dessus"] and r.calculs["mode"] == "insert" for r in vis)
    # têtes sous l'objet : chaque vis arrive par le bas
    quinc = [q for q in calc["pieces"].values() if q.est_quincaillerie and (q.liaison or "").startswith("vis_coque_dessous")]
    assert quinc and all(float(q.approche[2]) < -0.9 for q in quinc if "vis" in q.id)
    batt = next(p for p in calc["controles"]["acces"]["points"] if p["piece"] == "batterie")
    assert batt["ok"] and "coque_dessous" in batt["acces"]
    # trappe de batterie dans la coque du dessous : ouverture sans outil, crochets dimensionnés, aucun bossage dedans
    trappe = calc["pieces"]["trappe_coque_dessous"]
    assert trappe.parametres["habillage"] == "trappe" and "batterie" in trappe.parametres["couverts"]
    assert batt["acces"] == "ouverture sans outil de trappe_coque_dessous"
    clip = next(r for r in calc["resultats"] if r.id.startswith("clip_trappe_coque_dessous"))
    assert clip.type == "clip" and len(clip.calculs["crochets"]) == 2 and len(clip.elastiques) == 2
    assert all(c["deformation"] <= 0.7 * c["deformation_admissible"] + 1e-6 and c["effort_emboitement_N"] > 5.0
               for c in clip.calculs["crochets"])
    # l'ouverture découvre la batterie et sa sangle
    from application.engineering_style import _local, _coins_locaux
    from application.engineering_assembly import boite_englobante
    Minv, _M = _local(calc["pieces"]["platine"], -1)
    tb = _coins_locaux(boite_englobante(trappe.final), Minv)
    for pid in ("batterie", "sangle_batterie_platine_sangle_1"):
        c = _coins_locaux(boite_englobante(calc["pieces"][pid].final), Minv)
        assert (tb.min(axis=0)[:2] < c.min(axis=0)[:2]).all() and (tb.max(axis=0)[:2] > c.max(axis=0)[:2]).all()


def test_organes_d_usage_perces_dans_la_coque():
    """Ports de charge et de programmation, marche/arrêt sur la face la moins visible, en face de la batterie ;
    arrêt d'urgence seul sur le dessus ; aucune ouverture ne touche une autre pièce et le verdict reste conforme."""
    from application.engineering_assembly_pipeline import calculer
    from application import engineering_conception as ec
    banc = json.loads((Path(__file__).parent / "fixtures" / "banc_conception.json").read_text(encoding="utf-8"))
    d = ec.concevoir_projet(next(c for c in banc["demandes"] if c["id"] == "rover_tout_terrain")["cahier"])
    robot = json.loads((Path(__file__).parent / "fixtures" / "lecture_robot_roues.json").read_text(encoding="utf-8"))
    robot["organes_usage"] = d["organes_usage"]
    calc = calculer(copy.deepcopy(robot), "un robot mobile à quatre roues avec capteur à ultrasons et batterie")
    assert all(c["ok"] for c in calc["controles"].values()), {k: c["ok"] for k, c in calc["controles"].items()}
    org = {o["fonction"]: o for o in calc["controles"]["acces"]["organes"]}
    assert {"port de charge", "port de programmation", "commande marche/arrêt", "arrêt d'urgence"} <= set(org)
    assert all(o["ok"] and o["centre_mm"] for o in org.values())
    assert org["arrêt d'urgence"]["face"] == "dessus"
    assert all(o["face"] not in ("dessus", "avant") for f, o in org.items() if f != "arrêt d'urgence")


def test_pilotage_robot_differentiel_et_engins_qui_ne_tournent_pas():
    """Chaque motoréducteur du robot entraîne sa roue (roue emmanchée sur l'arbre de sortie) et les deux côtés,
    écartés, le font tourner par différentiel. Un moteur seulement vissé au châssis n'entraîne rien, et une voiture
    sans roue directrice ni différentiel ne tourne pas : le contrôle le constate et donne le remède."""
    from application.engineering_assembly_pipeline import calculer
    from application.engineering_style import controle_pilotage
    robot = json.loads((Path(__file__).parent / "fixtures" / "lecture_robot_roues.json").read_text(encoding="utf-8"))
    calc = calculer(copy.deepcopy(robot), "un robot mobile à quatre roues avec capteur à ultrasons et batterie")
    assert all(c["ok"] for c in calc["controles"].values()), {k: c["ok"] for k, c in calc["controles"].items()}
    pil = calc["controles"]["pilotage"]
    assert pil["conforme"] and pil["transmission"]["entraines"] == {"motoreducteur_g": ["roue_arg"], "motoreducteur_d": ["roue_ard"]}
    assert [m["moyen"] for m in pil["direction"]["moyens"]] == ["différentiel"]
    # le même robot dont un moteur n'est que vissé au châssis : plus de transmission vers sa roue, plus de différentiel
    resultats = [r for r in calc["resultats"] if not ("motoreducteur_d" in r.entre and "roue_ard" in r.entre)]
    pil2 = controle_pilotage(calc["pieces"], resultats, "un robot mobile à quatre roues")
    assert not pil2["conforme"] and pil2["transmission"]["entraines"]["motoreducteur_d"] == []
    assert not pil2["direction"]["ok"] and any("ne peut pas tourner" in r for r in pil2["remedes"])
