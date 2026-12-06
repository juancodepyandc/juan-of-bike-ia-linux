"""Mémoire du décodage TRELLIS.2 : les modèles de flux (12,5 Go en bf16) sont rendus au système avant le décodage et
rechargés avant le `run` suivant. Le 05/12/2026, la génération 1536_cascade du personnage a été tuée par le plafond du
noyau à 22,4 Go résidents au décodage. Sans carte graphique : faux pipeline dont les « flux » sont de gros tableaux."""
from __future__ import annotations

import sys
import types
from pathlib import Path

import numpy as np

SERVICES = Path(__file__).resolve().parents[1] / "application" / "python-services"
sys.path.insert(0, str(SERVICES))
sys.path.insert(0, str(SERVICES / "aurora_hunyuan"))

import aurora_trellis_wrapper as w  # noqa: E402

MIO = 1 << 20


class _Modele:
    def __init__(self, nom, taille_mo=0):
        self.nom = nom
        self.poids = np.ones(taille_mo * MIO // 8, np.float64) if taille_mo else None
        self.en_eval = False

    def eval(self):
        self.en_eval = True
        return self


def _pipeline(taille_mo=0):
    noms = {"sparse_structure_flow_model": "ckpts/ss_flow", "shape_slat_flow_model_512": "ckpts/sh512",
            "shape_slat_decoder": "ckpts/sh_dec", "tex_slat_flow_model_1024": "ckpts/tx1024",
            "tex_slat_decoder": "ckpts/tx_dec"}
    p = types.SimpleNamespace()
    p.models = {k: _Modele(k, taille_mo if "flow" in k else 0) for k in noms}
    p._pretrained_args = {"models": noms}
    return p


def test_les_flux_sont_rendus_et_les_decodeurs_gardes():
    p = _pipeline()
    liberes = w._liberer_les_flux(p)
    assert sorted(liberes) == ["shape_slat_flow_model_512", "sparse_structure_flow_model", "tex_slat_flow_model_1024"]
    assert all(p.models[k] is None for k in liberes)
    assert p.models["shape_slat_decoder"] is not None and p.models["tex_slat_decoder"] is not None


def test_les_poids_des_flux_sont_vraiment_rendus():
    """Aucune référence ne survit aux poids libérés (déterministe), et la mémoire résidente rendue vaut l'essentiel de
    ce que leur création avait pris (mesure relative : un seuil absolu dépendait de l'état du poste, faux quand une
    génération faisait échanger le reste de la machine pendant le test)."""
    import gc
    import weakref

    base = w._rss_mo()
    p = _pipeline(taille_mo=300)                        # 3 flux de 300 Mio
    pris = w._rss_mo() - base
    temoins = [weakref.ref(m.poids) for k, m in p.models.items() if "flow" in k]
    avant = w._rss_mo()
    w._liberer_les_flux(p)
    gc.collect()
    assert all(t() is None for t in temoins)
    assert avant - w._rss_mo() >= 0.8 * pris


def test_les_flux_sont_recharges_avant_le_run_suivant_avec_l_adaptateur(monkeypatch):
    p = _pipeline()
    charges, adaptateur = [], []
    faux = types.ModuleType("trellis2.models")
    faux.from_pretrained = lambda chemin: charges.append(chemin) or _Modele(chemin)
    monkeypatch.setitem(sys.modules, "trellis2", types.ModuleType("trellis2"))
    monkeypatch.setitem(sys.modules, "trellis2.models", faux)
    sys.modules["trellis2"].models = faux
    monkeypatch.setattr(w, "_sync_trellis_adapter", lambda pipe, *a: adaptateur.append(a))
    p._aurora_adapter_args = ("un prompt", "realiste")
    w._liberer_les_flux(p)
    recharges = w._recharger_les_flux(p)
    assert sorted(recharges) == sorted(k for k in p.models if "flow" in k)
    assert all(p.models[k] is not None and p.models[k].en_eval for k in recharges)
    assert all(p.models[k] is not None for k in p.models)
    assert charges[0].startswith(w.MODEL_ID + "/ckpts/")
    assert adaptateur == [("un prompt", "realiste")]  # l'adaptateur renforcé est ré-attaché au flux rechargé
    assert w._recharger_les_flux(p) == []               # rien à recharger une seconde fois


def test_contre_sans_liberation_rien_n_est_recharge():
    p = _pipeline()
    assert w._recharger_les_flux(p) == []


def _faux_trellis(monkeypatch, appels):
    import torch

    class _Reel(torch.nn.Module):
        def __init__(self):
            super().__init__()
            torch.rand(1000)                             # une construction consomme le générateur aléatoire
            self.lin = torch.nn.Linear(4, 4)
            self.dtype = "bf16"

        def forward(self, x):
            return x * 2

    faux = types.ModuleType("trellis2.models")
    faux.from_pretrained = lambda chemin: appels.append(chemin) or _Reel()
    monkeypatch.setitem(sys.modules, "trellis2", types.ModuleType("trellis2"))
    monkeypatch.setitem(sys.modules, "trellis2.models", faux)
    sys.modules["trellis2"].models = faux


def test_le_flux_a_la_demande_se_charge_a_son_etage_et_se_rend_apres(monkeypatch):
    import torch

    appels = []
    _faux_trellis(monkeypatch, appels)
    f = w.FluxALaDemande("shape_slat_flow_model_512", "depot/ckpts/sh512", "ckpts/sh512",
                         {"resolution": 32, "in_channels": 32})
    assert f.resolution == 32 and f.in_channels == 32 and appels == []      # lisible sans rien charger
    assert isinstance(f, torch.nn.Module)                # le pipeline teste isinstance(flux, nn.Module)
    etat = torch.random.get_rng_state()
    f.to(torch.device("cpu"))                            # « cpu » rend, ne charge pas
    assert appels == []
    f.to("meta")                                         # un appareil autre que le processeur charge
    assert appels == ["depot/ckpts/sh512"] and f.dtype == "bf16"
    assert torch.equal(torch.random.get_rng_state(), etat)  # la construction n'a pas décalé le bruit
    f.cpu()
    assert f.__dict__["_reel"] is None
    with __import__("pytest").raises(RuntimeError):
        f(torch.ones(2))


def test_le_pipeline_low_vram_recoit_des_flux_a_la_demande_sauf_avec_adaptateur(monkeypatch, tmp_path):
    import json

    p = _pipeline()
    p.low_vram = True
    p.models["sparse_structure_flow_model"]._aurora_validated_adapter = types.SimpleNamespace(enabled=True)
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"args": {"resolution": 64, "in_channels": 32}}))
    hub = types.ModuleType("huggingface_hub")
    hub.hf_hub_download = lambda depot, nom: str(cfg)
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    convertis = w._flux_a_la_demande(p)
    assert sorted(convertis) == ["shape_slat_flow_model_512", "tex_slat_flow_model_1024"]
    assert not getattr(p.models["sparse_structure_flow_model"], "_aurora_a_la_demande", False)
    assert p.models["tex_slat_flow_model_1024"].in_channels == 32
    # la libération au décodage ne remplace pas un flux à la demande par None
    assert "tex_slat_flow_model_1024" not in w._liberer_les_flux(p)
    assert p.models["tex_slat_flow_model_1024"] is not None


def test_contre_hors_low_vram_les_flux_restent_residents():
    p = _pipeline()
    p.low_vram = False
    assert w._flux_a_la_demande(p) == []


def test_un_modele_en_dossier_local_lit_sa_configuration_sur_disque(monkeypatch, tmp_path):
    import json

    for nom in ("ss_flow", "sh512", "tx1024"):
        (tmp_path / "ckpts").mkdir(exist_ok=True)
        (tmp_path / "ckpts" / f"{nom}.json").write_text(json.dumps({"args": {"resolution": 16, "in_channels": 8}}))
    monkeypatch.setattr(w, "MODEL_ID", str(tmp_path))
    hub = types.ModuleType("huggingface_hub")
    hub.hf_hub_download = lambda *a, **k: (_ for _ in ()).throw(AssertionError("aucun accès au hub"))
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    p = _pipeline()
    p.low_vram = True
    assert len(w._flux_a_la_demande(p)) == 3
    assert p.models["sparse_structure_flow_model"].resolution == 16
