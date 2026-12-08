-- 이상 감지 규칙 (지표 1개 = 1행). 규칙을 코드가 아닌 데이터로 관리해 함수 수정 없이 조정한다.
--
-- ⚠️ 임계값은 학습용이다. 실제 마케팅 업무에서 보편적으로 쓰는 기준이 아니며,
--    업종·캠페인 규모·시즌에 따라 담당자와 합의해 정해야 한다.
--
-- 노이즈 방지 조건(guard): 데이터가 적은 캠페인은 작은 변화도 큰 비율로 보이므로 판정에서 제외한다.
--   min_current_cost / min_baseline_avg_cost : 평가일·기준 기간 일평균 광고비 하한 (원)
--   min_current_clicks                       : 평가일 클릭 하한
--   min_baseline_days                        : 기준 기간 7일 중 데이터가 있는 최소 일수
--   min_baseline_conversions                 : 기준 기간 전환 합계 하한 (전환 기반 지표만)
--
-- 유의성 조건(significance_z): 변화율만 보면 전환이 하루 20~30건인 캠페인은 우연만으로도 ±20% 흔들린다.
--   기준 기간 효율이 그대로였다면 기대되는 건수(전환 또는 클릭)를 구하고,
--   실제 건수가 그보다 sqrt(기대값) × z 이상 적을 때만 판정한다 (포아송 근사, z = (실제 - 기대) / sqrt(기대)).
--     cvr        : 기대 전환 = 평가일 클릭 × 기준 CVR
--     roas, cpa  : 기대 전환 = 평가일 광고비 ÷ 기준 CPA
--     ctr        : 기대 클릭 = 평가일 노출 × 기준 CTR
--   NULL이면 유의성 조건을 쓰지 않는다 (spend: 광고비는 우연이 아니라 설정이 결정한다).
--   한계: ROAS가 '객단가 하락'으로 떨어진 경우는 전환 수 기준 유의성으로 잡히지 않는다.
CREATE TABLE IF NOT EXISTS ops.anomaly_rules (
    metric                    text    PRIMARY KEY,   -- 'roas' | 'cpa' | 'spend' | 'cvr' | 'ctr' | 'conversion_value'
    metric_label              text    NOT NULL,
    label_subject             text    NOT NULL,      -- 문장용 (조사 포함): 'ROAS가', '구매 전환율이'
    direction                 text    NOT NULL CHECK (direction IN ('up', 'down')),
    threshold                 numeric NOT NULL CHECK (threshold > 0),   -- 0.30 = 30%
    enabled                   boolean NOT NULL DEFAULT true,
    min_current_cost          numeric NOT NULL DEFAULT 50000,
    min_baseline_avg_cost     numeric NOT NULL DEFAULT 50000,
    min_current_clicks        integer NOT NULL DEFAULT 30,
    min_baseline_days         integer NOT NULL DEFAULT 5,
    min_baseline_conversions  numeric,
    significance_z            numeric CHECK (significance_z > 0),
    check_items               text[]  NOT NULL DEFAULT '{}',  -- 담당자 권장 확인 사항
    description               text
);

-- 파일이 규칙의 원본이다: 다시 적용하면 파일 값으로 덮어쓴다 (DB에서 직접 바꾼 값은 사라짐)
INSERT INTO ops.anomaly_rules
    (metric, metric_label, label_subject, direction, threshold, enabled, min_baseline_conversions, significance_z,
     check_items, description)
VALUES
    ('roas', 'ROAS', 'ROAS가', 'down', 0.30, true, 30, 3.0,
     ARRAY['전환율과 객단가 중 어느 쪽이 변했는지 구분', '랜딩 페이지·결제 단계 오류 여부', '전환 추적(태그) 누락 여부'],
     '광고비 대비 기여 매출 30% 이상 감소'),
    ('cpa', 'CPA', 'CPA가', 'up', 0.30, true, 30, 3.0,
     ARRAY['CPC 상승(입찰·경쟁)인지 전환율 하락인지 구분', '입찰 전략·타깃 변경 이력'],
     '전환당 비용 30% 이상 증가'),
    ('spend', '광고비', '광고비가', 'up', 0.50, true, NULL, NULL,
     ARRAY['예산·입찰가 설정 변경 이력', 'CPM 상승(경쟁 심화) 여부', '의도한 증액인지 담당자 확인'],
     '일 광고비 50% 이상 증가'),
    ('cvr', '구매 전환율', '구매 전환율이', 'down', 0.20, true, 30, 3.0,
     ARRAY['랜딩 페이지 오류·로딩 속도', '상품 재고·가격 변동', '전환 추적(태그) 누락 여부'],
     '클릭 대비 구매 전환율 20% 이상 감소'),
    ('ctr', 'CTR', 'CTR이', 'down', 0.30, false, NULL, 3.0,
     ARRAY['소재 노출 빈도(피로도)', '타깃·게재 위치 변경'],
     '클릭률 30% 이상 감소 (기본 비활성)'),
    ('conversion_value', '광고 기여 매출', '광고 기여 매출이', 'down', 0.40, false, 30, NULL,
     ARRAY['광고비 감소에 따른 자연스러운 감소인지 확인', '자사몰 실제 매출 추이와 비교'],
     '일 기여 매출 40% 이상 감소 (기본 비활성)')
ON CONFLICT (metric) DO UPDATE SET
    metric_label = EXCLUDED.metric_label, label_subject = EXCLUDED.label_subject,
    direction = EXCLUDED.direction, threshold = EXCLUDED.threshold, enabled = EXCLUDED.enabled,
    min_baseline_conversions = EXCLUDED.min_baseline_conversions, significance_z = EXCLUDED.significance_z,
    check_items = EXCLUDED.check_items, description = EXCLUDED.description;

COMMENT ON TABLE ops.anomaly_rules IS '이상 감지 규칙과 임계값(학습용). 파일 재적용 시 덮어씀';
