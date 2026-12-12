"""Skill 1개를 맡은 Worker. 그 Skill에 허용된 Tool만 받고, 출력의 status·code를 Skill의 목록으로 검사한다."""
import json

from claim_process.prompt import load, render
from config import AGENT_WORKER_TURNS

from ..labels import LABEL_ORDER
from . import skills, tools

CLAIM_FIELDS = ("text", "ingredients", "effect", "quantity", "intake_basis")
NEEDS_EVIDENCE = ("VIOLATION", "SUPPORTED")
# Skill 규칙상 제품 정보 대조 없이 나오는 code: "건강기능식품" 표시 문구, 질병·의약품 표현
NO_EVIDENCE_CODES = {"HFF_ON_RECORD", "DRUG_CLAIM", "DISEASE_CLAIM"}
CHECK_FIELDS = ("status", "code", "reason", "target", "claim_value", "evidence")
DICT_INFO = "RAWMTRL_DICT_INFO"
DAILY_VALUE = "daily_value"
PART = "PART_"

# Skill 본문에 적힌 reason code. 프론트가 code로 항목 이름과 문구를 찾는다.
CODES = {
    "ingredient": {
        "NO_INGREDIENT_SLOT", "FORM_MATCHES", "FORM_NOT_CONFIRMED", "ALLERGEN_NOTICE", "INGREDIENT_FOUND",
        "BRAND_OR_MODIFIER", "INGREDIENT_ALIAS", "CATEGORY_TERM", "INGREDIENT_PART", "RAW_SOURCE",
        "CONSTITUENT_POSSIBLE", "INGREDIENT_ABSENT", "INGREDIENT_UNMATCHED"},
    "amount": {
        "SALES_OR_RANK", "NOT_PRODUCT_CLAIM", "STUDY_CONDITION", "SHELF_LIFE_NOT_COMPARABLE", "SHELF_LIFE_MATCHES",
        "SHELF_LIFE_MISMATCH", "HERITAGE_NOT_MANUFACTURER", "HERITAGE_NOT_CONFIRMED", "FOOTNOTE", "REFERENCE_CLAIM",
        "COMPARISON_NOT_VERIFIED", "PACKAGE_NOT_IN_EVIDENCE", "REFERENCE_RANGE", "COUNT_NOT_VERIFIED",
        "QUANTITY_UNCLASSIFIED", "BASIS_MISMATCH", "INFANT_PRODUCT", "PERCENT_CONSISTENT", "PERCENT_MISMATCH",
        "SPEC_NOT_FOUND", "PERCENT_MATCHES_LABEL", "PERCENT_NOT_CONFIRMED", "NUTRIENT_UNRESOLVED", "MULTIPLE_VALUES",
        "AMOUNT_MATCHES_LABEL", "AMOUNT_MATCHES_DAILY", "AMOUNT_MATCHES_SERVING", "AMOUNT_MISMATCH",
        "INTAKE_NOT_FOUND", "INTAKE_UNIT_DIFFERS", "INTAKE_MATCHES", "INTAKE_MISMATCH"},
    "approval": {
        "HFF_ON_RECORD", "SOURCE_OR_REVIEW", "SALES_OR_RANK", "OTHER_CERTIFICATION", "GMP_BY_INDUSTRY",
        "GMP_NOT_CONFIRMED", "RECOGNITION_NO_MATCHES", "RECOGNITION_NO_MISMATCH", "FIRST_CLAIM_UNPROVABLE",
        "INGREDIENT_ON_RECORD", "INGREDIENT_NOT_CONFIRMED", "FUNCTION_ON_RECORD", "FUNCTION_NOT_CONFIRMED",
        "RECOGNITION_ABSENT", "RECOGNITION_UNCONFIRMED", "RECOGNITION_ON_PRODUCT", "FUNCTION_NOT_ON_RECORD",
        "FUNCTIONAL_INGREDIENT_ON_RECORD", "FUNCTIONAL_INGREDIENT_ABSENT", "CERTIFICATION_UNCLASSIFIED"},
    "efficacy": {
        "INGREDIENT_NOT_IN_PRODUCT", "NO_PRODUCT_TEXT", "PRECAUTION_CONFLICT", "NOT_HEALTH_CLAIM", "QUESTION",
        "TRIAL_RESULT", "FUNCTION", "STRONGER_THAN_RECOGNIZED", "ALL_PARTS_SUPPORTED", "IMPLIES_RECOGNIZED",
        "LOW_CONFIDENCE", "EXAGGERATION_NO_EVIDENCE", "NO_MATCHING_EVIDENCE"},
    "restricted-wording": {"DRUG_CLAIM", "DISEASE_CLAIM", "DISEASE_DRUG_UNCERTAIN"},
}

SYSTEMS = {name: render(load("agent_worker", "SKILL"), SKILL=skills.read(name)[1]) for name in skills.NAMES}
_TEXT = {"type": ["string", "null"]}
SUBMIT_CHECKS = {"type": "function", "function": {
    "name": "submit_checks",
    "description": "확인을 마치고 판정을 제출합니다. 확인 대상 하나마다 check 하나.",
    "parameters": {"type": "object", "properties": {
        "checks": {"type": "array", "items": {"type": "object", "properties": {
            "status": {"type": "string", "enum": list(LABEL_ORDER)}, "code": {"type": "string"},
            "reason": {"type": "string"}, "target": _TEXT, "claim_value": _TEXT,
            "evidence": {"type": "array", "items": {"type": "object", "properties": {
                "field": {"type": "string"}, "value": {"type": "string"}}, "required": ["field", "value"]}}},
            "required": list(CHECK_FIELDS)}},
        "needs": {"type": "array", "items": {"type": "string"}}},
        "required": ["checks", "needs"]}}}


def run(skill: str, claim: dict, claim_part: str, product_id: int, context: dict | None, feedback: str | None,
        ctx) -> dict:
    """{"checks", "needs", "tool_calls"} 또는 {"error", "tool_calls"}. tool_calls는 코드가 기록한 실제 입출력.
    도구 호출 없는 응답은 다음 요청에 넣지 않고 그 원문을 content로 남겨 오류로 끝낸다.
    LLM 요청이 실패(타임아웃·HTTP 오류)하거나 도구 인자가 JSON이 아니면(max_tokens에서 잘림) 이 Worker만 오류로 끝낸다."""
    user = {"claim": {f: claim.get(f) for f in CLAIM_FIELDS}, "claim_part": claim_part,
            "context": context, "feedback": feedback}
    messages = [{"role": "system", "content": SYSTEMS[skill]},
                {"role": "user", "content": json.dumps(user, ensure_ascii=False)}]
    calls = []
    for _ in range(AGENT_WORKER_TURNS):
        try:
            msg = ctx.complete(messages, [*tools.definitions(skill), SUBMIT_CHECKS])
        except OSError as e:
            return {"error": f"LLM 요청 실패: {e!r}", "tool_calls": calls}
        if not msg.get("tool_calls"):
            return {"error": "도구 호출 없이 응답함", "content": msg.get("content"), "tool_calls": calls}
        messages.append(msg)
        for c in msg["tool_calls"]:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"]["arguments"])
            except ValueError as e:
                return {"error": f"도구 인자 JSON 오류(응답이 길어 잘렸을 수 있음. claim_part를 나눠 호출): {e!r}", "tool_calls": calls}
            if name == SUBMIT_CHECKS["function"]["name"]:
                return {**read(skill, args, cited(calls)), "tool_calls": calls}
            out = (tools.call(name, args, product_id, ctx) if name in tools.ALLOWED[skill]
                   else {"error": f"이 Skill에서 쓸 수 없는 도구: {name}"})
            calls.append({"tool": name, "input": args, "output": out})
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(out, ensure_ascii=False)})
    return {"error": f"Tool 호출이 {AGENT_WORKER_TURNS}턴 안에 끝나지 않음", "tool_calls": calls}


def cited(calls: list[dict]) -> set[str]:
    """evidence field로 쓸 수 있는 이름: dictionary 결과의 field, dictionary(source=reference)가 1일 기준치를 돌려줬으면
    daily_value, law_search 결과의 ref, ingredient_alias가 RAWMTRL_DICT_INFO에서 찾은 이름이 있으면 RAWMTRL_DICT_INFO."""
    names = set()
    for c in calls:
        items = c["output"].get("items", [])
        if c["tool"] == "dictionary":
            names |= {it["field"] for it in items}
            if DAILY_VALUE in c["output"]:
                names.add(DAILY_VALUE)
        elif c["tool"] == "law_search":
            names |= {it["ref"] for it in items}
        elif c["tool"] == "ingredient_alias" and any(m["source"] == DICT_INFO for it in items for m in it["matches"]):
            names.add(DICT_INFO)
    return names


def allowed(skill: str, code) -> bool:
    if not isinstance(code, str):
        return False
    if skill == "efficacy" and code.startswith(PART):
        code = code[len(PART):]
    return code in CODES[skill]


def invalid(skill: str, check, fields: set[str]) -> str | None:
    if not isinstance(check, dict):
        return "check가 객체가 아님"
    if check.get("status") not in LABEL_ORDER:
        return f"허용되지 않은 status: {check.get('status')!r}"
    if not allowed(skill, check.get("code")):
        return f"{skill}에 없는 code: {check.get('code')!r}"
    if not isinstance(check.get("reason"), str) or not check["reason"].strip():
        return "reason이 비어 있음"
    evidence = check.get("evidence")
    if not isinstance(evidence, list) or not all(isinstance(e, dict) and {"field", "value"} <= set(e) for e in evidence):
        return "evidence는 {field, value} 배열이어야 함"
    if unknown := [e["field"] for e in evidence if not isinstance(e["field"], str) or e["field"] not in fields]:
        return f"evidence field가 조회 결과에 없음: {unknown}"
    if check["status"] in NEEDS_EVIDENCE and not evidence and check["code"] not in NO_EVIDENCE_CODES:
        return f"{check['status']}에는 근거 evidence가 있어야 함: {check['code']}"
    return None


def read(skill: str, out, fields: set[str]) -> dict:
    """submit_checks 인자 검사. fields는 이 Worker의 조회 결과에 있는 근거 항목 이름(cited)."""
    if not isinstance(out, dict):
        return {"error": "제출 인자가 객체가 아님"}
    checks, needs = out.get("checks"), out.get("needs", [])
    if not isinstance(checks, list) or not isinstance(needs, list):
        return {"error": "checks·needs는 배열이어야 함"}
    for check in checks:
        if err := invalid(skill, check, fields):
            return {"error": err}
    return {"checks": [{f: c.get(f) for f in CHECK_FIELDS} for c in checks], "needs": needs}
