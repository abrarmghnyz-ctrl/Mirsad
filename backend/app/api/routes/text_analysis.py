from fastapi import APIRouter

from backend.app.models.analysis import AnalysisResponse, TextAnalysisRequest
from backend.app.services.text_analysis import analyze_text


router = APIRouter(prefix="/api/v1/analyze", tags=["analysis"])


@router.post("/text", response_model=AnalysisResponse)
def post_text_analysis(request: TextAnalysisRequest) -> AnalysisResponse:
    return analyze_text(request.text)
