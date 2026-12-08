#!/bin/sh
# marketing DB에 DDL을 순서대로 적용한다. 모든 DDL은 멱등(IF NOT EXISTS, CREATE OR REPLACE)이라 여러 번 실행해도 안전하다.
#
# - 최초 기동: database/init/02_apply_ddl.sh가 자동 호출
# - 스키마 변경 후 수동 적용:  docker compose exec postgres sh /ddl/apply_ddl.sh
#
# 컨테이너 내부 소켓 접속은 trust 인증이라 비밀번호 없이 marketing_etl로 접속한다.
# ETL 계정으로 만들어야 객체 소유자가 marketing_etl이 된다.
set -eu

DDL_DIR=/ddl
for f in "$DDL_DIR"/schemas.sql \
         "$DDL_DIR"/ops/*.sql \
         "$DDL_DIR"/raw/*.sql \
         "$DDL_DIR"/core/*.sql \
         "$DDL_DIR"/marts/*.sql \
         "$DDL_DIR"/validation/*.sql \
         "$DDL_DIR"/grants.sql; do
  [ -f "$f" ] || continue
  echo "apply: ${f#"$DDL_DIR"/}"
  psql -v ON_ERROR_STOP=1 -q --username marketing_etl --dbname marketing -f "$f"
done
echo "DDL 적용 완료"
