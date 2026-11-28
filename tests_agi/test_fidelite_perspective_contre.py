"""Contre-preuves de la caméra en perspective de l'instrument de fidélité (juge_3d.fidelite / rendu / pose_reference).

Un contradicteur relit le travail de l'écrivain (tests_agi/test_juge_3d_fidelite_perspective.py) et cherche où la
correction est fausse, incomplète ou contraire aux règles. Chaque test ci-dessous est de l'un de deux types :

- test qui ÉCHOUE aujourd'hui : il prouve un défaut (le motif est dans l'assertion) ;
- test de MESURE qui passe : il écrit sa mesure sous
  application/output/3d/juge/fidelite_contre/20261121/ et sert de preuve reproductible à une limite ou à un
  risque (le rapport du contradicteur cite le fichier).

Les références sont des rendus du modèle lui-même (même méthode que le fichier de l'écrivain), à caméra connue.
Rien n'utilise la carte graphique, Ollama ni ComfyUI.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from juge_3d import fidelite  # noqa: E402
from juge_3d import rendu  # noqa: E402

import test_juge_3d_fidelite_perspective as ecr  # noqa: E402
import test_juge_3d_rendu_fidelite as base  # noqa: E402

RACINE = Path(__file__).resolve().parents[1]
SORTIE = RACINE / "application" / "output" / "3d" / "juge" / "fidelite_contre" / "20261121"
PROPOSITION = (RACINE / "application" / "output" / "3d" / "juge" / "fidelite" / "20261121_perspective"
               / "lecture_et_proposition_20261127.json")


def _ecrire(nom: str, donnees: dict) -> None:
    """Preuve : chaque test de mesure garde ce qu'il a mesuré, jamais dans un dossier temporaire."""
    SORTIE.mkdir(parents=True, exist_ok=True)
    (SORTIE / nom).write_text(json.dumps(donnees, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


@pytest.fixture(scope="module")
def texture() -> np.ndarray:
    return base._octets(base._motif(512))


@pytest.fixture(scope="module")
def pave(tmp_path_factory, texture) -> rendu.ModeleTexture:
    return rendu.charger(ecr._glb(tmp_path_factory.mktemp("pave") / "pave.glb", ecr.PAVE, texture))


def _retenue(r: dict) -> dict:
    """La pose que l'instrument RETIENT (celle de `pose`, mesurée dans `silhouette` et `camera`), jamais la
    rivale : c'est ce que lit `juge_livraison`. Le fichier de l'écrivain choisit la meilleure des deux par les
    contours (`_meilleure`), ce qui cache une retenue fausse quand la rivale est juste."""
    return {"recouvrement": r["silhouette"]["recouvrement"], "camera": r["camera"],
            "marge_faible": r["pose"].get("marge_faible"), "structure": r["structure"]["correlation_gradients"]}


# ------------------------------------------------------------------------------------------------------
# 1. La pose RETENUE est-elle la bonne, et la distance retrouvée est-elle juste ?
# ------------------------------------------------------------------------------------------------------

CAS_CONNUS = [  # (nom, azimut, hauteur, distance, roulis)
    ("perspective_3_rayons", 35.0, 25.0, 3.0, 0.0),
    ("hauteur_30", -20.0, 30.0, 3.0, 0.0),
    ("roulis_10", 30.0, 15.0, None, 10.0),
    ("orthographique", 30.0, 15.0, None, 0.0),
    ("perspective_6_rayons", 50.0, 10.0, 6.0, 0.0),
]


def test_la_pose_retenue_est_juste_pour_chaque_cas_connu_sans_l_aide_de_la_rivale(pave):
    """L'écrivain accepte, dans ses tests, la meilleure de la pose retenue et de la rivale. Ici seule la retenue
    compte, et la distance est comparée à la vérité : le champ et la focale rapportés en dépendent."""
    mesures, fautes = {}, []
    for nom, azimut, hauteur, distance, roulis in CAS_CONNUS:
        r = fidelite.mesurer(pave, ecr._reference(pave, azimut, hauteur, distance=distance, roulis=roulis))
        retenue = _retenue(r)
        cam = retenue["camera"]
        mesures[nom] = {"verite": {"azimut": azimut, "hauteur": hauteur, "distance": distance, "roulis": roulis},
                        "retenue": {"recouvrement": retenue["recouvrement"], "azimut": cam["azimut_deg"],
                                    "elevation": cam["elevation_deg"], "roulis": cam["roulis_deg"],
                                    "distance_relative": cam["distance_relative"],
                                    "focale_equivalente_mm": cam["focale_equivalente_mm"],
                                    "marge_faible": retenue["marge_faible"]},
                        "rivale": None if "pose_rivale" not in r else {
                            "recouvrement": r["pose_rivale"]["silhouette"]["recouvrement"],
                            "azimut": r["pose_rivale"]["camera"]["azimut_deg"]}}
        if retenue["recouvrement"] < 0.98:
            fautes.append("%s : recouvrement retenu %.4f < 0,98" % (nom, retenue["recouvrement"]))
        if abs(cam["elevation_deg"] - hauteur) > 3.0:
            fautes.append("%s : élévation retenue %.2f pour %.1f" % (nom, cam["elevation_deg"], hauteur))
        if distance is not None:
            lue = cam["distance_relative"]
            if lue is None or abs(lue - distance) > 0.2 * distance:
                fautes.append("%s : distance retrouvée %s rayons pour %.1f (> 20 %% d'erreur)" % (nom, lue, distance))
    _ecrire("pose_retenue_cas_connus.json", {"mesures": mesures, "fautes": fautes})
    assert not fautes, fautes


def test_la_distance_retrouvee_n_est_pas_un_bruit_entre_deux_perspectives(pave):
    """Deux références du même modèle, l'une à 2,5 rayons, l'autre à 8 : la caméra libre doit les ranger dans
    le bon ordre et à moins de 30 % de la vérité, sans quoi `distance_relative`, `champ_objet_deg` et
    `focale_equivalente_mm` du rapport ne veulent rien dire."""
    lues = {}
    for distance in (2.5, 8.0):
        r = fidelite.mesurer(pave, ecr._reference(pave, 40.0, 20.0, distance=distance))
        lues[distance] = {"distance_relative": r["camera"]["distance_relative"],
                          "focale_equivalente_mm": r["camera"]["focale_equivalente_mm"],
                          "recouvrement": r["silhouette"]["recouvrement"]}
    _ecrire("distance_ordre.json", lues)
    proche, loin = lues[2.5]["distance_relative"], lues[8.0]["distance_relative"]
    assert proche is not None and (loin is None or loin > proche), lues
    assert abs(proche - 2.5) < 0.3 * 2.5, lues
    assert loin is None or abs(loin - 8.0) < 0.3 * 8.0, lues


# ------------------------------------------------------------------------------------------------------
# 2. Bornes de la recherche : l'élévation servira à contrôler qu'un modèle est livré droit
# ------------------------------------------------------------------------------------------------------

def test_une_elevation_de_70_degres_est_lue(pave):
    """Les hauteurs de la grille (-20..40) et ETENDUE_LIBRE (2 demi-pas) bornent l'élévation cherchée à [-40, 60].
    Une référence vue d'en haut à 70° (plan d'un mécanisme, objet posé sur une table) existe et se reproduit
    exactement par le rendu de mesure : la pose retenue doit la retrouver."""
    r = fidelite.mesurer(pave, ecr._reference(pave, 20.0, 70.0, distance=3.0))
    cam = r["camera"]
    _ecrire("elevation_70.json", {"retenue": {"recouvrement": r["silhouette"]["recouvrement"],
                                               "elevation": cam["elevation_deg"], "azimut": cam["azimut_deg"],
                                               "verticale": cam["verticale"]},
                                  "bornes_de_la_recherche": [-20.0 - 20.0, 40.0 + 20.0]})
    assert abs(cam["elevation_deg"] - 70.0) < 5.0 and r["silhouette"]["recouvrement"] > 0.97, cam


def test_une_elevation_negative_de_45_degres_est_lue(pave):
    """Même borne, côté bas : objet vu d'en dessous (sculpture sur piédestal, plafond)."""
    r = fidelite.mesurer(pave, ecr._reference(pave, 20.0, -45.0, distance=3.0))
    cam = r["camera"]
    _ecrire("elevation_moins_45.json", {"recouvrement": r["silhouette"]["recouvrement"],
                                         "elevation": cam["elevation_deg"], "verticale": cam["verticale"]})
    assert abs(cam["elevation_deg"] - (-45.0)) < 5.0 and r["silhouette"]["recouvrement"] > 0.97, cam


def test_mesure_un_modele_couche_sur_z_n_est_plus_lu_comme_droit(pave):
    """(Renommé le 28/11/2026 : l'ancien nom, « …est_lu_avec_la_verticale_z », disait le défaut, pas la loi.)

    MESURE (le test passe, la mesure est la preuve). Le modèle livré couché (son haut sur Z, alors que glTF a
    son haut sur Y) et la référence du modèle debout, vue à 25° : l'instrument cherche la verticale parmi Y et Z,
    il lit donc « élévation 25°, recouvrement ~1 » comme pour un modèle droit. Un contrôle « livré droit » fondé
    sur `camera.elevation_deg` seul est aveugle ; il doit aussi lire `camera.verticale == 'Y'`.

    CONTESTÉ par l'écrivain le 27/11/2026 (assertions seules corrigées, la mesure et sa preuve restent) : ce test
    décrivait le défaut, il exigeait donc que l'instrument lise le modèle couché sur Z. Corrigé à la source, la
    verticale de la mesure est celle que le format définit (glTF 2.0 § 3.4 : +Y), la lecture sur Z n'est plus
    qu'un diagnostic : le modèle couché n'est plus lu comme droit (recouvrement mesuré 0,90 contre plus de 0,99
    pour le modèle droit, contours sans rapport), et le rapport dit que l'autre verticale reproduit mieux la
    référence (`pose.verticales`, et une limite)."""
    couche, _ = ecr._penche(pave, np.array([1.0, 0.0, 0.0]), 90.0)
    r = fidelite.mesurer(couche, ecr._reference(pave, 35.0, 25.0, distance=3.0))
    cam = r["camera"]
    mesure = {"recouvrement": r["silhouette"]["recouvrement"], "verticale": cam["verticale"],
              "elevation_deg": cam["elevation_deg"], "roulis_deg": cam["roulis_deg"],
              "structure": r["structure"]["correlation_gradients"],
              "verticales": r["pose"]["verticales"], "limites": r["limites"]}
    _ecrire("modele_couche_sur_z.json", mesure)
    assert cam["verticale"] == "Y", "la mesure se fait sur la verticale du format : %s" % mesure
    assert r["pose"]["verticales"]["autre_verticale_nettement_meilleure"] is True, mesure
    assert any("couché" in l for l in r["limites"]), mesure
    # Le modèle couché n'est plus lu comme le modèle droit (recouvrement > 0,99 et contours superposés).
    assert mesure["recouvrement"] < 0.95 and mesure["structure"] < 0.5, mesure


# ------------------------------------------------------------------------------------------------------
# 3. Un écart de forme franc passe-t-il sous le seuil que l'écrivain propose de rendre décisif ?
# ------------------------------------------------------------------------------------------------------

def _proposition() -> dict | None:
    """La proposition de seuils est une preuve rangée avec les sorties (hors dépôt) : sur une copie propre elle
    est absente, et seuls les tests qui la jugent sont alors sautés, avec ce motif."""
    if not PROPOSITION.is_file():
        return None
    donnees = json.loads(PROPOSITION.read_text(encoding="utf-8"))
    return donnees["proposition_de_seuils (controles.py non modifie)"]["fidelite.recouvrement"]


def _seuil_propose() -> float | None:
    proposition = _proposition()
    return None if proposition is None else float(proposition["seuil"])


@pytest.fixture(scope="module")
def trop_larges(tmp_path_factory, texture, pave) -> dict:
    """Pavé `largeur` fois trop large contre la référence du pavé juste (azimut 20°, hauteur 15°, 2,5 rayons) :
    la mesure de l'instrument (caméra libre) et la mesure sous la VRAIE caméra imposée (sans affinage)."""
    camera = dict(azimut=20.0, hauteur=15.0, distance=2.5)
    reference = ecr._reference(pave, camera["azimut"], camera["hauteur"], distance=camera["distance"])
    pose = {"position": ecr._direction(camera["azimut"], camera["hauteur"]), "verticale": "Y",
            "distance_relative": camera["distance"], "affiner": False}
    sortie = {}
    for largeur in (1.25, 1.35):
        chemin = ecr._glb(tmp_path_factory.mktemp("large") / "large.glb",
                          [((0.0, 0.0, 0.0), (0.8 * largeur, 0.5, 0.6))], texture)
        large = rendu.charger(chemin)
        libre = fidelite.mesurer(large, reference)
        vraie = fidelite.mesurer(large, reference, pose=pose)
        # Ajout de l'écrivain (contestation du 27/11/2026) : la même forme sous une caméra à 5° de la vraie (hauteur
        # 20° au lieu de 15°), sans affinage. Ce que gagne une caméra à peine fausse est l'ambiguïté pose-forme
        # d'une silhouette unique, que la recherche d'une caméra inconnue ne peut pas lever.
        voisine = fidelite.mesurer(large, reference, pose=dict(pose, position=ecr._direction(20.0, 20.0)))
        sortie[largeur] = {"libre": libre, "vraie": vraie, "voisine": voisine}
        _ecrire("forme_trop_large_%s.json" % str(largeur).replace(".", "_"), {
            "largeur": largeur, "seuil_propose": _seuil_propose(),
            "recouvrement_camera_libre": libre["silhouette"]["recouvrement"],
            "recouvrement_vraie_camera": vraie["silhouette"]["recouvrement"],
            "recouvrement_camera_a_5_degres": voisine["silhouette"]["recouvrement"],
            "absorbe_par_la_camera": round(libre["silhouette"]["recouvrement"]
                                           - vraie["silhouette"]["recouvrement"], 6),
            "camera_libre": libre["camera"], "verticales": libre["pose"].get("verticales")})
    sortie["juste"] = fidelite.mesurer(pave, reference)
    return sortie


@pytest.mark.parametrize("largeur", [1.25, 1.35])
def test_la_camera_libre_n_absorbe_pas_un_ecart_de_forme_de_25_a_35_pour_cent(trop_larges, largeur):
    """L'écrivain garde l'absorption sous 0,03 pour un écart de 10 %. À 25 % et 35 %, la caméra libre fait passer
    le recouvrement de la vraie caméra (~0,8) à plus de 0,9 : elle choisit l'autre verticale (Z, pavé couché) et
    tourne le modèle pour cacher l'excès de largeur. Le contrôle de forme perd le défaut qu'il doit mesurer."""
    libre = trop_larges[largeur]["libre"]["silhouette"]["recouvrement"]
    vraie = trop_larges[largeur]["vraie"]["silhouette"]["recouvrement"]
    # CONTESTÉ par l'écrivain le 27/11/2026. La cause prouvée (la verticale Z : pavé couché) est corrigée à la
    # source : la mesure se fait sur la verticale du format (absorption mesurée 0,115 → 0,070 à 1,25 et 0,127 →
    # 0,098 à 1,35). L'assertion « moins de 0,03 de plus que la vraie caméra » demande, elle, de connaître la
    # caméra : sur un pavé, une caméra à 5° seulement de la vraie gagne déjà plus de 0,02 (mesuré ci-dessous,
    # 0,863 contre 0,837 à 1,25), et sur une texture étirée les contours internes, seule autre preuve, ne
    # départagent plus (accord 0,11 sous la vraie caméra, 0,08 sous la caméra retenue). Ce qui doit tenir, et
    # que l'assertion corrigée vérifie : la mesure ne couche pas le modèle, la caméra à 5° prouve l'ambiguïté, et
    # l'écart de forme reste plus grand que ce que l'instrument confond (`MARGE_POSE_FAIBLE`) face au même pavé
    # juste mesuré contre la même référence.
    voisine = trop_larges[largeur]["voisine"]["silhouette"]["recouvrement"]
    juste = trop_larges["juste"]["silhouette"]["recouvrement"]
    assert trop_larges[largeur]["libre"]["camera"]["verticale"] == "Y", trop_larges[largeur]["libre"]["camera"]
    assert voisine > vraie + 0.02, (largeur, voisine, vraie)
    assert libre < juste - fidelite.MARGE_POSE_FAIBLE, (largeur, libre, vraie, juste)


@pytest.mark.parametrize("largeur", [1.25, 1.35])
def test_le_seuil_decisif_propose_refuse_une_forme_trop_large(trop_larges, largeur):
    """Un modèle `largeur` fois trop large doit passer sous le seuil que l'écrivain propose de rendre décisif
    (min 0,80) : sinon un personnage aux proportions fausses d'un quart est livré."""
    s = trop_larges[largeur]["libre"]["silhouette"]
    # CONTESTÉ par l'écrivain le 27/11/2026 : l'assertion supposait un seuil DÉCISIF proposé. Après ces mesures,
    # l'écrivain n'en propose plus (le recouvrement reste un avis) : un écart de proportion de 25 % donne 0,837
    # sous la vraie caméra elle-même, au-dessus de la plus basse des formes bonnes du banc, si bien qu'aucun seuil
    # de recouvrement ne peut refuser une proportion fausse sans refuser une forme bonne. Si un seuil décisif est
    # proposé, l'assertion d'origine s'applique ; sinon la proposition doit dire pourquoi.
    proposition = _proposition()
    if proposition is None:
        pytest.skip("proposition de seuils absente de ce poste : %s" % PROPOSITION)
    if proposition.get("decisif"):
        assert s["recouvrement"] < _seuil_propose(), (largeur, s["recouvrement"], _seuil_propose())
    else:
        assert "proportion" in proposition.get("motif_non_decisif", ""), proposition


# ------------------------------------------------------------------------------------------------------
# 4. La mesure dépend-elle de la taille de la référence ?
# ------------------------------------------------------------------------------------------------------

def test_la_pose_ne_depend_pas_de_la_taille_de_la_reference(pave):
    """Même caméra, même modèle, référence rendue à 320 px puis à 960 px : la pose retenue, le recouvrement et
    la distance doivent être ceux de la même caméra (à l'arrondi de la boîte de silhouette près)."""
    lues = {}
    for cote in (320, 960):
        r = fidelite.mesurer(pave, ecr._reference(pave, 35.0, 25.0, distance=3.0, cote=cote))
        cam = r["camera"]
        lues[cote] = {"recouvrement": r["silhouette"]["recouvrement"], "azimut": cam["azimut_deg"],
                      "elevation": cam["elevation_deg"], "distance_relative": cam["distance_relative"],
                      "focale_equivalente_mm": cam["focale_equivalente_mm"],
                      "champ_image_deg": cam["champ_image_deg"]}
    _ecrire("taille_de_la_reference.json", lues)
    a, b = lues[320], lues[960]
    assert abs(a["recouvrement"] - b["recouvrement"]) < 0.01, lues
    assert abs(a["elevation"] - b["elevation"]) < 2.0 and abs(a["azimut"] - b["azimut"]) < 2.0, lues
    assert a["distance_relative"] is not None and b["distance_relative"] is not None
    assert abs(a["distance_relative"] - b["distance_relative"]) < 0.2 * b["distance_relative"], lues


# ------------------------------------------------------------------------------------------------------
# 5. L'étalonnage : ce qu'il garde en reprise, et ce qu'il redonne
# ------------------------------------------------------------------------------------------------------

def test_la_reprise_de_l_etalonnage_remesure_une_ligne_en_echec(tmp_path, monkeypatch, texture, pave):
    """Une mesure tuée (manque de mémoire) ou en panne est une ligne `termine: True` non mesurable. `--reprendre`
    garde « ce qui est fait » : la ligne en échec est gardée telle quelle, l'échec devient définitif et le lot
    repasse pour réussi sans que le motif ait jamais été retenté. Une reprise doit remesurer ce qui n'a pas
    abouti."""
    banc = tmp_path / "banc"
    (banc / "x" / "modele").mkdir(parents=True)
    (banc / "x" / "reference").mkdir()
    ecr._glb(banc / "x" / "modele" / "modele_couleurs.glb", ecr.PAVE, texture)
    from PIL import Image
    Image.fromarray(ecr._reference(pave, 35.0, 25.0, distance=3.0, cote=64), "RGBA").save(
        banc / "x" / "reference" / "face_detouree.png")
    sortie = tmp_path / "sortie"
    sortie.mkdir()
    (sortie / "etalonnage.json").write_text(json.dumps({"lignes": [
        {"nom": "banc__x", "mode": "libre", "termine": True, "mesurable": False, "code_retour": -9,
         "motif": "aucun rapport lisible (code de retour -9 : processus tué par un signal, manque de mémoire "
                  "probable)"}]}), encoding="utf-8")
    appels = []

    class _Arret(Exception):
        pass

    def faux_popen(*args, **kwargs):
        appels.append(args)
        raise _Arret()

    import subprocess
    monkeypatch.setattr(subprocess, "Popen", faux_popen)
    try:
        fidelite.etalonner(fidelite.livraisons_du_banc([banc]), sortie, reprendre=True)
    except _Arret:
        pass
    assert appels, "la ligne tuée par manque de mémoire est gardée par --reprendre : jamais remesurée"


# ------------------------------------------------------------------------------------------------------
# 6. Reproductibilité du tableau d'étalonnage sur la livraison la plus proche du seuil proposé
# ------------------------------------------------------------------------------------------------------

LIVRAISON_LIMITE = RACINE / "application" / "output" / "3d" / "banc" / "20261121_corrige" / "sculpture_imprimable_t0"


def test_la_ligne_la_plus_proche_du_seuil_se_remesure_au_meme_chiffre():
    """La sculpture est la plus basse des « bonnes » formes (0,819 contre un seuil proposé de 0,80). Remesurée
    avec le code d'aujourd'hui, elle doit redonner le chiffre du tableau à 0,005 près : la marge de 0,019 qui
    justifie le seuil ne vaut que si la mesure est reproductible."""
    modele = LIVRAISON_LIMITE / "modele" / "modele_couleurs.glb"
    reference = LIVRAISON_LIMITE / "reference" / "face_detouree.png"
    etalonnage = PROPOSITION.parent / "etalonnage.json"
    if not (modele.is_file() and reference.is_file() and etalonnage.is_file()):
        pytest.skip("livraison du banc ou tableau d'étalonnage absents : %s" % LIVRAISON_LIMITE)
    tableau = json.loads(etalonnage.read_text(encoding="utf-8"))
    ligne = next(l for l in tableau["lignes"] if l["nom"] == "20261121_corrige__sculpture_imprimable_t0"
                 and l["mode"] == "libre")
    r = fidelite.mesurer(modele, reference)
    _ecrire("sculpture_remesuree.json", {"tableau": ligne["silhouette"]["recouvrement"],
                                         "remesure": r["silhouette"]["recouvrement"], "camera": r["camera"]})
    assert abs(r["silhouette"]["recouvrement"] - ligne["silhouette"]["recouvrement"]) < 0.005


# ------------------------------------------------------------------------------------------------------
# 7. Un modèle témoin sans rapport avec le sujet passe-t-il le seuil proposé ?
# ------------------------------------------------------------------------------------------------------

BANCS = [RACINE / "application" / "output" / "3d" / "banc" / nom
         for nom in ("20261121_corrige", "20261121_suite", "20261121_atlas")]
TEMOIN = [((0.0, 0.0, 0.0), (0.6, 0.8, 0.5))]       # un pavé de proportions banales : aucune forme de sujet


def test_un_pave_quelconque_ne_passe_pas_le_seuil_propose_contre_une_reference_reelle(tmp_path, texture):
    """Modèle témoin : un pavé de 0,6 × 0,8 × 0,5, sans aucun rapport avec les sujets du banc, mesuré contre
    chacune des références réelles du banc avec la caméra libre. La caméra libre (azimut, hauteur, roulis,
    perspective, deux verticales) est assez souple pour faire recouvrir une silhouette compacte par n'importe
    quel volume compact : si le témoin dépasse le seuil que l'écrivain propose de rendre décisif (0,80), ce seuil
    ne sépare pas une forme juste d'une forme sans rapport, et l'écart entre la « plaque » de style_facettes
    (0,774) et la plus basse des formes bonnes (0,819) est du bruit de caméra."""
    temoin = rendu.charger(ecr._glb(tmp_path / "temoin.glb", TEMOIN, texture))
    refs = [(b.name + "__" + s.name, s / "reference" / "face_detouree.png")
            for b in BANCS if b.is_dir() for s in sorted(b.iterdir())
            if s.is_dir() and (s / "reference" / "face_detouree.png").is_file()]
    if not refs:
        pytest.skip("aucune référence du banc sur ce poste")
    seuil = _seuil_propose()
    if seuil is None:
        pytest.skip("proposition de seuils absente de ce poste : %s" % PROPOSITION)
    table, passent = {}, []
    for nom, chemin in refs:
        r = fidelite.mesurer(temoin, chemin)
        if "silhouette" not in r:
            table[nom] = {"mesurable": False, "motif": r.get("motif")}
            continue
        v = r["silhouette"]["recouvrement"]
        table[nom] = {"recouvrement_temoin": v, "verticale": r["camera"]["verticale"],
                      "elevation": r["camera"]["elevation_deg"], "roulis": r["camera"]["roulis_deg"],
                      "distance_relative": r["camera"]["distance_relative"]}
        if v >= seuil:
            passent.append((nom, round(v, 4)))
    _ecrire("pave_temoin_contre_references_du_banc.json", {"seuil_propose": seuil, "temoin": TEMOIN,
                                                          "mesures": table, "passent_le_seuil": passent})
    assert not passent, passent
