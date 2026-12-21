"""The journal check of enable-elections.sh must not depend on how much the task logged.

Under `set -o pipefail`, `producer | grep -q PATTERN` has status 141 when grep
exits at its first match while the producer still writes: a match is then read
as a failure. The script reads the journal into a variable and greps that.
"""

import re
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "enable-elections.sh"


def test_the_pattern_the_script_avoids_really_fails():
    # The red half: this is the form the script used, on a large input.
    old = "set -o pipefail; seq 1 200000 | grep -qE '^5$'"
    assert subprocess.run(["bash", "-c", old]).returncode == 141


def test_the_journal_check_matches_on_a_large_journal():
    new = (
        "set -euo pipefail; recent=$(seq 1 200000 | sed 's/^5$/no active elections/'); "
        "grep -E 'opened nominator pool|no active elections|submitted|stake' <<< \"$recent\" >/dev/null"
    )
    assert subprocess.run(["bash", "-c", new]).returncode == 0


def test_the_script_has_no_early_exit_grep_at_the_end_of_a_pipeline():
    text = SCRIPT.read_text()
    assert "set -euo pipefail" in text
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    joined = code.replace("\\\n", " ")
    assert not re.search(r"\|\s*grep\s+-[a-zA-Z]*q", joined)
    assert 'recent=$(journalctl -u "$UNIT"' in text
