import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
METRICS = (("entailment", "원문 충실도", "SUPPORTED"), ("coverage", "정보 포괄성", "COVERED"))
BRANCHES = (("audio", "음성 자막 기반 Claim"), ("visual", "시각 정보 기반 Claim"))


def score(records):
    out = {}
    for metric, _, ok_label in METRICS:
        for branch, _ in BRANCHES:
            labels = [r["label"] for r in records if r["metric"] == metric and r["branch"] == branch]
            n = len(labels)
            out[metric, branch] = {"n": n, "ok": labels.count(ok_label), "undetermined": labels.count("UNDETERMINED"),
                                   "pct": labels.count(ok_label) / n * 100 if n else None}
    return out


def pct(v):
    return "산출 불가" if v is None else f"{v:.1f}%"


def report(scores, n_videos, missing, dropped):
    head = "| 지표 | " + " | ".join(name for _, name in BRANCHES) + " |"
    lines = ["# 주장 추출 평가", "", head, "|---|---|---|"]
    for metric, name, _ in METRICS:
        lines.append(f"| {name} | " + " | ".join(pct(scores[metric, b]["pct"]) for b, _ in BRANCHES) + " |")
    lines += ["", "| 항목 | " + " | ".join(name for _, name in BRANCHES) + " |", "|---|---|---|"]
    for metric, unit in (("entailment", "Claim 수"), ("coverage", "대상 정보 수")):
        lines.append(f"| {unit} | " + " | ".join(str(scores[metric, b]["n"]) for b, _ in BRANCHES) + " |")
    for metric, name, _ in METRICS:
        lines.append(f"| {name} 판단 불가 | "
                     + " | ".join(str(scores[metric, b]["undetermined"]) for b, _ in BRANCHES) + " |")
    for metric, name, _ in METRICS:
        lines.append(f"| {name} 판정 누락(판단 불가에 포함) | "
                     + " | ".join(str(missing[metric, b]) for b, _ in BRANCHES) + " |")
    lines += ["", f"- 영상 수: {n_videos}", f"- 입력에 없는 ID라 버린 판정: {dropped}"]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "results" / "judgments" / "gpt-5.6-sol"
    files = sorted(folder.glob("*.json"))
    judged = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    records = [r for d in judged for r in d["records"]]
    missing = Counter((m["metric"], m["branch"]) for d in judged for m in d["missing"])
    dropped = sum(len(d["dropped"]) for d in judged)
    text = report(score(records), len(files), missing, dropped)
    (HERE / "results" / "report.md").write_text(text, encoding="utf-8")
    print(text)
