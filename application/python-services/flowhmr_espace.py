#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flowhmr_espace — extracteur vidéo → 22 articulations par FlowHMR, interchangeable avec GVHMR dans video_mouvement.

FlowHMR (Wang et al., arXiv 2610.03691, Apache-2.0) : modèle génératif (flow matching, 0,46 G paramètres) post-entraîné
par GRPO avec la récompense du contrôleur physique PHC+ — il vise un mouvement physiquement plausible (moins de
pénétration du sol, de glissement et de tremblement) là où GVHMR régresse les paramètres SMPL-X image par image.

Pourquoi par son Espace Hugging Face (06/12/2026) : l'installation locale exige deux accès que seul le titulaire du
compte peut obtenir — SAM 3D Body (dépôt facebook/sam-3d-body-dinov3, à accès restreint : 403 mesuré avec le jeton
du poste) et le modèle SMPL-H (inscription MANO, absent du disque). L'Espace officiel des auteurs (fafsaf1/FlowHMR,
ZeroGPU, gratuit) fait tourner le point de contrôle recommandé `flowhmr_latest` avec ces deux pièces. Il rend le
maillage SMPL-H posé (6 890 sommets, Y vers le haut, 30 images/s, coordonnées du monde) ; les 24 articulations sont
régressées par le régresseur public de SMPL (même topologie que SMPL-H : `smpl_neutral_J_regressor.pt` de GVHMR) et
les 22 premières suivent l'ordre de SMPL, celui de HumanML3D — le même contrat que `extraire_gvhmr`.

Quand l'installation locale existe (variable AURORA_FLOWHMR_HOME avec ses poids), elle reste à brancher : l'Espace
est la seule voie disponible aujourd'hui, et une panne de l'Espace est rapportée (motif), jamais avalée.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import numpy as np

ESPACE = os.environ.get("AURORA_FLOWHMR_ESPACE", "fafsaf1/FlowHMR")
REGRESSEUR = Path(os.environ.get("AURORA_SMPL_J_REGRESSEUR") or Path.home() / ".local" / "share" / "auroraia"
                  / "external" / "GVHMR" / "hmr4d" / "utils" / "body_model" / "smpl_neutral_J_regressor.pt")
SOMMETS_SMPL = 6890
CADENCE_FLOWHMR = 30.0      # images/s : l'Espace ramène toute vidéo à 30 images/s (runtime.prepare)
IMAGES_MAX = 900            # plafond de l'Espace (30 s à 30 images/s)


def _regresseur() -> np.ndarray:
    import torch
    r = torch.load(str(REGRESSEUR), map_location="cpu", weights_only=False)
    r = r.to_dense() if hasattr(r, "to_dense") else torch.as_tensor(r)
    r = np.asarray(r, dtype=np.float64)
    if r.shape[1] != SOMMETS_SMPL:
        raise ValueError("régresseur inattendu %s (attendu (24, %d))" % (r.shape, SOMMETS_SMPL))
    return r


def _valeur(x: Any) -> Any:
    """Une sortie gradio peut arriver nue ou enveloppée dans une mise à jour {"visible": …, "value": …}."""
    return x.get("value") if isinstance(x, dict) and "value" in x and "chunk_urls" not in x else x


def sujet_principal(resultat: Any, recuperer: Any = None) -> dict[str, Any] | None:
    """Dans une réponse « plusieurs personnes » de l'Espace, la valeur à rendre dans person_index pour le sujet filmé :
    celui dont la vignette a la plus grande surface. None si la réponse ne contient pas de galerie lisible.

    `recuperer(chemin)` rapatrie une vignette restée sur le serveur de l'Espace (chemin /tmp/gradio/… absent ici)."""
    galerie = next((_valeur(x) for x in resultat if isinstance(_valeur(x), list) and _valeur(x)
                    and isinstance(_valeur(x)[0], dict) and "image" in _valeur(x)[0]), None)
    if not galerie:
        return None
    from PIL import Image
    surfaces = []
    for k, element in enumerate(galerie):
        chemin = element.get("image")
        chemin = chemin.get("path") if isinstance(chemin, dict) else chemin
        if chemin and not Path(chemin).is_file() and recuperer is not None:
            try:
                chemin = recuperer(chemin)
            except Exception:  # noqa: BLE001 - vignette non rapatriée : elle ne peut pas être retenue
                continue
        try:
            with Image.open(chemin) as im:
                surfaces.append((im.size[0] * im.size[1], k, element.get("caption")))
        except Exception:  # noqa: BLE001 - une vignette illisible ne peut pas être le sujet retenu
            continue
    if not surfaces:
        return None
    surface, k, legende = max(surfaces)
    # La liste déroulante de l'Espace porte les légendes de la galerie (« Person k ») ; à défaut, l'indice.
    menu = next((x for x in resultat if isinstance(x, dict) and "choices" in x), None)
    valeurs = [c[1] if isinstance(c, (list, tuple)) else c for c in (menu or {}).get("choices", [])]
    valeur = valeurs[k] if k < len(valeurs) else (legende if legende is not None else k)
    secondes = sorted((s for s, _, _ in surfaces), reverse=True)
    return {"valeur": valeur, "indice": k, "surface_px": surface, "personnes": len(galerie),
            "rapport_au_suivant": round(surface / secondes[1], 2) if len(secondes) > 1 else None,
            "motif": "plus grande vignette sur %d" % len(galerie)}


def _telecharger(client: Any, url: str, cible: Path) -> Path:
    import httpx
    base = client.src.rstrip("/")
    lien = url if url.startswith("http") else base + url
    entetes = {"Authorization": "Bearer %s" % client.token} if getattr(client, "token", None) else {}
    with httpx.stream("GET", lien, headers=entetes, timeout=300.0, follow_redirects=True) as r:
        r.raise_for_status()
        with open(cible, "wb") as f:
            for morceau in r.iter_bytes():
                f.write(morceau)
    return cible


def extraire_flowhmr(video: str | Path, dossier: str | Path, *, appareil: str = "cpu", camera: str = "statique",
                     cadence: float = CADENCE_FLOWHMR, controle: bool = False, essais: int = 3,
                     personne: Any = None, **_: Any) -> dict[str, Any]:
    """Même contrat que video_mouvement.extraire_gvhmr : {ok, articulations (T,22,3) monde Y haut, cadence, …}.

    `camera` : « statique » saute l'estimation de caméra (option de l'Espace) ; toute autre valeur l'active (VGGT).
    `appareil` est sans objet (le calcul tourne sur la carte de l'Espace)."""
    from gradio_client import Client, handle_file

    dossier = Path(dossier)
    sortie = dossier / "flowhmr"
    sortie.mkdir(parents=True, exist_ok=True)
    journal: list[str] = []
    t0 = time.time()
    if not REGRESSEUR.is_file():
        return {"ok": False, "motif": "régresseur SMPL absent : %s" % REGRESSEUR}
    dernier = None
    for essai in range(1, essais + 1):
        try:
            # jeton du compte Hugging Face du poste : son quota ZeroGPU, et non le quota anonyme (épuisé en un appel)
            from huggingface_hub import get_token
            client = Client(ESPACE, verbose=False, token=get_token())
            # signature de l'Espace (view_api du 06/12/2026) : vidéo, images max, personne (aucune : la seule
            # détectée), caméra statique, intervalle VGGT, post-traitement
            resultat = client.predict(handle_file(str(video)), IMAGES_MAX, personne, camera == "statique", 10, False,
                                      api_name="/process_video")
            dernier = None
            break
        except Exception as erreur:  # noqa: BLE001 - l'échec distant est rapporté avec son motif
            dernier = "%s: %s" % (type(erreur).__name__, str(erreur)[:600])
            journal.append("essai %d : %s" % (essai, dernier))
            time.sleep(30.0 * essai)
    if dernier is not None:
        (sortie / "flowhmr.log").write_text("\n".join(journal), encoding="utf-8")
        return {"ok": False, "motif": "Espace FlowHMR indisponible après %d essais : %s" % (essais, dernier),
                "journal": str(sortie / "flowhmr.log")}
    # Sorties de process_video : ticket, galerie, personne, visionneuse (manifeste), npz, fbx, état.
    manifeste = next((x for x in resultat if isinstance(x, dict) and "chunk_urls" in x), None)
    if manifeste is None and personne is None:
        # Plusieurs personnes : l'Espace rend la galerie de leurs vignettes et attend un choix. Le sujet filmé est
        # la personne dont la vignette (recadrée sur sa piste) couvre le plus de pixels — loi générale, aucun nom.
        def recuperer(chemin: str) -> Path:
            cible = sortie / ("vignette_%d%s" % (abs(hash(chemin)) % 10 ** 8, Path(chemin).suffix))
            erreurs = []
            for prefixe in ("/gradio_api/file=", "/file="):   # gradio ≥ 5, puis gradio 4
                try:
                    return _telecharger(client, prefixe + chemin, cible)
                except Exception as erreur:  # noqa: BLE001 - on essaie la convention suivante
                    erreurs.append(str(erreur)[:200])
            raise RuntimeError("; ".join(erreurs))

        choix = sujet_principal(resultat, recuperer)
        if choix is not None:
            journal.append("plusieurs personnes : sujet principal %r (%s)" % (choix["valeur"], choix["motif"]))
            (sortie / "flowhmr.log").write_text("\n".join(journal), encoding="utf-8")
            r = extraire_flowhmr(video, dossier, appareil=appareil, camera=camera, cadence=cadence,
                                 controle=controle, essais=essais, personne=choix["valeur"])
            r.setdefault("source", {})["choix_personne"] = choix
            return r
    if manifeste is None:
        texte = json.dumps(resultat, ensure_ascii=False, default=str)[:1500]
        return {"ok": False, "motif": "l'Espace n'a pas rendu de maillage (plusieurs personnes ou échec) : %s" % texte}
    (sortie / "manifeste.json").write_text(json.dumps(manifeste, ensure_ascii=False, indent=1, default=str),
                                           encoding="utf-8")
    meta = manifeste["meta"]
    if meta.get("vertex_dtype") != "float16" or int(meta.get("num_vertices", 0)) != SOMMETS_SMPL \
            or meta.get("up_axis") != "y":
        return {"ok": False, "motif": "format de maillage inattendu : %s" % json.dumps(meta)[:500]}
    r = _regresseur()
    blocs = []
    for k, url in enumerate(manifeste["chunk_urls"]):
        chemin = _telecharger(client, url, sortie / ("sommets_%03d.bin" % k))
        v = np.fromfile(chemin, dtype="<f2").astype(np.float64).reshape(-1, SOMMETS_SMPL, 3)
        blocs.append(np.einsum("jv,tvk->tjk", r, v))
    articulations = np.concatenate(blocs)
    if len(articulations) != int(meta["num_frames"]) or not np.isfinite(articulations).all():
        return {"ok": False, "motif": "maillage incomplet (%d images sur %s)" % (len(articulations), meta["num_frames"])}
    npz = next((x for x in resultat if isinstance(x, (str, dict)) and str(x if isinstance(x, str) else
                                                                            x.get("value", "")).endswith(".npz")), None)
    if npz:
        import shutil
        source = npz if isinstance(npz, str) else npz.get("value")
        if source and Path(source).is_file():
            shutil.copyfile(source, sortie / "mouvement_smplh.npz")
    np.savez(dossier / "flowhmr_monde.npz", articulations=articulations[:, :22], cadence=CADENCE_FLOWHMR)
    duree = time.time() - t0
    (sortie / "flowhmr.log").write_text("\n".join(journal + ["ok en %.1f s, %d images" % (duree, len(articulations))]),
                                        encoding="utf-8")
    return {"ok": True, "articulations": articulations[:, :22], "cadence": CADENCE_FLOWHMR,
            "npz": str(dossier / "flowhmr_monde.npz"), "journal": str(sortie / "flowhmr.log"),
            "source": {"espace": ESPACE, "point_de_controle": "flowhmr_latest", "camera_statique": camera == "statique",
                       "images": int(len(articulations)), "piste": [meta.get("track_start"), meta.get("track_end")]},
            "cout": {"duree_s": round(duree, 1)}}
