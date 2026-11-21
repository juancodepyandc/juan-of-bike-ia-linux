"""Contre-épreuve de l'instrument d'aptitude à l'impression 3D (juge_3d.impression).

Chaque test pose une propriété dont la réponse est calculable à la main ou qui doit rester vraie sous une
transformation sans effet (découpage, soupe, unité, rotation et translation rigides, nœud glTF en miroir, cadence
d'échantillonnage). Les tests qui échouent aujourd'hui nomment un défaut de l'instrument : ils ne sont pas
marqués attendus-en-échec, pour que le rouge reste visible.
"""
from __future__ import annotations

import json
import struct
import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import impression  # noqa: E402
from juge_3d import maillage as lecture  # noqa: E402


# --------------------------------------------------------------------------- outils

def _maillage(sommets, faces) -> lecture.Maillage:
    faces = np.asarray(faces, dtype=np.int64)
    return lecture.Maillage(np.asarray(sommets, dtype=np.float64), faces, np.zeros(len(faces), np.int64))


def _pave(dx, dy, dz, centre=(0.0, 0.0, 0.0)):
    x, y, z = dx / 2, dy / 2, dz / 2
    s = np.array([[-x, -y, -z], [x, -y, -z], [x, y, -z], [-x, y, -z],
                  [-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z]]) + np.asarray(centre)
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
         (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return s, np.asarray(f)


def _unir(*morceaux):
    sommets, faces, decalage = [], [], 0
    for s, f in morceaux:
        sommets.append(np.asarray(s, dtype=np.float64))
        faces.append(np.asarray(f, dtype=np.int64) + decalage)
        decalage += len(s)
    return np.concatenate(sommets), np.concatenate(faces)


def _depuis_manifold(m):
    mm = m.to_mesh64()
    return np.asarray(mm.vert_properties)[:, :3].astype(np.float64), np.asarray(mm.tri_verts, np.int64)


def _prisme(polygone, profondeur=1.0):
    import manifold3d

    m = manifold3d.CrossSection([np.asarray(polygone, dtype=np.float64)]).extrude(profondeur)
    s, f = _depuis_manifold(m)
    return s - np.array([0.0, 0.0, profondeur / 2]), f


T = [(-0.5, 0), (0.5, 0), (0.5, 2), (1.5, 2), (1.5, 3), (-1.5, 3), (-1.5, 2), (-0.5, 2)]
BIAIS = [(0, 0), (1, 0), (2, 1), (0, 1)]            # dessous incliné d'exactement 45 degrés
COIN = [(0, 0), (1, 0), (3, 1), (0, 1)]             # dessous incliné de 63,4 degrés


def _rotation(axe, angle):
    a = np.asarray(axe, float)
    a = a / np.linalg.norm(a)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * k @ k


def _glb(positions, indices, noeuds=None, tronque=0, gonfle=0):
    """GLB minimal : une primitive de triangles ; `tronque` retire des octets en fin de fichier, `gonfle` déclare
    des octets de tampon qui n'existent pas."""
    p = np.asarray(positions, dtype="<f4").tobytes()
    i = np.asarray(indices, dtype="<u4").reshape(-1).tobytes()
    binaire = p + i
    g = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
         "nodes": noeuds or [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(positions), "type": "VEC3"},
                       {"bufferView": 1, "componentType": 5125, "count": int(np.asarray(indices).size),
                        "type": "SCALAR"}],
         "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(p)},
                         {"buffer": 0, "byteOffset": len(p), "byteLength": len(i) + gonfle}],
         "buffers": [{"byteLength": len(binaire) + gonfle}]}
    js = json.dumps(g).encode()
    js += b" " * (-len(js) % 4)
    octets = struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(js) + 8 + len(binaire))
    octets += struct.pack("<I4s", len(js), b"JSON") + js + struct.pack("<I4s", len(binaire), b"BIN\0") + binaire
    return octets[:len(octets) - tronque] if tronque else octets


def _plat(d, pre=""):
    sortie = {}
    for k, v in d.items():
        if isinstance(v, dict):
            sortie.update(_plat(v, pre + k + "."))
        elif isinstance(v, (bool, int, float)):
            sortie[pre + k] = v
    return sortie


# Grandeurs qui changent par construction avec le découpage ou l'échantillonnage, ou qui sont des compteurs.
_EXCLUS = ("lecture.", "finesse", "paires_examinees", "part_des_paires", "definitions", "dimensions.vertical",
           "porte_a_faux.vertical", "orientation", "detail", "echantillons", "taille_fichier", "millimetres_par_unite",
           "faces_en_double", "part_des_rayons_incoherents", "part_comptee_plusieurs_fois", "volume_integre",
           "part_sous", "dimensions.millimetres", "equilibre.aire_contact", "equilibre.enveloppe_appui",
           "marge", "angle_de_basculement", "diametre_appui")


def _ecarts(a, b, tol=0.03):
    fa, fb = _plat(a), _plat(b)
    sortie = []
    for k in sorted(set(fa) | set(fb)):
        if any(s in k for s in _EXCLUS):
            continue
        if k not in fa or k not in fb:
            sortie.append((k, fa.get(k), fb.get(k)))
            continue
        x, y = fa[k], fb[k]
        if isinstance(x, bool) or isinstance(y, bool):
            if x != y:
                sortie.append((k, x, y))
        elif abs(x - y) > tol * max(abs(x), abs(y), 1e-3) and abs(x - y) > 1e-4:
            sortie.append((k, x, y))
    return sortie


def _sous_divise(s, f):
    s = [tuple(p) for p in s]
    cache, nf = {}, []

    def milieu(a, b):
        k = (min(a, b), max(a, b))
        if k not in cache:
            cache[k] = len(s)
            s.append(tuple((np.array(s[a]) + np.array(s[b])) / 2))
        return cache[k]

    for a, b, c in f:
        ab, bc, ca = milieu(a, b), milieu(b, c), milieu(c, a)
        nf += [(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)]
    return np.array(s), np.array(nf)


def _creux():
    ext = _pave(2, 2, 2)
    s, f = _pave(1.6, 1.6, 1.6)
    return _unir(ext, (s, f[:, ::-1]))


# --------------------------------------------------------------------------- valeurs exactes

def test_un_pave_2_1_1_a_les_epaisseurs_et_le_volume_exacts():
    r = impression.mesurer(_maillage(*_pave(2, 1, 1)), plus_grande_dimension_mm=40)
    p = r["epaisseur_de_paroi"]
    assert p["centile_1"] == pytest.approx(0.5, abs=1e-9) and p["mediane"] == pytest.approx(0.5, abs=1e-9)
    assert p["millimetres"]["mediane"] == pytest.approx(20.0, abs=1e-6)
    assert r["matiere"]["volume"]["volume_relatif"] * 8 == pytest.approx(2.0)
    assert r["matiere"]["volume"]["cm3"]["valeur"] == pytest.approx(16.0)          # 40 × 20 × 20 mm


def test_deux_cubes_qui_se_chevauchent_ont_l_aire_enfouie_et_le_volume_exacts():
    r = impression.mesurer(_maillage(*_unir(_pave(1, 1, 1), _pave(1, 1, 1, centre=(.5, .5, .5)))))
    assert r["auto_intersections"]["part_aire_enfouie"] == pytest.approx(1.5 / 12, abs=0.01)
    assert r["matiere"]["volume"]["volume_relatif"] * 1.5 ** 3 == pytest.approx(1.875, rel=1e-6)
    assert r["auto_intersections"]["longueur_de_coupe_relative"] * 1.5 == pytest.approx(3.0, rel=1e-6)


def test_le_dessous_incline_de_63_degres_a_son_aire_exacte_en_porte_a_faux():
    r = impression.mesurer(_maillage(*_prisme(COIN)))
    attendu = 5 ** 0.5 / (9 + 5 ** 0.5)
    for angle in ("30", "45", "60"):
        assert r["porte_a_faux"]["part_aire"][angle] == pytest.approx(attendu, rel=1e-6)


def test_le_centre_de_masse_d_un_t_est_exact():
    r = impression.mesurer(_maillage(*_prisme(T)))
    assert r["equilibre"]["centre_de_masse"]["hauteur_relative"] == pytest.approx(1.9 / 3, rel=1e-6)


def test_un_cube_retourne_n_est_pas_une_matiere_positive_et_stable_sans_le_dire():
    s, f = _pave(1, 1, 1)
    r = impression.mesurer(_maillage(s, f[:, ::-1]))
    assert r["etancheite"]["volume_signe_relatif"] == pytest.approx(-1.0)
    assert r["etancheite"]["solide_ferme_oriente"] is False
    assert r["coques"]["emboitement"]["retournees_isolees"] == 1


# --------------------------------------------------------------------------- défauts (rouge attendu)

def test_un_cube_creux_est_un_solide_ferme_oriente():
    """Une coque extérieure directe et une coque intérieure inversée forment le solide fermé orienté le plus
    ordinaire qui soit. `solide` exigeait que TOUTES les coques aient un volume signé positif."""
    r = impression.mesurer(_maillage(*_creux()))
    assert r["etancheite"]["volume_signe_relatif"] * 8 == pytest.approx(8 - 1.6 ** 3)
    assert r["cavites"]["nombre"] == 1
    assert r["etancheite"]["solide_ferme_oriente"] is True


def test_un_triangle_double_ne_fausse_pas_le_volume_exact():
    """La règle déclarée est l'enroulement non nul : une région comptée deux fois ne l'est qu'une."""
    s, f = _pave(1, 1, 1)
    r = impression.mesurer(_maillage(s, np.vstack([f, f[:2]])))        # la face du dessous est doublée
    v = r["matiere"]["volume"]
    assert v["volume_integre_relatif"] == pytest.approx(1.0, rel=0.02)
    assert v["volume_relatif"] == pytest.approx(1.0, rel=0.02), v["methode"]


def test_un_cube_dont_toutes_les_faces_sont_doublees_n_a_pas_un_volume_ni_un_appui_doubles():
    s, f = _pave(1, 1, 1)
    r = impression.mesurer(_maillage(s, np.vstack([f, f])))
    assert r["matiere"]["volume"]["volume_relatif"] == pytest.approx(1.0, rel=0.02)
    assert r["equilibre"]["aire_contact_sur_emprise"] <= 1.0 + 1e-9


@pytest.mark.parametrize("echelle", [1.0, 1000.0, 1e-3, 3.7])
def test_un_chanfrein_de_45_degres_donne_la_meme_part_de_porte_a_faux_quelle_que_soit_l_unite(echelle):
    s, f = _prisme(BIAIS)
    reference = impression.mesurer(_maillage(s, f))["porte_a_faux"]["part_aire"]["45"]
    r = impression.mesurer(_maillage(s * echelle, f))
    assert r["porte_a_faux"]["part_aire"]["45"] == pytest.approx(reference, abs=1e-6)


def test_un_chanfrein_de_45_degres_donne_la_meme_part_de_porte_a_faux_apres_rotation_autour_de_la_verticale():
    s, f = _prisme(BIAIS)
    valeurs = {impression.mesurer(_maillage(s @ _rotation([0, 1, 0], a).T, f))["porte_a_faux"]["part_aire"]["45"]
               for a in np.linspace(0, 2 * np.pi, 13)[:-1]}
    assert len(valeurs) == 1, sorted(valeurs)


def test_une_paroi_d_exactement_un_millimetre_donne_la_meme_part_sous_un_millimetre_apres_rotation():
    s, f = _pave(100, 1, 100)
    valeurs = {impression.mesurer(_maillage(s @ _rotation([0, 1, 0], a).T, f),
                                  plus_grande_dimension_mm=100)["epaisseur_de_paroi"]["millimetres"]["part_sous"]["1"]
               for a in np.linspace(0, 1, 7)}
    assert len(valeurs) == 1, sorted(valeurs)


def test_un_glb_aux_noeuds_cycliques_ne_fige_pas_l_instrument(tmp_path):
    s, f = _pave(1, 1, 1)
    chemin = tmp_path / "cycle.glb"
    chemin.write_bytes(_glb(s, f, noeuds=[{"mesh": 0, "children": [0]}]))
    code = textwrap.dedent("""
        import json, sys
        sys.path.insert(0, %r)
        from juge_3d import impression
        print(json.dumps(impression.mesurer(%r).get("mesurable")))
    """ % (str(SERVICES), str(chemin)))
    try:
        sortie = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        pytest.fail("mesurer() ne rend rien après 30 s sur un GLB de 12 triangles dont un nœud est son propre enfant")
    assert sortie.stdout.strip() == "false", sortie.stderr[-300:]


@pytest.mark.parametrize("octets", [1, 4, 8, 16])
def test_un_glb_tronque_n_est_jamais_mesure(tmp_path, octets):
    s, f = _pave(1, 1, 1)
    chemin = tmp_path / "tronque.glb"
    chemin.write_bytes(_glb(s, f, tronque=octets))
    r = impression.mesurer(chemin)
    assert r["mesurable"] is False, (octets, r.get("lecture"))


def test_un_glb_dont_le_tampon_declare_plus_d_octets_qu_il_n_en_a_n_est_pas_mesure(tmp_path):
    s, f = _pave(1, 1, 1)
    chemin = tmp_path / "gonfle.glb"
    chemin.write_bytes(_glb(s, f, gonfle=40))
    assert impression.mesurer(chemin)["mesurable"] is False


def test_un_triangle_seul_n_est_pas_un_succes():
    r = impression.mesurer(_maillage([[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]]))
    assert r["etancheite"]["solide_ferme_oriente"] is False
    assert r["mesurable"] is False


def test_un_sommet_orphelin_lointain_ne_change_pas_la_soudure():
    """La tolérance de soudure suit la diagonale de TOUS les sommets, y compris ceux qu'aucune face n'emploie."""
    s, f = _pave(100, 1, 100)
    r = impression.mesurer(_maillage(np.vstack([s, [[1e7, 0, 0]]]), f), plus_grande_dimension_mm=100)
    assert r["mesurable"] is False or r["matiere"]["volume"]["volume_relatif"] == pytest.approx(0.01, rel=1e-6)


def test_le_volume_commun_et_la_coupe_ne_changent_pas_quand_la_recherche_est_echantillonnee(monkeypatch):
    import manifold3d

    a = _depuis_manifold(manifold3d.Manifold.sphere(1.0, 48))
    b = _depuis_manifold(manifold3d.Manifold.sphere(1.0, 48).translate([0.8, 0.3, 0.2]))
    m = _maillage(*_unir(a, b))
    complet = impression.mesurer(m)["auto_intersections"]["longueur_de_coupe_relative"]
    brut = impression.mesurer(m)["auto_intersections"]["paires_examinees"]
    monkeypatch.setattr(impression, "PAIRES_EXAMINEES_MAX", max(brut // 2, 1))
    rapport = impression.mesurer(m)
    r = rapport["auto_intersections"]
    # Contesté (voir le compte rendu) : à ce plafond, une paire candidate sur 72 est examinée, sur une coupe
    # de 160 segments ; aucun tirage ne garantit 5 %. L'instrument ne doit donc rendre que ce qu'il sait : soit
    # le total exact, soit un total non mesuré avec, au plus, le minimum trouvé — jamais une extrapolation.
    if r["mesurable"]:
        assert r["longueur_de_coupe_relative"] == pytest.approx(complet, rel=0.05)
    else:
        partiel = r["examen_partiel"]
        assert partiel["part_des_paires_examinees"] < 1.0      # l'échantillonnage a bien joué, et il est déclaré
        assert partiel["longueur_de_coupe_relative"] <= complet * (1 + 1e-9)
        assert rapport["matiere"]["volume"]["methode"].startswith("intégré")


# --------------------------------------------------------------------------- invariances

FORMES = {"T": lambda: _prisme(T), "coin": lambda: _prisme(COIN), "creux": _creux,
          "chevauchement": lambda: _unir(_pave(1, 1, 1), _pave(1, 1, 1, centre=(.5, .5, .5)))}


@pytest.mark.parametrize("nom", list(FORMES))
def test_unite_translation_miroir_soupe_et_permutation_ne_changent_rien(nom):
    s, f = FORMES[nom]()
    base = impression.mesurer(_maillage(s, f), plus_grande_dimension_mm=100)
    soupe = s[f.reshape(-1)]
    cas = {"x1000": _maillage(s * 1000, f), "x1e-3": _maillage(s * 1e-3, f),
           "translation": _maillage(s + np.array([1e5, -3e5, 7e4]), f),
           "miroir": _maillage(s * np.array([-1, 1, 1]), f[:, ::-1]),
           "soupe": _maillage(soupe, np.arange(len(soupe)).reshape(-1, 3)),
           "permutation": _maillage(s, f[np.random.default_rng(3).permutation(len(f))])}
    for etiquette, m in cas.items():
        assert _ecarts(base, impression.mesurer(m, plus_grande_dimension_mm=100)) == [], etiquette


@pytest.mark.parametrize("nom", ["T", "coin", "creux"])
def test_une_rotation_quelconque_avec_la_verticale_tournee_ne_change_rien(nom):
    s, f = FORMES[nom]()
    base = impression.mesurer(_maillage(s, f), plus_grande_dimension_mm=100)
    R = _rotation([1, 2, 3], 0.9)
    r = impression.mesurer(_maillage(s @ R.T + np.array([5.0, -2.0, 9.0]), f), 100, R @ np.array([0.0, 1.0, 0.0]))
    assert _ecarts(base, r) == []
    assert r["porte_a_faux"]["part_aire"] == pytest.approx(base["porte_a_faux"]["part_aire"], abs=1e-6)
    assert r["equilibre"]["aire_contact_sur_emprise"] == pytest.approx(base["equilibre"]["aire_contact_sur_emprise"],
                                                                       rel=1e-3)


def test_le_decoupage_en_quatre_ne_change_rien_a_un_t():
    s, f = _prisme(T)
    s4, f4 = _sous_divise(s, f)
    assert _ecarts(impression.mesurer(_maillage(s, f), 100), impression.mesurer(_maillage(s4, f4), 100)) == []


def test_un_noeud_gltf_en_miroir_et_mis_a_l_echelle_rend_les_memes_mesures(tmp_path):
    s, f = _prisme(T)
    ref = impression.mesurer(_maillage(s, f), 100)
    for nom, noeuds in {"miroir": [{"mesh": 0, "scale": [-1, 1, 1]}],
                        "miroir2": [{"mesh": 0, "scale": [-1, -1, 1]}],
                        "echelle": [{"mesh": 0, "scale": [7, 7, 7]}],
                        "parent": [{"children": [1], "scale": [1000, 1000, 1000]}, {"mesh": 0}]}.items():
        chemin = tmp_path / (nom + ".glb")
        chemin.write_bytes(_glb(s, f, noeuds=noeuds))
        r = impression.mesurer(chemin, 100)
        assert r["mesurable"] is True, nom
        assert r["etancheite"]["solide_ferme_oriente"] is True, nom
        assert r["matiere"]["volume"]["volume_relatif"] == pytest.approx(ref["matiere"]["volume"]["volume_relatif"],
                                                                         rel=1e-4), nom
        if nom.startswith("miroir2"):
            continue                                         # (-1,-1,1) tourne le T : la verticale change
        if nom == "miroir":
            assert r["porte_a_faux"]["part_aire"]["45"] == pytest.approx(ref["porte_a_faux"]["part_aire"]["45"],
                                                                         rel=1e-4)


def test_doubler_les_points_de_paroi_et_la_trame_ne_change_pas_une_forme_courbe(monkeypatch):
    import manifold3d

    cyl = manifold3d.Manifold.cylinder(2.0, 0.4, 0.4, 24).rotate([90, 0, 0])
    forme = _depuis_manifold(manifold3d.Manifold.sphere(1.0, 32) + cyl)
    m = _maillage(*forme)
    a = impression.mesurer(m, 100)
    monkeypatch.setattr(impression, "POINTS_DE_PAROI", 2 * impression.POINTS_DE_PAROI)
    monkeypatch.setattr(impression, "RESOLUTION_TRAME", 2 * impression.RESOLUTION_TRAME)
    b = impression.mesurer(m, 100)
    for chemin in (("epaisseur_de_paroi", "mediane"), ("epaisseur_de_paroi", "centile_5"),
                   ("largeur_des_vides", "part_aire_face_a_une_paroi"),
                   ("matiere", "volume", "volume_relatif"), ("matiere", "volume", "volume_integre_relatif")):
        x, y = a, b
        for k in chemin:
            x, y = x[k], y[k]
        assert x == pytest.approx(y, rel=0.05), chemin


def test_la_mesure_est_deterministe():
    s, f = _prisme(COIN)
    assert json.dumps(impression.mesurer(_maillage(s, f), 100)) == json.dumps(impression.mesurer(_maillage(s, f), 100))


def test_une_verticale_opposee_sur_un_objet_retourne_rend_les_memes_mesures():
    s, f = _prisme(T)
    r = impression.mesurer(_maillage(s * np.array([1, -1, 1]), f[:, ::-1]), 100, (0, -1, 0))
    ref = impression.mesurer(_maillage(s, f), 100)
    assert _ecarts(ref, r) == []


# --------------------------------------------------------------------------- entrées dégénérées

def _stl_binaire(s, f):
    tri = np.zeros(len(f), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    tri["v"] = np.asarray(s, np.float32)[f]
    return b"\0" * 80 + struct.pack("<I", len(f)) + tri.tobytes()


def test_les_entrees_degenerees_ne_rendent_ni_exception_ni_succes(tmp_path):
    s, f = _pave(1, 1, 1)
    b = _stl_binaire(s, f)
    cas = {"absent.glb": None, "vide.glb": b"", "vide.stl": b"", "inconnu.xyz": b"abc", "sans_extension": b"abc",
           "aleatoire.glb": bytes(range(256)) * 3, "aleatoire.stl": bytes(range(256)) * 3,
           "texte.stl": b"hello\nworld\n", "zero.stl": b[:80] + struct.pack("<I", 0)}
    nan = np.frombuffer(b[84:], dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])).copy()
    nan["v"][3, 1, 0] = np.nan
    cas["nan.stl"] = b[:84] + nan.tobytes()
    nan["v"][3, 1, 0] = np.inf
    cas["inf.stl"] = b[:84] + nan.tobytes()
    s2 = s.copy().astype(np.float32)
    s2[0, 0] = np.nan
    cas["nan.glb"] = _glb(s2, f)
    cas["hors_bornes.glb"] = _glb(s, f + 9)
    for nom, contenu in cas.items():
        chemin = tmp_path / nom
        if contenu is not None:
            chemin.write_bytes(contenu)
        r = impression.mesurer(chemin)
        assert r["mesurable"] is False and r["motif"], nom
        json.dumps(r, allow_nan=False)


@pytest.mark.parametrize("coupe", [10, 83, 84, 100, 300, 683])
def test_un_stl_binaire_tronque_n_est_pas_mesure(tmp_path, coupe):
    s, f = _pave(1, 1, 1)
    chemin = tmp_path / "t.stl"
    chemin.write_bytes(_stl_binaire(s, f)[:coupe])
    assert impression.mesurer(chemin)["mesurable"] is False


def test_un_stl_dont_l_en_tete_commence_par_solid_se_lit_en_binaire(tmp_path):
    s, f = _pave(1, 1, 1)
    chemin = tmp_path / "solid.stl"
    octets = _stl_binaire(s, f)
    chemin.write_bytes(b"solid ceci est binaire" + octets[22:])
    r = impression.mesurer(chemin)
    assert r["mesurable"] and r["etancheite"]["solide_ferme_oriente"] is True


@pytest.mark.parametrize("mm", [0, -5, float("nan"), float("inf"), "abc", [1, 2], {}])
def test_une_dimension_reelle_invalide_n_est_jamais_devinee(mm):
    r = impression.mesurer(_maillage(*_pave(1, 1, 1)), plus_grande_dimension_mm=mm)
    assert r["mesurable"] is True
    assert r["dimensions"]["millimetres"]["mesurable"] is False
    assert r["matiere"]["volume"]["cm3"]["mesurable"] is False


@pytest.mark.parametrize("vertical", [(0, 0, 0), (float("nan"), 1, 0), (0, float("inf"), 0), "haut", None, (1, 2)])
def test_une_verticale_invalide_n_est_pas_mesuree(vertical):
    r = impression.mesurer(_maillage(*_pave(1, 1, 1)), vertical=vertical)
    assert r["mesurable"] is False and "verticale" in r["motif"]


def test_des_maillages_aleatoires_ne_levent_jamais():
    rng = np.random.default_rng(0)
    for k in range(120):
        n = int(rng.integers(1, 12))
        genre = k % 5
        if genre == 0:
            s = rng.normal(size=(int(rng.integers(3, 10)), 3))
        elif genre == 1:
            s = np.round(rng.normal(size=(6, 3)) * 2) / 2
        elif genre == 2:
            s = np.c_[rng.normal(size=(8, 2)), np.zeros(8)]
        elif genre == 3:
            s = np.c_[rng.normal(size=(8, 1)), np.zeros((8, 2))]
        else:
            s = rng.normal(size=(5, 3)) * 1e-12
        f = rng.integers(0, len(s), size=(n, 3))
        r = impression.mesurer(_maillage(s, f))
        json.dumps(r, allow_nan=False)
