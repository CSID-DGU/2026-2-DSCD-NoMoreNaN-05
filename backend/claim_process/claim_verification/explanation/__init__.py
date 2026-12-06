"""판정 결과(04_final_results.json)에 gpt-oss 설명문 explanation을 넣는다.

claim 행마다 LLM 호출 1회로 행 요약과 A.checks 항목별 설명을 함께 받는다. 입력은 행과 03_agent.json의 그 주장 기록이다.
모든 행이 성공한 뒤에만 파일을 덮어쓴다. 실패는 예외로 올린다.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path

from claim_process.claim_extraction import main as llm_main
from claim_process.claim_extraction.common import LLMClient, parse_json_object
from claim_process.claim_verification.labels import OVERCLAIM, VIOLATION
from files import load_json, save_json

from .prompts import (
    POPUP_SCHEMA,
    POPUP_SYSTEM,
    SYSTEM,
    explain_schema,
    format_popup,
    format_user,
)

LLM_BASE_URL = llm_main.LLM_BASE_URL
LLM_MODEL = "gpt-oss-120b"
REASONING_EFFORT = "low"
TEMPERATURE = 0.0
MAX_TOKENS = 1024
TIMEOUT = 300.0          # 초. urlopen 블로킹 작업 1회 상한
PARALLEL = 4             # llama-server 슬롯 수
EXPLANATION_CHARS = 140  # 설명 1개 길이 점검 상한


@contextmanager
def llm_server():
    proc = None
    try:
        try:
            proc = llm_main.start_llm(set())
            llm_main.wait_ready("LLM", proc, LLM_BASE_URL)
        except SystemExit as e:
            raise RuntimeError(f"LLM 서버 준비 실패: {e}") from e
        yield
    finally:
        llm_main.stop_server("LLM", proc)


def tools_used(trace: dict) -> list[dict]:
    """최종 판정에 쓰인 Worker의 Tool 입출력. 제품 정보 조회·법령 검색 결과는 checks의 evidence에 있으므로 뺀다."""
    latest = {}
    for c in trace["calls"]:
        if "result" in c:
            latest[(c["call"]["skill"], c["call"]["claim_part"])] = c["result"]
    return [{"skill": skill, "part": part, "tool": t["tool"], "input": t["input"],
             **({} if t["tool"] == "law_search" or t["tool"] == "dictionary" and t["input"].get("source") != "reference"
                else {"output": t["output"]})}
            for (skill, part), r in latest.items() if "checks" in r for t in r["tool_calls"]]


def build_input(row: dict, product: dict | None, trace: dict) -> dict:
    a = row["A"]
    return {"claim": {"id": row["claim_id"], "text": row["text"], "parsed": row["parsed"]},
            "product": ({"product_name": product["product_name"], "match_status": product["match_status"]}
                        if product else None),
            "final": {"label": row["final_label"], "decided_by": row["decided_by"],
                      "skipped_reason": row["skipped_reason"]},
            "A": None if a is None else {"label": a["label"], "reason_codes": a["reason_codes"],
                                         "checks": [{"n": i, **_without(ck)} for i, ck in enumerate(a["checks"])]},
            "tools": tools_used(trace)}


def explain_row(llm, payload: dict, n_checks: int) -> dict:
    raw = llm.chat(SYSTEM, format_user(payload), schema=explain_schema(n_checks))
    out = parse_json_object(raw)
    cid = payload["claim"]["id"]
    if not isinstance(out, dict):
        raise ValueError(f"설명 출력이 객체가 아님: {cid}")  # noqa: TRY004
    checks = out.get("checks")
    if not isinstance(checks, list) or len(checks) != n_checks:
        raise ValueError(f"checks 개수 불일치: {cid}")
    if any(not isinstance(t, str) or not t.strip() for t in [out.get("claim"), *checks]):
        raise ValueError(f"설명이 비었거나 문자열이 아님: {cid}")
    return out


def _without(d: dict) -> dict:
    return {k: v for k, v in d.items() if k != "explanation"}


def insert(row: dict, out: dict) -> dict:
    new = {}
    for k, v in _without(row).items():
        if k == "A" and v is not None:
            v = {**v, "checks": [{**_without(ck), "explanation": e} for ck, e in zip(v["checks"], out["checks"])]}
        new[k] = v
        if k == "skipped_reason":
            new["explanation"] = out["claim"]
    return new


def explain(final: dict, traces: list[dict], llm, parallel: int = PARALLEL) -> dict:
    rows = final["results"]
    products = {(v["video_id"], p["product_ref"]): p for v in final["videos"] for p in v["products"]}
    trace_index = {(t["video_id"], t["product_ref"], t["claim_id"]): t for t in traces}
    tasks = []
    for row in rows:
        k = (row["video_id"], row["product_ref"], row["claim_id"])
        payload = build_input(row, products.get(k[:2]), trace_index[k])
        tasks.append((payload, len(row["A"]["checks"]) if row["A"] else 0))
    outs = [None] * len(tasks)
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        index = {pool.submit(explain_row, llm, p, n): i for i, (p, n) in enumerate(tasks)}
        try:
            for f in as_completed(index):
                outs[index[f]] = f.result()
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise
    final["results"] = [insert(row, out) for row, out in zip(rows, outs)]
    return final


def popup_summary(rows: list[dict], llm) -> str:
    items = [{"label": r["final_label"], "text": r["text"], "explanation": r["explanation"]}
             for r in rows if r["final_label"] in (VIOLATION, OVERCLAIM)]
    v = sum(r["final_label"] == VIOLATION for r in rows)
    o = sum(r["final_label"] == OVERCLAIM for r in rows)
    case = "both" if v and o else "violation" if v else "overclaim" if o else "none"
    payload = {"counts": {"violation": v, "overclaim": o, "claims": len(rows)}, "items": items}
    out = parse_json_object(llm.chat(POPUP_SYSTEM, format_popup(case, payload), schema=POPUP_SCHEMA))
    text = out.get("summary") if isinstance(out, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise ValueError("팝업 요약이 비었거나 문자열이 아님")
    return text


def add_popup_summary(final: dict, llm) -> dict:
    for video in final["videos"]:
        rows = [r for r in final["results"] if r["video_id"] == video["video_id"]]
        video["popup_summary"] = popup_summary(rows, llm)
    return final


def run(run_dir: Path) -> dict:
    final = load_json(run_dir / "04_final_results.json")
    traces = load_json(run_dir / "03_agent.json")
    with llm_server():
        llm = LLMClient(LLM_BASE_URL, LLM_MODEL, TEMPERATURE, REASONING_EFFORT, max_tokens=MAX_TOKENS,
                        timeout=TIMEOUT)
        final = explain(final, traces, llm)
        final = add_popup_summary(final, llm)
    save_json(run_dir / "04_final_results.json", final)
    return final
