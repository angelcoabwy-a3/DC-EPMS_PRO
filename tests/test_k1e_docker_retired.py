"""K1e: the old Docker stack is retired (ADR-028 addendum 2).

The root docker-compose.yml published TimescaleDB on 5432 and the
backend on 8080 over non-internal networks, outside the IEC 62443 zone
model the twin enforces. These guards keep it from coming back and keep
the operator-facing launch docs from sending anyone to the retired
containers.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_root_compose_file_is_gone():
    assert not (ROOT / "docker-compose.yml").exists()
    assert not (ROOT / "docker-compose.yaml").exists()


def test_pre_commit_no_longer_names_it():
    assert "docker-compose" not in (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")


def test_launch_paths_do_not_start_the_retired_database():
    for rel in ("scripts/start.ps1", "CLAUDE.md"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "docker start epms-db" not in text, rel
        assert "docker run -d --name epms-db" not in text, rel


def test_claude_md_does_not_tell_agents_to_skip_hooks():
    # Whitespace collapsed: wrapped lines must not hide an instruction.
    words = " ".join((ROOT / "CLAUDE.md").read_text(encoding="utf-8").split())
    start = 0
    while (i := words.find("--no-verify", start)) != -1:
        before = words[max(0, i - 40) : i].lower()
        assert "never" in before or before.rstrip().endswith(" no"), words[max(0, i - 80) : i + 20]
        start = i + 1


def test_twin_stack_is_documented_as_the_full_stack():
    assert "deploy/dc-twin-infra/" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Podman twin" in (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
