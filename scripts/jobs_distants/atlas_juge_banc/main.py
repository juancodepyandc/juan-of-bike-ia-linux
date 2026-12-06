"""Banc répétable : atlas refait à 8192 (`atlas_8k.refaire`) puis juge avant/après (texture, envers, fidélité).

Code : instantané de main (code/COMMIT_MAIN). Entrées : entrees/<banc>__<sujet>/modele.glb (+ face.png, référence
détourée, pour la fidélité). Sorties : <sujet>/modele_8k.glb, <sujet>/juge.json, rapport.json.
"""
import json, os, subprocess, sys, time, traceback
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI / "code"))
PAQUETS = ["trimesh==4.12.2", "xatlas==0.0.11", "scikit-image==0.26.0", "shapely==2.1.2", "opencv-python-headless"]


def juger(glb, face):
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
    return r


def main():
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
        face = d / "face.png" if (d / "face.png").exists() else None
        r = {"avant": juger(d / "modele.glb", face)}
        t = time.time()
        try:
            r["atlas"] = atlas_8k.refaire(d / "modele.glb", sortie / "modele_8k.glb", resolution)
        except Exception:  # noqa: BLE001
            r["atlas"] = {"panne": traceback.format_exc()[-1500:]}
        r["atlas_s"] = round(time.time() - t, 1)
        if (sortie / "modele_8k.glb").exists():
            r["apres"] = juger(sortie / "modele_8k.glb", face)
        (sortie / "juge.json").write_text(json.dumps(r, indent=1, ensure_ascii=False, default=float))
        rapport["sujets"][d.name] = {"atlas_s": r["atlas_s"], "ecrit": (sortie / "modele_8k.glb").exists()}
        (sorties / "rapport.json").write_text(json.dumps(rapport, indent=1, ensure_ascii=False))
        print(d.name, rapport["sujets"][d.name], flush=True)
    rapport["duree_s"] = round(time.time() - t0, 1)
    (sorties / "rapport.json").write_text(json.dumps(rapport, indent=1, ensure_ascii=False))
    return 0 if all(v["ecrit"] for v in rapport["sujets"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
