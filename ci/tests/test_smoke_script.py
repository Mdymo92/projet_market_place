"""Static checks of ci/smoke-test.sh.

The script runs with `set -o pipefail`. In `producer | grep -q pattern`, grep exits at the first
match; when the producer has more to write it gets SIGPIPE ("echo: write error: Broken pipe"), the
pipeline fails and the check reads "missing" although the line is there. Use a here-string
(`grep -q pattern <<<"$VAR"`) or a grep that reads everything (`grep pattern >/dev/null`).
Commands inside `bash -c "..."` run in a child shell without pipefail, so they are left alone.
"""

import re
from pathlib import Path

SMOKE = Path(__file__).resolve().parents[2] / "ci" / "smoke-test.sh"


def early_exit_pipes(text: str) -> list[str]:
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        code = re.sub(r'bash -c "[^"]*"', "", line)
        if re.search(r"\|\s*grep\s+-[a-zA-Z]*q", code):
            found.append(f"{number}: {line.strip()}")
    return found


def test_smoke_script_uses_pipefail():
    assert "set -uo pipefail" in SMOKE.read_text(encoding="utf-8")


def test_no_grep_q_at_the_end_of_a_pipe():
    assert early_exit_pipes(SMOKE.read_text(encoding="utf-8")) == []


def test_the_rule_finds_the_broken_form():
    broken = 'check "x" "$(echo "$CONS" | grep -q "^t/" || echo missing)" ok\n'
    fixed = 'check "x" "$(grep -q "^t/" <<<"$CONS" || echo missing)" ok\n'
    child = 'wait_for "x" 10 bash -c "curl -s url | grep -q ok"\n'
    assert len(early_exit_pipes(broken)) == 1
    assert early_exit_pipes(fixed) == []
    assert early_exit_pipes(child) == []
