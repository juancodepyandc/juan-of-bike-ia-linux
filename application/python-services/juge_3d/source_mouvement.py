"""Source d'un mouvement : ce qui la rend inutilisable, mesuré sur le squelette seul, avant tout transfert.

28/11/2026. Le banc de l'escrimeuse (« qui salue puis se met en garde ») livrait un personnage qui marche 3,7 m et
dont le cou, l'épaule, le bras et l'avant-bras gauches font un tour de 160 à 170° en une image (images 185 à 188).
Le transfert est fidèle (transfert_mouvement.py mesure 0° d'écart cible/source) : le défaut est dans le BVH que le
générateur texte→mouvement a rendu, et le pipeline prenait le premier tirage sans le regarder. Ce module le regarde.

Il lit un BVH (ou un clip glTF) SEUL : il ne sait rien de la demande, du sujet ni des noms des os. Toutes les
longueurs sont rapportées à la taille du squelette au repos (son étendue verticale), les temps à la cadence du
fichier. Le vertical est +Y (convention du BVH de Biovision et de glTF 2.0).

Mesures :

- **sauts de rotation** : pour chaque articulation et chaque pas d'image, l'angle de la rotation qui sépare son
  repère local (relatif au parent ; la racine : dans le monde) d'une image à la suivante, et sa vitesse angulaire.
  Un pas est un saut s'il dépasse ce qu'un corps peut faire (`VITESSE_ANGULAIRE_MAX`), ou s'il est à la fois
  aberrant dans la distribution de cette articulation sur le clip (barrière lointaine de Tukey) et plus rapide que
  le palier `PALIER_VITESSE_ANGULAIRE` (étalonné sur les fichiers réels). Chaque saut est décomposé en balancement
  (le changement de direction de l'os vers son enfant : ce que les positions des articulations montrent) et
  torsion (la rotation autour de l'os lui-même : ce qu'aucune position ne montre). Un saut de torsion est le
  défaut d'une cinématique inverse qui retrouve les rotations depuis des positions : la torsion n'y est pas une
  donnée, elle est choisie, et elle peut basculer d'un demi-tour. C'est la cause mesurée du saut de l'escrimeuse :
  170° de rotation pour 12 à 25° de changement de direction des os.
- **images figées ou dupliquées** : images consécutives identiques ; clip entièrement figé.
- **sol** : plan horizontal à la hauteur médiane du point le plus bas de chaque image. Pénétration (plus bas que ce
  sol), temps sans appui (vol), glissement des appuis (articulations au contact du sol à deux images de suite :
  distance horizontale parcourue rapportée au temps de contact).
- **racine** : longueur du trajet horizontal, déplacement net, amplitude verticale, rapportés à la taille ;
  téléportation (pas de la racine plus rapide que le plus rapide des sprinteurs).
- **gauche et droite inversées** d'une image à l'autre : les membres jumeaux (deux sous-arbres de même forme sous un
  même os, reconnus par la hiérarchie, `transfert_mouvement._couples_de_jumeaux`) échangent leurs places entre deux
  images quand l'échange explique le pas mieux que deux fois le non-échange.
- **amplitudes articulaires** : une articulation qui plie autour d'un axe stable dans le repère de son parent est une
  charnière (genou, coude : reconnue par la mesure, jamais par le nom) ; elle plie d'un seul côté de l'alignement.
  Pliée de l'autre côté au-delà de l'hyperextension publiée, le membre est hors de son amplitude.
- **torsions relatives** : torsion de chaque os à un enfant autour de son segment, relativement à son parent ; plus
  d'un quart de tour est hors de toute amplitude humaine (la peau s'y vrille).
- **tremblement** : part de la puissance des trajectoires des articulations (relatives à la racine, tendance
  linéaire retirée) au-dessus de la bande du mouvement humain volontaire.
- **boucle** : écart entre la dernière et la première pose (relatives à la racine), rapporté au pas médian.

Le module conclut (`utilisable`, défauts francs et notables, chacun localisé) ou dit pourquoi il ne peut pas
(`mesurable` faux, `motif`). Un défaut « franc » rend la source inutilisable telle quelle ; un défaut « notable »
la classe derrière une source qui ne l'a pas. Le déplacement de la racine n'est pas un défaut ici : il dépend de la
demande, que ce module ne connaît pas ; c'est le choix de la source (mouvement_source.py) qui le confronte.

Il rend aussi la PLANCHE du squelette (`planche`) : silhouette en bâtons à des instants numérotés, vue de face et de
profil, sol et repères fixés au sol, et la trajectoire du bassin vue de dessus ; et il fait juger le respect de la
phrase par un modèle de vision (`juger_phrase`), avec ses témoins : une planche du même squelette figé (aucune
action ne doit y être vue) et la planche des mêmes instants dans l'ordre inverse (l'ordre des actions ne doit pas
y être tenu). Un juge qui accepte un témoin ne sépare pas : le respect de la phrase est alors « non jugé », jamais
un succès.

Usage :
    python -m juge_3d.source_mouvement FICHIER.bvh [FICHIER...] [--planche DOSSIER]
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any, Callable

import numpy as np

SCHEMA = "aurora.juge-3d.source-mouvement.v1"
SCHEMA_PHRASE = "aurora.juge-3d.source-mouvement.phrase.v1"

# --------------------------------------------------------------------------- définitions et bornes, avec leur origine
HAUT = np.array([0.0, 1.0, 0.0])        # vertical +Y : convention du format BVH (Biovision) et de glTF 2.0
VITESSE_ANGULAIRE_MAX = 9000.0          # °/s : la plus grande vitesse articulaire humaine mesurée, rotation interne
#                                         de l'épaule au lancer (Fleisig et al., J. Appl. Biomech. 11:274, 1995 :
#                                         6 900 à 9 800 °/s chez des lanceurs d'élite). Au-delà, aucun corps : à 20
#                                         images/s cette borne vaut 450° par image et ne mord jamais (une rotation ne
#                                         dépasse pas 180° d'une image à l'autre) — c'est dit dans le rapport.
PALIER_VITESSE_ANGULAIRE = 1200.0       # °/s : étalonnage du 28/11/2026 sur les 49 BVH présents sur le disque (MoMask,
#                                         MotionStreamer) : les pas réels les plus rapides d'une articulation valent
#                                         1 120 °/s (56° par image à 20 images/s), les bascules de cinématique
#                                         inverse 1 580 à 3 440 °/s. Le palier est entre les deux.
SOUTIEN_VOISINS = 0.5                   # un pas rapide est SOUTENU si ses deux voisins valent au moins la moitié de lui
COHERENCE_ROTATION = 0.95               # … et si les trois pas composés gardent leur axe : angle composé ≥ 95 % de la somme.
#                                         Une rotation soutenue (salto : bassin 34,7° → 60,8° → 35,0° par image, axe
#                                         gardé à 99,5 %) n'est pas un saut, quelle que soit sa vitesse sous la borne
#                                         physique ; une bascule de cinématique inverse est une pointe isolée ou un
#                                         aller-retour. Étalonnage du 06/12/2026 sur les 1 264 BVH du disque (1 093 pas
#                                         aberrants, 81 fichiers) : de 0,9 à 0,98 et de 0,4 à 0,5, seuls les deux
#                                         saltos GVHMR « rotations » changent de verdict ; le reste est inchangé.
TUKEY_LOINTAIN = 3.0                    # barrière lointaine de Tukey (Exploratory Data Analysis, 1977) : Q3 + 3·IQR
VITESSE_RACINE_MAX = 12.34 / 1.95       # tailles/s : vitesse de pointe d'Usain Bolt (12,34 m/s, Graubner & Nixdorf,
#                                         New Studies in Athletics 26:19, 2011) rapportée à sa taille (1,95 m)
CONTACT_SOURCE = 0.02                   # × taille : une articulation à moins de 2 % de la taille au-dessus du sol le
#                                         touche (étalonnage du 28/11/2026 : sur les BVH MoMask « _ik », dont les pieds
#                                         sont recalés au sol, la hauteur des appuis plantés varie de moins de 1 %)
PENETRATION_FRANCHE = 0.05              # × taille : un corps qui s'enfonce de plus de 5 % de sa taille (9 cm pour 1,75 m,
#                                         plus que l'épaisseur d'un pied) traverse le sol, il ne s'y appuie pas. Mesuré le
#                                         28/11/2026 sur 95 BVH présents : 17 s'enfoncent de 5,6 à 9,1 %, dont 15 parce que
#                                         le corps descend (ou monte) de 10 à 13 % de sa taille au fil du clip : le sol
#                                         d'un tel clip n'existe pas, le défaut est alors nommé « dérive verticale »
VITESSE_CONTACT = 0.5                   # tailles/s : un appui va moins vite que cela (vitesse centrée : le pas qui entre
#                                         dans l'image et celui qui en sort). Origine : détection des contacts de
#                                         HumanML3D (Guo et al., CVPR 2022, motion_process.foot_detect : carré de la
#                                         vitesse < 0,002 m²/image à 20 images/s, soit 0,89 m/s, 0,51 taille pour 1,75 m) ;
#                                         même définition que appuis_mouvement.VITESSE_APPUI. Un pied bas qui passe à
#                                         3 m/s (oscillation qui rase le sol, HY-Motion du 05/12/2026) n'est pas en appui :
#                                         le compter comme glissement était une erreur de mesure, pas un seuil
PORTEE_APPUI_SOURCE = 0.039 + CONTACT_SOURCE   # × taille : une articulation dont la hauteur basse du clip dépasse le sol
#                                         de plus que cela ne porte jamais le corps : hauteur de la cheville (0,039 ×
#                                         taille, Drillis & Contini 1966, repris par Winter 2009, fig. 4.1) plus la
#                                         tolérance de contact ; même définition que appuis_mouvement.PORTEE_APPUI
PATINAGE_FENETRE_S = 0.5                # s : durée d'un appui de marche (phase d'appui d'un pied, environ 60 % d'un
#                                         cycle de 1 s à cadence ordinaire : Winter, « Biomechanics and Motor Control of
#                                         Human Movement », 4e éd., 2009, chap. 1) ; un membre d'appui qui reste bas tout
#                                         ce temps sans jamais passer sous VITESSE_CONTACT patine : il ne pose jamais
GLISSEMENT_NOTABLE = 0.10               # tailles/s : un appui qui glisse à plus de 0,1 taille/s (17,5 cm/s) se voit ;
#                                         étalonnage du 28/11/2026 sur 95 BVH : MoMask « _ik » (pieds recalés) 0,002 à
#                                         0,07 taille/s hors marches, 0,1 à 0,4 pour des marches ; sans recalage 0,02 à 0,75.
#                                         Contact redéfini le 05/12/2026 (bas ET lent, VITESSE_CONTACT) : les 0,1 à 0,4 des
#                                         marches étaient surtout l'oscillation comptée (orteils sous 2 % de la taille 92 à
#                                         98 % du temps, à plus de 0,5 taille/s 12 à 19 % du temps sur demande_3 MoMask
#                                         « _ik » du 28/11). Mesuré sur 171 BVH du banc (source_mouvement/20261128, sans
#                                         rotations_t) : médiane 0,092 → 0,068, p90 0,324 → 0,137, glissement notable 69 →
#                                         46 ; vraies captures (macarena GVHMR du 05/12, macarena.bvh des connaissances)
#                                         0,055 → 0,048 et 0,043 → 0,042 ; une dérive de racine injectée de 0,2 m/s reste
#                                         notable (0,136 et 0,141 taille/s). Le seuil, lui, n'a pas bougé.
SEPARATION_JUMEAUX = 0.05               # × taille : en dessous, deux membres jumeaux se croisent et l'échange n'est
#                                         pas décidable (définition : il faut qu'ils soient distincts pour être échangés)
RAPPORT_ECHANGE = 0.5                   # l'échange explique le pas au moins deux fois mieux que le non-échange
CHARNIERE_STABILITE = 0.95              # cos moyen de l'axe de flexion à son axe principal : au-dessus, l'articulation
#                                         plie autour d'un seul axe PENDANT CE CLIP (étalonnage du 28/11/2026 : genoux et
#                                         coudes ≥ 0,97 ; mais une épaule qui ne bouge que dans un plan l'atteint aussi :
#                                         la stabilité seule ne fait pas une charnière, voir `_amplitudes`)
CHARNIERE_FLEXION_MIN = 30.0            # ° : il faut avoir vu plier l'articulation pour connaître son axe et son côté
HYPEREXTENSION_MAX = 15.0               # ° : hyperextension maximale publiée (Norkin & White, Measurement of Joint
#                                         Motion, 5e éd., 2016 : coude jusqu'à 15°, genou jusqu'à 10°)
TORSION_RELATIVE_MAX = 90.0             # ° : aucune articulation humaine ne tourne de plus d'un quart de tour autour de
#                                         l'axe de son segment (Norkin & White 2016 : rotation de l'épaule 70 à 90°, de la
#                                         hanche 45°, pronation et supination 80°, rotation cervicale 80°). Mesurée ici
#                                         depuis la pose de repos du fichier, qui n'est pas la position anatomique : le
#                                         défaut reste « notable » (il classe, il n'écarte pas)
FREQUENCE_VOLONTAIRE = 6.0              # Hz : 99,7 % de la puissance d'une trajectoire de marqueur de marche est sous
#                                         6 Hz (Winter, Biomechanics and Motor Control of Human Movement, 4e éd., 2009)
TREMBLEMENT_NOTABLE = 0.05              # part de la puissance au-dessus de 6 Hz : quinze fois celle de la marche
BOUCLE_PAS = 2.0                        # la boucle se referme comme au plus deux pas d'image : le clip se reboucle
EVENEMENT_ECART = 2                     # images : deux sauts séparés de moins de deux images sont un même événement
EGALITE_RELATIVE = 2.0 ** -23           # quantum d'une coordonnée en simple précision rapporté à la taille
EPS_DIRECTION = 1e-9


class SourceIllisible(ValueError):
    """Le fichier ne se lit pas comme une source de mouvement (le motif dit pourquoi)."""


# --------------------------------------------------------------------------- lecture

def _tm():
    import transfert_mouvement as tm  # lecture BVH, cinématique, glTF : même code que le transfert
    return tm


def lire(chemin: str | Path, animation: int = 0) -> dict[str, Any]:
    """Squelette et clip d'une source : noms, parents, positions (T, J, 3), rotations monde (T, J, 3, 3), repos,
    axe de chaque os vers son premier enfant dans son repère local, pas de temps. Lève SourceIllisible."""
    tm = _tm()
    p = Path(chemin)
    if not p.is_file():
        raise SourceIllisible("fichier introuvable : %s" % p)
    limites: list[str] = []
    suffixe = p.suffix.lower()
    if suffixe == ".bvh":
        try:
            b = tm.lire_bvh(p)
            cin = tm.cinematique_bvh(b)
        except (ValueError, IndexError, KeyError) as exc:
            raise SourceIllisible("BVH illisible : %s" % exc) from exc
        if b.get("ecart_images"):
            limites.append(b["ecart_images"])
        pas = float(b["pas_s"])
        parents = list(b["parents"])
        enfants = [[k for k, q in enumerate(parents) if q == j] for j in range(len(parents))]
        axes = []
        for j in range(len(parents)):
            if enfants[j]:
                axes.append(np.asarray(b["decalages"][enfants[j][0]], dtype=np.float64))
            elif j in b["bouts"]:
                axes.append(np.asarray(b["bouts"][j], dtype=np.float64))
            else:
                axes.append(np.zeros(3))
        source = {"origine": "bvh", "noms": list(b["noms"]), "parents": parents, "positions": cin["positions"],
                  "rotations": cin["rotations"], "repos": cin["positions_repos"], "axes_locaux": np.asarray(axes),
                  "pas_s": pas, "mouvement_brut": b["mouvement"], "bvh": b}
    elif suffixe in (".glb", ".gltf"):
        try:
            c = tm.lire_squelette_glb(p, animation=animation, limites=limites)
            if c.get("monde") is None or not len(c.get("instants", [])):
                raise SourceIllisible("aucune animation lisible dans le fichier")
            cles = np.asarray(c["instants"], dtype=np.float64)
            pas = float(np.median(np.diff(cles))) if len(cles) > 1 else 0.0
            if len(cles) > 1 and np.ptp(np.diff(cles)) > 1e-6 * max(pas, 1e-9):
                # clés irrégulières : le clip est rejoué à pas constant (le plus petit écart entre clés)
                pas = float(np.min(np.diff(cles)[np.diff(cles) > 0]))
                t = np.arange(cles[0], cles[-1] + 0.5 * pas, pas)
                c = tm.lire_squelette_glb(p, animation=animation, instants=t, limites=limites)
                limites.append("clés irrégulières : clip rejoué à pas constant de %.4f s" % pas)
        except SourceIllisible:
            raise
        except (ValueError, IndexError, KeyError, TypeError) as exc:
            raise SourceIllisible("clip glTF illisible : %s" % exc) from exc
        m = np.asarray(c["monde"], dtype=np.float64)
        liaison = np.asarray(c["liaison"], dtype=np.float64)
        parents = list(c["parents"])
        enfants = [[k for k, q in enumerate(parents) if q == j] for j in range(len(parents))]
        rot_liaison = tm.orthonormer(liaison[:, :3, :3])
        axes = []
        for j in range(len(parents)):
            if enfants[j]:
                axes.append(rot_liaison[j].T @ (liaison[enfants[j][0], :3, 3] - liaison[j, :3, 3]))
            else:
                axes.append(np.zeros(3))
        source = {"origine": "glb", "noms": list(c["noms"]), "parents": parents, "positions": m[..., :3, 3],
                  "rotations": tm.orthonormer(m[..., :3, :3]), "repos": liaison[:, :3, 3],
                  "axes_locaux": np.asarray(axes), "pas_s": pas, "mouvement_brut": None, "bvh": None}
    else:
        raise SourceIllisible("format non lu ici (%s) : BVH ou glTF attendu" % (suffixe or "sans extension"))
    if not np.all(np.isfinite(source["positions"])) or not np.all(np.isfinite(source["rotations"])):
        raise SourceIllisible("valeurs non finies dans le clip")
    source["chemin"] = str(p)
    source["limites"] = limites
    return source


def taille(source: dict[str, Any]) -> float:
    """Étendue verticale du squelette au repos ; à défaut (squelette couché au repos), sa plus grande étendue."""
    repos = np.asarray(source["repos"], dtype=np.float64)
    h = float(np.ptp(repos @ HAUT)) if len(repos) else 0.0
    if h <= EPS_DIRECTION:
        h = float(np.max(np.ptp(repos, axis=0))) if len(repos) else 0.0
    return h


# --------------------------------------------------------------------------- outils numériques

def _stats(v: np.ndarray, chiffres: int = 4) -> dict[str, float | None]:
    v = np.asarray(v, dtype=np.float64).ravel()
    if not v.size:
        return {"mediane": None, "p95": None, "max": None}
    return {"mediane": round(float(np.median(v)), chiffres), "p95": round(float(np.percentile(v, 95)), chiffres),
            "max": round(float(v.max()), chiffres)}


def _evenements(images: list[int]) -> list[list[int]]:
    """Regroupe des numéros d'image en événements (écart < EVENEMENT_ECART)."""
    out: list[list[int]] = []
    for i in sorted(set(images)):
        if out and i - out[-1][-1] <= EVENEMENT_ECART:
            out[-1].append(i)
        else:
            out.append([i])
    return out


def jumeaux(parents: list[int]) -> list[tuple[int, list[int], list[int]]]:
    """Couples de membres jumeaux du squelette (hiérarchie et forme des sous-arbres, aucun nom)."""
    tm = _tm()
    paires = [(j, j) for j in range(len(parents))]
    return tm._couples_de_jumeaux(paires, parents, parents)


# --------------------------------------------------------------------------- mesures

def _rotation_soutenue(marche: np.ndarray, angle: np.ndarray, t: int) -> bool:
    """Le pas `t` (rotation locale `marche[t]`, d'angle `angle[t]`) continue une rotation soutenue : ses deux pas
    voisins existent et valent au moins `SOUTIEN_VOISINS` fois lui, et la composée des trois pas garde leur axe
    (angle composé ≥ `COHERENCE_ROTATION` × somme des angles)."""
    if t < 1 or t + 1 >= len(angle) or angle[t] <= 0:
        return False
    if min(angle[t - 1], angle[t + 1]) < SOUTIEN_VOISINS * angle[t]:
        return False
    composee = marche[t - 1] @ marche[t] @ marche[t + 1]
    tm = _tm()
    total = float(np.degrees(tm.angle_de_rotation(composee[None]))[0])
    return total >= COHERENCE_ROTATION * float(angle[t - 1:t + 2].sum())


def _sauts(source: dict[str, Any], pas: float) -> dict[str, Any]:
    tm = _tm()
    noms, parents = source["noms"], source["parents"]
    w = source["rotations"]
    locales = tm.locales_depuis_monde(w, parents)
    marche = np.swapaxes(locales[:-1], -1, -2) @ locales[1:]               # (T-1, J, 3, 3), repère local
    angle = np.degrees(tm.angle_de_rotation(marche))
    torsion = np.zeros_like(angle)
    axes = source["axes_locaux"]
    a_un_axe = np.linalg.norm(axes, axis=1) > EPS_DIRECTION
    for j in range(len(noms)):
        if a_un_axe[j]:
            torsion[:, j] = np.degrees(np.abs(tm.torsion(marche[:, j], axes[j])))
    vitesse = angle / pas
    q1, q3 = np.percentile(angle, [25, 75], axis=0)
    barriere = q3 + TUKEY_LOINTAIN * (q3 - q1)
    physique = vitesse > VITESSE_ANGULAIRE_MAX
    aberrant = (angle > barriere[None]) & (vitesse > PALIER_VITESSE_ANGULAIRE)
    soutenus = []
    for t, j in zip(*np.nonzero(aberrant)):
        if _rotation_soutenue(marche[:, j], angle[:, j], int(t)):
            aberrant[t, j] = False
            soutenus.append({"image": int(t + 1), "articulation": noms[j], "angle_deg": round(float(angle[t, j]), 2),
                             "vitesse_deg_s": round(float(vitesse[t, j]), 1)})
    fautif = physique | aberrant
    enfants = [[k for k, q in enumerate(parents) if q == j] for j in range(len(parents))]
    # Ce que les positions des articulations montrent : la direction, dans le monde, de chaque segment (d'un os vers
    # chacun de ses enfants). Son pas par image est la part VISIBLE du mouvement ; la torsion autour d'un segment et
    # la rotation d'une extrémité n'y paraissent pas. La compensation qu'un enfant porte dans son repère local quand
    # son parent bascule n'y paraît pas non plus : c'est pourquoi la visibilité se lit dans le monde, pas en local.
    pos = source["positions"]
    pas_segment = np.zeros((len(pos) - 1, len(noms)))                     # indice = l'enfant du segment
    for k, q in enumerate(parents):
        if q < 0:
            continue
        d = pos[:, k] - pos[:, q]
        nd = np.linalg.norm(d, axis=1)
        ok = nd > EPS_DIRECTION
        d[ok] /= nd[ok, None]
        pas_segment[:, k] = np.degrees(np.arccos(np.clip(np.einsum("ti,ti->t", d[:-1], d[1:]), -1.0, 1.0)))
    visible_os = np.zeros_like(angle)
    for j in range(len(noms)):
        if enfants[j]:
            visible_os[:, j] = pas_segment[:, enfants[j]].max(axis=1)
    liste = []
    for t, j in zip(*np.nonzero(fautif)):
        if not enfants[j]:
            nature = "extremite"
        elif visible_os[t, j] / pas > PALIER_VITESSE_ANGULAIRE:
            nature = "direction"
        else:
            nature = "torsion" if len(enfants[j]) == 1 else "compensation"
        liste.append({"image": int(t + 1), "instant_s": round(float((t + 1) * pas), 4), "articulation": noms[j],
                      "indice": int(j), "angle_deg": round(float(angle[t, j]), 2),
                      "vitesse_deg_s": round(float(vitesse[t, j]), 1),
                      "torsion_deg": round(float(torsion[t, j]), 2),
                      "direction_visible_deg": round(float(visible_os[t, j]), 2), "nature": nature,
                      "enfants": len(enfants[j]), "cause": "physique" if physique[t, j] else "aberrant"})
    liste.sort(key=lambda s: (s["image"], -s["angle_deg"]))
    evenements = []
    for groupe in _evenements([s["image"] for s in liste]):
        membres = [s for s in liste if s["image"] in groupe]
        # pas des segments pendant l'événement (du pas qui y entre au pas qui en sort)
        fenetre = pas_segment[max(0, groupe[0] - 2):min(len(pas_segment), groupe[-1] + 1)]
        visible_max = float(fenetre.max()) if fenetre.size else 0.0
        evenements.append({"images": [groupe[0], groupe[-1]], "articulations": sorted({s["articulation"] for s in membres}),
                           "angle_max_deg": max(s["angle_deg"] for s in membres),
                           "natures": sorted({s["nature"] for s in membres}),
                           "segments_pas_max_deg": round(visible_max, 2),
                           # aucune position d'articulation ne saute pendant l'événement : le saut est fait de torsions
                           # (et de leurs compensations), que les positions ne déterminent pas. Une réparation qui n'agit
                           # que sur elles n'invente rien de ce que la source détermine.
                           "torsion_seule": bool(visible_max / pas <= PALIER_VITESSE_ANGULAIRE)})
    par_os = {}
    for j, n in enumerate(noms):
        par_os[n] = {"angle_par_image_deg": _stats(angle[:, j], 2), "torsion_par_image_deg": _stats(torsion[:, j], 2),
                     "barriere_tukey_deg": round(float(barriere[j]), 2)}
    return {"palier_deg_par_image": round(PALIER_VITESSE_ANGULAIRE * pas, 2),
            "borne_physique_deg_par_image": round(VITESSE_ANGULAIRE_MAX * pas, 2),
            "borne_physique_mord": bool(VITESSE_ANGULAIRE_MAX * pas < 180.0),
            "angle_max_deg": round(float(angle.max()), 2) if angle.size else 0.0,
            "image_du_max": int(np.unravel_index(np.argmax(angle), angle.shape)[0] + 1) if angle.size else None,
            "articulation_du_max": noms[int(np.unravel_index(np.argmax(angle), angle.shape)[1])] if angle.size else None,
            "nombre": len(liste), "sauts": liste[:200], "rotations_soutenues": soutenus[:200], "evenements": evenements, "par_os": par_os}


def _figees(source: dict[str, Any], h: float) -> dict[str, Any]:
    pos = source["positions"]
    brut = source.get("mouvement_brut")
    if brut is not None:
        egales = np.all(brut[1:] == brut[:-1], axis=1)
    else:
        dp = np.max(np.linalg.norm(np.diff(pos, axis=0), axis=2), axis=1) / h
        dr = np.max(np.abs(np.diff(source["rotations"], axis=0)).reshape(len(pos) - 1, -1), axis=1)
        egales = (dp <= EGALITE_RELATIVE) & (dr <= 1e-6)
    images = [int(t + 1) for t in np.nonzero(egales)[0]]
    plus_longue, courante = 0, 0
    for e in egales:
        courante = courante + 1 if e else 0
        plus_longue = max(plus_longue, courante)
    amplitude = float(np.max(np.linalg.norm(pos - pos[:1], axis=2))) / h
    return {"images_dupliquees": len(images), "part": round(len(images) / max(1, len(egales)), 4),
            "plus_longue_suite": int(plus_longue), "images": images[:200], "amplitude_sur_taille": round(amplitude, 6),
            "fige": bool(amplitude <= EGALITE_RELATIVE)}



def hauteur_du_sol(pos: np.ndarray, pas: float, h: float) -> float:
    """Hauteur du sol d'un clip (T, J, 3) : médiane du point le plus bas aux images où ce point est AU REPOS (vitesse
    centrée en trois dimensions sous VITESSE_CONTACT), à défaut médiane sur toutes les images.

    Pourquoi (06/12/2026) : la médiane du point le plus bas sur TOUTES les images met le sol en l'air dès que le corps
    passe plus de la moitié du clip sans appui (sauts) : saut MoMask « saute sur place à pieds joints », appuis 45 %
    du temps, sol placé 1,5 cm au-dessus des pieds posés, qui comptaient alors comme enfoncés. Un appui est lent ; un
    corps en vol ne l'est qu'aux sommets, une image ou deux par saut."""
    bas_j = np.argmin(pos @ HAUT, axis=1)
    bas = (pos @ HAUT).min(axis=1)
    if len(pos) < 3 or not pas > 0 or not h > 0:
        return float(np.median(bas))
    p = pos[np.arange(len(pos)), bas_j]
    v = np.zeros(len(pos))
    v[1:] = np.linalg.norm(np.diff(p, axis=0), axis=1) / pas / h
    v[0] = v[1]
    vc = v.copy()
    vc[:-1] = np.maximum(v[:-1], v[1:])
    repos = vc <= VITESSE_CONTACT
    return float(np.median(bas[repos])) if repos.sum() >= 2 else float(np.median(bas))

def _sol(source: dict[str, Any], h: float, pas: float) -> dict[str, Any]:
    pos = source["positions"]
    hauteur = pos @ HAUT
    plus_bas = hauteur.min(axis=1)
    sol = hauteur_du_sol(pos, pas, h)
    tol = CONTACT_SOURCE * h
    horizontal = pos - (pos @ HAUT)[..., None] * HAUT
    pas_h = np.linalg.norm(np.diff(horizontal, axis=0), axis=2)          # (T-1, J)
    # contact = bas ET lent : un appui est jugé sur le pas qui y entre et celui qui en sort (vitesse centrée,
    # comme appuis_mouvement.reperer_appuis) ; un glissement plus lent que VITESSE_CONTACT reste un contact qui glisse
    v = np.zeros(hauteur.shape)
    if len(v) > 1:
        v[1:] = pas_h / pas / h
        v[0] = v[1]
    vc = v.copy()
    vc[:-1] = np.maximum(v[:-1], v[1:])
    bas = hauteur <= sol + tol
    contact = bas & (vc <= VITESSE_CONTACT)
    profondeur = np.clip(sol - plus_bas, 0.0, None)
    sous = profondeur > tol
    vol = plus_bas > sol + tol
    deux = contact[1:] & contact[:-1]
    temps = float(deux.sum()) * pas
    glisse = float(pas_h[deux].sum())
    vitesses = pas_h[deux] / pas / h if deux.any() else np.zeros(0)
    dixieme = max(1, len(plus_bas) // 10)
    derive = float(np.median(plus_bas[-dixieme:]) - np.median(plus_bas[:dixieme])) / h
    return {"hauteur_du_sol": round(sol, 5), "tolerance_contact_sur_taille": CONTACT_SOURCE,
            "derive_verticale_sur_taille": round(derive, 5),
            "penetration": {"max_sur_taille": round(float(profondeur.max()) / h, 5),
                            "part_du_temps": round(float(sous.mean()), 4),
                            "images": [int(t) for t in np.nonzero(sous)[0][:100]]},
            "vol": {"part_du_temps_sans_appui": round(float(vol.mean()), 4)},
            "glissement": {"temps_de_contact_s": round(temps, 4),
                           "vitesse_contact_max_tailles_s": VITESSE_CONTACT,
                           "temps_bas_et_rapide_s": round(float((bas & ~contact).sum()) * pas, 4),
                           "vitesse_moyenne_tailles_s": round(glisse / temps / h, 5) if temps > 0 else None,
                           "vitesse_tailles_s": _stats(vitesses, 5),
                           "articulations_d_appui": sorted({source["noms"][j] for j in np.nonzero(contact.any(0))[0]})}}


def _patinage(source: dict[str, Any], h: float, pas: float) -> dict[str, Any]:
    """Membres d'appui (hauteur basse du clip à portée d'appui) qui restent bas au moins PATINAGE_FENETRE_S sans
    jamais s'arrêter (vitesse horizontale minimale de la fenêtre > VITESSE_CONTACT) : ils patinent. Complète le
    glissement, qui ne compte que les contacts (bas ET lents) : un pied qui patine vite n'en est jamais un."""
    pos = source["positions"]
    hauteur = pos @ HAUT
    sol = hauteur_du_sol(pos, pas, h)
    horizontal = pos - hauteur[..., None] * HAUT
    v = np.zeros(hauteur.shape)
    if len(v) > 1:
        v[1:] = np.linalg.norm(np.diff(horizontal, axis=0), axis=2) / pas / h
        v[0] = v[1]
    basse = np.percentile(hauteur, 5, axis=0)
    candidats = np.nonzero(basse - sol <= PORTEE_APPUI_SOURCE * h)[0]
    fenetre = max(2, int(math.ceil(PATINAGE_FENETRE_S / pas)))
    plages = []
    for j in candidats:
        bas_et_rapide = (hauteur[:, j] <= basse[j] + CONTACT_SOURCE * h) & (v[:, j] > VITESSE_CONTACT)
        k = 0
        while k < len(bas_et_rapide):
            if not bas_et_rapide[k]:
                k += 1
                continue
            fin = k
            while fin + 1 < len(bas_et_rapide) and bas_et_rapide[fin + 1]:
                fin += 1
            if fin - k + 1 >= fenetre:
                plages.append({"articulation": source["noms"][j], "images": [int(k), int(fin)],
                               "duree_s": round((fin - k + 1) * pas, 3),
                               "vitesse_min_tailles_s": round(float(v[k:fin + 1, j].min()), 4)})
            k = fin + 1
    return {"fenetre_s": PATINAGE_FENETRE_S, "vitesse_min_tailles_s": VITESSE_CONTACT,
            "membres_d_appui": [source["noms"][j] for j in candidats], "plages": plages}


def _racine(source: dict[str, Any], h: float, pas: float) -> dict[str, Any]:
    racine = source["parents"].index(-1) if -1 in source["parents"] else 0
    p = source["positions"][:, racine]
    hor = p - (p @ HAUT)[:, None] * HAUT
    pas_h = np.linalg.norm(np.diff(p, axis=0), axis=1)
    chemin = float(np.linalg.norm(np.diff(hor, axis=0), axis=1).sum())
    net = float(np.linalg.norm(hor[-1] - hor[0]))
    vitesse = pas_h / pas / h
    q1, q3 = np.percentile(vitesse, [25, 75]) if len(vitesse) else (0.0, 0.0)
    tele = np.nonzero((vitesse > VITESSE_RACINE_MAX) & (vitesse > q3 + TUKEY_LOINTAIN * (q3 - q1)))[0]
    return {"articulation": source["noms"][racine], "chemin_horizontal_sur_taille": round(chemin / h, 4),
            "deplacement_net_sur_taille": round(net / h, 4), "chemin_m": round(chemin, 4), "net_m": round(net, 4),
            "amplitude_verticale_sur_taille": round(float(np.ptp(p @ HAUT)) / h, 4),
            "vitesse_max_tailles_s": round(float(vitesse.max()), 4) if len(vitesse) else 0.0,
            "teleportations": [int(t + 1) for t in tele]}


def _symetrie(source: dict[str, Any], h: float) -> dict[str, Any]:
    pos = source["positions"]
    racine = source["parents"].index(-1) if -1 in source["parents"] else 0
    rel = pos - pos[:, racine:racine + 1]
    couples = []
    inversions: list[dict[str, Any]] = []
    for k, da, db in jumeaux(source["parents"]):
        ca, cb = rel[:, da].mean(1), rel[:, db].mean(1)
        meme = np.linalg.norm(ca[1:] - ca[:-1], axis=1) + np.linalg.norm(cb[1:] - cb[:-1], axis=1)
        croise = np.linalg.norm(ca[1:] - cb[:-1], axis=1) + np.linalg.norm(cb[1:] - ca[:-1], axis=1)
        separes = np.linalg.norm(ca[:-1] - cb[:-1], axis=1) > SEPARATION_JUMEAUX * h
        echange = separes & (croise < RAPPORT_ECHANGE * meme)
        t_inv = [int(t + 1) for t in np.nonzero(echange)[0]]
        couples.append({"parent": source["noms"][k], "jumeaux": [source["noms"][da[0]], source["noms"][db[0]]],
                        "images_inversees": t_inv[:100]})
        for t in t_inv:
            inversions.append({"image": t, "jumeaux": [source["noms"][da[0]], source["noms"][db[0]]]})
    if not couples:
        return {"mesurable": False, "motif": "aucun couple de membres jumeaux dans la hiérarchie", "inversions": []}
    return {"mesurable": True, "couples": couples, "inversions": inversions[:200], "nombre": len(inversions)}


def _amplitudes(source: dict[str, Any]) -> dict[str, Any]:
    """Flexion à rebours des charnières des membres.

    Une articulation n'est examinée que si la STRUCTURE et la MESURE en font une charnière, jamais son nom : elle
    appartient à un membre (un sous-arbre jumeau), elle a un parent et un seul enfant, son segment amont et son
    segment aval sont alignés au repos (un genou, un coude tendus ; la cheville, à angle droit au repos, n'en est pas
    une), et elle plie autour d'un axe stable dans le repère de son parent. Son côté de flexion est celui de sa plus
    grande flexion ; la flexion de l'autre côté de l'alignement est l'hyperextension. Limite dite : une épaule qui ne
    bouge que dans un plan et qui passe au-dessus de l'horizontale réunit ces conditions ; le défaut reste donc
    « notable » (il classe, il n'écarte pas)."""
    pos, w, parents, noms = source["positions"], source["rotations"], source["parents"], source["noms"]
    repos = np.asarray(source["repos"], dtype=np.float64)
    enfants = [[k for k, q in enumerate(parents) if q == j] for j in range(len(parents))]
    membres = set()
    for _, da, db in jumeaux(parents):
        membres.update(da)
        membres.update(db)
    charnieres = []
    for j in sorted(membres):
        p = parents[j]
        if p < 0 or len(enfants[j]) != 1:
            continue
        c = enfants[j][0]
        ur, vr = repos[j] - repos[p], repos[c] - repos[j]
        if np.linalg.norm(ur) <= EPS_DIRECTION or np.linalg.norm(vr) <= EPS_DIRECTION:
            continue
        pli_repos = math.degrees(math.acos(float(np.clip(ur @ vr / (np.linalg.norm(ur) * np.linalg.norm(vr)), -1, 1))))
        if pli_repos > HYPEREXTENSION_MAX:
            continue
        u = np.einsum("tba,tb->ta", w[:, p], pos[:, j] - pos[:, p])       # dans le repère du parent
        v = np.einsum("tba,tb->ta", w[:, p], pos[:, c] - pos[:, j])
        nu, nv = np.linalg.norm(u, axis=1), np.linalg.norm(v, axis=1)
        ok = (nu > EPS_DIRECTION) & (nv > EPS_DIRECTION)
        if ok.sum() < 2:
            continue
        cosv = np.clip(np.einsum("ti,ti->t", u[ok], v[ok]) / (nu[ok] * nv[ok]), -1.0, 1.0)
        theta = np.degrees(np.arccos(cosv))
        if theta.max() < CHARNIERE_FLEXION_MIN:
            continue
        axe = np.cross(u[ok], v[ok])
        na = np.linalg.norm(axe, axis=1)
        poids = np.sin(np.radians(theta))
        bon = na > EPS_DIRECTION
        a = axe[bon] / na[bon, None]
        m = (a * poids[bon, None]).T @ a
        _, vecteurs = np.linalg.eigh(m)
        e = vecteurs[:, -1]
        stabilite = float(np.sum(poids[bon] * np.abs(a @ e)) / max(np.sum(poids[bon]), EPS_DIRECTION))
        if stabilite < CHARNIERE_STABILITE:
            continue
        signe = np.sign(axe @ e)
        plie = theta * np.where(signe == 0, 1.0, signe)
        cote = 1.0 if plie[np.argmax(np.abs(plie))] > 0 else -1.0
        hyper = float(np.max(-cote * plie))
        images = [int(t) for t in np.nonzero(ok)[0][(-cote * plie) > HYPEREXTENSION_MAX]]
        charnieres.append({"articulation": noms[j], "pli_au_repos_deg": round(pli_repos, 2),
                           "stabilite_axe": round(stabilite, 4), "flexion_max_deg": round(float(np.abs(plie).max()), 2),
                           "hyperextension_max_deg": round(max(hyper, 0.0), 2), "images_hors_amplitude": images[:100]})
    return {"charnieres": charnieres, "hyperextension_max_deg": HYPEREXTENSION_MAX,
            "hors_amplitude": [c for c in charnieres if c["hyperextension_max_deg"] > HYPEREXTENSION_MAX]}


def _torsions(source: dict[str, Any]) -> dict[str, Any]:
    """Torsion relative de chaque os à un seul enfant (rotation relative à son parent, décomposée en balancement et
    torsion autour de son axe de repos) : plus grande valeur absolue sur le clip."""
    tm = _tm()
    parents = source["parents"]
    locales = tm.locales_depuis_monde(source["rotations"], parents)
    enfants = [[k for k, q in enumerate(parents) if q == j] for j in range(len(parents))]
    par_os = {}
    for j, n in enumerate(source["noms"]):
        axe = source["axes_locaux"][j]
        if len(enfants[j]) != 1 or parents[j] < 0 or np.linalg.norm(axe) <= EPS_DIRECTION:
            continue
        tw = np.degrees(np.abs(tm.torsion(locales[:, j], axe)))
        par_os[n] = round(float(tw.max()), 2)
    pire = max(par_os.items(), key=lambda kv: kv[1]) if par_os else (None, 0.0)
    return {"par_os_max_deg": par_os, "max_deg": pire[1], "os_du_max": pire[0],
            "hors_amplitude": sorted(n for n, v in par_os.items() if v > TORSION_RELATIVE_MAX)}


def _tremblement(source: dict[str, Any], pas: float) -> dict[str, Any]:
    pos = source["positions"]
    n = len(pos)
    nyquist = 0.5 / pas
    if nyquist <= FREQUENCE_VOLONTAIRE:
        return {"mesurable": False, "motif": "cadence de %.1f images/s : la bande au-dessus de %.0f Hz n'est pas "
                                             "échantillonnée" % (1.0 / pas, FREQUENCE_VOLONTAIRE)}
    if n * pas < 1.0 / FREQUENCE_VOLONTAIRE * 4:
        return {"mesurable": False, "motif": "clip trop court pour séparer les fréquences"}
    racine = source["parents"].index(-1) if -1 in source["parents"] else 0
    sig = np.concatenate([pos - pos[:, racine:racine + 1], pos[:, racine:racine + 1]], axis=1)   # (T, J+1, 3)
    t = np.arange(n, dtype=np.float64)
    a = np.vstack([t, np.ones(n)]).T
    coef, *_ = np.linalg.lstsq(a, sig.reshape(n, -1), rcond=None)
    reste = sig.reshape(n, -1) - a @ coef
    puissance = np.abs(np.fft.rfft(reste, axis=0)) ** 2
    f = np.fft.rfftfreq(n, d=pas)
    haute = puissance[f > FREQUENCE_VOLONTAIRE].sum()
    totale = puissance[f > 0].sum()
    part = float(haute / totale) if totale > 0 else 0.0
    return {"mesurable": True, "part_au_dessus_de_6hz": round(part, 5), "frequence_hz": FREQUENCE_VOLONTAIRE}


def _boucle(source: dict[str, Any], h: float) -> dict[str, Any]:
    pos = source["positions"]
    racine = source["parents"].index(-1) if -1 in source["parents"] else 0
    rel = pos - pos[:, racine:racine + 1]
    ecart = float(np.sqrt(np.mean(np.sum((rel[-1] - rel[0]) ** 2, axis=1)))) / h
    pas_median = float(np.median(np.sqrt(np.mean(np.sum(np.diff(rel, axis=0) ** 2, axis=2), axis=1)))) / h
    rapport = ecart / pas_median if pas_median > 0 else None
    return {"ecart_sur_taille": round(ecart, 5), "pas_median_sur_taille": round(pas_median, 6),
            "rapport": None if rapport is None else round(rapport, 3),
            "boucle": bool(rapport is not None and rapport <= BOUCLE_PAS)}


def mesurer(source: str | Path | dict[str, Any], animation: int = 0) -> dict[str, Any]:
    """Mesure une source de mouvement. Rend un dictionnaire sérialisable ; `utilisable` n'est vrai que si la source
    a été mesurée et ne porte aucun défaut franc."""
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": None, "mesurable": False, "utilisable": False,
                               "motif": None, "limites": [], "defauts": []}
    if not isinstance(source, dict):
        rapport["fichier"] = str(source)
        try:
            source = lire(source, animation=animation)
        except SourceIllisible as exc:
            rapport["motif"] = str(exc)
            rapport["defauts"].append({"type": "illisible", "gravite": "franc", "detail": str(exc)})
            return rapport
    rapport["fichier"] = source.get("chemin")
    rapport["limites"] = list(source.get("limites", []))
    pas = float(source["pas_s"])
    n = len(source["positions"])
    j = len(source["noms"])
    h = taille(source)
    rapport["description"] = {"origine": source["origine"], "images": n, "articulations": j,
                              "cadence": round(1.0 / pas, 4) if pas > 0 else None,
                              "duree_s": round((n - 1) * pas, 4) if pas > 0 else None, "taille": round(h, 5)}
    if n < 2:
        rapport["motif"] = "clip d'une seule image : aucun mouvement à mesurer"
        rapport["defauts"].append({"type": "une_image", "gravite": "franc", "detail": rapport["motif"]})
        return rapport
    if not (pas > 0 and math.isfinite(pas)):
        rapport["motif"] = "pas de temps invalide (%r)" % pas
        rapport["defauts"].append({"type": "illisible", "gravite": "franc", "detail": rapport["motif"]})
        return rapport
    if h <= EPS_DIRECTION:
        rapport["motif"] = "squelette sans étendue au repos : aucune longueur de référence"
        rapport["defauts"].append({"type": "illisible", "gravite": "franc", "detail": rapport["motif"]})
        return rapport
    mesures = {"sauts": _sauts(source, pas), "figees": _figees(source, h), "sol": _sol(source, h, pas), "patinage": _patinage(source, h, pas),
               "racine": _racine(source, h, pas), "symetrie": _symetrie(source, h),
               "amplitudes": _amplitudes(source), "torsions": _torsions(source),
               "tremblement": _tremblement(source, pas),
               "boucle": _boucle(source, h)}
    rapport["mesures"] = mesures
    rapport["mesurable"] = True
    d = rapport["defauts"]
    if mesures["figees"]["fige"]:
        d.append({"type": "fige", "gravite": "franc", "detail": "aucune articulation ne bouge"})
    for ev in mesures["sauts"]["evenements"]:
        d.append({"type": "saut", "gravite": "franc", "images": ev["images"], "articulations": ev["articulations"],
                  "angle_max_deg": ev["angle_max_deg"], "torsion_seule": ev["torsion_seule"],
                  "detail": "rotation de %.0f° en une image (%s)" % (ev["angle_max_deg"], ", ".join(ev["natures"]))})
    if mesures["racine"]["teleportations"]:
        d.append({"type": "teleportation", "gravite": "franc", "images": mesures["racine"]["teleportations"][:20],
                  "detail": "la racine va plus vite que le plus rapide des sprinteurs"})
    if mesures["symetrie"].get("nombre"):
        d.append({"type": "gauche_droite_inversees", "gravite": "franc",
                  "images": sorted({i["image"] for i in mesures["symetrie"]["inversions"]})[:20],
                  "detail": "des membres jumeaux échangent leurs places d'une image à l'autre"})
    for c in mesures["amplitudes"]["hors_amplitude"]:
        d.append({"type": "hors_amplitude", "gravite": "notable", "articulations": [c["articulation"]],
                  "images": c["images_hors_amplitude"][:20],
                  "detail": "charnière pliée à rebours de %.0f° (au plus %.0f° publié)" % (
                      c["hyperextension_max_deg"], HYPEREXTENSION_MAX)})
    derive = mesures["sol"]["derive_verticale_sur_taille"]
    if abs(derive) > PENETRATION_FRANCHE:
        # le point le plus bas du corps change de hauteur au fil du clip de plus qu'un appui ne le permet : aucun sol
        # unique ne porte ce clip (transféré, le personnage flotte au début ou s'enfonce à la fin)
        d.append({"type": "derive_verticale", "gravite": "franc", "valeur": derive,
                  "detail": "le point le plus bas du corps %s de %.1f %% de la taille entre le début et la fin du clip"
                            % ("descend" if derive < 0 else "monte", 100 * abs(derive))})
    elif mesures["sol"]["penetration"]["max_sur_taille"] > PENETRATION_FRANCHE:
        d.append({"type": "penetration", "gravite": "franc", "images": mesures["sol"]["penetration"]["images"][:20],
                  "detail": "le corps s'enfonce de %.1f %% de sa taille sous son sol" % (
                      100 * mesures["sol"]["penetration"]["max_sur_taille"])})
    if mesures["torsions"]["hors_amplitude"]:
        d.append({"type": "torsion_relative", "gravite": "notable", "articulations": mesures["torsions"]["hors_amplitude"],
                  "valeur": mesures["torsions"]["max_deg"],
                  "detail": "torsion relative de %.0f° (%s) : plus d'un quart de tour autour du segment" % (
                      mesures["torsions"]["max_deg"], mesures["torsions"]["os_du_max"])})
    if mesures["patinage"]["plages"]:
        pl = mesures["patinage"]["plages"]
        d.append({"type": "patinage", "gravite": "notable", "articulations": sorted({p["articulation"] for p in pl}),
                  "images": sorted({i for p in pl for i in range(p["images"][0], p["images"][1] + 1)})[:20],
                  "valeur": max(p["duree_s"] for p in pl),
                  "detail": "un membre d'appui reste bas %.2f s sans jamais s'arrêter (il patine)"
                            % max(p["duree_s"] for p in pl)})
    v_gl = mesures["sol"]["glissement"]["vitesse_moyenne_tailles_s"]
    if v_gl is not None and v_gl > GLISSEMENT_NOTABLE:
        d.append({"type": "glissement", "gravite": "notable", "valeur": v_gl,
                  "detail": "les appuis glissent à %.3f taille/s" % v_gl})
    if mesures["figees"]["images_dupliquees"] and not mesures["figees"]["fige"]:
        d.append({"type": "images_dupliquees", "gravite": "notable", "valeur": mesures["figees"]["images_dupliquees"],
                  "images": mesures["figees"]["images"][:20], "detail": "images identiques à la précédente"})
    tr = mesures["tremblement"]
    if tr.get("mesurable") and tr["part_au_dessus_de_6hz"] > TREMBLEMENT_NOTABLE:
        d.append({"type": "tremblement", "gravite": "notable", "valeur": tr["part_au_dessus_de_6hz"],
                  "detail": "%.1f %% de la puissance au-dessus de 6 Hz" % (100 * tr["part_au_dessus_de_6hz"])})
    if not tr.get("mesurable"):
        rapport["limites"].append("tremblement : " + str(tr.get("motif")))
    if not mesures["sauts"]["borne_physique_mord"]:
        rapport["limites"].append("à %.0f images/s la borne physique (%.0f °/s) vaut plus d'un demi-tour par image : "
                                  "seuls le palier étalonné et la distribution du clip jugent les sauts"
                                  % (1.0 / pas, VITESSE_ANGULAIRE_MAX))
    rapport["utilisable"] = not any(x["gravite"] == "franc" for x in d)
    if not rapport["utilisable"]:
        rapport["motif"] = "; ".join(sorted({x["type"] for x in d if x["gravite"] == "franc"}))
    return rapport


# --------------------------------------------------------------------------- planche

def _axes_de_vue(source: dict[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    """(latéral, avant) horizontaux du corps à la première image : de l'un à l'autre des premiers jumeaux sous la
    racine (à défaut, l'axe X du repère de la racine)."""
    pos = source["positions"]
    lat = None
    for k, da, db in jumeaux(source["parents"]):
        u = pos[0, da].mean(0) - pos[0, db].mean(0)
        u = u - (u @ HAUT) * HAUT
        if np.linalg.norm(u) > EPS_DIRECTION:
            lat = u / np.linalg.norm(u)
            break
    if lat is None:
        racine = source["parents"].index(-1) if -1 in source["parents"] else 0
        u = source["rotations"][0, racine][:, 0]
        u = u - (u @ HAUT) * HAUT
        lat = u / np.linalg.norm(u) if np.linalg.norm(u) > EPS_DIRECTION else np.array([1.0, 0.0, 0.0])
    avant = np.cross(lat, HAUT)
    return lat, avant / np.linalg.norm(avant)


def choisir_instants(n_images: int, nombre: int = 8) -> list[int]:
    """Instants également répartis du premier au dernier."""
    nombre = max(1, min(nombre, n_images))
    return [int(round(x)) for x in np.linspace(0, n_images - 1, nombre)]


def _grille_d_instants(montres_pos: list[np.ndarray], montres: list[int], parents: list[int], couleur: list[str],
                       axe_h: np.ndarray, sol: float, haut_max: float, h: float, pas: float, racine: int,
                       sortie: Path, nom_vue: str) -> None:
    """Une vue (face ou profil) à tous les instants montrés, en grille de deux rangées, numérotés dans l'ordre de
    lecture ; sol et repères fixés au sol (ils défilent quand le sujet se déplace)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # Cadrage sur le volume balayé par les instants montrés (06/12/2026) : une case fixe d'1,12 taille de haut sur
    # 1,2 de large laissait un corps couché (pompes) sur un dixième de la case ; la case suit maintenant l'étendue
    # réelle (marge d'un dixième de taille), au moins une demi-taille de côté.
    ecarts = [np.abs((p - p[racine]) @ axe_h).max() for p in montres_pos]
    demi = max(0.3 * h, float(max(ecarts)) + 0.1 * h)
    bas, haut = -0.08 * h, max(0.5 * h, haut_max + 0.1 * h)
    enfants = {q for q in parents if q >= 0}
    centrales = [k for k in range(len(parents)) if k not in enfants and parents[k] >= 0 and couleur[k] == "#222222"]
    # la tête : l'extrémité de la chaîne centrale (hors membres jumeaux) la plus haute à la première image
    tete = max(centrales, key=lambda k: float(montres_pos[0][k] @ HAUT)) if centrales else None
    colonnes = int(math.ceil(len(montres_pos) / 2.0)) if len(montres_pos) > 1 else 1
    rangees = 2 if len(montres_pos) > 1 else 1
    l_cellule = 2.4
    h_cellule = l_cellule * (haut - bas) / (2 * demi) + 0.45
    fig = plt.figure(figsize=(l_cellule * colonnes, h_cellule * rangees), dpi=100)
    fig.patch.set_facecolor("white")
    for i, p in enumerate(montres_pos):
        c, r = i % colonnes, i // colonnes
        ax = fig.add_axes([c / colonnes + 0.006, 1 - (r + 1) / rangees + 0.01, 1.0 / colonnes - 0.012,
                           (h_cellule - 0.45) / h_cellule / rangees])
        centre = p[racine]
        x = (p - centre) @ axe_h
        y = p @ HAUT - sol
        for k, q in enumerate(parents):
            if q >= 0:
                ax.plot([x[q], x[k]], [y[q], y[k]], color=couleur[k], lw=3.4, solid_capstyle="round")
        ax.scatter(x, y, s=9, color="#111111", zorder=3)
        if tete is not None:
            ax.add_patch(plt.Circle((x[tete], y[tete]), 0.06 * h, color="#222222", zorder=4))
        ax.axhline(0.0, color="#6b4f2a", lw=2.2)
        c0 = float(centre @ axe_h)
        pas_rep = 0.25 * h
        k0 = math.floor((c0 - demi) / pas_rep)
        for k in range(k0, k0 + int(2 * demi / pas_rep) + 3):
            xr = k * pas_rep - c0
            if -demi <= xr <= demi:
                ax.plot([xr, xr], [0.0, -0.06 * h], color="#6b4f2a", lw=1.8)
        ax.set_xlim(-demi, demi)
        ax.set_ylim(bas, haut)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_color("#bbbbbb")
        ax.set_title("%d   (t=%.1f s)" % (i + 1, montres[i] * pas), loc="left", fontsize=17, fontweight="bold")
    fig.text(0.995, 0.002, "vue de %s" % nom_vue, ha="right", va="bottom", fontsize=10, color="#555555")
    fig.savefig(sortie, facecolor="white")
    plt.close(fig)


def planche(source: str | Path | dict[str, Any], sortie: str | Path, *, instants: int = 8,
            ordre: list[int] | None = None, figer: bool = False, titre: str | None = None) -> dict[str, Any]:
    """Rend la planche d'un squelette source : `instants` instants numérotés (deux rangées), en trois images — vue de
    face (`sortie`), vue de profil (`_profil`), trajet du bassin vu de dessus (`_dessus`) — à la résolution qu'un
    modèle de vision lit (768 px de côté). Sol et repères fixés au sol ; les deux côtés du corps (membres jumeaux)
    en rouge et en bleu. `ordre` : permutation des instants affichés (témoin dans le désordre) ; `figer` : le
    squelette de la première image à tous les instants (témoin immobile)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    if not isinstance(source, dict):
        source = lire(source)
    pos = np.asarray(source["positions"], dtype=np.float64)
    parents = source["parents"]
    pas = float(source["pas_s"])
    h = taille(source)
    lat, avant = _axes_de_vue(source)
    choisis = choisir_instants(len(pos), instants)
    montres = [choisis[i] for i in ordre] if ordre is not None else list(choisis)
    montres_pos = [pos[choisis[0]]] * len(montres) if figer else [pos[t] for t in montres]
    couleur = ["#222222"] * len(parents)
    for _, da, db in jumeaux(parents):
        for x in da:
            couleur[x] = "#d1495b"
        for x in db:
            couleur[x] = "#1d6fb8"
    racine = parents.index(-1) if -1 in parents else 0
    sol = hauteur_du_sol(pos, pas, h)
    haut_max = float((pos @ HAUT).max()) - sol
    sortie = Path(sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    profil = sortie.with_name(sortie.stem + "_profil" + sortie.suffix)
    _grille_d_instants(montres_pos, montres, parents, couleur, lat, sol, haut_max, h, pas, racine, sortie, "face")
    _grille_d_instants(montres_pos, montres, parents, couleur, avant, sol, haut_max, h, pas, racine, profil, "profil")
    # vue de dessus : trajet du bassin, instants numérotés, grille d'une demi-taille
    dessus = sortie.with_name(sortie.stem + "_dessus" + sortie.suffix)
    fig = plt.figure(figsize=(6.0, 6.0), dpi=100)
    ax = fig.add_axes([0.06, 0.06, 0.9, 0.86])
    xr = (pos[:, racine] - pos[0, racine]) @ lat
    yr = (pos[:, racine] - pos[0, racine]) @ avant
    if figer:
        xr, yr = np.zeros_like(xr), np.zeros_like(yr)
    elif ordre is None:
        ax.plot(xr, yr, color="#888888", lw=1.5)
    for i, t in enumerate(montres):
        tt = choisis[0] if figer else t
        ax.scatter([xr[tt]], [yr[tt]], s=60, color="#d1495b", zorder=3)
        ax.annotate(str(i + 1), (xr[tt], yr[tt]), textcoords="offset points", xytext=(5, 5), fontsize=13,
                    fontweight="bold")
    etendue = max(1.0 * h, float(np.max(np.abs(np.r_[xr, yr]))) + 0.25 * h)
    ax.set_xlim(-etendue, etendue)
    ax.set_ylim(-etendue, etendue)
    ax.set_aspect("equal")
    graduations = np.arange(-math.ceil(etendue / (0.5 * h)), math.ceil(etendue / (0.5 * h)) + 1) * 0.5 * h
    ax.set_xticks(graduations)
    ax.set_yticks(graduations)
    ax.set_xticklabels([])
    ax.set_yticklabels([])
    ax.grid(True, color="#dddddd")
    ax.set_title("top view: path of the pelvis (grid: half a body height)" if titre is None else titre, fontsize=10)
    fig.savefig(dessus, facecolor="white")
    plt.close(fig)
    return {"planche": str(sortie), "profil": str(profil), "dessus": str(dessus), "instants_images": montres,
            "instants_s": [round(t * pas, 3) for t in montres], "figee": bool(figer),
            "ordre": None if ordre is None else list(ordre)}


# --------------------------------------------------------------------------- respect de la phrase par la vision

QUESTION_PHRASE = (
    "These images show ONE person as a 3D stick-figure skeleton at {n} successive instants numbered 1 to {n} in "
    "reading order (left to right on the top row, then left to right on the bottom row). Image 1 is the FRONT view "
    "and image 2 the SIDE view of the same instants. The brown horizontal line is the floor; its small tick marks "
    "are FIXED on the ground, so ticks that shift between instants mean the person travels. The two sides of the "
    "body are drawn in red and blue. Image 3 is a top view of the path of the pelvis, with the same numbers.\n"
    "Requested motion: \"{texte}\".\n"
    "Its successive actions are:\n{actions}\n"
    "For EACH action, decide from the drawings only whether the skeleton clearly performs it, and at which "
    "instants. Then decide whether the person travels across the floor (moves away from its starting place by more "
    "than one step). Do not guess: if an action is not clearly drawn, answer false.\n"
    'Reply STRICTLY in JSON: {{"actions": [{{"rang": 1, "visible": true | false, "instants": [1, 2]}}], '
    '"se_deplace": true | false}}'
)


QUESTION_COMPARATIVE = (
    "These images show ONE person as a 3D stick-figure skeleton at {n} successive instants numbered 1 to {n} in "
    "reading order (left to right on the top row, then left to right on the bottom row). Image 1 is the FRONT view "
    "and image 2 the SIDE view of the same instants. The brown horizontal line is the floor; its small tick marks "
    "are FIXED on the ground, so ticks that shift between instants mean the person travels. The two sides of the "
    "body are drawn in red and blue. Image 3 is a top view of the path of the pelvis, with the same numbers.\n"
    "Exactly ONE of the following descriptions is the motion drawn:\n{options}\n"
    "Compare the drawings with EACH description, then choose the one that matches best.\n"
    'Reply STRICTLY in JSON: {{"choix": "<letter>"}}'
)
LETTRES = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def question_comparative(textes: list[str], instants: int) -> str:
    """Choix forcé entre plusieurs phrases (ajout du 06/12/2026). Mesuré le 05/12/2026 : à la question « l'action
    est-elle visible ? » le juge de vision répond oui à 35 % des planches des AUTRES demandes ; un choix entre
    phrases ne peut pas tout accepter, et sa fiabilité se mesure comme celle du juge de phrase (matrice, hasard
    = 1/nombre de phrases)."""
    options = "\n".join("%s) %s" % (LETTRES[i], " ".join(str(t).split())) for i, t in enumerate(textes))
    return QUESTION_COMPARATIVE.format(n=instants, options=options)


def lire_choix(reponse: Any, nombre: int) -> int | None:
    """Indice de la phrase choisie (0..nombre-1), ou None si la réponse n'est pas au contrat."""
    if not isinstance(reponse, dict):
        return None
    c = str(reponse.get("choix", "")).strip().strip(")").strip().upper()
    if len(c) == 1 and c in LETTRES[:nombre]:
        return LETTRES.index(c)
    return None


def choisir_phrase(rendu: dict[str, Any], textes: list[str], vision: Callable[[list[str], str], Any],
                   ordres: int = 2) -> dict[str, Any]:
    """La planche `rendu` (de `planche`) jugée par choix forcé entre `textes`, sous `ordres` permutations
    circulaires (un juge qui choisit par position et non par contenu change de réponse) ; `textes[0]` est la phrase
    demandée. Rend les choix (indices dans `textes`) et si tous désignent la phrase demandée."""
    n = len(textes)
    images = [rendu["planche"], rendu["profil"], rendu["dessus"]]
    choix, reponses = [], []
    for k in range(max(1, min(ordres, n))):
        ordre = [(i + k) % n for i in range(n)]
        q = question_comparative([textes[i] for i in ordre], len(rendu["instants_images"]))
        try:
            brut = vision(images, q)
        except Exception as exc:  # noqa: BLE001 - une vision en panne : choix non lu
            brut = {"erreur": "%s: %s" % (type(exc).__name__, exc)}
        reponses.append(brut)
        i = lire_choix(brut, n)
        choix.append(None if i is None else ordre[i])
    return {"choix": choix, "reponses": reponses, "respecte": bool(choix) and all(c == 0 for c in choix),
            "lus": sum(c is not None for c in choix)}


def question_phrase(texte: str, actions: list[str], instants: int) -> str:
    lignes = "\n".join("%d) %s" % (i + 1, a) for i, a in enumerate(actions))
    return QUESTION_PHRASE.format(n=instants, texte=" ".join(str(texte).split()), actions=lignes)


def _lire_reponse(reponse: Any, nombre: int, instants: int) -> dict[str, Any] | None:
    """Réponse de vision au contrat, ou None. Les instants hors de 1..n sont écartés."""
    if not isinstance(reponse, dict) or not isinstance(reponse.get("actions"), list):
        return None
    vues: list[dict[str, Any]] = [{"rang": i + 1, "visible": None, "instants": []} for i in range(nombre)]
    for k, a in enumerate(reponse["actions"]):
        if not isinstance(a, dict):
            continue
        rang = a.get("rang", k + 1)
        try:
            rang = int(rang)
        except (TypeError, ValueError):
            rang = k + 1
        if not 1 <= rang <= nombre:
            continue
        v = a.get("visible")
        if isinstance(v, str) and v.strip().casefold() in ("true", "false"):
            v = v.strip().casefold() == "true"
        ins = []
        for x in a.get("instants") or []:
            try:
                x = int(x)
            except (TypeError, ValueError):
                continue
            if 1 <= x <= instants:
                ins.append(x)
        vues[rang - 1] = {"rang": rang, "visible": v if isinstance(v, bool) else None, "instants": sorted(set(ins))}
    dep = reponse.get("se_deplace")
    if isinstance(dep, str) and dep.strip().casefold() in ("true", "false"):
        dep = dep.strip().casefold() == "true"
    return {"actions": vues, "se_deplace": dep if isinstance(dep, bool) else None}


def _dans_l_ordre(lue: dict[str, Any]) -> bool | None:
    """Les actions vues le sont-elles dans l'ordre demandé ? (premier instant de chacune, non décroissant)."""
    debuts = []
    for a in lue["actions"]:
        if a["visible"] is not True:
            return None
        if not a["instants"]:
            return None
        debuts.append(min(a["instants"]))
    return all(x <= y for x, y in zip(debuts, debuts[1:]))


def _toutes_vues(lue: dict[str, Any] | None) -> bool | None:
    if lue is None:
        return None
    vis = [a["visible"] for a in lue["actions"]]
    if any(v is None for v in vis):
        return None
    return all(vis)


def _aucune_vue(lue: dict[str, Any] | None) -> bool | None:
    if lue is None:
        return None
    vis = [a["visible"] for a in lue["actions"]]
    if any(v is None for v in vis):
        return None
    return not any(vis)


def juger_phrase(source: str | Path | dict[str, Any], texte: str, actions: list[str], dossier: str | Path, *,
                 vision: Callable[[list[str], str], Any] | None, instants: int = 8,
                 nom: str = "candidat") -> dict[str, Any]:
    """Le mouvement montre-t-il la phrase ? Juge la planche du candidat, puis deux témoins : le même squelette figé
    (aucune action ne doit y être vue) et, quand la phrase enchaîne plusieurs actions, les mêmes instants dans
    l'ordre inverse (l'ordre ne doit pas y être tenu). Le juge ne conclut que s'il sépare ses témoins ; sinon le
    respect est « non jugé », avec le motif. `vision(images, question)` rend la réponse JSON du modèle (injecté)."""
    rapport: dict[str, Any] = {"schema": SCHEMA_PHRASE, "texte": texte, "actions": list(actions), "verdict": "non_juge",
                               "motif": None, "planches": {}, "reponses": {}, "temoins": {}}
    actions = [" ".join(str(a).split()) for a in actions if str(a).strip()]
    if not actions:
        rapport["motif"] = "aucune action lue dans la demande : rien à chercher sur la planche"
        return rapport
    if vision is None:
        rapport["motif"] = "aucun modèle de vision : le respect de la phrase n'est pas jugé"
        return rapport
    dossier = Path(dossier)
    try:
        if not isinstance(source, dict):
            source = lire(source)
    except SourceIllisible as exc:
        rapport["motif"] = "source illisible : %s" % exc
        return rapport
    question = question_phrase(texte, actions, instants)
    rapport["question"] = question
    planches = {"candidat": planche(source, dossier / ("%s_planche.png" % nom), instants=instants),
                "fige": planche(source, dossier / ("%s_temoin_fige.png" % nom), instants=instants, figer=True)}
    if len(actions) > 1:
        n = len(planches["candidat"]["instants_images"])
        planches["inverse"] = planche(source, dossier / ("%s_temoin_inverse.png" % nom), instants=instants,
                                      ordre=list(range(n - 1, -1, -1)))
    rapport["planches"] = planches
    lues: dict[str, Any] = {}
    for cle, p in planches.items():
        try:
            brut = vision([p["planche"], p["profil"], p["dessus"]], question)
        except Exception as exc:  # noqa: BLE001 - une vision en panne rend « non jugé », jamais un succès
            rapport["reponses"][cle] = {"erreur": "%s: %s" % (type(exc).__name__, str(exc)[:300])}
            rapport["motif"] = "modèle de vision indisponible (%s)" % type(exc).__name__
            return rapport
        rapport["reponses"][cle] = brut
        lues[cle] = _lire_reponse(brut, len(actions), len(p["instants_images"]))
    if any(v is None for v in lues.values()):
        rapport["motif"] = "réponse de vision hors contrat"
        return rapport
    c, f = lues["candidat"], lues["fige"]
    temoins = {"fige_refuse": _aucune_vue(f)}
    if "inverse" in lues:
        ordre_inverse = _dans_l_ordre(lues["inverse"])
        toutes_inverse = _toutes_vues(lues["inverse"])
        # Une réponse incomplète ne prouve pas que le juge a refusé le témoin.
        temoins["inverse_refuse"] = True if toutes_inverse is False else (
            None if ordre_inverse is None else not ordre_inverse)
    rapport["temoins"] = temoins
    rapport["lecture"] = lues
    separe = all(v is True for v in temoins.values())
    rapport["juge_separe"] = separe
    toutes = _toutes_vues(c)
    ordre = _dans_l_ordre(c) if len(actions) > 1 else (True if toutes else None)
    rapport["candidat"] = {"toutes_vues": toutes, "dans_l_ordre": ordre, "se_deplace_vu": c["se_deplace"]}
    if not separe:
        rates = [k for k, v in temoins.items() if v is not True]
        rapport["motif"] = ("le juge de vision ne sépare pas ses témoins (%s) : il faudrait un modèle d'appariement "
                            "texte/mouvement" % ", ".join(rates))
        return rapport
    if toutes is True and (ordre is True):
        rapport["verdict"] = "respecte"
    elif toutes is None:
        rapport["motif"] = "réponse incomplète sur les actions"
    else:
        rapport["verdict"] = "ne_respecte_pas"
        manque = [actions[a["rang"] - 1] for a in c["actions"] if a["visible"] is not True]
        rapport["motif"] = ("action(s) non vue(s) : %s" % "; ".join(manque)) if manque else "actions hors d'ordre"
    return rapport


# --------------------------------------------------------------------------- ligne de commande

def main(arguments: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Mesure d'une source de mouvement (BVH ou clip glTF), seule.")
    ap.add_argument("fichiers", nargs="+")
    ap.add_argument("--planche", help="dossier où rendre la planche de chaque fichier")
    ap.add_argument("--sortie", help="fichier JSON (sinon : sortie standard)")
    a = ap.parse_args(arguments)
    rapports = []
    for f in a.fichiers:
        r = mesurer(f)
        if a.planche and r.get("mesurable"):
            r["planche"] = planche(f, Path(a.planche) / (Path(f).stem + "_planche.png"))
        rapports.append(r)
    texte = json.dumps(rapports if len(rapports) > 1 else rapports[0], ensure_ascii=False, indent=1)
    if a.sortie:
        Path(a.sortie).parent.mkdir(parents=True, exist_ok=True)
        Path(a.sortie).write_text(texte, encoding="utf-8")
    else:
        print(texte)
    return 0 if all(r.get("mesurable") for r in rapports) else 2


if __name__ == "__main__":
    sys.exit(main())
