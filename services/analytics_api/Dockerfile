# analytics_api 이미지 (mock_api와 같은 베이스)
# - slim: 빌드 도구가 없는 작은 Debian 이미지. 순수 Python 의존성만 있어 충분하다.
# - 버전 고정: 로컬 개발 환경(Python 3.12)과 같은 마이너 버전
FROM python:3.12.16-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv

# 의존성을 먼저 복사·설치한다: 코드만 바뀌면 이 레이어는 캐시를 재사용해 빌드가 빨라진다
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# root가 아닌 사용자로 실행 (컨테이너가 뚫려도 권한을 최소화)
RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8001
# 0.0.0.0: 컨테이너 밖(다른 컨테이너, 호스트 포트 매핑)에서 들어오는 요청을 받기 위해 필요
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
