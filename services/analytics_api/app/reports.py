"""리포트 CSV 저장 (Google Sheets를 쓰지 않을 때의 대체 경로, Phase 8).

n8n이 SQL(mart.report_sheets)로 만든 시트 행을 보내면 시트별 CSV 파일 1개에 '덮어쓰기(upsert)'한다.
Google Sheets 노드의 "Append or Update Row"와 같은 규칙을 따른다.
- 키 열(row_key)이 같은 행은 새 값으로 바꾸고, 없던 키는 추가한다 → 같은 날짜를 다시 돌려도 행이 늘지 않는다
- 기존 파일에 없던 열이 오면 오른쪽 끝에 추가한다 (Sheets 노드의 insertInNewColumn과 같음)
- 이번 요청에 없는 키의 행은 그대로 둔다 (최근 N일만 다시 쓰고 그 이전 날짜는 보존)

파일은 UTF-8 BOM(utf-8-sig)으로 쓴다. BOM이 없으면 한국어 Windows의 Excel이 CP949로 읽어 한글이 깨진다.
쓰기는 임시 파일 → os.replace(원자적 교체)로 한다. 쓰는 도중 실패해도 기존 파일은 온전하다.
"""

import csv
import os
import tempfile
import threading
from pathlib import Path

from .schemas import SHEET_FILES, ReportUpsertRequest, ReportUpsertResult

_locks = {name: threading.Lock() for name in SHEET_FILES}   # 같은 파일을 동시에 쓰지 않도록 시트별 잠금


def output_dir() -> Path:
    return Path(os.getenv("REPORT_OUTPUT_DIR", "/srv/output/reports"))


def _cell(value) -> str:
    """JSON 값 → CSV 문자열. None은 빈칸(=값 없음, 0과 다르다), 3439763.0 같은 정수형 실수는 정수로."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def upsert_csv(req: ReportUpsertRequest) -> ReportUpsertResult:
    path = output_dir() / SHEET_FILES[req.sheet]
    path.parent.mkdir(parents=True, exist_ok=True)
    with _locks[req.sheet]:
        columns: list[str] = []
        existing: dict[str, dict[str, str]] = {}
        if path.exists():
            with path.open(encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                columns = list(reader.fieldnames or [])
                for row in reader:
                    existing[row[req.key_column]] = row
        for col in req.columns:                      # 기존 열 순서를 유지하고 새 열만 뒤에 붙인다
            if col not in columns:
                columns.append(col)

        inserted = updated = 0
        for row in req.rows:
            key = _cell(row[req.key_column])
            if key in existing:
                updated += 1
            else:
                inserted += 1
            existing[key] = {col: _cell(row.get(col)) for col in req.columns}

        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
                writer.writeheader()
                for key in sorted(existing):          # 키(날짜로 시작) 순으로 정렬해 사람이 읽기 쉽게
                    writer.writerow(existing[key])
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    return ReportUpsertResult(sheet=req.sheet, file=path.name, inserted=inserted, updated=updated,
                              total_rows=len(existing))
