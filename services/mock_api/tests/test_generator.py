"""데이터 생성기 테스트: 결정성, 데이터 불변 조건, 시나리오(정답지)가 실제로 데이터에 반영되는지."""

from datetime import date, timedelta

import pytest

from app.data_generator.campaigns import DATA_START_DATE
from app.data_generator.generator import generate_google_ads

END = date(2026, 12, 7)


@pytest.fixture(scope="module")
def rows():
    return generate_google_ads(DATA_START_DATE, END, seed=42)


def kpi(rs, days=1):
    spend = sum(r.cost_krw for r in rs)
    clicks = sum(r.clicks for r in rs)
    conv = sum(r.conversions for r in rs)
    value = sum(r.conversions_value for r in rs)
    return {
        "spend": spend / days,
        "roas": value / spend if spend else None,
        "cvr": conv / clicks if clicks else None,
        "cpa": spend / conv if conv else None,
    }


def change(rows, campaign_id, d, metric):
    """평가일 vs 평가일을 제외한 직전 7일 변화율 (Phase 4 규칙과 같은 방식)."""
    cur = kpi([r for r in rows if r.campaign.id == campaign_id and r.date == d])
    base = kpi([r for r in rows if r.campaign.id == campaign_id and d - timedelta(7) <= r.date < d], days=7)
    return cur[metric] / base[metric] - 1


def test_at_least_90_days(rows):
    assert len({r.date for r in rows}) >= 90


def test_deterministic_for_same_seed(rows):
    assert generate_google_ads(DATA_START_DATE, END, seed=42) == rows


def test_different_seed_gives_different_data(rows):
    assert generate_google_ads(DATA_START_DATE, END, seed=7) != rows


def test_invariants(rows):
    for r in rows:
        assert r.impressions >= 0 and r.clicks >= 0 and r.cost_krw >= 0
        assert r.clicks <= r.impressions
        assert r.conversions >= 0 and r.conversions_value >= 0
        assert r.campaign.is_active(r.date)


def test_unique_date_campaign(rows):
    keys = [(r.date, r.campaign.id) for r in rows]
    assert len(keys) == len(set(keys))


def test_campaign_lifecycle(rows):
    promo_dates = {r.date for r in rows if r.campaign.id == "21000000008"}
    assert min(promo_dates) == date(2026, 11, 20) and max(promo_dates) == date(2026, 11, 30)
    test_dates = {r.date for r in rows if r.campaign.id == "21000000007"}
    assert min(test_dates) == date(2026, 10, 15)


def test_low_volume_campaign_has_zero_conversion_days(rows):
    zero_days = [r for r in rows if r.campaign.id == "21000000006" and r.conversions == 0]
    assert len(zero_days) > 10


# --- 시나리오(정답지) ---------------------------------------------------------

def test_s2_bid_spike_triggers_rules(rows):
    d = date(2026, 11, 10)
    assert change(rows, "21000000002", d, "spend") >= 0.5
    assert change(rows, "21000000002", d, "roas") <= -0.3
    assert change(rows, "21000000002", d, "cpa") >= 0.3


def test_s3_cvr_drop_triggers_rules(rows):
    d = date(2026, 10, 14)
    assert change(rows, "21000000003", d, "cvr") <= -0.2
    assert change(rows, "21000000003", d, "roas") <= -0.3
    assert change(rows, "21000000003", d, "cpa") >= 0.3


def test_s5_paused_day_is_zero_row_not_missing(rows):
    day = [r for r in rows if r.campaign.id == "21000000006" and r.date == date(2026, 11, 15)]
    assert len(day) == 1  # 행은 존재한다 (누락 아님)
    assert (day[0].cost_krw, day[0].impressions, day[0].clicks) == (0, 0, 0)


def test_s4_ctr_fatigue_is_gradual(rows):
    def ctr(d0, d1):
        rs = [r for r in rows if r.campaign.id == "21000000004" and d0 <= r.date <= d1]
        return sum(r.clicks for r in rs) / sum(r.impressions for r in rs)
    before = ctr(date(2026, 10, 1), date(2026, 10, 19))
    after = ctr(date(2026, 11, 20), date(2026, 12, 7))
    assert after / before < 0.7
