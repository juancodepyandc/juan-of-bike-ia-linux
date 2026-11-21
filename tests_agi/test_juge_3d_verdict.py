"""Verdict du juge général : ce que la demande exige, confronté à ce qui est mesuré."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

RACINE = Path(__file__).resolve().parents[1]
SERVICES = RACINE / "application" / "python-services"
sys.path.insert(0, str(SERVICES))

from juge_3d import controles, exigences, mesures, seuils, verdict  # noqa: E402,F401
from juge_3d import maillage as lecture  # noqa: E402

VIDE = {"schema": seuils.SCHEMA, "ratchet_level": 0, "seuils": {}, "echantillons": {}, "historique": []}


def _rapports(**instruments):
    return {"instruments": instruments}


def _solide(**plus):
    base = {"mesurable": True, "forme": "volume", "etendue": [0.4, 1.0, 0.3],
            "interieur_visible": {"part": 0.0}, "morceaux": {"flottants": 0}}
    base.update(plus)
    return base


def _fichier_sain(**plus):
    base = {"mesurable": True, "validite": {"mesurable": True, "nombre_erreurs": 0},
            "poids_mort": {"inutilises": {"images": 0}, "images_en_double": {"copies_en_trop": 0}}}
    base.update(plus)
    return base


def test_tout_tenu_donne_un_verdict_accepte_et_les_mesures_a_consigner(tmp_path):
    v = verdict.juger(None, ["fichier_valide", "volume_ferme", "sans_fragment"],
                      rapports=_rapports(solidite=_solide(), fichier=_fichier_sain()), etat_seuils=VIDE)
    assert v["verdict"] == "accepte" and v["manques"] == [] and v["non_jugees"] == []
    assert {e: b["statut"] for e, b in v["exigences"].items()} == {
        "fichier_valide": "tenue", "volume_ferme": "tenue", "sans_fragment": "tenue"}
    assert v["mesures_retenues"]["solidite.interieur_visible"] == 0.0
    registre = tmp_path / "cliquet.json"
    assert verdict.consigner_si_accepte(v, registre) is True
    assert json.loads(registre.read_text(encoding="utf-8"))["echantillons"]["solidite.interieur_visible"] == [0.0]


def test_une_coque_est_refusee_et_le_manque_dit_la_mesure_et_le_seuil(tmp_path):
    coque = _solide(forme="coque", interieur_visible={"part": 0.38})
    v = verdict.juger(None, ["volume_ferme"], rapports=_rapports(solidite=coque), etat_seuils=VIDE)
    assert v["verdict"] == "refuse"
    manques = {m["cle"]: m for m in v["manques"]}
    assert set(manques) == {"solidite.est_un_volume", "solidite.interieur_visible"}
    assert manques["solidite.interieur_visible"]["mesure"] == 0.38 and manques["solidite.interieur_visible"]["seuil"] == 0.01
    assert "volume_ferme" in verdict.resume(v) and "0.38" in verdict.resume(v)
    registre = tmp_path / "cliquet.json"
    assert verdict.consigner_si_accepte(v, registre) is False and not registre.exists()


def test_une_mesure_impossible_est_un_echec_jamais_un_succes():
    panne = {"mesurable": False, "motif": "panne de l'instrument solidite : ValueError: fichier tronqué", "panne": True}
    v = verdict.juger(None, ["fichier_valide", "sans_fragment"],
                      rapports=_rapports(solidite=panne, fichier=_fichier_sain()), etat_seuils=VIDE)
    assert v["verdict"] == "refuse"
    assert {m["cle"] for m in v["manques"]} == {"fichier.lisible", "solidite.fragments_flottants"}
    assert all(m["statut"] == "non_mesure" and "tronqué" in m["motif"] for m in v["manques"])
    # un instrument absent du rapport ne vaut pas mieux
    v = verdict.juger(None, ["sans_fragment"], rapports=_rapports(), etat_seuils=VIDE)
    assert v["verdict"] == "refuse" and v["manques"][0]["statut"] == "non_mesure"
    # une section qui se dit non mesurable ne rend pas sa valeur
    v = verdict.juger(None, ["texture_360"], etat_seuils=VIDE, rapports=_rapports(texture={
        "mesurable": True, "etirement": {"mesurable": False, "anisotropie_p95": 1.0, "part_aire_uv_degenerees": 0.0},
        "nettete": {"rapport_dos_sur_face": 1.0, "rapport_cotes_sur_face": 1.0},
        "densite_texels": {"rapport_dos_sur_face": 1.0}}))
    assert {m["cle"] for m in v["manques"]} == {"texture.etirement_p95", "texture.uv_degenerees"}


def test_un_fichier_hors_norme_ou_charge_d_images_mortes_est_refuse():
    # La norme : un seul manquement suffit ; le poids mort : une copie ou une image que rien n'utilise.
    cas = {"fichier.erreurs_de_norme": _fichier_sain(validite={"mesurable": True, "nombre_erreurs": 3}),
           "fichier.images_en_double": _fichier_sain(poids_mort={"inutilises": {"images": 0},
                                                                 "images_en_double": {"copies_en_trop": 2}}),
           "fichier.images_inutilisees": _fichier_sain(poids_mort={"inutilises": {"images": 5},
                                                                   "images_en_double": {"copies_en_trop": 0}})}
    for cle, rapport in cas.items():
        v = verdict.juger(None, ["fichier_valide"], rapports=_rapports(solidite=_solide(), fichier=rapport),
                          etat_seuils=VIDE)
        assert v["verdict"] == "refuse" and [m["cle"] for m in v["manques"]] == [cle]
    # l'instrument absent : la validité n'est pas mesurée, donc pas tenue
    v = verdict.juger(None, ["fichier_valide"], rapports=_rapports(solidite=_solide()), etat_seuils=VIDE)
    assert v["verdict"] == "refuse" and all(m["statut"] == "non_mesure" for m in v["manques"])


def test_une_exigence_sans_controle_rend_le_verdict_incomplet():
    v = verdict.juger(None, ["sans_fragment", "exigence_pas_encore_ecrite"], rapports=_rapports(solidite=_solide()),
                      etat_seuils=VIDE)
    assert v["verdict"] == "incomplet" and v["non_jugees"] == ["exigence_pas_encore_ecrite"]
    assert v["exigences"]["exigence_pas_encore_ecrite"]["statut"] == "non_jugee"
    assert "non jugée" in verdict.resume(v)


def test_ce_que_la_demande_n_a_pas_fourni_est_nomme():
    v = verdict.juger(None, ["fidelite_reference", "echelle_reelle"], etat_seuils=VIDE, rapports=_rapports(
        solidite=_solide(), fidelite={"mesurable": False, "motif": "l'instrument fidelite a besoin de : reference"}))
    assert v["verdict"] == "refuse"
    assert v["exigences"]["fidelite_reference"]["motif"] == "non fourni par la demande : reference"
    assert v["exigences"]["echelle_reelle"]["motif"] == "non fourni par la demande : cote_m"
    v = verdict.juger(None, ["echelle_reelle"], contexte={"plus_grande_dimension_m": 1.0},
                      rapports=_rapports(solidite=_solide()), etat_seuils=VIDE)
    assert v["verdict"] == "accepte"
    v = verdict.juger(None, ["echelle_reelle"], contexte={"plus_grande_dimension_m": 1.8},
                      rapports=_rapports(solidite=_solide()), etat_seuils=VIDE)
    assert v["verdict"] == "refuse" and v["manques"][0]["mesure"] == pytest.approx(1 - 1 / 1.8)


def _rig(**plus):
    groupes = {g: {"couverture": 1.0} for g in ("hanches", "colonne", "cou", "tete", "clavicules", "bras", "avant_bras",
                                                "mains", "cuisses", "tibias", "pieds", "machoire", "yeux")}
    zero = {"valeur": 0.0}
    base = {"mesurable": True,
            "structure": {"part_sommets_ponderes": 1.0, "ecart_somme_poids_max": 0.0,
                          "liaison": {"fissure_au_repos_relative": 0.0}},
            "continuite": {"saut_entre_sommets_confondus_max": 0.0},
            "pose_des_noeuds": {"etirement_des_aretes": {"p99": 0.0}, "part_triangles_retournes": 0.0},
            "epreuve_de_pose": {"agregat": {"etirement_p99": {"valeur": 1.0}, "etirement_p99_median": 0.3,
                                            "part_triangles_retournes": zero, "part_triangles_effondres": zero,
                                            "fissure_relative": zero, "part_aire_parasite": zero,
                                            "deplacement_parasite_max": zero}},
            "captation_au_repos": {"geodesique": {"part_aire_dominee_par_un_os_non_contigu_au_plus_proche": 0.0}},
            "squelette": {"humanoide": {"groupes": groupes, "doigts_par_main": {"gauche": 15, "droite": 15}},
                          "cibles_de_morphing": {"nombre": 0}}}
    base.update(plus)
    return base


def test_un_controle_ne_s_applique_que_si_la_demande_porte_son_attente():
    sans_doigts = _rig()
    sans_doigts["squelette"]["humanoide"]["doigts_par_main"] = {"gauche": 0, "droite": 0}
    sans_doigts["squelette"]["humanoide"]["groupes"]["machoire"] = {"couverture": 0.0}
    v = verdict.juger(None, ["rig_complet"], rapports=_rapports(rig=sans_doigts), etat_seuils=VIDE)
    statuts = {c["cle"]: c["statut"] for c in v["exigences"]["rig_complet"]["controles"]}
    assert v["verdict"] == "accepte"
    assert statuts["rig.doigts"] == statuts["rig.visage"] == statuts["rig.squelette_humanoide"] == "sans_objet"
    attendu = {"squelette_attendu": "humanoide", "doigts_attendus": True, "visage_attendu": True}
    v = verdict.juger(None, ["rig_complet"], contexte=attendu, rapports=_rapports(rig=sans_doigts), etat_seuils=VIDE)
    assert v["verdict"] == "refuse" and {m["cle"] for m in v["manques"]} == {"rig.doigts", "rig.visage"}
    v = verdict.juger(None, ["rig_complet"], contexte=attendu, rapports=_rapports(rig=_rig()), etat_seuils=VIDE)
    assert v["verdict"] == "accepte"


def test_un_rig_qui_dechire_est_refuse_sur_chaque_grandeur_fautive():
    dechire = _rig()
    dechire["epreuve_de_pose"]["agregat"]["etirement_p99"] = {"valeur": 82.7}
    dechire["epreuve_de_pose"]["agregat"]["part_aire_parasite"] = {"valeur": 0.2}
    dechire["structure"]["part_sommets_ponderes"] = 0.97
    v = verdict.juger(None, ["rig_complet"], rapports=_rapports(rig=dechire), etat_seuils=VIDE)
    assert {m["cle"] for m in v["manques"]} == {"rig.sommets_ponderes", "rig.epreuve_etirement", "rig.epreuve_parasite"}


def test_le_cliquet_resserre_le_verdict_et_un_etat_trafique_ne_le_relache_pas():
    presque = _rapports(solidite=_solide(interieur_visible={"part": 0.008}))
    assert verdict.juger(None, ["volume_ferme"], rapports=presque, etat_seuils=VIDE)["verdict"] == "accepte"
    serre = {**VIDE, "ratchet_level": 1, "seuils": {"solidite.interieur_visible": 0.004}}
    v = verdict.juger(None, ["volume_ferme"], rapports=presque, etat_seuils=serre)
    assert v["verdict"] == "refuse" and v["manques"][0]["seuil"] == 0.004 and v["ratchet_level"] == 1
    trafique = {**VIDE, "seuils": {"solidite.interieur_visible": 0.9, "solidite.fragments_flottants": 50}}
    coque = _rapports(solidite=_solide(interieur_visible={"part": 0.38}, morceaux={"flottants": 10}))
    v = verdict.juger(None, ["volume_ferme", "sans_fragment"], rapports=coque, etat_seuils=trafique)
    assert {m["cle"] for m in v["manques"]} == {"solidite.interieur_visible", "solidite.fragments_flottants"}


def test_chaque_controle_a_une_origine_et_une_cle_unique():
    cles = [c.cle for liste in exigences.EXIGENCES.values() for c in liste]
    assert len(cles) == len(set(cles)) and cles
    for liste in exigences.EXIGENCES.values():
        for c in liste:
            assert c.sens in ("max", "min") and len(c.origine) > 20 and len(c.libelle) > 10
            assert c.instrument in mesures.INSTRUMENTS
            assert seuils.BASE[c.cle][:2] == (c.sens, float(c.base))
            assert (c.cle in seuils.FIXES) == (not c.resserrable)


def test_les_instruments_lances_sont_ceux_que_les_exigences_demandent():
    assert verdict.instruments_utiles(["volume_ferme", "sans_fragment"]) == ["solidite"]
    assert verdict.instruments_utiles(["rig_complet", "texture_360", "fidelite_reference"]) == ["texture", "rig", "fidelite"]
    assert verdict.instruments_utiles(["exigence_pas_encore_ecrite"]) == []


def _ecrire_glb(sommets, faces, chemin):
    import trimesh

    trimesh.Trimesh(np.asarray(sommets, dtype=np.float64), np.asarray(faces), process=False).export(str(chemin))
    return chemin


def test_sur_de_vrais_fichiers_un_cube_est_accepte_une_feuille_est_refusee(tmp_path):
    import trimesh

    cube = trimesh.creation.box(extents=(1.0, 1.0, 1.0)).subdivide().subdivide()
    v = verdict.juger(_ecrire_glb(cube.vertices, cube.faces, tmp_path / "cube.glb"),
                      ["fichier_valide", "volume_ferme", "sans_fragment", "echelle_reelle"],
                      contexte={"plus_grande_dimension_m": 1.0}, etat_seuils=VIDE)
    assert v["verdict"] == "accepte", verdict.resume(v)
    x, y = np.meshgrid(np.linspace(-1, 1, 40), np.linspace(-1, 1, 40), indexing="ij")
    sommets = np.stack([x, y, 0.2 * np.sin(3 * x) * np.cos(2 * y)], axis=-1).reshape(-1, 3)
    faces = [(i * 40 + j, i * 40 + j + 1, (i + 1) * 40 + j + 1) for i in range(39) for j in range(39)]
    faces += [(i * 40 + j, (i + 1) * 40 + j + 1, (i + 1) * 40 + j) for i in range(39) for j in range(39)]
    v = verdict.juger(_ecrire_glb(sommets, faces, tmp_path / "feuille.glb"), ["fichier_valide", "volume_ferme"],
                      etat_seuils=VIDE)
    assert v["verdict"] == "refuse" and v["exigences"]["fichier_valide"]["statut"] == "tenue"
    assert "solidite.est_un_volume" in {m["cle"] for m in v["manques"]}
    v = verdict.juger(tmp_path / "absent.glb", ["fichier_valide"], etat_seuils=VIDE)
    assert v["verdict"] == "refuse" and "absent" in v["manques"][0]["motif"]


REFERENCES = RACINE / "Inputs" / "banc_3d" / "references_ouvertes"


@pytest.mark.parametrize("nom", ["Fox", "CesiumMan", "RiggedFigure"])
def test_les_rigs_professionnels_de_reference_sont_acceptes(nom):
    fichier = REFERENCES / nom / (nom + ".glb")
    if not fichier.is_file():
        pytest.skip("référence ouverte non téléchargée : %s" % fichier)
    v = verdict.juger(fichier, ["fichier_valide", "volume_ferme", "sans_fragment", "rig_complet"], etat_seuils=VIDE)
    assert v["verdict"] == "accepte", verdict.resume(v)


def test_un_instrument_muet_est_dit_une_fois_dans_le_resume():
    v = verdict.juger(None, ["rig_complet"], etat_seuils=VIDE, rapports=_rapports(
        rig={"mesurable": False, "motif": "aucune peau (skin) dans le fichier : rien n'est rigué"}))
    texte = verdict.resume(v)
    assert v["verdict"] == "refuse" and len(v["manques"]) >= 10
    assert texte.count("aucune peau") == 1 and "contrôles non mesurés" in texte


def test_une_livraison_animee_se_juge_sur_ses_deux_fichiers(tmp_path, monkeypatch):
    vus = []

    def faux_juger(livrable, exigences, **k):
        vus.append((livrable, list(exigences)))
        refuse = livrable == "anime.glb" and "volume_ferme" in exigences
        return {"verdict": "refuse" if refuse else "accepte", "non_jugees": [], "exigences": {e: {} for e in exigences},
                "manques": [{"exigence": "volume_ferme", "cle": "solidite.interieur_visible", "libelle": "intérieur",
                             "statut": "manque", "mesure": 0.15, "seuil": 0.01, "sens": "max"}] if refuse else []}

    monkeypatch.setattr(verdict, "juger", faux_juger)
    exig = ["fichier_valide", "volume_ferme", "fidelite_reference", "rig_complet", "mouvement_juste"]
    v = verdict.juger_une_livraison("statique.glb", "anime.glb", exig)
    assert vus == [("statique.glb", ["fichier_valide", "volume_ferme", "fidelite_reference"]),
                   ("anime.glb", ["fichier_valide", "volume_ferme", "rig_complet", "mouvement_juste"])]
    # le rig a rouvert la surface : le modèle statique passe, la livraison est refusée
    assert v["verdict"] == "refuse" and v["manques"][0]["fichier"] == "anime" and "0.15" in v["resume"]
    vus.clear()
    v = verdict.juger_une_livraison("statique.glb", None, exig)
    assert vus == [("statique.glb", exig)] and v["verdict"] == "accepte"


def test_l_echelle_se_lit_sur_l_axe_de_la_cote_ou_dans_une_plage_plausible():
    solide = _rapports(solidite=_solide(etendue=[0.4, 1.0, 0.3]))          # largeur, hauteur, profondeur

    def ecart(contexte):
        v = verdict.juger(None, ["echelle_reelle"], contexte=contexte, rapports=solide, etat_seuils=VIDE)
        return v["verdict"], v["exigences"]["echelle_reelle"]["controles"][0]["mesure"]

    assert ecart({"cote_m": {"hauteur": 1.0}}) == ("accepte", 0.0)
    assert ecart({"cote_m": {"largeur": 0.4}})[0] == "accepte"
    assert ecart({"cote_m": {"largeur": 1.0}})[0] == "refuse"               # la cote porte sur son axe, pas sur le plus grand
    assert ecart({"taille_plausible_m": [0.8, 1.2]}) == ("accepte", 0.0)
    etat, mesure = ecart({"taille_plausible_m": [2.0, 3.0]})
    assert etat == "refuse" and mesure == pytest.approx(1.0)                # deux fois trop petit
    etat, mesure = ecart({"taille_plausible_m": [0.1, 0.5]})
    assert etat == "refuse" and mesure == pytest.approx(1.0)                # deux fois trop grand


def _fidelite(recouvrement=0.95, non_couverte=0.02, hors=0.02, couleur=5.0, structure=0.5):
    return {"mesurable": True,
            "silhouette": {"recouvrement": recouvrement, "part_reference_non_couverte": non_couverte,
                           "part_modele_hors_reference": hors},
            "couleur": {"grossiere_apres_correction": {"mediane": couleur}},
            "structure": {"correlation_gradients": structure}}


def test_un_controle_dont_l_instrument_a_un_biais_connu_informe_sans_refuser():
    ctx = {"reference": "ref.png"}
    v = verdict.juger(None, ["fidelite_reference"], contexte=ctx, etat_seuils=VIDE,
                      rapports=_rapports(fidelite=_fidelite(recouvrement=0.81, hors=0.11)))
    assert v["verdict"] == "accepte" and v["manques"] == []
    assert {a["cle"] for a in v["avis"]} == {"fidelite.recouvrement", "fidelite.modele_hors_reference"}
    assert all("perspective" in a["motif"] for a in v["avis"])
    statuts = {c["cle"]: c["statut"] for c in v["exigences"]["fidelite_reference"]["controles"]}
    assert statuts["fidelite.recouvrement"] == "avis" and statuts["fidelite.couleur"] == "tenu"
    assert "ne refuse pas" in verdict.resume(v) and "0.81" in verdict.resume(v)
    # une mesure donnée pour avis ne nourrit pas le cliquet, et son seuil ne bouge pas
    assert "fidelite.recouvrement" not in v["mesures_retenues"]
    assert "fidelite.recouvrement" in seuils.FIXES and seuils.valeur("fidelite.recouvrement", VIDE) == 0.90
    # la couleur et les contours internes, eux, décident toujours
    v = verdict.juger(None, ["fidelite_reference"], contexte=ctx, etat_seuils=VIDE,
                      rapports=_rapports(fidelite=_fidelite(recouvrement=0.81, couleur=24.8, structure=0.04)))
    assert v["verdict"] == "refuse" and {m["cle"] for m in v["manques"]} == {"fidelite.couleur", "fidelite.structure"}
    assert {a["cle"] for a in v["avis"]} == {"fidelite.recouvrement"}


# ------------------------------------------------------------------------------------------ usages (21/11/2026)

def _clip(**plus):
    """Un clip tel que le rend `juge_3d.mouvement`, sain par défaut (valeurs du Fox « Walk » de l'étalonnage)."""
    clip = {"mesurable": True, "fige": False,
            "description": {"nom": "Walk", "pilotage": {"pilote_une_surface": True}},
            "continuite": {"mesurable": True, "saut": {"saut_sur_median": 1.61}},
            "deformation": {"mesurable": True, "etirement_p99": {"valeur": 1.55},
                            "part_triangles_retournes": {"valeur": 0.0096},
                            "fissure_coutures": {"mesurable": True, "valeur": 0.0}},
            "sol": {"mesurable": True, "penetration": {"max": 0.0107}, "vol": {"part_du_temps_sans_contact": 0.095}}}
    for chemin, valeur in plus.items():
        noeud = clip
        cles = chemin.split("__")
        for cle in cles[:-1]:
            noeud = noeud[cle]
        noeud[cles[-1]] = valeur
    return clip


def _mouvement(*clips):
    return {"mesurable": True, "animations": list(clips)}


def test_un_mouvement_sain_est_tenu_et_le_pire_clip_decide():
    v = verdict.juger(None, ["mouvement_juste"], rapports=_rapports(mouvement=_mouvement(_clip(), _clip())),
                      etat_seuils=VIDE)
    assert v["verdict"] == "accepte", verdict.resume(v)
    # un seul clip défectueux parmi deux suffit : la téléportation du second est lue
    v = verdict.juger(None, ["mouvement_juste"], etat_seuils=VIDE, rapports=_rapports(mouvement=_mouvement(
        _clip(), _clip(continuite__saut__saut_sur_median=13.5))))
    assert v["verdict"] == "refuse" and [m["cle"] for m in v["manques"]] == ["mouvement.saut"]
    assert v["manques"][0]["mesure"] == 13.5 and v["manques"][0]["seuil"] == 3.0


@pytest.mark.parametrize("defaut,cle", [
    ({"fige": True}, "mouvement.fige"),
    ({"description__pilotage__pilote_une_surface": False}, "mouvement.pilote_une_surface"),
    ({"deformation__part_triangles_retournes__valeur": 0.157}, "mouvement.retournes"),
    ({"deformation__etirement_p99__valeur": 3.51}, "mouvement.etirement"),
    ({"deformation__fissure_coutures__valeur": 0.0006}, "mouvement.fissure"),
    ({"sol__penetration__max": 0.10}, "mouvement.penetration"),
])
def test_chaque_defaut_de_mouvement_mesure_sur_les_livraisons_fait_refuser(defaut, cle):
    v = verdict.juger(None, ["mouvement_juste"], rapports=_rapports(mouvement=_mouvement(_clip(**defaut))),
                      etat_seuils=VIDE)
    assert v["verdict"] == "refuse" and cle in [m["cle"] for m in v["manques"]]


def test_un_sujet_qui_flotte_est_signale_sans_etre_refuse_et_un_clip_non_mesure_n_est_pas_tenu():
    v = verdict.juger(None, ["mouvement_juste"], etat_seuils=VIDE, rapports=_rapports(mouvement=_mouvement(
        _clip(sol__vol__part_du_temps_sans_contact=0.997))))
    assert v["verdict"] == "accepte" and [a["cle"] for a in v["avis"]] == ["mouvement.sans_contact"]
    v = verdict.juger(None, ["mouvement_juste"], etat_seuils=VIDE, rapports=_rapports(mouvement=_mouvement(
        _clip(), {"mesurable": False, "motif": "géométrie compressée non lue"})))
    assert v["verdict"] == "refuse" and all(m["statut"] == "non_mesure" for m in v["manques"])
    v = verdict.juger(None, ["mouvement_juste"], etat_seuils=VIDE, rapports=_rapports(mouvement={
        "mesurable": False, "motif": "aucune animation dans le fichier"}))
    assert v["verdict"] == "refuse"


def _impression(**plus):
    base = {"mesurable": True, "etancheite": {"solide_ferme_oriente": True},
            "auto_intersections": {"mesurable": True, "longueur_de_coupe_relative": 0.0},
            "epaisseur_de_paroi": {"mesurable": True, "centile_1": 0.0234},
            "cavites": {"mesurable": True, "nombre": 0},
            "equilibre": {"mesurable": True, "centre_de_masse": {"mesurable": True, "dans_l_appui": True}}}
    base.update(plus)
    return base


def test_un_solide_est_imprimable_et_une_coque_double_ne_l_est_pas():
    v = verdict.juger(None, ["imprimable"], rapports=_rapports(impression=_impression()), etat_seuils=VIDE)
    assert v["verdict"] == "accepte", verdict.resume(v)
    # la sculpture « à imprimer » du banc : surface ouverte, paroi de 0,07 % de la taille, coupes
    coque = _impression(etancheite={"solide_ferme_oriente": False},
                        auto_intersections={"mesurable": True, "longueur_de_coupe_relative": 0.0049},
                        epaisseur_de_paroi={"mesurable": True, "centile_1": 0.00066},
                        cavites={"mesurable": False, "motif": "surface ouverte"},
                        equilibre={"mesurable": True, "centre_de_masse": {"mesurable": False, "motif": "surface ouverte"}})
    v = verdict.juger(None, ["imprimable"], rapports=_rapports(impression=coque), etat_seuils=VIDE)
    assert v["verdict"] == "refuse"
    assert {m["cle"] for m in v["manques"]} == {"impression.solide", "impression.auto_intersections"}
    # paroi, cavités et équilibre informent : ils dépendent du procédé, de l'échelle ou de la pose sur le plateau
    assert {a["cle"] for a in v["avis"]} == {"impression.paroi_fine", "impression.cavites", "impression.equilibre"}


def _fichier_de_jeu(**plus):
    base = _fichier_sain(conteneur={"decodeur_geometrie_exige": False}, contenu={"triangles_dessines": 4672},
                         memoire={"nombre_textures_non_puissance_de_deux": 0},
                         repere={"mesurable": True, "ecart_au_sol_sur_hauteur": 0.0,
                                 "decalage_origine_sur_emprise": 0.0212},
                         noms={"nodes": {"part_nommes": 1.0}, "meshes": {"part_nommes": 1.0},
                               "materials": {"part_nommes": 1.0, "noms_en_double": 0},
                               "animations": {"part_nommes": None}})
    base.update(plus)
    return base


def test_les_budgets_du_jeu_et_du_film_se_lisent_dans_le_fichier():
    v = verdict.juger(None, ["pret_jeu", "pret_film"], rapports=_rapports(fichier=_fichier_de_jeu()), etat_seuils=VIDE)
    assert v["verdict"] == "accepte", verdict.resume(v)
    # une livraison du banc : 612 865 triangles, centrée sur l'origine (enfoncée à mi-hauteur), matériau sans nom
    livraison = _fichier_de_jeu(contenu={"triangles_dessines": 612865},
                                repere={"mesurable": True, "ecart_au_sol_sur_hauteur": -0.503,
                                        "decalage_origine_sur_emprise": 0.0141},
                                noms={"nodes": {"part_nommes": 1.0}, "meshes": {"part_nommes": 1.0},
                                      "materials": {"part_nommes": 0.0, "noms_en_double": 0},
                                      "animations": {"part_nommes": None}})
    v = verdict.juger(None, ["pret_jeu", "pret_film"], rapports=_rapports(fichier=livraison), etat_seuils=VIDE)
    assert {m["cle"] for m in v["manques"]} == {"jeu.triangles", "jeu.pose_au_sol", "film.objets_nommes"}
    sol = next(m for m in v["manques"] if m["cle"] == "jeu.pose_au_sol")
    assert sol["mesure"] == 0.503                                   # l'écart se lit sans signe
    # une compression qui exige un décodeur, une texture de 1000 pixels de côté
    v = verdict.juger(None, ["pret_jeu"], etat_seuils=VIDE, rapports=_rapports(fichier=_fichier_de_jeu(
        conteneur={"decodeur_geometrie_exige": True}, memoire={"nombre_textures_non_puissance_de_deux": 1})))
    assert {m["cle"] for m in v["manques"]} == {"jeu.sans_decodeur", "jeu.textures_puissance_de_deux"}


def test_l_impression_se_juge_sur_le_modele_statique_pas_sur_le_fichier_anime(monkeypatch):
    vus = []

    def faux(livrable, exigences, **k):
        vus.append((Path(str(livrable)).name, list(exigences)))
        return {"verdict": "accepte", "manques": [], "avis": [], "non_jugees": [], "exigences": {}}

    monkeypatch.setattr(verdict, "juger", faux)
    verdict.juger_une_livraison("statique.glb", "anime.glb", ["fichier_valide", "imprimable", "pret_jeu", "mouvement_juste"])
    assert vus == [("statique.glb", ["fichier_valide", "imprimable", "pret_jeu"]),
                   ("anime.glb", ["fichier_valide", "pret_jeu", "mouvement_juste"])]


def test_la_fidelite_a_une_verite_terrain_decide_sur_la_seule_definition_et_informe_du_reste():
    def verite(f5, f2, angle):
        return {"mesurable": True, "alignement": {"angle_deg": angle},
                "f_score": {"0.005": {"f": 0.6}, "0.01": {"f": 0.7}, "0.02": {"f": f2}, "0.05": {"f": f5}}}

    # la livraison mesurée le 21/11/2026 : tenue, sans réserve
    v = verdict.juger(None, ["fidelite_geometrique"], rapports=_rapports(verite=verite(0.895, 0.764, 0.09)),
                      etat_seuils=VIDE)
    assert v["verdict"] == "accepte" and v["avis"] == []
    # un autre objet : moins de la moitié de la surface coïncide à 5 % près
    v = verdict.juger(None, ["fidelite_geometrique"], rapports=_rapports(verite=verite(0.31, 0.2, 2.0)),
                      etat_seuils=VIDE)
    assert v["verdict"] == "refuse" and [m["cle"] for m in v["manques"]] == ["verite.meme_objet"]
    # le même objet, moins précis et livré tourné : accepté, les deux mesures sans étalonnage sont dites
    v = verdict.juger(None, ["fidelite_geometrique"], rapports=_rapports(verite=verite(0.8, 0.5, 30.0)),
                      etat_seuils=VIDE)
    assert v["verdict"] == "accepte" and {a["cle"] for a in v["avis"]} == {"verite.f_score_2", "verite.orientation"}
    # sans vérité mesurée, rien n'est tenu
    v = verdict.juger(None, ["fidelite_geometrique"], rapports=_rapports(), etat_seuils=VIDE)
    assert v["verdict"] == "refuse"
