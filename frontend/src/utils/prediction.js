const numberFormat = new Intl.NumberFormat('ko-KR')

export function validatePredictionInput(form, currentYear = new Date().getFullYear()) {
  const errors = {}
  const values = Object.fromEntries(
    ['area', 'floor', 'built_year'].map((name) => [name, Number(form[name])]),
  )

  if (String(form.area ?? '').trim() === '' || !Number.isFinite(values.area)
      || values.area <= 0 || values.area > 1000) {
    errors.area = '전용면적은 0보다 크고 1,000㎡ 이하로 입력해주세요.'
  }
  if (String(form.floor ?? '').trim() === '' || !Number.isInteger(values.floor)
      || values.floor < 1 || values.floor > 100) {
    errors.floor = '층수는 1~100 사이의 정수로 입력해주세요.'
  }
  if (String(form.built_year ?? '').trim() === '' || !Number.isInteger(values.built_year)
      || values.built_year < 1900 || values.built_year > currentYear) {
    errors.built_year = `건축년도는 1900~${currentYear}년 사이의 정수로 입력해주세요.`
  }

  return { values, errors }
}

export function formatPriceManwon(price) {
  if (!Number.isFinite(price) || price <= 0 || !Number.isSafeInteger(Math.round(price * 10000))) {
    throw new RangeError('유효한 예상 금액이 아닙니다.')
  }
  const rounded = Math.round(price)
  if (rounded === 0) {
    const won = Math.round(price * 10000)
    return won === 0 ? '1원 미만' : `${numberFormat.format(won)}원`
  }
  const eok = Math.floor(rounded / 10000)
  const manwon = rounded % 10000
  return [eok ? `${numberFormat.format(eok)}억` : '',
    manwon ? `${numberFormat.format(manwon)}만` : ''].filter(Boolean).join(' ') + ' 원'
}
