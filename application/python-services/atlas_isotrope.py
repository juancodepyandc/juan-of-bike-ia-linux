"""Un atlas de texture isotrope : un texel couvre la même longueur de surface le long de ses deux axes.

Le défaut corrigé (banc du 21/11/2026, lanterne de marine, `juge_3d.texture` : anisotropie médiane 18,7 contre
1,0 à 1,5 sur seize autres livraisons du même générateur). La texture entière était écrasée dix-huit fois le
long d'un axe : 340 texels par unité de longueur dans un sens, 6 000 dans l'autre. La cause, mesurée sur le
fichier : UN îlot de 72 triangles sur 638 297, un barreau de 0,26 de long pour 0,002 de large, déplié en une bande
1 184 fois plus longue que large. L'empaqueteur (xatlas, réglages par défaut de l'export natif) n'a pas de taille
d'atlas imposée : il agrandit l'atlas jusqu'à contenir la bande, l'atlas devient dix-huit fois plus large que
haut, et les coordonnées sont rendues normalisées par la largeur ET par la hauteur. Cuites dans une texture
carrée, elles écrasent tous les autres îlots. Reproduit à l'identique sur un cas construit (400 carrés et une
bande : rapport des axes 139).

La loi, sans rien savoir du sujet :

1. **Empaqueter pour la texture qu'on va cuire.** L'empaqueteur reçoit la résolution de la texture (il estime son
   échelle pour un carré de ce côté, et place les îlots sur la grille des vrais texels) et la borne d'un îlot :
   aucun îlot n'est plus long que le côté de la texture ; un îlot plus long est réduit, lui seul et d'un seul
   facteur. La marge entre deux îlots garde, en vrais texels, celle que l'export natif laissait (une cellule
   d'un atlas estimé à 1 024 de côté).
2. **Mesurer le résultat.** Le rapport des axes est lu sur les triangles : pour un dépliage sans étirement,
   l'échelle de la texture le long de v divisée par son échelle le long de u vaut la largeur de l'atlas divisée
   par sa hauteur, sur chaque triangle. La médiane pondérée par l'aire l'estime sans se laisser emporter par un
   îlot dégénéré.
3. **Corriger le reste exactement.** L'atlas rendu n'est jamais exactement carré. L'axe le plus dense est réduit
   du rapport mesuré : les coordonnées restent dans le carré unité, et un texel couvre la même longueur dans les
   deux sens. La part du carré laissée vide est dite.

`depliage_isotrope` applique cette loi à l'export natif du générateur : il encadre la fonction de dépliage de
`cumesh` (celle qu'appelle `o_voxel.postprocess.to_glb`) le temps de l'export, sans toucher aux paquets installés.
"""
from __future__ import annotations

import contextlib
import inspect
from typing import Any, Iterator

import numpy as np

SCHEMA = "aurora.atlas-isotrope.v1"
# Côté de l'atlas que l'empaqueteur estime quand rien ne lui est dit (xatlas : « resolution = 1024 »). La marge
# native entre deux îlots est d'une cellule de cet atlas ; dans une texture de côté N elle vaut N / 1 024 texels.
COTE_NATIF_ESTIME = 1024
# Sous cet écart au carré, la correction ne changerait pas un texel sur le côté de la plus grande texture cuite
# (1 / 16 384) : le rapport est tenu pour 1 et les coordonnées ne sont pas touchées.
ECART_NEGLIGEABLE = 1.0 / 16384.0
_ORIGINE = "_aurora_depliage_d_origine"


def options_d_empaquetage(taille_texture: int) -> dict[str, int]:
    """Réglages de l'empaqueteur pour une texture carrée de côté `taille_texture`.

    `resolution` : l'échelle est estimée pour ce côté. `max_chart_size` : un îlot plus long que le côté est
    réduit pour y tenir. `padding` : texels laissés autour de chaque îlot ; deux îlots voisins sont séparés de
    deux marges, soit la cellule de l'atlas natif rapportée à la texture.
    """
    taille = int(taille_texture)
    if taille <= 0:
        raise ValueError("taille de texture non positive : %r" % (taille_texture,))
    return {"resolution": taille, "max_chart_size": taille, "padding": max(1, taille // (2 * COTE_NATIF_ESTIME))}


def _quantile(valeurs: np.ndarray, poids: np.ndarray, q: float) -> float:
    ordre = np.argsort(valeurs, kind="stable")
    cumul = np.cumsum(poids[ordre])
    return float(valeurs[ordre][min(int(np.searchsorted(cumul, q * cumul[-1])), len(ordre) - 1)])


def rapport_des_axes(sommets: Any, faces: Any, uvs: Any, taille: tuple[float, float] = (1.0, 1.0)) -> dict[str, Any]:
    """Échelle de la texture le long de v rapportée à son échelle le long de u, mesurée sur les triangles.

    `taille` : (largeur, hauteur) de la texture en texels ; (1, 1) mesure les coordonnées telles quelles, ce qui
    revient à une texture carrée. Rend le rapport (1 : isotrope ; 18 : dix-huit fois plus de texels par unité de
    longueur le long de v que le long de u), l'anisotropie médiane et au 95ᵉ centile avant correction et ce
    qu'elles deviendraient une fois le rapport corrigé, le tout pondéré par l'aire de surface.
    """
    p = np.asarray(sommets, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    t = np.asarray(uvs, dtype=np.float64) * np.asarray(taille, dtype=np.float64)
    if len(f) == 0 or len(p) == 0 or len(t) != len(p):
        return {"schema": SCHEMA, "mesurable": False,
                "motif": "aucun triangle, ou des coordonnées de texture qui ne correspondent pas aux sommets"}
    tri, uv = p[f], t[f]
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    l1 = np.linalg.norm(e1, axis=1)
    a = e1 / np.maximum(l1, 1e-300)[:, None]
    x2 = (e2 * a).sum(axis=1)
    y2 = np.linalg.norm(e2 - x2[:, None] * a, axis=1)
    du1, dv1 = uv[:, 1, 0] - uv[:, 0, 0], uv[:, 1, 1] - uv[:, 0, 1]
    du2, dv2 = uv[:, 2, 0] - uv[:, 0, 0], uv[:, 2, 1] - uv[:, 0, 1]
    # Gradients de u et de v dans le repère orthonormé de chaque triangle (base locale triangulaire supérieure).
    with np.errstate(divide="ignore", invalid="ignore"):
        ux, vx = du1 / l1, dv1 / l1
        uy, vy = (du2 - ux * x2) / y2, (dv2 - vx * x2) / y2
        gu, gv = ux * ux + uy * uy, vx * vx + vy * vy            # |∇u|², |∇v|²
    aire = 0.5 * l1 * y2
    ok = (aire > 0) & np.isfinite(gu) & np.isfinite(gv) & (gu > 0) & (gv > 0)
    if not ok.any():
        return {"schema": SCHEMA, "mesurable": False, "motif": "aucun triangle d'aire non nulle dans les deux espaces"}
    aire, ux, uy, vx, vy, gu, gv = (x[ok] for x in (aire, ux, uy, vx, vy, gu, gv))
    rapport = float(np.exp(_quantile(0.5 * np.log(gv / gu), aire, 0.5)))

    def anisotropie(k: float) -> tuple[float, float]:
        """Rapport des valeurs singulières du jacobien, la ligne de v divisée par k."""
        with np.errstate(divide="ignore", invalid="ignore"):
            b = (ux * vx + uy * vy) / k
            m, d = 0.5 * (gu + gv / (k * k)), 0.5 * (gu - gv / (k * k))
            ecart = np.sqrt(d * d + b * b)
            valeurs = np.sqrt((m + ecart) / np.maximum(m - ecart, 1e-300))
        valeurs = np.where(np.isfinite(valeurs), valeurs, np.inf)
        return _quantile(valeurs, aire, 0.5), _quantile(valeurs, aire, 0.95)

    mediane, p95 = anisotropie(1.0)
    mediane_c, p95_c = anisotropie(rapport)
    return {"schema": SCHEMA, "mesurable": True, "rapport": rapport,
            "part_aire_mesuree": float(aire.sum() / max(float((0.5 * l1 * y2).sum()), 1e-300)),
            "anisotropie_mediane": mediane, "anisotropie_p95": p95,
            "anisotropie_mediane_corrigee": mediane_c, "anisotropie_p95_corrigee": p95_c}


def rendre_isotrope(uvs: Any, rapport: float) -> tuple[np.ndarray, dict[str, Any]]:
    """Réduit l'axe le plus dense du rapport mesuré : les coordonnées restent dans le carré unité.

    rapport > 1 : v porte plus de texels par unité de longueur que u (atlas plus large que haut) ; v est divisé
    par le rapport. rapport < 1 : u est multiplié par le rapport. Rend les coordonnées et ce qui a été fait.
    """
    uv = np.array(uvs, dtype=np.float64, copy=True)
    if not np.isfinite(rapport) or rapport <= 0:
        raise ValueError("rapport des axes inutilisable : %r" % (rapport,))
    if abs(np.log(rapport)) <= ECART_NEGLIGEABLE:
        return uv, {"corrige": False, "axe_reduit": None, "facteur": 1.0, "part_du_carre_laissee_vide": 0.0}
    if rapport > 1.0:
        axe, facteur = 1, 1.0 / rapport
    else:
        axe, facteur = 0, rapport
    uv[:, axe] *= facteur
    return uv, {"corrige": True, "axe_reduit": "v" if axe else "u", "facteur": facteur,
                "part_du_carre_laissee_vide": 1.0 - facteur}


class _Depliage:
    """État du dépliage encadré : la taille de la texture à cuire, et le journal de ce qui est mesuré."""

    def __init__(self, journal: list | None):
        self.taille_texture: int | None = None
        self.journal = journal if journal is not None else []


def _vers_numpy(valeur: Any) -> np.ndarray:
    detache = getattr(valeur, "detach", None)
    if detache is not None:
        return detache().cpu().numpy()
    return np.asarray(valeur)


def _comme(reference: Any, valeurs: np.ndarray) -> Any:
    """`valeurs` dans le type de `reference` (tenseur torch au même endroit, ou tableau numpy)."""
    if getattr(reference, "detach", None) is not None:
        import torch

        return torch.as_tensor(valeurs, dtype=reference.dtype, device=reference.device)
    return np.asarray(valeurs, dtype=getattr(reference, "dtype", np.float32))


def deplier(depliage_d_origine: Any, etat: _Depliage, *args: Any, **kwargs: Any) -> Any:
    """Appelle le dépliage d'origine avec les réglages d'empaquetage de la texture à cuire, mesure le rapport des
    axes et corrige le reste. Une panne de la mesure laisse le résultat d'origine et l'écrit au journal."""
    trace: dict[str, Any] = {"schema": SCHEMA, "taille_texture": etat.taille_texture}
    etat.journal.append(trace)
    if etat.taille_texture:
        voulues = options_d_empaquetage(etat.taille_texture)
        try:
            lies = inspect.signature(depliage_d_origine).bind(*args, **kwargs)
            empaquetage = dict(lies.arguments.get("xatlas_pack_charts_kwargs") or {})
            for cle, valeur in voulues.items():
                empaquetage.setdefault(cle, valeur)      # un réglage donné par l'appelant n'est pas remplacé
            lies.arguments["xatlas_pack_charts_kwargs"] = empaquetage
            args, kwargs = lies.args, lies.kwargs
            trace["empaquetage"] = {cle: empaquetage[cle] for cle in voulues}
        except (TypeError, ValueError) as erreur:
            trace["empaquetage_panne"] = "%s: %s" % (type(erreur).__name__, erreur)
    else:
        trace["empaquetage_panne"] = "taille de texture inconnue : réglages d'origine"
    sortie = depliage_d_origine(*args, **kwargs)
    try:
        sommets, faces, uvs = sortie[0], sortie[1], sortie[2]
        mesure = rapport_des_axes(_vers_numpy(sommets), _vers_numpy(faces), _vers_numpy(uvs))
        trace["mesure"] = mesure
        if mesure.get("mesurable"):
            corrigees, fait = rendre_isotrope(_vers_numpy(uvs), mesure["rapport"])
            trace["correction"] = fait
            if fait["corrige"]:
                sortie = (sommets, faces, _comme(uvs, corrigees), *tuple(sortie)[3:])
    except Exception as erreur:  # noqa: BLE001 - le dépliage d'origine est rendu tel quel, la panne est dite
        trace["mesure_panne"] = "%s: %s" % (type(erreur).__name__, erreur)
    return sortie


@contextlib.contextmanager
def depliage_isotrope(journal: list | None = None, classe: Any = None) -> Iterator[_Depliage]:
    """Encadre le dépliage de `cumesh.CuMesh` (ou de `classe`, pour les tests) le temps du bloc.

    L'état rendu porte `taille_texture`, à fixer avant chaque export. Chaque dépliage ajoute au journal ses
    réglages, le rapport des axes mesuré et la correction faite. La méthode d'origine est rétablie à la sortie.
    """
    if classe is None:
        import cumesh

        classe = cumesh.CuMesh
    # Un encadrement déjà posé (bloc imbriqué, ou sortie manquée) n'est jamais empilé : on repart de l'origine.
    deja_encadre = _ORIGINE in classe.__dict__
    origine = classe.__dict__[_ORIGINE] if deja_encadre else classe.uv_unwrap
    precedent = classe.uv_unwrap
    etat = _Depliage(journal)
    # La signature d'origine sert à ranger les arguments : elle est lue sur la méthode, sans `self`.
    signature = inspect.signature(origine)
    sans_instance = signature.replace(parameters=list(signature.parameters.values())[1:])

    def uv_unwrap(self: Any, *args: Any, **kwargs: Any) -> Any:
        def appel(*a: Any, **k: Any) -> Any:
            return origine(self, *a, **k)

        appel.__signature__ = sans_instance  # type: ignore[attr-defined]
        return deplier(appel, etat, *args, **kwargs)

    setattr(classe, _ORIGINE, origine)
    classe.uv_unwrap = uv_unwrap
    try:
        yield etat
    finally:
        classe.uv_unwrap = precedent
        if not deja_encadre:
            with contextlib.suppress(AttributeError):
                delattr(classe, _ORIGINE)


def resume(journal: list) -> dict[str, Any] | None:
    """Ce que le dernier dépliage du journal a mesuré et corrigé, en peu de champs, pour l'audit du pipeline."""
    traces = [t for t in journal or [] if isinstance(t, dict)]
    if not traces:
        return None
    t = traces[-1]
    mesure, correction = t.get("mesure") or {}, t.get("correction") or {}
    return {"depliages": len(traces), "taille_texture": t.get("taille_texture"), "empaquetage": t.get("empaquetage"),
            "rapport_des_axes": mesure.get("rapport"), "anisotropie_mediane": mesure.get("anisotropie_mediane"),
            "anisotropie_p95": mesure.get("anisotropie_p95"),
            "anisotropie_mediane_livree": mesure.get("anisotropie_mediane_corrigee"),
            "anisotropie_p95_livree": mesure.get("anisotropie_p95_corrigee"),
            "corrige": correction.get("corrige"), "part_du_carre_laissee_vide": correction.get("part_du_carre_laissee_vide"),
            "pannes": [t[c] for c in ("empaquetage_panne", "mesure_panne") if t.get(c)] or None}
