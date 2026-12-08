from datetime import date

from fastapi import APIRouter, Depends, Query

from ..auth import require_api_key
from ..config import MAX_RANGE_DAYS, Settings, get_settings
from ..data_generator.campaigns import GOOGLE_CUSTOMER_ID
from ..data_generator.generator import DailyMetrics, generate_google_ads
from ..errors import ApiError
from ..params import AS_OF_QUERY, resolve_range
from ..schemas.common import ERROR_RESPONSES
from .mock_faults import inject
from ..schemas.google_ads import (CampaignInfo, Customer, GoogleAdsRow, GoogleAdsSearchResponse,
                                  Metrics, Segments)

# 라우터 단위로 인증을 걸면 이 라우터의 모든 엔드포인트에 빠짐없이 적용된다
# 장애 주입(inject)은 인증 뒤에 둔다: 실제 API도 누구인지 확인한 뒤 호출 한도를 센다
router = APIRouter(prefix="/api/google-ads", tags=["google-ads"],
                   dependencies=[Depends(require_api_key), Depends(inject("google_ads"))])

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
        "- 집행했지만 성과가 0인 날은 0으로 채워진 행이 있다\n"
        "- 최근 날짜의 전환·전환 가치는 며칠에 걸쳐 늘어난다 (전환 지연, `as_of`로 재현)"
    ),
)
def list_campaign_metrics(
    date_from: date = Query(..., description="시작일 (YYYY-MM-DD, 포함)", examples=["2026-11-01"]),
    date_to: date = Query(..., description="종료일 (YYYY-MM-DD, 포함)", examples=["2026-11-07"]),
    customer_id: str | None = Query(None, pattern=r"^\d{10}$",
                                    description="광고 계정 ID (생략 시 인증된 계정)"),
    as_of: date | None = AS_OF_QUERY,
    settings: Settings = Depends(get_settings),
) -> GoogleAdsSearchResponse:
    # 403: 인증은 됐지만 다른 광고 계정을 조회하려는 경우
    if customer_id is not None and customer_id != GOOGLE_CUSTOMER_ID:
        raise ApiError(403, f"광고 계정 {customer_id}에 대한 접근 권한이 없습니다.")

    as_of = resolve_range(date_from, date_to, as_of, settings)

    metrics = generate_google_ads(date_from, date_to, settings.data_seed, as_of=as_of)

    rows = [_to_row(m, as_of) for m in metrics]  # campaign.status는 조회 시점 기준
    return GoogleAdsSearchResponse(results=rows, totalResultsCount=str(len(rows)), fieldMask=FIELD_MASK)
