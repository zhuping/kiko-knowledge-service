from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.core.config import Settings
from app.core.errors import BusinessError

_QUESTION_TYPES = {
    "single_choice",
    "multiple_choice",
    "fill_blank",
    "true_false",
    "short_answer",
}


def split_with_llm(
    settings: Settings, text: str, blocks: list[dict]
) -> list[dict] | None:
    if not all(
        (
            settings.classifier_base_url,
            settings.classifier_api_key,
            settings.classifier_model,
        )
    ):
        return None
    prompt = (
        "请把下面 OCR 识别出的试卷内容拆分成独立题目，并逐题分析答案。"
        "只返回 JSON 数组，"
        '每项格式为 {"questionText":"题目完整文本",'
        '"questionType":"single_choice|multiple_choice|fill_blank|true_false|short_answer",'
        '"options":["A. ..."],"answer":"正确答案",'
        '"analysis":"简明解析","blockIds":["OCR块id"]}。'
        "从题目原文提取选项，不要改写题目；选择题答案填写选项字母或字母组合。"
        "无法确定答案时 answer 留空；每个 OCR 块只能归属一个题目。\n\n"
        f"OCR文本：\n{text}\n\nOCR块：\n{json.dumps(blocks, ensure_ascii=False)}"
    )
    body = json.dumps(
        {
            "model": settings.classifier_model,
            "temperature": 0,
            "messages": [
                {
                    "role": "system",
                    "content": "你是试题版面拆分器，必须严格输出 JSON。",
                },
                {"role": "user", "content": prompt},
            ],
        },
        ensure_ascii=False,
    ).encode()
    request = Request(
        f"{settings.classifier_base_url.rstrip('/')}/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {settings.classifier_api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=settings.classifier_timeout_seconds) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code in {401, 403}:
            raise BusinessError(
                "AI_SPLIT_AUTH_FAILED",
                "DeepSeek API Key 无效或已过期，请更新 "
                "KIKO_KNOWLEDGE_CLASSIFIER_API_KEY 后重启服务",
                502,
            ) from exc
        if exc.code == 429:
            raise BusinessError(
                "AI_SPLIT_RATE_LIMITED", "DeepSeek 请求过于频繁，请稍后重试", 503
            ) from exc
        raise BusinessError(
            "AI_SPLIT_UNAVAILABLE", "DeepSeek 服务暂时不可用，请稍后重试", 503
        ) from exc
    except (URLError, TimeoutError, OSError):
        raise BusinessError(
            "AI_SPLIT_UNAVAILABLE", "DeepSeek 服务暂时不可用，请稍后重试", 503
        ) from None
    except ValueError:
        return None
    try:
        content = payload["choices"][0]["message"]["content"]
        content = content.strip().removeprefix("```json").removesuffix("```").strip()
        result = json.loads(content)
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    if isinstance(result, dict):
        result = result.get("questions")
    if not isinstance(result, list):
        return None
    known_ids = {str(block.get("id")) for block in blocks}
    candidates = []
    for item in result[:100]:
        if (
            not isinstance(item, dict)
            or not str(item.get("questionText") or "").strip()
        ):
            continue
        question_type = item.get("questionType")
        options = item.get("options")
        block_ids = item.get("blockIds")
        if not isinstance(question_type, str):
            question_type = None
        candidates.append(
            {
                "questionText": str(item["questionText"]).strip(),
                "questionType": (
                    question_type if question_type in _QUESTION_TYPES else None
                ),
                "options": (
                    [str(value).strip() for value in options if str(value).strip()]
                    if isinstance(options, list)
                    else []
                ),
                "answer": str(item.get("answer") or "").strip(),
                "analysis": str(item.get("analysis") or "").strip(),
                "blockIds": [
                    str(value)
                    for value in (block_ids if isinstance(block_ids, list) else [])
                    if str(value) in known_ids
                ],
            }
        )
    return candidates or None
