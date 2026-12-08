"""n8n E2E 테스트 공통: 테스트용 사본 워크플로우를 import해 CLI로 실행한다.

- 운영 워크플로우는 건드리지 않는다. run_date_override를 고정한 사본을 다른 ID로 import한다
  (n8n CLI의 execute는 입력값을 받을 수 없기 때문).
- 사본에서는 Manual Trigger 외의 트리거(Execute Workflow Trigger, Schedule)를 지운다.
  트리거가 여럿이면 CLI가 Manual이 아닌 트리거에서 시작할 수 있다.
- n8n 서버가 이미 Task Broker 포트(5679)를 쓰고 있어 CLI 실행에는 다른 포트를 지정한다.
- 사본이 호출하는 하위 워크플로우는 '게시된 운영 버전'이다 (scripts/n8n_setup.py로 최신화).
"""

import json
import os
import subprocess
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / "n8n" / "workflows"
MOCK = "http://127.0.0.1:8000"
EXTRA_TRIGGERS = {"n8n-nodes-base.executeWorkflowTrigger", "n8n-nodes-base.scheduleTrigger"}


def compose(*args: str, timeout: int = 300) -> subprocess.CompletedProcess:
    env = {**os.environ, "MSYS_NO_PATHCONV": "1"}
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, env=env, capture_output=True,
                          text=True, encoding="utf-8", timeout=timeout)


def n8n_running() -> bool:
    return compose("exec", "-T", "n8n", "true").returncode == 0


def import_copy(filename: str, test_id: str, run_date: str, patch=None) -> None:
    """patch: 사본을 import하기 전에 고칠 함수 (예: 장애 재현을 위해 노드 URL 변경). 원본 파일은 바뀌지 않는다."""
    wf = json.loads((WORKFLOWS / filename).read_text(encoding="utf-8"))
    wf["id"], wf["name"] = test_id, f"[E2E 테스트용] {wf['name']} (자동 생성, 수정 금지)"
    removed = {n["name"] for n in wf["nodes"] if n["type"] in EXTRA_TRIGGERS}
    wf["nodes"] = [n for n in wf["nodes"] if n["name"] not in removed]
    for name in removed:
        wf["connections"].pop(name, None)
    params = next(n for n in wf["nodes"] if n["name"] == "실행 파라미터")
    params["parameters"]["assignments"]["assignments"][0]["value"] = run_date
    if patch:
        patch(wf)

    fd, tmp = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(wf, f, ensure_ascii=False)
    try:
        assert compose("cp", tmp, f"n8n:/tmp/{test_id}.json").returncode == 0
        result = compose("exec", "-T", "n8n", "n8n", "import:workflow", f"--input=/tmp/{test_id}.json")
        assert "Successfully imported" in result.stdout + result.stderr, result.stderr
    finally:
        os.remove(tmp)


def execute(test_id: str) -> dict:
    result = compose("exec", "-T", "-e", "N8N_RUNNERS_BROKER_PORT=5690", "n8n",
                     "n8n", "execute", f"--id={test_id}", "--rawOutput")
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    # 출력 앞뒤에 로그(오류 JSON 조각 포함)가 섞일 수 있어, 줄 맨 앞의 '{'부터 읽어 실행 결과 객체를 찾는다
    out, decoder = result.stdout, json.JSONDecoder()
    for start in [0] + [i + 1 for i, ch in enumerate(out) if ch == "\n"]:
        if out.startswith("{", start):
            try:
                obj = decoder.raw_decode(out[start:])[0]
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and "data" in obj and "status" in obj:
                return obj
    raise AssertionError("n8n execute 출력에서 실행 결과를 찾지 못했습니다: " + out[-1000:])


def run_data(execution: dict) -> dict:
    return execution["data"]["resultData"]["runData"]


def node_output(execution: dict, node: str) -> list[dict]:
    return [item["json"] for item in run_data(execution)[node][0]["data"]["main"][0]]


def mock(method: str, path: str, body: dict | None = None, headers: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(MOCK + path, method=method, data=data,
                                 headers={**({"Content-Type": "application/json"} if data else {}), **(headers or {})})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


def report_csv_only(wf: dict) -> None:
    """WF0 사본 patch: '리포트 갱신'(WF3 호출)에 csv_only=true를 넘긴다 → 테스트가 실제 Google 시트로 보내지 않는다.

    WF0 사본이 부르는 WF3는 게시된 운영 버전이라, 사본 쪽에서 입력값으로 끄는 수밖에 없다 (Phase 9에서 추가한 입력).
    """
    node = next(n for n in wf["nodes"] if n["name"] == "리포트 갱신")
    inputs = node["parameters"]["workflowInputs"]
    inputs["value"]["csv_only"] = "={{ true }}"
    if not any(s["id"] == "csv_only" for s in inputs["schema"]):
        inputs["schema"].append({**inputs["schema"][0], "id": "csv_only", "displayName": "csv_only",
                                 "type": "boolean"})
