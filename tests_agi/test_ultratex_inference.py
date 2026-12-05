"""ultratex_inference : guidage sans doublon et déchargement par blocs, sur des modules jouets."""
from __future__ import annotations

import pytest

torch = pytest.importorskip("torch")

import ultratex_inference as ui  # noqa: E402


class _Jouet:
    def __init__(self):
        self.lots = []

    def __call__(self, *, x, x_ids, timesteps, ctx, ctx_ids, guidance):
        self.lots.append(x.shape[0])
        return x * 2 + ctx.sum()


def _appel(enveloppe, x, ctx):
    ids = torch.zeros(x.shape[0], 3)
    return enveloppe(x=x, x_ids=ids, timesteps=torch.ones(x.shape[0]), ctx=ctx, ctx_ids=ids, guidance=None)


def test_moities_egales_calculees_une_fois():
    jouet = _Jouet()
    env = ui.DitSansDoublonCfg(jouet)
    x = torch.randn(1, 4, 8).repeat(2, 1, 1)
    ctx = torch.randn(1, 5, 8).repeat(2, 1, 1)
    sortie = _appel(env, x, ctx)
    assert jouet.lots == [1] and env.appels_divises == 1
    assert torch.equal(sortie, x * 2 + ctx[:1].sum())


def test_invite_differente_garde_le_lot_entier():
    jouet = _Jouet()
    env = ui.DitSansDoublonCfg(jouet)
    x = torch.randn(1, 4, 8).repeat(2, 1, 1)
    ctx = torch.randn(2, 5, 8)
    _appel(env, x, ctx)
    assert jouet.lots == [2] and env.appels_divises == 0


class _Bloc(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.lin = torch.nn.Linear(4, 4)
        self.vu = None

    def forward_kv_extract(self, x):
        self.vu = self.lin.weight.device.type
        return self.lin(x)


class _Dit(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.double_blocks = torch.nn.ModuleList([_Bloc(), _Bloc()])
        self.single_blocks = torch.nn.ModuleList([_Bloc()])


@pytest.mark.skipif(not torch.cuda.is_available(), reason="sans carte graphique")
def test_blocs_amenes_puis_rendus_a_la_memoire_vive():
    dit = _Dit()
    maitres = [b.lin.weight.data for b in list(dit.double_blocks) + list(dit.single_blocks)]
    dech = ui.Dechargement(dit, torch.device("cuda"))
    dech.placer(1)
    x = torch.randn(2, 4, device="cuda")
    for b in list(dit.double_blocks) + list(dit.single_blocks):
        b.forward_kv_extract(x)
        assert b.vu == "cuda"
    assert dit.double_blocks[0].lin.weight.device.type == "cuda"
    for b, m in zip(list(dit.double_blocks)[1:] + list(dit.single_blocks), maitres[1:]):
        assert b.lin.weight.data_ptr() == m.data_ptr()
    poids = dit.double_blocks[0].lin.weight.detach().cpu().clone()
    dech.placer(0)
    assert dit.double_blocks[0].lin.weight.device.type == "cpu"
    assert torch.equal(dit.double_blocks[0].lin.weight.data, poids)
    dit.double_blocks[0].forward_kv_extract(x)
    assert dit.double_blocks[0].vu == "cuda" and dit.double_blocks[0].lin.weight.device.type == "cpu"
