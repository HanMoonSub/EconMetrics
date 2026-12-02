import { useEffect, useRef, useState } from 'react'
import { AgentFigure, ExteriorScene, InteriorScene, SkylineScene } from './StoryScenes.jsx'
import styles from './ScrollStoryHero.module.css'

const SHOWCASE_SIZE = 5

// Optional photos. Drop licensed or self-made files here to replace the illustrations.
const PHOTOS = {
  exterior: '/showcase/exterior.jpg',
  interior: '/showcase/interior.jpg',
  skyline: '/showcase/skyline.jpg',
  agent: '/showcase/agent.png',
}

// Optional scroll-scrubbed film (exterior → into the house → interior → city). When present it
// replaces the three background scenes. Prepare it with scripts/prepare_showcase_video.sh.
const STORY_VIDEO = '/showcase/story.mp4'
const STORY_POSTER = '/showcase/story-poster.jpg'
const VIDEO_RANGE = [0, 0.8]

// Scroll progress (0..1) at which each phase starts and ends.
const PHASES = {
  intro: [0, 0.12],
  zoom: [0.04, 0.34],
  interior: [0.24, 0.4],
  agent: [0.4, 0.56],
  ui: [0.54, 0.7],
  sky: [0.76, 0.92],
}

// With the film, the agent is in the footage: only the headline and the listing UI are timed.
// push: once the agent has stopped, the camera moves in on them.
const FILM_PHASES = {
  intro: [0, 0.1],
  push: [0.6, 0.82],
  ui: [0.76, 0.9],
}

const clamp01 = (value) => Math.min(1, Math.max(0, value))
const phase = (progress, [start, end]) => clamp01((progress - start) / (end - start))

export function formatManwon(manWon) {
  if (manWon === null || manWon === undefined || Number.isNaN(Number(manWon))) return '-'
  const num = Math.round(Number(manWon))
  const eok = Math.floor(num / 10000)
  const man = num % 10000
  if (eok > 0 && man > 0) return `${eok}억 ${man.toLocaleString()}만`
  if (eok > 0) return `${eok}억`
  return `${man.toLocaleString()}만`
}

function formatPeriod(criteria) {
  const start = criteria?.period_start
  const end = criteria?.period_end
  if (!start || !end) return ''
  const [sy, sm] = start.split('-').map(Number)
  const [ey, em] = end.split('-').map(Number)
  return sy === ey ? `${sy}년 ${sm}~${em}월` : `${sy}년 ${sm}월~${ey}년 ${em}월`
}

// Checks which optional photos exist so missing ones fall back to the illustrations.
function useAvailablePhotos() {
  const [available, setAvailable] = useState({})
  useEffect(() => {
    let active = true
    Object.entries(PHOTOS).forEach(([key, src]) => {
      const image = new Image()
      image.onload = () => { if (active) setAvailable((previous) => ({ ...previous, [key]: true })) }
      image.src = src
    })
    // A dev server answers missing files with index.html, so check the content type too.
    fetch(STORY_VIDEO, { method: 'HEAD' })
      .then((res) => {
        if (active && res.ok && (res.headers.get('content-type') || '').startsWith('video/')) {
          setAvailable((previous) => ({ ...previous, story: true }))
        }
      })
      .catch(() => {})
    return () => { active = false }
  }, [])
  return available
}

function Scene({ photo, src, Fallback, className, alt = '' }) {
  return photo
    ? <img className={className} src={src} alt={alt} />
    : <Fallback className={className} />
}

export default function ScrollStoryHero({ search }) {
  const [state, setState] = useState({ status: 'loading', items: [], criteria: null })
  const [active, setActive] = useState(0)
  const [reduceMotion] = useState(
    () => typeof window !== 'undefined' && Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches),
  )
  const trackRef = useRef(null)
  const videoRef = useRef(null)
  const photos = useAvailablePhotos()

  useEffect(() => {
    const controller = new AbortController()
    fetch(`/api/v1/rankings?sort=price&area_band=all&period=3m&limit=${SHOWCASE_SIZE}&offset=0`, { signal: controller.signal })
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((data) => {
        const items = Array.isArray(data?.items) ? data.items.slice(0, SHOWCASE_SIZE) : []
        setState({ status: items.length ? 'success' : 'empty', items, criteria: data?.criteria ?? null })
      })
      .catch(() => {
        if (!controller.signal.aborted) setState({ status: 'error', items: [], criteria: null })
      })
    return () => controller.abort()
  }, [])

  // Scroll position drives CSS variables directly, so scrolling does not re-render React.
  useEffect(() => {
    const track = trackRef.current
    if (!track) return undefined
    if (reduceMotion) {
      ['intro-out', 'zoom', 'interior', 'agent', 'push', 'ui', 'sky'].forEach((name) => track.style.setProperty(`--${name}`, '1'))
      return undefined
    }
    let frame = 0
    const update = () => {
      frame = 0
      const rect = track.getBoundingClientRect()
      const scrollable = rect.height - window.innerHeight
      const progress = scrollable > 0 ? clamp01(-rect.top / scrollable) : 0
      const video = videoRef.current
      const phases = video ? FILM_PHASES : PHASES
      track.style.setProperty('--progress', progress.toFixed(4))
      track.style.setProperty('--intro-out', phase(progress, phases.intro).toFixed(4))
      Object.entries(phases).forEach(([key, range]) => {
        if (key !== 'intro') track.style.setProperty(`--${key}`, phase(progress, range).toFixed(4))
      })
      track.dataset.ui = phase(progress, phases.ui) > 0.6 ? 'on' : 'off'
      if (video && video.duration) {
        const target = phase(progress, VIDEO_RANGE) * Math.max(0, video.duration - 0.05)
        if (Math.abs(video.currentTime - target) > 0.01) video.currentTime = target
      }
    }
    const schedule = () => { if (!frame) frame = requestAnimationFrame(update) }
    update()
    window.addEventListener('scroll', schedule, { passive: true })
    window.addEventListener('resize', schedule)
    return () => {
      window.removeEventListener('scroll', schedule)
      window.removeEventListener('resize', schedule)
      if (frame) cancelAnimationFrame(frame)
    }
  }, [reduceMotion])

  const apartment = state.items[active]
  const period = formatPeriod(state.criteria)
  const changeRate = apartment?.change_rate
  const predictHref = apartment
    ? `#/predict?${new URLSearchParams({ id: apartment.apartment_id, name: apartment.name, area: String(apartment.representative_area) })}`
    : '#/predict'

  return (
    <section className={reduceMotion ? `${styles.story} ${styles.still}` : styles.story} aria-labelledby="story-title">
      <div ref={trackRef} className={styles.track}>
        <div className={styles.stage}>
          {/* Background: the film when provided, otherwise three scenes back to front */}
          {photos.story ? (
            <div className={styles.videoLayer}>
              <video
                ref={videoRef}
                className={styles.fill}
                src={STORY_VIDEO}
                poster={STORY_POSTER}
                muted
                playsInline
                preload="auto"
                aria-hidden="true"
                onLoadedMetadata={(event) => {
                  if (reduceMotion) event.currentTarget.currentTime = Math.max(0, event.currentTarget.duration - 0.05)
                  else window.dispatchEvent(new Event('scroll'))
                }}
              />
            </div>
          ) : (<>
          <div className={styles.skyLayer}>
            <Scene photo={photos.skyline} src={PHOTOS.skyline} Fallback={SkylineScene} className={styles.fill} />
          </div>
          <div className={styles.interiorLayer}>
            <Scene photo={photos.interior} src={PHOTOS.interior} Fallback={InteriorScene} className={styles.fill} />
          </div>
          <div className={styles.exteriorLayer}>
            <Scene photo={photos.exterior} src={PHOTOS.exterior} Fallback={ExteriorScene} className={styles.fill} />
          </div>
          </>)}
          <div className={styles.shade} />

          {/* Intro headline over the house */}
          <div className={styles.intro}>
            <span className={styles.eyebrow}>EconMetrics Residences · 청주</span>
            <h1 id="story-title" className={styles.introTitle}>내 집 마련의 첫걸음,<br />적정가부터 확인하세요</h1>
            <span className={styles.scrollHint} aria-hidden="true">스크롤해서 둘러보기 ↓</span>
          </div>

          {/* Agent: drawn or photographed, unless the film already shows one */}
          {photos.story ? (
            apartment && (
              <p key={`say-${apartment.apartment_id}`} className={`${styles.bubble} ${styles.bubbleFilm}`}>
                {apartment.name}, 최근 거래 중앙값은 <strong>{formatManwon(apartment.median_price)}원</strong>이에요.
              </p>
            )
          ) : (
            <div className={styles.agentLayer}>
              {photos.agent
                ? <img className={styles.agent} src={PHOTOS.agent} alt="" />
                : <AgentFigure className={styles.agent} />}
              {apartment && (
                <p key={`say-${apartment.apartment_id}`} className={styles.bubble}>
                  {apartment.name}, 최근 거래 중앙값은 <strong>{formatManwon(apartment.median_price)}원</strong>이에요.
                </p>
              )}
            </div>
          )}

          {/* Listing card */}
          <article className={styles.card} aria-live="polite">
            <span className={styles.agency}>EconMetrics 데이터 중개 · {period || '최근 3개월'}</span>
            {state.status === 'loading' && <p className={styles.notice}>실거래 자료를 불러오는 중…</p>}
            {state.status === 'error' && <p className={styles.notice}>실거래 자료를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.</p>}
            {state.status === 'empty' && <p className={styles.notice}>표시할 단지가 없어요.</p>}
            {apartment && (
              <div key={apartment.apartment_id} className={styles.cardBody}>
                <span className={styles.rank}>최고가 {apartment.rank ?? active + 1}위</span>
                <h2 className={styles.name}>{apartment.name}</h2>
                <p className={styles.meta}>
                  {[apartment.district_name, apartment.dong_name].filter(Boolean).join(' ')}
                  {apartment.built_year ? ` · ${apartment.built_year}년 준공` : ''}
                </p>
                <ul className={styles.facts}>
                  <li><span>전용</span>{Number(apartment.representative_area).toFixed(1)}㎡</li>
                  <li><span>거래</span>{apartment.trade_count}건</li>
                  <li>
                    <span>㎡당</span>
                    {changeRate === null || changeRate === undefined
                      ? '-'
                      : `${changeRate > 0 ? '+' : ''}${(changeRate * 100).toFixed(1)}%`}
                  </li>
                </ul>
                <p className={styles.price}>{formatManwon(apartment.median_price)}원</p>
                <a href={predictHref} className={styles.cta}>이 단지 시세 예측 <span aria-hidden="true">→</span></a>
              </div>
            )}
          </article>

          {/* Gallery of other complexes */}
          {state.items.length > 0 && (
            <ol className={styles.gallery} aria-label="대표 단지 목록">
              {state.items.map((item, index) => (
                <li key={item.apartment_id}>
                  <button
                    type="button"
                    className={index === active ? `${styles.tile} ${styles.tileOn}` : styles.tile}
                    aria-pressed={index === active}
                    onClick={() => setActive(index)}
                  >
                    <span className={styles.tileRank}>{String(index + 1).padStart(2, '0')}</span>
                    <span className={styles.tileText}>
                      <span className={styles.tileName}>{item.name}</span>
                      <span className={styles.tileMeta}>{item.dong_name} · {formatManwon(item.median_price)}원</span>
                    </span>
                  </button>
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>

      <div className={styles.after}>
        <div className={styles.afterInner}>
          {search}
          <p className={styles.footnote}>
            집·실내·인물 그림은 연출용 이미지이며 실제 단지나 중개인이 아닙니다. 가격은 대표 전용면적 거래의 중앙값입니다.
          </p>
        </div>
      </div>
    </section>
  )
}
