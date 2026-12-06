"""atlas_8k : nouvel atlas d'un seul tenant, mêmes couleurs aux mêmes points de la surface, normales conservées."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np

import atlas_8k
import normales_cuites as nc

_spec = importlib.util.spec_from_file_location("_fab_atlas", Path(__file__).with_name("test_juge_3d_texture.py"))
_fab = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fab)

COTE = 128


def _degrade() -> np.ndarray:
    """Image lisse (le double échantillonnage bilinéaire y est presque exact)."""
    y, x = np.mgrid[0:COTE, 0:COTE] / (COTE - 1)
    img = np.zeros((COTE, COTE, 4), np.uint8)
    img[..., 0] = np.rint(40 + 180 * x)
    img[..., 1] = np.rint(30 + 200 * y)
    img[..., 2] = np.rint(120 + 100 * np.sin(3 * x + 2 * y))
    img[..., 3] = 255
    return img


def _plan_en_soupe(chemin: Path, materiau: dict, images: list[np.ndarray]) -> Path:
    """Plan de 8×8 quadrilatères où chaque triangle est son propre îlot (atlas éclaté, comme TRELLIS.2), îlots
    posés sur 40 % du côté seulement."""
    pos, uv, faces = _fab._plan(1.0, 1.0, u=(0.0, 0.4), v=(0.0, 0.4), n=8)
    prim = _fab._primitive(pos, uv, faces, soupe=True)
    return _fab._glb(chemin, [prim], materiaux=[materiau], images=images)


def _lire(chemin: Path):
    from monde import glb_lecture

    gltf, binaire = glb_lecture.lire(chemin)
    prim = gltf["meshes"][0]["primitives"][0]
    a = prim["attributes"]
    s = glb_lecture.accesseur(gltf, binaire, a["POSITION"]).astype(np.float64)
    uv = glb_lecture.accesseur(gltf, binaire, a["TEXCOORD_0"])[:, :2].astype(np.float64)
    f = (glb_lecture.accesseur(gltf, binaire, prim["indices"]).astype(np.int64).reshape(-1, 3)
         if "indices" in prim else np.arange(len(s)).reshape(-1, 3))
    t = glb_lecture.accesseur(gltf, binaire, a["TANGENT"]).astype(np.float64) if "TANGENT" in a else None
    images = [atlas_8k._image(gltf, binaire, i) for i in range(len(gltf["images"]))]
    return s, uv, f, t, images


def _points(s, f, n=400, graine=1):
    """Points de la surface (positions 3D) tirés au hasard, loin des bords des faces."""
    rng = np.random.default_rng(graine)
    face = rng.integers(0, len(f), n)
    b = rng.dirichlet((4, 4, 4), n)
    return (b[:, :, None] * s[f[face]]).sum(axis=1)


def _uv_au_point(s, uv, f, p):
    """UV du point 3D `p` sur un plan z = 0 : face qui le contient, barycentriques."""
    tri = s[f][:, :, :2]
    sortie = np.full((len(p), 2), np.nan)
    for k, q in enumerate(p[:, :2]):
        v0, v1, v2 = tri[:, 0], tri[:, 1], tri[:, 2]
        d = (v1[:, 1] - v2[:, 1]) * (v0[:, 0] - v2[:, 0]) + (v2[:, 0] - v1[:, 0]) * (v0[:, 1] - v2[:, 1])
        l0 = ((v1[:, 1] - v2[:, 1]) * (q[0] - v2[:, 0]) + (v2[:, 0] - v1[:, 0]) * (q[1] - v2[:, 1])) / d
        l1 = ((v2[:, 1] - v0[:, 1]) * (q[0] - v2[:, 0]) + (v0[:, 0] - v2[:, 0]) * (q[1] - v2[:, 1])) / d
        l2 = 1 - l0 - l1
        i = int(np.argmax(np.minimum(np.minimum(l0, l1), l2)))
        sortie[k] = l0[i] * uv[f[i, 0]] + l1[i] * uv[f[i, 1]] + l2[i] * uv[f[i, 2]]
    return sortie


def test_la_couleur_reste_au_meme_point_et_l_atlas_est_d_un_seul_tenant(tmp_path):
    entree = _plan_en_soupe(tmp_path / "e.glb", _fab._couleur(metallicFactor=0.0), [_degrade()])
    r = atlas_8k.refaire(entree, tmp_path / "s.glb", resolution=256)
    assert r["ecrit"], r
    g = r["groupes"][0]
    # Les 128 triangles éclatés redeviennent un îlot (le plan est d'un seul tenant une fois soudé).
    assert g["depliage"]["iles"] == 1, g
    assert g["densite"]["gain_lineaire"] > 1.5, g
    s0, uv0, f0, _, im0 = _lire(entree)
    s1, uv1, f1, _, im1 = _lire(tmp_path / "s.glb")
    assert len(f1) == len(f0)
    p = _points(s0, f0)
    avant = atlas_8k._echantillonner(im0[0], _uv_au_point(s0, uv0, f0, p))[:, :3]
    apres = atlas_8k._echantillonner(im1[0], _uv_au_point(s1, uv1, f1, p))[:, :3]
    assert np.abs(avant - apres).mean() < 2.0, np.abs(avant - apres).mean()


def test_les_normales_en_espace_objet_sont_conservees(tmp_path):
    n_ts = np.array([0.45, -0.25, 0.0])
    n_ts[2] = np.sqrt(1 - (n_ts[:2] ** 2).sum())
    carte = np.zeros((COTE, COTE, 3), np.uint8)
    carte[:] = nc.coder(n_ts[None])[0]
    mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0},
           "normalTexture": {"index": 1}}
    entree = _plan_en_soupe(tmp_path / "e.glb", mat, [_degrade(), carte])
    r = atlas_8k.refaire(entree, tmp_path / "s.glb", resolution=256)
    assert r["ecrit"], r
    s0, uv0, f0, _, _ = _lire(entree)
    s1, uv1, f1, t1, im1 = _lire(tmp_path / "s.glb")
    assert t1 is not None
    # Normale objet attendue : celle de l'ancienne carte dans l'ancien repère (tangentes reconstruites comme le
    # ferait un lecteur glTF à partir des anciennes UV).
    n0 = np.tile([0.0, 0.0, 1.0], (len(s0), 1))
    t0 = nc.repere_tangent(s0, f0, uv0, n0)[0]
    tt = t0[0, :3] / np.linalg.norm(t0[0, :3])
    attendu = n_ts[0] * tt + n_ts[1] * np.cross([0.0, 0.0, 1.0], tt) * t0[0, 3] + n_ts[2] * np.array([0, 0, 1.0])
    p = _points(s1, f1, n=100)
    lu = nc.decoder(atlas_8k._echantillonner(im1[1], _uv_au_point(s1, uv1, f1, p))[:, :3])
    # Repère du nouvel atlas (tangente du fichier, normale +Z) : l'îlot peut avoir tourné.
    t = t1[0, :3] / np.linalg.norm(t1[0, :3])
    n = np.array([0.0, 0.0, 1.0])
    b = np.cross(n, t) * t1[0, 3]
    objet = lu[:, :1] * t + lu[:, 1:2] * b + lu[:, 2:3] * n
    assert np.degrees(np.arccos(np.clip(objet @ attendu, -1, 1))).max() < 3.0


def _avec_primitive_vide(chemin: Path, aussi_un_plan: bool) -> Path:
    pos, uv, faces = _fab._plan(1.0, 1.0, u=(0.0, 0.4), v=(0.0, 0.4), n=8)
    vide = _fab._primitive(pos[:3], uv[:3], np.zeros((0, 3), np.int64))
    prims = [vide] + ([_fab._primitive(pos, uv, faces, soupe=True)] if aussi_un_plan else [])
    mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0}}
    return _fab._glb(chemin, prims, materiaux=[mat], images=[_degrade()])


def test_une_primitive_sans_face_est_laissee_sans_erreur(tmp_path):
    """Le sol vide d'une scène (0 indice, 06/12/2026) : xatlas refusait l'atlas (« No meshes »), le banc perdait le
    sujet. Il est laissé avec son motif ; seule, il n'y a rien à refaire et aucun fichier n'est écrit."""
    seule = atlas_8k.refaire(_avec_primitive_vide(tmp_path / "vide.glb", False), tmp_path / "s1.glb", resolution=256)
    assert seule["motif"] == "aucune primitive texturée à refaire"
    assert [l["motif"] for l in seule["laisses"]] == ["aucune face"] and not (tmp_path / "s1.glb").exists()
    avec = atlas_8k.refaire(_avec_primitive_vide(tmp_path / "mixte.glb", True), tmp_path / "s2.glb", resolution=256)
    assert [l["motif"] for l in avec["laisses"]] == ["aucune face"]
    assert (tmp_path / "s2.glb").exists() and len(avec["groupes"]) == 1


def test_densite_uniforme_entre_materiaux(tmp_path):
    """Un petit objet ne reçoit pas un atlas aussi grand que le grand : même densité de texels, côté plus petit,
    jamais sous la taille de son ancienne image."""
    grand = _fab._primitive(*_fab._plan(1.0, 1.0, n=4), materiau=0, soupe=True)
    petit = _fab._primitive(*_fab._plan(0.25, 0.25, n=4, origine=(2.0, 0.0, 0.0)), materiau=1, soupe=True)
    entree = _fab._glb(tmp_path / "e.glb", [grand, petit],
                       materiaux=[_fab._couleur(0, metallicFactor=0.0), _fab._couleur(1, metallicFactor=0.0)],
                       images=[_degrade(), _degrade()[:64, :64].copy()])
    r = atlas_8k.refaire(entree, tmp_path / "s.glb", resolution=1024)
    assert r["ecrit"], r
    cotes = sorted(g["cote"] for g in r["groupes"])
    # Rapport des aires 1/16 → côté 1024 × 1/4 = 256 (au-dessus de l'ancienne image de 64).
    assert cotes == [256, 1024], cotes
    d = [g["densite"]["nouvelle_texels_par_unite"] for g in r["groupes"]]
    assert max(d) / min(d) < 1.6, d


def test_texture_repetee_laissee_telle_quelle(tmp_path):
    """Un sol dont la texture se répète (UV jusqu'à 4) n'est pas redéplié : un atlas sans répétition y perdrait
    de la densité."""
    pos, uv, faces = _fab._plan(4.0, 4.0, u=(0.0, 4.0), v=(0.0, 4.0), n=4)
    entree = _fab._glb(tmp_path / "e.glb", [_fab._primitive(pos, uv, faces)],
                       materiaux=[_fab._couleur(metallicFactor=0.0)], images=[_degrade()])
    r = atlas_8k.refaire(entree, tmp_path / "s.glb", resolution=256)
    assert not r["groupes"]
    assert r["laisses"] and r["laisses"][0]["motif"].startswith("texture répétée"), r


def test_uv_hors_de_l_unite_sans_repetition_reste_refaites(tmp_path):
    """Des UV centrées sur 0 (de −0,5 à 0,5 : une seule période, décalée) ne sont pas une texture répétée : le
    groupe gagne en densité et doit être refait (intérieur du banc 20261128 : 51 primitives sur 57 ainsi, écartées
    à tort par un critère de forme des UV, 06/12/2026)."""
    pos, uv, faces = _fab._plan(1.0, 1.0, u=(-0.5, 0.5), v=(-0.5, 0.5), n=4)
    entree = _fab._glb(tmp_path / "e.glb", [_fab._primitive(pos, uv, faces)],
                       materiaux=[_fab._couleur(metallicFactor=0.0)], images=[_degrade()[:64, :64].copy()])
    r = atlas_8k.refaire(entree, tmp_path / "s.glb", resolution=256)
    assert r.get("ecrit") and r["groupes"], r
    assert r["groupes"][0]["densite"]["gain_lineaire"] > 1.0
