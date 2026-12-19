from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Probability = Annotated[float, Field(ge=0, le=1)]


class Typed(BaseModel):
    model_config = ConfigDict(strict=True)


class Distribution(Typed):
    confidence: Probability
    probabilities: dict[str, Probability]

    @model_validator(mode="after")
    def normalized(self):
        if abs(sum(self.probabilities.values()) - 1) > 0.02:
            raise ValueError("distribution")
        return self


class Choice(Distribution):
    type: Literal["choice"]
    choice: str


class Score(Distribution):
    type: Literal["score"]
    score: float = Field(ge=0, le=1)
    legend: dict[str, str]


class Noul(Typed):
    type: Literal["noul"]
    noul: Probability


class Answers(Typed):
    task: Choice
    tool: Choice
    complexity: Score
    deep: Noul


class Usage(Typed):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class DecisionResult(Typed):
    model: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,80}$")
    answers: Answers
    usage: Usage
