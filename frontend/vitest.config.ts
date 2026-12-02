import { defineConfig, mergeConfig } from 'vitest/config';
import viteConfig from './vite.config.js';

// Vitest reads vite.config.ts on its own, so this file exists only to add the
// test block. It merges rather than redeclares, which keeps `define` in one
// place: api.ts reads __WEB_VERSION__ at module scope, so any test that
// imports it fails outright without those values.
export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      // Node by default; a DOM is a deliberate, per-file opt-in. A test that
      // needs one declares it at the top of the file with
      //   // @vitest-environment jsdom
      // so a reviewer who sees that line on a test of pure logic has a
      // question to ask. Do not flip this default to save typing: it would
      // quietly remove the pressure that keeps logic testable without a DOM.
      // jsdom and @testing-library/react are declared devDependencies since
      // ADR-0026, which also governs the shared media fake in
      // tests/support/media.ts.
      environment: 'node',
      include: ['tests/**/*.test.{ts,tsx}'],
      restoreMocks: true,
    },
  }),
);
