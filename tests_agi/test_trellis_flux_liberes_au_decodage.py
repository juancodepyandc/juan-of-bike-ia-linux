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
