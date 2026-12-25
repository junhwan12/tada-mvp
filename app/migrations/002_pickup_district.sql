-- 이전에 저장한 운행은 NULL로 남고, 수정할 때 승차 구를 선택한다.
ALTER TABLE trips ADD COLUMN pickup_district TEXT;
