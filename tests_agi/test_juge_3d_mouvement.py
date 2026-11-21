"""Mouvement mesuré en jouant les animations — sur des formes élémentaires dont la réponse est connue.

Aucune forme ne représente un sujet : un tube à deux os, des pavés, un disque, construits ici, portent chacun
une propriété du mouvement (amplitude d'un coude, clip figé, translation d'ensemble, boucle ouverte,
téléportation, glissement, enfoncement, roulement, rotation sur un axe centré ou décalé, interpénétration,
morphing). Les GLB sont écrits octet par octet (JSON + tampon). Les mêmes mesures doivent tenir quelle que soit
la cadence d'échantillonnage, la densité des clés, l'unité, la transformation du nœud racine et le découpage.
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import mouvement  # noqa: E402


# --------------------------------------------------------------------------- écriture d'un GLB animé

class _Glb:
    """Scène glTF minimale construite pièce à pièce : tampon unique, nœuds, maillages, peaux, animations."""

    def __init__(self) -> None:
        self.binaire = bytearray()
        self.vues: list[dict] = []
        self.accesseurs: list[dict] = []
        self.noeuds: list[dict] = []
        self.maillages: list[dict] = []
        self.peaux: list[dict] = []
        self.animations: list[dict] = []

    def tableau(self, valeurs, type_acc: str, composante: int = 5126, bornes: bool = False) -> int:
        dtype = {5126: np.float32, 5125: np.uint32, 5123: np.uint16}[composante]
        tableau = np.ascontiguousarray(np.asarray(valeurs, dtype=dtype))
        while len(self.binaire) % 4:
            self.binaire.append(0)
        self.vues.append({"buffer": 0, "byteOffset": len(self.binaire), "byteLength": tableau.nbytes})
        self.binaire.extend(tableau.tobytes())
        n = len(tableau) if tableau.ndim > 1 or type_acc == "SCALAR" else 1
        acc = {"bufferView": len(self.vues) - 1, "componentType": composante, "count": int(n), "type": type_acc}
        if bornes:
            plat = tableau.reshape(int(n), -1)
            acc["min"], acc["max"] = plat.min(axis=0).tolist(), plat.max(axis=0).tolist()
        self.accesseurs.append(acc)
        return len(self.accesseurs) - 1

    def maillage(self, sommets, faces, joints=None, poids=None, cibles=None, poids_morphing=None) -> int:
        sommets = np.asarray(sommets, np.float64)
        attributs = {"POSITION": self.tableau(sommets, "VEC3", bornes=True)}
        if joints is not None:
            attributs["JOINTS_0"] = self.tableau(joints, "VEC4", 5123)
            attributs["WEIGHTS_0"] = self.tableau(poids, "VEC4")
        primitive = {"attributes": attributs,
                     "indices": self.tableau(np.asarray(faces).reshape(-1), "SCALAR", 5125)}
        maillage = {"primitives": [primitive]}
        if cibles:
            primitive["targets"] = [{"POSITION": self.tableau(c, "VEC3", bornes=True)} for c in cibles]
            maillage["weights"] = list(poids_morphing or [0.0] * len(cibles))
        self.maillages.append(maillage)
        return len(self.maillages) - 1

    def noeud(self, parent: int | None = None, **champs) -> int:
        self.noeuds.append({k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in champs.items()})
        i = len(self.noeuds) - 1
        if parent is not None:
            self.noeuds[parent].setdefault("children", []).append(i)
        return i

    def peau(self, articulations: list[int], ibm: np.ndarray) -> int:
        plat = np.asarray([m.T.reshape(-1) for m in ibm])
        self.peaux.append({"joints": articulations, "inverseBindMatrices": self.tableau(plat, "MAT4")})
        return len(self.peaux) - 1

    def animation(self, canaux, nom: str = "clip") -> None:
        """`canaux` : liste de (nœud, chemin, instants, valeurs, interpolation)."""
        anim = {"name": nom, "channels": [], "samplers": []}
        for noeud, chemin, instants, valeurs, interpolation in canaux:
            largeur = np.asarray(valeurs).reshape(len(instants) * (3 if interpolation == "CUBICSPLINE" else 1),
                                                  -1).shape[1]
            type_acc = {1: "SCALAR", 3: "VEC3", 4: "VEC4"}[largeur] if chemin != "weights" else "SCALAR"
            plat = np.asarray(valeurs, np.float64).reshape(-1, largeur) if chemin != "weights" else \
                np.asarray(valeurs, np.float64).reshape(-1)
            anim["samplers"].append({"input": self.tableau(instants, "SCALAR", bornes=True),
                                     "output": self.tableau(plat, type_acc), "interpolation": interpolation})
            anim["channels"].append({"sampler": len(anim["samplers"]) - 1,
                                     "target": {"node": noeud, "path": chemin}})
        self.animations.append(anim)

    def ecrire(self, chemin: Path, racines: list[int]) -> Path:
        gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": racines}], "nodes": self.noeuds,
                "meshes": self.maillages, "buffers": [{"byteLength": 0}], "bufferViews": self.vues,
                "accessors": self.accesseurs}
        if self.peaux:
            gltf["skins"] = self.peaux
        if self.animations:
            gltf["animations"] = self.animations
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


def _subdiviser(sommets, faces, fois=1):
    """Chaque triangle en quatre par les milieux de ses côtés : la même surface, découpée autrement."""
    sommets, faces = np.asarray(sommets, float), np.asarray(faces)
    for _ in range(fois):
        milieux: dict[tuple[int, int], int] = {}
        nouveaux = list(sommets)

        def milieu(a, b):
            cle = (min(a, b), max(a, b))
            if cle not in milieux:
                milieux[cle] = len(nouveaux)
                nouveaux.append(0.5 * (sommets[a] + sommets[b]))
            return milieux[cle]

        sortie = []
        for a, b, c in faces:
            ab, bc, ca = milieu(a, b), milieu(b, c), milieu(c, a)
            sortie += [(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)]
        sommets, faces = np.asarray(nouveaux), np.asarray(sortie)
    return sommets, faces


def _tube(n_points=21, tours=24, longueur=2.0, rayon=0.1):
    """Tube fermé le long de x, de 0 à `longueur`, bouchons en éventail."""
    xs = np.linspace(0.0, longueur, n_points)
    phi = np.linspace(0, 2 * np.pi, tours, endpoint=False)
    anneaux = [np.column_stack([np.full(tours, x), rayon * np.cos(phi), rayon * np.sin(phi)]) for x in xs]
    sommets = np.concatenate(anneaux + [[[0.0, 0.0, 0.0]], [[longueur, 0.0, 0.0]]])
    faces = []
    for i in range(n_points - 1):
        for j in range(tours):
            a, b = i * tours + j, i * tours + (j + 1) % tours
            faces += [(a, b + tours, b), (a, a + tours, b + tours)]
    debut, fin = n_points * tours, n_points * tours + 1
    for j in range(tours):
        faces.append((debut, j, (j + 1) % tours))
        faces.append((fin, (n_points - 1) * tours + (j + 1) % tours, (n_points - 1) * tours + j))
    return sommets, np.asarray(faces)


def _disque(rayon=1.0, epaisseur=0.2, tours=48, centre=(0.0, 0.0, 0.0)):
    """Cylindre fermé d'axe z (une roue)."""
    phi = np.linspace(0, 2 * np.pi, tours, endpoint=False)
    bas = np.column_stack([rayon * np.cos(phi), rayon * np.sin(phi), np.full(tours, -epaisseur / 2)])
    haut = bas + [0, 0, epaisseur]
    sommets = np.concatenate([bas, haut, [[0, 0, -epaisseur / 2], [0, 0, epaisseur / 2]]]) + np.asarray(centre)
    faces = []
    for j in range(tours):
        a, b = j, (j + 1) % tours
        faces += [(a, b, b + tours), (a, b + tours, a + tours)]
        faces += [(2 * tours, b, a), (2 * tours + 1, a + tours, b + tours)]
    return sommets, np.asarray(faces)


def _quaternion(axe, angle_deg):
    axe = np.asarray(axe, float) / np.linalg.norm(axe)
    a = np.radians(angle_deg) / 2
    return np.concatenate([axe * np.sin(a), [np.cos(a)]])


def _rotation(axe, angle_deg):
    q = _quaternion(axe, angle_deg)
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _taille(sommets):
    """Diamètre par force brute : la plus grande distance entre deux sommets."""
    s = np.asarray(sommets, float)
    return float(np.sqrt(((s[:, None, :] - s[None, :, :]) ** 2).sum(axis=2).max()))


def _mesurer(chemin, **options):
    rapport = mouvement.mesurer(chemin, **options)
    json.dumps(rapport, ensure_ascii=False, allow_nan=False)      # sérialisable, sans valeur non finie
    return rapport


def _clip(rapport, rang=0):
    clip = rapport["animations"][rang]
    assert clip["mesurable"], clip.get("motif")
    return clip


def _proche(a, b, relatif=1e-5, absolu=1e-9):
    assert a is not None and b is not None, (a, b)
    assert abs(a - b) <= max(absolu, relatif * max(abs(a), abs(b))), (a, b)


# --------------------------------------------------------------------------- scènes types

def _bras(chemin: Path, angle_fin=90.0, angle_debut=0.0, poids="rigide", n_points=21, tours=24, echelle=1.0,
          racine=None, cles=2, cadence_cles=None) -> tuple[Path, np.ndarray]:
    """Tube à deux os (épaule en 0, coude en 1) ; le coude tourne autour de z de `angle_debut` à `angle_fin`."""
    sommets, faces = _tube(n_points, tours)
    if poids == "rigide":
        w_coude = (sommets[:, 0] >= 1.0 - 1e-9).astype(float)
    else:
        t = np.clip((sommets[:, 0] - 0.6) / 0.8, 0.0, 1.0)
        w_coude = t * t * (3 - 2 * t)
    joints = np.tile([0, 1, 0, 0], (len(sommets), 1))
    poids_s = np.column_stack([1 - w_coude, w_coude, np.zeros(len(sommets)), np.zeros(len(sommets))])
    g = _Glb()
    m = g.maillage(sommets * echelle, faces, joints, poids_s)
    r = g.noeud(name="racine", **(racine or {}))
    g.noeud(parent=r, name="maillage", mesh=m, skin=0)
    epaule = g.noeud(parent=r, name="epaule", translation=[0.0, 0.0, 0.0])
    coude = g.noeud(parent=epaule, name="coude", translation=[1.0 * echelle, 0.0, 0.0])
    ibm = [np.eye(4), np.eye(4)]
    ibm[1][:3, 3] = [-1.0 * echelle, 0.0, 0.0]
    g.peau([epaule, coude], np.asarray(ibm))
    instants = np.linspace(0.0, 1.0, cles)
    angles = np.linspace(angle_debut, angle_fin, cles)
    g.animation([(coude, "rotation", instants, np.array([_quaternion([0, 0, 1], a) for a in angles]), "LINEAR")])
    return g.ecrire(chemin, [r]), sommets


def _pave_anime(chemin: Path, canaux_de, sommets_faces=None, racine=None) -> Path:
    """Un pavé posé sur le sol (y de 0 à 1) porté par un nœud rigide ; `canaux_de(noeud)` rend ses canaux."""
    sommets, faces = sommets_faces if sommets_faces is not None else _pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0))
    g = _Glb()
    m = g.maillage(sommets, faces)
    r = g.noeud(name="racine", **(racine or {}))
    n = g.noeud(parent=r, name="pave", mesh=m)
    g.animation(canaux_de(n))
    return g.ecrire(chemin, [r])


# --------------------------------------------------------------------------- cas connus

def test_coude_qui_tourne_de_90_degres_amplitude_exacte_a_l_extremite(tmp_path):
    chemin, sommets = _bras(tmp_path / "bras.glb")
    clip = _clip(_mesurer(chemin))
    coude = np.array([1.0, 0.0, 0.0])
    porte = sommets[:, 0] >= 1.0 - 1e-9
    r = _rotation([0, 0, 1], 90.0)
    attendu = np.linalg.norm((sommets[porte] - coude) @ r.T + coude - sommets[porte], axis=1).max()
    _proche(clip["amplitude"]["max"], attendu / _taille(sommets))
    assert clip["fige"] is False and clip["amplitude"]["fige"] is False
    description = clip["description"]
    assert description["articulations"] == 2 and description["articulations_animees"] == 1
    assert description["part_des_articulations_animees"] == 0.5
    assert description["pilotage"]["pilote_une_surface"] is True
    # La moitié de la surface est portée par le coude : elle seule bouge.
    assert 0.45 < clip["amplitude"]["part_de_la_surface_qui_bouge"] < 0.56
    # Des poids rigides en marche d'escalier déchirent le tube au coude : la surface s'étire.
    assert clip["deformation"]["etirement_max"]["valeur"] > 0.5
    assert clip["deformation"]["etirement_max"]["instant_s"] == 1.0


def test_cles_toutes_egales_amplitude_nulle_declaree_figee(tmp_path):
    chemin, _ = _bras(tmp_path / "fige.glb", angle_debut=30.0, angle_fin=30.0)
    rapport = _mesurer(chemin)
    clip = rapport["animations"][0]
    assert clip["fige"] is True
    assert clip["description"]["canaux_constants"] == 1
    assert clip["description"]["canaux_constants_hors_repos"] == 1     # une pose, pas un mouvement
    assert clip["description"]["noeuds_animes"] == 0
    # Une piste constante n'atteint aucune surface : c'est établi par la structure, sans jouer le clip.
    assert clip["description"]["pilotage"]["pilote_une_surface"] is False
    assert clip["fige_par_structure"] is True
    assert rapport["synthese"][0]["fige"] is True


def test_pistes_qui_bougent_un_os_sans_poids_figent_la_surface(tmp_path):
    """Le coude tourne mais aucun sommet ne lui appartient : le clip est joué, et il ne bouge rien."""
    sommets, faces = _tube()
    g = _Glb()
    m = g.maillage(sommets, faces, np.tile([0, 1, 0, 0], (len(sommets), 1)),
                   np.tile([1.0, 0.0, 0.0, 0.0], (len(sommets), 1)))
    r = g.noeud(name="racine")
    g.noeud(parent=r, mesh=m, skin=0)
    epaule = g.noeud(parent=r, name="epaule")
    coude = g.noeud(parent=epaule, name="coude", translation=[1.0, 0.0, 0.0])
    ibm = [np.eye(4), np.eye(4)]
    ibm[1][:3, 3] = [-1.0, 0.0, 0.0]
    g.peau([epaule, coude], np.asarray(ibm))
    g.animation([(coude, "rotation", [0.0, 1.0], [_quaternion([0, 0, 1], 0), _quaternion([0, 0, 1], 90)], "LINEAR")])
    clip = _clip(_mesurer(g.ecrire(tmp_path / "os_vide.glb", [r])))
    assert clip["description"]["pilotage"]["pilote_une_surface"] is True
    assert clip["fige_par_structure"] is False
    assert clip["amplitude"]["max"] == 0.0 and clip["fige"] is True
    assert clip["amplitude"]["part_de_la_surface_qui_bouge"] == 0.0


def test_translation_de_la_racine_d_une_unite_deplacement_net_exact(tmp_path):
    chemin = _pave_anime(tmp_path / "translation.glb",
                         lambda n: [(n, "translation", [0.0, 1.0], [[0, 0, 0], [1.0, 0, 0]], "LINEAR")])
    clip = _clip(_mesurer(chemin))
    diag = np.sqrt(3.0)
    _proche(clip["trajectoire"]["deplacement_net"], 1.0 / diag)
    _proche(clip["trajectoire"]["deplacement_net_horizontal"], 1.0 / diag)
    _proche(clip["trajectoire"]["chemin_parcouru"], 1.0 / diag)
    assert clip["trajectoire"]["sur_place"] is False
    _proche(clip["trajectoire"]["rectitude"], 1.0)
    # Vitesse constante : chaque point va à une diagonale par durée divisée par la taille.
    _proche(clip["continuite"]["vitesse"]["p50"], 1.0 / diag, 1e-4)
    _proche(clip["continuite"]["vitesse"]["max"], 1.0 / diag, 1e-4)
    assert clip["continuite"]["acceleration"]["max"] < 1e-6
    assert clip["pieces_rigides"]["mesurable"] is True


def test_derniere_cle_differente_de_la_premiere_ecart_de_fermeture_exact(tmp_path):
    sommets, faces = _pave(1.0, 0.6, 0.4, (0.0, 0.3, 0.0))
    ouverte = _pave_anime(tmp_path / "ouverte.glb", lambda n: [
        (n, "rotation", [0.0, 0.5, 1.0], [_quaternion([0, 1, 0], a) for a in (0, 30, 60)], "LINEAR")],
        sommets_faces=(sommets, faces))
    clip = _clip(_mesurer(ouverte))
    centre = sommets.mean(axis=0)                      # le centre de la surface d'un pavé est son centre
    attendu = np.linalg.norm((sommets - centre) @ _rotation([0, 1, 0], 60).T - (sommets - centre), axis=1).max()
    _proche(clip["fermeture_de_boucle"]["ecart_max"], attendu / _taille(sommets))
    assert clip["fermeture_de_boucle"]["ecart_moyen_sur_pas_moyen"] > 10
    fermee = _pave_anime(tmp_path / "fermee.glb", lambda n: [
        (n, "rotation", [0.0, 0.5, 1.0], [_quaternion([0, 1, 0], a) for a in (0, 30, 0)], "LINEAR")],
        sommets_faces=(sommets, faces))
    clip = _clip(_mesurer(fermee))
    assert clip["fermeture_de_boucle"]["ecart_max"] < 1e-12
    assert clip["fermeture_de_boucle"]["ecart_moyen_sur_pas_moyen"] == 0.0


def test_image_teleportee_au_milieu_d_un_mouvement_lisse(tmp_path):
    instants = np.arange(31) / 30.0
    positions = np.column_stack([instants, np.zeros(31), np.zeros(31)])
    positions[15, 1] = 0.5
    chemin = _pave_anime(tmp_path / "teleportation.glb",
                         lambda n: [(n, "translation", instants, positions, "LINEAR")])
    saut = _clip(_mesurer(chemin))["continuite"]["saut"]
    attendu = np.hypot(1.0 / 30.0, 0.5) / (1.0 / 30.0)
    _proche(saut["saut_sur_median"], attendu, 1e-4)
    assert 0.5 in [round(v, 6) for v in saut["intervalle_du_pire_saut_s"]]
    _proche(saut["pas_max"], np.hypot(1.0 / 30.0, 0.5) / np.sqrt(3.0), 1e-4)
    # Sans la téléportation, chaque intervalle vaut le médian.
    lisse = _pave_anime(tmp_path / "lisse.glb", lambda n: [
        (n, "translation", instants, np.column_stack([instants, np.zeros(31), np.zeros(31)]), "LINEAR")])
    _proche(_clip(_mesurer(lisse))["continuite"]["saut"]["saut_sur_median"], 1.0, 1e-4)


def test_cube_qui_glisse_au_sol_glissement_exact(tmp_path):
    chemin = _pave_anime(tmp_path / "glisse.glb",
                         lambda n: [(n, "translation", [0.0, 1.0], [[0, 0, 0], [0.7, 0, 0]], "LINEAR")])
    sol = _clip(_mesurer(chemin))["sol"]
    diag = np.sqrt(3.0)
    assert sol["glissement"]["mesurable"] is True
    _proche(sol["glissement"]["monde"]["glissement_moyen"], 0.7 / diag)
    _proche(sol["glissement"]["monde"]["glissement_max"], 0.7 / diag)
    # Le centre glisse avec ses appuis : une fois retiré le déplacement d'ensemble, rien ne glisse.
    assert sol["glissement"]["sans_deplacement_d_ensemble"]["glissement_max"] < 1e-9
    # Vitesse des appuis constante : écart-type nul.
    assert sol["glissement"]["monde"]["vitesse_des_appuis_ecart_type_sur_moyenne"] < 1e-6
    assert sol["penetration"]["max"] == 0.0 and sol["vol"]["max"] == 0.0
    assert sol["vol"]["part_du_temps_sans_contact"] == 0.0


def test_cube_qui_s_enfonce_penetration_exacte(tmp_path):
    chemin = _pave_anime(tmp_path / "enfonce.glb",
                         lambda n: [(n, "translation", [0.0, 1.0], [[0, 0, 0], [0, -0.3, 0]], "LINEAR")])
    sol = _clip(_mesurer(chemin))["sol"]
    diag = np.sqrt(3.0)
    _proche(sol["penetration"]["max"], 0.3 / diag)
    assert sol["penetration"]["instant_max_s"] == 1.0
    _proche(sol["penetration"]["moyenne_dans_le_temps"], 0.15 / diag, 1e-4)
    tolerance = mouvement.CONTACT_RELATIF * diag
    assert abs(sol["penetration"]["part_du_temps_sous_le_sol"] - (1 - tolerance / 0.3)) <= 1.0 / 30.0
    # Un cube qui s'élève vole d'autant.
    monte = _pave_anime(tmp_path / "monte.glb",
                        lambda n: [(n, "translation", [0.0, 1.0], [[0, 0, 0], [0, 0.3, 0]], "LINEAR")])
    vol = _clip(_mesurer(monte))["sol"]["vol"]
    _proche(vol["max"], 0.3 / diag)


def test_cube_qui_roule_sans_glisser_glissement_nul(tmp_path):
    # L'arête de pivot est l'origine du nœud : le cube occupe [-1, 0] × [0, 1] et bascule vers +x.
    sommets, faces = _pave(1.0, 1.0, 1.0, (-0.5, 0.5, 0.0))
    roule = _pave_anime(tmp_path / "roule.glb", lambda n: [
        (n, "rotation", [0.0, 1.0], [_quaternion([0, 0, 1], 0), _quaternion([0, 0, 1], -90)], "LINEAR")],
        sommets_faces=(sommets, faces))
    clip = _clip(_mesurer(roule))
    glissement = clip["sol"]["glissement"]["monde"]
    # Un point plus proche du pivot que la tolérance de contact reste au contact pendant tout le quart de tour et
    # décrit un arc de ce rayon : c'est la résolution de la définition du contact, la borne du maximum.
    assert glissement["glissement_max"] <= mouvement.CONTACT_RELATIF * (1 + 1e-6)
    # En moyenne sur les points d'appui, un ordre de grandeur sous cette résolution ; le même cube qui glisse
    # d'une arête au lieu de rouler en parcourt 1/√3 ≈ 0,58.
    assert glissement["glissement_moyen"] < mouvement.CONTACT_RELATIF / 10
    # Le cube a bien bougé : son centre s'est déplacé d'une arête.
    _proche(clip["trajectoire"]["deplacement_net"], 1.0 / np.sqrt(3.0))


@pytest.mark.parametrize("interpolation, attendu", [("STEP", 0.0), ("LINEAR", 0.25), ("CUBICSPLINE", 0.4375)])
def test_valeurs_intermediaires_exactes_selon_l_interpolation(interpolation, attendu):
    entree = np.array([0.0, 1.0])
    if interpolation == "CUBICSPLINE":
        # (tangente entrante, valeur, tangente sortante) par clé : Hermite à s = 0,25 avec b0 = 2, a1 = 0.
        valeurs = np.array([[[0.0], [0.0], [2.0]], [[0.0], [1.0], [0.0]]])
    else:
        valeurs = np.array([[0.0], [1.0]])
    sortie = mouvement.echantillonner(entree, valeurs, interpolation, np.array([-1.0, 0.25, 1.0, 2.0]))
    assert sortie[0, 0] == 0.0                      # avant la première clé : maintenue
    _proche(sortie[1, 0], attendu, 1e-12)
    assert sortie[2, 0] == 1.0 and sortie[3, 0] == 1.0


def test_rotation_interpolee_par_le_plus_court_chemin():
    q0, q1 = _quaternion([0, 1, 0], 0), _quaternion([0, 1, 0], 90)
    milieu = mouvement.echantillonner(np.array([0.0, 1.0]), np.array([q0, -q1]), "LINEAR", np.array([0.5]),
                                      rotation=True)[0]
    _proche(abs(float(milieu @ _quaternion([0, 1, 0], 45))), 1.0, 1e-12)


@pytest.mark.parametrize("interpolation", ["STEP", "LINEAR", "CUBICSPLINE"])
def test_meme_translation_selon_les_trois_interpolations(tmp_path, interpolation):
    valeurs = [[0, 0, 0], [1.0, 0, 0]]
    if interpolation == "CUBICSPLINE":
        valeurs = [[0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [1.0, 0, 0], [0, 0, 0]]
    chemin = _pave_anime(tmp_path / ("%s.glb" % interpolation),
                         lambda n: [(n, "translation", [0.0, 1.0], valeurs, interpolation)])
    clip = _clip(_mesurer(chemin))
    _proche(clip["trajectoire"]["deplacement_net"], 1.0 / np.sqrt(3.0))
    _proche(clip["trajectoire"]["chemin_parcouru"], 1.0 / np.sqrt(3.0))
    assert clip["description"]["interpolations"] == {interpolation: 1}
    if interpolation == "STEP":
        # Tout le déplacement arrive d'un coup, à la dernière clé.
        assert clip["continuite"]["saut"]["instant_du_pire_saut_s"] == 1.0
        assert clip["continuite"]["saut"]["saut_sur_median"] is None


def _roue(chemin: Path, decalage: float) -> Path:
    """Un disque centré à l'origine du monde, qui tourne d'un tour autour d'un axe z passant par (décalage, 0, 0)."""
    sommets, faces = _disque()
    g = _Glb()
    m = g.maillage(sommets, faces)
    pivot = g.noeud(name="pivot", translation=[decalage, 0.0, 0.0])
    g.noeud(parent=pivot, name="roue", mesh=m, translation=[-decalage, 0.0, 0.0])
    angles = [0, 90, 180, 270, 360]
    g.animation([(pivot, "rotation", np.linspace(0, 1, 5), [_quaternion([0, 0, 1], a) for a in angles], "LINEAR")])
    return g.ecrire(chemin, [pivot])


def test_roue_qui_tourne_autour_de_son_centre_axe_stable_excentricite_nulle(tmp_path):
    clip = _clip(_mesurer(_roue(tmp_path / "roue.glb", 0.0)))
    rotation = clip["pieces_rigides"]["par_piece"][0]["rotation"]
    assert rotation["mesurable"] is True
    assert rotation["stabilite_de_l_axe_deg"] < 1e-6
    assert rotation["excentricite"] < 1e-9
    _proche(rotation["amplitude_angulaire_totale_deg"], 360.0, 1e-6)
    _proche(abs(rotation["axe_moyen"][2]), 1.0, 1e-6)
    # Un tour complet : la boucle se referme et le centre de la roue ne bouge pas.
    assert clip["fermeture_de_boucle"]["ecart_max"] < 1e-9
    assert clip["trajectoire"]["chemin_parcouru"] < 1e-9


def test_roue_autour_d_un_axe_decale_excentricite_exacte(tmp_path):
    sommets, _ = _disque()
    clip = _clip(_mesurer(_roue(tmp_path / "decalee.glb", 0.3)))
    rotation = clip["pieces_rigides"]["par_piece"][0]["rotation"]
    _proche(rotation["excentricite"], 0.3 / _taille(sommets), 1e-5)
    assert rotation["stabilite_de_l_axe_deg"] < 1e-6
    assert clip["pieces_rigides"]["par_piece"][0]["repere"] == "monde"


def test_roue_portee_par_un_corps_qui_avance_tourne_sur_son_moyeu(tmp_path):
    """Dans le repère de son support, une roue qui roule tourne autour de son centre, même si le corps avance."""
    roue_s, roue_f = _disque(0.5, 0.1)
    corps_s, corps_f = _pave(2.0, 0.4, 0.6, (0.0, 1.0, 0.0))
    g = _Glb()
    m_corps, m_roue = g.maillage(corps_s, corps_f), g.maillage(roue_s, roue_f)
    corps = g.noeud(name="corps", mesh=m_corps)
    roue = g.noeud(parent=corps, name="roue", mesh=m_roue, translation=[0.8, 0.5, 0.0])
    angles = [0, -90, -180, -270, -360]
    g.animation([(corps, "translation", [0.0, 1.0], [[0, 0, 0], [np.pi, 0, 0]], "LINEAR"),
                 (roue, "rotation", np.linspace(0, 1, 5), [_quaternion([0, 0, 1], a) for a in angles], "LINEAR")])
    clip = _clip(_mesurer(g.ecrire(tmp_path / "vehicule.glb", [corps])))
    par_piece = {p["noeud"]: p for p in clip["pieces_rigides"]["par_piece"]}
    assert par_piece["roue"]["repere"] == "support : corps"
    assert par_piece["roue"]["rotation"]["excentricite"] < 1e-9
    _proche(par_piece["roue"]["rotation"]["amplitude_angulaire_totale_deg"], 360.0, 1e-6)
    assert par_piece["corps"]["rotation"]["mesurable"] is False      # il avance sans tourner


def test_deux_paves_qui_se_traversent_interpenetration_mesuree(tmp_path):
    grand_s, grand_f = _pave(1.0, 1.0, 1.0)
    petit_s, petit_f = _pave(0.4, 0.4, 0.4)
    g = _Glb()
    m_grand, m_petit = g.maillage(grand_s, grand_f), g.maillage(petit_s, petit_f)
    grand = g.noeud(name="grand", mesh=m_grand)
    petit = g.noeud(name="petit", mesh=m_petit, translation=[-2.0, 0.0, 0.0])
    g.animation([(petit, "translation", [0.0, 1.0], [[-2.0, 0, 0], [2.0, 0, 0]], "LINEAR")])
    clip = _clip(_mesurer(g.ecrire(tmp_path / "traversee.glb", [grand, petit])))
    inter = clip["pieces_rigides"]["interpenetration"]
    assert inter["mesurable"] is True
    paire = {(p["piece"], p["dans"]): p for p in inter["par_paire"]}
    assert paire[("petit", "grand")]["part_au_repos"] == 0.0
    assert paire[("petit", "grand")]["part_max"] == 1.0
    assert inter["accroissement_max"] == 1.0
    # Quand le petit franchit une paroi du grand, la part de cette paroi qu'il entoure (0,4 × 0,4 sur une aire
    # totale de 6) est dans son volume.
    _proche(paire[("grand", "petit")]["part_max"], 0.16 / 6.0, 0.05)
    assert paire[("grand", "petit")]["part_au_repos"] == 0.0
    assert inter["paires_en_interpenetration"] == 2


def test_parite_exacte_sur_un_volume_ferme():
    sommets, faces = _pave(2.0, 2.0, 2.0)
    conteneur = mouvement._preparer_conteneur(sommets, faces)
    rng = np.random.default_rng(3)
    points = rng.uniform(-1.5, 1.5, (4000, 3))
    attendu = (np.abs(points) < 1.0).all(axis=1)
    assert (mouvement._dedans(conteneur, points) == attendu).all()


def test_cible_de_morphing_animee_deplacement_exact(tmp_path):
    sommets, faces = _pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0))
    h = 0.25
    cible = np.zeros_like(sommets)
    cible[sommets[:, 1] > 0.5, 1] = h
    g = _Glb()
    m = g.maillage(sommets, faces, cibles=[cible])
    n = g.noeud(name="cube", mesh=m)
    g.animation([(n, "weights", [0.0, 1.0], [0.0, 1.0], "LINEAR")])
    clip = _clip(_mesurer(g.ecrire(tmp_path / "morph.glb", [n])))
    diag = np.sqrt(3.0)
    morph = clip["morphing"]
    assert morph["mesurable"] is True and morph["cibles_animees"] == 1
    _proche(morph["amplitude_des_poids_max"], 1.0)
    _proche(morph["deplacement_max"], h / diag)
    _proche(clip["amplitude"]["max"], h / diag)
    assert morph["instant_du_deplacement_max_s"] == 1.0
    # Le haut s'élève : les faces latérales s'allongent d'un quart, et le volume croît d'autant.
    _proche(clip["deformation"]["volume"]["variation_max"]["valeur"], h, 1e-6)
    assert clip["deformation"]["fissure_coutures"]["mesurable"] is False


def test_morphing_sur_sommets_dedoubles_ne_fissure_pas(tmp_path):
    """Un cube à facettes (sommets dédoublés par face) dont la cible déplace chaque doublon de la même façon."""
    sommets, faces = _pave(1.0, 1.0, 1.0)
    soupe = sommets[faces.reshape(-1)]
    cible = np.where(soupe[:, 1:2] > 0, [[0.0, 0.3, 0.0]], 0.0)
    g = _Glb()
    m = g.maillage(soupe, np.arange(len(soupe)).reshape(-1, 3), cibles=[cible])
    n = g.noeud(name="cube", mesh=m)
    g.animation([(n, "weights", [0.0, 1.0], [0.0, 1.0], "LINEAR")])
    clip = _clip(_mesurer(g.ecrire(tmp_path / "facettes.glb", [n])))
    assert clip["deformation"]["fissure_coutures"]["mesurable"] is True
    assert clip["deformation"]["fissure_coutures"]["valeur"] < 1e-12


def test_pieces_contigues_restent_deux_volumes_et_leur_separation_est_exacte(tmp_path):
    """Deux cubes unité qui partagent une face, portés par deux nœuds : B monte de 3, A reste.

    La soudure ne fusionne pas deux pièces distinctes : chacune garde son mouvement et son volume, et les quatre
    sommets confondus au repos s'écartent de 3 exactement.
    """
    g = _Glb()
    a = g.noeud(name="A", mesh=g.maillage(*_pave(1.0, 1.0, 1.0, (0.5, 0.5, 0.0))))
    b = g.noeud(name="B", mesh=g.maillage(*_pave(1.0, 1.0, 1.0, (1.5, 0.5, 0.0))))
    g.animation([(b, "translation", [0.0, 1.0], [[0, 0, 0], [0, 3.0, 0]], "LINEAR")])
    rapport = _mesurer(g.ecrire(tmp_path / "contigus.glb", [a, b]))
    clip = _clip(rapport)
    taille = np.sqrt(6.0)                                   # diagonale du pavé 2 × 1 × 1
    assert rapport["geometrie"]["sommets_soudes"] == 16
    _proche(clip["amplitude"]["part_de_la_surface_qui_bouge"], 0.5)
    _proche(clip["amplitude"]["max"], 3.0 / taille)
    separation = clip["deformation"]["separation_entre_primitives"]
    assert separation["mesurable"] is True and separation["sommets_confondus"] == 4
    _proche(separation["valeur"], 3.0 / taille)
    assert clip["deformation"]["volume"]["mesurable"] is True
    assert abs(clip["deformation"]["volume"]["variation_max"]["valeur"]) < 1e-12
    assert clip["deformation"]["etirement_max"]["valeur"] < 1e-6


def test_deux_primitives_d_un_meme_noeud_sont_soudees(tmp_path):
    """Un cube coupé en deux primitives (trois faces chacune) sur un même nœud : même pilote, même surface fermée."""
    sommets, faces = _pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0))
    g = _Glb()
    m, autre = g.maillage(sommets, faces[:6]), g.maillage(sommets, faces[6:])
    g.maillages[m]["primitives"] += g.maillages[autre]["primitives"]
    n = g.noeud(name="cube", mesh=m)
    g.animation([(n, "rotation", [0.0, 1.0], [_quaternion([0, 1, 0], 0), _quaternion([0, 1, 0], 90)], "LINEAR")])
    rapport = _mesurer(g.ecrire(tmp_path / "deux_primitives.glb", [n]))
    clip = _clip(rapport)
    assert rapport["geometrie"]["sommets_soudes"] == 8 and rapport["geometrie"]["part_aire_fermee"] == 1.0
    assert clip["deformation"]["volume"]["mesurable"] is True
    assert clip["deformation"]["separation_entre_primitives"]["valeur"] < 1e-12


def test_etirement_d_un_triangle_independant_du_decoupage(tmp_path):
    """Un cube étiré de moitié selon x : toute face qui contient la direction x s'allonge de 0,5, quelle que soit
    l'orientation de ses arêtes (une diagonale ne s'allonge que de 0,27, ce n'est pas l'étirement du triangle)."""
    def etirement(fois):
        sommets, faces = _subdiviser(*_pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0)), fois)
        clip = _clip(_mesurer(_pave_anime(tmp_path / ("e%d.glb" % fois), lambda n: [
            (n, "scale", [0.0, 1.0], [[1, 1, 1], [1.5, 1, 1]], "LINEAR")], sommets_faces=(sommets, faces))))
        return clip["deformation"]
    for fois in (0, 2):
        d = etirement(fois)
        _proche(d["etirement_max"]["valeur"], 0.5, 1e-9)
        _proche(d["etirement_p99"]["valeur"], 0.5, 1e-9)
        _proche(d["volume"]["variation_max"]["valeur"], 0.5, 1e-9)


def test_repos_et_liaison_similitude_retiree(tmp_path):
    """Une peau à une articulation, rangée au repos tournée de 40° et mise à l'échelle 2 : le repos est la
    liaison à une similitude près, sans écart ni étirement ; plier la même articulation non uniformément l'étire."""
    def scene(nom, echelle):
        sommets, faces = _pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0))
        g = _Glb()
        m = g.maillage(sommets, faces, np.zeros((8, 4), int), np.tile([1.0, 0, 0, 0], (8, 1)))
        r = g.noeud(name="racine")
        g.noeud(parent=r, mesh=m, skin=0)
        os_ = g.noeud(parent=r, name="os", rotation=_quaternion([0, 1, 0], 40).tolist(), scale=echelle)
        g.peau([os_], np.array([np.eye(4)]))
        g.animation([(os_, "translation", [0.0, 1.0], [[0, 0, 0], [1, 0, 0]], "LINEAR")])
        return _mesurer(g.ecrire(tmp_path / nom, [r]))["geometrie"]["repos_et_liaison"]
    lie = scene("similitude.glb", [2.0, 2.0, 2.0])
    assert lie["mesurable"] is True
    _proche(lie["facteur_d_echelle"], 2.0)
    _proche(lie["rotation_retiree_deg"], 40.0, 1e-6)
    assert lie["ecart_max"] < 1e-9 and lie["etirement_max"] < 1e-9
    # Échelle (2, 1, 1) : quatre faces sur six contiennent x, leur échelle linéaire est √2 (la médiane) ; elles
    # s'étirent de 2/√2 − 1 = √2 − 1 dans cette direction.
    etire = scene("etire.glb", [2.0, 1.0, 1.0])
    _proche(etire["facteur_d_echelle"], np.sqrt(2.0))
    _proche(etire["etirement_max"], np.sqrt(2.0) - 1.0, 1e-5)


def test_charniere_a_vitesse_variable_centre_de_rotation_sur_l_axe(tmp_path):
    """Une porte qui pivote autour de son bord (aller-retour à vitesse variable) : le centre de rotation est la
    charnière, à une demi-largeur du centre de la porte."""
    sommets, faces = _pave(1.0, 2.0, 0.1, (0.5, 1.0, 0.0))
    g = _Glb()
    porte = g.noeud(name="porte", mesh=g.maillage(sommets, faces))
    g.animation([(porte, "rotation", [0.0, 0.3, 0.7, 1.0],
                  [_quaternion([0, 1, 0], a) for a in (0, 80, 20, 90)], "LINEAR")])
    rotation = _clip(_mesurer(g.ecrire(tmp_path / "porte.glb", [porte])))["pieces_rigides"]["par_piece"][0]["rotation"]
    _proche(rotation["excentricite"], 0.5 / _taille(sommets), 1e-5)      # le rapport arrondit à 10⁻⁶
    assert rotation["stabilite_de_l_axe_deg"] < 1e-6


# --------------------------------------------------------------------------- invariances

CLES_COMPAREES = [
    ("amplitude", "mediane"), ("amplitude", "p95"), ("amplitude", "max"),
    ("trajectoire", "chemin_parcouru"), ("trajectoire", "deplacement_net"),
    ("fermeture_de_boucle", "ecart_p95"), ("fermeture_de_boucle", "ecart_max"),
    ("continuite", "vitesse", "moyenne"), ("continuite", "vitesse", "p95"), ("continuite", "vitesse", "max"),
    ("continuite", "acceleration", "moyenne"),
    ("deformation", "etirement_p99", "valeur"), ("deformation", "etirement_max", "valeur"),
    ("sol", "vol", "max"), ("sol", "penetration", "max"),
]


def _valeur(clip, cle):
    v = clip
    for k in cle:
        v = v[k]
    return v


def _comparer(a, b, relatif=0.05, cles=CLES_COMPAREES):
    for cle in cles:
        va, vb = _valeur(a, cle), _valeur(b, cle)
        assert va is not None and vb is not None, cle
        assert abs(va - vb) <= max(1e-6, relatif * max(abs(va), abs(vb))), (cle, va, vb)


def _bras_qui_avance(chemin: Path, cles: int = 10, echelle: float = 1.0, racine=None, n_points=21, tours=24):
    """Tube à poids lisses : le coude tourne à vitesse constante pendant que la racine avance, sans clé ambiguë."""
    sommets, faces = _tube(n_points, tours)
    t = np.clip((sommets[:, 0] - 0.6) / 0.8, 0.0, 1.0)
    w = t * t * (3 - 2 * t)
    g = _Glb()
    m = g.maillage(sommets * echelle, faces, np.tile([0, 1, 0, 0], (len(sommets), 1)),
                   np.column_stack([1 - w, w, np.zeros(len(w)), np.zeros(len(w))]))
    r = g.noeud(name="racine", **(racine or {}))
    g.noeud(parent=r, mesh=m, skin=0)
    epaule = g.noeud(parent=r, name="epaule", translation=[0.0, 0.3 * echelle, 0.0])
    coude = g.noeud(parent=epaule, name="coude", translation=[1.0 * echelle, 0.0, 0.0])
    ibm = [np.eye(4), np.eye(4)]
    ibm[0][:3, 3] = [0.0, -0.3 * echelle, 0.0]
    ibm[1][:3, 3] = [-1.0 * echelle, -0.3 * echelle, 0.0]
    g.peau([epaule, coude], np.asarray(ibm))
    instants = np.linspace(0.0, 1.0, cles)
    g.animation([(coude, "rotation", instants, [_quaternion([0, 0, 1], 75 * u) for u in instants], "LINEAR"),
                 (epaule, "translation", instants, [[0.5 * echelle * u, 0.3 * echelle, 0.0] for u in instants],
                  "LINEAR")])
    return g.ecrire(chemin, [r])


def test_invariance_a_la_cadence_d_echantillonnage(tmp_path):
    chemin = _bras_qui_avance(tmp_path / "bras.glb")
    _comparer(_clip(_mesurer(chemin, cadence=30.0)), _clip(_mesurer(chemin, cadence=120.0)))


def test_invariance_a_la_densite_des_cles(tmp_path):
    a = _clip(_mesurer(_bras_qui_avance(tmp_path / "dix.glb", cles=10)))
    b = _clip(_mesurer(_bras_qui_avance(tmp_path / "cent.glb", cles=100)))
    _comparer(a, b, relatif=1e-4)


def test_invariance_a_l_unite(tmp_path):
    a = _clip(_mesurer(_bras_qui_avance(tmp_path / "metres.glb")))
    b = _clip(_mesurer(_bras_qui_avance(tmp_path / "centimetres.glb", echelle=100.0)))
    _comparer(a, b, relatif=1e-4)


def test_invariance_a_la_transformation_du_noeud_racine(tmp_path):
    a = _clip(_mesurer(_bras_qui_avance(tmp_path / "droit.glb")))
    racine = {"translation": [5.0, 2.0, -3.0], "rotation": _quaternion([0, 1, 0], 37).tolist(),
              "scale": [2.5, 2.5, 2.5]}
    b = _clip(_mesurer(_bras_qui_avance(tmp_path / "place.glb", racine=racine)))
    _comparer(a, b, relatif=1e-4)
    _proche(a["sol"]["glissement"]["monde"]["glissement_moyen"], b["sol"]["glissement"]["monde"]["glissement_moyen"],
            1e-4)


def test_invariance_au_decoupage_du_maillage(tmp_path):
    a = _clip(_mesurer(_bras_qui_avance(tmp_path / "grossier.glb")))
    b = _clip(_mesurer(_bras_qui_avance(tmp_path / "fin.glb", n_points=41, tours=48)))
    _comparer(a, b)
    # La même surface exactement, découpée autrement : un pavé qui glisse, chaque triangle coupé en seize.
    canaux = lambda n: [(n, "translation", [0.0, 1.0], [[0, 0, 0], [0.7, 0, 0.2]], "LINEAR")]
    grossier = _clip(_mesurer(_pave_anime(tmp_path / "pave.glb", canaux)))
    fin = _clip(_mesurer(_pave_anime(tmp_path / "pave_fin.glb", canaux,
                                     sommets_faces=_subdiviser(*_pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0)), fois=2))))
    _comparer(grossier, fin, relatif=0.01, cles=[("amplitude", "max"), ("amplitude", "mediane"),
                                                 ("trajectoire", "deplacement_net")])
    _proche(grossier["sol"]["glissement"]["monde"]["glissement_moyen"],
            fin["sol"]["glissement"]["monde"]["glissement_moyen"], 0.01)


def test_invariance_a_l_indexation(tmp_path):
    """Le même pavé en soupe de triangles (sommets dédoublés) : la soudure rend la même surface."""
    sommets, faces = _pave(1.0, 1.0, 1.0, (0.0, 0.5, 0.0))
    soupe = (sommets[faces.reshape(-1)], np.arange(len(faces) * 3).reshape(-1, 3))
    canaux = lambda n: [(n, "rotation", [0.0, 1.0], [_quaternion([1, 1, 0], 0), _quaternion([1, 1, 0], 50)],
                         "LINEAR")]
    a = _clip(_mesurer(_pave_anime(tmp_path / "indexe.glb", canaux)))
    b = _clip(_mesurer(_pave_anime(tmp_path / "soupe.glb", canaux, sommets_faces=soupe)))
    _comparer(a, b, relatif=1e-6, cles=[("amplitude", "max"), ("amplitude", "p95"), ("fermeture_de_boucle", "ecart_max")])
    assert b["deformation"]["fissure_coutures"]["valeur"] < 1e-12


def test_clip_long_cadence_bornee_et_declaree(tmp_path):
    instants = np.linspace(0.0, 40.0, 5)
    chemin = _pave_anime(tmp_path / "long.glb", lambda n: [
        (n, "translation", instants, [[0.1 * t, 0, 0] for t in instants], "LINEAR")])
    clip = _clip(_mesurer(chemin))
    assert clip["instants"]["nombre"] == mouvement.INSTANTS_MAX
    assert any("cadence ramenée" in x for x in clip["limites"])
    _proche(clip["trajectoire"]["deplacement_net"], 4.0 / np.sqrt(3.0))


# --------------------------------------------------------------------------- fichiers sans mesure possible

def test_fichier_absent_vide_corrompu_ou_autre_format(tmp_path):
    assert mouvement.mesurer(tmp_path / "absent.glb") == {
        "schema": mouvement.SCHEMA, "fichier": str(tmp_path / "absent.glb"), "limites": [], "mesurable": False,
        "motif": "fichier introuvable"}
    vide = tmp_path / "vide.glb"
    vide.write_bytes(b"")
    corrompu = tmp_path / "corrompu.glb"
    corrompu.write_bytes(b"glTF\x02\x00\x00\x00" + b"\xff" * 40)
    tronque = tmp_path / "tronque.glb"
    tronque.write_bytes(b"glTF\x02\x00\x00\x00\x10\x00")
    autre = tmp_path / "forme.stl"
    autre.write_text("solid x\nendsolid x\n")
    for chemin in (vide, corrompu, tronque, autre):
        rapport = _mesurer(chemin)
        assert rapport["mesurable"] is False and rapport["motif"], chemin


def test_cles_non_finies(tmp_path):
    chemin = _pave_anime(tmp_path / "nan.glb",
                         lambda n: [(n, "translation", [0.0, 1.0], [[0, 0, 0], [np.nan, 0, 0]], "LINEAR")])
    rapport = _mesurer(chemin)
    assert rapport["mesurable"] is False
    assert rapport["animations"][0]["mesurable"] is False
    assert "non finies" in rapport["animations"][0]["motif"]


def test_positions_non_finies(tmp_path):
    sommets, faces = _pave(1.0, 1.0, 1.0)
    sommets[0, 0] = np.inf
    chemin = _pave_anime(tmp_path / "inf.glb",
                         lambda n: [(n, "translation", [0.0, 1.0], [[0, 0, 0], [1, 0, 0]], "LINEAR")],
                         sommets_faces=(sommets, faces))
    rapport = _mesurer(chemin)
    assert rapport["mesurable"] is False
    assert rapport["geometrie"]["mesurable"] is False and "non finies" in rapport["geometrie"]["motif"]


def test_fichier_sans_animation(tmp_path):
    sommets, faces = _pave(1.0, 1.0, 1.0)
    g = _Glb()
    n = g.noeud(mesh=g.maillage(sommets, faces))
    rapport = _mesurer(g.ecrire(tmp_path / "statique.glb", [n]))
    assert rapport["mesurable"] is False and rapport["motif"] == "aucune animation dans le fichier"


def test_animation_qui_ne_pilote_aucune_surface(tmp_path):
    """Un nœud animé sans rapport avec le maillage : le fichier le dit, sans jouer le clip."""
    sommets, faces = _pave(1.0, 1.0, 1.0)
    g = _Glb()
    maillage = g.noeud(name="objet", mesh=g.maillage(sommets, faces))
    vide = g.noeud(name="vide")
    g.animation([(vide, "rotation", [0.0, 1.0], [_quaternion([0, 1, 0], 0), _quaternion([0, 1, 0], 90)], "LINEAR")])
    rapport = _mesurer(g.ecrire(tmp_path / "vide.glb", [maillage, vide]))
    clip = rapport["animations"][0]
    assert clip["description"]["noeuds_animes"] == 1
    assert clip["description"]["pilotage"]["pilote_une_surface"] is False
    assert clip["fige"] is True and clip["fige_par_structure"] is True
    assert rapport["synthese"][0]["pilote_une_surface"] is False


def test_geometrie_compressee_declaree(tmp_path):
    sommets, faces = _pave(1.0, 1.0, 1.0)
    g = _Glb()
    m = g.maillage(sommets, faces)
    g.maillages[m]["primitives"][0]["extensions"] = {"KHR_draco_mesh_compression": {"bufferView": 0,
                                                                                     "attributes": {}}}
    n = g.noeud(mesh=m)
    g.animation([(n, "translation", [0.0, 1.0], [[0, 0, 0], [1, 0, 0]], "LINEAR")])
    rapport = _mesurer(g.ecrire(tmp_path / "draco.glb", [n]))
    assert rapport["geometrie"]["mesurable"] is False
    assert "compressée" in rapport["geometrie"]["motif"]
    clip = rapport["animations"][0]
    assert clip["mesurable"] is False and clip["fige"] is None
    assert clip["description"]["pilotage"]["pilote_une_surface"] is True
