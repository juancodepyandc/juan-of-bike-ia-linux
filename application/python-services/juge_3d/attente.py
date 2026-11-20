"""Quelle forme la demande attend-elle : un volume, une coque ou une plaque ?

`juge_3d.solidite` décrit ce qui est dans le fichier. Ce module dit ce qui devait y être, pour que la
confrontation des deux soit un verdict. Il ne contient aucune liste de sujets ni de mots-clés : un être vivant
est un volume par nature, et pour tout le reste la question est posée au modèle de vision, sur l'image de
référence, en termes de géométrie seulement.

Une réponse absente ou invalide vaut `inconnue`, jamais une forme supposée.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

FORMES = ("volume", "coque", "plaque")

QUESTION = (
    "Regarde le sujet principal de cette image et décris sa forme réelle dans l'espace, pas son cadrage. "
    "Choisis exactement un mot : « volume » si c'est un corps plein, qui a une épaisseur comparable à sa "
    "largeur et un arrière ; « coque » si c'est une paroi mince et bombée, dont on verrait le creux en la "
    "retournant ; « plaque » si c'est un objet plat et mince. Justifie en une phrase."
)
SCHEMA = '{"forme": "volume|coque|plaque", "justification": "une phrase"}'


def _vision(image: str, question: str, schema: str) -> dict[str, Any]:
    import vlm_judge

    return vlm_judge.ask_vlm([image], question, schema_hint=schema)


def forme_attendue(*, etre_vivant: bool | None = None, reference: str | Path | None = None,
                   interroger: Callable[[str, str, str], dict[str, Any]] | None = None) -> dict[str, Any]:
    """Forme attendue et d'où vient cette attente. `interroger(image, question, schema)` rend un dictionnaire."""
    if etre_vivant:
        return {"forme": "volume", "source": "nature du sujet",
                "justification": "un être vivant a un corps : un volume fermé, avec un arrière"}
    if reference is None or not Path(reference).is_file():
        return {"forme": "inconnue", "source": "aucune", "justification": "aucune image de référence à lire"}
    try:
        reponse = (interroger or _vision)(str(reference), QUESTION, SCHEMA)
    except Exception as erreur:  # noqa: BLE001 - une vision indisponible n'invente pas une attente
        return {"forme": "inconnue", "source": "vision indisponible",
                "justification": "%s: %s" % (type(erreur).__name__, str(erreur)[:200])}
    forme = str((reponse or {}).get("forme", "")).strip().lower()
    if forme not in FORMES:
        return {"forme": "inconnue", "source": "vision", "justification": "réponse hors des trois formes : %r" % forme}
    return {"forme": forme, "source": "vision",
            "justification": str((reponse or {}).get("justification", ""))[:300]}


def a_reconstruire_en_volume(forme_mesuree: str | None, attente: dict[str, Any]) -> bool:
    """Vrai quand le fichier est mince alors que rien ne dit que le sujet l'est.

    Une attente inconnue ne couvre pas une coque : sans raison de croire le sujet mince, une forme mince est
    une information manquante sur son arrière, et la reconstruction multi-vues la cherche.
    """
    return forme_mesuree in ("coque", "plaque") and attente.get("forme") in ("volume", "inconnue")
