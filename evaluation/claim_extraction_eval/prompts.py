from typing import Literal

from pydantic import BaseModel


class ClaimJudgment(BaseModel):
    claim_id: str
    label: Literal["SUPPORTED", "NOT_SUPPORTED", "UNDETERMINED"]
    reason: str


class EntailmentResult(BaseModel):
    judgments: list[ClaimJudgment]


class Element(BaseModel):
    text: str


class ElementList(BaseModel):
    elements: list[Element]


class ElementJudgment(BaseModel):
    element_id: str
    label: Literal["COVERED", "NOT_COVERED", "UNDETERMINED"]
    reason: str


class CoverageResult(BaseModel):
    judgments: list[ElementJudgment]


ENTAILMENT_AUDIO = """건강기능식품 광고 영상의 음성 자막에서 추출한 주장(Claim)이 원문에 뒷받침되는지 판정한다.
주장이 사실인지는 보지 않는다. 광고가 그렇게 말했는지만 본다.

라벨:
- SUPPORTED: 주장의 내용(성분, 효과, 숫자, 기준 포함)이 원문에 있거나 원문에서 바로 따라 나온다. 원문 전체 맥락을 함께 본다.
- NOT_SUPPORTED: 원문에 없는 내용이 들어갔거나 원문과 다르다.
- UNDETERMINED: 자막이 깨져 있거나 불분명해 판단할 수 없다.

주장마다 claim_id, label, 한 문장 reason을 낸다.

[음성 자막 원문] (세그먼트 번호와 문장)
{transcript}

[주장 목록] (claim_id, 근거 세그먼트 번호, 주장)
{claims}"""

ENTAILMENT_VISUAL = """건강기능식품 광고 영상의 한 장면 이미지에서 추출한 주장(Claim)이 이미지에 뒷받침되는지 판정한다.
주장이 사실인지는 보지 않는다. 광고 화면이 그렇게 보여 주는지만 본다.

라벨:
- SUPPORTED: 주장의 내용(성분, 효과, 숫자, 기준 포함)이 이미지의 글자나 시각 요소에 있거나 바로 따라 나온다.
- NOT_SUPPORTED: 이미지에 없는 내용이 들어갔거나 이미지와 다르다.
- UNDETERMINED: 글자가 작거나 흐려 판단할 수 없다.

주장마다 claim_id, label, 한 문장 reason을 낸다.

[주장 목록] (claim_id, 주장)
{claims}"""

ELEMENTS = """건강기능식품 광고 영상의 {source}에서 추출 대상 정보를 빠짐없이 목록으로 만든다.
추출 대상 정보 하나는 따로 확인할 수 있는 주장 하나다. 여러 주장이 한 문장에 있으면 나눈다.
같은 정보가 반복되면 한 번만 쓴다. 대상 정보가 없으면 빈 목록을 낸다.

추출 대상 정보 정의:
{definition}

{content}"""

COVERAGE = """건강기능식품 광고 영상의 {source}에서 뽑은 추출 대상 정보 목록과, 추출 모델이 낸 주장(Claim) 목록이 있다.
대상 정보마다 주장 목록에 그 정보가 담겼는지 판정한다.

라벨:
- COVERED: 어떤 주장에 그 정보가 명시적으로 들어 있거나, 주장에서 바로 따라 나온다.
- NOT_COVERED: 어떤 주장에도 그 정보가 없다.
- UNDETERMINED: 대상 정보 자체가 모호해 판단할 수 없다.

대상 정보마다 element_id, label, 한 문장 reason을 낸다.

[추출 대상 정보 목록] (element_id, 정보)
{elements}

[주장 목록] (claim_id, 주장)
{claims}"""
