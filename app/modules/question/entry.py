from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BusinessError
from app.models import (
    KnowledgeObject,
    KnowledgeRevision,
    QuestionObject,
    QuestionRecognitionDraft,
    QuestionSourceAsset,
    QuestionSourceImage,
)
from app.modules.question.ocr import recognize_question_image
from app.modules.question.splitter import split_with_llm
from app.schemas.question import (
    QuestionCreate,
    QuestionFromOcrBatchCreate,
    QuestionFromOcrCreate,
    QuestionOcrSplitRequest,
)

_QUESTION_START = re.compile(r"(?m)^\s*\d{1,3}\s*[.．、)]\s*")
_IMAGE_TOKEN = re.compile(r"\s*<image_\d+>\s*")
_OPTION_MARKER = re.compile(r"(?<![A-Za-z0-9])([A-HＡ-Ｈ])\s*[.．、:：)]\s*")
_QUESTION_TYPES = {
    "single_choice",
    "multiple_choice",
    "fill_blank",
    "true_false",
    "short_answer",
}


def _knowledge_suggestions(
    session: Session, question_text: str, grade_term: str | None
) -> list[dict[str, str]]:
    statement = select(KnowledgeObject, KnowledgeRevision).join(
        KnowledgeRevision, KnowledgeRevision.id == KnowledgeObject.latest_revision_id
    )
    if grade_term:
        statement = statement.where(KnowledgeRevision.grade_term == grade_term)
    text = question_text.lower()
    scored: list[tuple[int, str, str]] = []
    for knowledge, revision in session.execute(statement).all():
        score = 0
        if revision.name.lower() in text:
            score += 10
        for signal in revision.ocr_signals or []:
            value = str(signal).strip().lower()
            if value and value in text:
                score += 3
        if revision.exercise_signature and revision.exercise_signature.lower() in text:
            score += 2
        if score:
            scored.append((score, knowledge.canonical_id, revision.name))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [
        {"canonicalId": canonical_id, "knowledgeName": name}
        for _, canonical_id, name in scored[:5]
    ]


def _block_text(block: dict) -> str:
    if block.get("type") == "image":
        return f"<image_{block.get('source_image_index')}>"
    return str(
        block.get("content")
        or block.get("normalized_text")
        or block.get("ocr_text")
        or block.get("latex")
        or ""
    )


def _display_text(value: str) -> str:
    return _IMAGE_TOKEN.sub("\n", value).strip()


def _extract_options(value: str) -> list[str]:
    matches = list(_OPTION_MARKER.finditer(value))
    options = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(value)
        option_text = re.sub(r"\s+", " ", value[match.end() : end]).strip()
        if option_text:
            label = match.group(1).translate(
                str.maketrans("ＡＢＣＤＥＦＧＨ", "ABCDEFGH")
            )
            options.append(f"{label}. {option_text}")
    return options


def _block_ranges(raw_text: str, blocks: list[dict]) -> dict[str, tuple[int, int]]:
    cursor = 0
    result = {}
    for block in blocks:
        block_id = str(block.get("id"))
        value = _block_text(block)
        if not value:
            continue
        start = raw_text.find(value, cursor)
        if start < 0:
            start = cursor
        result[block_id] = (start, start + len(value))
        cursor = start + len(value)
    return result


def _heuristic_questions(raw_text: str) -> list[dict]:
    matches = list(_QUESTION_START.finditer(raw_text))
    if len(matches) < 2:
        return [
            {"questionText": _display_text(raw_text), "start": 0, "end": len(raw_text)}
        ]
    result = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw_text)
        result.append(
            {
                "questionText": _display_text(raw_text[match.start() : end]),
                "start": match.start(),
                "end": end,
            }
        )
    return result


def _question_candidates(
    session: Session,
    raw_text: str,
    layout: dict,
    grade_term: str | None,
    definitions: list[dict] | None = None,
) -> list[dict]:
    blocks = [item for item in layout.get("blocks", []) if isinstance(item, dict)]
    ranges = _block_ranges(raw_text, blocks)
    definitions = definitions or _heuristic_questions(raw_text)
    heuristic_ranges = _heuristic_questions(raw_text)
    result = []
    for index, definition in enumerate(definitions, 1):
        question_text = _display_text(str(definition.get("questionText") or ""))
        if not question_text:
            continue
        definition_options = definition.get("options")
        options = [
            str(value).strip()
            for value in (
                definition_options if isinstance(definition_options, list) else []
            )
            if str(value).strip()
        ]
        options = options or _extract_options(question_text)
        question_type = definition.get("questionType")
        if not isinstance(question_type, str) or question_type not in _QUESTION_TYPES:
            question_type = "single_choice" if options else "fill_blank"
        if question_type in {"single_choice", "multiple_choice"} and len(options) < 2:
            question_type = "fill_blank"
        block_ids = {str(value) for value in (definition.get("blockIds") or [])}
        if block_ids:
            selected = [block for block in blocks if str(block.get("id")) in block_ids]
        else:
            fallback = (
                heuristic_ranges[index - 1] if index <= len(heuristic_ranges) else {}
            )
            raw_start = definition.get("start", fallback.get("start", 0))
            raw_end = definition.get("end", fallback.get("end", len(raw_text)))
            try:
                start = max(0, min(int(raw_start), len(raw_text)))
                end = max(start, min(int(raw_end), len(raw_text)))
            except (TypeError, ValueError):
                start, end = (
                    fallback.get("start", 0),
                    fallback.get("end", len(raw_text)),
                )
            selected = [
                block
                for block in blocks
                if str(block.get("id")) in ranges
                and ranges[str(block.get("id"))][1] > start
                and ranges[str(block.get("id"))][0] < end
            ]
        candidate_layout = dict(layout)
        candidate_layout["question_stem"] = question_text
        candidate_layout["plain_text"] = question_text
        candidate_layout["blocks"] = (
            selected if selected or len(definitions) > 1 else blocks
        )
        knowledge_suggestions = _knowledge_suggestions(
            session, question_text, grade_term
        )
        result.append(
            {
                "id": f"q{index}",
                "questionText": question_text,
                "questionType": question_type,
                "options": options,
                "answer": str(definition.get("answer") or "").strip(),
                "analysis": str(definition.get("analysis") or "").strip() or None,
                "suggestedKnowledgeCanonicalIds": [
                    item["canonicalId"] for item in knowledge_suggestions
                ],
                "suggestedKnowledgePoints": knowledge_suggestions,
                "ocrLayout": candidate_layout,
            }
        )
    return result


def question_ocr_preview(
    session: Session,
    filename: str,
    mime_type: str,
    content: bytes,
    actor: str,
    app_settings: Settings,
    grade_term: str | None,
) -> dict[str, Any]:
    if mime_type not in {"image/jpeg", "image/png"}:
        raise BusinessError("IMAGE_TYPE_UNSUPPORTED", "仅支持 JPEG/PNG 图片", 422)
    result = recognize_question_image(app_settings, filename, mime_type, content)
    question_text = result["questionText"].strip()
    raw_text = result["rawText"].strip() or question_text
    candidates = _question_candidates(
        session, raw_text, result["structuredJson"], grade_term
    )
    suggestions = list(
        dict.fromkeys(
            canonical_id
            for candidate in candidates
            for canonical_id in candidate["suggestedKnowledgeCanonicalIds"]
        )
    )
    draft = QuestionRecognitionDraft(
        filename=filename or "question.png",
        mime_type=mime_type,
        width=result["width"],
        height=result["height"],
        image_bytes=content,
        sha256=hashlib.sha256(content).hexdigest(),
        ocr_raw_text=result["rawText"],
        ocr_layout=result["structuredJson"],
        ocr_provider=result["ocrProvider"],
        suggested_knowledge_canonical_ids=suggestions,
        created_by=actor,
    )
    session.add(draft)
    session.commit()
    return {
        "draftId": str(draft.id),
        "questionText": question_text,
        "rawText": result["rawText"],
        "suggestedKnowledgeCanonicalIds": suggestions,
        "questions": candidates,
        "ocrLayout": result["structuredJson"],
        "ocrProvider": result["ocrProvider"],
        "image": {
            "mimeType": mime_type,
            "width": result["width"],
            "height": result["height"],
            "imageUrl": f"/api/v1/admin/questions/ocr/drafts/{draft.id}/image",
        },
    }


def split_question_draft(
    session: Session,
    draft_id: int,
    actor: str,
    app_settings: Settings,
    data: QuestionOcrSplitRequest,
) -> dict[str, Any]:
    draft = get_question_draft_image(session, draft_id, actor)
    if not all(
        (
            app_settings.classifier_base_url,
            app_settings.classifier_api_key,
            app_settings.classifier_model,
        )
    ):
        raise BusinessError("AI_SPLIT_NOT_CONFIGURED", "未配置 DeepSeek 拆题服务", 503)
    definitions = split_with_llm(
        app_settings,
        draft.ocr_raw_text,
        [item for item in draft.ocr_layout.get("blocks", []) if isinstance(item, dict)],
    )
    if not definitions:
        raise BusinessError("AI_SPLIT_FAILED", "DeepSeek 未能拆分题目", 502)
    return {
        "questions": _question_candidates(
            session,
            draft.ocr_raw_text,
            draft.ocr_layout,
            data.grade_term_code,
            definitions,
        ),
        "provider": f"deepseek/{app_settings.classifier_model}",
    }


def create_question_from_ocr(
    session: Session, data: QuestionFromOcrCreate, actor: str, request_id: str
) -> dict[str, Any]:
    draft = session.scalar(
        select(QuestionRecognitionDraft)
        .where(
            QuestionRecognitionDraft.id == data.ocr_draft_id,
            QuestionRecognitionDraft.created_by == actor,
        )
        .with_for_update()
    )
    if draft is None or draft.created_by != actor:
        raise BusinessError("NOT_FOUND", "OCR 草稿不存在", 404)
    if draft.status != "pending":
        raise BusinessError("CONFLICT", "OCR 草稿已确认入库", 409)
    from app.modules.question.service import create_question

    return create_question(
        session,
        data,
        actor,
        request_id,
        draft,
        mapping_source="ocr_suggested",
    )


def create_questions_from_ocr(
    session: Session,
    data: QuestionFromOcrBatchCreate,
    actor: str,
    request_id: str,
) -> list[dict[str, Any]]:
    draft = session.scalar(
        select(QuestionRecognitionDraft)
        .where(
            QuestionRecognitionDraft.id == data.ocr_draft_id,
            QuestionRecognitionDraft.created_by == actor,
        )
        .with_for_update()
    )
    if draft is None or draft.created_by != actor:
        raise BusinessError("NOT_FOUND", "OCR 草稿不存在", 404)
    if draft.status != "pending":
        raise BusinessError("CONFLICT", "OCR 草稿已确认入库", 409)
    from app.modules.question.service import create_question, create_source_asset

    source_asset = create_source_asset(session, draft, actor)
    result = []
    for item in data.questions:
        values = QuestionCreate.model_validate(item.model_dump(exclude={"ocr_layout"}))
        result.append(
            create_question(
                session,
                values,
                actor,
                request_id,
                draft,
                source_layout=item.ocr_layout,
                source_asset=source_asset,
                commit=False,
                mapping_source="ocr_suggested",
            )
        )
    draft.status = "consumed"
    draft.image_bytes = b""
    session.commit()
    return result


def get_question_image(
    session: Session, question_id: int
) -> QuestionSourceAsset | QuestionSourceImage:
    if session.get(QuestionObject, question_id) is None:
        raise BusinessError("NOT_FOUND", "题目不存在", 404)
    source = session.scalar(
        select(QuestionSourceImage)
        .where(QuestionSourceImage.question_id == question_id)
        .order_by(QuestionSourceImage.id.desc())
    )
    if source is None:
        raise BusinessError("NOT_FOUND", "题目没有原始图片", 404)
    if source.source_asset_id is not None:
        asset = session.get(QuestionSourceAsset, source.source_asset_id)
        if asset is None:
            raise BusinessError("INTERNAL_ERROR", "题目原图资源不存在", 500)
        return asset
    return source


def get_question_draft_image(
    session: Session, draft_id: int, actor: str
) -> QuestionRecognitionDraft:
    draft = session.get(QuestionRecognitionDraft, draft_id)
    if draft is None or draft.created_by != actor or draft.status != "pending":
        raise BusinessError("NOT_FOUND", "OCR 草稿不存在", 404)
    return draft
