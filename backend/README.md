# TRUEAD Backend

광고 영상에서 주장(claim)을 추출하고, 식약처 데이터와 관련 법령을 근거로 검증해 결과를 API로 제공한다.

처리 순서: 영상 가져오기 → 주장 추출 → 제품 매핑 → 주장 검증 → 설명문 생성

## 디렉토리 구조

```
backend/
├── main.py                    # 영상 파일 1편을 처음부터 끝까지 처리
├── config.py                  # 설정값
├── files.py                   # JSON 입출력, 실행 결과 폴더 생성
├── setup.sh                   # 환경 설치 (최초 1회)
├── start.sh                   # API 서버 실행
├── paths.sh                   # 셸 스크립트가 함께 쓰는 경로
├── requirements.txt
├── pyproject.toml
├── app/                       # FastAPI 서버
│   ├── main.py                # 앱 생성, 시작·종료 처리
│   ├── routes.py              # API 엔드포인트
│   ├── docs.py, examples.json # API 문서용 응답 예시
│   ├── errors.py              # 에러 코드와 메시지
│   ├── jobs.py                # 작업 상태 관리
│   ├── worker.py              # 작업 큐, 파이프라인 실행
│   ├── video.py               # 영상 주소 확인, 다운로드
│   ├── llm.py                 # LLM 서버 시작·종료
│   ├── cache.py               # 결과 캐시
│   └── result.py              # 최종 결과를 API 응답 형식으로 변환
├── claim_process/             # 주장 추출·검증 파이프라인
│   ├── claim_extraction/      # 주장 추출
│   │   ├── audio/             # 음성 인식, 음성 자막 기반 추출
│   │   ├── visual/            # 주요 장면 선택, 시각 정보 기반 추출
│   │   └── alignment/         # 두 추출 결과 통합, 제품 정리
│   ├── claim_verification/    # 주장 검증
│   │   ├── product_mapping/   # 영상 속 제품을 식약처 DB 제품과 연결
│   │   ├── agent/             # Agent 검증, 판정 라벨 통합
│   │   └── explanation/       # 판정 설명문 생성
│   ├── prompt/                # LLM 프롬프트
│   └── scripts/               # 단계별 실행, 데이터 적재
├── data/                      # 제조사 목록, 참조 DB 덤프
└── runs/                      # 실행 결과 (실행할 때 생성)
```

파이프라인의 단계별 실행과 산출물은 [claim_process/README.md](claim_process/README.md)에 있다.

## 실행 방법

NVIDIA GPU 3장 이상, CUDA Toolkit, conda, git, 디스크 여유 공간 150GB 이상이 필요하다.

### 1. 설치 (최초 1회)

```bash
cd backend
bash setup.sh
```

conda 환경, 모델, 데이터베이스를 한 번에 준비한다. 모델을 내려받으므로 오래 걸린다.

### 2. API 서버 실행

```bash
conda activate truead
./start.sh
```

Ctrl-C를 한 번 누르면 진행 중인 작업을 마친 뒤 종료한다.

### 3. 영상 1편만 처리

API 서버 없이 영상 파일을 바로 처리한다. 데이터베이스가 켜져 있어야 한다.

```bash
conda activate truead
python main.py <영상.mp4> [--url URL] [--title 제목]
```

결과는 `runs/` 아래 실행별 폴더에 저장된다.
