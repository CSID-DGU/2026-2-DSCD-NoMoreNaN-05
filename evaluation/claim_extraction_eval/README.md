# 주장 추출 평가

음성 자막 기반 Claim(`<stem>.audio_claims.json`)과 시각 정보 기반 Claim(`<stem>.visual_scene_claims.json`)을 Judge로 채점한다.

- 원문 충실도 = 원문에서 뒷받침되는 Claim 수 / 전체 Claim 수 × 100
- 정보 포괄성 = Claim에 담긴 대상 정보 수 / 원문 전체 대상 정보 수 × 100

## 실행

Judge는 `gpt-5.6-sol`, `gemini-3.6-flash`, `claude-sonnet-5-5` 중 하나를 고른다. `.env`에 고른 모델의 키(`OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`)가 있어야 한다. 의존성: `openai`, `google-genai`, `anthropic`, `pydantic`, `python-dotenv`.

```bash
python judge.py gpt-5.6-sol <추출 결과 폴더>    # results/judgments/gpt-5.6-sol/<video_id>.json, results/judges/gpt-5.6-sol.jsonl
python judge.py gemini-3.6-flash <추출 결과 폴더> results/judgments/gpt-5.6-sol
python judge.py claude-sonnet-5-5 <추출 결과 폴더> results/judgments/gpt-5.6-sol
python score.py [judgments 폴더]                 # results/report.md, 기본 results/judgments/gpt-5.6-sol
python validate.py data/raters/rater_a.jsonl data/raters/rater_b.jsonl results/judges/*.jsonl   # results/validation.md
```

<br>

`validate.py` 입력은 한 줄에 판정 하나인 JSONL이다.

```json
{"video_id": "...", "branch": "audio", "metric": "entailment", "item_id": "a01", "label": "SUPPORTED"}
```

- `branch`: `audio` | `visual`, `metric`: `entailment` | `coverage`
- `item_id`: 충실도는 claim_id, 포괄성은 `results/judgments/gpt-5.6-sol`의 element_id
