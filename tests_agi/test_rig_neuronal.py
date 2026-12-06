"""Tests du rig neuronal (rig_neuronal.py) sur processeur, SANS le moteur SkinTokens.

Le moteur est remplacé par un faux script à réponse connue (poids fonction de la position du sommet soudé) :
on vérifie ce que fait le module natif autour du moteur — lecture, soudure, report des poids sur le maillage
d'origine, troncature à 4 influences, égalité des poids des sommets confondus, propagation le long de la
surface, écriture d'un GLB qui garde le maillage à l'octet près, et rapports d'échec sans exception.
"""
from __future__ import annotations

import json
import struct
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / "application" / "python-services"))

import rig_neuronal as rn  # noqa: E402


# ------------------------------------------------------------------------------------------------------------
# GLB synthétique
# ------------------------------------------------------------------------------------------------------------

PNG_1x1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cfc0000003010100c9fe92ef0000000049454e44ae426082")


def _colonne(nx: int = 6, ny: int = 9, rayon: float = 0.1, hauteur: float = 1.0, decalage=(0.0, 0.0, 0.0)):
    """Tube ouvert (nx côtés, ny anneaux) avec une couture : la colonne u=1 duplique la colonne u=0
    (mêmes positions, coordonnées de texture différentes)."""
    v, uv = [], []
    for j in range(ny):
        y = hauteur * j / (ny - 1)
        for i in range(nx + 1):
            a = 2 * np.pi * (i % nx) / nx
            v.append([rayon * np.cos(a) + decalage[0], y + decalage[1], rayon * np.sin(a) + decalage[2]])
            uv.append([i / nx, j / (ny - 1)])
    f = []
    w = nx + 1
    for j in range(ny - 1):
        for i in range(nx):
            a, b, c, d = j * w + i, j * w + i + 1, (j + 1) * w + i, (j + 1) * w + i + 1
            f += [[a, c, b], [b, c, d]]
    return np.asarray(v, np.float32), np.asarray(uv, np.float32), np.asarray(f, np.uint32)


def ecrire_glb(chemin: Path, morceaux: list[tuple[np.ndarray, np.ndarray, np.ndarray]],
               ancienne_peau: bool = False) -> None:
    """GLB : une primitive par morceau, une texture PNG, un matériau ; option : une ancienne peau à 2 os."""
    binaire = bytearray()
    vues, accs, prims = [], [], []

    def vue(donnees: bytes) -> int:
        while len(binaire) % 8:
            binaire.append(0)
        vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(donnees)})
        binaire.extend(donnees)
        return len(vues) - 1

    def acc(a: np.ndarray, ct: int, typ: str, minmax=False) -> int:
        d = {"bufferView": vue(np.ascontiguousarray(a).tobytes()), "componentType": ct, "count": len(a), "type": typ}
        if minmax:
            d["min"], d["max"] = a.min(0).tolist(), a.max(0).tolist()
        accs.append(d)
        return len(accs) - 1

    for v, uv, f in morceaux:
        attr = {"POSITION": acc(v, 5126, "VEC3", True), "TEXCOORD_0": acc(uv, 5126, "VEC2")}
        if ancienne_peau:
            attr["JOINTS_0"] = acc(np.zeros((len(v), 4), np.uint8), 5121, "VEC4")
            w = np.zeros((len(v), 4), np.float32)
            w[:, 0] = 1
            attr["WEIGHTS_0"] = acc(w, 5126, "VEC4")
        prims.append({"attributes": attr, "indices": acc(f.reshape(-1), 5125, "SCALAR"), "material": 0, "mode": 4})
    image_vue = vue(PNG_1x1)
    noeuds = [{"name": "racine", "children": [1]}, {"name": "maillage", "mesh": 0}]
    g = {"asset": {"version": "2.0", "generator": "test"}, "scene": 0, "scenes": [{"nodes": [0]}],
         "meshes": [{"primitives": prims}],
         "materials": [{"name": "m", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
         "textures": [{"source": 0, "sampler": 0}], "samplers": [{"magFilter": 9729}],
         "images": [{"bufferView": image_vue, "mimeType": "image/png"}]}
    if ancienne_peau:
        ibm = np.tile(np.eye(4, dtype=np.float32), (2, 1, 1))
        noeuds += [{"name": "vieil_os0", "children": [3]}, {"name": "vieil_os1", "translation": [0, 0.5, 0]}]
        noeuds[0]["children"].append(2)
        noeuds[1]["skin"] = 0
        g["skins"] = [{"joints": [2, 3], "inverseBindMatrices": acc(ibm, 5126, "MAT4")}]
    g["nodes"], g["accessors"], g["bufferViews"] = noeuds, accs, vues
    g["buffers"] = [{"byteLength": len(binaire)}]
    while len(binaire) % 4:
        binaire.append(0)
    g["buffers"][0]["byteLength"] = len(binaire)
    js = json.dumps(g).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    with open(chemin, "wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(binaire)))
        fh.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        fh.write(struct.pack("<II", len(binaire), 0x004E4942) + bytes(binaire))


# Faux moteur : 6 os en chaîne verticale, poids à réponse connue fonction de la hauteur du sommet soudé.
# Trois os « principaux » portent une rampe linéaire ; trois os parasites portent 0.01, 0.02, 0.03 (troncature).
# Les sommets marqués (x < SEUIL_SANS_POIDS) ne reçoivent aucun poids (propagation).
FAUX_MOTEUR = textwrap.dedent('''
    import argparse, json, sys, time
    import numpy as np
    ap = argparse.ArgumentParser()
    for k in ("entree", "sortie", "classe", "graine", "faisceaux", "ckpt"):
        ap.add_argument("--" + k)
    a = ap.parse_args()
    MODE = "{mode}"
    if MODE == "dort":
        time.sleep(60)
    if MODE == "plante":
        sys.exit(3)
    d = np.load(a.entree)
    v = d["sommets"].astype(np.float64)
    y = v[:, 1]
    J = 6
    art = np.array([[0, k / 5.0, 0] for k in range(J)], dtype=np.float64)
    par = np.array([-1, 0, 1, 2, 3, 4], dtype=np.int32)
    poids = np.zeros((len(v), J))
    poids[:, 0] = 1.0 - y
    poids[:, 1] = y
    poids[:, 2] = 0.5 * y * (1 - y)
    poids[:, 3], poids[:, 4], poids[:, 5] = 0.01, 0.02, 0.03
    sans = v[:, 0] < {seuil}
    poids[sans] = 0.0
    if MODE == "zone":         # deuxième pièce entièrement portée par l'os 5
        b = v[:, 2] > 0.5
        poids[b] = 0.0
        poids[b, 5] = 1.0
    idx = np.argsort(-poids, axis=1)[:, :8].astype(np.int32)
    val = np.take_along_axis(poids, idx, 1).astype(np.float32)
    np.savez(a.sortie, articulations=art, parents=par, noms=np.array(["os%d" % k for k in range(J)]),
             poids_idx=idx, poids_val=val, poids_somme=poids.sum(1).astype(np.float32),
             echantillons=v.astype(np.float32), ech_idx=idx, ech_val=val, ech_somme=poids.sum(1).astype(np.float32))
    open(a.sortie[:-4] + ".json", "w").write(json.dumps({{"ok": True, "os": J, "classe_rendue": None}}))
''')


@pytest.fixture()
def moteur_factice(tmp_path):
    racine = tmp_path / "SkinTokens"
    (racine / "src").mkdir(parents=True)
    for f in rn.FICHIERS_REQUIS:
        (racine / f).parent.mkdir(parents=True, exist_ok=True)
        (racine / f).write_bytes(b"x")

    def fabrique(mode: str = "normal", seuil: float = -10.0) -> dict:
        script = tmp_path / f"faux_moteur_{mode}.py"
        script.write_text(FAUX_MOTEUR.format(mode=mode, seuil=seuil), encoding="utf-8")
        return {"python_moteur": sys.executable, "racine_moteur": racine, "script_moteur": script}

    return fabrique


def _lire_peau(chemin: Path):
    g, b = rn.lire_glb(chemin)
    prim = g["meshes"][0]["primitives"]
    return g, b, prim


# ------------------------------------------------------------------------------------------------------------
# Lois élémentaires
# ------------------------------------------------------------------------------------------------------------

def test_selection_4_garde_les_quatre_plus_fortes_et_normalise():
    idx = np.array([[0, 1, 2, 3, 4, 5]])
    val = np.array([[0.05, 0.4, 0.1, 0.3, 0.1, 0.05]])
    i4, v4, retire = rn.selection_4(idx, val)
    # 4 plus fortes : 0.4 (os 1), 0.3 (os 3), 0.1 (os 2), 0.1 (os 4) ; égalité départagée par l'ordre d'entrée
    assert list(i4[0]) == [1, 3, 2, 4]
    np.testing.assert_allclose(v4[0], np.array([0.4, 0.3, 0.1, 0.1]) / 0.9)
    np.testing.assert_allclose(v4.sum(1), 1.0)
    np.testing.assert_allclose(retire[0], 0.1 / 1.0)


def test_selection_4_moins_de_quatre_influences_et_poids_negatifs():
    i4, v4, retire = rn.selection_4(np.array([[2, 7]]), np.array([[-0.2, 0.5]]))
    assert i4.shape == (1, 4)
    np.testing.assert_allclose(v4[0], [1.0, 0, 0, 0])
    assert i4[0, 0] == 7 and retire[0] == 0


def test_report_par_echantillons_reponse_connue():
    # deux échantillons, poids purs ; un sommet confondu avec l'un, un au milieu, un au quart
    ech = np.array([[0.0, 0, 0], [1.0, 0, 0]])
    e_idx = np.array([[0], [1]])
    e_val = np.array([[1.0], [1.0]])
    cibles = np.array([[0.0, 0, 0], [0.5, 0, 0], [0.25, 0, 0]])
    dense = rn.report_par_echantillons(cibles, ech, e_idx, e_val, nb_os=2, k=2)
    np.testing.assert_allclose(dense[0], [1.0, 0.0], atol=1e-6)
    np.testing.assert_allclose(dense[1], [0.5, 0.5], atol=1e-9)
    # distances 0.25 et 0.75 : poids inverses 4 et 4/3 -> 0.75 / 0.25
    np.testing.assert_allclose(dense[2], [0.75, 0.25], atol=1e-6)


def test_souder_regroupe_les_sommets_confondus_par_distance_reelle():
    p = np.array([[0, 0, 0], [1e-9, 0, 0], [1, 0, 0], [1, 0, 0], [2, 0, 0]], dtype=np.float64)
    u, e = rn.souder(p, 1e-6)
    assert len(u) == 3
    assert e[0] == e[1] and e[2] == e[3] and len({e[0], e[2], e[4]}) == 3


def test_propagation_suit_la_surface_et_non_l_espace():
    # deux bandes parallèles proches (0.05) mais disjointes ; la bande A porte l'os 0, B l'os 1.
    # Un sommet de A sans poids, plus proche de B dans l'espace : il doit recevoir l'os 0 (sa surface).
    xs = np.linspace(0, 1, 11)
    a = np.stack([xs, np.zeros(11), np.zeros(11)], 1)
    a2 = a + [0, 0.2, 0]
    b = a + [0, -0.05, 0]
    b2 = b + [0, -0.2, 0]
    pts = np.concatenate([a, a2, b, b2])
    f = []
    for base, haut in ((0, 11), (22, 33)):
        for i in range(10):
            f += [[base + i, base + i + 1, haut + i], [base + i + 1, haut + i + 1, haut + i]]
    f = np.array(f)
    idx = np.zeros((44, 4), dtype=np.int64)
    val = np.zeros((44, 4))
    idx[:22, 0], val[:22, 0] = 0, 1.0
    idx[22:, 0], val[22:, 0] = 1, 1.0
    pondere = np.ones(44, bool)
    pondere[5] = False                         # sommet de A, à 0.05 de B
    val[5] = 0
    i2, v2, bilan = rn.propager_poids(pts, f, idx, val, pondere)
    assert i2[5, 0] == 0 and v2[5, 0] == 1.0
    assert bilan == {"sans_poids": 1, "par_la_surface": 1, "par_l_espace": 0}


def test_propagation_d_une_piece_sans_aucun_poids_par_l_espace():
    pts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [5, 0, 0], [6, 0, 0], [5, 1, 0]], dtype=np.float64)
    f = np.array([[0, 1, 2], [3, 4, 5]])
    idx = np.zeros((6, 4), dtype=np.int64)
    val = np.zeros((6, 4))
    val[:3, 0] = 1.0
    idx[:3, 0] = 2
    pondere = np.array([1, 1, 1, 0, 0, 0], bool)
    i2, v2, bilan = rn.propager_poids(pts, f, idx, val, pondere)
    assert np.all(i2[3:, 0] == 2) and np.all(v2[3:, 0] == 1.0)
    assert bilan["par_l_espace"] == 3


def test_reperes_des_os_y_le_long_de_l_os_et_orthonormes():
    art = np.array([[0, 0, 0], [0, 0, 1.0], [1.0, 0, 1.0]])
    W = rn.reperes_des_os(art, np.array([-1, 0, 1]))
    for w in W:
        np.testing.assert_allclose(w[:3, :3] @ w[:3, :3].T, np.eye(3), atol=1e-12)
        assert np.linalg.det(w[:3, :3]) > 0
    np.testing.assert_allclose(W[0][:3, 1], [0, 0, 1], atol=1e-12)   # vers son enfant
    np.testing.assert_allclose(W[2][:3, 1], [1, 0, 0], atol=1e-12)   # feuille : prolonge l'os parent


# ------------------------------------------------------------------------------------------------------------
# De bout en bout avec le faux moteur
# ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("report", ["echantillons", "champ"])
def test_rigger_garde_le_maillage_et_rend_les_poids_attendus(tmp_path, moteur_factice, report):
    # le faux moteur place un échantillon sur chaque sommet soudé : les deux reports ont la même réponse
    src = tmp_path / "colonne.glb"
    ecrire_glb(src, [_colonne()])
    out = tmp_path / "sortie" / "colonne_rig.glb"
    r = rn.rigger(src, out, report=report, **moteur_factice())
    assert r["ok"], r.get("motif")
    assert r["conservation"]["intact"]
    g0, b0, p0 = _lire_peau(src)
    g, b, prim = _lire_peau(out)
    # même maillage, octet par octet
    for k in ("POSITION", "TEXCOORD_0"):
        np.testing.assert_array_equal(rn.accesseur(g0, b0, p0[0]["attributes"][k]),
                                      rn.accesseur(g, b, prim[0]["attributes"][k]))
    np.testing.assert_array_equal(rn.accesseur(g0, b0, p0[0]["indices"]), rn.accesseur(g, b, prim[0]["indices"]))
    assert g["materials"] == g0["materials"] and g["textures"] == g0["textures"]
    vue = g["bufferViews"][g["images"][0]["bufferView"]]
    assert b[vue["byteOffset"]: vue["byteOffset"] + vue["byteLength"]] == PNG_1x1

    v = rn.accesseur(g, b, prim[0]["attributes"]["POSITION"]).astype(np.float64)
    jt = rn.accesseur(g, b, prim[0]["attributes"]["JOINTS_0"]).astype(np.int64)
    wt = rn.accesseur(g, b, prim[0]["attributes"]["WEIGHTS_0"]).astype(np.float64)
    assert jt.shape[1] == 4 and wt.shape[1] == 4
    np.testing.assert_allclose(wt.sum(1), 1.0, atol=1e-6)
    # réponse connue : 6 poids bruts, garder les 4 plus forts, renormaliser
    y = v[:, 1]
    brut = np.stack([1 - y, y, 0.5 * y * (1 - y), np.full_like(y, 0.01), np.full_like(y, 0.02),
                     np.full_like(y, 0.03)], 1)
    attendu = np.zeros_like(brut)
    ordre = np.argsort(-brut, axis=1, kind="stable")[:, :4]
    np.put_along_axis(attendu, ordre, np.take_along_axis(brut, ordre, 1), 1)
    attendu /= attendu.sum(1, keepdims=True)
    obtenu = np.zeros_like(brut)
    np.add.at(obtenu, (np.repeat(np.arange(len(v)), 4), jt.reshape(-1)), wt.reshape(-1))
    np.testing.assert_allclose(obtenu, attendu, atol=1e-5)
    # squelette : 6 os, une peau, G·IBM = identité au repos (maillage à l'origine)
    assert len(g["skins"]) == 1 and len(g["skins"][0]["joints"]) == 6
    assert [g["nodes"][j]["name"] for j in g["skins"][0]["joints"]] == [f"os{k}" for k in range(6)]
    ibm = rn.accesseur(g, b, g["skins"][0]["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
    monde = rn._repere_monde(g)
    for k, j in enumerate(g["skins"][0]["joints"]):
        np.testing.assert_allclose(monde[j] @ ibm[k], np.eye(4), atol=1e-5)
        np.testing.assert_allclose(monde[j][:3, 3], [0, k / 5.0, 0], atol=1e-6)
    assert r["troncature_4_influences"]["masse_retiree_max"] > 0


def test_sommets_confondus_portent_les_memes_poids(tmp_path, moteur_factice):
    src = tmp_path / "colonne.glb"
    ecrire_glb(src, [_colonne()])
    out = tmp_path / "colonne_rig.glb"
    # le faux moteur ne voit QUE les sommets soudés : il ne peut pas donner deux poids à une couture,
    # c'est le module qui doit les recopier sur chaque doublon
    r = rn.rigger(src, out, **moteur_factice())
    assert r["ok"], r.get("motif")
    assert r["maillage"]["sommets"] > r["maillage"]["sommets_soudes"]
    g, b, prim = _lire_peau(out)
    v = rn.accesseur(g, b, prim[0]["attributes"]["POSITION"])
    jt = rn.accesseur(g, b, prim[0]["attributes"]["JOINTS_0"])
    wt = rn.accesseur(g, b, prim[0]["attributes"]["WEIGHTS_0"])
    _, etiquette = rn.souder(v.astype(np.float64), 1e-9)
    doublons = 0
    for e in np.unique(etiquette):
        membres = np.flatnonzero(etiquette == e)
        if len(membres) > 1:
            doublons += 1
            assert np.all(jt[membres] == jt[membres[0]])
            assert np.all(wt[membres] == wt[membres[0]])
    assert doublons == 9   # une couture de 9 anneaux


def test_sommets_sans_poids_propages_le_long_de_la_surface(tmp_path, moteur_factice):
    src = tmp_path / "colonne.glb"
    ecrire_glb(src, [_colonne()])
    out = tmp_path / "colonne_rig.glb"
    r = rn.rigger(src, out, **moteur_factice(seuil=-0.09))
    assert r["ok"], r.get("motif")
    assert r["sommets_sans_poids"]["sans_poids"] > 0
    assert r["sommets_sans_poids"]["par_la_surface"] == r["sommets_sans_poids"]["sans_poids"]
    g, b, prim = _lire_peau(out)
    wt = rn.accesseur(g, b, prim[0]["attributes"]["WEIGHTS_0"])
    np.testing.assert_allclose(wt.sum(1), 1.0, atol=1e-6)


def test_ancienne_peau_remplacee_maillage_intact(tmp_path, moteur_factice):
    src = tmp_path / "vieux.glb"
    ecrire_glb(src, [_colonne(), _colonne(decalage=(0, 0, 1.0))], ancienne_peau=True)
    out = tmp_path / "neuf.glb"
    r = rn.rigger(src, out, **moteur_factice(mode="zone"))
    assert r["ok"], r.get("motif")
    g, b, prim = _lire_peau(out)
    noms = [n.get("name") for n in g["nodes"]]
    assert "vieil_os0" not in noms and "vieil_os1" not in noms
    assert r["squelette"]["noeuds_retires"] == 2
    assert len(g["skins"]) == 1 and g["nodes"][[i for i, n in enumerate(g["nodes"]) if "mesh" in n][0]]["skin"] == 0
    for p in prim:
        assert set(p["attributes"]) == {"POSITION", "TEXCOORD_0", "JOINTS_0", "WEIGHTS_0"}
    # la deuxième pièce (z > 0.5) est entièrement portée par l'os 5
    v = rn.accesseur(g, b, prim[1]["attributes"]["POSITION"])
    jt = rn.accesseur(g, b, prim[1]["attributes"]["JOINTS_0"])
    wt = rn.accesseur(g, b, prim[1]["attributes"]["WEIGHTS_0"])
    assert np.all(v[:, 2] > 0.5) and np.all(jt[:, 0] == 5) and np.allclose(wt[:, 0], 1.0)
    assert r["conservation"]["intact"]


# ------------------------------------------------------------------------------------------------------------
# Rapports d'échec : jamais d'exception
# ------------------------------------------------------------------------------------------------------------

def test_fichier_source_absent(tmp_path, moteur_factice):
    r = rn.rigger(tmp_path / "rien.glb", tmp_path / "o.glb", **moteur_factice())
    assert r["ok"] is False and "absent" in r["motif"]


def test_fichier_illisible(tmp_path, moteur_factice):
    f = tmp_path / "faux.glb"
    f.write_bytes(b"ceci n'est pas un glb")
    r = rn.rigger(f, tmp_path / "o.glb", **moteur_factice())
    assert r["ok"] is False and "GLB" in r["motif"]
    assert not (tmp_path / "o.glb").exists()


def test_moteur_absent(tmp_path):
    src = tmp_path / "c.glb"
    ecrire_glb(src, [_colonne()])
    r = rn.rigger(src, tmp_path / "o.glb", python_moteur=tmp_path / "pas_de_python")
    assert r["ok"] is False and "environnement du moteur absent" in r["motif"]
    r = rn.rigger(src, tmp_path / "o.glb", python_moteur=sys.executable, racine_moteur=tmp_path / "pas_de_copie")
    assert r["ok"] is False and "SkinTokens incomplète" in r["motif"]


def test_moteur_qui_plante_ou_qui_depasse_le_delai(tmp_path, moteur_factice):
    src = tmp_path / "c.glb"
    ecrire_glb(src, [_colonne()])
    r = rn.rigger(src, tmp_path / "o.glb", **moteur_factice(mode="plante"))
    assert r["ok"] is False and "code 3" in r["motif"]
    r = rn.rigger(src, tmp_path / "o2.glb", delai_s=2, **moteur_factice(mode="dort"))
    assert r["ok"] is False and "délai dépassé" in r["motif"]
    assert not (tmp_path / "o.glb").exists() and not (tmp_path / "o2.glb").exists()
