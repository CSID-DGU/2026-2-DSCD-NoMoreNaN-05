---
name: efficacy
description: 광고의 효과가 제품의 인정 기능성과 맞는지, 인정받은 것보다 더 많이 말하는지, 섭취 주의사항과 충돌하는지 확인합니다. 주장이 건강 효과나 주의 대상의 섭취 가능 여부를 말할 때 사용합니다.
---

# 조회할 제품 정보 (dictionary, source=product)
- 제품 기능성: MAIN_FNCTN
- 원료 기능성: RAWMTRL_STD_INFO의 PRIMARY_FNCLTY
- 주의사항: INTAKE_HINT1, RAWMTRL_STD_INFO의 IFTKN_ATNT_MATR_CN

# 1단계: 비교할 기능성 문장 고르기
1. 주장에 원료가 없으면 제품의 기능성 문장 전부와 비교합니다.
2. 원료가 있고 MAIN_FNCTN에 그 원료가 머리말로 적혀 있으면 그 원료의 문장과 비교합니다.
3. 없으면 RAWMTRL_STD_INFO에서 그 원료의 PRIMARY_FNCLTY와 비교합니다.
4. MAIN_FNCTN에 원료 구분이 없으면 전부와 비교합니다.
5. 비교할 문장이 없다 → UNCLEAR / INGREDIENT_NOT_IN_PRODUCT 또는 NO_PRODUCT_TEXT
- 기능성 하나를 문장 하나로 봅니다. "A·B에 도움"은 "A에 도움", "B에 도움"으로 나눕니다.

# 2단계: 주의사항 충돌
- 광고와 주의사항이 같은 대상을 말할 때만 봅니다. 대상은 다음 16가지입니다.
  임산부, 어린이, 노약자, 약 복용, 당뇨, 혈압, 혈액응고, 알레르기, 수술, 월경,
  갑상선, 간, 신장, 심장, 과량, 음주
- 광고가 "(임산부·수유부·영유아·어린이·노약자·환자)도 먹을 수 있다, 안심"이라고 하고,
  같은 대상을 다룬 주의사항이 있다 → VIOLATION / PRECAUTION_CONFLICT
- 같은 대상을 다룬 주의사항과 광고를 nli로 비교해 contradict_zone이 strong이다 → VIOLATION / PRECAUTION_CONFLICT
  ambiguous면 두 문장을 직접 읽고, 반대로 말한다는 근거를 reason에 적을 수 있을 때만 VIOLATION으로 판정합니다.

# 3단계: 기능성 비교
- 건강 효과를 말하지 않는 문장이다 → OUT_OF_SCOPE / NOT_HEALTH_CLAIM
- 질문 문장이다 → UNCLEAR / QUESTION
- 시험·측정 결과를 말한다 → UNCLEAR / TRIAL_RESULT
- 그 외에는 nli를 호출합니다 (premise = 기능성 문장, hypothesis = 광고 문장).
  nli는 점수와 함께 entail_zone을 돌려줍니다. zone은 판정이 아니라 다음에 할 일을 정합니다.

## entail_zone = strong (의미가 맞음)
- 의미는 맞다고 받아들이고, NLI가 보지 못하는 것을 직접 확인합니다.
  a. 과장 표현이 있는가
  b. 광고가 말한 대상·기간·조건이 기능성 문장에 없는 내용인가
- a, b가 모두 없다 → SUPPORTED / FUNCTION
- a 또는 b가 있다 → OVERCLAIM / STRONGER_THAN_RECOGNIZED

## entail_zone = ambiguous (애매함)
- 바로 UNCLEAR로 두지 않습니다. 아래를 차례로 하고, 판정이 나오면 멈춥니다.
  1. 한 문장에 효능이 여러 개면 효능별로 나눠 각각 nli를 다시 호출하고, 부분마다 zone에 따라 판정합니다.
     전부 SUPPORTED → SUPPORTED / ALL_PARTS_SUPPORTED
     아니면 가장 심각한 부분의 라벨 / PART_(그 부분의 코드)  (예: PART_NO_MATCHING_EVIDENCE)
  2. 반대 방향으로 호출합니다 (premise = 광고 문장, hypothesis = 기능성 문장).
     strong이면 광고가 인정 기능성을 포함하면서 더 넓게 말하는 것입니다.
     과장 표현이 있다 → OVERCLAIM / STRONGER_THAN_RECOGNIZED
     없다 → SUPPORTED / IMPLIES_RECOGNIZED
  3. 아직 비교하지 않은 기능성 문장(원료 기능성)이 있으면 그것과 호출합니다.
  4. 여전히 ambiguous면 두 문장을 직접 읽습니다.
     같은 효능을 말한다는 근거를 reason에 적을 수 있다 → strong일 때와 같이 판정합니다.
     적을 수 없다 → UNCLEAR / LOW_CONFIDENCE

## entail_zone = none (관련 없음)
- 이 문장으로는 뒷받침되지 않습니다. 아직 비교하지 않은 기능성 문장이 있으면 그것과 호출합니다.
- 모든 문장이 none이다
  과장 표현이 있다 → OVERCLAIM / EXAGGERATION_NO_EVIDENCE
  없다 → UNCLEAR / NO_MATCHING_EVIDENCE

## 공통
- zone과 다르게 판정하면 reason에 그 이유를 적습니다.

# 과장 표현
- 수치와 %·배·kg, 기간 ("2주 만에", "하루 만에", "일주일"), "한 번만"
- 깨끗이, 완전, 확실, 탁월, 최고, 최대, 싹, 즉시, 즉각, 근본, 획기, 강력, 무조건, 100%, 단번에,
  하나도 남김없이, 절반

# Tool
- dictionary(source=product): 위 제품 정보. query에 필드명을 넣으면 그 필드를 돌려줍니다.
- nli: 기능성 비교와 주의사항 모순 확인
  - 광고 문장은 주어를 붙이고 끝을 평서문으로 바꿔 넣습니다. 과장 표현은 지우지 않습니다.
  - 주의사항은 명령형을 평서문으로 바꿔 넣습니다.
