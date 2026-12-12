import json
import sys
from collections import Counter
from pathlib import Path

from score import BRANCHES, METRICS, score

HERE = Path(__file__).resolve().parent


def load(path):
    items = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            key = (r["video_id"], r["branch"], r["metric"], r["item_id"])
            if key in items:
                sys.exit(f"{path}: 키 중복 {key}")
            items[key] = r
    return items


def kappa(a, b):
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[l] * cb[l] for l in ca) / n / n
    return None if pe == 1 else (po - pe) / (1 - pe)


def compare(x, y, metric):
    keys = sorted(k for k in x if k[2] == metric)
    a = [x[k]["label"] for k in keys]
    b = [y[k]["label"] for k in keys]
    if not keys:
        return 0, None, None
    return len(keys), sum(p == q for p, q in zip(a, b)) / len(keys) * 100, kappa(a, b)


def fmt(v, suffix=""):
    return "산출 불가" if v is None else f"{v:.{1 if suffix else 3}f}{suffix}"


if __name__ == "__main__":
    paths = sys.argv[1:]
    data = {Path(p).stem: load(p) for p in paths}
    names = list(data)
    raters, judges = names[:2], names[2:]
    ref = set(data[names[0]])
    bad = [(n, len(ref - set(d)), len(set(d) - ref)) for n, d in data.items() if set(d) != ref]
    if bad:
        sys.exit("항목 집합이 다름 (기준: " + names[0] + ")\n"
                 + "\n".join(f"{n}: 빠진 항목 {m}개, 남는 항목 {e}개" for n, m, e in bad))

    metric_names = {m: name for m, name, _ in METRICS}
    lines = ["# Judge 타당성 검증", "", f"- 비교 항목 수: {len(ref)}", "", "## 평가자 간 점수 차이", "",
             "| 지표 | 출처 | " + " | ".join(raters) + " | 차이 |", "|---|---|---|---|---|"]
    sa, sb = (score(list(data[r].values())) for r in raters)
    for metric, name, _ in METRICS:
        for branch, bname in BRANCHES:
            a, b = sa[metric, branch]["pct"], sb[metric, branch]["pct"]
            diff = None if a is None or b is None else abs(a - b)
            lines.append(f"| {name} | {bname} | {fmt(a, '%')} | {fmt(b, '%')} | {fmt(diff, '%p')} |")

    lines += ["", "## 일치율과 κ", "", "| 비교 | 지표 | 항목 수 | 일치율 | κ |", "|---|---|---|---|---|"]
    for metric in metric_names:
        n, agree, k = compare(data[raters[0]], data[raters[1]], metric)
        lines.append(f"| {raters[0]} – {raters[1]} | {metric_names[metric]} | {n} | {fmt(agree, '%')} | {fmt(k)} |")
    means = {}
    for j in judges:
        agrees = []
        for r in raters:
            for metric in metric_names:
                n, agree, k = compare(data[j], data[r], metric)
                if agree is not None:
                    agrees.append(agree)
                lines.append(f"| {j} – {r} | {metric_names[metric]} | {n} | {fmt(agree, '%')} | {fmt(k)} |")
        means[j] = sum(agrees) / len(agrees)

    if judges:
        best = max(means, key=means.get)
        lines += ["", "## Judge별 평균 일치율 (평가자 2명 × 지표 2개)", "", "| Judge | 평균 일치율 |", "|---|---|"]
        lines += [f"| {j}{' (최고)' if j == best else ''} | {m:.1f}% |" for j, m in means.items()]
    text = "\n".join(lines) + "\n"
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "validation.md").write_text(text, encoding="utf-8")
    print(text)
