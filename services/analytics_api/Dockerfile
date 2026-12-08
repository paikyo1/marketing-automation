# analytics_api 이미지 (mock_api와 같은 베이스)
# - slim: 빌드 도구가 없는 작은 Debian 이미지. 순수 Python 의존성만 있어 충분하다.
# - 버전 고정: 로컬 개발 환경(Python 3.12)과 같은 마이너 버전
FROM python:3.12.16-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv

# Codex CLI (LLM_PROVIDER=codex일 때만 쓴다. ChatGPT 구독 로그인으로 `codex exec`를 실행)
# - npm 패키지 대신 GitHub 릴리스의 단일 실행 파일(Rust, musl 정적 링크)을 받는다 → Node.js가 필요 없다
# - 버전과 SHA-256을 고정한다: 같은 Dockerfile이면 언제 빌드해도 같은 바이너리, 변조되면 빌드 실패
# - 업그레이드: CODEX_VERSION과 두 해시를 함께 바꾼다
#   gh release view rust-v<버전> -R openai/codex --json assets --jq '.assets[]|select(.name|test("^codex-(x86_64|aarch64)-unknown-linux-musl.tar.gz$"))|.name+" "+.digest'
ARG CODEX_VERSION=0.174.0
ARG CODEX_SHA256_X86_64=f724403204e9c42ce4d4f7d4a3de15b1d7aadb267cd0dd86e1f8d6e6da54aca1
ARG CODEX_SHA256_AARCH64=0e9d1672dababe7ff0acdb78126d44faefaba7481805e7f1adad6f96e371275f
# slim 이미지에는 curl이 없어서 Python 표준 라이브러리로 받고 검증한다
RUN python - <<'EOF'
import hashlib, os, platform, tarfile, urllib.request
arch = {"x86_64": "x86_64", "aarch64": "aarch64"}[platform.machine()]
name = f"codex-{arch}-unknown-linux-musl"
url = f"https://github.com/openai/codex/releases/download/rust-v{os.environ['CODEX_VERSION']}/{name}.tar.gz"
data = urllib.request.urlopen(url, timeout=300).read()
expected = os.environ[f"CODEX_SHA256_{arch.upper()}"]
actual = hashlib.sha256(data).hexdigest()
assert actual == expected, f"Codex CLI 해시 불일치: {actual} != {expected}"
path = "/tmp/codex.tar.gz"
open(path, "wb").write(data)
with tarfile.open(path) as tar:
    member = tar.getmember(name)          # 압축 안에는 플랫폼 이름의 실행 파일 하나만 있다
    member.name = "codex"
    tar.extract(member, "/usr/local/bin", filter="data")
os.chmod("/usr/local/bin/codex", 0o755)
os.remove(path)
EOF

# 의존성을 먼저 복사·설치한다: 코드만 바뀌면 이 레이어는 캐시를 재사용해 빌드가 빨라진다
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# root가 아닌 사용자로 실행 (컨테이너가 뚫려도 권한을 최소화)
# CODEX_HOME: Codex 로그인 정보(auth.json)가 저장되는 곳. compose의 codex_home 볼륨이 여기에 붙는다.
# 볼륨이 처음 만들어질 때 이미지 안 폴더의 소유자(appuser)를 물려받도록 미리 만들어 둔다
ENV CODEX_HOME=/home/appuser/.codex
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /home/appuser/.codex \
    && chown appuser:appuser /home/appuser/.codex \
    && chmod 700 /home/appuser/.codex
USER appuser

EXPOSE 8001
# 0.0.0.0: 컨테이너 밖(다른 컨테이너, 호스트 포트 매핑)에서 들어오는 요청을 받기 위해 필요
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
