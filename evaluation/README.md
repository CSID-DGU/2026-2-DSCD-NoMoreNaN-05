# 평가

TRUEAD 파이프라인의 두 단계, 주장 추출과 주장 판정을 각각 평가한다. 추출·판정 결과는 메인 백엔드(`backend/`)에 있는 코드로 실행되고, 여기서는 채점만 한다. 실행 방법은 각 폴더의 README를 따른다.

| 폴더 | 평가 대상 | 방식 | 지표 |
|---|---|---|---|
| [claim_extraction_eval](claim_extraction_eval/) | 광고 영상에서 추출한 Claim (음성 자막 기반, 시각 정보 기반) | LLM Judge가 Claim을 자막 원문·대표 프레임과 대조 | 원문 충실도, 정보 포괄성 |
| [claim_verification_eval](claim_verification_eval/) | Agent가 Claim마다 내린 최종 라벨 | TRUEAD-Bench 정답(영상 100편, Claim 1,554개)과 대조 | Accuracy, Macro F1, 라벨별 F1, 혼동행렬 |

## claim_extraction_eval

- 원문 충실도: 추출한 Claim이 원문에 실제로 뒷받침되는 비율
- 정보 포괄성: 원문에서 뽑아야 할 정보를 Claim이 얼마나 담았는지의 비율
- Judge 후보: GPT 5.6 Sol, Gemini 3.6 Flash, Claude Sonnet 5.5
- Judge 타당성 검증: 사람 평가자 2명의 라벨과 Judge 판정의 일치율·κ 비교

## claim_verification_eval

- 라벨 6종: DISCLAIMER, VIOLATION, OVERCLAIM, UNCLEAR, SUPPORTED, OUT_OF_SCOPE
- 라벨 분포가 고르지 않아 Accuracy와 함께 Macro F1을 본다.
- 예측이 없는 Claim은 오답으로 센다.

## 데이터

정답, 사람 평가자 라벨, Judge 판정, 결과 리포트는 각 폴더의 `data/`, `results/`에 둔다.
