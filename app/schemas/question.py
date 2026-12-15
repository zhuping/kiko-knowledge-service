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
QuestionMappingSource = Literal["knowledge_first", "manual", "ocr_suggested"]
QuestionVerificationStatus = Literal["unverified", "self_checked", "sampled_verified"]
QuestionStatus = Literal["pending", "published"]


class QuestionCreate(CamelModel):
    question_text: str = Field(min_length=1, max_length=10000)
    question_type: QuestionType
    grade_term_code: GradeTerm
    difficulty: QuestionDifficulty = "medium"
    options: list[str] = Field(default_factory=list)
    answer: str = Field(min_length=1, max_length=2000)
    analysis: str | None = Field(default=None, max_length=5000)
    primary_knowledge_id: str | None = Field(default=None, min_length=1)
    # Compatibility input for old clients. MVP writes exactly one primary relation.
    knowledge_canonical_ids: list[str] | None = Field(default=None, min_length=1)
    row_version: int = 0

    @model_validator(mode="after")
    def validate_options(self):
        if (
            self.question_type in {"single_choice", "multiple_choice"}
            and len(self.options) < 2
        ):
            raise ValueError("选择题至少需要两个选项")
        legacy_ids = list(dict.fromkeys(self.knowledge_canonical_ids or []))
        if len(legacy_ids) > 1:
            raise ValueError("MVP 每道题只能关联一个主知识点")
        if (
            self.primary_knowledge_id
            and legacy_ids
            and self.primary_knowledge_id != legacy_ids[0]
        ):
            raise ValueError("主知识点与兼容关联字段不一致")
        if not self.primary_knowledge_id and not legacy_ids:
            raise ValueError("必须选择一个主知识点")
        if not self.primary_knowledge_id:
            self.primary_knowledge_id = legacy_ids[0]
        self.knowledge_canonical_ids = [self.primary_knowledge_id]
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
    primary_knowledge_id: str | None = Field(default=None, min_length=1)
    knowledge_canonical_ids: list[str] | None = Field(default=None, min_length=1)
    verification_status: QuestionVerificationStatus | None = None
    verification_note: str | None = Field(default=None, max_length=2000)
    row_version: int

    @model_validator(mode="after")
    def validate_primary_knowledge(self):
        legacy_ids = list(dict.fromkeys(self.knowledge_canonical_ids or []))
        if len(legacy_ids) > 1:
            raise ValueError("MVP 每道题只能关联一个主知识点")
        if (
            self.primary_knowledge_id
            and legacy_ids
            and self.primary_knowledge_id != legacy_ids[0]
        ):
            raise ValueError("主知识点与兼容关联字段不一致")
        if not self.primary_knowledge_id and legacy_ids:
            self.primary_knowledge_id = legacy_ids[0]
        return self


class QuestionSearch(CamelModel):
    keyword: str | None = None
    grade_term_code: GradeTerm | None = None
    question_type: QuestionType | None = None
    difficulty: QuestionDifficulty | None = None
    mapping_source: QuestionMappingSource | None = None
    knowledge_canonical_id: str | None = None
    primary_knowledge_id: str | None = None
    verification_status: QuestionVerificationStatus | None = None
    status: QuestionStatus | None = None
    page_num: int = Field(default=1, ge=1)
    page_size: int = Field(default=10, ge=1, le=100)
