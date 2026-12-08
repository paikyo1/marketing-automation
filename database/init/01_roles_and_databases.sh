#!/bin/sh
# Postgres 컨테이너 최초 기동(빈 볼륨) 시 1회만 실행된다.
# 역할(계정)과 DB를 만든다. 비밀번호는 코드에 두지 않고 docker-compose가 넘긴 환경변수에서 읽는다.
#
#   admin(POSTGRES_USER)  : 슈퍼유저. 운영 작업에만 사용
#   marketing_etl         : marketing DB 소유자. n8n이 데이터를 적재할 때 사용
#   marketing_reader      : mart 스키마 읽기 전용. MCP 서버·리포팅용 (Phase 9)
#   n8n                   : n8n 메타데이터 DB(워크플로우, 실행 기록, Credential) 소유자
set -eu

: "${MARKETING_ETL_PASSWORD:?MARKETING_ETL_PASSWORD가 필요합니다}"
: "${MARKETING_READER_PASSWORD:?MARKETING_READER_PASSWORD가 필요합니다}"
: "${N8N_DB_PASSWORD:?N8N_DB_PASSWORD가 필요합니다}"

# -v 로 넘긴 값은 :'변수' 형태로 쓰면 psql이 따옴표 이스케이프까지 처리한다 (SQL 인젝션 방지)
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v etl_pw="$MARKETING_ETL_PASSWORD" \
     -v reader_pw="$MARKETING_READER_PASSWORD" \
     -v n8n_pw="$N8N_DB_PASSWORD" <<'EOSQL'
CREATE ROLE marketing_etl    LOGIN PASSWORD :'etl_pw';
CREATE ROLE marketing_reader LOGIN PASSWORD :'reader_pw';
CREATE ROLE n8n              LOGIN PASSWORD :'n8n_pw';

-- 업무 데이터 DB: ETL 계정이 소유 → 스키마·테이블을 직접 만들고 관리
ALTER DATABASE marketing OWNER TO marketing_etl;
REVOKE ALL ON DATABASE marketing FROM PUBLIC;
GRANT CONNECT ON DATABASE marketing TO marketing_reader;
-- 읽기 전용 계정은 세션 기본값도 읽기 전용 + 쿼리 시간 제한 (Phase 9, MCP 서버의 두 번째 방어선)
ALTER ROLE marketing_reader SET default_transaction_read_only = on;
ALTER ROLE marketing_reader SET statement_timeout = '10s';

-- n8n 메타데이터 DB: 업무 데이터와 분리
CREATE DATABASE n8n OWNER n8n;
REVOKE ALL ON DATABASE n8n FROM PUBLIC;
EOSQL
