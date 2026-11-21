import argparse
import copy
import io
import json
import os
import shutil
import struct
import sys
import tempfile
from pathlib import Path

try:
    import pygltflib
except ImportError:
    class _GltfDict(dict):
        def __init__(self, **kwargs):
            super().__init__()
            for k, v in kwargs.items():
                setattr(self, k, v)

        def __getattr__(self, key):
            if key.startswith("_"):
                raise AttributeError(key)
            return self.get(key, None)

        def __setattr__(self, key, value):
            if key.startswith("_"):
                super().__setattr__(key, value)
            elif value is None:
                self.pop(key, None)
            else:
                self[key] = _wrap_gltf(value)

    def _wrap_gltf(val):
        if isinstance(val, _GltfDict):
            return val
        if isinstance(val, dict):
            d = _GltfDict()
            for k, v in val.items():
                d[k] = _wrap_gltf(v)
            return d
        if isinstance(val, list):
            return [_wrap_gltf(x) for x in val]
        return val

    class _BuiltinGLTF2:
        def __init__(self):
            self._doc = _GltfDict(
                asset=_GltfDict(version="2.0"),
                buffers=[],
                bufferViews=[],
                accessors=[],
                images=[],
                textures=[],
                materials=[],
                meshes=[],
                nodes=[],
                scenes=[],
                animations=[],
                extensionsUsed=[],
                extras=_GltfDict(),
            )
            self._blob = b""

        def __getattr__(self, key):
            if key.startswith("_"):
                raise AttributeError(key)
            return self._doc.get(key, None)

        def __setattr__(self, key, value):
            if key.startswith("_"):
                super().__setattr__(key, value)
            else:
                self._doc[key] = _wrap_gltf(value)

        def binary_blob(self) -> bytes:
            return self._blob

        def set_binary_blob(self, blob: bytes) -> None:
            self._blob = bytes(blob)

        def load(self, path: str):
            raw = Path(path).read_bytes()
            if len(raw) < 20:
                raise ValueError(f"Invalid GLB file: {path}")
            magic, version, _total_len = struct.unpack_from("<III", raw, 0)
            if magic != 0x46546C67:
                raise ValueError(f"Not a GLB file (magic={magic:#x}): {path}")
            offset = 12
            json_dict = {}
            blob = b""
            while offset + 8 <= len(raw):
                chunk_len, chunk_type = struct.unpack_from("<II", raw, offset)
                offset += 8
                chunk_data = raw[offset: offset + chunk_len]
                offset += chunk_len
                if chunk_type == 0x4E4F534A:
                    json_dict = json.loads(chunk_data.decode("utf-8").rstrip(" \t\r\n\x00"))
                elif chunk_type == 0x004E4942:
                    blob = bytes(chunk_data)
            self._doc = _wrap_gltf(json_dict)
            for list_key in ("buffers", "bufferViews", "accessors", "images", "textures", "materials", "meshes", "nodes", "scenes", "animations", "extensionsUsed"):
                if self._doc.get(list_key) is None:
                    self._doc[list_key] = []
            if not self._doc.materials:
                self._doc.materials.append(_GltfDict(name="default", pbrMetallicRoughness=_GltfDict(baseColorFactor=[0.8, 0.8, 0.8, 1.0], metallicFactor=0.0, roughnessFactor=0.6)))
                for mesh in self._doc.meshes:
                    for prim in (mesh.get("primitives") or []):
                        if prim.get("material") is None:
                            prim["material"] = 0
            self._blob = blob
            return self

        def save_binary(self, path: str) -> None:
            doc_copy = json.loads(json.dumps(self._doc))
            for k in list(doc_copy.keys()):
                if doc_copy[k] == [] and k not in ("buffers", "bufferViews", "accessors", "meshes", "nodes", "scenes"):
                    doc_copy.pop(k, None)
            json_bytes = json.dumps(doc_copy, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            json_pad = (4 - (len(json_bytes) % 4)) % 4
            json_chunk = json_bytes + (b" " * json_pad)
            bin_bytes = bytes(self._blob or b"")
            bin_pad = (4 - (len(bin_bytes) % 4)) % 4
            bin_chunk = bin_bytes + (b"\x00" * bin_pad)
            total_len = 12 + 8 + len(json_chunk) + (8 + len(bin_chunk) if bin_chunk else 0)
            out = bytearray()
            out.extend(struct.pack("<III", 0x46546C67, 2, total_len))
            out.extend(struct.pack("<II", len(json_chunk), 0x4E4F534A))
            out.extend(json_chunk)
            if bin_chunk:
                out.extend(struct.pack("<II", len(bin_chunk), 0x004E4942))
                out.extend(bin_chunk)
            Path(path).write_bytes(bytes(out))

    class _BuiltinPygltflibModule:
        GLTF2 = _BuiltinGLTF2
        BufferView = _GltfDict
        Image = _GltfDict
        Texture = _GltfDict
        TextureInfo = _GltfDict
        OcclusionTextureInfo = _GltfDict
        PbrMetallicRoughness = _GltfDict
        Material = _GltfDict

    pygltflib = _BuiltinPygltflibModule()  # type: ignore[assignment]

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import material_manifest
import zones_en_primitives

EXT_TRANSMISSION = "KHR_materials_transmission"
EXT_VOLUME = "KHR_materials_volume"
EXT_IOR = "KHR_materials_ior"
EXT_SPECULAR = "KHR_materials_specular"
EXT_CLEARCOAT = "KHR_materials_clearcoat"
EXT_SHEEN = "KHR_materials_sheen"
EXT_ANISOTROPY = "KHR_materials_anisotropy"
EXT_EMISSIVE_STRENGTH = "KHR_materials_emissive_strength"

DEFAULT_TEST_GLB = "/home/juan/AuroraIA/application/output/3d/generations/asus_maxprec/asus_maxprec_mesh_opt.glb"


def _ensure_used(g, name):
    if g.extensionsUsed is None:
        g.extensionsUsed = []
    if name not in g.extensionsUsed:
        g.extensionsUsed.append(name)


def _append_png_texture(g, png_bytes, name):
    blob = bytearray(g.binary_blob())
    while len(blob) % 4:
        blob.append(0)
    offset = len(blob)
    blob.extend(png_bytes)
    while len(blob) % 4:
        blob.append(0)
    g.bufferViews.append(pygltflib.BufferView(buffer=0, byteOffset=offset, byteLength=len(png_bytes)))
    g.images.append(pygltflib.Image(bufferView=len(g.bufferViews) - 1, mimeType="image/png", name=name))
    g.textures.append(pygltflib.Texture(source=len(g.images) - 1, name=name))
    g.buffers[0].byteLength = len(blob)
    g.set_binary_blob(bytes(blob))
    return len(g.textures) - 1


def _replace_glb_image(g, image_index, png_bytes):
    blob = g.binary_blob()
    target_bv = g.images[image_index].bufferView
    order = sorted(range(len(g.bufferViews)), key=lambda i: g.bufferViews[i].byteOffset or 0)
    out = bytearray()
    for i in order:
        bv = g.bufferViews[i]
        if len(out) % 4:
            out.extend(b"\x00" * (4 - len(out) % 4))
        if i == target_bv:
            data = png_bytes
        else:
            off = bv.byteOffset or 0
            data = blob[off: off + bv.byteLength]
        bv.byteOffset = len(out)
        bv.byteLength = len(data)
        out.extend(data)
    g.buffers[0].byteLength = len(out)
    g.set_binary_blob(bytes(out))


def _pack_ao_into_mr(g, mat, ao_bytes):
    pbr = mat.pbrMetallicRoughness
    if pbr is None or pbr.metallicRoughnessTexture is None:
        return False
    from PIL import Image
    img_idx = g.textures[pbr.metallicRoughnessTexture.index].source
    bv = g.bufferViews[g.images[img_idx].bufferView]
    blob = g.binary_blob()
    off = bv.byteOffset or 0
    mr = Image.open(io.BytesIO(blob[off: off + bv.byteLength])).convert("RGB")
    ao = Image.open(io.BytesIO(ao_bytes)).convert("L").resize(mr.size)
    _, gc, bc = mr.split()
    packed = Image.merge("RGB", (ao, gc, bc))
    buf = io.BytesIO()
    packed.save(buf, format="PNG")
    _replace_glb_image(g, img_idx, buf.getvalue())
    g.images[img_idx].mimeType = "image/png"
    return True


def _rgb(value):
    rgb = material_manifest.parse_color(value)
    return [round(c, 6) for c in rgb]


def _apply_zone(g, zone, alpha_fallback, mask_cache, idx=None, masque=True):
    """Pose les canaux d'une zone sur un materiau.

    `idx` : materiau vise (par defaut celui du manifeste). `masque=False` : la zone a sa propre primitive (voir
    zones_en_primitives) ; la primitive EST le masque, la texture de masque n'est donc ni ajoutee ni referencee
    et les facteurs scalaires (rugosite, metal, couleur) s'appliquent a toute la primitive.
    """
    ch = zone.get("channels") or {}
    idx = zone["target"]["material_index"] if idx is None else idx
    mat = g.materials[idx]
    ext = mat.extensions or {}
    mask_tex = None
    mask = zone["target"].get("mask_png") if masque else None
    if mask:
        if mask in mask_cache:
            mask_tex = mask_cache[mask]
        elif Path(mask).is_file():
            mask_tex = _append_png_texture(g, Path(mask).read_bytes(), "aurora_mask_" + zone["zone_id"])
            mask_cache[mask] = mask_tex
    if "transmission" in ch:
        t = {"transmissionFactor": float(ch["transmission"])}
        if mask_tex is not None:
            t["transmissionTexture"] = {"index": mask_tex}
        ext[EXT_TRANSMISSION] = t
        _ensure_used(g, EXT_TRANSMISSION)
    if "thickness" in ch or "attenuationColor" in ch:
        # Zone a primitive propre : son materiau est un clone de l'origine, la zone COMPLETE le volume herite
        # (une couleur d'attenuation sans distance ni epaisseur n'a aucun effet : remplacer le volume entier
        # rendait la teinte d'un liquide inerte).
        v = dict(ext.get(EXT_VOLUME) or {}) if not masque else {}
        if "thickness" in ch:
            v["thicknessFactor"] = float(ch["thickness"])
        if "attenuationColor" in ch:
            v["attenuationColor"] = _rgb(ch["attenuationColor"])
        ext[EXT_VOLUME] = v
        _ensure_used(g, EXT_VOLUME)
    if "ior" in ch:
        ext[EXT_IOR] = {"ior": float(ch["ior"])}
        _ensure_used(g, EXT_IOR)
    if "specular" in ch:
        ext[EXT_SPECULAR] = {"specularFactor": float(ch["specular"])}
        _ensure_used(g, EXT_SPECULAR)
    if "clearcoat" in ch or "clearcoatRoughness" in ch:
        c = {"clearcoatFactor": float(ch.get("clearcoat", 1.0))}
        if "clearcoatRoughness" in ch:
            c["clearcoatRoughnessFactor"] = float(ch["clearcoatRoughness"])
        ext[EXT_CLEARCOAT] = c
        _ensure_used(g, EXT_CLEARCOAT)
    if "sheen" in ch or "sheenColor" in ch:
        s = float(ch.get("sheen", 1.0))
        base = _rgb(ch.get("sheenColor", "#ffffff"))
        ext[EXT_SHEEN] = {
            "sheenColorFactor": [round(c * s, 6) for c in base],
            # DECOUPLE (27/07): cable sur la rugosite de BASE, une fourrure
            # bien reglee (base 0.9) ecrasait son propre halo duveteux a
            # l'invisibilite. La BRDF sheen modelise les fibres: elle a sa
            # propre rugosite. Repli retrocompatible sur roughness.
            "sheenRoughnessFactor": float(
                ch.get("sheenRoughness", ch.get("roughness", 0.5))),
        }
        _ensure_used(g, EXT_SHEEN)
    if "anisotropy" in ch or "anisotropyStrength" in ch:
        a = {"anisotropyStrength": float(ch.get("anisotropyStrength", 1.0))}
        if "anisotropy" in ch:
            a["anisotropyRotation"] = float(ch["anisotropy"])
        ext[EXT_ANISOTROPY] = a
        _ensure_used(g, EXT_ANISOTROPY)
    if "emissiveFactor" in ch or "emissiveStrength" in ch:
        mat.emissiveFactor = _rgb(ch.get("emissiveFactor", "#ffffff"))
        if "emissiveStrength" in ch:
            ext[EXT_EMISSIVE_STRENGTH] = {"emissiveStrength": float(ch["emissiveStrength"])}
            _ensure_used(g, EXT_EMISSIVE_STRENGTH)
        if mask_tex is not None:
            mat.emissiveTexture = pygltflib.TextureInfo(index=mask_tex)
    if ("roughness" in ch or "metallic" in ch or "baseColor" in ch) and mask_tex is None:
        if mat.pbrMetallicRoughness is None:
            mat.pbrMetallicRoughness = pygltflib.PbrMetallicRoughness()
        has_orm_tex = getattr(mat.pbrMetallicRoughness, "metallicRoughnessTexture", None) is not None
        if not has_orm_tex:
            if "roughness" in ch:
                mat.pbrMetallicRoughness.roughnessFactor = float(ch["roughness"])
            if "metallic" in ch:
                mat.pbrMetallicRoughness.metallicFactor = float(ch["metallic"])
        elif not masque:
            # Zone portee par sa propre primitive, carte ORM attachee : le metal declare par la zone est un
            # scalaire de CETTE zone, multiplie par le canal B de la carte (0 = dielectrique force, ce que
            # demande un verre ou un liquide ; 1 = la carte decide). Forcer 1.0 ici rendait un verre aussi
            # metallique que le canal B de la carte. La rugosite garde le facteur du materiau d'origine : la
            # dynamique par texel de la carte est conservee.
            if "metallic" in ch:
                mat.pbrMetallicRoughness.metallicFactor = float(ch["metallic"])
        else:
            # Si une carte ORM par-texel est deja attachee, ne pas ecraser le canal B (metallic)
            # par metallicFactor=0.0 ni ecraser la dynamique de rugosite par un facteur bas.
            mat.pbrMetallicRoughness.metallicFactor = 1.0
            mat.pbrMetallicRoughness.roughnessFactor = 1.0
        if "baseColor" in ch and mat.pbrMetallicRoughness.baseColorTexture is None:
            rgb = _rgb(ch["baseColor"])
            if rgb is not None:
                mat.pbrMetallicRoughness.baseColorFactor = [rgb[0], rgb[1], rgb[2], 1.0]
    flow = zone.get("flow")
    if flow and (mask_tex is not None or not masque):
        extras = dict(getattr(mat, "extras", None) or {})
        extras["aurora_flow"] = {
            "vitesse": float(flow.get("vitesse", 1.0)),
            "direction": list(flow.get("direction", [0.0, -1.0])),
            "schema": "aurora.flow.v1",
        }
        mat.extras = extras
    if alpha_fallback and float(ch.get("transmission", 0.0)) > 0.5:
        mat.alphaMode = "BLEND"
        if mat.pbrMetallicRoughness is None:
            mat.pbrMetallicRoughness = pygltflib.PbrMetallicRoughness()
        bcf = list(mat.pbrMetallicRoughness.baseColorFactor or [1.0, 1.0, 1.0, 1.0])
        bcf[3] = 0.45
        mat.pbrMetallicRoughness.baseColorFactor = bcf
    mat.extensions = ext
    return idx


# Ce qui rend un materiau transparent. Un materiau sans transmission n'a plus d'usage d'un volume (l'epaisseur et
# l'attenuation ne s'appliquent qu'a la lumiere transmise).
EXT_DIFFUSE_TRANSMISSION = "KHR_materials_diffuse_transmission"
TRANSPARENCE = (EXT_TRANSMISSION, EXT_VOLUME, EXT_DIFFUSE_TRANSMISSION)


def _transmissive(zone):
    return float((zone.get("channels") or {}).get("transmission", 0.0)) > 0.0


def _sans_transparence(mat):
    """Retire d'un materiau sa transparence : transmission, volume, et le repli alpha de cette transmission.

    Un alphaMode BLEND porte par un materiau TRANSMISSIF est le repli de sa transmission pour les viewers qui ne
    la calculent pas (alpha_fallback, profil optique) : il part avec elle. Sans transmission, un BLEND est une
    propriete propre de la texture (cheveux, feuillage) et reste. Rend True si une transmission a ete retiree.
    """
    ext = dict(mat.extensions or {})
    avait = EXT_TRANSMISSION in ext or EXT_DIFFUSE_TRANSMISSION in ext
    for nom in TRANSPARENCE:
        ext.pop(nom, None)
    mat.extensions = ext
    if avait and (mat.alphaMode or "OPAQUE") == "BLEND":
        mat.alphaMode = "OPAQUE"
        pbr = mat.pbrMetallicRoughness
        if pbr is not None and pbr.baseColorFactor and len(pbr.baseColorFactor) == 4:
            bcf = list(pbr.baseColorFactor)
            bcf[3] = 1.0
            pbr.baseColorFactor = bcf
    return avait


def _triangles_du_materiau(g, idx):
    total = 0
    for i_m, i_p in zones_en_primitives.primitives_du_materiau(g, idx):
        prim = g.meshes[i_m].primitives[i_p]
        if prim.indices is not None:
            total += int(g.accessors[prim.indices].count) // 3
        elif prim.attributes is not None and prim.attributes.POSITION is not None:
            total += int(g.accessors[prim.attributes.POSITION].count) // 3
    return total


def _extras(objet):
    valeur = getattr(objet, "extras", None)
    return dict(valeur) if isinstance(valeur, dict) else {}


def _decouper_materiau(g, idx, zones, alpha_fallback):
    """Une primitive et un materiau par zone masquee d'un materiau (loi : zones_en_primitives).

    Rend (ok, nouveaux materiaux touches, rapport du materiau, rapports des zones).
    """
    rapport = {"materiau_origine": idx, "zones": [z["zone_id"] for z in zones], "decoupe": False}
    try:
        masques = [zones_en_primitives.lire_masque(z["target"]["mask_png"]) for z in zones]
    except Exception as exc:  # noqa: BLE001 - un masque illisible n'est pas une decoupe silencieusement fausse
        rapport["motif"] = "masque illisible : %r" % (exc,)
        return False, [], rapport, []
    et = zones_en_primitives.etiqueter(g, idx, masques)
    if not et["ok"]:
        rapport["motif"] = et["motif"]
        return False, [], rapport, []
    prims = et["primitives"]
    n_tri = sum(len(p["faces"]) for p in prims)
    aire_tot = float(sum(float(p["aire"].sum()) for p in prims)) or 1.0
    k = len(zones)
    tri = [sum(int((p["etiquettes"] == e).sum()) for p in prims) for e in range(k + 1)]
    aire = [sum(float(p["aire"][p["etiquettes"] == e].sum()) for p in prims) / aire_tot for e in range(k + 1)]
    tri_init = [sum(int((p["initiales"] == e).sum()) for p in prims) for e in range(k + 1)]

    origine = copy.deepcopy(g.materials[idx])
    nom_origine = origine.name or "materiau_%d" % idx
    materiau_par_etiquette = {0: idx}
    crees, rapports_zones = [], []
    for e, zone in enumerate(zones, start=1):
        entree = {"zone_id": zone["zone_id"], "label": zone.get("label"), "materiau_origine": idx,
                  "decoupee": True, "triangles": tri[e], "triangles_avant_vote": tri_init[e],
                  "part_surface": round(aire[e], 6), "materiau_cree": None}
        if tri[e] == 0:
            entree["motif"] = ("aucun triangle : son masque ne couvre la majorite d'aucun triangle"
                               if tri_init[e] == 0 else
                               "aucun triangle apres le vote : ses triangles etaient isoles dans d'autres zones")
            rapports_zones.append(entree)
            continue
        mat = copy.deepcopy(origine)
        if not _transmissive(zone):
            _sans_transparence(mat)
        mat.name = "%s__%s" % (nom_origine, zone["zone_id"])
        mat.extras = {**_extras(origine), "aurora_zone": {"zone_id": zone["zone_id"], "label": zone.get("label"),
                                                          "materiau_origine": idx}}
        g.materials.append(mat)
        nouveau = len(g.materials) - 1
        _apply_zone(g, zone, alpha_fallback, {}, idx=nouveau, masque=False)
        materiau_par_etiquette[e] = nouveau
        entree["materiau_cree"] = nouveau
        crees.append(nouveau)
        rapports_zones.append(entree)
    if tri[0] > 0:
        transmission_retiree = _sans_transparence(g.materials[idx])
        if not g.materials[idx].name:
            # Le matériau de ce qui n'appartient à aucune zone porte un nom, comme ceux des zones : dans un
            # logiciel de film un matériau se choisit par son nom.
            g.materials[idx].name = "%s__reste" % nom_origine
        g.materials[idx].extras = {**_extras(g.materials[idx]),
                                   "aurora_zone": {"zone_id": None, "residuel": True, "materiau_origine": idx}}
        crees.insert(0, idx)
    else:
        transmission_retiree = False
    avant = sum(len(g.meshes[i_m].primitives) for i_m in {p["maillage"] for p in prims})
    ecrit = zones_en_primitives.reecrire_primitives(g, et, materiau_par_etiquette)
    apres = sum(len(g.meshes[i_m].primitives) for i_m in {p["maillage"] for p in prims})
    rapport.update({
        "decoupe": True,
        "jeu_uv": et["jeu_uv"],
        "triangles": n_tri,
        "primitives_decoupees": len(prims),
        "primitives_avant": avant,
        "primitives_apres": apres,
        "primitives_ecrites": ecrit["primitives_ecrites"],
        "residuel": {"triangles": tri[0], "part_surface": round(aire[0], 6),
                     "materiau": idx if tri[0] else None,
                     "transmission_retiree": transmission_retiree},
        "vote": {"tours": max(p["vote"]["tours"] for p in prims),
                 "converge": all(p["vote"]["converge"] for p in prims),
                 "triangles_rattaches": sum(p["vote"]["triangles_rattaches"] for p in prims)},
        "regle": "majorite de couverture (> 1/2, la zone la plus specifique a egalite), puis vote "
                 "d'anneau sur le maillage soude (>= 2 voisins d'arete, strictement majoritaire)",
    })
    return True, crees, rapport, rapports_zones


def _nettoyer_extensions_materiaux(g):
    """Retire de extensionsUsed/Required les KHR_materials_* qu'aucun materiau ne porte plus."""
    portees = set()
    for mat in g.materials or []:
        portees.update((mat.extensions or {}).keys())
    for champ in ("extensionsUsed", "extensionsRequired"):
        liste = getattr(g, champ, None)
        if liste:
            setattr(g, champ, [e for e in liste if not str(e).startswith("KHR_materials_") or e in portees])


def apply_manifest(glb_path, manifest, output_path, alpha_fallback=False, ao_path=None):
    ok, errors = material_manifest.validate(manifest)
    if not ok:
        return {"ok": False, "errors": errors}
    manifest = material_manifest.normalize(manifest)
    g = pygltflib.GLTF2().load(str(glb_path))
    n_materials = len(g.materials or [])
    for i, zone in enumerate(manifest["zones"]):
        if zone["target"]["material_index"] >= n_materials:
            return {"ok": False, "errors": ["zones[%d].target.material_index %d hors limite (%d materiaux)" % (i, zone["target"]["material_index"], n_materials)]}
    original_bv_count = len(g.bufferViews)
    mask_cache = {}
    touched = []
    labels = {z.get("label") for z in manifest["zones"]}
    multi = len(manifest["zones"]) > 1 and len(labels) > 1
    surface_keys = ("sheen", "sheenColor", "clearcoat", "clearcoatRoughness",
                    "transmission", "ior", "thickness", "attenuationColor",
                    "anisotropy", "anisotropyStrength", "specular",
                    "roughness", "metallic")

    # UNE PRIMITIVE PAR ZONE. L'indice, le volume, le metal, la rugosite et le vernis sont des scalaires par
    # materiau : deux zones masquees d'un meme materiau ne peuvent pas le partager (21/11 : verre et limonade
    # ecrits sur un seul materiau, tout l'objet en verre). Des que deux zones masquees visent le meme materiau,
    # sa geometrie est decoupee ; une seule zone masquee, ou des zones sans masque : comportement d'origine.
    masquees = {}
    for rang, zone in enumerate(manifest["zones"]):
        chemin = zone["target"].get("mask_png")
        if chemin and Path(chemin).is_file():
            masquees.setdefault(int(zone["target"]["material_index"]), []).append(rang)
    decoupes, rapports_zones, decoupees = [], {}, set()
    for idx, rangs in sorted(masquees.items()):
        if len(rangs) < 2:
            continue
        ok_d, crees, rapport_d, rz = _decouper_materiau(
            g, idx, [manifest["zones"][r] for r in rangs], alpha_fallback)
        decoupes.append(rapport_d)
        if ok_d:
            decoupees.update(rangs)
            touched.extend(crees)
            for r, entree in zip(rangs, rz):
                rapports_zones[r] = entree
    for rang, zone in enumerate(manifest["zones"]):
        if rang in decoupees:
            continue
        idx_z = int(zone["target"]["material_index"])
        a_masque = rang in masquees.get(idx_z, [])
        echec = next((d for d in decoupes if d["materiau_origine"] == idx_z and not d["decoupe"]), None)
        rapports_zones[rang] = {
            "zone_id": zone["zone_id"], "label": zone.get("label"), "materiau_origine": idx_z,
            "decoupee": False, "triangles": _triangles_du_materiau(g, idx_z), "part_surface": None,
            "materiau_cree": None,
            "motif": ("decoupe impossible (%s) : canaux poses sur le materiau entier" % echec.get("motif")
                      if echec is not None else
                      "seule zone masquee de son materiau : canaux poses sur le materiau entier, "
                      "transmission masquee par texture" if a_masque else
                      "zone sans masque lisible : canaux poses sur le materiau entier"),
        }
        z = zone
        if not zone.get("target", {}).get("mask_png"):
            ch = dict(zone.get("channels", {}))
            if multi:
                ch = {k: v for k, v in ch.items() if k not in surface_keys}
            ef = ch.get("emissiveFactor")
            if isinstance(ef, str) and ef.startswith("#") and len(ef) >= 7:
                try:
                    ef = [int(ef[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
                except ValueError:
                    ef = None
            if isinstance(ef, (list, tuple)) and len(ef) >= 3 and min(ef[:3]) > 0.7:
                ch.pop("emissiveFactor", None)
                ch.pop("emissiveStrength", None)
            if not ch:
                rapports_zones[rang]["motif"] = ("aucun canal applicable sans masque (canaux de surface "
                                                 "reserves aux zones masquees)")
                rapports_zones[rang]["appliquee"] = False
                continue
            z = dict(zone)
            z["channels"] = ch
        touched.append(_apply_zone(g, z, alpha_fallback, mask_cache))
    if any(d["decoupe"] for d in decoupes):
        _nettoyer_extensions_materiaux(g)
    if not touched and n_materials:
        touched = [0]
    ao_packed = False
    if ao_path:
        ao_bytes = Path(ao_path).read_bytes()
        ao_tex = _append_png_texture(g, ao_bytes, "aurora_ao")
        mr_empaquetees = set()
        for idx in sorted(set(touched)):
            mat = g.materials[idx]
            mat.occlusionTexture = pygltflib.OcclusionTextureInfo(index=ao_tex)
            # Les materiaux d'une decoupe partagent la meme carte metal-rugosite : elle s'empaquette une fois.
            pbr = mat.pbrMetallicRoughness
            mr = pbr.metallicRoughnessTexture.index if pbr is not None and pbr.metallicRoughnessTexture else None
            source = g.textures[mr].source if mr is not None else None
            if source is not None and source in mr_empaquetees:
                ao_packed = True
                continue
            if _pack_ao_into_mr(g, mat, ao_bytes):
                ao_packed = True
                mr_empaquetees.add(source)
    extras = g.extras if isinstance(g.extras, dict) else {}
    extras["aurora_material_intel"] = manifest
    g.extras = extras
    g.save_binary(str(output_path))
    return {
        "ok": Path(output_path).is_file() and Path(output_path).stat().st_size > 1000,
        "output": str(output_path),
        "zones_applied": len(manifest["zones"]),
        "materials_touched": sorted(set(touched)),
        "extensions_used": list(g.extensionsUsed or []),
        "images_added": len(g.bufferViews) - original_bv_count,
        "ao_packed_in_mr": ao_packed,
        "size_bytes": Path(output_path).stat().st_size if Path(output_path).is_file() else 0,
        # Une entree par zone, dans l'ordre du manifeste : triangles, part de surface, materiau cree.
        "zones": [rapports_zones.get(r) for r in range(len(manifest["zones"]))],
        # Une entree par materiau vise par au moins deux zones masquees (decoupe faite ou motif de refus).
        "decoupes": decoupes,
        "materials_created": sorted(m for d in rapports_zones.values() if d and d.get("materiau_cree") is not None
                                    for m in [d["materiau_cree"]]),
    }


def _make_fallback_glb(workdir):
    import trimesh
    mesh = trimesh.creation.box(extents=(1.0, 1.0, 1.0))
    mesh.visual = trimesh.visual.TextureVisuals(
        material=trimesh.visual.material.PBRMaterial(baseColorFactor=[180, 180, 190, 255], roughnessFactor=0.6),
    )
    path = os.path.join(workdir, "fallback_cube.glb")
    mesh.export(path)
    return path


def _self_test(glb_path, keep):
    workdir = tempfile.mkdtemp(prefix="aurora_glbmat_")
    result = {"ok": False, "checks": {}, "workdir": workdir}
    try:
        if not Path(glb_path).is_file():
            glb_path = _make_fallback_glb(workdir)
            result["fallback_glb"] = True
        result["glb"] = str(glb_path)
        manifest = {
            "schema": material_manifest.SCHEMA_ID,
            "zones": [{
                "zone_id": "selftest_body",
                "label": "paint_gloss",
                "target": {"material_index": 0},
                "channels": {
                    "clearcoat": 1.0,
                    "clearcoatRoughness": 0.08,
                    "emissiveFactor": "#ff2040",
                    "emissiveStrength": 4.0,
                },
                "confidence": 0.92,
                "source": "self_test",
            }],
        }
        out = os.path.join(workdir, "selftest_out.glb")
        apply_res = apply_manifest(glb_path, manifest, out, alpha_fallback=False, ao_path=None)
        result["apply"] = apply_res
        checks = result["checks"]
        checks["apply_ok"] = bool(apply_res.get("ok"))
        if not checks["apply_ok"]:
            return result
        g1 = pygltflib.GLTF2().load(str(glb_path))
        g2 = pygltflib.GLTF2().load(out)
        ext = (g2.materials[0].extensions or {})
        checks["clearcoat_present"] = ext.get(EXT_CLEARCOAT, {}).get("clearcoatFactor") == 1.0
        checks["clearcoat_roughness"] = ext.get(EXT_CLEARCOAT, {}).get("clearcoatRoughnessFactor") == 0.08
        checks["emissive_strength_present"] = ext.get(EXT_EMISSIVE_STRENGTH, {}).get("emissiveStrength") == 4.0
        ef = g2.materials[0].emissiveFactor or []
        checks["emissive_factor_rgb"] = len(ef) == 3 and abs(ef[0] - 1.0) < 1e-3 and abs(ef[1] - 32 / 255.0) < 1e-3 and abs(ef[2] - 64 / 255.0) < 1e-3
        used = g2.extensionsUsed or []
        checks["extensions_used_listed"] = EXT_CLEARCOAT in used and EXT_EMISSIVE_STRENGTH in used
        extras = g2.extras or {}
        checks["extras_manifest_embedded"] = isinstance(extras.get("aurora_material_intel"), dict) and extras["aurora_material_intel"].get("schema") == material_manifest.SCHEMA_ID
        checks["bufferviews_intact"] = (
            len(g2.bufferViews) >= len(g1.bufferViews)
            and all(g2.bufferViews[i].byteLength == g1.bufferViews[i].byteLength for i in range(len(g1.bufferViews)))
        )
        checks["accessors_intact"] = len(g2.accessors or []) == len(g1.accessors or [])
        checks["meshes_intact"] = len(g2.meshes or []) == len(g1.meshes or [])
        checks["animations_intact"] = len(g2.animations or []) == len(g1.animations or [])
        import trimesh
        scene = trimesh.load(out, force="scene")
        faces = sum(int(geo.faces.shape[0]) for geo in scene.geometry.values() if hasattr(geo, "faces"))
        checks["trimesh_loads"] = faces > 0
        result["trimesh_faces"] = faces
        result["output_size_bytes"] = Path(out).stat().st_size
        result["ok"] = all(checks.values())
        if keep:
            result["output"] = out
        return result
    except Exception as exc:
        result["error"] = repr(exc)
        return result
    finally:
        if not keep:
            shutil.rmtree(workdir, ignore_errors=True)
            result.pop("workdir", None)


def _self_test_manifest(manifest_path, glb_path, keep):
    workdir = tempfile.mkdtemp(prefix="aurora_glbmat_manifest_")
    result = {"ok": False, "checks": {}, "workdir": workdir, "manifest": str(manifest_path)}
    try:
        with open(manifest_path, "r", encoding="utf-8") as fh:
            manifest = json.load(fh)
        checks = result["checks"]
        valid, errors = material_manifest.validate(manifest)
        checks["manifest_valid"] = valid
        if not valid:
            result["errors"] = errors
            return result
        if not glb_path or not Path(glb_path).is_file():
            glb_path = _make_fallback_glb(workdir)
            result["fallback_glb"] = True
        result["glb"] = str(glb_path)
        out = os.path.join(workdir, "manifest_selftest_out.glb")
        apply_res = apply_manifest(glb_path, manifest, out, alpha_fallback=True, ao_path=None)
        result["apply"] = apply_res
        checks["apply_ok"] = bool(apply_res.get("ok"))
        if not checks["apply_ok"]:
            return result
        g2 = pygltflib.GLTF2().load(out)
        extras = g2.extras or {}
        checks["extras_manifest_embedded"] = (
            isinstance(extras.get("aurora_material_intel"), dict)
            and extras["aurora_material_intel"].get("schema") == material_manifest.SCHEMA_ID
        )
        checks["all_zones_applied"] = apply_res.get("zones_applied") == len(manifest.get("zones", []))
        result["extensions_used"] = list(g2.extensionsUsed or [])
        result["output_size_bytes"] = Path(out).stat().st_size
        result["ok"] = all(checks.values())
        if keep:
            result["output"] = out
        return result
    except Exception as exc:
        result["error"] = repr(exc)
        return result
    finally:
        if not keep:
            shutil.rmtree(workdir, ignore_errors=True)
            result.pop("workdir", None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb")
    ap.add_argument("--manifest")
    ap.add_argument("--output")
    ap.add_argument("--alpha-fallback", action="store_true")
    ap.add_argument("--ao")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--self-test-manifest", dest="self_test_manifest")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    if a.self_test_manifest:
        result = _self_test_manifest(a.self_test_manifest, a.glb, a.keep)
    elif a.self_test:
        result = _self_test(a.glb or DEFAULT_TEST_GLB, a.keep)
    elif a.glb and a.manifest and a.output:
        try:
            with open(a.manifest, "r", encoding="utf-8") as fh:
                manifest = json.load(fh)
            result = apply_manifest(a.glb, manifest, a.output, alpha_fallback=a.alpha_fallback, ao_path=a.ao)
        except Exception as exc:
            result = {"ok": False, "errors": [repr(exc)]}
    else:
        result = {"ok": False, "errors": ["--glb --manifest --output requis (ou --self-test)"]}
    print("AURORA_GLB_MATERIAL_WRITER_RESULT:" + json.dumps(result, ensure_ascii=False))
    sys.exit(0 if result.get("ok") else 1)


if __name__ == "__main__":
    main()
