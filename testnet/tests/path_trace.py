"""What a piece of code does to the file system, recorded while it runs.

`recording()` wraps the calls through which Python code opens, creates, renames,
links, removes and locks files (the functions of `os`, `io.open`/`open` and
`fcntl.flock`; pathlib goes through the same ones) and notes each path with the
kind of access. Existence and type tests (`stat`) are not recorded: they open
nothing. A program started by the code is another process and is not seen.

It also notes every path handed to `testnet_lib.check_entry`, the one place
through which a writer, or whoever answers for a writer, validates what stands
at a path before it is written.
"""

import builtins
import contextlib
import fcntl
import io
import os
import shutil
import stat
from pathlib import Path

import pytest
import testnet_lib as lib

READ, LIST = "read", "list"
WRITE, LOCK, CREATE_DIR, ONTO, REMOVE = "write", "lock", "create-dir", "onto", "remove"
# The kinds of access that change, or wait on, what stands at the path.
CHANGING = (WRITE, LOCK, CREATE_DIR, ONTO, REMOVE)


class Trace:
    """Accesses in order, as (kind, absolute path), and validations as
    (kind of path, absolute path)."""

    def __init__(self):
        self.accesses: list[tuple[str, str]] = []
        self.validated: list[tuple[str, str]] = []
        # Set while the stand-in for another process works: the owner's tool.
        self.elsewhere = False

    def note(self, kind: str, path) -> None:
        if isinstance(path, int) or self.elsewhere:
            return
        self.accesses.append((kind, os.path.abspath(os.fspath(path))))

    def under(self, root: Path, kinds=CHANGING) -> dict[str, set[str]]:
        """path relative to `root` -> the kinds of access it had, for the kinds asked."""
        found: dict[str, set[str]] = {}
        for kind, path in self.accesses:
            if kind in kinds and Path(path).is_relative_to(root):
                found.setdefault(str(Path(path).relative_to(root)), set()).add(kind)
        return found

    def outside(self, root: Path, kinds=CHANGING) -> set[str]:
        return {p for k, p in self.accesses if k in kinds and not Path(p).is_relative_to(root)}

    def validated_under(self, root: Path) -> dict[str, set[str]]:
        found: dict[str, set[str]] = {}
        for kind, path in self.validated:
            if Path(path).is_relative_to(root):
                found.setdefault(str(Path(path).relative_to(root)), set()).add(kind)
        return found


def writes(mode: str) -> bool:
    return any(letter in mode for letter in "wax+")


def path_of(fd: int) -> str:
    return os.readlink(f"/proc/self/fd/{fd}")


@contextlib.contextmanager
def recording():
    trace = Trace()
    real = {
        (module, name): getattr(module, name)
        for module, names in (
            (os, "open mkdir replace rename link unlink rmdir symlink scandir listdir"),
            (io, "open"),
            (builtins, "open"),
            (fcntl, "flock"),
            (lib, "check_entry"),
        )
        for name in names.split()
    }

    def os_open(path, flags, mode=0o777, **more):
        changing = flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
        trace.note(WRITE if changing else READ, path)
        return real[os, "open"](path, flags, mode, **more)

    def opened(which):
        def open_(file, mode="r", *args, **kwargs):
            trace.note(WRITE if writes(mode) else READ, file)
            return real[which, "open"](file, mode, *args, **kwargs)

        return open_

    def one(kind, module, name):
        def call(path=".", *args, **kwargs):
            trace.note(kind, path)
            return real[module, name](path, *args, **kwargs)

        return call

    def two(module, name):
        def call(source, target, *args, **kwargs):
            trace.note(REMOVE if name != "link" else READ, source)
            trace.note(ONTO, target)
            return real[module, name](source, target, *args, **kwargs)

        return call

    def symlink(source, target, *args, **kwargs):
        trace.note(ONTO, target)
        return real[os, "symlink"](source, target, *args, **kwargs)

    def flock(fd, operation):
        descriptor = fd if isinstance(fd, int) else fd.fileno()
        if not operation & fcntl.LOCK_UN and stat.S_ISREG(os.fstat(descriptor).st_mode):
            trace.accesses.append((LOCK, path_of(descriptor)))
        return real[fcntl, "flock"](fd, operation)

    def check_entry(path, kind):
        trace.validated.append((kind, os.path.abspath(os.fspath(path))))
        return real[lib, "check_entry"](path, kind)

    wrapped = {
        (os, "open"): os_open,
        (io, "open"): opened(io),
        (builtins, "open"): opened(builtins),
        (os, "mkdir"): one(CREATE_DIR, os, "mkdir"),
        (os, "unlink"): one(REMOVE, os, "unlink"),
        (os, "rmdir"): one(REMOVE, os, "rmdir"),
        (os, "scandir"): one(LIST, os, "scandir"),
        (os, "listdir"): one(LIST, os, "listdir"),
        (os, "replace"): two(os, "replace"),
        (os, "rename"): two(os, "rename"),
        (os, "link"): two(os, "link"),
        (os, "symlink"): symlink,
        (fcntl, "flock"): flock,
        (lib, "check_entry"): check_entry,
    }
    try:
        for (module, name), function in wrapped.items():
            setattr(module, name, function)
        yield trace
    finally:
        for (module, name), function in real.items():
            setattr(module, name, function)


# ---------------------------------------------------------------- a command against its answer
#
# A command of the ceremony is run once until it is about to move value: until it
# asks the owner's tool to prepare a request or to send an order, or hands a
# message of the bootstrap wallet to the chain. What it changed or locked on the
# way is its trace. The answer that others read about that command ("would it go
# on now") is traced in the same state.


class Stopped(BaseException):
    """The command is about to move value."""


def moves_value(command: list[str]) -> bool:
    """Whether this call of the owner's tool prepares a request or sends an order;
    a look at what became of one, or at the wallet's identity, does neither."""
    return "prepare" in command or ("submit" in command and "--no-broadcast" not in command)


@contextlib.contextmanager
def stopping_before_value_moves(seat, trace: Trace | None = None):
    """`seat` is the test's ceremony: its `runner` runs the owner's tool, its
    `chain.send` takes a message. What the stand-in for the tool does while it is
    asked something else is the work of another process and is kept out of
    `trace`."""
    runner, send = seat.runner, seat.chain.send

    def run(command, **options):
        if moves_value(command):
            raise Stopped()
        if trace is not None:
            trace.elsewhere = True
        try:
            return runner(command, **options)
        finally:
            if trace is not None:
                trace.elsewhere = False

    def stop(*args, **kwargs):
        raise Stopped()

    seat.runner, seat.chain.send = run, stop
    try:
        yield
    finally:
        seat.runner, seat.chain.send = runner, send


def traces(seat, ask, command) -> tuple[Trace, Trace]:
    """(what the answer did, what the command did before it moved value)."""
    with recording() as asked:
        ask()
    with recording() as ran, stopping_before_value_moves(seat, ran):
        with pytest.raises(Stopped):
            command()
    return asked, ran


def unvalidated(ceremony: Path, asked: Trace, ran: Trace) -> list[str]:
    """Why the answer does not cover the command: every path the command changes
    or locks before it moves value must have been handed to lib.check_entry by the
    command's own writer and, with the same kind, by the answer; it must lie in
    the ceremony's directory itself or in a directory the answer validated as a
    private one; and nothing outside the ceremony's directory is changed."""
    found = [f"{path} is outside the ceremony" for path in sorted(ran.outside(ceremony))]
    by_writer, by_answer = ran.validated_under(ceremony), asked.validated_under(ceremony)
    for path, accesses in sorted(ran.under(ceremony).items()):
        how = ", ".join(sorted(accesses))
        if path not in by_writer:
            found.append(f"{path} ({how}): its writer does not call lib.check_entry")
        elif not by_writer[path] <= by_answer.get(path, set()):
            found.append(f"{path} ({how}): the answer does not validate it as its writer does")
        parent = str(Path(path).parent)
        if parent != "." and lib.PRIVATE_DIR not in by_answer.get(parent, set()):
            found.append(f"{path} ({how}): the answer does not validate its directory")
    return found


def wrong_entries(kind: str) -> list[str]:
    """What can stand at a path of this kind and is not what its writer accepts."""
    if kind == lib.PRIVATE_DIR:
        return ["a file", "a symlink", "a symlink to nowhere", "open to others"]
    return ["a directory", "a symlink", "a symlink to nowhere"]


def put(ceremony: Path, aside: Path, path: str, kind: str, wrong: str) -> None:
    """Make `wrong` stand at `path`. What stood there goes to `aside`, and a
    symlink leads to it, so that only the entry's type differs."""
    target, original = ceremony / path, aside / "original"
    for parent in reversed(target.relative_to(ceremony).parents[:-1]):
        (ceremony / parent).mkdir(mode=0o700, exist_ok=True)
    if wrong == "open to others":
        target.mkdir(mode=0o700, exist_ok=True)
        target.chmod(0o755)
        return
    if os.path.lexists(target):
        target.rename(original)
    elif kind == lib.PRIVATE_DIR:
        original.mkdir(mode=0o700)
    else:
        original.write_bytes(b"")
    if wrong == "a file":
        target.write_bytes(b"")
    elif wrong == "a directory":
        target.mkdir(mode=0o700)
    elif wrong == "a symlink":
        target.symlink_to(original)
    else:
        assert wrong == "a symlink to nowhere"
        target.symlink_to(aside / "nowhere")


def keep(ceremony: Path, work: Path) -> Path:
    """A copy of the ceremony's directory as it is now."""
    kept = work / "ceremony-as-it-was"
    shutil.copytree(ceremony, kept, symlinks=True)
    return kept


def put_back(ceremony: Path, kept: Path) -> None:
    shutil.rmtree(ceremony)
    shutil.copytree(kept, ceremony, symlinks=True)


def each_wrong_entry(ceremony: Path, kept: Path, ran: Trace, work: Path):
    """For every path the command changed or locked and every wrong entry of its
    kind: the ceremony as `kept` holds it, the state the trace was taken in, with
    that entry in place, as (path, wrong)."""
    kinds = ran.validated_under(ceremony)
    number = 0
    for path in sorted(ran.under(ceremony)):
        for kind in sorted(kinds[path]):
            for wrong in wrong_entries(kind):
                number += 1
                aside = work / f"aside-{number}"
                aside.mkdir()
                put_back(ceremony, kept)
                put(ceremony, aside, path, kind, wrong)
                yield path, wrong
    put_back(ceremony, kept)
