# 1130 Skill·Worker 판정 실행 경로

제품 매핑 이후를 PDF와 최신 합의에 맞춰 구현한 별도 모듈이다. 기존 A/B 실행기와 이전 실험 결과는 보존한다.

## 구현한 흐름

1. 같은 영상의 `product_ref`로 제품을 찾는다. 미확정·미발견·잘못된 참조는 **다른 검사보다 먼저 Claim을 `UNCLEAR`**로 처리한다. 제품 매핑 상태는 수정하지 않는다.
2. Orchestrator는 Claim 원문과 `product_id`, 짧은 Skill catalog만 받는다. 기존 A/B 라벨·이유·타입별 DB 묶음·추출 `claim_type`은 제공하지 않는다.
3. Orchestrator가 검증 전략을 세우고 원문의 구간을 나누어 Skill을 선택한다. 독립적인 면책·인물 자격·주장 없음은 이번 합의에 따라 `OUT_OF_SCOPE`로 처리한다. 혼합 문장의 제품 주장은 Worker에 전달한다.
4. Worker는 해당 Skill 본문과 허용된 도구만 받는다. `ingredient`, `amount`, `approval`, `efficacy`, `restricted-wording`을 제공한다. 필요한 Skill을 여러 개 선택하고 독립 Worker를 제한된 개수로 병렬 호출할 수 있다.
5. `restricted-wording`은 **같은 원문 구간에 대한 efficacy 결과 이후**에만 실행할 수 있다. 코드가 실제 결과를 context로 넣는다. efficacy를 재검토하면 이전 context를 사용한 restricted 결과는 다시 검토해야 한다.
6. Orchestrator는 누락·전략·근거 적합성을 Review하고, 구체적인 피드백과 함께 재호출하거나 계획을 수정한다. Worker 결과를 직접 바꾸지 못한다. Review는 가장 최근 응답의 observation_token을 받아야 하므로, Worker 결과를 관찰하기 전에 검토 완료를 미리 요청할 수 없다.
7. 모든 현재 작업과 피드백이 해결된 뒤 코드가 `VIOLATION > OVERCLAIM > UNCLEAR > SUPPORTED > OUT_OF_SCOPE`로 통합한다. 최종 LLM은 고정된 판정의 근거 설명과 영상 요약만 작성한다.

독립 면책을 `DISCLAIMER` 대신 `OUT_OF_SCOPE`로 처리하는 것은 사용자의 최신 명시적 변경이다. 기존 파이프라인의 라벨 집합이나 상태값을 전역 교체하지 않았다.

## 입력과 기존 JSON 호환 범위

기존과 같은 영상 목록 구조를 받는다. `video_id`, `products`, `claims`, 원문 `text`, `claim_id`, `product_ref`, 기존 `match.status`를 사용한다. 제품의 `DB`나 Claim의 `claim_type`은 필요하지 않다.

```json
[
  {
    "video_id": "v1",
    "products": [
      {"product_ref": "p1", "product_id": 6411, "match": {"status": "confirmed"}}
    ],
    "claims": [
      {"claim_id": "c1", "product_ref": "p1", "text": "광고 원문", "effect": null}
    ]
  }
]
```

`effect` 등 원본 Claim 필드를 덮어쓰거나 제거하지 않는다. 예전 JSON에 남은 `claim_type`도 원본 기록에는 보존하되 Agent에게 전달하거나 분기에 사용하지 않는다. 추출 담당자의 별도 코드를 이 모듈에서 수정하지는 않는다.

기존 전달 JSON에 제품 ID가 없다면, 이미 확정된 행의 **정확하고 유일한 신고번호**로 DB 위치만 복원한다. 번호가 없거나 여러 행이면 임의 선택하지 않고 준비 단계에서 명시적인 `product_id`를 요구한다. 제품명 재검색이나 매핑률 변경은 하지 않는다.

출력 `internal_results.json`은 이 실행 경로의 내부 검토 자료이며 팀의 기존 A/B 수신 JSON을 자동 대체하는 파일이 아니다. `original_claim`에 원본을 보존하고 `final_label`, 실제 Worker 결과, 근거와 실행 기록을 저장한다. `verification_reports.json`은 별도 리포트 자료다. 수신 측 호환성을 확인하지 않은 새 전달 형식으로 지정하지 않는다.

## 도구

- **Dictionary:** 지정 SQLite의 같은 제품 행 전체 컬럼을 검색/조회한다. `BASE_STANDARD`, `MAIN_FNCTN` 등 기존 별칭도 지원한다. 필드가 길면 잘림과 offset을 표시하며 다음 구간을 조회할 수 있다. reference는 기존 프로젝트의 **33종 기준치**와 원료 이명 사전을 사용한다. 자료의 버전·연령 조건·한계를 함께 반환한다. 36종을 담은 이전 실험 참고자료로 조용히 교체하지 않았다.
- **Calculator:** `amount`만 사용한다. 제한된 숫자·변수와 `+ - * /`를 Decimal로 계산한다. `eval`, 임의 Python, 파일/네트워크 실행을 제공하지 않는다. 단위·기준의 적절성은 Worker/Review에서 확인한다.
- **NLI:** `efficacy`, `restricted-wording`만 사용한다. 공식 기능성/주의사항과의 비교 및 질병·의약품 가설 비교를 목적별로 기록한다. 점수는 라벨이 아닌 관찰값이다. E ≥ 0.87, E ≤ 0.13, C ≥ 0.9 및 제한 표현 E ≥ 0.9를 반환한다. 실제 판단은 Worker가 원문 전체와 적용 조건을 검토한다.

**외부 웹 검색 도구는 없다.** 실제 실행 시 Claim과 조회된 근거는 선택한 Codex 모델로 전송된다. NLI는 보유 서버에 연결하는 로컬 주소 또는 SSH 터널을 사용한다. 서버가 없으면 미연결을 반환하고 점수를 만들지 않는다. `KLUE-RoBERTa`라는 계열명만으로 체크포인트를 추정하지 않으며 연결 시 실제 `--nli-model`을 지정해야 한다.

## Execution

See the root [README](../../README.md) for installation, input/output and resume instructions.

```bash
python -m claim_verification.agentic run --input /path/claims_with_db.json --database /path/claim_verification.sqlite --out runs/run001 --model sol --local-nli
python -m claim_verification.agentic status --out runs/run001
python -m claim_verification.agentic stop --out runs/run001
python -m claim_verification.agentic execute --out runs/run001 --model sol
```

The default population is every input Claim. `--limit` is optional. `prepare` makes no cloud model calls. `run`/`execute` consume usage of the logged-in Codex account.
Completed predictions remain immutable across explicit Astra/Sol switches. Model choices, actual tool calls and failed attempts are recorded. Existing product statuses and judgment criteria are unchanged by packaging.

## 검증 범위와 제한

오프라인 테스트는 분기·근거 범위·도구·호출 순서·리뷰·집계·입출력 보존을 검증한다. 실제 LLM의 전략 선택, 의미 판단, 법적 타당성이나 판정 정확도를 보증하지 않는다. 이전 Astra/Sol 정확도는 A/B 결과를 입력했던 실험 수치이며 이 Agent 단독 구조의 성능이 아니다. NLI 체크포인트의 실제 연결과 새 구조의 모델 평가는 별도로 필요하다.
