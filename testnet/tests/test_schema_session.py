"""The selected schemas remain available without pytest's optional cache plugin."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("cache_enabled", [False, True])
@pytest.mark.parametrize("relative_root", [False, True])
def test_selected_schemas_without_cacheprovider(
    tmp_path, monkeypatch, cache_enabled, relative_root
):
    root = os.environ.get("TOS_ROOT")
    if not root:
        pytest.skip("requires a selected schema checkout")
    if relative_root:
        root = os.path.relpath(root)
        assert not Path(root).is_absolute()
        monkeypatch.setenv("TOS_ROOT", root)
    shutil.copyfile(Path(__file__).resolve().parents[2] / "conftest.py", tmp_path / "conftest.py")
    (tmp_path / "test_tiny.py").write_text(
        "def test_generated_schema():\n"
        "    from pathlib import Path\n"
        "    import tosapi.lite_api\n"
        '    Path("generated-path").write_text(tosapi.lite_api.__file__)\n'
    )
    command = [sys.executable, "-m", "pytest", "-q"]
    if not cache_enabled:
        command.extend(["-p", "no:cacheprovider"])
    root = str(Path(root).resolve())
    result = subprocess.run(
        command,
        cwd=tmp_path,
        env={**os.environ, "TOS_ROOT": root},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout

    generated = Path((tmp_path / "generated-path").read_text())
    assert not generated.exists(), "session cleanup must remove the generated schemas"
    assert generated.is_relative_to(tmp_path / ".pytest_cache") == cache_enabled
