"""Émissions posées sur un objet livré : le flacon vaporise, la tasse fume, la bougie brûle, la fontaine jaillit.

Le contrat de demande dit, par sujet, la matière émise (`emission.type`) et d'où elle part (`emission.point` :
haut, avant, bas). Depuis le 16/11/2026 :
- la BOUCHE et la DIRECTION sont lues sur l'image de référence quand elle montre l'émission
  (`monde.reperage_emission` : la vision pointe la bouche, le panache donne la direction ; la profondeur est
  celle des sommets dont la couleur concorde avec le pixel de la bouche), sinon déduites de la boîte englobante ;
- un GAZ (fumée, vapeur, flamme) est simulé par les équations de Navier-Stokes (`monde.gaz`) ; la brume d'un
  vaporisateur est un spray de gouttelettes couplé à l'air (`monde.pulverisation`) ; chacun est posé à l'échelle
  du modèle comme volume animé dans le GLB (`monde.volume_gltf`) ;
- 17/11/2026 : le pchit commence par l'APPUI — le poussoir (repéré par la vision, sa matière et l'arête de la
  référence, `monde.poussoir`) descend pendant le jet, tient, remonte : une cible de morphing et sa piste
  « pchit » sur la même boucle que le spray ;
- 17/11/2026 : le modèle n'est plus réécrit par trimesh (qui effaçait les extensions d'un verre : transmission,
  volume, ior). Pour un gaz, le fichier livré est une COPIE octet pour octet du modèle, à laquelle on ajoute
  nœuds, pistes et cibles ; les extensions sont comparées avant et après ;
- un LIQUIDE (jet, gouttes) reste fait de vraies gouttes animées (`monde.emetteurs`).
Les volumes sont aussi écrits en VTK et rendus par f3d, ainsi que l'appui au repos et enfoncé (vérification
indépendante de notre viewer).
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import numpy as np

from monde import animation_gltf, emetteurs, export_gltf, gaz, glb_lecture, volume_gltf

# Taille réelle typique de la source de chaque émission (m) : l'émission suit la taille du modèle livré.
TAILLE_SOURCE = {"brume": 0.15, "vapeur": 0.10, "flamme": 0.25, "fumee": 1.0, "jet_liquide": 0.8, "gouttes": 0.3}
DIRECTIONS = {"haut": (0.0, 1.0, 0.12), "avant": (0.0, 0.2, 1.0), "bas": (0.0, -1.0, 0.0)}
POINT_PAR_DEFAUT = {"brume": "avant", "gouttes": "bas"}
INSTANTS_VERIFIES = (0.15, 0.45, 1.2)      # s : jet, nuage formé, dissipation


def emissions_du_contrat(contrat: dict | None) -> list[dict[str, Any]]:
    if not isinstance(contrat, dict) or contrat.get("source") != "llm":
        return []
    return [dict(s["emission"]) for s in contrat.get("sujets") or []
            if isinstance(s.get("emission"), dict) and s["emission"].get("type") in emetteurs.LOIS]


def _source_par_la_boite(bornes: np.ndarray, point: str) -> tuple[np.ndarray, np.ndarray]:
    (x0, y0, z0), (x1, y1, z1) = bornes
    hauteur = max(1e-6, y1 - y0)
    cx, cz = (x0 + x1) / 2.0, (z0 + z1) / 2.0
    origine = {"haut": (cx, y1 + 0.01 * hauteur, cz), "avant": (cx, y0 + 0.88 * hauteur, z1 + 0.01 * hauteur),
               "bas": (cx, y0, cz)}[point]
    d = np.asarray(DIRECTIONS[point], dtype=np.float64)
    return np.asarray(origine, dtype=np.float64), d / np.linalg.norm(d)


class _Modele:
    """Géométrie et couleurs du GLB, dans l'ordre exact de ses accesseurs (lues sans le réécrire)."""

    def __init__(self, chemin: Path):
        self.gltf, self.binaire = glb_lecture.lire(chemin)
        self.prims = glb_lecture.primitives(self.gltf)
        self.positions = [glb_lecture.positions_monde(self.gltf, self.binaire, p) for p in self.prims]
        self.sommets = np.concatenate(self.positions) if self.positions else np.zeros((1, 3))
        self._couleurs: np.ndarray | None = None

    @property
    def bornes(self) -> np.ndarray:
        return np.stack([self.sommets.min(axis=0), self.sommets.max(axis=0)])

    def couleurs(self) -> np.ndarray | None:
        if self._couleurs is None:
            morceaux = []
            for prim, pos in zip(self.prims, self.positions):
                c = glb_lecture.couleurs_sommets(self.gltf, self.binaire, prim)
                morceaux.append(c if c is not None else np.full((len(pos), 3), np.nan))
            self._couleurs = np.concatenate(morceaux) if morceaux else None
        return self._couleurs


def _appui_du_poussoir(modele: _Modele, reference: Path | None, reperage: dict | None, origine: np.ndarray,
                       echelle: float, spec) -> dict[str, Any] | None:
    """Le pchit commence par l'appui : le poussoir sous la bouche descend de la course pendant le jet.
    Rend, par maillage, les déplacements dans SON repère (cible de morphing) et les clés de l'appui."""
    from monde import poussoir, reperage_emission
    couleurs = modele.couleurs()
    if couleurs is None or reference is None or reperage is None:
        return None
    actionneur = reperage_emission.boite_actionneur(reference, "brume")
    y_min = reperage_emission.y_modele(reperage, modele.sommets, actionneur["bas_px"]) if actionneur else None
    trouve = poussoir.trouver_par_couleur(modele.sommets, couleurs, origine, y_min=y_min)
    if trouve is None:
        return None
    course = float(min(spec.course_m * echelle, trouve["course_max"]))
    deplace = poussoir.deplacements(trouve, len(modele.sommets), course)
    cibles, debut = {}, 0
    for prim, pos in zip(modele.prims, modele.positions):
        local = deplace[debut:debut + len(pos)].astype(np.float64)
        debut += len(pos)
        if not np.any(local):
            continue
        if prim["nom_maillage"] in cibles:                    # un maillage à plusieurs primitives : non géré
            return None
        # un déplacement du monde ramené dans le repère du maillage (partie linéaire inverse du nœud)
        cibles[prim["nom_maillage"]] = (np.linalg.inv(prim["matrice"][:3, :3]) @ local.T).T.astype(np.float32)
    boucle = emetteurs.LOIS["brume"].duree_boucle
    temps, poids = poussoir.cles_appui(spec.debut_s, spec.duree_s, boucle, spec.maintien_s)
    centre = [trouve["axe_xz"][0], 0.5 * (trouve["bas"] + trouve["haut"]), trouve["axe_xz"][1]]
    return {"cibles": cibles, "temps": temps, "poids": poids, "course": course,
            "rapport": {"rayon": round(trouve["rayon"], 5), "bas": round(trouve["bas"], 5),
                        "haut": round(trouve["haut"], 5), "sommets_mobiles": trouve["sommets"],
                        "course": round(course, 5), "actionneur_vision": actionneur},
            "vue": {"centre": centre, "hauteur": float(trouve["hauteur"]),
                    "instant_appuye": float(spec.debut_s + spec.duree_s + 0.5 * spec.maintien_s)}}


def verifier_f3d(volume, glb: Path, dossier_apercus: Path, dossier_verifications: Path, indice: int,
                 poussoir: dict[str, Any] | None = None) -> dict[str, Any]:
    """Le volume relu en VTK et rendu par f3d à trois instants, le GLB livré de face, et l'appui de près (au repos
    puis enfoncé) : jamais notre code."""
    import milieu_scene
    rendus = []
    mn, mx = volume.boite
    centre = 0.5 * (np.asarray(mn) + np.asarray(mx))
    for t in INSTANTS_VERIFIES:
        i = min(len(volume.images) - 1, int(round(t * volume.fps)))
        vti = gaz.ecrire_vti(volume, i, dossier_verifications / f"emission_{indice}_{volume.milieu}_{t:.2f}s.vti")
        png = dossier_apercus / f"emission_{indice}_{volume.milieu}_volume_{t:.2f}s.png"
        plage = ("--range=0,1",) if volume.nature == "gouttelettes" else ()
        res = milieu_scene.rendre_f3d(vti, png, 0.0, resolution=(700, 700), logiciel=True,
                                      options=("--volume", *plage, "--camera-direction=0,0,-1",
                                               f"--camera-focal-point={centre[0]},{centre[1]},{centre[2]}"))
        rendus.append({"instant_s": t, "image": i, "vti": str(vti), **{k: res.get(k) for k in ("ok", "png", "erreur")}})
    res = milieu_scene.rendre_f3d(glb, dossier_apercus / "emission_couleurs_face.png", 0.5, resolution=(900, 900),
                                  logiciel=True, options=("-a", "-t", "--camera-direction=0,0,-1"))
    rendus.append({"glb": str(glb), **{k: res.get(k) for k in ("ok", "png", "erreur")}})
    if poussoir:
        cible = np.asarray(poussoir["centre"], dtype=np.float64)
        recul = cible + np.array([1.0, 0.35, 1.0]) * 7.0 * poussoir["hauteur"]
        for etat, instant in (("repos", 0.0), ("appuye", poussoir["instant_appuye"])):
            res = milieu_scene.rendre_f3d(glb, dossier_apercus / f"emission_poussoir_{etat}.png", instant,
                                          resolution=(700, 700), logiciel=True,
                                          options=("-a", "-t", f"--animation-index={poussoir['piste']}",
                                                   f"--camera-position={recul[0]},{recul[1]},{recul[2]}",
                                                   f"--camera-focal-point={cible[0]},{cible[1]},{cible[2]}"))
            rendus.append({"poussoir": etat, "instant_s": instant, **{k: res.get(k) for k in ("ok", "png", "erreur")}})
    return {"ok": all(r.get("ok") for r in rendus), "rendus": rendus}


def _ajouter_gouttes(modele: _Modele, glb_sortie: Path, liquides: list[emetteurs.Emission]) -> dict[str, Any]:
    """Exporte les gouttes à part puis les annexe au modèle en conservant les pistes et les matériaux."""
    import trimesh
    scene = trimesh.Scene()
    extras: dict[str, dict] = {}
    pistes: dict[str, dict] = {}
    for emission in liquides:
        noeud, p, _ = emetteurs.construire(emission)
        for inst in noeud.instances:
            for partie in inst.objet.parties:
                maillage = export_gltf._preparer(partie.maillage, partie.materiau, 256)
                scene.add_geometry(maillage, node_name=inst.nom, geom_name=inst.nom, transform=inst.pose.matrice())
                extras[inst.nom] = {"emission": emission.type}
        pistes.update(p)
    doc, blob = animation_gltf._decoder(scene.export(file_type="glb", include_normals=True,
                                         tree_postprocessor=lambda arbre: export_gltf._matrices_en_trs(arbre, extras)))
    debut = glb_lecture.annexer_scene_generee(modele.gltf, modele.binaire, doc, blob)
    animation_gltf._ecrire(glb_sortie, modele.gltf, modele.binaire)
    injection = animation_gltf.injecter(glb_sortie, pistes, nom="emission", debut_noeuds=debut)
    return {"ok": bool(injection["ok"]), "canaux": injection["canaux"], "absents": injection["absents"]}


def ajouter(glb_entree: str | Path, glb_sortie: str | Path, emissions: list[dict[str, Any]], *,
            reference: str | Path | None = None, resolution: int | None = None,
            dossier_apercus: str | Path | None = None, dossier_verifications: str | Path | None = None) -> dict[str, Any]:
    """Écrit le modèle avec ses émissions animées ; rend le rapport (bouches, échelles, mesures physiques)."""
    glb_entree, glb_sortie = Path(glb_entree), Path(glb_sortie)
    reference = Path(reference) if reference and Path(reference).is_file() else None
    modele = _Modele(glb_entree)
    extensions_avant = glb_lecture.extensions(modele.gltf)
    bornes = modele.bornes
    hauteur = max(1e-6, float(bornes[1][1] - bornes[0][1]))
    volumes, rapport, appuis, liquides = [], [], [], []
    for k, emission in enumerate(emissions):
        type_ = emission["type"]
        point = emission.get("point") or POINT_PAR_DEFAUT.get(type_, "haut")
        origine, direction = _source_par_la_boite(bornes, point)
        reperage, source = None, "boite"
        if reference is not None:
            from monde import reperage_emission
            reperage = reperage_emission.reperer(reference, type_)
            if reperage:
                origine, direction = reperage_emission.vers_modele(reperage, modele.sommets, modele.couleurs())
                source = f"reference ({reperage['source_bouche']})"
        echelle = hauteur / TAILLE_SOURCE[type_]
        entree = {"type": type_, "point": point, "source": source, "origine": [round(float(v), 4) for v in origine],
                  "direction": [round(float(v), 4) for v in direction], "echelle": round(float(echelle), 4)}
        if type_ in gaz.GAZ:
            volume = gaz.simuler(type_, direction=tuple(direction), graine=k + 1, resolution=resolution,
                                 nom=f"emission_{k}_{type_}")
            volumes.append(volume.place(origine, echelle))
            mesures_reelles = {c: x for c, x in volume.mesures.items() if c != "suivi"}
            rapport.append({**entree, "rendu": "volume", "dims": list(volume.dims), "images": len(volume.images),
                            "pas_reel_m": round(volume.pas, 5), "mesures_reelles": mesures_reelles})
            from monde import pulverisation
            if type_ in pulverisation.PULVERISATIONS and reperage:
                appui = _appui_du_poussoir(modele, reference, reperage, origine, echelle,
                                           pulverisation.PULVERISATIONS[type_])
                rapport[-1]["poussoir"] = appui["rapport"] if appui else "non trouvé sur le maillage (aucun appui joué)"
                if appui:
                    appuis.append(appui)
            continue
        liquides.append(emetteurs.Emission(type_, origine=tuple(origine), direction=tuple(direction),
                                           echelle=echelle, nom=f"emission_{k}_{type_}", graine=k + 1))
        rapport.append({**entree, "rendu": "gouttes"})
    glb_sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie: dict[str, Any] = {"ok": True, "glb": str(glb_sortie), "emissions": rapport}
    if liquides:
        sortie.update(_ajouter_gouttes(modele, glb_sortie, liquides))
    else:
        shutil.copyfile(glb_entree, glb_sortie)               # le modèle reste tel quel, extensions comprises
    vues_appuis = []
    for appui in appuis:                                       # le poussoir s'enfonce : piste « pchit »
        piste = len(glb_lecture.lire(glb_sortie)[0].get("animations", []))
        morph = animation_gltf.injecter_morph(glb_sortie, appui["cibles"], appui["temps"], appui["poids"], nom="pchit")
        sortie["appui"] = {c: morph[c] for c in ("ok", "noeuds", "absents", "refuses")}
        if morph["ok"]:
            vues_appuis.append({**appui["vue"], "piste": piste})
    if volumes:
        ecrit = volume_gltf.injecter(glb_sortie, volumes)
        relus = volume_gltf.lire(glb_sortie)                   # la preuve : le fichier contient bien les volumes
        sortie["volumes"] = ecrit["volumes"]
        sortie["ok"] = sortie["ok"] and ecrit["ok"] and len(relus) == len(volumes)
        if dossier_apercus and dossier_verifications:
            vue = vues_appuis[0] if vues_appuis else None
            sortie["verification_f3d"] = [verifier_f3d(v, glb_sortie, Path(dossier_apercus), Path(dossier_verifications), i,
                                                       poussoir=vue if i == 0 else None)
                                          for i, v in enumerate(volumes)]
    if liquides and dossier_apercus and sortie.get("canaux"):
        import milieu_scene
        animations = glb_lecture.lire(glb_sortie)[0]["animations"]
        piste = max(i for i, clip in enumerate(animations) if clip.get("name") == "emission")
        verification = milieu_scene.planche_f3d(glb_sortie, Path(dossier_apercus), (0.0, 0.25, 0.5),
                                                 prefixe="emission_gouttes", logiciel=True,
                                                 options=("-a", "-t", f"--animation-index={piste}"))
        sortie.setdefault("verification_f3d", []).append(verification)
    extensions_apres = glb_lecture.extensions(glb_lecture.lire(glb_sortie)[0])
    perdues = sorted(set(extensions_avant) - set(extensions_apres))
    sortie["extensions"] = {"avant": extensions_avant, "apres": extensions_apres, "perdues": perdues}
    if perdues:                                                # jamais en silence
        sortie["ok"] = False
    return sortie


def main(argv: list[str] | None = None) -> int:
    """Rejoue l'étape des émissions sur un run livré (le module natif, sans relancer la reconstruction)."""
    import argparse
    import json
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True, help="dossier du run livré (modele/, reference/, apercus/, journal/)")
    ap.add_argument("--type", required=True, choices=sorted(emetteurs.LOIS))
    ap.add_argument("--point", choices=sorted(DIRECTIONS))
    ap.add_argument("--resolution", type=int)
    ap.add_argument("--modele", help="GLB de départ (défaut : modele/modele_couleurs.glb)")
    a = ap.parse_args(argv)
    run = Path(a.run)
    reference = run / "reference" / "face.png"
    rapport = ajouter(Path(a.modele) if a.modele else run / "modele" / "modele_couleurs.glb",
                      run / "modele" / "emission_couleurs.glb",
                      [{"type": a.type, "point": a.point}], reference=reference if reference.is_file() else None,
                      resolution=a.resolution, dossier_apercus=run / "apercus",
                      dossier_verifications=run / "journal" / "verifications")
    print(json.dumps(rapport, ensure_ascii=False, indent=1, default=str))
    return 0 if rapport.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
