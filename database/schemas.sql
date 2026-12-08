-- 데이터 영역별 스키마
CREATE SCHEMA IF NOT EXISTS raw;   -- API 응답 원본 (jsonb, 실행 단위로 누적)
CREATE SCHEMA IF NOT EXISTS core;  -- 표준화된 fact / dim (자연키 UPSERT)
CREATE SCHEMA IF NOT EXISTS mart;  -- KPI·이상 감지 결과 (리포팅·알림·MCP의 조회 대상)
CREATE SCHEMA IF NOT EXISTS ops;   -- 파이프라인 실행 기록, 품질 검증, 격리, 알림 이력

COMMENT ON SCHEMA raw  IS 'API 응답 원본. 재처리·감사용으로 보존';
COMMENT ON SCHEMA core IS '매체 간 표준화된 사실·차원 테이블';
COMMENT ON SCHEMA mart IS '마케터용 KPI와 이상 감지 결과';
COMMENT ON SCHEMA ops  IS '파이프라인 운영 메타데이터';
