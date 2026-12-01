# TRUEAD Agent

제품 매핑이 완료된 영상·Claim JSON과 보강된 SQLite를 받아, **Orchestrator → Skill Worker → Review → 판정 통합 → 영상 리포트**를 실행하는 독립 소스 브랜치다.

`Agent` 브랜치는 실행 소스만 배포한다. 기존 `main`·`data-selection`과 작업 폴더를 섞지 않도록 새 디렉터리에 복제한다. 입력·정답·평가 결과 JSON, DB, 원천 CSV, 모델 가중치와 계정 인증정보는 포함하지 않는다. 제품명 재매핑·영상 수집·Claim 추출·정답 평가를 다시 수행하는 브랜치가 아니다.

## 들어 있는 기능

- 영상별 `product_ref`와 기존 `confirmed / unresolved / not_found`를 유지한다. 미확정 제품·유효하지 않은 참조는 다른 검사보다 먼저 `UNCLEAR`로 처리한다.
- Orchestrator가 원문 구간별 검증 계획을 세우고 Skill을 동적으로 선택한다. 복수 Skill·독립 Worker 병렬 호출과 피드백 재검토를 지원한다.
- `ingredient`, `amount`, `approval`, `efficacy`, `restricted-wording`의 지침과 전용 도구를 제공한다.
- 같은 제품의 공식 기능성·원재료·규격·섭취 방법·주의사항·등록 및 원료 인정정보를 읽기 전용으로 조회한다. 긴 값은 구간을 이어 조회할 수 있다.
- 성분 이명 사전, 기존 33종 영양성분 기준치, Decimal 계산 도구와 실제 로컬 NLI를 연결한다.
- Worker 결과를 기존 우선순위로 통합한다. 리포트 작성기는 확정된 라벨을 변경할 수 없다.
- Astra/Sol 선택, 완료 결과 보존, 중단·재개, 기술 오류 기록·제한된 재시도, 입력·DB·코드 해시 및 실제 모델 도구 호출 기록을 제공한다.
- 추론 중 외부 웹 검색은 제공하지 않는다. 조회하지 않은 근거나 NLI 점수를 만들어 대체하지 않는다.

최신 합의에 따라 독립적인 면책·인물 자격·주장 없는 문장은 `OUT_OF_SCOPE`다. 혼합 문장에 제품 주장이 있으면 해당 부분은 검증한다. 제품 매핑 상태를 바꾸거나 후보를 확정으로 올리지 않는다.

## 1. 설치

Python **3.12 이상**, Git, 로그인된 **native Codex CLI 실행 파일**이 필요하다. Codex 계정 인증은 사용하는 PC/서버에서 별도로 한다. 프로젝트에는 토큰을 넣지 않는다.

```bash
git clone --branch Agent --single-branch https://github.com/CSID-DGU/2026-2-DSCD-NoMoreNaN-05.git TRUEAD-Agent
cd TRUEAD-Agent
python -m venv .venv
```

가상환경 활성화:

```powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
```

```bash
# Linux / macOS
source .venv/bin/activate
```

```bash
python -m pip install -r requirements.txt
python -m claim_verification.agentic doctor
```

Agent 본체는 표준 라이브러리를 사용한다. Codex CLI는 별도 설치하며, 이 transport는 `exec --ignore-user-config --json --ephemeral --output-schema` 등을 지원하는 CLI가 필요하다. `doctor`는 CLI 플래그·로그인을 검사하며 모델을 호출하지 않는다. 미지원 CLI이면 명시적으로 중단한다. 이 브랜치가 모든 공개 CLI 버전이나 다른 계정의 모델 이용 권한을 보장하지는 않는다.

실행 파일을 자동으로 찾지 못하면 `CODEX_EXECUTABLE`을 설정하거나 준비/실행 명령에 `--codex-executable /path/to/codex`를 추가한다. Windows에서는 `.cmd` 래퍼 대신 native `.exe`를 지정한다. 계정 인증은 `codex login`으로 진행한다.

## 2. 실제 NLI 준비

기존 실험에 사용한 공개 체크포인트를 **같은 revision으로 고정**했다. 설치·최초 다운로드 시 인터넷을 사용하며, 이후 추론은 로컬에서 수행한다.

```bash
python -m pip install -r requirements-nli.txt
python -m scripts.download_public_nli
```

- 체크포인트: `Huffon/klue-roberta-base-nli`
- revision: `3778d23ecb30a63babb17f5efb37b1493b08d975`
- 위치: `local_models/klue_roberta_nli/` — Git 제외
- CPU 실행, 파일 해시·클래스 순서·3개 방향성 예제 검사를 수행한다.
- E ≥ 0.87 / E ≤ 0.13 / C ≥ 0.9, 제한 표현 E ≥ 0.9는 현재 프로젝트 기준을 유지한다. 다른 체크포인트에 대한 재검증된 성능 임계값이라는 뜻은 아니다.

아래 `--local-nli`는 준비된 모델을 로컬 서비스로 시작하거나 재사용한다. 다른 로컬 서버/SSH 터널을 사용한다면 대신 `--nli-url http://127.0.0.1:포트/score --nli-model 실제체크포인트ID`를 지정한다. 둘을 함께 쓰지 않는다.

NLI를 연결하지 않은 실행도 허용하지만, 필요한 비교가 불가능하면 `available=false`로 기록한다. 정상 점수로 대체하지 않으므로 전체 기능을 쓰려면 NLI를 연결한다.

## 3. 입력과 DB

입력은 **영상 객체 목록**인 기존 JSON이다. 최소 형태는 아래와 같다. 예시는 문서 내 설명이며 별도 JSON 파일로 배포하지 않는다.

```json
[
  {
    "video_id": "ad_001",
    "url": "https://www.youtube.com/watch?v=VIDEO_ID",
    "products": [
      {
        "product_ref": "p01",
        "product_id": 6411,
        "match": {"status": "confirmed"}
      }
    ],
    "claims": [
      {
        "claim_id": "c01",
        "product_ref": "p01",
        "text": "광고에서 추출한 원문",
        "claim_type": ["EFFECT"],
        "ingredients": [],
        "effect": "광고에서 추출한 효과",
        "quantity": null,
        "intake_basis": null
      }
    ]
  }
]
```

`product_id`는 사용하는 DB의 실제 행 ID여야 한다. 기존 `evi_product.product_id`도 읽는다. ID가 없는 구형 입력은 이미 확정된 정확하고 유일한 `manufacturing_report_number`로 행 위치만 복원하며, 이름을 다시 검색하지 않는다. 번호가 없거나 중복이면 명시적인 ID를 요구한다.

SQLite의 `products` 테이블과 `product_id`가 필수다. 현재 보강 DB의 `main_functionality`, `specification`, `intake_method`, `intake_precautions`, `RAWMTRL_NM`, `INDIV_RAWMTRL_NM`, `ETC_RAWMTRL_NM`, `CAP_RAWMTRL_NM`, `RAWMTRL_STD_INFO` 등을 그대로 조회한다. 없는 컬럼은 없는 정보로 취급하고, 다른 제품 자료를 빌리지 않는다. 이 브랜치는 DB 스키마나 데이터를 수정하지 않는다.

원본 `effect`를 포함한 Claim 필드는 출력의 `original_claim`에 그대로 남는다. 추출된 `claim_type`과 예전 A·B 예측은 Agent에게 제공하거나 고정 분기에 사용하지 않는다. 정답·합성 여부·검토 메모 역시 모델 입력에서 제외한다. 제품별 `DB` 사전 묶음 대신 연결된 실제 DB 행을 도구로 조회한다.

## 4. 입력 → 판정 → 리포트 실행

프로젝트 루트에서 실행한다. 입력과 DB는 프로젝트 밖 경로도 가능하고, 출력은 프로젝트 안에 둔다.

```bash
python -m claim_verification.agentic run --input /path/claims_with_db.json --database /path/claim_verification.sqlite --out runs/run001 --model sol --effort low --local-nli
```

기본은 **모든 Claim**이다. 소량 점검은 `--limit 5`, 리포트 없이 판정까지만 실행하려면 `--no-report`를 추가한다. 실제 실행은 선택한 Codex 계정의 모델 사용량을 소비한다. 모델은 `--model sol` / `--model astra` 또는 `gpt-6-sol` / `gpt-6-astra`를 명시하며, Orchestrator·Worker·리포트에 동일하게 적용된다. 생략한 초기 모델은 Astra/low이고 자동 모델 변경은 없다.

모델 호출 전 준비 파일만 만들 수도 있다.

```bash
python -m claim_verification.agentic prepare --input /path/claims_with_db.json --database /path/claim_verification.sqlite --out runs/run001 --model sol --local-nli
python -m claim_verification.agentic execute --out runs/run001 --model sol
```

Claim 병렬 수는 `--parallel-claims 1`~`4`(기본 4), Claim 내부 독립 Worker는 `--worker-parallelism 1`~`2`(기본 2)로 제한한다. 여유 메모리가 부족하면 추가 병렬 실행을 줄인다. 모델별 속도·사용량은 입력과 도구 호출 수에 따라 달라진다.

## 5. 중단·진행 확인·재개

다른 터미널에서 다음 명령을 실행한다.

```bash
python -m claim_verification.agentic status --out runs/run001
python -m claim_verification.agentic stop --out runs/run001
```

현재 진행 중인 Claim을 완료·저장한 뒤 새 작업을 시작하지 않는다. `status`가 `stopped_by_user` 또는 `completed`가 된 것을 확인한다. 재개:

```bash
python -m claim_verification.agentic execute --out runs/run001 --model sol
```

이전 Astra 완료분을 보존한 채 남은 작업을 Sol로 바꿀 수 있다. 완료 파일은 덮어쓰지 않고 모델 변경 이력과 모델별 건수를 남긴다. 준비 후 입력·DB·코드를 바꾸면 해시 검증으로 중단하므로, 새 코드나 DB로 실행할 때는 새 출력 폴더를 만든다.

진행 중인 실행을 중복으로 시작하지 않는다. 프로세스를 강제로 종료한 경우 `run_state.json`과 실행 로그를 확인하고, 동일 PID/하위 프로세스가 실제 종료됐는지 확인해야 한다. `running` 표시가 남은 상태를 자동으로 정상 중단으로 간주하지 않는다. 정상 stop 방식으로 중단하는 것을 권장한다.

기술 오류는 로그를 보존하고 Claim당 한 번 재시도한다. 이전 프로세스가 남긴 미완료 시도는 자동 재실행하지 않으며, 로그와 프로세스를 확인한 뒤 `execute ... --retry-failed`를 명시하면 시도를 보존하여 재개한다. 호출 실패를 `UNCLEAR` 같은 정상 판정으로 꾸미지 않는다.

Windows 알림이 필요하면 별도 터미널에서 `python -m scripts.watch_claim_evaluation --out runs/run001`을 실행한다. 이 감시기는 오류·장시간 무응답·예상치 못한 종료를 로컬 팝업으로 알린다. 리눅스에서는 `status` 및 로그를 확인한다.

## 6. 생성되는 출력

| 파일/폴더 | 내용 |
|---|---|
| `internal_results.json` | Claim ID·제품 ID·원본 Claim·최종 라벨·이유·Skill별 결과·조회 근거·정보 부족 |
| `verification_reports.json` | 영상 ID·URL·영상 요약·Claim별 설명·고정된 최종 라벨 |
| `claims/` | Claim별 결과·완료 해시·실패 시도 보존 |
| `calls/` | 역할별 실제 모델 호출·도구 응답·관찰·검증된 receipt |
| `model_selections/` | 모델 변경 이력 및 보존한 완료 결과의 해시 |
| `run_state.json` | 진행 단계·완료 수·모델·오류 |
| `execution_audit.json`, `prediction_seal.json` | 실제 모델/도구 호출 및 입력·출력 무결성 검사 기록 |

출력은 **Agent 모듈의 내부 결과·리포트 규격**이다. 기존 Mechanism A·B의 입력용 JSON을 임의 대체하지 않는다. 원본 제품 매핑 상태와 Claim 필드를 변경하지 않으며, 팀 수신 코드와 합의 없이 새로운 상태값을 추가하지 않는다. 평가 정답이나 정확도 집계는 이 실행 경로에 들어 있지 않다.

## 7. 테스트 및 소스 구성

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

테스트는 임시 SQLite와 mock 응답으로 입력부터 출력·재개·도구 범위·NLI 프로토콜을 확인한다. 유료 모델 호출이나 모델 다운로드를 하지 않는다. 실제 LLM 판정 정확도, 법적 판단의 타당성 또는 다른 서버의 설치 완료를 보장하는 시험은 아니다.

```text
claim_verification/agentic/     # CLI, 실행, Orchestrator/Worker, RAG, NLI·계산, MCP
  prompts/                    # 역할별 프롬프트
  skills/                     # 5개 Skill 지침
claim_verification/reference/ # 실행에 필요한 공통 사전·기준치·단위(제품/평가 데이터 아님)
claim_verification/nli.py      # 기존 HTTP NLI 인터페이스
scripts/                      # 고정 NLI 다운로드·서비스, 진행 감시
tests/                        # 오프라인 동작 검증
```

참조 사전은 기존 프로젝트의 2,516개 원료명 키를 Python 상수로 동일하게 보존했다. 기존 33종 기준치와 단위 상수도 그대로 사용한다. 이 자료는 제품 사실을 증명하는 근거 대신 사용할 수 없다. [구조 및 판정 경계](claim_verification/agentic/README.md)를 함께 참고한다.

`.gitignore`는 JSON·CSV·SQLite·SQL 덤프·모델·로그·환경변수 파일과 `runs/`, `local_models/`를 제외한다. 입력·DB·모델은 실행 환경에서 별도로 준비한다.
