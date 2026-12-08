"""Phase 6: 데이터 결함 시나리오(S7) — 응답 값만 틀리고 생성기 값은 그대로."""

from tests.test_phase5_sources import walk_meta

DEFECT_DAY = {"since": "2026-11-11", "until": "2026-11-13"}


def test_s7_clicks_exceed_impressions_only_on_defect_row(client, meta_auth):
    rows = [r for p in walk_meta(client, meta_auth, **DEFECT_DAY, limit=100) for r in p["data"]]
    bad = [r for r in rows if int(r["clicks"]) > int(r["impressions"])]
    assert [(r["date_start"], r["campaign_id"]) for r in bad] == [("2026-11-12", "120200000000004")]
    # link_click(actions)은 생성기 값 그대로라 clicks와 어긋난다 → 응답 내부도 모순
    link = next(a["value"] for a in bad[0]["actions"] if a["action_type"] == "link_click")
    assert int(link) < int(bad[0]["clicks"])


def test_s7_listed_in_scenarios(client):
    defects = client.get("/mock/scenarios").json()["data_defects"]
    assert defects[0]["id"] == "S7_meta_clicks_over_impressions"
    assert defects[0]["expected_rule"] == "clicks_gt_impressions"
