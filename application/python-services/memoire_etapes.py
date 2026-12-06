"""Mémoire vive mesurée étape par étape, et mémoire réellement permise au processus (cgroup v2 compris).

Pourquoi (06/12/2026) : la porte de raffinage (`raffinage_geometrie.porte`) a été tuée par le noyau (« oom-kill » du
scope `systemd-run -p MemoryMax=17921M` de `scripts/verrou_lourd.sh`) sur le personnage du banc 20261128_nuit, sans
qu'aucun journal ne dise quelle étape tenait la mémoire : `porte.log` ne portait que la ligne de la planche « avant ».
Chaque étape lourde est donc relevée : pic de la mémoire résidente de TOUT l'arbre de processus (Blender et ses
enfants compris), pic par processus, et pic du cgroup quand le noyau le donne.

- `memoire_permise()` : ce que ce processus peut encore prendre sans être tué : le minimum de `MemAvailable` et, pour
  chaque cgroup v2 de sa lignée qui porte une limite (`memory.max`), de la limite moins l'occupation (`memory.current`).
- `releve(nom)` : gestionnaire de contexte qui échantillonne l'arbre de processus (psutil) et rend le relevé.

Aucune valeur de ce module ne change un résultat : il mesure et rapporte.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = "aurora.memoire-etapes.v1"
MIO = 1 << 20
# Pas d'échantillonnage : 0,25 s. Une cuisson Blender de 8192² monte en plusieurs secondes (relevé du 06/12/2026) ;
# un pas plus court ne change pas le pic lu et coûte du processeur à chaque lecture de /proc.
PAS_S = 0.25
RACINE_CGROUP = Path("/sys/fs/cgroup")


def _octets(fichier: Path) -> int | None:
    """Valeur d'un fichier cgroup v2 en octets ; None pour « max » (pas de limite) ou un fichier absent."""
    try:
        brut = fichier.read_text(encoding="ascii").strip()
    except OSError:
        return None
    if not brut or brut == "max":
        return None
    try:
        return int(brut.split()[0])
    except ValueError:
        return None


def cgroup_v2(fichier_cgroup: str | Path = "/proc/self/cgroup", racine: str | Path = RACINE_CGROUP) -> Path | None:
    """Dossier du cgroup v2 du processus (ligne « 0::/chemin » de /proc/self/cgroup), None hors cgroup v2."""
    try:
        lignes = Path(fichier_cgroup).read_text(encoding="ascii").splitlines()
    except OSError:
        return None
    for ligne in lignes:
        if ligne.startswith("0::"):
            dossier = Path(racine) / ligne[3:].strip().lstrip("/")
            return dossier if dossier.is_dir() else None
    return None


def _memoire_disponible(meminfo: str | Path = "/proc/meminfo") -> int | None:
    try:
        for ligne in Path(meminfo).read_text(encoding="ascii").splitlines():
            if ligne.startswith("MemAvailable:"):
                return int(ligne.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def memoire_permise(fichier_cgroup: str | Path = "/proc/self/cgroup", racine: str | Path = RACINE_CGROUP,
                    meminfo: str | Path = "/proc/meminfo") -> dict[str, Any]:
    """{"permis_octets", "disponible_octets", "cgroup", "limites"} : `permis_octets` est le minimum de MemAvailable
    et de (memory.max − memory.current) pour chaque cgroup de la lignée qui a une limite (un parent limité borne
    aussi ses enfants). `permis_octets` vaut None si rien n'est lisible."""
    disponible = _memoire_disponible(meminfo)
    bornes = [disponible] if disponible is not None else []
    limites = []
    dossier = cgroup_v2(fichier_cgroup, racine)
    racine = Path(racine)
    courant = dossier
    while courant is not None and (courant == racine or racine in courant.parents):
        maxi = _octets(courant / "memory.max")
        if maxi is not None:
            occupe = _octets(courant / "memory.current") or 0
            limites.append({"cgroup": str(courant), "max_octets": maxi, "courant_octets": occupe})
            bornes.append(max(0, maxi - occupe))
        if courant == racine:
            break
        courant = courant.parent
    return {"permis_octets": min(bornes) if bornes else None, "disponible_octets": disponible,
            "cgroup": str(dossier) if dossier else None, "limites": limites}


def _arbre_rss(racine_pid: int) -> tuple[int, dict[str, int]]:
    """Somme des RSS de l'arbre (processus et descendants) et RSS par processus « nom[pid] »."""
    import psutil

    try:
        p = psutil.Process(racine_pid)
        procs = [p, *p.children(recursive=True)]
    except psutil.Error:
        return 0, {}
    total, par = 0, {}
    for q in procs:
        try:
            rss = q.memory_info().rss
            par["%s[%d]" % (q.name(), q.pid)] = rss
            total += rss
        except psutil.Error:
            continue
    return total, par


class releve:
    """Relevé de la mémoire d'une étape. `with releve("transfert_texture") as r: ...` puis `r.rapport()` :
    {"etape", "duree_s", "pic_arbre_mo" (somme des RSS de l'arbre à l'instant du pic), "pic_par_processus_mo"
    (pic de chaque processus, pas forcément simultanés), "pic_cgroup_mo" (memory.peak du cgroup, cumulé depuis sa
    création : borne haute), "permis_debut_mo"}."""

    def __init__(self, etape: str, pid: int | None = None, pas_s: float = PAS_S):
        self.etape, self.pid, self.pas_s = etape, pid or os.getpid(), pas_s
        self.pic, self.par, self.duree = 0, {}, 0.0
        self._arret = threading.Event()
        self._fil: threading.Thread | None = None

    def _mesurer(self) -> None:
        total, par = _arbre_rss(self.pid)
        self.pic = max(self.pic, total)
        for nom, rss in par.items():
            self.par[nom] = max(self.par.get(nom, 0), rss)

    def _boucle(self) -> None:
        while not self._arret.wait(self.pas_s):
            self._mesurer()

    def __enter__(self) -> "releve":
        self.permis = memoire_permise().get("permis_octets")
        self._debut = time.monotonic()
        self._mesurer()
        self._fil = threading.Thread(target=self._boucle, name="releve-" + self.etape, daemon=True)
        self._fil.start()
        return self

    def __exit__(self, *exc) -> bool:
        self._arret.set()
        if self._fil is not None:
            self._fil.join()
        self._mesurer()
        self.duree = time.monotonic() - self._debut
        return False

    def rapport(self) -> dict[str, Any]:
        dossier = cgroup_v2()
        pic_cg = _octets(dossier / "memory.peak") if dossier else None
        return {"etape": self.etape, "duree_s": round(self.duree, 1), "pic_arbre_mo": round(self.pic / MIO, 1),
                "pic_par_processus_mo": {k: round(v / MIO, 1) for k, v in
                                         sorted(self.par.items(), key=lambda kv: -kv[1])[:6]},
                "pic_cgroup_mo": None if pic_cg is None else round(pic_cg / MIO, 1),
                "permis_debut_mo": None if self.permis is None else round(self.permis / MIO, 1)}

    def ligne(self) -> str:
        return "memoire " + json.dumps(self.rapport(), ensure_ascii=False)
