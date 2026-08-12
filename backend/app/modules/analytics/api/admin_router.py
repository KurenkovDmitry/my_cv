"""Защищённый router административной сводки аналитики."""

from fastapi import APIRouter, Depends

from app.modules.analytics.api.dependencies import get_analytics_summary_service
from app.modules.analytics.api.responses import AnalyticsSummaryResponse
from app.modules.analytics.application.service import AnalyticsService

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/summary", response_model=AnalyticsSummaryResponse)
async def get_analytics_summary(
    analytics_service: AnalyticsService = Depends(get_analytics_summary_service),
) -> AnalyticsSummaryResponse:
    """Возвращает admin snapshot обезличенной аналитики и all-time total-метрики."""

    return AnalyticsSummaryResponse(snapshot=await analytics_service.get_dashboard_snapshot())
