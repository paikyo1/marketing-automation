"""n8n에 Credential과 워크플로우를 등록한다 (CLI import).

사용: 저장소 루트에서
    .\\.venv\\Scripts\\python.exe scripts\\n8n_setup.py              # Credential + 워크플로우
    .\\.venv\\Scripts\\python.exe scripts\\n8n_setup.py --workflows  # 워크플로우만

- Credential 비밀값은 .env에서 읽어 '임시 파일'로만 만들고, 컨테이너에 import한 뒤 양쪽 모두 즉시 삭제한다.
  (n8n은 import한 Credential을 N8N_ENCRYPTION_KEY로 암호화해 n8n DB에 저장한다)
- 하위 워크플로우·Error Workflow·Schedule·Webhook 워크플로우는 import 후 자동으로 게시(publish)한다.
- Webhook·Schedule 트리거는 n8n 서버가 시작할 때 등록되므로, 게시 후 n8n을 재시작한다 (--no-restart로 생략).
- Credential ID를 고정해 두어 워크플로우 JSON이 같은 ID를 참조할 수 있게 한다.
- 같은 ID로 다시 import하면 덮어쓴다(멱등). 비밀번호를 바꿨다면 다시 실행하면 된다.

UI에서 직접 만드는 방법은 docs/n8n_guide.md 참고.
"""

import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "n8n" / "workflows"

# 워크플로우 JSON이 참조하는 고정 ID / 이름
CRED_MOCK_API = {"id": "mockApiKey000001", "name": "Mock API Key"}
CRED_PG_ETL = {"id": "pgMarketingEtl01", "name": "Postgres marketing (ETL)"}
CRED_META = {"id": "mockMetaToken001", "name": "Mock Meta Token"}
CRED_GOOGLE = {"id": "googleSheetsSA001", "name": "Google Sheets (Service Account)"}
CRED_REPORT_WEBHOOK = {"id": "reportWebhook001", "name": "Report Webhook Token"}
# Google 서비스 계정 키(JSON) 위치. secrets/는 .gitignore에 있다. 파일이 없으면 이 Credential은 만들지 않는다
DEFAULT_GOOGLE_KEY_FILE = "secrets/google-service-account.json"

# import 후 게시(publish)해야 동작하는 트리거
#   executeWorkflowTrigger: 다른 워크플로우가 호출하는 하위 워크플로우 (게시된 버전만 호출됨)
#   errorTrigger          : Error Workflow (게시된 버전만 실행됨)
#   scheduleTrigger       : 정해진 시각에 자동 실행 (게시해야 스케줄이 등록됨)
PUBLISH_TRIGGERS = {f"n8n-nodes-base.{t}"
                    for t in ("executeWorkflowTrigger", "errorTrigger", "scheduleTrigger", "webhook")}


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    # MSYS_NO_PATHCONV: Git Bash에서 실행돼도 컨테이너 경로(/tmp/...)가 Windows 경로로 바뀌지 않게
    env = {**os.environ, "MSYS_NO_PATHCONV": "1"}
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, env=env, check=check,
                          capture_output=True, text=True, encoding="utf-8")


def import_file(local: Path, container_path: str, command: str) -> str:
    run("cp", str(local), f"n8n:{container_path}")
    try:
        result = run("exec", "-T", "n8n", "n8n", command, f"--input={container_path}")
        return (result.stdout + result.stderr).strip().splitlines()[-1]
    finally:
        run("exec", "-T", "-u", "root", "n8n", "rm", "-f", container_path, check=False)


def google_credential(env: dict) -> dict | None:
    """서비스 계정 키 파일 → n8n 'Google Service Account API'(googleApi) Credential.

    키 파일에는 private_key가 들어 있다. 필요한 두 값(client_email, private_key)만 꺼내 쓰고 출력하지 않는다.
    """
    path = ROOT / (env.get("GOOGLE_SERVICE_ACCOUNT_KEY_FILE") or DEFAULT_GOOGLE_KEY_FILE)
    if not path.is_file():
        return None
    key = json.loads(path.read_text(encoding="utf-8"))
    if key.get("type") != "service_account" or not key.get("client_email") or not key.get("private_key"):
        raise SystemExit(f"{path.name}은 서비스 계정 키 JSON이 아닙니다 (type=service_account, client_email, private_key 필요)")
    return {**CRED_GOOGLE, "type": "googleApi",
            "data": {"region": "global", "email": key["client_email"], "privateKey": key["private_key"]}}


def report_webhook_credential(env: dict) -> dict:
    """WF4 Webhook(리포트 요청)이 요구하는 헤더 X-Report-Token의 기대값.

    .env에 REPORT_WEBHOOK_TOKEN이 없으면 아무도 모르는 난수로 등록한다 → Webhook은 게시되지만 모든 요청이 403.
    (인증 없는 Webhook을 열어 두지 않기 위해서. 토큰을 .env에 넣고 다시 실행하면 같은 ID로 덮어쓴다)
    """
    token = env.get("REPORT_WEBHOOK_TOKEN")
    if not token:
        print("REPORT_WEBHOOK_TOKEN 없음 → 리포트 요청 Webhook은 잠긴 상태로 등록 (모든 요청 403)")
    return {**CRED_REPORT_WEBHOOK, "type": "httpHeaderAuth",
            "data": {"name": "X-Report-Token", "value": token or secrets.token_urlsafe(32)}}


def setup_credentials(env: dict) -> None:
    credentials = [
        {
            **CRED_MOCK_API,
            "type": "httpHeaderAuth",
            "data": {"name": "X-API-Key", "value": env["MOCK_API_KEY"]},
        },
        {
            # Meta형 API: Authorization: Bearer <토큰> 헤더를 붙여 주는 Credential 타입
            **CRED_META,
            "type": "httpBearerAuth",
            "data": {"token": env["MOCK_META_ACCESS_TOKEN"]},
        },
        {
            **CRED_PG_ETL,
            "type": "postgres",
            "data": {
                "host": "postgres",          # 컨테이너 네트워크의 서비스 이름
                "port": 5432,                # 컨테이너 내부 포트
                "database": "marketing",
                "user": "marketing_etl",
                "password": env["MARKETING_ETL_PASSWORD"],
                "ssl": "disable",            # 같은 Docker 네트워크 안의 통신
            },
        },
    ]
    google = google_credential(env)
    if google:
        print("Google 서비스 계정 Credential 포함:", google["data"]["email"])
    else:
        # n8n 3.x는 '존재하지 않는 Credential을 참조하는 노드'가 있으면 실행되지 않는 노드여도 게시를 거부한다.
        # 그래서 키 파일이 없으면 같은 ID로 '빈' Credential을 만들어 둔다 (인증 정보 없음 → 쓰려 하면 인증 실패).
        # WF3의 'Sheets 사용?'이 GOOGLE_SHEETS_ENABLED=false면 Sheets 노드를 실행하지 않는다.
        # 키 파일을 넣고 이 스크립트를 다시 실행하면 같은 ID로 덮어쓴다.
        google = {**CRED_GOOGLE, "name": CRED_GOOGLE["name"] + " - 미설정", "type": "googleApi",
                  "data": {"region": "global", "email": "", "privateKey": ""}}
        print("Google 서비스 계정 키 파일 없음 → 빈 Sheets Credential(미설정)만 등록 (리포트는 CSV만)")
    credentials.append(google)
    credentials.append(report_webhook_credential(env))
    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(credentials, f, ensure_ascii=False)
        print("credentials:", import_file(Path(tmp), "/tmp/n8n-credentials.json", "import:credentials"))
    finally:
        os.remove(tmp)


# 실행 중인 n8n 서버는 Webhook·Schedule 트리거를 '시작할 때' 등록한다.
# CLI로 게시(publish:workflow)하면 DB만 바뀌므로 서버를 재시작해야 새 Webhook 경로가 열린다 (troubleshooting #35)
STARTUP_TRIGGERS = {"n8n-nodes-base.webhook", "n8n-nodes-base.scheduleTrigger"}
N8N_URL = "http://127.0.0.1:5678"


def webhook_status(method: str, path: str) -> int:
    req = urllib.request.Request(f"{N8N_URL}/webhook/{path}", method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except OSError:
        return 0


def restart_n8n(webhooks: list[tuple[str, str]], timeout: int = 120) -> None:
    """n8n을 재시작하고, 게시한 Webhook 경로가 등록될 때까지(404가 아닐 때까지) 기다린다.

    healthz는 Webhook 등록보다 먼저 200을 준다. 그래서 인증 없이 Webhook을 불러 401/403 등이 나오면 등록된 것으로 본다.
    """
    print("n8n 재시작 (Webhook·Schedule 트리거 등록)")
    run("restart", "n8n")
    deadline = time.monotonic() + timeout
    pending = list(webhooks)
    while time.monotonic() < deadline:
        if webhook_status("GET", "") != 0:
            pending = [w for w in pending if webhook_status(*w) in (0, 404)]
            if not pending:
                print("  n8n 준비 완료" + (f" (Webhook {len(webhooks)}개 등록)" if webhooks else ""))
                return
        time.sleep(2)
    print(f"  경고: {timeout}초 안에 등록되지 않은 Webhook: {pending}", file=sys.stderr)


def setup_workflows(restart: bool = True) -> None:
    to_publish = []
    webhooks: list[tuple[str, str]] = []
    needs_restart = False
    for wf in sorted(WORKFLOW_DIR.glob("*.json")):
        print(f"workflow {wf.name}:", import_file(wf, f"/tmp/{wf.name}", "import:workflow"))
        data = json.loads(wf.read_text(encoding="utf-8"))
        # n8n 2.x+ : 하위 워크플로우·Error Workflow·스케줄은 '게시(publish)'된 버전만 실행된다
        # (초안만 있으면 "Workflow is not active"). import는 게시 상태를 풀어 두므로 매번 다시 게시한다
        if any(n["type"] in PUBLISH_TRIGGERS for n in data["nodes"]):
            calls_others = any(n["type"] == "n8n-nodes-base.executeWorkflow" for n in data["nodes"])
            to_publish.append((calls_others, data["id"]))
        needs_restart |= any(n["type"] in STARTUP_TRIGGERS for n in data["nodes"])
        webhooks += [(n["parameters"].get("httpMethod", "GET"), n["parameters"]["path"])
                     for n in data["nodes"] if n["type"] == "n8n-nodes-base.webhook"]

    # 다른 워크플로우를 호출하는 워크플로우(WF0)는 호출 대상이 모두 게시된 뒤에만 게시할 수 있다
    for _, wf_id in sorted(to_publish):
        result = run("exec", "-T", "n8n", "n8n", "publish:workflow", f"--id={wf_id}", check=False)
        last = (result.stdout + result.stderr).strip().splitlines()[-1]
        print(f"  publish {wf_id}:", "ok" if result.returncode == 0 else f"실패 - {last}")

    if needs_restart and restart:
        restart_n8n(webhooks)
    elif needs_restart:
        print("주의: --no-restart → n8n을 재시작하기 전까지 Webhook·Schedule 변경이 반영되지 않습니다")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workflows", action="store_true", help="워크플로우만 import")
    parser.add_argument("--no-restart", action="store_true", help="게시 후 n8n을 재시작하지 않는다")
    args = parser.parse_args()

    env = dotenv_values(ROOT / ".env")
    missing = [k for k in ("MOCK_API_KEY", "MOCK_META_ACCESS_TOKEN", "MARKETING_ETL_PASSWORD") if not env.get(k)]
    if missing:
        print(f".env에 {missing} 값이 없습니다", file=sys.stderr)
        return 1

    if not args.workflows:
        setup_credentials(env)
    setup_workflows(restart=not args.no_restart)
    return 0


if __name__ == "__main__":
    sys.exit(main())
