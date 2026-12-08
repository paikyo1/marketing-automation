"""데모 데이터 채우기 (Phase 9 MCP 데모용): 운영 워크플로우 사본으로 기간 전체를 수집하고 이상 감지를 돌린다.

    .venv/Scripts/python.exe scripts/seed_demo_data.py                      # 기본: 2026-09-01 ~ 2026-12-07
    .venv/Scripts/python.exe scripts/seed_demo_data.py --detect 2026-11-05  # 이상 감지 날짜 지정

- WF1(Google/Meta/자사몰)을 31일 창으로 나눠 실행 → raw/core/mart 적재 (멱등, 몇 번 돌려도 같은 결과)
- WF2(이상 감지·알림)를 지정한 날짜마다 실행 → Slack은 .env의 SLACK_WEBHOOK_URL(기본 mock 수신기),
  AI 요약은 LLM_ENABLED가 꺼져 있으면 템플릿 (과금 없음). 실제 Slack/LLM을 켜 둔 상태라면 실행 전에 확인할 것.
- WF3(리포트)·Google Sheets는 호출하지 않는다.
- E2E 테스트와 같은 사본 ID를 재사용한다 (n8n CLI는 워크플로우를 지울 수 없어 초안이 늘어나지 않게).
"""

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from n8n_cli import execute, import_copy, mock, n8n_running  # noqa: E402

WF1 = {"google_ads": "wf1_ingest_google_ads.json",
       "meta_ads": "wf1_ingest_meta_ads.json",
       "store_orders": "wf1_ingest_store_orders.json"}
WF1_ID, WF2_ID = "WF1E2ETest000001", "WF2E2ETest000001"
# mock 데이터에 심어 둔 시나리오 날짜 (services/mock_api/app/data_generator/scenarios.py)
DEFAULT_DETECT = ["2026-10-14", "2026-11-05", "2026-11-10"]


def window_days(days: int):
    def patch(wf):
        params = next(n for n in wf["nodes"] if n["name"] == "실행 파라미터")
        for a in params["parameters"]["assignments"]["assignments"]:
            if a["name"] == "window_days":
                a["value"] = days
    return patch


def chunks(start: dt.date, end: dt.date, size: int):
    """end부터 거꾸로 size일씩 자른 (run_date, days) 목록. run_date = 창의 마지막 날."""
    out, cur = [], end
    while cur >= start:
        days = min(size, (cur - start).days + 1)
        out.append((cur, days))
        cur -= dt.timedelta(days=days)
    return list(reversed(out))


def status_of(execution: dict) -> str:
    return execution.get("status") or ("error" if execution["data"]["resultData"].get("error") else "success")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default="2026-09-01")
    ap.add_argument("--end", default="2026-12-07")
    ap.add_argument("--detect", nargs="*", default=DEFAULT_DETECT, help="이상 감지를 돌릴 날짜들")
    args = ap.parse_args()

    if not n8n_running():
        print("n8n 컨테이너가 떠 있지 않습니다: docker compose up -d --build --wait", file=sys.stderr)
        return 1
    mock("DELETE", "/mock/faults")  # 남아 있는 장애 재현 설정이 있으면 수집이 실패한다

    failed = 0
    start, end = dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end)
    for source, filename in WF1.items():
        for run_date, days in chunks(start, end, 31):
            import_copy(filename, WF1_ID, run_date.isoformat(), patch=window_days(days))
            st = status_of(execute(WF1_ID))
            failed += st != "success"
            print(f"WF1 {source:<12} {run_date - dt.timedelta(days=days - 1)} ~ {run_date}: {st}", flush=True)

    for d in args.detect:
        import_copy("wf2_detect_alert.json", WF2_ID, d)
        st = status_of(execute(WF2_ID))
        failed += st != "success"
        print(f"WF2 이상 감지 {d}: {st}", flush=True)

    print("완료" if not failed else f"실패 {failed}건 — n8n 실행 기록을 확인하세요")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
