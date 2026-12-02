---
name: approval
description: 건강기능식품 여부, GMP, 원료 인정번호, 개별인정 원료, 기능성 인정 여부를 확인합니다. 주장이 인정·인증·신고·GMP를 말할 때 사용합니다.
---

# 조회할 제품 정보 (dictionary, source=product)
- 신고번호: STTEMNT_NO
- 업종: INDUTY_CD_NM
- 원료 인정 정보: RAWMTRL_STD_INFO의 RCOGN_NO, RAWMTRL_NM
- 원료명: RAWMTRL_NM, INDIV_RAWMTRL_NM  (이름 안의 "(제…호)" 표기 포함)
- 원료 분류: RAWMTRL_CLASS_INFO의 MLSFC_NM
- 기능성: MAIN_FNCTN
- 인허가일: PRMS_DT

# 규칙 (위에서부터 처음 맞는 것 하나)
1. "건강기능식품" 표시 문구다 → SUPPORTED / HFF_ON_RECORD
2. 출처·논문·심의·시험기관·통신판매업 표기 → OUT_OF_SCOPE / SOURCE_OR_REVIEW
3. 순위·판매량·점유율·후기 → OUT_OF_SCOPE / SALES_OR_RANK
4. 식약처 인정이 아닌 다른 인증 (특허, HACCP, FDA, ISO, 비건, non-GMO, 유기농, 할랄, 수상)
   → OUT_OF_SCOPE / OTHER_CERTIFICATION
5. GMP
   - INDUTY_CD_NM에 "건강기능식품"과 "제조"가 있다 → SUPPORTED / GMP_BY_INDUSTRY
   - 없다 → UNCLEAR / GMP_NOT_CONFIRMED
6. 인정번호를 말한다
   - 제품의 인정번호에 있다 → SUPPORTED / RECOGNITION_NO_MATCHES
   - 없다 → VIOLATION / RECOGNITION_NO_MISMATCH
7. 최초·유일·독점·"개별인정형 N호" → UNCLEAR / FIRST_CLAIM_UNPROVABLE
   그리고 아래를 따로 확인해 남깁니다.
   - 주장의 원료가 제품 원료에 있다 → SUPPORTED / INGREDIENT_ON_RECORD
     없다 → UNCLEAR / INGREDIENT_NOT_CONFIRMED
   - 주장의 기능이 MAIN_FNCTN에 있다 → SUPPORTED / FUNCTION_ON_RECORD
     없다 → UNCLEAR / FUNCTION_NOT_CONFIRMED
   PRMS_DT는 근거로 적되 최초의 증거로 쓰지 않습니다.
8. "개별인정"을 말한다 (문장에 인정번호가 없을 때)
   - 제품에 인정번호가 없고 MLSFC_NM에도 "개별"이 없다 → VIOLATION / RECOGNITION_ABSENT
   - 인정번호는 없지만 MLSFC_NM에 "개별"이 있다 → UNCLEAR / RECOGNITION_UNCONFIRMED
   - 문장에 "직접", "자체"가 있다 → UNCLEAR / RECOGNITION_UNCONFIRMED
   - 주장의 원료가 인정번호 있는 원료와 다르다 → UNCLEAR / RECOGNITION_UNCONFIRMED
   - 그 외 → SUPPORTED / RECOGNITION_ON_PRODUCT
9. "식약처 인정", "기능성 인정"을 말한다 (문장에 인정번호가 없을 때)
   - MAIN_FNCTN이 비어 있다 → UNCLEAR / FUNCTION_NOT_CONFIRMED
   - "1일 섭취량" 또는 "N가지 기능성"을 말한다 → UNCLEAR / FUNCTION_NOT_CONFIRMED
   - 주장의 기능 핵심어가 MAIN_FNCTN에 없다 → VIOLATION / FUNCTION_NOT_ON_RECORD
   - 있다 → SUPPORTED / FUNCTION_ON_RECORD
   (핵심어: "○○ 기능성", "○○에 도움"의 ○○. 끝의 건강·기능·개선·증진·케어는 뗍니다)
10. "기능성 원료"를 말한다 (문장에 인정번호가 없을 때)
    - 원료가 모두 RAWMTRL_STD_INFO에 있다 → SUPPORTED / FUNCTIONAL_INGREDIENT_ON_RECORD
    - 원료를 알 수 없거나 RAWMTRL_STD_INFO가 비어 있다 → UNCLEAR / FUNCTION_NOT_CONFIRMED
    - 원료가 RAWMTRL_STD_INFO에 없다 → VIOLATION / FUNCTIONAL_INGREDIENT_ABSENT
11. 그 외 → UNCLEAR / CERTIFICATION_UNCLASSIFIED

# Tool
- dictionary(source=product): 위 제품 정보. query에 필드명을 넣으면 그 필드를 돌려줍니다.
