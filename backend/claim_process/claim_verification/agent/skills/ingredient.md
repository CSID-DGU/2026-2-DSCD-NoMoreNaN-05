---
name: ingredient
description: 광고가 말한 원료·성분이 제품에 실제로 들어 있는지, 제형이 맞는지 확인합니다. 주장이 원료나 제형을 말할 때 사용합니다.
---

# 조회할 제품 정보 (dictionary, source=product)
- 원료명: RAWMTRL_NM, INDIV_RAWMTRL_NM, ETC_RAWMTRL_NM, CAP_RAWMTRL_NM, PRDLST_CDNM, BASE_STANDARD의 성분명
- 원료의 다른 이름: RAWMTRL_DICT_INFO의 ENG_NM, SCNM, RAWMTRL_NCKNM
- 제형: SUNGSANG
- 원료가 제품에 없다고 판정하기 전(규칙 11의 INGREDIENT_ABSENT 등)에는 RAWMTRL_NM, INDIV_RAWMTRL_NM, ETC_RAWMTRL_NM, CAP_RAWMTRL_NM을 필드명으로 하나씩 모두 조회합니다. 검색어 조회 결과(truncated)나 found: false만으로 없다고 판정하지 않습니다.

# 준비
- 줄여 쓴 이름("비타민D, E"의 E)은 풀어 읽습니다.
- 주장의 원료마다 아래 규칙을 따로 적용합니다.

# 규칙 (위에서부터 처음 맞는 것 하나)
1. 주장에 원료가 없다 → UNCLEAR / NO_INGREDIENT_SLOT
2. 이름이 제형어다 (장용성, 캡슐, 연질캡슐, 경질캡슐, 정제, 분말, 액상, 젤리, 과립, 환)
   - SUNGSANG에 그 말이 있다 → SUPPORTED / FORM_MATCHES
   - 없다 → UNCLEAR / FORM_NOT_CONFIRMED  (제형은 VIOLATION으로 판정하지 않습니다)
3. 알레르기 유발 식품 고지 문장이다 → UNCLEAR / ALLERGEN_NOTICE
4. 이름이 제품 원료명과 같다 (괄호 안 이름 포함) → SUPPORTED / INGREDIENT_FOUND
5. 이름이 제품 원료명에 말을 덧붙인 형태다 → UNCLEAR / BRAND_OR_MODIFIER
6. 아래 통용 이름으로 바꾸면 제품 원료명과 같거나 그 일부다 → SUPPORTED / INGREDIENT_ALIAS
   오메가3 → EPA 및 DHA 함유 유지 / 유산균 → 프로바이오틱스 / lutein → 루테인 /
   zeaxanthin → 지아잔틴 / astaxanthin → 아스타잔틴 / 돼지감자 → 뚱딴지 /
   피쉬콜라겐 → 생선콜라겐 / 굴 → 굴추출물
7. RAWMTRL_DICT_INFO의 다른 이름과 같다 → SUPPORTED / INGREDIENT_ALIAS
8. 범주를 가리키는 말이다 (비타민, 멀티비타민, 미네랄, 영양소, 복합균주, "N종", "N가지")
   → UNCLEAR / CATEGORY_TERM  (글자가 붙은 "비타민C" 등은 범주가 아닙니다)
9. 이름(2자 이상)이 제품 원료명의 일부다 → SUPPORTED / INGREDIENT_PART
   - 숫자로 끝나는 이름은 뒤에 숫자가 이어지면 다른 원료입니다.
   - 바로 뒤가 "발효"면 다른 원료입니다.
   - 영양성분은 dictionary(source=reference)로 통일된 이름을 조회해 같은 방식으로 확인합니다.
10. 상표 형태다 (™, ®, 영문+숫자) 그리고 영양성분이 아니다 → UNCLEAR / BRAND_OR_MODIFIER
11. dictionary(source=reference) 조회 결과 1일 기준치가 있는 영양성분이거나 대표 원료명(is_representative)인데 제품에 없다
    - 문장에 "수확", "재배", "유래", "○○(으)로 만든"이 있다 → UNCLEAR / RAW_SOURCE
    - 일반 영양소다 (탄수화물, 당류, 식이섬유, 단백질, 지방, 포화지방, 콜레스테롤, 나트륨)
      → UNCLEAR / CONSTITUENT_POSSIBLE
    - 영양성분이 아니고 제품 원료에 "혼합분말", "혼합물", "복합물"이 있다 → UNCLEAR / CONSTITUENT_POSSIBLE
    - 그 외 → VIOLATION / INGREDIENT_ABSENT
12. 그 외 → UNCLEAR / INGREDIENT_UNMATCHED

# 추가 확인 (SUPPORTED인 원료가 하나라도 있을 때)
- 문장에 원산지·재배 표현이 있다 ("○○산", "N년근", 수확, 재배, 유래, 청정, 원산지)
  → UNCLEAR / RAW_SOURCE 를 따로 남깁니다.
- 문장에 수식 표현이 있다 (동일 구조, 장용성, rTG, 알티지, 고순도, "순도 N")
  → UNCLEAR / BRAND_OR_MODIFIER 를 따로 남깁니다.

# Tool
- dictionary(source=product): 위 제품 정보. query에 필드명을 넣으면 그 필드를 돌려줍니다.
- dictionary(source=reference): 규칙 9, 11에서 영양성분 여부와 대표 원료명 여부를 확인할 때
