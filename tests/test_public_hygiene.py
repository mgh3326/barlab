import subprocess
import sys
from pathlib import Path

import pytest

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "check_public.py"


@pytest.mark.parametrize(
    ("rule", "payload"),
    [
        ("secret", "AK" + "IA" + "A1" * 8),
        ("account-number", "account_number: " + "1" * 8 + "-00"),
        ("large-file", "x" * (1024 * 1024 + 1)),
        ("notebook-output", '{"cells":[{"outputs":[{"text":"synthetic"}]}]}'),
        ("html-embedded-data", '<script type="application/json">[1]</script>'),
    ],
)
def test_hook_checks_staged_content_and_redacts_matches(tmp_path, rule, payload):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    name = {"notebook-output": "test.ipynb", "html-embedded-data": "test.html"}.get(
        rule, "test.txt"
    )
    target = tmp_path / name
    target.write_text(payload)
    subprocess.run(["git", "add", name], cwd=tmp_path, check=True)
    target.write_text("clean working copy")
    result = subprocess.run(
        [sys.executable, CHECK, "--staged"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert rule in result.stdout
    assert payload not in result.stdout
