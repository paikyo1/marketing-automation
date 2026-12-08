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
| GET | `/api/meta-ads/campaigns` | `Authorization: Bearer` | Meta형 캠페인 일별 성과 (커서 페이지네이션) |
| GET | `/api/store/orders` | `X-API-Key` | 자사몰 주문 (오프셋 페이지네이션) |
| POST / GET / DELETE | `/mock/faults` | 없음 | **Mock 전용**: 장애 주입(429·500·503) 설정·조회·해제 |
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

### 공통: `as_of` (조회 시점)

세 API 모두 `as_of=YYYY-MM-DD`를 받는다. "그날 조회했다면 받았을 응답"을 돌려준다. 생략하면 실제 오늘(KST)이다.

- 조회 가능한 마지막 날짜는 `as_of`의 어제다.
- **전환 지연**: 광고 클릭 뒤 구매가 며칠에 걸쳐 매체에 잡히는 현상을 흉내 낸다. 특정 날짜의 전환은 `as_of`가 지날수록 80% → 90% → 95% → 98% → 100%로 늘어나고, 5일이 지나면 확정된다. 그래서 파이프라인은 매일 **최근 N일을 다시 받아** 덮어쓴다(UPSERT).
- **환불**: 자사몰 주문은 1~10일 뒤 `PAID → REFUNDED`로 바뀔 수 있다. 이것도 재수집으로 반영한다.
- `as_of`를 생략한 Google 응답 값은 Phase 4까지와 같다(기존 테스트와 정답지 유지).

### GET /api/meta-ads/campaigns

| 파라미터 | 필수 | 형식 | 규칙 |
|---|---|---|---|
| `since`, `until` | ✅ | `YYYY-MM-DD` | Google의 `date_from`, `date_to`와 같은 규칙 (최대 92일) |
| `limit` | | 1~100 | 페이지당 행 수, 기본 25 |
| `after` | | 문자열 | 이전 응답의 `paging.cursors.after` |
| `as_of` | | `YYYY-MM-DD` | 위 공통 설명 |

인증은 `Authorization: Bearer {MOCK_META_ACCESS_TOKEN}`이다. 토큰이 없거나 틀리면 401과 `WWW-Authenticate: Bearer` 헤더를 돌려준다.

응답 예시 (`limit=1`):

```json
{
  "data": [
    {
      "account_id": "act_9876543210",
      "campaign_id": "120200000000001",
      "campaign_name": "전환_신규고객",
      "objective": "OUTCOME_SALES",
      "date_start": "2026-11-10", "date_stop": "2026-11-10",
      "impressions": "32764", "clicks": "380", "spend": "289120",
      "actions": [
        {"action_type": "link_click", "value": "380"},
        {"action_type": "purchase", "value": "13"},
        {"action_type": "offsite_conversion.fb_pixel_purchase", "value": "13"}
      ],
      "action_values": [
        {"action_type": "purchase", "value": "710682.69"},
        {"action_type": "offsite_conversion.fb_pixel_purchase", "value": "710682.69"}
      ]
    }
  ],
  "paging": {
    "cursors": {"before": "MDo3Y2NkYzI5Y2Fj", "after": "MTo3Y2NkYzI5Y2Fj"},
    "next": "http://127.0.0.1:8000/api/meta-ads/campaigns?since=...&after=MTo3Y2NkYzI5Y2Fj"
  }
}
```

#### 커서 페이지네이션

- 다음 페이지가 있으면 `paging.next`에 **완성된 URL**이 들어 있다. 그대로 호출하면 된다. 마지막 페이지에는 `next`가 없다.
- 커서는 불투명한 문자열이다. 안에 조회 조건 서명이 들어 있어서, 다른 `since`·`until`·`as_of`에 커서를 붙이면 400(`after` 필드 오류)을 낸다.
- 호스트는 요청의 Host 헤더를 따른다. n8n 컨테이너에서 부르면 `http://mock_api:8000/...`가 된다.

#### Google과 다른 점 (표준화 단계에서 처리)

| 항목 | Google | Meta | core 처리 |
|---|---|---|---|
| 계정 ID | `customer.id` | `act_` 접두사 붙음 | 접두사 제거 |
| 광고비 | `costMicros` (×100만) | `spend` (원 단위 문자열) | 원 단위 numeric |
| 전환 | `metrics.conversions` | `actions` 배열에서 찾기 | **`purchase`만** 사용. `offsite_conversion.fb_pixel_purchase`는 같은 구매를 픽셀 쪽에서 센 값이라 더하면 이중 집계 |
| 날짜 | `segments.date` | `date_start` | |

### GET /api/store/orders

| 파라미터 | 필수 | 형식 | 규칙 |
|---|---|---|---|
| `date_from`, `date_to` | ✅ | `YYYY-MM-DD` | 주문일(KST) 기준, 최대 92일 |
| `page` | | 1 이상 | 기본 1 |
| `page_size` | | 1~500 | 기본 100 |
| `as_of` | | `YYYY-MM-DD` | 위 공통 설명 |

인증은 Google과 같은 `X-API-Key`다.

```json
{
  "orders": [
    {
      "order_id": "ORD-20261110-0001",
      "ordered_at": "2026-11-10T00:02:12+09:00",
      "status": "PAID",
      "refunded_at": null,
      "product_id": "P003", "product_name": "기능성 반팔티",
      "quantity": 1, "unit_price": 29000, "discount_amount": 0, "order_amount": 29000,
      "utm": {"source": "google", "medium": "cpc", "campaign": "brand_search"}
    }
  ],
  "pagination": {"page": 1, "page_size": 1, "total_count": 156, "total_pages": 156}
}
```

- 오프셋 페이지네이션이다. `page`를 1부터 `total_pages`까지 올린다. 범위를 넘는 `page`는 빈 `orders`를 돌려준다.
- `status`는 `PAID`, `CANCELLED`(당일 취소), `REFUNDED`(`refunded_at` 있음).
- UTM 표기가 제각각이다: `facebook`·`fb`·`meta`·`instagram`, `Google`·`GOOGLE`, `CPC` 등. 광고 유입의 5%는 UTM이 빠져 있다. core에서 정규화하고 `channel_group`으로 분류한다([data_dictionary.md](data_dictionary.md)).

### POST /mock/faults (장애 주입, Mock 전용)

재시도·실패 처리를 시험하려고 지정한 API를 일부러 실패시킨다. 인증 검사 **뒤**에 적용되므로 인증 오류(401)가 장애보다 먼저다.

```json
{"target": "meta_ads", "status": 429, "count": 2, "skip": 0, "retry_after": 1}
```

| 필드 | 의미 |
|---|---|
| `target` | `google_ads`, `meta_ads`, `store_orders` |
| `status` | `429`(한도 초과), `500`(서버 오류), `503`(일시 중단). 429·503은 `Retry-After` 헤더를 붙인다 |
| `count` | 실패시킬 요청 수. 다 쓰면 자동으로 정상 복귀 |
| `skip` | 실패시키기 전에 정상 처리할 요청 수. `skip: 1`이면 1페이지는 성공하고 2페이지부터 실패 (**페이지 중간 실패** 재현) |

`GET /mock/faults`로 남은 횟수를 보고, `DELETE /mock/faults`로 모두 해제한다. 메모리에만 있으므로 컨테이너를 재시작해도 사라진다.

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
| 429 | `RESOURCE_EXHAUSTED` | 호출 한도 초과 (`/mock/faults`로 재현) | **대기 후 재시도** (`Retry-After`) |
| 500 | `INTERNAL` | 서버 오류 (`/mock/faults`로 재현) | **횟수 제한을 두고 재시도** |
| 503 | `UNAVAILABLE` | 일시 중단 (`/mock/faults`로 재현) | **대기 후 재시도** (`Retry-After`) |

핵심: **4xx는 "내 요청이 잘못됨"이라 같은 요청을 반복해도 결과가 같다. 5xx·429는 "지금 서버 사정"이라 기다렸다 다시 시도하면 성공할 수 있다.** 이 구분이 Phase 5의 Retry 설정 기준이 된다.

> n8n 노드의 **Retry On Fail은 상태 코드를 구분하지 않는다.** 400·401도 똑같이 3번 시도한 뒤 실패한다. 결과(실패 기록·알림)는 같고 몇 초 늦어질 뿐이라 이 프로젝트에서는 그대로 쓴다. 4xx를 즉시 실패시키려면 HTTP 노드의 "Never Error" 옵션으로 응답을 받고 Code 노드에서 상태 코드별로 분기해야 한다([n8n_guide.md](n8n_guide.md)).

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

- 계정: `1234567890` (Google Ads형), `act_9876543210` (Meta형) / 데이터 시작일: 2026-09-01 / 마지막 날짜: 어제(KST)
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

Meta형 캠페인 (생성 방식은 같고 시드에 `meta_ads`가 들어간다):

| 캠페인 ID | 이름 | 목표 | 특징 |
|---|---|---|---|
| 120200000000001 | 전환_신규고객 | OUTCOME_SALES | |
| 120200000000002 | 리타게팅_장바구니 | OUTCOME_SALES | 고CVR·소규모 |
| 120200000000003 | 어드밴티지_쇼핑 | OUTCOME_SALES | 최대 예산 |
| 120200000000004 | 브랜드_도달 | OUTCOME_AWARENESS | 전환 적음 |

자사몰 주문: 하루 약 150건, 상품 10종(`P001`~`P010`). 유입 채널 비율은 Google 30%, Meta 20%, 직접 20%, 자연 검색 15%, 네이버 광고 10%, 이메일 5%다. 주문 3%는 당일 취소, 5%는 1~10일 뒤 환불된다. 프로모션(S1) 기간에는 주문 ×1.35에 10% 할인이 붙는다.

### 심어 둔 시나리오 (정답지)

| ID | 기간 | 대상 | 내용 | 규칙 기반 감지 기대 |
|---|---|---|---|---|
| S1 | 11/20~11/30 | 전체 | 프로모션: 광고비 ×1.2, CVR ×1.35, 객단가 ×0.9 | 없음. 단, **종료 직후 기준값이 부풀려져 하락 오탐 가능** |
| S2 | 11/10 | 일반키워드_검색 | 입찰가 급등: 광고비 ×1.9, CPM ×1.6 | 광고비↑ (ROAS↓, CPA↑도 변하지만 전환 수가 적어 유의성 미달) |
| S3 | 10/14~10/15 | PMax_전체상품 | 랜딩 오류 가정: CVR ×0.5 | 첫날 CVR↓, ROAS↓, CPA↑. **둘째 날은 기준값에 첫날이 섞여 약하게 보임** |
| S4 | 10/20~11/19 | 쇼핑_베스트셀러 | 소재 피로도: CTR이 서서히 ×0.6 | 일 단위 규칙으로는 잡기 어려움 → Z-score 비교 대상 |
| S5 | 11/15 | 유튜브_브랜드인지도 | 집행 중단: 0으로 채워진 행 | 누락이 아니라 **실제 0** |
| S6 | 11/05 | Meta 어드밴티지_쇼핑 | 픽셀 누락 가정: 매체 집계 CVR ×0.3. **자사몰 실제 주문은 그대로** | CVR↓, ROAS↓, CPA↑. 매체 매출과 자사몰 매출을 따로 보는 이유 |

S1(프로모션)은 Meta 캠페인과 자사몰 주문에도 적용된다.

### 데이터 결함 시나리오 (Phase 6)

성과 변화가 아니라 **응답 값 자체가 틀린** 경우다. 정합성 검증·격리의 정답지로 쓴다. 생성기 값은 그대로 두고 응답을 만들 때만 덮어쓴다.

| ID | 날짜 | 대상 | 내용 | 기대 결과 |
|---|---|---|---|---|
| S7 | 11/12 | Meta 브랜드_도달 | 클릭 = 노출 × 1.2 (매체 집계 버그 가정). `actions`의 `link_click`은 원래 값이라 응답 안에서도 모순 | 그 행만 `clicks_gt_impressions`로 격리, 나머지 적재, 검증 결과 warn |

`GET /mock/scenarios`의 `data_defects`에도 나온다.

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

## 7. analytics_api (Phase 7~8, 내부 서비스)

Mock API와 달리 **외부 세계가 아니라 이 프로젝트의 내부 서비스**다. 이상 감지 결과를 요약한다. 개념·설계: [llm_summary.md](llm_summary.md)

- 주소: 컨테이너 간 `http://analytics_api:8001`, 호스트 `http://127.0.0.1:8001` (Swagger `/docs`)
- 인증 없음. 호출하면 과금될 수 있으므로 포트를 `127.0.0.1`에만 연다.

### GET /health

```json
{"status": "ok", "llm_enabled": false, "llm_provider": "openai", "llm_key_configured": false, "llm_model": "gpt-6.2-sol"}
```
Key·로그인 정보는 돌려주지 않는다. `llm_key_configured`는 인증 준비 여부다: openai/anthropic은 Key 있음, `codex`는 CLI 설치 + `CODEX_HOME/auth.json` 있음.

### POST /v1/anomaly-summaries

요청 본문 = `ops.v_pending_slack_alerts.llm_input` (캠페인 1개 × 평가일의 알림 묶음). **선언되지 않은 필드가 있으면 422.**

| 필드 | 타입 | 설명 |
|---|---|---|
| `stat_date` | date | 평가일 |
| `source` | `google_ads` / `meta_ads` | |
| `channel_type`, `campaign_name` | string | |
| `baseline_period` | [date, date] | 기준 7일의 시작·끝 |
| `alerts[]` | object (1~10개) | `metric`, `label`, `direction`(up/down), `current_value`, `baseline_value`, `change_rate`, `threshold`, `rule_summary`, `check_items[]`, `significance`({observed, expected, z} 또는 null) |
| `current`, `baseline`, `changes` | {지표: 숫자} | 관련 지표 전체. 키는 `spend, impressions, clicks, conversions, conversion_value, ctr, cpc, cvr, cpa, roas`만 허용 |

응답 (항상 200. LLM이 실패해도 템플릿으로 채운다)

```json
{
  "summary": {
    "summary": "…",
    "observations": ["광고비: 387,788원 → 737,637원 (+90%)"],
    "hypotheses": [{"hypothesis": "…", "evidence": "…", "confidence": "low"}],
    "metrics_to_check": ["CPC (+76%)"],
    "recommended_checks": ["예산·입찰가 설정 변경 이력"]
  },
  "meta": {
    "source": "template", "fallback_reason": "disabled",
    "provider": null, "model": null, "prompt_version": "anomaly-summary-v1",
    "input_hash": "<sha256>", "input_tokens": 0, "output_tokens": 0,
    "cost_usd": 0.0, "latency_ms": 0, "request_id": null
  }
}
```

`fallback_reason`: `disabled`, `no_api_key`, `codex_not_installed`, `codex_not_logged_in`, `auth_error`, `permission_denied`, `model_not_found`, `rate_limited`, `insufficient_quota`(OpenAI 크레딧 소진), `bad_request`, `api_error_<상태코드>`, `timeout`, `connection_error`, `refusal`, `max_tokens`, `incomplete_<이유>`, `status_<상태>`, `empty_output`, `invalid_output`, (codex) `usage_limit`(구독 한도 소진), `cli_error`, `cli_exit_<코드>`, `incomplete`

`meta.provider`는 실제로 공급자를 호출한 경우에만 `openai`, `anthropic`, `codex` 중 하나다. `codex`는 구독 요금에 포함되므로 `cost_usd`가 항상 0이고, `request_id`에는 Codex 스레드 ID가 들어간다.

### POST /v1/reports/csv (Phase 8)

리포트 시트 1개의 행을 `output/reports/<시트>.csv`에 **키 기준 덮어쓰기**한다. 요청 본문 = `mart.report_sheets()` 결과 1행. 설계: [sheets_report.md](sheets_report.md)

| 필드 | 타입 | 설명 |
|---|---|---|
| `sheet` | `Daily Summary` / `Channel Performance` / `Campaign Performance` / `Anomaly Alerts` | 허용 목록. 파일 이름은 서버가 정한다 (`daily_summary.csv` …) |
| `key_column` | string (기본 `row_key`) | `columns`에 있어야 한다 |
| `columns` | string[] (1~26개, `^[a-z_][a-z0-9_]*$`) | 열 순서. 기존 파일에 없던 열은 오른쪽 끝에 추가 |
| `row_count` | int (선택) | 주면 `rows` 수와 같아야 한다 |
| `rows` | object[] (최대 5000) | 값은 문자열·숫자·불리언·null. `columns` 밖의 키, 빈 키, 중복 키는 422 |

응답

```json
{"sheet": "Channel Performance", "file": "channel_performance.csv", "inserted": 0, "updated": 42, "total_rows": 42}
```

- 파일은 UTF-8 BOM, 키 순 정렬, 임시 파일 → 원자적 교체. 요청에 없는 키의 행은 보존한다.
- `null`은 빈칸(값 없음)으로 쓴다. 0과 구분된다.

## 8. 리포트 요청 Webhook (n8n WF4, Phase 9)

### POST http://127.0.0.1:5678/webhook/report-request

| 항목 | 값 |
|---|---|
| 인증 | 헤더 `X-Report-Token: <.env의 REPORT_WEBHOOK_TOKEN>`. 없거나 틀리면 `403 Authorization data is wrong!` |
| 본문 | `{"run_date": "YYYY-MM-DD"(필수, 오늘(KST) 이전), "window_days": 1~31(기본 7), "csv_only": true\|false(기본 false)}`. 그 외 필드는 400 |
| 200 | `{"status":"completed","run_date","window_days","csv":"output/reports/*.csv","sheets":"updated"\|"skipped","execution_id"}` |
| 400 | `{"status":"invalid_request","errors":[...]}`. WF3를 실행하지 않는다 |
| 500 | `{"status":"failed","run_date","error","execution_id"}`. WF3 실패 (WF9가 Slack 알림) |

`csv_only=false`이고 `GOOGLE_SHEETS_ENABLED=true`면 실제 Google 시트도 갱신된다. 설계: [mcp_server.md §5](mcp_server.md#5-리포트-요청-webhook-wf4).

## 9. MCP 도구 (Phase 9, stdio)

HTTP API가 아니라 MCP `tools/call`로 부른다. 입력 JSON Schema는 `tools/list`가 준다. 상세: [mcp_server.md §2](mcp_server.md#2-도구-설계).

| 도구 | 필수 입력 | 선택 입력 | 제한 |
|---|---|---|---|
| `get_channel_kpi` | `start_date`, `end_date` | `channel`(google_ads, meta_ads, naver_ads, email, organic, no_utm), `include_daily` | 기간 ≤ 92일, 일별 ≤ 500행 |
| `get_campaign_kpi` | `campaign`(ID 또는 이름 일부, 1~100자), `start_date`, `end_date` | `source`(google_ads, meta_ads) | 캠페인 ≤ 10개, 기간 ≤ 92일 |
| `get_anomalies` | `date` | `days`(1~31), `source` | 항목 ≤ 500 |
| `get_pipeline_status` | `date` | `days`(1~31) | |

오류는 `isError: true`와 한국어 메시지(예: `조회 기간은 최대 92일입니다 (요청 365일). 기간을 나눠 조회하세요.`)로 돌아간다.
