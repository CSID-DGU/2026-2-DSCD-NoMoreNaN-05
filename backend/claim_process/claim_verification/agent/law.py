"""식품표시광고법 시행령 [별표 1] 조항과 식약처 부당광고 사례집 사례 검색(bge-m3 dense).

reference/law.json  청크 원문·메타데이터
reference/law.npy   청크 임베딩 (N, 1024), law.json과 같은 순서
law.json을 고치면 다시 만든다: python -m claim_process.claim_verification.agent.law
"""
import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from transformers import AutoModel, AutoTokenizer

from config import LAW_MAX_TOKENS, LAW_MODEL

from .nli import pick_device

PATH = Path(__file__).resolve().parent / "reference"


@torch.no_grad()
def embed(texts: list[str], tokenizer, model, device, batch: int = 32) -> np.ndarray:
    """CLS 벡터를 L2 정규화한다(bge-m3 dense)."""
    out = []
    for i in range(0, len(texts), batch):
        enc = tokenizer(texts[i:i + batch], padding=True, truncation=True, max_length=LAW_MAX_TOKENS,
                        return_tensors="pt").to(device)
        out.append(F.normalize(model(**enc).last_hidden_state[:, 0], dim=-1).cpu().numpy())
    return np.concatenate(out)


def load_model(name: str):
    device = pick_device()
    model = AutoModel.from_pretrained(name).to(device).eval()
    return AutoTokenizer.from_pretrained(name), model, device


class Law:
    def __init__(self, chunks: list[dict], vectors: np.ndarray, encode: Callable[[str], np.ndarray]):
        self.chunks = chunks
        self.vectors = vectors
        self.encode = encode

    @classmethod
    def load(cls, model: str = LAW_MODEL) -> "Law":
        chunks = json.loads((PATH / "law.json").read_text(encoding="utf-8"))
        vectors = np.load(PATH / "law.npy")
        if len(chunks) != vectors.shape[0]:
            raise ValueError(f"law.json {len(chunks)}개, law.npy {vectors.shape[0]}행")
        tokenizer, m, device = load_model(model)
        return cls(chunks, vectors, lambda q: embed([q], tokenizer, m, device)[0])

    def search(self, query: str, k: int, ho: tuple[int, ...]) -> list[dict]:
        """ho에 든 호의 조항·사례만 후보로, 출처별 점수 상위 k개. 별표1 묶음 먼저."""
        idx = [i for i, c in enumerate(self.chunks) if set(c["ho"]) & set(ho)]
        scores = self.vectors[idx] @ self.encode(query)
        out = []
        for source in ("별표1", "사례집"):
            ranked = sorted((s, i) for s, i in zip(scores, idx) if self.chunks[i]["source"] == source)[::-1][:k]
            for s, i in ranked:
                c = self.chunks[i]
                out.append({"ref": c["ref"], "source": c["source"], "page": c["page"],
                            **({"clauses": c["clauses"]} if source == "사례집" else {}),
                            "url": c["url"], "text": c["text"], "score": round(float(s), 4)})
        return out


if __name__ == "__main__":
    chunks = json.loads((PATH / "law.json").read_text(encoding="utf-8"))
    tokenizer, model, device = load_model(LAW_MODEL)
    texts = [c["text"] for c in chunks]
    np.save(PATH / "law.npy", embed(texts, tokenizer, model, device))
    cut = sum(len(tokenizer(t)["input_ids"]) > LAW_MAX_TOKENS for t in texts)
    print(f"{len(texts)}개 저장, {LAW_MAX_TOKENS}토큰 넘어 잘린 청크 {cut}개")
