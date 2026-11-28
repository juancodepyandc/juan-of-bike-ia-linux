"""Contre-épreuves du chantier « transfert d'un mouvement » (21/11/2026).

Écrites par le contradicteur de l'écrivain : chaque test porte une affirmation que la correction de l'écrivain doit
tenir. Un test qui ÉCHOUE prouve un défaut (le docstring dit lequel) ; un test qui passe est une contre-preuve
tenue. Aucun réseau, aucun GPU : numpy seul, et Blender en arrière-plan pour les tests de bout en bout (sautés
proprement si Blender est introuvable).
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import numpy as np
import pytest

_SERVICES = Path(__file__).resolve().parent.parent / "application" / "python-services"
if str(_SERVICES) not in sys.path:
    sys.path.insert(0, str(_SERVICES))

import transfert_mouvement as tm  # noqa: E402

try:  # les aides de l'écrivain (squelette cible, écriture d'un GLB, transfert de référence)
    import test_mouvement_transfert as W  # type: ignore  # noqa: E402
except ImportError:  # pragma: no cover - collecté hors du dossier tests_agi
    import importlib.util as _iu

    _spec = _iu.spec_from_file_location("test_mouvement_transfert", Path(__file__).with_name("test_mouvement_transfert.py"))
    W = _iu.module_from_spec(_spec)
    _spec.loader.exec_module(W)  # type: ignore[union-attr]

DEG = math.pi / 180.0


# --------------------------------------------------------------------------- aides : BVH et squelettes variés

def _source_avec_bras_a(angle_sous_horizontale_deg: float) -> list:
    """SOURCE de l'écrivain dont les bras reposent à l'angle donné sous l'horizontale (0 = pose en T)."""
    out = []
    for nom, p, off in W.SOURCE:
        if ("Arm" in nom or "Hand" in nom) and "Shoulder" not in nom:
            o = np.asarray(off, dtype=np.float64)
            cote = math.copysign(1.0, o[0])
            a = angle_sous_horizontale_deg * DEG
            off = tuple(np.linalg.norm(o) * np.array([cote * math.cos(a), -math.sin(a), 0.0]))
        out.append((nom, p, off))
    return out


def _ecrire_bvh(chemin: Path, source: list, ordre_racine: str = "Zrotation Yrotation Xrotation",
                ordre_os: str = "Zrotation Yrotation Xrotation", images: int = W.IMAGES, pas: float = W.PAS,
                angles=W._angles_source, z_haut: bool = False) -> None:
    """BVH de `source` ; les angles (Z, Y, X) de `angles(k)` sont rangés dans l'ordre des canaux demandé.

    `z_haut` : le même mouvement dans un monde où +Z est la verticale (rotation de +90° autour de X de tout le monde :
    positions (x, y, z) -> (x, -z, y), rotations R·W·Rᵀ, soit des canaux « Yrotation Zrotation Xrotation » de
    valeurs (-z, y, x))."""
    enfants: dict[int, list[int]] = {}
    for i, (_, p, _) in enumerate(source):
        enfants.setdefault(p, []).append(i)
    lignes = ["HIERARCHY"]

    def ecrire(i: int, niveau: int) -> None:
        nom, p, off = source[i]
        tab = "\t" * niveau
        lignes.append("%s%s %s" % (tab, "ROOT" if p < 0 else "JOINT", nom))
        lignes.append(tab + "{")
        o = tuple(off) if not z_haut else (off[0], -off[2], off[1])
        lignes.append("%s\tOFFSET %.6f %.6f %.6f" % ((tab,) + o))
        if p < 0 and z_haut:
            lignes.append("%s\tCHANNELS 6 Xposition Yposition Zposition Yrotation Zrotation Xrotation" % tab)
        elif z_haut:
            lignes.append("%s\tCHANNELS 3 Yrotation Zrotation Xrotation" % tab)
        elif p < 0:
            lignes.append("%s\tCHANNELS 6 Xposition Yposition Zposition %s" % (tab, ordre_racine))
        else:
            lignes.append("%s\tCHANNELS 3 %s" % (tab, ordre_os))
        for c in enfants.get(i, []):
            ecrire(c, niveau + 1)
        if not enfants.get(i):
            lignes.extend([tab + "\tEnd Site", tab + "\t{", tab + "\t\tOFFSET %.6f %.6f %.6f" % tuple(
                0.5 * np.asarray(o)), tab + "\t}"])
        lignes.append(tab + "}")

    ecrire(0, 0)
    lignes += ["MOTION", "Frames: %d" % images, "Frame Time: %.6f" % pas]
    for k in range(images):
        a = angles(k)
        u = k / max(images - 1, 1)
        vals = [0.0, 0.93 + 0.02 * math.sin(2 * math.pi * u), 0.3 * u]
        if z_haut:
            vals = [vals[0], -vals[2], vals[1]]
        for nom, p, _ in source:
            z, y, x = a.get(nom, (0.0, 0.0, 0.0))
            if z_haut:
                vals += [-z, y, x]
                continue
            par_axe = {"Z": z, "Y": y, "X": x}
            ordre = ordre_racine if p < 0 else ordre_os
            vals += [par_axe[c[0].upper()] for c in ordre.split()]
        lignes.append(" ".join("%.6f" % v for v in vals))
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")


def _cible_en_t(rng: np.random.Generator):
    """Cible en T (bras horizontaux), proportions ×1,12, repères (roulis) quelconques."""
    noms, parents, pos, rot = [], [], [], []
    for nom, p, off in W.SOURCE:
        o = np.asarray(off, dtype=np.float64) * 1.12
        noms.append(W.CIBLE_NOM.get(nom, "mixamorig:" + nom))
        parents.append(p)
        pos.append((pos[p] if p >= 0 else np.array([0.0, 1.0, 0.0])) + o)
        rot.append(W._aleatoire_rotation(rng))
    return noms, parents, np.array(pos), np.array(rot)


# --------------------------------------------------------------------------- 1. retouche de racine encore appliquée

def _importer_bake():
    import mocap_bake_bpy  # bpy n'est importé que dans Blender : le module se charge hors de Blender

    return mocap_bake_bpy


def test_sanitize_ne_touche_que_la_translation_quel_que_soit_l_ordre_des_canaux(tmp_path):
    """DÉFAUT : sanitize_bvh_root (voie Rigify, appliquée à tout mouvement non Mixamo) lit « le lacet » à la colonne 4
    des lignes de mouvement, comme si les canaux de la racine étaient toujours Xpos Ypos Zpos Zrot Yrot Xrot. Avec un
    BVH dont la racine est « Yrotation Xrotation Zrotation » (ordre légitime), c'est la colonne X (une flexion du
    buste) qui est « dé-tendancée » : un salut de 60° disparaît."""
    mb = _importer_bake()
    source = list(W.SOURCE)
    bvh = tmp_path / "flexion_racine.bvh"
    nul = lambda k: {"Hips": (0.0, 0.0, 60.0 * k / (W.IMAGES - 1))}      # (Z, Y, X) : rampe de 60° autour de X
    _ecrire_bvh(bvh, source, ordre_racine="Yrotation Xrotation Zrotation", angles=nul)
    sortie = tmp_path / "flexion_racine_sanitized.bvh"
    mb.sanitize_bvh_root(str(bvh), str(sortie))
    avant, apres = tm.lire_bvh(bvh)["mouvement"], tm.lire_bvh(sortie)["mouvement"]
    # colonnes 3, 4, 5 = Yrot, Xrot, Zrot de la racine ; seules les colonnes 0-2 (translation) peuvent changer.
    assert np.allclose(avant[:, 3:], apres[:, 3:], atol=1e-4), (
        "la rotation X de la racine (colonne 4) a été modifiée : fin de rampe %.2f° -> %.2f°"
        % (avant[-1, 4], apres[-1, 4]))


def test_sanitize_ne_met_pas_a_zero_la_rotation_d_une_racine_sans_canaux_de_position(tmp_path):
    """DÉFAUT : sanitize_bvh_root met à zéro les colonnes 0 à 2 sans lire les canaux. Une racine « 3 Zrotation Yrotation
    Xrotation » (sans position) perd sa rotation."""
    mb = _importer_bake()
    bvh = tmp_path / "racine_sans_position.bvh"
    bvh.write_text("\n".join([
        "HIERARCHY", "ROOT Hips", "{", "\tOFFSET 0 0 0", "\tCHANNELS 3 Zrotation Yrotation Xrotation",
        "\tJOINT Spine", "\t{", "\t\tOFFSET 0 0.2 0", "\t\tCHANNELS 3 Zrotation Yrotation Xrotation",
        "\t\tEnd Site", "\t\t{", "\t\t\tOFFSET 0 0.1 0", "\t\t}", "\t}", "}",
        "MOTION", "Frames: 12", "Frame Time: 0.05"]
        + ["%.4f %.4f %.4f 0 0 0" % (3.0 * k, 5.0 * k, 7.0 * k) for k in range(12)]) + "\n", encoding="utf-8")
    sortie = tmp_path / "racine_sans_position_sanitized.bvh"
    mb.sanitize_bvh_root(str(bvh), str(sortie), lock_yaw=False)
    avant, apres = tm.lire_bvh(bvh)["mouvement"], tm.lire_bvh(sortie)["mouvement"]
    assert np.allclose(avant[:, :3], apres[:, :3], atol=1e-4), "la rotation de la racine a été effacée"


def test_la_voie_par_defaut_ne_retire_pas_le_demi_tour_du_mouvement_source(tmp_path):
    """DÉFAUT (consigne 3 : « pas de retouche appliquée à tout mouvement sans raison physique mesurée ») : par défaut
    (lock_yaw=True, la valeur d'AURORA_MOCAP_LOCK_YAW) la voie non-Mixamo retire la tendance linéaire du lacet de la
    racine. Un mouvement qui se retourne de 90° (un « salue puis fait demi-tour ») est livré sans se retourner ; la
    mesure de l'écrivain lui-même (comparer_bvh) le chiffre."""
    mb = _importer_bake()
    bvh = tmp_path / "demi_tour.bvh"
    tour = lambda k: {"Hips": (0.0, 90.0 * k / (W.IMAGES - 1), 0.0)}
    _ecrire_bvh(bvh, list(W.SOURCE), angles=tour)
    sortie = tmp_path / "demi_tour_sanitized.bvh"
    mb.sanitize_bvh_root(str(bvh), str(sortie))        # arguments par défaut : ceux de run_mocap_bake
    r = tm.comparer_bvh(bvh, sortie)
    assert r["mesurable"], r["motif"]
    orientation_max = r["par_os"].get("Hips", {"max": 0.0})["max"]
    assert orientation_max < 1.0, (
        "la retouche éloigne l'orientation de la racine de %.1f° de la source (sans mesure physique)" % orientation_max)


def test_run_mocap_bake_ne_retouche_plus_la_racine_par_defaut():
    """DÉFAUT (même cause) : le chemin par défaut d'un rig non Mixamo appelle sanitize_bvh_root (translation à zéro et
    lacet dé-tendancé), retouche que l'écrivain déclare lui-même « non mesurée ». Aucun contrôle de physique (appui,
    pénétration) ne la précède."""
    import inspect

    mb = _importer_bake()
    code = inspect.getsource(mb.run_mocap_bake)
    # La retouche ne doit plus être sur le chemin par défaut : soit retirée, soit commandée par une mesure.
    par_defaut = re.search(r'_keep_root\s*=\s*os\.environ\.get\("AURORA_MOCAP_KEEP_ROOT_TRANS",\s*"0"\)\s*==\s*"1"', code)
    assert not par_defaut, "la translation racine est mise à zéro par défaut hors Mixamo, sans mesure"


# --------------------------------------------------------------------------- 2. instrument : cas qu'il doit dire

def _glb_exact(f: dict, nom: str, **kw) -> Path:
    glb = f["dir"] / nom
    W._ecrire_glb(glb, f["noms"], f["parents"], f["pos"], f["rot"], f["t"], f["w"], f["racine"], **kw)
    return glb


def test_instrument_dit_qu_un_bvh_tronque_n_a_pas_ses_images_declarees(W_fichiers):
    """DÉFAUT : lire_bvh lit « Frames: 40 » mais ne garde que les lignes présentes (n_lus) sans rien dire ;
    mesurer_fidelite attribue alors l'écart d'images au GLB (« images_en_trop ») et conclut sans limite. Un fichier source
    tronqué doit être DIT (un instrument qui ne peut pas conclure le dit)."""
    f = W_fichiers
    lignes = f["bvh"].read_text(encoding="utf-8").splitlines()
    tronque = f["dir"] / "tronque.bvh"
    tronque.write_text("\n".join(lignes[:-10]) + "\n", encoding="utf-8")      # 30 lignes de mouvement, 40 déclarées
    glb = _glb_exact(f, "exact_40.glb")
    r = tm.mesurer_fidelite(tronque, glb)
    assert r["mesurable"], r["motif"]
    texte = " ".join(r["limites"]).lower() + " " + str(r.get("motif") or "").lower()
    assert "déclar" in texte or "tronqu" in texte, "BVH de 30 images pour 40 déclarées : rien n'est dit (limites=%r)" % r["limites"]


def test_instrument_un_seul_instant_ne_conclut_pas_sur_un_mouvement(tmp_path):
    """Un clip d'une seule image ne mesure aucun mouvement (durée nulle, cadence indéfinie) : l'instrument doit conclure
    sur la pose seulement en le disant, ou dire pourquoi il ne conclut pas ; il ne doit ni lever ni écrire « nan »."""
    rng = np.random.default_rng(5)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh = tmp_path / "une_image.bvh"
    _ecrire_bvh(bvh, list(W.SOURCE), images=1)
    w, racine, _ = W._transfert_de_reference(bvh, noms, parents, pos, rot)
    glb = tmp_path / "une_image.glb"
    W._ecrire_glb(glb, noms, parents, pos, rot, np.zeros(1), w, racine)
    r = tm.mesurer_fidelite(bvh, glb)
    if r["mesurable"]:
        assert "nan" not in r["conclusion"].lower(), r["conclusion"]
        texte = " ".join(r["limites"]).lower()
        assert "une seule image" in texte or "1 image" in texte or "pose" in texte, (
            "mesurable sans dire que la mesure ne porte que sur une pose : %r / %s" % (r["limites"], r["conclusion"]))
    else:
        assert r["motif"]


def test_instrument_dit_qu_un_clip_ne_commence_pas_a_zero(W_fichiers):
    """DÉFAUT : la convention livrée est « le clip commence à 0 s » (export_anim_slide_to_zero) ; l'instrument cale
    la première image source sur la première clé du clip, quel qu'en soit l'instant, et ne rapporte pas cet instant :
    un clip décalé de 5 s est conclu sans limite."""
    f = W_fichiers
    glb = f["dir"] / "decale.glb"
    W._ecrire_glb(glb, f["noms"], f["parents"], f["pos"], f["rot"], f["t"] + 5.0, f["w"], f["racine"])
    r = tm.mesurer_fidelite(f["bvh"], glb)
    assert r["mesurable"], r["motif"]
    debut = r["temps"].get("debut_s", r["temps"].get("debut_du_clip_s"))
    texte = " ".join(r["limites"]).lower()
    assert debut is not None or "0 s" in texte or "début" in texte or "debut" in texte, (
        "un clip qui commence à 5 s n'est pas signalé (temps=%r)" % (r["temps"],))


def test_appariement_n_associe_pas_une_main_a_un_doigt():
    """DÉFAUT : la seconde passe d'apparier() accepte « un nom qui prolonge l'autre quand un seul candidat reste ». Une
    cible sans « LeftHand » mais avec « LeftHandIndex1 » voit la main de la source appariée à la première phalange de
    l'index ; la fidélité de cet os est alors mesurée contre le mauvais os, sans le dire."""
    paires = tm.apparier(["Hips", "LeftHand"], ["mixamorig:Hips", "mixamorig:LeftHandIndex1"])
    assert (1, 1) not in paires, "LeftHand apparié à LeftHandIndex1 : %r" % (paires,)


# --------------------------------------------------------------------------- 3. loi : sources et cibles variées (numpy)

@pytest.mark.parametrize("repos_source_deg,repos_cible_deg", [(66.0, 0.0), (0.0, 66.0), (66.0, 30.0)])
def test_loi_source_et_cible_de_repos_differents_roulis_quelconques(tmp_path, repos_source_deg, repos_cible_deg):
    """Contre-preuve : une source dont le repos n'est PAS en T (bras à 66° ou 30° sous l'horizontale), une cible en T
    ou en A, des roulis quelconques : le transfert de référence de la loi doit suivre la direction des os de la source."""
    rng = np.random.default_rng(23)
    source = _source_avec_bras_a(repos_source_deg)
    bvh = tmp_path / "source.bvh"
    _ecrire_bvh(bvh, source)
    noms, parents, pos, rot = [], [], [], []
    for nom, p, off in _source_avec_bras_a(repos_cible_deg):
        o = np.asarray(off, dtype=np.float64) * 1.12
        noms.append(W.CIBLE_NOM.get(nom, "mixamorig:" + nom))
        parents.append(p)
        pos.append((pos[p] if p >= 0 else np.array([0.0, 1.0, 0.0])) + o)
        rot.append(W._aleatoire_rotation(rng))
    pos, rot = np.array(pos), np.array(rot)
    w, racine, _ = W._transfert_de_reference(bvh, noms, parents, pos, rot)
    glb = tmp_path / "cible.glb"
    W._ecrire_glb(glb, noms, parents, pos, rot, W.PAS * np.arange(W.IMAGES), w, racine)
    r = tm.mesurer_fidelite(bvh, glb)
    assert r["mesurable"], r["motif"]
    g = r["par_le_temps"]["global"]
    assert g["direction_os_a_un_enfant_deg"]["max"] < 0.05, g["direction_os_a_un_enfant_deg"]
    assert g["ecart_de_torsion_deg"]["max"] < 0.05, g["ecart_de_torsion_deg"]


def test_pronation_continue_de_la_source_traverse_la_loi_sans_etre_effacee(tmp_path):
    """Contre-preuve : l'avant-bras de la source porte une vraie pronation de 120° (rotation autour de son axe) ;
    la torsion transférée doit valoir celle de la source, pas zéro."""
    rng = np.random.default_rng(31)
    source = _source_avec_bras_a(0.0)
    bvh = tmp_path / "pronation.bvh"
    angles = lambda k: {"LeftForeArm": (0.0, 0.0, 120.0 * k / (W.IMAGES - 1))}
    _ecrire_bvh(bvh, source, angles=angles)
    noms, parents, pos, rot = _cible_en_t(rng)
    w, racine, _ = W._transfert_de_reference(bvh, noms, parents, pos, rot)
    glb = tmp_path / "pronation.glb"
    W._ecrire_glb(glb, noms, parents, pos, rot, W.PAS * np.arange(W.IMAGES), w, racine)
    r = tm.mesurer_fidelite(bvh, glb)
    avant_bras = r["par_le_temps"]["par_os"]["mixamorig:LeftForeArm"]
    assert avant_bras["torsion_source_deg"]["max"] == pytest.approx(120.0, abs=0.5)
    assert avant_bras["ecart_de_torsion_deg"]["max"] < 0.05


# --------------------------------------------------------------------------- 4. de bout en bout par Blender

def _blender() -> str | None:
    try:
        import rigify_autorig

        return rigify_autorig.find_blender()
    except Exception:  # noqa: BLE001
        return None


sans_blender = pytest.mark.skipif(_blender() is None, reason="Blender introuvable")


def _transfert_blender(tmp_path: Path, source: list, noms, parents, pos, rot, nom_clip="essai", **opts):
    import rigify_autorig

    bvh = tmp_path / "source.bvh"
    _ecrire_bvh(bvh, source, **opts)
    entree = tmp_path / "cible_riggee.glb"
    W._ecrire_glb(entree, noms, parents, pos, rot)
    sortie = tmp_path / "cible_animee.glb"
    ok, journal = rigify_autorig._retarget_bvh_on_mia(str(entree), str(bvh), str(sortie), nom_du_clip=nom_clip)
    return bvh, sortie, ok, journal


@sans_blender
def test_blender_source_en_a_cible_en_t(tmp_path):
    """Contre-preuve par Blender : source dont le repos est en A (66° sous l'horizontale), cible en T aux roulis
    quelconques (l'inverse du test de l'écrivain)."""
    rng = np.random.default_rng(41)
    noms, parents, pos, rot = _cible_en_t(rng)
    bvh, sortie, ok, journal = _transfert_blender(tmp_path, _source_avec_bras_a(66.0), noms, parents, pos, rot)
    assert ok, journal
    r = tm.mesurer_fidelite(bvh, sortie)
    assert r["mesurable"], r["motif"]
    g = r["par_le_temps"]["global"]
    assert g["direction_os_a_un_enfant_deg"]["p95"] < 1.0, g
    assert g["rotation_deg"]["p95"] < 1.0, g
    assert r["temps"]["images_en_trop"] == 0, r["temps"]


@sans_blender
def test_blender_autre_ordre_de_canaux_et_cadence_a_30(tmp_path):
    """Contre-preuve par Blender : canaux « Yrotation Xrotation Zrotation » et BVH à 30 images/s (la cadence de la
    scène par défaut) : durée ×1, repères suivis."""
    rng = np.random.default_rng(43)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh, sortie, ok, journal = _transfert_blender(
        tmp_path, list(W.SOURCE), noms, parents, pos, rot, ordre_racine="Yrotation Xrotation Zrotation",
        ordre_os="Yrotation Xrotation Zrotation", pas=1.0 / 30.0)
    assert ok, journal
    r = tm.mesurer_fidelite(bvh, sortie)
    assert r["mesurable"], r["motif"]
    assert r["temps"]["rapport_des_durees"] == pytest.approx(1.0, abs=0.01), r["temps"]
    assert r["par_le_temps"]["global"]["rotation_deg"]["p95"] < 1.0, r["par_le_temps"]["global"]


@sans_blender
def test_blender_un_clip_d_une_image_est_refuse_et_dit(tmp_path):
    """Un BVH d'une seule image ne livre aucun mouvement : le transfert doit échouer en le disant (pas un GLB « animé »
    d'une image, jamais un succès)."""
    rng = np.random.default_rng(47)
    noms, parents, pos, rot = W._squelette_cible(rng)
    _, sortie, ok, journal = _transfert_blender(tmp_path, list(W.SOURCE), noms, parents, pos, rot, images=1)
    assert not ok, "un BVH d'une image est livré comme un succès"
    assert "image" in journal.lower() or "mouvement" in journal.lower(), journal[-400:]


@sans_blender
def test_blender_os_non_apparies_de_la_cible_restent_a_la_liaison_et_dits(tmp_path):
    """Une cible qui porte des os absents de la source (cape sous la poitrine, doigts sous la main) : les os appariés
    suivent la source, les autres ne sont pas animés ; ni plantage ni torsion parasite sur les appariés."""
    rng = np.random.default_rng(53)
    noms, parents, pos, rot = W._squelette_cible(rng)
    noms, parents = list(noms), list(parents)
    pos, rot = list(pos), list(rot)
    ancre = noms.index("mixamorig:Spine2")
    main = noms.index("mixamorig:LeftHand")
    for nouveau, p, d in (("mixamorig:Cape1", ancre, (0.0, -0.1, -0.15)), ("mixamorig:Cape2", len(noms), (0.0, -0.2, 0.0)),
                          ("mixamorig:LeftHandIndex1", main, (0.05, 0.0, 0.02)),
                          ("mixamorig:LeftHandIndex2", len(noms) + 2, (0.04, 0.0, 0.0))):
        noms.append(nouveau)
        parents.append(p)
        pos.append(pos[p] + np.asarray(d))
        rot.append(W._aleatoire_rotation(rng))
    pos, rot = np.array(pos), np.array(rot)
    bvh, sortie, ok, journal = _transfert_blender(tmp_path, list(W.SOURCE), noms, parents, pos, rot)
    assert ok, journal
    r = tm.mesurer_fidelite(bvh, sortie)
    assert r["mesurable"], r["motif"]
    assert r["par_le_temps"]["global"]["rotation_deg"]["p95"] < 1.0, r["par_le_temps"]["global"]
    assert r["appariement"]["non_apparies_cible"] == 4


@sans_blender
def test_blender_armature_cible_sous_un_noeud_parent_tourne(tmp_path):
    """Cas général : une cible dont l'armature est enfant d'un nœud « Armature » (échelle 0,01 et demi-tour autour de
    Y, comme beaucoup d'exports) : le transfert doit livrer le mouvement ou dire clairement pourquoi il ne le peut pas
    (pas de traceback muet) ; s'il réussit, la fidélité tient."""
    import rigify_autorig

    rng = np.random.default_rng(59)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh = tmp_path / "source.bvh"
    _ecrire_bvh(bvh, list(W.SOURCE))
    entree = tmp_path / "cible_riggee.glb"
    W._ecrire_glb(entree, noms, parents, pos, rot)
    import glb_io

    gltf, blob = glb_io.load(str(entree))
    gltf["nodes"].append({"name": "Armature", "children": [0], "scale": [0.01, 0.01, 0.01],
                          "rotation": [0.0, 1.0, 0.0, 0.0]})
    gltf["scenes"][0]["nodes"] = [len(gltf["nodes"]) - 1, len(gltf["nodes"]) - 2]
    # le corps (peau) reste à la racine de la scène ; l'armature est réduite : on remet la liaison dans le même monde.
    glb_io.save(str(entree), gltf, blob)
    sortie = tmp_path / "cible_animee.glb"
    ok, journal = rigify_autorig._retarget_bvh_on_mia(str(entree), str(bvh), str(sortie), nom_du_clip="essai")
    if not ok:
        assert "orientation" in journal.lower() or "armature" in journal.lower() or "MIA_MOCAP_FAIL" in journal, journal[-500:]
    else:
        r = tm.mesurer_fidelite(bvh, sortie)
        assert r["mesurable"], r["motif"]


@sans_blender
def test_blender_source_dont_la_verticale_est_z_ne_couche_pas_le_personnage(tmp_path):
    """DÉFAUT : le même mouvement écrit dans un monde où +Z est la verticale (BVH exportés par Blender, nombreux jeux
    de capture) est livré avec le personnage COUCHÉ : la pose de correspondance aligne les directions du monde de la
    source, sans redresser l'axe vertical ; la garde de l'écrivain ne compare que l'orientation des deux objets
    armature. Le résultat doit soit se tenir debout (tête au-dessus du bassin), soit être refusé en le disant."""
    rng = np.random.default_rng(41)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh, sortie, ok, journal = _transfert_blender(tmp_path, list(W.SOURCE), noms, parents, pos, rot, z_haut=True)
    if not ok:
        assert "vertical" in journal.lower() or "orientation" in journal.lower() or "axe" in journal.lower(), journal[-400:]
        return
    c = tm.lire_squelette_glb(sortie)
    milieu = len(c["monde"]) // 2
    tete = c["noms"].index("mixamorig:Head")
    bassin = c["noms"].index("mixamorig:Hips")
    v = c["monde"][milieu, tete, :3, 3] - c["monde"][milieu, bassin, :3, 3]
    assert v[1] > 0.8 * np.linalg.norm(v), (
        "personnage couché : vecteur bassin->tête = %s (la verticale du fichier est +Y)" % np.round(v, 3))


def test_instrument_ne_conclut_pas_proprement_sur_un_personnage_couche(tmp_path):
    """DÉFAUT : sur une source dont la verticale est Z et une cible livrée couchée, mesurer_fidelite conclut « repère
    complet à 0,00° » sans limite (la correspondance de l'instrument absorbe la rotation de 90°), et mesure la course
    de la racine avec la hauteur lue sur Y (course source 2,5 tailles pour 0,2 à la cible). Un instrument dont la
    mesure repose sur un monde commun doit vérifier que la verticale des deux squelettes est la même, ou le dire."""
    rng = np.random.default_rng(61)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh = tmp_path / "z_haut.bvh"
    _ecrire_bvh(bvh, list(W.SOURCE), z_haut=True)
    src = tm.lire_bvh(bvh)
    fk = tm.cinematique_bvh(src)
    dirs_c = [[pos[c] - pos[j] for c in range(len(parents)) if parents[c] == j] for j in range(len(parents))]
    rep = fk["positions_repos"]
    dirs_s = [[rep[c] - rep[j] for c in range(len(parents)) if parents[c] == j] for j in range(len(parents))]
    s, _ = tm.correspondance(parents, dirs_c, dirs_s)
    w = tm.transferer_rotations(fk["rotations"], fk["rotations_repos"], s, rot)
    glb = tmp_path / "couche.glb"
    W._ecrire_glb(glb, noms, parents, pos, rot, W.PAS * np.arange(W.IMAGES), w, np.tile(pos[0], (W.IMAGES, 1)))
    r = tm.mesurer_fidelite(bvh, glb)
    if not r["mesurable"]:
        return
    texte = " ".join(r["limites"]).lower()
    assert any(m in texte for m in ("vertical", "verticale", "debout", "couch", "axe")), (
        "conclusion sans limite sur un personnage couché : %s | limites=%r" % (r["conclusion"], r["limites"]))


def test_pose_des_noeuds_d_une_articulation_a_liaison_miroir():
    """DÉFAUT : _trs_depuis_matrice (utilisée par ranger_liaison_dans_les_noeuds) prend, pour une matrice de déterminant
    négatif, la « rotation propre la plus proche » d'une matrice orthogonale (tous les choix se valent) puis inverse
    l'échelle X : la matrice recomposée T·R·S n'est pas la matrice de liaison. Le nœud livré « en liaison » ne l'est
    donc pas pour une articulation liée en miroir."""
    rng = np.random.default_rng(3)
    pires = 0.0
    for _ in range(8):
        q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
        if np.linalg.det(q) < 0:
            q[:, 0] *= -1
        m = np.eye(4)
        m[:3, :3] = q @ np.diag([-1.0, 1.0, 1.0])
        m[:3, 3] = [0.1, 0.2, 0.3]
        t, (x, y, z, w), sc = tm._trs_depuis_matrice(m)
        r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        rec = np.eye(4)
        rec[:3, :3] = r @ np.diag(sc)
        rec[:3, 3] = t
        pires = max(pires, float(np.abs(rec - m).max()))
    assert pires < 1e-6, "matrice de liaison à déterminant négatif mal recomposée (écart max %.3f)" % pires


# --------------------------------------------------------------------------- fixture

@pytest.fixture()
def W_fichiers(tmp_path: Path):
    rng = np.random.default_rng(11)
    bvh = tmp_path / "salut_source.bvh"
    W._ecrire_bvh(bvh)
    noms, parents, pos_lia, rot_lia = W._squelette_cible(rng)
    w, racine, s = W._transfert_de_reference(bvh, noms, parents, pos_lia, rot_lia)
    return {"dir": tmp_path, "bvh": bvh, "noms": noms, "parents": parents, "pos": pos_lia, "rot": rot_lia,
            "w": w, "racine": racine, "s": s, "t": W.PAS * np.arange(W.IMAGES)}


# --------------------------------------------------------------------------- 5. vérification de la réparation (28/11/2026)
# Contre-exemples construits par le vérificateur de l'étape « réparer » : squelettes et animations fabriqués ici.

def _lacet_au_dela_d_un_demi_tour(k: int) -> dict:
    """Le salut de l'écrivain, le bassin tournant de 0 à 300° autour de la verticale (plus d'un demi-tour)."""
    a = dict(W._angles_source(k))
    a["Hips"] = (0.0, 300.0 * k / (W.IMAGES - 1), 0.0)
    return a


def _fichiers_lacet_long(tmp_path: Path):
    rng = np.random.default_rng(71)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh = tmp_path / "tour.bvh"
    _ecrire_bvh(bvh, list(W.SOURCE), angles=_lacet_au_dela_d_un_demi_tour)
    w, racine, _ = W._transfert_de_reference(bvh, noms, parents, pos, rot)
    return bvh, noms, parents, pos, rot, w, racine


def test_instrument_une_rotation_de_plus_d_un_demi_tour_est_mesuree_exacte(tmp_path):
    """Un bassin qui tourne de 300° : un transfert exact est mesuré à 0° (orientation de la racine comprise), et le
    même clip dont la tendance du lacet est retirée (la retouche archivée) est vu à plus de 45°."""
    bvh, noms, parents, pos, rot, w, racine = _fichiers_lacet_long(tmp_path)
    t = W.PAS * np.arange(W.IMAGES)
    exact = tmp_path / "tour_exact.glb"
    W._ecrire_glb(exact, noms, parents, pos, rot, t, w, racine)
    r = tm.mesurer_fidelite(bvh, exact)
    assert r["mesurable"], r["motif"]
    assert r["par_le_temps"]["racine"]["orientation_deg"]["max"] < 0.05, r["par_le_temps"]["racine"]
    assert r["par_le_temps"]["global"]["rotation_deg"]["max"] < 0.05, r["par_le_temps"]["global"]
    # Retouche : la tendance linéaire du lacet est retirée de la racine (monde : rotation autour de +Y).
    k = np.arange(W.IMAGES)
    tendance = np.radians(300.0 * k / (W.IMAGES - 1))
    w2 = w.copy()
    w2[:, 0] = tm.rotation_axe_angle(np.array([0.0, 1.0, 0.0]), -tendance)[:, :, :] @ w[:, 0]
    glb2 = tmp_path / "tour_sans_lacet.glb"
    W._ecrire_glb(glb2, noms, parents, pos, rot, t, w2, racine)
    r2 = tm.mesurer_fidelite(bvh, glb2)
    assert r2["par_le_temps"]["racine"]["orientation_deg"]["max"] > 45.0, r2["par_le_temps"]["racine"]


def test_instrument_course_de_racine_longue_et_proportions_differentes(tmp_path):
    """La racine du BVH parcourt 6 m ; la cible est plus grande de 12 % : une translation exactement mise à
    l'échelle est mesurée à ~0, une cible restée sur place est vue (course cible ≈ 0 pour une course source de
    plusieurs tailles)."""
    rng = np.random.default_rng(73)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh = tmp_path / "course.bvh"
    _ecrire_bvh(bvh, list(W.SOURCE))
    texte = bvh.read_text(encoding="utf-8").splitlines()
    debut = texte.index("MOTION") + 3
    for i in range(debut, len(texte)):
        v = texte[i].split()
        u = (i - debut) / (W.IMAGES - 1)
        v[0], v[2] = "%.6f" % (4.0 * u), "%.6f" % (6.0 * u)
        texte[i] = " ".join(v)
    bvh.write_text("\n".join(texte) + "\n", encoding="utf-8")
    w, racine, _ = W._transfert_de_reference(bvh, noms, parents, pos, rot)
    t = W.PAS * np.arange(W.IMAGES)
    exact = tmp_path / "course_exacte.glb"
    W._ecrire_glb(exact, noms, parents, pos, rot, t, w, racine)
    r = tm.mesurer_fidelite(bvh, exact)
    assert r["mesurable"], r["motif"]
    assert r["par_le_temps"]["racine"]["deplacement_sur_taille"]["max"] < 1e-3, r["par_le_temps"]["racine"]
    surplace = tmp_path / "course_sur_place.glb"
    W._ecrire_glb(surplace, noms, parents, pos, rot, t, w, np.tile(pos[0], (W.IMAGES, 1)))
    r2 = tm.mesurer_fidelite(bvh, surplace)
    assert r2["par_le_temps"]["racine"]["deplacement_sur_taille"]["max"] > 3.0, r2["par_le_temps"]["racine"]


def test_lire_bvh_canaux_dans_un_ordre_quelconque_fins_de_ligne_windows(tmp_path):
    """Racine « Zposition Xposition Yposition », fins de ligne CRLF, canaux en minuscules : la cinématique est
    celle du même mouvement écrit dans l'ordre habituel."""
    chemin = tmp_path / "ref.bvh"
    _ecrire_bvh(chemin, list(W.SOURCE))
    ref = tm.cinematique_bvh(tm.lire_bvh(chemin))
    autre = tmp_path / "autre.bvh"
    _ecrire_bvh(autre, list(W.SOURCE))
    autre_txt = autre.read_text(encoding="utf-8").replace("Xposition Yposition Zposition", "Zposition Xposition Yposition")
    lignes = autre_txt.splitlines()
    debut = lignes.index("MOTION") + 3
    for i in range(debut, len(lignes)):                      # permuter les trois valeurs de position (X, Y, Z -> Z, X, Y)
        v = lignes[i].split()
        v[0], v[1], v[2] = v[2], v[0], v[1]
        lignes[i] = " ".join(v)
    crlf = tmp_path / "crlf.bvh"
    lignes = [re.sub(r"(CHANNELS \d+) (.*)", lambda m: m.group(1) + " " + m.group(2).lower(), ln) for ln in lignes]
    crlf.write_bytes(("\r\n".join(lignes) + "\r\n").encode())
    got = tm.cinematique_bvh(tm.lire_bvh(crlf))
    assert np.allclose(got["positions"], ref["positions"], atol=1e-5)


def test_appariement_n_associe_pas_une_main_a_un_doigt_sans_numero():
    """La réparation refuse un prolongement qui porte un numéro (Index1) ; un doigt nommé sans numéro
    (« LeftHandIndex ») prolonge « LeftHand » tout autant : la main de la source ne doit pas être appariée à la
    première phalange d'une cible qui n'a pas de main, même avec les hiérarchies."""
    src = ["Hips", "LeftArm", "LeftForeArm", "LeftHand"]
    cib = ["mixamorig:Hips", "mixamorig:LeftArm", "mixamorig:LeftForeArm", "mixamorig:LeftHandIndex"]
    parents = [-1, 0, 1, 2]
    paires = tm.apparier(src, cib, parents_source=parents, parents_cible=parents)
    assert (3, 3) not in paires, "LeftHand apparié à LeftHandIndex : %r" % (paires,)


@sans_blender
def test_blender_le_clip_sans_translation_garde_la_hauteur_du_bassin(tmp_path):
    """La voie « translation retirée sur étirement mesuré » livre un clip dont le bassin reste là où il est : même
    hauteur moyenne que le transfert avec translation (à la taille près), pas au sol."""
    import rigify_autorig

    mb = _importer_bake()
    rng = np.random.default_rng(79)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh = tmp_path / "source.bvh"
    _ecrire_bvh(bvh, list(W.SOURCE))
    sur_place = tmp_path / "sur_place.bvh"
    mb.sanitize_bvh_root(str(bvh), str(sur_place))
    entree = tmp_path / "cible_riggee.glb"
    W._ecrire_glb(entree, noms, parents, pos, rot)
    hauteurs = {}
    for nom, chemin in (("avec", bvh), ("sans", sur_place)):
        sortie = tmp_path / ("anime_%s.glb" % nom)
        ok, journal = rigify_autorig._retarget_bvh_on_mia(str(entree), str(chemin), str(sortie), nom_du_clip="essai")
        assert ok, journal
        c = tm.lire_squelette_glb(sortie)
        hauteurs[nom] = float(np.mean(c["monde"][:, c["noms"].index("mixamorig:Hips"), 1, 3]))
    assert hauteurs["sans"] > 0.5 * hauteurs["avec"], "bassin à %.3f m sans translation contre %.3f m avec" % (
        hauteurs["sans"], hauteurs["avec"])


@sans_blender
def test_blender_un_bassin_qui_tourne_de_300_degres_garde_son_tour(tmp_path):
    """Plus d'un demi-tour de lacet par le voie native de bout en bout : l'orientation de la racine et le repère de
    chaque os restent ceux de la source (le tour n'est ni replié ni retiré)."""
    rng = np.random.default_rng(83)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh, sortie, ok, journal = _transfert_blender(tmp_path, list(W.SOURCE), noms, parents, pos, rot,
                                                  angles=_lacet_au_dela_d_un_demi_tour)
    assert ok, journal
    r = tm.mesurer_fidelite(bvh, sortie)
    assert r["mesurable"], r["motif"]
    assert r["par_le_temps"]["racine"]["orientation_deg"]["max"] < 1.0, r["par_le_temps"]["racine"]
    assert r["par_le_temps"]["global"]["rotation_deg"]["p95"] < 1.0, r["par_le_temps"]["global"]


@sans_blender
def test_blender_cible_dont_les_os_ne_sont_pas_nommes_mixamo(tmp_path):
    """Une cible aux noms d'os quelconques (ni « mixamo » ni numéros) : le transfert livre le mouvement, ou dit pourquoi
    il ne le peut pas ; il ne livre jamais un clip infidèle en disant OK."""
    rng = np.random.default_rng(89)
    noms, parents, pos, rot = W._squelette_cible(rng)
    noms = [n.replace("mixamorig:", "") for n in noms]
    bvh, sortie, ok, journal = _transfert_blender(tmp_path, list(W.SOURCE), noms, parents, pos, rot)
    if not ok:
        assert journal.strip(), "échec muet"
        return
    r = tm.mesurer_fidelite(bvh, sortie)
    assert r["mesurable"], r["motif"]
    assert r["par_le_temps"]["global"]["rotation_deg"]["p95"] < 1.0, r["par_le_temps"]["global"]
    assert r["par_le_temps"]["racine"]["orientation_deg"]["max"] < 1.0, r["par_le_temps"]["racine"]


@sans_blender
def test_blender_course_longue_de_la_racine_gardee_a_l_echelle(tmp_path):
    """Racine qui parcourt 6 m : la translation est gardée et mise à l'échelle de la cible (course cible sur taille
    égale à celle de la source, à 5 % près)."""
    import rigify_autorig

    rng = np.random.default_rng(97)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh = tmp_path / "source.bvh"
    _ecrire_bvh(bvh, list(W.SOURCE))
    texte = bvh.read_text(encoding="utf-8").splitlines()
    debut = texte.index("MOTION") + 3
    for i in range(debut, len(texte)):
        v = texte[i].split()
        u = (i - debut) / (W.IMAGES - 1)
        v[0], v[2] = "%.6f" % (4.0 * u), "%.6f" % (6.0 * u)
        texte[i] = " ".join(v)
    bvh.write_text("\n".join(texte) + "\n", encoding="utf-8")
    entree = tmp_path / "cible_riggee.glb"
    W._ecrire_glb(entree, noms, parents, pos, rot)
    sortie = tmp_path / "cible_animee.glb"
    ok, journal = rigify_autorig._retarget_bvh_on_mia(str(entree), str(bvh), str(sortie), nom_du_clip="essai")
    assert ok, journal
    r = tm.mesurer_fidelite(bvh, sortie)
    assert r["mesurable"], r["motif"]
    rc = r["par_le_temps"]["racine"]
    assert rc["course_cible_sur_taille"] == pytest.approx(rc["course_source_sur_taille"], rel=0.05), rc
    assert rc["deplacement_sur_taille"]["p95"] < 0.05, rc


@sans_blender
@pytest.mark.parametrize("pas", [1.0 / 24.0, 1.0 / 60.0, 0.07, 1.0 / 29.97])
def test_blender_cadences_quelconques_duree_et_repere_conserves(tmp_path, pas):
    """Cadence source quelconque (24, 60, 14,29 et 29,97 images/s) : la durée du clip livré est celle de la source et
    les repères la suivent, sans rééchantillonnage."""
    rng = np.random.default_rng(101)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh, sortie, ok, journal = _transfert_blender(tmp_path, list(W.SOURCE), noms, parents, pos, rot, pas=pas)
    assert ok, journal
    r = tm.mesurer_fidelite(bvh, sortie)
    assert r["mesurable"], r["motif"]
    # Les instants des clés sont en secondes de float32 : 1e-3 de durée relative est large. 29,97 images/s (fps entier
    # 30, fps_base 1,001) en est un cas : l'exportateur de Blender lit fps·fps_base, la scène a été réglée avec
    # fps/fps_base.
    assert r["temps"]["rapport_des_durees"] == pytest.approx(1.0, abs=1e-3), r["temps"]
    assert r["temps"]["images_en_trop"] == 0, r["temps"]
    assert r["par_le_temps"]["global"]["rotation_deg"]["p95"] < 1.0, r["par_le_temps"]["global"]


def _monde_de_cube(avant_vers, haut_vers):
    """Rotation du cube envoyant le haut (+Y) du monde glTF sur `haut_vers` et son avant (+Z) sur `avant_vers` : le même
    personnage écrit dans une autre convention d'axes (verticale) et regardant ailleurs (devant)."""
    haut, avant = np.asarray(haut_vers, dtype=float), np.asarray(avant_vers, dtype=float)
    return np.stack([np.cross(haut, avant), haut, avant], axis=1)


@sans_blender
@pytest.mark.parametrize("nom,avant,haut", [
    ("y_haut_devant_plus_z", (0, 0, 1), (0, 1, 0)),
    ("y_haut_devant_moins_z", (0, 0, -1), (0, 1, 0)),
    ("y_haut_devant_plus_x", (1, 0, 0), (0, 1, 0)),
    ("y_haut_devant_moins_x", (-1, 0, 0), (0, 1, 0)),
    ("z_haut_devant_moins_y", (0, -1, 0), (0, 0, 1)),
    ("z_haut_devant_plus_y", (0, 1, 0), (0, 0, 1)),
    ("z_haut_devant_plus_x", (1, 0, 0), (0, 0, 1)),
    ("z_haut_devant_moins_x", (-1, 0, 0), (0, 0, 1)),
])
def test_blender_une_source_qui_regarde_ailleurs_est_livree_fidele(tmp_path, nom, avant, haut):
    """Le même mouvement d'un personnage qui regarde vers l'un des quatre côtés, la verticale en +Y ou en +Z (les 8
    conventions de BVH courantes : Mixamo, Blender, CMU…). La loi 0 de transfert_mouvement ne retient que la
    verticale ; l'import et l'outil de transfert reconnaissent pourtant la gauche et la droite de la source par la
    position de ses os une fois importée, et exigent un personnage dont les jambes se rangent selon X. Le transfert
    doit livrer debout ET fidèle (gauche = gauche, orientation de la racine suivie), jamais gauche et droite
    échangées, jamais refusé pour une convention d'axes qu'il sait mesurer."""
    import rigify_autorig

    rng = np.random.default_rng(103)
    noms, parents, pos, rot = W._squelette_cible(rng)
    bvh = tmp_path / "source.bvh"
    W._ecrire_bvh_dans_un_monde(bvh, _monde_de_cube(avant, haut))
    entree = tmp_path / "cible_riggee.glb"
    W._ecrire_glb(entree, noms, parents, pos, rot)
    sortie = tmp_path / "cible_animee.glb"
    ok, journal = rigify_autorig._retarget_bvh_on_mia(str(entree), str(bvh), str(sortie), nom_du_clip="essai")
    assert ok, "%s : transfert refusé (%s)" % (nom, journal[-200:].strip().splitlines()[-1] if journal.strip() else "")
    c = tm.lire_squelette_glb(sortie)
    milieu = len(c["monde"]) // 2
    v = (c["monde"][milieu, c["noms"].index("mixamorig:Head"), :3, 3]
         - c["monde"][milieu, c["noms"].index("mixamorig:Hips"), :3, 3])
    assert v[1] > 0.8 * np.linalg.norm(v), "%s : personnage non debout, bassin->tête = %s" % (nom, np.round(v, 3))
    r = tm.mesurer_fidelite(bvh, sortie)
    assert r["mesurable"], r["motif"]
    assert r["par_le_temps"]["global"]["direction_os_a_un_enfant_deg"]["p95"] < 1.0, (nom, r["par_le_temps"]["global"])
    assert r["par_le_temps"]["racine"]["orientation_deg"]["max"] < 1.0, (nom, r["par_le_temps"]["racine"])
