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

  const Page = pages[path]
  return <SiteLayout currentPath={path}><Page /></SiteLayout>
}
