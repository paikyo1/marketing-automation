"""Mock 전용 메타 정보. 실제 광고 API에는 없는 엔드포인트다.

심어 둔 시나리오(정답지)를 확인해 이상 감지 결과를 검증하거나 데모 날짜를 고르는 데 쓴다.
"""

from fastapi import APIRouter

from ..data_generator.campaigns import GOOGLE_CAMPAIGNS, META_CAMPAIGNS
from ..data_generator.scenarios import GOOGLE_SCENARIOS, META_DEFECTS, META_SCENARIOS, Scenario

router = APIRouter(prefix="/mock", tags=["mock-meta"])


def _describe(s: Scenario, names: dict[str, str]) -> dict:
    return {
        "id": s.id,
        "title": s.title,
        "description": s.description,
        "start": s.start.isoformat(),
        "end": s.end.isoformat(),
        "ramp": s.ramp,
        "campaigns": ([{"id": cid, "name": names[cid]} for cid in s.campaign_ids]
                      if s.campaign_ids else "ALL"),
        "multipliers": {k: getattr(s, k) for k in ("spend", "cpm", "ctr", "cvr", "aov")
                        if getattr(s, k) != 1.0},
        "expected_anomalies": list(s.expected_anomalies),
    }


@router.get("/scenarios", summary="심어 둔 성과 변화 시나리오 목록 (Mock 전용)")
def list_scenarios() -> dict:
    names = {c.id: c.name for c in GOOGLE_CAMPAIGNS + META_CAMPAIGNS}
    return {
        "google_ads": [_describe(s, names) for s in GOOGLE_SCENARIOS],
        "meta_ads": [_describe(s, names) for s in META_SCENARIOS],
        "store": [{"id": "S1_promo_black_friday", "description": "11/20~11/30 주문 수 ×1.35, 전 상품 10% 할인"}],
        # 성과 변화가 아니라 응답 데이터 자체가 틀린 경우 (정합성 검증·격리 대상)
        "data_defects": [{"id": d.id, "title": d.title, "description": d.description, "source": "meta_ads",
                          "date": d.date.isoformat(), "campaign": {"id": d.campaign_id, "name": names[d.campaign_id]},
                          "rule": f"{d.field} = {d.base_field} × {d.factor}", "expected_rule": d.expected_rule}
                         for d in META_DEFECTS],
    }
