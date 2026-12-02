"""주장 1개의 Plan → Dispatch → Review. Orchestrator LLM이 call_worker로 Worker를 부르고, 코드는 실행 순서와
호출 한도를 지킨다. Orchestrator는 Worker 판정을 고칠 수 없고, 직접 판정은 Worker 판정이 하나도 없을 때만 쓴다."""
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from claim_process.prompt import load, render
from config import AGENT_MAX_RECALLS, AGENT_MAX_WORKER_CALLS, AGENT_ORCH_TURNS

from ..labels import DISCLAIMER, OUT_OF_SCOPE
from . import skills, worker

EFFICACY, RESTRICTED = "efficacy", "restricted-wording"
DIRECT = {(DISCLAIMER, "DISCLAIMER"), (OUT_OF_SCOPE, "NOT_VERIFIABLE_TYPE"), (OUT_OF_SCOPE, "NOT_A_CLAIM"),
          (OUT_OF_SCOPE, "SALES_OR_RANK"), (OUT_OF_SCOPE, "OTHER_CERTIFICATION"),
          (OUT_OF_SCOPE, "NOT_PRODUCT_CLAIM"), (OUT_OF_SCOPE, "SOURCE_OR_REVIEW")}
PRODUCT_NOT_FOUND, PRODUCT_UNRESOLVED, NO_PRODUCT_REF = "PRODUCT_NOT_FOUND", "PRODUCT_UNRESOLVED", "NO_PRODUCT_REF"

SYSTEM = render(load("agent_orchestrator", "SKILLS"), SKILLS="\n".join(
    f"- {meta['name']}: {meta['description']}" for meta, _ in map(skills.read, skills.NAMES)))
CALL_WORKER = {"type": "function", "function": {
    "name": "call_worker",
    "description": "Skill 하나를 맡은 Worker를 불러 주장의 한 부분을 확인합니다. "
                   "Worker의 판정(checks), needs, 그 Worker가 쓴 Tool 입출력 요약(tool_calls)을 돌려줍니다.",
    "parameters": {"type": "object", "properties": {
        "skill": {"type": "string", "enum": list(skills.NAMES), "description": "Worker가 따를 Skill"},
        "claim_part": {"type": "string", "description": "주장 원문에서 이 Worker가 맡을 부분 (원문 그대로). 원료·항목은 8개 이하"},
        "context": {"type": "string", "description": "Worker에게 넘길 참고 내용. 없으면 빈 문자열"},
        "feedback": {"type": "string", "description": "다시 확인할 내용. 재호출일 때만"}},
        "required": ["skill", "claim_part"]}}}
SUBMIT_DIRECT = {"type": "function", "function": {
    "name": "submit_direct",
    "description": "Worker 없이 바로 판정한 결과를 제출하고 끝냅니다.",
    "parameters": {"type": "object",
                   "properties": {"status": {"type": "string", "enum": [DISCLAIMER, OUT_OF_SCOPE]},
                                  "code": {"type": "string", "enum": sorted({code for _, code in DIRECT})},
                                  "reason": {"type": "string", "description": "판정 이유 한 문장"}},
                   "required": ["status", "code", "reason"]}}}
FINISH_REVIEW = {"type": "function", "function": {
    "name": "finish_review",
    "description": "Worker 결과 검토를 마치고 끝냅니다. 바로 판정할 경우가 아니고 Worker도 부를 수 없을 때도 호출합니다.",
    "parameters": {"type": "object", "properties": {}}}}
ENDS = ("submit_direct", "finish_review")


def skipped_reason(product: dict | None) -> str | None:
    if product is None:
        return NO_PRODUCT_REF
    status = product["match"]["status"]
    if status == "confirmed":
        return None
    return PRODUCT_NOT_FOUND if status == "not_found" else PRODUCT_UNRESOLVED


def read_direct(end: dict | None) -> dict | None:
    """종료 도구 호출 {"name", "arguments"}에서 직접 판정. submit_direct이고 값이 허용 목록 안일 때만."""
    if end is None or end["name"] != "submit_direct":
        return None
    d = end["arguments"]
    if isinstance(d, dict) and (d.get("status"), d.get("code")) in DIRECT and isinstance(d.get("reason"), str):
        return {"status": d["status"], "code": d["code"], "reason": d["reason"]}
    return None


def summary(tool_calls: list[dict]) -> list[dict]:
    """Review용 Tool 입출력. 제품 정보 조회는 돌려받은 필드명만 남긴다(값은 Worker의 evidence에 있다)."""
    out = []
    for t in tool_calls:
        if t["tool"] == "dictionary" and t["input"].get("source") != "reference" and "items" in t["output"]:
            t = {**t, "output": {"found": True, "fields": [it["field"] for it in t["output"]["items"]]}}
        out.append(t)
    return out


class Dispatch:
    """한 주장의 Worker 호출 상태. (skill, claim_part)마다 마지막 결과만 판정에 쓴다."""

    def __init__(self, claim: dict, product_id: int, ctx):
        self.claim = claim
        self.product_id = product_id
        self.ctx = ctx
        self.results: dict[tuple[str, str], dict] = {}
        self.calls: list[dict] = []
        self.recalls: Counter = Counter()
        self.admitted = 0

    def refuse(self, name: str, a: dict) -> str | None:
        if name != "call_worker":
            return f"알 수 없는 도구: {name}"
        if a.get("skill") not in skills.NAMES:
            return f"알 수 없는 Skill: {a.get('skill')!r}"
        if not isinstance(a.get("claim_part"), str) or not a["claim_part"].strip():
            return "claim_part가 비어 있음"
        if self.admitted >= AGENT_MAX_WORKER_CALLS:
            return f"Worker 호출 한도({AGENT_MAX_WORKER_CALLS}회) 초과"
        key = (a["skill"], a["claim_part"])
        if a.get("feedback") and key in self.results:
            if self.recalls[key] >= AGENT_MAX_RECALLS:
                return f"재호출 한도({AGENT_MAX_RECALLS}회) 초과"
            self.recalls[key] += 1
        self.admitted += 1
        return None

    def run_worker(self, a: dict) -> dict:
        context = {"note": a["context"]} if a.get("context") else {}
        efficacy = self.results.get((EFFICACY, a["claim_part"]))
        if a["skill"] == RESTRICTED and efficacy and "checks" in efficacy:
            context["efficacy"] = efficacy["checks"]
        return worker.run(a["skill"], self.claim, a["claim_part"], self.product_id, context or None,
                          a.get("feedback") or None, self.ctx)

    def turn(self, tool_calls: list[dict]) -> list[dict]:
        """한 턴의 call_worker를 동시에 실행한다. 같은 턴에 같은 claim_part의 efficacy가 있는 restricted-wording만 그 뒤에."""
        replies: list[dict | None] = [None] * len(tool_calls)
        admitted = []
        for i, c in enumerate(tool_calls):
            a = json.loads(c["function"]["arguments"])
            if err := self.refuse(c["function"]["name"], a):
                replies[i] = {"error": err}
                self.calls.append({"call": a, "error": err})
            else:
                self.calls.append({"call": a})
                admitted.append((i, a))
        later = [(i, a) for i, a in admitted if a["skill"] == RESTRICTED and any(
            b["skill"] == EFFICACY and b["claim_part"] == a["claim_part"] for _, b in admitted)]
        first = [x for x in admitted if x not in later]
        for group in (first, later):
            if not group:
                continue
            with ThreadPoolExecutor(len(group)) as pool:
                results = list(pool.map(lambda x: self.run_worker(x[1]), group))
            for (i, a), r in zip(group, results):
                self.results[(a["skill"], a["claim_part"])] = r
                next(c for c in self.calls if c["call"] is a)["result"] = r
                replies[i] = ({"error": r["error"]} if "error" in r
                              else {"checks": r["checks"], "needs": r["needs"], "tool_calls": summary(r["tool_calls"])})
        return replies

    def checks(self) -> list[dict]:
        return [{**c, "skill": skill, "part": part}
                for (skill, part), r in self.results.items() if "checks" in r for c in r["checks"]]


def verify_claim(claim: dict, product: dict | None, ctx) -> dict:
    """{"checks", "direct", "skipped_reason", "trace"}. 제품이 확정되지 않았으면 Worker 없이 직접 판정만 받는다.
    매 턴 도구 호출을 받고, 종료 도구(submit_direct, finish_review)가 오면 그 턴의 Worker를 실행한 뒤 끝낸다.
    도구 호출 없는 응답이 오면 다음 요청에 넣지 않고 그 원문을 final에 남겨 끝낸다."""
    reason = skipped_reason(product)
    product_id = None if reason else product["product_id"]
    user = {"claim": {f: claim.get(f) for f in worker.CLAIM_FIELDS}, "product_id": product_id}
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": json.dumps(user, ensure_ascii=False)}]
    dispatch = Dispatch(claim, product_id, ctx)
    tools = [SUBMIT_DIRECT, FINISH_REVIEW] if reason else [CALL_WORKER, SUBMIT_DIRECT, FINISH_REVIEW]
    end = None
    for _ in range(AGENT_ORCH_TURNS):
        msg = ctx.complete(messages, tools)
        calls = msg.get("tool_calls")
        if not calls:
            end = {"name": None, "content": msg.get("content")}
            break
        messages.append(msg)
        ends = [c for c in calls if c["function"]["name"] in ENDS]
        work = [c for c in calls if c["function"]["name"] not in ENDS]
        for c, reply in zip(work, dispatch.turn(work)):
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(reply, ensure_ascii=False)})
        if ends:
            end = {"name": ends[0]["function"]["name"], "arguments": json.loads(ends[0]["function"]["arguments"])}
            break
    checks = dispatch.checks()
    direct = None if checks else read_direct(end)
    return {"checks": checks, "direct": direct, "skipped_reason": None if direct else reason,
            "trace": {"product_id": product_id, "calls": dispatch.calls, "final": end, "direct": direct}}
