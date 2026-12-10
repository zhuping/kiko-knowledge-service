from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.schemas.catalog import GradeTerm
from app.schemas.common import CamelModel

QuestionType = Literal[
    "single_choice",
    "multiple_choice",
    "fill_blank",
    "true_false",
    "short_answer",
]
QuestionDifficulty = Literal["easy", "medium", "hard"]


class QuestionCreate(CamelModel):
    question_text: str = Field(min_length=1, max_length=10000)
    question_type: QuestionType
    grade_term_code: GradeTerm
    difficulty: QuestionDifficulty = "medium"
    options: list[str] = Field(default_factory=list)
    answer: str = Field(min_length=1, max_length=2000)
    analysis: str | None = Field(default=None, max_length=5000)
    knowledge_canonical_ids: list[str] = Field(min_length=1)
    row_version: int = 0

    @model_validator(mode="after")
    def validate_options(self):
        if (
            self.question_type in {"single_choice", "multiple_choice"}
            and len(self.options) < 2
        ):
            raise ValueError("选择题至少需要两个选项")
        return self


class QuestionFromOcrCreate(QuestionCreate):
    ocr_draft_id: int = Field(gt=0)


class QuestionFromOcrItem(QuestionCreate):
    ocr_layout: dict | None = None


class QuestionFromOcrBatchCreate(CamelModel):
    ocr_draft_id: int = Field(gt=0)
    questions: list[QuestionFromOcrItem] = Field(min_length=1, max_length=100)


class QuestionOcrSplitRequest(CamelModel):
    grade_term_code: GradeTerm | None = None


class QuestionUpdate(CamelModel):
    question_text: str | None = Field(default=None, min_length=1, max_length=10000)
    question_type: QuestionType | None = None
    grade_term_code: GradeTerm | None = None
    difficulty: QuestionDifficulty | None = None
    options: list[str] | None = None
    answer: str | None = Field(default=None, min_length=1, max_length=2000)
    analysis: str | None = Field(default=None, max_length=5000)
    knowledge_canonical_ids: list[str] | None = Field(default=None, min_length=1)
    row_version: int


class QuestionSearch(CamelModel):
    keyword: str | None = None
    grade_term_code: GradeTerm | None = None
    question_type: QuestionType | None = None
    knowledge_canonical_id: str | None = None
    page_num: int = Field(default=1, ge=1)
    page_size: int = Field(default=10, ge=1, le=100)
