import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The dashboard never talks to PostgreSQL and holds no secrets: it proxies
// to the FastAPI backend, which owns every credential.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      '/health': { target: 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
  build: { outDir: 'dist', sourcemap: false },
})
