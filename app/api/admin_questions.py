from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.response import success
from app.core.security import AdminIdentity, admin_identity, require_admin
from app.modules.question.entry import (
    create_question_from_ocr,
    create_questions_from_ocr,
    get_question_draft_image,
    get_question_image,
    question_ocr_preview,
    split_question_draft,
)
from app.modules.question.service import (
    create_question,
    delete_question,
    get_question,
    list_questions,
    question_response,
    revert_question,
    update_question,
)
from app.schemas.question import (
    QuestionCreate,
    QuestionFromOcrBatchCreate,
    QuestionFromOcrCreate,
    QuestionOcrSplitRequest,
    QuestionSearch,
    QuestionUpdate,
)

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


def _request_id(request: Request) -> str:
    return request.state.request_id


def _page(total: int, page_num: int, page_size: int, rows: list) -> dict:
    return {"total": total, "pageNum": page_num, "pageSize": page_size, "list": rows}


@router.post("/questions/ocr/preview")
async def question_ocr(
    request: Request,
    file: UploadFile = File(...),
    grade_term_code: str | None = Form(None, alias="gradeTermCode"),
    db: Session = Depends(get_db),
    actor: str = Depends(require_admin),
):
    return success(
        question_ocr_preview(
            db,
            file.filename or "question.png",
            file.content_type or "",
            await file.read(),
            actor,
            request.app.state.settings,
            grade_term_code,
        ),
        _request_id(request),
    )


@router.get("/questions/ocr/drafts/{draft_id}/image")
def question_ocr_image(
    draft_id: int,
    db: Session = Depends(get_db),
    actor: str = Depends(require_admin),
):
    draft = get_question_draft_image(db, draft_id, actor)
    return Response(content=draft.image_bytes, media_type=draft.mime_type)


@router.post("/questions/ocr/drafts/{draft_id}/split")
def split_ocr_questions(
    draft_id: int,
    payload: QuestionOcrSplitRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: str = Depends(require_admin),
):
    return success(
        split_question_draft(db, draft_id, actor, request.app.state.settings, payload),
        _request_id(request),
    )


@router.get("/questions")
def question_list(
    request: Request,
    keyword: str | None = None,
    grade_term_code: str | None = Query(None, alias="gradeTermCode"),
    question_type: str | None = Query(None, alias="questionType"),
    difficulty: str | None = None,
    mapping_source: str | None = Query(None, alias="mappingSource"),
    knowledge_canonical_id: str | None = Query(None, alias="knowledgeCanonicalId"),
    primary_knowledge_id: str | None = Query(None, alias="primaryKnowledgeId"),
    verification_status: str | None = Query(None, alias="verificationStatus"),
    status: str | None = None,
    page_num: int = Query(1, alias="pageNum", ge=1),
    page_size: int = Query(10, alias="pageSize", ge=1, le=100),
    db: Session = Depends(get_db),
    _identity: AdminIdentity = Depends(admin_identity),
):
    data = QuestionSearch(
        keyword=keyword,
        grade_term_code=grade_term_code,
        question_type=question_type,
        difficulty=difficulty,
        mapping_source=mapping_source,
        knowledge_canonical_id=knowledge_canonical_id,
        primary_knowledge_id=primary_knowledge_id,
        verification_status=verification_status,
        status=status,
        page_num=page_num,
        page_size=page_size,
    )
    total, rows = list_questions(db, data)
    return success(_page(total, page_num, page_size, rows), _request_id(request))


@router.post("/questions")
def add_question(
    payload: QuestionCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: str = Depends(require_admin),
):
    return success(
        create_question(db, payload, actor, _request_id(request)),
        _request_id(request),
    )


@router.post("/questions/from-ocr")
def add_question_from_ocr(
    payload: QuestionFromOcrCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: str = Depends(require_admin),
):
    return success(
        create_question_from_ocr(db, payload, actor, _request_id(request)),
        _request_id(request),
    )


@router.post("/questions/from-ocr/batch")
def add_questions_from_ocr(
    payload: QuestionFromOcrBatchCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: str = Depends(require_admin),
):
    return success(
        create_questions_from_ocr(db, payload, actor, _request_id(request)),
        _request_id(request),
    )


@router.get("/questions/{question_id}/image")
def question_image(
    question_id: int,
    db: Session = Depends(get_db),
    _identity: AdminIdentity = Depends(admin_identity),
):
    source = get_question_image(db, question_id)
    return Response(content=source.image_bytes, media_type=source.mime_type)


@router.get("/questions/{question_id}")
def question_detail(
    question_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _identity: AdminIdentity = Depends(admin_identity),
):
    return success(
        question_response(db, get_question(db, question_id)), _request_id(request)
    )


@router.patch("/questions/{question_id}")
def edit_question(
    question_id: int,
    payload: QuestionUpdate,
    request: Request,
    db: Session = Depends(get_db),
    actor: str = Depends(require_admin),
):
    return success(
        update_question(db, question_id, payload, actor, _request_id(request)),
        _request_id(request),
    )


@router.delete("/questions/{question_id}")
def remove_question(
    question_id: int,
    request: Request,
    row_version: int = Query(..., alias="rowVersion"),
    db: Session = Depends(get_db),
    actor: str = Depends(require_admin),
):
    delete_question(db, question_id, row_version, actor, _request_id(request))
    return success({"deleted": True}, _request_id(request))


@router.post("/questions/{question_id}/draft:revert")
def restore_question(
    question_id: int,
    request: Request,
    db: Session = Depends(get_db),
    actor: str = Depends(require_admin),
):
    return success(
        revert_question(db, question_id, actor, _request_id(request)),
        _request_id(request),
    )
