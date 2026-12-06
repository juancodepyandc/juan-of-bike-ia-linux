"""Remplaçant du module POSIX `resource` là où il n'existe pas (Windows).

Les modules du pipeline notent le pic de mémoire vive du processus avec `resource.getrusage(RUSAGE_SELF).ru_maxrss`
(en Kio sous Linux). Sous Windows, `import resource` échoue et empêchait même de charger ces modules (CI du 06/12/2026 :
neuf fichiers de test refusés à la collecte). Ce remplaçant rend le même champ, dans la même unité, à partir du pic
d'ensemble de travail du processus (psutil, `peak_wset`), ou 0 si psutil manque : une mesure absente, jamais inventée.

Usage :  try: import resource
         except ImportError: from ressource_portable import resource
"""
from __future__ import annotations

from types import SimpleNamespace


class _Ressource:
    RUSAGE_SELF = 0
    RUSAGE_CHILDREN = -1

    @staticmethod
    def getrusage(_qui=0):
        pic_octets = 0
        try:
            import psutil
            info = psutil.Process().memory_info()
            pic_octets = getattr(info, "peak_wset", None) or info.rss
        except Exception:
            pic_octets = 0
        return SimpleNamespace(ru_maxrss=pic_octets / 1024.0)


resource = _Ressource()
