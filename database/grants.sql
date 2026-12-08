-- 읽기 전용 계정은 mart만 조회할 수 있다.
-- 뷰는 소유자(marketing_etl) 권한으로 실행되므로 reader에게 core 권한을 줄 필요가 없다.
GRANT USAGE ON SCHEMA mart TO marketing_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA mart TO marketing_reader;
-- 앞으로 mart에 생길 테이블·뷰에도 자동으로 SELECT 권한 부여
ALTER DEFAULT PRIVILEGES IN SCHEMA mart GRANT SELECT ON TABLES TO marketing_reader;
