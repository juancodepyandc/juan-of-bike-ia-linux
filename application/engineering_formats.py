"""Échange de modèles 3D dans tous les formats utiles, avec relecture et contrôle d'aller-retour.

Contrat commun : une liste d'objets {nom, maillage (trimesh, millimètres, Z vers le haut, repère monde), couleur (r, g, b
de 0 à 1), matiere, meta}. Les pièces du moteur d'assemblages s'y ramènent par `objets_depuis_pieces`, tout fichier lu
par `importer`.

Écriture (`exporter`) :
  step   B-rep STEP AP214 avec noms et couleurs (XCAF) : chaque maillage fermé devient un solide cousu, puis les faces
         coplanaires et contiguës sont fusionnées en faces planes EXACTES (une boîte rend 6 faces, pas 12 triangles) ;
         les cylindres et révolutions reconnus sur le maillage deviennent des faces cylindriques exactes (`cylindres`)
  stl    maillage de l'ensemble (binaire, mm)
  3mf    un objet nommé par pièce, unité millimètre, couleurs (impression 3D multi-pièces)
  obj    + .mtl, un groupe et un matériau par pièce
  ply    ensemble avec couleur par sommet
  glb / gltf  glTF 2.0 (mètres, Y vers le haut, conversion faite), une maille nommée par pièce
  usda / usdc / usdz  OpenUSD (Z vers le haut, metersPerUnit 0,001), une UsdGeom.Mesh et une couleur par pièce

Lecture (`importer`) : les mêmes formats, plus IGES et BREP ; tout revient en millimètres, Z vers le haut.
`aller_retour` écrit puis relit chaque format et mesure l'écart : nombre de pièces, volume total, boîte englobante.
"""
from __future__ import annotations

import json
import math
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

FORMATS_ECRITURE = ("step", "stl", "3mf", "obj", "ply", "glb", "gltf", "usda", "usdc", "usdz")
FORMATS_LECTURE = FORMATS_ECRITURE + ("stp", "iges", "igs", "brep", "off", "usd")
# glTF : mètres, +Y haut. Repère Aurora : millimètres, +Z haut. (x, y, z)_gltf = (x, z, −y) / 1000
_Z_VERS_Y = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)


# --------------------------------------------------------------------------- objets

def objet(nom: str, maillage, couleur=(0.7, 0.7, 0.72), matiere: str = "", **meta) -> dict[str, Any]:
    c = [float(x) for x in couleur[:3]]
    if max(c) > 1.0:                       # couleur donnée en 0-255
        c = [x / 255.0 for x in c]
    return {"nom": str(nom), "maillage": maillage, "couleur": tuple(min(1.0, max(0.0, x)) for x in c), "matiere": matiere, "meta": meta}


def objets_depuis_pieces(pieces: dict[str, Any]) -> list[dict[str, Any]]:
    """Pièces du moteur d'assemblages (solides manifold, mm) → objets d'échange, avec teinte de la matière."""
    from application import engineering_standards as normes
    from application.engineering_assembly import vers_trimesh
    out = []
    for p in pieces.values():
        if p.final is None or p.final.is_empty():
            continue
        m = normes.MATIERES.get(p.matiere) or {}
        f = (p.parametres or {}).get("finition") or {}
        rgb = f.get("couleur") or [c / 255.0 for c in m.get("couleur", (180, 180, 185))]
        out.append(objet(p.id, vers_trimesh(p.final), rgb, p.matiere, nom_long=p.nom, origine=p.origine,
                         reference=p.reference or (p.article or {}).get("designation", "")))
    return out


def _scene(objets: list[dict[str, Any]], gltf: bool = False):
    import trimesh
    s = trimesh.Scene()
    for o in objets:
        m = o["maillage"].copy()
        rgba = (np.array([*o["couleur"], 1.0]) * 255).astype(np.uint8)
        m.visual = trimesh.visual.ColorVisuals(m, face_colors=np.tile(rgba, (len(m.faces), 1)))
        if gltf:
            m.apply_transform(_Z_VERS_Y)
            m.apply_scale(0.001)
        s.add_geometry(m, node_name=o["nom"], geom_name=o["nom"])
    return s


# --------------------------------------------------------------------------- STEP (OCP / OpenCascade)

def _silence_occ() -> None:
    """Les traducteurs d'OpenCascade écrivent leurs statistiques sur la sortie standard : coupées."""
    try:
        from OCP.Message import Message, Message_Gravity
        for p in list(Message.DefaultMessenger_s().Printers()):
            p.SetTraceLevel(Message_Gravity.Message_Fail)
    except Exception:
        pass


def _forme_depuis_maillage(m, tol: float = 1e-3):
    """Solide B-rep d'un maillage fermé : triangles cousus, puis faces coplanaires fusionnées (surfaces planes exactes)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace, BRepBuilderAPI_Sewing, BRepBuilderAPI_MakeSolid
    from OCP.gp import gp_Pnt
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopoDS import TopoDS
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.ShapeFix import ShapeFix_Solid
    v = np.asarray(m.vertices, dtype=float)
    pts = [gp_Pnt(*map(float, p)) for p in v]
    couture = BRepBuilderAPI_Sewing(tol)
    for a, b, c in np.asarray(m.faces):
        poly = BRepBuilderAPI_MakePolygon(pts[a], pts[b], pts[c], True)
        if not poly.IsDone():
            continue
        f = BRepBuilderAPI_MakeFace(poly.Wire(), True)
        if f.IsDone():
            couture.Add(f.Face())
    couture.Perform()
    forme = couture.SewedShape()
    if m.is_watertight:
        ex = TopExp_Explorer(forme, TopAbs_SHELL)
        if ex.More():
            sol = BRepBuilderAPI_MakeSolid(TopoDS.Shell(ex.Current()))
            if sol.IsDone():
                fix = ShapeFix_Solid(sol.Solid())
                fix.Perform()
                forme = fix.Solid()
    unif = ShapeUpgrade_UnifySameDomain(forme, True, True, True)
    unif.SetLinearTolerance(tol)
    unif.SetAngularTolerance(1e-4)
    unif.Build()
    return unif.Shape()


def compter_faces(forme) -> dict[str, int]:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane, GeomAbs_Cylinder
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    n = {"faces": 0, "planes": 0, "cylindres": 0}
    ex = TopExp_Explorer(forme, TopAbs_FACE)
    while ex.More():
        t = BRepAdaptor_Surface(TopoDS.Face(ex.Current())).GetType()
        n["faces"] += 1
        n["planes"] += t == GeomAbs_Plane
        n["cylindres"] += t == GeomAbs_Cylinder
        ex.Next()
    return n


def ecrire_step(objets: list[dict[str, Any]], chemin: Path, formes: dict[str, Any] | None = None) -> dict[str, Any]:
    """STEP AP214 nommé et coloré. `formes` : B-rep exacts déjà connus (nom → TopoDS_Shape), prioritaires sur le maillage."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.Interface import Interface_Static
    from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ColorSurf
    _silence_occ()
    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    bilan = {}
    for o in objets:
        forme = (formes or {}).get(o["nom"]) or _forme_depuis_maillage(o["maillage"])
        lab = st.AddShape(forme, False)
        TDataStd_Name.Set_s(lab, TCollection_ExtendedString(o["nom"]))
        ct.SetColor(lab, Quantity_Color(*o["couleur"], Quantity_TOC_RGB), XCAFDoc_ColorSurf)
        bilan[o["nom"]] = compter_faces(forme)
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    Interface_Static.SetCVal_s("write.step.schema", "AP214IS")
    w = STEPCAFControl_Writer()
    w.SetNameMode(True)
    w.SetColorMode(True)
    w.Transfer(doc, STEPControl_AsIs)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    if w.Write(str(chemin)) != IFSelect_RetDone:
        raise RuntimeError(f"écriture STEP refusée : {chemin}")
    return bilan


def _lire_cao(chemin: Path, deflexion_mm: float = 0.02) -> list[dict[str, Any]]:
    """STEP (noms et couleurs), IGES ou BREP → objets maillés (déflexion linéaire bornée)."""
    from OCP.BRep import BRep_Builder, BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS, TopoDS_Shape
    import trimesh
    _silence_occ()
    formes: list[tuple[str, Any, tuple]] = []
    suf = chemin.suffix.lower().lstrip(".")
    if suf in ("step", "stp"):
        from OCP.STEPCAFControl import STEPCAFControl_Reader
        from OCP.TCollection import TCollection_ExtendedString
        from OCP.TDataStd import TDataStd_Name
        from OCP.collections import Sequence_TDF_Label as TDF_LabelSequence
        from OCP.TDocStd import TDocStd_Document
        from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ColorSurf
        from OCP.Quantity import Quantity_Color
        doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
        r = STEPCAFControl_Reader()
        r.SetNameMode(True)
        r.SetColorMode(True)
        if r.ReadFile(str(chemin)) != IFSelect_RetDone or not r.Transfer(doc):
            raise RuntimeError(f"lecture STEP impossible : {chemin}")
        st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
        ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
        labels = TDF_LabelSequence()
        st.GetFreeShapes(labels)
        pile = [labels.Value(i + 1) for i in range(labels.Length())]
        while pile:
            lab = pile.pop(0)
            if st.IsAssembly_s(lab):
                comp = TDF_LabelSequence()
                st.GetComponents_s(lab, comp)
                pile += [comp.Value(i + 1) for i in range(comp.Length())]
                continue
            forme = st.GetShape_s(lab)
            ref = lab
            if st.IsReference_s(lab):
                from OCP.TDF import TDF_Label
                ref = TDF_Label()
                st.GetReferredShape_s(lab, ref)
            nom_attr = TDataStd_Name()
            nom = f"objet_{len(formes) + 1}"
            for l_ in (lab, ref):
                if l_.FindAttribute(TDataStd_Name.GetID_s(), nom_attr):
                    nom = nom_attr.Get().ToExtString()
                    break
            col = Quantity_Color()
            rgb = (0.7, 0.7, 0.72)
            for l_ in (lab, ref):
                if ct.GetColor(st.GetShape_s(l_), XCAFDoc_ColorSurf, col):
                    rgb = (col.Red(), col.Green(), col.Blue())
                    break
            formes.append((nom, forme, rgb))
    elif suf in ("iges", "igs"):
        from OCP.IGESControl import IGESControl_Reader
        r = IGESControl_Reader()
        if r.ReadFile(str(chemin)) != IFSelect_RetDone:
            raise RuntimeError(f"lecture IGES impossible : {chemin}")
        r.TransferRoots()
        formes.append((chemin.stem, r.OneShape(), (0.7, 0.7, 0.72)))
    else:
        forme = TopoDS_Shape()
        BRepTools.Read_s(forme, str(chemin), BRep_Builder())
        formes.append((chemin.stem, forme, (0.7, 0.7, 0.72)))
    out = []
    for nom, forme, rgb in formes:
        BRepMesh_IncrementalMesh(forme, deflexion_mm, False, 0.2, True)
        V, F = [], []
        ex = TopExp_Explorer(forme, TopAbs_FACE)
        while ex.More():
            face = TopoDS.Face(ex.Current())
            loc = TopLoc_Location()
            tri = BRep_Tool.Triangulation_s(face, loc)
            if tri is not None:
                tr = loc.Transformation()
                base = len(V)
                for i in range(1, tri.NbNodes() + 1):
                    p = tri.Node(i).Transformed(tr)
                    V.append((p.X(), p.Y(), p.Z()))
                inv = face.Orientation() == TopAbs_REVERSED
                for i in range(1, tri.NbTriangles() + 1):
                    a, b, c = tri.Triangle(i).Get()
                    F.append((base + a - 1, base + c - 1, base + b - 1) if inv else (base + a - 1, base + b - 1, base + c - 1))
            ex.Next()
        if F:
            m = trimesh.Trimesh(np.array(V), np.array(F), process=True)
            m.merge_vertices()
            out.append(objet(nom, m, rgb))
    return out


# --------------------------------------------------------------------------- OpenUSD

def ecrire_usd(objets: list[dict[str, Any]], chemin: Path) -> None:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, UsdUtils, Vt
    usdz = chemin.suffix.lower() == ".usdz"
    cible = chemin.with_name(chemin.stem + "_usdz_racine.usdc") if usdz else chemin
    chemin.parent.mkdir(parents=True, exist_ok=True)
    stage = Usd.Stage.CreateNew(str(cible))
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 0.001)
    racine = UsdGeom.Xform.Define(stage, "/Assemblage")
    stage.SetDefaultPrim(racine.GetPrim())
    pris = set()
    for o in objets:
        nom = "".join(c if c.isalnum() or c == "_" else "_" for c in o["nom"]) or "piece"
        if nom[0].isdigit():
            nom = "p_" + nom
        while nom in pris:
            nom += "_"
        pris.add(nom)
        m = o["maillage"]
        geo = UsdGeom.Mesh.Define(stage, f"/Assemblage/{nom}")
        geo.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*map(float, p)) for p in m.vertices]))
        geo.CreateFaceVertexCountsAttr(Vt.IntArray([3] * len(m.faces)))
        geo.CreateFaceVertexIndicesAttr(Vt.IntArray([int(i) for i in np.asarray(m.faces).ravel()]))
        geo.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
        geo.CreateDisplayColorAttr(Vt.Vec3fArray([Gf.Vec3f(*o["couleur"])]))
        geo.GetPrim().SetCustomDataByKey("aurora:nom", o["nom"])
        if o.get("matiere"):
            geo.GetPrim().SetCustomDataByKey("aurora:matiere", o["matiere"])
        mat = UsdShade.Material.Define(stage, f"/Assemblage/{nom}_materiau")
        sh = UsdShade.Shader.Define(stage, f"/Assemblage/{nom}_materiau/surface")
        sh.CreateIdAttr("UsdPreviewSurface")
        sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*o["couleur"]))
        sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(0.5)
        mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), "surface")
        UsdShade.MaterialBindingAPI.Apply(geo.GetPrim()).Bind(mat)
    stage.GetRootLayer().Save()
    if usdz:
        UsdUtils.CreateNewUsdzPackage(Sdf.AssetPath(str(cible)), str(chemin))
        cible.unlink()


def _lire_usd(chemin: Path) -> list[dict[str, Any]]:
    from pxr import Usd, UsdGeom
    import trimesh
    stage = Usd.Stage.Open(str(chemin))
    mpu = UsdGeom.GetStageMetersPerUnit(stage) or 0.01
    echelle = mpu * 1000.0
    y_haut = UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.y
    cache = UsdGeom.XformCache()
    out = []
    for prim in stage.Traverse():
        if not prim.IsA(UsdGeom.Mesh):
            continue
        g = UsdGeom.Mesh(prim)
        pts = np.array(g.GetPointsAttr().Get(), dtype=float)
        cnt = np.array(g.GetFaceVertexCountsAttr().Get(), dtype=int)
        idx = np.array(g.GetFaceVertexIndicesAttr().Get(), dtype=int)
        M = np.array(cache.GetLocalToWorldTransform(prim), dtype=float).T
        pts = (np.c_[pts, np.ones(len(pts))] @ M.T)[:, :3] * echelle
        if y_haut:
            pts = pts[:, [0, 2, 1]] * np.array([1, -1, 1])
        faces, k = [], 0
        for n in cnt:                         # polygones en éventail
            f = idx[k:k + n]
            faces += [(f[0], f[i], f[i + 1]) for i in range(1, n - 1)]
            k += n
        col = g.GetDisplayColorAttr().Get()
        rgb = tuple(col[0]) if col else (0.7, 0.7, 0.72)
        nom = prim.GetCustomDataByKey("aurora:nom") or prim.GetName()
        out.append(objet(nom, trimesh.Trimesh(pts, np.array(faces), process=True), rgb,
                         prim.GetCustomDataByKey("aurora:matiere") or ""))
    return out


# --------------------------------------------------------------------------- Wavefront OBJ

def _nom_sur(nom: str) -> str:
    return "".join(c if c.isalnum() or c in "_-." else "_" for c in nom) or "piece"


def ecrire_obj(objets: list[dict[str, Any]], chemin: Path) -> None:
    """OBJ + MTL : un objet `o`, un matériau et ses faces par pièce (indices globaux, mm, 9 chiffres significatifs)."""
    mtl = chemin.with_suffix(".mtl")
    L = [f"# Aurora : millimètres, Z vers le haut, {len(objets)} pièces", f"mtllib {mtl.name}"]
    M = []
    base = 1
    for o in objets:
        n = _nom_sur(o["nom"])
        m = o["maillage"]
        L += [f"o {n}", f"usemtl {n}"]
        L += [f"v {x:.9g} {y:.9g} {z:.9g}" for x, y, z in np.asarray(m.vertices)]
        L += [f"f {a + base} {b + base} {c + base}" for a, b, c in np.asarray(m.faces)]
        base += len(m.vertices)
        M += [f"newmtl {n}", "Kd {:.4f} {:.4f} {:.4f}".format(*o["couleur"]), "Ka 0 0 0", "Ks 0.1 0.1 0.1", "Ns 50", "d 1", ""]
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("\n".join(L) + "\n")
    mtl.write_text("\n".join(M))


def _lire_obj(chemin: Path) -> list[dict[str, Any]]:
    """OBJ par objet `o` (ou groupe `g`) ; polygones en éventail ; couleur Kd du .mtl ; indices négatifs admis."""
    import trimesh
    couleurs: dict[str, tuple] = {}
    V: list[tuple[float, float, float]] = []
    groupes: list[list] = []                  # [nom, matériau, faces]
    for ligne in chemin.read_text(errors="replace").splitlines():
        t = ligne.split()
        if not t:
            continue
        if t[0] == "mtllib":
            mp = chemin.parent / " ".join(t[1:])
            if mp.is_file():
                cour = None
                for l2 in mp.read_text(errors="replace").splitlines():
                    u = l2.split()
                    if u and u[0] == "newmtl":
                        cour = " ".join(u[1:])
                    elif u and u[0] == "Kd" and cour:
                        couleurs[cour] = tuple(float(x) for x in u[1:4])
        elif t[0] == "v":
            V.append(tuple(float(x) for x in t[1:4]))
        elif t[0] in ("o", "g"):
            if not groupes or groupes[-1][2]:
                groupes.append([" ".join(t[1:]), None, []])
            else:
                groupes[-1][0] = " ".join(t[1:])
        elif t[0] == "usemtl":
            if not groupes:
                groupes.append([chemin.stem, None, []])
            groupes[-1][1] = " ".join(t[1:])
        elif t[0] == "f":
            if not groupes:
                groupes.append([chemin.stem, None, []])
            idx = [int(x.split("/")[0]) for x in t[1:]]
            idx = [i - 1 if i > 0 else len(V) + i for i in idx]
            groupes[-1][2] += [(idx[0], idx[k], idx[k + 1]) for k in range(1, len(idx) - 1)]
    Va = np.array(V, dtype=float)
    out = []
    for nom, mat, faces in groupes:
        if not faces:
            continue
        F = np.array(faces)
        utiles, inv = np.unique(F.ravel(), return_inverse=True)
        m = trimesh.Trimesh(Va[utiles], inv.reshape(-1, 3), process=True)
        out.append(objet(nom, m, couleurs.get(mat, (0.7, 0.7, 0.72))))
    return out


# --------------------------------------------------------------------------- écriture et lecture

def exporter(objets: list[dict[str, Any]], dossier: Path, formats: tuple[str, ...] = FORMATS_ECRITURE, nom: str = "assemblage",
             formes_exactes: dict[str, Any] | None = None) -> dict[str, Any]:
    """Écrit l'ensemble dans chaque format demandé. Rend {format: chemin} et le bilan des faces du STEP."""
    import trimesh
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    chemins: dict[str, str] = {}
    bilan: dict[str, Any] = {}
    for fmt in formats:
        ch = dossier / f"{nom}.{fmt}"
        if fmt == "step":
            bilan["step"] = ecrire_step(objets, ch, formes_exactes)
        elif fmt in ("usda", "usdc", "usdz"):
            ecrire_usd(objets, ch)
        elif fmt in ("glb", "gltf"):
            s = _scene(objets, gltf=True)
            if fmt == "glb":
                ch.write_bytes(s.export(file_type="glb"))
            else:
                fichiers = s.export(file_type="gltf")      # {nom: octets}, tampons séparés
                for k, v in fichiers.items():
                    cible = ch if k == "model.gltf" else dossier / k
                    cible.write_bytes(v if isinstance(v, bytes) else v.encode())
        elif fmt == "3mf":
            ch.write_bytes(_scene(objets).export(file_type="3mf"))
        elif fmt == "obj":
            ecrire_obj(objets, ch)
        elif fmt in ("stl", "ply"):
            tout = trimesh.util.concatenate([_scene([o]).to_geometry() for o in objets])
            ch.write_bytes(tout.export(file_type=fmt))
        else:
            raise ValueError(f"format inconnu : {fmt}")
        chemins[fmt] = str(ch)
    return {"fichiers": chemins, "bilan": bilan}


def importer(chemin: Path | str) -> list[dict[str, Any]]:
    """Lit un modèle (tout format de FORMATS_LECTURE) → objets en millimètres, Z vers le haut."""
    import trimesh
    chemin = Path(chemin)
    suf = chemin.suffix.lower().lstrip(".")
    if suf in ("step", "stp", "iges", "igs", "brep"):
        return _lire_cao(chemin)
    if suf in ("usd", "usda", "usdc", "usdz"):
        return _lire_usd(chemin)
    if suf == "obj":
        return _lire_obj(chemin)
    s = trimesh.load(str(chemin), force="scene", process=False)
    out = []
    gltf = suf in ("glb", "gltf")
    for nom_noeud in s.graph.nodes_geometry:
        T, g = s.graph[nom_noeud]
        m = s.geometry[g].copy()
        m.apply_transform(T)
        if gltf:
            m.apply_scale(1000.0)
            m.apply_transform(np.linalg.inv(_Z_VERS_Y))
        rgb = (0.7, 0.7, 0.72)
        try:
            fc = m.visual.face_colors
            if fc is not None and len(fc):
                rgb = tuple(np.asarray(fc[0][:3], dtype=float) / 255.0)
        except Exception:      # visuel texturé : couleur par défaut
            pass
        m.merge_vertices()
        out.append(objet(str(nom_noeud), m, rgb))
    return out


def mesures(objets: list[dict[str, Any]]) -> dict[str, Any]:
    vol = sum(abs(o["maillage"].volume) for o in objets if o["maillage"].is_volume or o["maillage"].is_watertight)
    pts = np.vstack([o["maillage"].vertices for o in objets]) if objets else np.zeros((1, 3))
    return {"pieces": len(objets), "volume_mm3": float(vol), "boite_mm": [pts.min(0).tolist(), pts.max(0).tolist()]}


def aller_retour(objets: list[dict[str, Any]], dossier: Path, formats: tuple[str, ...] = FORMATS_ECRITURE) -> dict[str, Any]:
    """Écrit chaque format, le relit et mesure l'écart à l'original : pièces, volume (%), boîte englobante (mm)."""
    ref = mesures(objets)
    ecrit = exporter(objets, dossier, formats)
    res = {"reference": ref, "formats": {}, "bilan_step": ecrit["bilan"].get("step")}
    for fmt, ch in ecrit["fichiers"].items():
        relu = importer(ch)
        m = mesures(relu)
        res["formats"][fmt] = {
            "fichier": ch, "octets": Path(ch).stat().st_size, "pieces_relues": m["pieces"],
            "ecart_volume_pct": 100 * abs(m["volume_mm3"] - ref["volume_mm3"]) / max(ref["volume_mm3"], 1e-9),
            "ecart_boite_mm": float(np.max(np.abs(np.array(m["boite_mm"]) - np.array(ref["boite_mm"])))),
        }
    return res


def main() -> int:
    import argparse
    a = argparse.ArgumentParser(description="Convertir un modèle 3D entre STEP, STL, 3MF, OBJ, PLY, glTF et USD")
    a.add_argument("entree")
    a.add_argument("sortie", help="dossier de sortie")
    a.add_argument("--formats", nargs="*", default=list(FORMATS_ECRITURE))
    a.add_argument("--controle", action="store_true", help="relit chaque fichier écrit et mesure l'écart")
    args = a.parse_args()
    objs = importer(args.entree)
    if args.controle:
        print(json.dumps(aller_retour(objs, Path(args.sortie), tuple(args.formats)), ensure_ascii=False, indent=2))
    else:
        print(json.dumps(exporter(objs, Path(args.sortie), tuple(args.formats), Path(args.entree).stem)["fichiers"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
