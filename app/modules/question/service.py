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
    QuestionSourceAsset,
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


def _question_for_update(session: Session, question_id: int) -> QuestionObject:
    question = session.scalar(
        select(QuestionObject).where(QuestionObject.id == question_id).with_for_update()
    )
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
        "mappingSource": getattr(revision, "mapping_source", "manual"),
        "verificationStatus": getattr(revision, "verification_status", "unverified"),
        "verificationNote": getattr(revision, "verification_note", None),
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


def _primary_knowledge_id(
    session: Session, question_id: int, revision: QuestionRevision | None = None
) -> int | None:
    if revision is not None:
        revision_primary = getattr(revision, "primary_knowledge_id", None)
        if revision_primary is not None:
            return revision_primary
    return session.scalar(
        select(QuestionKnowledge.knowledge_id)
        .where(QuestionKnowledge.question_id == question_id)
        .order_by(QuestionKnowledge.id)
    )


def _primary_knowledge_canonical_id(
    session: Session, question_id: int, revision: QuestionRevision | None = None
) -> str | None:
    knowledge_id = _primary_knowledge_id(session, question_id, revision)
    if knowledge_id is None:
        return None
    return session.scalar(
        select(KnowledgeObject.canonical_id).where(KnowledgeObject.id == knowledge_id)
    )


def _primary_knowledge_name(
    session: Session, question_id: int, revision: QuestionRevision | None = None
) -> str | None:
    knowledge_id = _primary_knowledge_id(session, question_id, revision)
    if knowledge_id is None:
        return None
    return session.scalar(
        select(KnowledgeRevision.name)
        .join(
            KnowledgeObject,
            KnowledgeObject.latest_revision_id == KnowledgeRevision.id,
        )
        .where(KnowledgeObject.id == knowledge_id)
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


def _validate_primary_knowledge(
    session: Session, canonical_id: str | None, grade_term: str
) -> int:
    if not canonical_id:
        raise BusinessError("VALIDATION_FAILED", "必须选择一个主知识点", 422)
    rows = list(
        session.scalars(
            select(KnowledgeObject).where(KnowledgeObject.canonical_id == canonical_id)
        )
    )
    by_canonical = {row.canonical_id: row for row in rows}
    knowledge = by_canonical.get(canonical_id)
    if knowledge is None:
        raise BusinessError("NOT_FOUND", "关联的知识点不存在", 404, [canonical_id])
    revision = session.get(KnowledgeRevision, knowledge.latest_revision_id)
    if revision is None:
        raise BusinessError("VALIDATION_FAILED", "关联知识点缺少有效修订", 422)
    if revision.grade_term != grade_term:
        raise BusinessError("VALIDATION_FAILED", "题目年级必须与关联知识点一致", 422)
    return knowledge.id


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
    current = _current_revision(session, question)
    formal = _formal(session, question.id)
    if formal is None or formal[0].revision_id != question.latest_revision_id:
        return "pending"
    formal_ids = set(
        session.scalars(
            select(ReleaseQuestionKnowledge.knowledge_id).where(
                ReleaseQuestionKnowledge.release_id == formal[1].id,
                ReleaseQuestionKnowledge.question_id == question.id,
                ReleaseQuestionKnowledge.role == "primary",
            )
        )
    )
    return (
        "published"
        if formal_ids == {_primary_knowledge_id(session, question.id, current)}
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
        "primaryKnowledgeId": _primary_knowledge_canonical_id(
            session, question.id, current
        ),
        "primaryKnowledgeName": _primary_knowledge_name(session, question.id, current),
        "knowledgeCanonicalIds": _knowledge_canonical_ids(session, question.id),
        "currentFormalVersions": _formal_versions(session, question.id),
        "status": question_status(session, question),
        "rowVersion": question.row_version,
        "latestFormal": (
            {
                **(_revision_payload(formal_revision) or {}),
                "primaryKnowledgeId": _primary_knowledge_canonical_id(
                    session, question.id, formal_revision
                ),
            }
            if formal_revision
            else None
        ),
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
    if data.difficulty:
        statement = statement.where(QuestionRevision.difficulty == data.difficulty)
    if data.mapping_source:
        statement = statement.where(
            QuestionRevision.mapping_source == data.mapping_source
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
    if data.primary_knowledge_id:
        statement = statement.where(
            QuestionRevision.primary_knowledge_id
            == select(KnowledgeObject.id)
            .where(KnowledgeObject.canonical_id == data.primary_knowledge_id)
            .scalar_subquery()
        )
    if data.verification_status:
        statement = statement.where(
            QuestionRevision.verification_status == data.verification_status
        )
    if data.status:
        published = (
            select(ReleaseQuestion.id)
            .join(
                ReleaseQuestionKnowledge,
                ReleaseQuestionKnowledge.release_id == ReleaseQuestion.release_id,
            )
            .where(
                ReleaseQuestion.question_id == QuestionObject.id,
                ReleaseQuestion.revision_id == QuestionObject.latest_revision_id,
                ReleaseQuestionKnowledge.question_id == QuestionObject.id,
                ReleaseQuestionKnowledge.role == "primary",
                ReleaseQuestionKnowledge.knowledge_id
                == QuestionRevision.primary_knowledge_id,
            )
            .exists()
        )
        statement = statement.where(
            published if data.status == "published" else ~published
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
    return total, _question_list_responses(session, rows)


def _question_list_responses(
    session: Session, questions: list[QuestionObject]
) -> list[dict[str, Any]]:
    if not questions:
        return []
    question_ids = [question.id for question in questions]
    revision_ids = {question.latest_revision_id for question in questions}
    current_revisions = {
        revision.id: revision
        for revision in session.scalars(
            select(QuestionRevision).where(QuestionRevision.id.in_(revision_ids))
        )
    }

    knowledge_rows = session.execute(
        select(
            QuestionKnowledge.question_id,
            KnowledgeObject.id,
            KnowledgeObject.canonical_id,
            KnowledgeRevision.name,
        )
        .join(KnowledgeObject, KnowledgeObject.id == QuestionKnowledge.knowledge_id)
        .join(
            KnowledgeRevision,
            KnowledgeRevision.id == KnowledgeObject.latest_revision_id,
        )
        .where(QuestionKnowledge.question_id.in_(question_ids))
        .order_by(QuestionKnowledge.question_id, QuestionKnowledge.id)
    ).all()
    knowledge_by_id = {
        knowledge_id: (canonical_id, name)
        for _question_id, knowledge_id, canonical_id, name in knowledge_rows
    }
    knowledge_ids_by_question: dict[int, list[int]] = {}
    canonical_ids_by_question: dict[int, list[str]] = {}
    for question_id, knowledge_id, canonical_id, _name in knowledge_rows:
        knowledge_ids_by_question.setdefault(question_id, []).append(knowledge_id)
        canonical_ids_by_question.setdefault(question_id, []).append(canonical_id)

    formal_rows = session.execute(
        select(ReleaseQuestion, ReleaseVersion)
        .join(ReleaseVersion, ReleaseVersion.id == ReleaseQuestion.release_id)
        .where(ReleaseQuestion.question_id.in_(question_ids))
        .order_by(ReleaseVersion.published_at.desc(), ReleaseQuestion.id.desc())
    ).all()
    formal_by_question: dict[int, tuple[ReleaseQuestion, ReleaseVersion]] = {}
    formal_versions_by_question: dict[int, list[dict[str, str]]] = {}
    seen_versions: set[tuple[int, int]] = set()
    for release_question, release in formal_rows:
        formal_by_question.setdefault(
            release_question.question_id, (release_question, release)
        )
        version_key = (release_question.question_id, release.knowledge_base_id)
        if version_key not in seen_versions:
            seen_versions.add(version_key)
            formal_versions_by_question.setdefault(
                release_question.question_id, []
            ).append(
                {
                    "knowledgeBaseId": str(release.knowledge_base_id),
                    "releaseVersion": release.version_label,
                }
            )

    formal_primary_by_question: dict[tuple[int, int], set[int]] = {}
    release_ids = {release.id for _question, release in formal_rows}
    if release_ids:
        primary_rows = session.execute(
            select(
                ReleaseQuestionKnowledge.release_id,
                ReleaseQuestionKnowledge.question_id,
                ReleaseQuestionKnowledge.knowledge_id,
            ).where(
                ReleaseQuestionKnowledge.release_id.in_(release_ids),
                ReleaseQuestionKnowledge.question_id.in_(question_ids),
                ReleaseQuestionKnowledge.role == "primary",
            )
        ).all()
        for release_id, question_id, knowledge_id in primary_rows:
            formal_primary_by_question.setdefault((release_id, question_id), set()).add(
                knowledge_id
            )

    formal_revision_ids = {
        release_question.revision_id for release_question, _release in formal_rows
    }
    all_revision_ids = revision_ids | formal_revision_ids
    revisions = {
        revision.id: revision
        for revision in session.scalars(
            select(QuestionRevision).where(QuestionRevision.id.in_(all_revision_ids))
        )
    }
    source_by_question: dict[int, QuestionSourceImage] = {}
    for source in session.scalars(
        select(QuestionSourceImage)
        .where(QuestionSourceImage.question_id.in_(question_ids))
        .order_by(QuestionSourceImage.question_id, QuestionSourceImage.id.desc())
    ):
        source_by_question.setdefault(source.question_id, source)

    result = []
    for question in questions:
        current = current_revisions.get(question.latest_revision_id)
        if current is None:
            raise BusinessError("INTERNAL_ERROR", "题目当前修订不存在", 500)
        knowledge_ids = knowledge_ids_by_question.get(question.id, [])
        primary_id = getattr(current, "primary_knowledge_id", None) or (
            knowledge_ids[0] if knowledge_ids else None
        )
        primary = knowledge_by_id.get(primary_id) if primary_id is not None else None
        formal = formal_by_question.get(question.id)
        formal_revision = revisions.get(formal[0].revision_id) if formal else None
        formal_primary_ids = (
            formal_primary_by_question.get((formal[1].id, question.id), set())
            if formal
            else set()
        )
        formal_primary_id = (
            getattr(formal_revision, "primary_knowledge_id", None)
            if formal_revision
            else None
        ) or (next(iter(formal_primary_ids), None) if formal_primary_ids else None)
        published = bool(
            formal
            and formal[0].revision_id == question.latest_revision_id
            and formal_primary_ids
            == ({primary_id} if primary_id is not None else set())
        )
        result.append(
            {
                "questionId": str(question.id),
                **(_revision_payload(current) or {}),
                "primaryKnowledgeId": primary[0] if primary else None,
                "primaryKnowledgeName": primary[1] if primary else None,
                "knowledgeCanonicalIds": canonical_ids_by_question.get(question.id, []),
                "currentFormalVersions": formal_versions_by_question.get(
                    question.id, []
                ),
                "status": "published" if published else "pending",
                "rowVersion": question.row_version,
                "latestFormal": (
                    {
                        **(_revision_payload(formal_revision) or {}),
                        "primaryKnowledgeId": (
                            knowledge_by_id.get(formal_primary_id, (None, ""))[0]
                            if formal_primary_id is not None
                            else None
                        ),
                    }
                    if formal_revision
                    else None
                ),
                "sourceImage": _source_image_payload(
                    source_by_question.get(question.id), question.id
                ),
                "updatedAt": utc_isoformat(question.updated_at),
            }
        )
    return result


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
        "primary_knowledge_id": values["primary_knowledge_id"],
        "mapping_source": values.get("mapping_source", "knowledge_first"),
        "verification_status": values.get("verification_status", "unverified"),
        "verification_note": values.get("verification_note"),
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


def _replace_knowledge(session: Session, question_id: int, knowledge_id: int):
    session.query(QuestionKnowledge).filter(
        QuestionKnowledge.question_id == question_id
    ).delete(synchronize_session=False)
    session.add(
        QuestionKnowledge(
            question_id=question_id, knowledge_id=knowledge_id, role="primary"
        )
    )


def create_source_asset(
    session: Session, source_draft: QuestionRecognitionDraft, actor: str
) -> QuestionSourceAsset:
    asset = QuestionSourceAsset(
        filename=source_draft.filename,
        mime_type=source_draft.mime_type,
        width=source_draft.width,
        height=source_draft.height,
        image_bytes=source_draft.image_bytes,
        sha256=source_draft.sha256,
        ocr_raw_text=source_draft.ocr_raw_text,
        ocr_provider=source_draft.ocr_provider,
        created_by=actor,
    )
    session.add(asset)
    session.flush()
    return asset


def create_question(
    session: Session,
    data: QuestionCreate,
    actor: str,
    request_id: str,
    source_draft: QuestionRecognitionDraft | None = None,
    source_layout: dict | None = None,
    source_asset: QuestionSourceAsset | None = None,
    commit: bool = True,
    mapping_source: str = "knowledge_first",
) -> dict[str, Any]:
    knowledge_id = _validate_primary_knowledge(
        session, data.primary_knowledge_id, data.grade_term_code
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
            "primary_knowledge_id": knowledge_id,
            "mapping_source": mapping_source,
            "verification_status": "unverified",
            "verification_note": None,
            "options": data.options,
            "answer": data.answer,
            "analysis": data.analysis,
        },
        actor,
    )
    _replace_knowledge(session, question.id, knowledge_id)
    if source_draft is not None:
        asset = source_asset or create_source_asset(session, source_draft, actor)
        session.add(
            QuestionSourceImage(
                question_id=question.id,
                source_asset_id=asset.id,
                filename=asset.filename,
                mime_type=asset.mime_type,
                width=asset.width,
                height=asset.height,
                image_bytes=b"",
                sha256=asset.sha256,
                ocr_raw_text=asset.ocr_raw_text,
                ocr_layout=source_layout or source_draft.ocr_layout,
                ocr_provider=asset.ocr_provider,
                created_by=actor,
            )
        )
        source_draft.status = "consumed"
        source_draft.image_bytes = b""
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
    question = _question_for_update(session, question_id)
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
    primary_canonical_id = data.primary_knowledge_id or _primary_knowledge_canonical_id(
        session, question.id, current
    )
    primary_knowledge_id = _validate_primary_knowledge(
        session, primary_canonical_id, values["grade_term"]
    )
    values.update(
        {
            "primary_knowledge_id": primary_knowledge_id,
            "mapping_source": getattr(current, "mapping_source", "manual"),
            "verification_status": data.verification_status
            or getattr(current, "verification_status", "unverified"),
            "verification_note": data.verification_note
            if data.verification_note is not None
            else getattr(current, "verification_note", None),
        }
    )
    current_payload.update(
        {
            "primary_knowledge_id": getattr(
                current,
                "primary_knowledge_id",
                _primary_knowledge_id(session, question.id, current),
            ),
            "mapping_source": getattr(current, "mapping_source", "manual"),
            "verification_status": getattr(
                current, "verification_status", "unverified"
            ),
            "verification_note": getattr(current, "verification_note", None),
        }
    )
    if values != current_payload:
        _create_revision(session, question, values, actor)
    if primary_knowledge_id != _primary_knowledge_id(session, question.id, current):
        _replace_knowledge(session, question.id, primary_knowledge_id)
    question.row_version += 1
    question.updated_by = actor
    _audit(session, actor, "question.update", question.id, request_id)
    session.commit()
    return question_response(session, question)


def revert_question(
    session: Session, question_id: int, actor: str, request_id: str
) -> dict[str, Any]:
    question = _question_for_update(session, question_id)
    formal = _formal(session, question.id)
    if formal is None or formal[0].revision_id == question.latest_revision_id:
        raise BusinessError("CONFLICT", "当前没有可撤销的草稿修改", 409)
    question.latest_revision_id = formal[0].revision_id
    formal_revision = session.get(QuestionRevision, formal[0].revision_id)
    ids = list(
        session.scalars(
            select(ReleaseQuestionKnowledge.knowledge_id).where(
                ReleaseQuestionKnowledge.release_id == formal[1].id,
                ReleaseQuestionKnowledge.question_id == question.id,
                ReleaseQuestionKnowledge.role == "primary",
            )
        )
    )
    primary_id = getattr(formal_revision, "primary_knowledge_id", None) or (
        ids[0] if ids else None
    )
    if primary_id is not None:
        _replace_knowledge(session, question.id, primary_id)
    question.row_version += 1
    question.updated_by = actor
    _audit(session, actor, "question.draft_revert", question.id, request_id)
    session.commit()
    return question_response(session, question)


def delete_question(
    session: Session, question_id: int, row_version: int, actor: str, request_id: str
) -> None:
    question = _question_for_update(session, question_id)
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
    asset_ids = list(
        session.scalars(
            select(QuestionSourceImage.source_asset_id).where(
                QuestionSourceImage.question_id == question.id,
                QuestionSourceImage.source_asset_id.is_not(None),
            )
        )
    )
    session.query(QuestionSourceImage).filter(
        QuestionSourceImage.question_id == question.id
    ).delete(synchronize_session=False)
    if asset_ids:
        referenced = select(QuestionSourceImage.id).where(
            QuestionSourceImage.source_asset_id == QuestionSourceAsset.id
        )
        session.query(QuestionSourceAsset).filter(
            QuestionSourceAsset.id.in_(asset_ids), ~referenced.exists()
        ).delete(synchronize_session=False)
    session.delete(question)
    _audit(session, actor, "question.delete", question.id, request_id)
    session.commit()
