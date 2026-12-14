import { readFileSync } from 'node:fs'
import { Agent } from 'node:https'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const proxy = { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false } }

export default defineConfig(({ mode }) => {
  const legacy = { host: '127.0.0.1', port: 5173, strictPort: true, proxy }
  const config = {
    plugins: [react(), tailwindcss()],
    build: { rollupOptions: { input: {
      legacy: fileURLToPath(new URL('./index.html', import.meta.url)),
      target: fileURLToPath(new URL('./target.html', import.meta.url)),
    } } },
    server: legacy,
    preview: legacy,
  }
  if (mode !== 'target') return config

  const cert = readFileSync(new URL('../.local-swagger/localhost.crt', import.meta.url))
  const key = readFileSync(new URL('../.local-swagger/localhost.key', import.meta.url))
  const target = {
    host: '127.0.0.1',
    port: 5443,
    strictPort: true,
    cors: false,
    https: { cert, key },
    proxy: {
      '/api/': {
        target: 'https://127.0.0.1:8443',
        changeOrigin: false,
        secure: true,
        agent: new Agent({ ca: cert, servername: 'localhost' }),
      },
    },
  }
  return { ...config, server: target, preview: target }
})
