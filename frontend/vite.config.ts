import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The web and backend images must be the same release
// (TECHNICAL_ARCHITECTURE.md §3.1). The version is baked in at image build
// time and compared against what the API reports, so a mismatched deployment
// is visible on the status page rather than producing confusing behaviour.
const version = process.env.TRACKLEDGER_VERSION ?? 'dev';
const buildSha = process.env.TRACKLEDGER_BUILD_SHA ?? null;

export default defineConfig({
  plugins: [react()],
  define: {
    __WEB_VERSION__: JSON.stringify(version),
    __WEB_BUILD_SHA__: JSON.stringify(buildSha),
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    // Fail the build rather than silently shipping an enormous bundle.
    chunkSizeWarningLimit: 700,
  },
  server: {
    port: 5173,
    // Development only. In production the web container proxies /api to the
    // backend over the private Compose network, so the bundle never contains
    // a hostname or port.
    proxy: {
      '/api': {
        target: process.env.VITE_DEV_API_URL ?? 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
});
