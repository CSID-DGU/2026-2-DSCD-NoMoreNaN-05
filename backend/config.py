import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
DATA_DIR = BACKEND_DIR / "data"
RUNS_DIR = BACKEND_DIR / "runs"
PAIRS_PATH = DATA_DIR / "manufacturer_pairs.json"

MAP_THRESHOLD = 80
DB_VERSION = "2026-11-03T04:09:56.363154+00:00"
NLI_MODEL = "Huffon/klue-roberta-base-nli"
NLI_STRONG = 0.87
NLI_NONE = 0.13
LAW_MODEL = "BAAI/bge-m3"
LAW_TOP_K = 3
LAW_SCOPE = (1, 2)
LAW_MAX_TOKENS = 1024
AGENT_MAX_RECALLS = 2
AGENT_MAX_WORKER_CALLS = 8
AGENT_ORCH_TURNS = 6
AGENT_WORKER_TURNS = 10
AGENT_LLM_SLOTS = 4
AGENT_CLAIM_PARALLEL = 4
AGENT_DICT_TOP_K = 5
AGENT_DICT_VALUE_CHARS = 1500
AGENT_REASONING_EFFORT = "low"
AGENT_MAX_TOKENS = 1280
AGENT_TIMEOUT = 300.0
JOB_TTL_HOURS = 24
CACHE_STEP_DELAY_SEC = (5, 10, 15)
CHUNK_SEC = 10
CORS_ORIGINS = [o.strip() for o in os.environ.get(
    "TRUEAD_CORS_ORIGINS",
    "http://210.94.179.19:9332,http://210.94.179.19:9321,http://localhost:5173").split(",") if o.strip()]
CACHE_DSN = os.environ.get("TRUEAD_CACHE_DSN", "host=127.0.0.1 port=15432 dbname=truead_cache user=truead_admin gssencmode=disable")
REF_DSN = os.environ.get("TRUEAD_REF_DSN", "host=127.0.0.1 port=15432 dbname=TrueAD_Evidence_Claim user=truead_admin gssencmode=disable options='-c search_path=claim_verification_enriched'")
