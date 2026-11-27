#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""anatomie_vues_3d.py — Moteur universel de compréhension anatomique VLM & synthèse 3D multi-vues.

Résout à la source (sans aucun hardcoding de personnage ni d'objet) l'échec des reconstructions
3D neurales lorsque les images d'ancrage sont :
  - des aplats cartoon/anime/BD 2D à contours d'encre ;
  - des poses non canoniques ou tricherie de perspective 2D (profil hurlant, bras levés en V
    ou tendus devant le visage, aileron dorsal / crête / queue dessiné sur le flanc).

Pipeline universel en 3 étapes :
  1. `analyser_anatomie_et_vue_sujet(ancres, nom="", nature="")` :
     Extraction VLM structurée de la morphologie, des couleurs exactes, du style 2D/3D, de
     l'angle d'ancre, des appendices médians du dos (X=0, -Z) et de la cible canonique 3D
     en A-pose symétrique.
  2. `synthetiser_face_3d_canonique(ancres, anatomie, output_dir, stem)` :
     Synthèse FLUX.2 conditionnée par les ancres réelles d'une vraie vue de FACE (0°) 3D CGI
     volumétrique en A-pose, filtrée par une porte VLM stricte à 5 critères avec retries
     ciblés, puis détourage RGBA centré 1024×1024 (marge 8 %).
  3. `generer_multivues_anatomiques_3d(face_3d_png, ancres, anatomie, output_dir, stem)` :
     Libération VRAM (< 2500 MiB), MV-Adapter multi-vues (90°, 180°, 270°), contrôle VLM
     anti-yeux dans le dos et anti-oubli d'appendice dorsal, enrichissement orthographique
     FLUX (90°/270°/180°) aligné à la même hauteur `y` lorsque nécessaire, et déchargement
     complet Ollama + ComfyUI avant TRELLIS.2.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

ICI = Path(__file__).resolve().parent
REPO_ROOT = ICI.parents[1]
if str(ICI) not in sys.path:
    sys.path.insert(0, str(ICI))

OLLAMA_URL = os.environ.get("AURORA_OLLAMA_URL", "http://127.0.0.1:11434")
COMFY_BASE = os.environ.get("AURORA_COMFY_URL", "http://127.0.0.1:8188")

FACE_3D_CRITERIA = (
    "meme_personnage",
    "vraie_vue_de_face_0_deg",
    "deux_bras_apose_separes",
    "pas_appendice_dorsal_sur_flanc",
    "volume_3d_plein_corps_entier",
)

_REMBG_SESSIONS: dict[str, Any] = {}

_NO_CLOTHING_WORDS = (
    "clothing", "clothes", "outfit", "garments", "shorts", "trunks",
    "trousers", "pants", "shirt", "t-shirt", "swimwear", "shoes", "boots",
)

_NEG_CLOTHING_CLAUSE_RX = re.compile(
    r"\b(?:no|without|zero|unclothed|naked|nude|bare|aucun[e]?|sans)\s+"
    r"(?:clothes|clothing|outfit|garments?|shorts?|trunks?|trousers?|pants?|shirts?|t-shirts?|sleeves?(?:/gloves)?|gloves?|apparel|attire|shoes|v[eê]tements?)\b",
    re.I,
)


def _as_bool(val: Any, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        norm = val.strip().casefold()
        if norm in {"true", "oui", "yes", "vrai", "1"}:
            return True
        if norm in {"false", "non", "no", "faux", "0"}:
            return False
    return default


def _normaliser_angle(val: Any) -> str:
    txt = str(val or "").strip().casefold()
    txt = "".join(
        c for c in unicodedata.normalize("NFD", txt) if unicodedata.category(c) != "Mn"
    )
    if any(k in txt for k in ("profil", "profile", "side", "lateral", "90")):
        return "profil"
    if any(k in txt for k in ("trois", "3/4", "three", "quarter", "oblique", "diagonal")):
        return "trois_quarts"
    if any(k in txt for k in ("face", "front", "0")):
        return "face"
    return "trois_quarts"


def _clean_text(val: Any, fallback: str = "") -> str:
    txt = re.sub(r"\s+", " ", str(val or "")).strip(" ,.")
    return txt if txt else fallback


def _sanitize_positive_text(text: str, proper_name: str = "") -> str:
    """Retire le nom propre (qui réveille les a priori textuels) et les formulations
    négatives de vêtements que FLUX.2 dessinerait littéralement."""
    out = str(text or "")
    if proper_name and proper_name.strip():
        for tok in re.split(r"[\s,;/]+", proper_name.strip()):
            tok_c = tok.strip()
            if len(tok_c) >= 2:
                out = re.sub(
                    r"(?<!\w)" + re.escape(tok_c) + r"(?:['’]s)?(?!\w)",
                    "",
                    out,
                    flags=re.I,
                )
    out = _NEG_CLOTHING_CLAUSE_RX.sub("natural bare body", out)
    out = re.sub(r"\s{2,}", " ", out).strip(" ,.")
    return out


def _detect_clothing_presence(morph_en: str, vetements_flag: Any = None) -> bool:
    if isinstance(vetements_flag, bool):
        return vetements_flag
    low = (morph_en or "").lower()
    if _NEG_CLOTHING_CLAUSE_RX.search(low) or "bare body" in low or "no clothing" in low:
        return False
    try:
        import reference_identite
        cleaned = _NEG_CLOTHING_CLAUSE_RX.sub("", low)
        return bool(reference_identite.nomme_une_chose_portee(cleaned))
    except Exception:
        return bool(
            re.search(
                r"\b(shirt|jacket|coat|dress|skirt|shorts|trousers|pants|jeans|uniform|suit|armor|hat|helmet|shoes|boots|scarf|gloves|cape)\b",
                _NEG_CLOTHING_CLAUSE_RX.sub("", low),
            )
        )


_NONE_TOKENS = {"none", "aucun", "aucune", "no", "n/a", "nil", "nothing", "ras", ""}


def _has_accessories_or_clothing(anatomie: dict[str, Any] | None) -> bool:
    """Vrai si vêtements, accessoires (écharpe, bracelet, lunettes...) ou marques/modif vestimentaire présents."""
    a = anatomie or {}
    if a.get("vetements_presents") or a.get("modification_vestimentaire"):
        return True
    acc = str(a.get("accessoires_et_marques_en") or "").strip().lower()
    if acc and acc not in _NONE_TOKENS:
        return True
    modifs = str(a.get("modifications_demandees") or "").strip().lower()
    if modifs and re.search(
        r"\b(scarf|echarpe|écharpe|hat|chapeau|cap|casquette|glasses|lunettes|shirt|jacket|cape|"
        r"crown|couronne|necklace|collar|bracelet|clothes|vetement|vêtement|garment|armor|outfit)\b",
        modifs,
    ):
        return True
    return False


def _resolve_facial_profile(anatomie: dict[str, Any] | None) -> str:
    """Résout le profil facial (visage_plat par défaut, jamais de biais museau de chien)."""
    a = anatomie or {}
    prof = str(a.get("profil_facial_type") or "").strip().lower()
    if prof in {"visage_plat", "museau_court", "museau_allonge"}:
        return prof
    txt = " ".join(
        str(a.get(k) or "") for k in ("tete_face_canonique_en", "morphologie_espece_en", "proportions_corps_en")
    ).lower()
    if any(k in txt for k in ("projecting", "protruding", "elongated", "long snout", "shark snout", "canine muzzle")) and (
        "snout" in txt or "muzzle" in txt
    ):
        return "museau_allonge"
    if "short muzzle" in txt or "short snout" in txt:
        return "museau_court"
    return "visage_plat"


# Appendice dorsal saillant, lu dans la réponse LIBRE du modèle de vision (repli : l'analyse pose désormais la
# question booléenne `a_appendice_dorsal_saillant`, qui prime, voir `analyser_anatomie_et_vue_sujet`).
# Historique mesuré (bancs et contre-preuves du 21/11/2026) :
#   - Astérix : « none (back and rear are completely smooth) » — 41 caractères — dépassait l'ancienne borne de
#     longueur (40) et valait « saillant » : la vue de dos était refusée « appendice absent » ;
#   - deux lois grammaticales successives (« la tête négative vaut absence sauf conjonction de contraste », puis
#     « sauf déterminant indéfini hors attribut ») se trompaient dans les deux sens : « None, the back is smooth
#     with a flat profile », « No dorsal fin, a smooth rounded back », « There is no dorsal fin » valaient
#     « saillant » ; « Bony plates run along the spine », « des piquants courent… » (pluriels sans déterminant)
#     valaient « absent ». Une classe fermée de MOTS GRAMMATICAUX ne dit pas si une chose est posée.
# Loi retenue : la réponse répond à une question qui ÉNUMÈRE ce qu'elle cherche (crête, crinière, nageoire,
# épines, crête osseuse, ailes, queue, protubérance : question de `analyser_anatomie_et_vue_sujet`). Une chose
# est posée quand une proposition AFFIRME un nom de cette classe morphologique (définition : la classe des
# appendices médians dorsaux et caudaux de la question, avec leurs synonymes anatomiques anglais/français ;
# aucune espèce, aucun sujet). Un nom de la classe est NIÉ quand une négation le précède dans sa proposition
# (« no fin », « there is no dorsal fin ») ou quand la proposition est « nom : négation » (« fins: none »).
# Un nom précédé d'une préposition de lieu n'est qu'un repère (« from nape to tail », « de la nuque à la
# queue »). « spine » / « épine » au SINGULIER est la colonne (« along the spine ») ; au pluriel, des épines.
# Une glose de la surface (« the back is smooth with a flat profile ») ne nomme rien de la classe : elle ne pose
# rien. Une réponse SANS aucune négation garde l'ancien sens (« saillant ») : elle décrit ce que porte le dos.
# Quatrième contre-preuve (21/11/2026), deux défauts de la loi précédente :
#   - une négation placée APRÈS le nom (« dorsal fin absent », « fin is missing », « tail not visible », « a dorsal
#     fin is not present ») ou distributive (« Neither fin nor spikes ») n'était pas lue : « saillant » sur un dos
#     lisse ;
#   - un appendice dont le nom n'est pas dans la classe (« a row of osteoderms », « a bony keel », « bristles »)
#     était lu « absent » dès qu'une négation apparaissait ailleurs dans la phrase.
# Loi complétée : un nom de la classe est aussi NIÉ par un prédicat négatif qui le SUIT (copule facultative puis
# « absent / missing / none / not … »). Une proposition affirmative qui ne nomme rien de la classe pose une chose
# dès qu'elle contient un mot de contenu qui n'est NI un mot grammatical, NI un mot de la surface (dos, corps,
# profil, silhouette…), NI un qualificatif de lissé (smooth, flat, rounded, lisse…) : la classe ouverte est celle
# des appendices (on ne peut pas en énumérer tous les noms), la classe FERMÉE est celle des façons de dire « le dos
# est lisse » (définition : vocabulaire de la question « none only if back and rear are completely smooth » et
# des gloses relevées dans les réponses des bancs et contre-preuves du 21/11/2026). Les adverbes en « -ly » sont
# des modifieurs. Le booléen de la vision (`a_appendice_dorsal_saillant`) prime toujours (`_dos_saillant`).
_RX_NEGATION = re.compile(
    r"(?:^|(?<=[\s(\[\"'«]))(?:none|no|not|nothing|n/a|nil|never|without|lacks?|lacking|absent|absente|absents|"
    r"absentes|missing|neither|nor|aucun|aucune|aucuns|aucunes|rien|sans|pas|ni|non|jamais|manquant|manquante|"
    r"manquants|manquantes)(?=[\s,.;:!?)\]\"'»]|$)|n['’]t\b")
# Tête négative d'une réponse entière (« Absent », « none: … ») : même classe, ancrée au début.
_RX_REPONSE_NEGATIVE = re.compile(
    r"^\W*(?:none|no|not|nothing|n/a|nil|never|without|absent|absente|absents|absentes|missing|neither|aucun|"
    r"aucune|rien|sans|pas|ni|non|jamais|manquant|manquante)\b")
_RX_SEPARATEUR_PROPOSITION = re.compile(
    r"[.,;!?()\[\]—–]|\s-\s|\b(?:and|et|but|except|however|although|though|apart\s+from|instead|rather|whereas|"
    r"mais|sauf|cependant|except[eé]|plut[oô]t|en\s+revanche|au\s+lieu|[aà]\s+la\s+place)\b")
# Classe morphologique des appendices médians dorsaux et caudaux (voir la loi ci-dessus). Pluriels réguliers.
_RX_APPENDICE_DORSAL = re.compile(
    r"\b(?:fins?|spines|spikes?|spiky|quills?|plates?|scutes?|ridges?|crests?|manes?|sails?|"
    r"frills?|horns?|humps?|tufts?|feathers?|wings?|tails?|protrusions?|protuberances?|appendages?|"
    r"nageoires?|ailerons?|[eé]pines|piquants?|piques|plaques?|cr[eê]tes?|crini[eè]res?|collerettes?|cornes?|"
    r"bosses?|touffes?|plumes?|ailes?|queues?|protub[eé]rances?|excroissances?|appendices?)\b")
# Prépositions de lieu (classe fermée anglais/français) : le nom qui suit est un repère, pas une chose posée.
_RX_REPERE_DE_LIEU = re.compile(
    r"(?:\b(?:to|from|toward|towards|along|down|near|at|until|till|onto|into)|(?:^|\s)(?:à|au|aux|jusqu['’]à|"
    r"jusqu['’]au|vers))\s+(?:(?:the|its|their|la|le|les|l['’]|sa|son|ses)\s*)?$")
# Prédicat négatif qui SUIT le nom : copule facultative, adverbes en -ly facultatifs, puis la négation.
_RX_NEGATION_APRES = re.compile(
    r"^\s*(?:(?:is|are|was|were|seems?|appears?|est|sont|semble|semblent|reste|restent)\s+)?(?:\w+ly\s+)*"
    r"(?:absent|absente|absents|absentes|missing|none|lacking|manquant|manquante|manquants|manquantes|"
    r"not\b|n['’]t\b|pas\b|non\b|nowhere\b)")
# Mots grammaticaux (articles, pronoms, copules, prépositions, auxiliaires, numéraux usuels ; anglais/français).
_MOTS_GRAMMATICAUX = frozenset("""
a an the this that these those its it it's their his her one any some there here is are was were be been being
has have had having with of on in at to from along down up over by for as like into onto across around near
which who whose very quite so too just only also all both each every entire whole overall either
looks look looking seems seem appears appear resembles resemble shaped
le la les l un une des du de d au aux ce cet cette ces son sa ses leur leurs il elle ils elles est sont a ont
avec sur sous dans en par pour comme le long tout toute tous toutes très seulement aussi y
""".split())
# Surface et repères du corps : ce que la glose d'absence décrit (« the back is smooth », « le dos est lisse »).
_MOTS_DE_SURFACE = frozenset("""
back backs rear body torso surface surfaces profile silhouette outline contour shape skin spine midline middle
center centre nape neck head shoulders shoulder hips hip waist character subject figure creature line top area
side sides region view image images
dos arriere arrière corps torse surface profil silhouette contour forme peau colonne epine épine milieu centre nuque cou tete
tête epaules épaules hanches taille personnage sujet figure creature créature ligne haut zone cote côté côtés
region région vue image
""".split())
# Qualificatifs du lissé et de l'absence (question : « none only if back and rear are completely smooth »).
_MOTS_DE_LISSE = frozenset("""
smooth smoothly flat plain bare clean even uniform uninterrupted unbroken featureless rounded round curved
simple continuous regular soft gentle visible present shown applicable seen dome domed arc arched
lisse lisses plat plate plats plates uni unie nu nue propre uniforme uniformes arrondi arrondie arrondis
rond ronde courbe simple continu continue regulier régulier reguliere régulière doux douce visible visibles
dome dôme bombe bombé bombée semble ressemble
present présent presente présente
""".split())
_RX_MOT = re.compile(r"[a-zàâäçéèêëîïôöùûüÿœæ'’]+")


def _pose_une_chose_hors_classe(proposition: str) -> bool:
    """Une proposition AFFIRMATIVE (sans négation, sans nom de la classe) pose-t-elle une chose ?

    Oui dès qu'un mot de contenu n'est ni grammatical, ni de surface, ni un qualificatif du lissé (adverbes en
    « -ly » exclus) : « a row of osteoderms along the back », « a bony keel », « bristles along the spine »."""
    for mot in _RX_MOT.findall(proposition):
        mot = mot.strip("'’")
        if mot.startswith(("l'", "l’", "d'", "d’")):
            mot = mot[2:]
        if mot.endswith(("'s", "’s")):
            mot = mot[:-2]  # possessif anglais : « the character's back »
        if len(mot) <= 1 or mot.endswith("ly") or mot in _MOTS_GRAMMATICAUX or mot in _MOTS_DE_SURFACE \
                or mot in _MOTS_DE_LISSE:
            continue
        return True
    return False


def _affirme_un_appendice(proposition: str) -> bool:
    """La proposition affirme-t-elle un appendice dorsal (nom de la classe ni nié ni simple repère, ou chose posée
    hors de la classe dans une proposition affirmative) ?"""
    if ":" in proposition:
        etiquette, valeur = proposition.split(":", 1)
        if _RX_REPONSE_NEGATIVE.match(valeur.strip()):
            return False  # « fins: none »
        proposition = f"{etiquette} {valeur}"
    noms = list(_RX_APPENDICE_DORSAL.finditer(proposition))
    for m in noms:
        avant = proposition[:m.start()]
        if _RX_NEGATION.search(avant) or _RX_REPERE_DE_LIEU.search(avant):
            continue
        if _RX_NEGATION_APRES.match(proposition[m.end():]):
            continue  # « dorsal fin absent », « fin is missing », « tail not visible »
        return True
    if noms or _RX_NEGATION.search(proposition):
        return False
    return _pose_une_chose_hors_classe(proposition)


def _has_salient_dorsal_appendage(appendices_en: str) -> bool:
    low = unicodedata.normalize("NFC", (appendices_en or "").strip().lower())
    if not low or low in {"none", "aucun", "aucune", "no", "n/a", "nil", "nothing", "ras"}:
        return False
    if not _RX_NEGATION.search(low):
        return True
    propositions = [p.strip(" ,") for p in _RX_SEPARATEUR_PROPOSITION.split(low)]
    return any(_affirme_un_appendice(p) for p in propositions if p)


def _dos_saillant(anatomie: dict[str, Any] | None) -> bool:
    """Le dos porte-t-il un appendice saillant ? Le booléen de la vision (`a_appendice_dorsal_saillant`) PRIME ;
    le texte libre n'est lu qu'à défaut de booléen (quatrième contre-preuve du 21/11/2026 : la consigne
    MV-Adapter écrivait « back has dorsal fin absent » en relisant le texte seul, et les consignes FLUX faisaient
    un OU entre les deux, si bien qu'un booléen faux de la vision était écrasé par le texte)."""
    a = anatomie or {}
    booleen = _booleen3(a.get("a_appendice_dorsal_saillant"))
    if booleen is not None:
        return booleen
    _, _, _, _, dos = _flags_anatomiques(a)
    return _has_salient_dorsal_appendage(dos)


def decharger_ollama_vram(ollama_url: str | None = None, timeout_s: float = 15.0) -> int:
    """Décharge immédiatement tous les modèles Ollama résidents de la VRAM/RAM et attend l'éviction."""
    base = (ollama_url or os.environ.get("AURORA_OLLAMA_URL") or OLLAMA_URL).rstrip("/")
    unloaded = 0
    try:
        with urllib.request.urlopen(f"{base}/api/ps", timeout=min(8.0, timeout_s)) as r:
            payload = json.loads(r.read().decode("utf-8"))
        models = payload.get("models") or []
        for m in models:
            name = m.get("name") or m.get("model")
            if not name:
                continue
            req = urllib.request.Request(
                f"{base}/api/generate",
                data=json.dumps({"model": name, "keep_alive": 0}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                    resp.read()
                unloaded += 1
            except Exception:
                pass
        if unloaded > 0:
            fin = time.time() + min(6.0, timeout_s)
            while time.time() < fin:
                try:
                    with urllib.request.urlopen(f"{base}/api/ps", timeout=4.0) as r:
                        rem = json.loads(r.read().decode("utf-8")).get("models") or []
                    if not rem:
                        break
                except Exception:
                    break
                time.sleep(0.25)
    except Exception:
        pass
    return unloaded


def liberer_comfyui_vram(comfy_base: str | None = None) -> bool:
    """Libère les poids et la mémoire VRAM/RAM de ComfyUI via POST /free."""
    base = (comfy_base or os.environ.get("AURORA_COMFY_URL") or COMFY_BASE).rstrip("/")
    try:
        req = urllib.request.Request(
            f"{base}/free",
            data=b'{"unload_models": true, "free_memory": true}',
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
        return True
    except Exception:
        return False


def assurer_comfyui(delai_s: float = 240.0, comfy_base: str | None = None) -> bool:
    """Vérifie que ComfyUI (:8188) est en ligne, sinon tente le démarrage via le pont."""
    base = (comfy_base or os.environ.get("AURORA_COMFY_URL") or COMFY_BASE).rstrip("/")
    try:
        with urllib.request.urlopen(f"{base}/system_stats", timeout=4) as r:
            if r.status == 200:
                return True
    except Exception:
        pass
    try:
        import aurora_3d_pipeline
        if hasattr(aurora_3d_pipeline, "_assurer_comfyui"):
            return bool(aurora_3d_pipeline._assurer_comfyui(delai_s=delai_s))
    except Exception:
        pass
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:3001/api/comfyui/start",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=min(delai_s, 60.0)) as r:
            r.read()
    except Exception:
        pass
    fin = time.time() + min(delai_s, 180.0)
    while time.time() < fin:
        try:
            with urllib.request.urlopen(f"{base}/system_stats", timeout=4) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(3)
    return False


def attendre_vram_libre(
    seuil_mib: int = 2500,
    timeout_s: float = 120.0,
    poll_s: float = 4.0,
) -> int:
    """Attend que `nvidia-smi` rapporte `< seuil_mib` MiB utilisés. Retourne MiB observé (-1 si absent)."""
    deadline = time.time() + max(0.0, float(timeout_s))
    last_used = -1
    while True:
        try:
            proc = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if proc.returncode == 0 and (proc.stdout or "").strip():
                vals = [
                    int(ln.strip())
                    for ln in proc.stdout.strip().splitlines()
                    if ln.strip().isdigit()
                ]
                if vals:
                    last_used = vals[0]
                    if last_used < int(seuil_mib):
                        return last_used
            else:
                return -1
        except Exception:
            return -1
        if time.time() >= deadline:
            return last_used
        time.sleep(poll_s)


def _aplatir_sur_blanc(
    image_path: str | Path,
    dest_dir: Path,
    tag: str = "vlm",
) -> str:
    """Aplatit une image (RGBA/transparence) sur fond blanc pur (255, 255, 255) hors /tmp."""
    src = Path(image_path)
    dest_dir.mkdir(parents=True, exist_ok=True)
    try:
        st = src.stat()
        key = hashlib.sha1(f"{src.resolve()}:{st.st_size}:{st.st_mtime_ns}".encode("utf-8")).hexdigest()[:12]
    except OSError:
        key = hashlib.sha1(str(src).encode("utf-8")).hexdigest()[:12]
    out_p = dest_dir / f"{tag}_{src.stem}_{key}_blanc.png"
    if out_p.is_file() and out_p.stat().st_size > 0:
        return str(out_p)

    with Image.open(src) as opened:
        im = ImageOps.exif_transpose(opened)
        im.load()
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        flat = Image.alpha_composite(bg, rgba).convert("RGB")
        flat.save(out_p, format="PNG")
    return str(out_p)


def _get_rembg_session(preferred: tuple[str, ...] = ("birefnet-general", "u2net")):
    from rembg import new_session
    for name in preferred:
        if name in _REMBG_SESSIONS:
            return _REMBG_SESSIONS[name], name
    for name in preferred:
        try:
            sess = new_session(name)
            _REMBG_SESSIONS[name] = sess
            return sess, name
        except Exception:
            continue
    raise RuntimeError(f"Aucun modele rembg disponible parmi {preferred}")


def _detecter_fond_uniforme_bords(rgbf: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, bool]:
    """Échantillonne les 4 coins (8×8 px) pour trouver la couleur de fond réelle (blanc FLUX, gris MV-Adapter, etc.)
    et construit le masque `outer_bg` des pixels connectés aux bords proches de `bg_med`."""
    h, w = rgbf.shape[:2]
    p = max(4, min(8, h // 12, w // 12))
    corners = [
        rgbf[:p, :p].reshape(-1, 3),
        rgbf[:p, -p:].reshape(-1, 3),
        rgbf[-p:, :p].reshape(-1, 3),
        rgbf[-p:, -p:].reshape(-1, 3),
    ]
    c_meds = np.array([np.median(c, axis=0) for c in corners], dtype=np.float32)
    c_stds = np.array([float(np.std(c, axis=0).mean()) for c in corners], dtype=np.float32)

    # Choisir la médiane consensuelle entre les coins uniformes (au moins 2 coins d'accord <= 18.0)
    best_idx = int(np.argmin(c_stds))
    best_agree = -1
    for i in range(4):
        agree = int(np.sum(np.linalg.norm(c_meds - c_meds[i], axis=1) <= 18.0))
        if agree > best_agree or (agree == best_agree and c_stds[i] < c_stds[best_idx]):
            best_agree = agree
            best_idx = i
    agree_mask = np.linalg.norm(c_meds - c_meds[best_idx], axis=1) <= 18.0
    bg_med = np.median(c_meds[agree_mask], axis=0).astype(np.float32)
    uniform_bg = bool(best_agree >= 2 and float(c_stds[best_idx]) <= 18.0)

    bg_dist = np.linalg.norm(rgbf - bg_med[None, None, :], axis=2)
    rgb_u8 = np.clip(rgbf, 0, 255).astype(np.uint8)
    grad = cv2.morphologyEx(rgb_u8, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)).max(axis=2).astype(np.float32)
    agree_pts = np.concatenate([corners[i] for i in range(4) if agree_mask[i]], axis=0)
    corner_max_d = float(np.percentile(np.linalg.norm(agree_pts - bg_med, axis=1), 99)) if len(agree_pts) else 3.0
    if float(bg_med.min()) >= 236.0:
        thr = max(5.5, min(10.0, corner_max_d + 3.0))
        is_bg_cand = ((bg_dist <= thr) & (grad <= 3.5)).astype(np.uint8)
    else:
        thr = max(5.0, min(8.0, corner_max_d + 2.5))
        is_bg_cand = ((bg_dist <= thr) & (grad <= 4.0)).astype(np.uint8)
    _, cc_bg = cv2.connectedComponents(is_bg_cand, connectivity=8)
    border_lbls = set(
        np.unique(np.concatenate([cc_bg[0, :], cc_bg[-1, :], cc_bg[:, 0], cc_bg[:, -1]]))
    ) - {0}
    outer_bg = np.isin(cc_bg, list(border_lbls)) if border_lbls else np.zeros((h, w), dtype=bool)
    return bg_med, bg_dist, outer_bg, uniform_bg


def _a_bords_transparents_et_sans_boite(image_path: str | Path) -> bool:
    """Vérifie que les 4 bords sont transparents ET que la boîte englobante ne renferme pas un carré de fond opaque."""
    try:
        with Image.open(image_path) as im:
            rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
    except Exception:
        return False
    if rgba.ndim != 3 or rgba.shape[2] != 4:
        return False
    a = rgba[..., 3]
    edges = np.concatenate([a[0, :], a[-1, :], a[:, 0], a[:, -1]])
    if float((edges > 24).mean()) > 0.02:
        return False
    ys, xs = np.nonzero(a > 24)
    if len(ys) < 32:
        return False
    y0, y1 = int(ys.min()), int(ys.max())
    x0, x1 = int(xs.min()), int(xs.max())
    if (x1 - x0) < 16 or (y1 - y0) < 16:
        return False
    rgb = rgba[..., :3].astype(np.float32)
    k = 4
    box_corners = [
        (y0, min(y1 + 1, y0 + k), x0, min(x1 + 1, x0 + k)),
        (y0, min(y1 + 1, y0 + k), max(x0, x1 + 1 - k), x1 + 1),
        (max(y0, y1 + 1 - k), y1 + 1, x0, min(x1 + 1, x0 + k)),
        (max(y0, y1 + 1 - k), y1 + 1, max(x0, x1 + 1 - k), x1 + 1),
    ]
    opaque_corner_cols = []
    for cy0, cy1, cx0, cx1 in box_corners:
        patch_a = a[cy0:cy1, cx0:cx1]
        if float((patch_a > 128).mean()) >= 0.75:
            patch_rgb = rgb[cy0:cy1, cx0:cx1]
            if float(np.std(patch_rgb, axis=(0, 1)).mean()) <= 10.0:
                med = np.median(patch_rgb, axis=(0, 1))
                sat = float(med.max() - med.min())
                luma = float(0.299 * med[0] + 0.587 * med[1] + 0.114 * med[2])
                if sat <= 16.0 and (luma >= 232.0 or 100.0 <= luma <= 168.0):
                    opaque_corner_cols.append(med)
    if len(opaque_corner_cols) >= 3:
        arr_c = np.asarray(opaque_corner_cols, dtype=np.float32)
        if float(np.max(np.linalg.norm(arr_c - arr_c[0], axis=1))) <= 16.0:
            return False
    return True


def _extract_rgba_cutout(pil_im: Image.Image) -> np.ndarray:
    """Détoure proprement sur fond blanc ou gris uni (MV-Adapter #808080) avec garde-fou
    anti-amputation des pieds gris/blancs et préservation des zones blanches fermées internes."""
    from rembg import remove

    im_t = ImageOps.exif_transpose(pil_im)
    if "A" in im_t.getbands():
        ext = im_t.getchannel("A").getextrema()
        if ext and ext[0] < 245 and ext[1] > 16:
            rgba_in = im_t.convert("RGBA")
            bg_w = Image.new("RGBA", rgba_in.size, (255, 255, 255, 255))
            im_rgb = Image.alpha_composite(bg_w, rgba_in).convert("RGB")
        else:
            im_rgb = im_t.convert("RGB")
    else:
        im_rgb = im_t.convert("RGB")
    rgb = np.asarray(im_rgb, dtype=np.uint8)
    h, w = rgb.shape[:2]

    rgbf = rgb.astype(np.float32)
    bg_med, bg_dist, outer_bg, uniform_bg = _detecter_fond_uniforme_bords(rgbf)

    # Détection générale des poches de fond concaves/fermées (ex. entre jambes, sous bras ou entre queue/crête)
    # sur fond uniforme (gris #808080 MV-Adapter ou blanc FLUX) : couleur proche du fond ET faible variance locale,
    # tout en protégeant yeux blancs spéculaires (luma > 242) et pattes ombrées (variance > 6).
    ex = cv2.blur(rgbf, (5, 5))
    ex2 = cv2.blur(rgbf * rgbf, (5, 5))
    local_std = np.sqrt(np.maximum(0.0, ex2 - ex * ex)).mean(axis=2)
    bg_rgb_diff = np.max(np.abs(rgbf - bg_med), axis=2)
    luma_px = 0.299 * rgbf[..., 0] + 0.587 * rgbf[..., 1] + 0.114 * rgbf[..., 2]

    flood_fg = ~outer_bg
    flood_cov = float(flood_fg.mean())

    alpha_u8: np.ndarray | None = None
    rembg_used = False
    raw_rembg_a: np.ndarray | None = None
    try:
        sess, _ = _get_rembg_session()
        im_for_rembg = im_rgb
        if uniform_bg and float(bg_med.max()) < 225.0 and outer_bg.any() and 0.02 <= flood_cov <= 0.90:
            # Ne blanchir QUE le fond extérieur border-connecté avant birefnet-general pour préserver intactes
            # les zones grises ombrées légitimes (mâchoire/bras/orteils) dans la segmentation sémantique.
            rgb_w = rgb.copy()
            rgb_w[outer_bg] = (255, 255, 255)
            im_for_rembg = Image.fromarray(rgb_w, mode="RGB")
        out_pil = remove(im_for_rembg, session=sess)
        out_arr = np.asarray(out_pil.convert("RGBA"), dtype=np.uint8)
        cand_a = out_arr[..., 3].copy()
        raw_rembg_a = cand_a.copy()
        if uniform_bg and outer_bg.any():
            if float(bg_med.min()) >= 236.0:
                # Sur studio blanc (#FFFFFF), préserver les spécularités blanches à haute confiance rembg (>= 180)
                # (bouts de doigts/griffes/orteils blancs) tout en nettoyant le fond extérieur peu confiant.
                cand_a[outer_bg & (cand_a < 180)] = 0
            else:
                cand_a[outer_bg] = 0
        keep = cand_a > 128
        cov = float(keep.mean())
        if cov >= 0.02 and int(keep.sum()) >= 100 and (not uniform_bg or cov <= 0.90 or flood_cov > 0.85):
            ys_k, xs_k = np.nonzero(keep)
            boite = np.zeros_like(keep)
            boite[ys_k.min():ys_k.max() + 1, xs_k.min():xs_k.max() + 1] = True
            fg_vs_bg = (~outer_bg) if (uniform_bg and float(bg_med.max()) < 225.0) else (bg_dist > 18.0)
            sat = rgbf.max(axis=2) - rgbf.min(axis=2)
            vif = fg_vs_bg & (~((sat < 22.0) & (bg_dist < 42.0)))
            retire_vif = float((vif & ~keep & boite).sum())
            amput = retire_vif / max(float((vif & boite).sum()), 1.0)
            if amput <= 0.35:
                alpha_u8 = cand_a
                rembg_used = True
    except Exception:
        alpha_u8 = None

    # Détection générale des poches de fond concaves/fermées (#808080 MV-Adapter entre jambes / sous bras) :
    # ne perforer une poche intérieure QUE si birefnet-general la classe également fond (< 0.35 = < 90/255),
    # ou si elle est strictement plate et identique au fond uniforme (diff <= 2.5 & std <= 0.8) —
    # protège 100% la mâchoire grise de Sharko, l'intérieur gris des bras et les orteils gris ombrés.
    inner_bg = np.zeros((h, w), dtype=bool)
    if uniform_bg and float(bg_med.max()) < 225.0:
        cand_inner = (~outer_bg) & (bg_rgb_diff <= 14.0) & (local_std < 6.0) & (luma_px <= 242.0)
        if raw_rembg_a is not None:
            cand_inner = cand_inner & (
                (raw_rembg_a < 90) | ((bg_rgb_diff <= 2.5) & (local_std <= 0.8))
            )
        if cand_inner.any():
            n_ic, ic_lbl, ic_st, _ = cv2.connectedComponentsWithStats(cand_inner.astype(np.uint8), connectivity=8)
            for ci in range(1, n_ic):
                if int(ic_st[ci, cv2.CC_STAT_AREA]) >= 24:
                    inner_bg[ic_lbl == ci] = True

    all_uniform_bg = outer_bg | inner_bg
    flood_fg = ~all_uniform_bg

    if alpha_u8 is None:
        alpha_u8 = np.where(flood_fg, 255, 0).astype(np.uint8)
    elif uniform_bg:
        if all_uniform_bg.any():
            alpha_u8[all_uniform_bg] = 0
        if float(bg_med.max()) < 225.0:
            # Sur fond gris/coloré uniforme (ex. MV-Adapter #808080), restaurer les reflets spéculaires
            # ou zones blanches/claires appartenant au sujet (bg_dist >= 26) hors poches de fond.
            fg_restore = flood_fg & (bg_dist >= 26.0) & (alpha_u8 < 240)
            if fg_restore.any():
                alpha_u8[fg_restore] = 255
        else:
            # Sur fond blanc (#FFFFFF), solidifier les zones semi-transparentes intérieures du sujet
            # (griffes/bouts de doigts/orteils blancs érodés par rembg) pour éviter le noircissement premult.
            dist_in_fg = cv2.distanceTransform(flood_fg.astype(np.uint8), cv2.DIST_L2, 5)
            fg_restore_w = (
                flood_fg
                & (alpha_u8 >= 16)
                & (alpha_u8 < 245)
                & (dist_in_fg >= 2.0)
                & ((bg_rgb_diff >= 8.0) | (local_std >= 2.0))
            )
            if fg_restore_w.any():
                alpha_u8[fg_restore_w] = 255

    # Préserver les zones blanches intérieures totalement encloses (yeux blancs, dents)
    # tout en laissant ouverts les couloirs et poches fermées correspondant à la couleur du fond.
    bg_seed = (alpha_u8 <= 32).astype(np.uint8)
    _, bg_cc = cv2.connectedComponents(bg_seed, connectivity=8)
    outer_bg_lbls = set(
        np.unique(np.concatenate([bg_cc[0, :], bg_cc[-1, :], bg_cc[:, 0], bg_cc[:, -1]]))
    ) - {0}
    enclosed_hole = (bg_seed > 0) & (~np.isin(bg_cc, list(outer_bg_lbls)))
    if uniform_bg:
        if float(bg_med.max()) < 225.0:
            enclosed_hole = enclosed_hole & (bg_dist >= 26.0) & (~inner_bg)
        else:
            # Sur fond blanc (#FFFFFF), une poche fermée détectée par rembg (area >= 40, plat comme le fond) reste transparente
            enclosed_hole = enclosed_hole & ((bg_dist >= 18.0) | (local_std >= 4.5))
    if enclosed_hole.any():
        alpha_u8[enclosed_hole] = 255

    # Supprimer les micro-confettis détachés et ombres de sol pâles isolées
    bin_fg = (alpha_u8 > 24).astype(np.uint8)
    nl, lbl, st, _ = cv2.connectedComponentsWithStats(bin_fg, connectivity=8)
    if nl > 2:
        max_a = float(st[1:, cv2.CC_STAT_AREA].max())
        for ci in range(1, nl):
            ca = float(st[ci, cv2.CC_STAT_AREA])
            cw = float(st[ci, cv2.CC_STAT_WIDTH])
            ch = float(st[ci, cv2.CC_STAT_HEIGHT])
            cy_top = float(st[ci, cv2.CC_STAT_TOP])
            if ca < 0.015 * max_a or (cw > 3.0 * ch and ca < 0.12 * max_a and cy_top > 0.80 * h):
                alpha_u8[lbl == ci] = 0

    # Suppression prudente d'une ombre portée au sol : ne jamais amputer des pieds gris ou blancs
    # verticalement alignés avec les chevilles ! Ne nettoie que les ombres pâles très étalées (> 1.6× largeur jambes).
    fg_y, fg_x = np.nonzero(alpha_u8 > 64)
    if len(fg_y) > 500:
        fy0, fy1 = int(fg_y.min()), int(fg_y.max())
        ank_lo = fy0 + int(round(0.74 * (fy1 - fy0)))
        ank_hi = fy0 + int(round(0.86 * (fy1 - fy0)))
        ank_mask = (alpha_u8[ank_lo:ank_hi + 1] > 64) if ank_hi > ank_lo else np.zeros((0, w), dtype=bool)
        if ank_mask.any():
            ank_xs = np.nonzero(ank_mask)[1]
            legs_span = max(float(ank_xs.max() - ank_xs.min() + 1), 16.0)
            legs_cx = 0.5 * float(ank_xs.min() + ank_xs.max())
        else:
            legs_span = float(fg_x.max() - fg_x.min() + 1) * 0.55
            legs_cx = 0.5 * float(fg_x.min() + fg_x.max())

        sat_full = rgbf.max(axis=2) - rgbf.min(axis=2)
        luma_full = 0.299 * rgbf[..., 0] + 0.587 * rgbf[..., 1] + 0.114 * rgbf[..., 2]
        luma_floor_min = 212.0 if rembg_used else 185.0
        y_floor_start = fy0 + int(round(0.91 * (fy1 - fy0)))
        shadow_cand = (
            (np.arange(h)[:, None] > y_floor_start)
            & (alpha_u8 > 24)
            & (sat_full < 14.0)
            & (luma_full > luma_floor_min)
            & (luma_full < 248.0)
        )
        if shadow_cand.any():
            sy_rows = np.unique(np.nonzero(shadow_cand)[0])
            clear_shadow = np.zeros((h, w), dtype=bool)
            half_allow = 0.80 * legs_span
            for r in sy_rows:
                row_fg = np.nonzero(alpha_u8[r] > 24)[0]
                if len(row_fg) == 0:
                    continue
                row_span = float(row_fg.max() - row_fg.min() + 1)
                if row_span > 1.6 * legs_span:
                    # Ne rogner que l'ombre débordant au-delà de l'emprise des chevilles
                    overhang = (np.abs(np.arange(w) - legs_cx) > half_allow) & shadow_cand[r]
                    clear_shadow[r] |= overhang
            if clear_shadow.any():
                cand_clean = (alpha_u8 > 24) & (~clear_shadow)
                if float(cand_clean.sum()) >= 0.85 * float((alpha_u8 > 24).sum()):
                    alpha_u8[clear_shadow] = 0

    # Nettoyage Voronoï des 2.5 px de frange semi-transparente pour éviter tout halo blanc ou gris
    fg_solid = alpha_u8 >= 240
    fg_any = alpha_u8 > 0
    rgb_clean = rgb.copy()
    if int(fg_solid.sum()) > 200:
        dist_in = cv2.distanceTransform((alpha_u8 > 128).astype(np.uint8), cv2.DIST_L2, 5)
        valid_core = fg_solid & (dist_in > 2.0)
        if int(valid_core.sum()) < 200:
            valid_core = fg_solid
        _, v_lbl = cv2.distanceTransformWithLabels(
            (~valid_core).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
        )
        fl = np.flatnonzero(valid_core.ravel())
        lut = np.zeros(int(v_lbl.max()) + 1, dtype=np.int64)
        lut[v_lbl.ravel()[fl]] = fl
        vor_rgb = rgb.reshape(-1, 3)[lut[v_lbl.ravel()]].reshape(rgb.shape)
        rim = fg_any & (alpha_u8 < 240) & (dist_in <= 2.5)
        rgb_clean[rim] = vor_rgb[rim]

    rgb_clean[~fg_any] = 0
    rgba = np.empty((h, w, 4), dtype=np.uint8)
    rgba[..., :3] = rgb_clean
    rgba[..., 3] = alpha_u8
    return rgba


def _extraire_pixels_premier_plan_lab(image_path: str | Path, max_side: int = 256) -> dict[str, Any] | None:
    """Extrait les pixels CIE Lab et métriques chromatiques du premier plan uniquement (hors fond)."""
    try:
        with Image.open(image_path) as opened:
            im = ImageOps.exif_transpose(opened)
            im.thumbnail((max_side, max_side), Image.Resampling.BILINEAR)
            has_alpha = "A" in im.getbands()
            rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
    except Exception:
        return None
    if rgba.ndim != 3 or rgba.shape[2] != 4:
        return None
    rgb = rgba[..., :3]
    a = rgba[..., 3]
    if has_alpha and int((a <= 32).sum()) >= 0.05 * a.size and int((a > 128).sum()) >= 64:
        fg = a > 128
    else:
        _, _, outer_bg, uniform_bg = _detecter_fond_uniforme_bords(rgb.astype(np.float32))
        fg = ~outer_bg if uniform_bg else (rgb.min(axis=2) < 238)
    n_fg = int(fg.sum())
    if n_fg < 48:
        return None
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2Lab)
    fg_lab = lab[fg]
    hist = cv2.calcHist([fg_lab[:, None, :]], [0, 1, 2], None, [8, 12, 12], [0, 256, 0, 256, 0, 256])
    cv2.normalize(hist, hist, alpha=1.0, beta=0.0, norm_type=cv2.NORM_L1)
    ys = np.nonzero(fg)[0]
    h = rgb.shape[0]
    touches_tb = bool(int(ys.min()) <= 1 or int(ys.max()) >= h - 2)
    return {
        "hist": hist,
        "mean_ab": fg_lab[:, 1:3].astype(np.float32).mean(axis=0),
        "dark_frac": float((fg_lab[:, 0] < 48).mean()),
        "luma_q": np.percentile(fg_lab[:, 0].astype(np.float32), [15, 50, 85]),
        "cov": float(fg.mean()),
        "touches_tb": touches_tb,
    }


def _score_fidelite_chromatique_et_forme(
    cand_png: str | Path,
    ancres: list[str],
) -> dict[str, Any]:
    """Score déterministe [0, 1] mesurant la fidélité chromatique Lab + accents sombres + cadrage face aux ancres."""
    cf = _extraire_pixels_premier_plan_lab(cand_png)
    if cf is None:
        return {"score": 0.0, "sim_hist": 0.0, "sim_ab": 0.0, "dark_match": 0.0, "framing_ok": False}
    ref_feats = [_extraire_pixels_premier_plan_lab(a) for a in (ancres or [])[:2] if a and Path(a).is_file()]
    ref_feats = [rf for rf in ref_feats if rf is not None]
    if not ref_feats:
        return {"score": 0.5, "sim_hist": 0.5, "sim_ab": 0.5, "dark_match": 0.5, "framing_ok": not cf["touches_tb"]}

    sims_hist: list[float] = []
    sims_ab: list[float] = []
    dark_matches: list[float] = []
    for rf in ref_feats:
        bhat = float(cv2.compareHist(cf["hist"], rf["hist"], cv2.HISTCMP_BHATTACHARYYA))
        sims_hist.append(max(0.0, min(1.0, 1.0 - bhat)))
        d_ab = float(np.linalg.norm(cf["mean_ab"] - rf["mean_ab"]))
        d_l = float(np.mean(np.abs(cf["luma_q"] - rf["luma_q"])))
        sims_ab.append(float(np.exp(-((d_ab / 28.0) + (d_l / 85.0)))))
        # Présence des traits/museaux/pupilles sombres réels sans les effacer vers du gris clair
        if rf["dark_frac"] >= 0.03:
            ratio = min(cf["dark_frac"] / max(rf["dark_frac"], 1e-4), 2.0)
            dark_matches.append(max(0.0, 1.0 - abs(1.0 - min(ratio, 1.35)) * 0.7))
        else:
            dark_matches.append(1.0 if cf["dark_frac"] < 0.25 else 0.5)

    sim_hist = 0.6 * max(sims_hist) + 0.4 * float(np.mean(sims_hist))
    sim_ab = 0.6 * max(sims_ab) + 0.4 * float(np.mean(sims_ab))
    dark_match = float(np.mean(dark_matches))
    framing_pen = 0.0 if (not cf["touches_tb"] and 0.06 <= cf["cov"] <= 0.78) else 0.15
    score = max(0.0, min(1.0, 0.50 * sim_hist + 0.32 * sim_ab + 0.18 * dark_match - framing_pen))
    return {
        "score": round(score, 4),
        "sim_hist": round(sim_hist, 4),
        "sim_ab": round(sim_ab, 4),
        "dark_match": round(dark_match, 4),
        "framing_ok": not cf["touches_tb"],
    }


def _measure_alpha_y_range(image_path: str | Path) -> tuple[int, int] | None:
    try:
        with Image.open(image_path) as im:
            rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
        ys = np.nonzero(rgba[..., 3] > 24)[0]
        if len(ys) < 10:
            return None
        return int(ys.min()), int(ys.max())
    except Exception:
        return None


def _resize_rgba_premult(crop: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    """Redimensionne une découpe RGBA en espace prémultiplié pour éliminer tout halo noir (0,0,0) sur bords blancs."""
    arr = np.asarray(crop.convert("RGBA"), dtype=np.float32)
    a = arr[..., 3:4] / 255.0
    rgb_pre = arr[..., :3] * a
    pre_im = Image.fromarray(np.clip(np.round(rgb_pre), 0, 255).astype(np.uint8), mode="RGB").resize(
        target_size, Image.Resampling.LANCZOS,
    )
    a_im = Image.fromarray(np.clip(np.round(arr[..., 3]), 0, 255).astype(np.uint8), mode="L").resize(
        target_size, Image.Resampling.LANCZOS,
    )
    a_out = np.asarray(a_im, dtype=np.float32)
    rgb_out_pre = np.asarray(pre_im, dtype=np.float32)
    a_norm = a_out[..., None] / 255.0
    rgb_unpre = np.where(a_norm > 1e-3, rgb_out_pre / np.maximum(a_norm, 1e-3), 0.0)
    out = np.empty((target_size[1], target_size[0], 4), dtype=np.uint8)
    out[..., :3] = np.clip(np.round(rgb_unpre), 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(np.round(a_out), 0, 255).astype(np.uint8)
    out[out[..., 3] == 0, :3] = 0
    return Image.fromarray(out, mode="RGBA")


# Nombre minimal de pixels d'un détourage non vide : valeur historique de `detourer_et_centrer_rgba`
# (« Détourage vide » sous ce compte). Sert aussi de taille minimale d'une région du sujet qui touche le cadre :
# une région plus petite n'est pas un morceau du sujet mais une moucheture de détourage. Définition, non étalonnée.
PIXELS_MIN_DETOURAGE = 32


def _bords_touches_par_le_sujet(alpha: np.ndarray) -> list[str]:
    """Bords du cadre (haut, bas, gauche, droite) touchés par le sujet détouré, mesurés sur l'image SOURCE.

    Le sujet = masque alpha à mi-couverture (≥ 128, définition d'un masque binaire). Un bord est touché quand une
    composante connexe du masque d'au moins `PIXELS_MIN_DETOURAGE` pixels y a un pixel : un sujet entier dans
    son cadre n'en touche aucun ; une lame, un pied ou une oreille qui sort du cadre en touche un.
    """
    masque = np.asarray(alpha) >= 128
    if masque.ndim != 2 or not masque.any():
        return []
    try:
        from scipy import ndimage
        etiquettes, n = ndimage.label(masque)
        if n == 0:
            return []
        tailles = np.bincount(etiquettes.ravel())
        tailles[0] = 0
        retenues = tailles >= PIXELS_MIN_DETOURAGE
        sujet = retenues[etiquettes]
    except ImportError:  # pragma: no cover — scipy est une dépendance du pipeline ; repli : tout le masque
        sujet = masque
    bords = []
    for nom, ligne in (("haut", sujet[0, :]), ("bas", sujet[-1, :]), ("gauche", sujet[:, 0]),
                       ("droite", sujet[:, -1])):
        if bool(ligne.any()):
            bords.append(nom)
    return bords


def detourer_et_centrer_rgba(
    image_path: str | Path,
    dest_path: str | Path,
    *,
    canvas_size: int = 1024,
    marge_ratio: float = 0.08,
    target_y_range: tuple[int, int] | None = None,
    already_cutout_rgba: bool = False,
    use_intelligent_cutout: bool = False,
    nature_sujet: str = "auto",
    medium: str = "auto",
) -> dict[str, Any]:
    """Détoure proprement en RGBA et centre dans un carré `canvas_size×canvas_size`.

    - Si `target_y_range=(ty0, ty1)` est fourni, cale la hauteur et la ligne verticale
      du sujet sur cette plage exacte (alignement multi-vues 0°/90°/180°/270°).
    - Sinon applique `marge_ratio` (défaut 8 % de chaque côté -> 84 % d'encombrement max).
    """
    src = Path(image_path)
    dst = Path(dest_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(src) as opened:
        if already_cutout_rgba and "A" in opened.getbands():
            rgba = np.asarray(opened.convert("RGBA"), dtype=np.uint8).copy()
        elif use_intelligent_cutout:
            try:
                from photo_rectifier import detourer_sujet_intelligent

                cut_im, _ = detourer_sujet_intelligent(
                    opened, nature_sujet=nature_sujet, medium=medium, keep_accessories=True
                )
                rgba = np.asarray(cut_im.convert("RGBA"), dtype=np.uint8).copy()
            except Exception:
                rgba = _extract_rgba_cutout(opened)
        else:
            rgba = _extract_rgba_cutout(opened)

    ys, xs = np.nonzero(rgba[..., 3] > 24)
    if len(ys) < PIXELS_MIN_DETOURAGE:
        raise ValueError(f"Détourage vide pour {src}")
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    bords_touches = _bords_touches_par_le_sujet(rgba[..., 3])
    crop = Image.fromarray(rgba[y0:y1 + 1, x0:x1 + 1], mode="RGBA")
    cw, ch = crop.size

    if target_y_range is not None:
        ty0, ty1 = int(target_y_range[0]), int(target_y_range[1])
        target_h = max(32, ty1 - ty0 + 1)
        scale = target_h / float(ch)
        max_w = int(round(canvas_size * 0.94))
        if cw * scale > max_w:
            scale = max_w / float(cw)
        nw = max(1, int(round(cw * scale)))
        nh = max(1, int(round(ch * scale)))
        resized = _resize_rgba_premult(crop, (nw, nh))
        ox = (canvas_size - nw) // 2
        oy = max(0, min(canvas_size - nh, int(round(0.5 * (ty0 + ty1) - 0.5 * nh))))
    else:
        usable = max(32, int(round(canvas_size * (1.0 - 2.0 * float(marge_ratio)))))
        scale = usable / float(max(cw, ch))
        nw = max(1, int(round(cw * scale)))
        nh = max(1, int(round(ch * scale)))
        resized = _resize_rgba_premult(crop, (nw, nh))
        ox = (canvas_size - nw) // 2
        oy = (canvas_size - nh) // 2

    canvas = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    canvas.paste(resized, (ox, oy))
    tmp_dst = dst.with_name(f".{dst.stem}_tmp{dst.suffix}")
    canvas.save(tmp_dst, format="PNG")
    os.replace(tmp_dst, dst)
    return {
        "ok": True,
        "path": str(dst),
        "bbox": [ox, oy, ox + nw - 1, oy + nh - 1],
        "y_range": [oy, oy + nh - 1],
        "width": canvas_size,
        "height": canvas_size,
        # Mesures sur l'image SOURCE, avant recadrage : le recadrage efface toute trace d'une coupe par le cadre.
        "bbox_source": [x0, y0, x1, y1],
        "taille_source": [int(rgba.shape[1]), int(rgba.shape[0])],
        "bords_touches": bords_touches,
    }


def necessite_normalisation_3d(anatomie: dict[str, Any] | None) -> bool:
    """Retourne True si les ancres exigent une canonisation 3D de face A-pose + multi-vues."""
    if not isinstance(anatomie, dict):
        return False
    return bool(
        anatomie.get("est_cartoon_2d_plat")
        or anatomie.get("pose_non_canonique_ou_triche_2d")
        or _normaliser_angle(anatomie.get("angle_vue_ancre")) != "face"
    )


def analyser_anatomie_et_vue_sujet(
    ancres: list[str],
    nom: str = "",
    nature: str = "",
    *,
    work_dir: Path | str | None = None,
    unload_vlm: bool = True,
) -> dict[str, Any]:
    """Étape 1 — Analyse VLM complète de l'anatomie 3D et des vues depuis les ancres.

    Aplatit les ancres sur fond blanc, interroge `vlm_judge.ask_vlm` en JSON strict,
    normalise tous les champs anatomiques 3D sans jamais inventer de vêtements, puis
    décharge immédiatement Ollama de la VRAM.
    """
    valides = [str(Path(p)) for p in (ancres or []) if p and Path(p).is_file()][:4]
    if not valides:
        raise ValueError("analyser_anatomie_et_vue_sujet : aucune ancre valide fournie")

    cache_dir = (
        Path(work_dir)
        if work_dir is not None
        else (REPO_ROOT / ".aurora" / "identite" / "_vlm_blanc")
    )
    blancs = [_aplatir_sur_blanc(p, cache_dir, tag="anat") for p in valides]

    # Sonde déterministe complémentaire (sans jamais supplanter les détails VLM)
    det_aplat = False
    try:
        import cartoon_2d_volumizer as c2v
        for bp in blancs[:2]:
            dres = c2v.detecter_aplat_cartoon_2d(Image.open(bp).convert("RGBA"))
            if dres.get("is_cartoon_2d") and float(dres.get("confidence", 0.0)) >= 0.72:
                det_aplat = True
                break
    except Exception:
        det_aplat = False

    sujet_hint = " ".join(x for x in (nom.strip(), nature.strip()) if x).strip() or "character or creature"
    schema_hint = (
        '{"espece_ou_archetype_observe_en": "...", '
        '"est_cartoon_2d_plat": true|false, '
        '"angle_vue_ancre": "face"|"trois_quarts"|"profil", '
        '"pose_non_canonique_ou_triche_2d": true|false, '
        '"vetements_presents": true|false, '
        '"symetrie_bilaterale": true|false, '
        '"profil_facial_type": "visage_plat"|"museau_court"|"museau_allonge", '
        '"accessoires_et_marques_en": "...", '
        '"a_des_oreilles_visibles": true|false, '
        '"a_truffe_proeminente_coloree": true|false, '
        '"a_des_doigts_visibles": true|false, '
        '"tete_fondu_sans_cou_dans_torse": true|false, '
        '"silhouette_torse_en_v_massif": true|false, '
        '"membres_fins_filiformes": true|false, '
        '"oreilles_et_sommet_crane_en": "...", '
        '"jonction_tete_torse_en": "...", '
        '"contre_ombrage_et_zones_ventrales_en": "...", '
        '"exact_nombre_forme_appendices_dorsaux_en": "...", '
        '"a_appendice_dorsal_saillant": true|false, '
        '"proportions_corps_en": "...", '
        '"palette_zones_en": "...", '
        '"morphologie_espece_en": "...", '
        '"tete_face_canonique_en": "...", '
        '"torse_3d_en": "...", '
        '"appendices_medians_dos_en": "...", '
        '"bras_gauche_droite_apose_en": "...", '
        '"jambes_gauche_droite_en": "..."}'
    )
    question = (
        f"Carefully inspect ONLY the pixels of these anchor image(s) of a subject ({sujet_hint}) for 3D character modeling.\n"
        "STRICT VISUAL GROUNDING & PROJECTIVE 3D GEOMETRY RULES:\n"
        "1. Answer ONLY from actual pixels in THESE images — NEVER guess TV show or franchise titles and NEVER invent features not visible.\n"
        "2. PROJECTIVE MULTI-ANCHOR SAGITTAL RULE: Multiple images show the SAME SINGLE character from OPPOSITE 3/4 yaw angles (e.g., snout facing left in one image shows a back protrusion on the RIGHT contour; snout facing right in another image shows that SAME back protrusion on the LEFT contour). Inspect the back-facing contour opposite the snout in EACH single image separately! Any single fin, jagged fur mane/crest, ridge, or tail protruding ONLY on the contour opposite the snout direction lies on the CENTRAL MIDLINE BACK SPINE (X = 0, -Z) in 3D — NEVER miscount opposite yaw projections across separate images as 'two side fins' on the ribs! Only report lateral paired appendages (like wings) if BOTH left and right sides protrude symmetrically inside the SAME single image.\n"
        "3. Likewise, any dark jagged or spiky band running behind the head/nape along the back-facing contour opposite the snout/mouth is a MEDIAN SPINE MANE/CREST running down the center back, NOT a side flank shadow.\n"
        "FIELD RULES:\n"
        "- espece_ou_archetype_observe_en: specific biological species or character archetype in 2-4 English words (never generic placeholder words like animal or creature, and zero TV show or franchise titles).\n"
        "- vetements_presents: false if bare skin, fur, or scales without clothes or accessories; true if wearing garments, scarf, armor, glasses, hat, etc.\n"
        "- angle_vue_ancre: face only if head and torso both face symmetrically straight toward camera; profil if sideways; trois_quarts if oblique or turned.\n"
        "- pose_non_canonique_ou_triche_2d: true if mouth is gaping wide open, arms raised or asymmetric, head sideways while torso faces front, or back fin drawn on the side.\n"
        "- symetrie_bilaterale: true whenever underlying anatomy is left-right symmetric even if one arm is raised in the drawing.\n"
        "- profil_facial_type: visage_plat if flat/rounded human, cartoon rabbit, cat, owl, robot, or blunt face with nose flush on the face (NO protruding muzzle); museau_court if short blunt muzzle; museau_allonge ONLY if long protruding canine/wolf/fox/shark snout.\n"
        "- accessoires_et_marques_en: exact list of EVERY scarf, neckwear, bow, bracelet, cheek star/mark/tattoo, hat, glasses, earrings, collar, or garments with their exact colors and positions, or 'none' only if strictly nothing.\n"
        "- a_des_oreilles_visibles: true if any ears or horn-like ear tufts protrude from top/back of the head; false if the top of the head is completely smooth and earless.\n"
        "- a_truffe_proeminente_coloree: true ONLY if a prominent bulbous colored mammal nose pad/button projects distinctly forward from a snout; false if small flat nose/nostrils flush on face or continuous snout skin.\n"
        "- a_des_doigts_visibles: true if hands/paws/gauntlets have clearly separated visible fingers/thumb digits; false if arms end in smooth fingerless rounded paddle or flipper tips.\n"
        "- tete_fondu_sans_cou_dans_torse: true if the head flows seamlessly directly into a wide upper chest/shoulders with zero neck constriction; false if a narrower neck or jaw-to-shoulder step exists.\n"
        "- silhouette_torse_en_v_massif: true if upper torso/shoulders are clearly wider than hips tapering down into short stubby legs (under ~35% of total height); false if narrow torso or slender limbs.\n"
        "- membres_fins_filiformes: true if arms and legs are very skinny uniform stick-like cylinders; false if muscular, tapered, armored, or thick.\n"
        "- oreilles_et_sommet_crane_en: describe the exact ear shape, size, sweep direction, and color if a_des_oreilles_visibles is true; state smooth earless dome head if false.\n"
        "- jonction_tete_torse_en: concise visual measurement of neck vs seamless torso flow, upper-chest-to-hip width ratio, and leg height percentage.\n"
        "- contre_ombrage_et_zones_ventrales_en: plain English description strictly of outer surface colors: inspect both chest AND lower abdomen for any distinct lighter belly oval/panel color vs back color (do not confuse tongue inside open mouth with outer belly), muzzle/snout top vs underside, outer vs inner arm countershading if present, paws/hands/feet finger/toe color, and head vs torso color.\n"
        "- exact_nombre_forme_appendices_dorsaux_en: inspect behind the head, nape, and center back edge in ALL images (look closely for ANY jagged/spiky fur crest/mane running down the back, single dorsal fin, spines, wings, or tail): remember that in 2D cartoons a SINGLE central spine fin/crest often pokes right in one pose and left in another — NEVER miscount it as two side fins! State the unified true 3D spine count, shape, full extent (e.g. crown-to-hip vs mid-back), and color, plus tail if visible; none only if back and rear are completely smooth.\n"
        "- proportions_corps_en: concise 3D anatomical measurements (always give full rounded 3D front-to-back chest volume >= 0.7x width, never call depth shallow from a flat 2D drawing), facial/snout profile depth, upper-chest width vs waist, and arm/leg thickness vs leg height.\n"
        "- palette_zones_en: plain English sentence (no Python dict braces) listing observed surface colors for head, nose/face, cheeks/marks, eyes (sclera and pupils), scarf/accessories, back torso, lower belly patch, arms, hands/paddles/fingers, legs, feet/toes, and dorsal/tail.\n"
        "- morphologie_espece_en: concise description of species anatomy, surface colors, and for flat 2D cartoons state smooth matte stylized 3D clay-toon animation surface without realistic fur strands or glossy glare.\n"
        "- tete_face_canonique_en: target 3D head at gentle 22-degree front three-quarter angle showing both eyes clearly, faithful facial profile (flat rounded face if visage_plat, projecting snout ONLY if museau_allonge), exact ears from oreilles_et_sommet_crane_en, exact eye colors, cheek marks, the exact nose size and shape, any facial hair (moustache, beard, eyebrows) with its exact shape and colour, and the exact mouth expression seen on the anchors (never invent a smile or remove a feature).\n"
        "- torse_3d_en: target full volumetric rounded 3D torso preserving exact chest-to-waist taper or slender profile, deep front-to-back 3D volume, and exact back, scarf/collar, and outer belly colors.\n"
        "- a_appendice_dorsal_saillant: true if ANY crest, mane, fin, spines, spikes, plates, ridge, wings, tail or other protrusion sticks out of the back, nape or rear in these images; false ONLY if the back and rear are completely smooth.\n"
        "- appendices_medians_dos_en: strictly match exact_nombre_forme_appendices_dorsaux_en on center back midline (-Z).\n"
        "- bras_gauche_droite_apose_en: ANTI-ACTION-POSE RULE — do not describe any raised or elbow-bent arm from the drawing. Describe both identical anatomical arms or fin-arms (exact thickness, bicolor top/underside shading if present, hands/fingers/paws color) lowered symmetrically in relaxed downward A-pose clear of hips.\n"
        "- jambes_gauche_droite_en: anatomical legs and feet/paws exact thickness, height ratio, toe count/color standing upright flat on ground."
    )

    import vlm_judge
    vlm_model = (
        os.environ.get("AURORA_ANATOMY_VLM_MODEL")
        or os.environ.get("AURORA_VISION_MODEL")
        or None
    )
    if vlm_model is None and not os.environ.get("AURORA_VLM_MOCK"):
        try:
            with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=3.0) as _r:
                _tags = {m.get("name", "") for m in (json.loads(_r.read().decode("utf-8")).get("models") or [])}
            if "qwen3-vl:30b" in _tags:
                vlm_model = "qwen3-vl:30b"
        except Exception:
            vlm_model = None
    try:
        brut = vlm_judge.ask_vlm(
            blancs,
            question,
            schema_hint=schema_hint,
            model=vlm_model,
            timeout=240 if (vlm_model and "30b" in vlm_model) else 120,
        )
    finally:
        if unload_vlm:
            decharger_ollama_vram()

    if not isinstance(brut, dict):
        raise ValueError(f"Réponse VLM invalide pour analyser_anatomie_et_vue_sujet : {brut!r}")

    est_2d = _as_bool(brut.get("est_cartoon_2d_plat"), det_aplat) or det_aplat
    angle = _normaliser_angle(brut.get("angle_vue_ancre"))
    pose_nc = _as_bool(brut.get("pose_non_canonique_ou_triche_2d"), angle != "face" or est_2d)

    def _strip_pose_leakage(txt: str, fb: str) -> str:
        cleaned = re.sub(
            r"\([^)]*(?:non[- ]canonical|v[- ]?shape|not\s+(?:gaping|symmetrical|lowered|relaxed|screaming)[^)]*|hidden\s+behind)[^)]*\)|\(\s*not\s*\)",
            "",
            txt,
            flags=re.I,
        )
        cleaned = re.sub(
            r"(?:;\s*|\b(?:and|while)\s+)?(?:left|right|both)?\s*arms?\s+[^.;,]*\b(?:raised|bent(?:\s+(?:at\s+elbow|upward|overhead|outward))?|thumbs[- ]?up|waving|overhead)\b[^.;]*",
            "",
            cleaned,
            flags=re.I,
        )
        cleaned = re.sub(
            r"\bnot\s+(?:symmetrical|relaxed|lowered)[^.,;]*|\bscreaming\b|\bgaping\s+(?:mouth|jaw)\b|\bvisible\s+when\s+mouth\s+open\b",
            "",
            cleaned,
            flags=re.I,
        )
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,.;:")
        return cleaned if len(cleaned) >= 12 else fb

    morph_en = _strip_pose_leakage(
        _clean_text(
            brut.get("morphologie_espece_en"),
            f"stylized 3D character matching the reference anchor ({nature or 'character'})",
        ),
        f"stylized 3D character matching the reference anchor ({nature or 'character'})",
    )
    tete_en = _strip_pose_leakage(
        _clean_text(
            brut.get("tete_face_canonique_en"),
            "symmetrical head and muzzle pointing straight forward toward camera (+Z), calm closed mouth, two symmetrical eyes",
        ),
        "symmetrical head and muzzle pointing straight forward toward camera, calm closed mouth, two symmetrical eyes",
    )
    torse_en = _clean_text(
        brut.get("torse_3d_en"),
        "full rounded 3D volumetric torso with depth at least 0.75 times width",
    )
    torse_en = re.sub(
        r"\b(?:front-to-back\s+)?depth\s+(?:is\s+)?shallow\b",
        "front-to-back 3D volumetric depth is deep and rounded (>=0.75x width)",
        torse_en,
        flags=re.I,
    )
    dos_en = _clean_text(brut.get("appendices_medians_dos_en"), "none")
    bras_en = _strip_pose_leakage(
        _clean_text(
            brut.get("bras_gauche_droite_apose_en"),
            "two symmetrical arms attached at left and right shoulders lowered at 38 degrees in open 3D A-pose, hands relaxed clear of hips",
        ),
        "two symmetrical arms attached at left and right shoulders lowered at 38 degrees in open 3D A-pose, hands relaxed clear of hips",
    )
    jambes_en = _strip_pose_leakage(
        _clean_text(
            brut.get("jambes_gauche_droite_en"),
            "two symmetrical legs standing upright with feet planted flat pointing forward (+Z)",
        ),
        "two symmetrical legs standing upright with feet planted flat pointing forward",
    )

    vetements_flag = brut.get("vetements_presents")
    vetements = _detect_clothing_presence(
        morph_en,
        _as_bool(vetements_flag) if vetements_flag is not None else None,
    )
    symetrie = _as_bool(brut.get("symetrie_bilaterale"), True)
    dorsal_saillant = _has_salient_dorsal_appendage(dos_en)
    def _flat_zone_text(val: Any, fb: str) -> str:
        if isinstance(val, dict):
            return ", ".join(f"{k}: {v}" for k, v in val.items() if v)
        s = _clean_text(val, fb)
        if s.startswith("{") and s.endswith("}"):
            try:
                import ast
                parsed = ast.literal_eval(s)
                if isinstance(parsed, dict):
                    return ", ".join(f"{k}: {v}" for k, v in parsed.items() if v)
            except Exception:
                pass
        return s

    proportions_en = _strip_pose_leakage(
        _clean_text(brut.get("proportions_corps_en"), torse_en),
        torse_en,
    )
    proportions_en = re.sub(
        r"\b(?:torso\s+(?:thickness\s+)?)?(?:front-to-back\s+)?(?:depth|thickness)\s+(?:is\s+)?shallow\b",
        "torso front-to-back 3D volumetric depth is deep and rounded (>=0.75x width)",
        proportions_en,
        flags=re.I,
    )
    palette_en = _flat_zone_text(brut.get("palette_zones_en"), morph_en)
    jonction_raw = _strip_pose_leakage(
        _clean_text(brut.get("jonction_tete_torse_en"), torse_en),
        torse_en,
    )
    a_des_oreilles = _as_bool(brut.get("a_des_oreilles_visibles"), True)
    a_truffe = _as_bool(brut.get("a_truffe_proeminente_coloree"), False)
    a_doigts = _as_bool(brut.get("a_des_doigts_visibles"), True)
    tete_fondue = _as_bool(brut.get("tete_fondu_sans_cou_dans_torse"), False)
    torse_v_massif = _as_bool(brut.get("silhouette_torse_en_v_massif"), False)
    membres_fins = _as_bool(brut.get("membres_fins_filiformes"), False)
    oreilles_en = _clean_text(
        brut.get("oreilles_et_sommet_crane_en"),
        "pointed ears on top of head" if a_des_oreilles else "smooth earless dome head",
    )
    acc_en = _clean_text(brut.get("accessoires_et_marques_en"), "none")
    prof_raw = str(brut.get("profil_facial_type") or "").strip().lower()
    if prof_raw in {"visage_plat", "museau_court", "museau_allonge"}:
        profil_facial = prof_raw
    else:
        profil_facial = _resolve_facial_profile(
            {"tete_face_canonique_en": tete_en, "morphologie_espece_en": morph_en, "proportions_corps_en": proportions_en}
        )

    # Normalisation déterministe sans ambiguïté d'énumération VLM
    if torse_v_massif:
        corpulence_type = "muscular_broad_V"
    elif membres_fins:
        corpulence_type = "slender_thin_limbs"
    else:
        corpulence_type = str(brut.get("corpulence_type") or "stocky_round").strip().lower()

    if tete_fondue and not membres_fins:
        tete_col_type = "neckless_torpedo"
    elif "distinct_neck" in str(brut.get("tete_col_type") or "").lower() or membres_fins or not tete_fondue:
        tete_col_type = "distinct_neck"
    else:
        tete_col_type = "neckless_torpedo"

    if a_des_oreilles and "earless" in oreilles_en.lower():
        oreilles_en = "visible pointed ears on top/back of the head"
    if a_des_oreilles and "no ear" in proportions_en.lower():
        proportions_en = re.sub(r"\bno\s+ears?,?\s*(?:smooth\s+(?:dome\s+)?head)?", oreilles_en, proportions_en, flags=re.I)
    if a_des_oreilles and "no ear" in tete_en.lower():
        tete_en = re.sub(r"\bno\s+ears?,?\s*(?:smooth\s+(?:dome\s+)?head)?", oreilles_en, tete_en, flags=re.I)
    elif a_des_oreilles and "ear" not in tete_en.lower():
        tete_en = f"{tete_en}, {oreilles_en}"

    # Si corpulence = slender_thin_limbs ou tete_col = distinct_neck, bloquer toute fuite "neckless/wide-upper-chest"
    if "slender" in corpulence_type and any(k in jonction_raw.lower() for k in ("wide-upper-chest", "neckless", "teardrop", "torpedo")):
        jonction_en = f"slender body with thin stick-like arms and legs ({proportions_en})"
    else:
        jonction_en = jonction_raw
    contre_ombrage_en = _flat_zone_text(brut.get("contre_ombrage_et_zones_ventrales_en"), palette_en)
    exact_dorsal_en = _clean_text(brut.get("exact_nombre_forme_appendices_dorsaux_en"), dos_en)
    if exact_dorsal_en and exact_dorsal_en.lower() != "none":
        dos_en = exact_dorsal_en
        dorsal_saillant = _has_salient_dorsal_appendage(dos_en)
    # La réponse BOOLÉENNE dédiée prime sur la lecture du texte libre (troisième contre-preuve du 21/11/2026 :
    # deux lois grammaticales successives sur le texte se trompaient dans les deux sens). Le texte reste le repli
    # quand le modèle ne répond pas au booléen ; un désaccord entre les deux est consigné, pas tranché en silence.
    dorsal_texte = bool(dorsal_saillant)
    dorsal_booleen = _booleen3(brut.get("a_appendice_dorsal_saillant"))
    dorsal_source = "texte_libre"
    if dorsal_booleen is not None:
        dorsal_saillant = dorsal_booleen
        dorsal_source = "booleen_vision"

    if not a_truffe:
        tete_en = re.sub(
            r"\b(?:dark\s+)?(?:purple|magenta|violet|pink)\s+nose(?:\s+tip)?\b",
            "smooth continuous snout skin tip without any separate colored nose pad",
            tete_en,
            flags=re.I,
        )
        palette_en = re.sub(
            r"\b(?:dark\s+)?(?:purple|magenta|violet)\b(?=\s+(?:nose|snout|nostril))",
            "dark slate charcoal",
            palette_en,
            flags=re.I,
        )
        palette_en = re.sub(
            r"(snout\s+(?:nose\s+)?tip\s*:\s*)(?:dark\s+)?(?:purple|magenta|violet)\b",
            r"\1continuous with head top and belly underside (no separate nose pad)",
            palette_en,
            flags=re.I,
        )

    return {
        "espece_ou_archetype_observe_en": _clean_text(brut.get("espece_ou_archetype_observe_en"), sujet_hint),
        "tete_col_type": tete_col_type,
        "corpulence_type": corpulence_type,
        "profil_facial_type": profil_facial,
        "accessoires_et_marques_en": acc_en,
        "a_des_oreilles_visibles": bool(a_des_oreilles),
        "a_truffe_proeminente_coloree": bool(a_truffe),
        "a_des_doigts_visibles": bool(a_doigts),
        "oreilles_et_sommet_crane_en": oreilles_en,
        "est_cartoon_2d_plat": bool(est_2d),
        "angle_vue_ancre": angle,
        "pose_non_canonique_ou_triche_2d": bool(pose_nc),
        "jonction_tete_torse_en": jonction_en,
        "contre_ombrage_et_zones_ventrales_en": contre_ombrage_en,
        "exact_nombre_forme_appendices_dorsaux_en": exact_dorsal_en,
        "proportions_corps_en": proportions_en,
        "palette_zones_en": palette_en,
        "morphologie_espece_en": morph_en,
        "tete_face_canonique_en": tete_en,
        "torse_3d_en": torse_en,
        "appendices_medians_dos_en": dos_en,
        "bras_gauche_droite_apose_en": bras_en,
        "jambes_gauche_droite_en": jambes_en,
        "vetements_presents": bool(vetements),
        "a_appendice_dorsal_saillant": bool(dorsal_saillant),
        "a_appendice_dorsal_source": dorsal_source,
        "a_appendice_dorsal_desaccord_texte": bool(dorsal_booleen is not None and dorsal_booleen != dorsal_texte),
        "symetrie_bilaterale": bool(symetrie),
        "necessite_normalisation_3d": bool(est_2d or pose_nc or angle != "face"),
    }


def _flags_anatomiques(anatomie: dict[str, Any] | None) -> tuple[bool, bool, str, str, str]:
    """Extrait de façon uniforme (is_neckless, is_single_fin, jonction, contre_ombrage, dos)."""
    a = anatomie or {}
    jonction = _sanitize_positive_text(a.get("jonction_tete_torse_en", ""))
    contre_ombrage = _sanitize_positive_text(a.get("contre_ombrage_et_zones_ventrales_en", ""))
    dos = _sanitize_positive_text(
        a.get("exact_nombre_forme_appendices_dorsaux_en")
        or a.get("appendices_medians_dos_en", "")
    )
    is_neckless = ("neckless" in str(a.get("tete_col_type") or "").lower()) or any(
        k in jonction.lower() for k in ("neckless", "no neck", "torpedo", "teardrop")
    )
    if "slender" in str(a.get("corpulence_type") or "").lower() or "distinct_neck" in str(a.get("tete_col_type") or "").lower():
        is_neckless = False
    is_single_fin = bool(re.search(r"\b(one|single)\b.*\b(fin|dorsal)\b", dos.lower())) and not re.search(
        r"\bmane|crest|two|three|multiple\b", dos.lower()
    )
    return is_neckless, is_single_fin, jonction, contre_ombrage, dos


def _construire_prompt_volumisation_fidele_2d(
    anatomie: dict[str, Any],
    semantique: dict[str, Any] | None = None,
    corrections: list[str] | None = None,
) -> tuple[str, str]:
    """Prompt FLUX.2-dev `VAEEncode` + `ReferenceLatent` (denoise 0.46–0.55) pour passer
    d'un dessin 2D plat à contours d'encre vers un vrai modèle 3D animatique Pixar/DreamWorks,
    en conservant à 100 % la pose, le cadrage, les proportions, la forme faciale et chaque marque."""
    profil_facial = _resolve_facial_profile(anatomie)
    if profil_facial == "museau_allonge":
        facial_lock = "strictly preserve the exact forward-projecting snout silhouette and proportions"
    elif profil_facial == "museau_court":
        facial_lock = "strictly preserve the exact short muzzle silhouette and facial proportions"
    else:
        facial_lock = (
            "strictly keep the exact flat rounded facial silhouette, the nose of exactly the size and shape shown in the reference, "
            "exact eye spacing, mouth, teeth and expression, ZERO elongated dog or wolf muzzle"
        )

    acc_en = _clean_text(anatomie.get("accessoires_et_marques_en"), "")
    attrs_locked = [
        str(x).strip()
        for x in ((semantique or {}).get("attributs_verrouilles_en") or anatomie.get("attributs_verrouilles_en") or [])
        if str(x).strip()
    ]
    parts = [
        "convert this exact 2D flat cartoon drawing into a high-end 3D animated CGI feature film character render "
        "(Pixar / DreamWorks smooth clay-toon matte 3D finish) keeping the EXACT SAME silhouette, pose, limb placement, "
        "camera angle, body proportions, and colors",
        facial_lock,
        "replace flat 2D color fills and dark ink outlines with smooth continuous sculpted 3D volumetric surfaces, "
        "soft matte diffused clay shading (zero plastic gloss or white specular glare), rounded 3D ear folds, torso, arms and fabric thickness",
        "completely remove every 2D black ink outline, dark border stitch line, and thin protruding ink whisker hairline "
        "against a pure solid white studio background (#FFFFFF)",
    ]
    if acc_en and acc_en.lower() not in _NONE_TOKENS:
        parts.append(f"strictly preserve all accessories, markings, and exact positions: {acc_en}")
    if attrs_locked:
        parts.append("STRICTLY PRESERVE EVERY VISUAL FEATURE IN EXACT POSITION: " + ", ".join(attrs_locked))
    if corrections:
        parts.append("CORRECTIONS: " + "; ".join(c for c in corrections if c))
    positif = ", ".join(p.strip(" ,.") for p in parts if p and p.strip(" ,."))

    import flux_reference_synth

    neg_snout = (
        "elongated dog snout, projecting wolf muzzle, fox muzzle, protruding canine snout, "
        if profil_facial != "museau_allonge"
        else ""
    )
    neg_parts = [
        flux_reference_synth.NEGATIF_PAR_DEFAUT,
        f"flat 2D drawing, 2D cel outline, black ink lineart, dashed black outline creases, thin protruding black ink whisker lines, "
        f"{neg_snout}shiny glossy plastic highlights, changed pose, arms moved into A-pose when original arms hang down, "
        "invented clothing, deformed cheek star, blurred markings, missing scarf or bracelet, pedestal, floor shadow, cropped body",
    ]
    if not _has_accessories_or_clothing(anatomie):
        neg_parts.append(", ".join(_NO_CLOTHING_WORDS))
    return positif, ", ".join(neg_parts)


def _construire_prompt_face_canonique(
    anatomie: dict[str, Any],
    n_refs: int,
    corrections: list[str] | None = None,
    *,
    reference_only_identity: bool = False,
) -> tuple[str, str]:
    """Construit le couple (positif, negatif) pour FLUX.2 à partir d'anatomie + ancres.

    Utilise une vue maîtresse 3D anti-occlusion en trois-quarts avant léger (~22°, élévation ~8°)
    et A-pose symétrique détendue pour éviter l'aplatissement des museaux à 0° pur et révéler
    simultanément museau, joues, sourire, épaules et silhouette d'appendice dorsal.
    """
    ref_clause = (
        "the exact character shown in reference image 1 and reference image 2"
        if n_refs >= 2
        else "the exact character shown in reference image 1"
    )
    est_cartoon = bool(anatomie.get("est_cartoon_2d_plat", True))
    morph = _sanitize_positive_text(anatomie.get("morphologie_espece_en", ""))
    is_neckless, is_single_fin, jonction, contre_ombrage, dos = _flags_anatomiques(anatomie)
    proportions = _sanitize_positive_text(anatomie.get("proportions_corps_en", ""))
    palette = _sanitize_positive_text(anatomie.get("palette_zones_en", ""))
    tete = _sanitize_positive_text(anatomie.get("tete_face_canonique_en", ""))
    torse = _sanitize_positive_text(anatomie.get("torse_3d_en", ""))
    bras = _sanitize_positive_text(anatomie.get("bras_gauche_droite_apose_en", ""))
    jambes = _sanitize_positive_text(anatomie.get("jambes_gauche_droite_en", ""))
    a_dorsal = _dos_saillant(anatomie)
    profil_facial = _resolve_facial_profile(anatomie)
    acc_en = _clean_text(anatomie.get("accessoires_et_marques_en"), "none")
    has_acc_or_clothes = _has_accessories_or_clothing(anatomie)
    attrs_locked = [str(x).strip() for x in (anatomie.get("attributs_verrouilles_en") or []) if str(x).strip()]
    modifs = _clean_text(anatomie.get("modifications_demandees"), "")

    if profil_facial == "museau_allonge":
        facial_clause = "full forward-projecting 3D conical snout length and clean colored snout flanks without foreshortening collapse"
        facial_short = "projecting 3D muzzle length"
    elif profil_facial == "museau_court":
        facial_clause = "natural gentle short 3D muzzle proportional to reference without elongation"
        facial_short = "short proportional facial muzzle"
    else:
        facial_clause = "smooth rounded flat facial profile faithful to reference, nose of exactly the size and shape shown in the reference, NO elongated dog or wolf snout"
        facial_short = "smooth rounded flat facial profile"

    if est_cartoon:
        style_clause = (
            f"faithful stylized 3D cartoon character turnaround model / official 3D animated feature adaptation of {ref_clause}, "
            f"even smooth matte painted clay-toon 3D surface (non-glossy diffuse finish, zero plastic specular glare, zero white highlights on dark fur or fins), soft diffused studio lighting with subtle 3D curvature shading, "
            f"STRICTLY preserving the exact torso-to-limb silhouette, exact neck/shoulder transition, exact leg-to-torso length ratio, {facial_short}, ears/fins, exact eye placement, exact mouth expression and every facial feature, and exact regional countershading colors of {ref_clause}"
        )
    else:
        style_clause = (
            f"High-end 3D CGI animated character model of {ref_clause}, "
            "smooth sculpted volumetric 3D animation studio CGI render, soft diffused studio lighting, faithful proportions and materials"
        )

    parts = [
        style_clause,
        f"CANONICAL 3D HERO THREE-QUARTER FRONT VIEW: gentle ~22-degree front three-quarter turn with subtle ~8-degree slight downward camera elevation, "
        f"clearly showing BOTH eyes, {facial_clause}, relaxed symmetrical standing A-pose",
    ]
    if acc_en and acc_en.lower() not in _NONE_TOKENS:
        parts.append(f"strictly wearing and featuring exact accessories and markings: {acc_en}")
    if attrs_locked:
        parts.append("STRICTLY PRESERVE ALL REFERENCE DETAILS: " + ", ".join(attrs_locked))
    if modifs:
        parts.append(f"REQUESTED MODIFICATIONS: {modifs}")
    if not reference_only_identity:
        for _seg in (jonction, contre_ombrage, proportions, palette, morph, tete, torse):
            if _seg and _seg not in parts:
                parts.append(_seg)
        if is_neckless:
            parts.append("neckless continuous body silhouette with head and snout fusing seamlessly into wide upper torso without any thin neck constriction")
        if anatomie.get("a_truffe_proeminente_coloree") is False and profil_facial == "museau_allonge":
            parts.append("smooth continuous snout tip sharing upper head skin color and light underside with only two flat dark charcoal nostrils and ZERO separate colored nose pad")
        if anatomie.get("a_des_doigts_visibles") is False:
            parts.append("sleek continuous fingerless rounded paddle-shaped arm tips with conspicuous light underside countershading stripe inside both arms")
        if a_dorsal and dos and dos.lower() != "none":
            parts.append(f"dorsal spine strictly has {dos}, centered along the spine without chest or armpit fins")
            if is_single_fin:
                parts.append("EXACTLY ONE single smooth dorsal fin on back spine, ZERO extra spines or multiple spikes")
        else:
            parts.append("clean smooth symmetrical torso flanks and clean underarms")
    else:
        parts.append("clean smooth torso flanks matching reference images")
    if reference_only_identity:
        parts.append(
            "matching exact limb thickness and silhouette from reference images, both arms angled diagonally outward and downward at 35 to 45 degrees with wide clear white gap under armpits and hands well clear of hips and thighs"
        )
        parts.append(
            "matching exact leg/foot proportions from reference images, standing upright slightly apart with feet flat on ground"
        )
    else:
        parts.append(
            bras + ", both arms angled diagonally outward and downward at 35 to 45 degrees with wide clear white gap under armpits and hands well clear of hips and thighs"
        )
        parts.append(
            jambes + ", standing upright slightly apart with feet flat on ground"
        )
    parts.append(
        "single centered full-body character from top of head/ears to soles of feet, generous pure solid white studio background (#FFFFFF) margin around the whole figure"
    )
    if corrections:
        parts.append("CRITICAL CORRECTIONS: " + "; ".join(c for c in corrections if c))
    positif = ", ".join(p.strip(" ,.") for p in parts if p and p.strip(" ,."))

    import flux_reference_synth
    neg_snout = (
        "squashed flattened frog-like face, collapsed short snout, "
        if profil_facial == "museau_allonge"
        else "elongated dog snout, projecting wolf muzzle, fox muzzle, protruding canine snout, "
    )
    neg_parts = [
        flux_reference_synth.NEGATIF_PAR_DEFAUT,
        f"flat 2D drawing, 2D cartoon cel shading, black ink outlines, extreme 90 degree side profile view, "
        f"rear back view turned away, {neg_snout}"
        "huge screaming gaping black jaw hole, protruding tongue, "
        "arms raised overhead in V-pose, arms pointing at camera, thumb in front of chin, "
        "arms pressed tightly against hips or legs, hands touching thighs, "
        "shiny black plastic glare, glossy white specular streaks turning dark crest gray, darkened black torso mismatched to brown head, "
        "multiple invented dorsal spikes when reference has one fin, fins growing out of chest or belly, "
        "extra limbs, three arms, duplicate character, pedestal, display stand, round base, floor shadow, cropped feet",
    ]
    if est_cartoon:
        neg_parts.append(
            "realistic animal fur strands, fuzzy plush teddy bear texture, photorealistic hair fibers, "
            "generic bear proportions, thickened bulky limbs when reference has thin cartoon limbs, "
            "sharp bear claws unless present in reference, redesigned character"
        )
    if not has_acc_or_clothes:
        neg_parts.append(", ".join(_NO_CLOTHING_WORDS))
    if is_neckless:
        neg_parts.append("separate thin human neck, long human legs, humanoid waist, frog head, flat toad mouth")
    if anatomie.get("a_truffe_proeminente_coloree") is False and profil_facial == "museau_allonge":
        neg_parts.append("colored dog nose pad, protruding round mammal nose button, purple clown nose, magenta snout cap, pig snout tip")
    if anatomie.get("a_des_doigts_visibles") is False:
        neg_parts.append("human fingers, four separated fingers, five splayed fingers, bulky claws, arms hanging flat against ribs")
    if is_single_fin:
        neg_parts.append("three dorsal spikes, Sonic hedgehog spines, row of multiple fins, jagged serrated fin, two separate dorsal fins, double dorsal fin on nape and back")
    negatif = ", ".join(neg_parts)
    return positif, negatif


def verifier_face_3d_canonique(
    face_candidate_png: str | Path,
    ancres: list[str],
    anatomie: dict[str, Any] | None = None,
    *,
    work_dir: Path | str | None = None,
    unload_vlm: bool = True,
) -> dict[str, Any]:
    """Porte VLM stricte à 5 critères pour la vue maîtresse 3D (~22° trois-quarts avant A-pose)."""
    cand_p = Path(face_candidate_png)
    if not cand_p.is_file():
        return {
            "ok": False,
            "score_criteres": 0,
            **{k: False for k in FACE_3D_CRITERIA},
            "corrections_en": ["candidate image missing"],
            "raisons_echec": ["image candidate introuvable"],
        }

    cache_dir = Path(work_dir) if work_dir is not None else cand_p.parent / "_vlm_blanc"
    cand_blanc = _aplatir_sur_blanc(cand_p, cache_dir, tag="cand")
    ancre_blancs = [
        _aplatir_sur_blanc(a, cache_dir, tag=f"ref{i}")
        for i, a in enumerate((ancres or [])[:2])
        if a and Path(a).is_file()
    ]
    images_vlm = [cand_blanc] + ancre_blancs[:2]

    _, is_single_fin_expected, _, _, _ = _flags_anatomiques(anatomie)
    dos_expected = str((anatomie or {}).get("exact_nombre_forme_appendices_dorsaux_en") or (anatomie or {}).get("appendices_medians_dos_en") or "").strip()
    jonc_expected = str((anatomie or {}).get("jonction_tete_torse_en") or "").strip()
    dorsal_clause = (
        f"Expected dorsal spine/tail: {dos_expected}."
        if dos_expected and dos_expected.lower() != "none"
        else ""
    )
    single_fin_strict = (
        " CRITICAL SINGLE-FIN COUNT RULE: Image 2/3 has ONLY ONE SINGLE dorsal fin — inspect the nape AND back silhouette of Image 1 carefully; return FALSE immediately if you see TWO OR MORE separate dorsal fins (e.g. one behind head AND a second lower down on back) or multiple spikes!"
        if is_single_fin_expected
        else ""
    )
    jonc_clause = f"Expected neck/torso/leg proportions: {jonc_expected}." if jonc_expected else ""
    schema_solo = (
        '{"vraie_vue_de_face_0_deg": true|false, '
        '"deux_bras_apose_separes": true|false, '
        '"pas_appendice_dorsal_sur_flanc": true|false, '
        '"un_seul_aileron_sans_doublon": true|false, '
        '"nombre_appendices_dorsaux_distincts_vus": 0, '
        '"volume_3d_plein_corps_entier": true|false, '
        '"corrections_pose_en": ["..."]}'
    )
    q_solo = (
        "Inspect ONLY this SINGLE candidate 3D CGI character render carefully (never assume an action pose from memory).\n"
        f"{dorsal_clause}\n"
        "Judge STRICTLY on geometry, pose, framing, and dorsal count:\n"
        "1. vraie_vue_de_face_0_deg: Is this a clean front or gentle ~15-30 degree front three-quarter view showing BOTH eyes clearly and the snout projecting forward toward the camera? Return FALSE ONLY if it is a 90-degree side profile hiding one eye, or a rear back view.\n"
        "2. deux_bras_apose_separes: Are BOTH arms in THIS single image lowered downward/outward along the sides in a standing A-pose clear of hips (NOT raised overhead above the head in a V-pose)?\n"
        "3. nombre_appendices_dorsaux_distincts_vus: Integer count of separate discrete dorsal fins/protuberances visible behind the head/nape/back silhouette (if one fin sticks out behind the neck AND another separate fin sticks out lower down on the back, count = 2; if only one continuous fin/crest or none, count = 1 or 0).\n"
        f"4. un_seul_aileron_sans_doublon: Look strictly from the top of the head/nape down the entire back silhouette — is there AT MOST ONE SINGLE dorsal fin/crest sticking out (return FALSE if you see two separate triangular fins stacked one above the other on head/nape and back)?\n"
        f"5. pas_appendice_dorsal_sur_flanc: Return FALSE if a fin/tail grows from chest/belly/armpit.{single_fin_strict}\n"
        "6. volume_3d_plein_corps_entier: Is the entire full body from head crown to feet cleanly framed with smooth 3D volumetric shading?\n"
        "In corrections_pose_en, list concise English fixes ONLY for failed criteria (empty list if all pass)."
    )

    schema_id = '{"meme_personnage": true|false, "corrections_en": ["..."]}'
    q_id = (
        "Image 1 is a candidate 3D CGI character hero turnaround render (~20-25 degree slight front three-quarter view). "
        "Image 2 (and Image 3 if present) are the official identity anchor(s).\n"
        f"{jonc_clause} {dorsal_clause}\n"
        "1. meme_personnage: Does Image 1 faithfully preserve the exact character identity, head-torso junction and leg-to-body ratio, exact projecting snout/face shape (NOT squashed flat!), exact ears/horns/gills, and exact countershading / belly patch / uniform head+torso hue as Image 2/3 (Return FALSE if torso darkened to black when anchor is brown/colored, if nose got a false colored mammal nose cap when anchor has smooth continuous snout skin, if body silhouette distorted away from Image 2/3, or if clothes were invented)?\n"
        "IMPORTANT: Target pose is ALWAYS relaxed upright A-pose at gentle ~22-deg front three-quarter with calm closed/smiling mouth — NEVER ask for raised V-arms, thumbs-up, or wide screaming mouth.\n"
        "In corrections_en, list concise English fixes ONLY if meme_personnage is false (empty list if true)."
    )

    import vlm_judge
    try:
        brut_solo = vlm_judge.ask_vlm([cand_blanc], q_solo, schema_hint=schema_solo, timeout=90)
        if not isinstance(brut_solo, dict):
            brut_solo = {}
        # Chemin compatible si un mock/test répond directement avec le schéma complet 5 critères en 1 appel
        if "meme_personnage" in brut_solo:
            brut = brut_solo
        else:
            brut_id = vlm_judge.ask_vlm(images_vlm, q_id, schema_hint=schema_id, timeout=90)
            if not isinstance(brut_id, dict):
                brut_id = {}
            corr_merged: list[str] = []
            for ck in ("corrections_pose_en",):
                v_c = brut_solo.get(ck)
                if isinstance(v_c, list):
                    corr_merged.extend(str(x).strip() for x in v_c if str(x).strip())
            v_id_c = brut_id.get("corrections_en")
            if isinstance(v_id_c, list):
                corr_merged.extend(str(x).strip() for x in v_id_c if str(x).strip())
            elif v_id_c:
                corr_merged.append(str(v_id_c).strip())
            brut = {
                **brut_solo,
                "meme_personnage": brut_id.get("meme_personnage", False),
                "corrections_en": corr_merged,
            }
    finally:
        if unload_vlm:
            decharger_ollama_vram()

    if not isinstance(brut, dict):
        brut = {}

    verdict: dict[str, Any] = {}
    for k in FACE_3D_CRITERIA:
        verdict[k] = _as_bool(brut.get(k), False)
    try:
        n_fins = int(brut.get("nombre_appendices_dorsaux_distincts_vus", 1))
    except Exception:
        n_fins = 1
    single_fin_bool = _as_bool(brut.get("un_seul_aileron_sans_doublon"), True)
    if is_single_fin_expected and (n_fins >= 2 or not single_fin_bool):
        verdict["pas_appendice_dorsal_sur_flanc"] = False
    corrections_raw = brut.get("corrections_en")
    corrections = (
        [str(c).strip() for c in corrections_raw if str(c).strip()]
        if isinstance(corrections_raw, list)
        else ([] if not corrections_raw else [str(corrections_raw).strip()])
    )
    if is_single_fin_expected and (n_fins >= 2 or not single_fin_bool):
        corrections.append("remove extra duplicate dorsal fin so ONLY ONE single central dorsal fin appears on back")
    raisons_echec = [k for k in FACE_3D_CRITERIA if not verdict[k]]
    score = sum(1 for k in FACE_3D_CRITERIA if verdict[k])
    verdict["ok"] = score == len(FACE_3D_CRITERIA)
    verdict["score_criteres"] = score
    verdict["corrections_en"] = corrections
    verdict["raisons_echec"] = raisons_echec
    return verdict


_CONTRADICTION_CORRECTION_RX = re.compile(
    r"\b(?:raised|overhead|v[- ]?shape|upward|raise\s+(?:left|right|both)?\s*arms?|third\s+arm|three\s+arms|thumbs?[- ]?up|"
    r"wide\s+open\s+mouth|gaping|screaming|side\s+profile|as\s+required|is\s+satisfied|criterion\s+is\s+satisfied)\b|\(correct\)",
    re.I,
)


def _filtrer_corrections_face(raw_corrections: list[str]) -> list[str]:
    """Élimine les remarques contradictoires (ex. 'raise arm in V-shape') ou satisfaites."""
    propres: list[str] = []
    for item in raw_corrections:
        for seg in re.split(r"[;\n]+", str(item or "")):
            s = seg.strip(" .,")
            if not s or _CONTRADICTION_CORRECTION_RX.search(s):
                continue
            if s not in propres:
                propres.append(s)
    return propres


def _directives_correction_face(
    verdict: dict[str, Any],
    anatomie: dict[str, Any] | None = None,
) -> list[str]:
    corr = _filtrer_corrections_face(list(verdict.get("corrections_en") or []))
    profil_facial = _resolve_facial_profile(anatomie)
    snout_pose_phrase = (
        "showing BOTH eyes clearly and full protruding snout length toward front"
        if profil_facial == "museau_allonge"
        else "showing BOTH eyes clearly with faithful smooth facial profile (no elongated dog snout)"
    )
    snout_id_phrase = (
        "projecting conical snout, "
        if profil_facial == "museau_allonge"
        else "faithful facial profile (no dog snout), exact accessories and cheek/body markings, "
    )
    if not verdict.get("vraie_vue_de_face_0_deg"):
        corr.append(f"CRITICAL: render gentle ~22-degree front three-quarter view {snout_pose_phrase}")
    if not verdict.get("deux_bras_apose_separes"):
        corr.append(
            "CRITICAL: lower BOTH left and right arms down at 38-degree A-pose beside hips, NEVER raise arms overhead, NEVER stretch arm in front of chin"
        )
    if not verdict.get("pas_appendice_dorsal_sur_flanc"):
        corr.append(
            "CRITICAL: keep only exact dorsal spine appendage centered along back spine matching anchor count (NO extra multiple spikes, NO chest/armpit fins)"
        )
    if not verdict.get("volume_3d_plein_corps_entier"):
        corr.append(
            "CRITICAL: zoom out for full head-to-toe body with white margin around feet and head, smooth stylized 3D cartoon clay-toon shading without 2D black ink lines"
        )
    if not verdict.get("meme_personnage"):
        corr.append(
            f"CRITICAL: strictly preserve the exact body proportions, V-shoulders vs slender build, {snout_id_phrase}"
            "swept ears, uniform head/torso color match, and smooth cartoon palette of reference image 1"
        )
    return corr[:6]


def _executer_flux_synth(
    prompt: str,
    run_id: str,
    *,
    output_dir: Path,
    width: int,
    height: int,
    steps: int,
    seed: int,
    reference_images: list[str],
    reference_megapixels: float,
    negative_prompt: str,
    keep_warm: bool = True,
    use_source_latent: bool = False,
    reference_denoise: float = 0.08,
    cfg_scale: float | None = None,
) -> dict[str, Any]:
    """Exécute FLUX.2 ReferenceLatent sans vider la RAM ComfyUI entre essais consécutifs.

    Délègue directement à `flux_reference_synth.synth` si la fonction a été monkeypatchée
    (tests unitaires), si `keep_warm=False`, ou en passant le latent initial `use_source_latent=True`.
    """
    import flux_reference_synth

    synth_fn = getattr(flux_reference_synth, "synth", None)
    is_real_synth = (
        synth_fn is not None
        and getattr(synth_fn, "__module__", "") == "flux_reference_synth"
        and getattr(synth_fn, "__qualname__", "") == "synth"
    )
    if (not keep_warm) or (not is_real_synth) or os.environ.get("AURORA_FLUX_NO_KEEP_WARM") == "1":
        if use_source_latent and reference_images:
            return flux_reference_synth.synth(
                prompt,
                run_id,
                output_dir=output_dir,
                width=width,
                height=height,
                steps=steps,
                seed=seed,
                reference_image=reference_images[0],
                reference_denoise=reference_denoise,
                negative_prompt=negative_prompt,
                use_source_latent=True,
                cfg_scale=cfg_scale,
            )
        return flux_reference_synth.synth(
            prompt,
            run_id,
            output_dir=output_dir,
            width=width,
            height=height,
            steps=steps,
            seed=seed,
            reference_images=reference_images,
            reference_megapixels=reference_megapixels,
            negative_prompt=negative_prompt,
        )

    comfy_base = (os.environ.get("AURORA_COMFY_URL") or getattr(flux_reference_synth, "COMFY_BASE", COMFY_BASE)).rstrip("/")
    envois_dir = REPO_ROOT / ".aurora" / "identite" / "_envois"
    try:
        if use_source_latent and reference_images:
            src_flat = flux_reference_synth.preparer_reference(
                reference_images[0], envois_dir / f"{run_id}_source_latent.png"
            )
            ref_name = flux_reference_synth.upload_reference_image(src_flat["envoyee"], comfy_base)
            if not ref_name:
                return {"ok": False, "error": "upload_reference_image failed for source latent"}
            workflow = flux_reference_synth.build_workflow(
                prompt,
                width=width,
                height=height,
                steps=steps,
                seed=seed,
                filename_prefix=f"aurora_{run_id}",
                reference_comfy_name=ref_name,
                reference_denoise=reference_denoise,
                negative_prompt=negative_prompt,
                use_source_latent=True,
                cfg_scale=cfg_scale,
            )
        else:
            refs_up = flux_reference_synth.televerser_references(
                list(reference_images), dossier=envois_dir, prefixe=run_id, comfy_base=comfy_base
            )
            workflow = flux_reference_synth.build_workflow(
                prompt,
                width=width,
                height=height,
                steps=steps,
                seed=seed,
                filename_prefix=f"aurora_{run_id}",
                reference_comfy_names=[e["comfy_name"] for e in refs_up],
                reference_megapixels=reference_megapixels,
                negative_prompt=negative_prompt,
            )
        prompt_id = flux_reference_synth.post_prompt(workflow, comfy_base)
        job_lost_cls = getattr(flux_reference_synth, "JobLostError", RuntimeError)
        job_failed_cls = getattr(flux_reference_synth, "JobFailedError", RuntimeError)
        try:
            entry = flux_reference_synth.poll_history(prompt_id, comfy_base=comfy_base)
        except job_lost_cls:
            prompt_id = flux_reference_synth.post_prompt(workflow, comfy_base)
            entry = flux_reference_synth.poll_history(prompt_id, comfy_base=comfy_base)
        except job_failed_cls as echec:
            if not getattr(echec, "memoire", False):
                raise
            liberer_comfyui_vram(comfy_base)
            prompt_id = flux_reference_synth.post_prompt(workflow, comfy_base)
            entry = flux_reference_synth.poll_history(prompt_id, comfy_base=comfy_base)
        url = flux_reference_synth.output_path_from_history(entry, comfy_base)
        out_path = Path(output_dir) / f"{run_id}_reference.png"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        size = flux_reference_synth.fetch_to(url, out_path)
        sidecar = Path(output_dir) / f"{run_id}_prompt.txt"
        try:
            sidecar.write_text(prompt, encoding="utf-8")
        except OSError:
            pass
        return {
            "ok": True,
            "run_id": run_id,
            "prompt": prompt,
            "prompt_id": prompt_id,
            "seed": int(seed),
            "width": width,
            "height": height,
            "steps": steps,
            "reference_path": str(out_path),
            "prompt_sidecar_path": str(sidecar),
            "size_bytes": size,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def volumiser_reference_2d_fidele(
    image_path: str | Path,
    dest_path: str | Path,
    *,
    canvas_size: int | None = 1024,
    marge_ratio: float = 0.08,
    intensite_relief: float = 0.36,
) -> dict[str, Any]:
    """Applique un ombrage de volume 3D doux verrouillé pixel-par-pixel sur la silhouette exacte 2D.

    Préserve 100 % des couleurs, marques (étoile sur joue, yeux), écharpes/accessoires et silhouette (`IoU >= 0.98`).
    """
    import cartoon_2d_volumizer as c2v

    src = Path(image_path)
    dst = Path(dest_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as opened:
        im_t = ImageOps.exif_transpose(opened)
        if "A" in im_t.getbands() and float((np.asarray(im_t.getchannel("A")) < 25).mean()) >= 0.02:
            rgba_in = np.asarray(im_t.convert("RGBA"), dtype=np.uint8).copy()
        else:
            rgba_in = _extract_rgba_cutout(im_t)

    shaded_pil = c2v.gonfler_ombrage_lumo_3d(rgba_in, intensite_relief=intensite_relief)
    shaded = np.asarray(shaded_pil.convert("RGBA"), dtype=np.uint8).copy()

    # Verrouillage strict de la silhouette pour garantir IoU >= 0.98 même sur petites résolutions
    omega = rgba_in[..., 3] > 127
    if omega.any():
        shaded[omega, 3] = np.maximum(shaded[omega, 3], np.maximum(rgba_in[omega, 3], np.uint8(140)))
    shaded[~omega & (rgba_in[..., 3] == 0), 3] = 0
    shaded[shaded[..., 3] == 0, :3] = 0

    iou_px = float(np.logical_and(omega, shaded[..., 3] > 127).sum()) / max(
        float(np.logical_or(omega, shaded[..., 3] > 127).sum()), 1.0
    )
    tmp_shaded = dst.with_name(f".{dst.stem}_lumo_tmp.png")
    Image.fromarray(shaded, mode="RGBA").save(tmp_shaded, format="PNG")
    try:
        if canvas_size is not None and int(canvas_size) > 0:
            res = detourer_et_centrer_rgba(
                tmp_shaded, dst, canvas_size=int(canvas_size), marge_ratio=marge_ratio, already_cutout_rgba=True
            )
        else:
            os.replace(tmp_shaded, dst)
            ys, xs = np.nonzero(shaded[..., 3] > 24)
            bbox = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if len(ys) else [0, 0, shaded.shape[1] - 1, shaded.shape[0] - 1]
            res = {
                "ok": True,
                "path": str(dst),
                "bbox": bbox,
                "y_range": [bbox[1], bbox[3]],
                "width": shaded.shape[1],
                "height": shaded.shape[0],
            }
    finally:
        if tmp_shaded.is_file():
            tmp_shaded.unlink(missing_ok=True)

    return {**res, "iou_pixel": round(iou_px, 4), "mode": "fidelite_stricte_lumo_2d"}


def _extraire_sil_et_regions_saillantes(image_path: str | Path) -> tuple[np.ndarray, np.ndarray, list[tuple[int, float]]]:
    """Retourne `(fg_norm_256, fg_orig_mask, [(hue_bin_180, frac), ...])` pour la porte de fidélité."""
    with Image.open(image_path) as im:
        rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
    rgb = rgba[..., :3]
    alpha = rgba[..., 3]
    if float((alpha < 25).mean()) >= 0.02:
        fg = alpha > 127
    else:
        fg = np.max(255 - rgb, axis=2) > 16
    ys, xs = np.nonzero(fg)
    if len(ys) < 16:
        return np.zeros((256, 256), dtype=bool), fg, []
    crop = fg[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8) * 255
    ch, cw = crop.shape
    side = max(ch, cw)
    sq = np.zeros((side, side), dtype=np.uint8)
    sq[(side - ch) // 2:(side - ch) // 2 + ch, (side - cw) // 2:(side - cw) // 2 + cw] = crop
    fg_norm = cv2.resize(sq, (256, 256), interpolation=cv2.INTER_NEAREST) > 127

    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    sat_fg = fg & (hsv[..., 1] >= 55) & (hsv[..., 2] >= 45)
    total_fg = max(float(fg.sum()), 1.0)
    hues = hsv[..., 0][sat_fg]
    # Regrouper les régions chromatiques saillantes sur 12 secteurs de teinte (pas 15 en HSV OpenCV [0..180))
    salient: list[tuple[int, float]] = []
    for hb in range(0, 180, 15):
        h_mid = hb + 7
        dh = np.abs(hues.astype(np.int16) - h_mid)
        dh = np.minimum(dh, 180 - dh)
        frac = float((dh <= 9).sum()) / total_fg
        if 0.0015 <= frac <= 0.60:
            salient.append((h_mid, frac))
    return fg_norm, fg, salient


def verifier_fidelite_geometrique_et_chromatique(
    cand_path: str | Path,
    ref_path: str | Path,
    *,
    min_iou: float = 0.85,
    min_chroma: float = 0.70,
) -> dict[str, Any]:
    """Porte stricte vérifiant la conservation silhouette (`IoU >= min_iou`) et régions chromatiques saillantes."""
    cn_norm, cn_raw, _ = _extraire_sil_et_regions_saillantes(cand_path)
    rf_norm, rf_raw, salient_ref = _extraire_sil_et_regions_saillantes(ref_path)

    inter_shape = float(np.logical_and(cn_norm, rf_norm).sum())
    union_shape = max(float(np.logical_or(cn_norm, rf_norm).sum()), 1.0)
    iou_shape = inter_shape / union_shape

    if cn_raw.shape == rf_raw.shape:
        iou_canvas = float(np.logical_and(cn_raw, rf_raw).sum()) / max(
            float(np.logical_or(cn_raw, rf_raw).sum()), 1.0
        )
    else:
        iou_canvas = iou_shape

    with Image.open(cand_path) as cim:
        c_rgba = np.asarray(cim.convert("RGBA"), dtype=np.uint8)
    c_hsv = cv2.cvtColor(c_rgba[..., :3], cv2.COLOR_RGB2HSV)
    c_sat_h = c_hsv[..., 0][cn_raw & (c_rgba[..., 3] > 127) & (c_hsv[..., 1] >= 45) & (c_hsv[..., 2] >= 35)]
    c_total = max(float(cn_raw.sum()), 1.0)

    kept = 0
    for h_mid, ref_frac in salient_ref:
        dh = np.abs(c_sat_h.astype(np.int16) - h_mid)
        dh = np.minimum(dh, 180 - dh)
        c_frac = float((dh <= 12).sum()) / c_total
        if c_frac >= 0.30 * ref_frac:
            kept += 1
    chroma_cons = (kept / float(len(salient_ref))) if salient_ref else 1.0

    raisons: list[str] = []
    if iou_shape < min_iou:
        raisons.append(f"iou_shape {iou_shape:.3f} < {min_iou:.2f}")
    if salient_ref and chroma_cons < float(min_chroma):
        raisons.append(
            f"conservation_chromatique {chroma_cons:.2f} < {float(min_chroma):.2f} ({kept}/{len(salient_ref)})"
        )
    return {
        "ok": not raisons,
        "iou_shape": round(iou_shape, 4),
        "iou_canvas": round(iou_canvas, 4),
        "regions_ref": len(salient_ref),
        "regions_preservees": kept,
        "conservation_chromatique": round(chroma_cons, 4),
        "raisons": raisons,
    }


def _proteger_achromatique_contre_saignement_lab(
    cand_path: str | Path,
    ref_path: str | Path,
    out_path: str | Path | None = None,
    *,
    chroma_max_src: float = 22.0,
    luma_min_src: float = 180.0,
    delta_ab_thresh: float = 24.0,
) -> dict[str, Any]:
    """Loi CIE Lab anti-saignement chromatique : préserve L* (ombrage 3D FLUX) sur zones blanches/achromatiques
    claires tout en amortissant tout débordement parasite a*, b* issu d'un accessoire voisin."""
    with Image.open(cand_path) as cim:
        c_rgba = np.asarray(cim.convert("RGBA"), dtype=np.uint8).copy()
    with Image.open(ref_path) as rim:
        r_rgba = np.asarray(rim.convert("RGBA"), dtype=np.uint8)

    ch, cw = c_rgba.shape[:2]
    c_has_a = float((c_rgba[..., 3] < 25).mean()) >= 0.02
    fg_c = (c_rgba[..., 3] > 127) if c_has_a else (c_rgba[..., :3].min(axis=2) < 245)
    r_has_a = float((r_rgba[..., 3] < 25).mean()) >= 0.02
    fg_r = (r_rgba[..., 3] > 127) if r_has_a else (r_rgba[..., :3].min(axis=2) < 245)

    yc, xc = np.nonzero(fg_c)
    yr, xr = np.nonzero(fg_r)
    if len(xc) < 64 or len(xr) < 64:
        return {"applied": False, "fixed_pixels": 0}

    cx0, cy0, cx1, cy1 = int(xc.min()), int(yc.min()), int(xc.max()), int(yc.max())
    rx0, ry0, rx1, ry1 = int(xr.min()), int(yr.min()), int(xr.max()), int(yr.max())
    s_iso = min(
        float(max(1, cx1 - cx0)) / float(max(1, rx1 - rx0)),
        float(max(1, cy1 - cy0)) / float(max(1, ry1 - ry0)),
    )
    M = np.array(
        [
            [s_iso, 0.0, 0.5 * (cx0 + cx1) - s_iso * 0.5 * (rx0 + rx1)],
            [0.0, s_iso, 0.5 * (cy0 + cy1) - s_iso * 0.5 * (ry0 + ry1)],
        ],
        dtype=np.float32,
    )
    r_rgb_w = cv2.warpAffine(r_rgba[..., :3], M, (cw, ch), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255))
    fg_r_w = cv2.warpAffine(fg_r.astype(np.uint8), M, (cw, ch), flags=cv2.INTER_NEAREST) > 0

    both_fg = fg_c & fg_r_w
    if not both_fg.any():
        return {"applied": False, "fixed_pixels": 0}

    rgb_src = r_rgb_w.astype(np.float32)
    chroma_src = rgb_src.max(axis=2) - rgb_src.min(axis=2)
    luma_src = 0.299 * rgb_src[..., 0] + 0.587 * rgb_src[..., 1] + 0.114 * rgb_src[..., 2]
    achrom = both_fg & (chroma_src < float(chroma_max_src)) & (luma_src >= float(luma_min_src))
    # Ne protéger que l'intérieur (erodé 2 px) des plages achromatiques claires
    achrom_inner = cv2.erode(achrom.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    if not achrom_inner.any():
        achrom_inner = achrom

    lab_cand = cv2.cvtColor(c_rgba[..., :3], cv2.COLOR_RGB2LAB).astype(np.float32)
    lab_src = cv2.cvtColor(r_rgb_w, cv2.COLOR_RGB2LAB).astype(np.float32)
    delta_ab = np.hypot(lab_cand[..., 1] - lab_src[..., 1], lab_cand[..., 2] - lab_src[..., 2])
    fix_mask = achrom_inner & (delta_ab > float(delta_ab_thresh))
    n_fixed = int(fix_mask.sum())
    if n_fixed == 0:
        return {"applied": False, "fixed_pixels": 0}

    w_damp = np.where(fix_mask, np.clip((delta_ab - float(delta_ab_thresh)) / 14.0, 0.0, 1.0) * 0.90, 0.0)
    lab_out = lab_cand.copy()
    lab_out[..., 1] = lab_cand[..., 1] * (1.0 - w_damp) + lab_src[..., 1] * w_damp
    lab_out[..., 2] = lab_cand[..., 2] * (1.0 - w_damp) + lab_src[..., 2] * w_damp
    rgb_out = cv2.cvtColor(np.clip(np.round(lab_out), 0, 255).astype(np.uint8), cv2.COLOR_LAB2RGB)

    c_rgba[..., :3] = rgb_out
    dst_p = Path(out_path or cand_path)
    if c_has_a:
        Image.fromarray(c_rgba, mode="RGBA").save(dst_p, format="PNG")
    else:
        Image.fromarray(c_rgba[..., :3], mode="RGB").save(dst_p, format="PNG")
    return {
        "applied": True,
        "fixed_pixels": n_fixed,
        "max_delta_ab": round(float(delta_ab[fix_mask].max()), 2),
    }


def _compute_aspect_preserving_dims(image_path: str | Path, total_pixels: int = 896 * 1024) -> tuple[int, int]:
    """Calcule `(width, height)` multiples de 64 respectant le ratio exact de l'image."""
    try:
        with Image.open(image_path) as im:
            w0, h0 = im.size
        aspect = max(0.45, min(2.2, float(w0) / max(float(h0), 1.0)))
        h_f = math.sqrt(float(total_pixels) / aspect)
        w_f = h_f * aspect
        w_out = int(np.clip(round(w_f / 64.0) * 64, 640, 1280))
        h_out = int(np.clip(round(h_f / 64.0) * 64, 640, 1280))
        return w_out, h_out
    except Exception:
        return 896, 1024


# ── Identité portée par l'image, pose lue dans le contrat (21/11/2026) ─────────────────────────────────────
#
# Banc « Asterix qui brandit son glaive » (application/output/3d/banc/20261121_suite/personnage_connu_pose_t0/),
# animation désactivée. Trois causes mesurées dans `journal/identite_verdicts.json` :
#   1. REDESCRIPTION TEXTUELLE QUI OUBLIE ET CONTREDIT. La consigne FLUX recopiait l'analyse VLM des ancres :
#      « cheeks/marks: none », « nose flush on face », « relaxed natural smile » (champ que la question
#      d'analyse impose), et la clause « small nose flush with the face » du profil `visage_plat`. La
#      moustache, visible sur les deux ancres, n'est nommée nulle part (« yellow hair tufts on sides of
#      head ») ; le grand nez est contredit en toutes lettres. Le texte l'emportait sur les pixels.
#   2. POSE IMPOSÉE. `_construire_prompt_face_canonique` écrit toujours une A-pose ; ni l'action ni le mode
#      d'animation n'arrivaient jusqu'ici : glaive et bras levé ne pouvaient pas être dessinés.
#   3. VÉRIFICATION IGNORÉE. La porte de la face a répondu `meme_personnage: false`, `ok: false` (4/5) ;
#      la fonction rendait quand même `face_3d_png` (meilleur des essais), l'appelant ne lisait que
#      l'existence du fichier et écrivait « accepte ». Le juge d'identité contre les ancres n'était pas appelé.
# Loi : quand l'identité vient d'un dossier d'ancres, l'identité passe par les PIXELS (conditionnement
# ReferenceLatent) ; le texte ne dit que le médium, la vue, la pose du contrat et le cadrage. La référence
# dessinée est VÉRIFIÉE contre les ancres par le juge existant (`juge_identite.juger_reference`, injecté) et
# par un contrôle de pose ; un écart refait le dessin avec une correction ciblée, et après le dernier essai
# il est DIT (aucune `face_3d_png` rendue) : il ne passe jamais pour un succès.

# Repli du contrat de pose quand l'appelant n'en donne aucun : l'A-pose historique de cette synthèse.
POSE_REPOS_PAR_DEFAUT = {"schema": "aurora.pose-reference.v1", "mode": "repos", "action": "", "action_en": "",
                         "raison": "aucun contrat de pose fourni : pose de repos historique"}

# Résolution de conditionnement des ancres : 0,75 Mpx = valeur historique de cette synthèse ; 1,0 Mpx = celle
# du rendu d'identité solo du pipeline (`_reference_par_identite`, `reference_megapixels=1.0`). Une identité
# refusée reçoit plus de pixels d'ancre au rendu suivant (un visage cadré en pied tient en peu de pixels).
MEGAPIXELS_ANCRES = 0.75
MEGAPIXELS_ANCRES_RENFORCEES = 1.0

# Correction d'un rendu brut dont le sujet touche le bord du cadre (`detourer_et_centrer_rgba` →
# `bords_touches`). Formule fixe, même sens que la correction de la question « corps entier ».
CORRECTION_CADRE = ("zoom out: the whole character and every held object entirely inside the frame, with a wide "
                    "white margin on every side")
# Même correction pour un cadrage `buste` du contrat (`reference_identite.CADRAGES`) : le bas du cadre coupe le
# corps par définition, la tête, les épaules et tout objet tenu restent dans le cadre.
CORRECTION_CADRE_BUSTE = ("zoom out: the head, the shoulders and every held object entirely inside the frame, "
                          "with a wide white margin above and on both sides")

# Corrections par axe refusé du juge d'identité (`juge_identite.AXES`). Elles renvoient aux images de
# référence et ne recopient aucun attribut lu par la vision ; aucune ne nomme une chose portée (§ 1.38).
CORRECTIONS_PAR_AXE = {
    "identite": "the head and face must be exactly those of the reference images, every facial feature kept",
    "plan_du_corps": "exactly the body plan of the reference images, same limbs and same support",
    "vetement": "nothing that the reference images do not show, and everything they show kept",
    "nature": "exactly the kind of subject shown in the reference images",
    "style": "the requested rendering medium",
    "nombre": "exactly one single complete character, nothing else in the image",
    "attribution": "exactly one single complete character, nothing else in the image",
}


def _booleen3(val: Any) -> bool | None:
    """Vrai, faux, ou None quand la réponse est absente ou illisible (un juge muet n'accorde rien)."""
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        norm = val.strip().casefold()
        if norm in {"true", "oui", "yes", "vrai"}:
            return True
        if norm in {"false", "non", "no", "faux"}:
            return False
    return None


def _contrat_pose(pose: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(pose, dict) or pose.get("mode") not in {"repos", "neutre", "action"}:
        return dict(POSE_REPOS_PAR_DEFAUT)
    if pose.get("mode") == "action" and not (str(pose.get("action_en") or "").strip()
                                             or str(pose.get("action") or "").strip()):
        return {**pose, "mode": "neutre"}
    return dict(pose)


def _texte_action(pose: dict[str, Any]) -> str:
    """L'action telle qu'écrite pour FLUX : la phrase anglaise du contrat, sinon les mots de la demande."""
    en = str(pose.get("action_en") or "").strip()
    fr = str(pose.get("action") or "").strip()
    if en and fr:
        return f"{en} (« {fr} »)"
    return en or f"« {fr} »"


# Pose de repos valable pour TOUT plan du corps (contre-preuve du 21/11/2026 : la formule de bipède « both arms
# angled … feet flat on the ground » demandait des bras et des pieds à une créature sans membres, contre la
# clause « same body plan » de la même consigne). Définition : version générique des repères de repos du
# pipeline (`aurora_3d_pipeline.REST_POSE_CUES`, lus le 21/11/2026), sans le cadrage ni la vue qu'écrit déjà
# la consigne. Quand l'appelant passe ses repères (`pose["reperes_repos"]`), ce sont eux qui font foi pour la
# POSE ; leurs clauses de cadrage, de vue ou de fond sont retirées (`_reperes_de_pose`, 22/11/2026).
POSE_REPOS_GENERIQUE_EN = (
    "still symmetrical rest pose with exactly the body plan of the reference images, every limb, fin, wing or "
    "tail it has held slightly away from the body, nothing touching or crossing, no action")
# Même contrat, posé en question au modèle de vision (contrôle de pose de repos ou neutre).
QUESTION_REPOS_EN = (
    "is the character still in a symmetrical rest pose, every limb, fin, wing or tail it has held slightly away "
    "from the body, nothing touching or crossing, performing no action?")
# Pose de repos d'un cadrage `buste` (cinquième contre-preuve du 22/11/2026) : un buste montre la tête et les
# épaules, jamais des membres écartés du corps ; exiger ce qu'aucun buste ne montre fait refuser chaque essai.
# Définition : la part de `POSE_REPOS_GENERIQUE_EN` qu'un cadre tête-épaules peut montrer.
POSE_REPOS_BUSTE_EN = (
    "still symmetrical rest pose with exactly the body plan of the reference images, head straight and level, "
    "shoulders level and relaxed, nothing raised in front of the head or chest, no action")
QUESTION_REPOS_BUSTE_EN = (
    "is the character still in a symmetrical rest pose, head straight and level, shoulders level, nothing raised "
    "in front of the head or chest, performing no action?")

# Vocabulaire du CADRAGE, de la VUE et du FOND (définition, 22/11/2026). La consigne écrit elle-même le cadrage
# (corps entier ou buste), la vue (trois-quarts) et le fond : une clause des repères de repos de l'appelant qui
# en parle (`aurora_3d_pipeline.REST_POSE_CUES` : « full body entirely visible from head to feet, front view,
# isolated on clean neutral background ») contredirait la consigne qui la reçoit (cinquième contre-preuve du
# 22/11/2026 : « head to feet » dans une consigne de buste, « front view » à côté de la vue trois-quarts).
# Ces marques désignent un cadre ou une caméra, jamais un sujet.
MARQUES_CADRAGE_VUE_FOND = ("full body", "head to feet", "entirely visible", "front view", "side view",
                            "rear view", "back view", "profile view", "three-quarter", "background", "isolated",
                            "framed", "framing", "close-up", "portrait", "camera")


def _reperes_de_pose(reperes: Any) -> str:
    """Les repères de repos de l'appelant réduits à la POSE : chaque clause (virgule hors parenthèses) qui parle
    du cadrage, de la vue ou du fond (`MARQUES_CADRAGE_VUE_FOND`) est retirée ; le reste est gardé mot pour mot."""
    texte = str(reperes or "").strip().rstrip(".")
    clauses, profondeur, courant = [], 0, ""
    for car in texte:
        profondeur += (car == "(") - (car == ")")
        if car == "," and profondeur <= 0:
            clauses.append(courant)
            courant = ""
        else:
            courant += car
    clauses.append(courant)
    gardees = [c.strip() for c in clauses
               if c.strip() and not any(m in c.lower() for m in MARQUES_CADRAGE_VUE_FOND)]
    return ", ".join(gardees)


def _phrase_repos(pose: dict[str, Any]) -> str:
    """Pose de repos écrite pour FLUX et rendue comme correction : buste → ce qu'un buste montre ; sinon les
    repères de l'appelant réduits à la pose (`_reperes_de_pose`), sinon la pose générique."""
    if pose.get("cadrage") == "buste":
        return POSE_REPOS_BUSTE_EN
    return _reperes_de_pose(pose.get("reperes_repos")) or POSE_REPOS_GENERIQUE_EN


def _phrase_pose(pose: dict[str, Any]) -> str:
    if pose["mode"] == "action":
        objets = str(pose.get("objets_de_l_action") or "").strip() or (
            "every object this action involves held as the action requires and fully visible inside the frame")
        corps = "upper-body" if pose.get("cadrage") == "buste" else "whole-body"
        # Les membres sont ceux du sujet (cinquième contre-preuve du 22/11/2026 : « limbs clearly readable »
        # exigeait des membres à un sujet sans bras ni jambes, contre « same body plan »).
        return (f"dynamic {corps} pose performing its requested action: {_texte_action(pose)}, {objets}, "
                "with exactly the body plan of the reference images and each limb or appendage it has clearly "
                "readable and separated from the body")
    return _phrase_repos(pose)


def _construire_prompt_identite_par_image(
    anatomie: dict[str, Any],
    n_refs: int,
    pose: dict[str, Any] | None = None,
    corrections: list[str] | None = None,
    style: dict[str, Any] | None = None,
    noms: list[str] | tuple[str, ...] = (),
    modification: dict[str, Any] | str | None = None,
) -> tuple[str, str]:
    """Consigne FLUX.2 où l'identité est portée par les ancres seules (aucune redescription textuelle).

    Seul un drapeau de l'analyse est lu : `est_cartoon_2d_plat` (médium de départ des ancres) — jamais un trait
    d'identité. La pose vient du contrat (`reference_identite.pose_de_reference`). Le MÉDIUM vient du style
    demandé (`style` = `contrat["style"]`, lu par `reference_identite.rendu_demande`) : le style demandé fixe le
    médium, jamais l'ancre. Sans style demandé, le médium visé est le volume 3D du médium des ancres.
    `noms` (tous les sujets du contrat) sont retirés de l'action (`reference_identite.pose_sans_noms`).
    `modification` (`reference_identite.modification_demandee`, ou son texte) : la modification d'apparence
    DEMANDÉE, que le juge exige sur le candidat ; elle est écrite et exemptée du filet des choses portées.
    Les ancres fixent l'IDENTITÉ, jamais la pose ni l'angle : la consigne ne dit pas « seul le médium change »
    quand la pose du contrat diffère de celle des ancres (troisième contre-preuve du 21/11/2026).
    """
    import reference_identite
    pose_c = _contrat_pose(reference_identite.pose_sans_noms(_contrat_pose(pose), noms))
    if isinstance(modification, dict):
        mod_txt = str(modification.get("texte") or "").strip(" ,.")
        remplace_tenue = modification.get("remplace_tenue") is True
    else:
        mod_txt, remplace_tenue = str(modification or "").strip(" ,."), False
    images = "reference image 1 and reference image 2" if n_refs >= 2 else "reference image 1"
    est_cartoon = bool((anatomie or {}).get("est_cartoon_2d_plat", False))
    lu_style = reference_identite.rendu_demande(style, noms=noms)
    if lu_style["phrase"]:
        medium = (f"{lu_style['phrase']}, of the exact character shown in {images}, with readable solid 3D volumes "
                  "and depth under soft even studio lighting")
    elif est_cartoon:
        medium = (f"high-end stylised 3D animated-feature CGI model of the exact character shown in {images}, "
                  "smooth sculpted solid volumes with soft even studio shading")
    else:
        medium = (f"high-end 3D CGI character model of the exact character shown in {images}, smooth sculpted "
                  "solid volumes with soft even studio lighting")
    if mod_txt and remplace_tenue:
        identite = (f"keeping exactly the identity shown in {images}: same head and face with every facial feature, "
                    "same hands, exposed skin, body build, proportions and every unmodified feature, applying the "
                    f"requested appearance modification fitted to its own body plan: {mod_txt}")
    elif mod_txt:
        identite = (f"with exactly the identity shown in {images}: same head and face with every facial feature, "
                    "same body plan, proportions, colours and markings, and everything the character has on its "
                    f"body, additionally applying the requested appearance modification: {mod_txt}")
    else:
        identite = (f"with exactly the identity shown in {images}: same head and face with every facial feature, "
                    "same body plan, proportions, colours and markings, and everything the character has on its "
                    "body, nothing removed and nothing added")
    parts = [
        medium,
        identite,
        (f"{images} give the identity only, never the pose nor the camera angle: the pose is the one written "
         "below"),
        ("gentle ~22-degree front three-quarter view with a slight ~8-degree downward camera elevation, both eyes "
         "clearly visible"),
        _phrase_pose(pose_c),
        (("single centered character framed as a bust portrait, from the top of its head down to its chest, the "
          "whole head and shoulders entirely inside the frame"
          + (" including every held object" if pose_c["mode"] == "action" else "")
          + ", generous pure solid white studio background (#FFFFFF) margin above and on both sides")
         if pose_c.get("cadrage") == "buste" else
         ("single centered whole character entirely inside the frame, from its highest point to its lowest point"
          + (" including every held object" if pose_c["mode"] == "action" else "")
          + ", generous pure solid white studio background (#FFFFFF) margin around the whole figure")),
    ]
    corps = ", ".join(p.strip(" ,.") for p in parts if p and p.strip(" ,."))
    # La modification demandée est un choix de l'utilisateur : elle s'écrit, même si elle nomme une tenue (même
    # exemption que `prompt_reference_identite`) ; le reste de la consigne n'en nomme jamais (§ 1.38).
    if reference_identite.nomme_une_chose_portee(corps.replace(mod_txt, " ") if mod_txt else corps):
        # Filet : les gabarits ci-dessus n'en contiennent aucun ; une action ou un style qui en nommerait une a
        # déjà été écarté (`pose_de_reference`, `rendu_demande`). Le texte ne dessine jamais un vêtement (§ 1.38).
        raise ValueError("la consigne d'identité par l'image nomme une chose portée : " + corps[:160])
    propres = [c.strip(" .") for c in (corrections or []) if c and c.strip(" .")]
    positif = corps + (", CRITICAL CORRECTIONS: " + "; ".join(dict.fromkeys(propres)) if propres else "")

    import flux_reference_synth
    neg_parts = [
        _negatif_par_defaut(pose_c.get("cadrage")),
        "redesigned character, simplified face, missing facial features, altered proportions, extra limbs, "
        "duplicate character, extreme 90 degree side profile view, rear back view, pedestal, display stand, "
        "round base, floor shadow, " + ("cropped head" if pose_c.get("cadrage") == "buste" else "cropped body"),
    ]
    if lu_style["cible"] in reference_identite.MARQUES_DU_MEDIUM:
        # Médium demandé : on nie les marques du médium d'origine des ancres, jamais celles du médium visé
        # (même loi que `prompt_reference_identite`) ; « cel_2d » demandé sur des dessins ne nie rien.
        marques = reference_identite.marques_a_nier(lu_style["cible"], ["cel_2d"] if est_cartoon else [])
        if marques:
            neg_parts.append(", ".join(marques))
    elif est_cartoon:
        neg_parts.append("flat 2D drawing, 2D cartoon cel shading, black ink outlines")
    if pose_c["mode"] == "action":
        neg_parts.append("idle neutral standing pose, limbs hanging at the sides, A-pose, T-pose")
    else:
        neg_parts.append("limbs raised overhead, limbs pressed tightly against the body, limbs touching or crossing, "
                         "action pose")
    return positif, ", ".join(neg_parts)


# Négations du négatif par défaut de FLUX qui nient un cadrage PARTIEL (définition, cinquième contre-preuve du
# 22/11/2026) : un buste est une vue partielle serrée coupée sous la poitrine, sans jambes visibles ; « partial
# view, close-up, truncated body, cut off » niaient le cadrage que le positif demande. La tête coupée reste niée
# (« cropped head », ajouté par la consigne). `flux_reference_synth` n'est pas modifié (autres chemins).
NEGATIONS_DU_CADRAGE_PARTIEL = frozenset({"cropped", "cut off", "out of frame", "partial view", "close-up",
                                          "truncated body", "missing limbs"})


def _negatif_par_defaut(cadrage: Any) -> str:
    import flux_reference_synth
    if cadrage != "buste":
        return flux_reference_synth.NEGATIF_PAR_DEFAUT
    termes = [t.strip() for t in flux_reference_synth.NEGATIF_PAR_DEFAUT.split(",")]
    return ", ".join(t for t in termes if t and t.lower() not in NEGATIONS_DU_CADRAGE_PARTIEL)


def verifier_pose_demandee(
    candidate_png: str | Path,
    pose: dict[str, Any] | None,
    *,
    work_dir: Path | str | None = None,
    unload_vlm: bool = True,
) -> dict[str, Any]:
    """Contrôle de la pose du contrat sur la référence dessinée (vue lisible, corps entier, pose demandée).

    Cadrage `buste` du contrat (`pose["cadrage"]`, `reference_identite.pose_de_reference`) : la question « corps
    entier » devient « tête et épaules entières » (quatrième contre-preuve du 21/11/2026 : un buste demandé était
    refusé parce que le corps n'était pas entier).

    Statut « accepte » si chaque question posée reçoit la réponse favorable, « refuse » si l'une est
    défavorable, « indisponible » si le modèle de vision est muet ou illisible : jamais une acceptation par
    défaut. Les corrections rendues sont des formules fixes (anglais, pour FLUX), pas le texte libre du VLM.
    """
    pose_c = _contrat_pose(pose)
    cand = Path(candidate_png)
    if not cand.is_file():
        return {"statut": "indisponible", "raisons": [f"image à contrôler introuvable : {cand}"], "corrections_en": [],
                "pose": pose_c["mode"]}
    cache = Path(work_dir) if work_dir is not None else cand.parent / "_vlm_blanc"
    blanc = _aplatir_sur_blanc(cand, cache, tag="pose")
    questions: list[tuple[str, str, str, str]] = [
        ("vue_lisible",
         "is the character seen from the front or a gentle front three-quarter angle with BOTH eyes visible "
         "(false for a side profile hiding one eye or a rear view)?",
         "vue non lisible (profil ou dos)", "gentle front three-quarter view showing both eyes clearly"),
        (("buste_entier",
          "is the character framed as a bust, its whole head and shoulders inside the image with nothing of the "
          "head cut by the image border?",
          "tête ou épaules coupées par le cadre", CORRECTION_CADRE_BUSTE)
         if pose_c.get("cadrage") == "buste" else
         ("corps_entier",
          "is the whole character visible, every extremity it has (head, limbs, fins, wings, tail) inside the "
          "image, with nothing cut by the image border?",
          "corps coupé par le cadre", "zoom out: the whole character with a white margin all around")),
    ]
    if pose_c["mode"] == "action":
        action = _texte_action(pose_c)
        questions += [
            ("action_executee",
             f"is the character clearly performing this action: {action}?",
             f"action demandée non exécutée ({action})", f"the character must clearly perform: {action}"),
            ("objets_de_l_action_visibles",
             "is every object this action involves visible, complete and held as the action requires "
             "(answer true if the action involves no object)?",
             "objet de l'action absent, coupé ou non tenu",
             "every object this action involves fully visible and held as the action requires"),
        ]
    else:
        questions.append(
            ("pose_de_repos", QUESTION_REPOS_BUSTE_EN if pose_c.get("cadrage") == "buste" else QUESTION_REPOS_EN,
             "pose de repos non respectée", _phrase_repos(pose_c)))
    q = ("Inspect ONLY this single character image. Answer STRICTLY in JSON with factual booleans.\n"
         + "\n".join(f"- {cle}: {texte}" for cle, texte, _, _ in questions))
    schema = "{" + ", ".join(f'"{cle}": true|false' for cle, _, _, _ in questions) + "}"
    import vlm_judge
    try:
        try:
            brut = vlm_judge.ask_vlm([blanc], q, schema_hint=schema, timeout=90)
        except Exception as exc:  # noqa: BLE001 — un juge qui plante est un juge muet, pas un accord
            brut = {"_erreur": f"{type(exc).__name__}: {exc}"}
    finally:
        if unload_vlm:
            decharger_ollama_vram()
    lu = brut if isinstance(brut, dict) else {}
    reponses = {cle: _booleen3(lu.get(cle)) for cle, _, _, _ in questions}
    raisons = [r for cle, _, r, _ in questions if reponses[cle] is False]
    corrections = [c for cle, _, _, c in questions if reponses[cle] is False]
    muets = [cle for cle, _, _, _ in questions if reponses[cle] is None]
    if raisons:
        statut = "refuse"
    elif muets:
        statut = "indisponible"
        raisons = [f"juge de pose muet ou illisible sur : {', '.join(muets)}"]
    else:
        statut = "accepte"
    return {"statut": statut, "pose": pose_c["mode"], "reponses": reponses, "raisons": raisons,
            "corrections_en": corrections, "brut": json.dumps(brut, ensure_ascii=False, default=str)[:600]}


# Nombre de questions du contrôle de pose en mode action (`verifier_pose_demandee` : vue lisible, corps entier,
# action exécutée, objets de l'action) ; le mode repos/neutre en pose trois. Définition, pas une mesure.
NOMBRE_QUESTIONS_POSE_MAX = 4
# Nombre maximal de corrections écrites dans une consigne. Origine : DÉFINITION (posée le 21/11/2026 dans ce
# chantier, aucune mesure) = nombre de formules de correction distinctes qu'une synthèse peut produire, une par
# formule d'axe du juge d'identité (`CORRECTIONS_PAR_AXE`, « nombre » et « attribution » partagent la leur) et
# une par question de pose. Les corrections sont des formules FIXES dédupliquées : la liste cumulée n'excède
# donc jamais ce nombre, le plafond n'est qu'un garde-fou contre une formule libre qui s'y glisserait. La
# première version (6, sans origine) coupait la correction de l'objet de l'action dès qu'un seul refus portait
# 3 axes d'identité et 4 questions de pose (contre-preuve du 21/11/2026).
# + 1 : la correction de cadrage (`CORRECTION_CADRE`), mesure déterministe du rendu brut (troisième contre-preuve).
PLAFOND_CORRECTIONS = len(set(CORRECTIONS_PAR_AXE.values())) + NOMBRE_QUESTIONS_POSE_MAX + 1


def _corrections_depuis_verdicts(verdict_identite: dict[str, Any], verdict_pose: dict[str, Any],
                                 phrase_style: str = "", modification: str = "",
                                 pose: dict[str, Any] | None = None) -> list[str]:
    """Corrections du dernier rendu : une formule par axe refusé du juge d'identité, puis celles de la pose.

    L'axe « style » nomme le médium DEMANDÉ (`phrase_style`, lu par `reference_identite.rendu_demande`) : une
    correction « the requested rendering medium » ne disait pas lequel (contre-preuve du 21/11/2026).
    L'axe « vetement » d'un sujet à modification DEMANDÉE (`modification`) : le juge le refuse aussi quand la
    modification MANQUE (`juge_identite._question`) ; « nothing that the reference images do not show »
    interdirait précisément ce que la demande veut (troisième contre-preuve du 21/11/2026). La correction exige
    alors ce que montrent les ancres ET la modification.
    Même loi pour la pose d'ACTION (`pose`, quatrième contre-preuve du 21/11/2026) : l'objet que l'action met en
    jeu (le glaive brandi) n'est sur aucune ancre ; « nothing that the reference images do not show » ordonnait
    de le retirer alors que la même consigne l'exige tenu. La correction garde alors l'objet de l'action."""
    pose_c = _contrat_pose(pose) if pose is not None else None
    action = _texte_action(pose_c) if pose_c is not None and pose_c["mode"] == "action" else ""
    corrections: list[str] = []
    for axe in verdict_identite.get("axes_refuses") or []:
        texte = CORRECTIONS_PAR_AXE.get(str(axe))
        if str(axe) == "style" and phrase_style:
            texte = f"the rendering medium must be exactly: {phrase_style}"
        if str(axe) == "vetement" and (modification or action):
            ajouts = []
            if modification:
                ajouts.append(f"the requested appearance modification clearly applied: {modification}")
            if action:
                ajouts.append(f"every object the requested action involves held as it requires: {action}")
            texte = ("everything the reference images show kept, nothing else added except " + "; and ".join(ajouts)
                     if action else
                     "everything the reference images show kept, plus " + ajouts[0])
        if texte and texte not in corrections:
            corrections.append(texte)
    for texte in verdict_pose.get("corrections_en") or []:
        if texte and texte not in corrections:
            corrections.append(texte)
    return corrections


def _cumuler_corrections(precedentes: list[str], nouvelles: list[str],
                         plafond: int = PLAFOND_CORRECTIONS) -> list[str]:
    """Corrections du rendu suivant : celles du dernier refus D'ABORD, puis celles déjà écrites, gardées.

    Une correction qui a réparé un axe reste écrite (contre-preuve du 21/11/2026 : l'identité réparée à
    l'essai 1 perdait sa correction à l'essai 2, refusé pour la pose seule, et pouvait se redégrader ; les
    mégapixels renforcés, eux, restaient). Au-delà du plafond, ce sont les plus anciennes qui sortent : celles
    dont le juge vient de se plaindre ne sont JAMAIS retirées, même si elles dépassent à elles seules le plafond
    (le plafond ne borne que les corrections héritées)."""
    dernieres = list(dict.fromkeys(c for c in nouvelles if c))
    place = max(0, int(plafond) - len(dernieres))
    heritees = [c for c in dict.fromkeys(c for c in precedentes if c) if c not in dernieres][:place]
    return dernieres + heritees


def _synthetiser_face_par_identite_image(
    refs: list[str],
    anatomie: dict[str, Any],
    out_dir: Path,
    stem: str,
    *,
    pose: dict[str, Any] | None,
    verifier_identite: Any,
    essais: int,
    free_after: bool,
    style: dict[str, Any] | None = None,
    noms: list[str] | tuple[str, ...] = (),
    modification: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Dessin → vérification contre les ancres (juge d'identité + pose) → nouvel essai ciblé, `essais` fois.

    Avant les juges, une mesure déterministe sur le rendu BRUT : un sujet qui touche le bord du cadre est coupé
    (`contact_bord_cadre`) ; le détourage recadre puis ajoute une marge, si bien que ni le vote « corps entier »
    ni le juge ne voient plus la coupe (troisième contre-preuve du 21/11/2026). L'essai est refusé et refait
    avec une correction de cadrage, sans dépenser les votes de vision."""
    import reference_identite
    # Le contrat de pose est purgé des noms de TOUS les sujets une fois pour toutes : la consigne ET la question
    # de pose posée au modèle de vision lisent la même action.
    pose_c = _contrat_pose(reference_identite.pose_sans_noms(_contrat_pose(pose), noms))
    if pose_c.get("cadrage") not in reference_identite.CADRAGES:
        # Le cadrage du contrat (`buste` | `entier`) que porte le juge, quand la pose ne le porte pas.
        sous = getattr(verifier_identite, "sous_contrat", None)
        sujets = sous.get("sujets") if isinstance(sous, dict) else None
        cadrage = sujets[0].get("cadrage") if sujets and isinstance(sujets[0], dict) else None
        if cadrage in reference_identite.CADRAGES:
            pose_c = {**pose_c, "cadrage": cadrage}
    if callable(getattr(verifier_identite, "pour_pose", None)):
        # Le juge juge la pose DESSINÉE (quatrième contre-preuve du 21/11/2026) : en pose d'action il exige
        # l'objet de l'action et ne le compte pas comme accessoire parasite ; en repos, il ne l'exige pas.
        verifier_identite = verifier_identite.pour_pose(pose_c)
    face_3d_path = out_dir / f"{stem}_face_3d.png"
    lu_mod = modification if isinstance(modification, dict) else {"texte": "", "remplace_tenue": False}
    mod_txt = str(lu_mod.get("texte") or "").strip(" ,.")
    lu_style = reference_identite.rendu_demande(style, noms=noms)
    avertissements = [str(pose_c["action_ecartee"])] if pose_c.get("action_ecartee") else []
    base = {"mode": "identite_par_image", "pose": pose_c, "face_3d_png": None, "style_demande": lu_style,
            "modification_demandee": mod_txt or None, "avertissements": avertissements}
    if not callable(verifier_identite):
        return {**base, "ok": False, "statut": "indisponible", "essais": [],
                "motif": ("identité non vérifiable : aucun juge d'identité fourni (verifier_identite) — la "
                          "référence dessinée ne peut pas être comparée aux ancres")}
    if not assurer_comfyui():
        return {**base, "ok": False, "statut": "indisponible", "essais": [],
                "motif": "moteur d'images indisponible (ComfyUI) : aucune référence dessinée"}
    buste = pose_c.get("cadrage") == "buste"
    correction_cadre = CORRECTION_CADRE_BUSTE if buste else CORRECTION_CADRE
    flux_try_dir = out_dir / "_essais_face3d"
    flux_try_dir.mkdir(parents=True, exist_ok=True)
    journal: list[dict[str, Any]] = []
    corrections: list[str] = []
    megapixels = MEGAPIXELS_ANCRES
    dernier_refus: dict[str, Any] | None = None
    for essai in range(max(1, int(essais))):
        seed = 137 + 7919 * essai
        try:
            positif, negatif = _construire_prompt_identite_par_image(anatomie, len(refs), pose_c, corrections,
                                                                     style=style, noms=noms, modification=lu_mod)
        except ValueError as exc:
            # Consigne non écrivable (elle nommerait une chose portée, § 1.38) : rien n'a été dessiné ni jugé.
            # L'échec est dit avec un statut et un motif structurés, comme les autres (contre-preuve du 21/11).
            decharger_ollama_vram()
            if free_after:
                liberer_comfyui_vram()
            return {**base, "ok": False, "statut": "indisponible", "essais": journal,
                    "motif": f"consigne d'identité par l'image non écrivable : {exc}"[:600]}
        run_try = f"{stem}_face3d_try{essai}"
        decharger_ollama_vram()
        res = _executer_flux_synth(
            positif, run_try, output_dir=flux_try_dir, width=896, height=1024, steps=16, seed=seed,
            reference_images=list(refs), reference_megapixels=megapixels, negative_prompt=negatif, keep_warm=True,
        )
        trace: dict[str, Any] = {"essai": essai, "seed": seed, "positif": positif, "negatif": negatif,
                                 "reference_images": list(refs), "reference_megapixels": megapixels,
                                 "corrections": list(corrections)}
        if not res.get("ok"):
            journal.append({**trace, "rendu": False, "erreur": res.get("error")})
            continue
        brut = str(res.get("reference_path") or (flux_try_dir / f"{run_try}_reference.png"))
        detoure = flux_try_dir / f"{run_try}_rgba.png"
        try:
            decoupe = detourer_et_centrer_rgba(brut, detoure, canvas_size=1024, marge_ratio=0.08)
        except Exception as exc:  # noqa: BLE001 — un détourage vide est un rendu inutilisable, dit comme tel
            journal.append({**trace, "rendu": True, "image": brut, "erreur": f"détourage impossible : {exc}"})
            continue
        bords = list(decoupe.get("bords_touches") or [])
        if buste:
            # Un buste est coupé en bas PAR DÉFINITION : seul un autre bord touché est une coupe.
            bords = [b for b in bords if b != "bas"]
        if bords:
            v_cadre = {"statut": "refuse", "pose": pose_c["mode"], "mesure": "contact_bord_cadre",
                       "bords_touches": bords, "bbox_source": decoupe.get("bbox_source"),
                       "taille_source": decoupe.get("taille_source"),
                       "raisons": [f"sujet coupé par le cadre du rendu brut (bord(s) : {', '.join(bords)})"],
                       "corrections_en": [correction_cadre]}
            journal.append({**trace, "rendu": True, "image": brut, "image_jugee": str(detoure),
                            "identite": {"verdict": "non_juge", "axes_refuses": [],
                                         "raison": "rendu coupé par le cadre : juges non appelés"},
                            "pose_verdict": v_cadre})
            dernier_refus = {"image_jugee": str(detoure),
                             "identite": {"verdict": "non_juge", "axes_refuses": [], "raison": None},
                             "pose": v_cadre}
            corrections = _cumuler_corrections(corrections, [correction_cadre])
            continue
        try:
            v_id = verifier_identite(str(detoure))
        except Exception as exc:  # noqa: BLE001 — juge planté = identité non mesurée
            v_id = {"verdict": "indisponible", "raison": f"juge d'identité en échec ({type(exc).__name__}: {exc})"}
        if not isinstance(v_id, dict):
            v_id = {"verdict": "indisponible", "raison": f"verdict d'identité illisible : {v_id!r}"[:200]}
        v_pose = verifier_pose_demandee(detoure, pose_c, work_dir=out_dir / "_vlm_blanc")
        resume_id = {"verdict": v_id.get("verdict"), "axes_refuses": list(v_id.get("axes_refuses") or []),
                     "raison": v_id.get("raison"),
                     "raisons": [r for s in v_id.get("sujets") or [] if isinstance(s, dict)
                                 for r in s.get("raisons") or []]}
        journal.append({**trace, "rendu": True, "image": brut, "image_jugee": str(detoure),
                        "identite": resume_id, "pose_verdict": v_pose})
        if v_id.get("verdict") == "accepte" and v_pose.get("statut") == "accepte":
            shutil.copyfile(str(detoure), str(face_3d_path))
            decharger_ollama_vram()
            if free_after:
                liberer_comfyui_vram()
            verdict = {"ok": True, "mode": "identite_par_image", "identite": resume_id, "pose": v_pose}
            statut = "accepte"
            if pose_c.get("action_ecartee"):
                # Une action DEMANDÉE qui n'a pas pu être écrite (chaque clause nommait une chose portée, § 1.38)
                # n'est pas dans le dessin : l'identité est acceptée, la demande ne l'est qu'en partie. L'écart
                # est porté par le statut et par le verdict que le pipeline écrit, pas par une liste annexe
                # (contre-preuve du 21/11/2026 : « lance son chapeau en l'air » sortait « accepte »).
                statut = "accepte_sans_action"
                verdict["action_ecartee"] = str(pose_c["action_ecartee"])
            return {**base, "ok": True, "statut": statut, "face_3d_png": str(face_3d_path),
                    "raw_candidate_png": brut, "y_range": decoupe["y_range"], "bbox": decoupe["bbox"],
                    "seed_retenu": seed, "essais": journal, "verdict": verdict,
                    **({"motif": verdict["action_ecartee"]} if "action_ecartee" in verdict else {})}
        dernier_refus = {"image_jugee": str(detoure), "identite": resume_id, "pose": v_pose}
        corrections = _cumuler_corrections(corrections, _corrections_depuis_verdicts(
            v_id, v_pose, lu_style["phrase"], mod_txt, pose=pose_c))
        if set(resume_id["axes_refuses"]) & {"identite", "plan_du_corps"}:
            megapixels = MEGAPIXELS_ANCRES_RENFORCEES
    decharger_ollama_vram()
    if free_after:
        liberer_comfyui_vram()
    if dernier_refus is None:
        return {**base, "ok": False, "statut": "indisponible", "essais": journal,
                "motif": "aucun rendu exploitable : chaque essai a échoué avant la vérification"}
    refuse = (dernier_refus["identite"].get("verdict") == "refuse"
              or dernier_refus["pose"].get("statut") == "refuse")
    raisons = ([str(dernier_refus["identite"].get("raison") or "")] if dernier_refus["identite"].get("verdict")
               not in {"accepte", "non_juge"} else []) + list(dernier_refus["pose"].get("raisons") or [])
    # Le compte vient du JOURNAL (cinquième contre-preuve du 22/11/2026) : un essai sans rendu exploitable
    # (FLUX en échec, détourage vide) n'a rien jugé et n'est pas un écart d'identité mesuré.
    juges = sum(1 for e in journal if e.get("pose_verdict") is not None)
    sans_rendu = len(journal) - juges
    return {**base, "ok": False, "statut": "refuse" if refuse else "indisponible",
            "candidat_refuse_png": dernier_refus["image_jugee"], "essais": journal,
            "essais_juges": juges, "essais_sans_rendu": sans_rendu,
            "motif": (f"référence dessinée {'refusée' if refuse else 'non vérifiée'} contre les ancres après "
                      f"{juges} essai(s) jugé(s)"
                      + (f" ({sans_rendu} autre(s) sans rendu exploitable)" if sans_rendu else "")
                      + " : " + " ; ".join(r for r in raisons if r))[:600]}


def synthetiser_face_3d_canonique(
    ancres: list[str],
    anatomie: dict[str, Any],
    output_dir: Path | str,
    stem: str,
    *,
    max_essais: int = 2,
    free_after: bool = True,
    mode_intention: str = "auto",
    semantique: dict[str, Any] | None = None,
    identite_par_image: bool = False,
    pose: dict[str, Any] | None = None,
    verifier_identite: Any = None,
    essais_identite: int | None = None,
    style: dict[str, Any] | None = None,
    modification: dict[str, Any] | str | None = None,
) -> dict[str, Any]:
    """Étape 2 — Référence 3D fidèle : contournement FLUX sur photo fidèle, ombrage Lumo 2D verrouillé, ou FLUX avec porte d'identité.

    `identite_par_image=True` (ancres issues d'un dossier d'identité) : la consigne ne redécrit pas l'identité,
    la pose suit `pose` (`reference_identite.pose_de_reference`), chaque rendu est vérifié par
    `verifier_identite(image) -> verdict aurora.juge-identite.v1` et par `verifier_pose_demandee` ; sans
    acceptation, `ok` est faux, `face_3d_png` vaut None et `motif` dit pourquoi. `essais_identite` : nombre de
    rendus (défaut : AURORA_IDENTITE_ESSAIS, sinon 3 — le budget du rendu d'identité du pipeline). `style` :
    `contrat["style"]` (cible + texte) ; à défaut, celui que porte le juge (`verifier_identite.style`, posé par
    `reference_identite.verificateur_identite`) — le médium demandé est écrit, jamais celui des ancres.
    `modification` : la modification d'apparence demandée (`reference_identite.modification_demandee`) ; à défaut,
    celle que porte le juge (`verifier_identite.modification`, ou lue dans `verifier_identite.sous_contrat`).
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    refs = [str(Path(a)) for a in (ancres or []) if a and Path(a).is_file()][:2]
    if not refs:
        return {"ok": False, "error": "aucune ancre valide pour synthetiser_face_3d_canonique"}
    if not identite_par_image and (verifier_identite is not None or pose is not None):
        # Le mode historique ne sait ni vérifier contre les ancres ni suivre un contrat de pose : un appelant qui
        # les fournit sans `identite_par_image=True` croirait sa référence jugée et posée alors que rien ne l'est
        # (contre-preuve du 21/11/2026, point non testé). Erreur d'appel dite, jamais ignorée en silence.
        raise ValueError("synthetiser_face_3d_canonique : `verifier_identite` et `pose` exigent "
                         "identite_par_image=True (le mode historique ne vérifie ni l'identité ni la pose)")
    if identite_par_image:
        n_id = essais_identite if essais_identite is not None else int(os.environ.get("AURORA_IDENTITE_ESSAIS", "3"))
        # Un style n'est un style que s'il dit quelque chose (cible ou texte) : `contrat.get("style") or {}` rend
        # `{}`, qui écrasait le style que porte le juge (troisième contre-preuve du 21/11/2026).
        style_dit = isinstance(style, dict) and bool(str(style.get("cible") or "").strip()
                                                     or str(style.get("texte") or "").strip())
        style_eff = style if style_dit else getattr(verifier_identite, "style", None)
        noms_eff = list(getattr(verifier_identite, "noms", None) or ())
        if modification is None:
            modification = getattr(verifier_identite, "modification", None)
            if modification is None:
                sous = getattr(verifier_identite, "sous_contrat", None)
                sujets = sous.get("sujets") if isinstance(sous, dict) else None
                if sujets:
                    import reference_identite
                    modification = reference_identite.modification_demandee(sujets[0], noms_eff)
        elif isinstance(modification, str):
            modification = {"texte": modification, "remplace_tenue": False}
        return _synthetiser_face_par_identite_image(
            refs, anatomie, out_dir, stem, pose=pose, verifier_identite=verifier_identite,
            essais=max(1, int(n_id)), free_after=free_after, style=style_eff, noms=noms_eff,
            modification=modification if isinstance(modification, dict) else None,
        )

    sem = semantique or {}
    eff_mode = mode_intention if mode_intention != "auto" else str(sem.get("mode_intention") or "auto")
    medium_orig = str(
        sem.get("medium_origine")
        or ("dessin_2d_plat" if anatomie.get("est_cartoon_2d_plat") else "photo_reelle")
    )
    nat_sujet = str(sem.get("nature_sujet") or "auto")
    angle_vue = _normaliser_angle(anatomie.get("angle_vue_ancre"))
    pose_nc = bool(anatomie.get("pose_non_canonique_ou_triche_2d", False))
    face_3d_path = out_dir / f"{stem}_face_3d.png"

    # LOI DE FIDÉLITÉ STRICTE SUR PHOTO UNIQUE UTILISATEUR (`fidelite_stricte`)
    if eff_mode == "fidelite_stricte" and len(refs) == 1:
        if medium_orig in {"photo_reelle", "rendu_3d_animatique"}:
            cutout = detourer_et_centrer_rgba(
                refs[0],
                face_3d_path,
                canvas_size=1024,
                marge_ratio=0.08,
                use_intelligent_cutout=True,
                nature_sujet=nat_sujet,
                medium=medium_orig,
            )
            return {
                "ok": True,
                "face_3d_png": str(face_3d_path),
                "raw_candidate_png": refs[0],
                "y_range": cutout["y_range"],
                "bbox": cutout["bbox"],
                "verdict": {"ok": True, "mode": "fidelite_stricte_photo_directe"},
                "seed_retenu": None,
                "essais": [],
            }

    if not assurer_comfyui():
        if eff_mode == "fidelite_stricte" and medium_orig == "dessin_2d_plat":
            lumo_res = volumiser_reference_2d_fidele(refs[0], face_3d_path, canvas_size=1024, marge_ratio=0.08)
            return {
                "ok": True,
                "face_3d_png": str(face_3d_path),
                "raw_candidate_png": refs[0],
                "y_range": lumo_res["y_range"],
                "bbox": lumo_res["bbox"],
                "verdict": {"ok": True, "mode": "fallback_lumo_comfy_offline", "iou_pixel": lumo_res["iou_pixel"]},
                "seed_retenu": None,
                "essais": [],
            }
        return {"ok": False, "error": "ComfyUI (:8188) indisponible"}

    anat_synth = dict(anatomie)
    if sem.get("profil_facial_type") and not anat_synth.get("profil_facial_type"):
        anat_synth["profil_facial_type"] = sem["profil_facial_type"]
    if sem.get("attributs_verrouilles_en") and not anat_synth.get("attributs_verrouilles_en"):
        anat_synth["attributs_verrouilles_en"] = list(sem["attributs_verrouilles_en"])
    if eff_mode == "modification_ciblee" and sem.get("modifications_demandees"):
        anat_synth["modifications_demandees"] = sem["modifications_demandees"]
        if _has_accessories_or_clothing(anat_synth):
            anat_synth["modification_vestimentaire"] = True

    use_anchored_2d_img2img = bool(
        eff_mode == "fidelite_stricte"
        and medium_orig == "dessin_2d_plat"
        and not pose_nc
        and angle_vue in {"face", "trois_quarts"}
    )
    use_anchored_mod_img2img = bool(
        eff_mode == "modification_ciblee"
        and not pose_nc
        and angle_vue in {"face", "trois_quarts"}
    )
    if eff_mode in {"modification_ciblee", "fidelite_stricte"}:
        synth_w, synth_h = _compute_aspect_preserving_dims(refs[0])
    else:
        synth_w, synth_h = 896, 1024

    corrections: list[str] = []
    essais_journal: list[dict[str, Any]] = []
    best: tuple[tuple[int, int, float, int, int], str, dict[str, Any], int] | None = None

    flux_try_dir = out_dir / "_essais_face3d"
    flux_try_dir.mkdir(parents=True, exist_ok=True)
    n_essais = 2 if use_anchored_2d_img2img else max(1, int(max_essais))
    for essai in range(n_essais + (1 if (not use_anchored_2d_img2img and n_essais >= 2) else 0)):
        if (not use_anchored_2d_img2img) and essai >= n_essais:
            if best is not None and bool(best[2].get("vraie_vue_de_face_0_deg")) and bool(best[2].get("deux_bras_apose_separes")):
                break
        seed = 137 + 7919 * essai
        if use_anchored_2d_img2img:
            positif, negatif = _construire_prompt_volumisation_fidele_2d(
                anat_synth, semantique=sem, corrections=corrections
            )
            run_try = f"{stem}_face3d_try{essai}"
            decharger_ollama_vram()
            res = _executer_flux_synth(
                positif,
                run_try,
                output_dir=flux_try_dir,
                width=synth_w,
                height=synth_h,
                steps=18,
                seed=seed,
                reference_images=[refs[0]],
                reference_megapixels=0.75,
                negative_prompt=negatif,
                keep_warm=True,
                use_source_latent=True,
                reference_denoise=(0.52 if essai == 0 else 0.46),
                cfg_scale=2.8,
            )
        else:
            # Toujours conserver les attributs chromatiques et morphologiques d'anatomie lors des retries
            positif, negatif = _construire_prompt_face_canonique(
                anat_synth,
                len(refs),
                corrections,
                reference_only_identity=False,
            )
            run_try = f"{stem}_face3d_try{essai}"
            decharger_ollama_vram()
            _flux_kw: dict[str, Any] = {}
            if use_anchored_mod_img2img:
                positif = (
                    f"{positif}, strictly preserve original limb colors, sleeve/wristband separation, "
                    "and exact subject proportions against pure solid white floor (#FFFFFF) with ZERO floor shadow"
                )
                _flux_kw = {
                    "use_source_latent": True,
                    "reference_denoise": 0.64,
                    "cfg_scale": 3.0,
                }
            res = _executer_flux_synth(
                positif,
                run_try,
                output_dir=flux_try_dir,
                width=synth_w,
                height=synth_h,
                steps=18 if use_anchored_mod_img2img else 16,
                seed=seed,
                reference_images=refs,
                reference_megapixels=0.75,
                negative_prompt=negatif,
                keep_warm=True,
                **_flux_kw,
            )
        if not res.get("ok"):
            essais_journal.append({"essai": essai, "seed": seed, "ok": False, "error": res.get("error")})
            continue
        cand_path = str(res.get("reference_path") or (flux_try_dir / f"{run_try}_reference.png"))
        verdict = verifier_face_3d_canonique(cand_path, refs, anat_synth, work_dir=out_dir / "_vlm_blanc")
        chroma = _score_fidelite_chromatique_et_forme(cand_path, refs)
        verdict["chroma_score"] = chroma["score"]
        verdict["chroma_details"] = chroma

        min_iou_req = 0.84 if (use_anchored_2d_img2img or (angle_vue in {"face", "trois_quarts"} and not pose_nc)) else 0.55
        fid_strict = (
            verifier_fidelite_geometrique_et_chromatique(
                cand_path,
                refs[0],
                min_iou=min_iou_req,
            )
            if eff_mode == "fidelite_stricte"
            else {"ok": True, "conservation_chromatique": 1.0}
        )
        verdict["fidelite_geometrique_chromatique"] = fid_strict
        essais_journal.append({"essai": essai, "seed": seed, "path": cand_path, **verdict})

        if use_anchored_2d_img2img or use_anchored_mod_img2img:
            core_pose_ok = (
                bool(verdict.get("vraie_vue_de_face_0_deg"))
                and bool(verdict.get("pas_appendice_dorsal_sur_flanc"))
                and bool(verdict.get("volume_3d_plein_corps_entier"))
            )
            pose_ok = int(core_pose_ok)
            full_ok = int(
                bool(fid_strict.get("ok", True))
                and bool(verdict.get("meme_personnage"))
                and bool(verdict.get("pas_appendice_dorsal_sur_flanc"))
                and bool(verdict.get("volume_3d_plein_corps_entier"))
                and chroma["score"] >= 0.42
            )
            if full_ok:
                verdict["ok"] = True
                verdict["mode"] = (
                    "fidelite_stricte_flux_img2img_3d"
                    if use_anchored_2d_img2img
                    else "modification_ciblee_flux_img2img_3d"
                )
            chroma_ok = int(bool(fid_strict.get("ok", True)) and chroma["score"] >= 0.40)
        else:
            core_pose_ok = (
                bool(verdict.get("vraie_vue_de_face_0_deg"))
                and bool(verdict.get("deux_bras_apose_separes"))
                and bool(verdict.get("pas_appendice_dorsal_sur_flanc"))
            )
            pose_ok = int(core_pose_ok and bool(verdict.get("volume_3d_plein_corps_entier")))
            full_ok = int(bool(verdict.get("ok")) and chroma["score"] >= 0.42 and bool(fid_strict.get("ok", True)))
            chroma_ok = int(core_pose_ok and chroma["score"] >= 0.40 and bool(fid_strict.get("ok", True)))
        composite = float(verdict.get("score_criteres", 0)) + 4.0 * float(chroma["score"])
        rank = (
            full_ok,
            chroma_ok,
            round(composite, 4),
            pose_ok,
            int(bool(verdict.get("meme_personnage"))),
        )
        if best is None or rank > best[0]:
            best = (rank, cand_path, verdict, seed)

        if full_ok:
            break
        corrections = _directives_correction_face(verdict, anat_synth)

    decharger_ollama_vram()
    if free_after:
        liberer_comfyui_vram()

    # Repli fidélité stricte si FLUX dérive chromatiquement ou géométriquement
    if eff_mode == "fidelite_stricte" and (
        best is None or not (best[2].get("fidelite_geometrique_chromatique") or {}).get("ok", True)
    ):
        if medium_orig == "dessin_2d_plat":
            lumo_res = volumiser_reference_2d_fidele(refs[0], face_3d_path, canvas_size=1024, marge_ratio=0.08)
            return {
                "ok": True,
                "face_3d_png": str(face_3d_path),
                "raw_candidate_png": refs[0],
                "y_range": lumo_res["y_range"],
                "bbox": lumo_res["bbox"],
                "verdict": {"ok": True, "mode": "fidelite_stricte_repli_lumo_2d", "iou_pixel": lumo_res["iou_pixel"]},
                "seed_retenu": None,
                "essais": essais_journal,
            }
        cutout_fb = detourer_et_centrer_rgba(
            refs[0], face_3d_path, canvas_size=1024, marge_ratio=0.08, use_intelligent_cutout=True, nature_sujet=nat_sujet, medium=medium_orig
        )
        return {
            "ok": True,
            "face_3d_png": str(face_3d_path),
            "raw_candidate_png": refs[0],
            "y_range": cutout_fb["y_range"],
            "bbox": cutout_fb["bbox"],
            "verdict": {"ok": True, "mode": "fidelite_stricte_repli_photo"},
            "seed_retenu": None,
            "essais": essais_journal,
        }

    if best is None:
        return {
            "ok": False,
            "error": "aucun rendu FLUX exploitable pour la face 3D canonique",
            "essais": essais_journal,
        }

    _, chosen_path, chosen_verdict, chosen_seed = best
    if use_anchored_2d_img2img or (
        use_anchored_mod_img2img
        and not re.search(
            r"\b(recolor|dye|tint|paint\s+(?:the\s+)?(?:body|fur|skin)|change\s+(?:its|the)\s+(?:body|fur|skin)\s+color)\b",
            str(anat_synth.get("modifications_demandees") or ""),
            re.I,
        )
    ):
        fid_achrom = chosen_verdict.get("fidelite_geometrique_chromatique") or {}
        iou_achrom = float(fid_achrom.get("iou_shape") or 0.0)
        if not iou_achrom:
            fid_achrom = verifier_fidelite_geometrique_et_chromatique(chosen_path, refs[0], min_iou=0.85)
            iou_achrom = float(fid_achrom.get("iou_shape") or 0.0)
        if iou_achrom >= 0.85:
            try:
                _lab_guard = _proteger_achromatique_contre_saignement_lab(chosen_path, refs[0])
                chosen_verdict["lab_anti_bleed"] = _lab_guard
            except Exception:
                pass
    cutout = detourer_et_centrer_rgba(
        chosen_path,
        face_3d_path,
        canvas_size=1024,
        marge_ratio=0.08,
        use_intelligent_cutout=(eff_mode in {"modification_ciblee", "fidelite_stricte"}),
        nature_sujet=nat_sujet,
        medium="auto" if (eff_mode == "modification_ciblee" or use_anchored_2d_img2img) else medium_orig,
    )
    if use_anchored_2d_img2img:
        fid_post = verifier_fidelite_geometrique_et_chromatique(face_3d_path, refs[0], min_iou=0.84)
        if not fid_post.get("ok"):
            lumo_res = volumiser_reference_2d_fidele(refs[0], face_3d_path, canvas_size=1024, marge_ratio=0.08)
            return {
                "ok": True,
                "face_3d_png": str(face_3d_path),
                "raw_candidate_png": refs[0],
                "y_range": lumo_res["y_range"],
                "bbox": lumo_res["bbox"],
                "verdict": {
                    "ok": True,
                    "mode": "fidelite_stricte_repli_lumo_2d",
                    "iou_pixel": lumo_res["iou_pixel"],
                    "cutout_fid_fail": fid_post,
                },
                "seed_retenu": chosen_seed,
                "essais": essais_journal,
            }
    return {
        "ok": bool(chosen_verdict.get("ok")),
        "face_3d_png": str(face_3d_path),
        "raw_candidate_png": chosen_path,
        "y_range": cutout["y_range"],
        "bbox": cutout["bbox"],
        "verdict": chosen_verdict,
        "seed_retenu": chosen_seed,
        "essais": essais_journal,
    }


def _pose_des_vues(pose: dict[str, Any] | None, repli: str) -> str:
    """Formule de pose des vues dérivées : la vue de face fait foi. Sans contrat de pose (`pose` None), la
    formule historique `repli` (A-pose) est gardée mot pour mot ; avec un contrat de repos ou neutre, la vue de
    face (déjà contrôlée) porte la pose pour tout plan du corps, au lieu d'une formule de bipède."""
    p = _contrat_pose(pose)
    if p["mode"] == "action":
        return f"the same action pose as the front hero view ({_texte_action(p)})"
    if isinstance(pose, dict) and pose.get("mode") in {"repos", "neutre"}:
        return "the same still rest pose as the front hero view, every limb, fin, wing or tail placed as in that view"
    return repli


def _verifier_vue_derivee_vlm(
    view_png: str | Path,
    face_3d_png: str | Path,
    ancres: list[str],
    role: str,
    anatomie: dict[str, Any],
    *,
    work_dir: Path,
    pose: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Contrôle VLM d'une vue dérivée (`profil_90`, `profil_270`, `dos_180`).

    Pour `dos_180`, l'inspection anti-yeux et orientation dos est menée sur `[v_blanc]` SEULE
    afin d'empêcher tout croisement d'index visuel avec les yeux de `face_3d_png` dans les VLM compacts,
    puis la cohérence personnage/pose compare uniquement `[v_blanc, f_blanc]` (jamais l'ancre 2D hors-pose).
    """
    vp = Path(view_png)
    if not vp.is_file():
        return {"ok": False, "raisons": ["fichier manquant"]}

    v_blanc = _aplatir_sur_blanc(vp, work_dir, tag=f"mv_{role}")
    f_blanc = _aplatir_sur_blanc(face_3d_png, work_dir, tag="mv_face")
    a_blanc = (
        _aplatir_sur_blanc(ancres[0], work_dir, tag="mv_anchor0")
        if (ancres and ancres[0] and Path(ancres[0]).is_file())
        else None
    )
    imgs_pair = [v_blanc, f_blanc] + ([a_blanc] if a_blanc else [])

    a_dorsal = _dos_saillant(anatomie)
    dos_desc = str(anatomie.get("appendices_medians_dos_en") or "none")

    import vlm_judge
    if role == "dos_180":
        schema_solo = (
            '{"est_vue_dos_180": true|false, '
            '"pas_de_visage_ou_yeux_dans_le_dos": true|false, '
            '"appendice_dorsal_conforme": true|false, '
            '"raison": "..."}'
        )
        dorsal_instr = (
            f"3. appendice_dorsal_conforme: Does the back show the expected median dorsal/rear appendage centered along the spine ({dos_desc})?"
            if a_dorsal
            else "3. appendice_dorsal_conforme: true (no special dorsal appendage required)."
        )
        q_solo = (
            "Inspect ONLY this single character image carefully.\n"
            "Verify STRICTLY:\n"
            "1. est_vue_dos_180: Is this character genuinely seen straight from BEHIND (180-degree rear view showing the back of head, back of shoulders, back spine, and back of limbs)?\n"
            "2. pas_de_visage_ou_yeux_dans_le_dos: Are there ZERO eyes, pupils, sclera, nose bridge/tip, or front face visible on the back of the head? (Small swept-back ears or jaw corners peeking slightly at outer head silhouette do NOT count as a front face — return FALSE ONLY if actual front eyes/pupils/snout tip/front mouth are seen on the back!)\n"
            f"{dorsal_instr}"
        )
        def _reconcile_conforme(val: bool, detail_txt: str) -> bool:
            if val:
                return True
            low = (detail_txt or "").lower()
            has_pos = any(w in low for w in ("conforme", "correspond", "matches", "matching"))
            has_neg = bool(
                re.search(
                    r"\b(?:non[- ]?conforme|pas\s+conforme|ne\s+correspond|absent|missing|invented|extra|multiple\s+spikes|washed\s+out|gray|grey|not\s+match|wrong|inconsistent)\b",
                    low,
                )
            )
            return bool(has_pos and not has_neg)

        brut_solo = vlm_judge.ask_vlm([v_blanc], q_solo, schema_hint=schema_solo, timeout=90) or {}
        est_dos = _as_bool(brut_solo.get("est_vue_dos_180"), False)
        no_eyes = _as_bool(brut_solo.get("pas_de_visage_ou_yeux_dans_le_dos"), False)
        app_ok = (
            _reconcile_conforme(
                _as_bool(brut_solo.get("appendice_dorsal_conforme"), not a_dorsal),
                str(brut_solo.get("raison") or ""),
            )
            if a_dorsal
            else True
        )

        schema_id = '{"meme_personnage_et_pose": true|false, "appendice_dorsal_conforme": true|false, "raison": "..."}'
        dorsal_anchor_clause = (
            f"2. appendice_dorsal_conforme: Compare the back fin/mane/tail of Image 1 strictly against Image 2 (front 3D hero) AND Image 3 (if present, official anchor): "
            f"does the count, shape and color strictly match ({dos_desc})? "
            f"Return FALSE if extra Sonic-like multiple spikes were invented when Image 3 has only one fin, OR if dark dorsal fur/crest is washed out glossy gray instead of rich dark color!"
            if a_dorsal
            else "2. appendice_dorsal_conforme: true."
        )
        q_id = (
            "Image 1 is the candidate REAR BACK VIEW, Image 2 is the HERO 3D FRONT VIEW, and Image 3 (if present) is the official identity anchor.\n"
            "1. meme_personnage_et_pose: Answer true if Image 1 matches the EXACT same back/head/limb colors (NO blackened torso if anchor is warm brown!), smooth matte 3D style, limb proportions, and "
            f"{_pose_des_vues(pose, 'upright standing A-pose as Image 2 & Image 3')}.\n"
            f"{dorsal_anchor_clause}"
        )
        brut_id = vlm_judge.ask_vlm(imgs_pair, q_id, schema_hint=schema_id, timeout=90) or {}
        meme = _as_bool(brut_id.get("meme_personnage_et_pose"), False)
        if a_dorsal and ("appendice_dorsal_conforme" in brut_id):
            app_id_ok = _reconcile_conforme(
                _as_bool(brut_id.get("appendice_dorsal_conforme"), True),
                str(brut_id.get("raison") or ""),
            )
            app_ok = bool(app_ok and app_id_ok)
        if not meme and est_dos and no_eyes:
            face_p_obj = Path(face_3d_png)
            sib_stem = face_p_obj.stem[:-8] if face_p_obj.stem.endswith("_face_3d") else face_p_obj.stem
            sib_v2 = face_p_obj.parent / f"{sib_stem}_v2.png"
            ref_cmp = [str(face_3d_png)] + ([str(sib_v2)] if sib_v2.is_file() else [])
            chroma_vs_face = _score_fidelite_chromatique_et_forme(vp, ref_cmp)
            if chroma_vs_face["score"] >= 0.48:
                meme = True

        raisons = []
        if not est_dos:
            raisons.append("pas_vue_dos_180")
        if not no_eyes:
            raisons.append("yeux_ou_visage_hallucines_dans_le_dos")
        if not meme:
            raisons.append("derive_identite_ou_pose")
        if not app_ok:
            raisons.append("appendice_dorsal_absent_ou_decentre")
        return {
            "ok": bool(est_dos and no_eyes and meme and app_ok),
            "est_vue_dos_180": est_dos,
            "pas_de_visage_ou_yeux_dans_le_dos": no_eyes,
            "meme_personnage_et_pose": meme,
            "appendice_dorsal_conforme": app_ok,
            "raisons": raisons,
            "detail": str(brut_solo.get("raison") or brut_id.get("raison") or ""),
        }

    schema = (
        '{"est_vue_profil": true|false, '
        '"volume_torse_museau_epais": true|false, '
        '"meme_personnage_et_pose": true|false, '
        '"appendice_dorsal_present": true|false, '
        '"silhouette_coherente_sans_artefact": true|false, '
        '"raison": "..."}'
    )
    dorsal_instr = (
        f"4. appendice_dorsal_present: Compare the back of Image 1 strictly against Image 2 (front/3-4 hero) and Image 3 (if present, official anchor): "
        f"does it show the EXACT expected back appendage & tail ({dos_desc})? "
        f"Return FALSE if the fin/mane/tail is missing OR if extra Sonic-like spikes were invented when Image 3 has only one fin!"
        if a_dorsal
        else "4. appendice_dorsal_present: true (no special dorsal appendage required)."
    )
    # La profondeur exigée du visage suit le profil facial RELEVÉ (`_resolve_facial_profile`), comme la consigne de
    # ces vues : un museau conique exigé d'un visage plat (humain, grand nez) refusait chaque profil fidèle
    # « profil_trop_plat » (quatrième contre-preuve du 21/11/2026). Définition, aucun sujet nommé.
    profil_facial = _resolve_facial_profile(anatomie)
    if profil_facial == "museau_allonge":
        relief_visage = "a protruding conical muzzle/snout"
        flanc_visage = "torso/back/snout flank parity, NO blackened torso or faded gray snout!"
    elif profil_facial == "museau_court":
        relief_visage = "a short protruding muzzle exactly as long as in Image 2 & Image 3"
        flanc_visage = "torso/back/muzzle flank parity, NO blackened torso or faded gray muzzle!"
    else:
        relief_visage = ("the face in true relief exactly as in Image 2 & Image 3 (nose, brow, cheeks and chin with "
                         "their own depth, no muzzle or snout invented)")
        flanc_visage = "torso/back/face flank parity, NO blackened torso!"
    q = (
        "Image 1 is a candidate ~90-degree SIDE PROFILE VIEW of the 3D character shown in Image 2 (3D hero) and Image 3 (if present, official identity anchor).\n"
        "Verify STRICTLY:\n"
        "1. est_vue_profil: Is Image 1 genuinely a ~90-degree side profile view (NOT facing straight forward)?\n"
        f"2. volume_torse_museau_epais: Does the character show thick rounded 3D front-to-back depth in torso and {relief_visage} (NOT flat like cardboard)?\n"
        f"3. meme_personnage_et_pose: Exact same colors (including {flanc_visage}), smooth 3D style, limb proportions, and "
        f"{_pose_des_vues(pose, 'upright standing A-pose as Image 2 & Image 3')}?\n"
        f"{dorsal_instr}\n"
        "5. silhouette_coherente_sans_artefact: Compare Image 1 strictly against Image 2 & Image 3. Return FALSE if Image 1 hallucinates spiky cheek tufts or multiple extra dorsal spikes absent from Image 2/3, distorts ears/head, or lets arms/hands overlap/collide across torso or legs!"
    )
    brut = vlm_judge.ask_vlm(imgs_pair, q, schema_hint=schema, timeout=90)
    est_prof = _as_bool((brut or {}).get("est_vue_profil"), False)
    epais = _as_bool((brut or {}).get("volume_torse_museau_epais"), False)
    meme = _as_bool((brut or {}).get("meme_personnage_et_pose"), False)
    app_ok = _as_bool((brut or {}).get("appendice_dorsal_present"), not a_dorsal) if a_dorsal else True
    sil_ok = _as_bool((brut or {}).get("silhouette_coherente_sans_artefact"), True)
    raisons = []
    if not est_prof:
        raisons.append("pas_vue_profil_90")
    if not epais:
        raisons.append("profil_trop_plat")
    if not meme:
        raisons.append("derive_identite_ou_pose")
    if not app_ok:
        raisons.append("appendice_dorsal_oublie_sur_profil")
    if not sil_ok:
        raisons.append("artefact_silhouette_profil")
    return {
        "ok": bool(est_prof and epais and meme and app_ok and sil_ok),
        "est_vue_profil": est_prof,
        "volume_torse_museau_epais": epais,
        "meme_personnage_et_pose": meme,
        "appendice_dorsal_present": app_ok,
        "silhouette_coherente_sans_artefact": sil_ok,
        "raisons": raisons,
        "detail": str((brut or {}).get("raison") or ""),
    }


def _synthetiser_vue_flux_orthographique(
    face_3d_png: str | Path,
    ancres: list[str],
    anatomie: dict[str, Any],
    output_dir: Path,
    stem: str,
    role: str,
    *,
    face_y_range: tuple[int, int] | None,
    max_essais: int = 2,
    pose: dict[str, Any] | None = None,
    identite_par_image: bool = False,
    style: dict[str, Any] | None = None,
) -> tuple[str | None, dict[str, Any]]:
    """Synthétise via FLUX une vue de profil (90°/270°) ou de dos (180°) du même modèle 3D.

    `identite_par_image=True` : aucune redescription textuelle de l'identité (couleurs, morphologie, bras,
    jambes, accessoires lus par le VLM) n'est écrite ; la vue de face et l'ancre la portent par leurs pixels.
    `pose` : contrat de pose ; une action garde la pose de la vue de face au lieu d'une A-pose.
    `style` (`contrat["style"]`, cible + texte) : le médium DEMANDÉ. En identité par l'image, le négatif nie les
    marques du médium d'origine des ancres vers ce médium (`reference_identite.marques_a_nier`), jamais le
    médium demandé (cinquième contre-preuve du 22/11/2026 : « photorealistic hair fibers » et « 2D flat cartoon »
    restaient niés quel que soit le style, alors que la vue de face vérifiée porte le médium demandé).
    """
    import flux_reference_synth

    if not assurer_comfyui():
        return None, {"ok": False, "error": "ComfyUI indisponible"}

    refs = [str(face_3d_png)]
    if ancres and Path(ancres[0]).is_file():
        refs.append(str(ancres[0]))

    if identite_par_image:
        anatomie = {k: anatomie.get(k) for k in ("est_cartoon_2d_plat", "a_appendice_dorsal_saillant",
                                                  "appendices_medians_dos_en",
                                                  "exact_nombre_forme_appendices_dorsaux_en",
                                                  "symetrie_bilaterale", "vetements_presents")
                    if k in anatomie}
        # « vetements_presents » est gardé VRAI par défaut : sans relevé, aucune liste de vêtements niés.
        anatomie.setdefault("vetements_presents", True)
    morph = _sanitize_positive_text(anatomie.get("morphologie_espece_en", ""))
    torse = _sanitize_positive_text(anatomie.get("torse_3d_en", ""))
    bras = _sanitize_positive_text(anatomie.get("bras_gauche_droite_apose_en", ""))
    jambes = _sanitize_positive_text(anatomie.get("jambes_gauche_droite_en", ""))
    if _contrat_pose(pose)["mode"] == "action":
        bras = jambes = ""
    is_neckless, is_single_fin, jonction, contre_ombrage, dos = _flags_anatomiques(anatomie)
    a_dorsal = _dos_saillant(anatomie)

    est_cartoon = bool(anatomie.get("est_cartoon_2d_plat", True))
    palette = _sanitize_positive_text(anatomie.get("palette_zones_en", ""))
    extra_anatomy_cues = ", ".join(
        x
        for x in (
            jonction,
            contre_ombrage,
            ("neckless continuous head-to-torso teardrop/torpedo silhouette" if is_neckless else ""),
            ("EXACTLY ONE single smooth dorsal fin on spine without extra spikes" if is_single_fin else ""),
            (
                "smooth continuous snout tip sharing head skin with flat dark nostrils and ZERO separate colored nose button"
                if anatomie.get("a_truffe_proeminente_coloree") is False
                else ""
            ),
            (
                "sleek fingerless rounded paddle-shaped arm tips with conspicuous light underside countershading inside arms"
                if anatomie.get("a_des_doigts_visibles") is False
                else ""
            ),
        )
        if x
    )
    style_hint = (
        "even smooth matte painted clay-toon 3D animation maquette shading with zero glossy specular highlights and zero white glare on dark fur or fins"
        if est_cartoon
        else "3D CGI shading"
    )
    if identite_par_image:
        # La vue de face, dessinée dans le médium DEMANDÉ et vérifiée (style compris), fait foi : un médium
        # déduit des ancres (« clay-toon » sur des dessins) contredirait un style demandé (21/11/2026).
        style_hint = "rendering medium and shading of reference image 1"
    profil_facial = _resolve_facial_profile(anatomie)
    acc_en = _clean_text(anatomie.get("accessoires_et_marques_en"), "none")
    acc_clause = f"wearing/featuring exact {acc_en}, " if acc_en and acc_en.lower() not in _NONE_TOKENS else ""
    snout_profile_clause = (
        "protruding conical muzzle/snout, "
        if profil_facial == "museau_allonge"
        else "smooth rounded facial profile faithful to reference (no elongated dog snout), "
    )
    if identite_par_image:
        # Le profil facial redécrit par le VLM (« nose flush on face ») a effacé le grand nez d'Astérix :
        # en identité par l'image, la face se lit sur la vue de face et l'ancre, jamais dans le texte.
        snout_profile_clause = "exact facial profile of reference image 1 and reference image 2, "
        profil_facial = "lu_sur_les_ancres"
    if role == "dos_180":
        base_seed = 503
        dorsal_clause = (
            f"clearly showing the exact median back appendage and tail from reference image 2 ({dos}) centered squarely along the middle spine axis (-Z), "
            f"strictly matching the exact fin/crest count and rich saturated color of reference image 2 without invented extra spikes or specular grey highlights"
            if a_dorsal
            else "clean smooth back anatomy matching reference image 1"
        )
        positif_base = (
            f"EXACT 180-degree STRAIGHT REAR BACK VIEW directly behind the exact character model from reference image 1 and reference image 2, "
            f"camera aligned straight behind spine (-Z) showing the solid back of the skull/ears, nape, back torso, and back of limbs, completely unmarked smooth solid back of the head with ZERO snout tip, ZERO teeth, ZERO eyes and ZERO front face peeking around the cheeks, "
            f"{acc_clause}exact same {style_hint}, exact same head/torso/limb colors ({palette}), {extra_anatomy_cues}, limb proportions, {_pose_des_vues(pose, 'standing upright symmetrical A-pose')} "
            f"and exact same vertical scale as reference image 1, {morph}, {torse}, {dorsal_clause}, {bras}, {jambes}, "
            "pure solid white studio background (#FFFFFF), single centered full-body figure with clear margin"
        )
        neg_extra = (
            "eyes, pupils, sclera, face, front face, mouth, teeth peeking at side of cheeks, nose, snout tip visible from behind, "
            "glossy white highlights on crest, bleached grey dorsal mane, darkened black torso mismatched to head, "
            "multiple invented spikes when reference has one fin, front view, side profile, raised arms, V-pose, 2D flat cartoon, black ink outlines, pedestal, base, cropped feet"
        )
    else:
        facing = "facing strictly RIGHT (+X)" if role == "profil_90" else "facing strictly LEFT (-X)"
        base_seed = 311 if role == "profil_90" else 709
        dorsal_clause = (
            f"AND clearly featuring ONLY the exact median dorsal appendage and tail from reference image 2 ({dos}) protruding cleanly backward from the center back/spine without extra spikes"
            if a_dorsal
            else "with rounded 3D back contour"
        )
        positif_base = (
            f"Exact orthographic 90 degree SIDE PROFILE VIEW of the exact character model from reference image 1 and reference image 2, "
            f"{facing}, {acc_clause}maintaining the exact same {style_hint}, exact uniform colors ({palette}), {extra_anatomy_cues}, exact limb thinness/proportions, {_pose_des_vues(pose, 'standing upright A-pose')} and exact same vertical scale as reference image 1, "
            f"showing full thick rounded 3D front-to-back depth of skull, {snout_profile_clause}exact ears or smooth earless head, and deep rounded chest and abdomen ({torse}), "
            f"{morph}, {dorsal_clause}, {_pose_des_vues(pose, 'arms hanging downward along the side of the body, upright legs with feet flat on ground')}, "
            "pure solid white studio background (#FFFFFF), single centered full-body figure with clear margin"
        )
        neg_extra = (
            "front view, two eyes visible, back view, flat paper silhouette, thin compressed torso, "
            "bleached grey dorsal crest, darkened black torso mismatched to head, "
            "multiple invented spikes when reference has one fin, raised arms, V-pose, 2D flat cartoon, black ink outlines, pedestal, base, cropped feet"
        )

    if identite_par_image:
        positif_base = (
            positif_base.replace("()", "")
            + ", keeping exactly the identity, colours, markings and everything on the body shown in reference "
              "image 1 and reference image 2, nothing removed and nothing added"
        )
        positif_base = re.sub(r"(?:,\s*){2,}", ", ", positif_base)
    if _contrat_pose(pose)["mode"] == "action":
        # Une action peut lever un bras : les négations de bras levés de l'A-pose la contrediraient.
        neg_extra = re.sub(r",\s*raised arms,\s*V-pose", "", neg_extra)
    marques_medium: list[str] = []
    cible_style = None
    if identite_par_image:
        import reference_identite
        cible_style = reference_identite.rendu_demande(style)["cible"]
        if cible_style in reference_identite.MARQUES_DU_MEDIUM:
            # Médium demandé : les négations de médium écrites ci-dessus pour le volume clay-toon sont retirées,
            # remplacées par les marques du médium d'origine niées VERS le médium demandé (même loi que la face).
            neg_extra = re.sub(r",\s*2D flat cartoon,\s*black ink outlines", "", neg_extra)
            marques_medium = reference_identite.marques_a_nier(cible_style, ["cel_2d"] if est_cartoon else [])
        else:
            cible_style = None
    neg_parts = [flux_reference_synth.NEGATIF_PAR_DEFAUT, neg_extra]
    if marques_medium:
        neg_parts.append(", ".join(marques_medium))
    if est_cartoon and cible_style is None:
        neg_parts.append(
            "realistic animal fur strands, fuzzy plush teddy bear texture, photorealistic hair fibers, generic bear proportions"
        )
    if not _has_accessories_or_clothing(anatomie):
        neg_parts.append(", ".join(_NO_CLOTHING_WORDS))
    if profil_facial == "visage_plat":
        neg_parts.append("elongated dog snout, projecting wolf muzzle, fox muzzle, protruding canine snout")
    if is_neckless:
        neg_parts.append("separate thin human neck, long human legs, humanoid waist, frog head, flat toad mouth")
    if anatomie.get("a_truffe_proeminente_coloree") is False and profil_facial == "museau_allonge":
        neg_parts.append("colored dog nose pad, protruding round mammal nose button, purple clown nose, magenta snout cap, pig snout tip")
    if anatomie.get("a_des_doigts_visibles") is False:
        neg_parts.append("human fingers, four separated fingers, five splayed fingers, bulky claws, arms hanging flat against ribs")
    if is_single_fin:
        neg_parts.append("three dorsal spikes, Sonic hedgehog spines, row of multiple fins, jagged serrated fin, two separate dorsal fins, double dorsal fin on nape and back")
    negatif = ", ".join(neg_parts)

    vlm_work = output_dir / "_vlm_blanc"
    flux_try_dir = output_dir / "_essais_vues"
    flux_try_dir.mkdir(parents=True, exist_ok=True)
    best: tuple[int, str, dict[str, Any]] | None = None
    corr: list[str] = []

    for essai in range(max(1, int(max_essais))):
        seed = base_seed + 7919 * essai
        positif = positif_base + ("" if not corr else ", CRITICAL FIXES: " + "; ".join(corr))
        decharger_ollama_vram()
        res = _executer_flux_synth(
            positif,
            f"{stem}_{role}_try{essai}",
            output_dir=flux_try_dir,
            width=896,
            height=896,
            steps=16,
            seed=seed,
            reference_images=refs,
            reference_megapixels=0.75,
            negative_prompt=negatif,
            keep_warm=True,
        )
        if not res.get("ok"):
            continue
        raw_p = str(res.get("reference_path") or (flux_try_dir / f"{stem}_{role}_try{essai}_reference.png"))
        aligned_p = flux_try_dir / f"{stem}_{role}_flux_{essai}.png"
        detourer_et_centrer_rgba(
            raw_p,
            aligned_p,
            canvas_size=1024,
            target_y_range=face_y_range,
        )
        verdict = _verifier_vue_derivee_vlm(
            aligned_p,
            face_3d_png,
            ancres,
            role,
            anatomie,
            work_dir=vlm_work,
            pose=pose,
        )
        score = sum(
            1 for k, v in verdict.items()
            if isinstance(v, bool) and k != "ok" and v
        )
        if best is None or score > best[0]:
            best = (score, str(aligned_p), verdict)
        if verdict.get("ok"):
            return str(aligned_p), verdict
        corr = list(verdict.get("raisons") or [])
        if role == "dos_180" and not verdict.get("pas_de_visage_ou_yeux_dans_le_dos"):
            corr.append("REMOVE ALL EYES, PUPILS AND FACE FEATURES from back of head")
        if anatomie.get("a_appendice_dorsal_saillant") and not (
            verdict.get("appendice_dorsal_present", True) and verdict.get("appendice_dorsal_conforme", True)
        ):
            corr.append(f"MUST prominently show dorsal appendage: {dos}")

    if best is not None:
        return best[1], best[2]
    return None, {"ok": False, "raisons": ["echec_synthese_flux"]}


def generer_multivues_anatomiques_3d(
    face_3d_png: str | Path,
    ancres: list[str],
    anatomie: dict[str, Any],
    output_dir: Path | str,
    stem: str,
    *,
    face_y_range: tuple[int, int] | None = None,
    pose: dict[str, Any] | None = None,
    identite_par_image: bool = False,
    style: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Étape 3 — Multi-vues 360° anatomiquement cohérentes (MV-Adapter + contrôle/enrichissement FLUX).

    `pose` (contrat `reference_identite.pose_de_reference`) : une action garde la pose de la vue de face dans
    chaque vue dérivée. `identite_par_image=True` : aucune redescription textuelle de l'identité n'est écrite.
    `style` (`contrat["style"]`) : le médium demandé, transmis à chaque vue dérivée FLUX (négatif du médium).
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    face_p = Path(face_3d_png)
    if not face_p.is_file():
        return {"ok": False, "error": f"face_3d_png introuvable : {face_p}", "extra_views": []}

    if face_y_range is None:
        face_y_range = _measure_alpha_y_range(face_p)

    # 1. Libération complète Ollama + ComfyUI et attente VRAM réelle < 2500 MiB
    decharger_ollama_vram()
    liberer_comfyui_vram()
    vram_mib = attendre_vram_libre(seuil_mib=2500, timeout_s=120.0, poll_s=4.0)

    # 2. MV-Adapter i2mv (0°, 45°, 90°, 180°, 270°, 315°) -> pick=[2, 3, 4] (v2=90°, v3=180°, v4=270°)
    import mvadapter_multiview

    morph_clean = _sanitize_positive_text(anatomie.get("morphologie_espece_en", ""))
    is_neckless_mv, is_single_fin_mv, jonc_mv, _, dos_clean = _flags_anatomiques(anatomie)
    if not dos_clean:
        dos_clean = "none"
    clay_hint = (
        ", smooth matte painted clay-toon maquette, clean consistent head contour matching front view"
        if anatomie.get("est_cartoon_2d_plat", True)
        else ""
    )
    extra_mv = ""
    if is_neckless_mv:
        extra_mv += f", {jonc_mv}"
    if is_single_fin_mv:
        extra_mv += ", ONE single smooth dorsal fin only, no multiple spikes"
    mv_text = f"3D CGI character model, {morph_clean}{clay_hint}{extra_mv}, back has {dos_clean}"
    if identite_par_image:
        # Le médium se lit sur la vue de face (dessinée dans le style DEMANDÉ et jugée contre les ancres), jamais
        # sur l'analyse des ancres : `clay_hint` écrivait « clay-toon maquette » dès que les ancres étaient des
        # dessins (défaut VRAI si la clé manque), y compris sous un contrat « photo » (contre-preuve du
        # 21/11/2026, règle « le style demandé fixe le médium »). Même loi que les vues FLUX (`role_medium`).
        mv_text = ("3D CGI character model, exactly the character of the front view, in exactly the rendering "
                   "medium, shading and colours of the front view, clean consistent head contour matching the "
                   "front view"
                   + (f", back has {dos_clean}" if _dos_saillant(anatomie) else ""))
    pose_mv = _pose_des_vues(pose, "standing upright in symmetrical front A-pose")
    mv_res = mvadapter_multiview.generate(
        front_png=str(face_p),
        out_dir=str(out_dir),
        stem=stem,
        text=mv_text,
        pose_desc=pose_mv,
        pick=[2, 3, 4],
    )
    if not mv_res.get("ok") and "out of memory" in str(mv_res.get("error") or "").lower():
        decharger_ollama_vram()
        liberer_comfyui_vram()
        attendre_vram_libre(seuil_mib=2500, timeout_s=60.0, poll_s=4.0)
        mv_res = mvadapter_multiview.generate(
            front_png=str(face_p),
            out_dir=str(out_dir),
            stem=stem,
            text=mv_text,
            pose_desc=pose_mv,
            pick=[2, 3, 4],
        )

    v2_path = out_dir / f"{stem}_v2.png"  # 90°
    v3_path = out_dir / f"{stem}_v3.png"  # 180°
    v4_path = out_dir / f"{stem}_v4.png"  # 270°
    slot_roles = [(v2_path, "profil_90"), (v3_path, "dos_180"), (v4_path, "profil_270")]

    # Normalisation RGBA 1024×1024 alignée en hauteur Y sur face_3d_png pour chaque vue MV-Adapter
    for vp, role in slot_roles:
        if vp.is_file():
            try:
                detourer_et_centrer_rgba(
                    vp,
                    vp,
                    canvas_size=1024,
                    target_y_range=face_y_range,
                )
            except Exception:
                pass

    # 3. Contrôle VLM de chaque vue dérivée (+ vérification transparence bords / absence de carré gris #808080)
    vlm_work = out_dir / "_vlm_blanc"
    verdicts: dict[str, dict[str, Any]] = {}
    try:
        for vp, role in slot_roles:
            if vp.is_file():
                bords_ok = _a_bords_transparents_et_sans_boite(vp)
                v = _verifier_vue_derivee_vlm(
                    vp, face_p, ancres, role, anatomie, work_dir=vlm_work, pose=pose
                )
                if not bords_ok:
                    v["bords_transparents"] = False
                    v["ok"] = False
                    raisons = list(v.get("raisons") or [])
                    if "fond_gris_non_detoure" not in raisons:
                        raisons.append("fond_gris_non_detoure")
                    v["raisons"] = raisons
                else:
                    v["bords_transparents"] = True
                verdicts[role] = v
            else:
                verdicts[role] = {"ok": False, "raisons": ["vue_absente"], "bords_transparents": False}
    finally:
        decharger_ollama_vram()

    # 4. Enrichissement anatomique ciblé via FLUX si MV-Adapter a halluciné des yeux dans le dos,
    #    aplati le profil ou oublié un appendice dorsal saillant (aileron, crête, queue).
    a_dorsal = _dos_saillant(anatomie)
    # Le miroir 90° ↔ 270° suppose un sujet ET une pose symétriques. Une pose d'ACTION (objet tenu d'une main,
    # bras levé d'un côté) n'est pas symétrique : son miroir montre l'objet dans l'autre main et les vues
    # envoyées au générateur se contredisent (contre-preuve du 21/11/2026). Les poses de repos et neutre sont
    # symétriques par définition (`POSE_REPOS_GENERIQUE_EN`, `REST_POSE_CUES` : « body straight and symmetric »).
    symetrique = bool(anatomie.get("symetrie_bilaterale", True)) and _contrat_pose(pose)["mode"] != "action"
    enrichissements: dict[str, Any] = {}

    def _profil_geom_ok(v: dict[str, Any]) -> bool:
        return bool(
            v.get("bords_transparents", True)
            and v.get("est_vue_profil")
            and v.get("volume_torse_museau_epais")
            and v.get("meme_personnage_et_pose")
            and v.get("silhouette_coherente_sans_artefact", True)
        )

    # Conserver les profils MV-Adapter verrouillés géométriquement à face_3d (zéro bras flottants)
    # et n'invoquer FLUX profil que si MV-Adapter a aplati le torse, dérivé d'angle/identité/silhouette ou gardé un fond gris.
    need_flux_p90 = not _profil_geom_ok(verdicts["profil_90"])
    need_flux_p270 = not _profil_geom_ok(verdicts["profil_270"])
    # Pour tout sujet ayant un appendice dorsal saillant (aileron, crête, queue), MV-Adapter est
    # aveugle à ancre_1 : on garantit la vue arrière par synthèse FLUX conditionnée sur [hero, ancre_1].
    need_flux_dos = (not verdicts["dos_180"].get("ok")) or (
        a_dorsal and bool(ancres) and os.environ.get("AURORA_FORCE_ANCHOR_BACK_VIEW", "1") == "1"
    )

    if need_flux_p90 and symetrique and _profil_geom_ok(verdicts["profil_270"]) and v4_path.is_file():
        with Image.open(v4_path) as im270:
            ImageOps.mirror(im270.convert("RGBA")).save(v2_path, format="PNG")
        verdicts["profil_90"] = {**verdicts["profil_270"], "source": "symetrie_miroir_profil_270"}
        enrichissements["profil_90"] = verdicts["profil_90"]
        need_flux_p90 = False

    p90_remplace = False
    if need_flux_p90 or (need_flux_p270 and symetrique and not _profil_geom_ok(verdicts["profil_90"])):
        p90_new, v90_new = _synthetiser_vue_flux_orthographique(
            face_p, ancres, anatomie, out_dir, stem, "profil_90", face_y_range=face_y_range,
            pose=pose, identite_par_image=identite_par_image, style=style,
        )
        enrichissements["profil_90"] = v90_new
        if p90_new and Path(p90_new).is_file() and (
            v90_new.get("ok")
            or (
                v90_new.get("est_vue_profil")
                and v90_new.get("meme_personnage_et_pose")
                and v90_new.get("silhouette_coherente_sans_artefact", True)
            )
        ):
            os.replace(p90_new, v2_path)
            verdicts["profil_90"] = v90_new
            p90_remplace = True

    if need_flux_p270 or (p90_remplace and symetrique):
        if symetrique and v2_path.is_file() and (_profil_geom_ok(verdicts["profil_90"]) or p90_remplace):
            # Cohérence bilatérale exacte 90° <-> 270° (même silhouette, même échelle, même aileron)
            with Image.open(v2_path) as im90:
                ImageOps.mirror(im90.convert("RGBA")).save(v4_path, format="PNG")
            verdicts["profil_270"] = {**verdicts["profil_90"], "source": "symetrie_miroir_profil_90"}
            enrichissements["profil_270"] = verdicts["profil_270"]
        elif need_flux_p270:
            p270_new, v270_new = _synthetiser_vue_flux_orthographique(
                face_p, ancres, anatomie, out_dir, stem, "profil_270", face_y_range=face_y_range,
                pose=pose, identite_par_image=identite_par_image, style=style,
            )
            enrichissements["profil_270"] = v270_new
            if p270_new and Path(p270_new).is_file() and (
                v270_new.get("ok")
                or (
                    v270_new.get("est_vue_profil")
                    and v270_new.get("meme_personnage_et_pose")
                    and v270_new.get("silhouette_coherente_sans_artefact", True)
                )
            ):
                os.replace(p270_new, v4_path)
                verdicts["profil_270"] = v270_new

    if need_flux_dos:
        def _dos_score(vd: dict[str, Any] | None) -> int:
            d = vd or {}
            return sum(
                1
                for k in (
                    "est_vue_dos_180",
                    "pas_de_visage_ou_yeux_dans_le_dos",
                    "meme_personnage_et_pose",
                    "appendice_dorsal_conforme",
                )
                if d.get(k)
            )

        p180_new, v180_new = _synthetiser_vue_flux_orthographique(
            face_p, ancres, anatomie, out_dir, stem, "dos_180", face_y_range=face_y_range,
            pose=pose, identite_par_image=identite_par_image, style=style,
        )
        enrichissements["dos_180"] = v180_new
        if p180_new and Path(p180_new).is_file() and v180_new.get("pas_de_visage_ou_yeux_dans_le_dos"):
            mv_dos_v = verdicts.get("dos_180") or {}
            core_ok = bool(
                v180_new.get("est_vue_dos_180")
                and v180_new.get("meme_personnage_et_pose")
            )
            if v180_new.get("ok") or (
                core_ok
                and (
                    not a_dorsal
                    or v180_new.get("appendice_dorsal_conforme")
                    or _dos_score(v180_new) >= _dos_score(mv_dos_v)
                )
            ):
                os.replace(p180_new, v3_path)
                verdicts["dos_180"] = v180_new

    # Garde finale stricte : jamais d'yeux dans le dos, ni de fond gris non détouré, ni de vue défectueuse
    extra_views: list[str] = []
    for vp, role in slot_roles:
        verd = verdicts.get(role) or {}
        if not vp.is_file():
            continue
        if not _a_bords_transparents_et_sans_boite(vp):
            try:
                detourer_et_centrer_rgba(vp, vp, canvas_size=1024, target_y_range=face_y_range)
            except Exception:
                pass
        if not _a_bords_transparents_et_sans_boite(vp):
            vp.unlink(missing_ok=True)
            continue
        if role == "dos_180" and not verd.get("pas_de_visage_ou_yeux_dans_le_dos", False):
            vp.unlink(missing_ok=True)
            continue
        if role != "dos_180" and not verd.get("silhouette_coherente_sans_artefact", True):
            vp.unlink(missing_ok=True)
            continue
        if verd.get("ok") or (
            verd.get("meme_personnage_et_pose")
            and (
                (role == "dos_180" and verd.get("est_vue_dos_180") and verd.get("pas_de_visage_ou_yeux_dans_le_dos"))
                or (
                    role != "dos_180"
                    and verd.get("est_vue_profil")
                    and verd.get("volume_torse_museau_epais")
                    and verd.get("silhouette_coherente_sans_artefact", True)
                )
            )
        ):
            extra_views.append(str(vp))
        else:
            vp.unlink(missing_ok=True)

    # 5. Déchargement systématique Ollama + ComfyUI avant TRELLIS.2
    decharger_ollama_vram()
    liberer_comfyui_vram()

    return {
        "ok": len(extra_views) > 0,
        "face_3d_png": str(face_p),
        "extra_views": extra_views,
        "vram_avant_mvadapter_mib": vram_mib,
        "mvadapter": {k: v for k, v in (mv_res or {}).items() if k != "views"},
        "verdicts": verdicts,
        "enrichissements": enrichissements,
    }


# ── Ligne de commande : expliquer la consigne d'un run réel (CPU, aucun modèle appelé) ───────────────────────
def expliquer_consigne_run(run_dir: str | Path) -> dict[str, Any]:
    """Recompose, depuis le journal d'un run, la consigne historique et la consigne « identité par l'image ».

    Lit `journal/identite_verdicts.json` (anatomie VLM enregistrée par sujet) et `journal/audit.json`
    (`lecture_demande` : mouvement, animation). N'appelle aucun modèle : c'est une preuve de composition.
    « consigne_redescription_textuelle » = `_construire_prompt_face_canonique` du code ACTUEL (gabarits déjà
    corrigés : plus de « small nose flush with the face » ni de « natural smile » écrits par le gabarit) sur
    l'anatomie enregistrée : les fragments qui restent viennent du texte de l'analyse VLM lui-même.
    """
    import reference_identite

    racine = Path(run_dir)
    verdicts = json.loads((racine / "journal" / "identite_verdicts.json").read_text(encoding="utf-8"))
    audit = json.loads((racine / "journal" / "audit.json").read_text(encoding="utf-8"))
    lecture = next((e for e in audit if isinstance(e, dict) and e.get("stage") == "lecture_demande"), {}) or {}
    sujet_contrat = {"nom": lecture.get("sujet"), "mouvement": lecture.get("mouvement") or "",
                     "mouvement_en": lecture.get("mouvement_en") or ""}
    # Même règle `animer` que le pipeline (« auto » + mouvement = animé) : une seule loi, partagée.
    animation = reference_identite.animation_appliquee(lecture.get("animation"), [sujet_contrat])
    pose = reference_identite.pose_de_reference(sujet_contrat, animation=animation)
    sortie: dict[str, Any] = {"run": str(racine), "lecture_demande": lecture, "pose": pose, "sujets": {}}
    for entree in verdicts:
        for cle, sujet in (entree.get("sujets") or {}).items():
            anat = dict(sujet.get("anatomie") or {})
            dos = str(anat.get("exact_nombre_forme_appendices_dorsaux_en") or anat.get("appendices_medians_dos_en") or "")
            ancien_pos, ancien_neg = _construire_prompt_face_canonique(
                {**anat, "a_appendice_dorsal_saillant": anat.get("a_appendice_dorsal_saillant")}, 2, [])
            anat_corrige = {**anat, "a_appendice_dorsal_saillant": _has_salient_dorsal_appendage(dos)}
            nouveau_pos, nouveau_neg = _construire_prompt_identite_par_image(anat_corrige, 2, pose, [])
            # Fragments mesurés : ce que la consigne historique écrivait et que les ancres contredisent ou
            # que la demande exclut. Ils sont cherchés tels quels dans chaque consigne, sans interprétation.
            # « both arms angled » / « feet flat on the ground » : formule de bipède de la contre-preuve.
            fragments = ("nose flush", "smile", "A-pose", "cheeks/marks: none", "dorsal spine strictly has none",
                         "both arms angled", "feet flat on the ground")
            sortie["sujets"][cle] = {
                "verdict_face_enregistre": {k: (sujet.get("face_verdict") or {}).get(k)
                                            for k in ("ok", "meme_personnage", "score_criteres", "corrections_en")},
                "verdict_ecrit_par_le_pipeline": entree.get("verdict"),
                "dorsal_texte": dos,
                "dorsal_saillant_enregistre": anat.get("a_appendice_dorsal_saillant"),
                "dorsal_saillant_loi_corrigee": _has_salient_dorsal_appendage(dos),
                "consigne_redescription_textuelle": {"positif": ancien_pos, "negatif": ancien_neg,
                                        "fragments": {f: (f in ancien_pos) for f in fragments}},
                "consigne_identite_par_image": {"positif": nouveau_pos, "negatif": nouveau_neg,
                                                "fragments": {f: (f in nouveau_pos) for f in fragments}},
            }
    return sortie


def main(argv: list[str] | None = None) -> int:
    import argparse

    analyseur = argparse.ArgumentParser(description="Explique la consigne de référence d'un run réel "
                                                    "(historique contre identité par l'image), sans modèle")
    analyseur.add_argument("--run", required=True, help="dossier du run (contient journal/)")
    analyseur.add_argument("--sortie", required=True, help="fichier JSON de preuve à écrire")
    arguments = analyseur.parse_args(argv)
    resultat = expliquer_consigne_run(arguments.run)
    Path(arguments.sortie).parent.mkdir(parents=True, exist_ok=True)
    Path(arguments.sortie).write_text(json.dumps(resultat, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in resultat.items() if k != "sujets"} | {
        "sujets": {c: {"fragments_redescription_textuelle": s["consigne_redescription_textuelle"]["fragments"],
                       "fragments_identite_par_image": s["consigne_identite_par_image"]["fragments"],
                       "dorsal": [s["dorsal_saillant_enregistre"], s["dorsal_saillant_loi_corrigee"]]}
                   for c, s in resultat["sujets"].items()}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
