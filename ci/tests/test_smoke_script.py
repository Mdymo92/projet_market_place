"""Contrôles statiques de ci/smoke-test.sh.

Le script tourne avec `set -o pipefail`. Dans `producteur | grep -q motif`, grep sort à la première
correspondance ; si le producteur a encore à écrire, il reçoit SIGPIPE ("echo: write error: Broken pipe"), le
pipeline échoue et le contrôle affiche "missing" alors que la ligne est là. Utiliser une here-string
(`grep -q motif <<<"$VAR"`) ou un grep qui lit tout (`grep motif >/dev/null`).
Les commandes dans `bash -c "..."` tournent dans un shell enfant sans pipefail, elles ne sont donc pas concernées.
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
