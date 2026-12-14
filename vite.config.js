import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// PATHWAY_API_TARGET lets a second copy of the site talk to a different API (e.g. a demo database).
const apiTarget = process.env.PATHWAY_API_TARGET || 'http://127.0.0.1:8000';

export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    strictPort: true,
    proxy: {
      '/api': { target: apiTarget, changeOrigin: true },
    },
  },
});
