import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Built files are served by FastAPI under /ui. `npm run dev` proxies the API to it.
export default defineConfig({
  base: '/ui/',
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
})
