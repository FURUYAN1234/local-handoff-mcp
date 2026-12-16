"""Cross-process locks for the local installer and dashboard."""
from contextlib import contextmanager
import errno
import os
import time

BYTE = 1 << 30  # Leave the small dashboard identity document readable by other processes.

if os.name == "nt":
    import msvcrt
else:
    import fcntl


@contextmanager
def exclusive_lock(stream, *, blocking=True):
    if os.name != "nt":
        flags = fcntl.LOCK_EX
        if not blocking:
            flags |= fcntl.LOCK_NB
        fcntl.flock(stream, flags)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)
        return

    offset = stream.tell()
    stream.seek(BYTE)
    # Windows locks a byte even past the end of a file, without extending it.
    deadline = time.monotonic() + 30
    while True:
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            break
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EDEADLK):
                raise
            if not blocking or time.monotonic() >= deadline:
                raise BlockingIOError(errno.EAGAIN, "Local Handoff MCP is busy.") from error
            time.sleep(0.1)
    stream.seek(offset)
    try:
        yield
    finally:
        stream.seek(BYTE)
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
