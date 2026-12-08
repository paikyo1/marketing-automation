"""Codex CLI 공급자: ChatGPT(Codex) 구독 로그인으로 `codex exec`를 실행한다.

API를 직접 부르는 두 공급자와 무엇이 다른가
| 항목         | openai / anthropic (SDK)          | codex (CLI 하위 프로세스)                          |
|--------------|-----------------------------------|----------------------------------------------------|
| 인증         | API Key (사용량만큼 과금)         | `codex login`이 만든 auth.json (구독 한도에서 차감) |
| 호출         | HTTP 요청 1번                     | 에이전트 프로세스를 띄워 한 턴 실행                |
| 응답 형식    | json_schema 파라미터              | --output-schema <파일>                             |
| 결과         | 응답 객체                         | -o <파일>(마지막 메시지) + --json 이벤트(JSONL)    |
| 사용량       | response.usage                    | turn.completed 이벤트의 usage                      |
| 비용 기록    | 단가 × 토큰                       | 0 (구독 요금에 포함. 토큰 수만 남긴다)             |
| 실패 신호    | 예외 클래스, stop_reason/status   | 종료 코드, turn.failed 이벤트, 시간 초과           |

Codex는 코드 작업용 '에이전트'라서 원래는 셸 명령·파일 읽기·웹 검색 같은 도구를 쓴다.
요약에는 도구가 필요 없으므로 아래처럼 겹겹이 막는다.
- 도구 기능을 끈다(--disable shell_tool 등), 승인 요청은 하지 않는다(approval_policy=never)
- 그래도 명령이 실행되면 읽기 전용 샌드박스(--sandbox read-only), 빈 임시 폴더(-C)에서만
- 하위 프로세스에는 최소 환경변수만 넘긴다: DB 비밀번호·API Key가 에이전트에 보이지 않는다.
  특히 OPENAI_API_KEY/CODEX_API_KEY를 넘기지 않으므로 API 과금으로 바뀌지 않고 구독 로그인만 쓴다
- 세션 기록을 디스크에 남기지 않는다(--ephemeral), 사용자 설정·규칙 파일을 읽지 않는다
"""

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from .config import Settings
from .llm import SYSTEM_PROMPT, LLMFailure, build_user_message, strict_json_schema, validate_output
from .schemas import AnomalyInput, AnomalySummary

PROVIDER = "codex"

# 요약에 필요 없는 도구·부가 기능. `codex features list`에서 켜져 있던 것들 중 고른다
DISABLED_FEATURES = (
    "shell_tool", "unified_exec", "apps", "plugins", "browser_use", "browser_use_external",
    "in_app_browser", "computer_use", "image_generation", "code_mode_host", "multi_agent",
    "view_image", "tool_suggest", "hooks", "goals",
)

CODEX_RULES = """\
<codex_rules>
- 이 작업에는 도구가 필요 없습니다. 명령 실행·파일 읽기·웹 검색을 하지 말고 바로 최종 답변만 씁니다.
- 최종 답변은 주어진 JSON 스키마에 맞는 JSON 하나입니다. 앞뒤에 다른 글을 붙이지 않습니다.
</codex_rules>"""

# 하위 프로세스에 넘길 환경변수 (그 밖의 값은 넘기지 않는다)
PASS_ENV = ("PATH", "HOME", "LANG", "TMPDIR", "SSL_CERT_FILE", "SSL_CERT_DIR",
            "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy")


def build_prompt(data: AnomalyInput) -> str:
    # codex exec에는 '시스템 프롬프트' 자리가 따로 없어 한 프롬프트로 합친다 (stdin으로 전달)
    return f"{SYSTEM_PROMPT}\n\n{CODEX_RULES}\n\n{build_user_message(data)}"


def build_command(settings: Settings, workdir: Path, schema_path: Path, output_path: Path) -> list[str]:
    cmd = [
        settings.codex_bin, "exec",
        "--json",                           # 진행 이벤트를 JSONL로 stdout에 (사용량·실패 원인을 여기서 읽는다)
        "--ephemeral",                      # 세션 기록을 디스크에 남기지 않는다
        "--skip-git-repo-check",            # 작업 폴더가 git 저장소가 아니어도 실행
        "--ignore-user-config",             # CODEX_HOME/config.toml을 읽지 않는다 (인증은 그대로 CODEX_HOME 사용)
        "--ignore-rules",
        "--sandbox", "read-only",
        "--color", "never",
        "-C", str(workdir),
        "-m", settings.llm_model,
        "-c", f'model_reasoning_effort="{settings.llm_effort}"',
        "-c", 'approval_policy="never"',    # 사람에게 승인을 묻지 않는다 (비대화형)
        "-c", 'web_search="disabled"',
    ]
    for feature in DISABLED_FEATURES:
        cmd += ["--disable", feature]
    cmd += ["--output-schema", str(schema_path), "-o", str(output_path), "-"]   # "-": 프롬프트를 stdin에서
    return cmd


def child_env(settings: Settings) -> dict[str, str]:
    env = {k: os.environ[k] for k in PASS_ENV if k in os.environ}
    env["CODEX_HOME"] = settings.codex_home
    env.setdefault("LANG", "C.UTF-8")
    return env


def parse_events(stdout: str) -> tuple[dict | None, list[str], str | None, str | None]:
    """JSONL 이벤트 → (usage, 실패 메시지들, thread_id, 마지막 에이전트 메시지).

    "type":"error" 이벤트는 재연결 안내처럼 회복 가능한 것도 있어서 실패로 보지 않는다.
    실패는 turn.failed와 종료 코드로 판단한다.
    """
    usage, failures, thread_id, last_message = None, [], None, None
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue                        # JSON이 아닌 줄(경고 문구 등)은 건너뛴다
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = event.get("type")
        if kind == "thread.started":
            thread_id = event.get("thread_id")
        elif kind == "turn.completed":
            usage = event.get("usage") or {}
        elif kind == "turn.failed":
            failures.append(str((event.get("error") or {}).get("message", "")))
        elif kind == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message":
                last_message = item.get("text")
    return usage, failures, thread_id, last_message


def classify_failure(message: str) -> str:
    """실패 메시지 → 짧은 원인 코드. 메시지 원문은 기록하지 않는다 (입력 일부가 섞일 수 있음)."""
    m = message.lower()
    if "usage limit" in m or "usage_limit" in m:
        return "usage_limit"            # 구독 플랜의 사용 한도 소진. 한도가 다시 차야 풀린다
    if "rate limit" in m or "429" in m:
        return "rate_limited"
    if any(k in m for k in ("401", "unauthorized", "not logged in", "log in", "login", "refresh token")):
        return "auth_error"             # 로그인 만료·취소 → 컨테이너에서 다시 codex login
    if "model" in m and any(k in m for k in ("not found", "not supported", "does not exist", "unknown")):
        return "model_not_found"
    return "cli_error"


def call(data: AnomalyInput, settings: Settings, runner=None) -> tuple[AnomalySummary, dict]:
    """runner는 테스트에서 가짜 subprocess.run을 넣을 때만 쓴다."""
    runner = runner or subprocess.run
    with tempfile.TemporaryDirectory(prefix="codex-summary-") as tmp:
        tmp_path = Path(tmp)
        workdir = tmp_path / "work"         # 에이전트의 작업 폴더: 아무 파일도 없는 빈 폴더
        workdir.mkdir()
        schema_path = tmp_path / "schema.json"
        schema_path.write_text(json.dumps(strict_json_schema(AnomalySummary), ensure_ascii=False), encoding="utf-8")
        output_path = tmp_path / "last_message.json"

        started = time.monotonic()
        try:
            proc = runner(build_command(settings, workdir, schema_path, output_path),
                          input=build_prompt(data), capture_output=True, text=True, encoding="utf-8",
                          timeout=settings.llm_timeout_seconds, env=child_env(settings))
        except FileNotFoundError as e:
            raise LLMFailure("codex_not_installed") from e
        except subprocess.TimeoutExpired as e:
            # 구독 한도에서 이미 차감됐을 수 있지만 사용량 이벤트를 받기 전이라 토큰 수는 모른다
            raise LLMFailure("timeout") from e
        latency_ms = int((time.monotonic() - started) * 1000)

        raw_usage, failures, thread_id, last_message = parse_events(proc.stdout or "")
        usage = {
            "model": settings.llm_model,     # 이벤트에 모델 이름이 없어 요청한 모델을 기록한다
            "input_tokens": int((raw_usage or {}).get("input_tokens") or 0),
            "output_tokens": int((raw_usage or {}).get("output_tokens") or 0),
            "cost_usd": 0.0,                 # 구독 요금에 포함 (API 과금 없음)
            "latency_ms": latency_ms,
            "request_id": thread_id,         # Codex 스레드 ID (문의·추적용)
        }

        if failures:
            raise LLMFailure(classify_failure(failures[-1]), usage)
        if proc.returncode != 0:
            raise LLMFailure(classify_failure(proc.stderr or "") if proc.stderr else f"cli_exit_{proc.returncode}",
                             usage)
        if raw_usage is None:
            raise LLMFailure("incomplete", usage)      # 턴이 끝났다는 이벤트 없이 종료

        text = output_path.read_text(encoding="utf-8") if output_path.exists() else last_message
        return validate_output(text, usage), usage
