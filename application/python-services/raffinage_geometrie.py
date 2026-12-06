"""Porte de raffinage de forme, livraison par livraison : un candidat n'est adopté que si le juge mesuré le préfère.

Mesuré le 05/12/2026 sur trois sujets du banc (application/output/3d/juge/{ultrashape,direct3d_v3}/20261205/), à budget
de faces égal et sur les mêmes exigences :

- personnage : Direct3D-V3 ADOPTÉ (recouvrement de silhouette 0,926 → 0,959, modèle hors référence 5,9 % → 2,6 %,
  référence non couverte 1,73 % → 1,57 %, intérieur visible 0,22 % → 0,075 %) ; UltraShape refusé (référence non
  couverte 1,73 % → 2,16 %) ;
- fauteuil (vérité terrain) : les deux refusés (f@2 % 0,764 → 0,758 pour Direct3D-V3, → 0,661 pour UltraShape) ;
- buste de lion : Direct3D-V3 tient l'auto-intersection et la paroi mince que l'original manque.

Aucun raffineur ne gagne partout. Le 06/12/2026, avec le juge actuel (relief compris), Direct3D-V3 est refusé sur
les trois sujets (lion, fauteuil, personnage atlas_8k) : il n'y a plus de moteur par défaut, ses poids sont retirés
du poste (recette de réinstallation : docs/chantiers/module_3d/RESTE_A_FAIRE.md) et la porte ne tourne que si
`AURORA_RAFFINAGE_MOTEURS` nomme un moteur (direct3d_v3, ultrashape, hi3d). `AURORA_RAFFINAGE_FORME=0` coupe la porte. Hi3D v1.0 (Sparc3D,
Hi3D Open License 1.0, `hi3d_moteur.py`, environnement `envs/hi3d`) est enregistré sous « hi3d » : candidat
seulement sur demande (`AURORA_RAFFINAGE_MOTEURS=direct3d_v3,hi3d`) tant qu'aucune livraison ne l'a fait adopter.

Étapes, chacune rendue dans le rapport avec son motif quand elle n'aboutit pas (jamais avalée) :
1. le moteur régénère la surface depuis le maillage livré et la référence détourée (environnement à part) ;
2. le candidat est ramené au nombre de faces du maillage livré (`raffinage_ultrashape.ramener_au_budget`) ;
3. si le maillage livré porte une texture, elle est cuite sur le candidat (`transfert_texture`) : la comparaison
   porte sur deux fichiers livrables, texture comprise ;
4. le juge mesure l'original et le candidat sur les mêmes exigences et le même état des seuils
   (`raffinage_ultrashape.epreuve`) ; seul un candidat adopté remplace le maillage.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

SCHEMA = "aurora.raffinage-geometrie.v1"
BASE = Path.home() / ".local" / "share" / "auroraia"
D3_RACINE = Path(os.environ.get("AURORA_DIRECT3D_ROOT", str(BASE / "external" / "Direct3D-V3"))).expanduser()
D3_PYTHON = Path(os.environ.get("AURORA_DIRECT3D_PYTHON", str(BASE / "envs" / "direct3d_v3" / "bin" / "python"))
                 ).expanduser()
D3_MOTEUR = Path(__file__).resolve().parent / "direct3d_moteur.py"
D3_DEPOT = "wushuang98/Direct3D-V3"
# Mesuré le 05/12/2026 (RTX 5070 Ti, cascade 512 → 1024) : 157 s à 548 s selon le sujet ; le délai couvre aussi
# l'attente d'une carte occupée par un autre travail.
D3_DELAI_S = 5400.0
D3_ATTENTE_CARTE_S = 3600.0
# Aucun moteur par défaut (06/12/2026) : avec le juge actuel (relief compris), Direct3D-V3 est refusé sur les trois
# sujets mesurés — buste de lion (05/12), fauteuil (06/12, deux fois), personnage atlas_8k (06/12 : ΔE 7,82 → 7,93,
# hors référence 0,0422 → 0,0471, recouvrement 0,9457 → 0,9430, structure 0,620 → 0,600). Un moteur refusé partout
# n'est pas lancé d'office (et ses poids sont retirés du poste) ; un moteur s'ajoute par AURORA_RAFFINAGE_MOTEURS.
MOTEURS_PAR_DEFAUT: tuple[str, ...] = ()


def poids_direct3d() -> Path | None:
    """Dossier local des poids (aucun téléchargement) : variable d'environnement, puis cache du Hub."""
    env = os.environ.get("AURORA_DIRECT3D_MODELE", "").strip()
    if env:
        return Path(env).expanduser() if (Path(env).expanduser() / "config.json").is_file() else None
    cache = Path(os.environ.get("HF_HUB_CACHE", str(Path.home() / ".cache" / "huggingface" / "hub")))
    instantanes = sorted(p.parent for p in (cache / ("models--" + D3_DEPOT.replace("/", "--")) / "snapshots").glob(
        "*/config.json"))
    return instantanes[-1] if instantanes else None


def disponibilite_direct3d() -> dict[str, Any]:
    manques = []
    if not (D3_RACINE / "direct3d").is_dir():
        manques.append("code Direct3D-V3 absent (%s)" % D3_RACINE)
    if not D3_PYTHON.is_file():
        manques.append("environnement à part absent (%s)" % D3_PYTHON)
    if poids_direct3d() is None:
        manques.append("poids %s absents du cache local" % D3_DEPOT)
    return {"pret": not manques, "manques": manques}


def raffiner_direct3d(maillage: str | Path, image: str | Path, dossier: str | Path, *, delai_s: float = D3_DELAI_S,
                      attente_carte_s: float = D3_ATTENTE_CARTE_S,
                      lanceur: Callable[..., subprocess.CompletedProcess] | None = None) -> dict[str, Any]:
    """Lance `direct3d_moteur.py` ; écrit `dossier/raffine.glb`, `moteur.json`, `moteur.log`. Même contrat que
    `raffinage_ultrashape.raffiner` : {"ok", "candidat", "moteur", "motif", "duree_s"}."""
    debut = time.monotonic()
    maillage, image, dossier = Path(maillage), Path(image), Path(dossier)
    rapport: dict[str, Any] = {"ok": False, "candidat": None, "moteur_nom": "direct3d_v3"}
    etat = disponibilite_direct3d()
    if not etat["pret"]:
        rapport["motif"] = "Direct3D-V3 indisponible : " + " ; ".join(etat["manques"])
        return rapport
    if not maillage.is_file() or not image.is_file():
        rapport["motif"] = "maillage ou image introuvable"
        return rapport
    dossier.mkdir(parents=True, exist_ok=True)
    candidat, json_moteur = dossier / "raffine.glb", dossier / "moteur.json"
    for ancien in (candidat, json_moteur):
        ancien.unlink(missing_ok=True)
    commande = [str(D3_PYTHON), "-u", str(D3_MOTEUR), "--racine", str(D3_RACINE), "--modele", str(poids_direct3d()),
                "--image", str(image.resolve()), "--mesh", str(maillage.resolve()), "--sortie", str(candidat),
                "--rapport", str(json_moteur), "--attente-carte-s", str(int(attente_carte_s))]
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONNOUSERSITE": "1"}
    lancer = lanceur or subprocess.run
    with (dossier / "moteur.log").open("w", encoding="utf-8") as journal:
        try:
            fin = lancer(commande, cwd=str(D3_RACINE), env=env, stdout=journal, stderr=subprocess.STDOUT,
                         timeout=delai_s, check=False)
        except subprocess.TimeoutExpired:
            rapport.update({"motif": "Direct3D-V3 hors délai (%.0f s)" % delai_s,
                            "duree_s": round(time.monotonic() - debut, 1)})
            return rapport
    moteur = json.loads(json_moteur.read_text(encoding="utf-8")) if json_moteur.is_file() else None
    rapport.update({"moteur": moteur, "duree_s": round(time.monotonic() - debut, 1)})
    if fin.returncode != 0 or not (moteur or {}).get("ok") or not candidat.is_file() or candidat.stat().st_size == 0:
        rapport["motif"] = "moteur en échec (code %s) : %s" % (fin.returncode, (moteur or {}).get(
            "motif", "aucun rapport du moteur"))
        return rapport
    rapport.update({"ok": True, "candidat": str(candidat)})
    return rapport


HI_RACINE = Path(os.environ.get("AURORA_HI3D_ROOT", str(BASE / "external" / "Hi3Dv1.0"))).expanduser()
HI_PYTHON = Path(os.environ.get("AURORA_HI3D_PYTHON", str(BASE / "envs" / "hi3d" / "bin" / "python"))).expanduser()
HI_MOTEUR = Path(__file__).resolve().parent / "hi3d_moteur.py"
HI_DEPOT = "hi3d-official/Hi3Dv1.0"
# Fichiers qu'exige le chargeur de Hi3D pour un dossier local (sparc3d/pipelines/loader.py, _REQUIRED_FILES).
HI_FICHIERS = ("model_index.json", "scheduler/scheduler_config.json", "vae/config.json", "vae/model.safetensors",
               "transformer_512/config.json", "transformer_512/model.safetensors", "transformer_1024/config.json",
               "transformer_1024/model.safetensors")
# Encodeurs du conditionnement, chargés à part depuis le cache du Hub (sparc3d/models/conditioners/image.py).
HI_ENCODEURS = ("facebook/dinov2-large", "openai/clip-vit-large-patch14")
# Aucune exécution sur la carte n'est encore mesurée : délais de Direct3D-V3 en attendant la première mesure.
HI_DELAI_S = D3_DELAI_S
HI_ATTENTE_CARTE_S = D3_ATTENTE_CARTE_S


def _instantane(depot: str, fichiers: tuple[str, ...]) -> Path | None:
    """Dernier instantané du cache local du Hub qui porte tous `fichiers` (aucun téléchargement)."""
    cache = Path(os.environ.get("HF_HUB_CACHE", str(Path.home() / ".cache" / "huggingface" / "hub")))
    instantanes = sorted(p for p in (cache / ("models--" + depot.replace("/", "--")) / "snapshots").glob("*")
                         if all((p / f).is_file() for f in fichiers))
    return instantanes[-1] if instantanes else None


def poids_hi3d() -> Path | None:
    """Dossier local complet des poids de Hi3D v1.0 : variable d'environnement, puis cache du Hub."""
    env = os.environ.get("AURORA_HI3D_MODELE", "").strip()
    if env:
        p = Path(env).expanduser()
        return p if all((p / f).is_file() for f in HI_FICHIERS) else None
    return _instantane(HI_DEPOT, HI_FICHIERS)


def resolution_hi3d() -> int:
    """Résolution d'extraction demandée à Hi3D (512, 1024 ou 1536) : `AURORA_HI3D_RESOLUTION`, sinon la plus haute
    que le code accepte."""
    brut = os.environ.get("AURORA_HI3D_RESOLUTION", "").strip()
    return int(brut) if brut in ("512", "1024", "1536") else 1536


def disponibilite_hi3d() -> dict[str, Any]:
    manques = []
    if not (HI_RACINE / "sparc3d").is_dir():
        manques.append("code Hi3D v1.0 absent (%s)" % HI_RACINE)
    if not HI_PYTHON.is_file():
        manques.append("environnement à part absent (%s)" % HI_PYTHON)
    if poids_hi3d() is None:
        manques.append("poids %s absents ou incomplets dans le cache local" % HI_DEPOT)
    for depot in HI_ENCODEURS:
        if _instantane(depot, ("config.json", "model.safetensors")) is None:
            manques.append("encodeur %s absent du cache local" % depot)
    return {"pret": not manques, "manques": manques}


def raffiner_hi3d(maillage: str | Path, image: str | Path, dossier: str | Path, *, delai_s: float = HI_DELAI_S,
                  attente_carte_s: float = HI_ATTENTE_CARTE_S, resolution: int | None = None,
                  lanceur: Callable[..., subprocess.CompletedProcess] | None = None) -> dict[str, Any]:
    """Lance `hi3d_moteur.py` ; écrit `dossier/raffine.glb`, `moteur.json`, `moteur.log`. Même contrat que
    `raffiner_direct3d` : {"ok", "candidat", "moteur", "motif", "duree_s"}."""
    debut = time.monotonic()
    maillage, image, dossier = Path(maillage), Path(image), Path(dossier)
    rapport: dict[str, Any] = {"ok": False, "candidat": None, "moteur_nom": "hi3d"}
    etat = disponibilite_hi3d()
    if not etat["pret"]:
        rapport["motif"] = "Hi3D v1.0 indisponible : " + " ; ".join(etat["manques"])
        return rapport
    if not maillage.is_file() or not image.is_file():
        rapport["motif"] = "maillage ou image introuvable"
        return rapport
    dossier.mkdir(parents=True, exist_ok=True)
    candidat, json_moteur = dossier / "raffine.glb", dossier / "moteur.json"
    for ancien in (candidat, json_moteur):
        ancien.unlink(missing_ok=True)
    commande = [str(HI_PYTHON), "-u", str(HI_MOTEUR), "--racine", str(HI_RACINE), "--modele", str(poids_hi3d()),
                "--image", str(image.resolve()), "--mesh", str(maillage.resolve()), "--sortie", str(candidat),
                "--rapport", str(json_moteur), "--attente-carte-s", str(int(attente_carte_s)),
                "--resolution", str(resolution or resolution_hi3d())]
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONNOUSERSITE": "1"}
    lancer = lanceur or subprocess.run
    with (dossier / "moteur.log").open("w", encoding="utf-8") as journal:
        try:
            fin = lancer(commande, cwd=str(HI_RACINE), env=env, stdout=journal, stderr=subprocess.STDOUT,
                         timeout=delai_s, check=False)
        except subprocess.TimeoutExpired:
            rapport.update({"motif": "Hi3D v1.0 hors délai (%.0f s)" % delai_s,
                            "duree_s": round(time.monotonic() - debut, 1)})
            return rapport
    moteur = json.loads(json_moteur.read_text(encoding="utf-8")) if json_moteur.is_file() else None
    rapport.update({"moteur": moteur, "duree_s": round(time.monotonic() - debut, 1)})
    if fin.returncode != 0 or not (moteur or {}).get("ok") or not candidat.is_file() or candidat.stat().st_size == 0:
        rapport["motif"] = "moteur en échec (code %s) : %s" % (fin.returncode, (moteur or {}).get(
            "motif", "aucun rapport du moteur"))
        return rapport
    rapport.update({"ok": True, "candidat": str(candidat)})
    return rapport


def _raffiner_ultrashape(maillage, image, dossier, **_):
    import raffinage_ultrashape as ru

    r = ru.raffiner(maillage, image, dossier)
    r["moteur_nom"] = "ultrashape"
    return r


RAFFINEURS: dict[str, Callable[..., dict[str, Any]]] = {"direct3d_v3": raffiner_direct3d,
                                                         "ultrashape": _raffiner_ultrashape,
                                                         "hi3d": raffiner_hi3d}


def moteurs_demandes() -> tuple[str, ...]:
    brut = os.environ.get("AURORA_RAFFINAGE_MOTEURS", "").strip()
    if not brut:
        return MOTEURS_PAR_DEFAUT
    return tuple(m.strip() for m in brut.split(",") if m.strip())


def active() -> bool:
    return os.environ.get("AURORA_RAFFINAGE_FORME", "1") != "0"


def faces_de(chemin: str | Path) -> int:
    from glb_monde import lire_sommets_faces

    return int(len(lire_sommets_faces(chemin)[1]))


def recaler_sur(original: str | Path, candidat: str | Path) -> dict[str, Any]:
    """Remet le candidat à la taille et à la place de l'original : homothétie uniforme qui égale la plus grande
    dimension de leurs boîtes, puis translation qui confond leurs centres. Le raffinage régénère le détail de la
    surface ; la taille et la place du sujet sont fixées en amont (cote de la demande, pose au sol) et le moteur ne
    les rend qu'à sa grille près (buste de lion, Direct3D-V3, 05/12/2026 : hauteur 0,150 → 0,1494 m, refusé sur
    l'échelle seule). La forme n'est pas touchée : seules la taille et la place le sont, et l'écart corrigé est
    rendu."""
    import numpy as np
    import trimesh

    from glb_monde import lire_sommets_faces

    vo, _ = lire_sommets_faces(original)
    vc, fc = lire_sommets_faces(candidat)
    lo, ho, lc, hc = vo.min(0), vo.max(0), vc.min(0), vc.max(0)
    axe = int(np.argmax(ho - lo))
    facteur = float((ho - lo)[axe] / max((hc - lc)[axe], 1e-30))
    v = (vc - (lc + hc) / 2) * facteur + (lo + ho) / 2
    sortie = trimesh.Trimesh(v, fc, process=False)
    scene = trimesh.load(str(candidat), process=False)
    geometries = list(getattr(scene, "geometry", {}).values()) or [scene]
    sortie.visual = geometries[0].visual if len(geometries) == 1 else sortie.visual
    sortie.export(str(candidat))
    return {"facteur": round(facteur, 6), "decalage_centre": [round(float(x), 6) for x in
                                                              ((lo + ho) / 2 - (lc + hc) / 2 * facteur)]}


def _gain(epreuve: dict[str, Any]) -> float:
    """Somme des progrès relatifs des mesures qui progressent : départage deux candidats adoptés."""
    total = 0.0
    for l in epreuve.get("controles") or []:
        if l.get("evolution") != "progres":
            continue
        try:
            a, b = float(l["avant"]), float(l["apres"])
        except (TypeError, ValueError, KeyError):
            continue
        total += abs(b - a) / max(abs(a), 1e-9)
    return total


VERROU_CARTE_ATTENTE_S = 7200.0


class carte_reservee:
    """Verrou partagé de la carte graphique (`AURORA_VERROU_CARTE` : chemin d'un fichier `flock` commun aux chantiers
    qui se partagent la carte), pris SEULEMENT autour d'une étape qui tourne sur la carte et rendu dès sa fin.
    Mesuré le 05/12/2026 : une porte qui gardait le verrou pendant tout son passage tenait la carte réservée près
    d'une heure pendant le dépliage UV du report de texture, qui tourne sur le processeur. Sans variable, rien n'est
    pris (le pont a sa propre réservation). Rend la durée d'attente en secondes (None sans verrou) ; une attente
    au-delà de `AURORA_VERROU_CARTE_ATTENTE_S` lève TimeoutError."""

    def __init__(self, chemin: str | None = None):
        self.chemin = chemin if chemin is not None else os.environ.get("AURORA_VERROU_CARTE")
        self.flux = None

    def __enter__(self):
        if not self.chemin:
            return None
        import fcntl
        limite = float(os.environ.get("AURORA_VERROU_CARTE_ATTENTE_S", VERROU_CARTE_ATTENTE_S))
        self.flux = open(self.chemin, "a+")
        debut = time.monotonic()
        while True:
            try:
                fcntl.flock(self.flux.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return round(time.monotonic() - debut, 1)
            except BlockingIOError:
                if time.monotonic() - debut > limite:
                    self.flux.close()
                    self.flux = None
                    raise TimeoutError("verrou de la carte non obtenu en %.0f s (%s)" % (limite, self.chemin))
                time.sleep(5)

    def __exit__(self, *exc):
        if self.flux is not None:
            import fcntl
            fcntl.flock(self.flux.fileno(), fcntl.LOCK_UN)
            self.flux.close()
            self.flux = None
        return False


EXIGENCE_TOUJOURS_MESUREE = "fidelite_reference"


class _etape:
    """Étape de la porte relevée en mémoire (`memoire_etapes.releve`) : le pic de l'arbre de processus (Blender et
    ses enfants compris) est rangé dans `releves` et dit au journal, même quand l'étape lève. Pourquoi : la porte du
    personnage du banc 20261128_nuit a été tuée par le noyau le 06/12/2026 sans que rien ne dise quelle étape tenait
    la mémoire."""

    def __init__(self, releves: list[dict[str, Any]], nom: str, apres: Callable[[], Any] | None = None):
        import memoire_etapes

        self.releves, self.r, self.apres = releves, memoire_etapes.releve(nom), apres

    def __enter__(self):
        self.r.__enter__()
        return self.r

    def __exit__(self, *exc):
        self.r.__exit__(*exc)
        self.releves.append(self.r.rapport())
        print(self.r.ligne(), flush=True)
        if self.apres is not None:
            self.apres()
        return False


def porte(maillage: str | Path, image: str | Path | None, exigences: list[str], contexte: dict[str, Any],
          dossier: str | Path, *, moteurs: tuple[str, ...] | None = None,
          raffineurs: dict[str, Callable[..., dict[str, Any]]] | None = None,
          transferer: Callable[..., dict[str, Any]] | None = None,
          juger: Callable[..., dict[str, Any]] | None = None,
          ramener: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """Rend {"adopte", "maillage", "moteur", "candidats", "motif"} et écrit `dossier/porte.json`. `maillage` est le
    fichier à livrer : le candidat adopté, sinon l'original inchangé. Les paramètres nommés remplacent les étapes
    (tests)."""
    import raffinage_ultrashape as ru

    dossier = Path(dossier)
    rapport: dict[str, Any] = {"schema": SCHEMA, "adopte": False, "maillage": str(maillage), "moteur": None,
                               "candidats": [], "original": str(maillage)}

    def ecrire() -> None:
        # Écrit aussi après chaque étape relevée : si le noyau tue la porte, porte.json garde les étapes finies.
        dossier.mkdir(parents=True, exist_ok=True)
        (dossier / "porte.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1, default=str),
                                            encoding="utf-8")

    def fin(motif: str | None = None) -> dict[str, Any]:
        if motif:
            rapport["motif"] = motif
        ecrire()
        return rapport

    if not active():
        return fin("porte coupée (AURORA_RAFFINAGE_FORME=0)")
    if not image or not Path(image).is_file():
        return fin("aucune référence détourée : le moteur et la fidélité ont besoin de la silhouette")
    # Chaque moteur redessine la forme d'après la référence : l'épreuve mesure donc toujours la fidélité à cette
    # référence, que la demande l'exige ou non. Mesuré le 05/12/2026 sur le buste de lion (demande « sculpture
    # imprimable », sans exigence de fidélité) : UltraShape adopté sur les seules mesures d'impression (solide 0 → 1,
    # auto-intersections 9,3 → 0,2) alors que la planche f3d montre une surface granuleuse, un socle lisse grêlé et un
    # visage moins net — rien de la référence ne l'avait mesuré.
    exigences = list(dict.fromkeys([*exigences, EXIGENCE_TOUJOURS_MESUREE]))
    rapport["exigences"] = exigences
    # …et la mesure de fidélité lit la référence dans le contexte : la référence détourée de la porte y est mise
    # quand le contexte n'en porte pas (sans elle, l'instrument de fidélité ne mesure rien).
    contexte = {**contexte, "reference": contexte.get("reference") or str(image)}
    raffineurs = raffineurs or RAFFINEURS
    transferer = transferer or __import__("transfert_texture").transferer
    juger = juger or ru.epreuve
    ramener = ramener or ru.ramener_au_budget
    texture = not ru.geometrie_sans_albedo(maillage)
    budget = faces_de(maillage)
    rapport.update({"budget_faces": budget, "texture_reportee": texture})
    meilleur: tuple[float, dict[str, Any]] | None = None
    for nom in moteurs or moteurs_demandes():
        ligne: dict[str, Any] = {"moteur": nom, "adopte": False}
        rapport["candidats"].append(ligne)
        if nom not in raffineurs:
            ligne["motif"] = "moteur inconnu"
            continue
        ici = dossier / nom
        memoire = ligne["memoire"] = []
        try:
            with carte_reservee() as attente, _etape(memoire, nom + ":moteur", ecrire):
                r = raffineurs[nom](maillage, image, ici / "moteur")
        except TimeoutError as exc:
            ligne["motif"] = str(exc)
            continue
        ligne["attente_verrou_carte_s"] = attente
        ligne["raffinage"] = {k: r.get(k) for k in ("ok", "candidat", "motif", "duree_s")}
        if not r.get("ok"):
            ligne["motif"] = r.get("motif") or "moteur en échec"
            continue
        try:
            with _etape(memoire, nom + ":budget", ecrire):
                b = ramener(r["candidat"], budget, ici / "budget.glb",
                            materiau=None if texture else ru.materiau_sans_texture(maillage))
        except Exception as exc:  # noqa: BLE001 — rendue, jamais avalée
            b = {"ok": False, "motif": repr(exc)}
        ligne["budget"] = b
        if not b.get("ok"):
            ligne["motif"] = "décimation au budget en échec : %s" % b.get("motif")
            continue
        candidat = ici / "budget.glb"
        try:
            with _etape(memoire, nom + ":recalage", ecrire):
                ligne["recalage"] = recaler_sur(maillage, candidat)
        except Exception as exc:  # noqa: BLE001
            ligne["motif"] = "recalage sur l'original en échec : %r" % (exc,)
            continue
        if texture:
            with _etape(memoire, nom + ":transfert_texture", ecrire):
                t = transferer(maillage, candidat, ici / "candidat.glb")
            ligne["transfert_texture"] = {k: v for k, v in t.items() if k != "motif"} | (
                {"motif": t.get("motif")} if not t.get("ok") else {})
            if not t.get("ok"):
                ligne["motif"] = "texture non reportée sur le candidat : %s" % (t.get("motif") or "")[-300:]
                continue
            candidat = ici / "candidat.glb"
        try:
            with _etape(memoire, nom + ":juge", ecrire):
                e = juger(maillage, candidat, list(exigences), dict(contexte), ici / "epreuve")
        except Exception as exc:  # noqa: BLE001
            ligne["motif"] = "panne du juge : %r" % (exc,)
            continue
        ligne.update({"adopte": bool(e.get("adopte")), "raisons": e.get("raisons"), "candidat": str(candidat),
                      "controles": [{k: c.get(k) for k in ("cle", "avant", "apres", "evolution")}
                                    for c in e.get("controles") or []]})
        if e.get("adopte"):
            g = _gain(e)
            ligne["gain"] = round(g, 6)
            if meilleur is None or g > meilleur[0]:
                meilleur = (g, ligne)
    if meilleur is None:
        return fin("aucun candidat adopté par le juge : le maillage livré reste l'original")
    rapport.update({"adopte": True, "maillage": meilleur[1]["candidat"], "moteur": meilleur[1]["moteur"]})
    return fin()


def raffineurs_rejoues(ancienne_sortie: str | Path) -> dict[str, Callable[..., dict[str, Any]]]:
    """Raffineurs qui reprennent la surface déjà produite par chaque moteur dans une porte antérieure
    (`ancienne_sortie/<moteur>/moteur/raffine.glb` et `moteur.json`), recopiée dans le nouveau dossier : les étapes
    qui suivent (budget, recalage, report de texture, juge) se rejouent sur la même entrée, sans repasser une heure
    sur la carte. L'ancienne sortie n'est jamais modifiée ; un moteur sans surface antérieure rend son motif."""
    import shutil

    ancienne_sortie = Path(ancienne_sortie)

    def rejouer(nom: str) -> Callable[..., dict[str, Any]]:
        def raffiner(maillage, image, dossier, **_):
            source = ancienne_sortie / nom / "moteur"
            json_moteur = source / "moteur.json"
            moteur = json.loads(json_moteur.read_text(encoding="utf-8")) if json_moteur.is_file() else None
            if not (moteur or {}).get("ok") or not (source / "raffine.glb").is_file():
                return {"ok": False, "candidat": None, "moteur_nom": nom,
                        "motif": "aucune surface antérieure réussie dans %s" % source}
            dossier = Path(dossier)
            dossier.mkdir(parents=True, exist_ok=True)
            for f in ("raffine.glb", "moteur.json", "moteur.log"):
                if (source / f).is_file():
                    (dossier / f).unlink(missing_ok=True)
                    try:
                        # Lien dur : la surface (155 Mo sur le personnage) n'est pas dupliquée sur le disque, et
                        # aucune étape de la porte ne réécrit raffine.glb.
                        os.link(source / f, dossier / f)
                    except OSError:
                        shutil.copy2(source / f, dossier / f)
            return {"ok": True, "candidat": str(dossier / "raffine.glb"), "moteur_nom": nom, "moteur": moteur,
                    "duree_s": moteur.get("duree_s"), "rejoue_depuis": str(source)}
        return raffiner

    return {nom: rejouer(nom) for nom in RAFFINEURS}


def porte_sur_un_run_du_banc(run: str | Path, sortie: str | Path, *, depuis: str | Path | None = None
                             ) -> dict[str, Any]:
    """La porte rejouée sur un run livré du banc (`application/output/3d/banc/<vague>/<cas>`), comme le pipeline la
    pose (`aurora_3d_pipeline._raffiner_la_forme`) : maillage `modele/modele_couleurs.glb`, référence
    `reference/face.png` détourée dans `sortie` si elle ne l'est pas (`juge_livraison.reference_detouree`),
    exigences du juge de livraison sur le fichier statique. Écrit `sortie/porte.json` et les planches f3d
    `sortie/apercus/` du fichier d'origine (« avant ») et du fichier rendu (« apres »). Le run n'est jamais modifié.
    Sous le verrou des calculs lourds (`scripts/verrou_lourd.sh`), laisser `AURORA_VERROU_CARTE` vide : le verrou est
    déjà tenu pour toute la porte. `depuis` : dossier d'une porte antérieure sur le même run dont la surface de chaque
    moteur est reprise (`raffineurs_rejoues`)."""
    import juge_livraison
    from monde.rendu import rendre_vues

    run, sortie = Path(run), Path(sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    maillage = run / "modele" / "modele_couleurs.glb"
    deja = run / "reference" / "face_detouree.png"
    if deja.is_file():
        detouree, motif = str(deja), None
    else:
        detouree, motif = juge_livraison.reference_detouree(
            str(run / "reference" / "face.png") if (run / "reference" / "face.png").is_file() else None,
            sortie / "reference_detouree.png")
    planches: list[dict[str, Any]] = []
    with _etape(planches, "planche_avant"):
        avant = rendre_vues(maillage, sortie / "apercus", prefixe="avant", vues=("face", "gauche", "dos", "droite"))
    print("avant", json.dumps({k: avant.get(k) for k in ("ok", "planche")}, ensure_ascii=False), flush=True)
    from aurora_3d_pipeline import _a_de_la_couleur
    exigences, contexte = juge_livraison.exigences_de_la_demande(
        sujet_unique=True, forme_attendue="volume", texture=_a_de_la_couleur(str(maillage)), reference=detouree,
        fichier_anime=False)
    raffineurs = raffineurs_rejoues(depuis) if depuis else None
    r = porte(maillage, detouree, exigences, contexte, sortie, raffineurs=raffineurs) if not motif else {
        "adopte": False, "maillage": str(maillage), "moteur": None, "motif": motif, "candidats": []}
    with _etape(planches, "planche_apres"):
        apres = rendre_vues(r["maillage"], sortie / "apercus", prefixe="apres", vues=("face", "gauche", "dos",
                                                                                        "droite"))
    if (sortie / "porte.json").is_file():
        rapport_ecrit = json.loads((sortie / "porte.json").read_text(encoding="utf-8"))
        rapport_ecrit["memoire_planches"] = planches
        (sortie / "porte.json").write_text(json.dumps(rapport_ecrit, ensure_ascii=False, indent=1, default=str),
                                           encoding="utf-8")
    print("apres", json.dumps({k: apres.get(k) for k in ("ok", "planche")}, ensure_ascii=False), flush=True)
    print(json.dumps({k: r.get(k) for k in ("adopte", "moteur", "maillage", "motif")}, ensure_ascii=False), flush=True)
    return r


if __name__ == "__main__":
    import argparse

    _a = argparse.ArgumentParser(description="Porte de raffinage de forme rejouée sur un run du banc")
    _a.add_argument("run")
    _a.add_argument("sortie")
    _a.add_argument("--depuis", default=None, help="porte antérieure dont la surface de chaque moteur est reprise")
    _r = _a.parse_args()
    porte_sur_un_run_du_banc(_r.run, _r.sortie, depuis=_r.depuis)
