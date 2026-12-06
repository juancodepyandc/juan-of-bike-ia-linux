"""Physique secondaire mesurée — sur des formes élémentaires dont la réponse est connue.

Aucune forme ne représente un sujet : un buste en tube, deux bras en tubes et un pan rectangulaire (une feuille)
dont le bord haut est cousu aux deux bras, des poids qui mêlent les deux bras sur le pan (le défaut du banc du
21/11/2026), et un clip où les bras battent. Les GLB sont écrits octet par octet (JSON + tampon), sans moteur.
"""
from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path

import numpy as np

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import secondaire  # noqa: E402


# --------------------------------------------------------------------------- écriture d'un GLB skinné animé

def ecrire_glb(chemin: Path, sommets, faces, joints, poids, articulations, canaux=None) -> Path:
    """GLB skinné minimal. `articulations` : (nom, parent, position monde au repos) ; `joints`/`poids` : N×4.
    `canaux` : liste de (articulation, chemin, instants, valeurs) en interpolation LINEAR."""
    binaire = bytearray()
    vues, accesseurs = [], []

    def ajouter(tableau: np.ndarray, type_acc: str, composante: int, bornes: bool = False) -> int:
        tableau = np.ascontiguousarray(tableau)
        while len(binaire) % 4:
            binaire.append(0)
        vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": tableau.nbytes})
        binaire.extend(tableau.tobytes())
        acc = {"bufferView": len(vues) - 1, "componentType": composante, "count": len(tableau), "type": type_acc}
        if bornes:
            plat = tableau.reshape(len(tableau), -1)
            acc["min"], acc["max"] = plat.min(0).tolist(), plat.max(0).tolist()
        accesseurs.append(acc)
        return len(accesseurs) - 1

    sommets = np.asarray(sommets, np.float32)
    attributs = {"POSITION": ajouter(sommets, "VEC3", 5126, bornes=True),
                 "JOINTS_0": ajouter(np.asarray(joints, np.uint16), "VEC4", 5123),
                 "WEIGHTS_0": ajouter(np.asarray(poids, np.float32), "VEC4", 5126)}
    indices = ajouter(np.asarray(faces, np.uint32).reshape(-1), "SCALAR", 5125)
    ibm = []
    for _, _, position in articulations:
        m = np.eye(4)
        m[:3, 3] = -np.asarray(position, float)
        ibm.append(m.T.reshape(-1))
    acc_ibm = ajouter(np.asarray(ibm, np.float32), "MAT4", 5126)
    noeuds = [{"name": "racine", "children": [1]}, {"name": "maillage", "mesh": 0, "skin": 0}]
    for nom, parent, position in articulations:
        local = np.asarray(position, float) - (np.asarray(articulations[parent][2], float) if parent >= 0 else 0)
        noeuds.append({"name": nom, "translation": local.tolist()})
    for k, (_, parent, _) in enumerate(articulations):
        (noeuds[0] if parent < 0 else noeuds[2 + parent]).setdefault("children", []).append(2 + k)
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": noeuds,
            "meshes": [{"primitives": [{"attributes": attributs, "indices": indices}]}],
            "skins": [{"joints": [2 + k for k in range(len(articulations))], "inverseBindMatrices": acc_ibm}]}
    if canaux:
        anim = {"name": "clip", "channels": [], "samplers": []}
        for articulation, chemin_, instants, valeurs in canaux:
            valeurs = np.asarray(valeurs, np.float32)
            anim["samplers"].append({"input": ajouter(np.asarray(instants, np.float32), "SCALAR", 5126, bornes=True),
                                     "output": ajouter(valeurs, {3: "VEC3", 4: "VEC4"}[valeurs.shape[1]], 5126),
                                     "interpolation": "LINEAR"})
            anim["channels"].append({"sampler": len(anim["samplers"]) - 1,
                                     "target": {"node": 2 + articulation, "path": chemin_}})
        gltf["animations"] = [anim]
    while len(binaire) % 4:
        binaire.append(0)
    gltf.update({"buffers": [{"byteLength": len(binaire)}], "bufferViews": vues, "accessors": accesseurs})
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    corps = struct.pack("<II", len(texte), 0x4E4F534A) + texte + struct.pack("<II", len(binaire), 0x004E4942) + binaire
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(corps)) + corps)
    return chemin


def tube(points, rayon, tours=24):
    """Tube fermé (bouchons en éventail) le long d'une polyligne : (sommets, faces)."""
    p = np.asarray(points, float)
    t = np.gradient(p, axis=0)
    t /= np.linalg.norm(t, axis=1, keepdims=True)
    ref = np.array([0.0, 0.0, 1.0])
    phi = np.linspace(0, 2 * np.pi, tours, endpoint=False)
    anneaux = []
    for c, tt in zip(p, t):
        u = ref - (ref @ tt) * tt
        u /= np.linalg.norm(u)
        v = np.cross(tt, u)
        anneaux.append(c + rayon * (np.cos(phi)[:, None] * u + np.sin(phi)[:, None] * v))
    sommets = np.concatenate(anneaux + [p[:1], p[-1:]])
    n = len(p)
    faces = []
    for i in range(n - 1):
        for j in range(tours):
            a, b = i * tours + j, i * tours + (j + 1) % tours
            faces += [(a, b, b + tours), (a, b + tours, a + tours)]
    for j in range(tours):
        faces.append((n * tours, (j + 1) % tours, j))
        faces.append((n * tours + 1, (n - 1) * tours + j, (n - 1) * tours + (j + 1) % tours))
    return sommets, np.asarray(faces)


def _lisse(t):
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


# Squelette : bassin, dos, poitrine ; chaque bras sous une clavicule (deux membres éloignés : leur ancêtre commun,
# la poitrine, est à deux générations de chacun).
ARTICULATIONS = [("os_0", -1, (0.0, 0.9, 0.0)), ("os_1", 0, (0.0, 1.15, 0.0)), ("os_2", 1, (0.0, 1.4, 0.0)),
                 ("os_3", 2, (0.08, 1.38, 0.0)), ("os_4", 3, (0.15, 1.35, 0.0)), ("os_5", 4, (0.45, 1.35, 0.0)),
                 ("os_6", 2, (-0.08, 1.38, 0.0)), ("os_7", 6, (-0.15, 1.35, 0.0)), ("os_8", 7, (-0.45, 1.35, 0.0))]
BRAS_G, BRAS_D, POITRINE = 4, 7, 2
PAS = 0.05


def cape_sur_deux_bras(chemin: Path, battement: float = 0.6, periode: float = 1.0, duree: float = 2.0,
                       avec_cape: bool = True, poids_sains: bool = False, voyage: float = 0.0) -> Path:
    """Buste, deux bras et (si `avec_cape`) un pan cousu aux deux bras par son bord haut, derrière le buste.

    Poids du pan : mélange des deux bras selon x (le défaut) ; `poids_sains` : le pan porté par la poitrine.
    Clip : les deux bras battent de ±`battement` rad (rotation autour de z) à la `periode` donnée."""
    sommets, faces, joints, poids = [], [], [], []

    def morceau(s, f, j, w):
        base = sum(len(x) for x in sommets)
        sommets.append(np.asarray(s, float))
        faces.append(np.asarray(f) + base)
        joints.append(np.asarray(j))
        poids.append(np.asarray(w, float))
        return base

    # Buste : tube vertical mince (rayon 4 cm), poids bassin → dos → poitrine selon la hauteur.
    s, f = tube([(0.0, y, 0.0) for y in np.arange(0.9, 1.4 + 1e-9, PAS)], 0.04)
    y = s[:, 1]
    t = _lisse((y - 0.9) / 0.5)
    j = np.tile([0, 1, 2, 0], (len(s), 1))
    w = np.stack([np.clip(1 - 2 * t, 0, 1), 1 - np.abs(2 * t - 1), np.clip(2 * t - 1, 0, 1), 0 * t], axis=1)
    morceau(s, f, j, w)
    # Bras : tubes horizontaux (rayon 5 cm) ; anneau j = 12 : le point (x, 1,35, −0,05) du dos du bras.
    bases = {}
    for cote, (bras, avant_bras) in ((1, (BRAS_G, BRAS_G + 1)), (-1, (BRAS_D, BRAS_D + 1))):
        xs = cote * np.arange(0.15, 0.75 + 1e-9, PAS)
        s, f = tube([(x, 1.35, 0.0) for x in xs], 0.05)
        u = _lisse((np.abs(s[:, 0]) - 0.35) / 0.2)
        j = np.tile([bras, avant_bras, 0, 0], (len(s), 1))
        w = np.stack([1 - u, u, 0 * u, 0 * u], axis=1)
        bases[cote] = (morceau(s, f, j, w), xs)
    if avec_cape:
        colonnes = np.round(np.arange(-0.45, 0.45 + 1e-9, PAS), 6)
        lignes = np.arange(1.35, 0.45 - 1e-9, -PAS)
        grille = np.full((len(lignes), len(colonnes)), -1, dtype=np.int64)
        libres, j_c, w_c = [], [], []
        total = sum(len(x) for x in sommets)
        for a, yy in enumerate(lignes):
            for b, x in enumerate(colonnes):
                if a == 0 and abs(x) >= 0.15 - 1e-9:
                    base, xs = bases[1 if x > 0 else -1]
                    k = int(np.argmin(np.abs(xs - x)))
                    grille[a, b] = base + k * 24 + 12            # sommet du dos du bras, partagé
                    continue
                grille[a, b] = total + len(libres)
                libres.append((x, yy, -0.05))
                if poids_sains:
                    j_c.append([POITRINE, 0, 0, 0])
                    w_c.append([1.0, 0, 0, 0])
                else:
                    g = float(_lisse((x + 0.15) / 0.3))
                    j_c.append([BRAS_G, BRAS_D, 0, 0])
                    w_c.append([g, 1 - g, 0, 0])
        f = []
        for a in range(len(lignes) - 1):
            for b in range(len(colonnes) - 1):
                p, q, r, s_ = grille[a, b], grille[a, b + 1], grille[a + 1, b + 1], grille[a + 1, b]
                f += [(p, q, r), (p, r, s_)]
        sommets.append(np.asarray(libres))
        faces.append(np.asarray(f))
        joints.append(np.asarray(j_c))
        poids.append(np.asarray(w_c))
    instants = np.arange(0.0, duree + 1e-9, 1.0 / 30.0)
    theta = battement * np.sin(2 * np.pi * instants / periode)
    q_g = np.stack([0 * theta, 0 * theta, np.sin(theta / 2), np.cos(theta / 2)], axis=1)
    q_d = np.stack([0 * theta, 0 * theta, -np.sin(theta / 2), np.cos(theta / 2)], axis=1)
    canaux = [(BRAS_G, "rotation", instants, q_g), (BRAS_D, "rotation", instants, q_d)] if battement else None
    if voyage:
        # Le corps entier avance (marche) : la racine se translate de `voyage` m/s le long de z.
        trajet = np.stack([0 * instants, 0.9 + 0 * instants, voyage * instants], axis=1)
        canaux = (canaux or []) + [(0, "translation", instants, trajet)]
    return ecrire_glb(chemin, np.concatenate(sommets), np.concatenate(faces), np.concatenate(joints),
                      np.concatenate(poids), ARTICULATIONS, canaux)


# --------------------------------------------------------------------------- outils de mesure

def test_la_correlation_decalee_retrouve_un_retard_connu():
    t = np.arange(200)
    reference = np.stack([np.sin(t / 7.0), np.cos(t / 11.0), 0 * t], axis=1)
    signal = np.roll(reference, 5, axis=0)
    rho = secondaire.correlation_decalee(reference, signal, 20)
    assert int(np.nanargmax(rho)) == 5
    assert rho[5] > 0.99


def test_kabsch_retrouve_un_mouvement_rigide_sans_residu():
    rng = np.random.default_rng(1)
    x0 = rng.normal(size=(50, 3))
    angles = np.linspace(0, 1.0, 10)
    r = np.stack([[[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]] for a in angles])
    x = np.einsum("tij,nj->tni", r, x0) + np.array([0.3, -0.2, 0.1])
    r_est, _, residu = secondaire.kabsch(x0, x)
    assert np.allclose(r_est, r, atol=1e-9)
    assert residu.max() < 1e-9


# --------------------------------------------------------------------------- parties libres

def test_un_corps_sans_pan_n_a_aucune_partie_libre_et_le_dit(tmp_path):
    rapport = secondaire.mesurer(cape_sur_deux_bras(tmp_path / "sans.glb", avec_cape=False))
    assert rapport["mesurable"] is True
    assert rapport["nombre_de_parties"] == 0
    assert "aucune partie libre" in rapport["conclusion"]


def test_un_pan_cousu_a_deux_bras_est_une_partie_libre_suspecte(tmp_path):
    rapport = secondaire.mesurer(cape_sur_deux_bras(tmp_path / "cape.glb"))
    assert rapport["nombre_de_parties"] == 1
    partie = rapport["parties"][0]
    assert partie["forme"] == "feuille"
    # Le pan tombe sous les bras : il dépasse de son attache bien plus que le rayon d'un bras.
    assert partie["etendue"] > 2 * partie["rayon_porteur"]
    assert {"os_4", "os_7"} <= set(partie["attache"]["os"])
    # Les poids mêlent deux membres éloignés sur plus du quart de l'aire : suspect.
    assert partie["part_membres_eloignes"] > secondaire.MELANGE_SUSPECT
    clip = partie["clips"][0]
    assert any("membres éloignés" in c for c in clip["constats"])
    # Le bas suit ses bras sans aucun retard.
    assert clip["retard"]["retard_s"] == 0.0
    assert clip["suivi_rigide"]["part_rigide_membre_eloigne"] > 0.0


def test_un_pan_porte_par_le_buste_n_est_pas_suspect(tmp_path):
    rapport = secondaire.mesurer(cape_sur_deux_bras(tmp_path / "sain.glb", poids_sains=True))
    partie = rapport["parties"][0]
    assert partie["part_membres_eloignes"] == 0.0
    assert partie["clips"][0]["suivi_rigide"]["part_rigide_membre_eloigne"] == 0.0


def test_un_fichier_sans_peau_n_est_pas_mesurable(tmp_path):
    chemin = tmp_path / "vide.glb"
    texte = json.dumps({"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": []}], "nodes": []}).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    corps = struct.pack("<II", len(texte), 0x4E4F534A) + texte
    chemin.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(corps)) + corps)
    rapport = secondaire.mesurer(chemin)
    assert rapport["mesurable"] is False
    assert "aucune peau" in rapport["motif"]


def test_le_tremblement_est_un_zigzag_et_non_un_passage_par_zero():
    """Définition du 05/12/2026 : une oscillation lisse n'est pas un tremblement, une alternance d'une image à
    l'autre en est un."""
    t = np.arange(120) / 30.0
    for f in (1.0, 3.0, 5.0, 7.5):                       # au moins quatre images par période
        x = np.zeros((len(t), 1, 3))
        x[:, 0, 0] = 0.05 * np.sin(2 * np.pi * f * t + 0.3)
        assert secondaire._inversions(x, 1.0) == 0.0, f
    alterne = np.zeros((len(t), 1, 3))
    alterne[:, 0, 1] = 1e-3 * (-1.0) ** np.arange(len(t))   # fréquence de Nyquist
    assert secondaire._inversions(alterne, 1.0) == 1.0
    # Une balançoire lente (1 Hz) portant un tremblement dont l'accélération domine : il est compté.
    melange = np.zeros((len(t), 1, 3))
    melange[:, 0, 0] = 0.05 * np.sin(2 * np.pi * t)
    melange[:, 0, 1] += 1e-3 * (-1.0) ** np.arange(len(t))
    assert secondaire._inversions(melange, 1.0) > 0.5
    # Sous le bruit d'arrondi des flottants 32 bits : rien n'est compté.
    assert secondaire._inversions(alterne * 1e-9, 1.0) == 0.0


def test_tenue_contre_la_gravite_distingue_drap_tenu_vol_et_appui():
    """Ajout du 06/12/2026 : un pan tenu au-dessus de son attache plus longtemps qu'un vol balistique est mesuré ;
    un vol (lancé puis retombé) et un pan posé sur le corps ne le sont pas."""
    import numpy as np
    from juge_3d.secondaire import GRAVITE, tenue_contre_gravite
    h, nt = 1 / 30, 60
    t = np.arange(nt) * h
    xa = np.zeros((nt, 4, 3))                       # attache au niveau y = 0
    corps = np.full((nt, 1, 3), 10.0)               # corps loin de la partie
    tenu = np.zeros((nt, 3, 3))
    tenu[:, :, 1] = 0.3                             # drap tenu 30 cm au-dessus pendant 2 s
    v0 = 3.0                                        # vol : lancé à 3 m/s, culmine à v0²/2g = 46 cm
    vol = np.zeros((nt, 3, 3))
    vol[:, :, 1] = np.maximum(v0 * t - 0.5 * GRAVITE * t ** 2, -0.1)[:, None]
    r_tenu = tenue_contre_gravite(tenu, xa, corps, h, 0.001, 0.02)
    r_vol = tenue_contre_gravite(vol, xa, corps, h, 0.001, 0.02)
    assert r_tenu["part_des_points"] == 1.0 and r_tenu["duree_max_s"] > 1.9
    assert r_vol["part_des_points"] == 0.0 and r_vol["part_au_dessus_sans_appui"] > 0
    pose = tenue_contre_gravite(tenu, xa, tenu.copy() - [0, 0.005, 0], h, 0.001, 0.02)   # posé sur le corps
    assert pose["part_des_points"] == 0.0


def test_le_suivi_d_un_membre_eloigne_ignore_le_trajet_du_corps(tmp_path):
    """Marche (06/12/2026) : le déplacement commun du corps ne doit ni créer ni masquer le suivi d'un bras."""
    def part(**kw):
        clip = secondaire.mesurer(cape_sur_deux_bras(tmp_path / ("%d.glb" % len(list(tmp_path.iterdir()))),
                                                     **kw))["parties"][0]["clips"][0]
        return clip["suivi_rigide"]
    cousue, cousue_marche = part(), part(voyage=1.4)
    assert cousue["part_rigide_membre_eloigne"] > 0.3
    assert cousue_marche["part_rigide_membre_eloigne"] == cousue["part_rigide_membre_eloigne"]
    # La mesure absolue, elle, gonfle dès que le corps avance : c'était le faux positif de la marche.
    assert cousue_marche["part_rigide_membre_eloigne_absolu"] > cousue["part_rigide_membre_eloigne_absolu"]
    assert part(poids_sains=True, voyage=1.4)["part_rigide_membre_eloigne"] == 0.0
