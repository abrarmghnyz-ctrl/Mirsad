from fastapi import APIRouter

from backend.app.models.analysis import AnalysisResponse, UrlAnalysisRequest
from backend.app.services.url_analysis import analyze_url


router = APIRouter(prefix="/api/v1/analyze", tags=["analysis"])


@router.post("/url", response_model=AnalysisResponse)
def post_url_analysis(request: UrlAnalysisRequest) -> AnalysisResponse:
    return analyze_url(request.url)
