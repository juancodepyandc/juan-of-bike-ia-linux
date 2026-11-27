"""Identité et voisins d'un modèle livré — mesurés sur des formes construites dont la réponse est connue.

Aucune forme ne représente un sujet : une « figurine » est faite de deux sphères colorées, son identité est son
couple de couleurs. Les ancres et les témoins sont ces couples DESSINÉS (aplats cernés) : le modèle rendu et les
ancres ne sont pas dans le même médium, comme un rendu 3D face à un dessin ou à une photo. Les votes viennent de
faux juges (`identite.JugeSimule`, et des juges biaisés écrits ici) : aucune vision, aucune carte graphique.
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

from juge_3d import identite  # noqa: E402
from juge_3d import mesures  # noqa: E402
from juge_3d import rendu  # noqa: E402

SUJET = ((0.80, 0.05, 0.05), (0.05, 0.10, 0.80))
AUTRE = ((0.05, 0.70, 0.10), (0.85, 0.75, 0.05))
TEMOIN_1 = ((0.70, 0.10, 0.70), (0.05, 0.60, 0.65))
TEMOIN_2 = ((0.90, 0.45, 0.05), (0.30, 0.30, 0.30))
FACE = {"mesurable": True, "pose": {"verticale": "Y", "azimut_deg": 0.0, "hauteur_deg": 0.0, "roulis_deg": 0.0,
                                    "force_perspective": 0.0}}


@pytest.fixture(scope="module")
def dessins(tmp_path_factory) -> dict[str, str]:
    d = tmp_path_factory.mktemp("dessins")
    sortie = {nom: identite._ecrire_png(identite.dessin_bicolore(*c), d / ("%s.png" % nom))
              for nom, c in (("sujet", SUJET), ("autre", AUTRE), ("temoin_1", TEMOIN_1), ("temoin_2", TEMOIN_2))}
    sortie["sujet_bis"] = identite._ecrire_png(identite.dessin_bicolore(*SUJET, cote=300), d / "sujet_bis.png")
    return sortie


def _reconnaitre(tmp_path, modele, dessins, juge, temoins=True, ancres=("sujet", "sujet_bis"), vues=3):
    return identite.mesurer_reconnaissance(
        modele, tmp_path, ancres=[dessins[a] for a in ancres], nature="subject", meme_individu=juge,
        temoins=[dessins["temoin_1"], dessins["temoin_2"]] if temoins else [], vues=vues)


class BiaisParVue:
    """Faux juge biaisé à réponse connue : sur toute paire de médiums différents dont la première image est le
    rendu d'une vue de `vues`, il répond `reponse` quoi qu'il voie ; ailleurs, il juge juste."""

    def __init__(self, vues: set[int], reponse: bool):
        self.vues, self.reponse, self.juste = vues, reponse, identite.JugeSimule()

    def __call__(self, a: str, b: str, nature: str) -> bool | None:
        nom = Path(a).stem
        if nom.startswith("vue_") and nom[4:].isdigit() and int(nom[4:]) in self.vues \
                and identite.medium_de(a) != identite.medium_de(b):
            return self.reponse
        return self.juste(a, b, nature)


# ------------------------------------------------------------------------------------------- reconnaissance

def test_le_changement_de_medium_du_controle_positif_est_reel(tmp_path):
    vue = identite._rendre(identite.figurine(*SUJET), identite.pose_de_depart(None), 256)
    image = identite.image_presentee(vue)
    chemin = identite._ecrire_png(image, tmp_path / "vue.png")
    aplats = identite._ecrire_png(identite.changer_de_medium(image), tmp_path / "aplats.png")
    assert identite.medium_de(chemin) == "rendu" and identite.medium_de(aplats) == "dessin"
    # même individu par construction : la signature (teinte haut / bas) ne change pas
    a, b = identite._signature_bicolore(chemin), identite._signature_bicolore(aplats)
    assert np.linalg.norm(a[0] - b[0]) < 10 and np.linalg.norm(a[1] - b[1]) < 10


def test_le_meme_individu_est_reconnu(tmp_path, dessins):
    r = _reconnaitre(tmp_path, identite.figurine(*SUJET), dessins, identite.JugeSimule())
    assert r["mesurable"] and r["valeur"] == 1.0
    assert r["taux_meme_individu"] == 1.0 and r["sensibilite_medium"] == 1.0 and r["fausses_alarmes"] == 0.0
    assert r["methode"] == "corrigee_par_les_temoins"
    assert r["familles"]["ancres"]["paires"] == 6 and r["familles"]["sensibilite_medium"]["paires"] == 6
    assert all(Path(v["image"]).is_file() for v in r["vues"])


def test_un_autre_individu_n_est_pas_reconnu(tmp_path, dessins):
    r = _reconnaitre(tmp_path, identite.figurine(*AUTRE), dessins, identite.JugeSimule())
    assert r["mesurable"] and r["valeur"] == 0.0 and r["taux_meme_individu"] == 0.0


def test_vision_indisponible_ou_ancres_absentes_le_disent(tmp_path, dessins):
    modele = identite.figurine(*SUJET)
    sans_juge = _reconnaitre(tmp_path, modele, dessins, None)
    assert sans_juge["mesurable"] is False and "vision indisponible" in sans_juge["motif"]
    sans_ancre = identite.mesurer_reconnaissance(modele, tmp_path, ancres=[str(tmp_path / "absente.png")],
                                                 nature="subject", meme_individu=identite.JugeSimule())
    assert sans_ancre["mesurable"] is False and "aucune ancre" in sans_ancre["motif"]
    muet = _reconnaitre(tmp_path, modele, dessins, identite.JugeSimule(abstention=1.0))
    assert muet["mesurable"] is False and "n'a pas tranché" in muet["motif"] and muet.get("valeur") is None


def test_un_juge_en_panne_s_abstient_et_ne_passe_jamais(tmp_path, dessins):
    def panne(a, b, nature):
        raise TimeoutError("read timeout=90")

    r = _reconnaitre(tmp_path, identite.figurine(*SUJET), dessins, panne)
    assert r["mesurable"] is False and r["familles"]["ancres"]["abstentions"] == 6


def test_un_juge_qui_refuse_le_changement_de_medium_est_corrige(tmp_path, dessins):
    # Il refuse toute paire d'un médium à l'autre partant de la vue 0 : 2 paires d'ancres sur 6 et 2 paires du
    # contrôle positif sur 6. La majorité brute tient encore (4/6) ; la correction rend exactement 1.
    r = _reconnaitre(tmp_path, identite.figurine(*SUJET), dessins, BiaisParVue({0}, False))
    assert r["taux_meme_individu"] == pytest.approx(4 / 6, abs=1e-5)
    assert r["sensibilite_medium"] == pytest.approx(4 / 6, abs=1e-5)
    assert r["valeur"] == pytest.approx(1.0)
    # Refusant deux vues sur trois, la majorité brute rejette le bon modèle (2/6) ; la correction le garde.
    r = _reconnaitre(tmp_path / "b", identite.figurine(*SUJET), dessins, BiaisParVue({0, 1}, False))
    assert r["taux_meme_individu"] == pytest.approx(2 / 6, abs=1e-5) and r["valeur"] == pytest.approx(1.0)
    # Et il ne fait pas reconnaître un autre individu.
    r = _reconnaitre(tmp_path / "c", identite.figurine(*AUTRE), dessins, BiaisParVue({0, 1}, False))
    assert r["valeur"] == 0.0


def test_un_juge_qui_refuse_tout_changement_de_medium_ne_conclut_pas(tmp_path, dessins):
    r = _reconnaitre(tmp_path, identite.figurine(*SUJET), dessins, BiaisParVue({0, 1, 2}, False))
    assert r["taux_meme_individu"] == 0.0
    assert r["mesurable"] is False and "ne sépare pas" in r["motif"]


def test_un_juge_qui_dit_meme_a_tout_ne_fait_jamais_passer_un_autre_individu(tmp_path, dessins):
    r = _reconnaitre(tmp_path, identite.figurine(*AUTRE), dessins, BiaisParVue({0, 1, 2}, True))
    assert r["taux_meme_individu"] == 1.0                # la majorité brute l'accepterait
    assert r["mesurable"] is False and r.get("valeur") is None
    # À moitié biaisé (vue 0 seulement) : un autre individu reste à 0.
    r = _reconnaitre(tmp_path / "b", identite.figurine(*AUTRE), dessins, BiaisParVue({0}, True))
    assert r["valeur"] == 0.0


def test_sans_temoins_la_correction_est_dite_partielle(tmp_path, dessins):
    r = _reconnaitre(tmp_path, identite.figurine(*SUJET), dessins, BiaisParVue({0}, False), temoins=False)
    assert r["methode"] == "sans_temoins" and r["valeur"] == pytest.approx(1.0)
    assert any("fausses alarmes non mesurées" in l for l in r["limites"])
    assert r["temoins_mesures"] is False


def test_correction_classique():
    assert identite.reconnaissance_corrigee(0.5, 0.5, 0.0)[0] == pytest.approx(1.0)
    assert identite.reconnaissance_corrigee(0.6, 1.0, 0.6)[0] == pytest.approx(0.0)
    assert identite.reconnaissance_corrigee(1.0, 1.0, 1.0)[0] is None
    assert identite.reconnaissance_corrigee(0.3, 0.0, None)[0] is None


# ------------------------------------------------------------------------------------------- dossier

def test_le_dossier_d_identite_donne_ancres_nature_et_temoins(tmp_path, dessins):
    dossier = {"schema": "aurora.identite-visuelle.v1", "sujets": [
        {"index": 0, "nom": "X", "nature_en": "creature", "etabli": True, "ancres": [dessins["sujet"]],
         "epreuve_des_ancres": "meme_individu"}],
        "journal": {"temoins": {"par_sujet": {"X": {"retenus": [
            {"chemin": dessins["temoin_1"], "domaine": "a.org"}, {"chemin": dessins["temoin_2"], "domaine": "a.org"},
            {"chemin": dessins["autre"], "domaine": "b.org"}]}}}}}
    lu = identite.lire_dossier(dossier)
    assert lu["nature"] == "creature" and lu["ancres"] == [dessins["sujet"]]
    assert identite._choisir_temoins(lu["temoins"], 2) == [dessins["temoin_1"], dessins["autre"]]  # un par domaine
    chemin = tmp_path / "identite.json"
    chemin.write_text(json.dumps(dict(dossier, sujets=[dict(dossier["sujets"][0], etabli=False, categorie=True,
                                                            raison="individus différents")])), encoding="utf-8")
    r = identite.mesurer(identite.figurine(*SUJET), identite=str(chemin), meme_individu=identite.JugeSimule())
    assert r["reconnaissance"]["mesurable"] is False and "n'établit pas" in r["reconnaissance"]["motif"]


# ------------------------------------------------------------------------------------------- voisins : comptes

def _deux_figurines(dx: float):
    a, b = identite.figurine(*SUJET), identite.figurine(*AUTRE, decalage=(dx, 0.0, 0.0))
    return identite.assembler([(a.sommets, a.faces, a.couleur), (b.sommets, b.faces, b.couleur)])


def test_deux_sujets_la_ou_un_seul_est_attendu(tmp_path):
    v = identite.mesurer_voisins(_deux_figurines(2.0), attendus=1)
    assert v["amas"]["sujets"] == 2 and v["amas"]["ecart_au_nombre_attendu"] == 1
    assert v["silhouettes"]["sujets"] == 2 and v["silhouettes"]["ecart_au_nombre_attendu"] == 1
    seul = identite.mesurer_voisins(identite.figurine(*SUJET), attendus=1)
    assert seul["amas"]["ecart_au_nombre_attendu"] == 0 and seul["silhouettes"]["ecart_au_nombre_attendu"] == 0


def test_deux_sujets_accoles_ne_se_voient_que_par_la_vision(tmp_path):
    modele = _deux_figurines(1.0)                         # les corps se pénètrent : un seul amas, une silhouette
    images = [identite._ecrire_png(identite.image_presentee(identite._rendre(modele, identite.pose_de_depart(None),
                                                                                256)), tmp_path / "v.png")]
    v = identite.mesurer_voisins(modele, attendus=1, compter=lambda chemin, nature: {"nombre": 2},
                                 images_de_vue=images)
    assert v["amas"]["sujets"] == 1 and v["silhouettes"]["sujets"] == 1
    assert v["vision"]["sujets"] == 2 and v["vision"]["ecart_au_nombre_attendu"] == 1
    muette = identite.mesurer_voisins(modele, attendus=1, compter=lambda c, n: None, images_de_vue=images)
    assert muette["vision"]["mesurable"] is False


def test_une_soupe_de_triangles_reste_un_seul_sujet_et_un_debris_ne_compte_pas():
    f = identite.figurine(*SUJET)
    # chaque triangle a ses propres sommets, rétréci de 2 % vers son centre : des îlots qui ne se soudent pas
    # mais se touchent (à moins d'un pas), la soupe d'un générateur
    t = f.sommets[f.faces]
    t = t + 0.02 * (t.mean(axis=1, keepdims=True) - t)
    soupe_s = t.reshape(-1, 3)
    soupe_c = f.couleur[f.faces].reshape(-1, 4)
    soupe_f = np.arange(len(soupe_s)).reshape(-1, 3)
    petit = identite.figurine(*AUTRE, decalage=(3.0, 0.0, 0.0), subdivisions=6)
    petit_s = (petit.sommets - petit.sommets.mean(axis=0)) * 0.15 + np.array([2.0, 0.3, 0.0])
    modele = identite.assembler([(soupe_s, soupe_f, soupe_c), (petit_s, petit.faces, petit.couleur)])
    v = identite.mesurer_voisins(modele, attendus=1)
    assert v["amas"]["composantes"] > 100 and v["amas"]["sujets"] == 1 and v["amas"]["amas"] == 2
    assert v["silhouettes"]["sujets"] == 1


# ------------------------------------------------------------------------------------------- voisins : photo

def _photo_avec_voisin(tmp_path: Path) -> tuple[str, str]:
    """Photo construite : le sujet et un voisin côte à côte sur fond gris ; la référence est la photo réduite,
    détourée sur le seul sujet et posée sur un canevas carré plus grand (comme le redresseur). Comme une vraie
    photo, tout porte un grain à plusieurs échelles (tissu, peau, cheveux) : c'est lui qui fixe l'échelle."""
    from scipy import ndimage

    scene = _deux_figurines(1.6)
    vue = rendu.rendre(scene, [0.0, 0.0, 1.0], "Y", 400)
    rng = np.random.default_rng(3)
    grain = sum(ndimage.gaussian_filter(rng.standard_normal(vue.couverture.shape), s) * s for s in (1.5, 4.0, 10.0))
    grain = grain / np.abs(grain).max()
    fond = np.full(vue.couverture.shape + (3,), 0.18)
    lineaire = np.where(vue.couverture[..., None], np.nan_to_num(vue.albedo), fond)
    lineaire = np.clip(lineaire * (1.0 + 0.35 * grain[..., None]), 0, 1)
    srgb = np.rint(rendu.lineaire_vers_srgb(lineaire) * 255).astype(np.uint8)
    photo = np.zeros((460, 560, 3), dtype=np.uint8)
    photo[...] = srgb[0, 0]
    photo[30:430, 80:480] = srgb
    sujet = np.zeros((460, 560), dtype=bool)
    sujet[30:430, 80:480] = vue.primitive == 0
    import cv2

    e = 0.7
    petit = cv2.resize(photo, (round(560 * e), round(460 * e)), interpolation=cv2.INTER_AREA)
    masque = cv2.resize(sujet.astype(np.float32), (round(560 * e), round(460 * e)), interpolation=cv2.INTER_AREA) > 0.5
    reference = np.zeros((500, 500, 4), dtype=np.uint8)
    h, w = petit.shape[:2]
    reference[60:60 + h, 50:50 + w, :3] = np.where(masque[..., None], petit, 0)
    reference[60:60 + h, 50:50 + w, 3] = np.where(masque, 255, 0)
    return (identite._ecrire_png(photo, tmp_path / "photo.png"),
            identite._ecrire_png(reference, tmp_path / "reference.png"))


def test_la_reference_est_retrouvee_dans_la_photo(tmp_path):
    photo, reference = _photo_avec_voisin(tmp_path)
    r = identite.retrouver_dans_la_photo(identite._lire_rgba(reference), identite._lire_rgba(photo))
    assert r["retrouvee"] and r["correlation"] > 0.9 and r["contraste_au_contour"] > 1.0
    assert r["echelle"] == pytest.approx(1 / 0.7, rel=0.03)
    assert r["decalage"][0] == pytest.approx(-50 / 0.7, abs=4) and r["decalage"][1] == pytest.approx(-60 / 0.7, abs=4)


def test_le_sujet_seul_ne_deborde_pas_sur_le_voisin(tmp_path):
    photo, reference = _photo_avec_voisin(tmp_path)
    p = identite.mesurer_dans_la_photo(identite.figurine(*SUJET), reference, photo, identite.pose_de_depart(FACE))
    assert p["mesurable"] and p["placement"]["recouvrement"] > 0.95 and p["placement"]["part_du_sujet_couverte"] > 0.95
    assert p["part_hors_sujet_au_dela_de_la_frange"] < 0.01 and p["copie"]["part_copiee_hors_sujet"] < 0.01


def test_un_voisin_inclus_dans_le_modele_est_mesure_et_copie_de_la_photo(tmp_path):
    photo, reference = _photo_avec_voisin(tmp_path)
    p = identite.mesurer_dans_la_photo(_deux_figurines(1.6), reference, photo, identite.pose_de_depart(FACE),
                                       autres=[[0.5, 0.0, 1.0, 1.0]], planche=tmp_path / "planche.png")
    assert p["mesurable"] and p["placement"]["part_du_sujet_couverte"] > 0.95   # le sujet est posé sur le sujet
    assert 0.35 < p["part_hors_sujet"] < 0.65
    assert p["copie"]["part_copiee_hors_sujet"] > 0.3
    assert p["part_sur_autres"] > 0.3
    assert Path(p["planche"]).is_file()


def test_un_bourrelet_deborde_mais_n_est_pas_copie_de_la_photo(tmp_path):
    photo, reference = _photo_avec_voisin(tmp_path)
    f = identite.figurine(*SUJET)
    bosse = identite.figurine(SUJET[1], SUJET[1], subdivisions=12)
    bosse_s = (bosse.sommets - bosse.sommets.mean(axis=0)) * 0.35 + np.array([-0.75, 0.4, 0.0])
    modele = identite.assembler([(f.sommets, f.faces, f.couleur), (bosse_s, bosse.faces, bosse.couleur)])
    p = identite.mesurer_dans_la_photo(modele, reference, photo, identite.pose_de_depart(FACE))
    assert p["mesurable"] and p["part_hors_sujet_au_dela_de_la_frange"] > 0.03
    assert p["copie"]["part_copiee_hors_sujet"] < 0.25 * p["part_hors_sujet_au_dela_de_la_frange"]


def test_sans_photo_le_voisinage_dit_pourquoi_il_n_est_pas_mesure():
    v = identite.mesurer_voisins(identite.figurine(*SUJET), attendus=None)
    assert v["photo"]["mesurable"] is False and "photo" in v["photo"]["motif"]
    assert "ecart_au_nombre_attendu" not in v["amas"] and v["limites"]


# ------------------------------------------------------------------------------------------- contrat

def _glb_couleurs(chemin: Path, modele: rendu.ModeleTexture) -> Path:
    """GLB minimal : une primitive, positions, COLOR_0 et indices, un matériau blanc."""
    binaire = bytearray()
    vues, accesseurs = [], []

    def ajouter(tableau: np.ndarray, type_: str, composant: int, bornes: bool = False) -> int:
        while len(binaire) % 4:
            binaire.append(0)
        donnees = np.ascontiguousarray(tableau).tobytes()
        vues.append({"buffer": 0, "byteOffset": len(binaire), "byteLength": len(donnees)})
        binaire.extend(donnees)
        a = {"bufferView": len(vues) - 1, "componentType": composant, "count": int(len(tableau)), "type": type_}
        if bornes:
            a.update({"min": tableau.min(axis=0).tolist(), "max": tableau.max(axis=0).tolist()})
        accesseurs.append(a)
        return len(accesseurs) - 1

    p = ajouter(modele.sommets.astype(np.float32), "VEC3", 5126, True)
    c = ajouter(modele.couleur.astype(np.float32), "VEC4", 5126)
    i = ajouter(modele.faces.reshape(-1).astype(np.uint32), "SCALAR", 5125)
    while len(binaire) % 4:
        binaire.append(0)
    gltf = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(binaire)}], "bufferViews": vues,
            "accessors": accesseurs, "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1]}}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": p, "COLOR_0": c}, "indices": i, "material": 0}]}],
            "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0}
    texte = json.dumps(gltf).encode()
    texte += b" " * ((4 - len(texte) % 4) % 4)
    corps = struct.pack("<I4s", len(texte), b"JSON") + texte + struct.pack("<I4s", len(binaire), b"BIN\x00") + bytes(binaire)
    chemin.write_bytes(struct.pack("<4sII", b"glTF", 2, 12 + len(corps)) + corps)
    return chemin


def test_contrat_du_rapport_et_lecture_par_le_verdict(tmp_path, dessins):
    glb = _glb_couleurs(tmp_path / "modele.glb", identite.figurine(*SUJET))
    r = identite.mesurer(glb, ancres=[dessins["sujet"]], temoins=[dessins["temoin_1"]],
                         meme_individu=identite.JugeSimule(), fidelite=FACE, exemplaires_attendus=1,
                         dossier=tmp_path / "sortie")
    assert r["schema"] == identite.SCHEMA and r["mesurable"] and isinstance(r["duree_s"], float)
    json.dumps(r)                                          # sérialisable
    rapports = {"instruments": {"identite": r}}
    assert mesures.lire(rapports, "identite.reconnaissance.valeur") == 1.0
    assert mesures.lire(rapports, "identite.voisins.amas.ecart_au_nombre_attendu") == 0
    assert mesures.lire(rapports, "identite.voisins.photo.part_hors_sujet") is None   # non mesurable : absent
    assert r["reconnaissance"]["pose"]["origine"].startswith("pose retrouvée")


def test_sans_dossier_les_rendus_ne_sont_pas_presentes_comme_conserves(dessins):
    r = identite.mesurer(identite.figurine(*SUJET), ancres=[dessins["sujet"]], meme_individu=identite.JugeSimule())
    assert all(v["image"] is None for v in r["reconnaissance"]["vues"])
    assert any("non conservés" in l for l in r["limites"])


def test_cli(tmp_path, dessins, capsys):
    glb = _glb_couleurs(tmp_path / "modele.glb", identite.figurine(*SUJET))
    code = identite.main([str(glb), "--ancre", dessins["sujet"], "--exemplaires", "1", "--sortie", str(tmp_path / "s")])
    rapport = json.loads((tmp_path / "s" / "identite.json").read_text(encoding="utf-8"))
    assert code == 0                                         # les comptes sont mesurés…
    assert rapport["reconnaissance"]["mesurable"] is False   # …mais sans --vision, la reconnaissance le dit
    assert "vision indisponible" in rapport["reconnaissance"]["motif"]
    assert rapport["voisins"]["silhouettes"]["sujets"] == 1
