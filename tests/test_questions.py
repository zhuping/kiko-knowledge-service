from test_vertical_slice import (
    call,
    create_point,
    map_point,
    open_headers,
    publish,
    seed_catalog,
)


def test_question_entry_keeps_ocr_layout_until_manual_confirmation(client, monkeypatch):
    _kb, _node_id = seed_catalog(client)
    create_point(client, "10000001", "减法")

    def fake_ocr(_settings, _filename, _mime_type, _content):
        return {
            "rawText": "计算减法：12 - 5 = ?",
            "questionText": "计算减法：12 - 5 = ?",
            "structuredJson": {
                "page": {"width": 200, "height": 100},
                "blocks": [
                    {
                        "id": "p1_b1",
                        "type": "text",
                        "content": "计算减法：12 - 5 = ?",
                        "normalizedBbox": [0.1, 0.2, 0.8, 0.4],
                    },
                    {
                        "id": "p1_b2",
                        "type": "image",
                        "normalizedBbox": [0.2, 0.5, 0.6, 0.9],
                    },
                ],
            },
            "width": 200,
            "height": 100,
            "ocrProvider": "paddleocr-official-api",
        }

    monkeypatch.setattr("app.modules.question.entry.recognize_question_image", fake_ocr)
    image = b"fake-image"
    preview_response = client.post(
        "/api/v1/admin/questions/ocr/preview",
        data={"gradeTermCode": "g1_t1"},
        files={"file": ("question.png", image, "image/png")},
    )
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()["data"]
    assert preview["suggestedKnowledgeCanonicalIds"] == ["10000001"]
    assert preview["questions"][0]["suggestedKnowledgePoints"] == [
        {"canonicalId": "10000001", "knowledgeName": "减法"}
    ]
    assert preview["ocrLayout"]["blocks"][1]["normalizedBbox"] == [
        0.2,
        0.5,
        0.6,
        0.9,
    ]

    question = call(
        client,
        "POST",
        "/api/v1/admin/questions/from-ocr",
        {
            "ocrDraftId": preview["draftId"],
            "questionText": "计算减法：12 - 5 = ?",
            "questionType": "fill_blank",
            "gradeTermCode": "g1_t1",
            "difficulty": "easy",
            "answer": "7",
            "primaryKnowledgeId": "10000001",
        },
    )
    assert question["sourceImage"]["ocrLayout"]["blocks"][1]["normalizedBbox"] == [
        0.2,
        0.5,
        0.6,
        0.9,
    ]
    image_response = client.get(
        f"/api/v1/admin/questions/{question['questionId']}/image"
    )
    assert image_response.status_code == 200
    assert image_response.content == image


def test_question_entry_splits_numbered_ocr_and_saves_each_layout(client, monkeypatch):
    seed_catalog(client)
    create_point(client, "10000001", "减法")
    create_point(client, "10000002", "加法")

    def fake_ocr(_settings, _filename, _mime_type, _content):
        text = "1. 12 - 5 = ?\n2. 3 + 4 = ?"
        return {
            "rawText": text,
            "questionText": text,
            "structuredJson": {
                "page": {"width": 200, "height": 100},
                "blocks": [
                    {
                        "id": "p1_b1",
                        "type": "text",
                        "content": "1. 12 - 5 = ?",
                        "normalizedBbox": [0.1, 0.1, 0.8, 0.3],
                    },
                    {
                        "id": "p1_b2",
                        "type": "text",
                        "content": "2. 3 + 4 = ?",
                        "normalizedBbox": [0.1, 0.4, 0.8, 0.6],
                    },
                ],
            },
            "width": 200,
            "height": 100,
            "ocrProvider": "paddleocr-official-api",
        }

    monkeypatch.setattr("app.modules.question.entry.recognize_question_image", fake_ocr)
    preview = client.post(
        "/api/v1/admin/questions/ocr/preview",
        data={"gradeTermCode": "g1_t1"},
        files={"file": ("questions.png", b"image", "image/png")},
    ).json()["data"]

    assert [item["questionText"] for item in preview["questions"]] == [
        "1. 12 - 5 = ?",
        "2. 3 + 4 = ?",
    ]
    created = call(
        client,
        "POST",
        "/api/v1/admin/questions/from-ocr/batch",
        {
            "ocrDraftId": preview["draftId"],
            "questions": [
                {
                    "questionText": "1. 12 - 5 = ?",
                    "questionType": "fill_blank",
                    "gradeTermCode": "g1_t1",
                    "difficulty": "easy",
                    "answer": "7",
                    "primaryKnowledgeId": "10000001",
                    "ocrLayout": preview["questions"][0]["ocrLayout"],
                },
                {
                    "questionText": "2. 3 + 4 = ?",
                    "questionType": "fill_blank",
                    "gradeTermCode": "g1_t1",
                    "difficulty": "easy",
                    "answer": "7",
                    "primaryKnowledgeId": "10000002",
                    "ocrLayout": preview["questions"][1]["ocrLayout"],
                },
            ],
        },
    )

    assert len(created) == 2
    assert created[0]["sourceImage"]["ocrLayout"]["blocks"][0]["id"] == "p1_b1"
    assert created[1]["sourceImage"]["ocrLayout"]["blocks"][0]["id"] == "p1_b2"
    assert (
        client.get(f"/api/v1/admin/questions/{created[0]['questionId']}/image").content
        == b"image"
    )
    assert (
        client.get(f"/api/v1/admin/questions/{created[1]['questionId']}/image").content
        == b"image"
    )

    duplicate = client.post(
        "/api/v1/admin/questions/from-ocr/batch",
        json={
            "ocrDraftId": preview["draftId"],
            "questions": [
                {
                    "questionText": "1. 12 - 5 = ?",
                    "questionType": "fill_blank",
                    "gradeTermCode": "g1_t1",
                    "difficulty": "easy",
                    "answer": "7",
                    "primaryKnowledgeId": "10000001",
                }
            ],
        },
    )
    assert duplicate.status_code == 409


def test_question_entry_uses_text_ranges_when_llm_does_not_return_block_ids(
    client, monkeypatch
):
    seed_catalog(client)
    create_point(client, "10000001", "减法")

    def fake_ocr(_settings, _filename, _mime_type, _content):
        text = "1. 12 - 5 = ?\n2. 3 + 4 = ?"
        return {
            "rawText": text,
            "questionText": text,
            "structuredJson": {
                "page": {"width": 200, "height": 100},
                "blocks": [
                    {"id": "p1_b1", "type": "text", "content": "1. 12 - 5 = ?"},
                    {"id": "p1_b2", "type": "text", "content": "2. 3 + 4 = ?"},
                ],
            },
            "width": 200,
            "height": 100,
            "ocrProvider": "paddleocr-official-api",
        }

    monkeypatch.setattr("app.modules.question.entry.recognize_question_image", fake_ocr)
    monkeypatch.setattr(
        "app.modules.question.entry.split_with_llm",
        lambda *_args: [
            {"questionText": "1. 12 - 5 = ?", "questionType": "fill_blank"},
            {"questionText": "2. 3 + 4 = ?", "questionType": "fill_blank"},
        ],
    )
    preview = client.post(
        "/api/v1/admin/questions/ocr/preview",
        data={"gradeTermCode": "g1_t1"},
        files={"file": ("questions.png", b"image", "image/png")},
    ).json()["data"]
    split = client.post(
        f"/api/v1/admin/questions/ocr/drafts/{preview['draftId']}/split",
        json={"gradeTermCode": "g1_t1"},
    )
    assert split.status_code == 200, split.text
    layouts = split.json()["data"]["questions"]
    assert [item["ocrLayout"]["blocks"][0]["id"] for item in layouts] == [
        "p1_b1",
        "p1_b2",
    ]


def test_question_entry_extracts_options_and_deepseek_fills_answer(client, monkeypatch):
    seed_catalog(client)
    create_point(client, "10000001", "乘法")

    def fake_ocr(_settings, _filename, _mime_type, _content):
        text = "1. 3×4表示（）。A. 3个4相乘 B. 3与4的和 C. 4个3相加"
        return {
            "rawText": text,
            "questionText": text,
            "structuredJson": {
                "page": {"width": 200, "height": 100},
                "blocks": [{"id": "p1_b1", "type": "text", "content": text}],
            },
            "width": 200,
            "height": 100,
            "ocrProvider": "paddleocr-official-api",
        }

    monkeypatch.setattr("app.modules.question.entry.recognize_question_image", fake_ocr)
    monkeypatch.setattr(
        "app.modules.question.entry.split_with_llm",
        lambda *_args: [
            {
                "questionText": "1. 3×4表示（）。A. 3个4相乘 B. 3与4的和 C. 4个3相加",
                "questionType": "single_choice",
                "options": ["A. 3个4相乘", "B. 3与4的和", "C. 4个3相加"],
                "answer": "A",
                "analysis": "3×4表示3个4相加，也就是3个4相乘。",
                "blockIds": ["p1_b1"],
            }
        ],
    )
    preview = client.post(
        "/api/v1/admin/questions/ocr/preview",
        data={"gradeTermCode": "g1_t1"},
        files={"file": ("question.png", b"image", "image/png")},
    ).json()["data"]
    assert preview["questions"][0]["questionType"] == "single_choice"
    assert preview["questions"][0]["options"] == [
        "A. 3个4相乘",
        "B. 3与4的和",
        "C. 4个3相加",
    ]

    split = client.post(
        f"/api/v1/admin/questions/ocr/drafts/{preview['draftId']}/split",
        json={"gradeTermCode": "g1_t1"},
    )
    assert split.status_code == 200, split.text
    candidate = split.json()["data"]["questions"][0]
    assert candidate["answer"] == "A"
    assert candidate["analysis"]


def test_question_uses_one_primary_knowledge_point_and_publishes_quality_status(client):
    kb, node_id = seed_catalog(client)
    create_point(client, "10000001", "数数")
    create_point(client, "10000002", "写数")
    map_point(client, kb, node_id, "10000001")
    kb = call(client, "GET", f"/api/v1/admin/knowledge-bases/{kb['id']}")
    map_point(client, kb, node_id, "10000002")

    question = call(
        client,
        "POST",
        "/api/v1/admin/questions",
        {
            "questionText": "看图写出数字。",
            "questionType": "fill_blank",
            "gradeTermCode": "g1_t1",
            "difficulty": "easy",
            "answer": "8",
            "primaryKnowledgeId": "10000001",
        },
    )
    assert question["primaryKnowledgeId"] == "10000001"
    assert question["knowledgeCanonicalIds"] == ["10000001"]
    assert question["mappingSource"] == "knowledge_first"
    assert question["verificationStatus"] == "unverified"
    assert question["status"] == "pending"

    validation = call(
        client,
        "POST",
        f"/api/v1/admin/knowledge-bases/{kb['id']}/publish:validate",
    )
    assert validation["passed"] is True
    assert validation["warnings"] == [
        {
            "entity": question["questionId"],
            "reason": "题目尚未完成管理员自检",
            "verificationStatus": "unverified",
        }
    ]

    listed = call(client, "GET", "/api/v1/admin/questions")
    assert listed["list"][0]["questionId"] == question["questionId"]
    assert listed["list"][0]["primaryKnowledgeName"] == "数数"

    release = publish(client, kb["id"])
    assert release["qualityWarnings"][0]["entity"] == question["questionId"]
    assert (
        call(client, "GET", f"/api/v1/admin/questions/{question['questionId']}")[
            "status"
        ]
        == "published"
    )
    path = f"/api/v1/open/knowledge-bases/{kb['id']}/questions"
    response = client.get(path, headers=open_headers(client, path))
    assert response.status_code == 200, response.text
    assert response.json()["meta"]["releaseVersion"] == release["releaseVersion"]
    assert response.json()["data"]["list"] == [
        {
            "questionId": question["questionId"],
            "questionText": "看图写出数字。",
            "questionType": "fill_blank",
            "gradeTermCode": "g1_t1",
            "difficulty": "easy",
            "options": [],
            "answer": "8",
            "analysis": None,
            "primaryKnowledgeId": "10000001",
            "mappingSource": "knowledge_first",
            "verificationStatus": "unverified",
            "verificationNote": None,
            "knowledgeCanonicalIds": ["10000001"],
        }
    ]

    checked = call(
        client,
        "PATCH",
        f"/api/v1/admin/questions/{question['questionId']}",
        {
            "verificationStatus": "self_checked",
            "verificationNote": "管理员已确认题干、答案和解析",
            "rowVersion": question["rowVersion"],
        },
    )
    assert checked["verificationStatus"] == "self_checked"
