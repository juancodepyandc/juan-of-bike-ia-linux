"""Lecture d'une demande en français en exigences d'assemblage, par le modèle de langage local.

Le modèle fait le travail sémantique d'un ingénieur : quelles pièces (et pourquoi), en quelle
matière, par quel procédé, posées comment les unes par rapport aux autres, et comment chaque
paire est assemblée. Il ne donne aucune coordonnée : les positions sont des contacts
(« dessus de », « centré sur »), le moteur natif calcule la géométrie, choisit vis, jeux et
longueurs par règles, et mesure tout.

Contrat JSON validé (`engineering_assembly.normaliser`) ; une réponse hors contrat est renvoyée
au modèle avec la liste exacte des écarts et, quand l'écriture choisie n'existe pas (« dedans » une
pièce pleine), l'écriture attendue ; un défaut répété mot pour mot est signalé comme tel. Un modèle injoignable ou qui ne
tient pas dans la mémoire libre est dit tel quel : jamais de lecture inventée.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from application import engineering_standards as normes
from application.engineering_assembly import TYPES_LIAISON, ErreurConception, normaliser
from application.engineering_composants import CATEGORIES

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
SCHEMA = "aurora.exigences-assemblage.v1"
PREFERENCES = ("orcarouter/Qwen3.8-27B-Uncensored:latest", "qwen3-coder:30b", "qwen3-vl:30b",
               "qwen3-vl:8b-instruct", "qwen3-vl:8b")

MATIERES = sorted(normes.MATIERES)
CATEGORIES_COMPOSANTS = sorted(CATEGORIES) + ["autre"]
PROCEDES = sorted(normes.PROCEDES)

SCHEMA_JSON: dict[str, Any] = {
    "type": "object",
    "properties": {
        "assemblage": {"type": "boolean"},
        "titre": {"type": "string"},
        "fonctions": {"type": "array", "items": {"type": "string"}},
        "procede": {"type": "string", "enum": PROCEDES},
        "matiere": {"type": "string", "enum": MATIERES},
        "pieces": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string"}, "nom": {"type": "string"}, "fonction": {"type": "string"},
                "quantite": {"type": "integer"},
                "forme": {"type": "string", "enum": ["plaque", "bloc", "barre", "cylindre", "tube", "bac", "equerre"]},
                "dimensions_mm": {"type": "array", "items": {"type": "number"}},
                "paroi_mm": {"type": "number"},
                "ouverture": {"type": "string", "enum": ["dessus", "dessous", "avant", "arriere", "gauche", "droite"]},
                "assemblage_angles": {"type": "string", "enum": ["queue_aronde", "emmanchement", "vis", "colle", "soudure"]},
                "matiere": {"type": "string", "enum": MATIERES},
                "procede": {"type": "string", "enum": PROCEDES},
                "origine": {"type": "string", "enum": ["fabrique", "achete"]},
                "reference": {"type": "string"},
                "categorie": {"type": "string", "enum": CATEGORIES_COMPOSANTS},
                "parametres": {"type": "object", "properties": {"pas_mm": {"type": "number"},
                                                                 "nombre_pales": {"type": "integer"}}},
                "axe": {"type": "string", "enum": ["x", "y", "z"]},
                "position": {"type": "object", "properties": {
                    "par_rapport_a": {"type": "string"},
                    "cote": {"type": "string", "enum": ["dessus", "dessous", "avant", "arriere", "gauche", "droite", "dedans",
                                                        "traverse"]},
                    "axe": {"type": "string", "enum": ["x", "y", "z"]},
                    "sortie": {"type": "string", "enum": ["dessus", "dessous", "avant", "arriere", "gauche", "droite"]},
                    "depassement_mm": {"type": "number"},
                    "centre_sur": {"type": "string"},
                    "alignement": {"type": "object", "properties": {
                        "x": {"type": "string", "enum": ["min", "centre", "max"]},
                        "y": {"type": "string", "enum": ["min", "centre", "max"]},
                        "z": {"type": "string", "enum": ["min", "centre", "max"]}}},
                    "decalage_mm": {"type": "array", "items": {"type": "number"}},
                    "hauteur_mm": {"type": "number"},
                    "radial": {"type": "object", "properties": {"rayon_extremite_mm": {"type": "number"},
                                                                "recouvrement_mm": {"type": "number"}}},
                    "orientation_deg": {"type": "number"}},
                    "required": ["par_rapport_a", "cote"]},
                "motif": {"type": "object", "properties": {
                    "type": {"type": "string", "enum": ["polaire", "lineaire"]}, "nombre": {"type": "integer"},
                    "angle_depart_deg": {"type": "number"}, "pas_mm": {"type": "number"},
                    "direction": {"type": "string", "enum": ["x", "y"]}}},
                "trous_existants": {"type": "object", "properties": {
                    "vis": {"type": "string"}, "entraxe_mm": {"type": "array", "items": {"type": "number"}},
                    "diametre_cercle_mm": {"type": "number"}, "nombre": {"type": "integer"},
                    "profondeur_mm": {"type": "number"}, "degagement_central_mm": {"type": "number"}}},
            },
            "required": ["id", "nom", "fonction", "quantite", "forme", "dimensions_mm", "origine"]}},
        "liaisons": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "entre": {"type": "array", "items": {"type": "string"}},
                "type": {"type": "string", "enum": list(TYPES_LIAISON)},
                "bord": {"type": "string", "enum": ["avant", "arriere", "gauche", "droite", "dessus", "dessous"]},
                "variante": {"type": "string", "enum": ["moraillon", "grenouillere", "crochet"]},
                "demontable": {"type": "boolean"}, "effort_N": {"type": "number"},
                "amplitude_deg": {"type": "number"}, "justification": {"type": "string"},
                "axe": {"type": "string", "enum": ["x", "y", "z"]}, "course_mm": {"type": "number"},
                "pas_mm": {"type": "number"}, "sens": {"type": "string", "enum": ["droite", "gauche"]},
                "filetage": {"type": "string", "enum": ["trapezoidal", "metrique"]}, "arret_axial": {"type": "boolean"}},
            "required": ["entre", "type", "demontable", "justification"]}},
        "hypotheses": {"type": "array", "items": {"type": "string"}},
        "contraintes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["assemblage", "titre", "fonctions", "pieces", "liaisons", "hypotheses"],
}

CONSIGNE = (
    "Tu es ingénieur de conception mécanique. On te donne une demande d'objet. Pense comme un ingénieur : "
    "quelles pièces sont nécessaires et pour quelle fonction, en quelle matière et par quel procédé, où se trouve "
    "chacune par rapport aux autres, et surtout COMMENT chaque paire de pièces est assemblée, et pourquoi.\n"
    "Repère : X de gauche à droite vu de face, Y de l'avant vers l'arrière, Z de bas en haut.\n"
    "Dimensions_mm selon la forme : plaque, bloc, barre : [X, Y, Z] ; bac (pièce creuse ouverte : boîte, caisse, "
    "boîtier, tiroir) : [X, Y, Z] extérieurs avec paroi_mm et ouverture ; cylindre : [diamètre, hauteur] ; tube : "
    "[diamètre extérieur, diamètre intérieur, hauteur] ; equerre : [longueur, aile horizontale, aile verticale, épaisseur]. "
    "Une barre qui rayonne (bras) a sa longueur selon X.\n"
    "Règles :\n"
    "- La quincaillerie n'est JAMAIS une pièce : vis, boulons, écrous, rondelles, charnières, broches, goupilles, "
    "tourillons, aimants, clips, colle, cordons de soudure sont des LIAISONS entre deux pièces. Le moteur les "
    "dimensionne selon les normes et les fabrique lui-même (une charnière produit ses nœuds sur les deux pièces et sa "
    "broche). Ne décris donc que les pièces de l'objet et les composants achetés qu'il intègre. EXCEPTION : la vis, "
    "l'axe ou la tige d'un MÉCANISME (vis de manœuvre qu'on tourne, axe sur lequel une pièce tourne, tige sur laquelle "
    "une pièce coulisse) fait partie de l'objet : c'est une PIÈCE de forme cylindre.\n"
    "- Si la demande nomme un objet que l'assemblage porte, accueille ou tient (support POUR une enceinte, étui POUR un "
    "téléphone, socle DE lampe), déclare cet objet : comme pièce achetée (origine achete, enveloppe estimée, masse_kg) "
    "posée sur la pièce qui le reçoit (tablette, berceau, butée), ou dans \"charges\" : [{\"objet\", \"dimensions_mm\", "
    "\"masse_kg\", \"interface\": \"<pièce qui le porte>\"}]. L'assemblage doit réellement le porter.\n"
    "- Une pièce creuse est UNE pièce de forme bac, même en bois : le moteur la découpe lui-même en panneaux si le "
    "procédé l'exige et choisit l'assemblage des angles (tu peux l'imposer avec assemblage_angles si la demande le dit).\n"
    "- Un composant acheté (moteur, carte électronique, batterie, roulement, capteur) a origine achete, une forme "
    "enveloppe simple et ses dimensions usuelles ; si son motif de fixation est connu, renseigne trous_existants "
    "(vis « M3 », entraxe_mm ou diametre_cercle_mm et nombre, profondeur_mm du filet, degagement_central_mm si un axe dépasse).\n"
    "- Un composant acheté a aussi une categorie quand il en a une : " + ", ".join(sorted(CATEGORIES)) + " (sinon autre). "
    "Ses dimensions sont son enveloppe réelle : moteur_brushless et roulement [diamètre, hauteur] axe z, helice "
    "[diamètre, hauteur du moyeu] posée sur l'axe du moteur (cote dessus du moteur, liée au moteur), batterie_lipo, "
    "carte_electronique, moteur_pas_a_pas et servomoteur [X, Y, Z]. Le moteur dessine le composant réel dans cette "
    "enveloppe : n'invente pas de pièces pour ses détails (cloche, pales, fils). Pour une hélice, donne sa "
    "désignation dans reference (« 5045 », « 10x4.5 ») ou parametres pas_mm et nombre_pales : le moteur cale ses "
    "pales à ce pas réel ; camera [X, Y, Z] objectif vers l'avant ; roue [diamètre, largeur] avec son axe.\n"
    "- La première pièce est la base : sans position. Chaque autre pièce a une position par rapport à une pièce déjà "
    "décrite : cote (dessus, dessous, avant, arriere, gauche, droite, dedans pour l'intérieur d'un bac avec "
    "hauteur_mm au-dessus du fond) ; centre_sur pour se centrer sur une autre pièce que celle du contact ; alignement "
    "pour affleurer un bord (min ou max selon x, y, z) ; decalage_mm ; radial (rayon_extremite_mm ou "
    "recouvrement_mm) pour une barre qui rayonne autour du centre.\n"
    "- « dedans » ne vaut QUE pour l'intérieur d'un bac. Une tige, un axe ou une vis qui passe À TRAVERS une pièce "
    "pleine a cote traverse, avec axe (x, y ou z : la direction de la tige), sortie (le côté par où elle dépasse) et "
    "depassement_mm (combien elle dépasse de ce côté), decalage_mm pour l'écarter du centre. Le moteur perce lui-même "
    "l'alésage, au jeu qui convient à la liaison, dans CHAQUE pièce que la tige rencontre : chacune doit avoir une "
    "liaison avec la tige. Une pièce posée au bout d'une tige (bouton, volant) est coaxiale par défaut.\n"
    "- quantite : nombre d'exemplaires identiques de la pièce (4 bras = UNE pièce avec quantite 4). Respecte les "
    "nombres de la demande. Pour une quantité > 1, ajoute un motif (polaire avec nombre et angle_depart_deg, ou "
    "lineaire avec nombre, pas_mm, direction). Une pièce posée sur une pièce répétée est répétée avec elle.\n"
    "- liaisons : une par paire de pièces assemblées. Types : vis ; boulon_ecrou (peut traverser plusieurs pièces "
    "empilées, liste-les de haut en bas) ; emmanchement (goupilles ou tourillons) ; clip (encliquetage élastique) ; "
    "charniere (couvercle ou porte qui pivote sur un bord) ; colle ; soudure ; queue_aronde ; loquet (fermeture "
    "VISIBLE posée en façade sur le joint de la pièce mobile et de son support, du côté qui s'ouvre : variante "
    "moraillon, grenouillere ou crochet si la demande la nomme, sinon le moteur la choisit selon la matière et la place) ; "
    "aimant (fermeture magnétique cachée, seulement si la demande veut une fermeture invisible ou aimantée) ; sangle (sangle auto-agrippante qui plaque une pièce sur une autre sans l'usiner : le moyen démontable de "
    "tenir un composant acheté SANS trous de fixation, batterie, réservoir, module ; la pièce porteuse doit dépasser de "
    "quelques millimètres de chaque côté pour ses fentes) ; et les liaisons de MOUVEMENT : glissiere (une pièce coulisse sur une autre ou sur une tige : axe et "
    "course_mm obligatoires), pivot (une tige tourne dans la pièce qu'elle traverse ; arret_axial true par défaut, le "
    "moteur pose épaulement et goupille ; une roue, un roulement, une poulie ou un disque qui tourne sur la pièce qui "
    "le porte : liaison pivot entre eux deux, la pièce ronde posée contre la face que son axe traverse, SANS déclarer "
    "d'arbre — le moteur crée l'arbre emmanché dans le porteur, la rondelle d'appui et l'arrêt en bout d'arbre, écrou "
    "autofreiné pour une roue, anneau élastique pour un roulement, goupille pour une pièce fabriquée ; jamais colle ni "
    "vis pour une roue qui doit tourner), helicoidale (une vis traverse la pièce taraudée : un tour avance d'un pas ; "
    "pas_mm et filetage facultatifs, le moteur prend la norme, trapézoïdale par défaut). Une tige serrée dans une pièce "
    "qu'elle traverse : emmanchement. Une vis qui fait avancer une pièce : la vis traverse la pièce taraudée "
    "(helicoidale) et la pièce entraînée (pivot), la pièce entraînée coulisse sur son guidage (glissiere) ; ces axes sont "
    "parallèles, et la course de la vis doit couvrir celle de la pièce. Choisis selon la "
    "fonction et justifie : démontable ou non, pièce mobile ou non, matières, effort, aspect. Une fermeture est une "
    "liaison démontable entre la pièce mobile et son support qui s'ouvre SANS OUTIL, jamais vis ni boulon : un loquet, "
    "un fermoir, un verrou, un moraillon, une grenouillère ou un crochet demandés sont une liaison loquet (visible) ; "
    "aimant seulement pour une fermeture invisible, cachée ou magnétique ; clip pour un encliquetage. bord : côté de l'objet où se trouve la liaison "
    "(une charnière de couvercle est en général à l'arrière, un loquet à l'avant). effort_N seulement si la demande "
    "permet de l'estimer.\n"
    "- Toute pièce doit être reliée aux autres par au moins une liaison.\n"
    "Invariants géométriques (le moteur refuse une lecture qui les viole) :\n"
    "- Un motif polaire répartit des exemplaires par rotation autour d'un centre (bras rayonnants, pièces sur un "
    "cercle) ; ses exemplaires restent sur leur référence. Des exemplaires aux coins d'une base rectangulaire ne sont pas "
    "sur un cercle : quantite n, decalage_mm [x, y] vers UN coin, sans motif — le moteur pose les copies symétriques.\n"
    "- Un logement (bac, berceau) laisse autour de la pièce qu'il reçoit la place de ses fixations : de chaque côté "
    "où passe une sangle, au moins 5 mm de face libre ; là où passe une vis, au moins le diamètre de sa tête + 2 mm, "
    "et jamais une tête sous une pièce posée dessus.\n"
    "- Une pièce placée entre deux autres tient dans le jour qui les sépare : jour ≥ sa dimension dans cette direction.\n"
    "- Les trous de fixation d'une plaque (carte, platine) sont dans sa grande face, à au moins 3 mm de ses bords : "
    "entraxe ≤ dimension − 2 × (3 + rayon du trou) ; la plaque repose SUR ses entretoises.\n"
    "- Deux pièces qui pivotent l'une sur l'autre (mâchoires, branches, leviers) se font face : empilées selon l'axe "
    "du pivot et superposées là où il passe, jamais bout à bout.\n"
    "- Une pièce posée dessus une plaque repose sur sa grande face : une tablette, un plateau, un fond, un bras "
    "horizontal ont leur épaisseur en Z (troisième cote) ; une plaque contre un mur a son épaisseur selon Y.\n"
    "- « dedans » ne s'écrit que dans une pièce creuse (bac) ; entre deux pièces pleines, une pièce se pose dans le "
    "jour qui les sépare (ouvre ou écarte ces pièces assez pour elle).\n"
    "- Une tige traversante sort par l'un de ses deux bouts : sortie le long de son axe (axe x : gauche ou droite ; "
    "axe y : avant ou arriere ; axe z : dessus ou dessous).\n"
    "- Toute pièce que la demande nomme (entretoises, plots, supports, cales) est déclarée comme pièce.\n"
    "Avant de répondre, vérifie : chaque pièce contenue est plus petite que l'intérieur de son contenant (jeux de ses "
    "fixations compris) ; chaque liaison relie deux pièces qui se touchent par une face aux positions écrites ; chaque "
    "nombre de la demande est respecté. Corrige ce qui ne l'est pas.\n"
    "- Ce que la demande ne précise pas (dimensions, matière, procédé) est une hypothèse raisonnable : écris-la dans "
    "hypotheses.\n"
    "- assemblage vaut false si la demande ne décrit pas un objet à concevoir en pièces assemblées (personnage, "
    "animal, sculpture, paysage) ; dans ce cas pieces et liaisons peuvent être vides.\n"
    "Réponds uniquement par le JSON."
)


# --------------------------------------------------------------------------- choix du modèle selon la mémoire réelle

def _memoire_libre_go() -> float:
    libre = 0.0
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for ligne in f:
                if ligne.startswith("MemAvailable:"):
                    libre = int(ligne.split()[1]) / 1024 / 1024
    except OSError:
        pass
    try:
        sortie = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=10)
        libre += sum(float(x) for x in sortie.stdout.split()) / 1024
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return libre


def _modeles() -> tuple[dict[str, float], set[str]]:
    tailles, charges = {}, set()
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=8) as r:
            for m in json.loads(r.read().decode()).get("models", []):
                tailles[m["name"]] = m.get("size", 0) / 1e9
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/ps", timeout=8) as r:
            charges = {m["name"] for m in json.loads(r.read().decode()).get("models", [])}
    except Exception:  # noqa: BLE001 — Ollama injoignable : liste vide, l'appelant le dira
        pass
    return tailles, charges


def _memoire_gpu():
    """Le module qui fait de la place sur la carte graphique, commun à toute la génération 3D."""
    services = str(Path(__file__).resolve().parent / "python-services")
    if services not in sys.path:
        sys.path.insert(0, services)
    import memoire_gpu
    return memoire_gpu


def faire_place_pour(prefere: str | None = None, dire: Callable[[str], None] | None = None) -> dict[str, Any] | None:
    """Avant de choisir un modèle : rendre la mémoire graphique que d'autres programmes gardent sans s'en servir.

    Le choix du modèle dépend de la mémoire libre. Sans cette libération, une carte encore pleine des modèles
    d'image de la demande précédente fait choisir un petit modèle, ou charger le grand à moitié et échouer en
    cours de réponse (« CUDA error: out of memory », banc du 21/11/2026).
    """
    tailles, charges = _modeles()
    ordre = ([prefere] if prefere else []) + [m for m in PREFERENCES if m != prefere]
    vise = next((m for m in ordre if m in tailles), None)
    if vise is None:
        return None
    return _memoire_gpu().faire_place(tailles[vise] * 1024, garder=[vise] if vise in charges else [], dire=dire)


def choisir_modele(prefere: str | None = None) -> dict[str, Any]:
    """Premier modèle de la liste qui tient dans RAM + VRAM libres (le swap ne compte pas)."""
    tailles, charges = _modeles()
    if not tailles:
        return {"ok": False, "raison": "Ollama injoignable ou aucun modèle installé"}
    ordre = [prefere] if prefere else []
    ordre += [m for m in PREFERENCES if m not in ordre]
    libre = _memoire_libre_go()
    for nom in ordre:
        if nom in charges:
            return {"ok": True, "modele": nom, "raison": "déjà chargé", "memoire_libre_go": round(libre, 1)}
    for nom in ordre:
        if nom in tailles and tailles[nom] + 2.5 <= libre:
            return {"ok": True, "modele": nom, "raison": f"{tailles[nom]:.1f} Go ≤ {libre:.1f} Go libres",
                    "memoire_libre_go": round(libre, 1)}
    return {"ok": False, "raison": f"aucun modèle de la liste ne tient dans {libre:.1f} Go libres (RAM + VRAM)",
            "memoire_libre_go": round(libre, 1)}


MARGE_CALCUL_MO = 3000.0      # tampons de calcul, cache des clés/valeurs et projecteur d'image restés sur la carte


def _couches_sur_carte(modele: str, essai: int) -> int | None:
    """Nombre de couches à poser sur la carte quand la répartition automatique d'Ollama l'a fait déborder : la
    mémoire graphique libre, moins une marge pour les tampons de calcul, divisée par la taille d'une couche ;
    15 % de moins à chaque nouvel essai. None si la carte ou le modèle ne se lisent pas."""
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{OLLAMA_URL}/api/show",
                                                           data=json.dumps({"model": modele}).encode()), timeout=15) as r:
            info = json.loads(r.read().decode()).get("model_info", {})
        couches = next(int(v) for k, v in info.items() if k.endswith(".block_count"))
    except Exception:  # noqa: BLE001 — sans le nombre de couches, la répartition reste celle d'Ollama
        return None
    tailles, _ = _modeles()
    vram = _memoire_gpu()._lire_vram()
    if modele not in tailles or not vram or couches <= 0:
        return None
    par_couche = tailles[modele] * 1024 / (couches + 1)
    n = int((vram["libre_mo"] - MARGE_CALCUL_MO) / par_couche * 0.85 ** essai)
    return max(0, min(couches + 1, n))


# Couches posées sur la carte qui ont permis une réponse, par modèle : le tour suivant les reprend d'emblée. Sans
# elles, chaque tour (mesuré le 05/12, run drone n° 4) rechargeait le modèle en répartition automatique, manquait de
# mémoire, libérait la carte et rechargeait encore : trois chargements de 18 Go par tour au lieu d'aucun.
_REPARTITION_RETENUE: dict[str, int] = {}


CONSIGNE_CONVERSION = (
    "Tu reçois la réponse d'un ingénieur qui décrit un assemblage, en JSON partiel, en prose ou mêlée d'explications. "
    "Recopie-la dans l'objet JSON du schéma imposé, sans rien concevoir ni corriger : mêmes pièces, mêmes cotes, mêmes "
    "positions, mêmes liaisons. Ce qu'elle ne dit pas reste absent.")


def _interroger(modele: str, messages: list[dict[str, str]], timeout_s: float = 1200.0,
                format_impose: dict[str, Any] | None = None) -> str:
    # format_impose : schéma JSON appliqué par Ollama. Bug connu d'Ollama (issues 14645 et 15260) : avec « think: false »,
    # le format est IGNORÉ sur les modèles qui raisonnent (observé ici le 14/11 et au 4e tour du run 2) ; avec think
    # omis, il est appliqué. Ce mode omet donc think et garde le num_ctx de la lecture (un num_ctx différent ferait
    # recharger le modèle).
    # Mesuré le 14/11/2026 (Ollama 0.31.1) : avec « think: false », le modèle 27B ignore entièrement le
    # schéma imposé et répond en prose ; sans ce paramètre il réfléchit puis respecte le schéma. On
    # laisse donc la réflexion (budget de jetons en conséquence).
    # Par défaut : lecture rapide (sans réflexion, JSON demandé par la consigne puis validé et réparé). Mesuré le
    # 14/11 : ~1,5 min par tour, contre 6 à plus de 30 min avec réflexion (modèle partagé GPU/CPU, budget de jetons
    # parfois épuisé avant le JSON). AURORA_ASSEMBLAGE_REFLEXION=1 rend la réflexion et le schéma imposé.
    if format_impose is not None:
        corps = {"model": modele, "stream": False, "format": format_impose,
                 "options": {"temperature": 0.0, "num_predict": 6000, "num_ctx": 16384}, "messages": messages}
    elif os.environ.get("AURORA_ASSEMBLAGE_REFLEXION", "0") != "1":
        corps = {"model": modele, "stream": False, "format": "json", "think": False,
                 "options": {"temperature": 0.1, "num_predict": 6000, "num_ctx": 16384}, "messages": messages}
    else:
        corps = {"model": modele, "stream": False, "format": SCHEMA_JSON,
                 "options": {"temperature": 0.1, "num_predict": 14000, "num_ctx": 20480}, "messages": messages}
    sans_reflexion_retiree = place_refaite = False
    reparti = 0
    if modele in _REPARTITION_RETENUE:
        corps["options"]["num_gpu"] = _REPARTITION_RETENUE[modele]
    while True:
        requete = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=json.dumps(corps).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(requete, timeout=timeout_s) as reponse:
                contenu = str(json.loads(reponse.read().decode("utf-8")).get("message", {}).get("content", ""))
            if "num_gpu" in corps["options"]:
                _REPARTITION_RETENUE[modele] = int(corps["options"]["num_gpu"])
            return contenu
        except urllib.error.HTTPError as exc:
            texte = exc.read().decode("utf-8", "replace")[:300]
            if not sans_reflexion_retiree and "think" in texte.lower():
                corps.pop("think", None)        # modèle sans mode de réflexion
                sans_reflexion_retiree = True
                continue
            if not place_refaite and _memoire_gpu().est_un_manque_de_memoire(texte):
                # La mémoire a manqué EN COURS de réponse : un autre programme tenait la carte quand le modèle
                # s'est chargé. Tout rendre, y compris ce modèle mal réparti, puis le recharger une fois.
                place_refaite = True
                bilan = _memoire_gpu().faire_place()
                print("PROGRESS:memoire:manque de mémoire graphique pendant la conception, %s Mo rendus — nouvel essai"
                      % ("?" if bilan.get("apres_mo") is None else round(bilan["apres_mo"])), flush=True)
                continue
            if place_refaite and reparti < 3 and _memoire_gpu().est_un_manque_de_memoire(texte):
                # La carte est libre et le modèle déborde encore : la répartition automatique d'Ollama est trop
                # juste pour cette carte (mesuré le 05/12 : 38 couches sur 66, puis 177 Mo de tampon refusés).
                # Couches posées explicitement d'après la mémoire libre mesurée, de moins en moins.
                couches = _couches_sur_carte(modele, reparti)
                reparti += 1
                if couches is not None:
                    _memoire_gpu().faire_place()
                    corps["options"]["num_gpu"] = couches
                    print(f"PROGRESS:memoire:répartition d'Ollama trop juste, {couches} couches sur la carte — nouvel essai",
                          flush=True)
                    continue
            raise RuntimeError(f"Ollama HTTP {exc.code} : {texte}") from exc


def _est_un_delai_depasse(exc: BaseException) -> bool:
    """Délai de réponse du modèle dépassé (socket, urllib) — pas une erreur de lecture ni une panne du service."""
    vus: set[int] = set()
    e: BaseException | None = exc
    while e is not None and id(e) not in vus:
        vus.add(id(e))
        if isinstance(e, TimeoutError) or "timed out" in str(e).lower():
            return True
        e = getattr(e, "reason", None) if isinstance(getattr(e, "reason", None), BaseException) else (e.__cause__ or e.__context__)
    return False


def _extraire(texte: str) -> dict[str, Any] | None:
    texte = re.sub(r"<think>.*?</think>", "", texte, flags=re.S)
    debut, fin = texte.find("{"), texte.rfind("}")
    if debut < 0 or fin <= debut:
        return None
    try:
        v = json.loads(texte[debut:fin + 1])
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def lire_exigences(demande: str, *, interroger: Callable[[list[dict[str, str]]], str] | None = None,
                   modele: str | None = None, verifier: Callable[[dict[str, Any]], str | None] | None = None,
                   reparations: int = 2, journal: list[dict[str, Any]] | None = None,
                   convertir: Callable[[str], str] | None = None) -> dict[str, Any]:
    """Exigences validées, ou {"ok": False, "raison": …}. `verifier` peut refuser une lecture valide
    au contrat mais inconstructible (pièces qui ne se touchent pas…) : son message est renvoyé au modèle."""
    demande = " ".join(str(demande or "").split())
    journal = journal if journal is not None else []
    if not demande:
        return {"ok": False, "raison": "demande vide"}
    choix = {"ok": True, "modele": modele or "fourni"}
    if interroger is None:
        try:
            faire_place_pour(modele)
        except Exception as exc:  # noqa: BLE001 — la libération est un secours : sa panne est dite, le choix se fait quand même
            journal.append({"memoire_gpu": f"libération impossible : {exc!r}"[:200]})
        choix = choisir_modele(modele)
        if not choix["ok"]:
            return {"ok": False, "raison": choix["raison"], "schema": SCHEMA}
        nom = choix["modele"]

        def interroger(messages):  # noqa: E306
            return _interroger(nom, messages)

        if convertir is None:
            def convertir(texte_libre):  # noqa: E306
                # appel court au schéma imposé (think omis) : la réponse libre recopiée en objet, sans reconcevoir
                return _interroger(nom, [{"role": "system", "content": CONSIGNE_CONVERSION},
                                         {"role": "user", "content": texte_libre[:24000]}], format_impose=SCHEMA_JSON)
    messages = [{"role": "system", "content": CONSIGNE}, {"role": "user", "content": demande}]
    derniere = None
    lecture_precedente = None
    tour = 0
    relances_delai: set[int] = set()
    while tour < reparations + 1:
        try:
            texte = interroger(messages)
            brut = _extraire(texte)
            if brut is None:
                # Prose au lieu de l'objet (observé au 4e tour du run réel du 5/12, malgré format=json : Ollama ignore
                # la contrainte de sortie quand la réflexion est coupée). Ce n'est pas un défaut de conception : le
                # tour n'est pas consommé, le modèle est relancé une fois pour l'objet seul, son explication gardée.
                texte_prose = texte
                if convertir is not None:
                    # le schéma est imposé à un appel de conversion (think omis) : il ne peut pas répondre en prose
                    journal.append({"tour": tour + 1, "conversion_schema": True, "reponse": texte[:2000]})
                    brut = _extraire(convertir(texte_prose))
                    if brut is not None:
                        texte = json.dumps(brut, ensure_ascii=False)
                if brut is None:
                    journal.append({"tour": tour + 1, "relance_json": True, "reponse": texte[:2000]})
                    texte = interroger(messages + [
                        {"role": "assistant", "content": texte_prose[:12000]},
                        {"role": "user", "content": "Ta réponse n'est pas l'objet JSON demandé. Applique exactement ce que "
                                                    "tu viens d'expliquer et renvoie UNIQUEMENT l'objet JSON complet (toutes "
                                                    "les pièces et toutes les liaisons), sans aucun texte avant ni après."}])
                    brut = _extraire(texte)
        except Exception as exc:  # noqa: BLE001 — panne du modèle : dite, pas maquillée
            if _est_un_delai_depasse(exc) and tour not in relances_delai:
                # Délai dépassé (run drone n° 4 du 05/12, 4e tour : machine chargée, modèle partagé carte/processeur) :
                # ce n'est pas un défaut de lecture. Le tour est relancé une fois, avec la répartition de couches qui a
                # déjà répondu (_REPARTITION_RETENUE, reprise par _interroger) ; il ne compte pas dans les réparations.
                relances_delai.add(tour)
                journal.append({"tour": tour + 1, "delai_depasse": True, "erreur": str(exc)[:300],
                                "relance": "même tour, répartition retenue"})
                print(f"PROGRESS:lecture:délai dépassé au tour {tour + 1}, tour relancé une fois", flush=True)
                continue
            return {"ok": False, "raison": f"modèle indisponible : {exc}", "schema": SCHEMA, "modele": choix.get("modele")}
        journal.append({"tour": tour + 1, "reponse": brut if brut is not None else texte[:2000]})
        if brut is None:
            ecart = "la réponse n'est pas un objet JSON"
        elif brut.get("assemblage") is False:
            return {"ok": True, "assemblage": False, "schema": SCHEMA, "exigences": brut, "modele": choix.get("modele"),
                    "tours": tour + 1}
        else:
            try:
                normaliser(brut)
                ecart = verifier(brut) if verifier else None
            except ErreurConception as exc:
                ecart = str(exc)
            if not ecart:
                return {"ok": True, "assemblage": True, "schema": SCHEMA, "exigences": brut,
                        "modele": choix.get("modele"), "tours": tour + 1}
        repete = ecart == derniere or (brut is not None and brut == lecture_precedente)
        derniere = ecart
        lecture_precedente = brut
        journal[-1]["ecart"] = ecart
        consigne = "Ta réponse a ces défauts, corrige-les et renvoie le JSON complet : " + ecart
        if repete:
            # Lecture revenue inchangée après un écart : le constat ne lui a pas suffi, le répéter ne sert à rien
            # (run drone n° 4 : tours 2 et 3 identiques). Le vérificateur donne le remède chiffré qu'il a mesuré.
            remede = getattr(verifier, "remede", None)
            chiffre = None
            if callable(remede) and brut is not None:
                try:
                    chiffre = remede(brut)
                except Exception as exc:  # noqa: BLE001 — le remède est une aide : sa panne est dite, le tour continue
                    journal[-1]["remede_erreur"] = repr(exc)[:200]
            if chiffre:
                journal[-1]["remede"] = chiffre
                consigne = ("Ta lecture est revenue sans changement après le même défaut : ne la renvoie pas telle quelle. "
                            "Voici le remède concret, chiffré sur ta conception ; applique-le et renvoie le JSON complet : "
                            + chiffre)
            else:
                consigne += (" — C'est EXACTEMENT le même défaut qu'à ta réponse précédente : ne réécris pas la même position "
                             "ni la même liaison, emploie l'écriture que ce message indique.")
        messages = messages + [{"role": "assistant", "content": texte[:12000]}, {"role": "user", "content": consigne}]
        tour += 1
    return {"ok": False, "raison": f"lecture hors contrat après {reparations + 1} essais : {derniere}", "schema": SCHEMA,
            "modele": choix.get("modele")}
