/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In development the API runs at 127.0.0.1:8000 (uvicorn) and is reached through /api,
// so the browser talks to one origin and the backend needs no CORS. A deployed build sets
// VITE_API_BASE, or keeps /api behind a rewrite (frontend/vercel.json, nginx.conf).
const API = process.env.GATEWAY_API_URL ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': { target: API, changeOrigin: true, rewrite: (path) => path.replace(/^\/api/, '') },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}', 'scripts/**/*.test.ts'],
    css: { modules: { classNameStrategy: 'non-scoped' } },
  },
})
