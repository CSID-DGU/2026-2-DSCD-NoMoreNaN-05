import base64
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from prompts import (COVERAGE, ELEMENTS, ENTAILMENT_AUDIO, ENTAILMENT_VISUAL, CoverageResult, ElementList,
                     EntailmentResult)

MODELS = ("gpt-5.6-sol", "gemini-3.6-flash", "claude-sonnet-5-5")
IMAGE_DETAIL = "original"
MAX_TOKENS = 8192
PARALLEL = 4

HERE = Path(__file__).resolve().parent
DEFINITION = (HERE.parents[1] / "backend/claim_process/prompt/common_claim_head.txt").read_text(encoding="utf-8")

load_dotenv()


def connect(model):
    if model.startswith("gpt"):
        from openai import OpenAI
        return OpenAI()
    if model.startswith("gemini"):
        from google import genai
        return genai.Client()
    from anthropic import Anthropic
    return Anthropic()


def ask_gpt(text, schema, image):
    content = [{"type": "input_text", "text": text}]
    if image:
        b64 = base64.b64encode(Path(image).read_bytes()).decode("utf-8")
        content.append({"type": "input_image", "image_url": f"data:image/jpeg;base64,{b64}", "detail": IMAGE_DETAIL})
    resp = client.responses.parse(model=MODEL, input=[{"role": "user", "content": content}], text_format=schema)
    return resp.output_parsed


def ask_gemini(text, schema, image):
    from google.genai import types
    contents = [text]
    if image:
        contents.append(types.Part.from_bytes(data=Path(image).read_bytes(), mime_type="image/jpeg"))
    config = types.GenerateContentConfig(response_mime_type="application/json", response_schema=schema)
    resp = client.models.generate_content(model=MODEL, contents=contents, config=config)
    return schema.model_validate_json(resp.text)


def ask_claude(text, schema, image):
    content = [{"type": "text", "text": text}]
    if image:
        b64 = base64.b64encode(Path(image).read_bytes()).decode("utf-8")
        content.insert(0, {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}})
    resp = client.messages.parse(model=MODEL, max_tokens=MAX_TOKENS, messages=[{"role": "user", "content": content}],
                                 output_format=schema)
    return resp.parsed_output


def ask(text, schema, image=None):
    fn = {"gpt": ask_gpt, "gemini": ask_gemini, "claude": ask_claude}[MODEL.split("-")[0]]
    return fn(text, schema, image)


def claim_lines(claims):
    return "\n".join(f"{c['claim_id']}: {c['text']}" for c in claims)


def element_lines(elements):
    return "\n".join(f"{e['element_id']}: {e['text']}" for e in elements)


def record(branch, metric, item_id, label, reason):
    return {"branch": branch, "metric": metric, "item_id": item_id, "label": label, "reason": reason}


def align(branch, metric, ids, judgments, skipped):
    got = {j.claim_id if metric == "entailment" else j.element_id: j for j in judgments}
    for i in got.keys() - set(ids):
        skipped["dropped"].append({"branch": branch, "metric": metric, "item_id": i})
    records = []
    for i in ids:
        if i in got:
            records.append(record(branch, metric, i, got[i].label, got[i].reason))
        else:
            skipped["missing"].append({"branch": branch, "metric": metric, "item_id": i})
            records.append(record(branch, metric, i, "UNDETERMINED", "판정 누락"))
    return records


def judge_audio(data, skipped, ref):
    source = "음성 자막"
    transcript = "\n".join(f"[{s['segment_id']}] {s['text']}" for s in data["transcript"])
    claims = data["claims"]
    records = []
    if claims:
        lines = "\n".join(f"{c['claim_id']} ({', '.join(map(str, c['segment_ids']))}): {c['text']}" for c in claims)
        judged = ask(ENTAILMENT_AUDIO.format(transcript=transcript, claims=lines), EntailmentResult).judgments
        records += align("audio", "entailment", [c["claim_id"] for c in claims], judged, skipped)
    if ref is None:
        found = ask(ELEMENTS.format(source=source, definition=DEFINITION, content=f"[음성 자막 원문]\n{transcript}"),
                    ElementList).elements
        elements = [{"branch": "audio", "element_id": f"e{i:02d}", "frame_index": None, "text": e.text}
                    for i, e in enumerate(found, 1)]
    else:
        elements = [e for e in ref if e["branch"] == "audio"]
    if elements:
        judged = ask(COVERAGE.format(source=source, elements=element_lines(elements), claims=claim_lines(claims)),
                     CoverageResult).judgments
        records += align("audio", "coverage", [e["element_id"] for e in elements], judged, skipped)
    return elements, records


def judge_visual(data, skipped, ref):
    source = "장면 이미지"
    claims = data["claims"]
    elements, records = [], []
    for frame in data["frames"]:
        idx = frame["frame_index"]
        in_frame = [c for c in claims if c["frame_index"] == idx]
        if in_frame:
            prompt = ENTAILMENT_VISUAL.format(claims=claim_lines(in_frame))
            judged = ask(prompt, EntailmentResult, frame["path"]).judgments
            records += align("visual", "entailment", [c["claim_id"] for c in in_frame], judged, skipped)
        if ref is None:
            found = ask(ELEMENTS.format(source=source, definition=DEFINITION, content="[장면 이미지]는 첨부한 이미지다."),
                        ElementList, frame["path"]).elements
            frame_elements = [{"branch": "visual", "element_id": f"f{idx}_e{i:02d}", "frame_index": idx,
                               "text": e.text} for i, e in enumerate(found, 1)]
        else:
            frame_elements = [e for e in ref if e["branch"] == "visual" and e["frame_index"] == idx]
        if frame_elements:
            prompt = COVERAGE.format(source=source, elements=element_lines(frame_elements), claims=claim_lines(claims))
            judged = ask(prompt, CoverageResult).judgments
            records += align("visual", "coverage", [e["element_id"] for e in frame_elements], judged, skipped)
        elements += frame_elements
    return elements, records


def run(stem, folder):
    out = OUT / f"{stem}.json"
    if out.exists():
        return
    elements, records, skipped = [], [], {"missing": [], "dropped": []}
    ref = json.loads((REF / f"{stem}.json").read_text(encoding="utf-8"))["elements"] if REF else None
    for suffix, fn in ((".audio_claims.json", judge_audio), (".visual_scene_claims.json", judge_visual)):
        path = folder / f"{stem}{suffix}"
        if path.exists():
            e, r = fn(json.loads(path.read_text(encoding="utf-8")), skipped, ref)
            elements += e
            records += r
    out.write_text(json.dumps({"video_id": stem, "elements": elements, "records": records, **skipped},
                              ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    MODEL, folder = sys.argv[1], Path(sys.argv[2])
    REF = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    if MODEL not in MODELS:
        sys.exit(f"모델은 {', '.join(MODELS)} 중 하나")
    stems = sorted({p.name.rsplit(".", 2)[0] for p in folder.glob("*.audio_claims.json")}
                   | {p.name.rsplit(".", 2)[0] for p in folder.glob("*.visual_scene_claims.json")})
    if REF is None and not MODEL.startswith("gpt"):
        sys.exit("기준 judgments 폴더가 필요함")
    if REF:
        absent = [s for s in stems if not (REF / f"{s}.json").exists()]
        if absent:
            sys.exit(f"기준 judgments에 없는 영상: {', '.join(absent)}")
        for s in stems:
            ref = json.loads((REF / f"{s}.json").read_text(encoding="utf-8"))["elements"]
            audio, visual = folder / f"{s}.audio_claims.json", folder / f"{s}.visual_scene_claims.json"
            frames = {f["frame_index"] for f in json.loads(visual.read_text(encoding="utf-8"))["frames"]} \
                if visual.exists() else set()
            lost = [e["element_id"] for e in ref if (e["branch"] == "audio" and not audio.exists())
                    or (e["branch"] == "visual" and e["frame_index"] not in frames)]
            if lost:
                sys.exit(f"{s}: 입력에 없는 원문을 가리키는 기준 대상 정보 {', '.join(lost)}")
    client = connect(MODEL)
    OUT = HERE / "results" / "judgments" / MODEL
    OUT.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(PARALLEL) as pool:
        list(pool.map(lambda s: run(s, folder), stems))
    rows = []
    for stem in stems:
        for r in json.loads((OUT / f"{stem}.json").read_text(encoding="utf-8"))["records"]:
            rows.append({"video_id": stem, **{k: r[k] for k in ("branch", "metric", "item_id", "label")}})
    (HERE / "results" / "judges").mkdir(exist_ok=True)
    (HERE / "results" / "judges" / f"{MODEL}.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
