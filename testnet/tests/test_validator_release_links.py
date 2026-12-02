import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

FILE = Path(__file__).resolve().parents[1] / "release" / "check-release-links.py"
SPEC = importlib.util.spec_from_file_location("check_release_links", FILE)
links = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(links)


def test_link_evidence_covers_every_published_executable(tmp_path):
    traces, build, cargo, release = (tmp_path / n for n in ("traces", "build", "cargo", "release"))
    traces.mkdir()
    release.mkdir()
    outputs = {Path(p).name: build / p for p in links.NODE_OUTPUTS}
    outputs["tosctl"] = cargo / "build" / "tosctl" / "a1b2" / "out" / "tosctl"
    for name, output in outputs.items():
        (release / name).write_text(name)
        trace = {
            "output": str(output),
            "output_sha256": hashlib.sha256(name.encode()).hexdigest(),
            "inputs": [{"path": "input.o", "resolved": "/work/input.o", "sha256": "a" * 64}],
        }
        (traces / f"{name}.json").write_text(json.dumps(trace))

    assert links.verify_links(traces, build, cargo, release).keys() == outputs.keys()
    (traces / "test-pq-slhdsa-vectors.json").unlink()
    with pytest.raises(ValueError, match="no matching linker record for: test-pq-slhdsa-vectors"):
        links.verify_links(traces, build, cargo, release)
    (release / "tosctl").write_text("a different binary")
    with pytest.raises(ValueError, match="test-pq-slhdsa-vectors, tosctl"):
        links.verify_links(traces, build, cargo, release)


def test_cargo_linker_pins_bfd_even_when_rustc_requests_lld(tmp_path, monkeypatch):
    import subprocess
    import sys

    wrapper = FILE.parent.parent / "scripts" / "trace-release-link.py"
    spec = importlib.util.spec_from_file_location("trace_release_link", wrapper)
    trace_link = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(trace_link)
    output, input_file = tmp_path / "helper", tmp_path / "helper.o"
    output.write_bytes(b"linked build helper")
    input_file.write_bytes(b"object")
    monkeypatch.setenv("TOS_LINK_TRACE_DIR", str(tmp_path))
    monkeypatch.setattr(
        sys, "argv", [str(wrapper), "-fuse-ld=lld", str(input_file), "-o", str(output)]
    )

    def run(command, **kwargs):
        assert command[0] == "/usr/bin/gcc-13"
        assert command[-1] == "-fuse-ld=bfd"
        return subprocess.CompletedProcess(
            command, 0, f"GNU ld (GNU Binutils) 2.42\n{input_file}\n".encode(), b""
        )

    monkeypatch.setattr(trace_link.subprocess, "run", run)
    assert trace_link.main() == 0
    (logged,) = (json.loads(p.read_text()) for p in tmp_path.glob("*.json"))
    assert logged["output_sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
