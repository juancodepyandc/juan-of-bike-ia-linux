"""Contre-expertise de `juge_3d.matiere` : chaque test ci-dessous échoue tant que le défaut qu'il nomme existe.

Le contradicteur n'écrit pas l'instrument : il construit des GLB à réponse connue (écrits octet par octet, comme
dans `test_juge_3d_matiere.py`, sans réseau ni carte graphique) et exige ce qu'un instrument juste devrait dire.
Chaque défaut a son jumeau « témoin » : la même construction, corrigée, que l'instrument traite déjà bien, pour que
l'échec du test porte bien sur le défaut et non sur le montage.

Défauts visés :
  D1  une carte de flux qui fait défiler une image sans motif (unie, ou invariante le long du défilement) est jugée
      « matière animée » : rien ne bouge à l'écran.
  D2  aucun seuil de vitesse : 1e-9 m/s est un écoulement.
  D3  aucun seuil d'évolution d'un volume : un seul octet qui vacille dans une cellule est un gaz qui bouge.
  D4  le saut n'est pas mesurable dès que le pas médian est nul : un liquide ou un gaz immobile qui change d'état
      d'un coup n'a « pas de saut » (None), alors que c'est le saut le plus net possible.
  D5  l'écart à la gravité de la synthèse écarte les populations dont l'accélération ne pointe pas vers le bas : le
      jet sans pesanteur ou qui tombe vers le haut (le pire écart) disparaît de la synthèse que lit le verdict.
  D6  un liquide animé par son nœud (niveau d'eau qui monte, translation ou échelle) n'est jamais candidat : la
      branche « noeud » de `_liquide` est morte (le filtre de `mesurer` ne retient que morphing et peau).

Pistes soupçonnées puis écartées (tests verts, gardés comme garde-fous) : D7 une texture introuvable est dite par un
motif qui nomme la texture ; D8 trois pistons sans naissance ne nourrissent pas l'écart à la gravité ; D9 un nœud hors
de la scène n'est pas compté comme matière animée.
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
TRANSMISSION = {"extensions": {"KHR_materials_transmission": {"transmissionFactor": 1.0}}}


# --------------------------------------------------------------------------- écriture d'un GLB (indépendante)

class _Glb:
    def __init__(self) -> None:
        self.binaire = bytearray()
        self.vues, self.accesseurs, self.noeuds, self.maillages = [], [], [], []
        self.materiaux, self.textures, self.images, self.animations = [], [], [], []

    def octets(self, donnees: bytes) -> int:
        while len(self.binaire) % 4:
            self.binaire.append(0)
        self.vues.append({"buffer": 0, "byteOffset": len(self.binaire), "byteLength": len(donnees)})
        self.binaire.extend(donnees)
        return len(self.vues) - 1

    def tableau(self, valeurs, type_acc: str, composante: int = 5126, bornes: bool = False) -> int:
        dtype = {5126: np.float32, 5125: np.uint32}[composante]
        t = np.ascontiguousarray(np.asarray(valeurs, dtype=dtype))
        vue = self.octets(t.tobytes())
        n = len(t) if t.ndim > 1 or type_acc == "SCALAR" else 1
        acc = {"bufferView": vue, "componentType": composante, "count": int(n), "type": type_acc}
        if bornes:
            plat = t.reshape(int(n), -1)
            acc["min"], acc["max"] = plat.min(axis=0).tolist(), plat.max(axis=0).tolist()
        self.accesseurs.append(acc)
        return len(self.accesseurs) - 1

    def texture(self, image: np.ndarray) -> int:
        from PIL import Image
        tampon = io.BytesIO()
        Image.fromarray(image.astype(np.uint8), "RGB").save(tampon, format="PNG")
        self.images.append({"bufferView": self.octets(tampon.getvalue()), "mimeType": "image/png"})
        self.textures.append({"source": len(self.images) - 1})
        return len(self.textures) - 1

    def materiau(self, **champs) -> int:
        self.materiaux.append(champs)
        return len(self.materiaux) - 1

    def maillage(self, sommets, faces, materiau=None, uv=None, cibles=None) -> int:
        prim = {"attributes": {"POSITION": self.tableau(sommets, "VEC3", bornes=True)},
                "indices": self.tableau(np.asarray(faces).reshape(-1), "SCALAR", 5125)}
        if uv is not None:
            prim["attributes"]["TEXCOORD_0"] = self.tableau(uv, "VEC2")
        if materiau is not None:
            prim["material"] = materiau
        maillage = {"primitives": [prim]}
        if cibles:
            prim["targets"] = [{"POSITION": self.tableau(c, "VEC3", bornes=True)} for c in cibles]
            maillage["weights"] = [0.0] * len(cibles)
        self.maillages.append(maillage)
        return len(self.maillages) - 1

    def noeud(self, **champs) -> int:
        self.noeuds.append({k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in champs.items()})
        return len(self.noeuds) - 1

    def animation(self, canaux, nom: str = "clip") -> None:
        anim = {"name": nom, "channels": [], "samplers": []}
        for noeud, chemin, instants, valeurs in canaux:
            valeurs = np.asarray(valeurs, np.float64)
            sortie = self.tableau(valeurs.reshape(-1) if chemin == "weights" else valeurs.reshape(len(instants), -1),
                                  "SCALAR" if chemin == "weights" else "VEC3")
            anim["samplers"].append({"input": self.tableau(instants, "SCALAR", bornes=True), "output": sortie,
                                     "interpolation": "LINEAR"})
            anim["channels"].append({"sampler": len(anim["samplers"]) - 1, "target": {"node": noeud, "path": chemin}})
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


def _pave(dx, dy, dz, centre=(0.0, 0.0, 0.0)):
    x, y, z = dx / 2, dy / 2, dz / 2
    s = np.array([[-x, -y, -z], [x, -y, -z], [x, y, -z], [-x, y, -z],
                  [-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z]]) + np.asarray(centre)
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
         (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return s, np.asarray(f)


def _grille(n: int = 4):
    xs = np.linspace(0.0, 1.0, n + 1)
    X, Z = np.meshgrid(xs, xs, indexing="ij")
    s = np.stack([X.ravel(), np.zeros(X.size), Z.ravel()], axis=1)
    f = []
    for i in range(n):
        for j in range(n):
            a, b, c, d = i * (n + 1) + j, (i + 1) * (n + 1) + j, (i + 1) * (n + 1) + j + 1, i * (n + 1) + j + 1
            f += [(a, c, b), (a, d, c)]
    return s, np.asarray(f)


def _mesurer(chemin: Path) -> dict:
    rapport = matiere.mesurer(chemin)
    assert rapport["mesurable"], rapport.get("motif")
    json.dumps(rapport)
    return rapport


# --------------------------------------------------------------------------- D1, D2, D7 : cartes de flux

def _image(forme: str) -> np.ndarray:
    """16 × 16 pixels saturés (le masque des deux phases les laisse passer). Rangée = v, colonne = u."""
    img = np.zeros((16, 16, 3))
    img[...] = (40, 90, 200)
    if forme == "unie":
        return img
    bande = (np.arange(16) // 2) % 2 == 0
    if forme == "bandes_rangees":                 # varie avec v : défiler le long de v déplace des bandes
        img[bande, :, :] = (220, 60, 30)
    elif forme == "bandes_colonnes":              # varie avec u seulement : invariante le long de v
        img[:, bande, :] = (220, 60, 30)
    return img


def _paroi(chemin: Path, flux: dict, image: np.ndarray | None, indice_texture: int | None = None) -> Path:
    """Paroi verticale de 1 m × 1 m (plan x, y) ; u = x, v = 1 − y. L'image est rangée ou absente."""
    glb = _Glb()
    s, f = _grille(4)
    s = s[:, [0, 2, 1]]
    f = f[:, [0, 2, 1]]
    uv = np.stack([s[:, 0], 1.0 - s[:, 1]], axis=1)
    champs = {"name": "paroi", "extras": {"aurora_flow": flux}}
    if image is not None:
        champs["pbrMetallicRoughness"] = {"baseColorTexture": {"index": glb.texture(image)}}
    elif indice_texture is not None:
        champs["pbrMetallicRoughness"] = {"baseColorTexture": {"index": indice_texture}}
    m = glb.materiau(**champs)
    glb.noeud(mesh=glb.maillage(s, f, materiau=m, uv=uv))
    return glb.ecrire(chemin)


def _flux(vitesse_uv, continu=True):
    base = {"schema": matiere.SCHEMA_ECOULEMENT, "direction": [0.0, -1.0], "vitesse": 1.0}
    if continu:
        return {**base, "defilement": "continu", "masque": "aucun", "vitesse_uv": vitesse_uv}
    return {**base, "defilement": "deux_phases"}


def test_temoin_motif_le_long_du_defilement_est_une_matiere_animee(tmp_path):
    """Témoin de D1 : des bandes qui varient avec v, défilées le long de v, se voient bouger."""
    r = _mesurer(_paroi(tmp_path / "bandes.glb", _flux(0.5), _image("bandes_rangees")))
    assert r["synthese"]["matiere_animee"] is True


@pytest.mark.parametrize("forme,continu", [("unie", True), ("bandes_colonnes", True), ("unie", False)])
def test_defiler_une_image_sans_motif_n_est_pas_une_matiere_animee(tmp_path, forme, continu):
    """D1 : faire défiler une image unie (ou invariante le long de la direction) ne change aucun pixel.

    L'instrument ne regarde que la vitesse du Jacobien et le masque de saturation : il ne lit jamais le contraste
    de l'image le long du défilement. Un écoulement « actif » sur une texture sans relief est un faux succès : le
    fichier est, à l'écran, figé. (Les tests de l'écrivain emploient eux-mêmes une image unie.)"""
    flux = _flux(0.5) if continu else _flux(0.0, continu=False)
    r = _mesurer(_paroi(tmp_path / "sans_motif.glb", flux, _image(forme)))
    assert r["synthese"]["matiere_animee"] is False, r["formes"]["ecoulements"][0].get("part_qui_defile")


def test_vitesse_infime_n_est_pas_un_ecoulement(tmp_path):
    """D2 : 1e-9 m/s est « non nul » pour l'instrument (`vitesse > 0`) ; un seuil de vitesse est absent."""
    r = _mesurer(_paroi(tmp_path / "infime.glb", _flux(1e-9), _image("bandes_rangees")))
    e = r["formes"]["ecoulements"][0]
    assert e["vitesse_m_s"]["p50"] < 1e-6
    assert r["synthese"]["matiere_animee"] is False


def test_texture_introuvable_est_dite_par_un_motif_lisible(tmp_path):
    """Garde-fou (piste D7 écartée) : « baseColorTexture.index » vers une texture inexistante. Le résultat est bien non animé, mais par une
    exception avalée : pas de bloc « visualiseur », et pour motif « IndexError: list index out of range » au lieu de
    « la texture 7 n'existe pas ». Un instrument qui ne peut pas conclure doit dire pourquoi, en termes de fichier."""
    r = _mesurer(_paroi(tmp_path / "texture_fantome.glb", _flux(0.5), None, indice_texture=7))
    e = r["formes"]["ecoulements"][0]
    assert r["synthese"]["matiere_animee"] is False
    motif = " ".join([str(e.get("motif", ""))] + list((e.get("visualiseur") or {}).get("motifs", [])))
    assert "texture" in motif.lower(), motif


# --------------------------------------------------------------------------- D3, D4 : volumes

def _volume(chemin: Path, images_q: list[np.ndarray], dims=(11, 20, 11)) -> Path:
    glb = _Glb()
    s, f = _pave(0.2, 0.1, 0.2, centre=(0.0, -0.05, 0.0))
    glb.noeud(mesh=glb.maillage(s, f))
    nx, ny, nz = dims
    flux, dec = bytearray(), [0]
    for q in images_q:
        flux.extend(zlib.compress(q.astype(np.uint8).tobytes()))
        dec.append(len(flux))
    vue = glb.octets(bytes(flux))
    glb.noeud(extras={"aurora_volume": {
        "schema": matiere.SCHEMA_VOLUME, "milieu": "fumee", "nature": "gaz", "dims": list(dims),
        "boite": {"min": [-0.55, 0.0, -0.55], "max": [0.55, 2.0, 0.55]}, "canaux": ["densite"], "fps": 12,
        "images": len(images_q), "decalages": dec, "bufferView": vue, "optique": {}}})
    return glb.ecrire(chemin)


def _panache(haut: float, dims=(11, 20, 11)) -> np.ndarray:
    nx, ny, nz = dims
    xs = -0.55 + (np.arange(nx) + 0.5) * 1.1 / nx
    ys = (np.arange(ny) + 0.5) * 2.0 / ny
    zs = -0.55 + (np.arange(nz) + 0.5) * 1.1 / nz
    Z, Y, X = np.meshgrid(zs, ys, xs, indexing="ij")
    largeur = 0.06 + 0.1 * Y
    rho = np.exp(-((X ** 2 + Z ** 2) / (2 * largeur ** 2))) * (Y <= haut) * np.exp(-Y / 3.0)
    return np.round(np.sqrt(np.clip(rho, 0.0, 1.0)) * 255).astype(np.uint8)[..., None]


def test_temoin_volume_qui_monte_est_une_matiere_animee(tmp_path):
    images = [_panache(0.3 + 0.1 * k) for k in range(12)]
    assert _mesurer(_volume(tmp_path / "monte.glb", images))["synthese"]["matiere_animee"] is True


def test_un_octet_qui_vacille_n_est_pas_un_gaz_qui_bouge(tmp_path):
    """D3 : `fige = not any(rel > 0)`. Un octet qui change de 1/255 dans une cellule, une image sur deux, fait de
    ce volume « un gaz animé » : le seuil d'évolution est zéro, sans origine physique ni perceptive."""
    images = []
    for k in range(12):
        q = _panache(0.9).copy()
        q[5, 10, 5, 0] = np.uint8(min(255, int(q[5, 10, 5, 0]) + (k % 2)))
        images.append(q)
    r = _mesurer(_volume(tmp_path / "vacille.glb", images))
    assert r["synthese"]["matiere_animee"] is False, r["formes"]["volumes"][0]["evolution"]


def test_volume_fige_puis_change_d_un_coup_a_un_saut_mesure(tmp_path):
    """D4 (gaz) : six images identiques puis six autres identiques entre elles : le pas médian est nul, donc
    `saut` vaut None. Le saut le plus net possible (tout le changement en une image) est dit « sans saut »."""
    images = [_panache(0.5)] * 6 + [_panache(1.6)] * 6
    r = _mesurer(_volume(tmp_path / "bascule.glb", images))
    ev = r["formes"]["volumes"][0]["evolution"]
    assert ev["saut"] is not None and ev["saut"] > 5.0, ev
    assert r["synthese"]["volume"]["saut_max"] is not None


def test_liquide_immobile_puis_teleporte_a_un_saut_mesure(tmp_path):
    """D4 (liquide) : poids de morphing 0 jusqu'à t = 1 s, puis 1 en une image. Pas médian nul → saut None."""
    glb = _Glb()
    s, f = _grille(8)
    onde = np.zeros_like(s)
    onde[:, 1] = 0.05 * np.sin(2 * math.pi * s[:, 0])
    m = glb.materiau(name="nappe", **TRANSMISSION)
    n = glb.noeud(mesh=glb.maillage(s, f, materiau=m, cibles=[onde]))
    glb.animation([(n, "weights", [0.0, 1.0, 1.0 + 1 / 30, 2.0], [0.0, 0.0, 1.0, 1.0])])
    r = _mesurer(glb.ecrire(tmp_path / "teleporte.glb"))
    c = r["formes"]["liquides"][0]["clips"][0]
    assert c["fige"] is False
    assert c["continuite"]["saut"] is not None and c["continuite"]["saut"] > 5.0, c["continuite"]


# --------------------------------------------------------------------------- D5 : gouttes

def _jet(chemin: Path, pesanteur: float, gouttes: int = 6) -> Path:
    glb = _Glb()
    s, f = _pave(0.01, 0.01, 0.01)
    m = glb.maillage(s, f)
    instants = np.linspace(0.0, 1.0, 31)
    canaux = []
    for k in range(gouttes):
        a = 2 * math.pi * k / gouttes
        v = np.array([0.6 * math.cos(a), 3.0, 0.6 * math.sin(a)])
        p = v[None, :] * instants[:, None] + 0.5 * np.array([0.0, -pesanteur, 0.0])[None, :] * (instants ** 2)[:, None]
        canaux.append((glb.noeud(mesh=m), "translation", instants, p))
    glb.animation(canaux, nom="emission")
    return glb.ecrire(chemin)


def test_temoin_jet_sous_pesanteur_ecart_nul_dans_la_synthese(tmp_path):
    r = _mesurer(_jet(tmp_path / "g.glb", G))
    assert r["synthese"]["particules"]["ecart_a_la_gravite_max"] < 0.01


@pytest.mark.parametrize("pesanteur,ecart", [(-G, 2.0), (0.0, 1.0)])
def test_jet_qui_ne_tombe_pas_garde_son_ecart_dans_la_synthese(tmp_path, pesanteur, ecart):
    """D5 : `ecart_a_la_gravite_max` ne retient que les populations dont l'accélération médiane a un y négatif.
    Un jet qui tombe vers le haut (écart 2 g) ou sans pesanteur (écart 1 g) en est exclu : la synthèse dit None,
    et un contrôle « gouttes_sous_gravite » ne peut ni échouer ni conclure sur le pire cas qu'il doit attraper."""
    r = _mesurer(_jet(tmp_path / "pas_g.glb", pesanteur))
    dyn = r["formes"]["particules"][0]["dynamique"]
    assert dyn["ecart_a_la_gravite_de_l_acceleration_mediane"] == pytest.approx(ecart, abs=0.05)   # l'instrument sait
    synth = r["synthese"]["particules"]["ecart_a_la_gravite_max"]
    assert synth is not None and synth == pytest.approx(ecart, abs=0.05), "la synthèse le perd : %r" % (synth,)


# --------------------------------------------------------------------------- D6 : liquide animé par son nœud

def _niveau_qui_monte(chemin: Path, monte: bool) -> Path:
    """Dalle transparente de 1 × 0,1 × 1 m qui monte de 0 à 0,5 m en 2 s (translation du nœud) : un niveau d'eau."""
    glb = _Glb()
    s, f = _pave(1.0, 0.1, 1.0, centre=(0.0, 0.05, 0.0))
    m = glb.materiau(name="eau", **TRANSMISSION)
    n = glb.noeud(mesh=glb.maillage(s, f, materiau=m))
    instants = np.linspace(0.0, 2.0, 61)
    y = 0.5 * instants / 2.0 if monte else np.zeros_like(instants)
    glb.animation([(n, "translation", instants, np.stack([np.zeros_like(y), y, np.zeros_like(y)], axis=1))])
    return glb.ecrire(chemin)


def test_temoin_dalle_transparente_immobile_n_est_pas_animee(tmp_path):
    r = _mesurer(_niveau_qui_monte(tmp_path / "immobile.glb", monte=False))
    assert r["synthese"]["matiere_animee"] is False


def test_niveau_d_eau_qui_monte_par_le_noeud_est_un_liquide_anime(tmp_path):
    """D6 : une matière transparente qui se déplace de 0,5 m (la moitié de sa taille) par la translation de son
    nœud n'est pas candidate (`deformable` = morphing ou peau seulement), alors que `_liquide` écrit
    `pilotage: noeud`. Résultat : « aucune matière animée » sur un niveau qui monte."""
    r = _mesurer(_niveau_qui_monte(tmp_path / "monte.glb", monte=True))
    assert r["synthese"]["matiere_animee"] is True, r["synthese"].get("motif")
    assert r["synthese"]["formes_animees"] == ["liquide"]


# --------------------------------------------------------------------------- D8, D9 : ce que le visualiseur ne montre pas

def test_ecoulement_hors_de_la_scene_n_est_pas_montre(tmp_path):
    """Garde-fou (piste D9 écartée) : un nœud qui n'est sous aucune racine de la scène n'est pas affiché par un visualiseur glTF. Sa carte de
    flux ne défile donc nulle part ; l'instrument la compte pourtant comme matière animée."""
    glb = _Glb()
    s, f = _grille(4)
    s, f = s[:, [0, 2, 1]], f[:, [0, 2, 1]]
    uv = np.stack([s[:, 0], 1.0 - s[:, 1]], axis=1)
    m = glb.materiau(name="paroi", extras={"aurora_flow": _flux(0.5)},
                     pbrMetallicRoughness={"baseColorTexture": {"index": glb.texture(_image("bandes_rangees"))}})
    glb.noeud(mesh=glb.maillage(s, f, materiau=m, uv=uv))                       # nœud 0 : orphelin
    ps, pf = _pave(0.2, 0.2, 0.2)
    glb.noeud(mesh=glb.maillage(ps, pf))                                         # nœud 1 : la seule racine
    r = _mesurer(glb.ecrire(tmp_path / "orphelin.glb", racines=[1]))
    assert r["synthese"]["matiere_animee"] is False


def test_pistons_ne_sont_pas_juges_comme_des_gouttes(tmp_path):
    """Garde-fou (piste D8 écartée) : trois pistons qui coulissent d'avant en arrière (aucune naissance, aucune matière) forment une
    « population » : leur accélération sinusoïdale alimente `ecart_a_la_gravite_max`, que le contrôle décisif
    « gouttes_sous_gravite » lira : un fichier d'ingénierie sain échouerait sur la pesanteur."""
    glb = _Glb()
    s, f = _pave(0.01, 0.01, 0.01)
    m = glb.maillage(s, f)
    t = np.linspace(0.0, 2.0, 61)
    canaux = []
    for k in range(3):
        y = 0.1 * np.sin(2 * math.pi * t + k)
        canaux.append((glb.noeud(mesh=m), "translation", t, np.stack([np.full_like(t, 0.1 * k), y, np.zeros_like(t)],
                                                                      axis=1)))
    glb.animation(canaux, nom="pistons")
    r = _mesurer(glb.ecrire(tmp_path / "pistons.glb"))
    assert r["synthese"]["matiere_animee"] is False
    assert r["synthese"]["particules"]["ecart_a_la_gravite_max"] is None, r["synthese"]["particules"]


# --------------------------------------------------------------------------- vérification de la réparation (28/11/2026)
# Deux contre-exemples construits contre la réparation D4 et D5 : chacun échoue tant que le défaut qu'il nomme existe.
# Les deux étaient vrais avant la réparation sous une autre forme (saut mesuré ; pistons exclus par le hasard du signe) ;
# la réparation les a changés de sens sans les corriger.

def test_liquide_qui_saccade_garde_un_saut_mesure(tmp_path):
    """V1 (D4) : un liquide tenu presque immobile puis déplacé d'un grand pas une image sur trois (animation en
    escalier : un cran toutes les trois images). Avant la réparation, le saut valait 500 (grand pas / pas médian) ;
    le pas de référence max(médian, moyen) l'a ramené à 3 : le moyen est dominé par les grands pas eux-mêmes, un
    mouvement qui ne se fait que par à-coups n'a plus de saut. Le pas médian reste le bon pas typique tant qu'il est
    non nul ; le pas moyen ne doit servir que lorsque le médian est nul."""
    glb = _Glb()
    s, f = _grille(8)
    onde = np.zeros_like(s)
    onde[:, 1] = 0.05 * np.sin(2 * math.pi * s[:, 0])
    m = glb.materiau(name="nappe", **TRANSMISSION)
    n = glb.noeud(mesh=glb.maillage(s, f, materiau=m, cibles=[onde]))
    instants = np.linspace(0.0, 2.0, 61)
    pas = [0.5 if k % 3 == 0 else 0.001 for k in range(60)]
    poids = np.cumsum([0.0] + pas)
    glb.animation([(n, "weights", instants, poids / poids.max())])
    c = _mesurer(glb.ecrire(tmp_path / "saccade.glb"))["formes"]["liquides"][0]["clips"][0]
    assert c["fige"] is False
    assert c["continuite"]["saut"] is not None and c["continuite"]["saut"] > 5.0, c["continuite"]


def test_petits_oscillateurs_ne_sont_pas_des_vols_libres(tmp_path):
    """V2 (D5) : quatre pièces qui oscillent sur une course de 1,2 fois leur diamètre, cinq fois par seconde (une
    course plus petite que le diamètre n'est jamais comptée comme un retournement, qui exige plus que le diamètre).
    Elles parcourent plus de deux diamètres, donc forment une « population » ; aucune n'est en chute libre. Avant la
    réparation elles étaient écartées par le hasard du signe de l'accélération ; la loi « balistique » les prend
    maintenant pour des vols libres et l'écart à la gravité de la synthèse (1 g) fait échouer un fichier sain."""
    glb = _Glb()
    s, f = _pave(0.01, 0.01, 0.01)
    m = glb.maillage(s, f)
    t = np.linspace(0.0, 2.0, 121)
    canaux = []
    for k in range(4):
        y = 0.006 * np.sin(2 * math.pi * 5.0 * t + k)
        canaux.append((glb.noeud(mesh=m), "translation", t,
                       np.stack([np.full_like(t, 0.1 * k), y, np.zeros_like(t)], axis=1)))
    glb.animation(canaux, nom="vibration")
    r = _mesurer(glb.ecrire(tmp_path / "vibration.glb"))
    assert r["synthese"]["matiere_animee"] is False
    assert r["synthese"]["particules"]["ecart_a_la_gravite_max"] is None, r["synthese"]["particules"]


# --------------------------------------------------------------------------- vérification du second tour (28/11/2026)
# Contre-exemples construits contre la seconde réparation (V1, V2, D3, D6, (b), (c)). Tous sont des GLB fabriqués ici.
# Les tests sans marque sont des gardes : ils passent et doivent rester verts. Le dernier (pistons à clés espacées) est
# rouge : il nomme un défaut resté après la réparation.

def _nappe_poids(chemin: Path, poids: np.ndarray) -> dict:
    glb = _Glb()
    s, f = _grille(8)
    onde = np.zeros_like(s)
    onde[:, 1] = 0.05 * np.sin(2 * math.pi * s[:, 0])
    m = glb.materiau(name="nappe", **TRANSMISSION)
    n = glb.noeud(mesh=glb.maillage(s, f, materiau=m, cibles=[onde]))
    glb.animation([(n, "weights", np.linspace(0.0, 2.0, len(poids)), poids)])
    return _mesurer(glb.ecrire(chemin))


@pytest.mark.parametrize("periode", [3, 4, 5, 7, 10, 20])
def test_escalier_de_periodes_variees_garde_son_saut(tmp_path, periode):
    """V1 : un cran de 0,5 toutes les `periode` images, 0,001 entre deux : saut = 500 quelle que soit la période.
    Le même escalier sans aucun mouvement entre les crans n'a pas de pas typique : le saut est le rapport du plus grand
    pas au pas moyen, soit le nombre de pas divisé par le nombre de crans."""
    for petit, attendu in ((0.001, 500.0), (0.0, 60.0 / len(range(0, 60, periode)))):
        pas = [0.5 if k % periode == 0 else petit for k in range(60)]
        poids = np.cumsum([0.0] + pas)
        c = _nappe_poids(tmp_path / ("e%d_%s.glb" % (periode, petit)), poids / poids.max())["formes"]["liquides"][0][
            "clips"][0]
        assert c["fige"] is False
        assert c["continuite"]["saut"] == pytest.approx(attendu, rel=0.01), (periode, petit, c["continuite"])


def test_liquide_reellement_immobile_n_a_ni_saut_ni_mouvement(tmp_path):
    """V1 (garde) : poids constants, ou tremblement de 1e-9 (sous le quantum d'une coordonnée en simple précision) :
    le liquide est figé, il n'a pas de saut et il n'est pas une matière animée."""
    for nom, poids in (("zero", np.zeros(61)), ("constant", np.full(61, 0.5)),
                       ("tremble", 0.5 + 1e-9 * np.sin(np.arange(61)))):
        r = _nappe_poids(tmp_path / ("%s.glb" % nom), poids)
        assert r["synthese"]["matiere_animee"] is False, nom
        liquides = r["formes"]["liquides"]
        assert all(c["fige"] and c["continuite"]["saut"] is None for liq in liquides for c in liq["clips"]), nom


def _oscillateurs(chemin: Path, course_diametres: float, frequence: float, pas_cles: float, duree: float = 2.0) -> dict:
    glb = _Glb()
    s, f = _pave(0.01, 0.01, 0.01)
    m = glb.maillage(s, f)
    t = np.arange(0.0, duree + 1e-9, pas_cles)
    amplitude = 0.5 * course_diametres * 0.01
    glb.animation([(glb.noeud(mesh=m), "translation", t,
                    np.stack([np.full_like(t, 0.1 * k), amplitude * np.sin(2 * math.pi * frequence * t + k),
                              np.zeros_like(t)], axis=1)) for k in range(4)], nom="vibration")
    return _mesurer(glb.ecrire(chemin))


@pytest.mark.parametrize("course", [0.9, 1.5, 3.0, 40.0])
@pytest.mark.parametrize("frequence", [1.0, 5.0, 12.0])
@pytest.mark.parametrize("pas_cles", [1.0 / 60.0, 1.0 / 30.0])
def test_oscillations_de_courses_variees_ne_sont_jamais_des_vols_libres(tmp_path, course, frequence, pas_cles):
    """V2 : de 0,9 à 40 diamètres de course, de 1 à 12 Hz, clés à 30 ou 60 par seconde, aucun va-et-vient n'est tenu
    par une parabole et l'écart à la gravité de la synthèse reste vide."""
    r = _oscillateurs(tmp_path / "o.glb", course, frequence, pas_cles)
    assert r["synthese"]["matiere_animee"] is False
    assert r["synthese"]["particules"]["ecart_a_la_gravite_max"] is None, r["synthese"]["particules"]
    for population in r["formes"]["particules"]:
        assert (population.get("dynamique") or {}).get("part_des_vols_tenus_par_la_parabole", 0.0) == 0.0


def _emission(chemin: Path, periode: float, pas_cles: float, vitesse_haut: float, pesanteur: float = G) -> dict:
    """Quatre gouttes d'un centimètre, chacune renouvelée toutes les `periode` secondes (échelle 1e-4 au renouvellement)."""
    glb = _Glb()
    s, f = _pave(0.01, 0.01, 0.01)
    m = glb.maillage(s, f)
    t = np.arange(0.0, 2.0 + 1e-9, pas_cles)
    canaux = []
    for k in range(4):
        tau = (t + periode * k / 4) % periode
        angle = 2 * math.pi * k / 4
        v = np.array([0.4 * math.cos(angle), vitesse_haut, 0.4 * math.sin(angle)])
        p = v[None, :] * tau[:, None] + 0.5 * np.array([0.0, -pesanteur, 0.0])[None, :] * (tau ** 2)[:, None]
        echelle = np.where(np.r_[True, np.diff(tau) < 0], 1e-4, 1.0)
        n = glb.noeud(mesh=m)
        canaux += [(n, "translation", t, p), (n, "scale", t, np.repeat(echelle[:, None], 3, axis=1))]
    glb.animation(canaux, nom="population")
    return _mesurer(glb.ecrire(chemin))


@pytest.mark.parametrize("periode", [0.3, 0.5, 1.0])
@pytest.mark.parametrize("pas_cles", [1.0 / 60.0, 1.0 / 30.0])
@pytest.mark.parametrize("vitesse_haut", [1.0, 3.0])
def test_vrai_vol_balistique_court_reste_une_emission(tmp_path, periode, pas_cles, vitesse_haut):
    """V2 (garde) : des vols libres de 0,3 à 1 s, écrits à 30 ou 60 clés par seconde, restent tenus par la parabole,
    forment une émission, et leur écart à la gravité reste presque nul."""
    r = _emission(tmp_path / "e.glb", periode, pas_cles, vitesse_haut)
    dyn = r["formes"]["particules"][0]["dynamique"]
    assert dyn["part_des_vols_tenus_par_la_parabole"] == pytest.approx(1.0)
    assert r["synthese"]["formes_animees"] == ["emission_de_particules"]
    assert r["synthese"]["particules"]["ecart_a_la_gravite_max"] < 0.05


@pytest.mark.parametrize("pesanteur,ecart", [(0.0, 1.0), (-G, 2.0), (0.5 * G, 0.5)])
def test_vol_libre_sous_une_autre_pesanteur_garde_son_ecart(tmp_path, pesanteur, ecart):
    """V2 (garde) : un vol libre sans pesanteur, ou qui tombe vers le haut, garde tout son écart à la gravité."""
    r = _emission(tmp_path / "e.glb", 1.0, 1.0 / 30.0, 3.0, pesanteur)
    assert r["synthese"]["particules"]["ecart_a_la_gravite_max"] == pytest.approx(ecart, rel=0.01)


def test_bruit_de_quantification_contre_transport_lent(tmp_path):
    """D3 (garde) : un octet qui vaut 0 ou 1 de plus, au hasard, sur toutes les cellules est une requantification
    (figé) ; un transport de 0,2 niveau par image s'accumule depuis la première image (évolue) ; un panache qui monte
    évolue."""
    rng = np.random.default_rng(3)
    base = _panache(0.9).astype(np.int64)
    occupees = base > 0
    bruit = [np.clip(base + rng.integers(0, 2, base.shape), 0, 255) for _ in range(12)]
    r = _mesurer(_volume(tmp_path / "bruit.glb", [b.astype(np.uint8) for b in bruit]))
    assert r["formes"]["volumes"][0]["fige"] is True and r["synthese"]["matiere_animee"] is False
    derive = [np.where(occupees, np.round(base + 0.2 * k), 0).astype(np.uint8) for k in range(12)]
    r = _mesurer(_volume(tmp_path / "derive.glb", derive))
    assert r["formes"]["volumes"][0]["fige"] is False and r["synthese"]["matiere_animee"] is True
    r = _mesurer(_volume(tmp_path / "monte.glb", [_panache(0.3 + 0.02 * k) for k in range(12)]))
    assert r["synthese"]["matiere_animee"] is True


def _verre(chemin: Path, mode: str) -> dict:
    glb = _Glb()
    s, f = _pave(0.1, 0.3, 0.05)
    m = glb.materiau(name="verre", **TRANSMISSION)
    maillage = glb.maillage(s, f, materiau=m)
    t = np.linspace(0.0, 2.0, 61)
    if mode == "tourne":
        angle = 2 * math.pi * t / 2.0
        q = np.stack([np.zeros_like(t), np.sin(angle / 2), np.zeros_like(t), np.cos(angle / 2)], axis=1)
        n = glb.noeud(mesh=maillage)
        glb.animation([], nom="tour")
        glb.animations[-1]["samplers"].append({"input": glb.tableau(t, "SCALAR", bornes=True),
                                               "output": glb.tableau(q, "VEC4"), "interpolation": "LINEAR"})
        glb.animations[-1]["channels"].append({"sampler": 0, "target": {"node": n, "path": "rotation"}})
        return _mesurer(glb.ecrire(chemin))
    glissement = np.stack([0.5 * np.sin(math.pi * t), np.zeros_like(t), np.zeros_like(t)], axis=1)
    if mode == "pere":
        enfant = glb.noeud(mesh=maillage)
        pere = glb.noeud(children=[enfant])
        glb.animation([(pere, "translation", t, glissement)])
        return _mesurer(glb.ecrire(chemin, racines=[pere]))
    n = glb.noeud(mesh=maillage)
    if mode == "echelle":
        glb.animation([(n, "scale", t, np.repeat((1.0 + 0.5 * np.sin(math.pi * t))[:, None], 3, axis=1))])
    else:
        glb.animation([(n, "translation", t, glissement)])
    return _mesurer(glb.ecrire(chemin))


@pytest.mark.parametrize("mode", ["tourne", "glisse", "pere", "echelle"])
def test_verre_rigide_qui_bouge_est_dit_deplace_en_bloc(tmp_path, mode):
    """D6 (garde) : un verre qui tourne, glisse, est porté par un parent ou change d'échelle ne se déforme pas : la
    synthèse le dit déplacé en bloc, pour que le verdict l'arbitre contre la demande."""
    liquide = _verre(tmp_path / ("verre_%s.glb" % mode), mode)["synthese"]["liquide"]
    assert liquide["qui_bougent"] == 1 and liquide["deplaces_en_bloc"] == 1 and liquide["deformes"] == 0, liquide
    assert liquide["mouvement_rigide_seulement"] is True


def _eau_blend(chemin: Path, alpha: float, mode: str = "BLEND") -> dict:
    glb = _Glb()
    s, f = _grille(8)
    onde = np.zeros_like(s)
    onde[:, 1] = 0.05 * np.sin(2 * math.pi * s[:, 0])
    m = glb.materiau(name="eau", alphaMode=mode, pbrMetallicRoughness={"baseColorFactor": [0.2, 0.4, 0.8, alpha]})
    n = glb.noeud(mesh=glb.maillage(s, f, materiau=m, cibles=[onde]))
    t = np.linspace(0.0, 2.0, 61)
    glb.animation([(n, "weights", t, np.sin(math.pi * t / 2.0) ** 2)])
    return _mesurer(glb.ecrire(chemin))


@pytest.mark.parametrize("alpha,liquide", [(0.0, False), (0.003, False), (0.005, True), (0.2, True), (0.5, True),
                                           (0.99, True), (0.998, False), (1.0, False)])
def test_eau_en_blend_aux_bornes_de_l_opacite(tmp_path, alpha, liquide):
    """(b) : l'opacité affichée dans [1/255, 254/255] est translucide ; à moins d'un niveau d'un canal 8 bits de 0
    ou de 1, non."""
    r = _eau_blend(tmp_path / "blend.glb", alpha)
    assert (r["synthese"]["formes_animees"] == ["liquide"]) is liquide, r["synthese"]["formes_animees"]


@pytest.mark.parametrize("mode", ["OPAQUE", "MASK"])
def test_eau_qui_n_est_pas_en_blend_n_est_pas_translucide(tmp_path, mode):
    """(b) (garde) : l'alpha d'un matériau OPAQUE ou MASK n'est pas une opacité affichée."""
    assert _eau_blend(tmp_path / "autre.glb", 0.5, mode)["synthese"]["formes_animees"] == []


@pytest.mark.xfail(strict=True, reason="défaut prouvé le 28/11/2026 et non réparé : à 9 clés sur 2 s, la borne "
                   "|a|·Δ²/8 laisse passer une demi-sinusoïde pour une parabole ; à retirer avec la réparation")
def test_pistons_a_cles_espacees_ne_sont_pas_des_vols_libres(tmp_path):
    """DÉFAUT RESTANT (V2 prolongé aux clés espacées) : quatre pièces de 1 cm montent et redescendent une fois sur
    10 cm en 2 s (une demi-période de sinusoïde, une accélération de 0,1 m/s², non constante : elle va de 0 à son
    pic), écrites toutes les 0,25 s (9 clés). Avec 17 clés ou plus elles ne sont pas tenues par la parabole ; avec 9,
    l'écart à la parabole (0,93 de l'écart permis par les cordes) passe sous la borne |a|·Δ²/8, la population compte
    pour un vol libre et la synthèse annonce un écart à la gravité de 0,99 pour une mécanique qui n'émet rien. Les
    différences secondes des clés d'une vraie parabole sont constantes ; ici elles varient d'un facteur 2,6."""
    glb = _Glb()
    s, f = _pave(0.01, 0.01, 0.01)
    m = glb.maillage(s, f)
    t = np.arange(0.0, 2.0 + 1e-9, 0.25)
    glb.animation([(glb.noeud(mesh=m), "translation", t,
                    np.stack([np.full_like(t, 0.1 * k), 0.05 * np.sin(2 * math.pi * 0.25 * t), np.zeros_like(t)],
                             axis=1)) for k in range(4)], nom="pistons")
    r = _mesurer(glb.ecrire(tmp_path / "pistons_espaces.glb"))
    assert r["synthese"]["matiere_animee"] is False
    assert r["synthese"]["particules"]["ecart_a_la_gravite_max"] is None, r["synthese"]["particules"]
