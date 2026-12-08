from datetime import date

from fastapi import APIRouter, Depends, Query

from ..auth import require_api_key
from ..config import MAX_RANGE_DAYS, Settings, get_settings
from ..data_generator.campaigns import GOOGLE_CUSTOMER_ID
from ..data_generator.generator import DailyMetrics, generate_google_ads
from ..errors import ApiError
from ..schemas.common import ERROR_RESPONSES, ErrorDetail
from ..schemas.google_ads import (CampaignInfo, Customer, GoogleAdsRow, GoogleAdsSearchResponse,
                                  Metrics, Segments)

# 라우터 단위로 인증을 걸면 이 라우터의 모든 엔드포인트에 빠짐없이 적용된다
router = APIRouter(prefix="/api/google-ads", tags=["google-ads"],
                   dependencies=[Depends(require_api_key)])

FIELD_MASK = ("customer.id,campaign.id,campaign.name,campaign.advertisingChannelType,"
              "campaign.status,segments.date,metrics.impressions,metrics.clicks,"
              "metrics.costMicros,metrics.conversions,metrics.conversionsValue")


def _to_row(m: DailyMetrics, today: date) -> GoogleAdsRow:
    c = m.campaign
    status = "PAUSED" if c.end_date and c.end_date < today else "ENABLED"
    return GoogleAdsRow(
        customer=Customer(id=GOOGLE_CUSTOMER_ID),
        campaign=CampaignInfo(id=c.id, name=c.name, advertisingChannelType=c.channel_type,
                              status=status),
        segments=Segments(date=m.date.isoformat()),
        metrics=Metrics(
            impressions=str(m.impressions),
            clicks=str(m.clicks),
            costMicros=str(m.cost_krw * 1_000_000),
            conversions=m.conversions,
            conversionsValue=m.conversions_value,
        ),
    )


@router.get(
    "/campaigns",
    response_model=GoogleAdsSearchResponse,
    responses=ERROR_RESPONSES,
    summary="캠페인 일별 성과 조회",
    description=(
        "기간 내 캠페인 × 날짜 단위 성과를 반환한다.\n\n"
        f"- 조회 가능 기간: 데이터 시작일 ~ 어제(KST), 한 번에 최대 {MAX_RANGE_DAYS}일\n"
        "- 집행하지 않은 날(캠페인 시작 전·종료 후)은 행이 없다\n"
        "- 집행했지만 성과가 0인 날은 0으로 채워진 행이 있다"
    ),
)
def list_campaign_metrics(
    date_from: date = Query(..., description="시작일 (YYYY-MM-DD, 포함)", examples=["2026-11-01"]),
    date_to: date = Query(..., description="종료일 (YYYY-MM-DD, 포함)", examples=["2026-11-07"]),
    customer_id: str | None = Query(None, pattern=r"^\d{10}$",
                                    description="광고 계정 ID (생략 시 인증된 계정)"),
    settings: Settings = Depends(get_settings),
) -> GoogleAdsSearchResponse:
    # 403: 인증은 됐지만 다른 광고 계정을 조회하려는 경우
    if customer_id is not None and customer_id != GOOGLE_CUSTOMER_ID:
        raise ApiError(403, f"광고 계정 {customer_id}에 대한 접근 권한이 없습니다.")

    latest = settings.latest_available_date()
    problems: list[ErrorDetail] = []
    if date_from > date_to:
        problems.append(ErrorDetail(field="date_from", message="date_from은 date_to보다 늦을 수 없습니다."))
    if date_to > latest:
        problems.append(ErrorDetail(field="date_to",
                                    message=f"조회 가능한 마지막 날짜는 {latest.isoformat()}(어제, KST)입니다."))
    if (date_to - date_from).days + 1 > MAX_RANGE_DAYS:
        problems.append(ErrorDetail(field="date_to",
                                    message=f"한 번에 최대 {MAX_RANGE_DAYS}일까지 조회할 수 있습니다."))
    if problems:
        raise ApiError(400, "요청 파라미터가 올바르지 않습니다.", problems)

    metrics = generate_google_ads(date_from, date_to, settings.data_seed)
    today = settings.today_kst()
    rows = [_to_row(m, today) for m in metrics]
    return GoogleAdsSearchResponse(results=rows, totalResultsCount=str(len(rows)), fieldMask=FIELD_MASK)
