"""Mémoire permise lue dans un cgroup v2 simulé, et relevé du pic d'un arbre de processus."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import memoire_etapes as me

MIO = 1 << 20


def _cgroup(tmp: Path, limites: dict[str, tuple[str, int]]) -> tuple[Path, Path, Path]:
    """Arbre cgroup simulé : {chemin relatif: (memory.max, memory.current)}, le plus profond étant celui du
    processus."""
    racine = tmp / "cg"
    for rel, (maxi, courant) in limites.items():
        d = racine / rel if rel else racine
        d.mkdir(parents=True, exist_ok=True)
        (d / "memory.max").write_text(maxi + "\n")
        (d / "memory.current").write_text("%d\n" % courant)
    profond = max(limites, key=lambda r: r.count("/") + bool(r))
    proc = tmp / "cgroup"
    proc.write_text("0::/%s\n" % profond)
    meminfo = tmp / "meminfo"
    meminfo.write_text("MemTotal:       32000000 kB\nMemAvailable:   20000000 kB\n")
    return proc, racine, meminfo


def test_la_limite_du_scope_borne_la_memoire_permise(tmp_path):
    proc, racine, meminfo = _cgroup(tmp_path, {"user.slice": ("max", 0),
                                               "user.slice/run.scope": (str(1024 * MIO), 256 * MIO)})
    m = me.memoire_permise(proc, racine, meminfo)
    assert m["permis_octets"] == 768 * MIO
    assert m["disponible_octets"] == 20000000 * 1024


def test_un_parent_limite_borne_aussi_l_enfant(tmp_path):
    proc, racine, meminfo = _cgroup(tmp_path, {"a": (str(512 * MIO), 500 * MIO), "a/b": (str(4096 * MIO), 0)})
    assert me.memoire_permise(proc, racine, meminfo)["permis_octets"] == 12 * MIO


def test_sans_limite_c_est_la_memoire_disponible(tmp_path):
    proc, racine, meminfo = _cgroup(tmp_path, {"x": ("max", 0)})
    assert me.memoire_permise(proc, racine, meminfo)["permis_octets"] == 20000000 * 1024


def test_le_releve_voit_la_memoire_d_un_enfant():
    code = "import time; b = bytearray(300 * 1024 * 1024); b[::4096] = b'x' * len(b[::4096]); time.sleep(1.5)"
    with me.releve("enfant", pas_s=0.1) as r:
        subprocess.run([sys.executable, "-c", code], check=True)
    rapport = r.rapport()
    assert rapport["pic_arbre_mo"] >= 300
    assert any(v >= 300 for k, v in rapport["pic_par_processus_mo"].items() if not k.endswith("[%d]" % r.pid))
