"""조각 모드 검증. run: 추출이 끝낸 조각(chunk_out/list)을 따라가며 제품 등록·매핑·검증.
finalize: 경계 중복 통합 → claim_id 재번호 → 01·02·03·04 결합 파일."""
import time
from collections import Counter
from pathlib import Path

from claim_process.claim_extraction.alignment import main as align
from claim_process.claim_extraction.alignment.aligner import BRANCH_PRIORITY, Aligner
from claim_process.claim_extraction.common import POLL_SEC, LLMClient, canon_equal, keep, merge_safe, read_rows
from claim_process.claim_extraction.extraction import extraction_to_mapping
from claim_process.claim_verification import adapters, product_mapping
from claim_process.claim_verification.verdict_a.claim_verification.claim_types.judge import _needs_product
from claim_process.claim_verification.verdict_a.claim_verification.final.merge import LABELS, video_info
from claim_process.claim_verification.verdict_a.claim_verification.final.run import summarize
from config import DB_VERSION, NLI_MODEL
from files import load_json, save_json

NAME_KEY = ("product_name", "brand_name", "manufacturing_report_number")    # remap.py 제품 키
NAME_FIELDS = ("product_name", "brand_name", "manufacturer_name", "manufacturing_report_number")
EDGE_SEC = 0.5      # 경계 허용폭 = OCR 표본 간격(visual/main.py OCR_INTERVAL)


class Verifier:
    def __init__(self, run_dir: Path, video: dict, scorer):
        self.run_dir = run_dir
        self.video = video                  # {"video_id", "url", "title"}
        self.scorer = scorer
        self.products: list[dict] = []      # 등록부. 처음 나온 순서로 p01, p02…
        self.mapped: dict[str, dict] = {}   # product_ref → 매핑 결과 제품
        self.claims: list[dict] = []        # claim_id = "<k>_<조각 claim_id>"
        self.pending: list[dict] = []
        self.chunk_of: dict[str, str] = {}
        self.branch: dict[str, str] = {}    # claim_id → 대표 멤버 브랜치
        self.starts: dict[str, float] = {}  # k → 조각 시작 시각
        self.rows: list[dict] = []
        self.b: list[dict] = []
        self.nli: list[dict] = []

    def add(self, k: str, start: float) -> None:
        folder = self.run_dir / "chunk_out" / k
        stem = f"{self.video['video_id']}_c{k}"
        doc = load_json(folder / f"{stem}.claims.json")
        record = load_json(folder / f"{stem}.alignment.json")
        self.starts[k] = start

        new, filled = [], []
        local = {}
        for p in doc["products"]:
            e = self.find(p)
            if e is None:
                e = {**p, "product_ref": f"p{len(self.products) + 1:02d}"}
                self.products.append(e)
                new.append(e["product_ref"])
            elif self.mapped[e["product_ref"]]["match"]["status"] != "confirmed":
                values = {f: p[f] for f in NAME_FIELDS if e.get(f) is None and p.get(f) is not None}
                if values:
                    e.update(values)
                    filled.append(e["product_ref"])
            local[p["product_ref"]] = e["product_ref"]

        texts = {b: {c["claim_id"]: c["text"] for c in load_json(folder / f"{stem}.{align.FILES[b]}.json")["claims"]}
                 for b in record["branches"]}
        claims = extraction_to_mapping(doc)[0]["claims"]
        for c in claims:
            members = record["claims"][c["claim_id"]]
            cid = f"{k}_{c['claim_id']}"
            self.branch[cid] = next(b for b in BRANCH_PRIORITY
                                    if any(texts[b][m] == c["text"] for m in members.get(b, [])))
            self.chunk_of[cid] = k
            c.update(claim_id=cid, product_ref=local.get(c["product_ref"]))
        self.claims += claims

        grown = {c["product_ref"] for c in claims}
        todo = [p for p in self.products if p["product_ref"] in new or p["product_ref"] in filled or (
            p["product_ref"] in grown and self.mapped[p["product_ref"]]["match"]["status"] != "confirmed")]
        if todo:
            self.map(todo, self.run_dir / "chunk_verify" / k)

        ready = [c for c in self.pending + claims if self.ready(c)]
        self.pending = [c for c in self.pending + claims if not self.ready(c)]
        if ready:
            self.verify(ready, self.run_dir / "chunk_verify" / k)

    def find(self, p: dict) -> dict | None:
        """키가 같은 등록 제품. 없으면 제품명이 같고 brand·신고번호가 같거나 한쪽이 비어 있는 제품."""
        same = [e for e in self.products if all(e.get(f) == p.get(f) for f in NAME_KEY)]
        if not same and p.get("product_name") is not None:
            same = [e for e in self.products if e["product_name"] == p["product_name"] and all(
                e.get(f) is None or p.get(f) is None or e.get(f) == p.get(f) for f in NAME_KEY[1:])]
        return same[0] if same else None

    def map(self, products: list[dict], folder: Path) -> None:
        """제품마다 그 제품을 가리키는 지금까지의 주장으로 매핑."""
        folder.mkdir(parents=True, exist_ok=True)
        videos = [{**self.video, "products": [p], "claims": [c for c in self.claims if c["product_ref"] == p["product_ref"]]}
                  for p in products]
        for r in product_mapping.run(videos, folder):
            self.mapped[r["products"][0]["product_ref"]] = r["products"][0]

    def ready(self, claim: dict) -> bool:
        if not _needs_product(claim):
            return True
        p = self.mapped.get(claim["product_ref"])
        return p is not None and p["match"]["status"] == "confirmed"

    def videos(self, claims: list[dict]) -> list[dict]:
        return [{**self.video, "db_version": DB_VERSION,
                 "products": [self.mapped[p["product_ref"]] for p in self.products], "claims": claims}]

    def verify(self, claims: list[dict], folder: Path) -> None:
        from claim_process.claim_verification import verdict_a, verdict_b

        folder.mkdir(parents=True, exist_ok=True)
        videos = self.videos(claims)
        b = verdict_b.run(videos, folder, scorer=self.scorer)
        final = verdict_a.run(videos, adapters.b_records(b), folder, b_path=folder / "03_verdict_b.json")
        self.rows += final["results"]
        self.b += b["results"]
        self.nli += load_json(folder / "03_nli_results.json")

    def finish(self) -> None:
        """보류 마지막 처리: 제품이 하나면 product_ref null 주장에 그 제품, 남은 보류를 최종 제품 상태로 검증."""
        if len(self.products) == 1:
            for c in self.pending:
                if c["product_ref"] is None:
                    c["product_ref"] = self.products[0]["product_ref"]
        if self.pending:
            self.verify(self.pending, self.run_dir / "chunk_verify" / "final")
            self.pending = []


def run(run_dir: Path, video: dict, extraction) -> Verifier | None:
    """extraction: 추출 스레드의 Future. 추출이 실패하면 None."""
    from claim_process.claim_verification.verdict_b import nli

    verifier = Verifier(run_dir, video, nli.NLIScorer(NLI_MODEL))
    seen = 0
    while True:
        ended = extraction.done()             # 목록보다 먼저 봐야 끝났을 때 목록이 완전하다
        rows = read_rows(run_dir / "chunk_out" / "list")
        for k, start, _ in rows[seen:]:
            verifier.add(k, start)
        seen = len(rows)
        if ended:
            break
        time.sleep(POLL_SEC)
    if extraction.exception() is not None:
        return None
    verifier.finish()
    return verifier


def boundary_pairs(v: Verifier) -> list[tuple[dict, dict]]:
    """경계 b(조각 k+1 시작)마다 조각 k의 t_end ≥ b − EDGE_SEC 주장 ×
    조각 k+1의 t_start ≤ b + EDGE_SEC 이고 t_end ≥ b − EDGE_SEC 인 주장."""
    ks = sorted(v.starts)
    pairs = []
    for a, b in zip(ks, ks[1:]):
        t = v.starts[b]
        left = [c for c in v.claims if v.chunk_of[c["claim_id"]] == a and c["t_end"] >= t - EDGE_SEC]
        right = [c for c in v.claims if v.chunk_of[c["claim_id"]] == b
                 and c["t_start"] <= t + EDGE_SEC and c["t_end"] >= t - EDGE_SEC]
        pairs += [(x, y) for x in left for y in right]
    return pairs


def dedup(v: Verifier, aligner: Aligner) -> dict[str, str]:
    """경계 중복 통합. 대표(긴 text, 같으면 audio > text > scene)의 시각을 min/max로 넓힌다. {버린 claim_id: 대표 claim_id}"""
    pairs = boundary_pairs(v)
    rule = [canon_equal(x["text"], y["text"]) for x, y in pairs]
    verdicts = iter(aligner.judge([("time", v.branch[x["claim_id"]], x, v.branch[y["claim_id"]], y)
                                   for (x, y), r in zip(pairs, rule) if not r]))
    rows = {r["claim_id"]: r for r in v.rows}

    def rank(c: dict) -> tuple[int, int]:
        return len(keep(c["text"])), -BRANCH_PRIORITY.index(v.branch[c["claim_id"]])

    dropped, used = {}, set()
    for (x, y), r in zip(pairs, rule):
        dup = r or (next(verdicts) == "SAME" and merge_safe(x["text"], y["text"]))
        if not dup or x["claim_id"] in used or y["claim_id"] in used:
            continue
        rep, other = (x, y) if rank(x) >= rank(y) else (y, x)
        used |= {x["claim_id"], y["claim_id"]}
        t0, t1 = min(x["t_start"], y["t_start"]), max(x["t_end"], y["t_end"])
        for c in (rep, rows[rep["claim_id"]]):
            c.update(t_start=t0, t_end=t1)
        dropped[other["claim_id"]] = rep["claim_id"]
    return dropped


def finalize(run_dir: Path, v: Verifier) -> list[dict]:
    """결합 파일을 run_dir에 쓰고 02 형식 영상 목록을 돌려준다."""
    from claim_process.claim_verification.verdict_b import summarize as b_summary

    aligner = Aligner(LLMClient(align.LLM_BASE_URL, align.LLM_MODEL, reasoning_effort=align.REASONING_EFFORT),
                      align.OVERLAP_MIN, align.DEDUP_SIM, align.JUDGE_CHUNK, align.JUDGE_PARALLEL,
                      align.SCENE_COPY_PREFIX, align.TYPE_CHUNK, None)
    dropped = dedup(v, aligner)
    kept = sorted((c for c in v.claims if c["claim_id"] not in dropped), key=lambda c: (c["t_start"], c["t_end"]))
    new_id = {c["claim_id"]: f"c{n:02d}" for n, c in enumerate(kept, 1)}
    new_id.update({d: new_id[r] for d, r in dropped.items()})
    order = {c["claim_id"]: n for n, c in enumerate(kept)}

    def renumber(items: list[dict]) -> list[dict]:
        items = sorted((x for x in items if x["claim_id"] not in dropped), key=lambda x: order[x["claim_id"]])
        return [{**x, "claim_id": new_id[x["claim_id"]],
                 **({"duplicate_of": new_id[x["duplicate_of"]]} if x.get("duplicate_of") else {})} for x in items]

    claims = renumber(v.claims)
    rows = renumber(v.rows)
    records = renumber(v.b)
    groups: dict = {}
    for e in v.nli:
        g = groups.setdefault(e["product_ref"], {**e, "nli_claims": [], "not_nli_claims": Counter()})
        g["nli_claims"] += e["nli_claims"]
        g["not_nli_claims"].update(e["not_nli_claims"])
    nli = [{**g, "nli_claims": renumber(g["nli_claims"]), "not_nli_claims": dict(g["not_nli_claims"])}
           for g in groups.values()]

    video = {**v.video, "db_version": DB_VERSION,
             "products": [v.mapped[p["product_ref"]] for p in v.products], "claims": claims}
    save_json(run_dir / "01_claims.json", [{**v.video, "products": v.products, "claims": claims}])
    save_json(run_dir / "02_claims_with_db.json", [video])
    save_json(run_dir / "03_nli_results.json", nli)
    save_json(run_dir / "03_verdict_b.json", {
        "mechanism": "B", "target_claim_type": "EFFECT", "label_order": b_summary.ORDER,
        "thresholds": {"tau_high": b_summary.TAU_HIGH, "tau_low": b_summary.TAU_LOW}, "results": records})
    meta = {"input": str(run_dir / "02_claims_with_db.json"), "b_result": str(run_dir / "03_verdict_b.json"),
            "b_source": None, "db_version": [DB_VERSION], "label_order": ["DISCLAIMER(먼저)", *LABELS[1:]]}
    save_json(run_dir / "04_final_results.json", {"meta": meta, "videos": [video_info(video, rows)], "results": rows})
    save_json(run_dir / "04_final_summary.json", summarize(rows))
    return [video]
