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
    ids=[
        "secret",
        "account-number",
        "large-file",
        "notebook-output",
        "html-embedded-data",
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


@pytest.mark.parametrize("quotes", ["", '"'])
def test_credential_assignment_is_detected(tmp_path, quotes):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "settings.yaml").write_text(
        "api_key: " + quotes + "synthetic" * 3 + quotes
    )
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    result = subprocess.run(
        [sys.executable, CHECK, "--staged"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "secret" in result.stdout


@pytest.mark.parametrize("value", ["", "c3ludGhldGlj="])
def test_example_env_rejects_nonempty_assignment(tmp_path, value):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".env.example").write_text("CUSTOM_TOKEN=" + value + "\n")
    subprocess.run(["git", "add", "--force", ".env.example"], cwd=tmp_path, check=True)
    result = subprocess.run(
        [sys.executable, CHECK, "--staged"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == bool(value)
    assert ("example-env-has-values" in result.stdout) == bool(value)


def test_commit_range_detects_credential_removed_before_head(tmp_path):
    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=Synthetic",
                "-c",
                "user.email=synthetic@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=tmp_path,
            text=True,
        ).strip()

    git("init", "-q")
    git("commit", "--allow-empty", "-qm", "base")
    base = git("rev-parse", "HEAD")
    (tmp_path / "settings.txt").write_text("AK" + "IA" + "A1" * 8)
    git("add", "settings.txt")
    git("commit", "-qm", "add synthetic credential")
    git("rm", "settings.txt")
    git("commit", "-qm", "remove synthetic credential")
    result = subprocess.run(
        [sys.executable, CHECK, "--base", base],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "'settings.txt' secret [matches redacted]" in result.stdout
