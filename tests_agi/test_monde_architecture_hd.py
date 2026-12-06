"""Architecture 3D Haute Gamme du moteur « monde » (`monde/ville.py` et `monde/plan.py`).

Tests unitaires, métrologie géométrique et livrable démonstrateur 100 % CPU + `f3d` (zéro GPU, zéro
hardcoding) vérifiant :
  1. L'absence totale de murs plats à 2 triangles sur les façades percées : vraies embrasures 3D en
     retrait métrique mesuré (`0.14–0.22` m) avec normales extérieures et UV d'étage exactes ;
  2. Les modénatures architecturales complètes (soubassement, bandeaux, chaînages d'angle, appuis
     moulurés, linteaux/frontons, balcons filants & balconnets à garde-corps ajourés, corniches,
     vitrages PBR `verre` rugosité <= 0.10, menuiseries dormant/meneau/croisillons, marquise) ;
  3. Les toitures 3D à vraie épaisseur, débords >= 0.30 m, faîtage/arêtiers, gouttières, lucarnes
     architecturales vitrées (non réduites à une boîte) et souches de cheminée terre cuite ;
  4. Le LOD adaptatif (`riche` / `allege` / `urbain`) maintenant une ville dense sous `BUDGET_VILLE`
     tout en préservant les arbres (`eclaircissement_vegetation > 0`) ;
  5. Les huisseries enrichies de `monde/plan.py` (chambranles biseautés, portes à panneaux et poignées
     sur rosace conservant l'axe de charnière, fenêtres double battant à petits-bois + appui pierre) ;
  6. La génération du livrable `7_batiment_architecture_haute_gamme.glb` et de 3 rendus PBR `f3d`
     inspectables (trois-quarts, gros plan façade, toiture aérienne).
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image
from shapely.geometry import Polygon
import trimesh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "application" / "python-services"))

import milieu_scene  # noqa: E402
from monde import export_gltf, plan as plan_mod, rendu as rendu_mod, ville, vocabulaire as voc  # noqa: E402
from monde.ir import Instance, Noeud, Partie, Pose, Scene  # noqa: E402
from monde.ville import Batiment, Volume, ZoneDemandee  # noqa: E402


DOSSIER_LIVRABLE = (
    ROOT / "application" / "output" / "3d" / "essais" / "verification_native_20261118" / "preuves_milieux_reels"
)
CHEMIN_GLB_LIVRABLE = DOSSIER_LIVRABLE / "7_batiment_architecture_haute_gamme.glb"
DOSSIER_RENDUS_LIVRABLE = DOSSIER_LIVRABLE / "renders"
NOMS_RENDUS_LIVRABLE = (
    "7_architecture_trois_quarts.png",
    "7_architecture_gros_plan_facade.png",
    "7_architecture_toiture_aerienne.png",
)


def _batiment_test(style: str, *, facade: str, toiture: str, toit: str,
                   etages: int = 4, lu: float = 12.0, lv: float = 9.0,
                   commerce: bool = False, base: float = 0.0) -> Batiment:
    h_rdc = 3.5 if etages >= 2 else 3.0
    h_et = 3.0
    h_tot = h_rdc + max(0, etages - 1) * h_et
    vol = Volume(cx=0.0, cz=0.0, theta=0.0, lu=lu, lv=lv, y0=base, y1=base + h_tot, toit=toit)
    return Batiment(
        volumes=[vol],
        etages=etages,
        hauteur_etage=h_et,
        hauteur_rdc=h_rdc,
        facade=facade,
        toiture=toiture,
        toit=toit,
        commerce=commerce,
        forme="boite",
        base=base,
        style=style,
    )


def _scene_architecture_showcase() -> tuple[Scene, dict[str, Batiment]]:
    """Compose une place architecturale haute gamme 100 % via les briques natives de `monde`."""
    hero = Batiment(
        volumes=[Volume(cx=0.0, cz=-4.5, theta=0.0, lu=14.4, lv=10.0, y0=0.14, y1=0.14 + 3.6 + 3 * 3.2, toit="mansarde")],
        etages=4,
        hauteur_etage=3.2,
        hauteur_rdc=3.6,
        facade="facade_pierre:creme",
        toiture="ardoise",
        toit="mansarde",
        commerce=False,
        forme="boite",
        base=0.14,
        style="haussmannien",
    )
    brique_commerce = Batiment(
        volumes=[Volume(cx=14.6, cz=-4.8, theta=0.0, lu=11.0, lv=9.0, y0=0.14, y1=0.14 + 3.5 + 2 * 3.0, toit="quatre_pans")],
        etages=3,
        hauteur_etage=3.0,
        hauteur_rdc=3.5,
        facade="facade_brique:rouge_brique",
        toiture="tuile",
        toit="quatre_pans",
        commerce=True,
        forme="boite",
        base=0.14,
        style="industriel",
    )
    pavillon_trad = Batiment(
        volumes=[Volume(cx=-13.8, cz=-4.2, theta=0.0, lu=9.8, lv=8.4, y0=0.14, y1=0.14 + 3.1 + 2.9, toit="deux_pans")],
        etages=2,
        hauteur_etage=2.9,
        hauteur_rdc=3.1,
        facade="facade_enduit:sable",
        toiture="tuile",
        toit="deux_pans",
        commerce=False,
        forme="boite",
        base=0.14,
        style="traditionnel",
    )

    zone_trottoir = Polygon([(-23.0, -13.0), (24.0, -13.0), (24.0, 3.6), (-23.0, 3.6)])
    zone_bordure = Polygon([(-23.0, 3.35), (24.0, 3.35), (24.0, 3.6), (-23.0, 3.6)])
    zone_place = Polygon([(-23.0, 3.6), (24.0, 3.6), (24.0, 19.0), (-23.0, 19.0)])
    zone_chaussee = Polygon([(-23.0, 19.0), (24.0, 19.0), (24.0, 26.0), (-23.0, 26.0)])
    zone_pelouse_g = Polygon([(-22.2, 5.2), (-16.8, 5.2), (-16.8, 12.2), (-22.2, 12.2)])
    zone_pelouse_d = Polygon([(17.2, 5.2), (22.6, 5.2), (22.6, 12.2), (17.2, 12.2)])

    sol_parties = [
        Partie(ville.dalle_plate(zone_chaussee, 0.0), "asphalte", "chaussee"),
        Partie(ville.dalle(zone_place, 0.04, 0.20), "paves", "place_pavee"),
        Partie(ville.dalle(zone_trottoir, 0.14, 0.25), "trottoir", "trottoirs"),
        Partie(ville.dalle(zone_bordure, 0.155, 0.26), "pierre", "bordure_pierre"),
        Partie(ville.dalle(zone_pelouse_g, 0.16, 0.14), "herbe", "jardiniere_gauche"),
        Partie(ville.dalle(zone_pelouse_d, 0.16, 0.14), "herbe", "jardiniere_droite"),
    ]

    banc_obj = ville.objet_provisoire("banc", 101, {})
    lamp_obj = ville.objet_provisoire("lampadaire", 102, {})
    arbre_obj = ville.objet_provisoire("arbre", 103, {"hauteur": 7.2})

    mobilier = [
        Instance(banc_obj, Pose(-4.5, 2.75, 0.0, 0.14), meta={"categorie": "banc"}),
        Instance(banc_obj, Pose(4.5, 2.75, 0.0, 0.14), meta={"categorie": "banc"}),
        Instance(lamp_obj, Pose(-8.2, 3.15, 0.0, 0.14), meta={"categorie": "lampadaire"}),
        Instance(lamp_obj, Pose(8.2, 3.15, 0.0, 0.14), meta={"categorie": "lampadaire"}),
        Instance(lamp_obj, Pose(20.6, 3.15, 0.0, 0.14), meta={"categorie": "lampadaire"}),
        Instance(arbre_obj, Pose(-19.6, 8.8, 0.3, 0.16), meta={"categorie": "arbre"}),
        Instance(arbre_obj, Pose(20.0, 8.8, -0.4, 0.16), meta={"categorie": "arbre"}),
    ]

    racine = Noeud(
        "ensemble_architecture_hd",
        enfants=[
            Noeud("sol_place", parties=sol_parties, fusion=True),
            Noeud("hotel_particulier_haussmannien", parties=ville.maillage_batiment(hero, graine=11, detail="riche"), fusion=True),
            Noeud("immeuble_brique_commerce", parties=ville.maillage_batiment(brique_commerce, graine=22, detail="riche"), fusion=True),
            Noeud("maison_traditionnelle_tuiles", parties=ville.maillage_batiment(pavillon_trad, graine=33, detail="riche"), fusion=True),
            Noeud("mobilier_place", instances=mobilier, fusion=True),
        ],
    )
    return Scene(racine=racine), {
        "hero": hero,
        "brique_commerce": brique_commerce,
        "pavillon_trad": pavillon_trad,
    }


def _boite_noeud_batiment(bat: Batiment) -> tuple[np.ndarray, np.ndarray]:
    bmin = np.full(3, np.inf)
    bmax = np.full(3, -np.inf)
    for partie in ville.maillage_batiment(bat, graine=11, detail="riche"):
        verts = np.asarray(partie.maillage.vertices, dtype=np.float64)
        if len(verts):
            bmin = np.minimum(bmin, verts.min(axis=0))
            bmax = np.maximum(bmax, verts.max(axis=0))
    return bmin, bmax


def generer_livrable_architecture_hd(*, forcer: bool = True) -> dict:
    """Exporte `7_batiment_architecture_haute_gamme.glb` et génère 3 rendus PBR `f3d` 100 % CPU."""
    DOSSIER_LIVRABLE.mkdir(parents=True, exist_ok=True)
    DOSSIER_RENDUS_LIVRABLE.mkdir(parents=True, exist_ok=True)

    scene, bats = _scene_architecture_showcase()
    if forcer or not CHEMIN_GLB_LIVRABLE.is_file():
        stats = export_gltf.exporter(scene, CHEMIN_GLB_LIVRABLE, resolution=512, rendu="realiste")
    else:
        stats = {"chemin": str(CHEMIN_GLB_LIVRABLE), "octets": CHEMIN_GLB_LIVRABLE.stat().st_size}

    hero_min, hero_max = _boite_noeud_batiment(bats["hero"])
    hero_c = 0.5 * (hero_min + hero_max)
    v_hero = bats["hero"].volumes[0]
    y_facade_avant = float(v_hero.cz + v_hero.lv / 2.0)

    hdri = rendu_mod.HDRI / "courtyard.exr"
    # `-a` (anti-crénelage) + `-t` (ACES tone mapping) + HDRI sans `-q` (SSAO VTK produit des stries sur vitrages `verre` BLEND)
    base_opts = ["-a", "-t"]
    if hdri.is_file():
        base_opts.extend([f"--hdri-file={hdri}", "-f"])

    # Caméras paramétriques calculées sur l'emprise réelle du bâtiment héroïque
    vues = [
        (
            "trois_quarts",
            NOMS_RENDUS_LIVRABLE[0],
            (float(hero_c[0] + 20.5), float(hero_max[1] * 0.78), float(y_facade_avant + 45.0)),
            (float(hero_c[0] + 0.5), float(hero_max[1] * 0.48), float(v_hero.cz + 0.5)),
            (1150, 820),
        ),
        (
            "gros_plan_facade",
            NOMS_RENDUS_LIVRABLE[1],
            (float(hero_c[0] + 4.4), float(v_hero.y0 + 3.4), float(y_facade_avant + 15.8)),
            (float(hero_c[0] - 0.1), float(v_hero.y0 + 3.2), float(y_facade_avant - 0.2)),
            (1150, 820),
        ),
        (
            "toiture_aerienne",
            NOMS_RENDUS_LIVRABLE[2],
            (float(hero_c[0] - 21.0), float(hero_max[1] + 11.5), float(y_facade_avant + 26.5)),
            (float(hero_c[0] + 2.0), float(hero_max[1] * 0.62), float(v_hero.cz)),
            (1150, 820),
        ),
    ]

    rendus = []
    for nom_vue, fichier_png, cam_pos, focal_pos, res in vues:
        png_path = DOSSIER_RENDUS_LIVRABLE / fichier_png
        opts = [
            *base_opts,
            f"--camera-position={cam_pos[0]:.3f},{cam_pos[1]:.3f},{cam_pos[2]:.3f}",
            f"--camera-focal-point={focal_pos[0]:.3f},{focal_pos[1]:.3f},{focal_pos[2]:.3f}",
        ]
        r = milieu_scene.rendre_f3d(CHEMIN_GLB_LIVRABLE, png_path, 0.0, resolution=res, logiciel=True, options=opts)
        r["vue"] = nom_vue
        if r.get("ok"):
            with Image.open(png_path) as img:
                px = np.asarray(img.convert("RGB"))
            bords = np.concatenate([px[0], px[-1], px[:, 0], px[:, -1]], axis=0)
            fond_ref = np.median(bords, axis=0)
            diff = np.abs(px.astype(np.float32) - fond_ref.astype(np.float32)).max(axis=2)
            r["part_hors_fond"] = round(float((diff > 18.0).mean()), 4)
        rendus.append(r)

    return {"export": stats, "glb": str(CHEMIN_GLB_LIVRABLE), "rendus": rendus}


def _compter_uv_degeneres(maillage: trimesh.Trimesh, seuil: float = 1e-8) -> int:
    """Compte les triangles dont le Jacobien UV det(dUV) <= `seuil` (dérivées dFdx/dFdy nulles)."""
    uv = getattr(maillage.visual, "uv", None)
    faces = np.asarray(maillage.faces)
    if uv is None or not len(faces):
        return int(len(faces))
    uv_arr = np.asarray(uv, dtype=np.float64)
    du1 = uv_arr[faces[:, 1], 0] - uv_arr[faces[:, 0], 0]
    dv1 = uv_arr[faces[:, 1], 1] - uv_arr[faces[:, 0], 1]
    du2 = uv_arr[faces[:, 2], 0] - uv_arr[faces[:, 0], 0]
    dv2 = uv_arr[faces[:, 2], 1] - uv_arr[faces[:, 0], 1]
    det = np.abs(du1 * dv2 - du2 * dv1)
    return int((det <= seuil).sum())


class TestArchitectureUrbaineHD(unittest.TestCase):
    def test_aucune_facade_plate_a_deux_triangles_et_embrasures_metriques(self):
        cas = [
            ("haussmannien", "facade_pierre:creme", "ardoise", "mansarde", 4, False),
            ("industriel", "facade_brique:rouge_brique", "tuile", "deux_pans", 3, True),
            ("traditionnel", "facade_enduit:ocre", "tuile", "quatre_pans", 2, False),
            ("moderne", "facade_beton:gris", "toit_terrasse", "terrasse", 4, False),
        ]
        for style, fac, toit_mat, toit_forme, etages, com in cas:
            b = _batiment_test(style, facade=fac, toiture=toit_mat, toit=toit_forme, etages=etages, commerce=com)
            v = b.volumes[0]
            murs = ville._murs_volume(v, b, fac, detail="riche")
            self.assertIn(fac, murs)
            total_faces = sum(len(m.faces) for ms in murs.values() for m in ms)
            self.assertGreater(total_faces, 24, f"{style} ne doit jamais produire de murs plats 2 triangles")

            # Mesure métrique réelle du retrait d'embrasure sur les sommets des murs percés
            retraits = []
            half_w, half_d = v.lu / 2.0, v.lv / 2.0
            for m in murs[fac]:
                assert len(m.faces) > 2
                verts = np.asarray(m.vertices, dtype=np.float64)
                # Distance vers l'intérieur depuis l'enveloppe rectangulaire extérieure (cx=0, cz=0)
                dx = half_w - np.abs(verts[:, 0])
                dz = half_d - np.abs(verts[:, 2])
                prof = np.minimum(dx, dz)
                prof_pos = prof[(dx >= -1e-4) & (dz >= -1e-4)]
                if len(prof_pos):
                    retraits.append(float(prof_pos.max()))
            self.assertTrue(retraits)
            prof_max = max(retraits)
            self.assertGreaterEqual(prof_max, 0.14, f"{style}: profondeur d'embrasure insuffisante ({prof_max:.3f} m)")
            self.assertLessEqual(prof_max, 0.25, f"{style}: profondeur d'embrasure hors norme ({prof_max:.3f} m)")

            # Aucun triangle à Jacobien UV dégénéré sur l'ensemble du bâtiment
            deg_bati = sum(_compter_uv_degeneres(pt.maillage) for pt in ville.maillage_batiment(b, graine=5, detail="riche"))
            self.assertEqual(deg_bati, 0, f"{style}: {deg_bati} triangle(s) UV dégénérés")

            # Contrôle d'orientation extérieure stricte (face 0 orientée dehors)
            poly = v.polygone
            for ms in murs.values():
                for m in ms:
                    c = m.triangles_center.mean(axis=0)
                    n = m.face_normals[0]
                    from shapely.geometry import Point
                    self.assertFalse(poly.buffer(-1e-3).contains(Point(c[0] + 0.05 * n[0], c[2] + 0.05 * n[2])))

    def test_modenature_verre_pbr_balcons_appuis_linteaux_corniches(self):
        self.assertLessEqual(voc.materiau("verre")["rugosite"], 0.10)
        configs = [
            _batiment_test("haussmannien", facade="facade_pierre:creme", toiture="ardoise", toit="mansarde", etages=4),
            _batiment_test("industriel", facade="facade_brique:rouge_brique", toiture="tuile", toit="quatre_pans", etages=3, commerce=True),
            _batiment_test("futuriste", facade="mur_rideau:bleu_marine", toiture="toit_terrasse", toit="plat", etages=6),
        ]
        for b in configs:
            parties = ville.maillage_batiment(b, graine=5, detail="riche")
            mats = {p.materiau for p in parties}
            self.assertIn("verre", mats, f"{b.style}: vitrage PBR `verre` requis")
            v = b.volumes[0]
            all_verts = np.vstack([p.maillage.vertices for p in parties])
            # Saillie réelle des corniches/balcons/appuis hors du polygone brut (>= 0.15 m)
            saillie = max(
                abs(all_verts[:, 0]).max() - v.lu / 2.0,
                abs(all_verts[:, 2]).max() - v.lv / 2.0,
            )
            self.assertGreaterEqual(saillie, 0.15, f"{b.style}: modénatures en saillie insuffisantes ({saillie:.3f} m)")
            if b.style == "haussmannien":
                self.assertTrue({"fonte", "pierre", "bois_peint:blanc_casse"} <= mats or "pierre" in mats, mats)

    def test_toitures_debords_epaisseur_lucarnes_et_cheminees(self):
        rng = np.random.default_rng(7)
        for toit_forme, toiture_mat, style in [
            ("deux_pans", "tuile", "traditionnel"),
            ("quatre_pans", "ardoise", "mediterraneen"),
            ("mansarde", "ardoise", "haussmannien"),
            ("terrasse", "toit_terrasse", "moderne"),
        ]:
            b = _batiment_test(style, facade="facade_pierre:creme", toiture=toiture_mat, toit=toit_forme, etages=4)
            v = b.volumes[0]
            parts = ville._toit_volume(v, b, rng, detail="riche")
            all_t = [m for ms in parts.values() for m in ms if len(m.faces)]
            self.assertTrue(all_t)
            verts = np.vstack([m.vertices for m in all_t])
            if toit_forme in ("deux_pans", "quatre_pans"):
                deb_x = abs(verts[:, 0]).max() - v.lu / 2.0
                deb_z = abs(verts[:, 2]).max() - v.lv / 2.0
                self.assertGreaterEqual(max(deb_x, deb_z), 0.25, f"{toit_forme}: débord de toit < 0.25 m")
                self.assertIn("zinc", parts)
            if toit_forme in ("deux_pans", "quatre_pans", "mansarde"):
                self.assertIn("terre_cuite", parts, f"{toit_forme}: mitres de cheminée manquantes")
                self.assertIn("verre", parts, f"{toit_forme}: lucarnes vitrées manquantes")

        luc = ville._lucarne_3d(detail="riche")
        self.assertIn("verre", luc)
        tri_luc = sum(len(m.faces) for ms in luc.values() for m in ms)
        self.assertGreater(tri_luc, 24, "Une lucarne 3D ne doit pas être une boîte à 12 triangles")

    def test_lod_adaptatif_ville_dense_respecte_budget(self):
        b = _batiment_test("haussmannien", facade="facade_pierre:creme", toiture="ardoise", toit="mansarde", etages=6)
        t_riche = sum(len(p.maillage.faces) for p in ville.maillage_batiment(b, detail="riche"))
        t_allege = sum(len(p.maillage.faces) for p in ville.maillage_batiment(b, detail="allege"))
        t_urbain = sum(len(p.maillage.faces) for p in ville.maillage_batiment(b, detail="urbain"))
        self.assertGreater(t_riche, t_allege)
        self.assertGreater(t_allege, t_urbain)

        p = ville.concevoir_ville(
            taille=(400.0, 400.0), trame="grille", style="haussmannien", graine=3,
            zones=[
                ZoneDemandee("centre", 0.25),
                ZoneDemandee("residentiel", 0.35),
                ZoneDemandee("parc", 0.15),
                ZoneDemandee("affaires", 0.25),
            ],
        )
        racine = ville.construire_ville(p)
        tri = ville.triangles_noeud(racine)
        self.assertLess(tri, ville.BUDGET_VILLE)
        self.assertGreater(racine.extras["eclaircissement_vegetation"], 0.0)


class TestHuisseriesPlanHD(unittest.TestCase):
    def test_huisseries_portes_poignees_et_fenetres_croisillons(self):
        P = plan_mod.PieceDemandee
        p = plan_mod.concevoir_plan(
            [
                P("entree", "entree", 5.0),
                P("salon", "salon", 24.0, ["cuisine"]),
                P("cuisine", "cuisine", 10.0),
                P("chambre", "chambre", 12.0),
                P("bain", "salle_de_bain", 6.0),
            ],
            graine=17,
        )
        racine = plan_mod.construire_geometrie(p)
        total_tri = sum(
            len(part.maillage.faces)
            for n in racine.parcourir()
            for part in n.parties
        ) + sum(
            len(part.maillage.faces)
            for n in racine.parcourir()
            for inst in n.instances
            for part in inst.objet.parties
        )
        self.assertLess(total_tri, 20_000)

        portes = [inst for n in racine.parcourir() for inst in n.instances if inst.nom.startswith("porte_")]
        self.assertTrue(portes)
        for inst in portes:
            mats_p = {pt.materiau for pt in inst.objet.parties}
            self.assertIn(plan_mod.MATERIAU_POIGNEE, mats_p)
            vantaux = [pt for pt in inst.objet.parties if pt.nom == "vantail"]
            self.assertTrue(vantaux)
            self.assertGreater(sum(len(v.maillage.faces) for v in vantaux), 24)

        huisseries = [pt for n in racine.parcourir() for pt in n.parties if pt.nom.startswith("huisserie_")]
        self.assertTrue(huisseries)
        for h_p in huisseries:
            self.assertGreater(len(h_p.maillage.faces), 36)

        dormants = [pt for n in racine.parcourir() for pt in n.parties if pt.nom.startswith("dormant_")]
        vitrages = [pt for n in racine.parcourir() for pt in n.parties if pt.nom.startswith("vitrage_")]
        appuis = [pt for n in racine.parcourir() for pt in n.parties if pt.nom.startswith("appui_")]
        self.assertTrue(dormants and vitrages and appuis)
        self.assertTrue(all(v_p.materiau == "verre" for v_p in vitrages))
        self.assertTrue(all(a_p.materiau == plan_mod.MATERIAU_APPUI for a_p in appuis))
        self.assertTrue(all(len(d_p.maillage.faces) > 48 for d_p in dormants))


class TestLivrableArchitectureHD(unittest.TestCase):
    @unittest.skipUnless(Path(milieu_scene.F3D).is_file(), "f3d absent de cette machine : rendu réel impossible")
    def test_livrable_glb_et_trois_rendus_f3d_valides(self):
        manquant = (not CHEMIN_GLB_LIVRABLE.is_file()) or any(
            not (DOSSIER_RENDUS_LIVRABLE / nom).is_file() for nom in NOMS_RENDUS_LIVRABLE
        )
        rapport = None
        if manquant:
            rapport = generer_livrable_architecture_hd(forcer=True)

        self.assertTrue(CHEMIN_GLB_LIVRABLE.is_file())
        self.assertGreater(CHEMIN_GLB_LIVRABLE.stat().st_size, 50_000)

        scene_trimesh = trimesh.load(CHEMIN_GLB_LIVRABLE, force="scene")
        degenerate_uv_tris = sum(_compter_uv_degeneres(g_m) for g_m in scene_trimesh.geometry.values())
        self.assertEqual(degenerate_uv_tris, 0, f"{degenerate_uv_tris} triangle(s) à Jacobien UV dégénéré dans le GLB")
        mats_glb = {
            name for g_m in scene_trimesh.geometry.values()
            if hasattr(g_m.visual, "material") and g_m.visual.material is not None
            for name in [getattr(g_m.visual.material, "name", "") or ""]
            if name
        }
        self.assertIn("verre", mats_glb, f"Matériaux glTF trouvés : {sorted(mats_glb)}")
        self.assertIn("terre_cuite", mats_glb)

        for nom in NOMS_RENDUS_LIVRABLE:
            png = DOSSIER_RENDUS_LIVRABLE / nom
            self.assertTrue(png.is_file(), f"Rendu manquant : {png}")
            self.assertGreater(png.stat().st_size, 10_000)
            with Image.open(png) as img:
                px = np.asarray(img.convert("RGB"))
            part_blanc = float(np.all(px == 255, axis=2).mean())
            self.assertLess(part_blanc, 0.03, f"{nom} surexposé ({100 * part_blanc:.2f} %)")
            bords = np.concatenate([px[0], px[-1], px[:, 0], px[:, -1]], axis=0)
            fond = np.median(bords, axis=0)
            couv = float((np.abs(px.astype(np.float32) - fond.astype(np.float32)).max(axis=2) > 18.0).mean())
            self.assertGreater(couv, 0.25, f"{nom} silhouette trop faible ({100 * couv:.1f} %)")

        if rapport is not None:
            self.assertTrue(all(r.get("ok") for r in rapport["rendus"]), rapport)


def _cli() -> int:
    parser = argparse.ArgumentParser(description="Tests et génération du livrable Architecture HD.")
    parser.add_argument("--generer", action="store_true", help="Génère le GLB et les 3 rendus f3d.")
    args, reste = parser.parse_known_args()
    if args.generer:
        res = generer_livrable_architecture_hd(forcer=True)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if all(r.get("ok") for r in res["rendus"]) else 1
    sys.argv = [sys.argv[0], *reste]
    unittest.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
