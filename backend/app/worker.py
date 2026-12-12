import queue
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from claim_process.claim_extraction import extraction
from claim_process.claim_extraction import main as pipeline
from claim_process.claim_extraction.common import follow
from claim_process.claim_verification import agent, chunked, product_mapping

from . import cache, jobs, llm, video

_queue: queue.Queue | None = None
_thread: threading.Thread | None = None
_stopping = threading.Event()


def start() -> None:
    global _queue, _thread, _stopping
    _stopping = threading.Event()
    _queue = queue.Queue()
    _thread = threading.Thread(target=loop, daemon=True)
    _thread.start()


def stop() -> None:
    _stopping.set()
    _queue.put(None)
    _thread.join()


def submit(job_id: str) -> None:
    _queue.put(job_id)


def loop() -> None:
    while True:
        job_id = _queue.get()
        if job_id is None or _stopping.is_set():
            return
        try:
            process(job_id)
        except Exception:
            traceback.print_exc()


@contextmanager
def timed(job_id: str, name: str):
    """단계 소요 시간을 서버 로그에 한 줄 남긴다."""
    t0 = time.monotonic()
    try:
        yield
    finally:
        print(f"[time] {job_id} {name} {time.monotonic() - t0:.1f}s", flush=True)


def chunk_mode(job: dict) -> bool:
    """chunks/.whole: 조각 영상이 h264가 아니라 영상 전체 흐름으로 돌린 작업."""
    return (video.piped(job["url"]) and pipeline.chunkable()
            and not (jobs.RUNS_DIR / job["job_id"] / "chunks" / ".whole").exists())


def chunks_h264(job: dict) -> bool:
    """첫 조각의 영상 코덱이 h264인지. 조각이 하나도 없으면 False."""
    first = next(follow(jobs.RUNS_DIR / job["job_id"] / "chunks"), None)
    return first is not None and video.h264(first[1])


def fetch(job: dict) -> None:
    with timed(job["job_id"], "fetch"):
        video.download(job["url"], jobs.RUNS_DIR / job["job_id"], job["video"]["video_id"])


def extract(job: dict) -> list[dict] | None:
    run_dir = jobs.RUNS_DIR / job["job_id"]
    with timed(job["job_id"], "extract"):
        return extraction.run(run_dir / f"{job['video']['video_id']}.mp4", run_dir, url=job["url"],
                              title=job["video"]["title"], new_session=True,
                              chunks_dir=run_dir / "chunks" if chunk_mode(job) else None)


def extract_after_llm(job: dict) -> bool:
    """조각 영상이 h264가 아니면 조각 추출을 하지 않고 chunks/.whole을 남긴 뒤 False."""
    if not chunks_h264(job):
        (jobs.RUNS_DIR / job["job_id"] / "chunks" / ".whole").touch()
        return False
    llm.wait()
    extract(job)
    return True


def verify_chunks(job: dict, extracting) -> chunked.Verifier | None:
    info = {"video_id": job["video"]["video_id"], "url": job["url"], "title": job["video"]["title"]}
    with timed(job["job_id"], "verify_chunks"):
        return chunked.run(jobs.RUNS_DIR / job["job_id"], info, extracting)


def finalize(job: dict, verified: chunked.Verifier) -> list[dict]:
    return chunked.finalize(jobs.RUNS_DIR / job["job_id"], verified)


def mapping(job: dict, videos: list[dict]) -> list[dict]:
    run_dir = jobs.RUNS_DIR / job["job_id"]
    with timed(job["job_id"], "mapping"):
        return product_mapping.run(videos, run_dir, input_path=run_dir / "01_claims.json")


def verdicts(job: dict, videos: list[dict]) -> None:
    run_dir = jobs.RUNS_DIR / job["job_id"]
    with timed(job["job_id"], "verdicts"):
        agent.run(videos, run_dir, input_path=run_dir / "02_claims_with_db.json")


def explain(job: dict) -> None:
    from claim_process.claim_verification import explanation

    with timed(job["job_id"], "explain"):
        explanation.run(jobs.RUNS_DIR / job["job_id"])


def mapping_all_failed(videos: list[dict]) -> bool:
    v = videos[0]
    no_confirmed = not any(p["match"]["status"] == "confirmed" for p in v["products"])
    no_ref = all(c.get("product_ref") is None for c in v["claims"])
    return no_confirmed or no_ref


def run_whole(job: dict) -> bool:
    try:
        fetch(job)
    except Exception:
        jobs.set_failed(job["job_id"], 1, "VIDEO_FETCH_FAILED")
        return False
    return run_rest(job)


def run_rest(job: dict) -> bool:
    """받은 mp4 전체로 추출부터 설명문까지."""
    job_id = job["job_id"]
    job = jobs.set_running(job_id, 2)
    try:
        llm.wait()
        videos = extract(job)
    except Exception:
        jobs.set_failed(job_id, 2, "CLAIM_EXTRACT_FAILED")
        return False
    job = jobs.set_running(job_id, 3)
    if not videos[0]["claims"]:
        jobs.set_failed(job_id, 3, "NO_CLAIMS")
        return False
    try:
        videos = mapping(job, videos)
        if mapping_all_failed(videos):
            jobs.set_failed(job_id, 3, "PRODUCT_MAPPING_ALL")
            return False
        verdicts(job, videos)
        explain(job)
    except Exception:
        jobs.set_failed(job_id, 3, "VERIFY_FAILED")
        return False
    return True


def run_chunks(job: dict) -> bool:
    """받기(이 스레드)·조각 추출(E)·조각 검증(V)을 함께 돌리고, 끝나면 경계 통합·결합 후 설명문."""
    job_id = job["job_id"]
    (jobs.RUNS_DIR / job_id / "chunks").mkdir()
    with timed(job_id, "chunks"), ThreadPoolExecutor(2) as pool:
        e = pool.submit(extract_after_llm, job)
        v = pool.submit(verify_chunks, job, e)
        try:
            fetch(job)
        except Exception:
            jobs.set_failed(job_id, 1, "VIDEO_FETCH_FAILED")
            return False
        job = jobs.set_running(job_id, 2)
        if e.exception() is not None:
            jobs.set_failed(job_id, 2, "CLAIM_EXTRACT_FAILED")
            return False
        if e.result():
            job = jobs.set_running(job_id, 3)
            try:
                videos = finalize(job, v.result())
            except Exception:
                traceback.print_exc()
                jobs.set_failed(job_id, 3, "VERIFY_FAILED")
                return False
    if not e.result():
        return run_rest(job)
    if not videos[0]["claims"]:
        jobs.set_failed(job_id, 3, "NO_CLAIMS")
        return False
    if mapping_all_failed(videos):
        jobs.set_failed(job_id, 3, "PRODUCT_MAPPING_ALL")
        return False
    try:
        explain(job)
    except Exception:
        jobs.set_failed(job_id, 3, "VERIFY_FAILED")
        return False
    return True


def process(job_id: str) -> None:
    try:
        job = jobs.load_raw(job_id)
        if job is None or jobs.expired(job, jobs.now()):
            raise jobs.Cancelled(job_id)
        run_dir = jobs.RUNS_DIR / job_id
        video_id = job["video"]["video_id"]
        try:
            hit = cache.restore_into(video_id, run_dir)
        except Exception:
            traceback.print_exc()
            for name in ("04_final_results.json", f"{video_id}.mp4"):
                (run_dir / name).unlink(missing_ok=True)
            hit = False
        if hit:
            jobs.set_done(job_id, cached=True)
            return
        job = jobs.set_running(job_id, 1)
        if not (run_chunks if chunk_mode(job) else run_whole)(job):
            return
        job = jobs.set_done(job_id)
        try:
            cache.publish(job)
        except Exception:
            traceback.print_exc()
    except jobs.Cancelled:
        jobs.remove(job_id)
