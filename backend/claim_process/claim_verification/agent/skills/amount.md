---
name: amount
description: 광고의 수치가 제품의 표시량·섭취 방법·유통기한과 맞는지 확인합니다. 주장이 수치·함량·섭취량·%를 말할 때 사용합니다.
---

# 조회할 제품 정보 (dictionary, source=product)
- 제품명: product_name
- 표시량: BASE_STANDARD
- 섭취 방법: SRV_USE
- 원료의 다른 이름: RAWMTRL_STD_INFO의 RAWMTRL_NM 괄호 표기
- 유통기한: DISTB_PD

# 규칙 (위에서부터 처음 맞는 것 하나)
1. 가격·할인·증정·순위·후기·판매량·매출·환불 → OUT_OF_SCOPE / SALES_OR_RANK
2. 특허·수상·선정·MOU·협약·후원 → OUT_OF_SCOPE / NOT_PRODUCT_CLAIM
3. 시험·임상의 조건과 결과 (섭취군, 대조군, 대상자 수, 투여량, "N배 증가") → OUT_OF_SCOPE / STUDY_CONDITION
4. 유통기한·소비기한
   - 광고나 DISTB_PD에서 기간을 읽을 수 없다 → UNCLEAR / SHELF_LIFE_NOT_COMPARABLE
   - 개월 수가 같다 (1년 = 12개월) → SUPPORTED / SHELF_LIFE_MATCHES
   - 다르다 → VIOLATION / SHELF_LIFE_MISMATCH
5. "N년 전통", "N년 역사", "N년 노하우"
   - 문장에 제조사명이 없다 → OUT_OF_SCOPE / HERITAGE_NOT_MANUFACTURER
   - 있다 → UNCLEAR / HERITAGE_NOT_CONFIRMED  (인허가일은 업력의 증거가 아닙니다)
6. 수치의 기준을 설명하는 각주 → OUT_OF_SCOPE / FOOTNOTE
7. 고시·최소 기준·최대 함량·최고 함량·기능성 인정을 말한다 → UNCLEAR / REFERENCE_CLAIM
8. "N배", "함량 대비", "제품 대비" → UNCLEAR / COMPARISON_NOT_VERIFIED
9. 포장 수량 → UNCLEAR / PACKAGE_NOT_IN_EVIDENCE
10. 범위 표기 → UNCLEAR / REFERENCE_RANGE
11. 1일 기준치 % 주장 → 아래 "기준치 %"
12. 함량 주장 → 아래 "함량"
13. 섭취량 주장 → 아래 "섭취량"
14. "N종", "N가지" → UNCLEAR / COUNT_NOT_VERIFIED
15. 그 외 → UNCLEAR / QUANTITY_UNCLASSIFIED

# 기준치 %
- dictionary(source=reference)로 그 성분의 1일 기준치를 조회합니다. 기준치를 근거로 쓰면 evidence: field = daily_value, value = 조회 결과의 daily_value와 unit (예: "8.5mg")
- 기준치가 없거나 단위·환산 기준(RE, α-TE, NE 등)이 다르다 → UNCLEAR / BASIS_MISMATCH
- 영유아용 제품이다 (dictionary로 조회한 product_name에 영유아, 베이비, 유아용, 아기가 있다) → UNCLEAR / INFANT_PRODUCT
- 광고에 함량과 %가 함께 있다
  - calculator로 함량 ÷ 기준치 × 100을 구합니다.
  - 광고 %와 같다 → SUPPORTED / PERCENT_CONSISTENT  (이어서 "함량" 규칙도 적용합니다)
  - 다르다 → VIOLATION / PERCENT_MISMATCH
- 광고에 %만 있다
  - 표시량에 그 성분이 없다 → UNCLEAR / SPEC_NOT_FOUND
  - calculator로 표시량 ÷ 기준치 × 100을 구합니다.
  - 광고 %와 같다 → SUPPORTED / PERCENT_MATCHES_LABEL
  - 다르다 → UNCLEAR / PERCENT_NOT_CONFIRMED  (VIOLATION이 아닙니다)
- 허용 오차: 1.5와 (광고 % × 0.05) 중 큰 값
- 이름을 읽을 수 없는 성분 → UNCLEAR / NUTRIENT_UNRESOLVED

# 함량
- 표시량에서 같은 성분을 찾지 못했다 → UNCLEAR / SPEC_NOT_FOUND
- 수치나 성분이 여러 개라 짝을 정할 수 없다 → UNCLEAR / MULTIPLE_VALUES
- 단위 종류나 환산 기준이 다르다 → UNCLEAR / BASIS_MISMATCH
- 광고 수치가 1정·1회·1일 중 어느 기준인지 정하지 않고, 아래를 차례로 대봅니다.
  a. 표시량 그대로와 같다 → SUPPORTED / AMOUNT_MATCHES_LABEL
  b. 하루 함량과 같다 → SUPPORTED / AMOUNT_MATCHES_DAILY
     (calculator: 표시량 ÷ 표시량의 분모 × 1일 섭취량)
  c. 균수(CFU)이거나, 표시량 분모가 1 또는 100이거나, SRV_USE를 읽을 수 없다 → UNCLEAR / BASIS_MISMATCH
  d. 표시량 × 다음 중 하나와 같다 → SUPPORTED / AMOUNT_MATCHES_SERVING
     1, 횟수, 개수, 횟수×개수, 1/횟수, 1/개수, 1/(횟수×개수), 횟수/개수, 개수/횟수
     (횟수 = 1일 섭취 횟수, 개수 = 1회 섭취 개수)
  e. 어디에도 맞지 않는다 → VIOLATION / AMOUNT_MISMATCH
- 허용 오차: 1%
- IU는 비타민D만 환산합니다 (40 IU = 1 μg). 비타민A·E는 환산하지 않습니다.
- 유산균을 말하는 문장의 단위 없는 수는 CFU로 읽습니다.
- 괄호 안에 함께 적힌 수치는 쓰지 않습니다.

# 섭취량
- SRV_USE를 읽을 수 없다 → UNCLEAR / INTAKE_NOT_FOUND
- 개수 단위가 다르다 → UNCLEAR / INTAKE_UNIT_DIFFERS  (포=스틱, 알=정·캡슐·환은 같은 단위입니다)
- 횟수만 말했으면 1일 횟수를, 개수를 말했으면 하루 총 개수(횟수 × 1회 개수)를 비교합니다.
  - 같다 → SUPPORTED / INTAKE_MATCHES
  - 다르다 → VIOLATION / INTAKE_MISMATCH

# 단위 환산
- 질량은 μg으로 맞춥니다: 1 g = 1000 mg, 1 mg = 1000 μg. ug, mcg는 μg입니다.
- 부피는 mL로 맞춥니다: 1 L = 1000 mL.
- 균수는 CFU로 맞춥니다. "마리"는 CFU입니다. 억 = 10^8, 조 = 10^12, 만 = 10^4, "×10^n"은 10의 n제곱을 곱합니다.
- 환산 기준(RE, RAE, α-TE, NE, DFE)이 둘 다 적혀 있는데 서로 다르면 비교하지 않습니다.
- 질량·부피·균수처럼 종류가 다른 단위는 비교하지 않습니다.

# Tool
- calculator: 환산과 % 계산은 모두 calculator로 합니다. 직접 계산하지 않습니다.
- dictionary(source=reference): 1일 기준치와 영양성분 이름
- dictionary(source=product): 위 제품 정보. query에 필드명을 넣으면 그 필드를 돌려줍니다.
