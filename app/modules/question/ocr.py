from __future__ import annotations

import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from app.core.config import Settings
from app.core.errors import BusinessError

_MAX_RESULT_BYTES = 10 * 1024 * 1024
_RESOURCE_HOST_SUFFIXES = (".bcebos.com", ".aistudio-app.com")
_BLOCK_TYPES = {
    "display_formula": "formula",
    "formula": "formula",
    "inline_formula": "formula",
    "text": "text",
    "table": "table",
    "chart": "chart",
    "image": "image",
    "option": "option",
}
_MATH_TRANSLATION = str.maketrans(
    {
        "＋": "+",
        "－": "-",
        "−": "-",
        "＜": "<",
        "＞": ">",
        "＝": "=",
        "（": "(",
        "）": ")",
    }
)


def _error(message: str, status: int = 502) -> BusinessError:
    return BusinessError("OCR_FAILED", message, status)


def _network_error(exc: Exception) -> BusinessError:
    return BusinessError("OCR_UNAVAILABLE", "PaddleOCR 服务暂时不可用", 503)


def _multipart(
    filename: str, mime_type: str, content: bytes, model: str
) -> tuple[bytes, str]:
    boundary = "----kiko-paddleocr"
    safe_name = filename.replace('"', "'")
    optional_payload = json.dumps(
        {
            "useDocOrientationClassify": False,
            "useDocUnwarping": False,
            "useChartRecognition": False,
        }
    )
    fields = [("model", model), ("optionalPayload", optional_payload)]
    body = bytearray()
    for name, value in fields:
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        body.extend(value.encode())
        body.extend(b"\r\n")
    body.extend(f"--{boundary}\r\n".encode())
    body.extend(
        (
            f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode()
    )
    body.extend(content)
    body.extend(f"\r\n--{boundary}--\r\n".encode())
    return bytes(body), f"multipart/form-data; boundary={boundary}"


def _request_json(request: Request, timeout: int) -> dict:
    try:
        with urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise _error("PaddleOCR 服务拒绝了请求")
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code in {401, 403, 429} or exc.code >= 500:
            raise BusinessError(
                "OCR_UNAVAILABLE", "PaddleOCR 服务暂时不可用", 503
            ) from exc
        raise _error("PaddleOCR 服务拒绝了请求") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise _network_error(exc) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _error("PaddleOCR 服务返回了无效响应") from exc
    if not isinstance(payload, dict):
        raise _error("PaddleOCR 服务返回了无效响应")
    return payload


def _request_bytes(request: Request, timeout: int) -> bytes:
    try:
        with urlopen(request, timeout=timeout) as response:
            declared_size = int(response.headers.get("content-length", 0) or 0)
            if declared_size > _MAX_RESULT_BYTES:
                raise _error("PaddleOCR 返回结果过大")
            content = response.read(_MAX_RESULT_BYTES + 1)
    except HTTPError as exc:
        raise BusinessError("OCR_UNAVAILABLE", "PaddleOCR 服务暂时不可用", 503) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise _network_error(exc) from exc
    if len(content) > _MAX_RESULT_BYTES:
        raise _error("PaddleOCR 返回结果过大")
    return content


def _data(payload: dict) -> dict:
    data = payload.get("data")
    if not isinstance(data, dict):
        raise _error("PaddleOCR 服务返回了无效响应")
    return data


def _normalize_math_text(text: str) -> str:
    text = text.translate(_MATH_TRANSLATION)
    for pattern, symbol in (
        (r"\\(?:Box|square)\b", "□"),
        (r"\\(?:bigcirc|circ)\b", "○"),
        (r"\\star\b", "★"),
        (r"\\times\b", "×"),
        (r"\\div\b", "÷"),
        (r"\\(?:leq|le)\b", "≤"),
        (r"\\(?:geq|ge)\b", "≥"),
        (r"\\neq\b", "≠"),
    ):
        text = re.sub(pattern, symbol, text)
    text = re.sub(r"\\(?:text|mathrm)\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\(?:underline|boxed|dot|overline)\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\begin\{array\}\{[^{}]*\}|\\end\{array\}", "", text)
    text = re.sub(r"\\+(?:hline|qquad|quad|left|right)|\\[,;!]", " ", text)
    text = re.sub(r"\\{2,}", "\n", text).replace("$", "")
    return "\n".join(
        line
        for raw in text.splitlines()
        if (line := re.sub(r"[ \t]+", " ", raw).strip())
    )


def _normalized_boxes(structured: dict) -> dict:
    page = structured.get("page") or {}
    width, height = page.get("width"), page.get("height")
    if not isinstance(width, (int, float)) or not isinstance(height, (int, float)):
        raise _error("PaddleOCR 服务缺少图片尺寸")
    if width <= 0 or height <= 0:
        raise _error("PaddleOCR 服务返回了无效图片尺寸")
    page["coordinates"] = "normalized"
    structured["page"] = page
    for block in structured.get("blocks") or []:
        bbox = block.get("bbox")
        if (
            isinstance(bbox, list)
            and len(bbox) == 4
            and all(isinstance(value, (int, float)) for value in bbox)
        ):
            block["normalizedBbox"] = [
                round(bbox[0] / width, 6),
                round(bbox[1] / height, 6),
                round(bbox[2] / width, 6),
                round(bbox[3] / height, 6),
            ]
    return structured


def _structured(records: list[dict], request_id: str) -> dict:
    blocks = []
    text_parts = []
    markdown_parts = []
    page = {}
    image_count = 0
    for page_number, record in enumerate(records, 1):
        if not isinstance(record, dict):
            raise _error("PaddleOCR 返回了无效版面数据")
        pruned = record.get("prunedResult")
        markdown = record.get("markdown") or {}
        if not isinstance(pruned, dict) or not isinstance(markdown, dict):
            raise _error("PaddleOCR 返回结果缺少版面数据")
        if page_number == 1:
            page = {"width": pruned.get("width"), "height": pruned.get("height")}
        markdown_parts.append(str(markdown.get("text") or "").strip())
        for index, source in enumerate(pruned.get("parsing_res_list") or [], 1):
            if not isinstance(source, dict):
                raise _error("PaddleOCR 返回了无效版面块")
            label = str(source.get("block_label") or "unknown")
            block_type = _BLOCK_TYPES.get(label, "unknown")
            content = str(source.get("block_content") or "").strip()
            normalized_text = _normalize_math_text(content)
            block_id = f"p{page_number}_b{source.get('block_id', index)}"
            block = {
                "id": block_id,
                "type": block_type,
                "provider_label": label,
                "reading_order": source.get("block_order") or len(blocks) + 1,
                "bbox": source.get("block_bbox"),
                "polygon": source.get("block_polygon_points"),
            }
            if block_type == "formula":
                block["latex"] = content.strip("$").strip()
                block["normalized_text"] = normalized_text
            elif block_type == "image":
                image_count += 1
                block.update(
                    {
                        "ocr_text": None,
                        "semantic_text": None,
                        "source_image_index": image_count,
                    }
                )
                text_parts.append(f"<image_{image_count}>")
            else:
                block["content"] = normalized_text
            if normalized_text and block_type != "image":
                text_parts.append(normalized_text)
            blocks.append(block)
    raw_text = "\n".join(text_parts).strip()
    recognized_text = re.sub(r"<image_\d+>", "", raw_text)
    numbers = [
        float(value) if "." in value else int(value)
        for value in re.findall(r"\d+(?:\.\d+)?", recognized_text)
    ]
    operators = [
        name
        for symbol, name in (
            ("+", "addition"),
            ("-", "subtraction"),
            ("×", "multiplication"),
            ("÷", "division"),
        )
        if symbol in recognized_text
    ]
    warnings = ["image_semantics_unavailable"] if image_count else []
    if not raw_text:
        warnings.append("text_missing")
    structured = {
        "schema_version": "1.0",
        "provider": {
            "name": "paddleocr-official-api",
            "request_id": request_id or None,
        },
        "page": page,
        "question_stem": raw_text,
        "plain_text": raw_text,
        "markdown": "\n\n".join(filter(None, markdown_parts)),
        "blocks": blocks,
        "detected_numbers": numbers,
        "detected_operators": operators,
        "blank_count": raw_text.count("?"),
        "review_required": bool(warnings),
        "warnings": warnings,
    }
    return _normalized_boxes(structured)


def _parse_jsonl(content: bytes) -> tuple[str, dict]:
    records = []
    request_id = ""
    try:
        for line in content.decode("utf-8").splitlines():
            if not line.strip():
                continue
            body = json.loads(line)
            request_id = request_id or str(body.get("logId") or "")
            pages = body["result"]["layoutParsingResults"]
            if not isinstance(pages, list):
                raise TypeError
            records.extend(pages)
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise _error("PaddleOCR 返回了无效 JSONL") from exc
    if not records:
        raise _error("PaddleOCR 没有返回识别结果")
    structured = _structured(records, request_id)
    return str(structured["plain_text"]), structured


def recognize_question_image(
    settings: Settings, filename: str, mime_type: str, content: bytes
) -> dict:
    if not settings.paddleocr_access_token:
        raise BusinessError(
            "OCR_UNAVAILABLE",
            "PaddleOCR 未配置访问令牌，请设置 KIKO_KNOWLEDGE_PADDLEOCR_ACCESS_TOKEN",
            503,
        )
    if not content or len(content) > settings.ocr_max_image_bytes:
        raise BusinessError("IMAGE_FILE_TOO_LARGE", "图片为空或超过大小限制", 422)
    body, content_type = _multipart(
        filename or "question.png", mime_type, content, settings.paddleocr_model
    )
    headers = {
        "Accept": "application/json",
        "Authorization": f"bearer {settings.paddleocr_access_token}",
        "Content-Type": content_type,
    }
    response = _request_json(
        Request(
            settings.paddleocr_api_base_url, data=body, method="POST", headers=headers
        ),
        settings.paddleocr_request_timeout_seconds,
    )
    job_id = _data(response).get("jobId")
    if not job_id:
        raise _error("PaddleOCR 没有返回任务 ID")

    deadline = time.monotonic() + settings.paddleocr_poll_timeout_seconds
    while time.monotonic() < deadline:
        status = _request_json(
            Request(
                f"{settings.paddleocr_api_base_url}/{job_id}",
                headers={
                    "Accept": "application/json",
                    "Authorization": headers["Authorization"],
                },
            ),
            settings.paddleocr_request_timeout_seconds,
        )
        data = _data(status)
        state = data.get("state")
        if state == "failed":
            raise _error("PaddleOCR 识别失败")
        if state == "done":
            result_url = data.get("resultUrl") or {}
            json_url = (
                result_url.get("jsonUrl") if isinstance(result_url, dict) else None
            )
            if not json_url:
                raise _error("PaddleOCR 没有返回结果地址")
            parsed = urlparse(json_url)
            hostname = (parsed.hostname or "").lower()
            if (
                parsed.scheme != "https"
                or parsed.username
                or parsed.password
                or not any(
                    hostname.endswith(suffix) for suffix in _RESOURCE_HOST_SUFFIXES
                )
            ):
                raise _error("PaddleOCR 返回了不安全的结果地址")
            raw_text, structured = _parse_jsonl(
                _request_bytes(
                    Request(json_url), settings.paddleocr_request_timeout_seconds
                )
            )
            return {
                "rawText": raw_text,
                "questionText": structured["question_stem"],
                "structuredJson": structured,
                "width": structured["page"]["width"],
                "height": structured["page"]["height"],
                "ocrProvider": f"paddleocr-official-api/{settings.paddleocr_model}",
            }
        if state not in {"pending", "running"}:
            raise _error("PaddleOCR 返回了未知任务状态")
        time.sleep(settings.paddleocr_poll_interval_seconds)
    raise BusinessError("OCR_FAILED", "PaddleOCR 识别超时", 504)
