import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'url'

export default defineConfig({
  plugins: [vue()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  server: { host: '127.0.0.1', port: 5183, strictPort: true,
    proxy: { '/api': 'http://127.0.0.1:5182', '/socket.io': { target: 'http://127.0.0.1:5182', ws: true } } },
})
