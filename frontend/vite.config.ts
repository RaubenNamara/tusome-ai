import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5190,
    strictPort: true,
    // Only Tusome may show Tusome AI in a frame (its "Akili AI" page). On the VM the web server
    // sends the same header, with the live Tusome address: set TUSOME_FRAME_ANCESTORS.
    headers: {
      'Content-Security-Policy': `frame-ancestors 'self' ${process.env.TUSOME_FRAME_ANCESTORS ?? 'http://localhost:3000 http://localhost'}`,
    },
    proxy: { '/api': 'http://127.0.0.1:8090' },
  },
})
