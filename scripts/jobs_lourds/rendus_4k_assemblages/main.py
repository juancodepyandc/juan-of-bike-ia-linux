"""Banc répétable : rendus studio 4K (Blender Cycles sur la carte) du catalogue d'assemblages de référence.

Autonome : clone le dépôt public à la référence demandée, conçoit chaque assemblage depuis sa lecture de test
(tests_agi/fixtures, même pipeline que le produit, sans aperçus f3d), télécharge Blender (dernière 5.0 officielle) et
une carte HDR de studio CC0 (Poly Haven), puis rend quatre vues par objet avec rendu_studio_blender.py, cartes
activées (OptiX, sinon CUDA). Sorties : <objet>/studio_*.png, assemblage.glb, eclate.glb, rapport.json, et
banc.json (verdict, durées de conception et de rendu, carte utilisée).

Lancement : python3 scripts/repartiteur.py reserve scripts/jobs_lourds/rendus_4k_assemblages --fil "objets réalistes"
            ou python3 scripts/kaggle_lourd.py lancer scripts/jobs_lourds/rendus_4k_assemblages --ou colab-g4
"""
from __future__ import annotations

import argparse, copy, json, os, re, subprocess, sys, tarfile, time, urllib.request
from pathlib import Path

DEPOT = "https://github.com/juancodepyandc/juan-of-bike-ia-linux.git"
CATALOGUE = [  # (nom, fixture, clé « tours » éventuelle, demande)
    ("radiocommande", "lecture_telecommande_rc.json", None,
     "une radiocommande à deux manches avec écran de télémétrie, deux interrupteurs et batterie LiPo"),
    ("robot-roues", "lecture_robot_roues.json", None,
     "un robot mobile à quatre roues avec capteur à ultrasons, carte microcontrôleur, motoréducteur et batterie"),
    ("voiture-rc", "lecture_voiture_rc.json", None,
     "une voiture radiocommandée au 1/10 avec roues, moteur brushless, batterie LiPo et variateur"),
    ("drone-photo", "lecture_libre_drone_qwen27b.json", 0,
     "un drone quadrirotor photo avec quatre moteurs brushless, hélices et batterie LiPo"),
    ("drone-course", "lecture_libre_drone_qwen27b.json", 0,
     "un drone de course FPV avec quatre moteurs brushless, hélices et batterie LiPo"),
    ("bateau-rc", "lecture_bateau_rc.json", None, "une vedette radiocommandée de 40 cm avec moteur et batterie"),
]
HDRI = "https://dl.polyhaven.org/file/ph-assets/HDRIs/hdr/4k/studio_small_09_4k.hdr"


def telecharger(url: str, dest: Path) -> Path:
    if not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "aurora-banc/1.0"})
        with urllib.request.urlopen(req, timeout=600) as r, open(dest, "wb") as f:
            while bloc := r.read(1 << 20):
                f.write(bloc)
    return dest


def blender(temp: Path) -> Path:
    base = "https://download.blender.org/release/Blender5.0/"
    page = urllib.request.urlopen(base, timeout=60).read().decode()
    noms = sorted(set(re.findall(r"blender-5\.0\.(\d+)-linux-x64\.tar\.xz", page)), key=int)
    nom = f"blender-5.0.{noms[-1]}-linux-x64"
    archive = telecharger(base + nom + ".tar.xz", temp / (nom + ".tar.xz"))
    if not (temp / nom / "blender").is_file():
        with tarfile.open(archive) as t:
            t.extractall(temp)
    return temp / nom / "blender"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", default="main")
    ap.add_argument("--resolution", type=int, nargs=2, default=[3840, 2880])
    ap.add_argument("--echantillons", type=int, default=512)
    ap.add_argument("--objets", nargs="*", default=None)
    a = ap.parse_args()
    sorties = Path(os.environ.get("AURORA_SORTIES", "sorties"))
    temp = Path(os.environ.get("AURORA_TEMP", "/tmp/aurora_banc"))
    sorties.mkdir(parents=True, exist_ok=True)
    temp.mkdir(parents=True, exist_ok=True)
    depot = temp / "depot"
    if not depot.is_dir():
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", a.ref, DEPOT, str(depot)], check=True)
    sys.path.insert(0, str(depot))
    from application.engineering_assembly_pipeline import concevoir  # noqa: E402
    bpy_py = os.environ.get("AURORA_BPY_PYTHON")          # essai local : Python avec le module bpy
    exe = None if bpy_py else blender(temp)
    try:
        hdri = str(telecharger(HDRI, temp / "studio_small_09_4k.hdr"))
    except OSError as e:                                   # sans carte HDR : éclairage par les seules sources
        print("carte HDR indisponible :", e, flush=True)
        hdri = None
    script = depot / "application" / "python-services" / "rendu_studio_blender.py"
    banc = {"ref": a.ref, "resolution": a.resolution, "echantillons": a.echantillons, "blender": exe.parent.name if exe else "bpy",
            "ou": os.environ.get("AURORA_DISTANT"), "objets": []}
    for nom, fixture, tour, demande in CATALOGUE:
        if a.objets and nom not in a.objets:
            continue
        lecture = json.loads((depot / "tests_agi" / "fixtures" / fixture).read_text())
        if tour is not None:
            lecture = lecture["tours"][tour]
        dossier = temp / "conceptions" / nom
        t0 = time.time()
        r = concevoir(copy.deepcopy(lecture), dossier, demande=demande, rendre_f3d=False)
        t_conc = time.time() - t0
        sortie = sorties / nom
        sortie.mkdir(parents=True, exist_ok=True)
        ass, ecl = dossier / "modele" / "assemblage.glb", dossier / "modele" / "eclate.glb"
        vues = [("studio_01_trois_quarts.png", ass, [-1.0, 0.62, 1.25]),
                ("studio_02_arriere.png", ass, [1.0, 0.55, -1.1]),
                ("studio_03_profil.png", ass, [-1.0, 0.18, 0.0]),
                ("studio_04_eclate.png", ecl, [-1.0, 0.75, 1.2])]
        requete = {"glb": str(ass), "resolution": a.resolution, "echantillons": a.echantillons, "hdri": hdri,
                   "gpu": True, "vues": [{"sortie": str(sortie / n), "glb": str(f), "direction": d, "temps_s": None}
                                         for n, f, d in vues]}
        (dossier / "rendu.json").write_text(json.dumps(requete))
        t0 = time.time()
        cmd = ([bpy_py, str(script)] if bpy_py else [str(exe), "-b", "--factory-startup", "-P", str(script), "--"])
        p = subprocess.run(cmd + [str(dossier / "rendu.json")], capture_output=True, text=True)
        t_rendu = time.time() - t0
        carte = re.findall(r'\{"cycles_cartes".*\}', p.stdout)
        for f in (ass, ecl, dossier / "rapport.json"):
            if f.is_file():
                (sortie / f.name).write_bytes(f.read_bytes())
        ligne = {"objet": nom, "verdict": r["verdict"], "conception_s": round(t_conc, 1),
                 "rendu_s": round(t_rendu, 1), "code_blender": p.returncode,
                 "carte": json.loads(carte[0]) if carte else None,
                 "vues": [n for n, *_ in vues if (sortie / n).is_file()]}
        if p.returncode:
            ligne["journal"] = (p.stdout + p.stderr)[-3000:]
        banc["objets"].append(ligne)
        print(json.dumps(ligne, ensure_ascii=False), flush=True)
        (sorties / "banc.json").write_text(json.dumps(banc, ensure_ascii=False, indent=1))
    manquants = [o["objet"] for o in banc["objets"] if len(o["vues"]) < 4 or o["verdict"] != "conforme"]
    if manquants:
        sys.exit(f"incomplet : {manquants}")


if __name__ == "__main__":
    main()
