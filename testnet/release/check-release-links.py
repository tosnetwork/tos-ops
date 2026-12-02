#!/usr/bin/env python3
"""Match the published executables to the outputs of their recorded links."""

import hashlib
import json
import re
import sys
from pathlib import Path

NODE_OUTPUTS = (
    "utils/generate-random-id",
    "lite-client/lite-client",
    "crypto/pq/tos-pq-consensus-key",
    "validator-engine/validator-engine",
    "validator-engine-console/validator-engine-console",
    "crypto/pq/test-pq-slhdsa-vectors",
)
DIGEST = re.compile(r"[a-f0-9]{64}")


def verify_links(traces: Path, node_build: Path, cargo_release: Path, release: Path) -> dict[str, str]:
    expected = {node_build.resolve() / path: Path(path).name for path in NODE_OUTPUTS}
    cargo_release = cargo_release.resolve()
    selected = {}
    for path in sorted(traces.glob("*.json")):
        trace = json.loads(path.read_text())
        output = Path(trace["output"])
        name = expected.get(output)
        if output.is_relative_to(cargo_release) and re.fullmatch(
            r"(?:deps/tosctl-[a-f0-9]+|build/tosctl/[a-f0-9]+/out/tosctl)",
            output.relative_to(cargo_release).as_posix(),
        ):
            name = "tosctl"
        if name is None:
            continue
        with (release / name).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if trace["output_sha256"] != digest:
            continue
        inputs = trace["inputs"]
        if not inputs or not all(
            item.get("path")
            and Path(item["resolved"]).is_absolute()
            and DIGEST.fullmatch(item["sha256"])
            for item in inputs
        ):
            raise ValueError(f"{name}: invalid linker inputs in {path.name}")
        if name in selected:
            raise ValueError(f"{name}: multiple linker records match the published executable")
        selected[name] = path.name
    missing = sorted((set(expected.values()) | {"tosctl"}) - selected.keys())
    if missing:
        raise ValueError("no matching linker record for: " + ", ".join(missing))
    return selected


if __name__ == "__main__":
    try:
        print(json.dumps(verify_links(*map(Path, sys.argv[1:])), sort_keys=True, indent=2))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"release link evidence refused: {exc}")
