# 판정 평가

Agent 최종 라벨(`final_label`)을 TRUEAD-Bench 정답(`gold_label`, 1,554개)과 대조한다.

## 데이터

`data/claims_with_db_labeled.json`(정답), `data/claims_with_db.json`(라벨 없는 입력). git에 올리지 않는다.

## 실행

```bash
python evaluate.py <run_dir>/04_final_results.json [data/claims_with_db_labeled.json]
```

- 매칭 키: `(video_id, product_ref, claim_id)`. 정답·예측 어느 쪽이든 키가 중복되면 멈춘다.
- 예측이 없는 정답 Claim은 `MISSING`(오답)으로 센다.
- 결과: `results/report.md`(Accuracy, Macro F1, 라벨별 P/R/F1, 혼동행렬), `results/errors.json`(오답 목록)
