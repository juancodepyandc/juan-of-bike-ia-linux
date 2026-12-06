"""Un processus tourne-t-il encore, sans jamais le toucher, sur Linux, macOS et Windows.

Sous Unix, `os.kill(pid, 0)` interroge sans envoyer de signal. Sous Windows il n'interroge PAS : tout signal autre
que CTRL_C/CTRL_BREAK y appelle TerminateProcess, donc la sonde tuerait un processus vivant ; et un numéro libre y
lève une erreur générique. On y demande au système un handle du processus et son code de sortie.
"""
from __future__ import annotations

import os


def pid_vivant(pid: int | str | None) -> bool:
    try:
        pid = int(pid)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        noyau = ctypes.WinDLL("kernel32", use_last_error=True)
        noyau.OpenProcess.restype = wintypes.HANDLE
        noyau.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        noyau.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        noyau.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = noyau.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED : il existe, à un autre compte
        try:
            code = wintypes.DWORD()
            return bool(noyau.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            noyau.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # il existe, à un autre utilisateur
    except OSError:
        return False
    return True
