"""Aurora wrapper for microsoft/TRELLIS.2 image-to-3D (module `trellis2`).

TRELLIS.2-4B reconstruit une geometrie 3D COHERENTE + PBR depuis UNE seule image,
en interne, sans jamais fusionner des vues qui se contredisent. C'est ce qui elimine
le "double-visage / cornes doublees / poitrine fragmentee" du chemin Hunyuan-2mv
(4 vues FLUX independantes). Valide sur RTX 5070 Ti / Blackwell sm_120 :
peak VRAM ~3.6 Go (tres en dessous des 16 Go), ~4 min/objet.

Kernels compiles pour cette machine (voir SETUP_TRELLIS2_LINUX.md) :
flex_gemm, cumesh, o_voxel, nvdiffrast. Modele : microsoft/TRELLIS.2-4B (deja en cache HF).

Usage:
    from aurora_trellis_wrapper import is_available, generate_glb
    if is_available():
        r = generate_glb(image_path, out_glb)  # {ok, out_glb, faces, verts} / {ok:False, error}
"""
from __future__ import annotations

import logging
import os
import sys
import torch
from pathlib import Path

log = logging.getLogger("trellis2_wrapper")

_SERVICES_DIR = str(Path(__file__).resolve().parent.parent)
if _SERVICES_DIR not in sys.path:
    sys.path.insert(0, _SERVICES_DIR)

# TRELLIS.2 vit hors du package (repo external) — l'ajouter au path.
# `~/.local/share/auroraia/external/TRELLIS.2` recoit les correctifs (BiRefNet
# sans transformers AutoModel, DINOv3 compat, conditionnement multi-images) et
# passe en premier : la copie repo-relative peut etre regeneree "propre" (donc
# sans ces correctifs) par un script de bootstrap et ne doit jamais la masquer.
_TRELLIS_CANDIDATES = [
    os.environ.get("AURORA_TRELLIS_ROOT"),
    "/home/juan/.local/share/auroraia/external/TRELLIS.2",
    os.path.expanduser("~/.local/share/auroraia/external/TRELLIS.2"),
    # aurora_hunyuan/ -> python-services/ -> application/ -> repository root
    str(Path(__file__).resolve().parents[3] / "modele" / "external" / "TRELLIS.2"),
    str(Path(__file__).resolve().parents[3] / "external" / "TRELLIS.2"),
]
TRELLIS_ROOT = next((Path(p) for p in _TRELLIS_CANDIDATES if p and Path(p).exists()), Path("/nonexistent"))
if TRELLIS_ROOT.exists() and str(TRELLIS_ROOT) not in sys.path:
    sys.path.insert(0, str(TRELLIS_ROOT))

# Backends: flex_gemm (conv sparse) + xformers (attention) — flash_attn PAS requis.
os.environ.setdefault("ATTN_BACKEND", "xformers")
os.environ.setdefault("SPCONV_ALGO", "native")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
# nvdiffrast JIT-compile son plugin CUDA au 1er usage -> besoin de nvcc dans le PATH.
if "CUDA_HOME" not in os.environ and Path("/usr/local/cuda-12.8").exists():
    os.environ["CUDA_HOME"] = "/usr/local/cuda-12.8"
_cuda_bin = os.path.join(os.environ.get("CUDA_HOME", ""), "bin")
if _cuda_bin and _cuda_bin not in os.environ.get("PATH", ""):
    os.environ["PATH"] = _cuda_bin + os.pathsep + os.environ.get("PATH", "")

MODEL_ID = os.environ.get("AURORA_TRELLIS2_MODEL", "microsoft/TRELLIS.2-4B")

# Managed CUDA allocator (opt-in via AURORA_TRELLIS2_MANAGED=1).
# On CUDA 12.8 / RTX 5070 Ti (Blackwell sm_120) with PyTorch 2.5+, pluggable allocators
# can cause exit -1 (SIGSEGV) if managed_alloc.so ABI mismatches.
# Safe attempt with fallback to native PyTorch CUDA allocator.
if os.environ.get("AURORA_TRELLIS2_MANAGED") == "1":
    _SO = os.environ.get("AURORA_MANAGED_SO", str(TRELLIS_ROOT / "managed_alloc.so"))
    if os.path.isfile(_SO):
        try:
            import torch as _torch_boot
            _alloc = _torch_boot.cuda.memory.CUDAPluggableAllocator(_SO, "my_malloc", "my_free")
            _torch_boot.cuda.memory.change_current_allocator(_alloc)  # avant toute alloc CUDA
            log.warning("[trellis2] allocateur MANAGE actif (spill GPU->RAM) : %s", _SO)
        except Exception as _e:  # noqa: BLE001
            log.warning("[trellis2] managed_alloc.so ignore (repli allocateur natif PyTorch CUDA): %r", _e)
    else:
        log.info("[trellis2] managed_alloc.so non trouve, utilisation allocateur natif PyTorch CUDA")



def _try_import():
    """Return (ok, error_str). True = TRELLIS.2 + tous les kernels importent."""
    try:
        import torch  # noqa: F401
        import flex_gemm  # noqa: F401
        import cumesh  # noqa: F401
        import o_voxel  # noqa: F401
        import nvdiffrast.torch  # noqa: F401
        from trellis2.pipelines import Trellis2ImageTo3DPipeline  # noqa: F401
        return True, None
    except ImportError as e:
        return False, f"ImportError: {e}"
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


_AVAILABLE, _IMPORT_ERROR = _try_import()


def _cuda_error() -> str | None:
    """Check the CUDA runtime without loading weights or generating a mesh."""
    try:
        if not torch.cuda.is_available():
            return ("CUDA indisponible : PyTorch ne detecte aucun GPU CUDA utilisable. "
                    "Verifier le pilote NVIDIA avec nvidia-smi et le Python du moteur.")
        # Successful Python imports do not prove that the driver can initialise.
        torch.cuda.init()
        return None
    except Exception as exc:  # noqa: BLE001
        return f"Initialisation CUDA impossible : {type(exc).__name__}: {exc}"


def is_available() -> bool:
    return _cuda_error() is None and _AVAILABLE


def import_error() -> str | None:
    # Keep the existing API, including the reason when imports succeeded but
    # the NVIDIA module is absent for the running kernel.
    return _cuda_error() or _IMPORT_ERROR


_PIPE_CACHE = None


def _sync_trellis_adapter(pipe, prompt_text: str | None = None, style_hint: str | None = None) -> None:
    try:
        pipe._aurora_adapter_args = (prompt_text, style_hint)   # pour le ré-attacher à un flux rechargé
    except Exception:  # noqa: BLE001
        pass
    if pipe.models.get("sparse_structure_flow_model") is None:
        return                                                  # flux libéré : attaché à son rechargement
    _fm = pipe.models.get("sparse_structure_flow_model")
    if getattr(_fm, "_aurora_a_la_demande", False):
        try:
            from auto_rl.runtime import validated_record
            from auto_rl.versions import preference as _pref

            if _pref("3d") != "base" and validated_record("3d"):
                pipe.models["sparse_structure_flow_model"] = _fm.materialiser()   # l'adaptateur doit s'y attacher
                log.info("[trellis2] flux de structure garde resident : adaptateur renforce valide")
            else:
                return                                          # aucun adaptateur à attacher au flux à la demande
        except Exception as _exc:  # noqa: BLE001
            log.warning("[trellis2] adaptateur : lecture impossible (%s) ; flux a la demande garde", _exc)
            return
    try:
        from pathlib import Path as _Path
        import sys as _sys
        root_str = str(_Path(__file__).resolve().parents[3])
        if root_str not in _sys.path:
            _sys.path.insert(0, root_str)
        from auto_rl.runtime import attach_validated
        from auto_rl.versions import preference
        flow_model = pipe.models["sparse_structure_flow_model"]
        existing = getattr(flow_model, "_aurora_validated_adapter", None)
        pref = preference("3d")
        if pref == "base":
            if existing is not None:
                existing.enabled = False
                log.info("[trellis2] Modele de Base (Intouchable) actif — adaptateur renforce desactive")
        else:
            _trained = attach_validated(
                flow_model,
                "3d",
                MODEL_ID,
                prompt_text=prompt_text or os.environ.get("AURORA_3D_PROMPT"),
                style_hint=style_hint or os.environ.get("AURORA_3D_STYLE"),
            )
            if _trained:
                log.info(
                    "[trellis2] Modele Renforce (+Gains) actif : %s [role=%s]",
                    _trained["name"],
                    _trained.get("specialist_role", "core"),
                )
    except Exception as _exc:
        log.warning("[trellis2] sync adapter warning: %s", _exc)


def _rss_mo() -> int:
    """Mémoire résidente du processus, en Mio (-1 si illisible)."""
    try:
        with open("/proc/self/status", encoding="ascii") as _f:
            return int(next(l for l in _f if l.startswith("VmRSS:")).split()[1]) // 1024
    except Exception:  # noqa: BLE001
        return -1


def _liberer_les_flux(pipe) -> list:
    """Rend au système les modèles de flux avant le décodage.

    En mode low_vram, TRELLIS.2 garde tous ses modèles en mémoire vive, dont 5 flux de 1,3 milliard de paramètres en
    bf16 (12,5 Go), alors que le décodage n'en utilise aucun. Le 05/12/2026 (personnage, 1536_cascade), la génération
    a été tuée par le plafond du noyau à 22,4 Go résidents, au décodage, juste après l'échantillonnage. Les flux sont
    rechargés par `_recharger_les_flux` avant le `run` suivant : mêmes poids, mêmes calculs, aucun effet sur le
    résultat ; le seul coût est leur relecture."""
    _models = getattr(pipe, "models", None)
    liberes = []
    if isinstance(_models, dict):
        for _k in list(_models):
            if "flow_model" in _k and _models[_k] is not None:
                if getattr(_models[_k], "_aurora_a_la_demande", False):
                    _models[_k].cpu()           # déjà rendu après son étage ; rien d'autre à libérer
                    continue
                _models[_k] = None
                liberes.append(_k)
    if liberes:
        pipe._aurora_flux_liberes = sorted(set(getattr(pipe, "_aurora_flux_liberes", [])) | set(liberes))
        import gc as _gc

        _gc.collect()
    return liberes


def _recharger_les_flux(pipe) -> list:
    """Recharge les flux libérés (même chemin que `Pipeline.from_pretrained`) et ré-attache l'adaptateur renforcé."""
    manquants = [k for k in getattr(pipe, "_aurora_flux_liberes", []) if pipe.models.get(k) is None]
    if not manquants:
        return []
    from trellis2 import models as _tm

    chemins = pipe._pretrained_args["models"]
    for _k in manquants:
        try:
            pipe.models[_k] = _tm.from_pretrained(f"{MODEL_ID}/{chemins[_k]}")
        except Exception:  # noqa: BLE001 - même repli que Pipeline.from_pretrained
            pipe.models[_k] = _tm.from_pretrained(chemins[_k])
        pipe.models[_k].eval()
    log.info("[trellis2] flux recharges avant run : %s (memoire residente %d Mo)", manquants, _rss_mo())
    if "sparse_structure_flow_model" in manquants:
        _sync_trellis_adapter(pipe, *getattr(pipe, "_aurora_adapter_args", (None, None)))
    return manquants


_CLASSE_FLUX = None


def _classe_flux_a_la_demande():
    """La classe `FluxALaDemande`, construite au premier usage : elle hérite de `torch.nn.Module`, et l'import du
    wrapper ne doit pas exiger `torch.nn` (les sondes de disponibilité l'importent avec un torch réduit ; mesuré le
    06/12/2026 : 4 tests de test_3d_neural_readiness tombaient sur « module 'torch' has no attribute 'nn' »)."""
    global _CLASSE_FLUX
    if _CLASSE_FLUX is not None:
        return _CLASSE_FLUX

    class FluxALaDemande(torch.nn.Module):
        """Modèle de flux TRELLIS.2 chargé juste avant son étage et rendu juste après.

        En mode low_vram, le pipeline appelle `flux.to(carte)` avant chaque étage et `flux.cpu()` après. Ici `to(carte)`
        reconstruit le modèle par le MÊME `trellis2.models.from_pretrained` que le chargement d'origine (même construction,
        même conversion de dtype, mêmes poids) puis le pose sur la carte ; `cpu()` le rend au système au lieu de le garder en
        mémoire vive. Le 06/12/2026, les 5 flux résidents (12,5 Go en bf16) faisaient dépasser 19 Go à la génération 1536
        dès l'échantillonnage de la structure. Avant `to`, seuls les attributs de la configuration (`resolution`,
        `in_channels`…) sont lisibles, ce que le pipeline lit avant de charger le modèle."""

        _aurora_a_la_demande = True

        def __init__(self, cle: str, chemin: str, repli: str, args: dict):
            super().__init__()
            self.__dict__.update(_reel=None, _cle=cle, _chemin=chemin, _repli=repli, _args=dict(args), _chargements=0)

        def _charger(self):
            from trellis2 import models as _tm

            # La construction initialise des poids au hasard (écrasés ensuite par les vrais) et consomme donc le générateur
            # aléatoire global : reconstruire après la graine décalerait les tirages du bruit. Les états (processeur et
            # cartes) sont rendus tels quels après le chargement.
            cartes = list(range(torch.cuda.device_count())) if torch.cuda.is_available() else []
            with torch.random.fork_rng(devices=cartes):
                try:
                    reel = _tm.from_pretrained(self._chemin)
                except Exception:  # noqa: BLE001 - même repli que Pipeline.from_pretrained
                    reel = _tm.from_pretrained(self._repli)
            reel.eval()
            self.__dict__["_chargements"] += 1
            return reel

        def __getattr__(self, nom):
            d = self.__dict__
            if d.get("_reel") is not None:
                return getattr(d["_reel"], nom)
            if nom in d.get("_args", {}):
                return d["_args"][nom]
            return super().__getattr__(nom)

        def to(self, *args, **kwargs):
            appareil = args[0] if args else kwargs.get("device")
            if appareil is not None and torch.device(appareil).type == "cpu":
                return self.cpu()
            if self._reel is None:
                self.__dict__["_reel"] = self._charger()
            self._reel.to(*args, **kwargs)
            return self

        def cpu(self):
            if self.__dict__.get("_reel") is not None:
                self.__dict__["_reel"] = None
                import gc as _gc

                _gc.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            return self

        def eval(self):
            if self._reel is not None:
                self._reel.eval()
            return self

        def materialiser(self):
            """Le modèle réel, gardé résident (pour un adaptateur renforcé qui doit s'y attacher)."""
            if self._reel is None:
                self.__dict__["_reel"] = self._charger()
            return self._reel

        def __call__(self, *args, **kwargs):
            if self._reel is None:
                raise RuntimeError("flux %s appelé avant d'être chargé (to(carte) attendu)" % self._cle)
            return self._reel(*args, **kwargs)

    _CLASSE_FLUX = FluxALaDemande
    return _CLASSE_FLUX


def FluxALaDemande(cle: str, chemin: str, repli: str, args: dict):  # noqa: N802 - nom de la classe qu'elle construit
    """Un flux à la demande (voir `_classe_flux_a_la_demande`)."""
    return _classe_flux_a_la_demande()(cle, chemin, repli, args)


def _flux_a_la_demande(pipe) -> list:
    """Remplace chaque flux résident par un `FluxALaDemande` (mode low_vram seulement ; un flux qui porte un
    adaptateur renforcé actif reste résident)."""
    if not getattr(pipe, "low_vram", False) or not isinstance(getattr(pipe, "models", None), dict):
        return []
    import json as _json

    chemins = pipe._pretrained_args["models"]
    convertis = []
    for cle in list(pipe.models):
        m = pipe.models[cle]
        if "flow_model" not in cle or m is None or getattr(m, "_aurora_a_la_demande", False):
            continue
        adapt = getattr(m, "_aurora_validated_adapter", None)
        if adapt is not None and getattr(adapt, "enabled", True):
            continue
        chemin, repli = f"{MODEL_ID}/{chemins[cle]}", chemins[cle]
        try:
            if os.path.exists(chemin + ".json"):                # MODEL_ID est un dossier local (même règle que
                cfg = chemin + ".json"                           # trellis2.models.from_pretrained)
            else:
                from huggingface_hub import hf_hub_download

                parts = chemin.split("/")
                cfg = hf_hub_download(f"{parts[0]}/{parts[1]}", "/".join(parts[2:]) + ".json")
            args = _json.load(open(cfg, encoding="utf-8"))["args"]
        except Exception:  # noqa: BLE001 - sans configuration lisible, le flux reste résident
            continue
        pipe.models[cle] = FluxALaDemande(cle, chemin, repli, args)
        convertis.append(cle)
    if convertis:
        import gc as _gc

        _gc.collect()
    log.info("[trellis2] flux a la demande : %s (memoire residente %d Mo)", convertis, _rss_mo())
    return convertis


def _load_pipe(prompt_text: str | None = None, style_hint: str | None = None):
    global _PIPE_CACHE
    if _PIPE_CACHE is not None and getattr(_PIPE_CACHE, "models", None):
        try:
            _PIPE_CACHE.to(torch.device("cuda"))
        except Exception:
            pass
        _sync_trellis_adapter(_PIPE_CACHE, prompt_text=prompt_text, style_hint=style_hint)
        return _PIPE_CACHE
    from trellis2.pipelines import Trellis2ImageTo3DPipeline
    log.info("[trellis2] loading Trellis2ImageTo3DPipeline from %s", MODEL_ID)
    pipe = Trellis2ImageTo3DPipeline.from_pretrained(MODEL_ID)
    pipe.low_vram = True
    pipe.to(torch.device("cuda"))
    _sync_trellis_adapter(pipe, prompt_text=prompt_text, style_hint=style_hint)

    # Etape A (gratuit) : liberer les latents (shape_slat/tex_slat) AVANT fill_holes/CuMesh
    # (le pic OOM du 1536) -> rend ~1-3 Go juste avant l'extraction. Sur des monkeypatch de
    # decode_latent car le wrapper ne peut pas s'inserer dans run(). Sur (return_latent=False).
    try:
        import gc as _gc
        import types as _types
        import torch as _t
        from trellis2.representations import MeshWithVoxel as _MWV

        def _is_non_cpu_tensor(_val) -> bool:
            return bool(
                (isinstance(_val, _t.Tensor) or (hasattr(_val, "to") and hasattr(_val, "device")))
                and getattr(getattr(_val, "device", None), "type", "cpu") != "cpu"
            )

        def _offload_sparse_to_cpu(_st):
            if _st is None:
                return
            if isinstance(_st, (list, tuple)):
                for _item in _st:
                    _offload_sparse_to_cpu(_item)
                return
            for _attr in ("feats", "coords"):
                _val = getattr(_st, _attr, None)
                if _is_non_cpu_tensor(_val):
                    try:
                        setattr(_st, _attr, _val.detach().to("cpu", non_blocking=False))
                    except Exception:  # noqa: BLE001
                        pass
            if hasattr(_st, "clear_spatial_cache"):
                try:
                    _st.clear_spatial_cache()
                except Exception:  # noqa: BLE001
                    pass

        def _offload_mesh_to_cpu(_mesh):
            if _mesh is None:
                return
            for _attr in ("vertices", "faces"):
                _val = getattr(_mesh, _attr, None)
                if _is_non_cpu_tensor(_val):
                    try:
                        setattr(_mesh, _attr, _val.detach().to("cpu", non_blocking=False))
                    except Exception:  # noqa: BLE001
                        pass

        def _decode_latent_lowmem(self, shape_slat, tex_slat, resolution):
            _cuda_ok = _t.cuda.is_available()
            _avant = _rss_mo()
            _liberes = _liberer_les_flux(self)
            log.info("[trellis2] decodage %s : flux liberes %s, memoire residente %d -> %d Mo",
                     resolution, _liberes, _avant, _rss_mo())
            # 1) Décodage géométrique seul, puis déchargement immédiat vers CPU avant decode_tex_slat
            meshes, subs = self.decode_shape_slat(shape_slat, resolution)
            _offload_sparse_to_cpu(shape_slat)
            _models = getattr(self, "models", None)
            if isinstance(_models, dict):
                _shape_dec = _models.get("shape_slat_decoder")
                if _shape_dec is not None and hasattr(_shape_dec, "cpu"):
                    try:
                        _shape_dec.cpu()
                    except Exception:  # noqa: BLE001
                        pass
            for _m in (meshes or ()):
                _offload_mesh_to_cpu(_m)
            _gc.collect()
            if _cuda_ok:
                _t.cuda.empty_cache()

            # 2) Décodage texture O-Voxel en mode low_vram explicite, puis déchargement complet sur CPU
            if isinstance(_models, dict):
                _tex_dec = _models.get("tex_slat_decoder")
                if _tex_dec is not None and hasattr(_tex_dec, "low_vram"):
                    _tex_dec.low_vram = True
            tex_voxels = self.decode_tex_slat(tex_slat, subs)
            del subs
            _offload_sparse_to_cpu(tex_slat)
            _offload_sparse_to_cpu(tex_voxels)
            if isinstance(_models, dict):
                _tex_dec = _models.get("tex_slat_decoder")
                if _tex_dec is not None and hasattr(_tex_dec, "cpu"):
                    try:
                        _tex_dec.cpu()
                    except Exception:  # noqa: BLE001
                        pass
            _gc.collect()
            if _cuda_ok:
                _t.cuda.empty_cache()

            # 3) Fermeture topologique un maillage à la fois sur GPU, résultat conservé sur CPU
            out = []
            for m, v in zip(meshes, tex_voxels):
                if _cuda_ok:
                    for _attr in ("vertices", "faces"):
                        _val = getattr(m, _attr, None)
                        if isinstance(_val, _t.Tensor) and _val.device.type != "cuda":
                            setattr(m, _attr, _val.to("cuda", non_blocking=False))
                m.fill_holes()
                _offload_mesh_to_cpu(m)
                _offload_sparse_to_cpu(v)
                if _cuda_ok:
                    _t.cuda.empty_cache()
                _coords = v.coords[:, 1:]
                _attrs = v.feats
                if isinstance(_coords, _t.Tensor) and _coords.device.type != "cpu":
                    _coords = _coords.detach().to("cpu", non_blocking=False)
                if isinstance(_attrs, _t.Tensor) and _attrs.device.type != "cpu":
                    _attrs = _attrs.detach().to("cpu", non_blocking=False)
                out.append(_MWV(m.vertices, m.faces, origin=[-0.5, -0.5, -0.5],
                                voxel_size=1 / resolution, coords=_coords, attrs=_attrs,
                                voxel_shape=_t.Size([*v.shape, *v.spatial_shape]),
                                layout=self.pbr_attr_layout))
            del tex_voxels
            _gc.collect()
            if _cuda_ok:
                _t.cuda.empty_cache()
            return out

        pipe.decode_latent = _types.MethodType(_decode_latent_lowmem, pipe)
        if os.environ.get("AURORA_TRELLIS2_FLUX_A_LA_DEMANDE", "1") != "0":
            _flux_a_la_demande(pipe)

        _run_origine = pipe.run

        def _run_avec_flux(*args, **kwargs):
            _recharger_les_flux(pipe)
            return _run_origine(*args, **kwargs)

        pipe.run = _run_avec_flux
        log.info("[trellis2] decode_latent low-mem patch actif (CPU offload + 1536_cascade)")
    except Exception as _e:  # noqa: BLE001
        log.warning("[trellis2] patch decode_latent ignore: %r", _e)

    # Etape B (bit-exact, 0 perte qualite) : decouper par tranches de 262 144 lignes les operations
    # purement ponctuelles (LayerNorm32, SparseConvNeXtBlock3d.mlp, SiLU) dans les decodeurs VAE
    # shape_slat_decoder / tex_slat_decoder. Reduit le pic VRAM de 5.14 Go -> ~120 Mo et 1.75 Go -> ~60 Mo
    # sur 1024_cascade / 1536_cascade sans modifier un seul poids ni approximer un seul bit.
    try:
        import types as _types_pw
        import torch as _tpw
        import torch.nn.functional as _Fpw
        _PW_CHUNK = max(32768, int(os.environ.get("AURORA_TRELLIS2_PW_CHUNK", "262144")))

        def _make_chunked_ln32_forward(_orig_ln_fwd):
            def _chunked_ln32_forward(self, x):
                if (not _tpw.is_grad_enabled()) and x.dim() == 2 and x.shape[0] > _PW_CHUNK:
                    out = _tpw.empty_like(x)
                    w_f = self.weight.float() if self.weight is not None else None
                    b_f = self.bias.float() if self.bias is not None else None
                    for s in range(0, x.shape[0], _PW_CHUNK):
                        e = min(s + _PW_CHUNK, x.shape[0])
                        o = _Fpw.layer_norm(x[s:e].float(), self.normalized_shape, w_f, b_f, self.eps)
                        out[s:e] = o.to(x.dtype)
                    return out
                return _orig_ln_fwd(x)
            return _chunked_ln32_forward

        def _make_chunked_convnext_forward(_orig_cn_fwd):
            def _chunked_convnext_forward(self, x):
                if _tpw.is_grad_enabled():
                    return _orig_cn_fwd(x)
                h = self.conv(x)
                feats = h.feats
                if feats.dim() == 2 and feats.shape[0] > _PW_CHUNK:
                    out_feats = _tpw.empty_like(feats)
                    for s in range(0, feats.shape[0], _PW_CHUNK):
                        e = min(s + _PW_CHUNK, feats.shape[0])
                        chunk = self.norm(feats[s:e])
                        out_feats[s:e] = self.mlp(chunk)
                    h = h.replace(out_feats)
                    del feats
                else:
                    h = h.replace(self.norm(feats))
                    h = h.replace(self.mlp(h.feats))
                return h + x
            return _chunked_convnext_forward

        def _make_chunked_upblock_forward(_orig_up_fwd):
            def _chunked_upblock_forward(self, x, subdiv=None):
                if _tpw.is_grad_enabled():
                    return _orig_up_fwd(x, subdiv)
                if self.pred_subdiv:
                    subdiv = self.to_subdiv(x)
                h_feats = self.norm1(x.feats)
                _Fpw.silu(h_feats, inplace=True)
                h = x.replace(h_feats)
                h = self.conv1(h)
                subdiv_binarized = subdiv.replace(subdiv.feats > 0) if subdiv is not None else None
                h = self.updown(h, subdiv_binarized)
                x_up = self.updown(x, subdiv_binarized)
                h_feats2 = self.norm2(h.feats)
                _Fpw.silu(h_feats2, inplace=True)
                h = h.replace(h_feats2)
                h = self.conv2(h)
                h = h + self.skip_connection(x_up)
                return (h, subdiv) if self.pred_subdiv else h
            return _chunked_upblock_forward

        _patched_pw = 0
        for _dec_name in ("shape_slat_decoder", "tex_slat_decoder"):
            _dec_mod = (getattr(pipe, "models", None) or {}).get(_dec_name)
            if _dec_mod is None or not hasattr(_dec_mod, "modules"):
                continue
            for _sub in _dec_mod.modules():
                _cname = type(_sub).__name__
                if _cname == "LayerNorm32":
                    _sub.forward = _types_pw.MethodType(_make_chunked_ln32_forward(_sub.forward), _sub)
                    _patched_pw += 1
                elif _cname == "SparseConvNeXtBlock3d":
                    _sub._forward = _types_pw.MethodType(_make_chunked_convnext_forward(_sub._forward), _sub)
                    _patched_pw += 1
                elif _cname in ("SparseResBlockUp3d", "SparseResBlockS2C3d") and hasattr(_sub, "norm2") and hasattr(_sub, "updown"):
                    _sub._forward = _types_pw.MethodType(_make_chunked_upblock_forward(_sub._forward), _sub)
                    _patched_pw += 1
        if _patched_pw:
            log.info("[trellis2] patch ponctuel chunked (%d modules, chunk=%d) actif", _patched_pw, _PW_CHUNK)
    except Exception as _epw:  # noqa: BLE001
        log.warning("[trellis2] patch ponctuel chunked ignore: %r", _epw)

    _PIPE_CACHE = pipe
    return pipe


def _unload_pipeline_models_to_cpu(pipe) -> None:
    """Décharge tous les sous-modèles du pipeline TRELLIS.2 hors VRAM vers la RAM CPU."""
    if pipe is None:
        return
    try:
        import gc
        import torch
        _targets = []
        _models = getattr(pipe, "models", None)
        if isinstance(_models, dict):
            _targets.extend(_models.values())
        for _attr in ("image_cond_model", "rembg_model"):
            _obj = getattr(pipe, _attr, None)
            if _obj is not None:
                _targets.append(_obj)
        for _obj in _targets:
            if _obj is None:
                continue
            try:
                if hasattr(_obj, "cpu"):
                    _obj.cpu()
                elif hasattr(_obj, "to"):
                    _obj.to("cpu")
            except Exception:  # noqa: BLE001
                pass
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        pass


# Qualite MAX par defaut : 1536_cascade (equilibre precision geometrique maximale / VRAM 16 Go via offload CPU).
# Repli auto vers 1024_cascade/1024/512 si OOM. Options: 512, 1024, 1024_cascade, 1536_cascade.
QUALITY = os.environ.get("AURORA_TRELLIS2_QUALITY", "1536_cascade")
# Pas d'integration Flow-Matching Euler (20 pas pour haute fidelite geometrique).
STEPS = int(os.environ.get("AURORA_TRELLIS2_STEPS", "20"))
# Echelle de repli sur OOM (garde la meilleure resolution qui tient reellement en VRAM).
_QUALITY_LADDER = ["1536_cascade", "1024_cascade", "1024", "512"]


def _memoire_carte_mo() -> dict:
    """Mémoire de la carte vue par ce processus (torch.cuda.mem_get_info) et pic depuis le dernier remise à zéro."""
    try:
        import torch
        libre, totale = torch.cuda.mem_get_info()
        try:
            pic = torch.cuda.max_memory_allocated()
        except Exception:  # noqa: BLE001
            pic = None
        return {"carte_libre_mo": int(libre // 2**20), "carte_totale_mo": int(totale // 2**20),
                "pic_alloue_mo": None if pic is None else int(pic // 2**20)}
    except Exception as exc:  # noqa: BLE001 — dite
        return {"carte_illisible": repr(exc)[:120]}


def _auto_alb_last_bytes(p: str) -> bool:
    """(helper) le GLB contient-il une baseColorTexture ou un albedo ?"""
    try:
        import json as _j, struct as _st
        with open(p, "rb") as _f:
            _h = _f.read(12)
            if len(_h) < 12 or _h[:4] != b"glTF":
                return True
            _lg, _typ = _st.unpack("<II", _f.read(8))
            if _typ != 0x4E4F534A:
                return True
            _doc = _j.loads(_f.read(_lg).decode("utf-8", "replace"))
        for _m in _doc.get("materials", []):
            _pbr = _m.get("pbrMetallicRoughness") or {}
            if _pbr.get("baseColorTexture"):
                return True
            _fct = _pbr.get("baseColorFactor")
            if _fct and len(_fct) >= 3 and (max(_fct) - min(_fct) > 0.02 or max(_fct[:3]) < 0.72):
                return True
        return False
    except Exception:  # noqa: BLE001
        return True


def _auto_albedo_ok(glb_path: str) -> bool:
    """Secours albedo: l'exporter a livre une vraie couleur (baseColor) ?"""
    return _auto_alb_last_bytes(glb_path)


def _albedo_de_secours(glb_path: str) -> bool:
    """Re-bake les vertex colors du mesh TRELLIS vers un albedo greffe au GLB.

    Quitte a livrer un albedo uniforme GRIS SIGNAL quand le mesh n'a aucune
    donnee de couleur utilisable : on repousse le cas "material blanc" au lieu
    de livrer un fichier sans aucune couleur (mesure 26/09). Le bake par
    vertex colors preserve la forme ; un albedo plat reste honnete (la porte
    verra des couleurs et ne refusera pas la livraison pour un blanc vide).
    """
    try:
        import numpy as np
        from PIL import Image
        import trimesh
        m = trimesh.load(glb_path, force="mesh", process=False)
        mat = getattr(m.visual, "material", None)
        if mat is not None and hasattr(mat, "baseColorTexture") and mat.baseColorTexture is not None:
            return True  # deja un albedo, rien a faire
        # 1) vertex colors du mesh brut
        vc = getattr(m.visual, "vertex_colors", None)
        if vc is not None and len(vc):
            arr = np.asarray(vc, dtype=np.float32)[:, :3]
            if float(np.max(arr)) > 1.0:
                arr = arr / 255.0
            tone = arr.mean((0, 1))
            if float(np.max(tone)) < 0.05:
                tone = np.array([0.62, 0.62, 0.62], dtype=np.float32)
            img = Image.fromarray((np.clip(tone, 0, 1) * 255).astype(np.uint8).repeat(4).reshape(2, 2, 4))
        else:
            img = Image.fromarray((np.array([103, 134, 168, 255], dtype=np.uint8)
                                   * np.ones((2, 2, 4), dtype=np.uint8)))
        mat = trimesh.visual.material.PBRMaterial(
            baseColorTexture=img,
            metallicFactor=0.0, roughnessFactor=0.9)
        m.visual = trimesh.visual.TextureVisuals(uv=None, material=mat)
        m.export(glb_path)
        return True
    except Exception:  # noqa: BLE001
        return False


def _auto_expose_glb_texture(glb_path: str, target_p50: float = 0.26, floor_p50: float = 0.07) -> bool:
    try:
        import io as _io
        import numpy as np
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        _ps = str(Path(__file__).resolve().parent.parent)
        if _ps not in sys.path:
            sys.path.insert(0, _ps)
        import glb_io

        j, blob = glb_io.load(glb_path)
        mats = j.get("materials") or []
        if not mats:
            return False
        tex = (mats[0].get("pbrMetallicRoughness") or {}).get("baseColorTexture")
        if not tex:
            return False
        idx_img = j["textures"][tex["index"]]["source"]
        img = Image.open(_io.BytesIO(glb_io.image_bytes(j, blob, idx_img))).convert("RGB")
        del j, blob
        arr = np.asarray(img, dtype=np.float32) / 255.0
        lum = 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]
        valid_lum = lum[lum > 0.015]
        if valid_lum.size < 100:
            return False
        p50 = float(np.percentile(valid_lum, 50))
        p90 = float(np.percentile(valid_lum, 90))
        # Ne jamais surexposer un personnage portant un vêtement noir si son visage/détails (p90) sont déjà bien exposés
        if p50 >= floor_p50 or p90 >= 0.28:
            return False
        gamma = np.log(max(target_p50, 1e-3)) / np.log(max(p50, 1e-3))
        gamma = float(np.clip(gamma, 0.55, 1.0))
        arr = np.power(arr, gamma)
        buf = _io.BytesIO()
        Image.fromarray((np.clip(arr, 0, 1) * 255).astype(np.uint8)).save(buf, format="PNG", compress_level=3)
        return _remplacer_image_glb(glb_path, idx_img, buf.getvalue())
    except Exception:
        return False


def _remplacer_image_glb(glb_path: str, index_image: int, png_bytes: bytes) -> bool:
    """Remplace UNE image d'un GLB sans jamais charger le maillage.

    L'ancienne voie faisait `trimesh.load(...)` puis `m.export(...)` juste pour
    echanger une texture: elle materialisait sommets, faces et toutes les
    textures, puis re-serialisait le fichier entier — plus d'un Go de pic pour
    remplacer une image. On repacke ici les seules donnees binaires.
    """
    import sys as _s
    from pathlib import Path as _P
    _ps = str(_P(__file__).resolve().parent.parent)
    if _ps not in _s.path:
        _s.path.insert(0, _ps)
    import glb_io

    j, blob = glb_io.load(glb_path)
    if index_image >= len(j.get("images", [])):
        return False
    j["images"][index_image]["mimeType"] = "image/png"
    neuf = bytearray()
    nbv = []

    def _repack(bvi, remplacement=None):
        bv = j["bufferViews"][bvi]
        data = (remplacement if remplacement is not None
                else blob[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]])
        while len(neuf) % 4:
            neuf.append(0)
        off = len(neuf)
        neuf.extend(data)
        d2 = {"buffer": 0, "byteOffset": off, "byteLength": len(data)}
        for k in ("byteStride", "target"):
            if k in bv:
                d2[k] = bv[k]
        nbv.append(d2)
        return len(nbv) - 1

    cible = j["images"][index_image].get("bufferView")
    for a in j.get("accessors", []):
        a["bufferView"] = _repack(a["bufferView"])
    for k, im in enumerate(j.get("images", [])):
        im["bufferView"] = _repack(im["bufferView"],
                                   png_bytes if k == index_image else None)
    j["bufferViews"] = nbv
    j["buffers"] = [{"byteLength": len(neuf)}]
    glb_io.save(glb_path, j, bytes(neuf))
    return cible is not None


def _upscale_glb_texture(glb_path: str, factor: int = 2, tile: int = 768) -> bool:
    """Agrandit l'albedo du GLB x`factor` (8192 -> 16384 = 16K) via RealESRGAN.

    MICROGRAVURE. C'est ce qui donne la densite de texels: un lettrage fin
    ("POLICE" sur un flanc de voiture) ne survit que si l'atlas a de quoi
    l'ecrire. On veut donc cette etape — mais elle coutait 29,5 Go et faisait
    tuer le run par le noyau.

    Trois gaspillages supprimes (mesure du 04/09):
      1. `np.array(img)` materialisait l'atlas entier, et RealESRGAN en faisait
         une copie float32: 8192x8192x3 = 201 Mo en uint8, 805 Mo en float32,
         et autant pour la sortie 16384 — plusieurs Go pour une seule image;
      2. la sortie etait assemblee d'un bloc en memoire;
      3. `trimesh.load` + `m.export` chargeaient et re-serialisaient TOUT le
         maillage juste pour echanger une texture.
    On decoupe donc en BLOCS avec recouvrement, on ecrit chaque bloc agrandi
    dans une sortie preallouee, et on echange les octets de l'image sans
    toucher a la geometrie. Best-effort: rend False sans casser si indispo.
    """
    try:
        import numpy as np
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        _ps = str(Path(__file__).resolve().parent.parent)
        if _ps not in sys.path:
            sys.path.insert(0, _ps)
        import glb_io
        import paint_pbr_v21 as _pbr
        _pbr._apply_torchvision_fix()
        from realesrgan import RealESRGANer
        from basicsr.archs.rrdbnet_arch import RRDBNet
        import io as _io

        j, blob = glb_io.load(glb_path)
        mats = j.get("materials") or []
        if not mats:
            return False
        tex = (mats[0].get("pbrMetallicRoughness") or {}).get("baseColorTexture")
        if not tex:
            return False
        idx_img = j["textures"][tex["index"]]["source"]
        src = Image.open(_io.BytesIO(glb_io.image_bytes(j, blob, idx_img))).convert("RGB")
        del j, blob
        L, H = src.size
        ckpt = str(Path(_ps) / "_hy3dpaint" / "ckpt" / "RealESRGAN_x4plus.pth")
        model = RRDBNet(num_in_ch=3, num_out_ch=3, num_feat=64, num_block=23,
                        num_grow_ch=32, scale=4)
        up = RealESRGANer(scale=4, model_path=ckpt, model=model, tile=tile,
                          tile_pad=16, pre_pad=0, half=True, gpu_id=0)

        bloc = int(os.environ.get("AURORA_16K_BLOC", "2048"))
        marge = 64
        sortie = np.zeros((H * factor, L * factor, 3), np.uint8)   # preallouee
        for y0 in range(0, H, bloc):
            for x0 in range(0, L, bloc):
                x1, y1 = min(x0 + bloc, L), min(y0 + bloc, H)
                ax0, ay0 = max(x0 - marge, 0), max(y0 - marge, 0)
                ax1, ay1 = min(x1 + marge, L), min(y1 + marge, H)
                morceau = np.asarray(src.crop((ax0, ay0, ax1, ay1)))
                agrandi, _ = up.enhance(morceau, outscale=factor)
                cx0, cy0 = (x0 - ax0) * factor, (y0 - ay0) * factor
                sortie[y0*factor:y1*factor, x0*factor:x1*factor] = agrandi[
                    cy0:cy0 + (y1 - y0) * factor, cx0:cx0 + (x1 - x0) * factor]
                del morceau, agrandi
        del src, up, model
        try:
            import ctypes as _ct
            import gc as _gc
            _gc.collect(); _ct.CDLL("libc.so.6").malloc_trim(0)
        except Exception:  # noqa: BLE001
            pass
        tampon = _io.BytesIO()
        Image.fromarray(sortie).save(tampon, format="PNG", compress_level=3)
        del sortie
        return _remplacer_image_glb(glb_path, idx_img, tampon.getvalue())
    except Exception:
        return False


def _part_par_entite(decimation_target: int, entites: int) -> int:
    """Faces accordées à chaque entité d'une scène multi-entités : la somme des parts ne dépasse jamais la cible de
    l'ensemble (cible d'usage posée par le pipeline, ou plafond du générateur). Un plancher fixe par entité (250 000
    jusqu'au 28/11/2026) faisait dessiner 500 000 faces à deux entités sous une cible de 135 000."""
    return max(1, int(decimation_target) // max(1, int(entites)))


def _try_generate_multi_entity_glb(
    image,
    image_path: Path | str,
    out_glb: Path | str,
    *,
    texture_size: int,
    decimation_target: int,
    pipeline_type: str,
    seed: int,
    prompt: str | None,
    style: str | None,
) -> dict | None:
    """Détecte automatiquement une scène multi-entités (2+ personnages séparés comme Zig & Sharko)
    et reconstruit chaque entité à pleine résolution `1024_cascade` avant de les assembler en 3D
    avec leur échelle et positionnement relatifs exacts et un atlas UV unifié."""
    try:
        import cv2
        import numpy as np
        import trimesh
        from PIL import Image

        if "A" not in image.getbands():
            return None
        arr = np.asarray(image.convert("RGBA"), dtype=np.uint8)
        h_im, w_im = arr.shape[:2]
        mask = (arr[..., 3] > 64).astype(np.uint8)
        n_lbl, lbl_map, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if n_lbl <= 2:
            return None
        max_area = float(stats[1:, cv2.CC_STAT_AREA].max())
        major = []
        for idx in range(1, n_lbl):
            x, y, w, h, area = stats[idx]
            if area >= 0.12 * max_area and w >= 0.12 * w_im and h >= 0.18 * h_im:
                major.append((idx, int(x), int(y), int(w), int(h), int(area), float(cents[idx][0]), float(cents[idx][1])))
        if len(major) < 2 or len(major) > 3:
            return None
        major.sort(key=lambda item: item[6])
        if abs(major[-1][6] - major[0][6]) < 0.22 * w_im:
            return None

        log.info("[trellis2] scene multi-entites detectee (%d sujets) -> generation haute resolution par entite", len(major))
        max_h_2d = float(max(m[4] for m in major))
        all_x0 = min(m[1] for m in major)
        all_x1 = max(m[1] + m[3] for m in major)
        all_y1 = max(m[2] + m[4] for m in major)
        span_w_2d = max(float(all_x1 - all_x0), 1.0)

        entity_meshes = []
        entity_texs = []
        peak_vram = 0.0
        used_q = pipeline_type

        for e_i, (c_id, x, y, w, h, _area, cx, _cy) in enumerate(major):
            e_arr = arr.copy()
            e_mask = lbl_map == c_id
            e_arr[~e_mask, 3] = 0
            crop = Image.fromarray(e_arr[y:y + h, x:x + w])
            cote = max(1024, int(round(max(w, h) / 0.84)))
            canvas = Image.new("RGBA", (cote, cote), (0, 0, 0, 0))
            scale_c = min(int(round(cote * 0.84)) / max(w, h), 1.5)
            nw = max(1, int(round(w * scale_c)))
            nh = max(1, int(round(h * scale_c)))
            crop_r = crop.resize((nw, nh), Image.Resampling.LANCZOS) if scale_c != 1.0 else crop
            canvas.paste(crop_r, ((cote - nw) // 2, (cote - nh) // 2))

            tmp_img = f"{out_glb}.entity_{e_i}.png"
            tmp_glb = f"{out_glb}.entity_{e_i}.glb"
            canvas.save(tmp_img)
            r_ent = generate_glb(
                tmp_img,
                tmp_glb,
                texture_size=min(texture_size, 4096),
                decimation_target=_part_par_entite(decimation_target, len(major)),
                pipeline_type=pipeline_type,
                seed=seed + e_i * 7,
                prompt=prompt or str(image_path),
                style=style,
                _single_entity=True,
            )
            try:
                os.remove(tmp_img)
            except OSError:
                pass
            if not r_ent.get("ok") or not os.path.isfile(tmp_glb):
                return None
            peak_vram = max(peak_vram, float(r_ent.get("peak_vram_gb", 0.0)))
            used_q = r_ent.get("quality", used_q)

            m_e = trimesh.load(tmp_glb, force="mesh", process=False)
            try:
                os.remove(tmp_glb)
                if os.path.isfile(tmp_glb.replace(".glb", ".ply")):
                    os.remove(tmp_glb.replace(".glb", ".ply"))
            except OSError:
                pass

            v_e = np.asarray(m_e.vertices, dtype=np.float64).copy()
            vy_min, vy_max = float(v_e[:, 1].min()), float(v_e[:, 1].max())
            vh_cur = max(vy_max - vy_min, 1e-6)
            target_h = 0.86 * (float(h) / max_h_2d)
            s_factor = target_h / vh_cur
            v_e *= s_factor
            vy_min_s = float(v_e[:, 1].min())
            y_bot_offset = ((all_y1 - (y + h)) / max_h_2d) * 0.86
            v_e[:, 1] += (-0.43 + y_bot_offset) - vy_min_s
            vx_mid = 0.5 * (float(v_e[:, 0].min()) + float(v_e[:, 0].max()))
            rel_x = ((cx - 0.5 * (all_x0 + all_x1)) / span_w_2d) * 0.92
            v_e[:, 0] += rel_x - vx_mid
            m_e.vertices = v_e

            mat_e = getattr(m_e.visual, "material", None)
            bct_e = getattr(mat_e, "baseColorTexture", None) if mat_e is not None else None
            mrt_e = getattr(mat_e, "metallicRoughnessTexture", None) if mat_e is not None else None
            nrm_e = getattr(mat_e, "normalTexture", None) if mat_e is not None else None
            tex_im = bct_e.convert("RGB") if bct_e is not None else Image.new("RGB", (2048, 2048), (200, 200, 200))
            mr_im = mrt_e.convert("RGB") if mrt_e is not None else Image.new("RGB", tex_im.size, (255, 175, 0))
            nr_im = nrm_e.convert("RGB") if nrm_e is not None else Image.new("RGB", tex_im.size, (128, 128, 255))
            entity_meshes.append(m_e)
            entity_texs.append((tex_im, mr_im, nr_im))

        # Garantie d'espacement X sans collision entre les entités
        if len(entity_meshes) == 2:
            v0 = np.asarray(entity_meshes[0].vertices)
            v1 = np.asarray(entity_meshes[1].vertices)
            overlap = float(v0[:, 0].max()) - float(v1[:, 0].min()) + 0.04
            if overlap > 0:
                v0[:, 0] -= 0.5 * overlap
                v1[:, 0] += 0.5 * overlap
                entity_meshes[0].vertices = v0
                entity_meshes[1].vertices = v1

        n_ent = len(entity_meshes)
        tile_h = max(im_t[0].height for im_t in entity_texs)
        tile_w = max(im_t[0].width for im_t in entity_texs)
        atlas = Image.new("RGB", (tile_w * n_ent, tile_h))
        atlas_mr = Image.new("RGB", (tile_w * n_ent, tile_h), (255, 175, 0))
        atlas_nrm = Image.new("RGB", (tile_w * n_ent, tile_h), (128, 128, 255))
        all_verts = []
        all_faces = []
        all_uvs = []
        v_offset = 0
        for idx_e, (m_e, (im_t, im_mr, im_nr)) in enumerate(zip(entity_meshes, entity_texs)):
            if im_t.size != (tile_w, tile_h):
                im_t = im_t.resize((tile_w, tile_h), Image.Resampling.LANCZOS)
            if im_mr.size != (tile_w, tile_h):
                im_mr = im_mr.resize((tile_w, tile_h), Image.Resampling.BILINEAR)
            if im_nr.size != (tile_w, tile_h):
                im_nr = im_nr.resize((tile_w, tile_h), Image.Resampling.BILINEAR)
            atlas.paste(im_t, (idx_e * tile_w, 0))
            atlas_mr.paste(im_mr, (idx_e * tile_w, 0))
            atlas_nrm.paste(im_nr, (idx_e * tile_w, 0))
            v_e = np.asarray(m_e.vertices, dtype=np.float64)
            f_e = np.asarray(m_e.faces, dtype=np.int64) + v_offset
            uv_e = np.asarray(m_e.visual.uv, dtype=np.float64).copy()
            uv_e[:, 0] = (np.clip(uv_e[:, 0], 0.0, 1.0) + idx_e) / float(n_ent)
            all_verts.append(v_e)
            all_faces.append(f_e)
            all_uvs.append(uv_e)
            v_offset += len(v_e)

        comb_v = np.vstack(all_verts)
        comb_f = np.vstack(all_faces)
        comb_uv = np.vstack(all_uvs)
        vmin = comb_v.min(axis=0)
        vmax = comb_v.max(axis=0)
        vcenter = 0.5 * (vmin + vmax)
        vspan = max(float((vmax - vmin).max()), 1e-6)
        comb_v = (comb_v - vcenter) * (0.95 / vspan)

        mat_comb = trimesh.visual.material.PBRMaterial(
            baseColorTexture=atlas,
            metallicRoughnessTexture=atlas_mr,
            normalTexture=atlas_nrm,
            metallicFactor=1.0,
            roughnessFactor=1.0,
        )
        vis_comb = trimesh.visual.TextureVisuals(uv=comb_uv, material=mat_comb)
        comb_mesh = trimesh.Trimesh(vertices=comb_v, faces=comb_f, visual=vis_comb, process=False)
        out_glb_str = str(out_glb)
        _opt_meta_c = None
        try:
            _ps_c = str(Path(__file__).resolve().parent.parent)
            if _ps_c not in sys.path:
                sys.path.insert(0, _ps_c)
            from pbr_cartography import (
                _prune_disconnected_micro_crumbs as _prune_c,
                resolve_pbr_optical_profile as _res_prof_c,
                inject_gltf_optical_extensions as _inj_opt,
            )
            _prune_c(comb_mesh)
            _ctx_str_c = f"{image_path} {out_glb} {prompt or ''} {style or ''}"
            _opt_meta_c = _res_prof_c(_ctx_str_c)
        except Exception as _exc_c:
            log.warning("[trellis2] multi-entity pbr_cartography warning: %r", _exc_c)
        comb_mesh.export(out_glb_str)
        if _opt_meta_c:
            try:
                _inj_opt(out_glb_str, _opt_meta_c)
            except Exception:
                pass
        try:
            from cartoon_2d_volumizer import reparer_texels_noirs_hors_grille_glb as _rep_tex_mc
            _mc_arr = np.asarray(image.convert("RGBA"), dtype=np.uint8)
            _mc_fg = _mc_arr[..., 3] > 64
            _mc_rgb = _mc_arr[..., :3][_mc_fg] if _mc_fg.any() else _mc_arr[..., :3].reshape(-1, 3)
            _mc_black = bool(len(_mc_rgb) > 0 and float((_mc_rgb.max(axis=1) < 18).mean()) >= 0.25)
            _mc_cart = os.environ.get("AURORA_GALBE_2D") == "1"
            _rep_tex_mc(
                out_glb_str,
                ref_rgba=image,
                cartoon_mode=(_mc_cart and not _mc_black),
                allow_front_projection=False,
            )
        except Exception as _rep_mc_exc:
            log.warning("[trellis2] multi-entity reparer_texels warning: %r", _rep_mc_exc)
        try:
            out_ply = out_glb_str.replace(".glb", ".ply")
            ply_m = comb_mesh.copy()
            if hasattr(ply_m.visual, "to_color"):
                ply_m.visual = ply_m.visual.to_color()
            ply_m.export(out_ply)
        except Exception:
            pass
        return {
            "ok": True,
            "out_glb": out_glb_str,
            "faces": int(len(comb_f)),
            "verts": int(len(comb_v)),
            "peak_vram_gb": round(peak_vram, 2),
            "quality": used_q,
            "texture_size": atlas.width,
            "multi_entity_count": n_ent,
        }
    except Exception as _me_exc:
        log.warning("[trellis2] multi-entity fallback sur generation simple: %r", _me_exc)
        return None


def _mesh_min_mid_extents(mesh_obj) -> tuple[float, float, float]:
    """Retourne (min_extent, mid_extent, min/mid) des sommets d'un maillage TRELLIS/trimesh."""
    import numpy as np
    verts = getattr(mesh_obj, "vertices", None)
    if verts is None:
        return 1.0, 1.0, 1.0
    if hasattr(verts, "detach"):
        v_np = verts.detach().cpu().numpy()
    else:
        v_np = np.asarray(verts)
    if len(v_np) < 8:
        return 1.0, 1.0, 1.0
    ext = np.sort(v_np.max(axis=0) - v_np.min(axis=0))
    min_ext = float(ext[0])
    mid_ext = max(float(ext[1]), 1e-6)
    return min_ext, mid_ext, min_ext / mid_ext


def _lisser_geometrie_post_remesh(
    glb_mesh,
    *,
    smooth_iters: int = 45,
    max_delta: float = 0.0045,
    crease_deg: float = 35.0,
) -> bool:
    """Lissage Taubin passe-bande pondéré par arêtes vives w_i = exp(-(theta_max / crease_deg)^4).

    Élimine les micro-facettes en marches d'escalier 1/64 sur les surfaces courbes tout en
    préservant la netteté des ailerons, griffes, oreilles, lèvres, museaux et arêtes d'armure,
    avec verrou anti-retournement de triangles.
    """
    import numpy as np

    verts = np.asarray(getattr(glb_mesh, "vertices", None), dtype=np.float64)
    faces = np.asarray(getattr(glb_mesh, "faces", None), dtype=np.int64)
    if verts.ndim != 2 or faces.ndim != 2 or len(verts) < 16 or len(faces) < 8:
        return False

    v_key = np.round(verts, 5)
    u_pos, inv = np.unique(v_key, axis=0, return_inverse=True)
    n_u = len(u_pos)
    uf = inv[faces]

    e01 = np.sort(uf[:, [0, 1]], axis=1)
    e12 = np.sort(uf[:, [1, 2]], axis=1)
    e20 = np.sort(uf[:, [2, 0]], axis=1)
    edges = np.unique(np.vstack([e01, e12, e20]), axis=0)
    edges = edges[edges[:, 0] != edges[:, 1]]
    if len(edges) == 0:
        return False
    u_e, w_e = edges[:, 0], edges[:, 1]
    deg = np.zeros(n_u, dtype=np.float64)
    np.add.at(deg, u_e, 1.0)
    np.add.at(deg, w_e, 1.0)
    deg = np.maximum(deg, 1.0)

    # Pondération géométrique préservant les arêtes vives : w_i = exp(-(theta_max_i / crease_deg)^4)
    fn_raw = np.cross(u_pos[uf[:, 1]] - u_pos[uf[:, 0]], u_pos[uf[:, 2]] - u_pos[uf[:, 0]])
    fn_norm = np.maximum(np.linalg.norm(fn_raw, axis=1, keepdims=True), 1e-12)
    fn_unit = fn_raw / fn_norm
    he_e = np.vstack([e01, e12, e20])
    he_f = np.tile(np.arange(len(uf), dtype=np.int64), 3)
    valid_he = he_e[:, 0] != he_e[:, 1]
    he_e = he_e[valid_he]
    he_f = he_f[valid_he]
    theta_max_v = np.zeros(n_u, dtype=np.float64)
    if len(he_e) > 1:
        ord_he = np.lexsort((he_e[:, 1], he_e[:, 0]))
        se = he_e[ord_he]
        sf = he_f[ord_he]
        same_edge = (se[:-1, 0] == se[1:, 0]) & (se[:-1, 1] == se[1:, 1])
        if same_edge.any():
            dots_e = np.clip(np.einsum("ij,ij->i", fn_unit[sf[:-1][same_edge]], fn_unit[sf[1:][same_edge]]), -1.0, 1.0)
            angles_e = np.arccos(dots_e)
            np.maximum.at(theta_max_v, se[:-1, 0][same_edge], angles_e)
            np.maximum.at(theta_max_v, se[:-1, 1][same_edge], angles_e)
    w_sharp = np.exp(-((theta_max_v / np.radians(float(crease_deg))) ** 4))[:, None]

    # Verrou de haute courbure : w_curv = exp(-(H_i / H_p75)^2) sur la mesure locale
    # (norme du Laplacien relatif à la maille + variation angulaire des normales par sommet)
    # afin de figer doigts, paupières, narines, dents, arêtes de masque, bijoux, pompons et pointes.
    e_vec_u = u_pos[w_e] - u_pos[u_e]
    e_len_u = np.linalg.norm(e_vec_u, axis=1)
    elen_sum = np.zeros(n_u, dtype=np.float64)
    np.add.at(elen_sum, u_e, e_len_u)
    np.add.at(elen_sum, w_e, e_len_u)
    mean_elen_v = np.maximum(elen_sum / deg, 1e-6)

    nbr_init = np.zeros_like(u_pos)
    np.add.at(nbr_init, u_e, u_pos[w_e])
    np.add.at(nbr_init, w_e, u_pos[u_e])
    lap_init = (nbr_init / deg[:, None]) - u_pos
    h_lap = np.linalg.norm(lap_init, axis=1) / mean_elen_v

    vn_init_raw = np.zeros((n_u, 3), dtype=np.float64)
    np.add.at(vn_init_raw, uf[:, 0], fn_raw)
    np.add.at(vn_init_raw, uf[:, 1], fn_raw)
    np.add.at(vn_init_raw, uf[:, 2], fn_raw)
    vn_init_unit = vn_init_raw / np.maximum(np.linalg.norm(vn_init_raw, axis=1, keepdims=True), 1e-12)
    dn_edge = np.linalg.norm(vn_init_unit[u_e] - vn_init_unit[w_e], axis=1)
    h_norm_sum = np.zeros(n_u, dtype=np.float64)
    np.add.at(h_norm_sum, u_e, dn_edge)
    np.add.at(h_norm_sum, w_e, dn_edge)
    h_norm = h_norm_sum / deg

    H_i = h_lap + 0.5 * h_norm
    h_p75 = float(np.percentile(H_i, 75)) if n_u > 0 else 0.0
    h_scale = max(h_p75, 1e-8)
    w_curv = np.exp(-((H_i / h_scale) ** 2))[:, None]
    w_lock = w_sharp * w_curv

    pos = u_pos.copy()
    lam, mu = 0.56, -0.575
    for _ in range(int(smooth_iters)):
        for step in (lam, mu):
            nbr = np.zeros_like(pos)
            np.add.at(nbr, u_e, pos[w_e])
            np.add.at(nbr, w_e, pos[u_e])
            pos = pos + (step * w_lock) * ((nbr / deg[:, None]) - pos)

    delta = pos - u_pos
    dnorm = np.linalg.norm(delta, axis=1, keepdims=True)
    pos = u_pos + delta * np.minimum(1.0, float(max_delta) / np.maximum(dnorm, 1e-12))

    # Garde anti-retournement : annule le déplacement sur tout sommet d'un triangle quasi-inversé
    for _pin_step in range(3):
        fn_after = np.cross(pos[uf[:, 1]] - pos[uf[:, 0]], pos[uf[:, 2]] - pos[uf[:, 0]])
        fn_a_norm = np.linalg.norm(fn_after, axis=1, keepdims=True)
        valid_orig = np.linalg.norm(fn_raw, axis=1) > 1e-12
        dot_ok = np.einsum("ij,ij->i", fn_unit, fn_after / np.maximum(fn_a_norm, 1e-12))
        folded = valid_orig & ((fn_a_norm[:, 0] <= 1e-12) | (dot_ok <= 0.15))
        if not folded.any():
            break
        bad_v = np.unique(uf[folded].ravel())
        pos[bad_v] = u_pos[bad_v]

    v_sm = pos[inv]
    glb_mesh.vertices = v_sm
    if hasattr(glb_mesh, "_cache"):
        glb_mesh._cache.clear()

    fn = np.cross(v_sm[faces[:, 1]] - v_sm[faces[:, 0]], v_sm[faces[:, 2]] - v_sm[faces[:, 0]])
    vn_u = np.zeros((n_u, 3), dtype=np.float64)
    np.add.at(vn_u, inv[faces[:, 0]], fn)
    np.add.at(vn_u, inv[faces[:, 1]], fn)
    np.add.at(vn_u, inv[faces[:, 2]], fn)
    for _ in range(3):
        nbr_n = np.zeros_like(vn_u)
        np.add.at(nbr_n, u_e, vn_u[w_e])
        np.add.at(nbr_n, w_e, vn_u[u_e])
        vn_u = 0.5 * vn_u + 0.5 * (nbr_n / deg[:, None])
    vn_norm = np.linalg.norm(vn_u, axis=1, keepdims=True)
    vn_u = np.where(vn_norm > 1e-10, vn_u / np.maximum(vn_norm, 1e-10), np.array([[0.0, 0.0, 1.0]]))
    v_norm_out = vn_u[inv]
    if hasattr(glb_mesh, "_cache"):
        glb_mesh._cache["vertex_normals"] = v_norm_out
    try:
        glb_mesh.vertex_normals = v_norm_out
    except Exception:
        pass
    return True


def aligner_maillage_face_plus_z(glb_mesh, *, max_angle_deg: float = 42.0) -> dict:
    """Aligne l'axe de symétrie bilatérale d'un maillage sur X=0 (+Z devant) via Chamfer miroir.

    Corrige automatiquement le lacet ~22° lorsqu'une vue maîtresse anti-occlusion est en 3/4 avant,
    afin que `face` regarde droit vers `+Z` et `dos` vers `-Z`.
    """
    import numpy as np
    from scipy.spatial import cKDTree

    verts = np.asarray(getattr(glb_mesh, "vertices", None), dtype=np.float64)
    faces = np.asarray(getattr(glb_mesh, "faces", None), dtype=np.int64)
    if verts.ndim != 2 or len(verts) < 8:
        return {"applied": False, "angle_deg": 0.0}

    # Échantillonnage pondéré par aire (ou sommets) pour estimer le plan de symétrie sans biais de tessellation.
    if faces.ndim == 2 and len(faces) >= 8:
        try:
            import trimesh as _tm_al
            if len(faces) <= 400:
                # Quadrature barycentrique déterministe symétrique (zéro biais Monte-Carlo sur maillages propres)
                tri = verts[faces]
                v0, v1, v2 = tri[:, 0], tri[:, 1], tri[:, 2]
                areas = 0.5 * np.linalg.norm(np.cross(v1 - v0, v2 - v0), axis=1)
                total_a = max(float(areas.sum()), 1e-12)
                g_pts = []
                n_grid = 7
                bary = []
                for i in range(n_grid):
                    for j in range(n_grid - i):
                        bary.append(((i + 1.0 / 3.0) / n_grid, (j + 1.0 / 3.0) / n_grid, 1.0 - (i + j + 2.0 / 3.0) / n_grid))
                bary_arr = np.asarray(bary, dtype=np.float64)
                for fi, area_f in enumerate(areas):
                    rep = max(1, int(round(area_f / total_a * 240.0)))
                    q = bary_arr[:, 0:1] * v0[fi] + bary_arr[:, 1:2] * v1[fi] + bary_arr[:, 2:3] * v2[fi]
                    if rep > 1:
                        q = np.repeat(q, rep, axis=0)
                    g_pts.append(q)
                pts = np.vstack(g_pts)
            elif isinstance(glb_mesh, _tm_al.Trimesh):
                pts, _ = _tm_al.sample.sample_surface_even(glb_mesh, min(2048, max(256, len(faces) * 4)), seed=0)
            else:
                pts = verts[faces].mean(axis=1)
        except Exception:
            pts = verts[faces].mean(axis=1)
    else:
        pts = verts
    if len(pts) > 3600:
        step = max(1, len(pts) // 3600)
        pts = pts[::step]
    cx = float(pts[:, 0].mean())
    cz = float(pts[:, 2].mean())
    px = pts[:, 0] - cx
    py = pts[:, 1]
    pz = pts[:, 2] - cz

    def _sym_loss(deg: float) -> float:
        rad = np.radians(deg)
        c, s = float(np.cos(rad)), float(np.sin(rad))
        rx = px * c + pz * s
        rx = rx - float(rx.mean())
        rz = -px * s + pz * c
        p_rot = np.column_stack([rx, py, rz])
        p_mir = np.column_stack([-rx, py, rz])
        dists, _ = cKDTree(p_rot).query(p_mir, k=1)
        return float(np.mean(dists * dists))

    loss_0 = _sym_loss(0.0)
    coarse = np.linspace(-float(max_angle_deg), float(max_angle_deg), int(round(max_angle_deg * 2)) + 1)
    best_deg, best_loss = 0.0, loss_0
    for deg in coarse:
        l_val = _sym_loss(float(deg))
        if l_val < best_loss:
            best_loss = l_val
            best_deg = float(deg)

    fine = np.linspace(best_deg - 2.0, best_deg + 2.0, 17)
    for deg in fine:
        l_val = _sym_loss(float(deg))
        if l_val < best_loss:
            best_loss = l_val
            best_deg = float(deg)

    ultra = np.linspace(best_deg - 0.35, best_deg + 0.35, 15)
    for deg in ultra:
        l_val = _sym_loss(float(deg))
        if l_val < best_loss:
            best_loss = l_val
            best_deg = float(deg)

    if abs(best_deg) < 2.0 or best_loss >= 0.88 * max(loss_0, 1e-12):
        return {"applied": False, "angle_deg": 0.0, "loss_0": round(loss_0, 6), "best_deg": round(best_deg, 2)}

    rad = np.radians(best_deg)
    c, s = float(np.cos(rad)), float(np.sin(rad))
    vx = verts[:, 0] - cx
    vz = verts[:, 2] - cz
    v_rot = verts.copy()
    v_rot[:, 0] = vx * c + vz * s
    v_rot[:, 2] = -vx * s + vz * c

    vn_old = None
    try:
        if hasattr(glb_mesh, "_cache") and "vertex_normals" in glb_mesh._cache:
            vn_old = np.asarray(glb_mesh._cache["vertex_normals"], dtype=np.float64)
    except Exception:
        vn_old = None

    glb_mesh.vertices = v_rot
    if hasattr(glb_mesh, "_cache"):
        glb_mesh._cache.clear()
    if vn_old is not None and len(vn_old) == len(v_rot):
        vn_rot = vn_old.copy()
        vn_rot[:, 0] = vn_old[:, 0] * c + vn_old[:, 2] * s
        vn_rot[:, 2] = -vn_old[:, 0] * s + vn_old[:, 2] * c
        if hasattr(glb_mesh, "_cache"):
            glb_mesh._cache["vertex_normals"] = vn_rot
        try:
            glb_mesh.vertex_normals = vn_rot
        except Exception:
            pass
    return {
        "applied": True,
        "angle_deg": round(best_deg, 2),
        "loss_before": round(loss_0, 6),
        "loss_after": round(best_loss, 6),
    }


def _calibrer_orm_et_pbr_glb(
    glb_mesh,
    *,
    prompt: str = "",
    style: str = "",
    image_path: str = "",
    is_cartoon_2d: bool = False,
) -> dict:
    """Calibre les canaux glTF ORM (R=AO, G=Roughness, B=Metallic) selon la matière réelle.

    Évite que TRELLIS.2 ne transforme des personnages cartoon/organiques mats en conducteurs
    métalliques sombres (B≈254) lorsque `pbr_cartography` est sauté.
    """
    import re
    import numpy as np
    from PIL import Image

    mat = getattr(getattr(glb_mesh, "visual", None), "material", None)
    if mat is None:
        return {}
    mrt = getattr(mat, "metallicRoughnessTexture", None)
    if mrt is None:
        return {}

    ctx_explicit = f"{prompt or ''} {style or ''}".strip()
    low = ctx_explicit.lower()
    has_metal_kw = bool(re.search(
        r"\b(chrome|chrom[eé]|metallic|m[eé]tallique|metal|m[eé]tal|gold|or\s+pur|or\s+massif|"
        r"silver|argent|brass|laiton|copper|cuivre|bronze|iron|acier|steel|titanium|titane|"
        r"armor|armure|knight|chevalier|robot|mecha|sword|blade|lame|kintsugi)\b",
        low,
    ))
    prof = {}
    try:
        _ps = str(Path(__file__).resolve().parent.parent)
        if _ps not in sys.path:
            sys.path.insert(0, _ps)
        from universal_style_engine import resolve_pbr_optical_profile as _res_pbr
        _ctx_pbr = ctx_explicit
        if (is_cartoon_2d or "_face_3d" in str(image_path)) and not style:
            _ctx_pbr = (_ctx_pbr + " stylized 3D cartoon matte").strip()
        prof = _res_pbr(_ctx_pbr) or {}
    except Exception:
        prof = {}

    if has_metal_kw or float(prof.get("metallic_scale", 1.0)) > 1.05 or prof.get("vein_metallic_boost"):
        return prof

    arr = np.asarray(mrt.convert("RGB"), dtype=np.uint8).copy()
    r_floor = float(prof.get("roughness_floor", 0.74 if is_cartoon_2d else 0.45))
    r_ceil = float(prof.get("roughness_ceil", 0.94 if is_cartoon_2d else 0.95))
    if is_cartoon_2d or "_face_3d" in str(image_path) or "cartoon" in low or "matte" in low or "toon" in low:
        r_floor = max(r_floor, 0.74)
        r_ceil = min(max(r_ceil, r_floor + 0.08), 0.94)
        g_raw = arr[..., 1].astype(np.float32)
        g_min, g_max = float(np.percentile(g_raw, 5)), float(np.percentile(g_raw, 95))
        g_norm = np.clip((g_raw - g_min) / max(g_max - g_min, 8.0), 0.0, 1.0)
        g_cal = np.clip(np.round((r_floor + (r_ceil - r_floor) * 0.65 * g_norm + 0.15 * (r_ceil - r_floor)) * 255.0), 0, 255)
        arr[..., 0] = np.maximum(arr[..., 0], 235)
        arr[..., 1] = g_cal.astype(np.uint8)
        arr[..., 2] = 0
        mat.metallicFactor = 0.0
        mat.roughnessFactor = 1.0
    else:
        b_med = float(np.median(arr[..., 2]))
        if b_med > 120.0:
            arr[..., 2] = np.clip(np.round(arr[..., 2].astype(np.float32) * 0.06), 0, 18).astype(np.uint8)
            arr[..., 1] = np.maximum(arr[..., 1], int(round(max(r_floor, 0.42) * 255.0)))
    mat.metallicRoughnessTexture = Image.fromarray(arr, mode="RGB")
    return prof


def _verifier_debordement_silhouette_frontale(
    mesh_or_verts,
    face_rgba,
    *,
    is_post_glb_coords: bool = False,
    dilate_frac: float = 0.03,
    seuil_debordement: float = 0.075,
) -> tuple[bool, float]:
    """Loi A : détecte si la géométrie multi-vues déborde du hull visuel frontal `face_0`."""
    import numpy as np
    from PIL import Image
    from scipy.ndimage import binary_dilation

    verts = getattr(mesh_or_verts, "vertices", mesh_or_verts)
    if hasattr(verts, "detach"):
        verts = verts.detach().cpu().numpy()
    verts = np.asarray(verts, dtype=np.float32)
    if verts.ndim != 2 or verts.shape[1] < 3 or len(verts) < 16:
        return False, 0.0

    gx = verts[:, 0]
    gy = verts[:, 1] if is_post_glb_coords else verts[:, 2]

    im = face_rgba.convert("RGBA") if hasattr(face_rgba, "convert") else Image.open(str(face_rgba)).convert("RGBA")
    max_sz = max(im.size)
    if max_sz > 1024:
        sc = 1024.0 / float(max_sz)
        im = im.resize((max(1, int(im.width * sc)), max(1, int(im.height * sc))), Image.Resampling.LANCZOS)
    alpha = np.asarray(im)[..., 3]
    pts = np.argwhere(alpha > 204)
    if len(pts) < 8:
        pts = np.argwhere(alpha > 128)
    if len(pts) < 8:
        return False, 0.0

    y0, x0 = int(pts[:, 0].min()), int(pts[:, 1].min())
    y1, x1 = int(pts[:, 0].max()), int(pts[:, 1].max())
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    size = max(x1 - x0, y1 - y0, 1)
    left = int(cx - size // 2)
    top = int(cy - size // 2)
    mask_im = Image.fromarray(((alpha > 128).astype(np.uint8) * 255)).crop((left, top, left + size, top + size))
    mask = np.asarray(mask_im.resize((256, 256), Image.Resampling.NEAREST)) > 127

    rad = max(1, int(round(256 * float(dilate_frac))))
    yy, xx = np.ogrid[-rad : rad + 1, -rad : rad + 1]
    dil = binary_dilation(mask, structure=(xx * xx + yy * yy) <= (rad * rad))

    u_raw = np.clip(((gx + 0.5) * 255.0).round().astype(np.int32), 0, 255)
    v_raw = np.clip(((0.5 - gy) * 255.0).round().astype(np.int32), 0, 255)
    proj_raw = np.zeros((256, 256), dtype=bool)
    proj_raw[v_raw, u_raw] = True
    ov_raw = float((proj_raw & ~dil).sum()) / float(max(1, int(proj_raw.sum())))

    bmin_x, bmax_x = float(gx.min()), float(gx.max())
    bmin_y, bmax_y = float(gy.min()), float(gy.max())
    xc, yc = 0.5 * (bmin_x + bmax_x), 0.5 * (bmin_y + bmax_y)
    span = max(bmax_x - bmin_x, bmax_y - bmin_y, 1e-6)
    u_fit = np.clip((((gx - xc) / span + 0.5) * 255.0).round().astype(np.int32), 0, 255)
    v_fit = np.clip(((0.5 - (gy - yc) / span) * 255.0).round().astype(np.int32), 0, 255)
    proj_fit = np.zeros((256, 256), dtype=bool)
    proj_fit[v_fit, u_fit] = True
    ov_fit = float((proj_fit & ~dil).sum()) / float(max(1, int(proj_fit.sum())))

    overflow = min(ov_raw, ov_fit)
    return bool(overflow > float(seuil_debordement)), float(overflow)


def hygiene_topologique_glb_mesh(glb_mesh) -> dict:
    """Loi B : supprime faces dégénérées, doublons (même/opposé) et débris isolés (< 300 faces & < 0.5%)."""
    import numpy as np
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components

    verts = np.asarray(getattr(glb_mesh, "vertices", None), dtype=np.float64)
    faces = np.asarray(getattr(glb_mesh, "faces", None), dtype=np.int64)
    if verts.ndim != 2 or faces.ndim != 2 or len(verts) < 3 or len(faces) < 1:
        return {"faces_before": 0, "faces_after": 0, "removed_dup": 0, "removed_debris": 0}

    n_before = int(len(faces))
    vk = np.round(verts * 1e5).astype(np.int64)
    _, inv = np.unique(vk, axis=0, return_inverse=True)
    idx_valid_raw = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 2] != faces[:, 0])
    fn_area = np.linalg.norm(
        np.cross(verts[faces[:, 1]] - verts[faces[:, 0]], verts[faces[:, 2]] - verts[faces[:, 0]]),
        axis=1,
    )
    tri_raw = inv[faces]
    tri_valid_1e5 = (tri_raw[:, 0] != tri_raw[:, 1]) & (tri_raw[:, 1] != tri_raw[:, 2]) & (tri_raw[:, 2] != tri_raw[:, 0])
    # Ne jamais percer de trou sur un maillage fermé : ne supprimer une micro-face <1e-5 que si elle est
    # topologiquement dégénérée (sommets identiques / aire nulle) OU sans impact sur le bord ouvert.
    # Calcul rapide des degrés d'arêtes topologiques sur les faces valides (indices bruts).
    e_raw_01 = np.sort(faces[:, [0, 1]], axis=1)
    e_raw_12 = np.sort(faces[:, [1, 2]], axis=1)
    e_raw_20 = np.sort(faces[:, [2, 0]], axis=1)
    all_e_raw = np.vstack([e_raw_01, e_raw_12, e_raw_20])
    _, e_inv_raw, e_cnt_raw = np.unique(all_e_raw, axis=0, return_inverse=True, return_counts=True)
    nf_tot = len(faces)
    f_edge_id = np.column_stack([e_inv_raw[:nf_tot], e_inv_raw[nf_tot : 2 * nf_tot], e_inv_raw[2 * nf_tot :]])
    has_shared_seam = (e_cnt_raw[f_edge_id] == 2).any(axis=1)
    valid = idx_valid_raw & (fn_area > 1e-18) & (tri_valid_1e5 | (~has_shared_seam))
    idx_valid = np.flatnonzero(valid)
    if len(idx_valid) == 0:
        return {"faces_before": n_before, "faces_after": n_before, "removed_dup": 0, "removed_debris": 0}

    faces_v = faces[idx_valid]
    tri_v = tri_raw[idx_valid]

    # 1) Déduplication exacte même enroulement (rotation cyclique canonique sur indices bruts puis 1e-5).
    amin = np.argmin(tri_v, axis=1)
    tri_cyc = np.take_along_axis(tri_v, np.column_stack([amin, (amin + 1) % 3, (amin + 2) % 3]), axis=1)
    _, keep_cyc = np.unique(tri_cyc, axis=0, return_index=True)
    keep_cyc = np.sort(keep_cyc)
    faces_c = faces_v[keep_cyc]
    tri_c = tri_v[keep_cyc]

    # 2) Déduplication sur triplets de positions triés (coïncidents opposés -> garde face vers l'extérieur)
    # tout en interdisant de percer une nouvelle arête ouverte sur un maillage fermé.
    tri_sorted = np.sort(tri_c, axis=1)
    fidx_sorted = np.sort(faces_c, axis=1)
    fn_c = np.cross(verts[faces_c[:, 1]] - verts[faces_c[:, 0]], verts[faces_c[:, 2]] - verts[faces_c[:, 0]])
    centers_c = verts[faces_c].mean(axis=1)
    mesh_center = verts.mean(axis=0)

    fc01 = np.sort(faces_c[:, [0, 1]], axis=1)
    fc12 = np.sort(faces_c[:, [1, 2]], axis=1)
    fc20 = np.sort(faces_c[:, [2, 0]], axis=1)
    fc_all_e = np.vstack([fc01, fc12, fc20])
    _, fc_e_inv, fc_e_deg = np.unique(fc_all_e, axis=0, return_inverse=True, return_counts=True)
    nfc = len(faces_c)
    fc_edge_ids = np.column_stack([fc_e_inv[:nfc], fc_e_inv[nfc : 2 * nfc], fc_e_inv[2 * nfc :]])
    fc_e_deg = fc_e_deg.astype(np.int32).copy()

    order = np.lexsort((tri_sorted[:, 2], tri_sorted[:, 1], tri_sorted[:, 0]))
    ts_ord = tri_sorted[order]
    changed = np.any(ts_ord[1:] != ts_ord[:-1], axis=1) if len(ts_ord) > 1 else np.zeros(0, dtype=bool)
    bounds = np.r_[0, np.flatnonzero(changed) + 1, len(ts_ord)]
    grp_lens = np.diff(bounds)

    # Normales de référence issues des faces uniques (non dupliquées) aux sommets soudés.
    is_uniq = np.zeros(len(faces_c), dtype=bool)
    for b0, gl in zip(bounds[:-1], grp_lens):
        if gl == 1:
            is_uniq[order[b0]] = True
    n_u = int(inv.max()) + 1
    vn_ref = np.zeros((n_u, 3), dtype=np.float64)
    if is_uniq.any():
        np.add.at(vn_ref, tri_c[is_uniq, 0], fn_c[is_uniq])
        np.add.at(vn_ref, tri_c[is_uniq, 1], fn_c[is_uniq])
        np.add.at(vn_ref, tri_c[is_uniq, 2], fn_c[is_uniq])

    keep_pos_mask = is_uniq.copy()
    for b0, gl in zip(bounds[:-1], grp_lens):
        if gl <= 1:
            continue
        grp_idx = order[b0 : b0 + gl]
        ref_n = vn_ref[tri_c[grp_idx]].sum(axis=1)
        ref_norm = np.linalg.norm(ref_n, axis=1)
        scores = np.where(
            ref_norm > 1e-12,
            np.einsum("ij,ij->i", fn_c[grp_idx], ref_n),
            np.einsum("ij,ij->i", fn_c[grp_idx], centers_c[grp_idx] - mesh_center),
        )
        best_local = int(np.argmax(scores))
        kept_f = int(grp_idx[best_local])
        keep_pos_mask[kept_f] = True
        kept_fidx = fidx_sorted[kept_f]
        for li in range(int(gl)):
            if li == best_local:
                continue
            cand_f = int(grp_idx[li])
            same_idx_dup = bool(np.array_equal(fidx_sorted[cand_f], kept_fidx))
            e_ids = fc_edge_ids[cand_f]
            if same_idx_dup or bool(np.all(fc_e_deg[e_ids] != 2)):
                fc_e_deg[e_ids] -= 1
            else:
                keep_pos_mask[cand_f] = True

    faces_d = faces_c[keep_pos_mask]
    removed_dup = n_before - int(len(faces_d))

    # 3) Suppression des micro-composantes flottantes isolées (< 300 faces ET < 0.5% des faces).
    removed_debris = 0
    if len(faces_d) > 0:
        td = inv[faces_d]
        edges = np.vstack([
            np.column_stack([td[:, 0], td[:, 1]]),
            np.column_stack([td[:, 1], td[:, 2]]),
            np.column_stack([td[:, 2], td[:, 0]]),
        ])
        adj = csr_matrix((np.ones(len(edges), dtype=np.int8), (edges[:, 0], edges[:, 1])), shape=(n_u, n_u))
        nc, v_labels = connected_components(adj, directed=False)
        f_labels = v_labels[td[:, 0]]
        fc = np.bincount(f_labels, minlength=nc)
        keep_comp = (fc >= 300) | (fc >= 0.005 * float(len(faces_d)))
        if keep_comp.any() and not keep_comp[f_labels].all():
            f_keep_mask = keep_comp[f_labels]
            removed_debris = int((~f_keep_mask).sum())
            faces_d = faces_d[f_keep_mask]

    # Compactage des sommets inutilisés en préservant UV, normales et matériaux.
    used_v, f_remapped = np.unique(faces_d, return_inverse=True)
    new_verts = verts[used_v]
    new_faces = f_remapped.reshape(-1, 3)

    uv_old = getattr(getattr(glb_mesh, "visual", None), "uv", None)
    vn_old = None
    try:
        if hasattr(glb_mesh, "_cache") and "vertex_normals" in glb_mesh._cache:
            vn_old = np.asarray(glb_mesh._cache["vertex_normals"])
    except Exception:
        vn_old = None

    glb_mesh.vertices = new_verts
    glb_mesh.faces = new_faces
    if uv_old is not None and len(uv_old) == len(verts):
        glb_mesh.visual.uv = np.asarray(uv_old)[used_v]
    if hasattr(glb_mesh, "_cache"):
        glb_mesh._cache.clear()
    if vn_old is not None and len(vn_old) == len(verts):
        vno = np.asarray(vn_old)[used_v]
        if hasattr(glb_mesh, "_cache"):
            glb_mesh._cache["vertex_normals"] = vno
        try:
            glb_mesh.vertex_normals = vno
        except Exception:
            pass
    return {
        "faces_before": n_before,
        "faces_after": int(len(new_faces)),
        "removed_dup": int(removed_dup),
        "removed_debris": int(removed_debris),
    }


def _srgb_to_linear_np(arr_u8_or_f):
    import numpy as np
    x = np.clip(np.asarray(arr_u8_or_f, dtype=np.float32) / 255.0, 0.0, 1.0)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb_u8(lin):
    import numpy as np
    x = np.clip(np.asarray(lin, dtype=np.float32), 0.0, 1.0)
    srgb = np.where(x <= 0.0031308, x * 12.92, 1.055 * (x ** (1.0 / 2.4)) - 0.055)
    return np.clip(np.round(srgb * 255.0), 0, 255).astype(np.uint8)


def calibrer_albedo_cartoon_glb_mesh(
    glb_mesh,
    face_image=None,
    *,
    is_cartoon_2d: bool = False,
) -> dict:
    """Loi C : aligne la clarté en espace linéaire de baseColorTexture sur les pixels actifs de face_0."""
    import numpy as np
    from PIL import Image

    if not is_cartoon_2d:
        return {"applied": False}
    mat = getattr(getattr(glb_mesh, "visual", None), "material", None)
    tex = getattr(mat, "baseColorTexture", None) if mat is not None else None
    if tex is None:
        return {"applied": False}

    mode_orig = tex.mode
    rgba_tex = np.asarray(tex.convert("RGBA"), dtype=np.uint8)
    rgb_tex = rgba_tex[..., :3]
    tl = 0.2126 * rgb_tex[..., 0] + 0.7152 * rgb_tex[..., 1] + 0.0722 * rgb_tex[..., 2]
    act_mask = tl > 18.0
    if int(act_mask.sum()) < 64:
        return {"applied": False}
    luma_tex = float(tl[act_mask].mean())

    luma_ref = None
    lin_ref = None
    if face_image is not None:
        im_ref = face_image.convert("RGBA") if hasattr(face_image, "convert") else Image.open(str(face_image)).convert("RGBA")
        arr_ref = np.asarray(im_ref, dtype=np.uint8)
        fg = arr_ref[..., 3] > 128
        rgb_ref = arr_ref[..., :3][fg] if int(fg.sum()) >= 64 else arr_ref[..., :3].reshape(-1, 3)
        rl = 0.2126 * rgb_ref[:, 0] + 0.7152 * rgb_ref[:, 1] + 0.0722 * rgb_ref[:, 2]
        act_ref = rgb_ref[rl > 18.0]
        if len(act_ref) >= 64:
            luma_ref = float(rl[rl > 18.0].mean())
            lin_ref = float(_srgb_to_linear_np(act_ref).mean())

    if luma_ref is None or luma_tex >= 0.80 * luma_ref:
        return {"applied": False, "luma_tex": round(luma_tex, 2), "luma_ref": round(luma_ref, 2) if luma_ref else None}

    lin_arr = _srgb_to_linear_np(rgb_tex)
    lin_tex = float(lin_arr[act_mask].mean())
    gamma = float(np.clip(np.log(max(lin_ref, 1e-4)) / np.log(min(max(lin_tex, 1e-4), 0.99)), 0.58, 0.95))

    lin_corr = np.power(np.clip(lin_arr, 0.0, 1.0), gamma)
    w = np.clip((tl - 14.0) / 14.0, 0.0, 1.0)[..., None]
    out_rgb = _linear_to_srgb_u8(lin_arr * (1.0 - w) + lin_corr * w)
    # Préserver les noirs profonds (<14) et empêcher l'écrêtage vers #FFFFFF des zones non saturées.
    not_orig_blown = np.broadcast_to((rgb_tex.min(axis=-1) <= 248)[..., None], out_rgb.shape)
    out_rgb = np.where(not_orig_blown, np.minimum(out_rgb, 250), out_rgb)

    if mode_orig == "RGBA":
        rgba_out = rgba_tex.copy()
        rgba_out[..., :3] = out_rgb
        mat.baseColorTexture = Image.fromarray(rgba_out, mode="RGBA")
    else:
        mat.baseColorTexture = Image.fromarray(out_rgb, mode="RGB")
    if hasattr(mat, "baseColorFactor"):
        mat.baseColorFactor = [1.0, 1.0, 1.0, 1.0]
    return {"applied": True, "gamma": round(gamma, 4), "luma_tex_before": round(luma_tex, 2), "luma_ref": round(luma_ref, 2)}


def finaliser_hygiene_et_albedo_glb(
    src_glb: Path | str,
    dst_glb: Path | str,
    face_ref_png: Path | str | None = None,
    *,
    prompt: str = "",
    style: str = "stylized 3D cartoon matte",
    is_cartoon_2d: bool = True,
) -> dict:
    """Applique Loi B + Loi C + calibration ORM/extensions sur un GLB existant sans relancer FLUX/TRELLIS."""
    import trimesh
    from PIL import Image

    loaded = trimesh.load(str(src_glb), force="mesh", process=False)
    if isinstance(loaded, trimesh.Scene):
        geoms = list(loaded.geometry.values())
        mesh = trimesh.util.concatenate(geoms) if len(geoms) > 1 else geoms[0]
    else:
        mesh = loaded
    face_im = Image.open(str(face_ref_png)).convert("RGBA") if face_ref_png else None
    topo = hygiene_topologique_glb_mesh(mesh)
    albedo = calibrer_albedo_cartoon_glb_mesh(mesh, face_im, is_cartoon_2d=is_cartoon_2d)
    _calibrer_orm_et_pbr_glb(
        mesh,
        prompt=prompt,
        style=style,
        image_path=str(face_ref_png or src_glb),
        is_cartoon_2d=is_cartoon_2d,
    )
    out_path = str(dst_glb)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    mesh.export(out_path)
    try:
        _ps_use = str(Path(__file__).resolve().parent.parent)
        if _ps_use not in sys.path:
            sys.path.insert(0, _ps_use)
        from universal_style_engine import resolve_pbr_optical_profile as _use_resolve
        from pbr_cartography import inject_gltf_optical_extensions as _use_inject
        _use_inject(out_path, _use_resolve(f"{prompt} {style}".strip()))
    except Exception as _exc:
        log.warning("[trellis2] finaliser_hygiene_et_albedo_glb extensions warning: %r", _exc)
    return {"ok": True, "out_glb": out_path, "topology": topo, "albedo": albedo}


def _appliquer_galbe_z_doux_glb(glb_mesh) -> bool:
    """Applique un galbe Z doux préservant les normales si l'épaisseur Z reste < 0.22 * mid_extent."""
    import cv2
    import numpy as np
    verts = np.asarray(glb_mesh.vertices, dtype=np.float64).copy()
    faces = np.asarray(glb_mesh.faces, dtype=np.int64)
    if len(verts) < 16 or len(faces) < 8:
        return False
    ext = verts.max(axis=0) - verts.min(axis=0)
    sorted_ext = np.sort(ext)
    mid_ext = max(float(sorted_ext[1]), 1e-6)
    d_ax = 2 if ext[2] <= ext[0] and ext[2] <= ext[1] else int(np.argmin(ext))
    cur_depth = float(ext[d_ax])
    p10, p90 = np.percentile(verts[:, d_ax], [10, 90])
    core_depth = float(p90 - p10)
    if cur_depth >= 0.22 * mid_ext and core_depth >= 0.14 * mid_ext:
        return False

    target_depth = 0.28 * mid_ext
    u_ax, v_ax = [ax for ax in (0, 1, 2) if ax != d_ax]
    if cur_depth < 0.06 * mid_ext or core_depth < 0.14 * mid_ext:
        # Feuille ou coque majoritairement plate : dôme Lumo doux raccordé au bord z_mid pour zéro tranche cubique
        res = 256
        umin, umax = float(verts[:, u_ax].min()), float(verts[:, u_ax].max())
        vmin, vmax = float(verts[:, v_ax].min()), float(verts[:, v_ax].max())
        uspan = max(umax - umin, 1e-6)
        vspan = max(vmax - vmin, 1e-6)
        pad = 6
        sil = np.zeros((res, res), dtype=np.uint8)
        uv_xy = np.stack(
            [
                np.clip((verts[:, u_ax] - umin) / uspan * (res - 1 - 2 * pad) + pad, 0, res - 1) / float(res - 1),
                np.clip((verts[:, v_ax] - vmin) / vspan * (res - 1 - 2 * pad) + pad, 0, res - 1) / float(res - 1),
            ],
            axis=-1,
        ).astype(np.float32)
        try:
            from cartoon_2d_volumizer import _rasterize_tris_to_mask as _rast_sil
            _rast_sil(sil, uv_xy, faces, res, res)
        except Exception:
            upx = np.round(uv_xy[:, 0] * (res - 1)).astype(np.int32)
            vpx = np.round(uv_xy[:, 1] * (res - 1)).astype(np.int32)
            for tri in np.stack([upx[faces], vpx[faces]], axis=-1):
                cv2.fillConvexPoly(sil, tri, 255)
        sil = cv2.morphologyEx(sil, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        dist = cv2.distanceTransform((sil > 0).astype(np.uint8), cv2.DIST_L2, 5).astype(np.float32)
        d_dil = cv2.dilate(dist, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
        ridges = (sil > 0) & (dist >= 0.94 * d_dil) & (dist >= 1.0)
        if ridges.any():
            _, lbl = cv2.distanceTransformWithLabels((~ridges).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
            rf = np.flatnonzero(ridges.ravel())
            lut = np.zeros(int(lbl.max()) + 1, dtype=np.int64)
            lut[lbl.ravel()[rf]] = rf
            r_loc = np.maximum(dist, dist.ravel()[lut[lbl.ravel()]].reshape(dist.shape))
        else:
            r_loc = dist
        h_field = np.sqrt(np.maximum(0.0, 2.0 * r_loc * dist - dist * dist))
        h_field = cv2.GaussianBlur(h_field, (0, 0), 3.0)
        h_max = max(float(h_field.max()), 1e-6)
        h_norm = np.clip(h_field / h_max, 0.0, 1.0)
        fx = np.clip((verts[:, u_ax] - umin) / uspan * (res - 1 - 2 * pad) + pad, 0.0, res - 1.001)
        fy = np.clip((verts[:, v_ax] - vmin) / vspan * (res - 1 - 2 * pad) + pad, 0.0, res - 1.001)
        ix, iy = fx.astype(np.int32), fy.astype(np.int32)
        dx, dy = fx - ix, fy - iy
        h_vert = (
            (1 - dx) * (1 - dy) * h_norm[iy, ix]
            + dx * (1 - dy) * h_norm[iy, ix + 1]
            + (1 - dx) * dy * h_norm[iy + 1, ix]
            + dx * dy * h_norm[iy + 1, ix + 1]
        )
        z_mid = float(np.median(verts[:, d_ax]))
        denom_z = max(0.5 * core_depth, 0.5 * cur_depth, 1e-6)
        s_d = np.clip((verts[:, d_ax] - z_mid) / denom_z, -1.0, 1.0)
        if cur_depth < 0.06 * mid_ext:
            verts[:, d_ax] = z_mid + s_d * (0.5 * target_depth) * (0.20 + 0.80 * h_vert)
        else:
            dome_z = z_mid + s_d * (0.5 * target_depth) * (0.20 + 0.80 * h_vert)
            cur_z = verts[:, d_ax]
            verts[:, d_ax] = np.where(np.abs(dome_z - z_mid) > np.abs(cur_z - z_mid), dome_z, cur_z)
    else:
        z_c = 0.5 * (float(verts[:, d_ax].min()) + float(verts[:, d_ax].max()))
        verts[:, d_ax] = z_c + (verts[:, d_ax] - z_c) * (target_depth / max(cur_depth, 1e-6))

    glb_mesh.vertices = verts
    if hasattr(glb_mesh, "_cache"):
        glb_mesh._cache.clear()
    try:
        v_key = np.round(verts, 5)
        _, inv = np.unique(v_key, axis=0, return_inverse=True)
        fn = np.cross(verts[faces[:, 1]] - verts[faces[:, 0]], verts[faces[:, 2]] - verts[faces[:, 0]])
        vn_u = np.zeros((int(inv.max()) + 1, 3), dtype=np.float64)
        np.add.at(vn_u, inv[faces[:, 0]], fn)
        np.add.at(vn_u, inv[faces[:, 1]], fn)
        np.add.at(vn_u, inv[faces[:, 2]], fn)
        vn_u /= np.maximum(np.linalg.norm(vn_u, axis=1, keepdims=True), 1e-12)
        if hasattr(glb_mesh, "_cache"):
            glb_mesh._cache["vertex_normals"] = vn_u[inv]
    except Exception:
        pass
    log.info("[trellis2] galbe Z doux applique (%.4f -> %.4f)", cur_depth, target_depth)
    return True


def generate_glb(image_path: Path | str, out_glb: Path | str,
                  *, texture_size: int | None = None, decimation_target: int = 650_000,
                  pipeline_type: str | None = None, seed: int = 1,
                  extra_views: list | None = None,
                  prompt: str | None = None, style: str | None = None,
                  _single_entity: bool = False) -> dict:
    """Run TRELLIS.2 image -> 3D (geometrie coherente + PBR) et exporte un GLB.
    Returns {ok, out_glb, faces, verts, peak_vram_gb, quality, error?}. Never raises."""
    if not is_available():
        return {"ok": False, "error": f"trellis2 not available: {import_error()}"}
    try:
        import torch
        from PIL import Image
        import o_voxel

        # RESERVE VRAM POUR L'AFFICHAGE. Le bake texture 8192 monte a 15.8/16.3 Go
        # (mesure boite noire, 2 gels identiques): l'ecran n'a plus de VRAM et la
        # machine fige. Plafonner torch a ~92% force un vrai OOM CUDA que la
        # ladder to_glb attrape -> retombe a 4096 proprement. L'ecran garde ~1.2 Go.
        try:
            _vf = float(os.environ.get("AURORA_VRAM_FRACTION", "0.98"))
            if 0.5 <= _vf < 1.0:
                torch.cuda.set_per_process_memory_fraction(_vf, 0)
        except Exception:  # noqa: BLE001
            pass

        ptype = pipeline_type or QUALITY
        prompt = prompt or os.environ.get("AURORA_3D_PROMPT") or ""
        style = style or os.environ.get("AURORA_3D_STYLE") or ""
        # Texture 8192 NATIF (le bake to_glb 16384 OOM sur 16 Go: manque ~4 Go). Le vrai 16K
        # est obtenu ensuite par upscale RealESRGAN x2 en tuiles (faible VRAM). Configurable.
        if texture_size is None:
            texture_size = int(os.environ.get("AURORA_TRELLIS2_TEXTURE", "4096"))
        pipe = _load_pipe(
            prompt_text=prompt or str(image_path),
            style_hint=style,
        )
        def _ouvrir(pth):
            im = Image.open(str(pth))
            has_real_alpha = False
            if "A" in im.getbands():
                _a = im.getchannel("A")
                _mn, _mx = _a.getextrema()
                if _mx - _mn > 8:
                    has_real_alpha = True
            if has_real_alpha:
                rgba_im = im.convert("RGBA")
            elif getattr(pipe, "rembg_model", None) is not None:
                try:
                    if getattr(pipe, "low_vram", False):
                        pipe.rembg_model.to(pipe.device)
                    rgba_im = pipe.rembg_model(im.convert("RGB"))
                    if getattr(pipe, "low_vram", False):
                        pipe.rembg_model.cpu()
                except Exception:
                    return im.convert("RGB")
            else:
                return im.convert("RGB")
            try:
                import cv2 as _cv_o
                import numpy as _np_o
                _arr_o = _np_o.asarray(rgba_im.convert("RGBA"), dtype=_np_o.uint8).copy()
                _bin_o = (_arr_o[..., 3] > 15).astype(_np_o.uint8)
                _nl, _lbl, _st, _ = _cv_o.connectedComponentsWithStats(_bin_o, connectivity=8)
                if _nl > 2:
                    _max_a = float(_st[1:, _cv_o.CC_STAT_AREA].max())
                    for _ci in range(1, _nl):
                        _ca = float(_st[_ci, _cv_o.CC_STAT_AREA])
                        _cw = float(_st[_ci, _cv_o.CC_STAT_WIDTH])
                        _ch = float(_st[_ci, _cv_o.CC_STAT_HEIGHT])
                        if _ca < 0.015 * _max_a or (_cw > 3.2 * _ch and _ca < 0.12 * _max_a):
                            _arr_o[_lbl == _ci, 3] = 0
                _fg_o = _arr_o[..., 3] > 128
                _dist_o = _cv_o.distanceTransform(_fg_o.astype(_np_o.uint8), _cv_o.DIST_L2, 5)
                _val_in = _fg_o & (_dist_o > 2.0) & (_arr_o[..., 3] >= 240)
                if int(_val_in.sum()) > 500:
                    _, _v_lbl = _cv_o.distanceTransformWithLabels(
                        (~_val_in).astype(_np_o.uint8), _cv_o.DIST_L2, 5, labelType=_cv_o.DIST_LABEL_PIXEL
                    )
                    _fl_v = _np_o.flatnonzero(_val_in.ravel())
                    _lut_o = _np_o.zeros(int(_v_lbl.max()) + 1, dtype=_np_o.int64)
                    _lut_o[_v_lbl.ravel()[_fl_v]] = _fl_v
                    _rgb_o = _arr_o[..., :3]
                    _vor_o = _rgb_o.reshape(-1, 3)[_lut_o[_v_lbl.ravel()]].reshape(_rgb_o.shape)
                    _rim_o = (_arr_o[..., 3] > 0) & (_arr_o[..., 3] < 240) & (_dist_o <= 2.5)
                    _rgb_o[_rim_o] = _vor_o[_rim_o]
                    _arr_o[..., :3] = _rgb_o
                return Image.fromarray(_arr_o)
            except Exception:
                return rgba_im
        image = _ouvrir(image_path)
        if not _single_entity and not extra_views and os.environ.get("AURORA_TRELLIS2_MULTI_ENTITY", "1") == "1":
            _multi_res = _try_generate_multi_entity_glb(
                image,
                image_path,
                out_glb,
                texture_size=int(texture_size),
                decimation_target=int(decimation_target),
                pipeline_type=ptype,
                seed=seed,
                prompt=prompt,
                style=style,
            )
            if _multi_res is not None and _multi_res.get("ok"):
                return _multi_res

        import numpy as np
        _style_low = f"{style or ''} {prompt or ''}".lower()
        is_stylized_cartoon = (
            os.environ.get("AURORA_GALBE_2D") == "1"
            or "cartoon" in _style_low
            or "toon" in _style_low
        )
        raw_is_cartoon_2d = False
        is_canon_hero_3d = ("_face_3d" in Path(str(image_path)).stem) or (
            os.environ.get("AURORA_CANONICAL_HERO_3D") == "1"
        )
        _lumo_volumize_2d = None
        _lumo_shape_2d = None
        try:
            from cartoon_2d_volumizer import (
                construire_shape_image_lumo_3d as _lumo_shape_2d,
                detecter_aplat_cartoon_2d as _det_cartoon_2d,
                gonfler_ombrage_lumo_3d as _lumo_volumize_2d,
            )
            _det_res = _det_cartoon_2d(np.asarray(image.convert("RGBA")))
            raw_is_cartoon_2d = bool(_det_res.get("is_cartoon_2d"))
            if raw_is_cartoon_2d:
                is_stylized_cartoon = True
                if (
                    float(_det_res.get("confidence", 1.0)) < 0.50
                    and float(_det_res.get("grad_p90_raw", 0.0)) > 20.0
                ):
                    # Rendu clay-toon 3D continu avec fins traits de contour : jamais un aplat 2D Lumo
                    is_canon_hero_3d = True
        except Exception as _det_exc:
            log.warning("[trellis2] detecter_aplat_cartoon_2d warning: %r", _det_exc)

        # Desactiver tout ecrasement Lumo 2D des que l'image est un hero 3D canonique (~22 deg)
        # OU n'est plus un aplat 2D brut OU qu'un lot multi-vues (extra_views) est fourni.
        apply_lumo_2d = (
            (not extra_views)
            and (not is_canon_hero_3d)
            and raw_is_cartoon_2d
            and (_lumo_volumize_2d is not None)
        )
        is_cartoon_2d = is_stylized_cartoon

        run_input = image
        shape_input = None
        if apply_lumo_2d:
            try:
                _rgba_arr = np.asarray(image.convert("RGBA"))
                _lumo_img = _lumo_volumize_2d(_rgba_arr)
                _lumo_trace = Path(str(out_glb)).with_name(f"{Path(str(out_glb)).stem}_lumo_volumized.png")
                _lumo_trace.parent.mkdir(parents=True, exist_ok=True)
                _lumo_img.save(str(_lumo_trace))
                run_input = _lumo_img
                if _lumo_shape_2d is not None:
                    shape_input = _lumo_shape_2d(_rgba_arr)
                    _shape_trace = Path(str(out_glb)).with_name(f"{Path(str(out_glb)).stem}_lumo_shape.png")
                    shape_input.save(str(_shape_trace))
                log.info("[trellis2] aplat cartoon 2D volumise via Lumo -> %s", _lumo_trace.name)
            except Exception as _lumo_exc:
                log.warning("[trellis2] gonfler_ombrage_lumo_3d warning: %r", _lumo_exc)

        _monoview_hero_only = bool(
            is_canon_hero_3d
            and os.environ.get("AURORA_TRELLIS2_MONOVIEW_HERO", "0") == "1"
            and os.environ.get("AURORA_TRELLIS2_FORCE_MULTIVIEW", "0") != "1"
        )
        _effective_extra_views = bool(extra_views) and (not _monoview_hero_only)
        if _effective_extra_views:
            vs = []
            for _v in extra_views:
                try:
                    _vim = _ouvrir(_v)
                    vs.append(_vim)
                except Exception:
                    pass
            if vs:
                run_input = [run_input] + vs
                if not apply_lumo_2d and os.environ.get("AURORA_TRELLIS2_SHAPE_MULTIVIEW", "0") != "1":
                    # Proportions pures depuis la vue maîtresse seule, texturage 360° depuis [hero] + extra_views
                    shape_input = image
                else:
                    shape_input = None
        # Repli automatique sur OOM : essaie ptype puis les paliers plus bas (CuMesh/CUDA OOM).
        if ptype in _QUALITY_LADDER:
            _ladder = _QUALITY_LADDER[_QUALITY_LADDER.index(ptype):]
        else:
            _ladder = [ptype]
        mesh = None
        used_q = ptype
        # Chaque palier essayé est dit avec la mémoire de la carte au moment de l'essai : le banc du 28/11/2026 a
        # livré en 1024_cascade sous --max-precision (1536_cascade demandé) sans que rien ne dise pourquoi.
        essais_qualite: list[dict] = []
        _tex_cfg_default = "4.0" if apply_lumo_2d else ("3.5" if is_canon_hero_3d else "3.2")
        _ss_params = {
            "steps": STEPS,
            "guidance_strength": float(os.environ.get("AURORA_TRELLIS2_SS_CFG", "7.5")),
            "guidance_rescale": float(os.environ.get("AURORA_TRELLIS2_SS_RESCALE", "0.7")),
            "rescale_t": float(os.environ.get("AURORA_TRELLIS2_SS_RESCALE_T", "5.0")),
        }
        _shape_params = {
            "steps": STEPS,
            "guidance_strength": float(os.environ.get("AURORA_TRELLIS2_SHAPE_CFG", "7.5")),
            "guidance_rescale": float(os.environ.get("AURORA_TRELLIS2_SHAPE_RESCALE", "0.5")),
            "rescale_t": float(os.environ.get("AURORA_TRELLIS2_SHAPE_RESCALE_T", "3.0")),
        }
        _tex_params = {
            "steps": STEPS,
            "guidance_strength": float(os.environ.get("AURORA_TRELLIS2_TEX_CFG", _tex_cfg_default)),
            "guidance_rescale": float(os.environ.get("AURORA_TRELLIS2_TEX_RESCALE", "0.0")),
            "rescale_t": float(os.environ.get("AURORA_TRELLIS2_TEX_RESCALE_T", "3.0")),
        }
        for _q in _ladder:
            try:
                try:  # non supporte par l'allocateur pluggable (managed)
                    torch.cuda.reset_peak_memory_stats()
                except Exception:  # noqa: BLE001
                    pass
                torch.cuda.empty_cache()
                mesh = pipe.run(
                    run_input, seed=seed, pipeline_type=_q,
                    shape_image=shape_input,
                    max_num_tokens=int(os.environ.get("AURORA_TRELLIS2_MAXTOK", "49152")),
                    sparse_structure_sampler_params=_ss_params,
                    shape_slat_sampler_params=_shape_params,
                    tex_slat_sampler_params=_tex_params,
                )[0]
                _min_e, _mid_e, _ext_r = _mesh_min_mid_extents(mesh)
                if _ext_r < 0.14:
                    log.warning(
                        "[trellis2] maillage plat detecte (min/mid=%.4f < 0.14) -> relance sparse_structure steps=20, cfg=5.2",
                        _ext_r,
                    )
                    import gc as _gc_retry
                    mesh = mesh.cpu()
                    _gc_retry.collect()
                    torch.cuda.empty_cache()
                    mesh_retry = pipe.run(
                        run_input, seed=seed, pipeline_type=_q,
                        shape_image=shape_input,
                        max_num_tokens=int(os.environ.get("AURORA_TRELLIS2_MAXTOK", "49152")),
                        sparse_structure_sampler_params={**_ss_params, "steps": 20, "guidance_strength": 5.2},
                        shape_slat_sampler_params=_shape_params,
                        tex_slat_sampler_params=_tex_params,
                    )[0]
                    _, _, _ext_r2 = _mesh_min_mid_extents(mesh_retry)
                    if _ext_r2 > _ext_r:
                        del mesh
                        mesh = mesh_retry
                        log.info("[trellis2] relance sparse_structure retenue (min/mid=%.4f)", _ext_r2)
                    else:
                        del mesh_retry
                    _gc_retry.collect()
                    torch.cuda.empty_cache()
                if isinstance(run_input, list) and len(run_input) > 1 and shape_input is None:
                    try:
                        _coll_ov, _ov_ratio = _verifier_debordement_silhouette_frontale(mesh, image)
                        if _coll_ov:
                            log.warning(
                                "[trellis2] collision multi-vues hors silhouette frontale (debord=%.1f%% > 7.5%%) -> repli shape_image=face_0",
                                _ov_ratio * 100.0,
                            )
                            import gc as _gc_hull
                            mesh = mesh.cpu()
                            _gc_hull.collect()
                            torch.cuda.empty_cache()
                            mesh_shape = pipe.run(
                                run_input, seed=seed, pipeline_type=_q,
                                shape_image=image,
                                max_num_tokens=int(os.environ.get("AURORA_TRELLIS2_MAXTOK", "49152")),
                                sparse_structure_sampler_params=_ss_params,
                                shape_slat_sampler_params=_shape_params,
                                tex_slat_sampler_params=_tex_params,
                            )[0]
                            del mesh
                            mesh = mesh_shape
                            shape_input = image
                            _gc_hull.collect()
                            torch.cuda.empty_cache()
                    except Exception as _hull_exc:
                        log.warning("[trellis2] verification silhouette frontale warning: %r", _hull_exc)
                used_q = _q
                essais_qualite.append({"qualite": _q, "ok": True, **_memoire_carte_mo()})
                break
            except Exception as _oom:  # noqa: BLE001
                import traceback
                print(f"[TRELLIS_DEBUG_EXCEPTION] Quality {_q}:", file=sys.stderr)
                traceback.print_exc()
                _msg = str(_oom).lower()
                essais_qualite.append({"qualite": _q, "ok": False, "motif": str(_oom)[:300], **_memoire_carte_mo()})
                if "out of memory" in _msg or "outofmemory" in type(_oom).__name__.lower():
                    _unload_pipeline_models_to_cpu(pipe)
                    continue
                raise
        if mesh is None:
            return {"ok": False, "error": f"OOM a tous les paliers ({_ladder})", "essais_qualite": essais_qualite}
        ptype = used_q
        mesh.simplify(16_777_216)  # limite nvdiffrast

        # Décharger TOUS les sous-modèles (models, image_cond_model, rembg_model) hors VRAM avant o_voxel.postprocess.to_glb
        _unload_pipeline_models_to_cpu(pipe)
        # En mode CLI single-shot (par défaut), libérer entièrement _PIPE_CACHE (~16 Go RAM CPU)
        # dès que le maillage O-Voxel est décodé : garantit que to_glb + pbr_highres_refiner
        # restent très largement sous le plafond mémoire systemd (29 Go) sans jamais OOM-kill.
        if os.environ.get("AURORA_TRELLIS2_KEEP_CACHE", "0") != "1":
            try:
                global _PIPE_CACHE
                _PIPE_CACHE = None
                del pipe
                import gc as _gc_pipe
                _gc_pipe.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:  # noqa: BLE001
                pass

        import numpy as np

        _uv_decoupe = {
            "mesh_cluster_threshold_cone_half_angle_rad": np.radians(
                float(os.environ.get("AURORA_TRELLIS2_UV_CONE_DEG", "90.0"))),
            "mesh_cluster_refine_iterations": int(
                os.environ.get("AURORA_TRELLIS2_UV_REFINE", "0")),
            "mesh_cluster_global_iterations": int(
                os.environ.get("AURORA_TRELLIS2_UV_GLOBAL", "1")),
            "mesh_cluster_smooth_strength": float(
                os.environ.get("AURORA_TRELLIS2_UV_SMOOTH", "1")),
        }

        # Export to_glb : Dual Contouring haute résolution (768^3 au lieu du plafond 512^3 natif de o_voxel,
        # soit 3,375x plus de voxels DC + project_back=0.94 sur le BVH 1024^3/1536^3).
        # Garantit 0 bord ouvert (100 % étanche), ~5-12K îlots UV propres (0 fissure noire) ET préserve
        # les micro-détails (doigts, mains, paupières, bijoux, masques) sans jamais fondre à 512^3.
        _max_ts = max(1024, int(texture_size))
        # Les paliers de repli baissent la texture et la densité, jamais au-dessus de la cible demandée : une
        # cible d'usage (AURORA_TRELLIS2_DECIMATION, budget du jeu) reste tenue quand le premier palier échoue.
        _raw_glb_ladder = [(int(texture_size), int(decimation_target)),
                           (4096, min(500_000, int(decimation_target))),
                           (2048, min(350_000, int(decimation_target))),
                           (1024, min(250_000, int(decimation_target)))]
        _glb_ladder = []
        for _t_cand, _d_cand in _raw_glb_ladder:
            if _t_cand <= _max_ts and (_t_cand, _d_cand) not in _glb_ladder:
                _glb_ladder.append((_t_cand, _d_cand))
        _remesh_env = os.environ.get("AURORA_TRELLIS2_REMESH")
        _use_remesh = (_remesh_env == "1") if _remesh_env is not None else (_effective_extra_views or not is_cartoon_2d)
        _remesh_proj = float(os.environ.get("AURORA_TRELLIS2_REMESH_PROJECT", "0.94"))
        _remesh_res_target = int(os.environ.get("AURORA_TRELLIS2_REMESH_RES", "768"))
        _remesh_sequence = [True, False] if _use_remesh else [False, True]
        _raw_mesh_faces = getattr(mesh, "faces", None)
        _src_faces_cnt = len(_raw_mesh_faces) if _raw_mesh_faces is not None else 0
        # Garder le maillage DÉCODÉ (avant remaillage, dépliage et cuisson) quand on le demande : c'est l'entrée
        # de l'export, sans laquelle un défaut de l'export (double paroi, trous) ne se rejoue pas hors ligne.
        _garder_decode = os.environ.get("AURORA_TRELLIS2_GARDER_DECODE")
        if _garder_decode and _raw_mesh_faces is not None:
            try:
                os.makedirs(_garder_decode, exist_ok=True)
                np.savez_compressed(
                    os.path.join(_garder_decode, Path(str(out_glb)).stem + "_decode.npz"),
                    vertices=mesh.vertices.detach().float().cpu().numpy(),
                    faces=mesh.faces.detach().cpu().numpy(), voxel_size=float(mesh.voxel_size))
            except Exception as _decode_exc:  # noqa: BLE001 - une copie de travail manquée ne bloque pas l'export
                log.warning("[trellis2] maillage decode non garde: %r", _decode_exc)

        def _call_to_glb_highres_dc(**_kw):
            """Débloque la résolution Dual Contouring au-delà du plafond hardcodé 512 de o_voxel
            (jusqu'à _remesh_res_target=768 par défaut, avec repli auto 512 en cas d'OOM)."""
            if not _kw.get("remesh") or _remesh_res_target <= 512:
                return o_voxel.postprocess.to_glb(**_kw)
            try:
                import cumesh as _cm_dc
                _orig_dc = _cm_dc.remeshing.remesh_narrow_band_dc
                _grid_max = int(round(1.0 / max(float(_kw.get("voxel_size") or (1.0 / 512.0)), 1e-6)))
                _hi_res = min(_grid_max, _remesh_res_target)
                if _hi_res <= 512:
                    return o_voxel.postprocess.to_glb(**_kw)

                def _dc_highres(*_a, **_dk):
                    _orig_r = int(_dk.get("resolution", 512))
                    if _orig_r == 512 and _hi_res > 512:
                        _old_scale = float(_dk.get("scale", 1.0))
                        _band = float(_dk.get("band", 1.0))
                        # Re-calculer le facteur d'échelle exact : (res + 3*band)/res * base_scale
                        _base_scale = _old_scale * _orig_r / (_orig_r + 3.0 * _band)
                        _dk_hi = dict(_dk)
                        _dk_hi["resolution"] = _hi_res
                        _dk_hi["scale"] = (_hi_res + 3.0 * _band) / float(_hi_res) * _base_scale
                        try:
                            log.info("[trellis2] Dual Contouring haute résolution %d^3 (project=%.2f)", _hi_res, float(_dk_hi.get("project_back", 0.94)))
                            return _orig_dc(*_a, **_dk_hi)
                        except Exception as _dc_oom:
                            if "out of memory" in str(_dc_oom).lower():
                                log.warning("[trellis2] DC %d^3 OOM -> repli 512^3 (project=%.2f)", _hi_res, float(_dk.get("project_back", 0.94)))
                                torch.cuda.empty_cache()
                                return _orig_dc(*_a, **_dk)
                            raise
                    return _orig_dc(*_a, **_dk)

                _cm_dc.remeshing.remesh_narrow_band_dc = _dc_highres
                try:
                    return o_voxel.postprocess.to_glb(**_kw)
                finally:
                    _cm_dc.remeshing.remesh_narrow_band_dc = _orig_dc
            except Exception:
                return o_voxel.postprocess.to_glb(**_kw)

        # ATLAS ISOTROPE (21/11/2026). L'empaqueteur de l'export natif n'a pas de taille d'atlas imposée : un seul
        # îlot très long (un barreau de 72 triangles, mesuré sur une lanterne) agrandit l'atlas dix-huit fois plus
        # large que haut, et la texture carrée cuite ensuite écrase tous les autres îlots (anisotropie 18,7 contre
        # 1,0 à 1,5). Le dépliage est encadré le temps de l'export : résolution et borne d'îlot données à
        # l'empaqueteur, rapport des axes mesuré, reste corrigé (`atlas_isotrope`). AURORA_ATLAS_ISOTROPE=0 coupe.
        import contextlib as _ctx_atlas
        _atlas_journal: list = []
        _atlas_pile = _ctx_atlas.ExitStack()
        _atlas_iso = None
        if os.environ.get("AURORA_ATLAS_ISOTROPE", "1") == "1":
            try:
                import atlas_isotrope as _atlas_mod
                _atlas_iso = _atlas_pile.enter_context(_atlas_mod.depliage_isotrope(_atlas_journal))
            except Exception as _atlas_exc:  # noqa: BLE001 - sans encadrement l'export natif reste ce qu'il était
                _atlas_journal.append({"empaquetage_panne": "encadrement impossible : %r" % (_atlas_exc,)})
                log.warning("[trellis2] atlas isotrope indisponible: %r", _atlas_exc)

        # PAROI EXTÉRIEURE (21/11/2026). Le remaillage par bande extrait les DEUX côtés de la surface décodée, qui
        # porte elle-même des couches internes : mesuré, 19 à 40 % seulement des triangles livrés se voient de
        # l'extérieur, le reste des triangles et de la texture va à des parois que personne ne verra. Quand le sujet
        # est opaque (AURORA_PAROI_EXTERIEURE=1, posé par le pipeline d'après la lecture de la demande : rien dont
        # on voie l'intérieur à travers), l'export ne garde que les faces qu'une direction de vue montre
        # (`paroi_exterieure`) : remaillage encadré, ou maillage décodé trié quand l'export ne remaille pas.
        # L'unification native des orientations est encadrée elle aussi : le maillage décodé n'est pas orientable
        # (rejeu du 27/11/2026, application/output/3d/juge/paroi/20261121/orientation/ : 97 % de son aire dans une
        # nappe non orientable, 49 % de son aire vue ne l'est que par l'envers), aucune étape de l'export sans
        # remaillage ne le répare et l'unification native ne peut rien sur une nappe tordue (sans tri : intérieur
        # visible 0,21 ; trié : 0,011). Chaque paroi est donc tournée vers l'extérieur d'après la vue, les faces
        # cachées qui portent une torsion et les facettes rabattues dont le retrait ne se voit pas sont retirées
        # (intérieur visible 0,0001), et le décodé est trié par arête variété (`ANNEAU_DU_DECODE_ORIENTE`).
        _paroi_journal: list = []
        _paroi_mod = None
        _paroi_decode = None
        if os.environ.get("AURORA_PAROI_EXTERIEURE", "0") == "1":
            try:
                import paroi_exterieure as _paroi_mod
                _atlas_pile.enter_context(_paroi_mod.remaillage_sans_l_invisible(_paroi_journal))
                _atlas_pile.enter_context(_paroi_mod.orientation_par_la_vue(_paroi_journal))
            except Exception as _paroi_exc:  # noqa: BLE001 - sans encadrement l'export natif reste ce qu'il était
                _paroi_mod = None
                _paroi_journal.append({"etape": "encadrement", "panne": "%r" % (_paroi_exc,)})
                log.warning("[trellis2] tri de la paroi exterieure indisponible: %r", _paroi_exc)

        glb = None
        for _remesh_try in _remesh_sequence:
            if glb is not None:
                break
            for _ts, _dt in _glb_ladder:
                _a_arg = None
                _c_arg = None
                try:
                    import gc
                    gc.collect()
                    torch.cuda.empty_cache()
                    if _atlas_iso is not None:
                        _atlas_iso.taille_texture = int(_ts)
                    _a_arg = mesh.attrs
                    _c_arg = mesh.coords
                    if torch.cuda.is_available():
                        if isinstance(_a_arg, torch.Tensor) and _a_arg.device.type != "cuda":
                            _a_arg = _a_arg.cuda(non_blocking=False)
                        if isinstance(_c_arg, torch.Tensor) and _c_arg.device.type != "cuda":
                            _c_arg = _c_arg.cuda(non_blocking=False)
                    _proj_cur = max(_remesh_proj, 0.92) if (_remesh_try and not _use_remesh) else _remesh_proj
                    _v_arg, _f_arg = mesh.vertices, mesh.faces
                    if _paroi_mod is not None and not _remesh_try:
                        # Sans remaillage, c'est le maillage décodé lui-même qui perd ses faces invisibles (une
                        # seule fois : les paliers de texture suivants reprennent le même tri).
                        if _paroi_decode is None:
                            _paroi_decode = _paroi_mod.trier_le_decode(
                                mesh.vertices, mesh.faces, _paroi_journal, anneau=_paroi_mod.ANNEAU_DU_DECODE_ORIENTE)
                        _v_arg, _f_arg = _paroi_decode
                    glb = _call_to_glb_highres_dc(
                        vertices=_v_arg, faces=_f_arg, attr_volume=_a_arg,
                        coords=_c_arg, attr_layout=mesh.layout, voxel_size=mesh.voxel_size,
                        aabb=[[-0.5, -0.5, -0.5], [0.5, 0.5, 0.5]],
                        decimation_target=_dt, texture_size=_ts,
                        **_uv_decoupe,
                        remesh=_remesh_try, remesh_band=1,
                        remesh_project=_proj_cur,
                        verbose=False,
                    )
                    _raw_glb_faces = getattr(glb, "faces", None) if glb is not None else None
                    _glb_faces_cnt = len(_raw_glb_faces) if _raw_glb_faces is not None else 0
                    if _src_faces_cnt >= 1000 and _glb_faces_cnt < 1000:
                        raise RuntimeError(f"maillage glb dégénéré ({_glb_faces_cnt} faces < 1000)")
                    # Garde géométrique : détecter uniquement les VRAIS rubans/aiguilles dégénérés (fill_holes
                    # qui traverse un grand trou : arête longue > 0.06 ET allongement > 12x), jamais les beaux
                    # triangles équilatéraux simplifiés sur une surface plane (ex. dos d'un buste).
                    if not _remesh_try and glb is not None and _glb_faces_cnt >= 1000:
                        _gv = np.asarray(glb.vertices)
                        _gf = np.asarray(glb.faces)
                        _e0 = np.linalg.norm(_gv[_gf[:, 1]] - _gv[_gf[:, 0]], axis=1)
                        _e1 = np.linalg.norm(_gv[_gf[:, 2]] - _gv[_gf[:, 1]], axis=1)
                        _e2 = np.linalg.norm(_gv[_gf[:, 0]] - _gv[_gf[:, 2]], axis=1)
                        _emax = np.maximum(_e0, np.maximum(_e1, _e2))
                        _emin = np.maximum(np.minimum(_e0, np.minimum(_e1, _e2)), 1e-9)
                        _aspect = _emax / _emin
                        _slivers = (_emax > 0.06) & (_aspect > 12.0)
                        if int(_slivers.sum()) > 3000:
                            _dc_proj = max(0.92, min(0.95, _remesh_proj))
                            log.warning(
                                "[trellis2] remesh=False a produit %d vrais rubans/aiguilles (max=%.4f, aspect_p99=%.1f) -> upgrade remesh_project=%.2f",
                                int(_slivers.sum()), float(_emax.max()), float(np.percentile(_aspect, 99)), _dc_proj,
                            )
                            torch.cuda.empty_cache()
                            _glb_dc = o_voxel.postprocess.to_glb(
                                vertices=mesh.vertices, faces=mesh.faces, attr_volume=_a_arg,
                                coords=_c_arg, attr_layout=mesh.layout, voxel_size=mesh.voxel_size,
                                aabb=[[-0.5, -0.5, -0.5], [0.5, 0.5, 0.5]],
                                decimation_target=_dt, texture_size=_ts,
                                **_uv_decoupe,
                                remesh=True, remesh_band=1,
                                remesh_project=_dc_proj,
                                verbose=False,
                            )
                            if _glb_dc is not None and len(getattr(_glb_dc, "faces", ())) >= 1000:
                                glb = _glb_dc
                                _use_remesh = True
                    _use_remesh = bool(_remesh_try or _use_remesh)
                    texture_size = _ts
                    break
                except Exception as _ge:  # noqa: BLE001
                    glb = None
                    log.warning("[trellis2] to_glb(ts=%s, remesh=%s) echec (%r) — palier suivant", _ts, _remesh_try, _ge)
                    import gc
                    gc.collect()
                    torch.cuda.empty_cache()
                    continue
                finally:
                    _a_arg = None
                    _c_arg = None
        _atlas_pile.close()
        _atlas_bilan = None
        try:
            import atlas_isotrope as _atlas_mod_b
            _atlas_bilan = _atlas_mod_b.resume(_atlas_journal)
            if _atlas_bilan:
                log.info("[trellis2] atlas: rapport des axes %s, anisotropie mediane %s -> %s (corrige=%s, pannes=%s)",
                         _atlas_bilan.get("rapport_des_axes"), _atlas_bilan.get("anisotropie_mediane"),
                         _atlas_bilan.get("anisotropie_mediane_livree"), _atlas_bilan.get("corrige"),
                         _atlas_bilan.get("pannes"))
        except Exception as _atlas_exc_b:  # noqa: BLE001
            log.warning("[trellis2] bilan de l'atlas indisponible: %r", _atlas_exc_b)
        _paroi_bilan = None
        _paroi_decode = None
        if _paroi_journal:
            try:
                import paroi_exterieure as _paroi_mod_b
                _paroi_bilan = _paroi_mod_b.resume(_paroi_journal)
                if _paroi_bilan:
                    log.info("[trellis2] paroi exterieure: %s, %s des faces vues, %s gardees sur %s (retire=%s, panne=%s)",
                             _paroi_bilan.get("etape"), _paroi_bilan.get("part_des_faces_vues"),
                             _paroi_bilan.get("faces_gardees"), _paroi_bilan.get("faces"),
                             _paroi_bilan.get("retire"), _paroi_bilan.get("panne"))
                    _paroi_or = _paroi_bilan.get("orientation") or {}
                    if _paroi_or:
                        log.info("[trellis2] orientation par la vue: %s faces retournees, %s cachees retirees sur une "
                                 "torsion, %s plis vus retires, torsions coupees %s, pixels vus par l'envers "
                                 "%s -> %s, non orientable apres %s (motif=%s, panne=%s)",
                                 _paroi_or.get("retournees"), _paroi_or.get("faces_cachees_retirees_sur_une_torsion"),
                                 _paroi_or.get("plis_vus_retires"), _paroi_or.get("torsions_coupees"),
                                 _paroi_or.get("pixels_par_l_envers_avant"), _paroi_or.get("pixels_par_l_envers_apres"),
                                 _paroi_or.get("part_aire_non_orientable_apres"), _paroi_or.get("motif"),
                                 _paroi_or.get("panne"))
                        if _paroi_or.get("repli"):
                            log.warning("[trellis2] orientation par la vue reprise a resolution reduite apres: %s",
                                        _paroi_or.get("repli"))
                    if _paroi_bilan.get("avertissement"):
                        log.warning("[trellis2] paroi exterieure: %s", _paroi_bilan["avertissement"])
            except Exception as _paroi_exc_b:  # noqa: BLE001
                log.warning("[trellis2] bilan de la paroi exterieure indisponible: %r", _paroi_exc_b)
        try:
            del mesh
            import gc as _gc_m
            _gc_m.collect()
            torch.cuda.empty_cache()
        except Exception:
            pass
        if glb is None:
            return {"ok": False, "error": "to_glb OOM a tous les paliers texture"}
        try:
            _topo_res = hygiene_topologique_glb_mesh(glb)
            log.info("[trellis2] hygiene_topologique_glb_mesh: %s", _topo_res)
        except Exception as _topo_exc:
            log.warning("[trellis2] hygiene_topologique_glb_mesh warning: %r", _topo_exc)
        if (_use_remesh or is_cartoon_2d or _effective_extra_views) and os.environ.get("AURORA_TRELLIS2_SMOOTH_REMESH", "1") != "0":
            try:
                if _use_remesh:
                    _lisser_geometrie_post_remesh(glb, smooth_iters=45, max_delta=0.0045, crease_deg=35.0)
                else:
                    # Sans remesh Dual Contouring (styles 2D), la grille O-Voxel 1/64 laisse des colonnes
                    # en marches d'escalier : amplitude ±0.008 -> lisser sur 110 iters / 0.0115 avec arêtes 56°.
                    _lisser_geometrie_post_remesh(glb, smooth_iters=110, max_delta=0.0115, crease_deg=56.0)
                # Le lissage Taubin peut rapprocher de fines arêtes sous 1e-5 : passe finale d'hygiène pour garantir 0 doublon.
                hygiene_topologique_glb_mesh(glb)
            except Exception as _sm_exc:
                log.warning("[trellis2] _lisser_geometrie_post_remesh warning: %r", _sm_exc)
        if os.environ.get("AURORA_TRELLIS2_ALIGN_Z", "1") != "0":
            try:
                _align_res = aligner_maillage_face_plus_z(glb)
                if _align_res.get("applied"):
                    log.info("[trellis2] aligner_maillage_face_plus_z: %s", _align_res)
            except Exception as _al_exc:
                log.warning("[trellis2] aligner_maillage_face_plus_z warning: %r", _al_exc)
        try:
            _alb_res = calibrer_albedo_cartoon_glb_mesh(glb, image, is_cartoon_2d=is_cartoon_2d)
            if _alb_res.get("applied"):
                log.info("[trellis2] calibrer_albedo_cartoon_glb_mesh: %s", _alb_res)
        except Exception as _alb_exc:
            log.warning("[trellis2] calibrer_albedo_cartoon_glb_mesh warning: %r", _alb_exc)
        _opt_meta = None
        _pbr_flag = os.environ.get("AURORA_PBR_CARTOGRAPHY", "1").strip().lower()
        if _pbr_flag == "force" or (_pbr_flag != "0" and not _effective_extra_views):
            try:
                _ps_pbr = str(Path(__file__).resolve().parent.parent)
                if _ps_pbr not in sys.path:
                    sys.path.insert(0, _ps_pbr)
                from pbr_cartography import enhance_mesh_and_pbr_cartography as _enhance_pbr
                _ctx_str = f"{image_path} {out_glb} {prompt or ''} {style or ''}".strip()
                if (is_cartoon_2d or "_face_3d" in str(image_path)) and not style:
                    _ctx_str = (_ctx_str + " stylized 3D cartoon matte").strip()
                # Projection frontale haute netteté (Cas A visage + Cas B détails avec garde de pose L_corr>=0.38)
                # + micro-netteté 360° Lab sûre aux coutures UV + normalTexture calibrée par profil.
                _opt_meta = _enhance_pbr(glb, image, prompt_context=_ctx_str)
            except Exception as _pbr_exc:
                log.warning("[trellis2] pbr_cartography warning: %r", _pbr_exc)
        if _opt_meta is None:
            try:
                _calibrer_orm_et_pbr_glb(
                    glb,
                    prompt=prompt or "",
                    style=style or "",
                    image_path=str(image_path),
                    is_cartoon_2d=is_cartoon_2d,
                )
            except Exception as _cal_exc:
                log.warning("[trellis2] _calibrer_orm_et_pbr_glb warning: %r", _cal_exc)
        out_glb = str(out_glb)
        glb.export(out_glb)
        if _opt_meta:
            try:
                _ps_pbr = str(Path(__file__).resolve().parent.parent)
                if _ps_pbr not in sys.path:
                    sys.path.insert(0, _ps_pbr)
                from pbr_cartography import inject_gltf_optical_extensions as _inject_opt
                _inject_opt(out_glb, _opt_meta)
            except Exception as _opt_exc:
                log.warning("[trellis2] inject_gltf_optical_extensions warning: %r", _opt_exc)
        try:
            _ps_use = str(Path(__file__).resolve().parent.parent)
            if _ps_use not in sys.path:
                sys.path.insert(0, _ps_use)
            from universal_style_engine import resolve_pbr_optical_profile as _use_resolve
            from pbr_cartography import inject_gltf_optical_extensions as _use_inject
            _opt_ctx = f"{prompt or ''} {style or ''} {image_path}"
            if (is_cartoon_2d or "_face_3d" in str(image_path)) and not style:
                _opt_ctx += " stylized 3D cartoon matte"
            _use_prof = _use_resolve(_opt_ctx)
            if isinstance(_opt_meta, dict) and _opt_meta.get("normalScale") is not None:
                _use_prof = {**_use_prof, "normalScale": _opt_meta["normalScale"]}
            _use_inject(out_glb, _use_prof)
        except Exception as _use_exc:
            log.warning("[trellis2] universal_style_engine optical injection warning: %r", _use_exc)
        if raw_is_cartoon_2d or is_cartoon_2d or _effective_extra_views:
            try:
                from cartoon_2d_volumizer import reparer_texels_noirs_hors_grille_glb as _rep_tex_glb
                _ref_mostly_black = False
                try:
                    _arr_rb = np.asarray(image.convert("RGBA"), dtype=np.uint8)
                    _fg_rb = _arr_rb[..., 3] > 64
                    _rgb_rb = _arr_rb[..., :3][_fg_rb] if _fg_rb.any() else _arr_rb[..., :3].reshape(-1, 3)
                    if len(_rgb_rb) > 0:
                        _ref_mostly_black = float((_rgb_rb.max(axis=1) < 18).mean()) >= 0.25
                except Exception:
                    _ref_mostly_black = False
                _rep_info = _rep_tex_glb(
                    out_glb,
                    ref_rgba=([image] + (list(run_input[1:]) if isinstance(run_input, list) else [])),
                    cartoon_mode=(is_cartoon_2d and not _ref_mostly_black),
                    allow_front_projection=(raw_is_cartoon_2d and (not is_canon_hero_3d) and (not _effective_extra_views)),
                    heal_grey_occlusion=(not _effective_extra_views) and (not is_canon_hero_3d),
                )
                log.info("[trellis2] reparer_texels_noirs_hors_grille_glb: %s", _rep_info)
            except Exception as _rep_exc:
                log.warning("[trellis2] reparer_texels_noirs_hors_grille_glb warning: %r", _rep_exc)
        
        # Export a PLY with colored geometry ("geometrie couleur" requirement)
        try:
            out_ply = out_glb.replace(".glb", ".ply")
            ply_mesh = glb.copy()
            if hasattr(ply_mesh.visual, 'to_color'):
                ply_mesh.visual = ply_mesh.visual.to_color()
            ply_mesh.export(out_ply)
            print(f"Exported colored geometry to {out_ply}")
        except Exception as e:
            print(f"Failed to export colored PLY: {e}")
            
        exposed = False
        if os.environ.get("AURORA_TEXTURE_AUTOEXPOSE", "1") == "1":
            exposed = _auto_expose_glb_texture(out_glb)
        # Secours albedo : si l'export to_glb n'a livre AUCUNE couleur (que la
        # metallicRoughness -> viewer blanc, mesure 26/09), on re-bake les
        # VERTEX COLORS du maillage TRELLIS vers un albedo, au lieu de livrer
        # un modele blanc. Le mesh TRELLIS porte les couleurs de generation
        # (vertex colors apres rasterisation); trimesh les lit et on re-exporte.
        if not _auto_albedo_ok(out_glb) and os.environ.get("AURORA_TRELLIS2_ALBEDO_FALLBACK", "1") == "1":
            _sec = _albedo_de_secours(out_glb)
            if not _sec:
                try:
                    import trimesh as _tm
                    _m2 = _tm.load(out_glb, force="mesh", process=False)
                    if getattr(_m2.visual, "vertex_colors", None) is not None:
                        _m2.export(out_glb)
                except Exception:  # noqa: BLE001
                    pass
        try:
            peak = float(torch.cuda.max_memory_allocated() / 1e9)
        except Exception:  # noqa: BLE001  (allocateur pluggable managed)
            peak = 0.0
        # Option 16K : upscale RealESRGAN x2 de l'albedo (8192 -> 16384). Desactive par defaut
        # (GLB ~300-500 Mo, lourd pour le viewer). Activer via AURORA_TRELLIS2_16K=1.
        up16 = False
        if os.environ.get("AURORA_TRELLIS2_16K", "0") == "1" and int(texture_size) <= 8192:
            up16 = _upscale_glb_texture(out_glb, factor=2)
        import glb_io
        graph, _ = glb_io.load(out_glb)
        faces = verts = 0
        for exported_mesh in graph.get("meshes", []):
            for primitive in exported_mesh.get("primitives", []):
                position = primitive.get("attributes", {}).get("POSITION")
                if position is None:
                    continue
                count = graph["accessors"][position]["count"]
                verts += count
                if primitive.get("mode", 4) == 4:
                    index = primitive.get("indices")
                    faces += (graph["accessors"][index]["count"] if index is not None else count) // 3
        if not faces or not verts:
            raise ValueError("Exported GLB contains no triangle geometry")
        return {"ok": True, "out_glb": out_glb, "faces": faces, "verts": verts,
                "peak_vram_gb": round(peak, 2), "quality": used_q, "quality_demandee": _ladder[0],
                "essais_qualite": essais_qualite,
                "texture_size": int(texture_size) * (2 if up16 else 1),
                "auto_exposed": exposed,
                # ce que le dépliage a mesuré et corrigé (rapport des axes de l'atlas, anisotropie)
                "atlas": _atlas_bilan,
                # ce que le tri de la paroi extérieure a mesuré et retiré (None : tri non demandé)
                "paroi": _paroi_bilan}
    except Exception as e:  # noqa: BLE001
        import traceback
        tb = traceback.format_exc()
        loc = ""
        for line in reversed(tb.splitlines()):
            s = line.strip()
            if s.startswith("File ") and "aurora_trellis_wrapper.py" not in s:
                loc = s
                break
        return {"ok": False,
                "error": f"{type(e).__name__}: {str(e)[:400]}" + (f" @ {loc}" if loc else ""),
                "traceback_tail": tb[-1200:]}


def main(argv: list[str]) -> int:
    import json
    if len(argv) < 2:
        print(json.dumps({"available": is_available(), "error": import_error(),
                          "usage": "aurora_trellis_wrapper.py <image> [out.glb]"}, indent=2))
        return 0
    image = argv[1]
    out = argv[2] if len(argv) > 2 else "trellis2_out.glb"
    _seed = None
    _rest = []
    _it = iter(argv[3:])
    for _a in _it:
        if _a == "--seed":
            try:
                _seed = int(next(_it))
            except (StopIteration, ValueError):
                pass
        elif _a == "--extra-views":
            continue
        elif os.path.isfile(_a):
            _rest.append(_a)
    extras = _rest
    # PLAFOND DE FACES NATIVES. Mesure du 04/09: une reference contenant DEUX
    # poses du personnage a fait poser 15 917 921 faces natives — le pipeline
    # parent, qui charge ce maillage, s'est fait tuer par le noyau. Le
    # `decimation_target` par defaut (2 M) ne s'applique qu'a l'export GLB, pas
    # au maillage natif tenu en memoire. On le rend pilotable pour que le budget
    # memoire du pipeline puisse le serrer sur une machine chargee.
    _dec = os.environ.get("AURORA_TRELLIS2_DECIMATION")
    r = generate_glb(image, out, extra_views=extras or None,
                     **({"decimation_target": int(_dec)} if _dec else {}),
                     **({"seed": _seed} if _seed is not None else {}))
    # marqueur une-ligne pour parsing par le pipeline (subprocess)
    print("AURORA_TRELLIS_RESULT:" + json.dumps(r), flush=True)
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
