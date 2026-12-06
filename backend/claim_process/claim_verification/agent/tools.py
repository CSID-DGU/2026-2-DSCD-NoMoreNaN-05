"""Worker가 부르는 Tool 5개(calculator, nli, dictionary, law_search, ingredient_alias)와 그 정의. Skill마다 쓸 수 있는 Tool이 다르다."""
import ast
import json
import operator
import re
from decimal import Decimal, InvalidOperation

from claim_process.claim_verification.product_mapping.src.claim_type_db_format import (
    ARRAYS,
    DB_ALIASES,
    TYPE_FIELDS,
)
from config import AGENT_DICT_TOP_K, AGENT_DICT_VALUE_CHARS, NLI_NONE, NLI_STRONG

from .reference.lexicon import COMMON_NAMES, ingredient_key, split_ingredients
from .reference.nutrients import DAILY_VALUES, canonical, part_names
from .reference.units import normalize_text

ALLOWED = {
    "ingredient": ("dictionary", "ingredient_alias"),
    "amount": ("dictionary", "calculator"),
    "approval": ("dictionary",),
    "efficacy": ("dictionary", "nli"),
    "restricted-wording": ("law_search",),
}

FIELDS = ("product_name", *dict.fromkeys(f for fields in TYPE_FIELDS.values() for f in fields))
KEYWORDS = {
    "product_name": "제품명 품목명",
    "BASE_STANDARD": "표시량 함량 규격 기준치 성분",
    "SRV_USE": "섭취량 섭취방법 횟수 개수 1일 1회",
    "DISTB_PD": "유통기한 소비기한",
    "PRDT_SHAP_CD_NM": "제형 모양",
    "BSSH_PRMS_DT": "제조사 영업 인허가일 업력",
    "INTAKE_HINT1": "주의사항 섭취 시 주의 대상 안전",
    "RAWMTRL_STD_INFO": "원료 인정번호 인정 기능성 1일 섭취량 원료 주의사항",
    "RAWMTRL_NM": "원료명 기능성 원료 성분",
    "INDIV_RAWMTRL_NM": "원재료 개별 부원료",
    "ETC_RAWMTRL_NM": "기타 원료",
    "CAP_RAWMTRL_NM": "캡슐 원료",
    "PRDLST_CDNM": "품목 유형 원료",
    "SUNGSANG": "성상 제형 모양 색",
    "RAWMTRL_DICT_INFO": "원료 이명 다른 이름 영문명 학명",
    "STTEMNT_NO": "신고번호 품목제조번호",
    "PRMS_DT": "품목 인허가일 허가",
    "INDUTY_CD_NM": "업종 제조업 GMP",
    "MAIN_FNCTN": "기능성 효과 효능 인정",
    "RAWMTRL_CLASS_INFO": "원료 분류 개별인정형 고시형",
}


def _function(name: str, description: str, properties: dict) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": list(properties)}}}


DEFINITIONS = {
    "calculator": _function(
        "calculator",
        "산술 계산식을 실행해 결과를 돌려줍니다. 단위 환산, 하루 함량, 기준치 % 계산에 사용합니다. "
        "계산은 직접 하지 말고 항상 이 도구로 하세요.",
        {"expression": {"type": "string", "description": "숫자와 + - * / ( ) 로 된 계산식"}}),
    "nli": _function(
        "nli",
        "두 문장의 의미 관계를 확률로 돌려줍니다. 전제가 참일 때 가설이 참인지(함의), 거짓인지(모순), 알 수 없는지(중립)를 봅니다. "
        "entail_zone·contradict_zone은 strong, ambiguous, none 중 하나입니다. 판정은 하지 않습니다.",
        {"premise": {"type": "string", "description": "전제 문장"},
         "hypothesis": {"type": "string", "description": "가설 문장"}}),
    "dictionary": _function(
        "dictionary",
        "source=product: 이 제품의 식약처 등록 정보를 조회합니다. query가 필드명이면 그 필드 전체(목록 필드는 원소 전부)를, "
        "아니면 검색어와 겹치는 항목을 [{field, value}]로 돌려주고 전체 건수(total)와 잘림 여부(truncated)를 함께 줍니다. "
        "필드명은 대소문자·밑줄·공백을 무시하고 맞춥니다. 조회 가능한 필드: " + ", ".join(FIELDS) + ". "
        "필드명도 아니고 검색어와 겹치는 항목도 없으면 found가 false이며, 이는 제품에 없다는 뜻이 아닙니다. source=reference: 영양성분이면 통일된 이름과 1일 영양성분 기준치를, 원료면 그 이름이 속한 "
        "대표 원료명을 돌려줍니다. 정확히 같은 이름만 찾습니다. 없으면 found가 false입니다.",
        {"source": {"type": "string", "enum": ["product", "reference"], "description": "product 또는 reference"},
         "query": {"type": "string", "description": "필드명, 검색어, 또는 영양성분·원료 이름"}}),
    "law_search": _function(
        "law_search",
        "식품표시광고법 시행령 [별표 1] 제1호(질병 예방·치료)·제2호(의약품 인식) 조항과, 그 조항이 적용된 "
        "식약처 온라인 부당광고 적발 사례에서 검색어와 뜻이 가까운 것을 출처별로 몇 개씩 돌려줍니다. "
        "score는 검색 유사도이며 판정이 아닙니다.",
        {"query": {"type": "string", "description": "광고 문장 또는 그 안의 질병·의약품 표현"}}),
    "ingredient_alias": _function(
        "ingredient_alias",
        "광고에 쓴 원료 이름(영문명, 학명, 별칭, 통용 이름)을 식약처 이름으로 바꿉니다. 정확히 같은 이름만 찾습니다. "
        "source가 RAWMTRL_DICT_INFO면 이 제품의 원료 사전에 등록된 원료 이름입니다. "
        "source가 영양성분 기준치 표나 통용 이름이면 비교용 이름이므로, 제품 원료명에 그 이름이 있는지 대조해야 합니다. "
        "이름이 여러 개면 쉼표로 이어 한 번에 넣습니다. found가 false면 바꿀 이름이 없다는 뜻이며 제품에 없다는 뜻이 아닙니다.",
        {"names": {"type": "string", "description": "광고에 나온 원료 이름. 여러 개면 쉼표로 구분"}}),
}


def definitions(skill: str) -> list[dict]:
    return [DEFINITIONS[t] for t in ALLOWED[skill]]


def call(name: str, args: dict, product_id: int | None, ctx) -> dict:
    params = DEFINITIONS[name]["function"]["parameters"]["required"]
    if not isinstance(args, dict) or not all(isinstance(args.get(p), str) for p in params):
        return {"error": f"인자가 맞지 않음: {params}"}
    if name == "calculator":
        return calculator(args["expression"])
    if name == "nli":
        return nli(ctx, args["premise"], args["hypothesis"])
    if name == "law_search":
        return law_search(ctx, args["query"])
    if name == "ingredient_alias":
        return ingredient_alias(args["names"], ctx.product(product_id), ctx.lexicon)
    if args["source"] == "reference":
        return reference(args["query"], ctx.lexicon)
    return product(ctx.product(product_id), args["query"])


# ── calculator ─────────────────────────────────────────
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def _value(node) -> Decimal:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return Decimal(str(node.value))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        v = _value(node.operand)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_value(node.left), _value(node.right))
    raise ValueError(ast.dump(node))


def calculator(expression: str) -> dict:
    try:
        return {"result": float(_value(ast.parse(expression, mode="eval").body))}
    except (SyntaxError, ValueError, ZeroDivisionError, InvalidOperation):
        return {"error": "계산할 수 없는 식입니다"}


# ── nli ────────────────────────────────────────────────
def zone(score: float) -> str:
    if score >= NLI_STRONG:
        return "strong"
    return "none" if score <= NLI_NONE else "ambiguous"


def nli(ctx, premise: str, hypothesis: str) -> dict:
    try:
        s = ctx.score(premise, hypothesis)
    except RuntimeError as e:
        return {"error": f"NLI 실행 실패: {e}"}
    return {"entailment": s["E"], "neutral": s["N"], "contradiction": s["C"],
            "entail_zone": zone(s["E"]), "contradict_zone": zone(s["C"])}


# ── law_search ─────────────────────────────────────────
def law_search(ctx, query: str) -> dict:
    try:
        return {"items": ctx.search(query)}
    except RuntimeError as e:
        return {"error": f"검색 실행 실패: {e}"}


# ── dictionary ─────────────────────────────────────────
def _key(name: str) -> str:
    return re.sub(r"[\s_]", "", name).lower()


_NAMES = {**{_key(f): f for f in FIELDS}, **{_key(DB_ALIASES[f]): f for f in FIELDS if f in DB_ALIASES}}
_TOKEN = re.compile(r"[0-9a-z_가-힣]+")


def items(row: dict) -> list[dict]:
    """[{field, value}]. 배열 필드는 원소마다 한 항목, 빈 값은 뺀다."""
    out = []
    for field in FIELDS:
        value = row.get(DB_ALIASES.get(field, field))
        if field in ARRAYS:
            out += [{"field": field, "value": json.dumps(x, ensure_ascii=False)} for x in json.loads(value or "[]")]
        elif value:
            out.append({"field": field, "value": value})
    return out


def product(row: dict, query: str) -> dict:
    """필드명이면 그 필드 전체, 아니면 검색 상위 항목. 못 찾으면 '제품에 없음'이 아니라는 것과 필드 목록을 알린다."""
    rows = items(row)
    name = _NAMES.get(_key(query))
    if name:
        hits = [it for it in rows if it["field"] == name]
        if not hits:
            return {"found": False, "field": name, "note": f"이 제품의 {name} 값이 비어 있습니다."}
        return {"found": True, "total": len(hits), "truncated": False, "items": hits}
    tokens = set(_TOKEN.findall(query.lower()))
    scored = [(sum(t in f"{it['field']} {KEYWORDS[it['field']]} {it['value']}".lower() for t in tokens), it)
              for it in rows]
    hits = [it for n, it in sorted(scored, key=lambda s: -s[0]) if n > 0]
    if not hits:
        return {"found": False, "fields": list(FIELDS),
                "note": "그런 필드명이 없고 검색어와 겹치는 항목도 없습니다. 제품에 없다는 뜻이 아닙니다. 필드명으로 다시 조회하세요."}
    return {"found": True, "total": len(hits), "truncated": len(hits) > AGENT_DICT_TOP_K,
            "items": [{"field": it["field"], "value": it["value"][:AGENT_DICT_VALUE_CHARS]}
                      for it in hits[:AGENT_DICT_TOP_K]]}


def reference(query: str, lexicon) -> dict:
    nutrient = canonical(query)
    if nutrient:
        a = DAILY_VALUES[nutrient]
        return {"found": True, "nutrient": nutrient, "daily_value": a.value, "unit": a.unit, "basis": a.basis}
    hits = lexicon.lookup(query)
    if hits:
        return {"found": True, "representative": hits, "is_representative": lexicon.is_representative(query)}
    return {"found": False}


# ── ingredient_alias ───────────────────────────────────
_LATIN = re.compile(r"^[A-Za-z0-9 .-]+$")
_COMMON = {ingredient_key(k): v for k, v in COMMON_NAMES.items()}


def ingredient_alias(names: str, row: dict, lexicon) -> dict:
    """광고 원료 이름마다 제품 원료 사전 등록명, 통용 이름, 영양성분 기준치 표 이름을 출처와 함께 돌려준다."""
    entries = json.loads(row.get("RAWMTRL_DICT_INFO") or "[]")
    out = []
    for name in split_ingredients(names):
        key = ingredient_key(name)
        matches = []
        if key:
            for e in entries:
                eng, sci = e.get("ENG_NM") or "", e.get("SCNM") or ""
                for c in [eng, sci, *split_ingredients(eng), *split_ingredients(sci),
                          *split_ingredients(e.get("RAWMTRL_NCKNM"))]:
                    if ingredient_key(c) == key and (lexicon.is_specific(c) or _LATIN.match(normalize_text(c).strip())):
                        matches.append({"name": e["RPRSNT_RAWMTRL_NM"], "source": "RAWMTRL_DICT_INFO"})
            if key in _COMMON:
                matches.append({"name": _COMMON[key], "source": "통용 이름"})
            nutrient = canonical(name)
            if nutrient:
                matches += [{"name": n, "source": "영양성분 기준치 표"} for n in
                            [nutrient, *sorted(p for p in part_names(name) if not p.isascii() and p != nutrient.lower())]]
        matches = [m for i, m in enumerate(matches) if m not in matches[:i]]
        out.append({"name": name, "found": bool(matches), "matches": matches})
    return {"items": out}
