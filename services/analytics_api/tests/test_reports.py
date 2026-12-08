"""리포트 CSV upsert 단위 테스트 (파일은 임시 폴더에만 쓴다)."""

import csv

import pytest

URL = "/v1/reports/csv"
COLUMNS = ["row_key", "stat_date", "channel", "cost", "roas"]


def body(rows, sheet="Channel Performance", columns=COLUMNS, **extra):
    return {"sheet": sheet, "key_column": "row_key", "columns": columns, "row_count": len(rows), "rows": rows, **extra}


def row(date, channel, cost, roas):
    return {"row_key": f"{date}|{channel}", "stat_date": date, "channel": channel, "cost": cost, "roas": roas}


@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setenv("REPORT_OUTPUT_DIR", str(tmp_path))
    return tmp_path


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def test_first_write_creates_file_with_bom_and_order(client, out):
    rows = [row("2026-11-10", "meta_ads", 1070008.0, 2.445), row("2026-11-09", "google_ads", 2763961.0, None)]
    res = client.post(URL, json=body(rows)).json()

    assert res == {"sheet": "Channel Performance", "file": "channel_performance.csv",
                   "inserted": 2, "updated": 0, "total_rows": 2}
    path = out / "channel_performance.csv"
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")          # Excel이 UTF-8로 읽게 하는 BOM
    data = read(path)
    assert data[0] == COLUMNS                                      # 열 순서 = 요청 순서
    assert [r[0] for r in data[1:]] == ["2026-11-09|google_ads", "2026-11-10|meta_ads"]   # 키 순 정렬
    assert data[1] == ["2026-11-09|google_ads", "2026-11-09", "google_ads", "2763961", ""]  # 정수형 실수, NULL=빈칸


def test_rerun_updates_instead_of_appending(client, out):
    client.post(URL, json=body([row("2026-11-10", "meta_ads", 100.0, 1.0)]))
    res = client.post(URL, json=body([row("2026-11-10", "meta_ads", 250.5, 1.2)])).json()

    assert (res["inserted"], res["updated"], res["total_rows"]) == (0, 1, 1)
    assert read(out / "channel_performance.csv")[1][3:] == ["250.5", "1.2"]


def test_rows_outside_request_are_kept(client, out):
    client.post(URL, json=body([row("2026-11-01", "email", None, None), row("2026-11-10", "email", None, None)]))
    res = client.post(URL, json=body([row("2026-11-10", "email", 1.0, None)])).json()
    assert res["total_rows"] == 2
    assert [r[0] for r in read(out / "channel_performance.csv")[1:]] == ["2026-11-01|email", "2026-11-10|email"]


def test_new_column_is_appended_at_the_end(client, out):
    client.post(URL, json=body([row("2026-11-09", "meta_ads", 1.0, 1.0)]))
    cols = ["row_key", "stat_date", "channel", "cpm", "cost", "roas"]          # cpm이 새로 생김 (중간 위치)
    new = {**row("2026-11-10", "meta_ads", 2.0, 2.0), "cpm": 7000}
    client.post(URL, json=body([new], columns=cols))

    data = read(out / "channel_performance.csv")
    assert data[0] == COLUMNS + ["cpm"]                                         # 기존 순서 유지 + 끝에 추가
    assert data[1][-1] == "" and data[2][-1] == "7000"


def test_each_sheet_has_its_own_file_and_no_temp_left(client, out):
    summary = {"row_key": "2026-11-10", "stat_date": "2026-11-10", "total_cost": 1.0}
    client.post(URL, json=body([summary], sheet="Daily Summary", columns=["row_key", "stat_date", "total_cost"]))
    client.post(URL, json=body([row("2026-11-10", "email", None, None)]))
    assert sorted(p.name for p in out.iterdir()) == ["channel_performance.csv", "daily_summary.csv"]


@pytest.mark.parametrize("patch, msg", [
    ({"sheet": "../../etc/passwd"}, "sheet"),                                    # 허용 목록 밖 → 경로 조작 불가
    ({"columns": ["row_key", "Bad Col"]}, "columns"),
    ({"columns": ["row_key"] + [f"c{i}" for i in range(26)]}, "columns"),          # 27열 > Sheets 한도 26
    ({"rows": [{"row_key": "a", "secret": 1}]}, "columns에 없는 열"),
    ({"rows": [{"row_key": "a"}, {"row_key": "a"}]}, "같은 키"),
    ({"rows": [{"row_key": ""}]}, "비어 있습니다"),
    ({"row_count": 5}, "row_count"),
    ({"key_column": "missing_col"}, "key_column"),
])
def test_invalid_requests_rejected(client, out, patch, msg):
    req = body([row("2026-11-10", "email", None, None)])
    if "rows" in patch:
        req["row_count"] = len(patch["rows"])
    req.update(patch)
    res = client.post(URL, json=req)
    assert res.status_code == 422 and msg in res.text
    assert list(out.iterdir()) == []                                              # 아무 파일도 쓰지 않음
