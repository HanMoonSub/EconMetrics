import { useEffect, useState } from 'react'
import { getApartmentAreas } from '../api/trial.js'

export default function AreaSelector({ apartmentId, value, onChange, error, bounds }) {
  const [state, setState] = useState({ status: 'idle', areas: [], error: '' })
  const [manual, setManual] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setManual(false)
    setState({ status: apartmentId ? 'loading' : 'idle', areas: [], error: '' })
    if (apartmentId) {
      getApartmentAreas(apartmentId, { signal: controller.signal }).then((data) => {
        if (controller.signal.aborted) return
        setState({ status: 'success', areas: data.areas, error: '' })
        if (!data.areas.length) setManual(true)
      }).catch((cause) => {
        if (!controller.signal.aborted)
          setState({ status: 'error', areas: [], error: cause.message })
      })
    }
    return () => controller.abort()
  }, [apartmentId, attempt])

  const ready = Boolean(apartmentId) && state.status === 'success'
  return <>
    <label htmlFor="area-choice">전용면적 (㎡)</label>
    <select id="area-choice" name={manual ? 'area_choice' : 'area'} value={manual ? 'manual' : value}
      disabled={!ready} aria-invalid={Boolean(error)} aria-describedby="area-help area-error"
      onChange={(event) => {
        const direct = event.target.value === 'manual'
        setManual(direct); onChange(direct ? '' : event.target.value)
      }}>
      <option value="">{!apartmentId ? '단지를 먼저 선택하세요' : state.status === 'loading'
        ? '면적 목록을 불러오는 중…' : state.status === 'error' ? '면적 목록을 확인해주세요' : '전용면적을 선택하세요'}</option>
      {state.areas.map((area) => <option key={area} value={String(area)}>{area}㎡</option>)}
      {ready && <option value="manual">직접 입력</option>}
    </select>
    {ready && manual && <>
      <label htmlFor="area">전용면적 직접 입력 (㎡)</label>
      <input id="area" name="area" type="number" inputMode="decimal" min={bounds?.min ?? 14.98}
        max={bounds?.max ?? 239.3692} step="any" value={value} placeholder="예: 84.5" required
        aria-invalid={Boolean(error)} aria-describedby="area-help area-error"
        onChange={(event) => onChange(event.target.value)} />
    </>}
    <p className="field-help" id="area-help">{state.status === 'success'
      ? state.areas.length ? '거래 기록에서 확인된 면적입니다. 목록에 없으면 직접 입력할 수 있습니다.'
        : '확인된 면적 목록이 없어 직접 입력할 수 있습니다.'
      : state.status === 'loading' ? '선택한 단지의 면적을 확인하고 있습니다.' : '단지를 선택하면 전용면적 목록이 표시됩니다.'}</p>
    {state.status === 'error' && <div className="request-error" role="alert">
      <p>{state.error}</p><button type="button" className="secondary-button" onClick={() => setAttempt((n) => n + 1)}>면적 다시 불러오기</button>
    </div>}
    <p className="field-error" id="area-error">{error}</p>
  </>
}
