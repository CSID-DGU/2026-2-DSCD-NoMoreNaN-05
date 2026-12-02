"""부분 판정을 코드로 합친다: 최종 라벨, 결과 행, 영상별 공식 정보·집계, 요약.

최종 라벨: DISCLAIMER가 있으면 DISCLAIMER, 아니면 VIOLATION > OVERCLAIM > UNCLEAR > SUPPORTED > OUT_OF_SCOPE.
"""
from collections import Counter

from ..labels import DISCLAIMER, LABEL_ORDER, LABELS, UNCLEAR

CLAIM_PARSED = ("ingredients", "effect", "quantity", "intake_basis")
CLAIM_TIME = ("t_start", "t_end")
PRODUCT_FIELDS = ("product_ref", "product_name", "brand_name", "manufacturer_name", "manufacturing_report_number")
NO_TARGET = {"target": None, "claim_value": None, "evidence": [], "skill": None, "part": None}
NOT_VERIFIED = {"status": UNCLEAR, "code": "NOT_VERIFIED", "reason": "Worker 판정 없이 검증이 끝남", **NO_TARGET}


def final_label(statuses: list[str]) -> str:
    if DISCLAIMER in statuses:
        return DISCLAIMER
    return next(label for label in LABEL_ORDER if label in statuses)


def a_part(label: str, checks: list[dict]) -> dict:
    return {"label": label, "reason_codes": list(dict.fromkeys(c["code"] for c in checks if c["status"] == label)),
            "checks": checks}


def build_row(video_id: str, claim: dict, outcome: dict) -> dict:
    row = {"video_id": video_id, "product_ref": claim.get("product_ref"), "claim_id": claim["claim_id"],
           "text": claim["text"], **{f: claim.get(f) for f in CLAIM_TIME},
           "parsed": {f: claim.get(f) for f in CLAIM_PARSED}}
    direct = outcome["direct"]
    if direct is not None:
        checks = [] if direct["status"] == DISCLAIMER else [{**direct, **NO_TARGET}]
        return {**row, "final_label": direct["status"], "decided_by": [], "skipped_reason": None,
                "A": a_part(direct["status"], checks), "B": None}
    if outcome["skipped_reason"]:
        return {**row, "final_label": UNCLEAR, "decided_by": [], "skipped_reason": outcome["skipped_reason"],
                "A": None, "B": None}
    checks = outcome["checks"] or [NOT_VERIFIED]
    label = final_label([c["status"] for c in checks])
    by = list(dict.fromkeys(c["skill"] for c in checks if c["status"] == label and c["skill"]))
    return {**row, "final_label": label, "decided_by": by, "skipped_reason": None, "A": a_part(label, checks),
            "B": None}


def video_summary(rows: list[dict]) -> dict:
    labels = Counter(r["final_label"] for r in rows)
    return {"claims": len(rows), "labels": {label: labels[label] for label in LABELS if labels[label]}}


def video_info(video: dict, rows: list[dict]) -> dict:
    """영상 한 편의 공식 정보와 집계. rows 가운데 이 영상의 행만 센다."""
    products = []
    for p in video["products"]:
        info = {k: p.get(k) for k in PRODUCT_FIELDS}
        info["match_status"] = p["match"]["status"]
        info["DB"] = p.get("DB")
        products.append(info)
    mine = [r for r in rows if r["video_id"] == video["video_id"]]
    return {"video_id": video["video_id"], "url": video.get("url"), "title": video.get("title"), "products": products,
            "summary": video_summary(mine)}


def summarize(rows: list[dict]) -> dict:
    labels = Counter(r["final_label"] for r in rows)
    return {
        "claims": len(rows),
        "labels": {label: labels[label] for label in LABELS if labels[label]},
        "decided_by": dict(Counter("+".join(r["decided_by"]) or "SKIPPED" for r in rows)),
        "skipped": dict(Counter(r["skipped_reason"] for r in rows if r["skipped_reason"])),
    }
