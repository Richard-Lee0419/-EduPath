from fastapi import APIRouter, HTTPException

from app.agents.orchestrator_agent import orchestrator
from app.schemas.tutor_schema import TutorChatRequest, TutorChatResponse
from app.services.tutor_generation_pipeline import InsufficientCourseEvidence

router = APIRouter(prefix="/tutor", tags=["tutor"])


@router.post("/chat", response_model=TutorChatResponse)
def chat(request: TutorChatRequest) -> TutorChatResponse:
    try:
        return orchestrator.chat_tutor(request)
    except InsufficientCourseEvidence as error:
        raise HTTPException(status_code=422, detail="COURSE_EVIDENCE_NOT_FOUND") from error
