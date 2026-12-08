"""자사몰 주문 생성기 (결정적).

광고 데이터와 달리 '주문 1건 = 1행'이다. 날짜마다 random.Random("{seed}|store|{date}")로
그날의 주문 전체를 같은 순서로 뽑으므로, 어떤 범위·페이지로 나눠 조회해도 같은 주문이 나온다.

실무 데이터에서 흔한 지저분함을 일부러 넣는다.
- UTM 표기 불일치: google / Google / GOOGLE, facebook / fb / meta / instagram, cpc / CPC
- UTM 누락: 광고 유입인데 utm이 비어 있는 주문 (링크 설정 실수, 앱 간 이동)
- 상태 변화: 주문 후 며칠 뒤 환불되면 상태가 PAID → REFUNDED로 바뀐다 (as_of 기준).
  그래서 주문도 광고처럼 최근 N일을 다시 받아야 한다.
"""

import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ..config import KST
from .campaigns import DATA_START_DATE
from .generator import _noise, _poisson


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    price: int


PRODUCTS: tuple[Product, ...] = (
    Product("P001", "데일리 러닝화", 89_000),
    Product("P002", "경량 바람막이", 69_000),
    Product("P003", "기능성 반팔티", 29_000),
    Product("P004", "요가 레깅스", 49_000),
    Product("P005", "트레일 배낭 20L", 79_000),
    Product("P006", "스포츠 양말 3팩", 15_000),
    Product("P007", "방수 하이킹화", 159_000),
    Product("P008", "보온 플리스 집업", 99_000),
    Product("P009", "러닝 캡", 25_000),
    Product("P010", "폼롤러", 35_000),
)
PRODUCT_WEIGHTS = (14, 10, 18, 12, 6, 16, 4, 8, 7, 5)

BASE_DAILY_ORDERS = 140
DOW_ORDERS = (1.00, 0.95, 0.95, 1.00, 1.05, 1.15, 1.20)  # 주말 주문 증가
MONTHLY_GROWTH = 0.05
PROMO_START, PROMO_END = date(2026, 11, 20), date(2026, 11, 30)  # S1과 같은 기간
PROMO_ORDER_MULT, PROMO_DISCOUNT = 1.35, 0.10

# (유입 채널, 비중, utm_source 표기 후보와 확률, utm_medium 후보, utm_campaign 후보)
CHANNELS = (
    ("google_ads", 30, (("google", 0.85), ("Google", 0.10), ("GOOGLE", 0.05)),
     (("cpc", 0.9), ("CPC", 0.1)), ("brand_search", "generic_search", "pmax", "shopping")),
    ("meta_ads", 20, (("facebook", 0.5), ("fb", 0.2), ("meta", 0.15), ("instagram", 0.15)),
     (("paid_social", 0.7), ("cpc", 0.3)), ("prospecting", "retargeting", "advantage_shopping")),
    ("naver_ads", 10, (("naver", 1.0),), (("cpc", 1.0),), ("brand_keyword",)),
    ("email", 5, (("newsletter", 1.0),), (("email", 1.0),), ("weekly_1", "weekly_2")),
    ("organic", 15, (("google", 0.7), ("naver", 0.3)), (("organic", 1.0),), (None,)),
    ("direct", 20, ((None, 1.0),), ((None, 1.0),), (None,)),
)
PAID = {"google_ads", "meta_ads", "naver_ads"}
UTM_MISSING_RATE = 0.05  # 광고 유입인데 UTM이 빠진 비율

CANCEL_RATE = 0.03  # 주문 당일 취소
REFUND_RATE = 0.05  # 1~10일 뒤 환불


@dataclass(frozen=True)
class Order:
    order_id: str
    ordered_at: datetime
    product: Product
    quantity: int
    unit_price: int
    discount_amount: int
    status: str  # PAID / CANCELLED / REFUNDED (as_of 시점 기준)
    refunded_at: datetime | None
    utm_source: str | None
    utm_medium: str | None
    utm_campaign: str | None

    @property
    def order_amount(self) -> int:
        return self.unit_price * self.quantity - self.discount_amount


def _pick(rng: random.Random, options):
    """(값, 확률) 목록에서 하나. 확률 합이 1이 아니어도 된다."""
    total = sum(p for _, p in options)
    u, acc = rng.random() * total, 0.0
    for value, p in options:
        acc += p
        if u <= acc:
            return value
    return options[-1][0]


def generate_day_orders(d: date, seed: int, as_of: date) -> list[Order]:
    rng = random.Random(f"{seed}|store|{d.isoformat()}")
    promo = PROMO_START <= d <= PROMO_END
    trend = (1.0 + MONTHLY_GROWTH) ** ((d - DATA_START_DATE).days / 30)
    lam = BASE_DAILY_ORDERS * DOW_ORDERS[d.weekday()] * trend * (PROMO_ORDER_MULT if promo else 1.0)
    n = _poisson(rng, lam * _noise(rng, 0.08))

    drafts = []
    for _ in range(n):
        # 난수 호출 순서를 고정한다 (조건과 관계없이 항상 같은 개수를 뽑는다)
        seconds = int(86_400 * rng.random() ** 0.8)  # 저녁 시간대에 조금 더 몰리게
        product = _pick(rng, tuple(zip(PRODUCTS, PRODUCT_WEIGHTS)))
        quantity = _pick(rng, ((1, 0.8), (2, 0.15), (3, 0.05)))
        channel = _pick(rng, tuple((c, c[1]) for c in CHANNELS))
        source, medium = _pick(rng, channel[2]), _pick(rng, channel[3])
        campaign = channel[4][int(rng.random() * len(channel[4]))]
        utm_missing = rng.random() < UTM_MISSING_RATE
        status_u, refund_delay = rng.random(), 1 + int(rng.random() * 10)
        coupon = rng.random() < 0.1
        drafts.append((seconds, product, quantity, channel[0], source, medium, campaign, utm_missing,
                       status_u, refund_delay, coupon))

    drafts.sort(key=lambda x: x[0])
    day_start = datetime(d.year, d.month, d.day, tzinfo=KST)
    orders = []
    for i, (seconds, product, qty, channel, source, medium, campaign, utm_missing,
            status_u, refund_delay, coupon) in enumerate(drafts, 1):
        ordered_at = day_start + timedelta(seconds=seconds)
        discount_rate = (PROMO_DISCOUNT if promo else 0.0) + (0.10 if coupon else 0.0)
        discount = round(product.price * qty * discount_rate, -2)
        if channel in PAID and utm_missing:
            source = medium = campaign = None

        status, refunded_at = "PAID", None
        if status_u < CANCEL_RATE:
            status = "CANCELLED"
        elif status_u < CANCEL_RATE + REFUND_RATE:
            refund_at = ordered_at + timedelta(days=refund_delay)
            # as_of(오늘) 기준 어제까지 일어난 환불만 보인다
            if refund_at.date() < as_of:
                status, refunded_at = "REFUNDED", refund_at

        orders.append(Order(f"ORD-{d:%Y%m%d}-{i:04d}", ordered_at, product, qty, product.price,
                            int(discount), status, refunded_at, source, medium, campaign))
    return orders


def generate_orders(date_from: date, date_to: date, seed: int, as_of: date) -> list[Order]:
    """기간 내 주문 전체 (주문 시각 순). 페이지는 이 목록을 잘라서 만든다."""
    orders: list[Order] = []
    d = max(date_from, DATA_START_DATE)
    while d <= date_to:
        orders.extend(generate_day_orders(d, seed, as_of))
        d += timedelta(days=1)
    return orders
