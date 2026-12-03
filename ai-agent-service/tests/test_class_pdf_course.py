from base64 import b64encode
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.main import app
from app.rag.lexical_retrieval import CourseQuery
from app.services.llm_gateway import LLMCallMetadata, LLMGateway, LLMJsonCompletion


def _lesson_pdf(*lines: str) -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(612, 792)
    lesson = writer.add_blank_page(612, 792)
    lesson[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            })
        })
    })
    stream = DecodedStreamObject()
    text = " 0 -20 Td ".join(f"({line}) Tj" for line in lines)
    stream.set_data(f"BT /F1 12 Tf 50 682 Td {text} ET".encode("ascii"))
    lesson[NameObject("/Contents")] = stream
    result = BytesIO()
    writer.write(result)
    return result.getvalue()


def test_class_pdf_grounds_learning_flows_with_an_enabled_model_that_never_receives_material(monkeypatch):
    def unexpected_remote_call(*args, **kwargs):
        pytest.fail("class course data was passed to the external model gateway")

    monkeypatch.setattr(LLMGateway, "is_configured", property(lambda _: True))
    monkeypatch.setattr(LLMGateway, "complete_json_with_metadata", unexpected_remote_call)
    client = TestClient(app)
    course_id, document_id, point_id = 4321, 9381, 100901
    general_id, unrelated_id = 9382, 9383
    ingest = {
        "course_id": course_id,
        "document_id": document_id,
        "course_code": "optics_course",
        "knowledge_point_id": point_id,
        "knowledge_point": "Spectral calibration",
        "source": "Optics.pdf",
        "filename": "Optics.pdf",
        "content_type": "application/pdf",
        "require_pdf_pages": True,
        "content_base64": b64encode(_lesson_pdf(
            "Spectral calibration uses a reference lamp.",
            "A diffraction grating separates incoming wavelengths.",
        )).decode("ascii"),
    }
    assert client.post("/kb/ingest", json={**ingest, "content_base64": "ZmFrZSBQREY="}).status_code == 422
    response = client.post("/kb/ingest", json=ingest)
    assert response.status_code == 200, response.text
    assert response.json()["index_status"] == "indexed", response.text
    chunks = response.json()["chunks"]
    assert chunks and all(chunk["document_id"] == document_id and chunk["page"] == 2 for chunk in chunks)

    try:
        scope = {"course_id": course_id, "local_only": True}
        query = {**scope, "query": "Spectral calibration"}
        hit = client.post("/kb/search", json=query).json()["results"][0]
        assert (hit["document_id"], hit["page"], hit["knowledge_point_id"]) == (document_id, 2, point_id)
        assert client.post("/kb/search", json={**query, "course_id": 4322}).json()["results"] == []
        assert client.post("/kb/search", json={**query, "query": "Tectonic fault"}).json()["results"] == []
        no_answer = client.post("/tutor/chat", json={**scope, "question": "How does a tectonic fault form?"})
        assert no_answer.status_code == 422
        assert no_answer.json() == {"detail": "COURSE_EVIDENCE_NOT_FOUND"}

        tutor = client.post("/tutor/chat", json={**scope, "question": "What does spectral calibration use?"})
        assert tutor.status_code == 200, tutor.text
        assert "reference lamp" in tutor.json()["answer"]
        assert tutor.json()["evidence"][0]["page"] == 2

        generated = client.post("/resource/generate", json={**scope, "resource_types": ["lecture", "codelab"]})
        assert generated.status_code == 200, generated.text
        resources = generated.json()["resources"]
        assert {resource["resource_type"] for resource in resources} == {"lecture", "codelab"}
        assert all("第 2 页" in resource["content"] for resource in resources)
        assert not any("def preorder" in resource["content"] for resource in resources)

        quiz = client.post("/quiz/generate", json={**scope, "question_count": 2})
        assert quiz.status_code == 200, quiz.text
        questions = quiz.json()["quiz"]["questions"]
        assert [question["answer"] for question in questions] == ["B", "C"]
        assert all(question["evidence_chunk_ids"] and "第 2 页" in question["explanation"] for question in questions)

        path = client.post("/path/generate", json={"course_ids": [course_id], "days": 2, "local_only": True})
        assert path.status_code == 200, path.text
        assert path.json()["path"]["course_ids"] == [course_id]
        assert all(evidence["document_id"] == document_id for evidence in path.json()["evidence"])

        first = questions[0]
        evaluation = client.post("/evaluation/analyze", json={
            **scope,
            "quiz_id": 1,
            "score": 0,
            "question_results": [{
                "question_id": 1,
                "knowledge_point": first["knowledge_point"],
                "stem": first["stem"],
                "submitted_answer": "A",
                "correct_answer": first["answer"],
                "explanation": first["explanation"],
                "correct": False,
            }],
        })
        assert evaluation.status_code == 200, evaluation.text
        report = evaluation.json()["evaluation"]
        replan = client.post("/path/replan", json={
            "course_ids": [course_id],
            "local_only": True,
            "current_path": path.json()["path"],
            "evaluation": {
                "course_id": course_id,
                "quiz_id": 1,
                "overall_score": report["overall_score"],
                "weak_points": report["weak_points"],
                "mistake_patterns": report["mistake_patterns"],
                "next_actions": report["next_actions"],
                "source_task_id": evaluation.json()["task_id"],
            },
        })
        assert replan.status_code == 200, replan.text
        assert replan.json()["path"]["daily_plan"][0]["theme"] == first["knowledge_point"]
        for response in (tutor, generated, quiz, path, evaluation, replan):
            assert response.json()["model_runtime"]["call_count"] == 0

        general = client.post("/kb/ingest", json={
            **ingest,
            "document_id": general_id,
            "filename": "Course outline.pdf",
            "knowledge_point_id": None,
            "knowledge_point": None,
        })
        assert general.status_code == 200, general.text
        assert all(chunk["knowledge_point_id"] == 0 and chunk["page"] == 2 for chunk in general.json()["chunks"])
        unrelated = client.post("/kb/ingest", json={
            **ingest,
            "document_id": unrelated_id,
            "filename": "Thermal overview.pdf",
            "knowledge_point_id": None,
            "knowledge_point": None,
            "content_base64": b64encode(_lesson_pdf("Thermal conduction transfers energy through a material.")).decode("ascii"),
        })
        assert unrelated.status_code == 200, unrelated.text
        selected = {
            **scope,
            "knowledge_point_ids": [point_id + 1],
            "knowledge_points": ["Spectral calibration"],
            "student_profile": {"weak_points": ["Thermal conduction"]},
        }
        selected_quiz = client.post("/quiz/generate", json={**selected, "question_count": 1})
        selected_resources = client.post("/resource/generate", json={
            **selected, "resource_types": ["lecture"], "goal": "Thermal conduction",
        })
        for response in (selected_quiz, selected_resources):
            assert response.status_code == 200, response.text
            assert {item["document_id"] for item in response.json()["evidence"]} == {general_id}
            assert all(item["page"] == 2 for item in response.json()["evidence"])
        assert "Course outline.pdf" in selected_quiz.json()["quiz"]["questions"][0]["explanation"]

        compared = client.post("/tutor/chat", json={
            **scope, "question": "Compare spectral calibration and thermal conduction.",
        })
        assert compared.status_code == 200, compared.text
        answer = compared.json()
        by_chunk = {item["chunk_id"]: item["document_id"] for item in answer["evidence"]}
        cited = {by_chunk[chunk] for citation in answer["citations"] for chunk in citation["evidence_chunk_ids"]}
        assert unrelated_id in cited and cited.intersection({document_id, general_id})
        assert "reference lamp" in answer["answer_markdown"] and "transfers energy" in answer["answer_markdown"]
        assert answer["model_runtime"]["call_count"] == 0
    finally:
        for uploaded_id in (document_id, general_id, unrelated_id):
            assert client.delete(f"/kb/documents/{uploaded_id}/vectors", params={"course_id": course_id}).status_code == 200


def test_course_query_ignores_a_single_generic_overlap_in_chinese():
    query = CourseQuery("请问如何计算二叉树高度？")
    assert not query.match("第六章介绍如何计算卷积神经网络的参数。")
    assert query.match("二叉树的高度等于左右子树中的最大高度加一。")


def test_math_course_query_matches_bilingual_phrases_with_pdf_line_breaks():
    query = CourseQuery("条件概率和贝叶斯定理怎么用？")
    assert "conditional probability" in query.match("We start with conditional\nprobability.")
    assert "bayes theorem" in query.match("Apply Bayes’ theorem to update a belief.")
    assert not query.match("Probability is assigned to each outcome.")
    assert "条件概率" in CourseQuery("conditional probability").match("本节介绍条件概率。")


def test_authorized_course_plans_original_teaching_content_and_repairs_a_rejected_question(monkeypatch):
    course_id, document_id = 4330, 9390
    client = TestClient(app)
    request = {"course_id": course_id, "local_only": True, "course_model_allowed": True,
               "knowledge_points": ["Conditional probability"], "difficulty": "basic"}
    monkeypatch.setattr(LLMGateway, "is_configured", property(lambda _: False))
    assert client.post("/quiz/generate", json=request).json()["detail"] == "COURSE_MODEL_UNAVAILABLE"
    upload = client.post("/kb/ingest", json={
        "course_id": course_id, "document_id": document_id, "knowledge_point": "Conditional probability",
        "filename": "Probability.pdf", "content_type": "application/pdf", "require_pdf_pages": True,
        "content_base64": b64encode(_lesson_pdf(
            "Conditional probability divides the joint probability by the probability of the conditioning event.",
            "For conditional probability, the conditioning event must have positive probability.",
        )).decode("ascii"),
    })
    assert upload.json()["index_status"] == "indexed"
    stages: list[str] = []
    reviews = 0

    def model(_gateway, prompt, context, **_options):
        nonlocal reviews
        chunks = context["evidence"]
        assert all(chunk["document_id"] == document_id and chunk["page"] == 2 for chunk in chunks)
        assert all(len(chunk["content"]) <= 1000 for chunk in chunks)
        chunk_id = chunks[0]["chunk_id"]
        if "课程教学总控" in prompt:
            stages.append("plan")
            value = {"plan": {"subject": "概率论", "focus": "条件概率", "objectives": ["从给定子集计算概率"],
                              "misconceptions": ["误以总体为分母"], "searches": ["conditional probability"],
                              "evidence_chunk_ids": [chunk_id]}}
        elif prompt.startswith("你是 QuizAgent"):
            assert context["teaching_plan"]["focus"] == "条件概率" and "baseline" not in context
            stages.append("quiz")
            item = {"question_order": 1, "difficulty": "basic", "knowledge_point": "条件概率",
                    "stem": "一袋中有 8 个球，其中 4 个是红球。红球中有 3 个带星。从已知是红球的球中随机选一个，带星的概率是多少？",
                    "options": ["3/8", "1/2", "3/4", "1/4"], "answer": "A" if reviews == 0 else "C",
                    "explanation": "已知是红球后，分母是 4 个红球，分子是其中带星的 3 个，所以概率是 3/4。",
                    "evidence_chunk_ids": [chunk_id]}
            value = {"quiz": {"title": "条件概率应用", "questions": [item]}}
        elif prompt.startswith("你是独立的 SafetyAgent"):
            reviews += 1
            stages.append("quiz_review")
            passed = context["quiz"]["questions"][0]["answer"] == "C"
            value = {"review": {"passed": passed, "risk_level": "low", "confidence": 1,
                                "issues": [] if passed else ["答案字母与计算所得 3/4 不一致"]}}
        elif prompt.startswith("你是 LectureAgent"):
            stages.append("lecture")
            chapter_citations = [chunk["chunk_id"] for chunk in chunks[:3]]
            content = (
                "## 学习目标\n学会根据条件改变样本范围，准确找出有利结果。\n"
                f"## 核心概念\n条件概率描述事件 B 已经发生时事件 A 发生的可能性，B 的概率必须大于零。[{chunk_id}]\n"
                "$$P(A\\mid B)=\\frac{P(A\\cap B)}{P(B)}$$\n"
                "## 原创例题\n袋里四个红球有三个带星。已知取到红球，求带星的概率。\n"
                "### 分步解答\n先将样本范围缩到四个红球，再数出三个带星的红球，结果为 3/4。这是计算条件概率的两个步骤。\n"
                "## 常见错误\n以所有球数作分母，忽略了题目已经给出的条件。\n"
                "## 迁移练习\n若五个红球只有两个带星，重新计算条件概率。答案为 2/5。"
                "\n## 讲义证据\n" + " ".join(f"[{key}]" for key in chapter_citations)
            )
            value = {"resource": {"title": "条件概率入门", "resource_type": "lecture", "content": content,
                                  "summary": "条件概率的定义和练习", "difficulty": "basic",
                                  "knowledge_points": ["条件概率"], "personalized_reason": "适合基础练习",
                                  "estimated_minutes": 10, "profile_fingerprint": "",
                                  "evidence_chunk_ids": chapter_citations}}
        else:
            assert "resources" in context
            stages.append("lecture_review")
            value = {"review": {"passed": True, "risk_level": "low", "confidence": 1}}
        return LLMJsonCompletion(value, LLMCallMetadata("test-provider", "fixture", 1))

    monkeypatch.setattr(LLMGateway, "is_configured", property(lambda _: True))
    monkeypatch.setattr(LLMGateway, "complete_json_with_metadata", model)
    try:
        response = client.post("/quiz/generate", json={**request, "question_count": 1})
        assert response.status_code == 200, response.text
        assert response.json()["quiz"]["questions"][0]["answer"] == "C"
        assert stages == ["plan", "quiz", "quiz_review", "quiz", "quiz_review"]
        response = client.post("/resource/generate", json={**request, "resource_types": ["lecture"]})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["resources"][0]["quality_evaluation"]["gate_passed"]
        assert "迁移练习" in result["resources"][0]["content"]
        assert "CourseTeachingPlanner" in result["planned_agents"]
        assert stages[-3:] == ["plan", "lecture", "lecture_review"]
    finally:
        client.delete(f"/kb/documents/{document_id}/vectors", params={"course_id": course_id})
