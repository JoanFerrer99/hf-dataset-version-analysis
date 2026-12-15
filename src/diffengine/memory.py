"""
Pas 1 (tercera part): comparar una parella amb un límit de memòria (decisió T-59).

La memòria que fa servir una comparació no depèn només de la mida dels
fitxers, sinó també del format: un `.json` es llegeix sencer i cada valor
passa a ser un objecte de Python. A `run_16`, una parella de 511 MB de JSON
va arribar a 5,6 GB, i el sistema va aturar tot el pipeline.

Per això, quan hi ha límit (`EngineConfig.max_memory_bytes`), cada parella es
compara en un procés fill (`run_with_memory_limit`). Si el fill passa del
límit, s'atura només el fill, i la parella queda amb l'estat `memory_error`.

- El límit és sobre la memòria real del fill (RSS, de `/proc`). No es fa
  servir la memòria virtual (`RLIMIT_AS`): el procés aturat a `run_16` en
  tenia 13,6 GB per 5,6 GB de reals (fils, reserves de pyarrow i de malloc),
  i un límit virtual tallaria parelles petites.
- La memòria es mira cada `POLL_S` segons. Si el fill creix més de pressa i
  el sistema es queda sense memòria, el fill és el primer que s'atura
  (`oom_score_adj` = 1000), i la parella també queda com a `memory_error`.
"""

import multiprocessing
import signal
from collections.abc import Callable

POLL_S = 0.2
"""Cada quants segons es mira la memòria del fill."""


class MemoryLimitExceeded(Exception):
    """La comparació necessitava més memòria que el límit."""


def rss_bytes(pid: int) -> int | None:
    """
    :param pid: procés.
    :return: la seva memòria real (RSS), en bytes, o `None` si no es pot llegir (sense `/proc` o ja acabat).
    """
    try:
        with open(f"/proc/{pid}/status") as status:
            for line in status:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def _context():
    """`forkserver` si n'hi ha (Linux, macOS): el fill no copia la memòria ni els fils del pare."""
    method = "forkserver" if "forkserver" in multiprocessing.get_all_start_methods() else "spawn"
    return multiprocessing.get_context(method)


def _run_child(conn, fn: Callable, args: tuple) -> None:
    """
    El que fa el procés fill: crida `fn(*args)` i envia el resultat (o l'excepció) al pare.

    :param conn: extrem de la canonada per escriure.
    :param fn: funció a cridar.
    :param args: arguments.
    """
    try:
        with open("/proc/self/oom_score_adj", "w") as adj:
            adj.write("1000")
    except OSError:
        pass
    try:
        message = (True, fn(*args))
    except MemoryError:
        message = (False, MemoryLimitExceeded("MemoryError"))
    except Exception as exc:
        message = (False, exc)
    try:
        conn.send(message)
    except Exception as exc:  # una excepció que no es pot enviar
        conn.send((False, RuntimeError(f"{type(exc).__name__}: {exc}")))
    finally:
        conn.close()


def run_with_memory_limit(fn: Callable, args: tuple, limit_bytes: int):
    """
    Crida `fn(*args)` en un procés fill amb un límit de memòria real.

    :param fn: funció a cridar; ha de ser d'un mòdul (el fill la importa).
    :param args: arguments; s'han de poder serialitzar (`pickle`).
    :param limit_bytes: memòria real màxima del fill.
    :return: el que retorni `fn`.
    :raises MemoryLimitExceeded: si el fill passa del límit, té un `MemoryError` o el sistema l'atura.
    :raises ChildProcessError: si el fill acaba d'una altra manera sense resultat.
    """
    context = _context()
    receiver, sender = context.Pipe(duplex=False)
    child = context.Process(target=_run_child, args=(sender, fn, args), daemon=True)
    child.start()
    sender.close()
    try:
        while True:
            if receiver.poll(POLL_S):
                try:
                    ok, value = receiver.recv()
                except EOFError:  # el fill ha mort sense enviar res
                    child.join()
                    break
                child.join()
                if ok:
                    return value
                raise value
            rss = rss_bytes(child.pid)
            if rss is not None and rss > limit_bytes:
                child.kill()
                child.join()
                raise MemoryLimitExceeded(f"{rss} bytes de memòria, més que el límit de {limit_bytes}")
            if not child.is_alive() and not receiver.poll(0):
                break
        if child.exitcode == -signal.SIGKILL:
            raise MemoryLimitExceeded("el sistema ha aturat el procés (sense memòria)")
        raise ChildProcessError(f"el procés de la comparació ha acabat amb el codi {child.exitcode}")
    finally:
        if child.is_alive():
            child.kill()
            child.join()
        receiver.close()
