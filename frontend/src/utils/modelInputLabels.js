const blocking = {
  outside_region: '청주시 흥덕구의 단지를 선택해주세요.',
  unknown_apartment: '선택한 단지를 새 자료에서 확인하지 못했습니다.',
  identity_review_required: '단지 식별 정보를 추가로 확인해야 합니다.',
  known_identity_source_conflict: '원천 자료의 식별 정보가 충돌해 적용이 보류됐습니다.',
  reported_year_mismatch: '건축년도를 선택한 단지의 기재 연도와 맞춰주세요.',
  invalid_area: '전용면적의 숫자 형식을 확인해주세요.',
  invalid_floor: '층수의 정수 형식을 확인해주세요.',
  invalid_built_year: '건축년도의 정수 형식을 확인해주세요.',
  outside_training_area: '전용면적이 후보 모델에서 관측한 범위를 벗어났습니다.',
  outside_training_floor: '층수가 후보 모델에서 관측한 범위를 벗어났습니다.',
  outside_training_built_year: '건축년도가 후보 모델에서 관측한 범위를 벗어났습니다.',
  built_year_after_request_date: '건축년도가 조회일보다 뒤에 있습니다.',
  reference_months_missing: '참조 기간에 필요한 일부 월의 자료가 없습니다.',
  snapshot_unavailable_on_requested_date: '이 자료는 선택한 조회일에 사용할 수 없었습니다.',
  dataset_selection_pending: '조회일에 사용할 자료 버전이 아직 확정되지 않았습니다.',
  selection_date_mismatch: '확정된 자료 버전의 조회일과 선택한 날짜가 다릅니다.',
  insufficient_own_history: '선택한 단지의 참조 이력이 3행 미만입니다.',
}
const warnings = {
  approval_year_unverified_keep_reported_year: '기재 건축연도를 건축물대장 승인일과 대조하지 못했습니다.',
  physical_identity_not_individually_verified: '이 단지는 개별 건축물대장 전수 검토 대상이 아닙니다.',
  quarantined_source_rows_excluded: '식별 충돌·중복 검토 대상 행을 참조에서 제외했습니다.',
}

export const blockingLabel = (code) => blocking[code] || '추가 입력 조건 확인이 필요합니다.'
export const warningLabel = (code) => warnings[code] || '추가 자료 검토 사항이 있습니다.'
