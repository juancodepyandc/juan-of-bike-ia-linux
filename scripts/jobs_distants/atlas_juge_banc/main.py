"""Banc répétable : atlas refait à 8192 (`atlas_8k.refaire`) puis juge avant/après (texture, envers, fidélité).

Code : instantané de main (code/COMMIT_MAIN). Entrées : entrees/<banc>__<sujet>/modele.glb (+ face.png, référence
détourée, pour la fidélité ; + juge.json d'un passage précédent, alors le cas est repris tel quel).
Sorties : <sujet>/modele_8k.glb, <sujet>/juge.json, rapport.json.

Chaque cas tourne dans son propre sous-processus (06/12/2026 : le juge de texture d'un intérieur à 32 atlas 8192² a
fait tuer tout le banc à 30 Go après 2 h 45, et les cas suivants n'ont jamais été mesurés). Un cas tué est rapporté
avec son signal et le banc continue. Le pic de mémoire vive du cas est relevé après chaque étape.
"""
import json, os, resource, shutil, subprocess, sys, time, traceback
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI / "code"))
PAQUETS = ["trimesh==4.12.2", "xatlas==0.0.11", "scikit-image==0.26.0", "shapely==2.1.2", "opencv-python-headless"]


def pic_mo():
    """Pic de mémoire vive du processus, en Mo (ru_maxrss est en Kio sous Linux)."""
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)


def juger(glb, face, pics, etiquette):
    from juge_3d import envers, fidelite, texture
    r = {}
    for nom, f in (("texture", lambda: texture.mesurer(glb)), ("envers", lambda: envers.mesurer(glb)),
                   ("fidelite", (lambda: fidelite.mesurer(glb, face)) if face else None)):
        if f is None:
            continue
        t = time.time()
        try:
            r[nom] = f()
        except Exception:  # noqa: BLE001 - une mesure en panne est rapportée, pas avalée
            r[nom] = {"panne": traceback.format_exc()[-1500:]}
        r[nom + "_s"] = round(time.time() - t, 1)
        pics["%s_%s" % (etiquette, nom)] = pic_mo()
    return r


def un_cas(d, sortie, resolution):
    """Un cas, dans le processus courant : écrit <sortie>/juge.json, pics de mémoire compris."""
    import atlas_8k
    face = d / "face.png" if (d / "face.png").exists() else None
    pics = {}
    r = {"avant": juger(d / "modele.glb", face, pics, "avant")}
    t = time.time()
    try:
        r["atlas"] = atlas_8k.refaire(d / "modele.glb", sortie / "modele_8k.glb", resolution)
    except Exception:  # noqa: BLE001
        r["atlas"] = {"panne": traceback.format_exc()[-1500:]}
    r["atlas_s"] = round(time.time() - t, 1)
    pics["atlas"] = pic_mo()
    if (sortie / "modele_8k.glb").exists():
        r["apres"] = juger(sortie / "modele_8k.glb", face, pics, "apres")
    r["pics_memoire_mo"] = pics
    (sortie / "juge.json").write_text(json.dumps(r, indent=1, ensure_ascii=False, default=float))


def resume(sortie):
    """Résumé d'un cas pour le rapport, depuis son juge.json."""
    r = json.loads((sortie / "juge.json").read_text())
    atlas = r.get("atlas") or {}
    if "panne" in atlas:
        etat = "panne de l'atlas"
    elif (sortie / "modele_8k.glb").exists() or atlas.get("ecrit"):
        etat = "refait"
    elif atlas.get("motif"):
        etat = "rien à refaire : " + atlas["motif"]
    else:
        etat = "non écrit"
    pics = r.get("pics_memoire_mo") or {}
    return {"etat": etat, "atlas_s": r.get("atlas_s"), "pics_memoire_mo": pics,
            "pic_mo": max(pics.values(), default=None)}


def main():
    if len(sys.argv) > 4 and sys.argv[1] == "--cas":
        un_cas(Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]))
        return 0
    t0 = time.time()
    entrees, sorties = Path(os.environ["AURORA_ENTREES"]), Path(os.environ["AURORA_SORTIES"])
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *PAQUETS], check=True)
    import atlas_8k
    resolution = int(sys.argv[1]) if len(sys.argv) > 1 else atlas_8k.RESOLUTION
    rapport = {"commit_main": (ICI / "code" / "COMMIT_MAIN").read_text().strip(), "resolution": resolution,
               "sujets": {}}
    for d in sorted(p for p in entrees.iterdir() if (p / "modele.glb").exists()):
        sortie = sorties / d.name
        sortie.mkdir(parents=True, exist_ok=True)
        if (d / "juge.json").exists():  # cas fait lors d'un passage précédent : repris tel quel
            shutil.copy2(d / "juge.json", sortie / "juge.json")
            rapport["sujets"][d.name] = resume(sortie) | {"repris": True}
        else:
            t = time.time()
            p = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--cas", str(d), str(sortie),
                                str(resolution)])
            if p.returncode == 0 and (sortie / "juge.json").exists():
                rapport["sujets"][d.name] = resume(sortie)
            else:
                motif = ("tué par le signal %d (9 : mémoire vive épuisée)" % -p.returncode if p.returncode < 0
                         else "code de sortie %d" % p.returncode)
                rapport["sujets"][d.name] = {"etat": "panne du cas : " + motif, "duree_s": round(time.time() - t, 1)}
        (sorties / "rapport.json").write_text(json.dumps(rapport, indent=1, ensure_ascii=False))
        print(d.name, rapport["sujets"][d.name], flush=True)
    rapport["duree_s"] = round(time.time() - t0, 1)
    (sorties / "rapport.json").write_text(json.dumps(rapport, indent=1, ensure_ascii=False))
    pannes = [n for n, v in rapport["sujets"].items() if v["etat"].startswith("panne")]
    return 1 if pannes else 0


if __name__ == "__main__":
    sys.exit(main())
