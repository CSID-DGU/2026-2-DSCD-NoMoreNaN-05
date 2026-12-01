"""조각 경계 이월 버퍼. whisper_streaming(Macháček et al. 2023) whisper_online.py의
HypothesisBuffer.insert·flush(연속 두 인식의 앞부분 일치만 확정)와
OnlineASRProcessor.chunk_completed_sentence(끝에서 두 번째 확정 문장 끝에서 버퍼 자르기)를 따른다.
다른 점: 직전 인식이 이미 들은 구간의 단어는 표기가 달라도("164"/"일육사") 확정하고, 완결 문장은 바로 내보낸다."""
import numpy as np

from ...common import keep
from .schemas import Segment, Word
from .segmenter import CharTimeline, split_sentences


class Stream:
    def __init__(self, sr: int = 16000):
        self.sr = sr
        self.audio = np.zeros(0, dtype=np.float32)
        self.offset = 0.0                  # 버퍼 시작 시각(영상 전체 시간축)
        self.committed: list[Word] = []    # 버퍼 안의 확정 단어
        self.prev: list[Word] = []         # 직전 인식의 미확정 단어
        self.last_time = 0.0               # 마지막 확정 단어의 끝
        self.heard = 0.0                   # 직전 인식 버퍼의 끝
        self.emitted = 0.0                 # 내보낸 마지막 문장의 끝

    def push(self, samples: np.ndarray) -> None:
        self.audio = np.concatenate([self.audio, samples.astype(np.float32)])

    def commit(self, words: list[Word]) -> int:
        """이번 인식 단어(전체 시간축) 중 앞에서부터 확정된 단어 수(이전 확정분 포함)."""
        i = next((j for j, w in enumerate(words) if w.start > self.last_time - 0.1), len(words))
        new = words[i:]
        if new and abs(new[0].start - self.last_time) < 1 and self.committed:
            for n in range(1, min(len(self.committed), len(new), 5) + 1):
                if [w.text for w in self.committed[-n:]] == [w.text for w in new[:n]]:
                    new, i = new[n:], i + n
                    break
        m = 0
        while m < min(len(new), len(self.prev)) and new[m].text == self.prev[m].text:
            m += 1
        while m < len(new) and new[m].end <= self.heard:
            m += 1
        if m:
            self.last_time = new[m - 1].end
        self.committed += new[:m]
        self.prev = new[m:]
        return i + m

    def trim(self, t: float) -> None:
        self.committed = [w for w in self.committed if w.end > t]
        self.audio = self.audio[int((t - self.offset) * self.sr):]
        self.offset = t

    def shift(self, words: list[Word]) -> list[Word]:
        """버퍼 기준 시각 → 전체 시간축."""
        return [Word(w.text, round(w.start + self.offset, 3), round(w.end + self.offset, 3)) for w in words]

    def step(self, text: str, words: list[Word], last: bool) -> tuple[CharTimeline, list[Segment]]:
        """버퍼 인식 결과(words는 전체 시간축)로 이번 조각에 넣을 완결 문장을 정한다. last면 남은 문장 전부.
        이미 내보낸 문장(버퍼에 문맥으로 남긴 것)은 다시 내지 않는다."""
        tl = CharTimeline(text, words)
        segments = split_sentences(tl)
        n = self.commit(words)
        self.heard = self.offset + len(self.audio) / self.sr
        if last:
            complete = segments
        else:
            done = sum(len(keep(w.text)) for w in words[:n])
            complete = [s for s in segments
                        if max(k for k, p in enumerate(tl.pos) if s.char_start <= p < s.char_end) < done]
        out = [s for s in complete if (s.start + s.end) / 2 >= self.emitted]
        if out:
            self.emitted = out[-1].end
        if not last and len(complete) >= 2:
            self.trim(complete[-2].end)
        return tl, out
