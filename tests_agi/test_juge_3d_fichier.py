"""Fichier livré : validité, contenu, mémoire et poids mort — mesurés sur des fichiers dont la réponse est connue.

Aucun fichier ne représente un sujet : des cubes, construits ici octet par octet (JSON + tampon), portent chacun
une propriété du fichier (un manquement à la spécification glTF 2.0, une image d'une taille donnée, des sommets
dédoublés, des instances). Chaque manquement doit produire son erreur, à son emplacement, et aucune autre. Les
mesures sans dimension doivent tenir quel que soit le découpage, l'unité et l'ordre des sommets.
"""
from __future__ import annotations

import base64
import copy
import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import fichier  # noqa: E402


# --------------------------------------------------------------------------- écriture d'un glTF

def _png(largeur: int, hauteur: int, couleur=(200, 120, 40)) -> bytes:
    from PIL import Image
    tampon = io.BytesIO()
    Image.new("RGB", (largeur, hauteur), couleur).save(tampon, "PNG")
    return tampon.getvalue()


class Glb:
    """Un document glTF et son tampon unique, écrits sans moteur."""

    def __init__(self) -> None:
        self.binaire = bytearray()
        self.gltf: dict = {"asset": {"version": "2.0", "generator": "test"}, "buffers": [{}],
                           "bufferViews": [], "accessors": []}

    def vue(self, octets: bytes, **extra) -> int:
        while len(self.binaire) % 4:
            self.binaire.append(0)
        self.gltf["bufferViews"].append({"buffer": 0, "byteOffset": len(self.binaire), "byteLength": len(octets),
                                         **extra})
        self.binaire.extend(octets)
        return len(self.gltf["bufferViews"]) - 1

    def accesseur(self, tableau, genre: str, composante: int, *, bornes: bool = False, **extra) -> int:
        dtype = fichier.TYPES_COMPOSANTE[composante]
        tableau = np.ascontiguousarray(np.asarray(tableau, dtype=dtype))
        k = fichier.COMPOSANTES[genre]
        lignes = tableau.reshape(-1, k)
        acc = {"bufferView": self.vue(tableau.tobytes()), "componentType": composante, "count": len(lignes),
               "type": genre, **extra}
        if bornes:
            acc["min"] = [float(v) for v in lignes.min(axis=0)]
            acc["max"] = [float(v) for v in lignes.max(axis=0)]
        self.gltf["accessors"].append(acc)
        return len(self.gltf["accessors"]) - 1

    def image(self, octets: bytes, mime: str = "image/png") -> int:
        self.gltf.setdefault("images", []).append({"bufferView": self.vue(octets), "mimeType": mime})
        return len(self.gltf["images"]) - 1

    def ecrire_valeurs(self, acc: int, rang: int, valeurs) -> None:
        """Réécrit l'élément `rang` d'un accesseur dans le tampon (pour fabriquer une donnée fautive)."""
        a = self.gltf["accessors"][acc]
        vue = self.gltf["bufferViews"][a["bufferView"]]
        dtype = np.dtype(fichier.TYPES_COMPOSANTE[a["componentType"]])
        octets = np.asarray(valeurs, dtype=dtype).tobytes()
        debut = vue["byteOffset"] + a.get("byteOffset", 0) + rang * len(octets)
        self.binaire[debut:debut + len(octets)] = octets

    def octets(self) -> bytes:
        while len(self.binaire) % 4:
            self.binaire.append(0)
        gltf = copy.deepcopy(self.gltf)
        if gltf.get("buffers"):
            gltf["buffers"][0]["byteLength"] = len(self.binaire)
        texte = json.dumps(gltf).encode("utf-8")
        texte += b" " * ((4 - len(texte) % 4) % 4)
        total = 12 + 8 + len(texte) + 8 + len(self.binaire)
        return (struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(texte), b"JSON") + texte
                + struct.pack("<I4s", len(self.binaire), b"BIN\x00") + bytes(self.binaire))

    def ecrire(self, chemin: Path) -> Path:
        chemin.write_bytes(self.octets())
        return chemin


def _cube(cote: float = 1.0, bas=(0.0, 0.0, 0.0)):
    """Cube de 24 sommets (4 par face, normale et coordonnées de texture propres à la face), 12 triangles."""
    sommets, normales, uv, faces = [], [], [], []
    for axe in range(3):
        for signe in (-1.0, 1.0):
            n = np.zeros(3)
            n[axe] = signe
            u = np.zeros(3)
            u[(axe + 1) % 3] = 1.0
            v = np.cross(n, u)
            centre = 0.5 + 0.5 * n
            base = len(sommets)
            for a, b in ((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)):
                sommets.append(centre + a * u + b * v)
                normales.append(n)
                uv.append((a + 0.5, b + 0.5))
            faces += [(base, base + 1, base + 2), (base, base + 2, base + 3)]
    return (np.asarray(sommets) * cote + np.asarray(bas), np.asarray(normales), np.asarray(uv),
            np.asarray(faces))


def _modele(cote: float = 1.0, bas=(0.0, 0.0, 0.0), image: bytes | None = None) -> tuple[Glb, dict]:
    """Cube texturé valide : un nœud, un maillage, un matériau, une texture, une image."""
    g = Glb()
    s, n, uv, f = _cube(cote, bas)
    ids = {"position": g.accesseur(s, "VEC3", 5126, bornes=True),
           "normale": g.accesseur(n, "VEC3", 5126),
           "uv": g.accesseur(uv, "VEC2", 5126),
           "indices": g.accesseur(f.reshape(-1), "SCALAR", 5123)}
    ids["image"] = g.image(image if image is not None else _png(4, 4))
    g.gltf.update({
        "samplers": [{"magFilter": 9729, "minFilter": 9987}],
        "textures": [{"source": ids["image"], "sampler": 0}],
        "materials": [{"name": "matiere", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "meshes": [{"name": "cube", "primitives": [{"attributes": {"POSITION": ids["position"],
                                                                   "NORMAL": ids["normale"],
                                                                   "TEXCOORD_0": ids["uv"]},
                                                    "indices": ids["indices"], "material": 0}]}],
        "nodes": [{"name": "objet", "mesh": 0}],
        "scenes": [{"nodes": [0]}], "scene": 0,
    })
    return g, ids


def _modele_skinne(temps=(0.0, 0.5, 1.0), ibm: int = 2) -> tuple[Glb, dict]:
    """Cube lié à deux articulations, animé en translation (nœud 2, aux `temps`) et en rotation (nœud 1)."""
    g = Glb()
    s, n, uv, f = _cube()
    joints = np.tile([0, 1, 0, 0], (len(s), 1))
    poids = np.tile([0.5, 0.5, 0.0, 0.0], (len(s), 1))
    ids = {"position": g.accesseur(s, "VEC3", 5126, bornes=True), "normale": g.accesseur(n, "VEC3", 5126),
           "joints": g.accesseur(joints, "VEC4", 5123), "poids": g.accesseur(poids, "VEC4", 5126),
           "indices": g.accesseur(f.reshape(-1), "SCALAR", 5123)}
    liaison = [np.eye(4), np.eye(4)]
    liaison[1][:3, 3] = [0.0, -1.0, 0.0]
    ids["ibm"] = g.accesseur(np.asarray([m.T.reshape(-1) for m in liaison[:ibm]]), "MAT4", 5126)
    t = np.asarray(temps, dtype=np.float64)
    ids["temps_0"] = g.accesseur(t, "SCALAR", 5126, bornes=True)
    ids["translation"] = g.accesseur(np.column_stack([np.zeros(len(t)), 1.0 + t, np.zeros(len(t))]), "VEC3", 5126)
    t = np.array([0.0, 0.5, 1.0])
    ids["temps_1"] = g.accesseur(t, "SCALAR", 5126, bornes=True)
    angle = t * np.pi / 4
    ids["rotation"] = g.accesseur(np.column_stack([np.zeros(len(t)), np.sin(angle / 2), np.zeros(len(t)),
                                                   np.cos(angle / 2)]), "VEC4", 5126)
    g.gltf.update({
        "meshes": [{"primitives": [{"attributes": {"POSITION": ids["position"], "NORMAL": ids["normale"],
                                                   "JOINTS_0": ids["joints"], "WEIGHTS_0": ids["poids"]},
                                    "indices": ids["indices"]}]}],
        "nodes": [{"name": "peau", "mesh": 0, "skin": 0}, {"name": "racine", "children": [2]},
                  {"name": "bout", "translation": [0.0, 1.0, 0.0]}],
        "skins": [{"joints": [1, 2], "inverseBindMatrices": ids["ibm"]}],
        "animations": [{"name": "geste", "samplers": [
            {"input": ids["temps_0"], "output": ids["translation"]},
            {"input": ids["temps_1"], "output": ids["rotation"]}],
            "channels": [{"sampler": 0, "target": {"node": 2, "path": "translation"}},
                         {"sampler": 1, "target": {"node": 1, "path": "rotation"}}]}],
        "scenes": [{"nodes": [0, 1]}], "scene": 0,
    })
    return g, ids


def _seules_erreurs(rapport: dict) -> list[tuple[str, str]]:
    return [(e["famille"], e["emplacement"]) for e in rapport["validite"]["erreurs"]]


# --------------------------------------------------------------------------- fichier valide

def test_glb_minimal_valide_aucune_erreur_et_comptes_exacts(tmp_path):
    g, _ = _modele()
    r = fichier.mesurer(g.ecrire(tmp_path / "cube.glb"))
    assert r["mesurable"] is True
    assert r["validite"]["nombre_erreurs"] == 0, r["validite"]["erreurs"]
    assert set(r["validite"]["erreurs_par_famille"]) == set(fichier.FAMILLES)
    c = r["contenu"]
    assert (c["scenes"], c["noeuds"], c["maillages"], c["primitives"], c["materiaux"], c["textures"],
            c["images"]) == (1, 1, 1, 1, 1, 1, 1)
    assert (c["appels_de_dessin"], c["sommets_dessines"], c["triangles_dessines"]) == (1, 24, 12)
    assert c["aire_dessinee"] == pytest.approx(6.0)
    assert c["attributs"]["normales"] and not c["attributs"]["tangentes"]
    assert c["attributs"]["jeux_coordonnees_texture"] == 1 and c["attributs"]["jeux_couleurs_sommets"] == 0
    assert c["attributs"]["detail"]["NORMAL"]["part_aire_dessinee"] == 1.0
    assert c["liste_images"][0]["largeur"] == 4 and c["liste_images"][0]["format"] == "png"
    k = r["conteneur"]
    assert k["format"] == "glb" and k["version_gltf"] == "2.0" and k["generateur"] == "test"
    assert k["taille_octets"] == (tmp_path / "cube.glb").stat().st_size
    assert k["decoupage"]["json"] + k["decoupage"]["binaire"] + 12 + 16 == k["taille_octets"]
    # Le cube porte une normale et des coordonnées par face : aucun sommet n'est inutile sans perte, mais
    # une soudure par position seule en réunirait 16 sur 24.
    s = r["poids_mort"]["sommets"]
    assert s["sommets_identiques_inutiles"] == 0
    assert s["sommets_meme_position_inutiles"] == 16
    assert r["poids_mort"]["triangles"]["triangles_degeneres"] == 0
    assert r["poids_mort"]["octets_de_tampon_morts"] == 0
    assert r["noms"]["nodes"]["part_nommes"] == 1.0 and r["noms"]["materials"]["part_nommes"] == 1.0
    json.dumps(r)


def test_glb_skinne_anime_valide(tmp_path):
    g, _ = _modele_skinne()
    # Le bout est rangé un mètre plus haut que sa liaison : la peau affichée en est déplacée.
    g.gltf["nodes"][2]["translation"] = [0.0, 2.0, 0.0]
    r = fichier.mesurer(g.ecrire(tmp_path / "skin.glb"))
    assert r["validite"]["nombre_erreurs"] == 0, r["validite"]["erreurs"]
    peaux = r["contenu"]["peaux"]
    assert peaux["nombre"] == 1 and peaux["articulations_par_peau"] == [2]
    assert peaux["influences"]["maximum"] == 2 and peaux["influences"]["part_aire_par_nombre"]["2"] == 1.0
    anim = r["contenu"]["animations"]
    assert anim["nombre"] == 1
    assert anim["detail"][0]["duree_s"] == pytest.approx(1.0)
    assert anim["detail"][0]["canaux"] == 2 and anim["detail"][0]["cles"] == 6
    assert r["memoire"]["octets_peaux"] == 2 * 64
    assert r["memoire"]["octets_animation"] == 2 * 3 * 4 + 3 * 12 + 3 * 16
    # Posé par mélange linéaire : chaque sommet à mi-chemin entre la racine et le bout (y + 0,5).
    assert r["repere"]["plus_bas"] == pytest.approx(0.5)


# --------------------------------------------------------------------------- un manquement, une erreur

def _decaler_uv_hors_vue(g, ids):
    g.gltf["accessors"][ids["uv"]]["byteOffset"] = 8


def _vue_hors_tampon(g, ids):
    vue = g.gltf["accessors"][ids["uv"]]["bufferView"]
    g.gltf["bufferViews"][vue]["byteOffset"] = -(-len(g.binaire) // 4) * 4 + 64


def _desaligner(g, ids):
    # La vue recule de deux octets et l'accesseur avance d'autant : les données restent valides, seul le
    # décalage de l'accesseur n'est plus multiple de 4.
    vue = g.gltf["bufferViews"][g.gltf["accessors"][ids["uv"]]["bufferView"]]
    vue["byteOffset"] -= 2
    vue["byteLength"] += 2
    g.gltf["accessors"][ids["uv"]]["byteOffset"] = 2


def _indices_signes(g, ids):
    g.gltf["accessors"][ids["indices"]]["componentType"] = 5122


def _sans_bornes(g, ids):
    del g.gltf["accessors"][ids["position"]]["min"]
    del g.gltf["accessors"][ids["position"]]["max"]


def _bornes_fausses(g, ids):
    g.gltf["accessors"][ids["position"]]["max"][1] += 0.5


def _indice_hors(g, ids):
    g.ecrire_valeurs(ids["indices"], 5, [24])


def _normales_courtes(g, ids):
    g.gltf["accessors"][ids["normale"]]["count"] = 23


def _matrice_et_trs(g, ids):
    g.gltf["nodes"][0]["translation"] = [0.0, 0.0, 0.0]
    g.gltf["nodes"][0]["matrix"] = np.eye(4).reshape(-1).tolist()


def _cycle(g, ids):
    g.gltf["nodes"][0]["children"] = [1]
    g.gltf["nodes"].append({"name": "boucle", "children": [0]})


def _sans_scene(g, ids):
    del g.gltf["scenes"]
    del g.gltf["scene"]


def _texture_absente(g, ids):
    g.gltf["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"]["index"] = 5


def _image_absente(g, ids):
    g.gltf["textures"][0]["source"] = 3


def _type_image_faux(g, ids):
    g.gltf["images"][0]["mimeType"] = "image/jpeg"


def _uv_non_fini(g, ids):
    g.ecrire_valeurs(ids["uv"], 7, [np.nan, 0.5])


MANQUEMENTS = [
    (_decaler_uv_hors_vue, "debordement", "/accessors/{uv}"),
    (_vue_hors_tampon, "debordement", "/bufferViews/{vue_uv}"),
    (_desaligner, "alignement", "/accessors/{uv}/byteOffset"),
    (_indices_signes, "type_composante", "/meshes/0/primitives/0/indices"),
    (_sans_bornes, "min_max", "/accessors/{position}"),
    (_bornes_fausses, "min_max", "/accessors/{position}/max"),
    (_indice_hors, "indices_hors_sommets", "/meshes/0/primitives/0/indices"),
    (_normales_courtes, "longueurs_attributs", "/meshes/0/primitives/0/attributes/NORMAL"),
    (_matrice_et_trs, "noeud_matrice_et_trs", "/nodes/0"),
    (_cycle, "cycle_noeuds", "/nodes/1/children"),
    (_sans_scene, "scene_absente", "/scenes"),
    (_texture_absente, "reference_inexistante", "/materials/0/pbrMetallicRoughness/baseColorTexture/index"),
    (_image_absente, "reference_inexistante", "/textures/0/source"),
    (_type_image_faux, "type_image", "/images/0/mimeType"),
    (_uv_non_fini, "non_fini", "/accessors/{uv}"),
]


@pytest.mark.parametrize("abimer, famille, emplacement", MANQUEMENTS, ids=[m[0].__name__ for m in MANQUEMENTS])
def test_un_manquement_une_erreur_a_son_emplacement(tmp_path, abimer, famille, emplacement):
    g, ids = _modele()
    ids["vue_uv"] = g.gltf["accessors"][ids["uv"]]["bufferView"]
    abimer(g, ids)
    r = fichier.mesurer(g.ecrire(tmp_path / "abime.glb"))
    assert r["mesurable"] is True
    assert _seules_erreurs(r) == [(famille, emplacement.format(**ids))]
    assert r["validite"]["erreurs_par_famille"][famille] == 1
    assert r["validite"]["nombre_erreurs"] == 1
    json.dumps(r)


MANQUEMENTS_PEAU = [
    ("matrices_de_liaison", {"ibm": 1}, None, "peau_matrices_liaison", "/skins/0/inverseBindMatrices"),
    ("articulation_hors_peau", {}, lambda g, ids: g.ecrire_valeurs(ids["joints"], 3, [0, 2, 0, 0]),
     "peau_articulation_hors", "/meshes/0/primitives/0/attributes/JOINTS_0"),
    ("poids_hors_de_un", {}, lambda g, ids: g.ecrire_valeurs(ids["poids"], 5, [0.5, 0.4, 0.0, 0.0]),
     "peau_poids_somme", "/meshes/0/primitives/0/attributes/WEIGHTS_0"),
    ("temps_non_croissants", {"temps": (0.0, 0.5, 0.5, 1.0)}, None, "animation_temps",
     "/animations/0/samplers/0/input"),
    ("quaternion_non_unitaire", {}, lambda g, ids: g.ecrire_valeurs(ids["rotation"], 1, [0.0, 0.0, 0.0, 0.9]),
     "quaternion_non_unitaire", "/animations/0/samplers/1/output"),
]


@pytest.mark.parametrize("nom, options, abimer, famille, emplacement", MANQUEMENTS_PEAU,
                         ids=[m[0] for m in MANQUEMENTS_PEAU])
def test_manquements_de_peau_et_d_animation(tmp_path, nom, options, abimer, famille, emplacement):
    g, ids = _modele_skinne(**options)
    if abimer:
        abimer(g, ids)
    r = fichier.mesurer(g.ecrire(tmp_path / ("%s.glb" % nom)))
    assert _seules_erreurs(r) == [(famille, emplacement)]
    assert r["validite"]["nombre_erreurs"] == 1


def test_temps_non_croissants_seul_l_echantillonneur_fautif(tmp_path):
    """Deux échantillonneurs, un seul fautif : l'erreur ne déborde pas sur l'autre."""
    g, ids = _modele_skinne()
    g.ecrire_valeurs(ids["temps_1"], 2, [0.25])
    g.gltf["accessors"][ids["temps_1"]]["max"] = [0.5]
    r = fichier.mesurer(g.ecrire(tmp_path / "temps.glb"))
    assert _seules_erreurs(r) == [("animation_temps", "/animations/0/samplers/1/input")]


# --------------------------------------------------------------------------- mémoire et poids mort

def test_image_1024_par_512_memoire_decodee_exacte(tmp_path):
    g, _ = _modele(image=_png(1024, 512))
    r = fichier.mesurer(g.ecrire(tmp_path / "image.glb"))
    niveaux, l, h = [], 1024, 512
    while True:
        niveaux.append(l * h)
        if (l, h) == (1, 1):
            break
        l, h = max(1, l // 2), max(1, h // 2)
    assert len(niveaux) == 11
    m = r["memoire"]
    assert m["memoire_graphique_textures"] == 4 * sum(niveaux)
    assert m["memoire_graphique_textures_sans_mipmaps"] == 1024 * 512 * 4
    assert m["memoire_graphique_textures"] == pytest.approx(1024 * 512 * 4 * 4 / 3, rel=1e-3)
    assert m["nombre_textures_non_puissance_de_deux"] == 0
    assert r["contenu"]["liste_images"][0]["largeur"] == 1024 and r["contenu"]["liste_images"][0]["hauteur"] == 512


def test_image_hors_puissance_de_deux_listee(tmp_path):
    g, _ = _modele(image=_png(100, 64))
    r = fichier.mesurer(g.ecrire(tmp_path / "npot.glb"))
    assert r["memoire"]["textures_non_puissance_de_deux"] == [{"image": 0, "largeur": 100, "hauteur": 64}]


def test_deux_images_identiques_doublon_et_octets_exacts(tmp_path):
    png = _png(16, 16)
    g, _ = _modele(image=png)
    g.image(png)
    g.gltf["textures"].append({"source": 1, "sampler": 0})
    g.gltf["materials"][0]["emissiveTexture"] = {"index": 1}
    r = fichier.mesurer(g.ecrire(tmp_path / "doublon.glb"))
    assert r["validite"]["nombre_erreurs"] == 0, r["validite"]["erreurs"]
    d = r["poids_mort"]["images_en_double"]
    assert d["groupes"] == [[0, 1]] and d["copies_en_trop"] == 1 and d["octets_en_trop"] == len(png)
    assert r["memoire"]["octets_images_compressees"] == 2 * len(png)


def _cube_8_sommets_dedouble(permutation=None) -> Glb:
    """Cube de 8 sommets (position seule) dont chaque sommet existe en deux copies indexées toutes les deux."""
    coins = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], dtype=np.float64)
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    faces = np.array([t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))])
    sommets = np.concatenate([coins, coins])
    faces = np.concatenate([faces, faces + 8])
    if permutation is not None:
        sommets = sommets[permutation]
        inverse = np.argsort(permutation)
        faces = inverse[faces]
    g = Glb()
    p = g.accesseur(sommets, "VEC3", 5126, bornes=True)
    i = g.accesseur(faces.reshape(-1), "SCALAR", 5125)
    g.gltf.update({"meshes": [{"primitives": [{"attributes": {"POSITION": p}, "indices": i}]}],
                   "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0})
    return g


def test_sommets_tous_dedoubles_part_exacte_et_invariante_a_l_ordre(tmp_path):
    r = fichier.mesurer(_cube_8_sommets_dedouble().ecrire(tmp_path / "double.glb"))
    s = r["poids_mort"]["sommets"]
    assert s["part_sommets_identiques_inutiles"] == 0.5
    assert s["part_sommets_meme_position_inutiles"] == 0.5
    assert s["sommets_non_indexes"] == 0
    melange = np.random.default_rng(3).permutation(16)
    r2 = fichier.mesurer(_cube_8_sommets_dedouble(melange).ecrire(tmp_path / "melange.glb"))
    assert r2["poids_mort"]["sommets"]["part_sommets_identiques_inutiles"] == 0.5
    assert r2["validite"]["nombre_erreurs"] == 0


def test_objets_inutilises_en_octets(tmp_path):
    g, _ = _modele()
    g.accesseur(np.zeros((10, 3)), "VEC3", 5126)
    g.gltf["materials"].append({"name": "orphelin"})
    r = fichier.mesurer(g.ecrire(tmp_path / "orphelins.glb"))
    i = r["poids_mort"]["inutilises"]
    assert (i["accesseurs"], i["octets_accesseurs"], i["vues"], i["octets_vues"], i["materiaux"]) == (1, 120, 1, 120, 1)
    assert r["poids_mort"]["octets_de_tampon_morts"] == 120
    assert r["validite"]["nombre_erreurs"] == 0


# --------------------------------------------------------------------------- repère, instances, parts d'aire

def test_modele_pose_a_0_3_au_dessus_du_sol(tmp_path):
    g, _ = _modele(bas=(0.0, 0.3, -0.5))
    r = fichier.mesurer(g.ecrire(tmp_path / "pose.glb"))["repere"]
    assert r["unite"] == "mètre"
    assert r["plus_bas"] == pytest.approx(0.3)
    assert r["ecart_au_sol_sur_hauteur"] == pytest.approx(0.3)
    assert r["etendue"] == pytest.approx([1.0, 1.0, 1.0])
    # Centre de l'emprise en (0,5 ; 0) : décalage de l'origine 0,5 rapporté à la diagonale horizontale √2.
    assert r["decalage_origine_sur_emprise"] == pytest.approx(0.5 / np.sqrt(2), abs=1e-6)
    # Le même modèle à l'échelle 2 par son nœud : les mesures sans dimension ne bougent pas.
    g.gltf["nodes"][0]["scale"] = [2.0, 2.0, 2.0]
    r2 = fichier.mesurer(g.ecrire(tmp_path / "pose2.glb"))["repere"]
    assert r2["plus_bas"] == pytest.approx(0.6)
    assert r2["ecart_au_sol_sur_hauteur"] == pytest.approx(0.3)
    assert r2["decalage_origine_sur_emprise"] == pytest.approx(r["decalage_origine_sur_emprise"], abs=1e-6)


def test_objet_instancie_trois_fois_triangles_triples(tmp_path):
    g, _ = _modele()
    base = fichier.mesurer(g.ecrire(tmp_path / "un.glb"))["contenu"]
    g.gltf["nodes"] = [{"mesh": 0, "translation": [2.0 * k, 0.0, 0.0]} for k in range(3)]
    g.gltf["scenes"] = [{"nodes": [0, 1, 2]}]
    r = fichier.mesurer(g.ecrire(tmp_path / "trois.glb"))
    c = r["contenu"]
    assert c["triangles_dessines"] == 3 * base["triangles_dessines"] == 36
    assert c["sommets_dessines"] == 72 and c["appels_de_dessin"] == 3
    assert c["instances_par_maillage"] == {"0": 3}
    assert c["aire_dessinee"] == pytest.approx(18.0)
    assert r["repere"]["etendue"] == pytest.approx([5.0, 1.0, 1.0])
    # Les triangles uniques du fichier ne changent pas : le poids mort se compte une fois.
    assert r["poids_mort"]["triangles"]["triangles_comptes"] == 12


def test_instancage_gpu_trois_instances(tmp_path):
    g, _ = _modele()
    t = g.accesseur(np.array([[0, 0, 0], [3, 0, 0], [0, 0, 3]], dtype=np.float64), "VEC3", 5126)
    g.gltf["extensionsUsed"] = ["EXT_mesh_gpu_instancing"]
    g.gltf["nodes"][0]["extensions"] = {"EXT_mesh_gpu_instancing": {"attributes": {"TRANSLATION": t}}}
    r = fichier.mesurer(g.ecrire(tmp_path / "gpu.glb"))
    assert r["contenu"]["triangles_dessines"] == 36 and r["contenu"]["appels_de_dessin"] == 1 * 3
    assert r["repere"]["etendue"] == pytest.approx([4.0, 1.0, 4.0])
    assert r["poids_mort"]["inutilises"]["accesseurs"] == 0


def _subdiviser(sommets, faces):
    """Chaque triangle coupé en quatre par les milieux de ses arêtes (sommets des milieux non partagés)."""
    t = sommets[faces]
    m01, m12, m20 = (t[:, 0] + t[:, 1]) / 2, (t[:, 1] + t[:, 2]) / 2, (t[:, 2] + t[:, 0]) / 2
    nouveaux = np.concatenate([t[:, 0], t[:, 1], t[:, 2], m01, m12, m20])
    n = len(faces)
    a, b, c, d, e, f = (np.arange(n) + k * n for k in range(6))
    return nouveaux, np.concatenate([np.column_stack(x) for x in ((a, d, f), (d, b, e), (f, e, c), (d, e, f))])


def test_part_d_aire_des_attributs_invariante_au_raffinement(tmp_path):
    """Deux primitives, l'une avec normales (aire 6), l'autre sans (aire 24) : part 0,2, raffinée ou non."""
    def construire(raffiner: bool) -> Glb:
        g = Glb()
        prims = []
        for cote, bas, normales in ((1.0, (0, 0, 0), True), (2.0, (3, 0, 0), False)):
            s, n, _, f = _cube(cote, bas)
            if raffiner and normales:
                s, f = _subdiviser(s, f)
                n = np.repeat(np.eye(3)[[0]], len(s), axis=0)
            attributs = {"POSITION": g.accesseur(s, "VEC3", 5126, bornes=True)}
            if normales:
                attributs["NORMAL"] = g.accesseur(n, "VEC3", 5126)
            prims.append({"attributes": attributs, "indices": g.accesseur(f.reshape(-1), "SCALAR", 5125)})
        g.gltf.update({"meshes": [{"primitives": prims}], "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}],
                       "scene": 0})
        return g

    brut = fichier.mesurer(construire(False).ecrire(tmp_path / "brut.glb"))
    fin = fichier.mesurer(construire(True).ecrire(tmp_path / "fin.glb"))
    assert brut["contenu"]["attributs"]["detail"]["NORMAL"]["part_aire_dessinee"] == pytest.approx(0.2)
    assert fin["contenu"]["attributs"]["detail"]["NORMAL"]["part_aire_dessinee"] == pytest.approx(0.2)
    assert fin["contenu"]["triangles_dessines"] == 4 * 12 + 12
    assert fin["validite"]["nombre_erreurs"] == 0, fin["validite"]["erreurs"]


def test_meme_objet_a_deux_densites_repere(tmp_path):
    g = Glb()
    s, _, _, f = _cube()
    fin_s, fin_f = _subdiviser(s, f)
    maillages = []
    for sommets, faces in ((s, f), (fin_s, fin_f)):
        p = g.accesseur(sommets, "VEC3", 5126, bornes=True)
        maillages.append({"primitives": [{"attributes": {"POSITION": p},
                                          "indices": g.accesseur(faces.reshape(-1), "SCALAR", 5125)}]})
    g.gltf.update({"meshes": maillages, "nodes": [{"mesh": 0}, {"mesh": 1, "translation": [5, 0, 0]}],
                   "scenes": [{"nodes": [0, 1]}], "scene": 0})
    r = fichier.mesurer(g.ecrire(tmp_path / "lod.glb"))["niveaux_de_detail"]
    assert r["extension_presente"] is False
    assert r["meme_etendue_densites_differentes"] == [[0, 1]]
    assert sorted(m["triangles"] for m in r["maillages"]) == [12, 48]


# --------------------------------------------------------------------------- extensions et formats

def test_extension_de_compression_decrite(tmp_path):
    g, _ = _modele()
    g.gltf["extensionsUsed"] = ["KHR_draco_mesh_compression", "KHR_texture_transform"]
    g.gltf["extensionsRequired"] = ["KHR_draco_mesh_compression"]
    r = fichier.mesurer(g.ecrire(tmp_path / "draco.glb"))
    k = r["conteneur"]
    assert k["decodeur_geometrie_exige"] is True and k["decodeur_texture_exige"] is False
    par_nom = {e["nom"]: e for e in k["extensions"]}
    assert par_nom["KHR_draco_mesh_compression"]["requise"] and par_nom["KHR_draco_mesh_compression"]["decodeur_geometrie"]
    assert par_nom["KHR_texture_transform"]["decodeur_geometrie"] is False
    assert any("compressée" in limite for limite in r["limites"])


def test_extension_requise_non_declaree(tmp_path):
    g, _ = _modele()
    g.gltf["extensionsRequired"] = ["KHR_texture_basisu"]
    r = fichier.mesurer(g.ecrire(tmp_path / "requise.glb"))
    assert _seules_erreurs(r) == [("json", "/extensionsRequired")]


def test_gltf_texte_avec_tampon_embarque(tmp_path):
    g, _ = _modele()
    while len(g.binaire) % 4:
        g.binaire.append(0)
    gltf = copy.deepcopy(g.gltf)
    gltf["buffers"] = [{"byteLength": len(g.binaire),
                        "uri": "data:application/octet-stream;base64," + base64.b64encode(bytes(g.binaire)).decode()}]
    chemin = tmp_path / "cube.gltf"
    chemin.write_text(json.dumps(gltf))
    r = fichier.mesurer(chemin)
    assert r["conteneur"]["format"] == "gltf"
    assert r["validite"]["nombre_erreurs"] == 0, r["validite"]["erreurs"]
    assert r["contenu"]["triangles_dessines"] == 12
    assert r["conteneur"]["decoupage"]["base64"] == len(base64.b64encode(bytes(g.binaire)))


def test_gltf_texte_tampon_externe_absent(tmp_path):
    g, _ = _modele()
    gltf = copy.deepcopy(g.gltf)
    gltf["buffers"] = [{"byteLength": len(g.binaire), "uri": "absent.bin"}]
    chemin = tmp_path / "externe.gltf"
    chemin.write_text(json.dumps(gltf))
    r = fichier.mesurer(chemin)
    assert r["mesurable"] is True
    assert ("reference_inexistante", "/buffers/0/uri") in _seules_erreurs(r)
    assert r["conteneur"]["fichiers_externes"] == [{"uri": "absent.bin", "present": False}]


def _stl_binaire(triangles: np.ndarray) -> bytes:
    sortie = bytearray(b"\0" * 80 + struct.pack("<I", len(triangles)))
    for t in triangles:
        sortie += struct.pack("<3f", 0, 0, 0) + np.asarray(t, "<f4").tobytes() + b"\0\0"
    return bytes(sortie)


def _stl_texte(triangles: np.ndarray) -> bytes:
    lignes = ["solid cube"]
    for t in triangles:
        lignes += ["facet normal 0 0 0", " outer loop"] + [" vertex %r %r %r" % tuple(map(float, v)) for v in t] \
            + [" endloop", "endfacet"]
    return ("\n".join(lignes + ["endsolid cube"]) + "\n").encode()


@pytest.mark.parametrize("ecrire", [_stl_binaire, _stl_texte], ids=["binaire", "texte"])
def test_stl(tmp_path, ecrire):
    s, _, _, f = _cube(bas=(0.0, 0.25, 0.0))
    chemin = tmp_path / "cube.stl"
    chemin.write_bytes(ecrire(s[f]))
    r = fichier.mesurer(chemin)
    assert r["mesurable"] is True
    assert r["conteneur"]["format"] == ("stl_binaire" if ecrire is _stl_binaire else "stl_texte")
    assert r["validite"]["nombre_erreurs"] == 0
    assert (r["contenu"]["triangles_dessines"], r["contenu"]["sommets_dessines"]) == (12, 36)
    assert r["contenu"]["aire_dessinee"] == pytest.approx(6.0)
    assert r["poids_mort"]["sommets"]["sommets_meme_position_inutiles"] == 36 - 8
    assert r["repere"]["plus_bas"] == pytest.approx(0.25) and "non déclarée" in r["repere"]["unite"]
    json.dumps(r)


# --------------------------------------------------------------------------- fichiers illisibles

def test_fichier_absent_vide_tronque_ou_corrompu(tmp_path):
    assert fichier.mesurer(tmp_path / "absent.glb") == {"schema": fichier.SCHEMA, "fichier": str(tmp_path / "absent.glb"),
                                                        "limites": [], "mesurable": False, "motif": "fichier introuvable"}
    (tmp_path / "vide.glb").write_bytes(b"")
    assert fichier.mesurer(tmp_path / "vide.glb")["mesurable"] is False
    g, _ = _modele()
    octets = g.octets()
    for nom, contenu in (("tronque.glb", octets[:-100]), ("entete.glb", octets[:10]),
                         ("json.glb", octets[:20] + b"{" * (len(octets) - 20)),
                         ("faux.glb", b"glTX" + octets[4:]), ("faux.gltf", b"{pas du json"),
                         ("tableau.gltf", b"[1, 2]"), ("tronque.stl", _stl_binaire(np.zeros((4, 3, 3)))[:-7]),
                         ("texte.stl", b"solid x\nfacet normal 0 0 0\n"), ("modele.obj", b"v 0 0 0\n")):
        (tmp_path / nom).write_bytes(contenu)
        r = fichier.mesurer(tmp_path / nom)
        assert r["mesurable"] is False, nom
        assert r["motif"], nom
        json.dumps(r)


def test_valeurs_non_finies_dans_le_json_et_les_positions(tmp_path):
    g, ids = _modele()
    g.ecrire_valeurs(ids["position"], 0, [np.inf, 0.0, 0.0])
    r = fichier.mesurer(g.ecrire(tmp_path / "infini.glb"))
    assert r["mesurable"] is True
    assert ("non_fini", "/accessors/%d" % ids["position"]) in _seules_erreurs(r)
    assert r["repere"]["mesurable"] is True
    assert any("non finis" in limite for limite in r["limites"])
    # json.dumps écrit NaN tel quel : un JSON hors norme que certains écrivains produisent.
    g2, _ = _modele()
    g2.gltf["nodes"][0]["scale"] = [float("nan"), 1.0, 1.0]
    r2 = fichier.mesurer(g2.ecrire(tmp_path / "nan.glb"))
    assert r2["mesurable"] is True
    assert _seules_erreurs(r2) == [("non_fini", "/nodes/0/scale")]


def test_ligne_de_commande(tmp_path, capsys):
    g, _ = _modele()
    chemin = g.ecrire(tmp_path / "cli.glb")
    assert fichier.main([str(chemin)]) == 0
    assert json.loads(capsys.readouterr().out)["schema"] == fichier.SCHEMA
    assert fichier.main([]) == 2


def _feuilles(objet, chemin=()):
    if isinstance(objet, dict):
        for cle, valeur in objet.items():
            yield from _feuilles(valeur, chemin + (cle,))
    elif isinstance(objet, list) and objet and not all(isinstance(v, (int, float)) for v in objet):
        for k, valeur in enumerate(objet):
            yield from _feuilles(valeur, chemin + (k,))
    else:
        yield chemin


@pytest.mark.parametrize("modele", [_modele, _modele_skinne], ids=["texture", "peau"])
def test_json_abime_partout_jamais_d_exception(tmp_path, modele):
    """Chaque valeur du JSON remplacée tour à tour par une valeur d'un autre type : un rapport, jamais une exception."""
    g, _ = modele()
    chemins = list(_feuilles(g.gltf))
    assert len(chemins) > 30
    for rang, chemin in enumerate(chemins):
        for remplacement in ("x", -1, 10 ** 12, None, [], {}, 0.5, [float("inf")] * 3):
            abime = copy.deepcopy(g)
            cible = abime.gltf
            for cle in chemin[:-1]:
                cible = cible[cle]
            cible[chemin[-1]] = remplacement
            r = fichier.mesurer(abime.ecrire(tmp_path / ("%d.glb" % rang)))
            assert isinstance(r["mesurable"], bool), (chemin, remplacement)
            if r["mesurable"]:
                assert r["validite"]["nombre_erreurs"] >= 0
            json.dumps(r)


def test_tampon_abime_ou_tronque_jamais_d_exception(tmp_path):
    g, _ = _modele_skinne()
    octets = g.octets()
    hasard = np.random.default_rng(11)
    for essai in range(60):
        abime = bytearray(octets)
        if essai % 2:
            abime = abime[:int(hasard.integers(0, len(octets)))]
        else:
            debut = len(octets) - len(g.binaire)
            for _ in range(8):
                abime[int(hasard.integers(debut, len(octets)))] = int(hasard.integers(0, 256))
        (tmp_path / "abime.glb").write_bytes(bytes(abime))
        r = fichier.mesurer(tmp_path / "abime.glb")
        assert isinstance(r["mesurable"], bool)
        json.dumps(r)


# --------------------------------------------------------------------------- géométrie compressée

def _cube_draco(requise: bool = True) -> Glb:
    """Accesseurs sans vue (comptes, types, bornes) ; sommets et indices dans le flux Draco, opaque ici."""
    g = Glb()
    s, _, _, f = _cube()
    flux = g.vue(b"DRACO" + bytes(100))
    g.gltf["accessors"] = [
        {"componentType": 5126, "count": len(s), "type": "VEC3",
         "min": [float(v) for v in s.min(0)], "max": [float(v) for v in s.max(0)]},
        {"componentType": 5123, "count": f.size, "type": "SCALAR"}]
    g.gltf.update({
        "extensionsUsed": ["KHR_draco_mesh_compression"],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "extensions": {
            "KHR_draco_mesh_compression": {"bufferView": flux, "attributes": {"POSITION": 0}}}}]}],
        "nodes": [{"mesh": 0}, {"mesh": 0, "translation": [3.0, 0.0, 0.0]}], "scenes": [{"nodes": [0, 1]}],
        "scene": 0})
    if requise:
        g.gltf["extensionsRequired"] = ["KHR_draco_mesh_compression"]
    return g


def test_draco_comptes_declares_et_aucune_mesure_fabriquee(tmp_path):
    """Les accesseurs Draco ne sont pas des zéros : aucune borne fausse, aucune étendue nulle, aucun dégénéré."""
    r = fichier.mesurer(_cube_draco().ecrire(tmp_path / "draco.glb"))
    assert r["mesurable"] is True
    assert r["validite"]["nombre_erreurs"] == 0, r["validite"]["erreurs"]
    assert r["conteneur"]["decodeur_geometrie_exige"] is True
    c = r["contenu"]
    assert c["comptes_complets"] is False and c["aire_dessinee"] is None
    assert (c["triangles_dessines"], c["sommets_dessines"]) == (0, 0)
    # Deux instances du maillage : les comptes déclarés le sont par appel de dessin.
    assert c["primitives_non_lues"]["appels_de_dessin"] == 2
    assert (c["primitives_non_lues"]["triangles_declares"], c["primitives_non_lues"]["sommets_declares"]) == (24, 48)
    assert r["repere"]["mesurable"] is False and "compress" in r["repere"]["motif"]
    for section in ("sommets", "triangles"):
        assert r["poids_mort"][section]["mesurable"] is False
        assert r["poids_mort"][section]["primitives_non_lues"] == 1
    assert r["poids_mort"]["triangles"]["part_triangles_degeneres"] is None
    assert any("compressés non lus" in limite for limite in r["limites"])


def test_decodeur_facultatif_quand_l_extension_n_est_pas_requise(tmp_path):
    """Une extension utilisée sans être requise a un repli : le décodeur est facultatif, pas exigé."""
    r = fichier.mesurer(_cube_draco(requise=False).ecrire(tmp_path / "draco.glb"))
    k = r["conteneur"]
    assert (k["decodeur_geometrie_exige"], k["decodeur_geometrie_facultatif"]) == (False, True)
    g, _ = _modele()
    g.gltf["extensionsUsed"] = ["EXT_texture_webp"]
    k = fichier.mesurer(g.ecrire(tmp_path / "webp.glb"))["conteneur"]
    assert (k["decodeur_texture_exige"], k["decodeur_texture_facultatif"]) == (False, True)
    g.gltf["extensionsRequired"] = ["EXT_texture_webp"]
    k = fichier.mesurer(g.ecrire(tmp_path / "webp_requis.glb"))["conteneur"]
    assert (k["decodeur_texture_exige"], k["decodeur_texture_facultatif"]) == (True, False)


def test_meshopt_vue_compressee_sur_tampon_de_repli(tmp_path):
    """gltfpack : la vue des positions vit dans un tampon de repli sans octets ; son flux compressé est ailleurs."""
    g = Glb()
    s, n, _, f = _cube()
    normale = g.accesseur(n, "VEC3", 5126)
    indices = g.accesseur(f.reshape(-1), "SCALAR", 5123)
    while len(g.binaire) % 4:
        g.binaire.append(0)
    debut = len(g.binaire)
    g.binaire.extend(b"\x01" * 40)
    g.gltf["buffers"].append({"byteLength": 288, "extensions": {"EXT_meshopt_compression": {"fallback": True}}})
    g.gltf["bufferViews"].append({"buffer": 1, "byteLength": 288, "byteStride": 12, "extensions": {
        "EXT_meshopt_compression": {"buffer": 0, "byteOffset": debut, "byteLength": 40, "byteStride": 12,
                                    "count": 24, "mode": "ATTRIBUTES"}}})
    g.gltf["accessors"].append({"bufferView": len(g.gltf["bufferViews"]) - 1, "componentType": 5126, "count": 24,
                                "type": "VEC3", "min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 1.0]})
    position = len(g.gltf["accessors"]) - 1
    g.gltf.update({"extensionsUsed": ["EXT_meshopt_compression"], "extensionsRequired": ["EXT_meshopt_compression"],
                   "meshes": [{"primitives": [{"attributes": {"POSITION": position, "NORMAL": normale},
                                               "indices": indices}]}],
                   "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0})
    r = fichier.mesurer(g.ecrire(tmp_path / "meshopt.glb"))
    assert r["validite"]["nombre_erreurs"] == 0, r["validite"]["erreurs"]
    # Le flux compressé est désigné par l'extension de la vue : ses octets ne sont pas morts.
    assert r["poids_mort"]["octets_de_tampon_morts"] == 0
    assert r["contenu"]["primitives_non_lues"]["triangles_declares"] == 12
    assert r["repere"]["mesurable"] is False
    assert r["conteneur"]["decodeur_geometrie_exige"] is True


def test_accesseur_hors_budget_declare_non_lu(tmp_path):
    g, ids = _modele()
    g.gltf["accessors"].append({"componentType": 5126, "count": 10 ** 9, "type": "VEC3"})
    g.gltf["meshes"][0]["primitives"].append({"attributes": {"POSITION": len(g.gltf["accessors"]) - 1}})
    r = fichier.mesurer(g.ecrire(tmp_path / "enorme.glb"))
    assert r["mesurable"] is True
    assert r["contenu"]["primitives_non_lues"]["sommets_declares"] == 10 ** 9
    assert r["contenu"]["triangles_dessines"] == 12 and r["repere"]["mesurable"] is False
    assert any("budget" in limite for limite in r["limites"])


# --------------------------------------------------------------------------- contrôles ajoutés

def test_attribut_de_sommet_aligne_par_un_pas_de_vue(tmp_path):
    """COLOR_0 en octets VEC3 dans une vue de pas 4 : chaque élément commence sur 4 octets, aucune erreur."""
    g, ids = _modele()
    couleurs = np.zeros((24, 4), np.uint8)
    couleurs[:, :3] = 200
    vue = g.vue(couleurs.tobytes(), byteStride=4)
    g.gltf["accessors"].append({"bufferView": vue, "componentType": 5121, "normalized": True, "count": 24,
                                "type": "VEC3"})
    g.gltf["meshes"][0]["primitives"][0]["attributes"]["COLOR_0"] = len(g.gltf["accessors"]) - 1
    r = fichier.mesurer(g.ecrire(tmp_path / "couleur_pas4.glb"))
    assert r["validite"]["nombre_erreurs"] == 0, r["validite"]["erreurs"]
    # Même couleur serrée sans pas : une erreur d'alignement, sur l'accesseur.
    g.gltf["bufferViews"][vue].pop("byteStride")
    g.gltf["bufferViews"][vue]["byteLength"] = 72
    r = fichier.mesurer(g.ecrire(tmp_path / "couleur_serree.glb"))
    assert _seules_erreurs(r) == [("alignement", "/accessors/%d" % (len(g.gltf["accessors"]) - 1))]


def test_temps_d_animation_negatif_une_erreur(tmp_path):
    g, _ = _modele_skinne(temps=(-1.0, 0.0, 1.0))
    r = fichier.mesurer(g.ecrire(tmp_path / "negatif.glb"))
    assert _seules_erreurs(r) == [("animation_temps", "/animations/0/samplers/0/input")]


def test_sommets_dessines_seulement_indexes(tmp_path):
    g = Glb()
    pos = g.accesseur([[0, 0, 0], [1, 0, 0], [0, 1, 0], [5, 5, 5]], "VEC3", 5126, bornes=True)
    idx = g.accesseur([0, 1, 2], "SCALAR", 5123)
    g.gltf.update({"meshes": [{"primitives": [{"attributes": {"POSITION": pos}, "indices": idx}]}],
                   "nodes": [{"mesh": 0}, {"mesh": 0}], "scenes": [{"nodes": [0, 1]}], "scene": 0})
    r = fichier.mesurer(g.ecrire(tmp_path / "orphelin.glb"))
    assert (r["contenu"]["sommets_dessines"], r["contenu"]["triangles_dessines"]) == (6, 2)
    assert r["poids_mort"]["sommets"]["sommets_non_indexes"] == 1


def _png_entete(largeur: int, hauteur: int) -> bytes:
    """PNG réduit à son en-tête (IHDR, IDAT vide, IEND) : des dimensions sans pixels à décoder."""
    import zlib

    def bloc(genre: bytes, donnees: bytes) -> bytes:
        return (struct.pack(">I", len(donnees)) + genre + donnees
                + struct.pack(">I", zlib.crc32(genre + donnees) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", struct.pack(">IIBBBBB", largeur, hauteur, 8, 2, 0, 0, 0))
            + bloc(b"IDAT", zlib.compress(b"")) + bloc(b"IEND", b""))


def test_image_au_dela_de_la_garde_de_pil(tmp_path, monkeypatch):
    """20 000 × 16 000 dépasse la garde anti-bombe de PIL : dimensions lues dans l'en-tête, garde intacte."""
    from PIL import Image
    # Plusieurs modules du dépôt coupent la garde à l'import (MAX_IMAGE_PIXELS = None) : selon ce que le même
    # processus de test a importé avant, elle serait déjà levée. On la remet à sa valeur d'usine de PIL.
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", int(1024 * 1024 * 1024 // 4 // 3))
    avant = Image.MAX_IMAGE_PIXELS
    g, _ = _modele(image=_png_entete(20000, 16000))
    r = fichier.mesurer(g.ecrire(tmp_path / "geante.glb"))
    assert Image.MAX_IMAGE_PIXELS == avant
    image = r["contenu"]["liste_images"][0]
    assert (image["largeur"], image["hauteur"]) == (20000, 16000)
    texels, l, h = 0, 20000, 16000
    while True:
        texels += l * h
        if l == h == 1:
            break
        l, h = max(1, l // 2), max(1, h // 2)
    assert r["memoire"]["memoire_graphique_textures"] == 4 * texels
    assert any("garde de décompression" in limite for limite in r["limites"])


def test_uri_absolue_ou_lien_hors_du_dossier_non_lue(tmp_path):
    dossier = tmp_path / "livraison"
    dossier.mkdir()
    dehors = tmp_path / "dehors.bin"
    g, _ = _modele()
    dehors.write_bytes(bytes(g.binaire))
    (dossier / "lien.bin").symlink_to(dehors)
    for uri in (str(dehors), "lien.bin", "../dehors.bin"):
        gltf = copy.deepcopy(g.gltf)
        gltf["buffers"] = [{"byteLength": len(g.binaire), "uri": uri}]
        (dossier / "m.gltf").write_text(json.dumps(gltf))
        r = fichier.mesurer(dossier / "m.gltf")
        assert r["mesurable"] is True
        assert r["conteneur"]["fichiers_externes"] == [{"uri": uri, "lu": False,
                                                        "motif": "hors du dossier de livraison, non lu"}]
        assert r["repere"]["mesurable"] is False
        assert any("non lus" in limite for limite in r["limites"])


def test_stl_binaire_a_en_tete_solid_et_octets_en_trop(tmp_path):
    s, _, _, f = _cube()
    octets = bytearray(_stl_binaire(s[f]))
    octets[:5] = b"solid"
    (tmp_path / "t.stl").write_bytes(bytes(octets) + b"\0\0")
    r = fichier.mesurer(tmp_path / "t.stl")
    assert r["mesurable"] is True and r["conteneur"]["format"] == "stl_binaire"
    assert r["contenu"]["triangles_dessines"] == 12 and r["conteneur"]["decoupage"]["octets_en_trop"] == 2
    assert [e["famille"] for e in r["validite"]["erreurs"]] == ["conteneur"]


@pytest.mark.parametrize("contenu", [b"\0" * 80 + struct.pack("<I", 0), b"solid rien\nendsolid rien\n"],
                         ids=["binaire", "texte"])
def test_stl_sans_triangle_non_mesurable(tmp_path, contenu):
    (tmp_path / "vide.stl").write_bytes(contenu)
    r = fichier.mesurer(tmp_path / "vide.stl")
    assert r["mesurable"] is False and "aucun triangle" in r["motif"]


def test_regroupement_par_etendue_identique_a_la_comparaison_exhaustive():
    """La grille par octaves rend exactement les groupes de la comparaison de chaque maillage à chaque groupe."""
    hasard = np.random.default_rng(5)
    bases = hasard.uniform(0.01, 100.0, (60, 3))
    # Des copies à moins de 1 %, d'autres juste au-delà, des étendues nulles et plates, des octaves mêlées.
    etendues = [b * (1 + hasard.uniform(-0.012, 0.012, 3)) for b in bases[hasard.integers(0, 60, 1500)]]
    etendues += [np.zeros(3)] * 3 + [np.array([1.0, 0.0, 0.0]), np.array([1.004, 0.0, 0.0])]
    liste = [(m, [float(v) for v in e]) for m, e in enumerate(etendues)]
    attendu: list[list[int]] = []
    for m, e in liste:
        for groupe in attendu:
            r = np.asarray(liste[groupe[0]][1])
            if np.abs(np.asarray(e) - r).max() <= fichier.MEME_ETENDUE_RELATIVE * max(
                    np.linalg.norm(e), np.linalg.norm(r), 1e-300):
                groupe.append(m)
                break
        else:
            attendu.append([m])
    assert fichier._grouper_par_etendue(liste) == attendu
