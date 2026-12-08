"""n8n에 Credential과 워크플로우를 등록한다 (CLI import).

사용: 저장소 루트에서
    .\\.venv\\Scripts\\python.exe scripts\\n8n_setup.py              # Credential + 워크플로우
    .\\.venv\\Scripts\\python.exe scripts\\n8n_setup.py --workflows  # 워크플로우만

- Credential 비밀값은 .env에서 읽어 '임시 파일'로만 만들고, 컨테이너에 import한 뒤 양쪽 모두 즉시 삭제한다.
  (n8n은 import한 Credential을 N8N_ENCRYPTION_KEY로 암호화해 n8n DB에 저장한다)
- 하위 워크플로우·Error Workflow·Schedule 워크플로우는 import 후 자동으로 게시(publish)한다.
- Credential ID를 고정해 두어 워크플로우 JSON이 같은 ID를 참조할 수 있게 한다.
- 같은 ID로 다시 import하면 덮어쓴다(멱등). 비밀번호를 바꿨다면 다시 실행하면 된다.

UI에서 직접 만드는 방법은 docs/n8n_guide.md 참고.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "n8n" / "workflows"

# 워크플로우 JSON이 참조하는 고정 ID / 이름
CRED_MOCK_API = {"id": "mockApiKey000001", "name": "Mock API Key"}
CRED_PG_ETL = {"id": "pgMarketingEtl01", "name": "Postgres marketing (ETL)"}
CRED_META = {"id": "mockMetaToken001", "name": "Mock Meta Token"}

# import 후 게시(publish)해야 동작하는 트리거
#   executeWorkflowTrigger: 다른 워크플로우가 호출하는 하위 워크플로우 (게시된 버전만 호출됨)
#   errorTrigger          : Error Workflow (게시된 버전만 실행됨)
#   scheduleTrigger       : 정해진 시각에 자동 실행 (게시해야 스케줄이 등록됨)
PUBLISH_TRIGGERS = {f"n8n-nodes-base.{t}" for t in ("executeWorkflowTrigger", "errorTrigger", "scheduleTrigger")}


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
    fd, tmp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(credentials, f, ensure_ascii=False)
        print("credentials:", import_file(Path(tmp), "/tmp/n8n-credentials.json", "import:credentials"))
    finally:
        os.remove(tmp)


def setup_workflows() -> None:
    to_publish = []
    for wf in sorted(WORKFLOW_DIR.glob("*.json")):
        print(f"workflow {wf.name}:", import_file(wf, f"/tmp/{wf.name}", "import:workflow"))
        data = json.loads(wf.read_text(encoding="utf-8"))
        # n8n 2.x+ : 하위 워크플로우·Error Workflow·스케줄은 '게시(publish)'된 버전만 실행된다
        # (초안만 있으면 "Workflow is not active"). import는 게시 상태를 풀어 두므로 매번 다시 게시한다
        if any(n["type"] in PUBLISH_TRIGGERS for n in data["nodes"]):
            calls_others = any(n["type"] == "n8n-nodes-base.executeWorkflow" for n in data["nodes"])
            to_publish.append((calls_others, data["id"]))

    # 다른 워크플로우를 호출하는 워크플로우(WF0)는 호출 대상이 모두 게시된 뒤에만 게시할 수 있다
    for _, wf_id in sorted(to_publish):
        result = run("exec", "-T", "n8n", "n8n", "publish:workflow", f"--id={wf_id}", check=False)
        last = (result.stdout + result.stderr).strip().splitlines()[-1]
        print(f"  publish {wf_id}:", "ok" if result.returncode == 0 else f"실패 - {last}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workflows", action="store_true", help="워크플로우만 import")
    args = parser.parse_args()

    env = dotenv_values(ROOT / ".env")
    missing = [k for k in ("MOCK_API_KEY", "MOCK_META_ACCESS_TOKEN", "MARKETING_ETL_PASSWORD") if not env.get(k)]
    if missing:
        print(f".env에 {missing} 값이 없습니다", file=sys.stderr)
        return 1

    if not args.workflows:
        setup_credentials(env)
    setup_workflows()
    return 0


if __name__ == "__main__":
    sys.exit(main())
