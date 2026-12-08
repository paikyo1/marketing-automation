"""Mock 전용: 장애 주입 (429 / 500 / 503).

실제 API는 가끔 호출 한도 초과(429)나 일시 장애(5xx)를 낸다. 수집 워크플로우의 재시도·실패 처리를
확인하려면 이런 응답을 '원할 때' 재현할 수 있어야 한다.

    POST /mock/faults {"target": "meta_ads", "status": 429, "count": 2, "skip": 1, "retry_after": 2}
    → meta_ads 요청 중 처음 1번은 정상, 그다음 2번은 429, 이후는 다시 정상

인증을 통과한 요청에만 적용한다 (실제 API도 보통 누구인지 확인한 뒤 호출 한도를 센다).
상태는 메모리에만 있다. mock_api가 재시작되면 사라진다.
"""

import threading
from dataclasses import asdict, dataclass
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..errors import ApiError

Target = Literal["google_ads", "meta_ads", "store_orders"]

router = APIRouter(prefix="/mock/faults", tags=["mock-faults"])
_lock = threading.Lock()


@dataclass
class Fault:
    status: int
    remaining: int  # 앞으로 실패시킬 요청 수
    skip: int  # 실패시키기 전에 정상 처리할 요청 수 (페이지 중간 실패 재현용)
    retry_after: int
    triggered: int = 0  # 지금까지 실패시킨 횟수


_faults: dict[str, Fault] = {}


class FaultRequest(BaseModel):
    target: Target
    status: Literal[429, 500, 503] = 429
    count: int = Field(1, ge=1, le=100, description="실패시킬 요청 수")
    skip: int = Field(0, ge=0, le=100, description="실패 전에 정상 처리할 요청 수")
    retry_after: int = Field(2, ge=0, le=60, description="429·503의 Retry-After 헤더(초)")


def inject(target: str):
    """라우터 dependency: 설정된 장애가 있으면 요청을 실패시킨다."""

    def dependency() -> None:
        with _lock:
            f = _faults.get(target)
            if f is None or f.remaining == 0:
                return
            if f.skip > 0:
                f.skip -= 1
                return
            f.remaining -= 1
            f.triggered += 1
            status, retry_after = f.status, f.retry_after

        if status == 429:
            raise ApiError(429, f"호출 한도를 초과했습니다. {retry_after}초 후 다시 시도하세요.",
                           headers={"Retry-After": str(retry_after)})
        if status == 503:
            raise ApiError(503, "일시적으로 서비스를 사용할 수 없습니다.",
                           headers={"Retry-After": str(retry_after)})
        raise ApiError(500, "내부 서버 오류가 발생했습니다.")

    return dependency


@router.post("", summary="장애 주입 설정 (Mock 전용)")
def set_fault(req: FaultRequest) -> dict:
    with _lock:
        _faults[req.target] = Fault(req.status, req.count, req.skip, req.retry_after)
        return {req.target: asdict(_faults[req.target])}


@router.get("", summary="장애 주입 상태 (Mock 전용)")
def get_faults() -> dict:
    with _lock:
        return {k: asdict(v) for k, v in _faults.items()}


@router.delete("", summary="장애 주입 해제 (Mock 전용)")
def clear_faults() -> dict:
    with _lock:
        n = len(_faults)
        _faults.clear()
    return {"cleared": n}
