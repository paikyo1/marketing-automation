"""Meta Ads형 캠페인 일별 성과 (커서 기반 페이지네이션, Bearer 인증)."""

import base64
import hashlib
from datetime import date

from fastapi import APIRouter, Depends, Query, Request

from ..auth import require_bearer_token
from ..config import MAX_RANGE_DAYS, Settings, get_settings
from ..data_generator.campaigns import META_ACCOUNT_ID
from ..data_generator.generator import DailyMetrics, generate_meta_ads
from ..data_generator.scenarios import META_DEFECTS
from ..errors import ApiError
from ..params import AS_OF_QUERY, resolve_range
from ..schemas.common import ERROR_RESPONSES, ErrorDetail
from ..schemas.meta_ads import MetaAction, MetaCursors, MetaInsightRow, MetaInsightsResponse, MetaPaging
from .mock_faults import inject

router = APIRouter(prefix="/api/meta-ads", tags=["meta-ads"],
                   dependencies=[Depends(require_bearer_token), Depends(inject("meta_ads"))])

PURCHASE_TYPES = ("purchase", "offsite_conversion.fb_pixel_purchase")  # 같은 구매가 두 이름으로 나온다


def _to_row(m: DailyMetrics) -> MetaInsightRow:
    conv = int(m.conversions)
    actions = []
    if m.clicks:
        actions.append(MetaAction(action_type="link_click", value=str(m.clicks)))
    if conv:
        actions += [MetaAction(action_type=t, value=str(conv)) for t in PURCHASE_TYPES]
    values = ([MetaAction(action_type=t, value=f"{m.conversions_value:.2f}") for t in PURCHASE_TYPES]
              if conv else None)
    c = m.campaign
    row = MetaInsightRow(
        account_id=f"act_{META_ACCOUNT_ID}", campaign_id=c.id, campaign_name=c.name, objective=c.channel_type,
        date_start=m.date.isoformat(), date_stop=m.date.isoformat(),
        impressions=str(m.impressions), clicks=str(m.clicks), spend=str(m.cost_krw),
        actions=actions or None, action_values=values,
    )
    for d in META_DEFECTS:  # 데이터 결함 시나리오(S7): 응답 값만 틀리게 만든다
        if d.date == m.date and d.campaign_id == c.id:
            setattr(row, d.field, str(round(int(getattr(row, d.base_field)) * d.factor)))
    return row


# --- 커서 -------------------------------------------------------------------
# 커서는 호출자에게 '불투명한(opaque)' 문자열이다. 안에 무엇이 들었는지 해석하지 말고 그대로 돌려보내야 한다.
# 여기서는 "몇 번째 행부터"와 "어떤 조회 조건에서 만든 커서인지(서명)"를 담는다.
# 조건이 다른 요청에 커서를 섞어 쓰면 엉뚱한 페이지가 나오므로 400으로 막는다.
def _signature(since: date, until: date, as_of: date) -> str:
    return hashlib.sha256(f"{since}|{until}|{as_of}".encode()).hexdigest()[:10]


def _encode(offset: int, sig: str) -> str:
    return base64.urlsafe_b64encode(f"{offset}:{sig}".encode()).decode().rstrip("=")


def _decode(cursor: str, sig: str) -> int:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        offset, cursor_sig = raw.split(":")
        if cursor_sig != sig or int(offset) < 0:
            raise ValueError
        return int(offset)
    except (ValueError, UnicodeDecodeError):
        raise ApiError(400, "요청 파라미터가 올바르지 않습니다.",
                       [ErrorDetail(field="after", message="유효하지 않은 커서입니다. 같은 조회 조건의 paging 값을 그대로 쓰세요.")])


@router.get(
    "/campaigns",
    response_model=MetaInsightsResponse,
    response_model_exclude_none=True,
    responses={**ERROR_RESPONSES, 401: {"description": "Bearer 토큰 누락 또는 불일치"}},
    summary="캠페인 일별 성과 조회 (커서 페이지네이션)",
    description=(
        "캠페인 × 날짜 단위 성과를 `limit`개씩 나눠 반환한다.\n\n"
        "- 인증: `Authorization: Bearer <토큰>`\n"
        "- 다음 페이지: 응답의 `paging.next` URL을 그대로 호출 (또는 `after=paging.cursors.after`)\n"
        "- 마지막 페이지에는 `paging.next`가 없다\n"
        f"- 한 번에 최대 {MAX_RANGE_DAYS}일, 최근 날짜의 전환은 며칠에 걸쳐 늘어난다 (`as_of`)"
    ),
)
def list_insights(
    request: Request,
    since: date = Query(..., description="시작일 (YYYY-MM-DD, 포함)", examples=["2026-11-01"]),
    until: date = Query(..., description="종료일 (YYYY-MM-DD, 포함)", examples=["2026-11-07"]),
    limit: int = Query(25, ge=1, le=100, description="페이지당 행 수"),
    after: str | None = Query(None, description="이전 응답의 paging.cursors.after"),
    as_of: date | None = AS_OF_QUERY,
    settings: Settings = Depends(get_settings),
) -> MetaInsightsResponse:
    as_of = resolve_range(since, until, as_of, settings, "since", "until")
    sig = _signature(since, until, as_of)
    offset = _decode(after, sig) if after else 0

    rows = generate_meta_ads(since, until, settings.data_seed, as_of=as_of)
    page = rows[offset:offset + limit]
    if not page:
        return MetaInsightsResponse(data=[])

    end = offset + len(page)
    paging = MetaPaging(cursors=MetaCursors(before=_encode(offset, sig), after=_encode(end, sig)))
    if end < len(rows):
        # 요청 URL에서 after만 바꾼 완성된 URL. 호스트는 요청의 Host 헤더를 따른다 (n8n에서는 mock_api:8000)
        paging.next = str(request.url.include_query_params(after=paging.cursors.after))
    return MetaInsightsResponse(data=[_to_row(m) for m in page], paging=paging)
