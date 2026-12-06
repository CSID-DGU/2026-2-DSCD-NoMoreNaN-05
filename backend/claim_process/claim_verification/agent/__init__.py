"""Claim Verification Agent. 주장마다 Orchestrator가 Skill별 Worker를 불러 부분 판정을 모으고, 코드가 라벨을 합친다.

run_dir에 쓰는 파일
    03_agent.json          주장별 실행 기록(Worker 호출, Tool 입출력, Orchestrator 마지막 출력)
    04_final_results.json  {"meta", "videos", "results"}
    04_final_summary.json  라벨·결정 Skill·미확정 사유 집계
"""
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from claim_process.claim_extraction import main as llm_main
from claim_process.claim_extraction.common import LLMClient
from claim_process.claim_verification.explanation import llm_server
from config import (
    AGENT_CLAIM_PARALLEL,
    AGENT_LLM_SLOTS,
    AGENT_MAX_TOKENS,
    AGENT_REASONING_EFFORT,
    AGENT_TIMEOUT,
    LAW_SCOPE,
    LAW_TOP_K,
    NLI_MODEL,
    REF_DSN,
)
from files import save_json

from ..labels import LABELS
from . import merge, orchestrator
from .reference.lexicon import Lexicon

LLM_MODEL = "gpt-oss-120b"


class Context:
    """한 작업 동안 함께 쓰는 LLM·NLI·참조 DB·법령 검색. LLM 동시 요청은 서버 슬롯 수까지, NLI·검색은 한 번에 하나."""

    def __init__(self, llm: LLMClient, scorer, lexicon: Lexicon, dsn: str, law=None):
        self.llm = llm
        self.scorer = scorer
        self.lexicon = lexicon
        self.dsn = dsn
        self.slots = threading.Semaphore(AGENT_LLM_SLOTS)
        self.nli_lock = threading.Lock()
        self.law = law
        self.law_lock = threading.Lock()
        self.products: dict[int, dict] = {}
        self.products_lock = threading.Lock()

    def complete(self, messages: list[dict], tools: list[dict] | None = None, schema: dict | None = None) -> dict:
        with self.slots:
            return self.llm.complete(messages, tools, schema)

    def score(self, premise: str, hypothesis: str) -> dict:
        with self.nli_lock:
            return self.scorer.score([(premise, hypothesis)])[0]

    def search(self, query: str) -> list[dict]:
        with self.law_lock:
            return self.law.search(query, LAW_TOP_K, LAW_SCOPE)

    def product(self, product_id: int) -> dict:
        """참조 DB products 행. 제품마다 한 번만 조회한다."""
        with self.products_lock:
            if product_id not in self.products:
                with psycopg.connect(self.dsn, row_factory=dict_row) as con:
                    self.products[product_id] = con.execute(
                        "SELECT * FROM products WHERE product_id = %s", (product_id,)).fetchone()
            return self.products[product_id]


def context() -> Context:
    from .law import Law
    from .nli import NLIScorer

    llm = LLMClient(llm_main.LLM_BASE_URL, LLM_MODEL, reasoning_effort=AGENT_REASONING_EFFORT,
                    max_tokens=AGENT_MAX_TOKENS, timeout=AGENT_TIMEOUT)
    return Context(llm, NLIScorer(NLI_MODEL), Lexicon.load(), REF_DSN, Law.load())


def run(videos: list[dict], run_dir: Path, input_path=None, ctx: Context | None = None) -> dict:
    """ctx가 없으면 LLM 서버를 준비하고 Context를 만든다. 04 문서를 돌려준다."""
    if ctx is None:
        with llm_server():
            return run(videos, run_dir, input_path, context())
    pairs = [(v, c) for v in videos for c in v["claims"]]

    def verify(pair: tuple[dict, dict]) -> dict:
        """LLM 요청 오류는 그 주장만 판정 없음(확정 제품이면 NOT_VERIFIED, 아니면 미확정 사유)으로 끝낸다."""
        video, claim = pair
        product = next((p for p in video["products"] if p["product_ref"] == claim.get("product_ref")), None)
        try:
            return orchestrator.verify_claim(claim, product, ctx)
        except (OSError, ValueError) as e:
            return {"checks": [], "direct": None, "skipped_reason": orchestrator.skipped_reason(product),
                    "trace": {"product_id": (product or {}).get("product_id"), "calls": [], "final": None, "direct": None, "error": repr(e)}}

    with ThreadPoolExecutor(AGENT_CLAIM_PARALLEL) as pool:
        outcomes = list(pool.map(verify, pairs))
    rows = [merge.build_row(v["video_id"], c, o) for (v, c), o in zip(pairs, outcomes)]
    traces = [{"video_id": v["video_id"], "product_ref": c.get("product_ref"), "claim_id": c["claim_id"], **o["trace"]}
              for (v, c), o in zip(pairs, outcomes)]
    meta = {"input": str(input_path) if input_path else None,
            "db_version": sorted({v.get("db_version") for v in videos if v.get("db_version")}),
            "label_order": ["DISCLAIMER(먼저)", *LABELS[1:]]}
    final = {"meta": meta, "videos": [merge.video_info(v, rows) for v in videos], "results": rows}
    save_json(run_dir / "03_agent.json", traces)
    save_json(run_dir / "04_final_results.json", final)
    save_json(run_dir / "04_final_summary.json", merge.summarize(rows))
    return final
