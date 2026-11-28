"""Contre-épreuves de la réparation du rig du 28/11/2026 (`poids_de_peau` : veto minimax et loi « conforme_capsules »).

La réparation a été prouvée sur trois livraisons du banc de nuit et sur un cas construit. Ici elle est attaquée sur
des morphologies qu'elle n'a pas vues, construites par une seule fabrique (une chaîne de points = un os par point et
un tube autour de la chaîne) : humanoïde trapu ou élancé, bras le long du corps, mains fusionnées aux cuisses, jupe
ample, cheveux longs, quadrupède, créature à membres en surnombre, maillage en soupe d'îlots, sommets dédoublés aux
coutures. Chaque cas est mesuré par le juge (`juge_3d.rig`, épreuve de pose) avant et après, loi par loi.

Ce que ces tests posent (et que la réparation doit tenir sur tout fichier) :
 1. un fichier livré par `recalculer` n'est jamais pire que son origine selon `poids_de_peau._meilleur` ET selon la
    mesure du juge lue directement : ni le pire contrôle en échec, ni AUCUN contrôle au-delà de max(1, son rapport
    d'origine) (garde par contrôle, tour 2) ;
 2. les poids écrits sont valides : au plus quatre influences, somme 1, aucun NaN, aucun sommet sans poids ;
 3. la loi `conforme_capsules` ne plante sur aucune morphologie, y compris os sans attache et ilots en soupe ;
 4. aucun seuil du juge n'a bougé et aucune loi déjà présente n'a été retirée des candidates.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import poids_de_peau  # noqa: E402
from juge_3d import rig, seuils  # noqa: E402
from test_poids_de_peau import _ecrire_glb, _poids_lus, _tube  # noqa: E402


# --------------------------------------------------------------------------- fabrique de morphologies

def _chaine(points, pas=0.05):
    """Polyligne rééchantillonnée tous les `pas` (les articulations restent aux points de contrôle)."""
    p = np.asarray(points, float)
    sortie = [p[0]]
    for a, b in zip(p[:-1], p[1:]):
        n = max(1, int(np.ceil(np.linalg.norm(b - a) / pas)))
        sortie += [a + (b - a) * (i / n) for i in range(1, n + 1)]
    return np.asarray(sortie)


class Fabrique:
    """Squelette (un os par point de contrôle) et maillage (un tube par chaîne), côte à côte."""

    def __init__(self):
        self.articulations: list[tuple[str, int, tuple[float, float, float]]] = []
        self.sommets: list[np.ndarray] = []
        self.faces: list[np.ndarray] = []
        self.n = 0
        self.anneaux: dict[str, tuple[int, int]] = {}   # nom de chaîne -> (premier sommet, anneaux, tours)

    def chaine(self, nom, parent, points, rayon, tours=16, pas=0.05, tube=True, decalage=(0.0, 0.0, 0.0)):
        """Ajoute une chaîne : un os par point (le premier est enfant de `parent`, -1 = racine). Rend l'indice du
        dernier os (ou de l'os racine de la chaîne si `parent` = -1)."""
        indice = parent
        premier = None
        for k, p in enumerate(points):
            self.articulations.append(("%s_%d" % (nom, k), indice, tuple(float(x) for x in p)))
            indice = len(self.articulations) - 1
            premier = indice if premier is None else premier
        if tube:
            trace = _chaine(([self.articulations[parent][2]] if parent >= 0 else []) + [tuple(p) for p in points], pas)
            s, f = _tube(trace + np.asarray(decalage, float), rayon, tours)
            self.anneaux[nom] = (self.n, len(trace), tours)
            self.sommets.append(s)
            self.faces.append(f + self.n)
            self.n += len(s)
        return indice

    def ajouter(self, sommets, faces):
        self.sommets.append(np.asarray(sommets, float))
        self.faces.append(np.asarray(faces) + self.n)
        self.n += len(sommets)

    def maillage(self):
        return np.concatenate(self.sommets), np.concatenate(self.faces)

    def feuillet(self, haut, rangs, ferme=False):
        """Feuillet d'un seul tenant COUSU à des sommets existants : `haut` = indices globaux de son bord haut,
        `rangs` = positions (autant de lignes que `haut`) des rangs suivants. `ferme` : le bord est une boucle."""
        courant = list(haut)
        nouveaux, faces = [], []
        for position in rangs:
            debut = self.n + sum(len(x) for x in nouveaux)
            suivant = list(range(debut, debut + len(position)))
            nouveaux.append(np.asarray(position, float))
            m = len(courant)
            for i in range(m if ferme else m - 1):
                a, b = courant[i], courant[(i + 1) % m]
                c, d = suivant[i], suivant[(i + 1) % m]
                faces += [(a, c, b), (b, c, d)]
            courant = suivant
        self.sommets.append(np.concatenate(nouveaux))
        self.faces.append(np.asarray(faces))
        self.n += sum(len(x) for x in nouveaux)
        return courant

    def sommet(self, i):
        return np.concatenate(self.sommets)[i]

    def anneau(self, nom, rang):
        debut, _, tours = self.anneaux[nom]
        return [debut + rang * tours + j for j in range(tours)]


def humanoide(gabarit=1.0, ecart_bras=0.12, tours=16, os_decentres=0.0):
    """Humanoïde debout. `gabarit` > 1 : trapu (rayons ×gabarit) ; < 1 : élancé. `ecart_bras` : écart des bras au
    corps (≈ 0 : le long du corps)."""
    fab = Fabrique()
    r = gabarit
    hanches = fab.chaine("torse", -1, [(0.0, 0.95, 0.0), (0.0, 1.15, 0.0), (0.0, 1.35, 0.0), (0.0, 1.5, 0.0)],
                         0.14 * r, tours)
    hanches = 0
    cou = len(fab.articulations) - 1
    fab.chaine("tete", cou, [(0.0, 1.62, 0.0), (0.0, 1.78, 0.0)], 0.09 * r, tours)
    x_bras = 0.14 * r + 0.04 * r + ecart_bras
    for cote, signe in (("g", 1.0), ("d", -1.0)):
        x = signe * x_bras
        fab.chaine("bras_" + cote, cou, [(signe * 0.1, 1.46, 0.0), (x, 1.40, 0.0), (x, 1.12, 0.0), (x, 0.86, 0.0),
                                         (x, 0.76, 0.0)], 0.04 * r, tours,
                   decalage=(0.0, 0.0, os_decentres))
        fab.chaine("jambe_" + cote, hanches, [(signe * 0.09, 0.9, 0.0), (signe * 0.09, 0.52, 0.0),
                                              (signe * 0.09, 0.08, 0.0), (signe * 0.09, 0.02, 0.12)],
                   0.075 * r, tours, decalage=(0.0, 0.0, os_decentres))
    return fab


def avec_jupe(fab, rang_taille=2, bas=0.45, evasement=0.35):
    """Jupe ample d'un seul feuillet, cousue au tour de taille (anneau du torse), pendue jusqu'à `bas` autour des
    deux jambes (elle s'évase de `evasement` par mètre de chute)."""
    haut = fab.anneau("torse", rang_taille)
    position = np.asarray([fab.sommet(i) for i in haut])
    axe = position.mean(axis=0)
    y0 = axe[1]
    rangs = []
    for y in np.arange(y0 - 0.05, bas - 1e-9, -0.05):
        facteur = 1.0 + (y0 - y) * evasement / 0.14
        p = axe + (position - axe) * facteur
        p[:, 1] = y
        rangs.append(p)
    fab.feuillet(haut, rangs, ferme=True)
    return fab


def avec_cheveux(fab, rang=4, bas=1.0):
    """Cheveux longs : un feuillet cousu au dos de la tête, qui épouse la nuque puis le dos à 1 cm, jusqu'à `bas`."""
    anneau = fab.anneau("tete", rang)
    position = {i: fab.sommet(i) for i in anneau}
    dos = sorted((i for i in anneau if position[i][2] < -0.03), key=lambda i: position[i][0])
    haut = np.asarray([position[i] for i in dos])
    y0 = haut[0, 1]
    rangs = []
    for y in np.arange(y0 - 0.05, bas - 1e-9, -0.05):
        t = min(1.0, (y0 - y) / 0.12)
        p = haut.copy()
        z_dos = -(np.sqrt(np.maximum(0.14 ** 2 - p[:, 0] ** 2, 0.0)) + 0.01)
        p[:, 2] = (1 - t) * haut[:, 2] + t * np.minimum(z_dos, haut[:, 2])
        p[:, 1] = y
        rangs.append(p)
    fab.feuillet(dos, rangs, ferme=False)
    return fab


def _compacter(sommets, faces):
    utilises = np.unique(faces)
    nouvelle = -np.ones(len(sommets), dtype=np.int64)
    nouvelle[utilises] = np.arange(len(utilises))
    return sommets[utilises], nouvelle[faces]


def mains_fusionnees_aux_cuisses(fab, tolerance=0.06, derniers=3):
    """Maillage (sommets, faces) où les derniers anneaux de chaque bras sont soudés, au contact, aux sommets de la
    cuisse la plus proche (surface fusionnée au contact : un seul tenant, comme une sortie TRELLIS)."""
    sommets, faces = fab.maillage()
    faces = faces.copy()
    for cote in ("g", "d"):
        debut, n, tours = fab.anneaux["bras_" + cote]
        bras = np.arange(debut + (n - derniers) * tours, debut + n * tours)
        d0, n0, t0 = fab.anneaux["jambe_" + cote]
        cuisse = np.arange(d0, d0 + (n0 // 2) * t0)
        from scipy.spatial import cKDTree

        distance, plus_proche = cKDTree(sommets[cuisse]).query(sommets[bras])
        remplace = {int(b): int(cuisse[k]) for b, k, d in zip(bras, plus_proche, distance) if d < tolerance}
        for ancien, nouveau in remplace.items():
            faces[faces == ancien] = nouveau
    return _compacter(sommets, faces)


def soupe(fab):
    """Chaque triangle devient un îlot (sommets propres) : la soupe de triangles."""
    sommets, faces = fab.maillage()
    return sommets[faces].reshape(-1, 3), np.arange(3 * len(faces)).reshape(-1, 3)


def coutures_dedoublees(fab):
    """Chaque tube est coupé le long d'une génératrice : les sommets de la couture existent en double (même
    position), comme aux coutures UV d'un fichier texturé."""
    sommets, faces = fab.maillage()
    sommets, faces = list(sommets), faces.copy()
    for debut, n, tours in fab.anneaux.values():
        copies = {}
        for i in range(n):
            copies[debut + i * tours] = len(sommets)
            sommets.append(sommets[debut + i * tours].copy())
        fin = debut + n * tours
        for k, f in enumerate(faces):
            if (f >= debut).all() and (f < fin).all():
                colonnes = (f - debut) % tours
                if (colonnes == tours - 1).any() and (colonnes == 0).any():
                    faces[k] = [copies[v] if (v - debut) % tours == 0 else v for v in f]
    return np.asarray(sommets), faces


def quadrupede(tours=16):
    fab = Fabrique()
    fab.chaine("colonne", -1, [(0.0, 0.62, -0.45), (0.0, 0.66, -0.15), (0.0, 0.68, 0.2), (0.0, 0.66, 0.45)],
                        0.11, tours)
    omoplate = 2
    fab.chaine("cou", len(fab.articulations) - 1, [(0.0, 0.8, 0.62), (0.0, 0.82, 0.8)], 0.07, tours)
    fab.chaine("queue", 0, [(0.0, 0.6, -0.65), (0.0, 0.52, -0.85), (0.0, 0.4, -0.95)], 0.035, tours)
    for cote, signe in (("g", 1.0), ("d", -1.0)):
        fab.chaine("patte_av_" + cote, omoplate, [(signe * 0.08, 0.34, 0.32), (signe * 0.08, 0.04, 0.3)], 0.04, tours)
        fab.chaine("patte_ar_" + cote, 0, [(signe * 0.08, 0.32, -0.36), (signe * 0.08, 0.04, -0.4)], 0.045, tours)
    return fab


def creature(tours=16):
    """Créature à membres en surnombre : un tronc, six pattes, deux tentacules et une crête de trois os."""
    fab = Fabrique()
    racine = fab.chaine("tronc", -1, [(-0.03, 0.5, -0.4), (0.0, 0.55, 0.0), (0.03, 0.55, 0.4)], 0.13, tours)
    for k, z in enumerate((-0.35, 0.0, 0.35)):
        for cote, signe in (("g", 1.0), ("d", -1.0)):
            fab.chaine("patte%d_%s" % (k, cote), 1, [(signe * 0.32, 0.4, z), (signe * 0.45, 0.04, z)], 0.035, tours)
    fab.chaine("tentacule_g", 2, [(0.2, 0.9, 0.6), (0.3, 1.2, 0.7), (0.3, 1.5, 0.75)], 0.03, tours)
    fab.chaine("tentacule_d", 2, [(-0.2, 0.9, 0.6), (-0.3, 1.2, 0.7), (-0.3, 1.5, 0.75)], 0.03,
               tours)
    return fab


def _ecrire(fab, chemin, poids=None, maillage=None):
    """GLB skinné (poids de départ : l'os le plus proche). `maillage` : (sommets, faces) à la place de celui de la
    fabrique, quand une transformation (soudure, soupe, coutures) l'a modifié."""
    sommets, faces = maillage if maillage is not None else fab.maillage()
    from test_poids_de_peau import _poids_les_plus_proches

    joints, w = _poids_les_plus_proches(sommets, fab.articulations)
    return _ecrire_glb(chemin, sommets, faces, joints, w if poids is None else poids, fab.articulations)


def _controles_en_echec(rapport):
    return [l for l in rapport["controles"]["apres"]["controles"] if not l["respecte"]]


# --------------------------------------------------------------------------- mesure indépendante de `_bilan`

def _rapports_au_seuil(mesure):
    """{contrôle: rapport au seuil} lu directement dans la mesure du juge (`rig.mesurer`), sans passer par
    `poids_de_peau._bilan` ni `_pire_en_echec`, avec les seuils en vigueur."""
    sortie = {}
    for c, s in poids_de_peau._controles():
        v = c.lire({"rig": mesure}, {})
        if v is None:
            r = float("inf")
        elif c.sens == "max":
            r = v / s if s > 0 else (0.0 if v <= 0 else float("inf"))
        else:
            r = s / v if v > 0 else float("inf")
        sortie[c.cle] = r
    return sortie


def _pire_independant(rapports):
    return max([0.0] + [r for r in rapports.values() if r > 1.0 + 1e-9])


def _poids_valides(chemin):
    joints, poids = _poids_lus(chemin)
    assert poids.shape[1] == 4 and np.isfinite(poids).all() and (poids >= 0).all()
    assert np.allclose(poids.sum(axis=1), 1.0, atol=1e-5)
    return joints, poids


def _morphologies():
    yield "humanoide_trapu", lambda: (humanoide(1.6), None)
    yield "humanoide_elance", lambda: (humanoide(0.6), None)
    yield "bras_le_long_du_corps", lambda: (humanoide(1.0, ecart_bras=0.005), None)
    yield "quadrupede", lambda: (quadrupede(), None)
    yield "creature_membres_en_surnombre", lambda: (creature(), None)
    yield "os_decentres_sous_la_peau", lambda: (humanoide(1.6, os_decentres=0.05), None)
    yield "jupe_ample", lambda: (avec_jupe(humanoide(1.0)), None)
    yield "cheveux_longs", lambda: (avec_cheveux(humanoide(1.0)), None)
    yield "jupe_et_cheveux_trapu", lambda: (avec_cheveux(avec_jupe(humanoide(1.5))), None)

    def mains():
        f = humanoide(1.0, ecart_bras=0.005)
        return f, mains_fusionnees_aux_cuisses(f)

    def en_soupe():
        f = humanoide(1.0)
        return f, soupe(f)

    def cousu():
        f = humanoide(1.0)
        return f, coutures_dedoublees(f)

    yield "mains_fusionnees_aux_cuisses", mains
    yield "soupe_d_ilots", en_soupe
    yield "coutures_dedoublees", cousu


CAS = dict(_morphologies())
CONFIGURATIONS = {"capsules_seule": (("conforme_capsules", None),), "rattachee_seule": (("conforme_rattachee", None),),
                  "jeu_complet": None}


# --------------------------------------------------------------------------- ce qui ne doit pas avoir bougé

def test_les_lois_d_origine_sont_toujours_candidates_dans_leur_ordre_et_aucun_seuil_ne_s_est_relache():
    noms = [loi for loi, _ in poids_de_peau.CANDIDATS]
    assert noms[:6] == ["relative", "conforme", "conforme_territoires", "conforme_regions", "conforme_corrigee",
                        "conforme_rattachee"]
    assert noms[6:] == ["conforme_capsules"]
    assert set(noms) <= set(poids_de_peau.LOIS)
    # Seuils lus au pas du jour du 28/11/2026 (banc de nuit) : le cliquet ne les resserre que sur preuve et ne les
    # relâche jamais ; une valeur en vigueur plus lâche que celle-ci est un relâchement.
    plafonds = {"rig.epreuve_etirement": 5.0, "rig.epreuve_etirement_median": 0.75, "rig.epreuve_retournes": 0.1,
                "rig.epreuve_effondres": 0.02, "rig.epreuve_parasite": 0.03, "rig.epreuve_deplacement_parasite": 0.03,
                "rig.captation": 0.02}
    vus = {c.cle: s for c, s in poids_de_peau._controles()}
    for cle, plafond in plafonds.items():
        assert cle in vus, cle
        assert vus[cle] <= plafond + 1e-12, (cle, vus[cle], plafond)
    assert vus["rig.sommets_ponderes"] >= 1.0 - 1e-12                 # seuil « min » : jamais en dessous de 1


# --------------------------------------------------------------------------- contre-épreuves par morphologie

@pytest.mark.parametrize("configuration", list(CONFIGURATIONS))
@pytest.mark.parametrize("nom", list(CAS))
def test_un_fichier_livre_n_est_jamais_pire_que_son_origine_sur_aucune_morphologie(tmp_path, nom, configuration):
    fab, maillage = CAS[nom]()
    source = _ecrire(fab, tmp_path / (nom + ".glb"), maillage=maillage)
    sortie = tmp_path / "sortie.glb"
    origine = _rapports_au_seuil(rig.mesurer(source))
    rapport = poids_de_peau.recalculer(source, sortie, candidats=CONFIGURATIONS[configuration])
    assert rapport.get("avant") is not None, rapport.get("motif")
    if not rapport["modifie"]:
        assert not sortie.exists()
        assert "gardé" in rapport["motif"]
        return
    joints, poids = _poids_valides(sortie)
    apres = _rapports_au_seuil(rig.mesurer(sortie))
    # Mesure faite ici, avec les seuils du jour : le pire contrôle en échec ne grandit jamais, et un fichier dont
    # l'origine tient déjà tous ses contrôles n'en perd aucun.
    assert _pire_independant(apres) <= _pire_independant(origine) * (1.0 + 1e-6) + 1e-9, (apres, origine)
    # Garde par contrôle (tour 2), mesurée ici sans passer par `_bilan` : AUCUN contrôle ne dépasse max(1, son
    # rapport d'origine) — ni un contrôle déjà en échec qui grandirait, ni un contrôle qui tenait et se mettrait à
    # échouer.
    reculs = {c: (origine[c], r) for c, r in apres.items()
              if r > max(1.0, origine[c]) * (1.0 + 1e-6) + 1e-9}
    assert not reculs, reculs
    if _pire_independant(origine) == 0.0:
        assert _pire_independant(apres) == 0.0
    # Même verdict que celui rendu par le module.
    assert poids_de_peau._meilleur(rapport["controles"]["avant"], rapport["controles"]["apres"])


@pytest.mark.parametrize("nom", ["soupe_d_ilots", "coutures_dedoublees"])
@pytest.mark.parametrize("configuration", ["capsules_seule", "jeu_complet"])
def test_des_sommets_confondus_gardent_les_memes_poids_sous_la_loi_des_capsules(tmp_path, nom, configuration):
    fab, maillage = CAS[nom]()
    source = _ecrire(fab, tmp_path / "a.glb", maillage=maillage)
    sortie = tmp_path / "b.glb"
    rapport = poids_de_peau.recalculer(source, sortie, candidats=CONFIGURATIONS[configuration])
    assert rapport["modifie"], rapport.get("motif")
    mesure = rig.mesurer(sortie)
    assert mesure["continuite"]["saut_entre_sommets_confondus_max"] == 0.0
    assert mesure["epreuve_de_pose"]["agregat"]["fissure_relative"]["valeur"] == 0.0
    joints, poids = _poids_valides(sortie)
    from monde import glb_lecture

    gltf, binaire = glb_lecture.lire(sortie)
    s = glb_lecture.accesseur(gltf, binaire, gltf["meshes"][0]["primitives"][0]["attributes"]["POSITION"])
    _, groupe = np.unique(np.round(s, 6), axis=0, return_inverse=True)
    groupe = groupe.reshape(-1)
    for g in np.unique(groupe)[::7]:
        membres = np.flatnonzero(groupe == g)
        assert len({(tuple(joints[m][poids[m] > 0]), tuple(np.round(poids[m][poids[m] > 0], 6)))
                    for m in membres}) == 1


def test_la_capsule_d_un_os_est_mesuree_sur_ses_attaches_et_un_os_sans_attache_n_en_a_pas():
    """Réponse connue sur un tube de rayon 0,2 : les os de l'épaule et du coude traversent le tube, leur rayon
    intérieur est lu à la surface (0,2) et leur capsule vaut ETENDUE_DE_LA_TRANSITION fois plus. Un os loin de la
    surface, sans attache visible, n'a pas de capsule (rayon 0) : aucun sommet n'y est « dans la capsule »."""
    from test_poids_de_peau import _bras

    s, f = _bras()
    centres = np.array([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 6.0, 0.0)])
    parent = np.array([-1, 0, 0])
    prep = poids_de_peau._preparer(np.asarray(s, float), np.asarray(f), centres, parent, np.ones(3, bool),
                                   np.arange(3))
    rayon = prep["rayon_interieur"]
    ordre = list(prep["os"])
    assert rayon[ordre.index(0)] == pytest.approx(0.2, abs=1e-6)
    assert rayon[ordre.index(1)] == pytest.approx(0.2, abs=1e-6)
    assert rayon[ordre.index(2)] == 0.0
    dans = prep["dans_capsule"]
    assert not dans[ordre.index(2)].any()
    # Les sommets à plus de 2 × 0,2 du segment de l'épaule (x de 0 à 1) ne sont pas dans sa capsule : x = 1,6 et
    # au-delà (distance au segment √((x−1)² + r²) > 0,4 dès que x − 1 > 0,346).
    x = np.asarray(s)[:, 0]
    assert dans[ordre.index(0)][x < 1.2].all() and not dans[ordre.index(0)][x > 1.5].any()


# --------------------------------------------------------------------------- limites constatées le 28/11/2026 (tour 1), fermées par la garde par contrôle

def _bilan_a_la_main(rapports):
    lignes = [{"controle": c, "rapport_au_seuil": r, "respecte": r is not None and r <= 1.0}
              for c, r in rapports.items()]
    finis = [l["rapport_au_seuil"] if l["rapport_au_seuil"] is not None else 1e12 for l in lignes]
    return {"echecs": sum(not l["respecte"] for l in lignes), "depassement_total": sum(max(0.0, r - 1.0) for r in finis),
            "somme_des_rapports": sum(finis), "controles": lignes}


def test_un_controle_deja_en_echec_qui_s_aggrave_n_est_pas_accepte():
    avant = _bilan_a_la_main({"captation": 26.0, "retournes": 2.79, "etirement": 4.19})
    apres = _bilan_a_la_main({"captation": 0.4, "retournes": 6.23, "etirement": 4.34})
    assert not poids_de_peau._meilleur(avant, apres)


# Marqueurs xfail stricts levés le 28/11/2026 (tour 2) : avec la seule garde par contrôle, aucune loi seule ne
# passait sur ces deux morphologies et l'origine était gardée ; la bande harmonique (`_bande_harmonique`), essayée
# sur l'origine, y est admise (retournés 2,79 → 0,17 et 2,11 → 1,90 fois leur seuil). Mesures :
# application/output/3d/juge/rig_chaine/20261128/tour2/epaules/bande_morphologies.json
@pytest.mark.parametrize("nom", ["jupe_et_cheveux_trapu", "os_decentres_sous_la_peau"])
def test_le_jeu_complet_ne_livre_pas_plus_de_triangles_retournes_que_l_origine(tmp_path, nom):
    fab, maillage = CAS[nom]()
    source = _ecrire(fab, tmp_path / "a.glb", maillage=maillage)
    sortie = tmp_path / "b.glb"
    rapport = poids_de_peau.recalculer(source, sortie)
    assert rapport["modifie"]
    avant, apres = rapport["avant"]["retournes"], rapport["apres"]["retournes"]
    assert apres <= avant * (1.0 + 1e-6)


def test_la_bande_harmonique_est_essayee_apres_les_lois_et_gardee_seulement_si_elle_mesure_mieux(tmp_path):
    """Mains fondues aux cuisses : la meilleure loi seule (relative) laisse un étirement médian à 3,9 fois son seuil,
    concentré aux frontières entre la main et la cuisse (os non contigus). La bande harmonique, essayée après les lois
    sur le fichier retenu, raccorde ces frontières ; elle n'est gardée que si `_prefere` la choisit et que
    `_meilleur` l'admet contre l'origine. Mesuré le 28/11/2026 (tour 2) : médiane 3,87 → 1,06, retournés 3,76 → 1,05
    fois leur seuil."""
    fab, maillage = CAS["mains_fusionnees_aux_cuisses"]()
    source = _ecrire(fab, tmp_path / "a.glb", maillage=maillage)
    sortie = tmp_path / "b.glb"
    rapport = poids_de_peau.recalculer(source, sortie)
    bande = rapport["bande_harmonique"]
    assert bande["base"] == "relative" and bande["admis"] is True and bande["retenue"] is True, bande
    assert rapport["modifie"] and rapport["loi_retenue"] == {"loi": "relative", "parametre": 1.0,
                                                             "bande_harmonique": True}
    loi = next(c for c in rapport["candidats"] if c["loi"] == "relative")["rapports_au_seuil"]
    livre = _rapports_au_seuil(rig.mesurer(sortie))
    cle = "rig.epreuve_etirement_median"
    assert livre[cle] < 0.5 * loi[cle], (livre[cle], loi[cle])
    assert poids_de_peau._prefere(rapport["controles"]["avant"], {"echecs": 0, "controles": [
        {"controle": c, "rapport_au_seuil": r, "respecte": r <= 1.0} for c, r in loi.items()]},
        rapport["controles"]["apres"])


# --------------------------------------------------------------------------- raisons des tentatives du rigger universel

def _rigger(monkeypatch, tmp_path, *, trouve=True, mia=True):
    """Rigger universel, Blender simulé : aucun sous-processus réel (donc aucune carte, aucun réseau)."""
    import subprocess

    import rigify_autorig
    import universal_gltf_rigger as ugr
    from test_universal_gltf_rigger import _build_biped_glb

    monkeypatch.setenv("AURORA_DISABLE_MIA_RIG", "0" if mia else "1")
    monkeypatch.setattr(rigify_autorig, "find_blender", lambda: "/simule/blender" if trouve else None)
    return ugr, subprocess, _build_biped_glb(tmp_path / "biped.glb", with_tail=False)


def test_sans_liste_de_tentatives_la_signature_d_origine_est_servie(tmp_path, monkeypatch):
    ugr, subprocess, biped = _rigger(monkeypatch, tmp_path)
    monkeypatch.setattr(ugr.subprocess, "run", lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, "", "ECHEC"))
    ok, verif, note = ugr._try_blender_rigify_rig_only(biped, tmp_path / "s.glb", "human", biped)
    assert (ok, verif) == (False, None) and note.count("ECHEC") == 2 and " | " in note


def test_une_exception_de_mia_et_un_fichier_absent_de_rigify_gardent_chacun_leur_raison(tmp_path, monkeypatch):
    ugr, subprocess, biped = _rigger(monkeypatch, tmp_path)

    def lance(cmd, **_kw):
        if "--use-mia" in cmd:
            raise subprocess.TimeoutExpired(cmd, 300)
        return subprocess.CompletedProcess(cmd, 0, "RIGIFY_RC0_SANS_FICHIER", "")        # rc 0 mais aucun fichier écrit

    monkeypatch.setattr(ugr.subprocess, "run", lance)
    tentatives: list[dict] = []
    ok, _, note = ugr._try_blender_rigify_rig_only(biped, tmp_path / "s.glb", "human", biped, tentatives=tentatives)
    assert not ok
    assert [t["moteur"] for t in tentatives] == ["mia_mixamo_blender", "blender_rigify"]
    assert "exception" in tentatives[0]["raison"] and "RIGIFY_RC0_SANS_FICHIER" in tentatives[1]["raison"]
    assert note == " | ".join(t["raison"] for t in tentatives)


def test_mia_coupe_une_seule_tentative_et_blender_absent_est_dit(tmp_path, monkeypatch):
    ugr, subprocess, biped = _rigger(monkeypatch, tmp_path, mia=False)
    monkeypatch.setattr(ugr.subprocess, "run", lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 2, "", "SEUL"))
    tentatives: list[dict] = []
    ugr._try_blender_rigify_rig_only(biped, tmp_path / "s.glb", "human", biped, tentatives=tentatives)
    assert [t["moteur"] for t in tentatives] == ["blender_rigify"]
    ugr2, _, biped2 = _rigger(monkeypatch, tmp_path, trouve=False)
    absent: list[dict] = []
    ok, _, note = ugr2._try_blender_rigify_rig_only(biped2, tmp_path / "s.glb", "human", biped2, tentatives=absent)
    assert not ok and note == "blender unavailable" and absent == [{"moteur": "blender", "raison": "blender unavailable"}]


def test_mia_echoue_rigify_reussit_les_deux_tentatives_sont_rapportees_et_le_moteur_est_le_bon(tmp_path, monkeypatch):
    import shutil

    ugr, subprocess, biped = _rigger(monkeypatch, tmp_path)

    def lance(cmd, **_kw):
        if "--use-mia" in cmd:
            return subprocess.CompletedProcess(cmd, 5, "", "MIA_HS")
        shutil.copy2(biped, cmd[cmd.index("--output") + 1])                       # Rigify « réussit »
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(ugr.subprocess, "run", lance)
    monkeypatch.setattr(ugr, "verify_gltf_rig", lambda *a, **k: {"ok": True, "animations_count": 0, "errors": [],
                                                                   "bone_count": 20, "vertex_count": 100})
    tentatives: list[dict] = []
    ok, verif, moteur = ugr._try_blender_rigify_rig_only(biped, tmp_path / "s.glb", "human", biped,
                                                         tentatives=tentatives)
    assert ok and moteur == "blender_rigify"
    assert [(t["moteur"], t["raison"] is None) for t in tentatives] == [("mia_mixamo_blender", False),
                                                                        ("blender_rigify", True)]
    assert "MIA_HS" in tentatives[0]["raison"]
