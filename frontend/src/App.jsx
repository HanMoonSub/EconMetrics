import { useEffect, useState } from 'react'
import SiteLayout from './components/layout/SiteLayout.jsx'
import HomePage from './pages/home/HomePage.jsx'
import PredictPage from './pages/predict/PredictPage.jsx'
import RankingPage from './pages/ranking/RankingPage.jsx'

// Hash addresses keep page navigation separate from the existing /predict API.
const pages = { '/': HomePage, '/predict': PredictPage, '/ranking': RankingPage }
const titles = { '/': '홈', '/predict': '가격 예측', '/ranking': '집값 랭킹' }
const getPath = () => {
  const raw = window.location.hash.slice(1) || '/'
  const path = raw.split('?')[0] || '/'
  return Object.hasOwn(pages, path) ? path : '/'
}

export default function App() {
  const [path, setPath] = useState(getPath)

  useEffect(() => {
    const onHashChange = () => setPath(getPath())
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  useEffect(() => {
    document.title = `${titles[path]} | EconMetrics`
  }, [path])

  // Load Pretendard font and apply consistent typography across all elements.
  useEffect(() => {
    const fontId = 'pretendard-font-cdn'
    if (!document.getElementById(fontId)) {
      const link = document.createElement('link')
      link.id = fontId
      link.rel = 'stylesheet'
      link.href = 'https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css'
      document.head.appendChild(link)
    }

    const styleId = 'global-unified-font'
    if (!document.getElementById(styleId)) {
      const style = document.createElement('style')
      style.id = styleId
      style.textContent = `
        body, h1, h2, h3, h4, p, span, a, button, input, select, textarea {
          font-family: 'Pretendard', -apple-system, BlinkMacSystemFont, system-ui, sans-serif !important;
          letter-spacing: -0.015em;
        }
      `
      document.head.appendChild(style)
    }
  }, [])

  const Page = pages[path]
  return <SiteLayout currentPath={path}><Page /></SiteLayout>
}