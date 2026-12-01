import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from config import CHUNK_SEC

from .errors import ApiError

PATHS = {
    "youtube.com": (r"/shorts/[\w-]+/?",),
    "youtu.be": (r"/[\w-]+/?",),
    "instagram.com": (r"/reels?/[\w-]+/?", r"/p/[\w-]+/?"),
    "tiktok.com": (r"/@[\w.-]+/video/\d+/?",),
    "vm.tiktok.com": (r"/[\w-]+/?",),
    "vt.tiktok.com": (r"/[\w-]+/?",),
}

PHRASES = (
    # yt_dlp/extractor/common.py:1228, 1247
    "This video is only available for registered users",
    "This video is DRM protected",
    # yt_dlp/extractor/tiktok.py:290-292, 331-333, 1009-1012
    "TikTok is requiring login for access to this content",
    "This post may not be comfortable for some audiences",
    "You do not have permission to view this post",
    # yt_dlp/extractor/instagram.py:495-496, 502-503
    "Restricted Video",
    "This content is only available for registered users who follow this account",
    # yt_dlp/extractor/youtube/_video.py:2901 (연령 제한 판별)
    "Sign in to confirm your age",
    # YouTube playabilityStatus 텍스트 (yt_dlp/extractor/youtube/_video.py:198, 818, 902 테스트 fixture)
    "Private video",
    "Video unavailable",
    "This video has been removed",
    # 실측(2026-11-15 live probe): 없는 영상 id
    "This video is unavailable",
)

# 파이프(yt-dlp → ffmpeg 조각)로 받지 못하는 host. 이 host는 조각 없이 지금 방식으로 받는다
NO_PIPE = ()

TRANSIENT = (
    # yt_dlp/extractor/youtube/_video.py:4068, 4072
    "requiring a captcha challenge",
    "has been rate-limited",
)


def host_of(parts) -> str:
    return re.sub(r"^(www|m)\.", "", parts.hostname or "")


def check_url(url: str) -> None:
    try:
        parts = urlsplit(url)
    except ValueError:
        raise ApiError("URL_001") from None
    host = host_of(parts)
    watch = host == "youtube.com" and parts.path == "/watch" and parse_qs(parts.query).get("v")
    if parts.scheme not in ("http", "https") or not (
            watch or any(re.fullmatch(p, parts.path) for p in PATHS.get(host, ()))):
        raise ApiError("URL_001")


def probe(url: str) -> tuple[str, str | None, float | None]:
    with YoutubeDL({"quiet": True, "noplaylist": True}) as ydl:
        try:
            info = ydl.extract_info(url, download=False)
        except DownloadError as e:
            known = any(p in e.msg for p in PHRASES) and not any(m in e.msg for m in TRANSIENT)
            raise ApiError("URL_002" if known else "JOB_001") from None
        except Exception:
            raise ApiError("JOB_001") from None
    if (info.get("_type") in ("playlist", "multi_video") or info.get("is_live") or info.get("_has_drm")
            or info.get("availability") in ("private", "premium_only", "subscriber_only", "needs_auth")):
        raise ApiError("URL_002")
    duration = info.get("duration")
    return info["id"], info.get("title"), None if duration is None else float(duration)


def piped(url: str) -> bool:
    return host_of(urlsplit(url)) not in NO_PIPE


def download(url: str, run_dir: Path, video_id: str) -> Path:
    """전체 mp4와 함께 chunks/에 조각과 조각 목록(chunks.csv)을 쓴다. 끝나면 chunks/.done, 실패면 .failed.
    NO_PIPE host는 조각 없이 mp4만."""
    if not piped(url):
        return download_whole(url, run_dir, video_id)
    chunks = run_dir / "chunks"
    chunks.mkdir(exist_ok=True)
    path = run_dir / f"{video_id}.mp4"
    codes = None
    try:
        yt = subprocess.Popen([sys.executable, "-m", "yt_dlp", "--no-playlist", "-q", "-f", "bestvideo+bestaudio/best",
                               "-S", "vcodec:h264,acodec:aac", "--merge-output-format", "mp4", "-o", "-", url],
                              stdout=subprocess.PIPE, start_new_session=True)
        ff = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
                               "-map", "0", "-c", "copy", "-movflags", "+faststart", str(path),
                               "-map", "0", "-c", "copy", "-f", "segment", "-segment_time", str(CHUNK_SEC),
                               "-segment_format", "mp4", "-reset_timestamps", "1",
                               "-segment_list", str(chunks / "chunks.csv"), "-segment_list_type", "csv",
                               str(chunks / f"{video_id}_c%03d.mp4")],
                              stdin=yt.stdout, start_new_session=True)
        yt.stdout.close()
        codes = (yt.wait(), ff.wait())
    finally:
        # 조각을 따라가는 추출 프로세스는 이 표시로 끝난다
        (chunks / (".done" if codes == (0, 0) else ".failed")).touch()
    if codes != (0, 0):
        raise RuntimeError(f"다운로드 실패 (yt-dlp {codes[0]}, ffmpeg {codes[1]})")
    return path


def h264(path: Path) -> bool:
    codec = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                     "stream=codec_name", "-of", "csv=p=0", str(path)], text=True).strip()
    return codec == "h264"


def download_whole(url: str, run_dir: Path, video_id: str) -> Path:
    opts = {"quiet": True, "noplaylist": True,
            "outtmpl": str(run_dir / f"{video_id}.%(ext)s"),
            "format": "bestvideo+bestaudio/best", "merge_output_format": "mp4",
            "postprocessors": [{"key": "FFmpegVideoConvertor", "preferedformat": "mp4"}]}
    with YoutubeDL(opts) as ydl:
        ydl.download([url])
    path = run_dir / f"{video_id}.mp4"
    if not path.exists():
        raise FileNotFoundError(path)
    return path
