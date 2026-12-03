from fastapi import APIRouter, HTTPException

from app.agents.orchestrator_agent import orchestrator
from app.schemas.quiz_schema import QuizGenerateRequest, QuizGenerateResponse
from app.services.llm_gateway import LLMGatewayError

router = APIRouter(prefix="/quiz", tags=["quiz"])


@router.post("/generate", response_model=QuizGenerateResponse)
def generate(request: QuizGenerateRequest) -> QuizGenerateResponse:
    try:
        return orchestrator.generate_quiz(request)
    except LLMGatewayError as exception:
        if request.local_only and request.course_model_allowed:
            detail = "COURSE_MODEL_UNAVAILABLE" if str(exception) == "COURSE_MODEL_UNAVAILABLE" else "COURSE_QUIZ_REVIEW_FAILED"
            raise HTTPException(status_code=422, detail=detail) from exception
        raise
