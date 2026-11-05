import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'ECONMETRICS_')
  // Match scripts/run_demo.sh. Override only when using a separate API or mock.
  const apiTarget = env.ECONMETRICS_API_TARGET || 'http://127.0.0.1:8012'
  return {
    plugins: [react()],
    server: {
      port: 5173,
      strictPort: true,
      proxy: Object.fromEntries(['/api', '/demo', '/predict', '/apartments', '/model-inputs', '/health']
        .map((path) => [path, { target: apiTarget }])),
    },
  }
})
