#!/bin/sh
# 최초 기동 시 DDL을 적용한다. 실제 내용은 /ddl/apply_ddl.sh (이후 수동 재적용에도 같은 스크립트 사용)
# 주의: docker-entrypoint는 실행 권한이 없는 .sh를 source로 실행하므로 여기서 exec를 쓰면 안 된다.
sh /ddl/apply_ddl.sh
