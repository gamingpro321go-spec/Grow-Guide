import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { resolveBuildApiBase } from './api-base.config.js'

// The dashboard never talks to PostgreSQL and holds no secrets: it proxies
// to the FastAPI backend, which owns every credential.
export default defineConfig(() => {
  // Decide the API base here rather than letting the raw environment variable
  // flow straight into the bundle. A mistyped hostname in the hosting
  // dashboard once shipped a production build that could not reach any
  // backend, and nothing in the pipeline noticed, because the build, the
  // tests and the health checks all used the correct URL. See
  // api-base.config.js for the full reasoning.
  const { apiBase, warning, source } = resolveBuildApiBase(process.env)

  if (warning) console.warn(`\n[api base] ${warning}\n`)
  console.log(`[api base] compiled value: ${apiBase || '(runtime fallback)'} (${source})`)

  return {
    plugins: [react()],
    // Pin the compiled value so the bundle matches what was decided above,
    // whatever the environment happened to contain.
    define: {
      'import.meta.env.VITE_API_BASE_URL': JSON.stringify(apiBase),
    },
    server: {
      port: 5173,
      proxy: {
        '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true },
        '/health': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      },
    },
    build: { outDir: 'dist', sourcemap: false },
  }
})
