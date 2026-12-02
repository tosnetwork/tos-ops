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
