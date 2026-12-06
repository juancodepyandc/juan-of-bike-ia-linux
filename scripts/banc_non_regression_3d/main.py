"""Banc de non-régression 3D sur la tête de main, exécuté sur une machine distante (job de scripts/kaggle_lourd.py,
construit et déposé par scripts/banc_non_regression_3d.py quand origin/main change).

Une génération TRELLIS.2 fixe (référence du banc, graine 1, 1024_cascade) avec le code de la tête de main, son empreinte
(GLB et géométrie), puis le juge 3D (exigences sans Blender) ; tout est écrit dans `resultat_banc.json`. L'environnement
reproduit celui du poste : torch 2.11.0+cu128, xformers 0.0.35, mêmes versions de paquets, CUDA 12.8, poids aux révisions
du poste et son pipeline.json corrigé (DINOv3 lu sur camenduru/…)."""
import json, os, re, shutil, subprocess, sys, time
from pathlib import Path

E = Path(os.environ["AURORA_ENTREES"]); S = Path(os.environ["AURORA_SORTIES"]); TMP = Path(os.environ["AURORA_TEMP"])
# Entrées envoyées en une archive xz (27 Mo au lieu de 67 Mo de tar brut : deux téléversements vers l'A100 ont expiré)
_paquet = TMP / "paquet"
if not _paquet.exists():
    _paquet.mkdir(parents=True)
    subprocess.run(["tar", "-C", str(_paquet), "-xJf", str(E / "paquet.tar.xz")], check=True)
E = _paquet
JOURNAL = S / "environnement.log"


def sh(cmd, **kw):
    t = time.time()
    with open(JOURNAL, "a") as j:
        j.write(f"\n$ {cmd}\n"); j.flush()
        r = subprocess.run(cmd, shell=True, stdout=j, stderr=subprocess.STDOUT, **kw)
    print(f"[{time.time() - t:6.0f} s] code={r.returncode} {cmd[:140]}", flush=True)
    return r.returncode


def must(cmd, **kw):
    if sh(cmd, **kw):
        print(open(JOURNAL).read()[-4000:], flush=True)
        raise SystemExit(f"échec : {cmd}")


gpu = subprocess.run("nvidia-smi --query-gpu=name,compute_cap,memory.total --format=csv,noheader", shell=True,
                     capture_output=True, text=True).stdout.strip()
cap = gpu.split(",")[1].strip()
print("carte :", gpu, flush=True)
os.environ["TORCH_CUDA_ARCH_LIST"] = cap
PIP = f"{sys.executable} -m pip install --quiet"
must(f"{PIP} torch==2.11.0 torchvision==0.26.0 torchaudio==2.11.0 xformers==0.0.35 "
     "--index-url https://download.pytorch.org/whl/cu128")
must(f"{PIP} numpy==2.4.4 pillow==12.2.0 scipy==1.18.0 trimesh==4.12.2 opencv-python==5.0.0.93 "
     "opencv-contrib-python==5.0.0.93 pygltflib==1.16.5 xatlas==0.0.11 pymeshlab==2025.7.post1 scikit-image==0.26.0 "
     "scikit-learn==1.9.0 imageio==2.37.3 easydict==1.13 transformers==4.57.6 huggingface_hub==0.36.2 safetensors==0.8.0 "
     "tokenizers==0.22.2 accelerate==1.14.0 einops==0.8.2 kornia==0.8.3 timm==1.0.27 plyfile==1.1.4 lpips==0.1.4 "
     "zstandard==0.25.0 ninja==1.13.0 pybind11==3.0.4 manifold3d==3.5.4 networkx==3.6.1 rtree==1.4.1 shapely==2.1.2 "
     "numba==0.66.0 fast_simplification==0.1.13 rembg==2.0.76 onnxruntime==1.27.0 pymatting==1.1.15 psutil==7.2.2 "
     "tqdm==4.68.3 PyYAML==6.0.3 sentencepiece==0.2.1 matplotlib==3.11.0 lxml==5.4.0 sympy==1.14.0")
# nvcc : la carte G4 (sm_120) exige CUDA ≥ 12.8 ; on installe le même 12.8 que le poste si l'image Colab est plus ancienne
nv = subprocess.run("nvcc --version", shell=True, capture_output=True, text=True).stdout
if "release 12.8" not in nv:
    must("wget -q https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2204/x86_64/cuda-keyring_1.1-1_all.deb "
         "-O /tmp/k.deb && dpkg -i /tmp/k.deb && apt-get update -qq && "
         "DEBIAN_FRONTEND=noninteractive apt-get install -y -qq cuda-toolkit-12-8")
sh("DEBIAN_FRONTEND=noninteractive apt-get install -y -qq time")  # /usr/bin/time absent de l'image Colab (06/12)
os.environ["CUDA_HOME"] = "/usr/local/cuda-12.8"
os.environ["PATH"] = "/usr/local/cuda-12.8/bin:" + os.environ["PATH"]
ext = TMP / "ext"; ext.mkdir(exist_ok=True)
must(f"{PIP} git+https://github.com/EasternJournalist/utils3d.git@9a4eb15e4021b67b12c460c7057d642626897ec8")
for depot, branche in (("NVlabs/nvdiffrast", "v0.4.0"), ("JeffreyXiang/CuMesh", None), ("JeffreyXiang/FlexGEMM", None)):
    d = ext / depot.split("/")[1]
    if not d.exists():
        must(f"git clone --recursive {'-b ' + branche if branche else ''} https://github.com/{depot}.git {d}")
    sh(f"git -C {d} rev-parse HEAD >> {S}/commits_extensions.txt")
    must(f"{PIP} {d} --no-build-isolation")
ov = ext / "o-voxel"
shutil.copytree(E / "trellis2_root" / "o-voxel", ov, dirs_exist_ok=True)
must(f"{PIP} {ov} --no-build-isolation")
sh(f"{sys.executable} -m pip freeze > {S}/pip_freeze.txt")

# Code figé et chemins
A = TMP / "aurora"; shutil.copytree(E / "aurora", A, dirs_exist_ok=True)
TR = TMP / "trellis2_root"; shutil.copytree(E / "trellis2_root", TR, dirs_exist_ok=True)
PS = A / "application" / "python-services"
REF = E / "ref" / "face_detouree.png"
env0 = dict(os.environ, AURORA_TRELLIS_ROOT=str(TR), PYTHONPATH=f".:{A}:{A / 'application'}", PYTHONUNBUFFERED="1")
# Poids aux révisions EXACTES du poste (06/12/2026), téléchargées dans le cache avec refs/main pointé dessus.
from huggingface_hub import snapshot_download
REVISIONS = {"microsoft/TRELLIS.2-4B": "af44b45f2e35a493886929c6d786e563ec68364d",
             "microsoft/TRELLIS-image-large": "25e0d31ffbebe4b5a97464dd851910efc3002d96",
             "camenduru/dinov3-vitl16-pretrain-lvd1689m": "3c276edd87d6f6e569ff0c4400e086807d0f3881"}
MOTIFS = {"microsoft/TRELLIS-image-large": ["ckpts/ss_dec_conv3d_16l8_fp16.*"]}
hub = Path(os.environ["HF_HOME"]) / "hub"
for depot, rev in REVISIONS.items():
    t = time.time()
    snapshot_download(repo_id=depot, revision=rev, allow_patterns=MOTIFS.get(depot), token=False)
    ref = hub / ("models--" + depot.replace("/", "--")) / "refs" / "main"
    ref.parent.mkdir(parents=True, exist_ok=True); ref.write_text(rev)
    print(f"poids {depot}@{rev[:7]} en {time.time() - t:.0f} s", flush=True)
# TRELLIS.2 se charge depuis le DOSSIER de sa révision du poste (aucun pipeline.json plus récent ne peut entrer) ; la liste
# des révisions réellement téléchargées est écrite à la fin.
from huggingface_hub import snapshot_download as _snap
env0["AURORA_TRELLIS2_MODEL"] = _snap(repo_id="microsoft/TRELLIS.2-4B", revision=REVISIONS["microsoft/TRELLIS.2-4B"],
                                      token=False)
# Le pipeline.json du poste est un correctif LOCAL de la révision af44b45 (blob modifié le 06/07/2026 : DINOv3 lu sur le
# miroir ouvert camenduru/… au lieu de facebook/…, à accès restreint) ; on l'applique ici pour des paramètres identiques.
_pj = Path(env0["AURORA_TRELLIS2_MODEL"]) / "pipeline.json"
_pj.unlink()
shutil.copyfile(E / "hf_correctifs" / "TRELLIS.2-4B_pipeline.json", _pj)
env0.pop("HF_HUB_OFFLINE", None)


def revisions_du_cache():
    lignes = []
    for d in sorted(hub.glob("models--*")):
        for snap in sorted((d / "snapshots").glob("*")):
            lignes.append(f"{d.name[8:].replace('--', '/')} {snap.name}")
    (S / "revisions_cache_hf.txt").write_text("\n".join(lignes) + "\n")


import atexit
atexit.register(revisions_du_cache)
mesures = []


def generer(nom, **variables):
    sortie = S / nom; sortie.mkdir(exist_ok=True)
    env = dict(env0, **variables)
    t = time.time()
    with open(sortie / "journal.log", "w") as j:
        r = subprocess.run(["/usr/bin/time", "-v", "timeout", "5400", sys.executable, "aurora_hunyuan/aurora_trellis_wrapper.py",
                            str(REF), str(sortie / f"{nom}.glb"), "--seed", "1"], cwd=PS, env=env, stdout=j,
                           stderr=subprocess.STDOUT)
    texte = (sortie / "journal.log").read_text(errors="replace")
    pic = re.search(r"Maximum resident set size \(kbytes\): (\d+)", texte)
    m = {"nom": nom, "variables": variables, "code": r.returncode, "duree_s": round(time.time() - t, 1),
         "pic_rss_mo": int(pic.group(1)) // 1024 if pic else None, "carte": gpu}
    mesures.append(m)
    print("GENERATION", json.dumps(m, ensure_ascii=False), flush=True)
    if r.returncode:
        print(texte[-3000:], flush=True)
    return m


def empreinte(glb):
    import hashlib
    import numpy as np
    import trimesh
    brut = hashlib.sha256(glb.read_bytes()).hexdigest()
    scene = trimesh.load(str(glb), force="scene")
    m = trimesh.util.concatenate([g for g in scene.dump() if isinstance(g, trimesh.Trimesh)])
    v = np.round(np.asarray(m.vertices, np.float64), 6)
    geo = hashlib.sha256(v.tobytes() + np.asarray(m.faces, np.int64).tobytes()).hexdigest()
    return {"glb_sha256": brut, "geometrie_sha256": geo, "sommets": int(len(m.vertices)), "faces": int(len(m.faces)),
            "boite": [[round(float(x), 6) for x in c] for c in m.bounds], "aire": round(float(m.area), 6)}


EXIGENCES = ["fichier_valide", "sans_fragment", "fidelite_reference"]
resultat = {"schema": "aurora.banc-non-regression-3d.v1", "tete": (E / "commit.txt").read_text().strip(),
            "carte": gpu, "exigences": EXIGENCES}
g = generer("banc", AURORA_TRELLIS2_QUALITY="1024_cascade")
resultat["generation"] = g
glb = S / "banc" / "banc.glb"
if g["code"] == 0 and glb.is_file():
    resultat["empreinte"] = empreinte(glb)
    sys.path.insert(0, str(PS))
    from juge_3d import verdict
    t = time.time()
    v = verdict.juger(str(glb), EXIGENCES, contexte={"reference": str(REF)})
    resultat["verdict"] = v.get("verdict")
    resultat["controles"] = {c["cle"]: {k: c.get(k) for k in ("mesure", "sens", "statut", "instrument")}
                             for bloc in v.get("exigences", {}).values() for c in bloc.get("controles", [])}
    resultat["duree_juge_s"] = round(time.time() - t, 1)
(S / "resultat_banc.json").write_text(json.dumps(resultat, indent=1, ensure_ascii=False, default=str))
print("BANC", json.dumps({k: resultat.get(k) for k in ("tete", "verdict")}, ensure_ascii=False), flush=True)
raise SystemExit(0 if resultat.get("controles") else 1)
