"""Alléger un GLB de ce que rien n'utilise : textures sans référence, images sans texture, copies d'images.

Le défaut corrigé (instrument `juge_3d.fichier`, 21/11/2026) : les fichiers livrés portaient des images qu'aucune
texture, donc aucun matériau, n'utilise — 94,8 Mo sur 156 (61 %) pour un personnage animé, 140 Mo sur 214 (66 %)
pour une machine, 27 Mo sur 78 pour une lanterne, dont trois copies exactes des images affichées. Chaque étape qui
réécrit les matières ajoute ses textures au tampon et laisse les précédentes en place. Rien de cela ne s'affiche :
c'est du poids à télécharger, à stocker et à charger pour rien.

La loi, sans rien savoir du sujet ni de l'étape qui a écrit le fichier — un fichier livré ne porte rien que rien
ne référence :

1. une **texture** est utilisée si un objet du document la désigne par une propriété de texture (toute clé qui
   se termine par « Texture » et porte un `index`, où qu'elle soit : matériau, extension, extras) ;
2. une **image** est utilisée si une texture gardée la désigne (`source`, y compris dans les extensions de
   texture) ou si une propriété d'image d'une extension la désigne ;
3. deux images **identiques à l'octet** (même type, mêmes octets) n'en font qu'une : les textures désignent la
   première ;
4. une **vue du tampon** que plus rien ne désigne est retirée, et le tampon est récrit sans elle.

Rien de ce qui s'affiche ne change : les accesseurs gardent leurs octets, chaque matériau désigne les mêmes octets
d'image qu'avant. Le module le VÉRIFIE sur le fichier récrit avant de remplacer l'original ; au moindre écart, ou
devant une construction qu'il ne sait pas suivre (tampon compressé par meshopt, extension de texture inconnue), il
laisse le fichier tel quel et dit pourquoi.

    python fichier_allege.py ENTREE.glb [--sortie SORTIE.glb]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Callable, Iterator

SCHEMA = "aurora.fichier-allege.v1"
# Une extension qui range des données de vue ailleurs que dans la vue elle-même : le tampon ne se récrit pas
# sans la comprendre.
EXTENSIONS_NON_SUIVIES = ("EXT_meshopt_compression",)


def _parcourir(noeud: Any, chemin: tuple = ()) -> Iterator[tuple[tuple, Any, Any, Any]]:
    """Chaque (chemin, conteneur, clé, valeur) du document, en profondeur."""
    if isinstance(noeud, dict):
        for cle, valeur in noeud.items():
            yield chemin + (cle,), noeud, cle, valeur
            yield from _parcourir(valeur, chemin + (cle,))
    elif isinstance(noeud, list):
        for i, valeur in enumerate(noeud):
            yield chemin + (i,), noeud, i, valeur
            yield from _parcourir(valeur, chemin + (i,))


def _entier(valeur: Any) -> bool:
    return isinstance(valeur, int) and not isinstance(valeur, bool)


def _references_de_textures(gltf: dict) -> list[tuple[dict, tuple]]:
    """Objets qui désignent une texture : la valeur d'une clé « …Texture » portant un `index` entier."""
    refs = []
    for chemin, _, cle, valeur in _parcourir(gltf):
        if (isinstance(cle, str) and cle.lower().endswith("texture") and isinstance(valeur, dict)
                and _entier(valeur.get("index")) and chemin[0] != "textures"):
            refs.append((valeur, chemin))
    return refs


def _references_d_images(gltf: dict) -> list[tuple[Any, Any, tuple]]:
    """(conteneur, clé, chemin) de chaque entier qui désigne une image : `source` d'une texture ou de ses
    extensions, et toute propriété d'extension dont le nom contient « image » (entier ou listes d'entiers)."""
    refs: list[tuple[Any, Any, tuple]] = []
    for i, texture in enumerate(gltf.get("textures", [])):
        for chemin, conteneur, cle, valeur in _parcourir(texture, ("textures", i)):
            if cle == "source" and _entier(valeur):
                refs.append((conteneur, cle, chemin))
    for chemin, conteneur, cle, valeur in _parcourir(gltf):
        if chemin[0] in ("images", "textures") or "extensions" not in chemin:
            continue
        nom = next((c for c in reversed(chemin) if isinstance(c, str)), "")
        if "image" not in nom.lower():
            continue
        if _entier(valeur) and not isinstance(conteneur, dict):
            refs.append((conteneur, cle, chemin))                      # élément d'une liste d'indices d'images
        elif _entier(valeur) and isinstance(cle, str) and "image" in cle.lower():
            refs.append((conteneur, cle, chemin))
    return refs


def _references_de_vues(gltf: dict) -> list[tuple[dict, tuple]]:
    """Objets qui désignent une vue du tampon : toute clé `bufferView` entière du document."""
    return [(conteneur, chemin) for chemin, conteneur, cle, valeur in _parcourir(gltf)
            if cle == "bufferView" and _entier(valeur)]


def _octets_de_vue(gltf: dict, binaire: bytes, index: int) -> bytes | None:
    vues = gltf.get("bufferViews", [])
    if not 0 <= index < len(vues):
        return None
    vue = vues[index]
    if vue.get("buffer", 0) != 0:
        return None
    debut = int(vue.get("byteOffset", 0))
    return bytes(binaire[debut: debut + int(vue["byteLength"])])


def _empreinte_d_image(gltf: dict, binaire: bytes, index: int) -> tuple | None:
    """Ce qui fait qu'une image est la même : son type et ses octets (ou son adresse, si elle est hors du fichier)."""
    images = gltf.get("images", [])
    if not 0 <= index < len(images):
        return None
    image = images[index]
    if "bufferView" in image:
        octets = _octets_de_vue(gltf, binaire, image["bufferView"])
        if octets is None:
            return None
        return ("octets", image.get("mimeType"), len(octets), hashlib.sha256(octets).hexdigest())
    if "uri" in image:
        return ("adresse", image.get("mimeType"), image["uri"])
    return None


def _ce_qui_s_affiche(gltf: dict, binaire: bytes) -> dict[str, Any]:
    """Ce qui ne doit pas changer : les octets de chaque accesseur, et l'image que désigne chaque référence de
    texture du document (par son chemin). Sert à comparer avant et après."""
    accesseurs = []
    for a in gltf.get("accessors", []):
        morceaux = []
        for conteneur, _ in _references_de_vues(a):
            octets = _octets_de_vue(gltf, binaire, conteneur["bufferView"])
            morceaux.append(None if octets is None else hashlib.sha256(octets).hexdigest())
        accesseurs.append((a.get("byteOffset", 0), a.get("count"), a.get("type"), a.get("componentType"), morceaux))
    textures = gltf.get("textures", [])
    affichees = []
    for ref, chemin in _references_de_textures(gltf):
        index = ref["index"]
        texture = textures[index] if 0 <= index < len(textures) else {}
        sources = sorted(v for _, _, cle, v in _parcourir(texture) if cle == "source" and _entier(v))
        affichees.append((chemin, texture.get("sampler"), texture.get("name"),
                          [_empreinte_d_image(gltf, binaire, s) for s in sources],
                          {k: v for k, v in ref.items() if k != "index"}))
    autres_vues = []
    for conteneur, chemin in _references_de_vues(gltf):
        if chemin[0] in ("accessors", "images"):
            continue
        octets = _octets_de_vue(gltf, binaire, conteneur["bufferView"])
        autres_vues.append((chemin, None if octets is None else hashlib.sha256(octets).hexdigest()))
    return {"accesseurs": accesseurs, "textures": sorted(affichees, key=lambda t: json.dumps(t[0])),
            "autres_vues": sorted(autres_vues, key=lambda t: json.dumps(t[0]))}


def _retirer(liste: list, garder: list[bool]) -> dict[int, int]:
    """Retire de `liste` les éléments non gardés ; rend la correspondance ancien indice → nouvel indice."""
    nouvel = {}
    restes = []
    for i, element in enumerate(liste):
        if garder[i]:
            nouvel[i] = len(restes)
            restes.append(element)
    liste[:] = restes
    return nouvel


def _alleger_document(gltf: dict, binaire: bytearray) -> tuple[bytearray, dict[str, Any]]:
    """Retire du document ce que rien n'utilise et récrit le tampon. Modifie `gltf` ; rend le tampon et le bilan."""
    bilan: dict[str, Any] = {}
    textures, images, vues = gltf.get("textures", []), gltf.get("images", []), gltf.get("bufferViews", [])

    # 1. Textures que rien ne désigne.
    refs_t = _references_de_textures(gltf)
    utilisees = [False] * len(textures)
    for ref, _ in refs_t:
        if 0 <= ref["index"] < len(textures):
            utilisees[ref["index"]] = True
    bilan["textures_retirees"] = [{"indice": i, "nom": t.get("name")} for i, t in enumerate(textures) if not utilisees[i]]
    if textures:
        nouvel = _retirer(textures, utilisees)
        for ref, _ in refs_t:
            if ref["index"] in nouvel:
                ref["index"] = nouvel[ref["index"]]

    # 2. Copies d'images : les références vont à la première image de mêmes octets.
    refs_i = _references_d_images(gltf)
    premiere: dict[tuple, int] = {}
    remplace: dict[int, int] = {}
    for i in range(len(images)):
        empreinte = _empreinte_d_image(gltf, binaire, i)
        if empreinte is None:
            continue
        if empreinte in premiere:
            remplace[i] = premiere[empreinte]
        else:
            premiere[empreinte] = i
    for conteneur, cle, _ in refs_i:
        if conteneur[cle] in remplace:
            conteneur[cle] = remplace[conteneur[cle]]
    bilan["copies_d_images"] = [{"indice": i, "copie_de": j} for i, j in sorted(remplace.items())]

    # 3. Images que plus aucune texture ne désigne.
    utilisees = [False] * len(images)
    for conteneur, cle, _ in refs_i:
        if 0 <= conteneur[cle] < len(images):
            utilisees[conteneur[cle]] = True
    octets_images = 0
    retirees = []
    for i, image in enumerate(images):
        if not utilisees[i]:
            taille = int(vues[image["bufferView"]]["byteLength"]) if "bufferView" in image else 0
            octets_images += taille
            retirees.append({"indice": i, "nom": image.get("name"), "octets": taille, "copie_de": remplace.get(i)})
    bilan["images_retirees"], bilan["octets_d_images_retires"] = retirees, octets_images
    if images:
        nouvel = _retirer(images, utilisees)
        for conteneur, cle, _ in refs_i:
            if conteneur[cle] in nouvel:
                conteneur[cle] = nouvel[conteneur[cle]]

    # 4. Vues que plus rien ne désigne, puis le tampon sans elles.
    refs_v = _references_de_vues(gltf)
    utilisees = [False] * len(vues)
    for conteneur, _ in refs_v:
        if 0 <= conteneur["bufferView"] < len(vues):
            utilisees[conteneur["bufferView"]] = True
    bilan["vues_retirees"] = int(len(vues) - sum(utilisees))
    if vues:
        nouvel = _retirer(vues, utilisees)
        for conteneur, _ in refs_v:
            if conteneur["bufferView"] in nouvel:
                conteneur["bufferView"] = nouvel[conteneur["bufferView"]]
    nouveau = bytearray()
    place: dict[tuple[int, int], int] = {}
    for vue in sorted((v for v in vues if v.get("buffer", 0) == 0), key=lambda v: int(v.get("byteOffset", 0))):
        debut, taille = int(vue.get("byteOffset", 0)), int(vue["byteLength"])
        if (debut, taille) not in place:                    # deux vues sur les mêmes octets les partagent toujours
            while len(nouveau) % 4:
                nouveau.append(0)
            place[(debut, taille)] = len(nouveau)
            nouveau += binaire[debut: debut + taille]
        vue["byteOffset"] = place[(debut, taille)]
    while len(nouveau) % 4:
        nouveau.append(0)
    if gltf.get("buffers"):
        gltf["buffers"][0]["byteLength"] = len(nouveau)
    for cle in ("textures", "images"):
        if cle in gltf and not gltf[cle]:
            del gltf[cle]                                   # une liste vide n'est pas valide en glTF
    bilan["octets_du_tampon"] = {"avant": len(binaire), "apres": len(nouveau)}
    return nouveau, bilan


def alleger(source: str | Path, sortie: str | Path | None = None, *,
            dire: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Allège `source` (ou écrit `sortie`) si quelque chose est à retirer et si le fichier récrit affiche
    exactement la même chose. Rend ce qui a été retiré, ou le motif quand rien ne l'a été. Ne lève jamais
    d'exception sur un fichier."""
    from monde import animation_gltf, glb_lecture

    source = Path(source)
    cible = Path(sortie) if sortie else source
    rapport: dict[str, Any] = {"schema": SCHEMA, "fichier": str(source), "sortie": None, "modifie": False}
    if source.suffix.lower() != ".glb" or not source.is_file():
        rapport["motif"] = "seul un fichier GLB existant est allégé"
        return rapport
    try:
        gltf, binaire = glb_lecture.lire(source)
    except Exception as erreur:  # noqa: BLE001 - un fichier illisible est rapporté, jamais levé
        rapport["motif"] = "fichier non lu : %s: %s" % (type(erreur).__name__, erreur)
        return rapport
    non_suivies = sorted(set(gltf.get("extensionsUsed", [])) & set(EXTENSIONS_NON_SUIVIES))
    if non_suivies:
        rapport["motif"] = "tampon décrit par %s : non récrit" % ", ".join(non_suivies)
        return rapport
    if any(b.get("uri") for b in gltf.get("buffers", [])[:1]):
        rapport["motif"] = "le premier tampon est un fichier séparé : non récrit"
        return rapport
    taille_avant = source.stat().st_size
    try:
        avant = _ce_qui_s_affiche(gltf, binaire)
        nouveau, bilan = _alleger_document(gltf, binaire)
    except Exception as erreur:  # noqa: BLE001 - document que la loi ne sait pas suivre : laissé intact
        rapport["motif"] = "document non suivi, fichier laissé intact : %s: %s" % (type(erreur).__name__, erreur)
        return rapport
    rapport.update(bilan)
    if not (bilan["textures_retirees"] or bilan["images_retirees"] or bilan["vues_retirees"]
            or len(nouveau) < len(binaire)):
        rapport["motif"] = "rien à retirer : tout ce que le fichier porte est utilisé"
        return rapport
    cible.parent.mkdir(parents=True, exist_ok=True)
    descripteur, provisoire = tempfile.mkstemp(dir=str(cible.parent), prefix=cible.stem + ".", suffix=".provisoire.glb")
    os.close(descripteur)
    try:
        animation_gltf._ecrire(Path(provisoire), gltf, nouveau)
        relu, relu_binaire = glb_lecture.lire(provisoire)
        apres = _ce_qui_s_affiche(relu, relu_binaire)
        if apres != avant:
            differents = [cle for cle in avant if avant[cle] != apres.get(cle)]
            rapport["motif"] = "le fichier récrit n'affiche pas la même chose (%s) : original gardé" % ", ".join(differents)
            return rapport
        taille_apres = Path(provisoire).stat().st_size
        os.replace(provisoire, cible)
        rapport.update({"modifie": True, "sortie": str(cible), "octets": {"avant": taille_avant, "apres": taille_apres},
                        "part_retiree": round(1.0 - taille_apres / max(taille_avant, 1), 6)})
        if dire:
            dire("%s allégé : %d image(s) inutilisée(s) retirée(s) dont %d copie(s), %.1f Mo → %.1f Mo" % (
                source.name, len(bilan["images_retirees"]), len(bilan["copies_d_images"]),
                taille_avant / 1e6, taille_apres / 1e6))
    except Exception as erreur:  # noqa: BLE001 - écriture ou relecture en panne : l'original reste intact
        rapport["motif"] = "écriture ou vérification interrompue, original gardé : %s: %s" % (
            type(erreur).__name__, erreur)
    finally:
        if os.path.exists(provisoire):
            os.unlink(provisoire)
    return rapport


def main(arguments: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description="Alléger un GLB des textures et images que rien n'utilise")
    a.add_argument("fichier")
    a.add_argument("--sortie", help="fichier allégé (par défaut : remplace l'entrée)")
    args = a.parse_args(arguments)
    rapport = alleger(args.fichier, args.sortie)
    print(json.dumps(rapport, ensure_ascii=False, indent=1, default=str))
    return 0 if rapport.get("modifie") else 2


if __name__ == "__main__":
    raise SystemExit(main())
