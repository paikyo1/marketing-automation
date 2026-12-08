# Mock API 명세

> ⚠️ **학습용 가상 API**다. 공식 Google Ads API / Meta Marketing API를 복제한 것이 아니며, 실제 API에서 흔히 보이는 구조적 특징(중첩 구조, 단위·타입 차이 등)만 흉내 낸다. 모든 데이터는 결정적으로 생성된 가상 데이터다.

- 실행 중 Swagger UI: http://localhost:8000/docs (OpenAPI JSON: `/openapi.json`)
- 소스: [services/mock_api](../services/mock_api)

## 1. 로컬 실행

```powershell
# 저장소 루트에서 (최초 1회)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r services\mock_api\requirements-dev.txt
Copy-Item .env.example .env   # MOCK_API_KEY를 원하는 임의 문자열로 바꾼다

# 서버 실행
cd services\mock_api
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --reload --env-file ..\..\.env

# 테스트
..\..\.venv\Scripts\python.exe -m pytest
```

| 파일 | 용도 |
|---|---|
| `requirements.txt` | 실행에 필요한 것만 (FastAPI, uvicorn). Docker 이미지에 들어간다 |
| `requirements-dev.txt` | 개발·테스트용 추가 (pytest, httpx2, python-dotenv) |

`python-dotenv`는 `uvicorn --env-file` 옵션이 내부적으로 사용한다. Docker에서는 Compose가 환경변수를 주입하므로 필요 없다.

## 2. 엔드포인트

| 메서드 | 경로 | 인증 | 설명 |
|---|---|---|---|
| GET | `/health` | 없음 | 서버 상태, 조회 가능한 날짜 범위 |
| GET | `/api/google-ads/campaigns` | `X-API-Key` | Google Ads형 캠페인 일별 성과 |
| GET | `/mock/scenarios` | 없음 | **Mock 전용**: 심어 둔 시나리오(정답지) |
| GET | `/api/meta-ads/campaigns` | - | Phase 5 예정 |
| GET | `/api/store/orders` | - | Phase 5 예정 |
| POST | `/mock/slack/webhook/{token}` | URL 경로의 토큰 | **Mock Slack**: Incoming Webhook 수신기 |
| GET | `/mock/slack/messages?limit=50` | 없음 | **Mock 전용**: 받은 메시지 (최신순, 최대 500개 보관) |
| DELETE | `/mock/slack/messages` | 없음 | **Mock 전용**: 받은 메시지 비우기 |

### GET /api/google-ads/campaigns

| 파라미터 | 필수 | 형식 | 규칙 |
|---|---|---|---|
| `date_from` | ✅ | `YYYY-MM-DD` | `date_to` 이하 |
| `date_to` | ✅ | `YYYY-MM-DD` | 어제(KST) 이하, 기간은 최대 92일 |
| `customer_id` | | 10자리 숫자 | 생략하면 인증된 계정. 다른 계정이면 403 |

응답 예시:

```json
{
  "results": [
    {
      "customer": {"id": "1234567890"},
      "campaign": {"id": "21000000002", "name": "일반키워드_검색",
                   "advertisingChannelType": "SEARCH", "status": "ENABLED"},
      "segments": {"date": "2026-11-10"},
      "metrics": {"impressions": "17096", "clicks": "556", "costMicros": "737637000000",
                  "conversions": 11.0, "conversionsValue": 760838.42}
    }
  ],
  "totalResultsCount": "7",
  "fieldMask": "customer.id,campaign.id,..."
}
```

#### 표준화 단계(Phase 3)에서 처리해야 할 특징

| 특징 | 처리 |
|---|---|
| `impressions`, `clicks`, `costMicros`가 **문자열** | 정수로 캐스팅 |
| 비용이 **micros**(× 1,000,000) | `costMicros / 1_000_000` → 원 |
| `conversions`가 실수 | numeric 컬럼 (기여 모델에 따라 소수 전환 가능) |
| 행이 4개 객체로 중첩 | 평탄화(flatten) |
| `campaign.status`는 **조회 시점의 현재 상태** | 과거 날짜 행에도 현재 상태가 붙는다. 일별 사실(fact)이 아니라 차원(dim) 속성으로 다룬다 |
| 집행 안 한 날은 행 없음, 성과 0인 날은 0 행 | 누락과 0을 구분하는 근거 |

## 3. 오류 응답

모든 오류는 같은 형식이다.

```json
{"error": {"code": "INVALID_ARGUMENT", "message": "요청 파라미터가 올바르지 않습니다.",
           "details": [{"field": "date_from", "message": "date_from은 date_to보다 늦을 수 없습니다."}]}}
```

| 상태 | code | 발생 상황 | 호출자(n8n)의 대응 |
|---|---|---|---|
| 400 | `INVALID_ARGUMENT` | 파라미터 누락·형식 오류·범위 위반 | **재시도 금지**. 요청을 고쳐야 함 → 실패 기록·알림 |
| 401 | `UNAUTHENTICATED` | 키 없음·불일치 | **재시도 금지**. Credential 확인 |
| 403 | `PERMISSION_DENIED` | 다른 광고 계정 조회 | **재시도 금지**. 권한 요청 |
| 404 | `NOT_FOUND` | 없는 경로 | URL 확인 |
| 429 | `RESOURCE_EXHAUSTED` | 호출 한도 초과 (Phase 5) | **대기 후 재시도** (`Retry-After`) |
| 500 | `INTERNAL` | 서버 오류 (Phase 5) | **횟수 제한을 두고 재시도** |

핵심: **4xx는 "내 요청이 잘못됨"이라 같은 요청을 반복해도 결과가 같다. 5xx·429는 "지금 서버 사정"이라 기다렸다 다시 시도하면 성공할 수 있다.** 이 구분이 Phase 5의 Retry 설정 기준이 된다.

## 4. 기능별로 REST API에 필요한 이유

| 기능 | 왜 필요한가 |
|---|---|
| **API Key 인증 (헤더)** | 호출자를 식별하고 키 단위로 차단·한도 관리를 한다. 쿼리스트링에 넣으면 접근 로그·프록시·브라우저 기록에 키가 남으므로 헤더를 쓴다. 비교는 `secrets.compare_digest`(타이밍 공격 방지) |
| **401과 403 구분** | 401은 "누구인지 모름"(키를 고쳐야 함), 403은 "누구인지 알지만 권한 없음"(권한을 받아야 함). 대응 주체가 다르다 |
| **인증을 파라미터 검증보다 먼저** | 인증되지 않은 호출자에게 API 내부 규칙을 노출하지 않는다 |
| **날짜 범위 파라미터** | 필요한 구간만 받아 전송량을 줄이고, 증분 수집·재수집(최근 N일)을 가능하게 한다 |
| **최대 조회 기간 제한** | 한 요청이 서버를 독점하지 못하게 한다. 실제 광고 API도 기간·행 수 제한이 있어서 호출자가 구간을 나눠 요청해야 한다 |
| **'오늘'은 조회 불가** | 하루가 끝나지 않은 데이터는 계속 바뀐다. 확정되지 않은 값을 적재하지 않게 한다 |
| **일관된 오류 형식** | 호출자가 오류를 코드로 분기하고 그대로 로그에 남길 수 있다 |
| **400 vs 422** | FastAPI 기본은 422(형식은 맞지만 의미가 틀림)다. 공개 API는 파라미터 오류에 400을 쓰는 경우가 많아 400으로 통일했다 |
| **/health 무인증** | Docker healthcheck, 모니터링이 비밀값 없이 생존 여부만 확인한다. 민감한 정보는 넣지 않는다 |
| **OpenAPI / Swagger** | 코드에서 자동 생성되는 계약서. 연동하는 쪽이 요청·응답 구조를 확인하고 바로 호출해 볼 수 있다 |
| **결정적 데이터** | 같은 요청에는 항상 같은 응답 → 재실행 멱등성 테스트, 범위를 나눠 받아도 결과가 같은지 검증 가능 |

## 5. 가상 데이터

- 계정: `1234567890` (Google Ads형) / 데이터 시작일: 2026-09-01 / 마지막 날짜: 어제(KST)
- 생성 방식: `random.Random("{seed}|google_ads|{campaign_id}|{date}")` → 같은 시드·날짜면 항상 같은 값
- 요일 효과, 캠페인별 성과 차이, PMax 광고비 증가 추세(월 15%), 저예산·저전환 캠페인 포함

| 캠페인 ID | 이름 | 유형 | 특징 |
|---|---|---|---|
| 21000000001 | 브랜드_검색 | SEARCH | 고CTR·고ROAS |
| 21000000002 | 일반키워드_검색 | SEARCH | 고CPC |
| 21000000003 | PMax_전체상품 | PERFORMANCE_MAX | 최대 예산, 광고비 증가 추세 |
| 21000000004 | 쇼핑_베스트셀러 | SHOPPING | |
| 21000000005 | 디스플레이_리마케팅 | DISPLAY | |
| 21000000006 | 유튜브_브랜드인지도 | VIDEO | 전환 0인 날이 많음 |
| 21000000007 | 일반키워드_테스트 | SEARCH | 소액, 10/15 시작 → 최소 기준 필터 대상 |
| 21000000008 | 블프_프로모션 | PERFORMANCE_MAX | 11/20~11/30만 집행, 현재 PAUSED |

### 심어 둔 시나리오 (정답지)

| ID | 기간 | 대상 | 내용 | 규칙 기반 감지 기대 |
|---|---|---|---|---|
| S1 | 11/20~11/30 | 전체 | 프로모션: 광고비 ×1.2, CVR ×1.35, 객단가 ×0.9 | 없음. 단, **종료 직후 기준값이 부풀려져 하락 오탐 가능** |
| S2 | 11/10 | 일반키워드_검색 | 입찰가 급등: 광고비 ×1.9, CPM ×1.6 | 광고비↑ (ROAS↓, CPA↑도 변하지만 전환 수가 적어 유의성 미달) |
| S3 | 10/14~10/15 | PMax_전체상품 | 랜딩 오류 가정: CVR ×0.5 | 첫날 CVR↓, ROAS↓, CPA↑. **둘째 날은 기준값에 첫날이 섞여 약하게 보임** |
| S4 | 10/20~11/19 | 쇼핑_베스트셀러 | 소재 피로도: CTR이 서서히 ×0.6 | 일 단위 규칙으로는 잡기 어려움 → Z-score 비교 대상 |
| S5 | 11/15 | 유튜브_브랜드인지도 | 집행 중단: 0으로 채워진 행 | 누락이 아니라 **실제 0** |

정답지는 `GET /mock/scenarios`로도 확인할 수 있다. Phase 4 규칙으로 실제 감지한 결과는 [anomaly_detection.md §4](anomaly_detection.md)에 있다(S2는 광고비만, S3는 첫날만).

## 6. Mock Slack 수신기 (Phase 4)

실제 Slack Incoming Webhook의 요청·응답 형식을 흉내 낸다. 토큰은 `.env`의 `MOCK_SLACK_WEBHOOK_TOKEN`.

```http
POST /mock/slack/webhook/{token}
Content-Type: application/json

{"text": "대체 문구", "blocks": [...]}
```

| 상태 | 본문 (text/plain) | 상황 |
|---|---|---|
| 200 | `ok` | 수신 성공 |
| 400 | `invalid_payload` | JSON 객체가 아님 |
| 400 | `no_text` | `text`와 `blocks`가 모두 없음 |
| 403 | `invalid_token` | 토큰 불일치 |
| 404 | `no_service` | 서버에 토큰이 설정되지 않음 (실제 Slack: 폐기된 Webhook) |

- 다른 API와 달리 오류 형식이 JSON이 아니라 **평문 코드**다. 실제 Slack이 그렇게 응답하기 때문이다.
- 메시지는 메모리에만 보관한다. `mock_api` 컨테이너가 재시작되면 사라진다.
