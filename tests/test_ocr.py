import json

from app.core.config import Settings
from app.modules.question.ocr import _parse_jsonl


def test_paddleocr_jsonl_preserves_blocks_and_normalized_boxes():
    payload = {
        "logId": "ocr-1",
        "result": {
            "layoutParsingResults": [
                {
                    "prunedResult": {
                        "width": 200,
                        "height": 100,
                        "parsing_res_list": [
                            {
                                "block_id": 1,
                                "block_label": "text",
                                "block_order": 1,
                                "block_bbox": [20, 10, 180, 40],
                                "block_content": "计算 12 - 5 = ?",
                            },
                            {
                                "block_id": 2,
                                "block_label": "image",
                                "block_order": 2,
                                "block_bbox": [40, 50, 160, 90],
                            },
                        ],
                    },
                    "markdown": {"text": "计算 12 - 5 = ?"},
                }
            ]
        },
    }

    raw_text, structured = _parse_jsonl((json.dumps(payload) + "\n").encode())

    assert raw_text == "计算 12 - 5 = ?\n<image_1>"
    assert structured["provider"]["request_id"] == "ocr-1"
    assert structured["blocks"][1]["type"] == "image"
    assert structured["blocks"][1]["normalizedBbox"] == [0.2, 0.5, 0.8, 0.9]


def test_settings_accepts_legacy_paddleocr_token_name(monkeypatch):
    monkeypatch.setenv("KIKO_PADDLEOCR_ACCESS_TOKEN", "test-token")

    assert Settings().paddleocr_access_token == "test-token"
