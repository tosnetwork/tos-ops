#!/usr/bin/env python3
"""Run the selected compiler driver and record ld's actual inputs."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> int:
    arguments = sys.argv[1:]
    # CMake passes its Clang driver as argv[1]. Cargo calls us as its linker.
    linker_flags = []
    if arguments and Path(arguments[0]).name in {"clang-21", "clang++-21"}:
        driver, *arguments = arguments
    else:
        driver = "/usr/bin/gcc-13"
        # Cargo may use the same linker for host build scripts and proc macros.
        # They do not inherit target RUSTFLAGS and rustc can request LLD itself.
        linker_flags = ["-fuse-ld=bfd"]
    command = [driver, "-v", "-Wl,-v,--trace", *arguments, *linker_flags]
    completed = subprocess.run(command, capture_output=True, check=False)
    sys.stdout.buffer.write(completed.stdout)
    sys.stderr.buffer.write(completed.stderr)
    if completed.returncode:
        return completed.returncode

    digest_by_path = {}
    inputs = []
    trace = completed.stdout.decode(errors="replace").splitlines()
    linker = next((line for line in trace if line.startswith("GNU ld ")), None)
    if linker is None:
        sys.exit("the link did not report GNU ld")
    for line in trace:
        path = Path(line)
        if not path.is_file():
            continue
        resolved = path.resolve()
        if resolved not in digest_by_path:
            with resolved.open("rb") as stream:
                digest_by_path[resolved] = hashlib.file_digest(stream, "sha256").hexdigest()
        inputs.append({"path": line, "resolved": str(resolved), "sha256": digest_by_path[resolved]})
    if not inputs:
        sys.exit("ld succeeded but its trace reported no input files")
    try:
        output = Path(arguments[arguments.index("-o") + 1]).resolve(strict=True)
    except (ValueError, IndexError, OSError):
        sys.exit("ld succeeded but the linked output could not be identified")
    with output.open("rb") as stream:
        output_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    with tempfile.NamedTemporaryFile(
        mode="w", dir=os.environ["TOS_LINK_TRACE_DIR"], suffix=".json", delete=False
    ) as log:
        json.dump(
            {
                "cwd": os.getcwd(),
                "command": command,
                "linker": linker,
                "driver_output": completed.stderr.decode(errors="replace"),
                "inputs": inputs,
                "output": str(output),
                "output_sha256": output_sha256,
            },
            log,
            indent=2,
        )
        log.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
