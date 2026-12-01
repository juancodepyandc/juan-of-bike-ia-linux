#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dossier d'identité des sujets nommés, établi par ACCORD d'images réelles indépendantes.

LOI. L'identité d'un sujet nommé est le groupe d'images réelles, venues de sources indépendantes,
qui se ressemblent entre elles : un intrus n'a pas de jumeau. Aucune mémoire de modèle de langage,
aucun dictionnaire de noms, aucune liste de mots : les requêtes ne sont faites que des mots du contrat
de demande, et la décision ne repose que sur des comparaisons RELATIVES entre images.

Pourquoi (run du 15/11/2026, « Zig et Sharko en version réaliste : Zig la hyène qui court et Sharko le
requin qui nage ») : les personnages livrés étaient faux. Leur apparence venait de dictionnaires écrits
en dur et de FLUX nourri au texte seul ; aucune vraie image n'avait été regardée, aucun vote d'accord
n'existait dans le code. Ce module produit la preuve visuelle que les étapes suivantes (référence
conditionnée, juge d'identité) consomment.

Chaîne, pour chaque sujet `nomme=true` du contrat `aurora.lecture-demande.v2` :
  1. Requêtes : « {nom} {autres noms} », « {nom} {nature_en} », « {nom} {nature} ». Rien d'autre.
  2. Recherche Bing Images d'abord (`reference_visual_search.search_bing_images`, 1,7-3,3 s mesurées
     par requête) ; quand Bing rend moins que demandé, les fournisseurs d'images de `crawl4ai_search`
     (Wikimedia, Openverse) complètent — simples candidats soumis au MÊME vote (mesuré le 04/09 :
     Wikimedia apparie sur le seul nom, 0 pertinent sur 8). `search_via_crawl4ai` n'est PAS appelé :
     sans l'ancienne API `WebCrawler` (absente de ce venv, vérifié le 15/11), son sous-processus lance
     `pip install crawl4ai[sync]` puis `playwright install chromium`, et le délai de 25 s ne tue que
     l'enfant direct — l'installation continuerait dans le venv partagé.
  3. Téléchargement (`download_image`, au plus `max_par_sujet` images par sujet ; la miniature Bing
     sert de second essai). Fusion des doublons par empreinte perceptuelle dHash (et son miroir) :
     un miroir compte une fois. Une source = un domaine : un domaine compte une fois dans le vote.
  4. Détourage BiRefNet (`birefnet-general` via rembg, comme `photo_rectifier.py`), forcé sur CPU,
     puis composantes connexes : plusieurs personnages sur une image deviennent des découpes séparées
     (on garde les composantes d'au moins 4 % de l'image). Les découpes identiques d'images
     différentes (le même dessin officiel recollé sur plusieurs affiches) fusionnent aussi.
  5. Qui est qui : CLIP texte-image sur les `nature_en` du contrat ; une découpe va à la nature
     la plus probable seulement si elle est au moins deux fois plus probable que la suivante.
  5 bis. Une image de plusieurs sujets n'est pas une découpe du sujet : une découpe plus probablement
     « a group of several {nature_en} » que « a single {nature_en} » (rapport ≥ RAPPORT_CLIP_MIN, même
     scoreur) sort du vote, reste au journal et sur la planche avec son motif (rejeu du 21/11/2026 :
     des affiches de foule d'« Asterix » sur cinq domaines battaient au soutien le sujet seul sur trois).
     La même loi écarte les témoins qui sont des foules.
  6. Accord : graphe des k plus proches voisins MUTUELS des empreintes DINOv2 parmi les découpes du
     sujet ; on garde la composante soutenue par le plus de domaines (≥ 3 découpes, ≥ 2 domaines),
     strictement plus soutenue que la suivante.
  6 bis. Groupe ou hasard, contre de VRAIS étrangers : une recherche TÉMOIN faite des seuls mots de
     nature du contrat (`nature_en`, `nature`), sans le nom, rend au plus `TEMOINS_PAR_SUJET` images
     quelconques de la même nature, téléchargées, détourées et embarquées par les mêmes fonctions. La
     silhouette de la tête face à la médiane tête × témoins doit atteindre SILHOUETTE_MIN. Sinon la
     tête est « indistincte des témoins » : soit le nom est une catégorie, soit la nature désigne déjà
     le sujet (les témoins SONT lui). La statistique ne sépare pas ces deux cas : le groupe est gardé,
     l'ancienne référence est calculée comme repli, et l'épreuve des ancres (7 bis) tranche. Sans assez
     de témoins (panne, vide), repli sur l'ancienne référence (fond de la même recherche, autres
     identités), dit au journal.
     Une découpe plus proche, en moyenne, du groupe retenu d'un autre sujet est retirée.
  7. Ancres : le membre le plus NET du groupe (médoïde corrigé : central dans le groupe et le moins
     semblable à ce qui n'est pas le sujet — une découpe où le sujet touche un autre personnage perd),
     plus le plus net d'un AUTRE domaine (corps entier préféré, pas exigé), écrites en PNG RGBA sous
     `cache_dir/<sujet>/`. Le `score` des retenues est cette netteté.
  7 bis. Épreuve des ancres : `meme_individu(ancre_1, ancre_2, nature_en)` injecté (vision locale par
     défaut, `meme_individu_par_defaut`). Table de décision :
       - tête distincte des témoins (ou repli sans témoins) : « individus différents » → catégorie ;
         « même individu » ou « non évaluée » (juge absent, None, panne) → établi ;
       - tête indistincte des témoins : « individus différents » → catégorie ; « même individu » →
         établi (la nature désigne déjà cette identité, les témoins n'étaient pas des étrangers) ;
         « non évaluée » → l'ancienne référence décide comme avant les témoins (tenue → établi, non
         tenue → non établi, jamais catégorie).
     `categorie=true` n'est JAMAIS posé par la statistique seule : il exige un « individus différents ».
  8. Attributs : seulement par la vision injectée `decrire(ancres, nature_en)` ; sans elle,
     `source: "non_evalue"` — jamais d'attribut inventé.
  Sans accord : `etabli=false` et la raison précise ; l'appelant pose la question à l'utilisateur.
  Catégorie (`etabli=false`, `categorie=true`) : deux sources indépendantes montrent des individus
  différents (banc du 21/11/2026 : « exploratrice polaire » = quinze personnes différentes en parka) ;
  l'appelant traite le sujet comme générique.

LOI DU HASARD (21/11/2026). Une identité existe si des sources indépendantes montrent le MÊME individu,
et si les images trouvées avec le NOM s'accordent davantage entre elles que des images quelconques de
la même NATURE. L'ancien « fond » était le reste de la même recherche : d'autres images du même nom.
Quand toute la recherche concordait (Astérix : huit dessins isolés et des vues de groupe du village),
le test concluait au hasard (silhouette 0,07) ; quand des inconnus en tenue semblable se ressemblaient
plus qu'au décor, il concluait à une identité.

Pourquoi des règles relatives seulement : DINOv2 sépare mieux deux personnages d'une même série que
CLIP, mais ses similarités absolues se chevauchent (mesuré le 15/11 : Sharko réel contre Sharko réel
0,56, Zig contre Sharko 0,48 à 0,66). Un seuil fixe accepterait l'un et refuserait l'autre ; un rang
(« voisins mutuels »), une majorité de sources et une comparaison de moyennes ne dépendent pas de
l'échelle.

Tout appel de modèle ou de réseau est injectable (`chercher`, `telecharger`, `decouper`, `embarquer`,
`scorer_texte`, `decrire`, `meme_individu`) : les tests tournent sur des images synthétiques, sans
poids ni réseau. Les témoins passent par les mêmes `chercher`, `telecharger`, `decouper`, `embarquer`.

CLI : `--contrat <json> --cache <dossier> [--journal <dossier>]` imprime UNE ligne JSON (le dossier
`aurora.identite-visuelle.v1`) ; les traces vont sur stderr. Avec `--journal`, `identite.json` (le
dossier + le journal complet : requêtes, candidats, décisions, votes, domaines, ancres, temps) et
`planche_identite.png` (ancres et découpes retenues) y sont écrits.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import io
import json
import math
import os
import re
import sys
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

SCHEMA = "aurora.identite-visuelle.v1"
SCHEMA_CONTRAT = "aurora.lecture-demande.v2"

# Composante gardée comme découpe : au moins 4 % de la surface de l'image. Un personnage entier en
# occupe bien plus ; textes, signatures, éclats de détourage et figurants minuscules restent dessous.
PART_MIN_COMPOSANTE = 0.04
# Qui est qui : la nature retenue doit être au moins DEUX FOIS plus probable que la suivante (écart de
# logits CLIP ≥ ln 2). Un rapport de vraisemblance, indépendant de l'échelle des scores.
RAPPORT_CLIP_MIN = 2.0
# Une image de PLUSIEURS sujets n'est pas une découpe du sujet (rejeu du 21/11/2026, « Asterix ») : cinq
# affiches de foule (tout le village, des dizaines de personnages en une seule composante) formaient la
# composante soutenue par le plus de domaines ; la tête et les deux ancres étaient des foules, la référence
# dessinée un figurant. Loi : la découpe doit être plus probablement « un {nature} » que « plusieurs » ;
# celle dont la forme plurielle est au moins RAPPORT_CLIP_MIN fois plus probable (écart de logits CLIP
# ≥ ln 2, la même règle de vraisemblance que « qui est qui ») n'entre pas dans le vote. Textes faits du
# seul `nature_en` du contrat. Mesuré sur les 13 découpes réelles du rejeu (CLIP-L/14, CPU), écart
# « a group of several character » − « a single character » : les 5 foules +4,0 à +6,7, le duo de deux
# personnages côte à côte +3,5, les 7 dessins du sujet seul −3,0 à −3,9 — chaque camp à plus de 3 du
# seuil 0,69. Quatre autres formulations mesurées séparent aussi les deux camps, avec des marges plus
# étroites (« several », « many », « a crowd of many » : jusqu'à 0,3 du seuil). La piste géométrique
# (part de l'image couverte) n'a pas d'écart défendable : foules à 0,50 et 0,54, duo à 0,46, sujet
# seul jusqu'à 0,39 ; seules 2 foules sur 5 touchent les quatre bords. Elle n'est pas retenue.
TEXTE_UN_SUJET = "a single {nature}"
TEXTE_PLUSIEURS_SUJETS = "a group of several {nature}"
# Un accord : au moins 3 découpes venues d'au moins 2 domaines (deux images d'un même site ne sont pas
# deux témoins).
MIN_DECOUPES_GROUPE = 3
MIN_DOMAINES_GROUPE = 2
# Groupe ou hasard : silhouette de Rousseeuw sur les distances 1 − cos, (b − a) / max(a, b), avec a la
# distance moyenne interne du groupe et b sa distance moyenne au fond. Un rapport de distances, sans
# similarité absolue ; sous 0,25, Kaufman et Rousseeuw (1990) ne voient « aucune structure
# substantielle ». Mesuré le 15/11/2026 : Zig 0,52, Sharko 0,40 (groupes réels, fond fait de leurs
# propres images avec accessoires ou de personnages mêlés) ; six images sans rapport chaînées par le
# hasard 0,08. Une première règle « fond + 2 écarts-types » refusait Zig et Sharko : leur fond n'était
# pas du bruit mais eux-mêmes, et sa dispersion écrasait l'écart.
SILHOUETTE_MIN = 0.25
# Témoins de même nature (banc du 21/11/2026). Le « fond » d'une recherche par NOM est fait d'autres
# images du même nom : quand toute la recherche montre le sujet (huit dessins isolés d'Astérix plus des
# vues de groupe du village), le fond EST le sujet et la silhouette tombe à 0,07 — refus à tort. À
# l'inverse, quinze personnes différentes en parka se ressemblent plus entre elles qu'à cinq découpes de
# décor : « exploratrice polaire » passait pour une identité. Le vrai hasard, ce sont des images
# QUELCONQUES de la même nature, cherchées avec les seuls mots de nature du contrat, sans le nom.
#
# SILHOUETTE_MIN reste 0,25 face aux témoins, pour trois raisons. (1) C'est le cadre où l'indice de
# Rousseeuw a son sens propre : b est la distance à une AUTRE population (des individus quelconques de
# la nature), pas à un résidu de la même recherche ; « < 0,25 : aucune structure substantielle » est
# exactement l'hypothèse nulle à rejeter. (2) Les témoins de même nature sont une référence PLUS dure
# que l'ancien fond de logos et de décor (ils ressemblent davantage au sujet) : garder 0,25 n'assouplit
# rien. (3) Ils sont une référence plus JUSTE que le fond fait du sujet lui-même : le seuil n'a pas à
# être baissé pour accepter Astérix. Les tests de `test_identite_visuelle_temoins.py` le prouvent dans
# les deux sens : la même recherche concordante est refusée par l'ancien fond et établie par les
# témoins ; des images du nom aussi dispersées que les témoins ne sont PAS établies d'office.
#
# Une tête indistincte des témoins n'est pas pour autant une catégorie : un personnage très célèbre de
# nature étroite ramène ses propres images comme témoins (la recherche de sa seule nature le rend, lui).
# « Catégorie » ou « la nature désigne déjà le sujet » : seule l'épreuve des ancres les sépare, et la
# statistique seule ne pose jamais `categorie`.
#
# Au plus TEMOINS_PAR_SUJET témoins par sujet : la moitié de `max_par_sujet` (16), ce qui borne le coût
# ajouté (téléchargement + détourage BiRefNet ≈ 7 s par image sur CPU, mis en cache par contenu) à la
# moitié de celui des candidats, tout en donnant au moins 3 × 3 = 9 paires tête × témoins à la médiane.
# En dessous de MIN_TEMOINS témoins retenus (le même nombre qu'un groupe), la médiane serait l'avis d'une
# ou deux images : on retombe sur l'ancienne référence, et le journal dit pourquoi.
TEMOINS_PAR_SUJET = 8
MIN_TEMOINS = MIN_DECOUPES_GROUPE
REFERENCE_TEMOINS = "témoins de même nature"
# Épreuve des ancres : un groupe statistiquement réel peut être une CATÉGORIE (des personnes différentes
# habillées pareil). Deux ancres de domaines différents doivent montrer le MÊME individu. La vision locale
# vote VOTES_MEME_INDIVIDU fois (ordre des images alterné contre le biais de position), majorité stricte
# de TOUS les votes prévus : une panne est une abstention, jamais un « oui ».
VOTES_MEME_INDIVIDU = 3
EPREUVE_MEME = "meme_individu"
EPREUVE_DIFFERENTS = "individus_differents"
EPREUVE_NON_EVALUEE = "non_evaluee"
RAISON_CATEGORIE_TEMOINS = ("les images trouvées pour ce nom ne se distinguent pas d'images quelconques de "
                            "même nature : il ne désigne pas une identité visuelle propre")
RAISON_CATEGORIE_ANCRES = ("des sources indépendantes montrent des individus différents : ce nom désigne une "
                           "catégorie, pas une identité")
# BiRefNet travaille en 1024×1024 : au-delà, les pixels ne servent qu'à coûter de la mémoire.
COTE_MAX_IMAGE = 1024
# dHash 8×8 horizontal + 8×8 vertical = 128 bits, pris sur le contenu recadré (deux sujets posés sur des
# fonds blancs de tailles différentes sont comparés sur eux-mêmes). Mesuré le 15/11/2026 sur les images
# des tests : une copie rééchantillonnée, ré-encodée en JPEG q70 ou retournée diffère de 0 à 6 bits ;
# deux poses différentes du même personnage de 18 à 60 bits (médiane 33). Un seuil à 15 % (19 bits)
# fusionnait deux poses distinctes ; à 10 % (12 bits) les deux familles sont séparées. Doublon : au plus
# 10 % de bits différents ET mêmes proportions à 15 % près.
TAILLE_DHASH = 8
PART_BITS_DOUBLON = 0.10
TOLERANCE_PROPORTIONS = 0.15
# Vignette couleur 4×4 du contenu : une copie garde ses couleurs. Mesuré le 15/11/2026 (écart moyen sur
# 255) : copie rééchantillonnée 1,7, JPEG q70 1,6, miroir 0 ; deux personnages différents 35,6. La
# tolérance de 12 laisse place aux écarts de profil couleur d'un site miroir (tolérance de mesure, pas
# un critère d'identité).
COTE_VIGNETTE_COULEUR = 4
ECART_COULEUR_DOUBLON = 12.0
# Écart minimal au fond (sur 255) pour qu'un pixel compte comme contenu au recadrage : bruit JPEG exclu.
ECART_FOND_CONTENU = 24
TELECHARGEMENTS_PARALLELES = 8
RECHERCHES_PARALLELES = 3

_ICI = Path(__file__).resolve().parent
CACHE_PAR_DEFAUT = _ICI.parents[1] / ".aurora" / "identite"

Chercher = Callable[[str, int], list]
Telecharger = Callable[[str], Image.Image]
Decouper = Callable[[Image.Image], Image.Image]
Embarquer = Callable[[list], np.ndarray]
ScorerTexte = Callable[[list, list], np.ndarray]
Decrire = Callable[[list, str], dict]
MemeIndividu = Callable[[str, str, str], Any]


def _dire(message: str) -> None:
    print(f"[identite_visuelle] {message}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
#  Textes du contrat
# ---------------------------------------------------------------------------

def _texte(valeur: Any) -> str:
    return " ".join(str(valeur).split()) if valeur not in (None, "") else ""


def _normaliser(texte: str) -> str:
    """Forme de comparaison : casse, accents et espaces neutralisés (« Hyène » = « hyene »)."""
    decompose = unicodedata.normalize("NFKD", texte or "")
    return " ".join("".join(c for c in decompose if not unicodedata.combining(c)).casefold().split())


def _slug(nom: str) -> str:
    ascii_ = unicodedata.normalize("NFKD", nom or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", ascii_.lower()).strip("-") or "sujet"


def sujets_nommes(contrat: dict) -> list[int]:
    """Indices (dans le contrat) des sujets nommés : `nomme` vrai et un nom non vide."""
    sujets = contrat.get("sujets") if isinstance(contrat, dict) else None
    if not isinstance(sujets, list):
        return []
    return [i for i, s in enumerate(sujets)
            if isinstance(s, dict) and s.get("nomme") is True and _texte(s.get("nom"))]


def construire_requetes(contrat: dict, index: int) -> list[str]:
    """Requêtes d'un sujet, faites des SEULS mots du contrat.

    « {nom} {autres noms} » : le contexte de l'œuvre est donné par les autres noms de la même demande
    (Zig n'est cherché qu'avec Sharko) ; la requête n'est pas émise sans autre nom, car un nom seul
    apparie n'importe quel homonyme (mesuré le 04/09 sur Wikimedia). Puis « {nom} {nature_en} » et
    « {nom} {nature} ». Doublons retirés (casse et accents ignorés).
    """
    sujets = contrat.get("sujets") or []
    sujet = sujets[index]
    nom = _texte(sujet.get("nom"))
    autres: list[str] = []
    for j in sujets_nommes(contrat):
        autre = _texte(sujets[j].get("nom"))
        if j != index and autre and _normaliser(autre) != _normaliser(nom) \
                and _normaliser(autre) not in {_normaliser(a) for a in autres}:
            autres.append(autre)
    brutes: list[str] = []
    if autres:
        brutes.append(" ".join([nom, *autres]))
    for cle in ("nature_en", "nature"):
        nature = _texte(sujet.get(cle))
        if nature:
            brutes.append(f"{nom} {nature}")
    requetes: list[str] = []
    for requete in brutes:
        if _normaliser(requete) not in {_normaliser(r) for r in requetes}:
            requetes.append(requete)
    return requetes


def _contient_mots(texte: str, mots: str) -> bool:
    """`mots` (normalisés) apparaissent dans `texte` comme suite de mots entiers."""
    t, m = _normaliser(texte), _normaliser(mots)
    return bool(m) and re.search(rf"(?<![a-z0-9]){re.escape(m)}(?![a-z0-9])", t) is not None


def construire_requetes_temoins(contrat: dict, index: int) -> list[str]:
    """Requêtes TÉMOINS d'un sujet : ses seuls mots de nature (`nature_en`, puis `nature`), SANS le nom.

    Elles rendent des images quelconques de la même nature — le vrai hasard auquel comparer les images
    trouvées avec le nom. Une requête qui contiendrait le nom (nature recopiée du nom par le lecteur de
    demande) n'est pas un témoin : elle chercherait le sujet lui-même. Doublons retirés.
    """
    sujet = (contrat.get("sujets") or [])[index]
    nom = _texte(sujet.get("nom"))
    requetes: list[str] = []
    for cle in ("nature_en", "nature"):
        nature = _texte(sujet.get(cle))
        if not nature or (nom and _contient_mots(nature, nom)):
            continue
        if _normaliser(nature) not in {_normaliser(r) for r in requetes}:
            requetes.append(nature)
    return requetes


# ---------------------------------------------------------------------------
#  Images : fond blanc, carré, empreinte perceptuelle, domaine
# ---------------------------------------------------------------------------

def sur_blanc(image: Image.Image) -> Image.Image:
    """RGB ; la transparence posée sur blanc (sinon le décor caché sous l'alpha nul réapparaît)."""
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        fond = Image.new("RGB", rgba.size, (255, 255, 255))
        fond.paste(rgba, mask=rgba.getchannel("A"))
        return fond
    return image.convert("RGB")


def carre_blanc(image: Image.Image, marge: float = 0.06) -> Image.Image:
    """La découpe ENTIÈRE centrée dans un carré blanc.

    DINOv2 et CLIP redimensionnent au plus petit côté puis recadrent au centre : un personnage debout
    (proportions 1:2) perdait sa tête et ses pieds avant d'être comparé. Le carré garde la silhouette.
    """
    rgb = sur_blanc(image)
    cote = max(1, int(round(max(rgb.size) * (1.0 + 2.0 * marge))))
    toile = Image.new("RGB", (cote, cote), (255, 255, 255))
    toile.paste(rgb, ((cote - rgb.width) // 2, (cote - rgb.height) // 2))
    return toile


def _recadrer_contenu(image: Image.Image) -> Image.Image:
    """Recadre sur le contenu : le fond est la couleur médiane du bord, le contenu ce qui s'en écarte."""
    rgb = sur_blanc(image)
    a = np.asarray(rgb, dtype=np.int16)
    if a.shape[0] < 3 or a.shape[1] < 3:
        return rgb
    bord = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    fond = np.median(bord, axis=0)
    contenu = np.abs(a - fond).max(axis=2) > ECART_FOND_CONTENU
    if not contenu.any():
        return rgb
    ys, xs = np.nonzero(contenu)
    return rgb.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))


def empreinte_dhash(image: Image.Image, taille: int = TAILLE_DHASH) -> np.ndarray:
    """dHash horizontal + vertical (2·taille² bits) de l'image posée sur blanc, en niveaux de gris."""
    gris = sur_blanc(image).convert("L")
    h = np.asarray(gris.resize((taille + 1, taille), Image.Resampling.LANCZOS), dtype=np.int16)
    v = np.asarray(gris.resize((taille, taille + 1), Image.Resampling.LANCZOS), dtype=np.int16)
    return np.concatenate([(h[:, 1:] > h[:, :-1]).ravel(), (v[1:, :] > v[:-1, :]).ravel()])


def distance_empreintes(a: np.ndarray, b: np.ndarray) -> int:
    return int(np.count_nonzero(np.asarray(a) != np.asarray(b)))


@dataclass
class Signature:
    """Empreinte d'une image et de son miroir, avec les proportions et les couleurs grossières du contenu."""

    directe: np.ndarray
    miroir: np.ndarray
    proportions: float
    couleurs: np.ndarray
    couleurs_miroir: np.ndarray


def _vignette_couleurs(image: Image.Image) -> np.ndarray:
    return np.asarray(image.resize((COTE_VIGNETTE_COULEUR, COTE_VIGNETTE_COULEUR), Image.Resampling.BOX),
                      dtype=np.float32)


def signature_visuelle(image: Image.Image, recadrer: bool = True) -> Signature:
    contenu = _recadrer_contenu(image) if recadrer else sur_blanc(image)
    miroir = ImageOps.mirror(contenu)
    return Signature(empreinte_dhash(contenu), empreinte_dhash(miroir), contenu.width / max(1, contenu.height),
                     _vignette_couleurs(contenu), _vignette_couleurs(miroir))


def sont_doublons(a: Signature, b: Signature) -> bool:
    """Même image (copie, ré-encodage, changement d'échelle ou miroir) : proportions, gradients ET couleurs concordent.

    Le dHash ne voit que le signe des gradients en niveaux de gris : deux personnages DIFFÉRENTS dessinés
    dans des poses voisines peuvent le partager (mesuré le 15/11 : un violet et un turquoise à 12 bits
    sur 128, fusionnés à tort). Une copie garde ses couleurs : la vignette 4×4 en couleur, dans la même
    orientation que l'empreinte retenue, doit concorder aussi.
    """
    if abs(math.log(max(a.proportions, 1e-6) / max(b.proportions, 1e-6))) > math.log(1.0 + TOLERANCE_PROPORTIONS):
        return False
    limite = PART_BITS_DOUBLON * a.directe.size
    for empreinte, couleurs in ((b.directe, b.couleurs), (b.miroir, b.couleurs_miroir)):
        if distance_empreintes(a.directe, empreinte) <= limite and \
                float(np.mean(np.abs(a.couleurs - couleurs))) <= ECART_COULEUR_DOUBLON:
            return True
    return False


def domaine(url: str) -> str:
    """Domaine enregistrable approché d'une URL : un site compte une fois, quels que soient ses sous-domaines.

    Sans liste publique des suffixes (absente du venv), règle générale : les deux derniers labels,
    trois quand le dernier est un code pays à deux lettres précédé d'un label court (« co.uk »,
    « com.br »). `fr.pinterest.com` et `pinterest.com` sont donc une seule source.
    """
    hote = (urllib.parse.urlparse(url or "").hostname or "").lower().strip(".")
    if not hote:
        return ""
    if re.fullmatch(r"[0-9.]+", hote) or ":" in hote:
        return hote
    labels = hote.split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and len(labels[-2]) <= 3:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _normaliser_image(image: Image.Image) -> Image.Image:
    """Mode RGB/RGBA et plus grand côté borné à COTE_MAX_IMAGE (proportions gardées)."""
    image = ImageOps.exif_transpose(image) if hasattr(image, "getexif") else image
    possede_alpha = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
    image = image.convert("RGBA" if possede_alpha else "RGB")
    if max(image.size) > COTE_MAX_IMAGE:
        echelle = COTE_MAX_IMAGE / float(max(image.size))
        image = image.resize((max(1, round(image.width * echelle)), max(1, round(image.height * echelle))),
                             Image.Resampling.LANCZOS)
    return image


def _empreinte_pixels(image: Image.Image) -> str:
    h = hashlib.sha1()
    h.update(f"{image.mode}:{image.width}x{image.height}:".encode())
    h.update(image.tobytes())
    return h.hexdigest()[:16]


class _Partition:
    """Union-find minimal (regroupement des doublons et composantes du graphe d'accord)."""

    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def racine(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def unir(self, a: int, b: int) -> None:
        ra, rb = self.racine(a), self.racine(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)

    def groupes(self) -> list[list[int]]:
        par_racine: dict[int, list[int]] = {}
        for i in range(len(self.parent)):
            par_racine.setdefault(self.racine(i), []).append(i)
        return sorted(par_racine.values(), key=lambda g: g[0])


def regrouper_doublons(signatures: Sequence[Signature]) -> list[list[int]]:
    """Groupes d'indices des images qui sont des copies l'une de l'autre (transitif)."""
    partition = _Partition(len(signatures))
    for a in range(len(signatures)):
        for b in range(a + 1, len(signatures)):
            if sont_doublons(signatures[a], signatures[b]):
                partition.unir(a, b)
    return partition.groupes()


# ---------------------------------------------------------------------------
#  Découpes : composantes connexes du détourage
# ---------------------------------------------------------------------------

def decoupes_par_composantes(rgba: Image.Image, part_min: float = PART_MIN_COMPOSANTE) -> list[dict]:
    """Une découpe RGBA par composante connexe du masque d'au moins `part_min` de l'image.

    Deux personnages séparés sur une image de groupe deviennent deux découpes ; deux personnages qui
    se touchent restent une seule découpe mêlée (le vote d'accord la laisse de côté : elle n'a de
    jumeau ni d'un côté ni de l'autre). La frange semi-transparente d'un pixel autour de la
    composante est gardée (bord doux du détourage).
    """
    import cv2

    arr = np.asarray(rgba.convert("RGBA")).copy()
    alpha = arr[..., 3]
    hauteur, largeur = alpha.shape
    surface = float(hauteur * largeur)
    nombre, etiquettes, stats, _ = cv2.connectedComponentsWithStats((alpha > 127).astype(np.uint8), connectivity=8)
    noyau = np.ones((3, 3), np.uint8)
    decoupes: list[dict] = []
    for k in range(1, nombre):
        aire = int(stats[k, cv2.CC_STAT_AREA])
        if aire < part_min * surface:
            continue
        x, y, w, h = (int(v) for v in stats[k, :4])
        x0, y0 = max(0, x - 1), max(0, y - 1)
        x1, y1 = min(largeur, x + w + 1), min(hauteur, y + h + 1)
        zone = cv2.dilate((etiquettes[y0:y1, x0:x1] == k).astype(np.uint8), noyau) > 0
        morceau = arr[y0:y1, x0:x1].copy()
        morceau[..., 3] = np.where(zone, morceau[..., 3], 0)
        decoupes.append({
            "rgba": Image.fromarray(morceau, "RGBA"),
            "bbox": [x, y, w, h],
            "part": aire / surface,
            "bord": bool(x == 0 or y == 0 or x + w >= largeur or y + h >= hauteur),
        })
    decoupes.sort(key=lambda d: (d["bbox"][0], d["bbox"][1]))
    return decoupes


def evaluer_completude_decoupe(rgba: Image.Image, bord: bool) -> dict[str, Any]:
    """Évaluation géométrique universelle de complétude corporelle sur le canal alpha (> 127)."""
    import cv2

    arr = np.asarray(rgba.convert("RGBA"))
    alpha = arr[..., 3] > 127
    h_img, w_img = alpha.shape
    ys, xs = np.nonzero(alpha)
    if not len(ys):
        return {
            "corps_entier": False,
            "guillotine_bas": False,
            "guillotine_haut": False,
            "banniere_ou_logo": False,
            "score_completude": 0.0,
        }
    y_min, y_max = int(ys.min()), int(ys.max())
    x_min, x_max = int(xs.min()), int(xs.max())
    hauteur_active = max(1, y_max - y_min + 1)
    largeur_active = max(1, x_max - x_min + 1)
    sub = alpha[y_min:y_max + 1, x_min:x_max + 1]
    largeur_max_silhouette = max(1, int(sub.sum(axis=1).max()))

    guillotine_bas = False
    guillotine_haut = False
    banniere_ou_logo = False

    if h_img >= 96 and w_img >= 64 and hauteur_active >= 24:
        col_actives = sub.any(axis=0)
        y_bas = np.where(col_actives, (hauteur_active - 1) - np.argmax(sub[::-1, :], axis=0), -1)
        y_haut = np.where(col_actives, np.argmax(sub, axis=0), hauteur_active)

        bande_bas_h = min(3, hauteur_active)
        seuil_bande = max(6, int(round(0.08 * hauteur_active)))

        largeur_bande_bas = int(sub[hauteur_active - bande_bas_h:hauteur_active, :].any(axis=0).sum())
        cols_bas = np.where(col_actives & (y_bas >= hauteur_active - 1 - seuil_bande))[0]
        if (
            largeur_bande_bas > 0.52 * largeur_max_silhouette
            and len(cols_bas) >= 0.50 * largeur_max_silhouette
            and float(np.std(y_bas[cols_bas])) <= 0.025 * hauteur_active
        ):
            guillotine_bas = True

        largeur_bande_haut = int(sub[:bande_bas_h, :].any(axis=0).sum())
        cols_haut = np.where(col_actives & (y_haut <= seuil_bande))[0]
        if (
            largeur_bande_haut > 0.52 * largeur_max_silhouette
            and len(cols_haut) >= 0.50 * largeur_max_silhouette
            and float(np.std(y_haut[cols_haut])) <= 0.025 * hauteur_active
        ):
            guillotine_haut = True

    if h_img >= 96 and (largeur_active / float(hauteur_active)) > 2.4:
        nb_fg, _ = cv2.connectedComponents(sub.astype(np.uint8), connectivity=8)
        sous_composantes = max(0, int(nb_fg) - 1)
        padded = np.pad((~sub).astype(np.uint8), 1, constant_values=1)
        nb_bg, _ = cv2.connectedComponents(padded, connectivity=4)
        trous = max(0, int(nb_bg) - 2)
        taux_remplissage = float(sub.mean())
        if sous_composantes > 6 or trous >= 4 or (taux_remplissage < 0.55 and (sous_composantes + trous) >= 4):
            banniere_ou_logo = True

    corps_entier = bool((not bord) and (not guillotine_bas) and (not guillotine_haut) and (not banniere_ou_logo))
    if banniere_ou_logo:
        score = 0.05
    else:
        score = 1.0
        if bord:
            score -= 0.35
        if guillotine_bas:
            score -= 0.35
        if guillotine_haut:
            score -= 0.25
        ratio = largeur_active / float(hauteur_active)
        if ratio > 2.4 or ratio < 0.18:
            score -= 0.20
        if h_img >= 96 and not bord and (y_min < 2 or y_max > h_img - 3 or x_min < 2 or x_max > w_img - 3):
            score -= 0.02
        score = max(0.0, min(1.0, score))

    return {
        "corps_entier": corps_entier,
        "guillotine_bas": guillotine_bas,
        "guillotine_haut": guillotine_haut,
        "banniere_ou_logo": banniere_ou_logo,
        "score_completude": round(float(score), 4),
    }


# ---------------------------------------------------------------------------
#  Accord : graphe des k plus proches voisins mutuels
# ---------------------------------------------------------------------------

def k_voisins(n: int) -> int:
    """k du graphe d'accord : croît comme √n, et reste SÉLECTIF (k ≤ n − 2).

    Avec k = n − 1, chaque découpe aurait toutes les autres pour voisines : trois images quelconques
    formeraient un triangle « d'accord ». Le graphe doit pouvoir dire non.
    """
    return max(1, min(n - 2, int(round(math.sqrt(max(n, 1))))))


def graphe_accord(similarites: np.ndarray, k: int) -> tuple[list[list[int]], list[tuple[int, int]]]:
    """Composantes connexes et arêtes du graphe des k plus proches voisins MUTUELS.

    j est voisin de i si moins de k découpes sont STRICTEMENT plus proches de i : les ex aequo au rang k
    sont tous voisins (une similarité partout égale relie tout le monde, et le second temps du vote
    constate alors qu'il n'existe aucune paire non jumelle à qui comparer le groupe). Une arête exige
    la réciprocité : un intrus voit bien un plus proche voisin dans le groupe, mais les membres du
    groupe ont plus proche que lui.
    """
    n = int(similarites.shape[0])
    voisins: list[set[int]] = []
    for i in range(n):
        ligne = np.asarray(similarites[i], dtype=np.float64).copy()
        ligne[i] = -np.inf
        voisins.append({j for j in range(n) if j != i and int(np.count_nonzero(ligne > ligne[j])) < k})
    partition = _Partition(n)
    aretes: list[tuple[int, int]] = []
    for i in range(n):
        for j in sorted(voisins[i]):
            if j > i and i in voisins[j]:
                aretes.append((i, j))
                partition.unir(i, j)
    return partition.groupes(), aretes


def _moyenne(valeurs: np.ndarray) -> float | None:
    return float(np.mean(valeurs)) if np.size(valeurs) else None


def silhouette(similarite_interne: float, similarite_externe: float) -> float:
    """Silhouette de Rousseeuw exprimée depuis des similarités cosinus : (b − a) / max(a, b) sur 1 − cos.

    1 : le groupe est infiniment plus serré qu'avec l'extérieur ; 0 : aucune différence ; < 0 : plus
    proche de l'extérieur que de lui-même.
    """
    a, b = 1.0 - float(similarite_interne), 1.0 - float(similarite_externe)
    return (b - a) / max(a, b, 1e-9)


# ---------------------------------------------------------------------------
#  Fonctions par défaut (réseau, détourage, modèles) — toutes remplaçables
# ---------------------------------------------------------------------------

def _importer_voisin(nom: str):
    """Importe un module frère de python-services, que ce fichier soit lancé en script ou importé."""
    if str(_ICI) not in sys.path:
        sys.path.insert(0, str(_ICI))
    return __import__(nom)


def chercher_par_defaut(requete: str, limite: int) -> list[dict]:
    """Bing Images d'abord (avec appoint « full body png » sur requêtes courtes) ; Wikimedia et Openverse ensuite."""
    rvs = _importer_voisin("reference_visual_search")
    resultats: list[dict] = []
    vus: set[str] = set()

    def ajouter(candidat: dict, moteur: str) -> None:
        url = str(candidat.get("imageUrl") or "").strip()
        if url and url not in vus:
            vus.add(url)
            resultats.append({
                "imageUrl": url,
                "pageUrl": str(candidat.get("pageUrl") or ""),
                "thumbUrl": str(candidat.get("thumbUrl") or ""),
                "title": str(candidat.get("title") or ""),
                "engine": moteur,
            })

    principaux = list(rvs.search_bing_images(requete, limite) or [])
    mots = _texte(requete).split()
    full_body: list[dict] = []
    if 2 <= len(mots) < 4 and "full body" not in _normaliser(requete):
        try:
            full_body = list(rvs.search_bing_images(f"{requete} full body png", max(4, limite // 2)) or [])
        except Exception:  # noqa: BLE001 — l'appoint full body est purement opportuniste
            full_body = []

    if full_body:
        tete = min(3, len(principaux))
        for candidat in principaux[:tete]:
            ajouter(candidat, "bing-images")
        reste_p = principaux[tete:]
        idx_p, idx_f = 0, 0
        while idx_p < len(reste_p) or idx_f < len(full_body):
            for _ in range(2):
                if idx_p < len(reste_p):
                    ajouter(reste_p[idx_p], "bing-images")
                    idx_p += 1
            if idx_f < len(full_body):
                ajouter(full_body[idx_f], "bing-images:full-body")
                idx_f += 1
    else:
        for candidat in principaux:
            ajouter(candidat, "bing-images")

    if len(resultats) < limite:
        try:
            c4 = _importer_voisin("crawl4ai_search")
            for fournisseur, moteur in ((c4._images_wikimedia, "crawl4ai:wikimedia"),
                                        (c4._images_openverse, "crawl4ai:openverse")):
                try:
                    lignes = fournisseur(requete, limite) or []
                except Exception:  # noqa: BLE001 — une source morte n'en tue pas une autre
                    continue
                for ligne in lignes:
                    ajouter({"imageUrl": ligne.get("url"), "pageUrl": ligne.get("sourcePage"),
                             "thumbUrl": ligne.get("thumb"), "title": ligne.get("alt")}, moteur)
        except Exception:  # noqa: BLE001
            pass
    return resultats[:limite] if limite > 0 else resultats


def telecharger_par_defaut(url: str) -> Image.Image:
    """`reference_visual_search.download_image` : image raster décodée et vérifiée (≥ 64 px)."""
    rvs = _importer_voisin("reference_visual_search")
    reponse = rvs.download_image(url)
    if not reponse.get("ok"):
        raise RuntimeError(str(reponse.get("error") or "téléchargement refusé"))
    with Image.open(io.BytesIO(base64.b64decode(reponse["base64"]))) as image:
        image.load()
        return image.copy()


def _fils_cpu() -> int:
    """Fils de calcul CPU : `AURORA_IDENTITE_FILS`, sinon 8 au plus (d'autres agents partagent le poste)."""
    try:
        demande = int(os.environ.get("AURORA_IDENTITE_FILS") or 0)
    except ValueError:
        demande = 0
    return demande if demande > 0 else max(1, min(8, os.cpu_count() or 4))


class DecoupeurBiRefNet:
    """Détourage BiRefNet (`birefnet-general`, rembg) sur CPU, avec cache des masques par contenu.

    Forcé sur CPU (le GPU de 16 Go est partagé avec FLUX/TRELLIS) et borné en fils de calcul. Le masque
    est mis en cache sous `dossier_cache/<empreinte>.png` : un second run sur les mêmes images ne
    repaie pas le détourage. Un alpha déjà présent dans l'image (PNG transparent) est combiné au
    masque, comme dans `photo_rectifier`.
    """

    def __init__(self, dossier_cache: Path | None = None, modele: str = "birefnet-general",
                 fils: int | None = None) -> None:
        self.dossier_cache = Path(dossier_cache) if dossier_cache else None
        self.modele = modele
        self.fils = fils or _fils_cpu()
        self._session = None
        self.appels = 0
        self.depuis_cache = 0

    def _ouvrir(self):
        if self._session is None:
            import onnxruntime as ort

            options = ort.SessionOptions()
            options.intra_op_num_threads = self.fils
            options.inter_op_num_threads = 1
            # Mesuré le 15/11/2026 sur ce poste (une image, 8 fils) : 13,6 Go de mémoire résidente avec
            # l'arène CPU d'onnxruntime, 7,4 Go sans, pour 7,6 s par image au lieu de 6,4 s. Le poste
            # (30 Go, partagé, déjà gelé) passe avant les 20 % de temps.
            options.enable_cpu_mem_arena = False
            options.enable_mem_pattern = False
            try:
                from rembg.sessions import sessions_class

                classe = next((c for c in sessions_class if c.name() == self.modele), None)
                if classe is None:
                    raise RuntimeError(f"session rembg inconnue : {self.modele}")
                self._session = classe(self.modele, options, providers=["CPUExecutionProvider"])
            except ImportError:
                import rembg

                self._session = rembg.new_session(self.modele, providers=["CPUExecutionProvider"])
        return self._session

    def __call__(self, image: Image.Image) -> Image.Image:
        rgb = sur_blanc(image)
        cle = f"{_empreinte_pixels(rgb)}_{self.modele}"
        chemin = self.dossier_cache / f"{cle}.png" if self.dossier_cache else None
        alpha = None
        if chemin is not None and chemin.is_file():
            try:
                with Image.open(chemin) as cache:
                    alpha = cache.convert("L").copy()
                if alpha.size != rgb.size:
                    alpha = None
                else:
                    self.depuis_cache += 1
            except Exception:  # noqa: BLE001 — cache abîmé : on recalcule
                alpha = None
        if alpha is None:
            import rembg

            alpha = rembg.remove(rgb, session=self._ouvrir()).convert("RGBA").getchannel("A")
            self.appels += 1
            if chemin is not None:
                chemin.parent.mkdir(parents=True, exist_ok=True)
                provisoire = chemin.with_suffix(".tmp.png")
                alpha.save(provisoire)
                os.replace(provisoire, chemin)
        if image.mode == "RGBA":
            existant = np.asarray(image.getchannel("A"))
            transparent = float((existant < 25).mean())
            if 0.02 <= transparent <= 0.95:
                alpha = Image.fromarray(np.minimum(np.asarray(alpha), existant))
        sortie = rgb.convert("RGBA")
        sortie.putalpha(alpha)
        return sortie

    def fermer(self) -> None:
        """Rend la mémoire de la session ONNX (≈ 1 Go de poids, plus les activations 1024²)."""
        self._session = None
        import gc

        gc.collect()


def embarquer_par_defaut(images: list) -> np.ndarray:
    return _importer_voisin("modeles_locaux").embed_images(images)


def scorer_texte_par_defaut(images: list, textes: list) -> np.ndarray:
    return _importer_voisin("modeles_locaux").clip_text_image_scores(images, textes)


_STYLES_ORIGINE = {"cel_2d", "cgi_3d", "photo", "figurine"}

# Délais de la vision locale. Rejeu du 21/11/2026 : les trois votes de l'épreuve des ancres ont expiré à
# 90 s (« read timeout=90 ») — le modèle de vision met plus de 90 s à se charger à froid quand un autre
# modèle tient la carte, et chaque vote repayait l'attente : 4 min 30 perdues pour « non évaluée ».
# Le PREMIER appel paie le chargement : DELAI_VISION_FROID_S = le temps qu'Ollama met à rendre la carte
# (`memoire_gpu.ATTENTE_MAX_S`, 90 s mesurées pour décharger un modèle de 13 Go) plus le double des 90 s
# mesurées insuffisantes pour le chargement lui-même. Une fois qu'une réponse est revenue, le modèle est
# chaud : DELAI_VISION_CHAUD_S garde les 90 s d'avant (une réponse à deux images prend quelques
# secondes). Si l'appel à froid expire, les votes suivants ne sont pas lancés : le modèle n'est pas venu
# dans le délai de chargement, attendre davantage ne ferait que bloquer la génération. Une expiration
# est un vote nul, jamais un « oui ». NB : `vlm_judge.ask_vlm` reprend lui-même UNE fois une expiration ;
# le pire cas d'un appel est donc deux fois son délai.
DELAI_VISION_FROID_S = 270.0
DELAI_VISION_CHAUD_S = 90.0


def _est_une_expiration(exc: BaseException) -> bool:
    texte = f"{type(exc).__name__} {exc}".casefold()
    return isinstance(exc, TimeoutError) or "timeout" in texte or "timed out" in texte


def _demander_vision(images: list[str], question: str, delai: float) -> Any:
    """`vlm_judge.ask_vlm` par `memoire_gpu.avec_reprise` : une panne de mémoire graphique (ou une erreur
    5xx du serveur) fait rendre la mémoire des autres programmes, puis recommence UNE fois. Le reste remonte."""
    vlm_judge = _importer_voisin("vlm_judge")

    def appel() -> Any:
        return vlm_judge.ask_vlm(images, question, timeout=delai)

    try:
        memoire_gpu = _importer_voisin("memoire_gpu")
    except Exception:  # noqa: BLE001 — sans le module, l'appel direct (aucune reprise)
        return appel()
    return memoire_gpu.avec_reprise(appel, dire=_dire)


def decrire_par_defaut(ancres: list[str], nature_en: str, *, cache_dir: Path | None = None) -> dict:
    """Description factuelle des ancres par VLM local (`vlm_judge.ask_vlm`), avec cache JSON sous `_attributs`."""
    valides = [str(Path(a).resolve()) for a in (ancres or []) if a and Path(a).is_file()][:4]
    if not valides:
        raise RuntimeError("aucune ancre lisible pour décrire le sujet")
    racine_cache = Path(cache_dir) if cache_dir is not None else (
        Path(valides[0]).parents[1] if len(Path(valides[0]).parents) >= 2 else CACHE_PAR_DEFAUT
    )
    attr_dir = racine_cache / "_attributs"
    attr_dir.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1()
    h.update((nature_en or "").encode("utf-8"))
    for p in valides:
        st = Path(p).stat()
        h.update(f"|{p}:{st.st_size}:{st.st_mtime_ns}".encode("utf-8"))
    cle = h.hexdigest()[:20]
    cache_json = attr_dir / f"{cle}.json"
    if cache_json.is_file():
        try:
            lu = json.loads(cache_json.read_text(encoding="utf-8"))
            if isinstance(lu, dict):
                return lu
        except Exception:  # noqa: BLE001 — cache corrompu : on recalcule
            pass

    images_vlm: list[str] = []
    for idx, p in enumerate(valides):
        try:
            with Image.open(p) as im:
                if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                    cible = attr_dir / f"{cle}_{idx}_blanc.png"
                    if not cible.is_file():
                        sur_blanc(im).save(cible, format="PNG")
                    images_vlm.append(str(cible))
                else:
                    images_vlm.append(p)
        except Exception:  # noqa: BLE001
            images_vlm.append(p)

    question = (
        f"Observe carefully these reference anchor image(s) of a subject ({nature_en or 'subject'}). "
        "Reply STRICTLY in JSON with factual visual properties ONLY (never invent unseen details):\n"
        '{"plan_du_corps": "...", "vetements": "...", "couleurs": ["..."], '
        '"style_origine": "cel_2d"|"cgi_3d"|"photo"|"figurine"|null}\n'
        "- plan_du_corps: short factual anatomy/body plan (e.g., bipedal anthropomorphic character, quadruped animal, tower)\n"
        "- vetements: factual clothing/accessories visible on the anchors, or \"none\"\n"
        "- couleurs: list of dominant visible colors\n"
        "- style_origine: rendering medium of these anchor images: cel_2d (2D cartoon/drawn), cgi_3d (3D CGI render), "
        "photo (real photograph), figurine (physical toy/figurine), or null if unclear."
    )
    # appel unique : il paie le chargement du modèle s'il est froid
    brut = _demander_vision(images_vlm, question, DELAI_VISION_FROID_S)
    if not isinstance(brut, dict):
        raise RuntimeError("réponse VLM invalide pour les attributs")
    style_val = brut.get("style_origine")
    style_norm = style_val.strip() if isinstance(style_val, str) and style_val.strip() in _STYLES_ORIGINE else None
    couleurs = brut.get("couleurs")
    resultat = {
        "plan_du_corps": brut["plan_du_corps"].strip() if isinstance(brut.get("plan_du_corps"), str) and brut["plan_du_corps"].strip() else None,
        "vetements": brut["vetements"].strip() if isinstance(brut.get("vetements"), str) and brut["vetements"].strip() else None,
        "couleurs": [str(c).strip() for c in couleurs if str(c).strip()] if isinstance(couleurs, list) else [],
        "style_origine": style_norm,
    }
    tmp_json = cache_json.with_suffix(".tmp.json")
    tmp_json.write_text(json.dumps(resultat, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_json, cache_json)
    return resultat


_QUESTION_MEME_INDIVIDU = (
    "Image 1 and image 2 each show a {nature}. Question: do they show the SAME individual (the same specific "
    "person, the same specific character, the same specific object), and not merely two different individuals "
    "of the same kind, type or outfit? A different drawing style, pose, angle or lighting of one individual is "
    "still the same individual. A physical subject can change over time: damage, repair, growth, clothing, "
    "renovation and changes to its surroundings are compatible with the same identity. Separate photographs "
    "are not separate individuals. Compare stable identifying features visible in both images. "
    "Use false only for positive evidence of a distinct identity, never for a different state or an "
    "unobservable feature. Use null if the evidence cannot distinguish identity from state or viewpoint.\n"
    'Reply STRICTLY in JSON: {{"meme_individu": true | false | null, '
    '"fondement": "same_identity" | "distinct_identity" | "state_or_view_only" | "insufficient", '
    '"justification": "..."}}.'
)


def _lire_vote_meme_individu(reponse: Any) -> bool | None:
    """Le vote d'une réponse de vision : un booléen JSON (ou son écriture littérale), sinon None."""
    if not isinstance(reponse, dict):
        return None
    valeur = reponse.get("meme_individu")
    fondement = reponse.get("fondement")
    if isinstance(valeur, str) and valeur.strip().casefold() in ("true", "false"):
        valeur = valeur.strip().casefold() == "true"
    if not isinstance(valeur, (bool, np.bool_)):
        return None
    if valeur:
        return True if fondement in (None, "same_identity") else None
    return False if fondement == "distinct_identity" else None


def majorite_stricte(votes: Sequence[bool | None]) -> bool | None:
    """Décision d'une épreuve : vrai (ou faux) seulement si PLUS DE LA MOITIÉ de tous les votes le disent.

    Un vote None (panne, réponse illisible, « je ne sais pas ») compte comme une abstention : il ne
    rejoint jamais un camp, et trop d'abstentions rendent None.
    """
    n = len(votes)
    if not n:
        return None
    oui = sum(1 for v in votes if v is True)
    non = sum(1 for v in votes if v is False)
    if 2 * oui > n:
        return True
    if 2 * non > n:
        return False
    return None


def meme_individu_par_defaut(chemin_a: str, chemin_b: str, nature_en: str, *, cache_dir: Path | None = None,
                             votes: list | None = None) -> bool | None:
    """Ces deux ancres montrent-elles le MÊME individu ? Vision locale (`vlm_judge.ask_vlm`), plusieurs votes.

    Construit comme `decrire_par_defaut` (images posées sur blanc, cache JSON sous `_epreuves`), avec la
    même prudence : toute panne rend None, jamais True. `VOTES_MEME_INDIVIDU` votes, ordre des images
    alterné ; décision par `majorite_stricte`. Les votes bruts sont ajoutés à `votes` si la liste est
    donnée (l'appelant les écrit au journal). Seule une décision (vrai ou faux) est mise en cache.
    """
    def noter(bruts: list) -> None:
        if votes is not None:
            votes.extend(bruts)

    try:
        chemins = [Path(chemin_a).resolve(), Path(chemin_b).resolve()]
        if not all(p.is_file() for p in chemins):
            noter([{"vote": None, "erreur": "ancre illisible : " + ", ".join(str(p) for p in chemins)}])
            return None
        racine = Path(cache_dir) if cache_dir is not None else (
            chemins[0].parents[1] if len(chemins[0].parents) >= 2 else CACHE_PAR_DEFAUT)
        dossier = racine / "_epreuves"
        dossier.mkdir(parents=True, exist_ok=True)
        question = _QUESTION_MEME_INDIVIDU.format(nature=nature_en or "subject")
        h = hashlib.sha1()
        h.update(f"{question}|{VOTES_MEME_INDIVIDU}".encode("utf-8"))
        for p in chemins:
            st = p.stat()
            h.update(f"|{p}:{st.st_size}:{st.st_mtime_ns}".encode("utf-8"))
        cle = h.hexdigest()[:20]
        cache_json = dossier / f"{cle}.json"
        if cache_json.is_file():
            try:
                lu = json.loads(cache_json.read_text(encoding="utf-8"))
                if isinstance(lu, dict) and isinstance(lu.get("decision"), bool):
                    noter([dict(v, cache=True) for v in lu.get("votes") or []])
                    return lu["decision"]
            except Exception:  # noqa: BLE001 — cache corrompu : on revote
                pass
        images: list[str] = []
        for rang, p in enumerate(chemins):
            with Image.open(p) as im:
                cible = dossier / f"{cle}_{rang}_blanc.png"
                if not cible.is_file():
                    sur_blanc(im).save(cible, format="PNG")
            images.append(str(cible))
    except Exception as exc:  # noqa: BLE001 — préparation impossible : non évalué
        noter([{"vote": None, "erreur": f"{type(exc).__name__}: {exc}"[:300]}])
        return None
    bruts: list[dict] = []
    chaud = False        # une réponse est revenue : le modèle est chargé, le délai court suffit
    abandon = None
    for k in range(VOTES_MEME_INDIVIDU):
        ordre = "AB" if k % 2 == 0 else "BA"
        paire = images if ordre == "AB" else images[::-1]
        delai = DELAI_VISION_CHAUD_S if chaud else DELAI_VISION_FROID_S
        if abandon:
            bruts.append({"ordre": ordre, "vote": None, "delai_s": None, "erreur": abandon})
            continue
        try:
            reponse = _demander_vision(list(paire), question, delai)
            chaud = True
            bruts.append({"ordre": ordre, "vote": _lire_vote_meme_individu(reponse), "delai_s": delai,
                          "reponse": _json_propre(reponse) if isinstance(reponse, dict) else str(reponse)[:300]})
        except Exception as exc:  # noqa: BLE001 — un vote en panne (expiration comprise) est une abstention
            bruts.append({"ordre": ordre, "vote": None, "delai_s": delai,
                          "erreur": f"{type(exc).__name__}: {exc}"[:300]})
            if not chaud and _est_une_expiration(exc):
                abandon = (f"non lancé : le modèle de vision n'a pas répondu dans le délai de chargement "
                           f"({delai:g} s)")
    decision = majorite_stricte([v["vote"] for v in bruts])
    noter(bruts)
    if decision is not None:
        try:
            provisoire = cache_json.with_suffix(".tmp.json")
            provisoire.write_text(json.dumps({"decision": decision, "votes": bruts}, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
            os.replace(provisoire, cache_json)
        except OSError:
            pass
    return decision


# ---------------------------------------------------------------------------
#  Structures de travail
# ---------------------------------------------------------------------------

@dataclass
class Candidat:
    url: str
    page: str
    miniature: str
    moteur: str
    titre: str
    requetes: list[str] = field(default_factory=list)


@dataclass
class Copie:
    """Une image téléchargée depuis UNE adresse."""

    url: str
    page: str
    domaine: str
    moteur: str
    via: str
    image: Image.Image
    titre: str = ""
    requetes: set[str] = field(default_factory=set)
    sujets: set[int] = field(default_factory=set)


@dataclass
class ImageSource:
    """Une image après fusion de ses copies : un miroir compte une fois."""

    id: str
    image: Image.Image
    copies: list[Copie]

    @property
    def representant(self) -> Copie:
        return self.copies[0]

    @property
    def domaine(self) -> str:
        return self.representant.domaine


@dataclass
class Noeud:
    """Une découpe (après fusion des découpes identiques venues d'images différentes)."""

    id: str
    rgba: Image.Image
    image_id: str
    bbox: list[int]
    part: float
    bord: bool
    domaine: str
    source_url: str
    page: str
    images: list[str] = field(default_factory=list)
    domaines_miroirs: list[str] = field(default_factory=list)
    sujet: int | None = None
    candidats_partages: list[int] = field(default_factory=list)
    decision: str = ""
    scores_texte: dict[str, float] = field(default_factory=dict)
    corps_entier: bool = True
    guillotine_bas: bool = False
    guillotine_haut: bool = False
    banniere_ou_logo: bool = False
    score_completude: float = 1.0
    pluriel: bool = False
    ecart_pluriel: float | None = None
    sujet_pressenti: int | None = None


def _attributs_non_evalues() -> dict:
    return {"plan_du_corps": None, "vetements": None, "couleurs": [], "style_origine": None, "source": "non_evalue"}


def _normaliser_attributs(brut: Any) -> dict:
    """Ne garde que les champs du schéma ; rien n'est complété ni deviné."""
    if not isinstance(brut, dict):
        return _attributs_non_evalues()
    sortie = _attributs_non_evalues()
    for cle in ("plan_du_corps", "vetements", "style_origine"):
        valeur = brut.get(cle)
        sortie[cle] = valeur.strip() if isinstance(valeur, str) and valeur.strip() else None
    couleurs = brut.get("couleurs")
    sortie["couleurs"] = [str(c).strip() for c in couleurs if str(c).strip()] if isinstance(couleurs, list) else []
    sortie["source"] = "vision"
    return sortie


def _arrondi(valeur: float | None, chiffres: int = 4) -> float | None:
    return None if valeur is None else round(float(valeur), chiffres)


# ---------------------------------------------------------------------------
#  Étapes
# ---------------------------------------------------------------------------

def _rechercher(requetes: dict[int, list[str]], chercher: Chercher, limite: int,
                journal: dict) -> dict[int, list[Candidat]]:
    """Chaque requête distincte une fois ; candidats d'un sujet entrelacés requête par requête (rang d'abord)."""
    distinctes: dict[str, str] = {}
    for liste in requetes.values():
        for requete in liste:
            distinctes.setdefault(_normaliser(requete), requete)

    def lancer(requete: str) -> tuple[str, list, float, str | None]:
        debut = time.monotonic()
        try:
            return requete, list(chercher(requete, limite) or []), time.monotonic() - debut, None
        except Exception as exc:  # noqa: BLE001 — une requête morte est notée, pas fatale
            return requete, [], time.monotonic() - debut, f"{type(exc).__name__}: {exc}"[:240]

    with ThreadPoolExecutor(max_workers=RECHERCHES_PARALLELES) as pool:
        reponses = {r[0]: r for r in pool.map(lancer, list(distinctes.values()))}
    for requete, resultats, duree, erreur in reponses.values():
        moteurs: dict[str, int] = {}
        for r in resultats:
            moteurs[str(r.get("engine") or "?")] = moteurs.get(str(r.get("engine") or "?"), 0) + 1
        journal["requetes"].append({"requete": requete, "resultats": len(resultats), "moteurs": moteurs,
                                    "duree_s": round(duree, 2), "erreur": erreur})

    candidats: dict[int, list[Candidat]] = {}
    for index, liste in requetes.items():
        par_requete = [reponses[distinctes[_normaliser(r)]][1] for r in liste]
        ordre: list[Candidat] = []
        par_url: dict[str, Candidat] = {}
        for rang in range(max((len(p) for p in par_requete), default=0)):
            for requete, resultats in zip(liste, par_requete):
                if rang >= len(resultats):
                    continue
                brut = resultats[rang]
                url = str(brut.get("imageUrl") or "").strip()
                if not url:
                    continue
                if url in par_url:
                    if requete not in par_url[url].requetes:
                        par_url[url].requetes.append(requete)
                    continue
                candidat = Candidat(url=url, page=str(brut.get("pageUrl") or ""),
                                    miniature=str(brut.get("thumbUrl") or ""),
                                    moteur=str(brut.get("engine") or ""), titre=str(brut.get("title") or "")[:160],
                                    requetes=[requete])
                par_url[url] = candidat
                ordre.append(candidat)
        candidats[index] = ordre
    return candidats


def _telecharger(candidats: dict[int, list[Candidat]], telecharger: Telecharger, dossier_images: Path,
                 max_par_sujet: int, journal: dict) -> list[Copie]:
    """Au plus `max_par_sujet` images réussies par sujet ; une image déjà obtenue pour un autre sujet compte aussi."""
    tentes: dict[str, Copie | str] = {}

    def un(candidat: Candidat) -> tuple[Candidat, Copie | str, bool]:
        chemin = dossier_images / f"{hashlib.sha1(candidat.url.encode('utf-8')).hexdigest()[:24]}.png"
        if chemin.is_file():
            try:
                with Image.open(chemin) as cache:
                    image = _normaliser_image(cache.copy())
                return candidat, Copie(candidat.url, candidat.page, domaine(candidat.page or candidat.url),
                                       candidat.moteur, "cache", image, titre=candidat.titre), True
            except Exception:  # noqa: BLE001 — cache illisible : on retélécharge
                pass
        erreurs: list[str] = []
        for adresse, via in ((candidat.url, "original"), (candidat.miniature, "miniature")):
            if not adresse or (via == "miniature" and adresse == candidat.url):
                continue
            try:
                image = telecharger(adresse)
                if image is None:
                    raise RuntimeError("aucune image rendue")
                image = _normaliser_image(image)
                if min(image.size) < 64:
                    raise RuntimeError(f"image trop petite {image.size}")
            except Exception as exc:  # noqa: BLE001 — l'échec est noté, on essaie la miniature
                erreurs.append(f"{via}: {type(exc).__name__}: {exc}"[:200])
                continue
            try:
                dossier_images.mkdir(parents=True, exist_ok=True)
                provisoire = chemin.with_suffix(".tmp.png")
                image.save(provisoire, format="PNG", compress_level=1)
                os.replace(provisoire, chemin)
            except OSError:
                pass
            return candidat, Copie(candidat.url, candidat.page, domaine(candidat.page or candidat.url),
                                   candidat.moteur, via, image, titre=candidat.titre), False
        return candidat, " | ".join(erreurs) or "aucune adresse", False

    for index, liste in candidats.items():
        reussis = 0
        essais = 0
        position = 0
        while reussis < max_par_sujet and position < len(liste) and essais < 3 * max_par_sujet:
            lot: list[Candidat] = []
            while position < len(liste) and len(lot) < max_par_sujet - reussis:
                candidat = liste[position]
                position += 1
                deja = tentes.get(candidat.url)
                if isinstance(deja, Copie):
                    deja.sujets.add(index)
                    deja.requetes.update(candidat.requetes)
                    reussis += 1
                    if reussis >= max_par_sujet:
                        break
                elif deja is None:
                    lot.append(candidat)
            if not lot:
                continue
            essais += len(lot)
            with ThreadPoolExecutor(max_workers=TELECHARGEMENTS_PARALLELES) as pool:
                for candidat, issue, depuis_cache in pool.map(un, lot):
                    tentes[candidat.url] = issue
                    entree = {"url": candidat.url, "page": candidat.page, "domaine": domaine(candidat.page or candidat.url),
                              "moteur": candidat.moteur, "requetes": list(candidat.requetes), "sujet": index}
                    if isinstance(issue, Copie):
                        issue.sujets.add(index)
                        issue.requetes.update(candidat.requetes)
                        reussis += 1
                        entree.update({"ok": True, "via": issue.via, "taille": list(issue.image.size),
                                       "cache": depuis_cache})
                    else:
                        entree.update({"ok": False, "erreur": issue})
                    journal["telechargements"].append(entree)
    return [c for c in tentes.values() if isinstance(c, Copie)]


def _fusionner_images(copies: list[Copie], journal: dict) -> list[ImageSource]:
    """Les copies d'une même image (miroirs) deviennent UNE image ; la plus grande la représente."""
    signatures = [signature_visuelle(c.image, recadrer=True) for c in copies]
    sources: list[ImageSource] = []
    for groupe in regrouper_doublons(signatures):
        membres = sorted((copies[i] for i in groupe), key=lambda c: -(c.image.width * c.image.height))
        source = ImageSource(id=_empreinte_pixels(membres[0].image), image=membres[0].image, copies=membres)
        sources.append(source)
        if len(membres) > 1:
            journal["doublons_images"].append({
                "image": source.id, "representant": membres[0].url,
                "copies": [{"url": c.url, "domaine": c.domaine} for c in membres],
            })
    return sources


def _decouper_images(sources: list[ImageSource], decouper: Decouper, journal: dict) -> list[Noeud]:
    """Détourage puis composantes ; puis fusion des découpes identiques venues d'images différentes."""
    brutes: list[tuple[ImageSource, dict]] = []
    for source in sources:
        try:
            rgba = decouper(source.image)
            if rgba is None or rgba.size != source.image.size:
                raise RuntimeError("le détourage n'a pas rendu une image de même taille")
        except Exception as exc:  # noqa: BLE001 — une image non détourable n'arrête pas les autres
            journal["decoupes_erreurs"].append({"image": source.id, "url": source.representant.url,
                                                "erreur": f"{type(exc).__name__}: {exc}"[:240]})
            continue
        for morceau in decoupes_par_composantes(rgba):
            brutes.append((source, morceau))
    signatures = [signature_visuelle(m["rgba"], recadrer=False) for _, m in brutes]
    noeuds: list[Noeud] = []
    for groupe in regrouper_doublons(signatures):
        membres = sorted(groupe, key=lambda i: -(brutes[i][1]["rgba"].width * brutes[i][1]["rgba"].height))
        source, morceau = brutes[membres[0]]
        comp = evaluer_completude_decoupe(morceau["rgba"], bool(morceau["bord"]))
        noeud = Noeud(id=_empreinte_pixels(morceau["rgba"]), rgba=morceau["rgba"], image_id=source.id,
                      bbox=morceau["bbox"], part=float(morceau["part"]), bord=bool(morceau["bord"]),
                      domaine=source.domaine, source_url=source.representant.url, page=source.representant.page,
                      images=sorted({brutes[i][0].id for i in membres}),
                      domaines_miroirs=sorted({c.domaine for i in membres for c in brutes[i][0].copies}),
                      corps_entier=bool(comp["corps_entier"]),
                      guillotine_bas=bool(comp["guillotine_bas"]),
                      guillotine_haut=bool(comp["guillotine_haut"]),
                      banniere_ou_logo=bool(comp["banniere_ou_logo"]),
                      score_completude=float(comp["score_completude"]))
        noeuds.append(noeud)
        if len(membres) > 1:
            journal["doublons_decoupes"].append({"decoupe": noeud.id, "images": noeud.images,
                                                 "domaines": noeud.domaines_miroirs})
    return noeuds


_DISTRACTEURS_LOGO = ("text logo title typography banner", "website user interface screenshot button")


def _attribuer(noeuds: list[Noeud], carres: list[Image.Image], contrat: dict, nommes: list[int],
               sources: dict[str, ImageSource], scorer_texte: ScorerTexte | None, journal: dict) -> None:
    """Qui est qui : chaque découpe va à la nature du contrat la plus probable, avec une marge.

    Les natures de TOUS les sujets du contrat (nommés ou non) sont candidates : une découpe de la
    nature d'un sujet non nommé n'entre dans le vote d'aucun sujet nommé. Si plusieurs sujets nommés
    partagent la nature gagnante, seuls ceux dont les requêtes ont trouvé l'image restent candidats,
    départagés par provenance exclusive (requête propre ou nom seul dans l'URL/page) ; s'il en reste
    plusieurs, la découpe est ambiguë et ne compte pour personne.
    """
    sujets = contrat.get("sujets") or []
    natures: list[str] = []
    sujets_par_nature: dict[str, list[int]] = {}
    for i, sujet in enumerate(sujets):
        nature = _texte(sujet.get("nature_en")) if isinstance(sujet, dict) else ""
        if not nature:
            continue
        cle = _normaliser(nature)
        if cle not in sujets_par_nature:
            sujets_par_nature[cle] = []
            natures.append(nature)
        sujets_par_nature[cle].append(i)
    journal["natures"] = natures
    nommes_set = set(nommes)
    filtre_logo = scorer_texte is None or scorer_texte is scorer_texte_par_defaut
    scorer = scorer_texte or scorer_texte_par_defaut
    seuil = math.log(RAPPORT_CLIP_MIN)

    def sujets_trouveurs(noeud: Noeud) -> set[int]:
        trouve: set[int] = set()
        for image_id in noeud.images:
            for copie in sources[image_id].copies:
                trouve |= copie.sujets
        return trouve

    def decider(noeud: Noeud, cle_nature: str) -> None:
        candidats = [i for i in sujets_par_nature.get(cle_nature, []) if i in nommes_set]
        if not candidats:
            noeud.decision = "nature d'un sujet non nommé"
            return
        if len(candidats) > 1:
            candidats_nature = list(candidats)
            trouveurs = sujets_trouveurs(noeud)
            reqs_norm = {
                _normaliser(r)
                for image_id in noeud.images
                for copie in sources[image_id].copies
                for r in copie.requetes
            }
            noms_cand = {i: _normaliser(_texte(sujets[i].get("nom"))) for i in candidats}
            propres: list[int] = []
            for i in candidats:
                if i not in trouveurs:
                    continue
                nom_i = noms_cand[i]
                if not nom_i:
                    continue
                reqs_propres_i = {
                    _normaliser(r)
                    for r in construire_requetes(contrat, i)
                    if nom_i in _normaliser(r)
                    and not any(
                        noms_cand[j]
                        and re.search(rf"(?<![a-z0-9]){re.escape(noms_cand[j])}(?![a-z0-9])", _normaliser(r))
                        for j in candidats if j != i
                    )
                }
                if reqs_norm & reqs_propres_i:
                    propres.append(i)
            textes_sources = [
                _normaliser(f"{copie.url} {copie.page} {copie.titre}")
                for image_id in noeud.images
                for copie in sources[image_id].copies
            ] or [_normaliser(f"{noeud.source_url} {noeud.page}")]
            occ: dict[int, int] = {}
            for i in candidats:
                nom_i = noms_cand[i]
                if not nom_i:
                    occ[i] = 0
                    continue
                motif_i = re.compile(rf"(?<![a-z0-9]){re.escape(nom_i)}(?![a-z0-9])")
                occ[i] = sum(len(motif_i.findall(t)) for t in textes_sources)
            max_occ = max(occ.values(), default=0)
            if max_occ > 0:
                dominants = [i for i, c in occ.items() if c == max_occ]
                if len(dominants) == 1 and (not propres or dominants[0] in propres):
                    candidats = dominants
                else:
                    candidats = dominants if len(dominants) > 1 else []
            else:
                if len(propres) == 1:
                    candidats = propres
                else:
                    candidats = [i for i in candidats if i in trouveurs]
                    if len(candidats) == 1 and not propres:
                        # Trouvée uniquement par une requête multi-noms (« Nom1 Nom2 ») sans mention propre :
                        # image d'œuvre/groupe partagée, non attribuable à un seul sujet de même nature.
                        candidats = []
        if len(candidats) == 1:
            noeud.sujet = candidats[0]
            noeud.decision = "attribuée"
        else:
            partages = candidats if len(candidats) >= 2 else locals().get("candidats_nature", [])
            if len(partages) >= 2:
                noeud.candidats_partages = sorted(partages)
            noeud.decision = "ambiguë : plusieurs sujets nommés de même nature l'ont trouvée"

    if not natures:
        journal["attribution"] = "aucune nature_en dans le contrat : attribution impossible"
        for noeud in noeuds:
            noeud.decision = "aucune nature dans le contrat"
        return

    if len(natures) == 1:
        journal["attribution"] = "une seule nature dans le contrat : CLIP sans objet, l'accord tranche seul"
        scores_distr_1: np.ndarray | None = None
        if filtre_logo and noeuds:
            try:
                tous_1 = np.asarray(scorer(carres, [natures[0], *_DISTRACTEURS_LOGO]), dtype=np.float64)
                if tous_1.shape == (len(noeuds), 1 + len(_DISTRACTEURS_LOGO)):
                    scores_distr_1 = tous_1
            except Exception:  # noqa: BLE001 — sur 1 nature sans CLIP local, le filtre géométrique suffit
                scores_distr_1 = None
        for idx, noeud in enumerate(noeuds):
            if filtre_logo and noeud.banniere_ou_logo:
                noeud.decision = "bannière ou logo écarté"
                continue
            if scores_distr_1 is not None and float(scores_distr_1[idx, 1:].max() - scores_distr_1[idx, 0]) >= seuil:
                noeud.decision = "distracteur logo/interface CLIP écarté"
                continue
            decider(noeud, _normaliser(natures[0]))
        return

    if filtre_logo:
        textes_clip = [*natures, *_DISTRACTEURS_LOGO]
        tous_scores = np.asarray(scorer(carres, textes_clip), dtype=np.float64)
        if tous_scores.shape != (len(noeuds), len(textes_clip)):
            raise RuntimeError(f"scores CLIP de forme {tous_scores.shape}, attendu {(len(noeuds), len(textes_clip))}")
        scores = tous_scores[:, :len(natures)]
        scores_distr = tous_scores[:, len(natures):]
    else:
        scores = np.asarray(scorer(carres, natures), dtype=np.float64)
        if scores.shape != (len(noeuds), len(natures)):
            raise RuntimeError(f"scores CLIP de forme {scores.shape}, attendu {(len(noeuds), len(natures))}")
        scores_distr = None
    journal["attribution"] = f"CLIP sur {len(natures)} natures, rapport de probabilité minimal {RAPPORT_CLIP_MIN:g}"
    for idx, (noeud, ligne) in enumerate(zip(noeuds, scores)):
        ordre = np.argsort(-ligne)
        probabilites = np.exp(ligne - ligne.max())
        probabilites /= probabilites.sum()
        noeud.scores_texte = {natures[j]: round(float(probabilites[j]), 4) for j in range(len(natures))}
        if filtre_logo and noeud.banniere_ou_logo:
            noeud.decision = "bannière ou logo écarté"
            continue
        if scores_distr is not None and float(scores_distr[idx].max() - ligne.max()) >= seuil:
            noeud.decision = "distracteur logo/interface CLIP écarté"
            continue
        if ligne[ordre[0]] - ligne[ordre[1]] < seuil:
            noeud.decision = "marge CLIP insuffisante entre les natures"
            continue
        decider(noeud, _normaliser(natures[int(ordre[0])]))


def _ecarter_pluriels(noeuds: list[Noeud], carres: list[Image.Image], contrat: dict,
                      scorer_texte: ScorerTexte | None, journal: dict) -> None:
    """Une découpe plus probablement « plusieurs {nature} » qu'« un {nature} » sort du vote (voir TEXTE_UN_SUJET).

    Concerne les découpes attribuées à un sujet nommé ou partagées entre plusieurs : elles perdent leur
    sujet (et leurs candidats), gardent `sujet_pressenti` et le motif, et restent au journal et sur la
    planche. Le scoreur est celui de l'attribution (CLIP injecté ou local). Panne : notée, aucune découpe
    écartée — le vote se fait alors comme avant.
    """
    sujets = contrat.get("sujets") or []
    trace: dict[str, Any] = journal.setdefault("pluralite", {"textes": {}, "ecartees": [], "seuil_logits":
                                                                round(math.log(RAPPORT_CLIP_MIN), 4)})
    par_nature: dict[str, list[int]] = {}
    for idx, noeud in enumerate(noeuds):
        cible = noeud.sujet if noeud.sujet is not None else (
            noeud.candidats_partages[0] if noeud.candidats_partages else None)
        nature = _texte(sujets[cible].get("nature_en")) if cible is not None else ""
        if nature:
            par_nature.setdefault(nature, []).append(idx)
    if not par_nature:
        return
    scorer = scorer_texte or scorer_texte_par_defaut
    seuil = math.log(RAPPORT_CLIP_MIN)
    for nature, indices in par_nature.items():
        un, plusieurs = TEXTE_UN_SUJET.format(nature=nature), TEXTE_PLUSIEURS_SUJETS.format(nature=nature)
        trace["textes"][nature] = [un, plusieurs]
        try:
            scores = np.asarray(scorer([carres[i] for i in indices], [un, plusieurs]), dtype=np.float64)
            if scores.shape != (len(indices), 2):
                raise RuntimeError(f"scores de forme {scores.shape}, attendu {(len(indices), 2)}")
        except Exception as exc:  # noqa: BLE001 — scoreur absent : pas de filtre, dit au journal
            journal["pannes"].append({"phase": "pluralité des découpes", "nature": nature,
                                      "erreur": f"{type(exc).__name__}: {exc}"[:300]})
            continue
        for i, (s_un, s_plusieurs) in zip(indices, scores):
            noeud = noeuds[i]
            ecart = float(s_plusieurs - s_un)
            noeud.ecart_pluriel = round(ecart, 3)
            if ecart < seuil:
                continue
            noeud.sujet_pressenti = noeud.sujet if noeud.sujet is not None else noeud.candidats_partages[0]
            noeud.sujet, noeud.candidats_partages, noeud.pluriel = None, [], True
            noeud.decision = (f"image de plusieurs sujets : « {plusieurs} » {math.exp(min(ecart, 50.0)):.1f} fois "
                              f"plus probable que « {un} »")
            trace["ecartees"].append({"decoupe": noeud.id, "domaine": noeud.domaine, "ecart_logits": round(ecart, 3),
                                      "sujet_pressenti": _texte(sujets[noeud.sujet_pressenti].get("nom"))})


def _decrire_composante(membres: list[int], noeuds: list[Noeud], similarites: np.ndarray) -> dict:
    sous = similarites[np.ix_(membres, membres)]
    paires = sous[np.triu_indices(len(membres), 1)]
    return {
        "membres": membres,
        "domaines": sorted({noeuds[m].domaine for m in membres}),
        "images": sorted({noeuds[m].image_id for m in membres}),
        "densite": _moyenne(paires),
    }


def _cle_composante(c: dict) -> tuple:
    return (len(c["domaines"]), len(c["images"]), len(c["membres"]), c["densite"] or 0.0)


def reference_non_jumelles(similarites: np.ndarray, tetes: Sequence[Sequence[int]],
                           tete: Sequence[int], propres: Sequence[int] = ()) -> tuple[str | None, float | None, int]:
    """À quoi comparer un groupe de tête : (nature de la référence, médiane des similarités, nombre de paires).

    1. « fond » : les paires du run dont au moins une découpe n'appartient à AUCUNE tête — ce que la
       recherche rend en plus des identités (décor, logos, mélanges, membres oubliés). Leur médiane est
       la ressemblance typique de deux découpes non jumelles.
    2. « autres identités », s'il n'y a pas de fond : les paires entre cette tête et celles des autres
       sujets (personnages d'une même série : référence plus exigeante que le hasard).
    3. Rien : (None, None, 0).

    Pourquoi pas le seul fond DU SUJET : mesuré le 15/11/2026, il contient souvent le sujet lui-même —
    les quatre découpes de Zig hors du groupe étaient Zig tenant un accessoire ; un personnage de quatre
    images perdait la quatrième (aucun voisin MUTUEL) et le groupe se comparait à lui-même (silhouette
    0,16, refus à tort). La médiane sur tout le run ne bouge pas pour quelques membres oubliés.
    """
    n = int(similarites.shape[0])
    dans_une_tete = np.zeros(n, dtype=bool)
    for groupe in tetes:
        dans_une_tete[list(groupe)] = True
    # Les découpes attribuées au sujet lui-même, hors de sa tête (voisins non mutuels), ne sont pas du
    # hasard : sur un petit run, une seule d'entre elles tirait la médiane du « fond » vers le sujet et
    # faisait refuser un groupe cohérent (15/11/2026).
    sans_propres = dans_une_tete.copy()
    if len(propres):
        dans_une_tete[list(propres)] = True
    haut = np.triu(np.ones((n, n), dtype=bool), 1)
    fond = haut & ~(dans_une_tete[:, None] & dans_une_tete[None, :])
    if not fond.any() and len(propres):
        ailleurs = {m for g in tetes for m in g} - set(tete) - set(propres)
        if not ailleurs:
            # sujet seul dans le run : ses propres découpes écartées restent la seule comparaison possible ;
            # sinon les autres identités de la demande servent de référence (branche suivante)
            fond = haut & ~(sans_propres[:, None] & sans_propres[None, :])
    if fond.any():
        valeurs = similarites[fond]
        return "fond", float(np.median(valeurs)), int(valeurs.size)
    ici = set(tete) | set(propres)
    autres = sorted({m for g in tetes for m in g if m not in ici})
    if autres and tete:
        valeurs = similarites[np.ix_(list(tete), autres)].ravel()
        return "autres identités", float(np.median(valeurs)), int(valeurs.size)
    return None, None, 0


def choisir_tete(membres_sujet: list[int], noeuds: list[Noeud], similarites: np.ndarray) -> dict:
    """Premier temps du vote : la composante de tête du graphe mutuel parmi les découpes du sujet.

    Retenue : la composante soutenue par le plus de domaines (puis d'images), avec au moins 3 découpes
    et 2 domaines, STRICTEMENT plus soutenue que la composante suivante (sinon deux identités se
    disputent le nom : ambigu). `similarites` couvre TOUTES les découpes du run.
    """
    n = len(membres_sujet)
    vote: dict[str, Any] = {"decoupes": [noeuds[m].id for m in membres_sujet], "k": None,
                            "composantes": [], "aretes": [], "tete": None, "groupe": None, "raison": None}
    if n < MIN_DECOUPES_GROUPE:
        vote["raison"] = (f"{n} découpe(s) attribuée(s) au sujet après dédoublonnage : il en faut au moins "
                          f"{MIN_DECOUPES_GROUPE} venant d'au moins {MIN_DOMAINES_GROUPE} domaines pour un accord")
        return vote
    k = k_voisins(n)
    locales = similarites[np.ix_(membres_sujet, membres_sujet)]
    composantes_locales, aretes = graphe_accord(locales, k)
    vote["k"] = k
    vote["aretes"] = [[noeuds[membres_sujet[a]].id, noeuds[membres_sujet[b]].id] for a, b in aretes]
    groupes = [_decrire_composante([membres_sujet[i] for i in c], noeuds, similarites)
               for c in composantes_locales if len(c) >= 2]
    groupes.sort(key=_cle_composante, reverse=True)
    vote["composantes"] = [{"decoupes": [noeuds[m].id for m in g["membres"]], "domaines": g["domaines"],
                            "images": len(g["images"]), "densite": _arrondi(g["densite"])} for g in groupes]
    if groupes:  # proximité de chaque découpe du sujet au groupe de tête : la trace qui permet de recaler
        tete = groupes[0]["membres"]
        vote["proximite_groupe_de_tete"] = {
            noeuds[m].id: _arrondi(_moyenne(similarites[m, [t for t in tete if t != m]]))
            for m in membres_sujet}
    valides = [g for g in groupes if len(g["membres"]) >= MIN_DECOUPES_GROUPE
               and len(g["domaines"]) >= MIN_DOMAINES_GROUPE]
    if not valides:
        tailles = ", ".join(f"{len(g['membres'])} découpes/{len(g['domaines'])} domaine(s)" for g in groupes) or "aucune"
        vote["raison"] = (f"aucun groupe d'accord parmi {n} découpes (k={k}) : composantes jumelles [{tailles}] ; "
                          f"il faut au moins {MIN_DECOUPES_GROUPE} découpes venant d'au moins "
                          f"{MIN_DOMAINES_GROUPE} domaines")
        return vote
    meilleur = valides[0]
    suivant = next((g for g in groupes if g is not meilleur), None)
    if suivant is not None and (len(suivant["domaines"]), len(suivant["images"])) >= \
            (len(meilleur["domaines"]), len(meilleur["images"])):
        vote["raison"] = (f"accord ambigu : deux groupes également soutenus ({len(meilleur['domaines'])} domaines, "
                          f"{len(meilleur['images'])} images chacun) se disputent le nom")
        return vote
    vote["tete"] = list(meilleur["membres"])
    vote["cohesion"] = _arrondi(meilleur["densite"])
    # Trace seulement : les groupes valides plus SERRÉS que la tête retenue au soutien. Ils ne la remplacent
    # pas. Un départage « au plus serré » (ou « au mieux séparé des témoins ») a été essayé le 21/11/2026 et
    # refusé par la mesure : un groupe de personnages DIFFÉRENTS d'un même univers peut être plus serré que
    # les dessins du sujet (0,84 contre 0,79), et quand les témoins sont le sujet lui-même, le vrai sujet a
    # la PLUS BASSE silhouette — le départage donnait le nom au mauvais groupe dans les deux cas. Ce qui
    # sépare « le sujet » d'« un ensemble de figurants » est la pluralité (`_ecarter_pluriels`) et la
    # question « même individu ? » (épreuve des ancres), pas la densité.
    vote["tete_decoupes"] = [noeuds[m].id for m in meilleur["membres"]]
    vote["rivales"] = [{"membres": list(g["membres"]), "decoupes": [noeuds[m].id for m in g["membres"]],
                        "domaines": g["domaines"], "densite": _arrondi(g["densite"])}
                       for g in valides if g is not meilleur and (g["densite"] or 0.0) > (meilleur["densite"] or 0.0)]
    return vote


def valider_tete(vote: dict, similarites: np.ndarray, groupes_de_tete: Sequence[Sequence[int]],
                 propres: Sequence[int] = (), similarites_temoins: np.ndarray | None = None,
                 motif_repli: str | None = None) -> dict:
    """Second temps du vote : groupe ou hasard ? Silhouette de la tête face à une référence d'étrangers.

    Référence, dans l'ordre :
    1. « témoins de même nature » — `similarites_temoins` (forme (découpes du run, témoins)) : des images
       quelconques de la nature du sujet, cherchées SANS le nom. Médiane des similarités tête × témoins
       (robuste : quelques témoins qui seraient le sujet lui-même ne déplacent pas la médiane).
       Si la tête ne s'en distingue pas (silhouette < SILHOUETTE_MIN), le constat a DEUX explications que
       la statistique ne sépare pas : (a) le nom est une catégorie (des individus différents) ; (b) la
       nature désigne déjà ce sujet (les témoins SONT le sujet : un personnage très célèbre de nature
       étroite). Seule l'épreuve des ancres (« même individu ? ») les sépare. Le vote ne pose donc PAS
       `categorie` : il note `indistinct_des_temoins` (le constat chiffré), calcule l'ancienne référence
       comme repli (`repli_ancienne_reference` : référence, silhouette, tenue ou non) et rend le groupe,
       pour que les ancres soient choisies et que `etablir` fasse trancher l'épreuve.
    2. Repli, sans au moins MIN_TEMOINS témoins (recherche en panne, vide, témoins écartés) : l'ancienne
       référence de `reference_non_jumelles` (« fond » de la même recherche, ou « autres identités »),
       et `motif_repli` dit pourquoi. Un refus sur cette référence n'est PAS une catégorie : rien n'a été
       mesuré contre des étrangers, l'identité est seulement introuvable.
    `categorie` n'est jamais posé ici : il exige un « individus différents » du juge.

    `groupes_de_tete` : les têtes de TOUS les sujets du run (leurs paires internes ne sont pas une
    référence d'étrangers). Sans aucune paire non jumelle, « se ressembler entre soi » ne se distingue
    plus de « n'avoir que soi » : l'accord n'est pas démontrable.
    """
    vote.setdefault("categorie", False)
    tete = vote.get("tete")
    if not tete:
        return vote
    cohesion = float(vote.get("cohesion") or 0.0)
    nombre_temoins = 0 if similarites_temoins is None else int(np.shape(similarites_temoins)[1])
    if nombre_temoins >= MIN_TEMOINS:
        valeurs = np.asarray(similarites_temoins, dtype=np.float64)[list(tete), :].ravel()
        nature, reference, paires = REFERENCE_TEMOINS, float(np.median(valeurs)), int(valeurs.size)
        vote["reference_motif"] = (f"{nombre_temoins} témoins de même nature, cherchés sans le nom : ils "
                                   f"remplacent le fond de la même recherche")
    else:
        nature, reference, paires = reference_non_jumelles(similarites, groupes_de_tete, tete, propres)
        vote["reference_motif"] = "repli sur l'ancienne référence : " + (
            motif_repli or f"{nombre_temoins} témoin(s) retenu(s), il en faut au moins {MIN_TEMOINS}")
    if reference is None:
        vote["raison"] = (f"aucun élément de comparaison : les {len(tete)} découpes forment un seul groupe et "
                          f"aucune autre découpe n'existe dans le run — l'accord n'est pas démontrable")
        return vote
    # Contre les témoins ou le fond : une vraie structure (silhouette ≥ SILHOUETTE_MIN). Contre d'autres
    # identités seules : au moins plus proche de soi que d'elles — leur séparation fine est le rôle de
    # l'exclusion croisée.
    minimum = SILHOUETTE_MIN if nature in ("fond", REFERENCE_TEMOINS) else 0.0
    valeur = silhouette(cohesion, reference)
    vote.update({"reference": nature, "reference_mediane": _arrondi(reference), "paires_reference": paires,
                 "silhouette": _arrondi(valeur), "silhouette_min": minimum})
    if valeur < minimum or valeur <= 0.0:
        if nature == REFERENCE_TEMOINS:
            vote["indistinct_des_temoins"] = (
                f"{RAISON_CATEGORIE_TEMOINS} (silhouette {valeur:.2f} < {minimum:g} face aux {nombre_temoins} "
                f"témoins ; cohésion {cohesion:.3f}, médiane tête × témoins {reference:.3f})")
            vote["repli_ancienne_reference"] = _juger_ancienne_reference(
                cohesion, similarites, groupes_de_tete, tete, propres)
            vote["groupe"] = list(tete)  # l'épreuve des ancres tranchera (a) catégorie ou (b) nature = sujet
            return vote
        vote["raison"] = _raison_hasard(valeur, minimum, nature, cohesion, reference)
        return vote
    vote["groupe"] = list(tete)
    return vote


def _raison_hasard(valeur: float, minimum: float, nature: str, cohesion: float, reference: float) -> str:
    return (f"groupe non séparé du hasard : silhouette {valeur:.2f} < {minimum:g} face au {nature} "
            f"(cohésion {cohesion:.3f}, médiane des paires non jumelles {reference:.3f}) ; "
            f"des voisins de hasard, pas une identité")


def _juger_ancienne_reference(cohesion: float, similarites: np.ndarray, groupes_de_tete: Sequence[Sequence[int]],
                              tete: Sequence[int], propres: Sequence[int]) -> dict[str, Any]:
    """Le verdict qu'aurait rendu l'ancienne référence (fond, autres identités) : repli quand la vision ne
    peut pas départager une tête indistincte des témoins."""
    nature, reference, paires = reference_non_jumelles(similarites, groupes_de_tete, tete, propres)
    if reference is None:
        return {"reference": None, "reference_mediane": None, "paires_reference": 0, "silhouette": None,
                "silhouette_min": None, "tenue": False,
                "raison": (f"aucun élément de comparaison : les {len(tete)} découpes forment un seul groupe et "
                           f"aucune autre découpe n'existe dans le run — l'accord n'est pas démontrable")}
    minimum = SILHOUETTE_MIN if nature == "fond" else 0.0
    valeur = silhouette(cohesion, reference)
    tenue = not (valeur < minimum or valeur <= 0.0)
    return {"reference": nature, "reference_mediane": _arrondi(reference), "paires_reference": paires,
            "silhouette": _arrondi(valeur), "silhouette_min": minimum, "tenue": tenue,
            "raison": None if tenue else _raison_hasard(valeur, minimum, nature, cohesion, reference)}


def voter(membres_sujet: list[int], noeuds: list[Noeud], similarites: np.ndarray,
          autres_tetes: Sequence[Sequence[int]] = (), similarites_temoins: np.ndarray | None = None) -> dict:
    """Vote d'accord complet d'un sujet : tête du graphe mutuel, puis silhouette face aux témoins (ou au repli)."""
    vote = choisir_tete(membres_sujet, noeuds, similarites)
    if vote.get("tete"):
        vote = valider_tete(vote, similarites, [vote["tete"], *autres_tetes],
                            similarites_temoins=similarites_temoins)
    vote.setdefault("categorie", False)
    return vote


def _exclure_croisement(groupes: dict[int, list[int]], similarites: np.ndarray, noeuds: list[Noeud],
                        contrat: dict, journal: dict) -> dict[int, list[int]]:
    """Retire d'un groupe toute découpe plus proche, en moyenne, du groupe retenu d'un autre sujet.

    Décidé sur les groupes d'avant retrait, pour tous les sujets à la fois (l'ordre des sujets ne
    change rien au résultat). Les moyennes sont comparées telles quelles. Les rapporter à la cohésion
    de chaque groupe ferait perdre au groupe SERRÉ ses vrais membres dès que le voisin est lâche :
    cohésions 0,86 et 0,50, ressemblance croisée 0,545 — chaque membre du groupe serré paraîtrait
    « plus typique » du groupe lâche (+0,045 contre 0). La comparaison brute, elle, ne peut que vider
    le groupe lâche : un refus honnête plutôt qu'une identité fausse.
    """
    sujets = contrat.get("sujets") or []
    retraits: dict[int, set[int]] = {i: set() for i in groupes}
    for a, groupe_a in groupes.items():
        for c in groupe_a:
            autres_membres = [m for m in groupe_a if m != c]
            propre = _moyenne(similarites[c, autres_membres]) if autres_membres else None
            for b, groupe_b in groupes.items():
                if b == a or not groupe_b:
                    continue
                autre = _moyenne(similarites[c, groupe_b])
                if propre is not None and autre is not None and autre > propre:
                    retraits[a].add(c)
                    journal["exclusions"].append({
                        "decoupe": noeuds[c].id, "de": _texte(sujets[a].get("nom")),
                        "plus_proche_de": _texte(sujets[b].get("nom")),
                        "similarite_propre": _arrondi(propre), "similarite_autre": _arrondi(autre)})
    return {a: [m for m in g if m not in retraits[a]] for a, g in groupes.items()}


def _centralites(groupe: list[int], similarites: np.ndarray) -> dict[int, float]:
    return {c: float(np.mean([similarites[c, m] for m in groupe if m != c])) if len(groupe) > 1 else 1.0
            for c in groupe}


def nettetes(groupe: list[int], centralite: dict[int, float], exterieurs: Sequence[int],
             autres_groupes: Sequence[Sequence[int]], similarites: np.ndarray) -> dict[int, float]:
    """Netteté de chaque membre : sa silhouette entre le groupe et ce qui n'est PAS le sujet.

    b = la plus forte ressemblance moyenne du membre au fond du sujet (découpes écartées, non attribuées)
    ou au groupe retenu d'un autre sujet. Le médoïde seul ne suffit pas : mesuré le 15/11/2026, dans le
    groupe de Sharko, des découpes mêlées (Sharko collé à Marina et à Zig sur une affiche) étaient aussi
    centrales (0,69 à 0,72) que les vues de Sharko seul — une ancre mêlée ferait passer Zig dans la
    référence de Sharko. La netteté préfère le membre central qui ne ressemble qu'au sujet.
    """
    sortie: dict[int, float] = {}
    for m in groupe:
        references = [float(np.mean(similarites[m, list(g)])) for g in autres_groupes if len(g)]
        if exterieurs:
            references.append(float(np.mean(similarites[m, list(exterieurs)])))
        sortie[m] = silhouette(centralite[m], max(references)) if references else 1.0
    return sortie


def _ecrire_png(image: Image.Image, chemin: Path) -> Path:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    provisoire = chemin.with_suffix(".tmp.png")
    image.convert("RGBA").save(provisoire, format="PNG")
    os.replace(provisoire, chemin)
    return chemin.resolve()


def _json_propre(valeur: Any) -> Any:
    if isinstance(valeur, dict):
        return {str(k): _json_propre(v) for k, v in valeur.items()}
    if isinstance(valeur, (list, tuple, set)):
        return [_json_propre(v) for v in valeur]
    if isinstance(valeur, (np.integer,)):
        return int(valeur)
    if isinstance(valeur, (np.floating,)):
        return float(valeur)
    if isinstance(valeur, Path):
        return str(valeur)
    return valeur


def _journal_vide() -> dict[str, list]:
    return {"requetes": [], "telechargements": [], "doublons_images": [], "decoupes_erreurs": [],
            "doublons_decoupes": []}


def _preparer_temoins(requetes_temoins: dict[int, list[str]], noms: dict[int, str], noeuds: list[Noeud],
                      empreintes_candidats: np.ndarray, urls_candidats: set[str], *, chercher: Chercher,
                      telecharger: Telecharger, decouper: Decouper, embarquer: Embarquer, cache_dir: Path,
                      nombre: int, journal: dict, scorer_texte: ScorerTexte | None = None,
                      natures: dict[int, str] | None = None) -> dict[int, dict[str, Any]]:
    """Témoins de même nature : recherche SANS le nom, puis les mêmes fonctions que les candidats.

    Rend, par sujet, {"similarites": (découpes du run × témoins retenus) ou None, "motif": pourquoi None}.
    Un témoin n'est jamais candidat ni ancre. Écartés : l'adresse d'une image candidate (c'est le même
    fichier), une découpe identique à une découpe candidate (mêmes empreintes de doublon : elle peut être
    le sujet lui-même), une bannière ou un logo (pas une image de la nature), un collage ou une foule
    (plusieurs individus : même loi que `_ecarter_pluriels`, par `scorer_texte`). Toute panne est écrite dans
    `journal["temoins"]` et `journal["pannes"]` ; elle ne fait que renvoyer au repli, jamais établir.
    """
    natures = natures or {}
    tj: dict[str, Any] = journal.setdefault("temoins", {})
    tj.update({"nombre_max": nombre, "minimum": MIN_TEMOINS, **_journal_vide(), "par_sujet": {}})
    sortie: dict[int, dict[str, Any]] = {}
    par_sujet: dict[int, dict[str, Any]] = {}
    for i, requetes in requetes_temoins.items():
        par_sujet[i] = {"requetes": list(requetes), "retenus": [], "ecartes": [], "reference": "repli", "motif": None}
        tj["par_sujet"][noms[i]] = par_sujet[i]
        sortie[i] = {"similarites": None, "motif": None}

    def conclure(i: int, motif: str) -> None:
        if sortie[i]["similarites"] is None and not sortie[i]["motif"]:
            sortie[i]["motif"] = motif
            par_sujet[i]["motif"] = motif

    def panne(phase: str, erreur: str) -> None:
        journal["pannes"].append({"phase": f"témoins : {phase}", "erreur": erreur[:400]})

    actifs = {i: r for i, r in requetes_temoins.items() if r}
    for i in requetes_temoins:
        if i not in actifs:
            conclure(i, "aucun mot de nature sans le nom dans le contrat : aucune requête témoin possible")
    if not actifs:
        return sortie
    sous = {k: tj[k] for k in _journal_vide()}
    try:
        candidats = _rechercher(actifs, chercher, 2 * nombre, sous)
    except Exception as exc:  # noqa: BLE001 — défense : `_rechercher` note déjà les requêtes mortes
        panne("recherche", f"{type(exc).__name__}: {exc}")
        for i in actifs:
            conclure(i, f"recherche témoin en panne : {type(exc).__name__}: {exc}"[:300])
        return sortie
    erreurs = {r["requete"]: r["erreur"] for r in sous["requetes"] if r.get("erreur")}
    for i, liste in candidats.items():
        gardes = []
        for c in liste:
            if c.url in urls_candidats:
                par_sujet[i]["ecartes"].append({"url": c.url, "domaine": domaine(c.page or c.url),
                                                "motif": "même adresse qu'une image candidate du nom"})
            else:
                gardes.append(c)
        candidats[i] = gardes
        if not gardes:
            mortes = [erreurs[r] for r in actifs[i] if r in erreurs]
            if mortes and len(mortes) == len(actifs[i]):
                panne("recherche", " | ".join(mortes))
                conclure(i, "recherche témoin en panne : " + " | ".join(mortes)[:280])
            else:
                conclure(i, "recherche témoin vide : aucune image de même nature hors des images du nom")
    candidats = {i: c for i, c in candidats.items() if c}
    if not candidats:
        return sortie
    try:
        copies = _telecharger(candidats, telecharger, cache_dir / "_images", nombre, sous)
    except Exception as exc:  # noqa: BLE001
        panne("téléchargement", f"{type(exc).__name__}: {exc}")
        copies = []
    if not copies:
        for i in candidats:
            conclure(i, "aucun témoin téléchargé")
        return sortie
    try:
        sources_t = _fusionner_images(copies, sous)
        noeuds_t = _decouper_images(sources_t, decouper, sous)
    except Exception as exc:  # noqa: BLE001 — détourage absent : dit, renvoie au repli
        panne("détourage", f"{type(exc).__name__}: {exc}")
        for i in candidats:
            conclure(i, f"détourage des témoins impossible : {type(exc).__name__}: {exc}"[:300])
        return sortie
    par_id = {s.id: s for s in sources_t}
    signatures_c = [signature_visuelle(n.rgba, recadrer=False) for n in noeuds]
    examen: list[tuple[set[int], dict, str | None]] = []
    for t, noeud in enumerate(noeuds_t):
        trouveurs = {i for image_id in noeud.images for copie in par_id[image_id].copies for i in copie.sujets}
        chemin = cache_dir / "_decoupes" / f"{noeud.id}.png"
        try:
            if not chemin.is_file():
                _ecrire_png(noeud.rgba, chemin)
        except OSError:
            chemin = None
        trace = {"id": noeud.id, "chemin": str(chemin) if chemin else None, "domaine": noeud.domaine,
                 "source_url": noeud.source_url}
        motif = None
        if noeud.banniere_ou_logo:
            motif = "bannière ou logo : pas une image de la nature"
        else:
            signature = signature_visuelle(noeud.rgba, recadrer=False)
            jumeau = next((noeuds[c].id for c, s in enumerate(signatures_c) if sont_doublons(signature, s)), None)
            if jumeau is not None:
                motif = f"identique à la découpe candidate {jumeau} : peut être le sujet lui-même"
        examen.append((trouveurs & set(candidats), trace, motif))
    # Même loi que pour les candidats : un témoin est UN individu quelconque de la nature ; un collage ou
    # une foule (« plusieurs {nature} » au moins RAPPORT_CLIP_MIN fois plus probable) n'en est pas un.
    pluriels: dict[tuple[int, str], float] = {}
    if scorer_texte is not None:
        for nature in sorted({n for n in natures.values() if n}):
            indices = [t for t, (trouveurs, _, motif) in enumerate(examen)
                       if motif is None and any(natures.get(i) == nature for i in trouveurs)]
            if not indices:
                continue
            un, plusieurs = TEXTE_UN_SUJET.format(nature=nature), TEXTE_PLUSIEURS_SUJETS.format(nature=nature)
            try:
                scores = np.asarray(scorer_texte([carre_blanc(noeuds_t[t].rgba) for t in indices], [un, plusieurs]),
                                    dtype=np.float64)
                if scores.shape != (len(indices), 2):
                    raise RuntimeError(f"scores de forme {scores.shape}, attendu {(len(indices), 2)}")
            except Exception as exc:  # noqa: BLE001 — scoreur absent : témoins gardés, dit
                panne("pluralité", f"{type(exc).__name__}: {exc}")
                continue
            for t, (s_un, s_plusieurs) in zip(indices, scores):
                pluriels[(t, nature)] = float(s_plusieurs - s_un)
    seuil = math.log(RAPPORT_CLIP_MIN)
    position: dict[int, int] = {}
    retenus_globaux: list[int] = []
    retenus_par_sujet: dict[int, list[int]] = {i: [] for i in candidats}
    for t, (trouveurs, trace, motif_commun) in enumerate(examen):
        for i in sorted(trouveurs):
            motif = motif_commun
            ecart = pluriels.get((t, natures.get(i, "")))
            if motif is None and ecart is not None and ecart >= seuil:
                motif = f"plusieurs sujets : « plusieurs » {math.exp(min(ecart, 50.0)):.1f} fois plus probable qu'« un »"
            if motif:
                par_sujet[i]["ecartes"].append(dict(trace, motif=motif))
                continue
            par_sujet[i]["retenus"].append(dict(trace, ecart_pluriel=None if ecart is None else round(ecart, 3)))
            if t not in position:
                position[t] = len(retenus_globaux)
                retenus_globaux.append(t)
            retenus_par_sujet[i].append(position[t])
    for i, liste in retenus_par_sujet.items():
        if len(liste) < MIN_TEMOINS:
            conclure(i, f"{len(liste)} témoin(s) retenu(s), il en faut au moins {MIN_TEMOINS}")
    utiles = [i for i, liste in retenus_par_sujet.items() if len(liste) >= MIN_TEMOINS]
    if not utiles:
        return sortie
    try:
        empreintes_t = np.asarray(embarquer([carre_blanc(noeuds_t[t].rgba) for t in retenus_globaux]),
                                  dtype=np.float64)
        if empreintes_t.ndim != 2 or empreintes_t.shape != (len(retenus_globaux), empreintes_candidats.shape[1]):
            raise RuntimeError(f"empreintes des témoins de forme {empreintes_t.shape}, "
                               f"{(len(retenus_globaux), empreintes_candidats.shape[1])} attendue")
        empreintes_t /= np.maximum(np.linalg.norm(empreintes_t, axis=1, keepdims=True), 1e-12)
    except Exception as exc:  # noqa: BLE001 — DINOv2 muet sur les témoins : repli, dit
        panne("empreintes", f"{type(exc).__name__}: {exc}")
        for i in utiles:
            conclure(i, f"empreintes des témoins impossibles : {type(exc).__name__}: {exc}"[:300])
        return sortie
    croisees = empreintes_candidats @ empreintes_t.T
    for i in utiles:
        sortie[i] = {"similarites": croisees[:, retenus_par_sujet[i]], "motif": None}
        par_sujet[i]["reference"] = "utilisee"
    return sortie


def _epreuve_des_ancres(meme_individu: MemeIndividu | None, ancres: Sequence[str], domaines: Sequence[str],
                        nature: str) -> dict[str, Any]:
    """Les deux ancres (domaines différents) montrent-elles le même individu ? Rend le compte rendu.

    `resultat` : EPREUVE_MEME, EPREUVE_DIFFERENTS ou EPREUVE_NON_EVALUEE (juge absent, réponse None,
    panne, ou ancres d'un même domaine). Seul un `False` explicite fait d'un nom une catégorie.
    """
    rapport: dict[str, Any] = {"ancres": list(ancres), "domaines": list(domaines), "nature": nature,
                               "decision": None, "votes": [], "resultat": EPREUVE_NON_EVALUEE, "motif": None}
    if meme_individu is None:
        rapport["motif"] = "aucun juge « même individu » fourni"
        return rapport
    if len(ancres) < 2 or len(set(domaines)) < 2:
        rapport["motif"] = "il faut deux ancres de domaines différents"
        return rapport
    votes: list = []
    try:
        import inspect

        try:
            parametres = inspect.signature(meme_individu).parameters
            accepte = "votes" in parametres or any(p.kind is inspect.Parameter.VAR_KEYWORD
                                                    for p in parametres.values())
        except (TypeError, ValueError):
            accepte = False
        reponse = meme_individu(ancres[0], ancres[1], nature, **({"votes": votes} if accepte else {}))
    except Exception as exc:  # noqa: BLE001 — vision en panne : non évaluée, jamais « même individu »
        rapport["motif"] = f"panne du juge : {type(exc).__name__}: {exc}"[:300]
        rapport["votes"] = votes
        return rapport
    if isinstance(reponse, dict):  # forme étendue {"decision": ..., "votes": [...]}
        votes.extend(reponse.get("votes") or [])
        reponse = reponse.get("decision")
    rapport["votes"] = _json_propre(votes)
    if isinstance(reponse, (bool, np.bool_)):
        rapport["decision"] = bool(reponse)
        rapport["resultat"] = EPREUVE_MEME if reponse else EPREUVE_DIFFERENTS
    else:
        rapport["motif"] = "le juge n'a pas tranché (None)"
    return rapport


def _sources_distinctes(a: Noeud, b: Noeud) -> bool:
    """Indépendance observable après fusion des images et des découpes."""
    return (
        bool(a.domaine and b.domaine and a.source_url and b.source_url)
        and a.source_url != b.source_url
        and not ({a.image_id, *a.images} & {b.image_id, *b.images})
        and not ({a.domaine, *a.domaines_miroirs} & {b.domaine, *b.domaines_miroirs})
    )


def _affirmation_alternative(rapport: dict) -> bool:
    votes = rapport["votes"]
    if rapport["resultat"] != EPREUVE_MEME or len(votes) != VOTES_MEME_INDIVIDU:
        return False

    def preuve(vote: Any) -> bool | None:
        reponse = vote.get("reponse") if isinstance(vote, dict) else None
        if not isinstance(reponse, dict):
            return None
        lu = _lire_vote_meme_individu(reponse)
        if lu is False:
            return False
        justification = reponse.get("justification")
        if lu is True and reponse.get("fondement") == "same_identity" and isinstance(justification, str):
            return True if justification.strip() else None
        return None

    preuves = [preuve(vote) for vote in votes]
    return False not in preuves and majorite_stricte(preuves) is True


def _corroborer_vues_alternatives(
    i: int, vote: dict, groupes: dict[int, list[int]], noeuds: list[Noeud], similarites: np.ndarray,
    similarites_temoins: np.ndarray | None, racines: tuple[int, int], ancres: list[str], nature: str,
    meme_individu: MemeIndividu | None, dossier_sujet: Path, contrat: dict, journal: dict,
) -> list[dict]:
    nom = _texte(contrat["sujets"][i].get("nom"))
    tentatives = journal.setdefault("vues_alternatives", {}).setdefault(nom, [])
    indices = {n.id: m for m, n in enumerate(noeuds)}
    autres_groupes = {j: g for j, g in groupes.items() if j != i}
    composantes_a_juger = []
    for composante in vote["composantes"]:
        membres = [indices[identifiant] for identifiant in composante["decoupes"]]
        if set(membres).intersection(vote["tete"]):
            continue
        membres = _exclure_croisement({i: membres, **autres_groupes}, similarites, noeuds, contrat,
                                      {"exclusions": []})[i]
        mesure = _decrire_composante(membres, noeuds, similarites)
        trace = {"decoupes": composante["decoupes"], "images": mesure["images"],
                 "domaines": mesure["domaines"], "cohesion": _arrondi(mesure["densite"]),
                 "epreuves": []}
        tentatives.append(trace)
        if len(mesure["images"]) < MIN_DECOUPES_GROUPE or len(mesure["domaines"]) < MIN_DOMAINES_GROUPE:
            trace["statut"] = "support_insuffisant"
            continue

        # La silhouette ordonne les essais. L'identité exige les trois épreuves visuelles.
        statistiques = valider_tete({"tete": membres, "cohesion": trace["cohesion"]}, similarites,
                                     [*groupes.values(), membres], vote["tete"] + membres,
                                     similarites_temoins=similarites_temoins)
        for cle in ("reference", "reference_mediane", "paires_reference", "silhouette"):
            trace[cle] = statistiques.get(cle)
        candidats_ordonnes = sorted(membres, key=lambda m: (
            not noeuds[m].corps_entier, noeuds[m].bord, -noeuds[m].score_completude,
            -float(np.mean([similarites[m, n] for n in membres if n != m])), noeuds[m].id))
        paire = next(((a, b) for a in candidats_ordonnes for b in candidats_ordonnes
                      if _sources_distinctes(noeuds[a], noeuds[b])
                      and _sources_distinctes(noeuds[a], noeuds[racines[0]])
                      and _sources_distinctes(noeuds[b], noeuds[racines[1]])), None)
        if paire is None:
            trace["statut"] = "sources_non_independantes"
            continue
        composantes_a_juger.append((trace, paire))

    def provenance(m: int, chemin: str) -> dict:
        n = noeuds[m]
        return {"chemin": chemin, "decoupe": n.id, "image": n.image_id, "domaine": n.domaine,
                "domaines_miroirs": n.domaines_miroirs, "source_url": n.source_url, "page": n.page,
                "corps_entier": n.corps_entier}

    composantes_a_juger.sort(key=lambda c: (c[0]["silhouette"] is not None, c[0]["silhouette"] or 0.0),
                              reverse=True)
    alternatives = []
    for rang, (trace, (a, b)) in enumerate(composantes_a_juger):
        if rang >= 2:
            trace["statut"] = "budget_epuise"
            continue
        try:
            chemins = []
            for m in (a, b):
                chemin = dossier_sujet / "vues_alternatives" / f"{noeuds[m].id}.png"
                if not chemin.is_file():
                    _ecrire_png(noeuds[m].rgba, chemin)
                chemins.append(str(chemin))
        except OSError as exc:
            trace.update(statut="ecriture_impossible", erreur=str(exc))
            continue
        for gauche, droite, p, q in ((a, b, *chemins), (a, racines[0], chemins[0], ancres[0]),
                                     (b, racines[1], chemins[1], ancres[1])):
            rapport = _epreuve_des_ancres(meme_individu, [p, q],
                                          [noeuds[gauche].domaine, noeuds[droite].domaine], nature)
            trace["epreuves"].append(rapport)
            if not _affirmation_alternative(rapport):
                trace["statut"] = "triangle_non_verifie"
                break
        else:
            trace["statut"] = "verifiee"
            alternatives.append({**provenance(a, chemins[0]), "statut": "verifiee",
                                 "corroboration": provenance(b, chemins[1]),
                                 "ancres_identite": list(ancres)})
    return alternatives


# ---------------------------------------------------------------------------
#  Point d'entrée
# ---------------------------------------------------------------------------

def etablir(contrat: dict, cache_dir: Path, journal_dir: Path | None = None, *,
            chercher: Chercher | None = None, telecharger: Telecharger | None = None,
            decouper: Decouper | None = None, embarquer: Embarquer | None = None,
            scorer_texte: ScorerTexte | None = None, decrire: Decrire | None = None,
            meme_individu: MemeIndividu | None = None, max_par_sujet: int = 16,
            max_temoins: int = TEMOINS_PAR_SUJET,
            corroborer_alternatives: bool | None = None) -> dict:
    """Établit le dossier d'identité (`aurora.identite-visuelle.v1`) des sujets nommés du contrat.

    Ne lève pas pour une panne de réseau ou de modèle : chaque sujet touché reçoit `etabli=false` et la
    raison exacte (modèle local absent nommé, aucun résultat, aucun accord...), pour que l'appelant
    pose la question au lieu d'inventer. Les fonctions injectées remplacent réseau et modèles.

    `categorie=true` (avec `etabli=false`) dit autre chose : deux sources indépendantes montrent deux
    individus différents (`meme_individu` a rendu False) — le nom ne désigne PAS une identité visuelle.
    Une tête qui ne se distingue pas des témoins de même nature ne suffit jamais : sans un « individus
    différents » du juge, l'ancienne référence décide (voir la table de décision de l'en-tête).
    L'appelant traite une catégorie comme un sujet générique au lieu de questionner l'utilisateur.
    `meme_individu(chemin_a, chemin_b, nature_en) -> bool | None` : voir `meme_individu_par_defaut`.
    Les vues alternatives sont expérimentales et désactivées par défaut.
    """
    if corroborer_alternatives is None:
        corroborer_alternatives = os.environ.get("AURORA_IDENTITE_VUES_ALTERNATIVES") == "1"
    debut = time.monotonic()
    cache_dir = Path(cache_dir).expanduser().resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)
    contrat = contrat if isinstance(contrat, dict) else {}
    demande = _texte(contrat.get("demande"))
    sujets_contrat = contrat.get("sujets") if isinstance(contrat.get("sujets"), list) else []
    max_par_sujet = max(1, int(max_par_sujet))
    max_temoins = max(0, int(max_temoins))
    temps: dict[str, float] = {}
    journal: dict[str, Any] = {
        "schema_contrat": contrat.get("schema"), "parametres": {
            "max_par_sujet": max_par_sujet, "part_min_composante": PART_MIN_COMPOSANTE,
            "rapport_clip_min": RAPPORT_CLIP_MIN, "min_decoupes_groupe": MIN_DECOUPES_GROUPE,
            "min_domaines_groupe": MIN_DOMAINES_GROUPE, "part_bits_doublon": PART_BITS_DOUBLON,
            "silhouette_min": SILHOUETTE_MIN, "temoins_par_sujet": max_temoins, "min_temoins": MIN_TEMOINS,
            "votes_meme_individu": VOTES_MEME_INDIVIDU,
            "k": "max(1, min(n-2, round(sqrt(n))))"},
        "requetes": [], "telechargements": [], "doublons_images": [], "decoupes_erreurs": [],
        "doublons_decoupes": [], "decoupes": [], "votes": {}, "exclusions": [], "ancres": {},
        "epreuve_des_ancres": {}, "pannes": [], "temps": temps,
    }
    if contrat.get("schema") not in (None, SCHEMA_CONTRAT):
        journal["avertissement"] = f"contrat de schéma {contrat.get('schema')!r}, {SCHEMA_CONTRAT!r} attendu"
    nommes = sujets_nommes(contrat)
    requetes = {i: construire_requetes(contrat, i) for i in nommes}
    requetes_temoins = {i: construire_requetes_temoins(contrat, i) for i in nommes}
    etats: dict[int, dict[str, Any]] = {i: {"etabli": False, "raison": None, "ancres": [], "retenues": [],
                                           "domaines": [], "attributs": _attributs_non_evalues(),
                                           "categorie": False, "epreuve": EPREUVE_NON_EVALUEE} for i in nommes}

    def echec_global(phase: str, exc: BaseException | str) -> None:
        message = exc if isinstance(exc, str) else f"{type(exc).__name__}: {exc}"
        journal["pannes"].append({"phase": phase, "erreur": str(message)[:400]})
        for etat in etats.values():
            if not etat["raison"]:
                etat["raison"] = f"{phase} impossible : {str(message)[:300]}"

    noeuds: list[Noeud] = []
    sources: list[ImageSource] = []
    similarites = np.zeros((0, 0))
    empreintes_candidats = np.zeros((0, 0))
    decoupeur: Any = None
    if nommes:
        _dire(f"{len(nommes)} sujet(s) nommé(s) ; requêtes : " + " | ".join(r for i in nommes for r in requetes[i]))
        t = time.monotonic()
        candidats = _rechercher(requetes, chercher or chercher_par_defaut, 2 * max_par_sujet, journal)
        temps["recherche_s"] = round(time.monotonic() - t, 2)
        journal["candidats"] = {_texte(sujets_contrat[i].get("nom")): [
            {"url": c.url, "page": c.page, "domaine": domaine(c.page or c.url), "moteur": c.moteur,
             "requetes": c.requetes, "titre": c.titre} for c in liste] for i, liste in candidats.items()}
        _dire(f"recherche : {sum(len(v) for v in candidats.values())} candidats en {temps['recherche_s']} s")

        t = time.monotonic()
        copies = _telecharger(candidats, telecharger or telecharger_par_defaut, cache_dir / "_images",
                              max_par_sujet, journal)
        temps["telechargement_s"] = round(time.monotonic() - t, 2)
        _dire(f"téléchargement : {len(copies)} image(s) en {temps['telechargement_s']} s")
        if not copies:
            echec_global("recherche d'images réelles", "aucune image téléchargée (aucun résultat ou réseau coupé)")

        if copies:
            t = time.monotonic()
            sources = _fusionner_images(copies, journal)
            temps["fusion_doublons_s"] = round(time.monotonic() - t, 2)
            _dire(f"fusion des miroirs : {len(copies)} copies -> {len(sources)} images distinctes")
            t = time.monotonic()
            decoupeur = decouper or DecoupeurBiRefNet(cache_dir / "_detourages")
            try:
                noeuds = _decouper_images(sources, decoupeur, journal)
            except Exception as exc:  # noqa: BLE001 — modèle de détourage absent : dit, pas avalé
                echec_global("détourage", exc)
            finally:
                if hasattr(decoupeur, "fermer"):
                    decoupeur.fermer()
            temps["detourage_s"] = round(time.monotonic() - t, 2)
            if isinstance(decoupeur, DecoupeurBiRefNet):
                journal["detourage"] = {"modele": decoupeur.modele, "calcules": decoupeur.appels,
                                        "depuis_cache": decoupeur.depuis_cache, "fils": decoupeur.fils}
            _dire(f"détourage : {len(noeuds)} découpe(s) distincte(s) en {temps['detourage_s']} s")
            if sources and not noeuds and not journal["pannes"]:
                erreurs = journal["decoupes_erreurs"]
                echec_global("détourage", erreurs[0]["erreur"] if len(erreurs) == len(sources) else
                             f"aucune découpe d'au moins {PART_MIN_COMPOSANTE:.0%} de l'image dans les "
                             f"{len(sources)} images")

        if noeuds:
            carres = [carre_blanc(n.rgba) for n in noeuds]
            par_id = {s.id: s for s in sources}
            t = time.monotonic()
            try:
                _attribuer(noeuds, carres, contrat, nommes, par_id, scorer_texte, journal)
            except Exception as exc:  # noqa: BLE001 — CLIP absent : qui-est-qui impossible, dit
                echec_global("attribution CLIP", exc)
                noeuds_attribues = False
            else:
                noeuds_attribues = True
                # une image de plusieurs sujets (foule, affiche de groupe) n'est pas une découpe du sujet
                _ecarter_pluriels(noeuds, carres, contrat, scorer_texte, journal)
            temps["attribution_s"] = round(time.monotonic() - t, 2)
            if noeuds_attribues:
                t = time.monotonic()
                try:
                    empreintes = np.asarray((embarquer or embarquer_par_defaut)(carres), dtype=np.float64)
                    if empreintes.ndim != 2 or empreintes.shape[0] != len(noeuds):
                        raise RuntimeError(f"empreintes de forme {empreintes.shape}, {len(noeuds)} lignes attendues")
                    empreintes /= np.maximum(np.linalg.norm(empreintes, axis=1, keepdims=True), 1e-12)
                    similarites = empreintes @ empreintes.T
                    empreintes_candidats = empreintes
                except Exception as exc:  # noqa: BLE001 — DINOv2 absent : aucun vote possible, dit
                    echec_global("empreintes DINOv2", exc)
                temps["empreintes_s"] = round(time.monotonic() - t, 2)

        if similarites.shape[0] == len(noeuds) and noeuds:
            t = time.monotonic()
            # Départage visuel relatif des découpes issues de pages multi-sujets (même nature_en)
            # contre les seules graines à provenance exclusive de chaque sujet (zéro hardcoding).
            graines_exclusives: dict[int, list[int]] = {
                i: [m for m, nd in enumerate(noeuds) if nd.sujet == i]
                for i in nommes
            }
            paires_haut = similarites[np.triu_indices(len(noeuds), 1)] if len(noeuds) >= 2 else np.array([0.0])
            mediane_globale = float(np.median(paires_haut)) if paires_haut.size else 0.0
            for m, nd in enumerate(noeuds):
                if nd.sujet is not None or nd.pluriel or len(nd.candidats_partages) < 2:
                    continue
                cands_av_graines = [i for i in nd.candidats_partages if graines_exclusives.get(i)]
                if len(cands_av_graines) < 2:
                    continue
                prox = sorted(
                    ((float(similarites[m, graines_exclusives[i]].mean()), i) for i in cands_av_graines),
                    reverse=True,
                )
                s_best, i_best = prox[0]
                s_second = prox[1][0]
                if (s_best - s_second) >= 0.04 and s_best >= (mediane_globale + 0.06):
                    nd.sujet = i_best
                    nd.decision = "attribuée (ancrage visuel aux graines exclusives)"
            groupes: dict[int, list[int]] = {}
            votes = {i: choisir_tete([m for m, n in enumerate(noeuds) if n.sujet == i], noeuds, similarites)
                     for i in nommes}
            # Les découpes attribuées à un AUTRE sujet de la demande sont une autre identité, pas du hasard,
            # même quand elles n'ont pas formé de groupe (15/11/2026 : un second sujet à 2 découpes servait de
            # « fond » et faisait refuser le premier, pourtant cohérent).
            attribues = {j: [m for m, n in enumerate(noeuds) if n.sujet == j] for j in votes}
            tetes = [v["tete"] if v.get("tete") else attribues[j] for j, v in votes.items()]
            tetes = [t for t in tetes if t]
            # Témoins de même nature, cherchés seulement pour les sujets qui ont une tête à juger : un sujet
            # sans groupe est refusé de toute façon, ses témoins ne coûteraient que du temps.
            avec_tete = [i for i in nommes if votes[i].get("tete")]
            temoins: dict[int, dict[str, Any]] = {}
            if avec_tete and max_temoins > 0:
                t_temoins = time.monotonic()
                urls_candidats = {c.url for liste in candidats.values() for c in liste}
                # le détoureur des candidats, rouvert au besoin (sa session a été rendue après eux)
                decoupeur_t = decoupeur if decoupeur is not None else (
                    decouper or DecoupeurBiRefNet(cache_dir / "_detourages"))
                try:
                    temoins = _preparer_temoins(
                        {i: requetes_temoins[i] for i in avec_tete},
                        {i: _texte(sujets_contrat[i].get("nom")) for i in avec_tete}, noeuds,
                        empreintes_candidats, urls_candidats, chercher=chercher or chercher_par_defaut,
                        telecharger=telecharger or telecharger_par_defaut,
                        decouper=decoupeur_t, embarquer=embarquer or embarquer_par_defaut, cache_dir=cache_dir,
                        nombre=max_temoins, journal=journal, scorer_texte=scorer_texte or scorer_texte_par_defaut,
                        natures={i: _texte(sujets_contrat[i].get("nature_en")) for i in avec_tete})
                except Exception as exc:  # noqa: BLE001 — défense : les témoins ne cassent jamais le vote
                    journal["pannes"].append({"phase": "témoins", "erreur": f"{type(exc).__name__}: {exc}"[:400]})
                    temoins = {i: {"similarites": None, "motif": f"témoins impossibles : {type(exc).__name__}: "
                                                                f"{exc}"[:300]} for i in avec_tete}
                finally:
                    if hasattr(decoupeur_t, "fermer"):
                        decoupeur_t.fermer()
                if isinstance(decoupeur_t, DecoupeurBiRefNet):
                    journal.setdefault("temoins", {})["detourage"] = {
                        "calcules_total": decoupeur_t.appels, "depuis_cache_total": decoupeur_t.depuis_cache}
                temps["temoins_s"] = round(time.monotonic() - t_temoins, 2)
                _dire("témoins de même nature : " + ", ".join(
                    f"{_texte(sujets_contrat[i].get('nom'))} "
                    + (f"{temoins[i]['similarites'].shape[1]} retenus" if temoins.get(i, {}).get("similarites")
                       is not None else f"repli ({temoins.get(i, {}).get('motif')})") for i in avec_tete)
                     + f" en {temps['temoins_s']} s")
            elif avec_tete:
                temoins = {i: {"similarites": None, "motif": "recherche témoin désactivée (max_temoins = 0)"}
                           for i in avec_tete}
            for i in nommes:
                info = temoins.get(i) or {}
                vote = valider_tete(votes[i], similarites, tetes, attribues.get(i, []),
                                    similarites_temoins=info.get("similarites"), motif_repli=info.get("motif"))
                journal["votes"][_texte(sujets_contrat[i].get("nom"))] = vote
                if vote["groupe"]:
                    groupes[i] = vote["groupe"]
                else:
                    etats[i]["raison"] = vote["raison"]
                    etats[i]["categorie"] = bool(vote.get("categorie"))
            groupes = _exclure_croisement(groupes, similarites, noeuds, contrat, journal)
            for i, groupe in groupes.items():
                nom = _texte(sujets_contrat[i].get("nom"))
                domaines_groupe = {noeuds[m].domaine for m in groupe}
                if len(groupe) < MIN_DECOUPES_GROUPE or len(domaines_groupe) < MIN_DOMAINES_GROUPE:
                    etats[i]["raison"] = (f"groupe réduit à {len(groupe)} découpe(s) de {len(domaines_groupe)} "
                                          f"domaine(s) après retrait des découpes plus proches d'un autre sujet")
                    continue
                centralite = _centralites(groupe, similarites)
                dans_groupe = set(groupe)
                exterieurs = [m for m, n in enumerate(noeuds)
                              if (n.sujet is None or n.sujet == i) and m not in dans_groupe]
                nettete = nettetes(groupe, centralite, exterieurs,
                                   [g for j, g in groupes.items() if j != i], similarites)
                max_nettete = max(nettete[m] for m in groupe)
                seuil_sain = max(0.05, 0.55 * max_nettete)

                def _cle_ancre(m: int) -> tuple:
                    sain = nettete[m] >= seuil_sain
                    return (
                        not sain,
                        not (sain and noeuds[m].corps_entier),
                        noeuds[m].bord,
                        -nettete[m],
                        -centralite[m],
                    )

                ordre = sorted(groupe, key=lambda m: (-nettete[m], -centralite[m]))
                medoide = sorted(groupe, key=_cle_ancre)[0]
                autres = [m for m in groupe if noeuds[m].domaine != noeuds[medoide].domaine]
                second = sorted(autres, key=_cle_ancre)[0]
                dossier_sujet = cache_dir / _slug(nom)
                if any(_slug(_texte(sujets_contrat[j].get("nom"))) == _slug(nom) for j in nommes if j != i):
                    dossier_sujet = cache_dir / f"{_slug(nom)}-{i}"
                try:
                    ancres = [str(_ecrire_png(noeuds[m].rgba, dossier_sujet / f"ancre_{rang}_{noeuds[m].id[:10]}.png"))
                              for rang, m in enumerate((medoide, second), start=1)]
                    retenues = [{
                        "chemin": str(_ecrire_png(noeuds[m].rgba, dossier_sujet / "retenues" / f"{noeuds[m].id}.png")),
                        "domaine": noeuds[m].domaine, "source_url": noeuds[m].source_url,
                        "score": round(nettete[m], 4),
                        "corps_entier": bool(noeuds[m].corps_entier),
                        "guillotine_bas": bool(noeuds[m].guillotine_bas),
                        "taille": [noeuds[m].rgba.width, noeuds[m].rgba.height],
                    } for m in ordre]
                except OSError as exc:
                    etats[i]["raison"] = f"écriture des ancres impossible : {exc}"
                    continue
                # Épreuve des ancres : un groupe réel peut être une catégorie (des individus différents qui
                # se ressemblent par le type). Deux sources indépendantes doivent montrer le MÊME individu.
                nature_sujet = _texte(sujets_contrat[i].get("nature_en")) or _texte(sujets_contrat[i].get("nature"))
                epreuve = _epreuve_des_ancres(meme_individu, ancres,
                                              [noeuds[medoide].domaine, noeuds[second].domaine], nature_sujet)
                journal["epreuve_des_ancres"][nom] = epreuve
                etats[i]["epreuve"] = epreuve["resultat"]
                if epreuve["motif"] and epreuve["motif"].startswith("panne"):
                    journal["pannes"].append({"phase": "épreuve des ancres", "sujet": nom, "erreur": epreuve["motif"]})
                vote_i = journal["votes"][nom]
                indistinct = vote_i.get("indistinct_des_temoins")
                if epreuve["resultat"] == EPREUVE_DIFFERENTS:
                    raison = RAISON_CATEGORIE_ANCRES + (f" ; et {indistinct}" if indistinct else "")
                    etats[i].update({"categorie": True, "raison": raison})
                    vote_i["categorie"] = True
                    if indistinct:
                        vote_i["decision_temoins"] = ("catégorie : tête indistincte des témoins ET individus "
                                                      "différents selon l'épreuve des ancres")
                    continue
                if indistinct and epreuve["resultat"] == EPREUVE_MEME:
                    vote_i["decision_temoins"] = (
                        "établi : la nature désigne déjà cette identité — les témoins n'étaient pas des "
                        "étrangers mais le sujet lui-même (épreuve des ancres : même individu)")
                elif indistinct:
                    # la vision ne peut pas trancher (a) catégorie ou (b) nature = sujet : l'ancienne
                    # référence décide, comme avant les témoins — jamais une catégorie sans le juge
                    repli = vote_i.get("repli_ancienne_reference") or {}
                    if not repli.get("tenue"):
                        etats[i]["raison"] = (f"{repli.get('raison') or 'ancienne référence non tenue'} ; "
                                              f"de plus, {indistinct} ; l'épreuve des ancres n'a pas tranché "
                                              f"({epreuve.get('motif')})")
                        vote_i["decision_temoins"] = ("non établi : tête indistincte des témoins, épreuve des "
                                                      "ancres non évaluée, ancienne référence non tenue")
                        continue
                    vote_i["decision_temoins"] = (
                        f"établi par repli : tête indistincte des témoins, épreuve des ancres non évaluée "
                        f"({epreuve.get('motif')}) ; l'ancienne référence ({repli.get('reference')}, silhouette "
                        f"{repli.get('silhouette')}) tient, comme avant les témoins")
                compte: dict[str, int] = {}
                for m in groupe:
                    compte[noeuds[m].domaine] = compte.get(noeuds[m].domaine, 0) + 1
                etats[i].update({"etabli": True, "raison": None, "ancres": ancres, "retenues": retenues,
                                 "domaines": sorted(compte, key=lambda d: (-compte[d], d))})
                if corroborer_alternatives and epreuve["resultat"] == EPREUVE_MEME:
                    etats[i]["vues_alternatives"] = _corroborer_vues_alternatives(
                        i, vote_i, groupes, noeuds, similarites, (temoins.get(i) or {}).get("similarites"),
                        (medoide, second), ancres, nature_sujet, meme_individu, dossier_sujet, contrat, journal)
                journal["ancres"][nom] = [{"decoupe": noeuds[m].id, "chemin": chemin, "domaine": noeuds[m].domaine,
                                           "nettete": round(nettete[m], 4), "centralite": round(centralite[m], 4),
                                           "corps_entier": bool(noeuds[m].corps_entier)}
                                          for m, chemin in zip((medoide, second), ancres)]
                journal["votes"][nom]["membres_finals"] = [
                    {"decoupe": noeuds[m].id, "nettete": round(nettete[m], 4), "centralite": round(centralite[m], 4)}
                    for m in ordre]
            temps["vote_s"] = round(time.monotonic() - t, 2)

        if decrire is not None:
            for i in nommes:
                if not etats[i]["etabli"]:
                    continue
                try:
                    etats[i]["attributs"] = _normaliser_attributs(
                        decrire(list(etats[i]["ancres"]), _texte(sujets_contrat[i].get("nature_en"))))
                except Exception as exc:  # noqa: BLE001 — vision muette : non évalué, jamais inventé
                    journal["pannes"].append({"phase": "attributs", "sujet": _texte(sujets_contrat[i].get("nom")),
                                              "erreur": f"{type(exc).__name__}: {exc}"[:300]})

    for n in noeuds:
        # Chaque découpe reste visible (petit PNG, une fois par contenu) : une décision du vote doit
        # pouvoir être relue image par image, retenue ou non.
        chemin_decoupe = cache_dir / "_decoupes" / f"{n.id}.png"
        try:
            if not chemin_decoupe.is_file():
                _ecrire_png(n.rgba, chemin_decoupe)
        except OSError:
            chemin_decoupe = None
        journal["decoupes"].append({
            "id": n.id, "chemin": str(chemin_decoupe) if chemin_decoupe else None, "image": n.image_id,
            "domaine": n.domaine, "source_url": n.source_url, "page": n.page,
            "bbox": n.bbox, "part_image": round(n.part, 4), "corps_entier": bool(n.corps_entier),
            "guillotine_bas": bool(n.guillotine_bas), "banniere_ou_logo": bool(n.banniere_ou_logo),
            "sujet": _texte(sujets_contrat[n.sujet].get("nom")) if n.sujet is not None else None,
            "decision": n.decision, "scores_texte": n.scores_texte,
            "pluriel": bool(n.pluriel), "ecart_pluriel": n.ecart_pluriel,
            "sujet_pressenti": (_texte(sujets_contrat[n.sujet_pressenti].get("nom"))
                                if n.sujet_pressenti is not None else None)})

    for i in nommes:
        if not etats[i]["etabli"] and not etats[i]["raison"]:
            etats[i]["raison"] = "aucune découpe attribuée au sujet"
    dossier = {
        "schema": SCHEMA,
        "demande": demande,
        "sujets": [{
            "index": i,
            "nom": _texte(sujets_contrat[i].get("nom")),
            "nature_en": _texte(sujets_contrat[i].get("nature_en")),
            "etabli": bool(etats[i]["etabli"]),
            "raison": etats[i]["raison"],
            "ancres": etats[i]["ancres"],
            "retenues": etats[i]["retenues"],
            "vues_alternatives": etats[i].get("vues_alternatives", []),
            "attributs": etats[i]["attributs"],
            "requetes": requetes[i],
            "domaines": etats[i]["domaines"],
            "categorie": bool(etats[i]["categorie"]),
            "epreuve_des_ancres": etats[i]["epreuve"],
            "requetes_temoins": requetes_temoins[i],
        } for i in nommes],
        "duree_s": round(time.monotonic() - debut, 2),
    }
    temps["total_s"] = dossier["duree_s"]
    for sujet in dossier["sujets"]:
        _dire(f"{sujet['nom']} : " + ("ÉTABLI, ancres " + ", ".join(sujet["ancres"]) if sujet["etabli"]
                                      else ("CATÉGORIE — " if sujet["categorie"] else "non établi — ")
                                      + str(sujet["raison"])))
    if journal_dir is not None:
        journal_dir = Path(journal_dir).expanduser().resolve()
        journal_dir.mkdir(parents=True, exist_ok=True)
        try:
            from importlib import import_module

            journal["modeles"] = import_module("modeles_locaux").etat_modeles() if "modeles_locaux" in sys.modules else None
        except Exception:  # noqa: BLE001
            journal["modeles"] = None
        (journal_dir / "identite.json").write_text(
            json.dumps(_json_propre(dossier | {"journal": journal}), ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            ecrire_planche(dossier, journal_dir / "planche_identite.png", journal=journal)
        except Exception as exc:  # noqa: BLE001 — la planche est un témoin, pas une condition
            _dire(f"planche non écrite : {type(exc).__name__}: {exc}")
    return dossier


# ---------------------------------------------------------------------------
#  Planche de contact
# ---------------------------------------------------------------------------

_POLICES_TTF = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
)


def _police(taille: int):
    for chemin in _POLICES_TTF:
        if Path(chemin).is_file():
            try:
                return ImageFont.truetype(chemin, taille)
            except Exception:  # noqa: BLE001
                pass
    try:
        return ImageFont.load_default(size=taille)
    except TypeError:  # Pillow ancien : police bitmap sans taille
        return ImageFont.load_default()


def _tronquer_texte(dessin: ImageDraw.ImageDraw, texte: str, police, max_px: int) -> str:
    if max_px <= 8 or not texte:
        return texte
    try:
        if dessin.textlength(texte, font=police) <= max_px:
            return texte
    except Exception:  # noqa: BLE001
        return texte[:max(1, max_px // 7)]
    lo, hi = 0, len(texte)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if dessin.textlength(texte[:mid] + "…", font=police) <= max_px:
            lo = mid
        else:
            hi = mid - 1
    return (texte[:lo] + "…") if lo < len(texte) else texte


def _couper_lignes(dessin: ImageDraw.ImageDraw, texte: str, police, max_px: int, max_lignes: int = 4) -> list[str]:
    """Le texte coupé en lignes de moins de `max_px` pixels (aux espaces), au plus `max_lignes`."""
    lignes: list[str] = []
    courante = ""
    for mot in str(texte).split():
        essai = f"{courante} {mot}".strip()
        try:
            tient = dessin.textlength(essai, font=police) <= max_px
        except Exception:  # noqa: BLE001
            tient = len(essai) * 7 <= max_px
        if tient or not courante:
            courante = essai
        else:
            lignes.append(courante)
            courante = mot
    if courante:
        lignes.append(courante)
    if len(lignes) > max_lignes:
        lignes = lignes[:max_lignes - 1] + [_tronquer_texte(dessin, " ".join(lignes[max_lignes - 1:]), police, max_px)]
    return [_tronquer_texte(dessin, ligne, police, max_px) for ligne in lignes]


def _damier(taille: tuple[int, int], case: int = 10) -> Image.Image:
    fond = Image.new("RGB", taille, (236, 236, 236))
    dessin = ImageDraw.Draw(fond)
    for y in range(0, taille[1], case):
        for x in range((y // case % 2) * case, taille[0], 2 * case):
            dessin.rectangle((x, y, x + case - 1, y + case - 1), fill=(206, 206, 206))
    return fond


def _vues_ecartees(sujet: dict, journal: dict) -> list[tuple[str, str, str]]:
    """Découpes attribuées au sujet mais non retenues, rangées par composante du vote (groupe de tête d'abord)."""
    nom = sujet.get("nom")
    retenues = {Path(r["chemin"]).stem for r in sujet.get("retenues", [])}
    vote = (journal.get("votes") or {}).get(nom) or {}
    proximite = vote.get("proximite_groupe_de_tete") or {}
    rang_composante = {i: k for k, c in enumerate(vote.get("composantes") or []) for i in c["decoupes"]}
    vues = []
    for d in journal.get("decoupes") or []:
        if d.get("sujet") != nom or d["id"] in retenues or not d.get("chemin"):
            continue
        rang = rang_composante.get(d["id"])
        etiquette = "isolée" if rang is None else ("tête" if rang == 0 else f"comp {rang}")
        vues.append((d["chemin"], f"{etiquette} · {d.get('domaine')} · {proximite.get(d['id'], '')}",
                     "tete" if rang == 0 else "ecartee"))
    vues.sort(key=lambda v: (v[2] != "tete", v[1]))
    return vues


def ecrire_planche(dossier: dict, chemin: Path, journal: dict | None = None, vignette: int = 168,
                   par_ligne: int = 8) -> Path:
    """Planche PNG, par sujet : ancres (cadre vert), découpes retenues (gris), puis — avec le journal — les
    découpes attribuées au sujet que le vote a écartées (cadre rouge ; orange pour le groupe de tête d'un
    sujet non établi), avec leur proximité moyenne au groupe de tête. Sur damier : l'alpha est visible."""
    police, police_titre = _police(12), _police(16)
    couleurs = {"ancre": (0, 150, 60), "retenue": (170, 170, 170), "tete": (230, 140, 0), "ecartee": (200, 40, 40),
                "temoin": (40, 90, 200), "contredite": (150, 40, 170), "plurielle": (110, 70, 30)}
    largeur = 12 + par_ligne * (vignette + 8)
    mesure = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    blocs: list[tuple[str, list[str], list[tuple[str, list[tuple[str, str, str]]]]]] = []
    journal = journal or {}
    for sujet in dossier.get("sujets", []):
        nom = sujet.get("nom")
        etat = ("ÉTABLI" if sujet.get("etabli") else "CATÉGORIE (sujet générique)" if sujet.get("categorie")
                else "NON ÉTABLI")
        epreuve = sujet.get("epreuve_des_ancres")
        titre = f"{nom} ({sujet.get('nature_en')}) : {etat}" + (f" · épreuve des ancres : {epreuve}" if epreuve else "")
        vote = (journal.get("votes") or {}).get(nom) or {}
        details = [f"raison : {sujet.get('raison')}"] if sujet.get("raison") else []
        if vote.get("reference"):
            details.append(f"référence de la silhouette : {vote.get('reference')} (médiane "
                           f"{vote.get('reference_mediane')}, silhouette {vote.get('silhouette')}) — "
                           f"{vote.get('reference_motif') or ''}")
        if vote.get("indistinct_des_temoins"):
            repli = vote.get("repli_ancienne_reference") or {}
            details.append(f"constat : {vote['indistinct_des_temoins']} — ancienne référence "
                           f"{repli.get('reference')} (silhouette {repli.get('silhouette')}, "
                           f"{'tenue' if repli.get('tenue') else 'non tenue'})")
        if vote.get("decision_temoins"):
            details.append(f"décision : {vote['decision_temoins']}")
        lignes_texte = [ligne for d in details for ligne in _couper_lignes(mesure, d, police, largeur - 24)]
        retenues_par_id = {Path(r["chemin"]).stem[:10]: r for r in sujet.get("retenues", [])}

        def _tag_completude(info: dict | None, path_str: str) -> str:
            if isinstance(info, dict) and isinstance(info.get("taille"), (list, tuple)) and len(info["taille"]) >= 2:
                h_val = int(info["taille"][1])
                ent = bool(info.get("corps_entier", True))
                return (" · entier" if ent else " · tronqué") if h_val >= 96 else ""
            try:
                with Image.open(path_str) as im:
                    if im.height >= 96:
                        comp = evaluer_completude_decoupe(im, False)
                        return " · entier" if comp["corps_entier"] else " · tronqué"
            except Exception:  # noqa: BLE001
                pass
            return ""

        gardees = []
        for k, c in enumerate(sujet.get("ancres", []), 1):
            cle_id = Path(c).stem.rsplit("_", 1)[-1]
            info = retenues_par_id.get(cle_id) or {}
            dom_lbl = info.get("domaine", "?")
            gardees.append((c, f"ancre {k} · {dom_lbl}{_tag_completude(info, c)}", "ancre"))
        for r in sujet.get("retenues", []):
            gardees.append((r["chemin"], f"{r.get('domaine')} · {r.get('score')}{_tag_completude(r, r['chemin'])}",
                            "retenue"))
        rangees: list[tuple[str, list[tuple[str, str, str]]]] = [("gardées (ancres, retenues)", gardees)]
        rapport = (journal.get("epreuve_des_ancres") or {}).get(nom) or {}
        if rapport.get("resultat") == EPREUVE_DIFFERENTS:
            rangees.append(("ancres contredites : deux individus différents selon l'épreuve", [
                (c, f"ancre {k} · {d}", "contredite")
                for k, (c, d) in enumerate(zip(rapport.get("ancres") or [], rapport.get("domaines") or []), 1)]))
        if journal:
            rangees.append(("attribuées, écartées par le vote", _vues_ecartees(sujet, journal)))
            plurielles = [(d["chemin"], f"plusieurs · {d.get('domaine')} · {d.get('ecart_pluriel')}", "plurielle")
                          for d in journal.get("decoupes") or []
                          if d.get("pluriel") and d.get("sujet_pressenti") == nom and d.get("chemin")]
            if plurielles:
                rangees.append(("écartées avant le vote : image de plusieurs sujets (écart de logits « plusieurs » − "
                                "« un » ≥ ln 2)", plurielles))
            temoins_s = ((journal.get("temoins") or {}).get("par_sujet") or {}).get(nom)
            if temoins_s is not None:
                vues_t = [(t["chemin"], f"témoin · {t.get('domaine')}", "temoin")
                          for t in temoins_s.get("retenus") or [] if t.get("chemin")]
                requetes_t = " | ".join(temoins_s.get("requetes") or []) or "aucune requête"
                rangees.append((f"témoins de même nature (« {requetes_t} », sans le nom)"
                                + ("" if temoins_s.get("reference") == "utilisee"
                                   else f" — repli : {temoins_s.get('motif')}"), vues_t))
        blocs.append((titre, lignes_texte, rangees))
    hauteur_ligne = vignette + 28

    def lignes(vues: list) -> int:  # une rangée vide ne garde que son en-tête « : aucune »
        return math.ceil(len(vues) / par_ligne)

    hauteur = 12 + sum(32 + 16 * len(textes) + sum(lignes(v) * hauteur_ligne + 20 for _, v in rangees)
                       for _, textes, rangees in blocs)
    planche = Image.new("RGB", (largeur, max(hauteur, 60)), (255, 255, 255))
    dessin = ImageDraw.Draw(planche)
    y = 12
    for titre, textes, rangees in blocs:
        dessin.text((12, y), _tronquer_texte(dessin, titre, police_titre, largeur - 24),
                    fill=(20, 20, 20), font=police_titre)
        y += 32
        for ligne in textes:
            dessin.text((12, y), ligne, fill=(60, 60, 60), font=police)
            y += 16
        for entete, vues in rangees:
            entete = entete + ("" if vues else " : aucune")
            dessin.text((12, y), _tronquer_texte(dessin, entete, police, largeur - 24), fill=(90, 90, 90), font=police)
            y += 20
            for position, (fichier, legende, genre) in enumerate(vues):
                x = 12 + (position % par_ligne) * (vignette + 8)
                yy = y + (position // par_ligne) * hauteur_ligne
                case = _damier((vignette, vignette))
                try:
                    with Image.open(fichier) as image:
                        image = image.convert("RGBA")
                        image.thumbnail((vignette - 8, vignette - 8))
                        case.paste(image, ((vignette - image.width) // 2, (vignette - image.height) // 2), image)
                except Exception:  # noqa: BLE001 — fichier disparu : la case le montre vide
                    pass
                planche.paste(case, (x, yy))
                dessin.rectangle((x - 2, yy - 2, x + vignette + 1, yy + vignette + 1), outline=couleurs[genre],
                                 width=1 if genre == "retenue" else 3)
                dessin.text((x, yy + vignette + 4), _tronquer_texte(dessin, legende, police, vignette),
                            fill=(40, 40, 40), font=police)
            y += lignes(vues) * hauteur_ligne
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    planche.save(chemin)
    return chemin


# ---------------------------------------------------------------------------
#  CLI
# ---------------------------------------------------------------------------

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dossier d'identité des sujets nommés par accord d'images réelles")
    parser.add_argument("--contrat", required=True, help="fichier JSON du contrat aurora.lecture-demande.v2")
    parser.add_argument("--cache", default=str(CACHE_PAR_DEFAUT),
                        help="dossier des images, détourages et ancres (hors de l'arborescence servie)")
    parser.add_argument("--journal", help="dossier où écrire identite.json et planche_identite.png")
    parser.add_argument("--max-par-sujet", type=int, default=16)
    parser.add_argument("--max-temoins", type=int, default=TEMOINS_PAR_SUJET,
                        help="témoins de même nature par sujet (0 : ancienne référence seule)")
    parser.add_argument("--epreuve-des-ancres", action="store_true",
                        help="soumettre les deux ancres à la vision locale (même individu ?)")
    args = parser.parse_args(argv)
    # Borne locale au processus CLI (lue par torch à son import) : le poste est partagé.
    os.environ.setdefault("OMP_NUM_THREADS", str(_fils_cpu()))
    sortie = sys.stdout
    try:
        contrat = json.loads(Path(args.contrat).read_text(encoding="utf-8"))
        if not isinstance(contrat, dict):
            raise ValueError("le contrat n'est pas un objet JSON")
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"schema": SCHEMA, "erreur": f"contrat illisible : {type(exc).__name__}: {exc}"},
                         ensure_ascii=False), file=sortie, flush=True)
        return 2
    with contextlib.redirect_stdout(sys.stderr):  # une bibliothèque bavarde ne casse pas la ligne JSON
        options: dict[str, Any] = {"max_par_sujet": args.max_par_sujet, "max_temoins": args.max_temoins}
        if args.epreuve_des_ancres:
            options["meme_individu"] = meme_individu_par_defaut
        dossier = etablir(contrat, Path(args.cache), Path(args.journal) if args.journal else None, **options)
    print(json.dumps(_json_propre(dossier), ensure_ascii=False), file=sortie, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
