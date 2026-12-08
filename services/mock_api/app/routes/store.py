"""자사몰 주문 조회 (오프셋 페이지네이션, X-API-Key 인증)."""

import math
from datetime import date

from fastapi import APIRouter, Depends, Query

from ..auth import require_api_key
from ..config import MAX_RANGE_DAYS, Settings, get_settings
from ..data_generator.store import Order, generate_orders
from ..params import AS_OF_QUERY, resolve_range
from ..schemas.common import ERROR_RESPONSES
from ..schemas.store import OrdersResponse, Pagination, StoreOrder, Utm
from .mock_faults import inject

router = APIRouter(prefix="/api/store", tags=["store"],
                   dependencies=[Depends(require_api_key), Depends(inject("store_orders"))])


def _to_item(o: Order) -> StoreOrder:
    return StoreOrder(
        order_id=o.order_id, ordered_at=o.ordered_at.isoformat(), status=o.status,
        refunded_at=o.refunded_at.isoformat() if o.refunded_at else None,
        product_id=o.product.id, product_name=o.product.name, quantity=o.quantity,
        unit_price=o.unit_price, discount_amount=o.discount_amount, order_amount=o.order_amount,
        utm=Utm(source=o.utm_source, medium=o.utm_medium, campaign=o.utm_campaign),
    )


@router.get(
    "/orders",
    response_model=OrdersResponse,
    responses=ERROR_RESPONSES,
    summary="주문 조회 (페이지 번호 방식)",
    description=(
        "주문일(KST) 기준 기간의 주문을 주문 시각 순으로 `page_size`개씩 반환한다.\n\n"
        "- `page`는 1부터. `pagination.total_pages`보다 큰 page는 빈 목록\n"
        "- 주문 상태는 조회 시점 기준이다. 며칠 뒤 환불되면 PAID → REFUNDED (`as_of`로 재현)\n"
        f"- 한 번에 최대 {MAX_RANGE_DAYS}일"
    ),
)
def list_orders(
    date_from: date = Query(..., description="주문일 시작 (YYYY-MM-DD, 포함)", examples=["2026-11-04"]),
    date_to: date = Query(..., description="주문일 종료 (YYYY-MM-DD, 포함)", examples=["2026-11-10"]),
    page: int = Query(1, ge=1, description="페이지 번호 (1부터)"),
    page_size: int = Query(100, ge=1, le=500, description="페이지당 주문 수"),
    as_of: date | None = AS_OF_QUERY,
    settings: Settings = Depends(get_settings),
) -> OrdersResponse:
    as_of = resolve_range(date_from, date_to, as_of, settings)
    orders = generate_orders(date_from, date_to, settings.data_seed, as_of)
    start = (page - 1) * page_size
    return OrdersResponse(
        orders=[_to_item(o) for o in orders[start:start + page_size]],
        pagination=Pagination(page=page, page_size=page_size, total_count=len(orders),
                              total_pages=math.ceil(len(orders) / page_size)),
    )
