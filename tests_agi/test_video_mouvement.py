"""Vidéo → mouvement (video_mouvement.py) : faux extracteur et faux convertisseur injectés, aucun modèle chargé.

La vidéo d'entrée est fabriquée par ffmpeg (mire de test) : seule la préparation (coupe, 30 images/s) la lit.
"""
from __future__ import annotations

import math
import shutil
import subprocess

import numpy as np
import pytest

import video_mouvement as vm

from test_juge_3d_phrase_mouvement import FauxEvaluateur, _bvh_gabarit

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")


def _video(chemin, duree=2.0, cadence=50):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc=size=160x120:rate=%d:duration=%g" % (cadence, duree), "-pix_fmt", "yuv420p",
                    str(chemin)], check=True)
    return chemin


def _corps_tourne(n=60, lacet_deg=90.0, hauteur_sol=0.37):
    """22 articulations ordre SMPL, Y haut, face à +X (lacet 90°), pieds à `hauteur_sol`, bras qui oscillent."""
    p = np.zeros((n, 22, 3))
    base = np.zeros((22, 3))
    base[:, 1] = np.linspace(1.7, 0.0, 22)          # étendue verticale 1,7 m
    base[0, 1] = 0.95
    # face à +Z quand avant = haut × (D − G) pointe en +Z : hanche et épaule droites en −X, gauches en +X
    base[1], base[2] = (0.1, 0.9, 0.0), (-0.1, 0.9, 0.0)
    base[16], base[17] = (0.2, 1.4, 0.0), (-0.2, 1.4, 0.0)
    a = math.radians(lacet_deg)
    r = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    for k in range(n):
        q = base.copy()
        q[20:22, 1] += 0.2 * math.sin(2 * math.pi * k / 30.0)
        p[k] = q @ r.T + np.array([3.0, hauteur_sol, -2.0])
    return p


def test_convention_humanml3d_sol_origine_et_face_avant():
    pos, info = vm.convention_humanml3d(_corps_tourne())
    assert abs(pos[:, :, 1].min()) < 1e-9                      # au sol
    assert np.allclose(pos[0, 0, [0, 2]], 0.0, atol=1e-9)      # racine de la 1re image à l'origine du plan
    travers = (pos[0, 2] - pos[0, 1]) + (pos[0, 17] - pos[0, 16])
    avant = np.cross([0.0, 1.0, 0.0], travers)
    assert avant[2] > 0 and abs(avant[0]) < 1e-9               # face à +Z
    assert abs(abs(info["lacet_initial_deg"]) - 90.0) < 1e-6
    # aucune déformation : distances entre articulations gardées
    brut = _corps_tourne()[:, :22]
    assert np.allclose(np.linalg.norm(pos[:, 5] - pos[:, 9], axis=-1),
                       np.linalg.norm(brut[:, 5] - brut[:, 9], axis=-1))


def test_reechantillonnage_garde_la_duree():
    p = np.random.default_rng(0).normal(size=(91, 22, 3))       # 3 s à 30 images/s
    q = vm.reechantillonner(p, 30.0, 20.0)
    assert q.shape == (61, 22, 3)
    assert np.allclose(q[0], p[0]) and np.allclose(q[-1], p[-1])
    assert np.allclose(q[2], p[3])                              # t = 0,1 s


def test_chaine_complete_avec_faux_modeles(tmp_path):
    video = _video(tmp_path / "v.mp4", duree=2.0, cadence=50)
    vus = {}

    def faux_extracteur(v, dossier, *, appareil, camera):
        vus["extracteur"] = {"video": v, "appareil": appareil, "camera": camera}
        return {"ok": True, "articulations": _corps_tourne(n=60), "cadence": 30.0}

    def faux_convertisseur(positions, bvh):
        vus["positions"] = positions
        _bvh_gabarit(bvh, n=len(positions), pas=1.0 / 20.0)               # gabarit de MoMask, immobile
        return {"ok": True, "bvh": str(bvh)}

    ev = FauxEvaluateur({"ik": 0, "appuis": 0}, {"a person dances": 0, "a person walks": 1})
    r = vm.extraire(video, tmp_path / "sortie", appareil="cpu", debut_s=0.5, duree_s=1.0,
                    phrase="a person dances", temoins=["a person walks"],
                    extracteur=faux_extracteur, convertisseur=faux_convertisseur, evaluateur=ev)
    assert r["ok"], r.get("motif")
    prep = r["video_preparee"]["preparee"]
    assert prep["cadence"] == 30.0 and abs(prep["duree_s"] - 1.0) < 0.1     # coupe et cadence de GVHMR
    assert vus["extracteur"]["appareil"] == "cpu" and vus["extracteur"]["camera"] == "statique"
    assert vus["positions"].shape == (40, 22, 3)                             # 60 images à 30/s → 40 à 20/s
    assert abs(vus["positions"][:, :, 1].min()) < 1e-9
    assert r["appuis"]["avant"] is not None
    assert r["juge_final"]["utilisable"] is not None
    assert r["phrase"]["mesurable"] and r["phrase"]["rangs"]["ik"][0] == 1
    assert (tmp_path / "sortie" / "rapport.json").is_file()


def test_echec_d_extraction_rendu_sans_exception(tmp_path):
    video = _video(tmp_path / "v.mp4", duree=1.0, cadence=25)
    r = vm.extraire(video, tmp_path / "s", extracteur=lambda *a, **k: {"ok": False, "motif": "pas de personne"})
    assert not r["ok"] and r["motif"] == "pas de personne"
    assert (tmp_path / "s" / "rapport.json").is_file()


def test_camera_inconnue_refusee(tmp_path):
    with pytest.raises(ValueError):
        vm.extraire_gvhmr(tmp_path / "v.mp4", tmp_path, camera="drone")


def test_video_de_controle_demandee_a_l_extracteur(tmp_path):
    video = _video(tmp_path / "v.mp4", duree=1.0, cadence=25)
    vus = {}

    def faux(v, dossier, **options):
        vus.update(options)
        return {"ok": False, "motif": "arrêt du test"}

    vm.extraire(video, tmp_path / "s", controle=True, extracteur=faux)
    assert vus.get("controle") is True


# ---------------------------------------------------------------------------------------------------------------
# Voie « rotations » (06/12/2026) : les rotations de l'extracteur, recalées sur la pose de repos du gabarit.
# ---------------------------------------------------------------------------------------------------------------
_NOMS_GABARIT = ["Hips", "LeftUpLeg", "LeftLeg", "LeftFoot", "LeftToe", "RightUpLeg", "RightLeg", "RightFoot",
                 "RightToe", "Spine", "Spine1", "Spine2", "Neck", "Head", "LeftShoulder", "LeftArm", "LeftForeArm",
                 "LeftHand", "RightShoulder", "RightArm", "RightForeArm", "RightHand"]
_PARENTS_GABARIT = [-1, 0, 1, 2, 3, 0, 5, 6, 7, 0, 9, 10, 11, 12, 11, 14, 15, 16, 11, 18, 19, 20]
_DECALAGES_GABARIT = np.array([
    [-0.002, -0.223, 0.028], [0.07, -0.091, -0.007], [0.034, -0.375, -0.004], [-0.014, -0.398, -0.044],
    [0.026, -0.056, 0.119], [-0.068, -0.091, -0.004], [-0.038, -0.383, -0.009], [0.016, -0.398, -0.042],
    [-0.025, -0.048, 0.123], [-0.003, 0.109, -0.027], [0.005, 0.135, 0.001], [0.001, 0.053, 0.025],
    [-0.003, 0.214, -0.043], [0.005, 0.065, 0.051], [0.079, 0.122, -0.034], [0.091, 0.03, -0.009],
    [0.26, -0.013, -0.027], [0.249, 0.009, -0.001], [-0.082, 0.119, -0.039], [-0.096, 0.033, -0.009],
    [-0.254, -0.013, -0.021], [-0.255, 0.008, -0.006]])


def _gabarit_bvh(chemin):
    """BVH hiérarchique au gabarit de MoMask (parents et décalages de visualization/data/template.bvh)."""
    enfants = [[c for c, p in enumerate(_PARENTS_GABARIT) if p == j] for j in range(22)]
    lignes = ["HIERARCHY"]

    def ecrire(j, prof):
        t = "  " * prof
        lignes.append(t + ("ROOT " if j == 0 else "JOINT ") + _NOMS_GABARIT[j])
        lignes.append(t + "{")
        lignes.append(t + "  OFFSET %f %f %f" % tuple(_DECALAGES_GABARIT[j]))
        lignes.append(t + ("  CHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation" if j == 0
                           else "  CHANNELS 3 Zrotation Yrotation Xrotation"))
        for c in enfants[j]:
            ecrire(c, prof + 1)
        if not enfants[j]:
            lignes.extend([t + "  End Site", t + "  {", t + "    OFFSET 0 0.05 0", t + "  }"])
        lignes.append(t + "}")

    ecrire(0, 0)
    lignes.extend(["MOTION", "Frames: 1", "Frame Time: 0.05", " ".join(["0"] * (6 + 3 * 21))])
    chemin.write_text("\n".join(lignes) + "\n")
    return chemin


def _salto_smpl(n=90, cadence=30.0):
    """Corps SMPL au repos DIFFÉRENT du gabarit (directions tournées de quelques degrés, segments 10 % plus longs),
    qui fait un tour complet tête en bas (salto arrière) en avançant, membres animés en douceur."""
    from scipy.spatial.transform import Rotation as R
    rng = np.random.default_rng(3)
    smpl = np.array(vm.SMPL_DU_GABARIT)
    repos = np.zeros((22, 3))
    for i, s in enumerate(smpl):
        repos[s] = R.from_rotvec(rng.normal(0, np.radians(6), 3)).apply(_DECALAGES_GABARIT[i]) * 1.1
    t = np.arange(n) / cadence
    locales = np.zeros((n, 22, 3, 3))
    locales[:, 0] = R.from_euler("x", (-2 * np.pi * t / t[-1])[:, None]).as_matrix()          # tour complet sur le clip
    for j in range(1, 22):
        axe = rng.normal(size=3)
        axe /= np.linalg.norm(axe)
        locales[:, j] = R.from_rotvec(np.outer(0.4 * np.sin(2 * np.pi * t * (0.5 + 0.1 * j)), axe)).as_matrix()
    monde = np.zeros_like(locales)
    pos = np.zeros((n, 22, 3))
    pos[:, 0] = np.stack([np.zeros(n), 1.0 + 0.5 * np.sin(np.pi * t / t[-1]), 0.8 * t], axis=1)
    for j, q in enumerate(vm.PARENTS_SMPL):
        if q < 0:
            monde[:, j] = locales[:, j]
            continue
        monde[:, j] = monde[:, q] @ locales[:, j]
        pos[:, j] = pos[:, q] + np.einsum("tab,b->ta", monde[:, q], repos[j])
    return pos, monde


def test_voie_rotations_garde_chaque_direction_et_la_continuite_du_salto(tmp_path):
    import transfert_mouvement as tm
    from juge_3d import source_mouvement as sm
    pos, monde = _salto_smpl()
    gabarit = _gabarit_bvh(tmp_path / "gabarit.bvh")
    recalage = vm.recalage_de_repos(pos, monde, _DECALAGES_GABARIT, _PARENTS_GABARIT)
    r = vm.ecrire_bvh_rotations(pos, monde, recalage, tmp_path / "salto.bvh", cadence=30.0, gabarit=gabarit)
    assert r["ok"], r
    b = tm.lire_bvh(r["bvh"])
    cin = tm.cinematique_bvh(b)
    smpl = vm.SMPL_DU_GABARIT
    for c, q in enumerate(_PARENTS_GABARIT):
        if q < 0:
            continue
        a = cin["positions"][:, c] - cin["positions"][:, q]
        v = pos[:, smpl[c]] - pos[:, smpl[q]]
        cos = np.einsum("ti,ti->t", a, v) / (np.linalg.norm(a, axis=1) * np.linalg.norm(v, axis=1))
        ecart = np.degrees(np.arccos(np.clip(cos, -1, 1)))
        if _PARENTS_GABARIT.count(q) == 1:
            assert ecart.max() < 0.5, _NOMS_GABARIT[c]
        else:
            # os à plusieurs enfants (bassin, haut du dos) : la forme de repos diffère, l'écart est un recalage fixe
            # (meilleur ajustement rigide), jamais un écart qui varie dans le temps
            assert ecart.max() < 20.0 and ecart.std() < 0.01, _NOMS_GABARIT[c]
    # un tour en 90 images : 4° par image ; aucune image ne bascule (la cinématique inverse des positions y sautait)
    m = sm.mesurer(r["bvh"])
    assert m["mesures"]["sauts"]["par_os"]["Hips"]["angle_par_image_deg"]["max"] < 6.0


def test_rotations_extracteur_absentes_pour_un_extracteur_de_positions(tmp_path):
    np.savez(tmp_path / "x.npz", articulations=np.zeros((3, 22, 3)), cadence=30.0)
    assert vm.rotations_extracteur({"npz": str(tmp_path / "x.npz")}) is None


def test_flowhmr_plusieurs_personnes_retient_la_plus_grande_vignette(tmp_path):
    from PIL import Image
    import flowhmr_espace as fe
    galerie = []
    for k, taille in enumerate([(40, 90), (160, 380), (60, 120)]):
        chemin = tmp_path / ("%d.jpg" % k)
        Image.new("RGB", taille).save(chemin)
        galerie.append({"image": str(chemin), "caption": "Person %d" % k})
    menu = {"__type__": "update", "choices": [["Person %d" % k, "Person %d" % k] for k in range(3)]}
    choix = fe.sujet_principal([galerie, menu, None, None, None, "Plusieurs personnes"])
    assert choix["indice"] == 1 and choix["valeur"] == "Person 1" and choix["personnes"] == 3
    assert fe.sujet_principal([None, None, "échec"]) is None


def test_flowhmr_galerie_enveloppee_et_vignettes_distantes(tmp_path):
    """Réponse réelle de l'Espace (06/12/2026) : galerie dans une mise à jour {visible, value}, vignettes restées sur
    le serveur (/tmp/gradio/…) qu'il faut rapatrier."""
    from PIL import Image
    import flowhmr_espace as fe
    locales = {}
    for k, taille in enumerate([(50, 100), (30, 60), (200, 420)]):
        chemin = tmp_path / ("v%d.jpg" % k)
        Image.new("RGB", taille).save(chemin)
        locales["/tmp/gradio/serveur/%d.jpg" % k] = chemin
    galerie = {"visible": True, "value": [{"image": d, "caption": "Person %d" % k} for k, d in enumerate(locales)]}
    choix = fe.sujet_principal([galerie, {"choices": []}, None], recuperer=lambda c: locales[c])
    assert choix["indice"] == 2 and choix["valeur"] == "Person 2"
