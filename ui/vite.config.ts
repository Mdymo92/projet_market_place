/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// L'application ne parle qu'à Kong (VITE_API_URL, http://localhost:8000 par défaut), qui autorise le CORS pour le port 5173.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, strictPort: true },
  preview: { port: 5173, strictPort: true },
  test: { environment: 'node' },
})
