# TRUEAD

2026년 2학기 데이터사이언스캡스톤디자인 No More NaN팀

SNS 건강기능식품 광고 영상에서 광고 주장(Claim)을 추출하고, 식약처 공개 데이터와 대조해 주장마다 판정 결과와 근거를 보여 주는 서비스입니다.

## 데모

<div align="center">
  <video src="https://github.com/user-attachments/assets/12f52057-2686-4e41-b90a-3c743503c2fa" controls width="600"></video>
</div>

## 동작 방식

1. **영상 수신**: 광고 URL의 영상을 10초 조각 단위로 받으며 바로 분석을 시작합니다.
2. **주장 추출**: 음성 자막 기반(STT)과 시각 정보 기반(화면 글자·장면, VLM) 두 갈래로 Claim을 뽑고 하나로 합칩니다.
3. **제품 매핑**: 광고 제품을 식약처 건강기능식품 DB의 제품과 연결합니다.
4. **주장 판정**: Orchestrator가 Plan, Dispatch, Review 단계를 거쳐 Claim 유형별 Worker에게 검증을 맡기고, 코드가 결과를 하나의 라벨로 합칩니다.
5. **리포트**: 판정마다 근거를 설명하는 문장을 LLM으로 만들어 화면에 보여 줍니다.

판정 라벨은 SUPPORTED, OVERCLAIM, VIOLATION, DISCLAIMER, UNCLEAR, OUT_OF_SCOPE 6종입니다.

## 폴더

| 폴더 | 내용 |
|---|---|
| [backend](backend/) | 전체 파이프라인과 FastAPI 서버. 주장 추출(`claim_process/claim_extraction/`), 제품 매핑·Agent 판정·설명문(`claim_process/claim_verification/`), API·작업 큐·결과 캐시(`app/`). 환경 준비와 실행은 [backend/README.md](backend/README.md) |
| [frontend](frontend/) | 광고 URL 입력, 분석 진행 상황, 주장별 판정 결과를 보여 주는 웹 화면(React, Vite). 실행은 [frontend/README.md](frontend/README.md) |
| [evaluation](evaluation/) | 주장 추출 평가(원문 충실도·정보 포괄성, LLM Judge)와 주장 판정 평가(Accuracy·Macro F1, TRUEAD-Bench). 설명은 [evaluation/README.md](evaluation/README.md) |
