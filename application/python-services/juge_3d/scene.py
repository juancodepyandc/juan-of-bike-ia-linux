"""Cohérence d'une scène faite de plusieurs objets : combien il y en a, sur quoi chacun repose, s'ils se traversent.

Une scène livrée (deux personnages face à face, une pièce meublée, un paysage) n'est pas un objet : mesurée d'un
bloc, un drap de fond la fait passer pour une coque et deux sujets qui se touchent pour un seul. Ce module la
découpe d'abord en objets, puis mesure chacun SEUL et leurs relations. La verticale est +Y (convention glTF).

**Découpe en objets.** Une pièce est un exemplaire d'un nœud du fichier qui porte un maillage (chaque nœud qui
instancie un même maillage, et chaque exemplaire de l'extension EXT_mesh_gpu_instancing, est une pièce) ; quand
tout le fichier tient dans un seul nœud, une pièce est une composante connexe après soudure des sommets
confondus. Un nœud n'est jamais coupé. Deux pièces d'un même sous-arbre du fichier (deux enfants d'un nœud de
regroupement, ou deux composantes d'un maillage fusionné) ne forment un seul objet que si la géométrie le
justifie, selon trois lois :

- *portée ensemble* : une pièce qui repose sur plusieurs pièces, en équilibre sur leur réunion mais sur aucune
  d'elles seule ni sur aucun autre de ses supports seul (le sol compris), fait corps avec elles (un plateau sur
  quatre pieds) ;
- *accrochée* : une pièce qui touche une autre pièce et qui ne tient pas seule — rien ne la porte par-dessous,
  ou son centre de masse sort de ce qui la porte — tient par ce contact quand il passe par ses flancs plutôt que
  par son dessous (une mèche qui pend, un cadre au mur, un montant emboîté dans une douille). Une pièce posée
  par-dessous sur une autre et qui en tomberait (une planche en porte-à-faux) reste distincte : elle est posée,
  pas fixée. « Par ses flancs » se mesure : parmi les points de sa surface qui touchent l'autre pièce (tirés selon
  l'aire), ceux qui ne sont pas au point le plus bas de leur colonne verticale sont au moins aussi nombreux ;
- *surface sans volume propre* (composantes d'un même maillage seulement) : une pièce que `solidite`, mesurant
  la pièce seule, dit plaque ou coque, et qui touche une autre pièce, n'enferme pas de matière à elle : c'est un
  détail de la surface qu'elle touche (un bouton, une grille, un éclat de la même peau) et elle rejoint la plus
  grande des pièces touchées. Entre nœuds distincts cette loi ne vaut pas : un tapis, une nappe, un drap rangés
  sous le même parent qu'une chaise ou une table restent des objets.

Tout autre contact laisse deux objets : un objet posé et en équilibre sur un seul support (un cube sur une table),
deux objets juxtaposés qui reposent chacun sur quelque chose, un objet posé qui tomberait. La découpe ne lit ni
l'orientation des faces ni l'intérieur visible : un trou de quelques triangles ou des normales retournées ne
changent pas le nombre d'objets. Les cas que la géométrie ne tranche pas sont écrits dans « limites ».

**Lecture.** Un nœud à peau est posé par ses articulations (somme pondérée des repères articulation × matrice
inverse de liaison, pose du fichier sans animation) : glTF ignore le repère du nœud qui porte un maillage à peau.
Une instance dont toutes les faces sont d'aire nulle (nœud écrasé à l'échelle 0) n'est pas mesurée et est dite.
Une géométrie qui tient tout entière dans un plan (une face, une nappe seule) n'est pas une scène : rien n'y a
d'épaisseur, rien ne s'y pose ni ne s'y traverse.

**Sol.** Le sol est une pièce « plate en bas » quand il en existe une : épaisseur verticale médiane (écart entre
la plus haute et la plus basse surface de chaque colonne verticale) sous 5 % de sa largeur — la définition d'une
plaque dans `solidite` —, point le plus bas au niveau du point le plus bas de la scène, emprise couvrant au moins
la moitié de l'emprise des autres pièces. Sa hauteur est la médiane de sa surface supérieure. Sinon le sol est le
plan horizontal qui passe par le point le plus bas de la scène. Un objet seul se mesure ainsi comme une scène
d'un objet posé sur le plan de ses points les plus bas.

**Appui.** Pour chaque objet, des rayons verticaux, un par pixel d'une grille posée sur son emprise, donnent dans
chaque colonne son point le plus bas et les surfaces des autres objets (tramage exact de `solidite`). Dans une
colonne, la surface qui porte l'objet est la plus haute surface d'un autre objet sous son point le plus bas, ou,
quand ce point est DANS un autre objet (parité des surfaces au-dessus de lui pour un volume fermé, surface
traversée pour une nappe), la surface par laquelle il y est entré. L'écart est la différence de hauteur,
rapportée à la hauteur de l'objet : 0 posé, positif il flotte, négatif il s'enfonce ; l'écart de l'objet est le
plus petit de ses colonnes. La part portée est la part de l'emprise où l'écart ne dépasse pas la tolérance de
contact (0,5 % de la diagonale de l'objet, comme `solidite`) : sous un fond courbe, c'est la part de l'emprise à
moins de cette tolérance du support, pas une aire de contact, et elle suit la facette du maillage (rapportée
avec sa tolérance). Une surface fermée enfermée dans l'objet a, par parité, ses deux faces au-dessus de son point
le plus bas et ne le porte donc nulle part ; une nappe sans volume qui tient tout entière dans la boîte de l'objet,
au-dessus de son point le plus bas (une membrane prise dans un bloc), ne le porte pas. Tout autre objet peut le
porter, même s'il est plus haut que son point le plus bas ou plus étroit que lui (un pot sur une étagère murale dont
une tige pend plus bas que la planche, une tablette plus étroite que le feuillage qu'elle porte).

**Interpénétration.** Pour chaque paire d'objets dont les boîtes se touchent : part de la surface de l'un (points
tirés uniformément selon l'aire, déterministes) qui se trouve dans le volume fermé de l'autre. Un point est dedans
quand, le long de trois directions génériques, les rayons vers l'avant ET vers l'arrière traversent chacun un
nombre impair de fois la surface de l'autre (calcul exact, triangle par triangle), en ignorant les traversées à
moins de la tolérance de contact. Un point posé SUR la surface de l'autre est tranché par la matière : on fait un
pas de la tolérance de contact, de part et d'autre de sa face, vers le côté qui est dans son propre objet ; il est
dedans quand ce pas tombe dans l'autre. Un cube posé sur une table (sa matière est au-dessus du plateau) ou deux
cubes accolés (leurs matières sont de part et d'autre de la face commune) se touchent sans se traverser ; deux
exemplaires confondus (même surface au même endroit) se traversent entièrement. Un objet dont toute la surface est
dans l'autre y est inclus. La parité d'une surface sans arête libre est exacte quelle que soit l'orientation de
ses faces : l'erreur admise sur une inclusion est alors celle du tirage (un point) ; pour une surface fermée à la
mesure près (arêtes libres, intérieur visible sous au plus 1 % des rayons), c'est cet intérieur visible, rapporté
avec la paire. La même mesure est faite contre le sol.

**Équilibre.** Pour chaque objet fermé, centre de masse (densité uniforme, exact par tétraèdres) projeté sur
l'enveloppe convexe de ses colonnes portées : dedans ou dehors, marge rapportée au diamètre de cet appui.

**Échelles et occupation.** Dimensions dans l'unité du fichier (boîte du fichier, et emprise par le plus petit
rectangle qui la contient, qui ne change pas quand on tourne autour de la verticale), rapports de taille à
l'objet le plus grand, part du volume de la boîte de la scène occupée par la réunion des volumes fermés
(intervalles des rayons verticaux), distance de chaque objet à son plus proche voisin. Les nombres sont rendus à
neuf chiffres significatifs, jamais à un nombre fixe de décimales : un fichier en kilomètres ou en microns garde
toute sa précision.

**Coque tournée vers l'intérieur.** La parité ne lit pas l'orientation des faces : une surface fermée est un plein.
Quand une surface sans arête libre, orientée de façon cohérente (chaque arête parcourue une fois dans chaque sens),
a un volume signé négatif — toutes ses faces regardent vers l'intérieur, comme une pièce d'habitation modelée en
creux pour être vue du dedans — et qu'un autre objet a de sa matière dedans, la géométrie ne tranche pas entre un
plein retourné et une cavité : la mesure reste celle du plein, et la réserve est écrite sur la paire et dans
« limites ».

**Budget.** Les 64 plus grandes pièces sont examinées en détail. Au-delà, aucune pièce n'est rattachée sans examen :
une petite pièce qui touche (distance mesurée jusqu'aux triangles, à la tolérance de contact) une pièce examinée autre
que le sol, ou une autre petite pièce, passe par les mêmes trois lois, de proche en proche, dans la limite d'un
budget de calcul ; toute autre est un objet, compté et nommé dans `appui.non_examines`. Le sol ne réunit jamais rien :
cent objets posés sur lui restent cent objets. Quand un budget de calcul est atteint, le nombre d'objets est un
majorant (les lois ne font que réunir) et le rapport le dit. `sans_appui` ne parle que des objets examinés.

Le module mesure ; il ne juge pas : c'est le verdict, qui connaît la demande, qui dit si un objet devait flotter
(un oiseau en vol) ou s'il fallait deux sujets plutôt qu'un. Toutes les parts suivent l'aire ou l'emprise, jamais
le nombre de sommets : raffiner le maillage ne les change pas.

Usage : python -m juge_3d.scene FICHIER [FICHIER...]
"""
from __future__ import annotations

import json
import math
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from juge_3d import maillage as lecture
from juge_3d import solidite

SCHEMA = "aurora.juge-3d.scene.v1"
VERTICALE = np.array([0.0, 1.0, 0.0])
FORMATS = (".glb", ".stl", ".obj", ".ply")
COMPRESSIONS = ("KHR_draco_mesh_compression", "EXT_meshopt_compression")

# Définitions géométriques et budgets de calcul (aucun n'est un seuil de qualité).
CONTACT_RELATIF = solidite.CONTACT_RELATIF          # deux surfaces à moins de 0,5 % de la diagonale se touchent
RESOLUTION_APPUI = 128                              # rayons verticaux par côté de l'emprise d'un objet
RESOLUTION_SCENE = 256                              # rayons verticaux par côté de l'emprise de la scène
POINTS_PAR_OBJET = 16384                            # points tirés sur la surface d'un objet ou d'une pièce
CANDIDATS_DISTANCE = 64                             # points les plus proches affinés par distance exacte aux triangles
VOISINS_DISTANCE = 8                                # triangles examinés autour de chacun de ces points
# Une surface sans arête libre enferme un volume, exactement. Une surface percée n'en enferme un qu'à une erreur
# près : la parité d'un rayon ne se trompe que s'il passe par une ouverture, et la part des rayons qui voient
# l'intérieur (`solidite`) borne cette erreur. Au plus 1 % de rayons trompés, le volume, le centre de masse et
# les parts mesurées dedans sont rendus, avec cette erreur. Cette borne ne décide ni du nombre d'objets ni de
# leur regroupement.
INTERIEUR_VISIBLE_FERME = 0.01
# Un point posé sur la surface d'un autre objet est tranché par un pas d'une tolérance de contact dans sa propre
# matière : au-delà, le pas sortirait des pièces minces. Ce pas est lu avec un huitième de tolérance, pour que les
# surfaces confondues qu'il vient de quitter comptent et que seule une bande d'un huitième de tolérance le long
# des arêtes reste indécise.
PAS_DE_MATIERE = 1.0
TOLERANCE_DU_PAS = 0.125
CHIFFRES_SIGNIFICATIFS = 9                         # au-delà de la précision d'un fichier en float32 (7 chiffres)
PLAN_RELATIF = 1e-6                                 # épaisseur d'une géométrie plane : la tolérance de la soudure
SOL_EPAISSEUR_SUR_LARGEUR = solidite.PLAQUE_EPAISSEUR_SUR_LARGEUR
SOL_COUVRE = 0.5                                    # le sol est sous la majorité de l'emprise des autres pièces
PIECES_ANALYSEES = 64                               # pièces soumises aux lois de regroupement (les plus grandes)
# Au-delà, une petite pièce ne rejoint un objet que par les mêmes lois : celles qui touchent, d'un contact mesuré, une
# pièce examinée autre que le sol (ou une autre petite pièce) y passent, au plus PIECES_AU_CONTACT de plus, et au
# plus MESURES_DE_CONTACT distances exactes sont prises pour le savoir. Budgets de calcul : quand l'un est atteint, le
# nombre d'objets est un majorant (les lois ne font que réunir) et le rapport le dit.
PIECES_AU_CONTACT = 256
MESURES_DE_CONTACT = 1024
RESOLUTION_FORME_PIECE = 128                        # rayons par côté pour la forme d'une pièce pendant la découpe
PAIRES_PAR_LOT = 4_000_000                          # couples point × triangle examinés d'un coup
CELLULES_MAX = 20_000_000                           # couples triangle × cellule d'une grille de recherche
# Trois directions génériques (aucune n'est parallèle à un axe, à une diagonale ou à une autre) : un rayon qui
# frôlerait une arête dans l'une ne la frôle pas dans les deux autres, d'où le vote à la majorité.
DIRECTIONS_DE_PARITE = np.array([[0.3170, 0.8540, 0.4128], [-0.7745, 0.2330, 0.5880], [0.5402, -0.3367, 0.7712]])
DIRECTIONS_DE_PARITE = DIRECTIONS_DE_PARITE / np.linalg.norm(DIRECTIONS_DE_PARITE, axis=1, keepdims=True)
_NOMBRE_PLASTIQUE = 1.32471795724474602596
# Décalage des rayons verticaux dans leur pixel : les parties fractionnaires de 1/φ et de 1/√2, jamais égales à
# une fraction simple, et différentes l'une de l'autre (une diagonale à 45° ne passe par aucun rayon).
DECALAGE_DES_RAYONS = (0.6180339887498949, 0.7071067811865476)
SOL = "sol"


class _Illisible(Exception):
    """Le fichier ne se lit pas : son motif devient celui du rapport non mesurable."""


# --------------------------------------------------------------------------- lecture

@dataclass
class _Scene:
    sommets: np.ndarray
    faces: np.ndarray
    instance: np.ndarray                     # instance de nœud de chaque face
    instances: list[dict[str, Any]]          # nœud, nom, racine (sous-arbre du fichier)
    noms_de_noeuds: dict[int, str]
    sous_arbres: dict[int, frozenset]        # nœud -> instances qu'il contient (lui compris)
    limites: list[str] = field(default_factory=list)


def _entier(v: Any, borne: int | None = None) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0 and (borne is None or v < borne)


def _nombres(v: Any, n: int) -> bool:
    return (isinstance(v, list) and len(v) == n and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                        and math.isfinite(x) for x in v))


def _decoder_glb(octets: bytes) -> tuple[dict, bytes]:
    """Conteneur GLB contrôlé : chaque bloc est borné par ce que le fichier contient vraiment."""
    if len(octets) < 20:
        raise _Illisible("GLB trop court pour un en-tête (%d octets)" % len(octets))
    signature, version, longueur = struct.unpack_from("<4sII", octets, 0)
    if signature != b"glTF":
        raise _Illisible("pas un GLB : signature absente")
    if version != 2:
        raise _Illisible("version de GLB non lue : %d (2 attendue)" % version)
    if longueur > len(octets):
        raise _Illisible("GLB tronqué : l'en-tête annonce %d octets, le fichier en a %d" % (longueur, len(octets)))
    blocs, position = [], 12
    while position + 8 <= longueur:
        taille, genre = struct.unpack_from("<I4s", octets, position)
        if position + 8 + taille > longueur:
            raise _Illisible("GLB tronqué : un bloc annonce %d octets, il en reste %d" % (taille, longueur - position - 8))
        blocs.append((genre, octets[position + 8:position + 8 + taille]))
        position += 8 + taille
    if not blocs or blocs[0][0] != b"JSON":
        raise _Illisible("GLB sans bloc JSON en tête")
    try:
        gltf = json.loads(blocs[0][1].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as erreur:
        raise _Illisible("JSON du GLB illisible (%s)" % erreur) from None
    if not isinstance(gltf, dict):
        raise _Illisible("JSON du GLB illisible : un objet est attendu")
    binaire = next((contenu for genre, contenu in blocs[1:] if genre == b"BIN\0"), b"")
    return gltf, binaire


def _liste(gltf: dict, cle: str) -> list:
    valeur = gltf.get(cle, [])
    if not isinstance(valeur, list) or not all(isinstance(x, dict) for x in valeur):
        raise _Illisible("GLB incohérent : « %s » n'est pas une liste d'objets" % cle)
    return valeur


def _controler_accesseur(gltf: dict, binaire: bytes, index: Any, types: tuple[str, ...]) -> None:
    from monde import glb_lecture

    accesseurs, vues = _liste(gltf, "accessors"), _liste(gltf, "bufferViews")
    if not _entier(index, len(accesseurs)):
        raise _Illisible("GLB incohérent : accesseur %r inexistant" % (index,))
    acc = accesseurs[index]
    nombre, genre, code = acc.get("count"), acc.get("type"), acc.get("componentType")
    if not _entier(nombre) or genre not in types or code not in glb_lecture.TYPES:
        raise _Illisible("GLB incohérent : accesseur %d mal décrit" % index)
    if "sparse" in acc:
        raise _Illisible("accesseur %d creux (sparse) : valeurs non lues ici" % index)
    if "bufferView" not in acc or nombre == 0:
        return
    if not _entier(acc["bufferView"], len(vues)) or not _entier(acc.get("byteOffset", 0)):
        raise _Illisible("GLB incohérent : accesseur %d mal placé" % index)
    vue = vues[acc["bufferView"]]
    debut, taille, pas = vue.get("byteOffset", 0), vue.get("byteLength"), vue.get("byteStride")
    if not (_entier(debut) and _entier(taille)) or vue.get("buffer", 0) != 0:
        raise _Illisible("GLB incohérent : vue %d mal décrite ou tampon externe" % acc["bufferView"])
    tampons = _liste(gltf, "buffers")
    if tampons and "uri" in tampons[0]:
        raise _Illisible("géométrie dans un tampon externe, non lue ici")
    if debut + taille > len(binaire):
        raise _Illisible("GLB incohérent : la vue %d déborde du bloc binaire" % acc["bufferView"])
    element = glb_lecture.COMPOSANTES[genre] * np.dtype(glb_lecture.TYPES[code]).itemsize
    if pas is not None and (not _entier(pas) or pas < element):
        raise _Illisible("GLB incohérent : pas de la vue %d invalide" % acc["bufferView"])
    if acc.get("byteOffset", 0) + (pas or element) * (nombre - 1) + element > taille:
        raise _Illisible("GLB incohérent : l'accesseur %d déborde de sa vue" % index)


def _valeurs(gltf: dict, binaire: bytes, index: Any, types: tuple[str, ...], quoi: str) -> np.ndarray:
    from monde import glb_lecture

    _controler_accesseur(gltf, binaire, index, types)
    v = glb_lecture.accesseur(gltf, binaire, index)
    if not np.isfinite(v).all():
        raise _Illisible("%s non finis (NaN ou infini)" % quoi)
    return v


def _exemplaires(gltf: dict, binaire: bytes, noeud: dict, i: int) -> list[np.ndarray] | None:
    """Repères locaux des exemplaires EXT_mesh_gpu_instancing du nœud, ou None pour un nœud dessiné une fois."""
    from monde import glb_lecture

    extension = (noeud.get("extensions") or {}).get("EXT_mesh_gpu_instancing")
    if extension is None:
        return None
    attributs = extension.get("attributes") if isinstance(extension, dict) else None
    if not isinstance(attributs, dict) or not attributs:
        raise _Illisible("GLB incohérent : instanciation du nœud %d sans attribut lisible" % i)
    valeurs = {}
    for nom, cle, genre in (("TRANSLATION", "translation", "VEC3"), ("ROTATION", "rotation", "VEC4"),
                            ("SCALE", "scale", "VEC3")):
        if nom in attributs:
            valeurs[cle] = _valeurs(gltf, binaire, attributs[nom], (genre,), "exemplaires du nœud %d" % i)
    if not valeurs:
        raise _Illisible("GLB incohérent : instanciation du nœud %d sans translation, rotation ni échelle" % i)
    nombres = {len(v) for v in valeurs.values()}
    if len(nombres) != 1:
        raise _Illisible("GLB incohérent : les attributs d'instanciation du nœud %d n'ont pas le même nombre "
                         "d'exemplaires" % i)
    return [glb_lecture._trs({cle: [float(x) for x in v[k]] for cle, v in valeurs.items()})
            for k in range(nombres.pop())]


def _matrices_de_peau(gltf: dict, binaire: bytes, peau: dict, monde: dict[int, np.ndarray], noeuds: list,
                      noms: dict[int, str], limites: list[str]) -> np.ndarray:
    """Repère monde de chaque articulation × sa matrice inverse de liaison (glTF 2.0, peau)."""
    from monde import glb_lecture

    joints = peau.get("joints")
    if not isinstance(joints, list) or not joints or not all(_entier(j, len(noeuds)) for j in joints):
        raise _Illisible("GLB incohérent : articulations d'une peau illisibles")
    if "inverseBindMatrices" in peau:
        inverses = _valeurs(gltf, binaire, peau["inverseBindMatrices"], ("MAT4",), "matrices inverses de liaison")
        if len(inverses) < len(joints):
            raise _Illisible("GLB incohérent : moins de matrices inverses de liaison que d'articulations")
        inverses = inverses[: len(joints)].reshape(-1, 4, 4).transpose(0, 2, 1)
    else:
        inverses = np.tile(np.eye(4), (len(joints), 1, 1))
    reperes = []
    for j in joints:
        if j not in monde:
            # Hors de la scène affichée, l'articulation n'a pas de parent connu : son seul repère local la place.
            limites.append("articulation « %s » hors de la scène affichée : placée par son seul repère local"
                           % str(noeuds[j].get("name") or "nœud %d" % j))
            reperes.append(glb_lecture._trs(noeuds[j]))
        else:
            reperes.append(monde[j])
    return np.asarray(reperes) @ inverses


def _poser_par_la_peau(gltf: dict, binaire: bytes, attributs: dict, positions: np.ndarray, articulations: np.ndarray,
                       nom: str, limites: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """Positions monde d'une primitive à peau (somme pondérée des repères d'articulation) et miroir par sommet."""
    indices, poids, k = [], [], 0
    while "JOINTS_%d" % k in attributs and "WEIGHTS_%d" % k in attributs:
        j = _valeurs(gltf, binaire, attributs["JOINTS_%d" % k], ("VEC4",), "articulations des sommets")
        w = _valeurs(gltf, binaire, attributs["WEIGHTS_%d" % k], ("VEC4",), "poids des sommets")
        if len(j) != len(positions) or len(w) != len(positions):
            raise _Illisible("GLB incohérent : articulations ou poids en nombre différent des sommets")
        if j.min() < 0 or j.max() >= len(articulations) or not np.all(j == np.floor(j)):
            raise _Illisible("GLB incohérent : un sommet désigne une articulation inexistante")
        indices.append(j.astype(np.int64))
        poids.append(w)
        k += 1
    if not indices:
        # glTF ignore le repère du nœud : sans poids, les sommets restent dans le repère de la scène.
        limites.append("nœud « %s » à peau sans poids (JOINTS_0/WEIGHTS_0) : sommets pris dans le repère de la scène"
                       % nom)
        return positions, np.zeros(len(positions), dtype=bool)
    indices, poids = np.concatenate(indices, axis=1), np.concatenate(poids, axis=1)
    somme = poids.sum(axis=1)
    nuls = somme <= 0
    if nuls.any():
        limites.append("nœud « %s » à peau : %d sommets de poids nul, pris dans le repère de la scène"
                       % (nom, int(nuls.sum())))
    poids = np.where(nuls[:, None], 0.0, poids / np.where(nuls, 1.0, somme)[:, None])
    melange = np.zeros((len(positions), 4, 4))
    for c in range(indices.shape[1]):
        melange += poids[:, c, None, None] * articulations[indices[:, c]]
    melange[nuls] = np.eye(4)
    sortie = np.einsum("nij,nj->ni", melange[:, :3, :3], positions) + melange[:, :3, 3]
    return sortie, np.linalg.det(melange[:, :3, :3]) < 0


def _lire_glb(octets: bytes) -> _Scene:
    from monde import glb_lecture

    gltf, binaire = _decoder_glb(octets)
    requises = set(gltf.get("extensionsRequired", []) or []) | set(gltf.get("extensionsUsed", []) or [])
    if requises & set(COMPRESSIONS):
        raise _Illisible("géométrie compressée non lue : %s" % ", ".join(sorted(requises & set(COMPRESSIONS))))
    noeuds, maillages, scenes = _liste(gltf, "nodes"), _liste(gltf, "meshes"), _liste(gltf, "scenes")
    if not scenes:
        raise _Illisible("aucune scène dans le fichier")
    rang_scene = gltf.get("scene", 0)
    if not _entier(rang_scene, len(scenes)):
        raise _Illisible("GLB incohérent : scène %r inexistante" % (rang_scene,))
    racines = scenes[rang_scene].get("nodes", [])
    if not isinstance(racines, list):
        raise _Illisible("GLB incohérent : racines de la scène illisibles")

    # Parcours en profondeur, dans l'ordre du fichier : un nœud atteint deux fois (cycle, double parent) ferait
    # boucler ou dédoubler la scène.
    vus: set[int] = set()
    ordre: list[tuple[int, np.ndarray, int]] = []
    pile = [(r, np.eye(4), r) for r in reversed(racines)]
    while pile:
        i, parent, racine = pile.pop()
        if not _entier(i, len(noeuds)):
            raise _Illisible("GLB incohérent : nœud %r inexistant" % (i,))
        if i in vus:
            raise _Illisible("GLB incohérent : le nœud %d est atteint deux fois (cycle ou double parent)" % i)
        vus.add(i)
        n = noeuds[i]
        if ("matrix" in n and not _nombres(n["matrix"], 16)) or ("translation" in n and not _nombres(n["translation"], 3)) \
                or ("rotation" in n and not _nombres(n["rotation"], 4)) or ("scale" in n and not _nombres(n["scale"], 3)):
            raise _Illisible("transformation du nœud %d illisible ou non finie" % i)
        m = parent @ glb_lecture._trs(n)
        ordre.append((i, m, racine))
        enfants = n.get("children", [])
        if not isinstance(enfants, list):
            raise _Illisible("GLB incohérent : enfants du nœud %d illisibles" % i)
        pile.extend((c, m, racine) for c in reversed(enfants))

    limites: list[str] = []
    sommets, faces, instance, instances, decalage = [], [], [], [], 0
    noms = {i: str(noeuds[i].get("name") or "nœud %d" % i) for i, _, _ in ordre}
    monde = {i: m for i, m, _ in ordre}
    peaux = _liste(gltf, "skins")
    for i, m, racine in ordre:
        n = noeuds[i]
        if "mesh" not in n:
            continue
        if not _entier(n["mesh"], len(maillages)):
            raise _Illisible("GLB incohérent : le nœud %d désigne un maillage inexistant" % i)
        primitives = maillages[n["mesh"]].get("primitives", [])
        if not isinstance(primitives, list) or not all(isinstance(p, dict) for p in primitives):
            raise _Illisible("GLB incohérent : primitives du maillage %d illisibles" % n["mesh"])
        locales = []                                   # (attributs, positions dans le repère du maillage, faces)
        for prim in primitives:
            if any(e in COMPRESSIONS for e in (prim.get("extensions") or {})):
                raise _Illisible("géométrie compressée non lue (nœud %d)" % i)
            attributs = prim.get("attributes", {})
            if not isinstance(attributs, dict) or "POSITION" not in attributs:
                continue
            if prim.get("mode", 4) != 4:
                limites.append("primitive du nœud « %s » ignorée : mode de tracé %r (seuls les triangles sont "
                               "mesurés)" % (noms[i], prim.get("mode")))
                continue
            _controler_accesseur(gltf, binaire, attributs["POSITION"], ("VEC3",))
            p = glb_lecture.accesseur(gltf, binaire, attributs["POSITION"])
            if "indices" in prim:
                _controler_accesseur(gltf, binaire, prim["indices"], ("SCALAR",))
                f = glb_lecture.accesseur(gltf, binaire, prim["indices"]).reshape(-1)
                if len(f) and (f.min() < 0 or f.max() >= len(p) or not np.all(f == np.floor(f))):
                    raise _Illisible("des faces du nœud %d désignent des sommets inexistants" % i)
                f = f.astype(np.int64)
            else:
                f = np.arange(len(p), dtype=np.int64)
            f = f[: len(f) - len(f) % 3].reshape(-1, 3)
            if len(f):
                locales.append((attributs, p, f))
        if not locales:
            continue

        if "skin" in n:
            if not _entier(n["skin"], len(peaux)):
                raise _Illisible("GLB incohérent : le nœud %d désigne une peau inexistante" % i)
            articulations = _matrices_de_peau(gltf, binaire, peaux[n["skin"]], monde, noeuds, noms, limites)
            if (n.get("extensions") or {}).get("EXT_mesh_gpu_instancing") is not None:
                limites.append("nœud « %s » à peau et instancié : un seul exemplaire mesuré (glTF ne définit pas "
                               "l'instanciation d'une peau)" % noms[i])
            poses = [[_poser_par_la_peau(gltf, binaire, a, p, articulations, noms[i], limites) for a, p, _ in locales]]
            limites.append("nœud « %s » à peau : posé par ses articulations, dans la pose du fichier (sans "
                           "animation)" % noms[i])
        else:
            exemplaires = _exemplaires(gltf, binaire, n, i)
            reperes = [m] if exemplaires is None else [m @ e for e in exemplaires]
            if exemplaires is not None:
                limites.append("nœud « %s » instancié par EXT_mesh_gpu_instancing : %d exemplaires, un objet chacun"
                               % (noms[i], len(exemplaires)))
            # Un sommet non fini n'est rejeté que s'il est utilisé par une face (contrôle de `_lire`) : un sommet
            # orphelin à NaN ne rend pas le fichier illisible, son passage dans le repère ne doit donc rien lever.
            with np.errstate(invalid="ignore", over="ignore"):
                poses = [[(p @ r[:3, :3].T + r[:3, 3], np.full(len(p), np.linalg.det(r[:3, :3]) < 0))
                          for _, p, _ in locales] for r in reperes]
        for e, pose in enumerate(poses):
            rang = len(instances)
            for (_, _, f), (p, miroir) in zip(locales, pose):
                # Un repère en miroir retourne l'enroulement : on le rétablit pour que l'extérieur reste dehors.
                f = np.where(miroir[f[:, 0]][:, None], f[:, ::-1], f)
                sommets.append(p)
                faces.append(f + decalage)
                instance.append(np.full(len(f), rang, dtype=np.int64))
                decalage += len(p)
            instances.append({"noeud": i, "nom": noms[i] if len(poses) == 1 else "%s[%d]" % (noms[i], e),
                              "racine": racine})
    if not sommets:
        raise _Illisible("aucun triangle dans le fichier")

    # Instances contenues dans chaque sous-arbre : un objet qui réunit exactement celles d'un nœud porte son nom.
    instances_du_noeud: dict[int, set] = {}
    for rang, inst in enumerate(instances):
        instances_du_noeud.setdefault(inst["noeud"], set()).add(rang)
    sous_arbres: dict[int, frozenset] = {}
    for i, _, _ in reversed(ordre):
        contenu = set(instances_du_noeud.get(i, set()))
        for c in noeuds[i].get("children", []):
            contenu |= sous_arbres.get(c, frozenset())
        sous_arbres[i] = frozenset(contenu)
    return _Scene(np.concatenate(sommets), np.concatenate(faces), np.concatenate(instance), instances, noms,
                  sous_arbres, limites)


def _lire(source: str | Path | lecture.Maillage) -> _Scene:
    if isinstance(source, lecture.Maillage):
        sommets = np.asarray(source.sommets, dtype=np.float64)
        faces = np.asarray(source.faces, dtype=np.int64)
        scene = _Scene(sommets, faces, np.zeros(len(faces), np.int64), [{"noeud": 0, "nom": "maillage", "racine": 0}],
                       {0: "maillage"}, {0: frozenset([0])}, list(source.limites))
    else:
        chemin = Path(source)
        if not chemin.is_file():
            raise _Illisible("fichier introuvable")
        if chemin.stat().st_size == 0:
            raise _Illisible("fichier vide")
        suffixe = chemin.suffix.lower()
        if suffixe not in FORMATS:
            raise _Illisible("format non lu ici (%s) : GLB, STL, OBJ ou PLY" % (suffixe or "sans extension"))
        if suffixe == ".glb":
            scene = _lire_glb(chemin.read_bytes())
        else:
            brut = lecture.lire(chemin)
            scene = _Scene(brut.sommets, brut.faces, np.zeros(len(brut.faces), np.int64),
                           [{"noeud": 0, "nom": chemin.stem, "racine": 0}], {0: chemin.stem}, {0: frozenset([0])},
                           ["un %s ne porte ni nœuds ni verticale : un seul maillage, verticale +y supposée"
                            % suffixe.lstrip(".").upper()])
    if len(scene.faces) == 0:
        raise _Illisible("aucun triangle dans le fichier")
    if scene.faces.min() < 0 or scene.faces.max() >= len(scene.sommets):
        raise _Illisible("des faces désignent des sommets inexistants")
    if not np.isfinite(scene.sommets[np.unique(scene.faces)]).all():
        raise _Illisible("positions de sommets non finies (NaN ou infini)")
    return scene


# --------------------------------------------------------------------------- géométrie élémentaire

def _tirage(triangles: np.ndarray, aires: np.ndarray, nombre: int) -> tuple[np.ndarray, np.ndarray]:
    """`nombre` points uniformes selon l'aire, déterministes : strate d'aire cumulée, puis suite de Roberts dans la
    face. Le tirage ne dépend que de la surface, pas du nombre de ses triangles."""
    total = float(aires.sum())
    if total <= 0 or nombre <= 0 or len(triangles) == 0:
        return np.zeros(0, np.int64), np.zeros((0, 3))
    cumul = np.cumsum(aires) / total
    face = np.searchsorted(cumul, (np.arange(nombre) + 0.5) / nombre, side="right").clip(0, len(aires) - 1)
    rang = np.arange(nombre)
    r1 = (0.5 + (rang + 1) / _NOMBRE_PLASTIQUE) % 1.0
    r2 = (0.5 + (rang + 1) / _NOMBRE_PLASTIQUE ** 2) % 1.0
    racine = np.sqrt(r1)
    b0, b1, b2 = 1.0 - racine, racine * (1.0 - r2), racine * r2
    t = triangles[face]
    return face, b0[:, None] * t[:, 0] + b1[:, None] * t[:, 1] + b2[:, None] * t[:, 2]


def _distance_point_triangle(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Distance exacte de chaque point à son triangle (régions de Voronoï du triangle)."""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    bp = p - b
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    cp = p - c
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    vc, vb, va = d1 * d4 - d3 * d2, d5 * d2 - d1 * d6, d3 * d6 - d5 * d4
    with np.errstate(divide="ignore", invalid="ignore"):
        v_ab = np.nan_to_num(d1 / (d1 - d3))
        w_ac = np.nan_to_num(d2 / (d2 - d6))
        w_bc = np.nan_to_num((d4 - d3) / ((d4 - d3) + (d5 - d6)))
        somme = va + vb + vc
        v_in = np.nan_to_num(vb / somme)
        w_in = np.nan_to_num(vc / somme)
    # Région du point le plus proche, dans l'ordre où elles s'excluent : sommet A, B, arête AB, sommet C, arête
    # AC, arête BC, intérieur.
    proche = np.select(
        [(d1 <= 0) & (d2 <= 0), (d3 >= 0) & (d4 <= d3), (vc <= 0) & (d1 >= 0) & (d3 <= 0),
         (d6 >= 0) & (d5 <= d6), (vb <= 0) & (d2 >= 0) & (d6 <= 0), (va <= 0) & (d4 - d3 >= 0) & (d5 - d6 >= 0)],
        [0, 1, 2, 3, 4, 5], default=6)
    point = a + ab * v_in[:, None] + ac * w_in[:, None]
    point = np.where((proche == 0)[:, None], a, point)
    point = np.where((proche == 1)[:, None], b, point)
    point = np.where((proche == 2)[:, None], a + ab * v_ab[:, None], point)
    point = np.where((proche == 3)[:, None], c, point)
    point = np.where((proche == 4)[:, None], a + ac * w_ac[:, None], point)
    point = np.where((proche == 5)[:, None], b + (c - b) * w_bc[:, None], point)
    return np.linalg.norm(p - point, axis=1)


def _boites_projetees(tu: np.ndarray, tv: np.ndarray) -> np.ndarray:
    """(u min, u max, v min, v max) de chaque triangle projeté."""
    return np.column_stack([tu.min(axis=1), tu.max(axis=1), tv.min(axis=1), tv.max(axis=1)])


def _rencontres(pu: np.ndarray, pv: np.ndarray, tu: np.ndarray, tv: np.ndarray, tw: np.ndarray,
                boites: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Droites parallèles passant par les points (pu, pv) du plan de projection, contre des triangles projetés
    (tu, tv) de profondeur tw : rend (droite, profondeur, triangle) de chaque rencontre, test barycentrique
    exact. `boites` : les boîtes projetées des triangles quand elles sont déjà connues (`_boites_projetees`)."""
    vide = (np.zeros(0, np.int64), np.zeros(0), np.zeros(0, np.int64))
    if len(pu) == 0 or len(tu) == 0:
        return vide
    u0, u1, v0, v1 = pu.min(), pu.max(), pv.min(), pv.max()
    if boites is None:
        boites = _boites_projetees(tu, tv)
    garde = (boites[:, 1] >= u0) & (boites[:, 0] <= u1) & (boites[:, 3] >= v0) & (boites[:, 2] <= v1)
    indice = np.flatnonzero(garde)
    tu, tv, tw = tu[garde], tv[garde], tw[garde]
    aire2 = (tv[:, 1] - tv[:, 2]) * (tu[:, 0] - tu[:, 2]) + (tu[:, 2] - tu[:, 1]) * (tv[:, 0] - tv[:, 2])
    utile = aire2 != 0                       # un triangle vu par la tranche n'est traversé par aucune droite
    tu, tv, tw, aire2, indice = tu[utile], tv[utile], tw[utile], aire2[utile], indice[utile]
    if len(tu) == 0:
        return vide

    # Grille de recherche sur l'étendue des droites : chaque triangle est rangé dans les cellules de sa boîte.
    cote = int(np.clip(np.sqrt(len(pu)), 1, 256))
    while True:
        su, sv = max(u1 - u0, 1e-300) / cote, max(v1 - v0, 1e-300) / cote
        i0 = np.clip(np.floor((tu.min(axis=1) - u0) / su), 0, cote - 1).astype(np.int64)
        i1 = np.clip(np.floor((tu.max(axis=1) - u0) / su), 0, cote - 1).astype(np.int64)
        j0 = np.clip(np.floor((tv.min(axis=1) - v0) / sv), 0, cote - 1).astype(np.int64)
        j1 = np.clip(np.floor((tv.max(axis=1) - v0) / sv), 0, cote - 1).astype(np.int64)
        largeur = i1 - i0 + 1
        nombre = largeur * (j1 - j0 + 1)
        if int(nombre.sum()) <= CELLULES_MAX or cote == 1:
            break
        cote = max(1, cote // 2)
    tri = np.repeat(np.arange(len(tu)), nombre)
    rang = np.arange(len(tri)) - np.repeat(np.cumsum(nombre) - nombre, nombre)
    cellule = (j0[tri] + rang // largeur[tri]) * cote + i0[tri] + rang % largeur[tri]
    ordre = np.argsort(cellule, kind="stable")
    tri_par_cellule = tri[ordre]
    debut_cellule = np.searchsorted(cellule[ordre], np.arange(cote * cote + 1))

    ci = np.clip(np.floor((pu - u0) / su), 0, cote - 1).astype(np.int64)
    cj = np.clip(np.floor((pv - v0) / sv), 0, cote - 1).astype(np.int64)
    c = cj * cote + ci
    combien = debut_cellule[c + 1] - debut_cellule[c]
    bornes = np.searchsorted(np.cumsum(combien), np.arange(0, combien.sum() + PAIRES_PAR_LOT, PAIRES_PAR_LOT))
    bornes = np.unique(np.concatenate([[0], bornes, [len(pu)]]))
    droites, profondeurs, triangles = [], [], []
    for debut, fin in zip(bornes[:-1], bornes[1:]):
        if fin <= debut:
            continue
        n = combien[debut:fin]
        point = np.repeat(np.arange(debut, fin), n)
        if not len(point):
            continue
        rang = np.arange(len(point)) - np.repeat(np.cumsum(n) - n, n)
        g = tri_par_cellule[debut_cellule[c[point]] + rang]
        x, y = pu[point], pv[point]
        l0 = ((tv[g, 1] - tv[g, 2]) * (x - tu[g, 2]) + (tu[g, 2] - tu[g, 1]) * (y - tv[g, 2])) / aire2[g]
        l1 = ((tv[g, 2] - tv[g, 0]) * (x - tu[g, 2]) + (tu[g, 0] - tu[g, 2]) * (y - tv[g, 2])) / aire2[g]
        l2 = 1.0 - l0 - l1
        touche = (l0 >= 0) & (l1 >= 0) & (l2 >= 0)
        droites.append(point[touche])
        profondeurs.append((l0 * tw[g, 0] + l1 * tw[g, 1] + l2 * tw[g, 2])[touche])
        triangles.append(indice[g[touche]])
    if not droites:
        return vide
    return np.concatenate(droites), np.concatenate(profondeurs), np.concatenate(triangles)


def _projection(triangles: np.ndarray, direction: np.ndarray) -> tuple:
    """Triangles vus le long de `direction` : repère du plan de projection, coordonnées projetées, profondeur et
    boîtes projetées (gardées avec la projection : un même objet est traversé par les points de chacun de ses
    voisins, et ces boîtes coûtent autant que la projection elle-même)."""
    droite, haut = solidite._repere(direction)
    tu, tv = triangles @ droite, triangles @ haut
    return droite, haut, tu, tv, triangles @ direction, _boites_projetees(tu, tv)


def _traversees(points: np.ndarray, surface: "np.ndarray | _Bloc", direction: np.ndarray,
                tolerance: float) -> tuple[np.ndarray, np.ndarray]:
    """Nombre de surfaces que traverse, vers l'avant et vers l'arrière, la droite issue de chaque point le long de
    `direction`. Exact ; une traversée à moins de `tolerance` du point n'est comptée d'aucun côté : le point est
    sur la surface. `surface` : des triangles, ou un bloc dont les projections sont gardées d'un appel à l'autre
    (un même objet est traversé par les points de chacun de ses voisins)."""
    devant = np.zeros(len(points), np.int64)
    derriere = np.zeros(len(points), np.int64)
    projection = surface.projection(direction) if isinstance(surface, _Bloc) else (
        _projection(surface, direction) if len(surface) else None)
    if len(points) == 0 or projection is None or len(projection[2]) == 0:
        return devant, derriere
    droite, haut, tu, tv, tw, boites = projection
    pw = points @ direction
    point, w, _ = _rencontres(points @ droite, points @ haut, tu, tv, tw, boites)
    t = w - pw[point]
    devant += np.bincount(point[t > tolerance], minlength=len(points))
    derriere += np.bincount(point[t < -tolerance], minlength=len(points))
    return devant, derriere


def _colonnes(triangles: np.ndarray, centre: np.ndarray, rayon: float, resolution: int,
              boites: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rayons verticaux sur une grille de `resolution`² colonnes couvrant le carré [centre ± rayon] (en x et z) :
    rend (colonne, hauteur, triangle) de chaque surface rencontrée, exactement.

    Les rayons sont décalés d'une fraction irrationnelle de pixel : la grille ne passe ainsi jamais par une
    arête ou un sommet d'un maillage construit sur les mêmes bornes (une diagonale de face, un coin de boîte),
    où une rencontre serait comptée deux fois ou pas du tout et fausserait la parité.
    """
    pas = 2.0 * rayon / (resolution - 1)
    i = np.arange(resolution)
    x = centre[0] - rayon + (i + DECALAGE_DES_RAYONS[0] - 0.5) * pas
    z = centre[2] - rayon + (i + DECALAGE_DES_RAYONS[1] - 0.5) * pas
    gx, gz = np.meshgrid(x, z, indexing="xy")
    return _rencontres(gx.reshape(-1), gz.reshape(-1), triangles[:, :, 0], triangles[:, :, 2], triangles[:, :, 1],
                       boites)


def _centres_des_colonnes(centre: np.ndarray, rayon: float, resolution: int, colonnes: np.ndarray) -> np.ndarray:
    pas = 2.0 * rayon / (resolution - 1)
    j, i = np.divmod(colonnes, resolution)
    return np.column_stack([centre[0] - rayon + (i + DECALAGE_DES_RAYONS[0] - 0.5) * pas,
                            centre[2] - rayon + (j + DECALAGE_DES_RAYONS[1] - 0.5) * pas])


def _dedans(points: np.ndarray, surface: "np.ndarray | _Bloc", tolerance: float) -> np.ndarray:
    """Vrai pour chaque point strictement à l'intérieur du volume fermé que borde `surface` (triangles ou bloc)."""
    voix = np.zeros(len(points), np.int64)
    for d in DIRECTIONS_DE_PARITE:
        devant, derriere = _traversees(points, surface, d, tolerance)
        voix += (devant % 2 == 1) & (derriere % 2 == 1)
    return voix >= 2


def _epaisseur_hors_du_plan(soude: lecture.Maillage) -> tuple[int, float, float] | None:
    """(faces, écart, diagonale) quand toute la géométrie tient dans un plan, à la tolérance de la soudure près ;
    None sinon. Le plan moyen est celui des moindres carrés : son écart maximal est nul pour une géométrie plane,
    quelle que soit son orientation."""
    p = soude.sommets[np.unique(soude.faces)]
    diagonale = float(np.linalg.norm(np.ptp(p, axis=0)))
    if diagonale <= 0:
        return len(soude.faces), 0.0, 0.0
    centre = p.mean(axis=0)
    normale = np.linalg.svd(p - centre, full_matrices=False)[2][-1]
    ecart = float(np.abs((p - centre) @ normale).max())
    if ecart <= PLAN_RELATIF * diagonale:
        return len(soude.faces), ecart, diagonale
    return None


def _normales_unitaires(triangles: np.ndarray) -> np.ndarray:
    n = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)


def _part_dedans(x: "_Bloc", y: "_Bloc", tolerance: float) -> np.ndarray:
    """Pour chaque point tiré sur `x` : est-il dans le volume fermé de `y` ?

    Loin de la surface de `y`, la parité des rayons tranche. Sur elle (à moins de la tolérance de contact), la
    parité ne dit rien : la surface de `y` passe par le point. On le tranche alors par la matière de `x` : un pas
    d'une tolérance, le long de la normale de sa face, du côté qui est dans `x` (lu par parité dans `x`, donc
    indépendamment de l'orientation des faces) ; le point est dedans quand ce pas tombe dans `y`. Un cube posé sur
    une table, deux cubes accolés : la matière de chacun est hors de l'autre. Deux exemplaires confondus : la
    matière de l'un est dans l'autre. Un point dont aucun côté, ou les deux, sont dans `x` (une feuille plus mince
    que la tolérance, un point à moins d'un huitième de tolérance d'une arête) n'est pas compté dedans."""
    points = x.echantillon[1]
    dedans = np.zeros(len(points), dtype=bool)
    utile = np.flatnonzero(np.all((points >= y.bas - tolerance) & (points <= y.haut + tolerance), axis=1))
    if not len(utile):
        return dedans
    dedans[utile] = _dedans(points[utile], y, tolerance)
    sur = utile[_sur_la_surface(points[utile], y, tolerance)]
    if not len(sur):
        return dedans
    dedans[sur] = False
    if not x.ferme:
        # Une surface sans intérieur n'a pas de matière qui puisse être dans l'autre : elle la touche.
        return dedans
    n = _normales_unitaires(x.triangles[x.echantillon[0][sur]])
    pas = PAS_DE_MATIERE * tolerance
    finesse = TOLERANCE_DU_PAS * tolerance
    plus, moins = points[sur] + pas * n, points[sur] - pas * n
    dans_x = _dedans(np.concatenate([plus, moins]), x, finesse)
    dans_plus, dans_moins = dans_x[: len(sur)], dans_x[len(sur):]
    tranche = dans_plus != dans_moins
    if tranche.any():
        matiere = np.where(dans_plus[:, None], plus, moins)[tranche]
        dedans[sur[tranche]] = _dedans(matiere, y, finesse)
    return dedans


def _enveloppe_2d(points: np.ndarray) -> np.ndarray:
    """Sommets de l'enveloppe convexe dans le sens trigonométrique ; un segment ou un point si elle est plate."""
    from scipy.spatial import ConvexHull, QhullError

    points = np.unique(points, axis=0)
    if len(points) >= 3:
        try:
            return points[ConvexHull(points).vertices]
        except QhullError:
            pass
    if len(points) <= 1:
        return points[:1]
    centre = points.mean(axis=0)
    axe = np.linalg.svd(points - centre, full_matrices=False)[2][0]
    t = (points - centre) @ axe
    return points[[int(np.argmin(t)), int(np.argmax(t))]]


def _rectangle_minimal(enveloppe: np.ndarray) -> tuple[float, float]:
    """Côtés (long, court) du plus petit rectangle qui contient l'enveloppe : un côté porte une arête."""
    if len(enveloppe) < 3:
        return (float(np.linalg.norm(enveloppe[1] - enveloppe[0])) if len(enveloppe) == 2 else 0.0), 0.0
    arete = np.roll(enveloppe, -1, axis=0) - enveloppe
    angle = np.arctan2(arete[:, 1], arete[:, 0])
    c, s = np.cos(angle), np.sin(angle)
    u = enveloppe[:, 0][None, :] * c[:, None] + enveloppe[:, 1][None, :] * s[:, None]
    v = -enveloppe[:, 0][None, :] * s[:, None] + enveloppe[:, 1][None, :] * c[:, None]
    du, dv = np.ptp(u, axis=1), np.ptp(v, axis=1)
    k = int(np.argmin(du * dv))
    return float(max(du[k], dv[k])), float(min(du[k], dv[k]))


def _marge(point: np.ndarray, appui: np.ndarray) -> tuple[float, float]:
    """Distance signée du point au bord de l'enveloppe convexe de l'appui (positive dedans) et diamètre de
    l'appui."""
    env = _enveloppe_2d(appui)
    if len(env) == 1:
        return -float(np.linalg.norm(point - env[0])), 0.0
    if len(env) == 2:
        a, b = env
        t = np.clip(np.dot(point - a, b - a) / max(float(np.dot(b - a, b - a)), 1e-300), 0.0, 1.0)
        return -float(np.linalg.norm(point - (a + t * (b - a)))), float(np.linalg.norm(b - a))
    a, b = env, np.roll(env, -1, axis=0)
    arete = b - a
    longueur = np.maximum(np.linalg.norm(arete, axis=1), 1e-300)
    interieur = (arete[:, 0] * (point[1] - a[:, 1]) - arete[:, 1] * (point[0] - a[:, 0])) / longueur
    diametre = float(np.max(np.linalg.norm(env[:, None] - env[None], axis=2)))
    if np.all(interieur >= 0):
        return float(interieur.min()), diametre
    t = np.clip(np.einsum("ij,ij->i", point - a, arete) / longueur ** 2, 0.0, 1.0)
    return -float(np.min(np.linalg.norm(point - (a + t[:, None] * arete), axis=1))), diametre


# --------------------------------------------------------------------------- blocs (pièces et objets)

class _Bloc:
    """Un ensemble de faces de la scène soudée : une pièce, ou un objet fait de pièces."""

    def __init__(self, scene: lecture.Maillage, faces: np.ndarray, pieces: list[int]):
        self.faces = faces
        self.pieces = pieces
        self.triangles = scene.sommets[scene.faces[faces]]
        a = self.triangles
        self.aires = 0.5 * np.linalg.norm(np.cross(a[:, 1] - a[:, 0], a[:, 2] - a[:, 0]), axis=1)
        self.aire = float(self.aires.sum())
        sommets = a.reshape(-1, 3)
        self.bas, self.haut = sommets.min(axis=0), sommets.max(axis=0)
        self.diagonale = float(np.linalg.norm(self.haut - self.bas)) or 1e-12
        indices = scene.faces[faces]
        self._indices, self._base = indices, np.int64(len(scene.sommets) + 1)
        extremites = np.sort(np.concatenate([indices[:, [0, 1]], indices[:, [1, 2]], indices[:, [2, 0]]]), axis=1)
        _, compte = np.unique(extremites[:, 0] * self._base + extremites[:, 1], return_counts=True)
        self.aretes_libres = int((compte == 1).sum())
        self._deux_faces_par_arete = bool(np.all(compte == 2))
        self.ferme = self.aretes_libres == 0
        self.ferme_exact = self.ferme
        self._volume_signe: float | None = None
        self._points: tuple[np.ndarray, np.ndarray] | None = None
        self._arbre = None
        self._masse: tuple[np.ndarray, float | None] | None = None
        self._projections: dict[tuple, tuple] = {}
        self._boites_xz: np.ndarray | None = None

    @property
    def boites_xz(self) -> np.ndarray:
        """(x min, x max, z min, z max) de chaque triangle, gardées : le même bloc (les objets mineurs d'une soupe,
        des centaines de milliers de triangles) est comparé à l'emprise de chaque objet examiné."""
        if self._boites_xz is None:
            t = self.triangles
            self._boites_xz = np.column_stack([t[:, :, 0].min(axis=1), t[:, :, 0].max(axis=1),
                                               t[:, :, 2].min(axis=1), t[:, :, 2].max(axis=1)])
        return self._boites_xz

    def projection(self, direction: np.ndarray) -> tuple:
        cle = tuple(float(v) for v in direction)
        if cle not in self._projections:
            self._projections[cle] = _projection(self.triangles, direction)
        return self._projections[cle]

    @property
    def tolerance(self) -> float:
        return CONTACT_RELATIF * self.diagonale

    @property
    def echantillon(self) -> tuple[np.ndarray, np.ndarray]:
        if self._points is None:
            self._points = _tirage(self.triangles, self.aires, POINTS_PAR_OBJET)
        return self._points

    @property
    def arbre(self):
        if self._arbre is None:
            from scipy.spatial import cKDTree
            self._arbre = cKDTree(self.echantillon[1])
        return self._arbre

    def masse(self) -> tuple[np.ndarray, float | None]:
        """Centre de masse (volume fermé : exact par tétraèdres ; sinon centre de la surface) et volume."""
        if self._masse is None:
            t = self.triangles
            reference = 0.5 * (self.bas + self.haut)
            a, b, c = t[:, 0] - reference, t[:, 1] - reference, t[:, 2] - reference
            v = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
            volume = float(v.sum())
            self._volume_signe = volume
            if self.ferme and abs(volume) > 1e-12 * self.diagonale ** 3:
                self._masse = (reference + (v[:, None] * (a + b + c)).sum(axis=0) / (4.0 * volume), abs(volume))
            else:
                centres = t.mean(axis=1)
                self._masse = ((self.aires[:, None] * centres).sum(axis=0) / max(self.aire, 1e-300), None)
        return self._masse

    def tournee_vers_l_interieur(self) -> bool:
        """Surface sans arête libre dont chaque arête est bordée par deux faces qui la parcourent en sens contraires
        (orientation cohérente, donc lisible), et de volume signé négatif : toutes ses faces regardent vers
        l'intérieur. Faux dès que l'orientation ne se lit pas (arête libre, partagée par plus de deux faces, ou
        parcourue deux fois dans le même sens)."""
        if not (self.ferme_exact and self._deux_faces_par_arete):
            return False
        i = self._indices
        dirigees = np.concatenate([i[:, 0] * self._base + i[:, 1], i[:, 1] * self._base + i[:, 2],
                                   i[:, 2] * self._base + i[:, 0]])
        if len(np.unique(dirigees)) != len(dirigees):
            return False
        self.masse()
        return self._volume_signe is not None and self._volume_signe < -1e-12 * self.diagonale ** 3


def _erreur_de_parite(bloc: _Bloc, fiche: dict[str, Any]) -> float:
    """Erreur admise sur la part d'une surface dans le volume de `bloc` : un point du tirage pour une surface sans
    arête libre (sa parité est exacte, même retournée) ; pour une surface fermée à la mesure près, la part des rayons
    qui voient son intérieur, bornée par la définition de « fermé »."""
    tirage = 1.0 / POINTS_PAR_OBJET
    if bloc.ferme_exact:
        return tirage
    return max(min(fiche["solidite"]["interieur_visible"] or 0.0, INTERIEUR_VISIBLE_FERME), tirage)


def _ecart_des_boites(a: _Bloc, b: _Bloc) -> float:
    return float(np.linalg.norm(np.maximum(0.0, np.maximum(a.bas - b.haut, b.bas - a.haut))))


def _distance_orientee(a: _Bloc, b: _Bloc) -> float:
    d, _ = b.arbre.query(a.echantillon[1], k=1)
    candidats = np.argsort(d)[:CANDIDATS_DISTANCE]
    p = a.echantillon[1][candidats]
    k = min(VOISINS_DISTANCE, len(b.echantillon[1]))
    _, voisins = b.arbre.query(p, k=k)
    faces = b.echantillon[0][np.asarray(voisins).reshape(len(p), k)].reshape(-1)
    t = b.triangles[faces]
    return float(_distance_point_triangle(np.repeat(p, k, axis=0), t[:, 0], t[:, 1], t[:, 2]).min())


def _distance(a: _Bloc, b: _Bloc) -> float:
    """Distance entre les deux surfaces : les points tirés les plus proches, affinés jusqu'aux triangles."""
    return min(_distance_orientee(a, b), _distance_orientee(b, a))


def _touche_oriente(a: _Bloc, b: _Bloc, tolerance: float) -> bool:
    points = a.echantillon[1]
    faces_b, points_b = b.echantillon
    if len(points) == 0 or len(points_b) == 0:
        return False
    portee = tolerance + 2.0 * math.sqrt(b.aire / len(points_b))
    dans = np.flatnonzero(np.all((points >= b.bas - portee) & (points <= b.haut + portee), axis=1))
    if not len(dans):
        return False
    d, _ = b.arbre.query(points[dans], k=1, distance_upper_bound=float(np.nextafter(portee, np.inf)))
    garde = np.isfinite(d)
    if not garde.any():
        return False
    p = points[dans[garde][np.argsort(d[garde], kind="stable")[:CANDIDATS_DISTANCE]]]
    k = min(VOISINS_DISTANCE, len(points_b))
    _, voisins = b.arbre.query(p, k=k)
    t = b.triangles[faces_b[np.asarray(voisins).reshape(len(p), k)].reshape(-1)]
    return bool(_distance_point_triangle(np.repeat(p, k, axis=0), t[:, 0], t[:, 1], t[:, 2]).min() <= tolerance)


def _touche(a: _Bloc, b: _Bloc, tolerance: float) -> bool:
    """La décision `_distance(a, b) <= tolerance`, sans calculer la distance. Un point tiré plus loin de tout point
    tiré de l'autre surface que la tolérance et deux espacements du tirage n'est pas à moins de la tolérance de cette
    surface (convention de `_sur_la_surface`) : seuls les points plus proches, cherchés dans la boîte de l'autre
    surface élargie d'autant, sont affinés jusqu'aux triangles. Un éclat contre un grand corps ne fait plus chercher
    tout le corps dans l'éclat."""
    return _touche_oriente(a, b, tolerance) or _touche_oriente(b, a, tolerance)


def _sur_la_surface(points: np.ndarray, b: _Bloc, tolerance: float) -> np.ndarray:
    """Vrai pour chaque point à moins de `tolerance` de la surface de `b`.

    Les points tirés sur `b` désignent les triangles voisins ; la distance est ensuite exacte jusqu'à eux. Un point
    plus loin de tout point tiré que la tolérance et l'espacement du tirage réunis ne peut pas être sur la surface :
    il n'est pas affiné."""
    proche = np.zeros(len(points), dtype=bool)
    faces_b, points_b = b.echantillon
    if len(points) == 0 or len(points_b) == 0:
        return proche
    espacement = math.sqrt(b.aire / len(points_b))
    d, _ = b.arbre.query(points, k=1)
    candidats = np.flatnonzero(d <= tolerance + 2.0 * espacement)
    if not len(candidats):
        return proche
    k = min(VOISINS_DISTANCE, len(points_b))
    _, voisins = b.arbre.query(points[candidats], k=k)
    faces = faces_b[np.asarray(voisins).reshape(len(candidats), k)].reshape(-1)
    t = b.triangles[faces]
    exacte = _distance_point_triangle(np.repeat(points[candidats], k, axis=0), t[:, 0], t[:, 1], t[:, 2])
    proche[candidats] = exacte.reshape(len(candidats), k).min(axis=1) <= tolerance
    return proche


def _au_plus_bas(points: np.ndarray, bloc: _Bloc, tolerance: float) -> np.ndarray:
    """Vrai pour chaque point de `bloc` qui est le point le plus bas de sa colonne verticale dans `bloc` : aucune
    surface du bloc ne passe sous lui de plus que la tolérance. C'est le dessous de la pièce."""
    _, derriere = _traversees(points, bloc, VERTICALE, tolerance)
    return derriere == 0


# --------------------------------------------------------------------------- appui (rayons verticaux)

def _appui(cible: _Bloc, autres: list[tuple[Any, _Bloc]], sol_y: float, sol_bloc: Any,
           resolution: int) -> dict[str, Any]:
    """Dans chaque colonne verticale de l'emprise de `cible` : son point le plus bas, l'écart à la surface qui le
    porte, et ce qui porte. `autres` : (étiquette, bloc). Le plan du sol porte là où aucun bloc-sol n'existe."""
    centre = 0.5 * (cible.bas + cible.haut)
    rayon = max(0.5 * float(max(cible.haut[0] - cible.bas[0], cible.haut[2] - cible.bas[2])), 1e-9 * cible.diagonale)
    n_pix = resolution * resolution
    pixel, hauteur, _ = _colonnes(cible.triangles, centre, rayon, resolution, cible.boites_xz)
    bas = np.full(n_pix, np.inf)
    np.minimum.at(bas, pixel, hauteur)
    haut = np.full(n_pix, -np.inf)
    np.maximum.at(haut, pixel, hauteur)
    emprise = np.flatnonzero(np.isfinite(bas))
    if len(emprise) == 0:
        return {"mesurable": False, "motif": "aucune colonne verticale ne rencontre l'objet"}
    tol = cible.tolerance
    ecart = np.full(n_pix, np.inf)
    porteur = np.full(n_pix, -1, dtype=np.int64)          # -1 : le plan du sol
    etiquettes: list[Any] = []
    sous_le_bloc_sol = np.zeros(n_pix, dtype=bool)
    for etiquette, b in autres:
        # Une surface fermée se lit par la parité de ses surfaces au-dessus du point le plus bas : enfermée dans
        # l'objet, elle y a ses deux faces au-dessus de lui et ne le porte nulle part, sans qu'il faille l'écarter (une
        # tablette plus étroite que la plante qu'elle porte tient dans la boîte de la plante et la porte pourtant).
        # Une nappe n'a pas de parité : enfermée dans la boîte de l'objet au-dessus de son point le plus bas (une
        # membrane prise dans un bloc), elle semblerait le faire s'enfoncer ; elle est écartée. Tout autre objet
        # peut porter même s'il est plus haut que ce point : une étagère murale porte le pot dont une tige pend
        # plus bas qu'elle.
        enferme = bool(np.all(b.bas >= cible.bas - tol) and np.all(b.haut <= cible.haut + tol))
        if b is not sol_bloc and not b.ferme and enferme and b.bas[1] > cible.bas[1] + tol:
            continue
        if (b.haut[0] < centre[0] - rayon or b.bas[0] > centre[0] + rayon or b.haut[2] < centre[2] - rayon
                or b.bas[2] > centre[2] + rayon):
            # Hors du carré, aucun de ses triangles ne l'est : le même résultat sans les parcourir.
            continue
        t, boite = b.triangles, b.boites_xz
        dans_le_carre = ((boite[:, 1] >= centre[0] - rayon) & (boite[:, 0] <= centre[0] + rayon)
                         & (boite[:, 3] >= centre[2] - rayon) & (boite[:, 2] <= centre[2] + rayon))
        if not dans_le_carre.any():
            continue
        pb, yb, _ = _colonnes(t[dans_le_carre], centre, rayon, resolution, boite[dans_le_carre])
        garde = np.isfinite(bas[pb])
        pb, yb = pb[garde], yb[garde]
        if not len(pb):
            continue
        if b is sol_bloc:
            sous_le_bloc_sol[pb] = True
        ya = bas[pb]
        dessus = yb > ya + tol
        if b.ferme:
            # Le point le plus bas est dans la matière de b quand un nombre impair de ses surfaces est au-dessus.
            enfonce = np.bincount(pb[dessus], minlength=n_pix) % 2 == 1
        else:
            # Une nappe n'a pas d'intérieur : l'objet s'y enfonce quand elle traverse sa colonne.
            enfonce = np.bincount(pb[dessus & (yb < haut[pb] - tol)], minlength=n_pix) > 0
        sortie = np.full(n_pix, np.inf)
        np.minimum.at(sortie, pb[dessus], yb[dessus])
        dessous = np.full(n_pix, -np.inf)
        np.maximum.at(dessous, pb[~dessus], yb[~dessus])
        with np.errstate(invalid="ignore"):          # hors de l'emprise, inf - inf : colonnes jamais lues
            e = np.where(enfonce, bas - sortie, bas - dessous)
        mieux = e < ecart
        ecart = np.where(mieux, e, ecart)
        porteur = np.where(mieux, len(etiquettes), porteur)
        etiquettes.append(etiquette)
    plan = np.where(sous_le_bloc_sol, np.inf, bas - sol_y)
    mieux = plan < ecart
    ecart = np.where(mieux, plan, ecart)
    porteur = np.where(mieux, -1, porteur)

    e, p = ecart[emprise], porteur[emprise]
    porte = e <= tol
    nom = (lambda k: SOL if k < 0 else etiquettes[k])
    rang_min = int(np.argmin(e))
    parts: dict[Any, float] = {}
    for k in np.unique(p[porte]):
        parts[nom(int(k))] = float(np.mean(p[porte] == k)) * float(porte.mean())
    repose_sur = max(parts, key=lambda k: parts[k]) if parts else None
    hauteur_objet = float(cible.haut[1] - cible.bas[1])
    ecart_min = float(e[rang_min]) if np.isfinite(e[rang_min]) else None
    return {"mesurable": True, "colonnes": int(len(emprise)), "pixel": float(2.0 * rayon / (resolution - 1)),
            "ecart": ecart_min,
            "ecart_relatif": (ecart_min / hauteur_objet) if ecart_min is not None and hauteur_objet > 0 else None,
            "au_dessus_de": nom(int(p[rang_min])) if ecart_min is not None else None,
            "repose_sur": repose_sur, "part_portee": float(porte.mean()), "parts": parts, "tolerance": tol,
            "part_portee_a_double_tolerance": float((e <= 2.0 * tol).mean()),
            "_porte": porte, "_porteur": np.array([nom(int(k)) for k in p] + [None], dtype=object)[:-1],
            "_xz": _centres_des_colonnes(centre, rayon, resolution, emprise)}


def _equilibre(bloc: _Bloc, appui: dict[str, Any], parmi: set | None = None) -> dict[str, Any] | None:
    """Projection du centre de masse sur l'enveloppe des colonnes portées (par `parmi` seulement s'il est donné)."""
    if not appui.get("mesurable"):
        return None
    garde = appui["_porte"].copy()
    if parmi is not None:
        garde &= np.array([q in parmi for q in appui["_porteur"]], dtype=bool)
    if not garde.any():
        return None
    centre, _ = bloc.masse()
    marge, diametre = _marge(centre[[0, 2]], appui["_xz"][garde])
    diametre = max(diametre, appui["pixel"])
    return {"dedans": bool(marge >= 0), "marge": marge, "marge_relative": marge / diametre, "diametre_appui": diametre}


# --------------------------------------------------------------------------- vue de dessus de toute la scène

def _vue_de_dessus(soude: lecture.Maillage, piece_face: np.ndarray, resolution: int) -> dict[str, Any]:
    lo, hi = soude.sommets[soude.faces].reshape(-1, 3).min(axis=0), soude.sommets[soude.faces].reshape(-1, 3).max(axis=0)
    centre = 0.5 * (lo + hi)
    rayon = max(0.5 * float(max(hi[0] - lo[0], hi[2] - lo[2])), 1e-9 * float(np.linalg.norm(hi - lo)) or 1e-12)
    colonne, hauteur, face = _colonnes(soude.triangles, centre, rayon, resolution)
    return {"piece": piece_face[face], "pixel": colonne, "y": hauteur,
            "pixel_monde": 2.0 * rayon / (resolution - 1), "resolution": resolution}


def _sol(vue: dict[str, Any], pieces: list[_Bloc], majeures: list[int], y_min: float,
         tol: float) -> dict[str, Any]:
    """La pièce plate du bas sous la majorité des autres, ou le plan du point le plus bas.

    « En bas » : rien ne descend plus bas qu'elle sans la traverser. Un objet enfoncé dans un drap passe sous
    lui mais ressort au-dessus ; les pieds d'une table passent sous son plateau sans le traverser, et le plateau
    n'est donc pas un sol.
    """
    n_pix = vue["resolution"] ** 2

    def extremes(masque: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        haut = np.full(n_pix, -np.inf)
        np.maximum.at(haut, vue["pixel"][masque], vue["y"][masque])
        bas = np.full(n_pix, np.inf)
        np.minimum.at(bas, vue["pixel"][masque], vue["y"][masque])
        return haut, bas

    candidates = []
    for k in majeures:
        moi = vue["piece"] == k
        if not moi.any():
            continue
        haut, bas = extremes(moi)
        emprise = np.flatnonzero(np.isfinite(haut))
        largeur = math.sqrt(len(emprise)) * vue["pixel_monde"]
        epaisseur = float(np.median(haut[emprise] - bas[emprise]))
        autres = np.unique(vue["pixel"][~moi])
        if not len(autres) or epaisseur >= SOL_EPAISSEUR_SUR_LARGEUR * largeur:
            continue
        couvre = float(np.isfinite(haut[autres]).mean())
        if couvre < SOL_COUVRE:
            continue
        en_bas = True
        for q in range(len(pieces)):
            if q == k or pieces[q].bas[1] >= pieces[k].bas[1] - tol:
                continue
            haut_q, _ = extremes(vue["piece"] == q)
            commun = np.isfinite(haut_q) & np.isfinite(haut)
            if not np.any(haut_q[commun] > haut[commun] + tol):
                en_bas = False
                break
        if en_bas:
            candidates.append((len(emprise), k, float(np.median(haut[emprise])), epaisseur / max(largeur, 1e-300),
                               couvre))
    if candidates:
        _, k, hauteur, epaisseur, couvre = max(candidates)
        return {"mesurable": True, "methode": "objet plat en bas", "piece": k, "hauteur": hauteur,
                "epaisseur_sur_largeur": epaisseur, "couverture_des_autres": couvre}
    return {"mesurable": True, "methode": "plan passant par le point le plus bas de la scène", "piece": None,
            "hauteur": y_min}


def _volume_occupe(vue: dict[str, Any], enveloppe: np.ndarray) -> tuple[float, int]:
    """Volume de la réunion des volumes fermés, intégré le long des rayons verticaux (intervalles par parité).

    `enveloppe[k]` : la surface fermée à laquelle appartient la pièce k (elle-même si elle est fermée, son objet
    si seul l'objet entier l'est), -1 si elle n'enferme rien."""
    groupe = enveloppe[vue["piece"]]
    garde = groupe >= 0
    piece, pixel, y = groupe[garde], vue["pixel"][garde], vue["y"][garde]
    if not len(piece):
        return 0.0, 0
    ordre = np.lexsort((y, pixel, piece))
    piece, pixel, y = piece[ordre], pixel[ordre], y[ordre]
    cle = piece * np.int64(vue["resolution"] ** 2) + pixel
    debut = np.ones(len(cle), dtype=bool)
    debut[1:] = cle[1:] != cle[:-1]
    groupe = np.cumsum(debut) - 1
    compte = np.bincount(groupe)
    rang = np.arange(len(cle)) - np.flatnonzero(debut)[groupe]
    # Une colonne qui croise un nombre impair de fois une pièce (bord de silhouette, trou) ne se lit pas.
    pair = compte[groupe] % 2 == 0
    impaires = int((compte % 2 == 1).sum())
    entree = pair & (rang % 2 == 0)
    sortie = pair & (rang % 2 == 1)
    evenement_pixel = np.concatenate([pixel[entree], pixel[sortie]])
    evenement_y = np.concatenate([y[entree], y[sortie]])
    delta = np.concatenate([np.ones(int(entree.sum())), -np.ones(int(sortie.sum()))])
    if not len(delta):
        return 0.0, impaires
    ordre = np.lexsort((-delta, evenement_y, evenement_pixel))
    evenement_pixel, evenement_y, delta = evenement_pixel[ordre], evenement_y[ordre], delta[ordre]
    epaisseur = np.cumsum(delta)
    suivant_meme = np.zeros(len(delta), dtype=bool)
    suivant_meme[:-1] = evenement_pixel[1:] == evenement_pixel[:-1]
    longueur = np.where(suivant_meme[:-1] & (epaisseur[:-1] > 0), evenement_y[1:] - evenement_y[:-1], 0.0)
    return float(longueur.sum()) * vue["pixel_monde"] ** 2, impaires


# --------------------------------------------------------------------------- découpe en objets

class _Union:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def trouver(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def unir(self, i: int, j: int) -> None:
        a, b = self.trouver(i), self.trouver(j)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


def _volume_propre(bloc: _Bloc) -> tuple[bool, str]:
    """La pièce, mesurée seule par `solidite`, borde-t-elle un volume à elle ? Non quand elle est mince (plaque,
    coque). Seule l'épaisseur compte : ni l'orientation des faces ni l'intérieur visible n'entrent ici, car un trou
    de quelques triangles ou des normales retournées ne retirent pas sa matière à un objet."""
    t = bloc.triangles
    mesure = solidite.mesurer(lecture.Maillage(t.reshape(-1, 3), np.arange(3 * len(t)).reshape(-1, 3),
                                               np.zeros(len(t), np.int64)), resolution=RESOLUTION_FORME_PIECE)
    forme = mesure.get("forme")
    if forme in ("plaque", "coque"):
        return False, forme
    return True, str(forme)


def _regrouper(pieces: list[_Bloc], groupe: list[int], majeures: list[int], sol: dict[str, Any],
               resolution: int, petites: _Bloc | None, mode: str) -> tuple[_Union, list[dict[str, Any]]]:
    """Les trois lois de la découpe, appliquées aux pièces d'un même sous-arbre du fichier."""
    union = _Union(len(pieces))
    motifs: list[dict[str, Any]] = []
    piece_sol = sol.get("piece")
    candidats = [k for k in majeures if k != piece_sol]
    par_groupe: dict[int, list[int]] = {}
    for k in candidats:
        par_groupe.setdefault(groupe[k], []).append(k)
    if all(len(v) < 2 for v in par_groupe.values()):
        return union, motifs
    sol_bloc = pieces[piece_sol] if piece_sol is not None else None
    for membres in par_groupe.values():
        if len(membres) < 2:
            continue
        for a in membres:
            # Les petites pièces non examinées portent quand même : sans elles, un plateau dont les pieds sont
            # au-delà du budget semblerait ne reposer sur rien.
            autres = [(k, pieces[k]) for k in majeures if k != a] + ([("petites pièces", petites)] if petites else [])
            appui = _appui(pieces[a], autres, sol["hauteur"], sol_bloc, resolution)
            if not appui.get("mesurable"):
                # Une pièce sans étendue horizontale (une nappe verticale) n'a pas de dessous qui puisse porter.
                appui = {"mesurable": False, "part_portee": 0.0, "_porteur": np.zeros(0, object),
                         "_porte": np.zeros(0, bool)}
            meme_groupe = set(membres) - {a}
            portee_par = {q for q, ok in zip(appui["_porteur"], appui["_porte"]) if ok}
            porteurs = sorted(q for q in portee_par if q in meme_groupe)
            if len(porteurs) >= 2:
                # « Sur aucune d'elles seule » : ni sur une pièce du groupe, ni sur ce qui la porte hors du groupe (le
                # sol, une pièce d'un autre sous-arbre). Un cube posé sur le sol que deux autres traversent par ses
                # flancs tient sur le sol : il n'est pas porté ensemble par eux. La réunion des petites pièces non
                # examinées n'est pas un support seul.
                seuls = [_equilibre(pieces[a], appui, {q}) for q in sorted(portee_par - {"petites pièces"}, key=str)]
                ensemble = _equilibre(pieces[a], appui, set(porteurs))
                if ensemble and ensemble["dedans"] and not any(s and s["dedans"] for s in seuls):
                    for q in porteurs:
                        union.unir(a, q)
                    motifs.append({"loi": "portée ensemble", "piece": a, "avec": porteurs})
                    continue
            touchees = []
            for q in sorted(meme_groupe):
                tol = CONTACT_RELATIF * min(pieces[a].diagonale, pieces[q].diagonale)
                if _ecart_des_boites(pieces[a], pieces[q]) <= tol and _touche(pieces[a], pieces[q], tol):
                    touchees.append(q)
            if not touchees:
                continue
            tient_seule = appui["part_portee"] > 0.0
            if tient_seule:
                equilibre = _equilibre(pieces[a], appui)
                tient_seule = bool(equilibre and equilibre["dedans"])
            if not tient_seule:
                # Elle tient par un contact : par ses flancs elle y est fixée, par son seul dessous elle y est posée.
                # Une partie prise dans la matière de l'autre (un montant emboîté dans une douille, un éclat enfoncé
                # dans un corps) la touche aussi : elle est dedans au lieu d'être à moins de la tolérance.
                points = pieces[a].echantillon[1]
                normales = _normales_unitaires(pieces[a].triangles[pieces[a].echantillon[0]])
                accroches = []
                for q in touchees:
                    tol = CONTACT_RELATIF * min(pieces[a].diagonale, pieces[q].diagonale)
                    contact = _sur_la_surface(points, pieces[q], tol)
                    if pieces[q].ferme:
                        dans_la_boite = np.all((points >= pieces[q].bas - tol) & (points <= pieces[q].haut + tol), axis=1)
                        prise = np.zeros(len(points), dtype=bool)
                        prise[dans_la_boite] = _dedans(points[dans_la_boite], pieces[q], tol)
                        contact |= prise
                    if not contact.any():
                        continue
                    # Ce qui porte par-dessous, c'est l'aire du contact projetée sur l'horizontale, là où il est au
                    # plus bas de sa colonne : un fond plat porte de toute son aire, une paroi verticale (un montant
                    # dans sa douille, un bord contre un mur) d'aucune, quelle que soit sa hauteur.
                    dessous = _au_plus_bas(points[contact], pieces[a], tol)
                    pente = np.abs(normales[contact, 1])
                    portant = float(np.sum(pente[dessous]))
                    if float(contact.sum()) - portant >= portant:
                        accroches.append(q)
                if accroches:
                    # Fixée par ses flancs à plusieurs pièces, elle les tient ensemble : elle fait corps avec toutes.
                    for q in accroches:
                        union.unir(a, q)
                    motifs.append({"loi": "accrochée", "piece": a, "avec": accroches})
                    continue
            if mode != "composantes":
                # Un nœud porte un objet que le fichier a voulu distinct : un tapis, une nappe ou un drap rangés sous
                # le même parent qu'une chaise ou une table restent des objets.
                continue
            propre, forme = _volume_propre(pieces[a])
            if not propre:
                q = max(touchees, key=lambda q: pieces[q].aire)
                union.unir(a, q)
                motifs.append({"loi": "surface sans volume propre (%s)" % forme, "piece": a, "avec": [q]})
    return union, motifs


def _petites_au_contact(pieces: list[_Bloc], groupe: list[int], majeures: list[int], mineures: list[int],
                        piece_sol: int | None) -> tuple[list[int], dict[str, int]]:
    """Petites pièces (au-delà du budget) qui touchent, d'un contact mesuré, une pièce examinée autre que le sol ou
    une autre petite pièce du même sous-arbre : elles passeront par les trois lois de la découpe.

    Le contact est celui des grandes pièces : distance entre surfaces, affinée jusqu'aux triangles, à moins de la
    tolérance de contact du plus petit des deux. Les sommets ne servent qu'à écarter sans calcul ce qui ne peut pas
    toucher : un point de la surface d'une pièce est à moins de sa plus longue arête d'un de ses sommets, et un point
    d'une autre surface à moins de deux espacements du tirage d'un de ses points tirés (la convention de
    `_sur_la_surface`). Le sol ne compte pas : il porte les objets, il ne les contient pas."""
    compte = {"retenues": 0, "distances_mesurees": 0, "au_contact_au_dela_du_budget": 0,
              "candidates_non_mesurees": 0, "couples_non_enumeres": 0}
    if not mineures:
        return [], compte
    rangs = np.asarray(mineures)
    bas = np.array([pieces[k].bas for k in mineures])
    haut = np.array([pieces[k].haut for k in mineures])
    diagonale = np.array([pieces[k].diagonale for k in mineures])
    aire = np.array([pieces[k].aire for k in mineures])
    groupe_m = np.array([groupe[k] for k in mineures])
    arete = np.array([float(np.linalg.norm(pieces[k].triangles - np.roll(pieces[k].triangles, 1, axis=1),
                                           axis=2).max()) for k in mineures])
    libre = np.ones(len(mineures), dtype=bool)
    retenues: list[int] = []

    def au_contact(a: _Bloc, b: _Bloc) -> bool | None:
        """Contact mesuré, ou None quand le budget de mesures est épuisé."""
        if compte["distances_mesurees"] >= MESURES_DE_CONTACT:
            return None
        compte["distances_mesurees"] += 1
        return _touche(a, b, CONTACT_RELATIF * min(a.diagonale, b.diagonale))

    def retenir(r: int) -> bool:
        libre[r] = False
        if len(retenues) >= PIECES_AU_CONTACT:
            compte["au_contact_au_dela_du_budget"] += 1
            return False
        retenues.append(int(rangs[r]))
        return True

    def candidates(q: int) -> np.ndarray:
        """Rangs des petites pièces encore libres qui peuvent toucher la pièce q, les plus grandes d'abord."""
        b = pieces[q]
        ecart = np.linalg.norm(np.maximum(0.0, np.maximum(bas - b.haut, b.bas - haut)), axis=1)
        tolerance = CONTACT_RELATIF * np.minimum(diagonale, b.diagonale)
        proches = np.flatnonzero(libre & (groupe_m == groupe[q]) & (ecart <= tolerance))
        if not len(proches):
            return proches
        sommets = [pieces[int(rangs[r])].triangles.reshape(-1, 3) for r in proches]
        d, _ = b.arbre.query(np.concatenate(sommets), k=1)
        plus_pres = np.full(len(proches), np.inf)
        np.minimum.at(plus_pres, np.repeat(np.arange(len(proches)), [len(s) for s in sommets]), d)
        espacement = math.sqrt(b.aire / max(len(b.echantillon[1]), 1))
        proches = proches[plus_pres <= tolerance[proches] + arete[proches] + 2.0 * espacement]
        return proches[np.argsort(-aire[proches], kind="stable")]

    # De proche en proche, depuis les pièces examinées autres que le sol.
    file = [k for k in majeures if k != piece_sol]
    while file:
        q = file.pop(0)
        for r in candidates(q):
            if not libre[r]:
                continue
            touche = au_contact(pieces[int(rangs[r])], pieces[q])
            if touche is None:
                # Budget de mesures épuisé : la pièce reste un objet, comptée une fois comme non mesurée.
                libre[r] = False
                compte["candidates_non_mesurees"] += 1
            elif touche and retenir(int(r)):
                file.append(int(rangs[r]))

    # Les petites pièces qui ne touchent que des petites pièces (un tabouret fait de pièces sous le budget, posé sur le
    # sol) : couples dont les boîtes se touchent, balayés le long de x, les plus grands d'abord.
    reste = np.flatnonzero(libre)
    if len(reste) >= 2:
        ordre = reste[np.argsort(bas[reste, 0], kind="stable")]
        marge = CONTACT_RELATIF * float(diagonale[reste].max())
        fin = np.searchsorted(bas[ordre, 0], haut[ordre, 0] + marge, side="right")
        nombre = np.maximum(fin - np.arange(len(ordre)) - 1, 0)
        total = int(nombre.sum())
        if total > 16 * MESURES_DE_CONTACT:
            # Trop de boîtes qui se chevauchent le long de x pour les énumérer (une soupe d'îlots) : aucun couple
            # n'est mesuré.
            compte["couples_non_enumeres"] = total
        elif total:
            i = np.repeat(np.arange(len(ordre)), nombre)
            j = i + 1 + (np.arange(total) - np.repeat(np.cumsum(nombre) - nombre, nombre))
            a, c = ordre[i], ordre[j]
            tolerance = CONTACT_RELATIF * np.minimum(diagonale[a], diagonale[c])
            ecart = np.linalg.norm(np.maximum(0.0, np.maximum(bas[a] - haut[c], bas[c] - haut[a])), axis=1)
            garde = np.flatnonzero((ecart <= tolerance) & (groupe_m[a] == groupe_m[c]))
            garde = garde[np.argsort(-(aire[a[garde]] + aire[c[garde]]), kind="stable")]
            for a_, c_ in zip(a[garde].tolist(), c[garde].tolist()):
                # Une pièce déjà retenue reste à mesurer contre celles qui sont encore libres.
                if not (libre[a_] or libre[c_]):
                    continue
                touche = au_contact(pieces[int(rangs[a_])], pieces[int(rangs[c_])])
                if touche is None:
                    compte["candidates_non_mesurees"] += 1
                elif touche:
                    for r in (a_, c_):
                        if libre[r]:
                            retenir(r)
    compte["retenues"] = len(retenues)
    return sorted(retenues), compte


def _pieces(soude: lecture.Maillage, scene: _Scene) -> tuple[np.ndarray, list[int], str]:
    """Pièce de chaque face, sous-arbre du fichier de chaque pièce, et mode de découpe."""
    instances = np.unique(soude.piece)
    if len(instances) >= 2:
        piece_face = np.searchsorted(instances, soude.piece)
        return piece_face, [int(scene.instances[int(i)]["racine"]) for i in instances], "noeuds"
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(soude.sommets)
    a = np.concatenate([soude.faces[:, 0], soude.faces[:, 1]])
    b = np.concatenate([soude.faces[:, 1], soude.faces[:, 2]])
    _, etiquette = connected_components(coo_matrix((np.ones(len(a), np.int8), (a, b)), shape=(n, n)), directed=False)
    _, piece_face = np.unique(etiquette[soude.faces[:, 0]], return_inverse=True)
    piece_face = piece_face.reshape(-1)
    return piece_face, [0] * (int(piece_face.max()) + 1), "composantes"


def _nom(scene: _Scene, instances: set[int]) -> tuple[str | None, list[str]]:
    noms = sorted({scene.instances[i]["nom"] for i in instances})
    # Les sous-arbres sont rangés des feuilles vers la racine : le dernier qui contient exactement ces instances est
    # le nœud le plus haut qui les regroupe (« table » plutôt que son maillage).
    meilleur = None
    for noeud, contenu in scene.sous_arbres.items():
        if contenu == instances:
            meilleur = noeud
    if meilleur is not None:
        return scene.noms_de_noeuds[meilleur], noms
    return (noms[0] if len(noms) == 1 else None), noms


def _arrondi(x: Any, chiffres: int = CHIFFRES_SIGNIFICATIFS) -> Any:
    """Chiffres significatifs, jamais décimales fixes : un volume de 8e-12 m³ (un cube de 0,2 mm) reste 8e-12."""
    if x is None:
        return None
    if isinstance(x, (list, tuple, np.ndarray)):
        return [_arrondi(v, chiffres) for v in x]
    x = float(x)
    if not math.isfinite(x):
        # Le JSON n'a pas d'infini : une grandeur sans valeur finie n'est pas mesurée.
        return None
    return float("%.*g" % (chiffres, x))


# --------------------------------------------------------------------------- mesure

def mesurer(source: str | Path | lecture.Maillage, resolution: int = RESOLUTION_APPUI) -> dict[str, Any]:
    """Mesure la cohérence d'une scène (fichier ou maillage déjà lu). Rend un dictionnaire sérialisable."""
    rapport: dict[str, Any] = {"schema": SCHEMA,
                               "fichier": None if isinstance(source, lecture.Maillage) else str(source),
                               "mesurable": False, "verticale": [0.0, 1.0, 0.0], "limites": []}
    try:
        scene = _lire(source)
    except _Illisible as motif:
        rapport["motif"] = str(motif)
        return rapport
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, struct.error, OSError) as erreur:
        rapport["motif"] = "fichier illisible (%s: %s)" % (type(erreur).__name__, erreur)
        return rapport
    rapport["limites"] += scene.limites
    soude = lecture.souder(lecture.Maillage(scene.sommets, scene.faces, scene.instance))
    if len(soude.faces) == 0:
        rapport["motif"] = "aucun triangle d'aire non nulle dans le fichier"
        return rapport
    plat = _epaisseur_hors_du_plan(soude)
    if plat is not None:
        rapport["motif"] = ("géométrie plane (%d faces, écart au plan moyen %.3g sur une diagonale de %.3g) : rien "
                            "n'y a d'épaisseur, rien ne s'y pose ni ne s'y traverse" % plat)
        return rapport
    ecrasees = sorted(set(range(len(scene.instances))) - {int(v) for v in np.unique(soude.piece)})
    for k in ecrasees:
        rapport["limites"].append("instance « %s » écrasée : toutes ses faces sont d'aire nulle (échelle nulle ou "
                                  "sommets confondus), elle n'est ni mesurée ni comptée" % scene.instances[k]["nom"])

    # --- pièces
    piece_face, groupe, mode = _pieces(soude, scene)
    ordre = np.argsort(piece_face, kind="stable")
    coupures = np.searchsorted(piece_face[ordre], np.arange(int(piece_face.max()) + 2))
    pieces = [_Bloc(soude, ordre[coupures[k]:coupures[k + 1]], [k]) for k in range(len(coupures) - 1)]
    aire_scene = float(sum(p.aire for p in pieces))
    if aire_scene <= 0:
        rapport["motif"] = "surface totale nulle"
        return rapport
    par_aire = sorted(range(len(pieces)), key=lambda k: -pieces[k].aire)
    majeures = sorted(par_aire[:PIECES_ANALYSEES])
    mineures = sorted(par_aire[PIECES_ANALYSEES:])
    lo = soude.sommets[soude.faces].reshape(-1, 3).min(axis=0)
    hi = soude.sommets[soude.faces].reshape(-1, 3).max(axis=0)
    diagonale_scene = float(np.linalg.norm(hi - lo)) or 1e-12

    # --- sol
    vue = _vue_de_dessus(soude, piece_face, RESOLUTION_SCENE)
    sol = _sol(vue, pieces, majeures, float(lo[1]), CONTACT_RELATIF * diagonale_scene)

    # --- regroupement des pièces en objets
    # Au-delà du budget, une petite pièce ne rejoint un objet que par les trois lois, et seulement si elle touche,
    # d'un contact mesuré, autre chose que le sol : sinon elle est un objet à part, non examiné.
    au_contact, budget_contact = _petites_au_contact(pieces, groupe, majeures, mineures, sol.get("piece"))
    hors_lois = sorted(set(mineures) - set(au_contact))
    petites = None
    if hors_lois:
        petites = _Bloc(soude, np.concatenate([pieces[k].faces for k in hors_lois]), [])
        petites.ferme = False
    union, motifs = _regrouper(pieces, groupe, sorted(majeures + au_contact), sol, resolution, petites, mode)
    racines_majeures = {union.trouver(q) for q in majeures}
    rattachees = sum(1 for k in au_contact if union.trouver(k) in racines_majeures)
    majore = bool(budget_contact["au_contact_au_dela_du_budget"] or budget_contact["candidates_non_mesurees"]
                  or budget_contact["couples_non_enumeres"])
    racines: dict[int, list[int]] = {}
    for k in range(len(pieces)):
        racines.setdefault(union.trouver(k), []).append(k)
    piece_sol = sol.get("piece")
    groupes_objets = sorted(racines.values(), key=lambda g: (-sum(pieces[k].aire for k in g), g))
    detailles = [g for g in groupes_objets if any(k in majeures for k in g)]
    mineurs = [g for g in groupes_objets if not any(k in majeures for k in g)]
    objets: list[_Bloc] = [_Bloc(soude, np.concatenate([pieces[k].faces for k in g]), g) for g in detailles]
    objet_de_piece = {k: i for i, o in enumerate(objets) for k in o.pieces}
    for m in motifs:
        m["objet"] = objet_de_piece.get(m["piece"])
    for o in objets:
        if len(o.pieces) > 1:
            # Une réunion de pièces fermées enferme un volume, même si leurs arêtes ne se raccordent pas.
            o.ferme = all(pieces[k].ferme for k in o.pieces)
            o.ferme_exact = o.ferme
    indice_sol = next((i for i, o in enumerate(objets) if piece_sol in o.pieces), None)

    # --- chaque objet seul
    fiches = []
    for i, o in enumerate(objets):
        nom, noeuds = _nom(scene, {int(v) for v in np.unique(soude.piece[o.faces])})
        o.ferme_exact = o.ferme
        # Seuls les sommets de l'objet sont transmis : `solidite` cadre ses rayons et sa soudure sur l'étendue de
        # tous les sommets qu'il reçoit, et un petit objet d'une grande scène n'y occuperait que quelques pixels.
        utilises, locales = np.unique(soude.faces[o.faces], return_inverse=True)
        forme = solidite.mesurer(lecture.Maillage(soude.sommets[utilises], locales.reshape(-1, 3),
                                                  np.zeros(len(o.faces), np.int64)))
        visible = (forme.get("interieur_visible") or {}).get("part")
        if not o.ferme and visible is not None and visible <= INTERIEUR_VISIBLE_FERME:
            o.ferme = True
        if len(o.pieces) == 1:
            pieces[o.pieces[0]].ferme = o.ferme
        centre, volume = o.masse()
        long, court = _rectangle_minimal(_enveloppe_2d(soude.sommets[np.unique(soude.faces[o.faces])][:, [0, 2]]))
        fiches.append({
            "indice": i, "nom": nom, "noeuds": noeuds, "pieces": len(o.pieces), "faces": int(len(o.faces)),
            "boite": {"min": _arrondi(o.bas), "max": _arrondi(o.haut)},
            "dimensions": _arrondi(o.haut - o.bas), "hauteur": _arrondi(o.haut[1] - o.bas[1]),
            "emprise": _arrondi([long, court]),
            "taille": _arrondi(max(long, float(o.haut[1] - o.bas[1]))),
            "part_aire": _arrondi(o.aire / aire_scene), "est_le_sol": i == indice_sol,
            "ferme": bool(o.ferme), "ferme_sans_arete_libre": bool(o.ferme_exact), "aretes_libres": o.aretes_libres,
            "volume": _arrondi(volume), "centre_de_masse": _arrondi(centre) if volume is not None else None,
            "solidite": {"mesurable": bool(forme.get("mesurable")), "forme": forme.get("forme"),
                         "composantes": (forme.get("morceaux") or {}).get("nombre"),
                         "ouverture": (forme.get("bords") or {}).get("ouverture"),
                         "interieur_visible": visible},
        })

    # --- interpénétration, inclusion, contact
    paires = []
    distances: dict[tuple[int, int], float] = {}
    inclus_dans: dict[int, int] = {}
    coques_creuses: set[tuple[int, int]] = set()            # (coque tournée vers l'intérieur, objet qu'elle contient)
    for i in range(len(objets)):
        for j in range(i + 1, len(objets)):
            a, b = objets[i], objets[j]
            tol = CONTACT_RELATIF * min(a.diagonale, b.diagonale)
            if _ecart_des_boites(a, b) > tol:
                continue
            entree: dict[str, Any] = {"objets": [i, j]}
            parts = []
            for x, y, cle in ((a, b, "part_de_%d_dans_%d" % (i, j)), (b, a, "part_de_%d_dans_%d" % (j, i))):
                if not y.ferme:
                    entree[cle] = None
                    entree.setdefault("motifs", []).append("l'objet %d n'enferme pas de volume" % objets.index(y))
                    parts.append(None)
                    continue
                dedans = _part_dedans(x, y, tol)
                entree[cle] = _arrondi(dedans.mean())
                parts.append(float(dedans.mean()))
            # Une surface sans arête libre a une parité exacte quelle que soit l'orientation de ses faces : l'erreur
            # sur une inclusion est celle du tirage, un point. Une surface fermée à la mesure près ne trompe que les
            # rayons qui passent par ses ouvertures : la part de ceux qui voient l'intérieur borne l'erreur.
            erreurs = [_erreur_de_parite(objets[k], fiches[k]) for k in (i, j)]
            entree["erreur_de_parite"] = {str(i): _arrondi(erreurs[0]), str(j): _arrondi(erreurs[1])}
            inclusion = (parts[0] is not None and parts[0] >= 1.0 - erreurs[1]) or \
                        (parts[1] is not None and parts[1] >= 1.0 - erreurs[0])
            # Deux surfaces qui se traversent se coupent : leur distance est nulle, pas l'écart entre points tirés.
            traversent = any(p for p in parts if p) and not inclusion
            distance = 0.0 if traversent else _distance(a, b)
            distances[(i, j)] = distance
            entree["distance"] = _arrondi(distance)
            entree["contact"] = bool(distance <= tol or traversent)
            if parts[0] is not None and parts[0] >= 1.0 - erreurs[1]:
                entree["relation"] = "%d inclus dans %d" % (i, j)
                inclus_dans[i] = j
            elif parts[1] is not None and parts[1] >= 1.0 - erreurs[0]:
                entree["relation"] = "%d inclus dans %d" % (j, i)
                inclus_dans[j] = i
            elif any(p for p in parts if p):
                entree["relation"] = "interpénétration"
            elif entree["contact"]:
                entree["relation"] = "contact"
            else:
                entree["relation"] = "séparés"
            entree["mesurable"] = all(p is not None for p in parts)
            # Une surface fermée dont toutes les faces regardent vers l'intérieur peut être une cavité modelée en creux
            # (une pièce d'habitation vue du dedans) aussi bien qu'un plein retourné : la parité ne tranche pas.
            creuses = [(k, l) for (k, l), p in (((i, j), parts[0]), ((j, i), parts[1]))
                       if p and objets[l].tournee_vers_l_interieur()]
            if creuses:
                entree["reserve"] = ["l'objet %d est une surface fermée aux faces tournées vers l'intérieur (volume "
                                     "signé négatif, orientation cohérente) : lue comme un plein ; si c'est une cavité "
                                     "modelée en creux, l'objet %d y est contenu, pas enfoncé" % (l, k)
                                     for k, l in creuses]
                coques_creuses.update((l, k) for k, l in creuses)
            paires.append(entree)

    # --- appui et équilibre
    sol_bloc = objets[indice_sol] if indice_sol is not None else None
    mineur_bloc = _Bloc(soude, np.concatenate([pieces[k].faces for g in mineurs for k in g]), []) if mineurs else None
    if mineur_bloc is not None:
        mineur_bloc.ferme = False
    appuis, equilibres, sans_appui, sous_le_sol = [], [], [], []
    for i, o in enumerate(objets):
        if i == indice_sol:
            appuis.append({"objet": i, "mesurable": True, "est_le_sol": True})
            equilibres.append({"objet": i, "mesurable": False, "motif": "c'est le sol"})
            continue
        # Part de la surface sous le sol : sous le plan, ou sous la surface de l'objet-sol (parité verticale).
        points = o.echantillon[1]
        if sol_bloc is not None:
            dessus, _ = _traversees(points, sol_bloc, VERTICALE, o.tolerance)
            sous = dessus % 2 == 1
        else:
            sous = points[:, 1] < sol["hauteur"] - o.tolerance
        sous_le_sol.append({"objet": i, "part_sous_le_sol": _arrondi(sous.mean())})
        if i in inclus_dans:
            appuis.append({"objet": i, "mesurable": True, "inclus_dans": inclus_dans[i],
                           "motif": "inclus dans un autre objet : porté par sa matière"})
            equilibres.append({"objet": i, "mesurable": False, "motif": "inclus dans l'objet %d" % inclus_dans[i]})
            continue
        autres = [(j, objets[j]) for j in range(len(objets)) if j != i and inclus_dans.get(j) != i]
        if mineur_bloc is not None:
            autres.append(("objets mineurs", mineur_bloc))
        appui = _appui(o, autres, sol["hauteur"], sol_bloc, resolution)
        fiche = {"objet": i, "mesurable": bool(appui.get("mesurable"))}
        if not appui.get("mesurable"):
            fiche["motif"] = appui.get("motif")
            appuis.append(fiche)
            equilibres.append({"objet": i, "mesurable": False, "motif": appui.get("motif")})
            continue
        fiche.update({
            "repose_sur": appui["repose_sur"],
            "sur_le_sol": appui["repose_sur"] in (SOL, indice_sol) if appui["repose_sur"] is not None else False,
            "au_dessus_de": appui["au_dessus_de"],
            "ecart": _arrondi(appui["ecart"]), "ecart_relatif": _arrondi(appui["ecart_relatif"]),
            "part_portee": _arrondi(appui["part_portee"]),
            # La part portée est définie par la tolérance de contact : sous un fond courbe elle en dépend, et la part
            # à double tolérance montre de combien.
            "tolerance_de_contact": _arrondi(appui["tolerance"]),
            "part_portee_a_double_tolerance": _arrondi(appui["part_portee_a_double_tolerance"]),
            "supports": [{"par": k, "part_de_l_emprise": _arrondi(v)} for k, v in
                         sorted(appui["parts"].items(), key=lambda kv: -kv[1])],
            "colonnes": appui["colonnes"], "pixel": _arrondi(appui["pixel"])})
        if appui["repose_sur"] is None:
            sans_appui.append(i)
        appuis.append(fiche)
        if not o.ferme:
            equilibres.append({"objet": i, "mesurable": False,
                               "motif": "objet ouvert : son centre de masse n'est pas défini"})
            continue
        eq = _equilibre(o, appui)
        if eq is None:
            equilibres.append({"objet": i, "mesurable": False, "motif": "ne repose sur rien"})
            continue
        equilibres.append({"objet": i, "mesurable": True, "dedans": eq["dedans"], "marge": _arrondi(eq["marge"]),
                           "marge_relative": _arrondi(eq["marge_relative"]),
                           "diametre_appui": _arrondi(eq["diametre_appui"])})

    # Les objets hors budget ne sont ni examinés ni absents : chacun est nommé, pour qu'une liste « sans appui » vide
    # ne passe pas pour la preuve que tout repose sur quelque chose.
    non_examines = []
    if mineurs:
        # Boîte et instances de chaque objet non examiné, d'un seul passage sur leurs faces : une soupe en compte des
        # dizaines de milliers.
        groupe_de_piece = np.full(len(pieces), -1, dtype=np.int64)
        for r, g in enumerate(mineurs):
            groupe_de_piece[g] = r
        faces_mineures = np.concatenate([pieces[k].faces for g in mineurs for k in g])
        groupe_face = groupe_de_piece[piece_face[faces_mineures]]
        t = soude.sommets[soude.faces[faces_mineures]]
        bas_m = np.full((len(mineurs), 3), np.inf)
        haut_m = np.full((len(mineurs), 3), -np.inf)
        np.minimum.at(bas_m, groupe_face, t.min(axis=1))
        np.maximum.at(haut_m, groupe_face, t.max(axis=1))
        couples = np.unique(np.column_stack([groupe_face, soude.piece[faces_mineures]]), axis=0)
        instances_du_groupe: dict[int, set] = {}
        for r, inst in couples:
            instances_du_groupe.setdefault(int(r), set()).add(int(inst))
        noms_vus: dict[frozenset, str | None] = {}
        for r, g in enumerate(mineurs):
            cle = frozenset(instances_du_groupe[r])
            if cle not in noms_vus:
                noms_vus[cle] = _nom(scene, set(cle))[0]
            non_examines.append({"nom": noms_vus[cle], "pieces": len(g),
                                 "boite": {"min": _arrondi(bas_m[r]), "max": _arrondi(haut_m[r])}})

    # --- échelles
    tailles =[f["taille"] for f in fiches]
    reference = int(np.argmax(tailles))
    echelles = {"unite": "unité du fichier (le mètre en glTF)", "reference": reference, "objets": [
        {"objet": f["indice"], "taille": f["taille"], "hauteur": f["hauteur"], "emprise": f["emprise"],
         "rapport_taille_a_la_reference": _arrondi(f["taille"] / max(tailles[reference], 1e-300)),
         "rapport_hauteur_a_la_reference": _arrondi(f["hauteur"] / max(fiches[reference]["hauteur"], 1e-300))}
        for f in fiches]}

    # --- occupation et voisinage
    voisins = []
    for i, a in enumerate(objets):
        meilleur = None
        for j in sorted(range(len(objets)), key=lambda j: _ecart_des_boites(a, objets[j])):
            if j == i:
                continue
            if meilleur is not None and _ecart_des_boites(a, objets[j]) > meilleur[0]:
                break
            d = distances.get((min(i, j), max(i, j)))
            if d is None:
                d = distances[(min(i, j), max(i, j))] = _distance(a, objets[j])
            if meilleur is None or d < meilleur[0]:
                meilleur = (d, j)
        if meilleur is not None:
            d, j = meilleur
            voisins.append({"objet": i, "voisin": j, "distance": _arrondi(d),
                            "distance_sur_taille_de_l_objet": _arrondi(d / max(fiches[i]["taille"], 1e-300)),
                            "rapport_de_taille": _arrondi(fiches[i]["taille"] / max(fiches[j]["taille"], 1e-300)),
                            "contact": bool(d <= CONTACT_RELATIF * min(a.diagonale, objets[j].diagonale))})
    enveloppe = np.full(len(pieces), -1, dtype=np.int64)
    for i, o in enumerate(objets):
        if o.ferme:
            # Des pièces toutes fermées se lisent chacune ; sinon seule la réunion de l'objet a un intérieur.
            chacune = all(pieces[k].ferme for k in o.pieces)
            for k in o.pieces:
                enveloppe[k] = k if chacune else len(pieces) + i
    fermees = bool((enveloppe >= 0).any())
    volume, impaires = _volume_occupe(vue, enveloppe)
    long, court = _rectangle_minimal(_enveloppe_2d(soude.sommets[np.unique(soude.faces)][:, [0, 2]]))
    boite = long * court * float(hi[1] - lo[1])
    occupation: dict[str, Any] = {"objets": len(objets) + len(mineurs), "objets_detailles": len(objets),
                                  "objets_fermes": sum(1 for o in objets if o.ferme),
                                  "volume_boite_scene": _arrondi(boite),
                                  "voisins": voisins}
    if boite > 0 and fermees:
        occupation.update({"mesurable": True, "volume_occupe": _arrondi(volume), "part_occupee": _arrondi(volume / boite),
                           "colonnes_illisibles": impaires,
                           "pixel": _arrondi(vue["pixel_monde"])})
    else:
        occupation.update({"mesurable": False, "motif": "aucun objet fermé" if not fermees else
                           "la boîte de la scène est plate"})

    rapport.update({
        "mesurable": True,
        "decoupe": {"methode": "un objet par nœud portant un maillage (instances comptées)" if mode == "noeuds" else
                    "composantes connexes d'un maillage unique, regroupées par statique",
                    "mode": mode, "instances": len(scene.instances), "pieces": len(pieces),
                    "pieces_analysees": len(majeures), "rattachees_sans_examen": rattachees,
                    "petites_pieces_au_contact": budget_contact,
                    "nombre_d_objets_majore": majore,
                    "objets": len(objets) + len(mineurs), "inclus_dans_un_autre": len(inclus_dans),
                    "regroupements": motifs},
        "sol": {**{k: v for k, v in sol.items() if k != "piece"}, "objet": indice_sol,
                "hauteur": _arrondi(sol["hauteur"]), "existe_comme_objet": indice_sol is not None,
                **({"epaisseur_sur_largeur": _arrondi(sol["epaisseur_sur_largeur"]),
                    "couverture_des_autres": _arrondi(sol["couverture_des_autres"])} if indice_sol is not None else {})},
        "objets": fiches,
        "objets_mineurs": {"nombre": len(mineurs),
                           "part_aire": _arrondi(sum(pieces[k].aire for g in mineurs for k in g) / aire_scene)},
        "appui": {"objets": appuis, "sans_appui": sans_appui, "examines": len(objets),
                  "non_examines": non_examines},
        "interpenetration": {"paires": paires, "sol": sous_le_sol},
        "equilibre": equilibres,
        "echelles": echelles,
        "occupation": occupation,
        "definitions": {
            "ecart_relatif": "écart vertical entre le point le plus bas et la surface qui porte, sur la hauteur de "
                             "l'objet : 0 posé, > 0 flotte, < 0 s'enfonce",
            "contact": "surfaces à moins de %.1f %% de la diagonale du plus petit des deux" % (100 * CONTACT_RELATIF),
            "ferme": "aucune arête libre, ou au plus %.0f %% de rayons qui voient l'intérieur (l'erreur de parité qui "
                     "en découle est rapportée avec chaque paire) ; ne décide pas du nombre d'objets"
                     % (100 * INTERIEUR_VISIBLE_FERME),
            "part_portee": "part de l'emprise à moins de la tolérance de contact de ce qui porte ; sous un fond "
                           "courbe, elle dépend de cette tolérance (voir part_portee_a_double_tolerance)",
            "sol": "pièce d'épaisseur verticale < %.2f × largeur, au plus bas, sous %.0f %% de l'emprise des autres ; "
                   "sinon plan du point le plus bas" % (SOL_EPAISSEUR_SUR_LARGEUR, 100 * SOL_COUVRE)},
    })
    lim = rapport["limites"]
    if mode == "composantes":
        lim.append("un seul nœud porte de la géométrie : ses composantes connexes sont les pièces ; deux objets de ce "
                   "maillage dont des sommets coïncident y sont soudés et ne se distinguent pas")
    if len(objets) + len(mineurs) > 1 or len(pieces) > 1:
        lim.append("découpe par statique, entre pièces d'un même sous-arbre du fichier (enfants d'un même parent, ou "
                   "composantes d'un même maillage) : une pièce posée et en équilibre sur un seul support reste un "
                   "objet distinct même si elle y est fixée (plateau sur un pied central) ; une pièce posée sur deux "
                   "supports et stable sur eux seuls fait corps avec eux (planche en pont) ; une pièce qui tomberait "
                   "reste distincte si elle n'est posée que par son dessous, et rejoint ce qu'elle touche par ses "
                   "flancs" + (" ; dans un maillage unique, une plaque ou une coque qui touche une autre pièce en "
                               "devient un détail (une assiette rangée dans le maillage de la table rejoint la table)"
                               if mode == "composantes" else ""))
    if mineures:
        lim.append("%d pièces au-delà des %d plus grandes : %d touchent (contact mesuré) autre chose que le sol et "
                   "passent par les lois de la découpe, dont %d rejoignent un objet examiné ; aucune n'est rattachée "
                   "sans contact mesuré, le sol ne réunit rien ; %d objets non examinés, nommés dans "
                   "appui.non_examines (sans_appui ne parle que des %d objets examinés)" % (
                       len(mineures), PIECES_ANALYSEES, len(au_contact), rattachees, len(mineurs), len(objets)))
    if majore:
        lim.append("nombre d'objets majoré : %d petites pièces au contact au-delà du budget de %d, %d contacts "
                   "candidats non mesurés au-delà de %d distances, %d couples de boîtes non énumérés ; ces pièces sont "
                   "comptées chacune comme un objet, alors que les lois auraient pu les réunir" % (
                       budget_contact["au_contact_au_dela_du_budget"], PIECES_AU_CONTACT,
                       budget_contact["candidates_non_mesurees"], MESURES_DE_CONTACT,
                       budget_contact["couples_non_enumeres"]))
    for coque in sorted({c for c, _ in coques_creuses}):
        contenus = sorted(k for c, k in coques_creuses if c == coque)
        lim.append("objet %d : surface fermée aux faces tournées vers l'intérieur (orientation cohérente, volume signé "
                   "négatif) qui contient de la matière des objets %s ; la parité le lit comme un plein, la géométrie ne "
                   "tranche pas entre un plein retourné et une cavité modelée en creux (une pièce vue du dedans) : "
                   "leur interpénétration, leur inclusion et leur appui sur lui valent pour un plein" % (coque, contenus))
    ouverts = [i for i, o in enumerate(objets) if not o.ferme]
    if ouverts:
        lim.append("objets ouverts %s : la part d'un autre objet dans leur volume et leur équilibre ne sont pas "
                   "définis" % ouverts)
    lim.append("appui lu sur %d × %d rayons verticaux par objet ; volume occupé sur %d × %d rayons pour la scène"
               % (resolution, resolution, RESOLUTION_SCENE, RESOLUTION_SCENE))
    return rapport


def main(arguments: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if arguments is None else arguments
    if not arguments:
        print("usage: python -m juge_3d.scene FICHIER [FICHIER...]", file=sys.stderr)
        return 2
    for chemin in arguments:
        print(json.dumps(mesurer(chemin), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
