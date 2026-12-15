from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import (
    JSON,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class QuestionObject(TimestampMixin, Base):
    __tablename__ = "question_object"

    id: Mapped[int] = mapped_column(primary_key=True)
    latest_revision_id: Mapped[Optional[int]] = mapped_column(Integer)
    row_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)


class QuestionRevision(TimestampMixin, Base):
    __tablename__ = "question_revision"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("question_object.id"), nullable=False
    )
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    question_type: Mapped[str] = mapped_column(String(32), nullable=False)
    grade_term: Mapped[str] = mapped_column(String(32), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(20), nullable=False)
    primary_knowledge_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("knowledge_object.id")
    )
    mapping_source: Mapped[str] = mapped_column(
        String(24), default="knowledge_first", nullable=False
    )
    verification_status: Mapped[str] = mapped_column(
        String(24), default="unverified", nullable=False
    )
    verification_note: Mapped[Optional[str]] = mapped_column(Text)
    options: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    analysis: Mapped[Optional[str]] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    __table_args__ = (
        UniqueConstraint("question_id", "revision_no"),
        Index("ix_question_revision_filter", "grade_term", "question_type"),
    )


class QuestionKnowledge(TimestampMixin, Base):
    __tablename__ = "question_knowledge"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("question_object.id"), nullable=False
    )
    knowledge_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_object.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), default="primary", nullable=False)
    __table_args__ = (
        UniqueConstraint("question_id", "knowledge_id"),
        Index("ix_question_knowledge_knowledge", "knowledge_id"),
    )


class QuestionSourceAsset(TimestampMixin, Base):
    __tablename__ = "question_source_asset"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    image_bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    ocr_raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    ocr_provider: Mapped[str] = mapped_column(String(128), nullable=False)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)


class QuestionSourceImage(TimestampMixin, Base):
    __tablename__ = "question_source_image"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("question_object.id"), nullable=False
    )
    source_asset_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("question_source_asset.id")
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    image_bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    ocr_raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    ocr_layout: Mapped[dict] = mapped_column(JSON, nullable=False)
    ocr_provider: Mapped[str] = mapped_column(String(128), nullable=False)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    __table_args__ = (Index("ix_question_source_image_question", "question_id"),)


class QuestionRecognitionDraft(TimestampMixin, Base):
    __tablename__ = "question_recognition_draft"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    image_bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    ocr_raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    ocr_layout: Mapped[dict] = mapped_column(JSON, nullable=False)
    ocr_provider: Mapped[str] = mapped_column(String(128), nullable=False)
    suggested_knowledge_canonical_ids: Mapped[list] = mapped_column(
        JSON, default=list, nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    __table_args__ = (Index("ix_question_recognition_draft_actor", "created_by"),)
