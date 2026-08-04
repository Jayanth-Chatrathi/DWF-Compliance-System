"""Run an Aspose.CAD DWG call in a separate process so a native crash can't take the backend down.

Aspose.CAD's DWG parser is native (non-Python) code. A malformed, truncated, or maliciously
crafted DWG can crash it with a hard access violation instead of raising a catchable Python
exception -- and a native crash brings down the whole interpreter process, including every other
in-progress job, not just the one that triggered it. `/upload` already rejects files that don't
even have a valid DWG header (see api/routes.py), but a file can pass that header check and still
crash the parser deeper in its structure, so that check alone isn't sufficient.

`run_isolated` runs the actual Aspose.CAD call in a child process. If the child dies abnormally
(the native crash case), the parent detects it via the child's exit code and raises
AsposeCrashError -- a normal, catchable Python exception -- instead of dying itself.

`target` must be a module-level function (not a lambda, closure, or bound method holding
unpicklable state) since it and its arguments are pickled across the process boundary under
Windows' "spawn" start method.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import traceback
from typing import Any, Callable, TypeVar

LOGGER = logging.getLogger(__name__)

T = TypeVar("T")

# How long to give the child process to exit cleanly after it's done writing its
# result (or after we ask it to terminate) before we escalate to a hard kill.
_SHUTDOWN_GRACE_SECONDS = 5.0


class AsposeCrashError(RuntimeError):
    """Raised when the Aspose.CAD native parser crashes the isolated worker process."""


def _child_main(conn: "mp.connection.Connection", target: Callable[..., Any], args: tuple, kwargs: dict) -> None:
    try:
        result = target(*args, **kwargs)
    except BaseException as exc:  # noqa: BLE001 - re-raised in the parent; capture everything
        conn.send(("error", exc, traceback.format_exc()))
    else:
        conn.send(("ok", result))
    finally:
        conn.close()


def run_isolated(target: Callable[..., T], *args: Any, timeout: float | None = None, **kwargs: Any) -> T:
    """Run `target(*args, **kwargs)` in a child process and return its result.

    Raises AsposeCrashError if the child terminates without producing a result (e.g. a native
    access violation), and TimeoutError if it exceeds `timeout` seconds. Any exception the target
    itself raises is re-raised here with its original type and message.
    """
    name = getattr(target, "__name__", repr(target))
    ctx = mp.get_context("spawn")
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child_main, args=(child_conn, target, args, kwargs), daemon=True)
    proc.start()
    child_conn.close()

    timed_out = False
    message: tuple | None = None
    try:
        if parent_conn.poll(timeout):
            try:
                message = parent_conn.recv()
            except EOFError:
                message = None  # child died without sending a result - the crash case
        else:
            timed_out = True
            proc.terminate()
    finally:
        proc.join(_SHUTDOWN_GRACE_SECONDS)
        if proc.is_alive():
            proc.kill()
            proc.join(_SHUTDOWN_GRACE_SECONDS)
        parent_conn.close()

    if timed_out:
        raise TimeoutError(f"isolated call to {name} timed out after {timeout}s")

    if message is None:
        raise AsposeCrashError(
            f"isolated call to {name} crashed the worker process (exit code {proc.exitcode}); "
            "the input DWG is likely corrupt or malicious"
        )

    status, payload, *rest = message
    if status == "error":
        LOGGER.error("isolated call to %s raised:\n%s", name, rest[0] if rest else "")
        raise payload

    return payload
