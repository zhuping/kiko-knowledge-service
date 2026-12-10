from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessError
from app.models import (
    AuditLog,
    KnowledgeObject,
    KnowledgeRevision,
    QuestionKnowledge,
    QuestionObject,
    QuestionRecognitionDraft,
    QuestionRevision,
    QuestionSourceImage,
    ReleaseQuestion,
    ReleaseQuestionKnowledge,
    ReleaseVersion,
)
from app.models.base import utc_isoformat, utc_now
from app.schemas.question import (
    QuestionCreate,
    QuestionSearch,
    QuestionUpdate,
)


def _hash(value: dict[str, Any]) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _audit(
    session: Session, actor: str, action: str, question_id: int, request_id: str
):
    session.add(
        AuditLog(
            actor_id=actor,
            action=action,
            entity_type="question_object",
            entity_key=str(question_id),
            affected_knowledge_base_ids=[],
            request_id=request_id,
            created_at=utc_now(),
        )
    )


def _check_version(actual: int, expected: int) -> None:
    if actual != expected:
        raise BusinessError("CONFLICT", "数据已被其他管理员修改，请刷新后重试", 409)


def _question(session: Session, question_id: int) -> QuestionObject:
    question = session.get(QuestionObject, question_id)
    if question is None:
        raise BusinessError("NOT_FOUND", "题目不存在", 404)
    return question


def _current_revision(session: Session, question: QuestionObject) -> QuestionRevision:
    revision = session.get(QuestionRevision, question.latest_revision_id)
    if revision is None:
        raise BusinessError("INTERNAL_ERROR", "题目当前修订不存在", 500)
    return revision


def _revision_payload(revision: QuestionRevision | None) -> dict[str, Any] | None:
    if revision is None:
        return None
    return {
        "questionText": revision.question_text,
        "questionType": revision.question_type,
        "gradeTermCode": revision.grade_term,
        "difficulty": revision.difficulty,
        "options": revision.options or [],
        "answer": revision.answer,
        "analysis": revision.analysis,
        "revisionNo": revision.revision_no,
    }


def _knowledge_ids(session: Session, question_id: int) -> list[int]:
    return list(
        session.scalars(
            select(QuestionKnowledge.knowledge_id)
            .where(QuestionKnowledge.question_id == question_id)
            .order_by(QuestionKnowledge.id)
        )
    )


def _knowledge_canonical_ids(session: Session, question_id: int) -> list[str]:
    return list(
        session.scalars(
            select(KnowledgeObject.canonical_id)
            .join(
                QuestionKnowledge, QuestionKnowledge.knowledge_id == KnowledgeObject.id
            )
            .where(QuestionKnowledge.question_id == question_id)
            .order_by(QuestionKnowledge.id)
        )
    )


def _source_image(session: Session, question_id: int) -> QuestionSourceImage | None:
    return session.scalar(
        select(QuestionSourceImage)
        .where(QuestionSourceImage.question_id == question_id)
        .order_by(QuestionSourceImage.id.desc())
    )


def _source_image_payload(
    source: QuestionSourceImage | None, question_id: int
) -> dict[str, Any] | None:
    if source is None:
        return None
    return {
        "imageId": str(source.id),
        "filename": source.filename,
        "mimeType": source.mime_type,
        "width": source.width,
        "height": source.height,
        "imageUrl": f"/api/v1/admin/questions/{question_id}/image",
        "ocrRawText": source.ocr_raw_text,
        "ocrProvider": source.ocr_provider,
        "ocrLayout": source.ocr_layout,
    }


def _validate_knowledge_ids(
    session: Session, canonical_ids: list[str], grade_term: str
) -> list[int]:
    unique_ids = list(dict.fromkeys(canonical_ids))
    if not unique_ids:
        raise BusinessError("VALIDATION_FAILED", "每道题至少关联一个知识点", 422)
    rows = list(
        session.scalars(
            select(KnowledgeObject).where(KnowledgeObject.canonical_id.in_(unique_ids))
        )
    )
    by_canonical = {row.canonical_id: row for row in rows}
    missing = [value for value in unique_ids if value not in by_canonical]
    if missing:
        raise BusinessError("NOT_FOUND", "关联的知识点不存在", 404, missing)
    result = []
    for canonical_id in unique_ids:
        knowledge = by_canonical[canonical_id]
        revision = session.get(KnowledgeRevision, knowledge.latest_revision_id)
        if revision is None:
            raise BusinessError("VALIDATION_FAILED", "关联知识点缺少有效修订", 422)
        if revision.grade_term != grade_term:
            raise BusinessError(
                "VALIDATION_FAILED", "题目年级必须与关联知识点一致", 422
            )
        result.append(knowledge.id)
    return result


def _formal(session: Session, question_id: int):
    return session.execute(
        select(ReleaseQuestion, ReleaseVersion)
        .join(ReleaseVersion, ReleaseVersion.id == ReleaseQuestion.release_id)
        .where(ReleaseQuestion.question_id == question_id)
        .order_by(ReleaseVersion.published_at.desc())
    ).first()


def _formal_versions(session: Session, question_id: int) -> list[dict[str, str]]:
    rows = session.execute(
        select(ReleaseVersion.knowledge_base_id, ReleaseVersion.version_label)
        .join(ReleaseQuestion, ReleaseQuestion.release_id == ReleaseVersion.id)
        .where(ReleaseQuestion.question_id == question_id)
        .order_by(ReleaseVersion.published_at.desc())
    ).all()
    seen: set[int] = set()
    result = []
    for kb_id, version in rows:
        if kb_id not in seen:
            seen.add(kb_id)
            result.append({"knowledgeBaseId": str(kb_id), "releaseVersion": version})
    return result


def question_status(session: Session, question: QuestionObject) -> str:
    formal = _formal(session, question.id)
    if formal is None or formal[0].revision_id != question.latest_revision_id:
        return "pending"
    formal_ids = set(
        session.scalars(
            select(ReleaseQuestionKnowledge.knowledge_id).where(
                ReleaseQuestionKnowledge.release_id == formal[1].id,
                ReleaseQuestionKnowledge.question_id == question.id,
            )
        )
    )
    return (
        "published"
        if formal_ids == set(_knowledge_ids(session, question.id))
        else "pending"
    )


def question_response(session: Session, question: QuestionObject) -> dict[str, Any]:
    current = _current_revision(session, question)
    formal = _formal(session, question.id)
    formal_revision = (
        session.get(QuestionRevision, formal[0].revision_id) if formal else None
    )
    return {
        "questionId": str(question.id),
        **(_revision_payload(current) or {}),
        "knowledgeCanonicalIds": _knowledge_canonical_ids(session, question.id),
        "currentFormalVersions": _formal_versions(session, question.id),
        "status": question_status(session, question),
        "rowVersion": question.row_version,
        "latestFormal": _revision_payload(formal_revision),
        "sourceImage": _source_image_payload(
            _source_image(session, question.id), question.id
        ),
        "updatedAt": utc_isoformat(question.updated_at),
    }


def _statement(data: QuestionSearch):
    statement = select(QuestionObject).join(
        QuestionRevision, QuestionRevision.id == QuestionObject.latest_revision_id
    )
    if data.keyword:
        pattern = f"%{data.keyword}%"
        statement = statement.where(
            or_(
                QuestionRevision.question_text.ilike(pattern),
                QuestionRevision.answer.ilike(pattern),
            )
        )
    if data.grade_term_code:
        statement = statement.where(QuestionRevision.grade_term == data.grade_term_code)
    if data.question_type:
        statement = statement.where(
            QuestionRevision.question_type == data.question_type
        )
    if data.knowledge_canonical_id:
        statement = statement.where(
            select(QuestionKnowledge.id)
            .join(KnowledgeObject, KnowledgeObject.id == QuestionKnowledge.knowledge_id)
            .where(
                QuestionKnowledge.question_id == QuestionObject.id,
                KnowledgeObject.canonical_id == data.knowledge_canonical_id,
            )
            .exists()
        )
    return statement


def list_questions(
    session: Session, data: QuestionSearch
) -> tuple[int, list[dict[str, Any]]]:
    statement = _statement(data).order_by(QuestionObject.id.desc())
    total = session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = list(
        session.scalars(
            statement.offset((data.page_num - 1) * data.page_size).limit(data.page_size)
        )
    )
    return total, [question_response(session, row) for row in rows]


def _next_revision(session: Session, question_id: int) -> int:
    return (
        session.scalar(
            select(func.max(QuestionRevision.revision_no)).where(
                QuestionRevision.question_id == question_id
            )
        )
        or 0
    ) + 1


def _create_revision(
    session: Session, question: QuestionObject, values: dict[str, Any], actor: str
) -> QuestionRevision:
    normalized = {
        "question_text": values["question_text"],
        "question_type": values["question_type"],
        "grade_term": values["grade_term"],
        "difficulty": values["difficulty"],
        "options": values.get("options") or [],
        "answer": values["answer"],
        "analysis": values.get("analysis"),
    }
    revision = QuestionRevision(
        question_id=question.id,
        revision_no=_next_revision(session, question.id),
        **normalized,
        content_hash=_hash(normalized),
        created_by=actor,
    )
    session.add(revision)
    session.flush()
    question.latest_revision_id = revision.id
    return revision


def _replace_knowledge(session: Session, question_id: int, knowledge_ids: list[int]):
    session.query(QuestionKnowledge).filter(
        QuestionKnowledge.question_id == question_id
    ).delete(synchronize_session=False)
    session.add_all(
        [
            QuestionKnowledge(question_id=question_id, knowledge_id=knowledge_id)
            for knowledge_id in knowledge_ids
        ]
    )


def create_question(
    session: Session,
    data: QuestionCreate,
    actor: str,
    request_id: str,
    source_draft: QuestionRecognitionDraft | None = None,
    source_layout: dict | None = None,
    commit: bool = True,
) -> dict[str, Any]:
    knowledge_ids = _validate_knowledge_ids(
        session, data.knowledge_canonical_ids, data.grade_term_code
    )
    question = QuestionObject(created_by=actor, updated_by=actor)
    session.add(question)
    session.flush()
    _create_revision(
        session,
        question,
        {
            "question_text": data.question_text,
            "question_type": data.question_type,
            "grade_term": data.grade_term_code,
            "difficulty": data.difficulty,
            "options": data.options,
            "answer": data.answer,
            "analysis": data.analysis,
        },
        actor,
    )
    _replace_knowledge(session, question.id, knowledge_ids)
    if source_draft is not None:
        session.add(
            QuestionSourceImage(
                question_id=question.id,
                filename=source_draft.filename,
                mime_type=source_draft.mime_type,
                width=source_draft.width,
                height=source_draft.height,
                image_bytes=source_draft.image_bytes,
                sha256=source_draft.sha256,
                ocr_raw_text=source_draft.ocr_raw_text,
                ocr_layout=source_layout or source_draft.ocr_layout,
                ocr_provider=source_draft.ocr_provider,
                created_by=actor,
            )
        )
        source_draft.status = "consumed"
    _audit(session, actor, "question.create", question.id, request_id)
    if commit:
        session.commit()
    else:
        session.flush()
    return question_response(session, question)


def get_question(session: Session, question_id: int) -> QuestionObject:
    return _question(session, question_id)


def update_question(
    session: Session,
    question_id: int,
    data: QuestionUpdate,
    actor: str,
    request_id: str,
) -> dict[str, Any]:
    question = _question(session, question_id)
    _check_version(question.row_version, data.row_version)
    current = _current_revision(session, question)
    values = {
        "question_text": data.question_text
        if data.question_text is not None
        else current.question_text,
        "question_type": data.question_type or current.question_type,
        "grade_term": data.grade_term_code or current.grade_term,
        "difficulty": data.difficulty or current.difficulty,
        "options": data.options if data.options is not None else current.options,
        "answer": data.answer if data.answer is not None else current.answer,
        "analysis": data.analysis if data.analysis is not None else current.analysis,
    }
    if (
        values["question_type"] in {"single_choice", "multiple_choice"}
        and len(values["options"]) < 2
    ):
        raise BusinessError("VALIDATION_FAILED", "选择题至少需要两个选项", 422)
    current_payload = {
        "question_text": current.question_text,
        "question_type": current.question_type,
        "grade_term": current.grade_term,
        "difficulty": current.difficulty,
        "options": current.options or [],
        "answer": current.answer,
        "analysis": current.analysis,
    }
    knowledge_ids = (
        _validate_knowledge_ids(
            session, data.knowledge_canonical_ids, values["grade_term"]
        )
        if data.knowledge_canonical_ids is not None
        else _knowledge_ids(session, question.id)
    )
    if data.knowledge_canonical_ids is None:
        _validate_knowledge_ids(
            session,
            _knowledge_canonical_ids(session, question.id),
            values["grade_term"],
        )
    if values != current_payload:
        _create_revision(session, question, values, actor)
    if knowledge_ids != _knowledge_ids(session, question.id):
        _replace_knowledge(session, question.id, knowledge_ids)
    question.row_version += 1
    question.updated_by = actor
    _audit(session, actor, "question.update", question.id, request_id)
    session.commit()
    return question_response(session, question)


def revert_question(
    session: Session, question_id: int, actor: str, request_id: str
) -> dict[str, Any]:
    question = _question(session, question_id)
    formal = _formal(session, question.id)
    if formal is None or formal[0].revision_id == question.latest_revision_id:
        raise BusinessError("CONFLICT", "当前没有可撤销的草稿修改", 409)
    question.latest_revision_id = formal[0].revision_id
    ids = list(
        session.scalars(
            select(ReleaseQuestionKnowledge.knowledge_id).where(
                ReleaseQuestionKnowledge.release_id == formal[1].id,
                ReleaseQuestionKnowledge.question_id == question.id,
            )
        )
    )
    _replace_knowledge(session, question.id, ids)
    question.row_version += 1
    question.updated_by = actor
    _audit(session, actor, "question.draft_revert", question.id, request_id)
    session.commit()
    return question_response(session, question)


def delete_question(
    session: Session, question_id: int, row_version: int, actor: str, request_id: str
) -> None:
    question = _question(session, question_id)
    _check_version(question.row_version, row_version)
    if session.scalar(
        select(ReleaseQuestion.id).where(ReleaseQuestion.question_id == question.id)
    ):
        raise BusinessError("CONFLICT", "已正式发布的题目不能删除", 409)
    session.query(QuestionKnowledge).filter(
        QuestionKnowledge.question_id == question.id
    ).delete(synchronize_session=False)
    session.query(QuestionRevision).filter(
        QuestionRevision.question_id == question.id
    ).delete(synchronize_session=False)
    session.query(QuestionSourceImage).filter(
        QuestionSourceImage.question_id == question.id
    ).delete(synchronize_session=False)
    session.delete(question)
    _audit(session, actor, "question.delete", question.id, request_id)
    session.commit()
