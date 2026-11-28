"""Matière animée mesurée dans le fichier — sur des GLB construits ici, dont la réponse est connue.

Aucune forme ne représente un sujet : une nappe ondulante, une population de gouttes lancées sous la pesanteur
(ou sans elle), un volume clos qui se vide, un plan qui fait défiler sa texture (vers le bas, vers le haut, à vitesse
nulle), un volume de densité qui monte et s'élargit (ou reste figé), et un pavé opaque immobile. Les GLB sont écrits
octet par octet (JSON + tampon) ; aucun réseau, aucune carte graphique.
"""
from __future__ import annotations

import io
import json
import math
import struct
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import matiere  # noqa: E402

G = matiere.G


# --------------------------------------------------------------------------- écriture d'un GLB

class _Glb:
    """Scène glTF minimale : tampon unique, nœuds, maillages, matériaux, textures, animations."""

    def __init__(self) -> None:
        self.binaire = bytearray()
        self.vues: list[dict] = []
        self.accesseurs: list[dict] = []
        self.noeuds: list[dict] = []
        self.maillages: list[dict] = []
        self.materiaux: list[dict] = []
        self.textures: list[dict] = []
        self.images: list[dict] = []
        self.animations: list[dict] = []

    def octets(self, donnees: bytes) -> int:
        while len(self.binaire) % 4:
            self.binaire.append(0)
        self.vues.append({"buffer": 0, "byteOffset": len(self.binaire), "byteLength": len(donnees)})
        self.binaire.extend(donnees)
        return len(self.vues) - 1

    def tableau(self, valeurs, type_acc: str, composante: int = 5126, bornes: bool = False) -> int:
        dtype = {5126: np.float32, 5125: np.uint32}[composante]
        tableau = np.ascontiguousarray(np.asarray(valeurs, dtype=dtype))
        vue = self.octets(tableau.tobytes())
        n = len(tableau) if tableau.ndim > 1 or type_acc == "SCALAR" else 1
        acc = {"bufferView": vue, "componentType": composante, "count": int(n), "type": type_acc}
        if bornes:
            plat = tableau.reshape(int(n), -1)
            acc["min"], acc["max"] = plat.min(axis=0).tolist(), plat.max(axis=0).tolist()
        self.accesseurs.append(acc)
        return len(self.accesseurs) - 1

    def texture(self) -> int:
        """Damier saturé de 8 × 8 (cases de 2 texels) : un motif dans les deux sens, qui se voit défiler dans toute
        direction. Une image unie ne montrerait rien bouger (contre-preuve D1 du 21/11/2026)."""
        from PIL import Image
        tampon = io.BytesIO()
        case = ((np.arange(8)[:, None] // 2 + np.arange(8)[None, :] // 2) % 2).astype(bool)
        pixels = np.where(case[..., None], np.array([40, 90, 200]), np.array([30, 160, 220])).astype(np.uint8)
        Image.fromarray(pixels, "RGB").save(tampon, format="PNG")
        self.images.append({"bufferView": self.octets(tampon.getvalue()), "mimeType": "image/png"})
        self.textures.append({"source": len(self.images) - 1})
        return len(self.textures) - 1

    def materiau(self, **champs) -> int:
        self.materiaux.append(champs)
        return len(self.materiaux) - 1

    def maillage(self, sommets, faces, materiau=None, uv=None, cibles=None) -> int:
        primitive = {"attributes": {"POSITION": self.tableau(sommets, "VEC3", bornes=True)},
                     "indices": self.tableau(np.asarray(faces).reshape(-1), "SCALAR", 5125)}
        if uv is not None:
            primitive["attributes"]["TEXCOORD_0"] = self.tableau(uv, "VEC2")
        if materiau is not None:
            primitive["material"] = materiau
        maillage = {"primitives": [primitive]}
        if cibles:
            primitive["targets"] = [{"POSITION": self.tableau(c, "VEC3", bornes=True)} for c in cibles]
            maillage["weights"] = [0.0] * len(cibles)
        self.maillages.append(maillage)
        return len(self.maillages) - 1

    def noeud(self, **champs) -> int:
        self.noeuds.append({k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in champs.items()})
        return len(self.noeuds) - 1

    def animation(self, canaux, nom: str = "clip") -> None:
        """`canaux` : liste de (nœud, chemin, instants, valeurs) en interpolation LINEAR."""
        anim = {"name": nom, "channels": [], "samplers": []}
        for noeud, chemin, instants, valeurs in canaux:
            valeurs = np.asarray(valeurs, np.float64)
            if chemin == "weights":
                sortie = self.tableau(valeurs.reshape(-1), "SCALAR")
            else:
                sortie = self.tableau(valeurs.reshape(len(instants), -1), "VEC3")
            anim["samplers"].append({"input": self.tableau(instants, "SCALAR", bornes=True), "output": sortie,
                                     "interpolation": "LINEAR"})
            anim["channels"].append({"sampler": len(anim["samplers"]) - 1,
                                     "target": {"node": noeud, "path": chemin}})
        self.animations.append(anim)

    def ecrire(self, chemin: Path, racines: list[int] | None = None) -> Path:
        racines = list(range(len(self.noeuds))) if racines is None else racines
        gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": racines}], "nodes": self.noeuds,
                "meshes": self.maillages, "buffers": [{"byteLength": 0}], "bufferViews": self.vues,
                "accessors": self.accesseurs}
        for cle, valeur in (("materials", self.materiaux), ("textures", self.textures), ("images", self.images),
                            ("animations", self.animations)):
            if valeur:
                gltf[cle] = valeur
        while len(self.binaire) % 4:
            self.binaire.append(0)
        gltf["buffers"][0]["byteLength"] = len(self.binaire)
        texte = json.dumps(gltf).encode()
        texte += b" " * ((4 - len(texte) % 4) % 4)
        corps = (struct.pack("<II", len(texte), 0x4E4F534A) + texte
                 + struct.pack("<II", len(self.binaire), 0x004E4942) + bytes(self.binaire))
        chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(corps)) + corps)
        return chemin


# --------------------------------------------------------------------------- formes

def _pave(dx, dy, dz, centre=(0.0, 0.0, 0.0)):
    x, y, z = dx / 2, dy / 2, dz / 2
    sommets = np.array([[-x, -y, -z], [x, -y, -z], [x, y, -z], [-x, y, -z],
                        [-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z]]) + np.asarray(centre)
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return sommets, np.asarray(faces)


def _grille(n: int = 8):
    """Carré unité découpé en n × n, plan (x, z) ; et ses faces."""
    xs = np.linspace(0.0, 1.0, n + 1)
    X, Z = np.meshgrid(xs, xs, indexing="ij")
    sommets = np.stack([X.ravel(), np.zeros(X.size), Z.ravel()], axis=1)
    faces = []
    for i in range(n):
        for j in range(n):
            a, b, c, d = i * (n + 1) + j, (i + 1) * (n + 1) + j, (i + 1) * (n + 1) + j + 1, i * (n + 1) + j + 1
            faces += [(a, c, b), (a, d, c)]
    return sommets, np.asarray(faces)


TRANSMISSION = {"extensions": {"KHR_materials_transmission": {"transmissionFactor": 1.0}}}


def _mesurer(chemin: Path) -> dict:
    rapport = matiere.mesurer(chemin)
    assert rapport["mesurable"], rapport.get("motif")
    json.dumps(rapport)                               # sérialisable tel quel
    return rapport


# --------------------------------------------------------------------------- 0. sans matière

def test_fichier_sans_matiere_le_dit(tmp_path):
    glb = _Glb()
    sommets, faces = _pave(1.0, 1.0, 1.0)
    glb.noeud(mesh=glb.maillage(sommets, faces))
    r = _mesurer(glb.ecrire(tmp_path / "pave.glb"))
    s = r["synthese"]
    assert s["matiere_animee"] is False
    assert s["formes_animees"] == []
    assert "aucune matière animée" in s["motif"]
    assert all(v == 0 for v in s["nombre"].values())


def test_liquide_transparent_immobile_nomme_sans_etre_anime(tmp_path):
    glb = _Glb()
    sommets, faces = _pave(1.0, 1.0, 1.0)
    m = glb.materiau(name="eau du verre", **TRANSMISSION)
    glb.noeud(mesh=glb.maillage(sommets, faces, materiau=m))
    s = _mesurer(glb.ecrire(tmp_path / "verre.glb"))["synthese"]
    assert s["matiere_animee"] is False
    assert s["matieres_transparentes_immobiles"] == ["eau du verre"]
    assert "transparente immobile" in s["motif"]


def test_fichier_illisible_le_dit(tmp_path):
    chemin = tmp_path / "faux.glb"
    chemin.write_bytes(b"pas un glb")
    r = matiere.mesurer(chemin)
    assert r["mesurable"] is False and r["motif"]
    assert matiere.mesurer(tmp_path / "absent.glb")["motif"] == "fichier introuvable"


# --------------------------------------------------------------------------- 1. nappe animée (liquide en maillage)

def _nappe(chemin: Path, amplitude: float, saut_a: float | None = None) -> Path:
    """Nappe ouverte transparente, déformée par une cible de morphing d'onde ; poids 0 → 1 → 0 sur 2 s."""
    glb = _Glb()
    sommets, faces = _grille(8)
    onde = np.zeros_like(sommets)
    onde[:, 1] = amplitude * np.sin(2 * math.pi * sommets[:, 0])
    m = glb.materiau(name="nappe", **TRANSMISSION)
    n = glb.noeud(mesh=glb.maillage(sommets, faces, materiau=m, cibles=[onde]))
    instants = np.linspace(0.0, 2.0, 61)
    poids = np.sin(math.pi * instants / 2.0) ** 2
    if saut_a is not None:
        poids = poids.copy()
        poids[int(saut_a * 30)] += 3.0              # une image téléportée
    glb.animation([(n, "weights", instants, poids)])
    return glb.ecrire(chemin)


def test_nappe_animee_deplacement_mesure_et_continue(tmp_path):
    a = 0.05
    r = _mesurer(_nappe(tmp_path / "nappe.glb", a))
    s = r["synthese"]
    assert s["matiere_animee"] is True and s["formes_animees"] == ["liquide"]
    clip = r["formes"]["liquides"][0]["clips"][0]
    assert clip["fige"] is False
    taille = r["formes"]["liquides"][0]["taille"]
    # le sommet le plus déplacé l'est de l'amplitude de l'onde (au plus près de sin = 1 sur la grille : x = 1/4)
    assert clip["deplacement_relatif"]["max"] * taille == pytest.approx(a, rel=1e-3)
    assert clip["continuite"]["saut"] < 2.0                   # sans téléportation
    assert clip["continuite"]["raccord_de_boucle"] < 1.0      # la boucle se referme (poids 0 → 0)
    assert clip["volume"]["mesurable"] is False               # nappe ouverte : pas de volume enclos


def test_nappe_avec_image_teleportee_saut_lu(tmp_path):
    r = _mesurer(_nappe(tmp_path / "nappe_saut.glb", 0.05, saut_a=1.0))
    clip = r["formes"]["liquides"][0]["clips"][0]
    assert clip["continuite"]["saut"] > 5.0
    assert clip["continuite"]["instant_du_saut_s"] == pytest.approx(1.0, abs=0.05)


# --------------------------------------------------------------------------- 2. liquide fermé qui perd du volume

@pytest.mark.parametrize("echelle", [1.0, 0.5])
def test_liquide_ferme_variation_de_volume_exacte(tmp_path, echelle):
    """Le pavé clos se contracte d'un facteur `echelle` à mi-clip : volume relatif échelle³ − 1."""
    glb = _Glb()
    sommets, faces = _pave(1.0, 1.0, 1.0, centre=(0.0, 0.5, 0.0))
    centre = np.array([0.0, 0.5, 0.0])
    cible = (sommets - centre) * (echelle - 1.0)
    m = glb.materiau(name="liquide", **TRANSMISSION)
    n = glb.noeud(mesh=glb.maillage(sommets, faces, materiau=m, cibles=[cible]))
    instants = np.linspace(0.0, 1.0, 31)
    glb.animation([(n, "weights", instants, np.minimum(1.0, 2.0 * instants))])
    r = _mesurer(glb.ecrire(tmp_path / ("bloc_%g.glb" % echelle)))
    liq = r["formes"]["liquides"]
    if echelle == 1.0:
        # cible nulle : rien ne bouge, le liquide est déclaré figé, et la synthèse ne le compte pas animé
        assert liq[0]["clips"][0]["fige"] is True
        assert r["synthese"]["matiere_animee"] is False
        return
    vol = liq[0]["clips"][0]["volume"]
    assert vol["mesurable"] is True
    assert vol["variation_min"] == pytest.approx(echelle ** 3 - 1.0, abs=1e-4)
    assert r["synthese"]["liquide"]["variation_de_volume_max"] == pytest.approx(1.0 - echelle ** 3, abs=1e-4)


# --------------------------------------------------------------------------- 3. jet de gouttes

def _jet(chemin: Path, pesanteur: float, gouttes: int = 6, v0=(0.6, 3.0, 0.0)) -> Path:
    """Gouttes (pavés de 1 cm) lancées depuis l'origine à des instants décalés, clés toutes les 1/30 s sur 1 s."""
    glb = _Glb()
    sommets, faces = _pave(0.01, 0.01, 0.01)
    m = glb.maillage(sommets, faces)
    instants = np.linspace(0.0, 1.0, 31)
    canaux = []
    for k in range(gouttes):
        angle = 2 * math.pi * k / gouttes
        v = np.array([v0[0] * math.cos(angle), v0[1], v0[0] * math.sin(angle)])
        t = instants
        p = v[None, :] * t[:, None] + 0.5 * np.array([0.0, -pesanteur, 0.0])[None, :] * (t ** 2)[:, None]
        n = glb.noeud(mesh=m)
        canaux.append((n, "translation", instants, p))
    glb.animation(canaux, nom="emission")
    return glb.ecrire(chemin)


def test_jet_parabolique_acceleration_de_la_pesanteur_et_origine(tmp_path):
    r = _mesurer(_jet(tmp_path / "jet.glb", G))
    s = r["synthese"]
    # lancées une seule fois, sans naissance ni renouvellement : des corps en vol, pas une émission de matière
    assert s["formes_animees"] == ["corps_en_vol"] and s["matiere_animee"] is False
    pop = r["formes"]["particules"][0]
    assert pop["corps_en_vol"] == 6
    dyn = pop["dynamique"]
    assert dyn["acceleration_mediane_m_s2"][1] == pytest.approx(-G, rel=0.01)
    assert dyn["ecart_a_la_gravite_de_l_acceleration_mediane"] < 0.01
    assert dyn["ecart_a_la_parabole"]["p95"] < 0.01              # interpolation linéaire entre clés : résidu minime
    assert dyn["part_qui_retombe"] == pytest.approx(1.0)
    assert pop["continuite"]["saut_max"] < 2.0


def test_jet_sans_pesanteur_ecart_a_la_gravite_total(tmp_path):
    r = _mesurer(_jet(tmp_path / "jet_droit.glb", 0.0))
    dyn = r["formes"]["particules"][0]["dynamique"]
    assert abs(dyn["acceleration_mediane_m_s2"][1]) < 0.05 * G
    assert dyn["ecart_a_la_gravite_de_l_acceleration_mediane"] == pytest.approx(1.0, abs=0.05)
    assert dyn["part_qui_retombe"] == pytest.approx(0.0)


def test_deux_corps_ne_font_pas_une_population(tmp_path):
    r = _mesurer(_jet(tmp_path / "deux.glb", G, gouttes=2))
    assert r["formes"]["particules"] == []


# --------------------------------------------------------------------------- 4. écoulement par carte de flux

def _paroi(chemin: Path, flux: dict | None, texture: bool = True) -> Path:
    """Paroi verticale de 1 m × 1 m (plan x, y) ; v = 1 − y (convention glTF : v vers le bas), u = x."""
    glb = _Glb()
    sommets, faces = _grille(4)
    sommets = sommets[:, [0, 2, 1]]                      # (x, 0, z) → (x, z, 0) : plan vertical
    faces = faces[:, [0, 2, 1]]
    uv = np.stack([sommets[:, 0], 1.0 - sommets[:, 1]], axis=1)
    champs = {"name": "paroi"}
    if texture:
        champs["pbrMetallicRoughness"] = {"baseColorTexture": {"index": glb.texture()}}
    if flux is not None:
        champs["extras"] = {"aurora_flow": flux}
    m = glb.materiau(**champs)
    glb.noeud(mesh=glb.maillage(sommets, faces, materiau=m, uv=uv))
    return glb.ecrire(chemin)


def _flux(direction, vitesse_uv, vitesse=1.0):
    return {"schema": matiere.SCHEMA_ECOULEMENT, "defilement": "continu", "masque": "aucun",
            "direction": list(direction), "vitesse": vitesse, "vitesse_uv": vitesse_uv}


def test_ecoulement_qui_descend_vitesse_exacte(tmp_path):
    # le motif avance de −direction·vitesse_uv en texture : direction (0, −1) → +v → vers le bas
    r = _mesurer(_paroi(tmp_path / "chute.glb", _flux((0.0, -1.0), 0.5)))
    e = r["formes"]["ecoulements"][0]
    assert e["visualiseur"]["lisible"] is True
    assert e["fige"] is False
    assert e["part_qui_defile"] == pytest.approx(1.0)
    assert e["vitesse_m_s"]["p50"] == pytest.approx(0.5, rel=1e-6)   # 1 m par unité de texture
    assert e["direction"]["part_en_paroi_raide"] == pytest.approx(1.0)
    assert e["direction"]["part_descendante_des_parois_raides"] == pytest.approx(1.0)
    assert r["synthese"]["formes_animees"] == ["ecoulement"]


def test_ecoulement_qui_remonte_une_paroi_sans_source(tmp_path):
    r = _mesurer(_paroi(tmp_path / "remonte.glb", _flux((0.0, 1.0), 0.5)))
    e = r["formes"]["ecoulements"][0]
    assert e["direction"]["part_descendante_des_parois_raides"] == pytest.approx(0.0)
    assert e["ilots"]["part_coherente"] == pytest.approx(0.0)
    assert e["ilots"]["plus_grand_incoherent"]["classe"] == "amont_libre"


def test_carte_de_flux_nulle_figee(tmp_path):
    r = _mesurer(_paroi(tmp_path / "nulle.glb", _flux((0.0, -1.0), 0.0)))
    e = r["formes"]["ecoulements"][0]
    assert e["fige"] is True
    assert e["vitesse_m_s"]["p50"] == 0.0
    assert e["direction"]["mesurable"] is False
    assert r["synthese"]["matiere_animee"] is False


def test_carte_de_flux_sans_texture_illisible_par_le_visualiseur(tmp_path):
    r = _mesurer(_paroi(tmp_path / "sans_texture.glb", _flux((0.0, -1.0), 0.5), texture=False))
    e = r["formes"]["ecoulements"][0]
    assert e["visualiseur"]["lisible"] is False
    assert any("texture de couleur" in m for m in e["visualiseur"]["motifs"])
    assert r["synthese"]["matiere_animee"] is False
    assert r["synthese"]["ecoulement"]["lisibles_par_le_visualiseur"] == 0


# --------------------------------------------------------------------------- 5. volume de gaz

def _gaz(chemin: Path, monte: bool) -> Path:
    """Panache de densité gaussien dans une boîte de 1,1 × 2 × 1,1 m, posé sur un pavé émetteur ; 12 images à 12 i/s.

    S'il monte, son centre s'élève et sa largeur croît avec la hauteur (un panache) ; sinon toutes les images sont
    identiques."""
    glb = _Glb()
    sommets, faces = _pave(0.2, 0.1, 0.2, centre=(0.0, -0.05, 0.0))
    glb.noeud(mesh=glb.maillage(sommets, faces))
    nx, ny, nz, images = 11, 20, 11, 12              # nombre impair : une colonne de cellules sur l'axe
    mn, mx = np.array([-0.55, 0.0, -0.55]), np.array([0.55, 2.0, 0.55])
    pas = (mx - mn) / np.array([nx, ny, nz])
    xs, ys, zs = (mn[i] + (np.arange(n) + 0.5) * pas[i] for i, n in enumerate((nx, ny, nz)))
    Z, Y, X = np.meshgrid(zs, ys, xs, indexing="ij")
    flux, decalages = bytearray(), [0]
    for k in range(images):
        haut = 0.3 + (1.2 * k / (images - 1) if monte else 0.0)
        largeur = 0.06 + 0.1 * Y
        rho = np.exp(-((X ** 2 + Z ** 2) / (2 * largeur ** 2))) * (Y <= haut) * np.exp(-Y / 3.0)
        q = np.round(np.sqrt(np.clip(rho, 0.0, 1.0)) * 255).astype(np.uint8)[..., None]
        flux.extend(zlib.compress(q.tobytes()))
        decalages.append(len(flux))
    vue = glb.octets(bytes(flux))
    glb.noeud(extras={"aurora_volume": {"schema": matiere.SCHEMA_VOLUME, "milieu": "fumee", "nature": "gaz",
                                         "dims": [nx, ny, nz], "boite": {"min": mn.tolist(), "max": mx.tolist()},
                                         "canaux": ["densite"], "fps": 12, "images": images,
                                         "decalages": decalages, "bufferView": vue, "optique": {}}})
    return glb.ecrire(chemin)


def test_gaz_qui_monte_et_s_elargit(tmp_path):
    r = _mesurer(_gaz(tmp_path / "panache.glb", monte=True))
    v = r["formes"]["volumes"][0]
    assert v["visualiseur"]["lisible"] is True
    assert v["fige"] is False
    assert v["montee"]["centre_de_masse_au_dessus_de_la_source_relatif"] > 0
    assert v["dispersion"]["elargissement_par_unite_de_distance"] > 0
    # la bouche du panache (la rangée la plus basse, centrée à 5 cm) touche l'émetteur
    assert v["source"]["origine"] == pytest.approx([0.0, 0.05, 0.0], abs=1e-6)
    assert v["source"]["direction_mesuree"][1] > 0.99
    # distance lue sur des points tirés sur l'émetteur (pas d'un tirage de quelques millimètres) : 2 % près
    assert v["source"]["distance_a_la_surface_emettrice_relative"] == pytest.approx(
        0.05 / np.linalg.norm([1.1, 2.0, 1.1]), rel=0.02)
    assert r["synthese"]["formes_animees"] == ["volume"]


def test_gaz_fige_dit_fige(tmp_path):
    r = _mesurer(_gaz(tmp_path / "fige.glb", monte=False))
    v = r["formes"]["volumes"][0]
    assert v["fige"] is True
    assert r["synthese"]["matiere_animee"] is False
    assert r["synthese"]["volume"]["figes"] == 1


# --------------------------------------------------------------------------- 6. contrat

def test_cli_rend_du_json(tmp_path, capsys):
    chemin = _jet(tmp_path / "cli.glb", G)
    assert matiere.main([str(chemin)]) == 0
    sortie = json.loads(capsys.readouterr().out)
    assert sortie["schema"] == matiere.SCHEMA
    assert "definitions" in sortie and "synthese" in sortie
    assert matiere.main([]) == 2


def test_soudure_econome_egale_la_soudure_du_rig():
    from juge_3d import rig
    rng = np.random.default_rng(3)
    points = rng.random((300, 3))
    points = np.concatenate([points, points[:120], points[:40]])      # sommets exactement confondus
    points[5] = points[6] + 1e-7                                       # et une paire proche non identique
    a = matiere._souder(points, 1e-5)
    b = rig._souder(points, 1e-5)
    assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])


# --------------------------------------------------------------------------- 7. ce qui se voit bouger (réparation du 28/11/2026)

def _paroi_deux_phases(chemin: Path, pixels: np.ndarray) -> Path:
    """Paroi verticale à défilement en deux phases (masque de saturation actif) sur l'image donnée."""
    from PIL import Image
    glb = _Glb()
    sommets, faces = _grille(4)
    sommets, faces = sommets[:, [0, 2, 1]], faces[:, [0, 2, 1]]
    uv = np.stack([sommets[:, 0], 1.0 - sommets[:, 1]], axis=1)
    tampon = io.BytesIO()
    Image.fromarray(pixels.astype(np.uint8), "RGB").save(tampon, format="PNG")
    glb.images.append({"bufferView": glb.octets(tampon.getvalue()), "mimeType": "image/png"})
    glb.textures.append({"source": 0})
    m = glb.materiau(name="paroi", pbrMetallicRoughness={"baseColorTexture": {"index": 0}},
                     extras={"aurora_flow": {"schema": matiere.SCHEMA_ECOULEMENT, "direction": [0.0, -1.0],
                                             "vitesse": 1.0, "defilement": "deux_phases"}})
    glb.noeud(mesh=glb.maillage(sommets, faces, materiau=m, uv=uv))
    return glb.ecrire(chemin)


def _bandes(couleur_a, couleur_b, n: int = 64) -> np.ndarray:
    """Bandes de 2 texels qui varient avec v (les rangées) : un motif le long d'un défilement vertical."""
    pixels = np.zeros((n, n, 3))
    pixels[...] = couleur_a
    pixels[(np.arange(n) // 2) % 2 == 0] = couleur_b
    return pixels


def test_deux_phases_sur_un_motif_sature_se_voit_defiler(tmp_path):
    r = _mesurer(_paroi_deux_phases(tmp_path / "sature.glb", _bandes((40, 90, 200), (220, 60, 30))))
    e = r["formes"]["ecoulements"][0]
    assert e["contraste_le_long_du_defilement"]["mesurable"] is True
    assert e["part_qui_defile"] == pytest.approx(1.0)
    assert r["synthese"]["matiere_animee"] is True


def test_deux_phases_sur_une_pierre_grise_ne_defile_pas(tmp_path):
    """Le masque de saturation du visualiseur fige la pierre (gris, saturation nulle) : aucun écoulement vu."""
    r = _mesurer(_paroi_deux_phases(tmp_path / "gris.glb", _bandes((90, 90, 90), (160, 160, 160))))
    assert r["formes"]["ecoulements"][0]["fige"] is True
    assert r["synthese"]["matiere_animee"] is False


@pytest.mark.parametrize("facteur,anime", [(0.5, False), (2.0, True)])
def test_seuil_de_vitesse_perceptible_au_cadrage_du_visualiseur(tmp_path, facteur, anime):
    """Le seuil est 1 arcmin/s à la distance où ModelView cadre la scène : sa moitié ne se voit pas, son double si."""
    diagonale = math.sqrt(2.0)                                   # paroi de 1 m × 1 m
    seuil = matiere.VITESSE_PERCEPTIBLE_RELATIVE * diagonale     # m/s, 1 m par unité de texture
    r = _mesurer(_paroi(tmp_path / "lent.glb", _flux((0.0, -1.0), facteur * seuil)))
    e = r["formes"]["ecoulements"][0]
    assert e["vitesse_perceptible_min_m_s"] == pytest.approx(seuil, rel=1e-4)
    assert e["vitesse_m_s"]["p50"] == pytest.approx(facteur * seuil, rel=1e-4)
    assert r["synthese"]["matiere_animee"] is anime


def test_retournements_d_un_vol_libre_et_d_un_va_et_vient():
    t = np.linspace(0.0, 1.0, 61)
    vol = np.stack([0.6 * t, 3.0 * t - 0.5 * G * t ** 2, np.zeros_like(t)], axis=1)   # une seule culmination
    va_et_vient = np.stack([np.zeros_like(t), 0.1 * np.sin(4 * math.pi * t), np.zeros_like(t)], axis=1)
    bruit = vol + np.random.default_rng(0).normal(0.0, 1e-5, vol.shape)               # sous la tolérance
    assert matiere._retournements(vol, 0.01) == 1
    assert matiere._retournements(va_et_vient, 0.01) >= 3
    assert matiere._retournements(bruit, 0.01) == 1


def test_gouttes_transparentes_ne_sont_pas_des_liquides(tmp_path):
    """Des gouttes d'un matériau qui transmet la lumière, émises à des instants décalés, forment une population : elles
    ne deviennent pas, une à une, des « liquides déplacés par leur nœud »."""
    glb = _Glb()
    sommets, faces = _pave(0.01, 0.01, 0.01)
    m = glb.maillage(sommets, faces, materiau=glb.materiau(name="eau", **TRANSMISSION))
    instants = np.linspace(0.0, 1.0, 31)
    canaux = []
    for k in range(6):
        angle = 2 * math.pi * k / 6
        v = np.array([0.6 * math.cos(angle), 3.0, 0.6 * math.sin(angle)])
        p = v[None, :] * instants[:, None] + 0.5 * GRAVITE_Y[None, :] * (instants ** 2)[:, None]
        canaux.append((glb.noeud(mesh=m), "translation", instants, p))
    glb.animation(canaux, nom="emission")
    r = _mesurer(glb.ecrire(tmp_path / "gouttes_eau.glb"))
    assert r["formes"]["liquides"] == []
    assert r["formes"]["particules"][0]["dynamique"]["part_des_vols_balistiques"] == pytest.approx(1.0)


GRAVITE_Y = np.array([0.0, -G, 0.0])


def test_niveau_qui_monte_est_un_liquide_deplace_en_bloc(tmp_path):
    glb = _Glb()
    sommets, faces = _pave(1.0, 0.1, 1.0, centre=(0.0, 0.05, 0.0))
    n = glb.noeud(mesh=glb.maillage(sommets, faces, materiau=glb.materiau(name="eau", **TRANSMISSION)))
    instants = np.linspace(0.0, 2.0, 61)
    y = 0.25 * instants
    glb.animation([(n, "translation", instants, np.stack([np.zeros_like(y), y, np.zeros_like(y)], axis=1))])
    liq = _mesurer(glb.ecrire(tmp_path / "niveau.glb"))["formes"]["liquides"][0]
    assert liq["pilotage"] == "noeud" and liq["mouvement_rigide"] is True
    clip = liq["clips"][0]
    assert clip["deplacement_relatif"]["max"] * liq["taille"] == pytest.approx(0.5, rel=1e-3)
    assert clip["volume"]["variation_absolue_max"] == pytest.approx(0.0, abs=1e-6)     # un bloc garde son volume
    assert clip["continuite"]["saut"] == pytest.approx(1.0, rel=1e-3)                  # montée régulière


# --------------------------------------------------------------------------- 8. second tour de réparation (28/11/2026)

def test_pas_de_reference_median_tant_qu_il_n_est_pas_nul():
    """V1 : le pas typique est le médian ; le moyen ne sert que lorsque le médian est nul (à la résolution près)."""
    assert matiere._pas_de_reference(np.array([1.0, 1.0, 1.0, 10.0])) == pytest.approx(1.0)
    assert matiere._pas_de_reference(np.array([0.0, 0.0, 0.0, 9.0])) == pytest.approx(2.25)
    assert matiere._pas_de_reference(np.array([1e-9, 1e-9, 1e-9, 1.0]), nul=1e-8) == pytest.approx(0.25, rel=1e-6)
    assert matiere._pas_de_reference(np.array([])) == 0.0


def test_liquide_en_escalier_saut_egal_au_rapport_des_pas(tmp_path):
    """V1, réponse connue : un cran de 0,5 toutes les trois images, 0,001 entre deux : saut = 0,5 / 0,001 = 500."""
    glb = _Glb()
    sommets, faces = _grille(8)
    onde = np.zeros_like(sommets)
    onde[:, 1] = 0.05 * np.sin(2 * math.pi * sommets[:, 0])
    n = glb.noeud(mesh=glb.maillage(sommets, faces, materiau=glb.materiau(name="nappe", **TRANSMISSION),
                                    cibles=[onde]))
    pas = [0.5 if k % 3 == 0 else 0.001 for k in range(60)]
    poids = np.cumsum([0.0] + pas)
    glb.animation([(n, "weights", np.linspace(0.0, 2.0, 61), poids / poids.max())])
    c = _mesurer(glb.ecrire(tmp_path / "escalier.glb"))["formes"]["liquides"][0]["clips"][0]
    assert c["continuite"]["saut"] == pytest.approx(500.0, rel=0.01)


def test_ecart_permis_par_les_cles_est_la_corde_d_une_parabole():
    """V2 : une parabole écrite en clés tous les Δ et interpolée linéairement s'écarte de sa parabole ajustée de
    moins de g·Δ²/8 ; une oscillation de quelques millimètres, sans aucun retournement plus grand qu'un corps d'un
    centimètre, en est loin."""
    delta = 0.1
    cles = np.arange(0.0, 1.0 + 1e-9, delta)
    t = np.linspace(0.0, 1.0, 41)                                     # quatre lectures par intervalle de clés

    def joue(f):
        valeurs = f(cles)
        return np.stack([np.interp(t, cles, valeurs[:, c]) for c in range(3)], axis=1)

    vol = joue(lambda s: np.stack([0.6 * s, 3.0 * s - 0.5 * G * s ** 2, np.zeros_like(s)], axis=1))
    coef, garde = matiere._ajuster_parabole(t, vol)
    ecart = float(np.sqrt((np.linalg.norm(vol - np.column_stack([np.ones_like(t), t, 0.5 * t ** 2]) @ coef,
                                          axis=1)[garde] ** 2).mean()))
    permis = matiere._ecart_permis_par_les_cles(coef, t, vol, cles, "LINEAR", 0.025)
    assert permis == pytest.approx(G * delta ** 2 / 8.0, rel=0.01)
    assert 0.0 < ecart <= permis
    cles = np.arange(0.0, 1.0 + 1e-9, 1.0 / 60.0)
    t = np.linspace(0.0, 1.0, 241)
    oscille = joue(lambda s: np.stack([np.zeros_like(s), 0.006 * np.sin(2 * math.pi * 5.0 * s), np.zeros_like(s)],
                                      axis=1))
    assert matiere._retournements(oscille, 0.02) == 0                 # le critère des retournements seul échoue
    coef, garde = matiere._ajuster_parabole(t, oscille)
    ecart = float(np.sqrt((np.linalg.norm(oscille - np.column_stack([np.ones_like(t), t, 0.5 * t ** 2]) @ coef,
                                          axis=1)[garde] ** 2).mean()))
    assert ecart > 100.0 * matiere._ecart_permis_par_les_cles(coef, t, oscille, cles, "LINEAR", 1.0 / 240.0)


@pytest.mark.parametrize("interpolation,pas_cles", [("LINEAR", 0.1), ("STEP", 1.0 / 30.0)])
def test_vol_libre_ecrit_en_cles_espacees_ou_en_paliers_reste_libre(tmp_path, interpolation, pas_cles):
    """V2 : l'écart permis suit les clés réelles : un jet écrit à 10 clés par seconde, ou en paliers, reste un vol
    libre sous la pesanteur, et la synthèse garde son écart à la gravité (presque nul)."""
    glb = _Glb()
    sommets, faces = _pave(0.01, 0.01, 0.01)
    m = glb.maillage(sommets, faces)
    instants = np.arange(0.0, 1.0 + 1e-9, pas_cles)
    canaux = []
    for k in range(6):
        angle = 2 * math.pi * k / 6
        v = np.array([0.6 * math.cos(angle), 3.0, 0.6 * math.sin(angle)])
        p = v[None, :] * instants[:, None] + 0.5 * GRAVITE_Y[None, :] * (instants ** 2)[:, None]
        canaux.append((glb.noeud(mesh=m), "translation", instants, p))
    glb.animation(canaux, nom="jet")
    for echantillonneur in glb.animations[-1]["samplers"]:
        echantillonneur["interpolation"] = interpolation
    r = _mesurer(glb.ecrire(tmp_path / ("jet_%s.glb" % interpolation)))
    dyn = r["formes"]["particules"][0]["dynamique"]
    assert dyn["part_des_vols_tenus_par_la_parabole"] == pytest.approx(1.0)
    assert dyn["part_des_vols_balistiques"] == pytest.approx(1.0)
    assert r["synthese"]["particules"]["ecart_a_la_gravite_max"] < 0.05


def test_petites_oscillations_ne_sont_pas_tenues_par_la_parabole(tmp_path):
    """V2, réponse connue : aucune des pièces qui vibrent (course 1,2 diamètre) n'est tenue par une parabole."""
    glb = _Glb()
    sommets, faces = _pave(0.01, 0.01, 0.01)
    m = glb.maillage(sommets, faces)
    t = np.linspace(0.0, 2.0, 121)
    canaux = [(glb.noeud(mesh=m), "translation", t,
               np.stack([np.full_like(t, 0.1 * k), 0.006 * np.sin(2 * math.pi * 5.0 * t + k), np.zeros_like(t)],
                        axis=1)) for k in range(4)]
    glb.animation(canaux, nom="vibration")
    dyn = _mesurer(glb.ecrire(tmp_path / "vibre.glb"))["formes"]["particules"][0]["dynamique"]
    assert dyn["part_des_vols_tenus_par_la_parabole"] == 0.0
    assert dyn["ecart_a_la_gravite_des_vols_balistiques"] is None


def test_transport_hors_quantification_valeur_exacte():
    """D3 : un niveau d'écart est une requantification (0) ; trois niveaux de 10 à 13 laissent (3 − 1)·(10 + 13)."""
    avant = np.array([10, 10, 0, 200])
    apres = np.array([11, 13, 0, 199])
    assert matiere._transport_hors_quantification(avant, apres) == pytest.approx(2 * 23 / 255.0 ** 2)
    assert matiere._transport_hors_quantification(avant, avant + 1) == 0.0


def _volume_images(chemin: Path, images: list[np.ndarray]) -> Path:
    glb = _Glb()
    sommets, faces = _pave(0.2, 0.1, 0.2, centre=(0.0, -0.05, 0.0))
    glb.noeud(mesh=glb.maillage(sommets, faces))
    nz, ny, nx = images[0].shape[:3]
    flux, decalages = bytearray(), [0]
    for q in images:
        flux.extend(zlib.compress(np.asarray(q, dtype=np.uint8).tobytes()))
        decalages.append(len(flux))
    glb.noeud(extras={"aurora_volume": {"schema": matiere.SCHEMA_VOLUME, "milieu": "fumee", "nature": "gaz",
                                         "dims": [nx, ny, nz], "boite": {"min": [-0.55, 0.0, -0.55],
                                                                         "max": [0.55, 2.0, 0.55]},
                                         "canaux": ["densite"], "fps": 12, "images": len(images),
                                         "decalages": decalages, "bufferView": glb.octets(bytes(flux)),
                                         "optique": {}}})
    return glb.ecrire(chemin)


def _champ_panache(nx=11, ny=20, nz=11) -> np.ndarray:
    xs = -0.55 + (np.arange(nx) + 0.5) * 1.1 / nx
    ys = (np.arange(ny) + 0.5) * 2.0 / ny
    zs = -0.55 + (np.arange(nz) + 0.5) * 1.1 / nz
    Z, Y, X = np.meshgrid(zs, ys, xs, indexing="ij")
    return np.exp(-((X ** 2 + Z ** 2) / (2 * (0.06 + 0.1 * Y) ** 2))) * (Y <= 0.9) * np.exp(-Y / 3.0)


def test_bruit_de_quantification_sur_toutes_les_cellules_n_est_pas_une_evolution(tmp_path):
    """D3 : un niveau d'octet de plus, une image sur deux, sur TOUTES les cellules occupées (plus de 1 % de la masse,
    au-dessus de la masse d'une cellule) : c'est un bruit de quantification, pas un gaz qui bouge."""
    base = np.round(np.sqrt(_champ_panache()) * 255).astype(np.int64)
    occupe = (base > 0) & (base < 255)
    images = [(base + (k % 2) * occupe).astype(np.uint8)[..., None] for k in range(12)]
    r = _mesurer(_volume_images(tmp_path / "bruit.glb", images))
    ev = r["formes"]["volumes"][0]["evolution"]
    assert ev["changement_max_par_image"] > ev["changement_perceptible_min"]      # l'ancien critère y voyait du gaz
    assert ev["transport_hors_quantification_max_depuis_la_premiere_image"] == 0.0
    assert r["formes"]["volumes"][0]["fige"] is True and r["synthese"]["matiere_animee"] is False


def test_derive_lente_sous_un_niveau_par_image_s_accumule(tmp_path):
    """D3 : une densité qui croît de 0,4 % par image ne change aucun octet de plus d'un niveau d'une image à la
    suivante, mais s'accumule depuis la première : c'est une évolution."""
    champ = 0.5 * _champ_panache()
    images = [np.round(np.sqrt(champ * 1.004 ** k) * 255).astype(np.uint8)[..., None] for k in range(12)]
    assert max(int(np.abs(b.astype(int) - a.astype(int)).max()) for a, b in zip(images[:-1], images[1:])) <= 1
    r = _mesurer(_volume_images(tmp_path / "derive.glb", images))
    v = r["formes"]["volumes"][0]
    assert v["evolution"]["transport_hors_quantification_max_par_image"] == 0.0
    assert v["evolution"]["transport_hors_quantification_max_depuis_la_premiere_image"] > \
        v["evolution"]["changement_perceptible_min"]
    assert v["fige"] is False


def test_synthese_dit_si_le_liquide_bouge_en_bloc_ou_se_deforme(tmp_path):
    """D6 : le verdict doit pouvoir séparer un niveau qui monte (ou un verre qui tourne) d'une surface qui ondule."""
    glb = _Glb()
    sommets, faces = _pave(1.0, 0.1, 1.0, centre=(0.0, 0.05, 0.0))
    n = glb.noeud(mesh=glb.maillage(sommets, faces, materiau=glb.materiau(name="eau", **TRANSMISSION)))
    instants = np.linspace(0.0, 2.0, 61)
    glb.animation([(n, "translation", instants,
                    np.stack([np.zeros_like(instants), 0.25 * instants, np.zeros_like(instants)], axis=1))])
    bloc = _mesurer(glb.ecrire(tmp_path / "bloc.glb"))["synthese"]["liquide"]
    assert (bloc["qui_bougent"], bloc["deplaces_en_bloc"], bloc["deformes"]) == (1, 1, 0)
    assert bloc["mouvement_rigide_seulement"] is True
    onde = _mesurer(_nappe(tmp_path / "onde.glb", 0.05))["synthese"]["liquide"]
    assert (onde["qui_bougent"], onde["deplaces_en_bloc"], onde["deformes"]) == (1, 0, 1)
    assert onde["mouvement_rigide_seulement"] is False


def _nappe_blend(chemin: Path, alpha_facteur: float, alpha_texture: np.ndarray | None = None) -> Path:
    """Nappe ondulante en alphaMode BLEND, sans aucune extension de transmission."""
    from PIL import Image
    glb = _Glb()
    sommets, faces = _grille(8)
    onde = np.zeros_like(sommets)
    onde[:, 1] = 0.05 * np.sin(2 * math.pi * sommets[:, 0])
    pbr = {"baseColorFactor": [0.2, 0.4, 0.8, alpha_facteur]}
    if alpha_texture is not None:
        pixels = np.zeros(alpha_texture.shape + (4,), dtype=np.uint8)
        pixels[..., :3] = 128
        pixels[..., 3] = alpha_texture
        tampon = io.BytesIO()
        Image.fromarray(pixels, "RGBA").save(tampon, format="PNG")
        glb.images.append({"bufferView": glb.octets(tampon.getvalue()), "mimeType": "image/png"})
        glb.textures.append({"source": 0})
        pbr["baseColorTexture"] = {"index": 0}
    m = glb.materiau(name="nappe", alphaMode="BLEND", pbrMetallicRoughness=pbr)
    n = glb.noeud(mesh=glb.maillage(sommets, faces, materiau=m, uv=sommets[:, [0, 2]], cibles=[onde]))
    instants = np.linspace(0.0, 2.0, 61)
    glb.animation([(n, "weights", instants, np.sin(math.pi * instants / 2.0) ** 2)])
    return glb.ecrire(chemin)


def test_eau_en_blend_translucide_est_un_liquide(tmp_path):
    """(b) : une eau écrite en BLEND à demi opaque, sans transmission, est une matière qui laisse passer la lumière."""
    r = _mesurer(_nappe_blend(tmp_path / "eau_blend.glb", 0.5))
    assert r["synthese"]["formes_animees"] == ["liquide"]
    assert r["formes"]["liquides"][0]["declaration"] == "materiau_translucide_blend"


@pytest.mark.parametrize("cas", ["opaque", "detourage_plein", "detourage_vide"])
def test_blend_opaque_ou_detoure_n_est_pas_un_liquide(tmp_path, cas):
    """(b) : BLEND d'opacité 1, ou détourage (alpha 0 ou 1 par texel : feuillage, mèches) n'est pas translucide."""
    if cas == "opaque":
        chemin = _nappe_blend(tmp_path / "opaque.glb", 1.0)
    else:
        alpha = np.full((8, 8), 255 if cas == "detourage_plein" else 0, dtype=np.uint8)
        alpha[:, :2] = 0 if cas == "detourage_plein" else 255                  # un quart de l'autre valeur
        chemin = _nappe_blend(tmp_path / ("%s.glb" % cas), 1.0, alpha)
    r = _mesurer(chemin)
    assert r["formes"]["liquides"] == []
    assert r["synthese"]["matiere_animee"] is False


def _population_clignotante(chemin: Path, libre: bool) -> Path:
    """Quatre corps d'un centimètre renouvelés chaque seconde (échelle 1e-4 à la clé du renouvellement, décalée d'un
    corps à l'autre) : en vol libre sous la pesanteur depuis une même bouche (une émission), ou en va-et-vient de
    20 cm (une mécanique qui clignote)."""
    glb = _Glb()
    sommets, faces = _pave(0.01, 0.01, 0.01)
    m = glb.maillage(sommets, faces)
    t = np.linspace(0.0, 2.0, 61)
    canaux = []
    for k in range(4):
        tau = (t + 0.25 * k) % 1.0
        if libre:
            angle = 2 * math.pi * k / 4
            v = np.array([0.6 * math.cos(angle), 3.0, 0.6 * math.sin(angle)])
            p = v[None, :] * tau[:, None] + 0.5 * GRAVITE_Y[None, :] * (tau ** 2)[:, None]
        else:
            p = np.stack([np.full_like(t, 0.1 * k), 0.1 * np.sin(2 * math.pi * 3.0 * t + k), np.zeros_like(t)], axis=1)
        renouvele = np.r_[True, np.diff(tau) < 0]
        echelle = np.where(renouvele, 1e-4, 1.0)
        n = glb.noeud(mesh=m)
        canaux += [(n, "translation", t, p), (n, "scale", t, np.repeat(echelle[:, None], 3, axis=1))]
    glb.animation(canaux, nom="population")
    return glb.ecrire(chemin)


def test_mecanique_qui_clignote_n_est_pas_une_emission(tmp_path):
    """(c) : des pièces qui disparaissent et reparaissent en allant et venant ne sont pas des particules émises."""
    r = _mesurer(_population_clignotante(tmp_path / "clignote.glb", libre=False))
    pop = r["formes"]["particules"][0]
    assert pop["part_renouvelee"] > 0                                   # elles sont bien renouvelées
    assert pop["part_des_naissances_en_vol_libre"] == 0.0
    assert r["synthese"]["formes_animees"] == ["corps_en_vol"] and r["synthese"]["matiere_animee"] is False


def test_emission_de_gouttes_renouvelees_reste_une_emission(tmp_path):
    """(c), témoin : les mêmes renouvellements, en vols libres depuis une bouche, sont une émission."""
    r = _mesurer(_population_clignotante(tmp_path / "emission.glb", libre=True))
    pop = r["formes"]["particules"][0]
    assert pop["part_des_naissances_en_vol_libre"] == pytest.approx(1.0)
    assert r["synthese"]["formes_animees"] == ["emission_de_particules"]


def test_chaque_constante_a_une_origine_datee():
    """(a) : aucune constante de l'instrument sans origine (définition, contrat ou étalonnage), datée."""
    import re
    constantes = [nom for nom, v in vars(matiere).items() if nom.isupper() and not isinstance(v, (str, dict))
                  and not (isinstance(v, tuple) and v and isinstance(v[0], type))]
    sans = [nom for nom in constantes if nom not in matiere.ORIGINES]
    assert not sans, sans
    for nom, origine in matiere.ORIGINES.items():
        assert origine.split(" ")[0] in ("définition", "contrat", "étalonnage"), (nom, origine)
        assert re.search(r"\b1[89]\d\d\b|\b20\d\d\b", origine), (nom, origine)
    for nom in ("TRI_RESIDU", "SAUT_VISIBLE", "MASSE_ANALYSE", "SOURCE_PART", "TRANCHES_PANACHE", "BOUT_RELATIF",
                "VOL_RELATIF", "AJUSTE_RELATIF", "VISIBLE_RELATIF"):
        assert "28/11/2026" in matiere.ORIGINES[nom], nom
    exportees = matiere._definitions()["constantes"]
    assert set(exportees) == set(matiere.ORIGINES)
    json.dumps(exportees)
