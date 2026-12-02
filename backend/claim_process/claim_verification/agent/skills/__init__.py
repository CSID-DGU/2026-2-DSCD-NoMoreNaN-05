"""Skill 파일(<이름>.md): frontmatter의 name·description은 Orchestrator가, 본문은 Worker가 읽는다."""
from pathlib import Path

DIR = Path(__file__).resolve().parent
NAMES = ("ingredient", "amount", "approval", "efficacy", "restricted-wording")


def read(name: str) -> tuple[dict, str]:
    _, head, body = (DIR / f"{name}.md").read_text(encoding="utf-8").split("---\n", 2)
    meta = dict(line.split(": ", 1) for line in head.strip().splitlines())
    return meta, body.strip()
