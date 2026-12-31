import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    watch: {
      // Development tools can replace these generated directories while Vite is running.
      ignored: [
        '**/tmp/**',
        '**/output/**',
        '**/logs/**',
        '**/playwright-report/**',
        '**/.venv/**',
        '**/__pycache__/**',
        '**/.pytest_cache/**',
        '**/backend/{data,outputs,backups,dreamina-cli-home}/**',
      ],
    },
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
