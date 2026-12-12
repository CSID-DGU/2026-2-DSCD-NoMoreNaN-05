import json
import sys
from pathlib import Path

from metrics import evaluate

LABELS = ("DISCLAIMER", "VIOLATION", "OVERCLAIM", "UNCLEAR", "SUPPORTED", "OUT_OF_SCOPE")
MISSING = "MISSING"
HERE = Path(__file__).resolve().parent


def load(path):
    return json.loads(Path(path).read_bytes().decode("utf-8-sig"))


def index(rows, name):
    out = {}
    for r in rows:
        key = (r["video_id"], r["product_ref"], r["claim_id"])
        if key in out:
            sys.exit(f"{name} 키 중복: {key}")
        out[key] = r
    return out


def report(m, n_gold, n_matched, n_extra):
    labels = LABELS + (MISSING,)
    lines = ["# 판정 평가", "", f"- 정답 Claim 수: {n_gold}", f"- 예측과 매칭된 수: {n_matched}",
             f"- 예측 없음(MISSING): {n_gold - n_matched}", f"- 정답에 없는 예측: {n_extra}",
             f"- Accuracy: **{m['accuracy']:.1%}**", f"- Macro F1: **{m['macro_f1']:.3f}**",
             "", "| 라벨 | 정답 수 | 예측 수 | Precision | Recall | F1 |", "|---|---|---|---|---|---|"]
    for l in LABELS:
        v = m["labels"][l]
        lines.append(f"| {l} | {v['support']} | {v['predicted']} | {v['precision']:.1%} | {v['recall']:.1%} "
                     f"| {v['f1']:.3f} |")
    lines += ["", "혼동행렬 (행 = 정답, 열 = 예측)", "",
              "| 정답 \\ 예측 | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)]
    for g in LABELS:
        lines.append(f"| {g} | " + " | ".join(str(m["confusion"][g][p]) for p in labels) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    pred_path = sys.argv[1]
    gold_path = sys.argv[2] if len(sys.argv) > 2 else HERE / "data" / "claims_with_db_labeled.json"
    gold = index([{"video_id": v["video_id"], **c} for v in load(gold_path) for c in v["claims"]], "정답")
    pred = index(load(pred_path)["results"], "예측")

    rows = []
    for key, g in gold.items():
        p = pred.get(key, {})
        rows.append({"video_id": key[0], "product_ref": key[1], "claim_id": key[2], "text": g["text"],
                     "gold": g["gold_label"], "pred": p.get("final_label", MISSING),
                     "decided_by": p.get("decided_by"), "skipped_reason": p.get("skipped_reason")})
    m = evaluate([(r["gold"], r["pred"]) for r in rows], LABELS + (MISSING,))
    n_matched = sum(k in pred for k in gold)

    out = HERE / "results"
    out.mkdir(exist_ok=True)
    text = report(m, len(gold), n_matched, len(set(pred) - set(gold)))
    (out / "report.md").write_text(text, encoding="utf-8")
    (out / "errors.json").write_text(json.dumps([r for r in rows if r["gold"] != r["pred"]], ensure_ascii=False,
                                                indent=2), encoding="utf-8")
    print(text)
