"""Les contrôles du juge général : ce que chaque exigence fait vérifier, et d'où vient chaque seuil.

Chaque seuil a une ORIGINE écrite ici, de deux sortes seulement :

- une **définition** : la grandeur a une valeur exacte quand il n'y a pas de défaut (aucun fragment, tous les
  sommets pondérés, aucune fissure). Ces seuils sont hors du cliquet : il n'y a rien à resserrer ;
- un **étalonnage** : la grandeur a été mesurée sur des fichiers dont on connaît la qualité, et le seuil est
  posé entre les bons et les défectueux. L'étalonnage du 21/11/2026 (`audit/3d_2026-11-21/
  I_etalonnage_instruments.json`, rejouable par `python -m juge_3d.etalonnage`) porte sur 27 fichiers : douze
  références professionnelles ouvertes (Khronos glTF Sample Assets), les livraisons du banc du 21/11/2026 et
  les coques à défaut connu. Ces seuils de départ sont volontairement posés au niveau du PIRE fichier
  professionnel mesuré : le cliquet les resserre ensuite sur les livraisons acceptées, jamais l'inverse.

Un rapport de contenu (netteté du dos rapportée à la face, diversité des matières) dépend du sujet : un dos uni
est légitimement moins détaillé qu'une face ouvragée. Ces seuils-là sont des garde-fous fixes, hors du cliquet.

Aucun contrôle ne lit autre chose qu'une mesure et, pour quelques-uns, une attente portée par le contexte de la
demande (squelette humanoïde attendu, cote réelle demandée).
"""
from __future__ import annotations

from typing import Any

from juge_3d import mesures
from juge_3d.exigences import Contexte, Controle, Rapports, exiger

ETALON = "étalonnage du 21/11/2026"


def _attend(cle: str, valeur: Any = True):
    """Le contrôle ne s'applique que si le contexte de la demande porte cette attente."""
    return lambda rapports, contexte: contexte.get(cle) == valeur


# ------------------------------------------------------------------------------------------------ fichier

exiger(
    "fichier_valide",
    Controle("fichier.lisible", "le fichier se lit et contient des triangles", "solidite.mesurable", "min", 1.0,
             "définition : un fichier illisible ou vide n'est pas un livrable", "solidite", resserrable=False),
    Controle("fichier.erreurs_de_norme", "nombre de manquements à la norme glTF 2.0 relevés dans le fichier",
             "fichier.validite.nombre_erreurs", "max", 0.0,
             "définition : la spécification glTF 2.0, contrôlée famille par famille par `juge_3d.fichier` ; mesuré "
             "le 21/11/2026 : 0 sur huit références Khronos et sur les livraisons du banc", "fichier",
             resserrable=False),
    Controle("fichier.images_en_double", "copies exactes d'une image portées en trop par le fichier",
             "fichier.poids_mort.images_en_double.copies_en_trop", "max", 0.0,
             "définition : deux images de mêmes octets n'en font qu'une ; `fichier_allege` les retire sans rien "
             "changer à l'affichage (mesuré le 21/11/2026 : jusqu'à 10 copies, 129 Mo, dans une livraison)",
             "fichier", resserrable=False),
    Controle("fichier.images_inutilisees", "images du fichier qu'aucune texture n'utilise",
             "fichier.poids_mort.inutilises.images", "max", 0.0,
             "définition : une image qu'aucune texture ne désigne ne s'affiche jamais ; `fichier_allege` la retire "
             "(mesuré le 21/11/2026 : 11 images sur 14, 61 à 66 % du poids de deux livraisons)", "fichier",
             resserrable=False),
)

# ------------------------------------------------------------------------------------------------ solidité


def _est_un_volume(rapports: Rapports, contexte: Contexte) -> float | None:
    forme = mesures.lire(rapports, "solidite.forme")
    return None if forme is None else (1.0 if forme == "volume" else 0.0)


exiger(
    "volume_ferme",
    Controle("solidite.est_un_volume", "la forme mesurée est un volume (ni plaque ni coque emboutie)", _est_un_volume,
             "min", 1.0, "définition géométrique de `solidite` : épaisseur traversante d'un volume, relief du dos "
             "qui ne recopie pas celui de la face", "solidite", resserrable=False),
    Controle("solidite.interieur_visible", "part des rayons qui voient l'intérieur d'une paroi",
             "solidite.interieur_visible.part", "max", 0.01,
             ETALON + " : 0 à 0,003 sur les volumes professionnels, jusqu'à 0,009 sur les livraisons saines, "
             "0,036 à 0,52 sur les surfaces ouvertes", "solidite"),
)

exiger(
    "sans_fragment",
    Controle("solidite.fragments_flottants", "nombre de fragments séparés du sujet par du vide",
             "solidite.morceaux.flottants", "max", 0.0,
             "définition : un sujet d'un seul tenant n'a aucune pièce flottante (les inclusions enfermées dans "
             "le corps sont comptées à part)", "solidite", resserrable=False),
)


AXES_DE_COTE = {"largeur": 0, "hauteur": 1, "profondeur": 2}     # convention glTF : X largeur, Y vertical, Z profondeur


def _ecart_d_echelle(rapports: Rapports, contexte: Contexte) -> float | None:
    """Écart relatif entre la dimension du fichier (glTF : le mètre) et ce que la demande en attend.

    Trois façons de dire l'attente, de la plus précise à la plus lâche : `cote_m` (la cote que la demande donne,
    sur son axe : {"hauteur": 0.15}), `plus_grande_dimension_m` (une cote exacte sans axe), `taille_plausible_m`
    (une plage [min, max] pour la plus grande dimension : l'écart est nul dans la plage).
    """
    etendue = mesures.lire(rapports, "solidite.etendue")
    if not etendue or len(etendue) != 3:
        return None
    etendue = [float(v) for v in etendue]
    cote = contexte.get("cote_m")
    if isinstance(cote, dict) and cote:
        axe, attendue = next(iter(cote.items()))
        mesuree = etendue[AXES_DE_COTE[axe]] if axe in AXES_DE_COTE else max(etendue)
        return abs(mesuree / float(attendue) - 1.0) if attendue and float(attendue) > 0 else None
    attendue = contexte.get("plus_grande_dimension_m")
    if isinstance(attendue, (int, float)) and attendue > 0:
        return abs(max(etendue) / float(attendue) - 1.0)
    plage = contexte.get("taille_plausible_m")
    if isinstance(plage, (list, tuple)) and len(plage) == 2 and 0 < plage[0] <= plage[1]:
        plus_grande = max(etendue)
        if plus_grande < plage[0]:
            return plage[0] / plus_grande - 1.0 if plus_grande > 0 else None
        return max(0.0, plus_grande / plage[1] - 1.0)
    return None


exiger(
    "echelle_reelle",
    Controle("echelle.ecart_relatif", "écart entre la dimension du fichier (en mètres) et la cote attendue",
             _ecart_d_echelle, "max", 0.02,
             "définition : tolérance générale d'une cote non tolérancée, classe grossière (ISO 2768-c, de l'ordre "
             "de 2 % entre 30 et 120 mm)", "solidite", resserrable=False),
    besoins=("cote_m",),
)

# ------------------------------------------------------------------------------------------------ texture

exiger(
    "texture_360",
    Controle("texture.etirement_p95", "étirement de la texture (rapport des deux échelles du dépliage), 95e centile",
             "texture.etirement.anisotropie_p95", "max", 4.0,
             "définition : au-delà de 4, un texel couvre quatre fois plus de surface dans un sens que dans "
             "l'autre ; " + ETALON + " : 1,2 à 2,5 sur les fichiers professionnels, 1,1 à 2,7 sur les livraisons",
             "texture"),
    Controle("texture.uv_degenerees", "part de la surface dont le dépliage est écrasé (aire nulle dans la texture)",
             "texture.etirement.part_aire_uv_degenerees", "max", 0.001,
             ETALON + " : au plus 0,00006 sur les objets professionnels et 0,0004 sur les modèles statiques "
             "livrés ; 0,0016 à 0,016 sur les fichiers animés abîmés par le rig", "texture"),
    Controle("texture.nettete_dos_sur_face", "netteté de la texture du dos rapportée à celle de la face",
             "texture.nettete.rapport_dos_sur_face", "min", 0.33,
             ETALON + " : 0,39 au plus bas sur un objet professionnel réel (face ouvragée, dos uni) ; dépend du "
             "contenu du sujet", "texture", resserrable=False),
    Controle("texture.nettete_cotes_sur_face", "netteté de la texture des côtés rapportée à celle de la face",
             "texture.nettete.rapport_cotes_sur_face", "min", 0.33,
             ETALON + " : 0,42 au plus bas sur les fichiers professionnels ; dépend du contenu du sujet",
             "texture", resserrable=False),
    Controle("texture.densite_dos_sur_face", "densité de texels du dos rapportée à celle de la face",
             "texture.densite_texels.rapport_dos_sur_face", "min", 0.7,
             ETALON + " : 0,76 au plus bas sur les fichiers professionnels, 0,99 à 1,0 sur les livraisons",
             "texture", resserrable=False),
)


def _diversite_de_matiere(rapports: Rapports, contexte: Contexte) -> float | None:
    rugosite = mesures.lire(rapports, "texture.variation_matiere.rugosite_ecart_type")
    metal = mesures.lire(rapports, "texture.variation_matiere.metal_ecart_type")
    valeurs = [float(v) for v in (rugosite, metal) if isinstance(v, (int, float))]
    return max(valeurs) if valeurs else None


exiger(
    "matieres_par_zone",
    Controle("matiere.diversite", "écart-type de la rugosité ou de la métallicité sur la surface", _diversite_de_matiere,
             "min", 0.05,
             "définition : deux zones d'aires égales dont la rugosité ou la métallicité diffère de 0,1 donnent "
             "0,05 ; " + ETALON + " : 0,002 à 0,003 sur les livraisons à réglage unique, 0,18 à 0,46 sur les objets "
             "professionnels à plusieurs matières", "texture", resserrable=False),
)

exiger(
    "transparence_reelle",
    Controle("transparence.part_transmissive", "part de la surface portée par une matière qui transmet la lumière",
             "texture.materiaux.part_aire_transmissive", "min", 0.01,
             "définition : une zone transparente existe (transmission glTF, pas un simple mélange alpha)",
             "texture", resserrable=False),
    Controle("transparence.part_opaque", "part de la surface restée opaque (ce qu'on voit à travers)",
             "texture.materiaux.part_aire_opaque", "min", 0.01,
             "définition : la transmission ne se masque pas par zone dans un matériau glTF ; un contenu visible à "
             "travers une paroi transparente est une matière opaque distincte", "texture", resserrable=False,
             applicable=lambda rapports, contexte: not contexte.get("tout_transparent")),
)

# ------------------------------------------------------------------------------------------------ fidélité

# SILHOUETTE : AVIS, PAS ENCORE DÉCISION. Le rejeu du 21/11/2026 (sept demandes par le pipeline natif) a vu chaque
# livraison refusée sur ces trois contrôles, y compris des reproductions bonnes à l'œil (recouvrement 0,81 à
# 0,90), alors qu'ils séparent à peine celles-ci des mauvaises (0,74 et 0,77). L'instrument mesure avec une caméra
# orthographique et une pose prise sur une grille ; une référence dessinée est en perspective, souvent vue de
# dessus. Tant que la mesure en perspective n'est pas étalonnée, ces contrôles informent sans refuser. Les seuils
# ne bougent pas.
_BIAIS_SILHOUETTE = ("caméra de mesure orthographique : biais connu face à une référence en perspective "
                     "(rejeu du 21/11/2026) ; ce contrôle informe sans refuser tant que la mesure en perspective "
                     "n'est pas étalonnée")

# Relief (étalonnage du 06/12/2026, `output/3d/juge/relief/20261205/etalonnage.json`, 18 fichiers, 13 mesurables).
# Le niveau absolu dépend du sujet et ne sépare pas les bons des défectueux : la surface granuleuse d'UltraShape
# (défaut connu, refusé le 05/12/2026) mesure 19,1°, alors qu'une livraison acceptée (photo_buste_voisins, 21/11)
# mesure 37,6°. Le seuil absolu est donc posé au niveau du pire fichier accepté et ne fait qu'informer. Ce qui
# décide, c'est la comparaison au même sujet : dans l'épreuve d'un raffinage (`raffinage_ultrashape.comparer`), une
# mesure de fidélité qui recule interdit l'adoption. Lion original 9,9° → UltraShape 19,1°, Direct3D-V3 18,6° :
# les deux candidats reculent et sont refusés.
_RELIEF_ORIGINE = ("étalonnage du 06/12/2026 : 0,99 à 43,6° selon le sujet ; pire livraison acceptée 37,6° "
                   "(photo_buste_voisins) ; lion 9,9° (original) contre 19,1° (UltraShape, défaut connu) et "
                   "18,6° (Direct3D-V3)")
_RELIEF_AVIS = ("le niveau absolu du relief dépend du sujet (un défaut connu à 19,1° sous une livraison acceptée à "
                "37,6°) : informe sans refuser ; décide en comparaison au même sujet (recul interdit au raffinage)")

exiger(
    "fidelite_reference",
    Controle("fidelite.recouvrement", "recouvrement des silhouettes du modèle et de la référence",
             "fidelite.silhouette.recouvrement", "min", 0.90,
             ETALON + " : 0,91 à 0,96 sur les quatre livraisons mesurées contre leur référence", "fidelite",
             avis=_BIAIS_SILHOUETTE, resserrable=False),
    Controle("fidelite.reference_non_couverte", "part de la silhouette de référence que le modèle ne couvre pas",
             "fidelite.silhouette.part_reference_non_couverte", "max", 0.10,
             ETALON + " : 0,015 à 0,081", "fidelite", avis=_BIAIS_SILHOUETTE, resserrable=False),
    Controle("fidelite.modele_hors_reference", "part du modèle qui dépasse de la silhouette de référence",
             "fidelite.silhouette.part_modele_hors_reference", "max", 0.05,
             ETALON + " : 0,007 à 0,025", "fidelite", avis=_BIAIS_SILHOUETTE, resserrable=False),
    Controle("fidelite.couleur", "écart de couleur ΔE2000 médian à l'échelle des aplats, exposition corrigée",
             "fidelite.couleur.grossiere_apres_correction.mediane", "max", 12.0,
             "échelle perceptive : au-delà d'environ 11, deux couleurs ne sont plus de la même famille ; " + ETALON
             + " : 1,1 à 9,3 sur les livraisons fidèles, 24,8 sur un portrait refusé", "fidelite"),
    Controle("fidelite.structure", "accord des contours internes du modèle et de la référence",
             "fidelite.structure.correlation_gradients", "min", 0.10,
             ETALON + " : 0,23 à 0,48 sur les livraisons fidèles (0,23 pour un objet uni), 0,04 sur un portrait "
             "refusé, moins de 0,05 pour une référence sans rapport", "fidelite"),
    Controle("fidelite.relief", "écart angulaire RMS entre le relief du modèle et celui de la référence, sur les "
             "zones où la référence montre du relief",
             "fidelite.relief.angle_rms_deg", "max", 38.0, _RELIEF_ORIGINE, "fidelite",
             applicable=lambda rapports, contexte: mesures.lire(rapports, "fidelite.relief.mesurable") is True,
             avis=_RELIEF_AVIS, resserrable=False),
    besoins=("reference",),
)

# ------------------------------------------------------------------------------------------------ rig

_A = "rig.epreuve_de_pose.agregat."
_PRO = ETALON + ", quatre rigs professionnels (Fox, CesiumMan, RiggedFigure, RiggedSimple) : "


def _groupe(nom: str):
    return lambda rapports, contexte: mesures.lire(rapports, "rig.squelette.humanoide.groupes.%s.couverture" % nom)


def _corps_humanoide(rapports: Rapports, contexte: Contexte) -> float | None:
    """Plus faible couverture parmi les groupes d'os du corps d'un squelette humanoïde standard."""
    groupes = ("hanches", "colonne", "cou", "tete", "clavicules", "bras", "avant_bras", "mains", "cuisses", "tibias",
               "pieds")
    valeurs = [_groupe(g)(rapports, contexte) for g in groupes]
    return None if any(v is None for v in valeurs) else float(min(valeurs))


def _doigts_par_main(rapports: Rapports, contexte: Contexte) -> float | None:
    doigts = mesures.lire(rapports, "rig.squelette.humanoide.doigts_par_main")
    if not isinstance(doigts, dict):
        return None
    return float(min(doigts.get("gauche", 0), doigts.get("droite", 0)))


def _visage_articule(rapports: Rapports, contexte: Contexte) -> float | None:
    """Mâchoire et yeux par des os, ou des cibles de morphing d'expression : 1 si le visage peut bouger."""
    machoire, yeux = _groupe("machoire")(rapports, contexte), _groupe("yeux")(rapports, contexte)
    cibles = mesures.lire(rapports, "rig.squelette.cibles_de_morphing.nombre")
    if machoire is None or yeux is None or cibles is None:
        return None
    return 1.0 if (machoire >= 1.0 and yeux >= 1.0) or cibles > 0 else 0.0


exiger(
    "rig_complet",
    Controle("rig.sommets_ponderes", "part des sommets qui portent un poids", "rig.structure.part_sommets_ponderes",
             "min", 1.0, "définition : un sommet sans poids reste à l'origine quand le squelette bouge", "rig",
             resserrable=False),
    Controle("rig.somme_des_poids", "écart maximal de la somme des poids d'un sommet à 1",
             "rig.structure.ecart_somme_poids_max", "max", 1e-3,
             "définition glTF 2.0 : les poids d'un sommet somment à 1 ; un millième est sous le pas d'un poids "
             "codé sur 8 bits", "rig", resserrable=False),
    Controle("rig.fissure_au_repos", "écartement, au repos, de sommets confondus (rapporté à la taille)",
             "rig.structure.liaison.fissure_au_repos_relative", "max", 1e-5,
             "définition : des sommets confondus restent confondus ; " + _PRO + "0", "rig", resserrable=False),
    Controle("rig.saut_aux_coutures", "différence de poids entre sommets confondus",
             "rig.continuite.saut_entre_sommets_confondus_max", "max", 1e-6,
             "définition : deux sommets au même endroit suivent les mêmes os, sinon la surface se déchire à la "
             "première pose ; " + _PRO + "0", "rig", resserrable=False),
    Controle("rig.pose_livree_etirement", "étirement des arêtes dans la pose livrée, 99e centile",
             "rig.pose_des_noeuds.etirement_des_aretes.p99", "max", 5.0,
             _PRO + "0 au repos et au plus 4,7 sous une pose d'épreuve de 60° ; 12 à 420 sur les livraisons animées "
             "du banc", "rig"),
    Controle("rig.pose_livree_retournes", "part de triangles retournés dans la pose livrée",
             "rig.pose_des_noeuds.part_triangles_retournes", "max", 0.10,
             _PRO + "0 au repos et au plus 0,095 sous une pose d'épreuve ; 0,05 à 0,25 sur les livraisons animées",
             "rig"),
    Controle("rig.epreuve_etirement", "étirement des arêtes sous poses d'épreuve, pire articulation, 99e centile",
             _A + "etirement_p99.valeur", "max", 5.0, _PRO + "0,10 à 4,7 ; 83 à 169 sur les livraisons animées", "rig"),
    Controle("rig.epreuve_etirement_median", "étirement sous poses d'épreuve, articulation médiane",
             _A + "etirement_p99_median", "max", 0.75, _PRO + "0,05 à 0,68 ; 1,7 à 45 sur les livraisons animées", "rig"),
    Controle("rig.epreuve_retournes", "part de triangles retournés sous poses d'épreuve, pire articulation",
             _A + "part_triangles_retournes.valeur", "max", 0.10,
             _PRO + "0 à 0,095 ; 0,07 à 0,55 sur les livraisons animées", "rig"),
    Controle("rig.epreuve_effondres", "part de triangles effondrés sous poses d'épreuve, pire articulation",
             _A + "part_triangles_effondres.valeur", "max", 0.02, _PRO + "0 à 0,015", "rig"),
    Controle("rig.epreuve_fissure", "fissure aux coutures sous poses d'épreuve (rapportée à la taille)",
             _A + "fissure_relative.valeur", "max", 1e-5,
             "définition : aucune fissure ; " + _PRO + "0 ; jusqu'à 0,0005 sur les livraisons animées", "rig",
             resserrable=False),
    Controle("rig.epreuve_parasite", "part de la surface qui bouge loin de l'articulation éprouvée",
             _A + "part_aire_parasite.valeur", "max", 0.03, _PRO + "0 à 0,024 ; 0,02 à 0,22 sur les livraisons animées",
             "rig"),
    Controle("rig.epreuve_deplacement_parasite", "plus grand déplacement d'une surface loin de l'articulation éprouvée",
             _A + "deplacement_parasite_max.valeur", "max", 0.03,
             _PRO + "0 à 0,021 ; 0,36 à 0,54 sur les livraisons animées", "rig"),
    Controle("rig.captation", "part de la surface dominée par un os qui n'est pas contigu au plus proche",
             "rig.captation_au_repos.geodesique.part_aire_dominee_par_un_os_non_contigu_au_plus_proche", "max", 0.02,
             _PRO + "0 à 0,011 ; 0,024 à 0,64 sur les livraisons animées", "rig"),
    Controle("rig.squelette_humanoide", "couverture des groupes d'os du corps d'un squelette humanoïde standard",
             _corps_humanoide, "min", 1.0,
             "définition : un squelette réutilisable dans un moteur porte tous les os du corps du standard "
             "humanoïde (hanches, colonne, cou, tête, clavicules, bras, avant-bras, mains, cuisses, tibias, pieds)",
             "rig", applicable=_attend("squelette_attendu", "humanoide"), resserrable=False),
    Controle("rig.doigts", "os de doigts par main", _doigts_par_main, "min", 15.0,
             "définition : cinq doigts de trois phalanges par main", "rig", applicable=_attend("doigts_attendus"),
             resserrable=False),
    Controle("rig.visage", "visage articulé : mâchoire et yeux, ou cibles de morphing d'expression", _visage_articule,
             "min", 1.0, "définition : un visage qui ne peut ni ouvrir la bouche ni bouger les yeux n'est pas articulé",
             "rig", applicable=_attend("visage_attendu"), resserrable=False),
)

# ------------------------------------------------------------------------------------------------ mouvement
#
# Étalonnage du 21/11/2026 (`audit/3d_2026-11-21/I_etalonnage_usages.json`, instrument `mouvement`) : dix clips de
# cinq références professionnelles (Fox : Survey, Walk, Run ; CesiumMan ; RiggedFigure ; RiggedSimple ;
# AnimatedMorphCube ; MorphStressTest) et les quatre livraisons animées du banc de référence. Un fichier peut
# porter plusieurs clips : chaque contrôle lit le PIRE clip, tous les clips livrés doivent être justes.

_CLIPS = ETALON + ", dix clips professionnels : "


def _clips(rapports: Rapports) -> list[dict[str, Any]] | None:
    """Les clips mesurés du fichier ; None si l'instrument n'a rien mesuré ou si un clip n'est pas mesurable."""
    clips = mesures.lire(rapports, "mouvement.animations")
    if not isinstance(clips, list) or not clips:
        return None
    if any(not isinstance(c, dict) or c.get("mesurable") is False for c in clips):
        return None
    return clips


def _pire_clip(chemin: str, plus_grand: bool = True):
    """La valeur la plus défavorable d'une mesure sur les clips du fichier (None si un clip ne la donne pas)."""
    def lire(rapports: Rapports, contexte: Contexte) -> float | None:
        clips = _clips(rapports)
        if clips is None:
            return None
        valeurs = []
        for clip in clips:
            v = mesures.lire({"instruments": {"clip": clip}}, "clip." + chemin)
            if isinstance(v, bool):
                v = 1.0 if v else 0.0
            if not isinstance(v, (int, float)):
                return None
            valeurs.append(float(v))
        return max(valeurs) if plus_grand else min(valeurs)
    return lire


exiger(
    "mouvement_juste",
    Controle("mouvement.pilote_une_surface", "chaque clip atteint une surface affichée",
             _pire_clip("description.pilotage.pilote_une_surface", plus_grand=False), "min", 1.0,
             "définition : une animation dont aucune piste n'atteint une surface (os sans poids, maillage hors de "
             "la hiérarchie animée) ne montre rien", "mouvement", resserrable=False),
    Controle("mouvement.fige", "clips qui ne déplacent aucun point", _pire_clip("fige"), "max", 0.0,
             "définition : un mouvement demandé déplace au moins un point de plus que le quantum d'une coordonnée ; "
             "mesuré : un clip livré de 849 canaux ne bougeait rien", "mouvement", resserrable=False),
    Controle("mouvement.saut", "plus grand saut d'une image à l'autre, rapporté au pas médian",
             _pire_clip("continuite.saut.saut_sur_median"), "max", 3.0,
             _CLIPS + "1,0 à 2,95 ; 10,5 à 13,5 sur les livraisons animées (téléportation)", "mouvement"),
    Controle("mouvement.retournes", "part de l'aire en triangles retournés au pire instant du clip",
             _pire_clip("deformation.part_triangles_retournes.valeur"), "max", 0.025,
             _CLIPS + "0 à 0,0232 ; 0,043 à 0,38 sur les livraisons animées", "mouvement"),
    Controle("mouvement.etirement", "étirement des triangles depuis le repos, 99e centile, au pire instant",
             _pire_clip("deformation.etirement_p99.valeur"), "max", 2.9,
             _CLIPS + "0,26 à 2,89 ; 1,6 à 3,5 sur les livraisons animées", "mouvement"),
    Controle("mouvement.fissure", "fissure aux coutures pendant le clip (rapportée à la taille)",
             _pire_clip("deformation.fissure_coutures.valeur"), "max", 1e-5,
             "définition : des sommets confondus restent confondus ; " + _CLIPS + "0 ; jusqu'à 0,0006 sur les "
             "livraisons animées", "mouvement", resserrable=False),
    Controle("mouvement.penetration", "enfoncement sous le sol de la pose de repos (rapporté à la taille)",
             _pire_clip("sol.penetration.max"), "max", 0.023,
             _CLIPS + "0 à 0,0226 ; jusqu'à 0,10 sur les livraisons animées", "mouvement"),
    Controle("mouvement.sans_contact", "part du temps sans aucun appui au sol",
             _pire_clip("sol.vol.part_du_temps_sans_contact"), "max", 0.48,
             _CLIPS + "0 à 0,475 ; 0,69 à 0,997 sur les livraisons animées (le sujet flotte)", "mouvement",
             resserrable=False,
             avis="un sujet qui vole ou qui nage n'a pas d'appui : sans savoir si la demande est terrestre, cette "
                  "mesure informe sans refuser"),
)

# ------------------------------------------------------------------------------------------------ impression
#
# Étalonnage du 21/11/2026, instrument `impression` : six références professionnelles qui sont de vrais solides
# (AnimatedMorphCube, CesiumMan, Fox, MorphStressTest, RiggedFigure, RiggedSimple) et les livraisons du banc, dont
# aucune n'est un solide (coques doubles d'un voxel d'épaisseur, surfaces ouvertes).

_SOLIDES = ETALON + ", six solides professionnels : "

exiger(
    "imprimable",
    Controle("impression.solide", "le fichier est un solide fermé, orienté, sans face en double",
             "impression.etancheite.solide_ferme_oriente", "min", 1.0,
             "définition : une trancheuse découpe un solide ; une surface ouverte ou incohérente n'a pas "
             "d'intérieur. " + _SOLIDES + "vrai ; faux sur toutes les livraisons du banc", "impression",
             resserrable=False),
    Controle("impression.auto_intersections", "longueur de la courbe où la surface se coupe elle-même (sur la taille)",
             "impression.auto_intersections.longueur_de_coupe_relative", "max", 0.0,
             "définition : une surface qui se traverse n'enferme pas un volume défini. " + _SOLIDES + "0 sur cinq, "
             "2,2 sur une pièce d'essai aux parties superposées ; 11 à 412 sur les livraisons", "impression",
             resserrable=False),
    Controle("impression.paroi_fine", "épaisseur de paroi au 1er centile (rapportée à la taille)",
             "impression.epaisseur_de_paroi.centile_1", "min", 0.014,
             _SOLIDES + "0,014 à 1 ; 0,00001 à 0,0005 sur les livraisons", "impression", resserrable=False,
             avis="l'épaisseur imprimable dépend du procédé et de l'échelle réelle, que le contrôle ne connaît pas "
                  "encore en millimètres : la mesure informe sans refuser"),
    Controle("impression.cavites", "vides fermés à l'intérieur de la matière", "impression.cavites.nombre", "max", 0.0,
             "définition : la résine ou la poudre ne sort pas d'un vide fermé. " + _SOLIDES + "0", "impression",
             resserrable=False,
             avis="un vide fermé ne gêne que les procédés à résine ou à poudre : sans connaître le procédé, la "
                  "mesure informe sans refuser"),
    Controle("impression.equilibre", "le centre de masse se projette dans l'appui",
             "impression.equilibre.centre_de_masse.dans_l_appui", "min", 1.0,
             "définition : équilibre statique d'un solide homogène posé. " + _SOLIDES + "vrai", "impression",
             resserrable=False,
             avis="une pièce peut être tournée ou soutenue sur le plateau : la mesure informe sans refuser"),
)

# ------------------------------------------------------------------------------------------------ jeu et film
#
# Étalonnage du 21/11/2026, instrument `fichier` : douze références Khronos et les livraisons du banc.

_KHRONOS = ETALON + ", douze références Khronos : "


def _ecart_au_sol(rapports: Rapports, contexte: Contexte) -> float | None:
    ecart = mesures.lire(rapports, "fichier.repere.ecart_au_sol_sur_hauteur")
    return None if not isinstance(ecart, (int, float)) or isinstance(ecart, bool) else abs(float(ecart))


def _part_nommee(*familles: str):
    """La plus petite part d'objets nommés parmi ces familles (celles que le fichier ne porte pas sont sans objet)."""
    def lire(rapports: Rapports, contexte: Contexte) -> float | None:
        parts = [mesures.lire(rapports, "fichier.noms.%s.part_nommes" % f) for f in familles]
        if mesures.lire(rapports, "fichier.noms") is None:
            return None
        connues = [float(p) for p in parts if isinstance(p, (int, float)) and not isinstance(p, bool)]
        return min(connues) if connues else 1.0
    return lire


exiger(
    "pret_jeu",
    Controle("jeu.triangles", "triangles dessinés", "fichier.contenu.triangles_dessines", "max", 135000.0,
             _KHRONOS + "12 à 134 995 ; 519 878 à 650 000 sur les livraisons du banc", "fichier"),
    Controle("jeu.sans_decodeur", "une extension requise exige un décodeur de géométrie",
             "fichier.conteneur.decodeur_geometrie_exige", "max", 0.0,
             "définition : un moteur qui n'a pas le décodeur n'affiche rien ; " + _KHRONOS + "aucune", "fichier",
             resserrable=False),
    Controle("jeu.textures_puissance_de_deux", "textures dont un côté n'est pas une puissance de deux",
             "fichier.memoire.nombre_textures_non_puissance_de_deux", "max", 0.0,
             "définition : plusieurs moteurs agrandissent ces textures ou refusent leurs mipmaps ; " + _KHRONOS + "0",
             "fichier", resserrable=False),
    Controle("jeu.pose_au_sol", "écart du point le plus bas à y = 0, rapporté à la hauteur", _ecart_au_sol, "max",
             0.002,
             "définition : un objet placé dans une scène repose sur son origine. " + _KHRONOS + "0 à 0,0015 sur les "
             "trois personnages ; 0,5 (centré, enfoncé à mi-hauteur) sur les livraisons du banc", "fichier",
             resserrable=False),
    Controle("jeu.origine_centree", "décalage horizontal de l'origine au centre de l'emprise, sur sa diagonale",
             "fichier.repere.decalage_origine_sur_emprise", "max", 0.07,
             _KHRONOS + "0 à 0,069 sur les objets seuls (0,17 sur deux scènes de plusieurs objets)", "fichier",
             resserrable=False),
)

exiger(
    "pret_film",
    Controle("film.objets_nommes", "part des nœuds, maillages, matériaux et animations qui portent un nom",
             _part_nommee("nodes", "meshes", "materials", "animations"), "min", 1.0,
             "définition : dans un logiciel de film chaque objet se choisit par son nom ; mesuré le 21/11/2026 : les "
             "matériaux des livraisons n'en portaient aucun", "fichier", resserrable=False),
    Controle("film.noms_en_double", "matériaux portant le même nom", "fichier.noms.materials.noms_en_double", "max",
             0.0, "définition : deux matériaux de même nom se confondent à l'import", "fichier", resserrable=False),
)

# ------------------------------------------------------------------------------------------------ vérité terrain
#
# Instrument `verite` : le livrable recalé sur un maillage connu. Un seul fichier mesuré à ce jour (livraison
# « multi_photos_verite_terrain » du banc du 21/11/2026 : F-score 0,71 à 1 %, 0,76 à 2 %, 0,90 à 5 % de la diagonale,
# erreur d'orientation 0,09°). Le seul seuil décisif est donc une DÉFINITION ; le cliquet le resserrera sur les
# livraisons acceptées, et les autres mesures informent en attendant un étalonnage sur plusieurs objets connus.

_UNE_MESURE = ETALON + ", une seule livraison mesurée : "


def _f_score(tolerance: str):
    def lire(rapports: Rapports, contexte: Contexte) -> float | None:
        scores = mesures.lire(rapports, "verite.f_score")
        valeur = (scores or {}).get(tolerance, {}).get("f") if isinstance(scores, dict) else None
        return float(valeur) if isinstance(valeur, (int, float)) and not isinstance(valeur, bool) else None
    return lire


exiger(
    "fidelite_geometrique",
    Controle("verite.meme_objet", "F-score à 5 % de la diagonale (part de la surface qui coïncide, dans les deux sens)",
             _f_score("0.05"), "min", 0.5,
             "définition : sous 0,5, moins de la moitié de la surface coïncide avec la vérité à 5 % près, ce n'est "
             "pas le même objet. " + _UNE_MESURE + "0,895", "verite"),
    Controle("verite.f_score_2", "F-score à 2 % de la diagonale", _f_score("0.02"), "min", 0.76,
             _UNE_MESURE + "0,764", "verite", resserrable=False,
             avis="un seul objet connu a été mesuré : ce seuil n'a pas encore d'étalonnage, la mesure informe"),
    Controle("verite.orientation", "erreur d'orientation du livrable par rapport à la vérité (degrés)",
             "verite.alignement.angle_deg", "max", 5.0,
             _UNE_MESURE + "0,09°", "verite", resserrable=False,
             avis="un seul objet connu a été mesuré, et un objet symétrique a plusieurs orientations équivalentes : "
                  "la mesure informe"),
    besoins=("verite",),
)

# ------------------------------------------------------------------------------------------------ instruments
#
# Instruments de construction de style, de scène et de physique secondaire : ils mesurent sans connaître la
# demande. Ils s'inscrivent ici, à côté des contrôles qui les lisent, comme les seuils s'inscrivent au registre :
# `mesures.INSTRUMENTS` ne les connaissait pas, et une exigence qui les lisait aurait été « non mesurée » sans
# qu'aucun instrument ne soit lancé. Un instrument absent de cette version (module non livré) se dit comme tel.

for _nom, _module in (("style", "juge_3d.style"), ("scene", "juge_3d.scene"), ("secondaire", "juge_3d.secondaire")):
    mesures.INSTRUMENTS.setdefault(_nom, (_module, ()))


# Une exigence dont aucun contrôle ne s'applique est « sans objet » : ce que la demande dit n'appelle rien à
# vérifier. Pour certaines, c'est faux : la demande a dit quelque chose (un style) que le juge ne sait pas encore
# mesurer. L'exigence est alors « non jugée », avec ce motif, et le verdict reste « incomplet » plutôt
# qu'« accepté » faute d'avoir regardé.
MOTIF_SI_RIEN_NE_S_APPLIQUE: dict[str, Any] = {}


def _motif(rapports: Rapports, instrument: str, motif: str) -> str:
    """Motif d'une mesure impossible : celui de l'instrument s'il en donne un, sinon le nôtre."""
    rapport = (rapports.get("instruments") or rapports).get(instrument)
    if isinstance(rapport, dict) and rapport.get("mesurable") is False and rapport.get("motif"):
        return str(rapport["motif"])
    return motif


# ------------------------------------------------------------------------------------------------ style
#
# Instrument `style` : la construction réellement bâtie (facettes planes, blocs sur une grille), pondérée par
# l'aire. Un style qui change la FORME se lit dans la géométrie : une texture peinte de facettes sur un maillage
# lisse et dense n'est pas un modèle à facettes. Les contrôles ne s'appliquent qu'à la construction que la lecture
# de la demande a dite (`construction_attendue`, contrat de lecture `style.construction`). Mesuré le 28/11/2026 sur
# la livraison du créneau « style_facettes » du banc du matin (`juge_cablage/20261128/sondes/
# style_facettes_t0_style.json`) : 135 000 triangles, 40 % de l'aire en grandes facettes, ombrage mixte (11 % de
# l'aire discernable ombrée par face) — un maillage lisse décimé, pas des facettes.

_CONSTRUCTIONS_MESUREES = ("facettes", "blocs")


def _construction(nom: str):
    return lambda rapports, contexte: contexte.get("construction_attendue") == nom


def _ombrage_par_face(rapports: Rapports, contexte: Contexte) -> float | str | None:
    """Part de l'aire discernable ombrée par face (1 si rien n'est discernable : l'œil n'y voit aucun lissage)."""
    ombrage = mesures.lire(rapports, "style.ombrage")
    if not isinstance(ombrage, dict):
        return _motif(rapports, "style", "ombrage non mesuré")
    de_face, discernable = ombrage.get("part_aire_de_face"), ombrage.get("part_aire_discernable")
    if ombrage.get("normales") == "absentes":
        return 1.0
    if not isinstance(de_face, (int, float)) or not isinstance(discernable, (int, float)):
        return None
    return 1.0 if discernable <= 0 else float(de_face) / float(discernable)


exiger(
    "style_respecte",
    Controle("style.facettes_grandes", "part de l'aire portée par des facettes planes pour de vrai",
             "style.facettes.part_aire_grandes", "min", 0.5,
             "définition : une construction à facettes porte la majorité de son aire sur des facettes planes de plus "
             "de 5 % de la diagonale (au-delà, `juge_3d.style` montre qu'une calotte lisse ne peut plus passer pour "
             "plane) ; mesuré le 28/11/2026 : 1,0 sur un cube et un icosaèdre (tests de l'instrument), 0 sur une "
             "sphère fine, 0,40 sur la livraison « style_facettes » du banc du matin", "style",
             applicable=_construction("facettes"), resserrable=False),
    Controle("style.ombrage_par_face", "part de l'aire discernable ombrée par face (et non lissée)", _ombrage_par_face,
             "min", 0.95,
             "définition de `juge_3d.style` : un ombrage est « par face » sur 95 % de l'aire où l'ombrage lissé et "
             "l'ombrage par face se distinguent ; des facettes ombrées lisses ne se voient pas ; mesuré le 28/11/2026 : "
             "0,11 sur la livraison « style_facettes » du banc du matin", "style",
             applicable=_construction("facettes"), resserrable=False),
    Controle("style.blocs_alignes", "part de l'aire dont la normale est alignée sur un axe du fichier",
             "style.blocs.part_aire_alignee_axes", "min", 0.95,
             "définition : une construction en blocs n'a que des faces alignées sur les axes de sa grille, à la "
             "tolérance angulaire de l'instrument ; même part que `juge_3d.style` emploie pour nommer un ombrage ; "
             "mesuré : 1,0 sur un escalier de cubes, moins de 0,05 sur une sphère (tests de l'instrument)", "style",
             applicable=_construction("blocs"), resserrable=False),
    Controle("style.blocs_sur_grille", "part de l'aire attachée à des sommets posés sur une grille commune",
             "style.blocs.grille.part_aire_sur_grille", "min", 0.95,
             "définition : les blocs d'une construction voxel ont leurs coins sur un pas commun (à 5 % du pas)",
             "style", applicable=_construction("blocs"), resserrable=False,
             avis="aucune livraison en blocs n'a encore été mesurée et la grille se lit dans le repère du fichier "
                  "(un ensemble tourné n'a plus de pas commun) : la mesure informe sans refuser"),
)


def _style_sans_construction(contexte: Contexte) -> str:
    cible = contexte.get("style_cible")
    construction = contexte.get("construction_attendue")
    if construction and construction not in _CONSTRUCTIONS_MESUREES:
        return "construction « %s » demandée : aucun contrôle de cette construction n'est écrit" % construction
    return ("style demandé sans construction mesurable (cible de rendu : %s) : `juge_3d.style` mesure facettes et "
            "blocs ; aucun contrôle n'est encore écrit pour un style qui ne change pas la forme" % (cible or "non dite"))


MOTIF_SI_RIEN_NE_S_APPLIQUE["style_respecte"] = _style_sans_construction

# ------------------------------------------------------------------------------------------------ scène
#
# Instrument `scene` : la livraison découpée en objets, chacun mesuré seul (appui, interpénétration, équilibre).
# La demande d'une scène promet des éléments posés sur leur support, sans chevauchement (corpus du banc,
# `scene_coherente`). Un objet que le budget de l'instrument n'a pas examiné n'a ni appui ni chevauchement mesurés :
# le contrôle le dit au lieu de compter un « sans appui » vide comme une preuve.


def _scene(rapports: Rapports) -> dict[str, Any] | None:
    scene = mesures.lire(rapports, "scene")
    return scene if isinstance(scene, dict) and scene.get("mesurable") is True else None


def _non_examines(scene: dict[str, Any]) -> str | None:
    non = (scene.get("appui") or {}).get("non_examines") or []
    if non:
        return "%d objet(s) hors du budget de l'instrument : ni appui ni chevauchement mesurés" % len(non)
    return None


def _sans_appui(rapports: Rapports, contexte: Contexte) -> float | str | None:
    scene = _scene(rapports)
    if scene is None:
        return _motif(rapports, "scene", "scène non mesurée")
    return _non_examines(scene) or float(len((scene.get("appui") or {}).get("sans_appui") or []))


def _interpenetration(rapports: Rapports, contexte: Contexte) -> float | str | None:
    """Plus grande part de la surface d'un objet prise dans le volume d'un autre (inclusions exceptées)."""
    scene = _scene(rapports)
    if scene is None:
        return _motif(rapports, "scene", "scène non mesurée")
    motif = _non_examines(scene)
    if motif:
        return motif
    pire = 0.0
    for paire in (scene.get("interpenetration") or {}).get("paires") or []:
        if paire.get("relation") != "interpénétration":
            continue
        parts = [v for k, v in paire.items() if k.startswith("part_de_") and isinstance(v, (int, float))]
        if parts:
            pire = max(pire, float(max(parts)))
    return pire


def _sous_le_sol(rapports: Rapports, contexte: Contexte) -> float | str | None:
    scene = _scene(rapports)
    if scene is None:
        return _motif(rapports, "scene", "scène non mesurée")
    parts = [s.get("part_sous_le_sol") for s in (scene.get("interpenetration") or {}).get("sol") or []]
    parts = [float(p) for p in parts if isinstance(p, (int, float))]
    return max(parts) if parts else 0.0


def _hors_equilibre(rapports: Rapports, contexte: Contexte) -> float | str | None:
    scene = _scene(rapports)
    if scene is None:
        return _motif(rapports, "scene", "scène non mesurée")
    return float(sum(1 for e in scene.get("equilibre") or [] if e.get("mesurable") and e.get("dedans") is False))


def _objets_presents(rapports: Rapports, contexte: Contexte) -> float | str | None:
    scene = _scene(rapports)
    if scene is None:
        return _motif(rapports, "scene", "scène non mesurée")
    attendus = contexte.get("objets_attendus")
    decoupe = scene.get("decoupe") or {}
    if decoupe.get("nombre_d_objets_majore"):
        return "nombre d'objets majoré (budget de l'instrument atteint) : la présence ne se compte pas"
    objets = [o for o in scene.get("objets") or [] if not o.get("est_le_sol")]
    return float(len(objets) + int((scene.get("objets_mineurs") or {}).get("nombre") or 0)) / float(attendus)


exiger(
    "scene_coherente",
    Controle("scene.sans_appui", "objets examinés qui ne reposent sur rien", _sans_appui, "max", 0.0,
             "définition : dans une scène, chaque élément est posé sur son support ou accroché par un contact "
             "mesuré (lois « portée ensemble » et « accrochée » de `juge_3d.scene`) ; aucun objet sans contact",
             "scene", resserrable=False),
    Controle("scene.interpenetration", "plus grande part de la surface d'un objet prise dans la matière d'un autre",
             _interpenetration, "max", 0.0,
             "définition : deux éléments ne partagent aucune matière (chevauchement nul) ; un point posé SUR une "
             "surface est tranché par la matière, à la tolérance de contact de l'instrument", "scene",
             resserrable=False,
             avis="part tirée sur des points répartis selon l'aire, jamais étalonnée sur des scènes acceptées : la "
                  "mesure informe sans refuser tant qu'un étalonnage daté ne sépare pas le contact du chevauchement"),
    Controle("scene.sous_le_sol", "plus grande part de la surface d'un objet sous le sol", _sous_le_sol, "max", 0.0,
             "définition : rien de ce qui est posé ne traverse le sol", "scene", resserrable=False,
             avis="part tirée sur des points, jamais étalonnée sur des scènes acceptées : la mesure informe"),
    Controle("scene.hors_equilibre", "objets dont le centre de masse sort de l'appui", _hors_equilibre, "max", 0.0,
             "définition : équilibre statique d'un objet homogène posé", "scene", resserrable=False,
             avis="un objet peut être fixé au mur ou à son support sans que le fichier le dise : la mesure informe"),
    Controle("scene.objets_presents", "objets de la scène rapportés au nombre d'éléments que la demande nomme",
             _objets_presents, "min", 1.0,
             "définition : tous les éléments demandés sont présents (au moins un objet par élément nommé)", "scene",
             resserrable=False, applicable=lambda rapports, contexte: isinstance(contexte.get("objets_attendus"), int)
             and contexte["objets_attendus"] > 0),
)

# ------------------------------------------------------------------------------------------------ physique secondaire
#
# Instrument `secondaire` : les parties LIBRES de la surface (pan mince tenu au corps par une petite zone : cape,
# cheveux, queue, oreille) trouvées par la géométrie seule, puis mesurées en jouant le clip. Sans physique
# secondaire, une partie suit son os rigidement : retard nul (définition de l'instrument). Le corpus du banc exige
# que ces parties « réagissent au mouvement avec retard et amortissement ». Un fichier sans partie libre est
# mesuré comme tel : l'exigence y est sans objet. Un fichier sans peau n'est pas mesurable : c'est un manque.


def _parties_libres(rapports: Rapports) -> list[dict[str, Any]] | None:
    rapport = mesures.lire(rapports, "secondaire")
    if not isinstance(rapport, dict) or rapport.get("mesurable") is not True:
        return None
    return list(rapport.get("parties") or [])


def _a_des_parties_libres(rapports: Rapports, contexte: Contexte) -> bool:
    parties = _parties_libres(rapports)
    return parties is None or bool(parties)       # non mesurable : le contrôle s'applique et dira pourquoi


def _pire_des_parties(chemin: tuple[str, str], plus_grand: bool):
    def lire(rapports: Rapports, contexte: Contexte) -> float | str | None:
        parties = _parties_libres(rapports)
        if parties is None:
            return _motif(rapports, "secondaire", "physique secondaire non mesurée")
        valeurs = []
        for partie in parties:
            for clip in partie.get("clips") or []:
                section = clip.get(chemin[0])
                if not isinstance(section, dict) or section.get("mesurable") is False:
                    motif = (clip.get("dynamique") or {}).get("motif") or (section or {}).get("motif")
                    return "partie %s : %s non mesuré (%s)" % (partie.get("rang"), chemin[0], motif or "absent")
                v = section.get(chemin[1])
                if not isinstance(v, (int, float)) or isinstance(v, bool):
                    return "partie %s : %s.%s absent" % (partie.get("rang"), chemin[0], chemin[1])
                valeurs.append(float(v))
        if not valeurs:
            return "aucun clip mesuré sur les parties libres"
        return max(valeurs) if plus_grand else min(valeurs)
    return lire


_IMAGE_S = 1.0 / 30.0     # un instant de l'échantillonnage de `juge_3d.mouvement` et `juge_3d.secondaire` (30 /s)

exiger(
    "physique_secondaire",
    Controle("secondaire.retard", "plus petit retard d'une partie libre sur le corps qui la porte (secondes)",
             _pire_des_parties(("retard", "retard_s"), plus_grand=False), "min", _IMAGE_S,
             "définition de `juge_3d.secondaire` : une partie sans physique secondaire suit son os, retard nul ; "
             "un retard plus court qu'un instant de l'échantillonnage (1/30 s) n'est pas observable", "secondaire",
             applicable=_a_des_parties_libres, resserrable=False),
    Controle("secondaire.penetration", "plus grande part des points d'une partie libre entrés dans le corps",
             _pire_des_parties(("penetration", "part_des_points"), plus_grand=True), "max", 0.0,
             "définition : une partie libre ne traverse pas le corps (capsules inscrites, tolérance de contact de "
             "l'instrument)", "secondaire", applicable=_a_des_parties_libres, resserrable=False,
             avis="capsules inscrites jamais étalonnées sur des livraisons acceptées : la mesure informe"),
    Controle("secondaire.membre_eloigne", "part de l'extrémité d'une partie libre suivie rigidement par un membre "
             "éloigné de son attache", _pire_des_parties(("suivi_rigide", "part_rigide_membre_eloigne"), True),
             "max", 0.0,
             "définition : une partie libre n'est pas portée par un membre qui ne la tient pas (cape tirée par une "
             "main)", "secondaire", applicable=_a_des_parties_libres, resserrable=False,
             avis="le résidu rigide de l'instrument (un dixième du mouvement propre) est « à étalonner » : la "
                  "mesure informe"),
)

# ------------------------------------------------------------------------------------------------ livré droit
#
# Instrument `fidelite` : la caméra de la référence est retrouvée sur la verticale du format (glTF : +Y). Un modèle
# livré penché de t degrés se lit comme une élévation décalée de t ; couché, l'autre verticale est préférée
# (`pose.verticales`). Avis seulement : une référence peut être vue d'en haut, et la caméra retrouvée n'a encore
# été étalonnée sur aucune livraison acceptée.


def _verticale_du_format(rapports: Rapports, contexte: Contexte) -> float | None:
    v = mesures.lire(rapports, "fidelite.pose.verticales.autre_verticale_nettement_meilleure")
    return None if not isinstance(v, bool) else (0.0 if v else 1.0)


def _elevation(rapports: Rapports, contexte: Contexte) -> float | None:
    e = mesures.lire(rapports, "fidelite.camera.elevation_deg")
    return abs(float(e)) if isinstance(e, (int, float)) and not isinstance(e, bool) else None


def _camera_retrouvee(rapports: Rapports, contexte: Contexte) -> bool:
    """La caméra a été RETROUVÉE (et non imposée) : c'est elle qui dit l'orientation. Un instrument en panne
    s'applique aussi, pour que la panne soit dite."""
    rapport = (rapports.get("instruments") or rapports).get("fidelite")
    if not isinstance(rapport, dict) or rapport.get("mesurable") is not True:
        return True
    return (rapport.get("pose") or {}).get("methode") == "retrouvee"


_DROIT = ("une référence peut être vue d'en haut, et la caméra retrouvée n'est étalonnée sur aucune livraison "
          "acceptée : la mesure informe sans refuser")

exiger(
    "fidelite_reference",
    Controle("livre_droit.verticale", "la verticale du format (+Y) lit la référence mieux qu'une autre verticale",
             _verticale_du_format, "min", 1.0,
             "définition : un modèle livré debout se lit sur la verticale que le format définit (glTF 2.0 § 3.4) ; "
             "une autre verticale nettement meilleure dit un modèle couché ou une forme fausse", "fidelite",
             resserrable=False, avis=_DROIT, applicable=_camera_retrouvee),
    Controle("livre_droit.elevation", "élévation de la caméra retrouvée au-dessus du plan horizontal du modèle "
             "(degrés, en valeur absolue)", _elevation, "max", 45.0,
             "définition : au-delà de 45°, la caméra regarde plus le dessus (ou le dessous) que la face ; une "
             "référence de face lue ainsi dit un modèle penché d'autant", "fidelite", resserrable=False, avis=_DROIT,
             applicable=_camera_retrouvee),
)
