import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  build: {
    target: 'es2023',
    rolldownOptions: { input: ['index.html', 'portal.html', 'drive.html', 'report.html', 'site.html'] }, // the client portal, a report's link, Google Drive and what anybody can read have pages of their own
    manifest: true, // scripts/budget.mjs reads it
    assetsInlineLimit: 0, // the page's security policy allows no data: fonts or styles
  },
  // `npm run dev` shows changes at once. Start the API with PUBLIC_URL=http://localhost:5173 on port 8080
  server: { port: 5173, strictPort: true, proxy: { '/api': 'http://127.0.0.1:8080' } },
  test: { include: ['src/**/*.test.ts'] },
})
