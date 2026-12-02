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
      // No DOM. Component tests need jsdom and a testing library, neither of
      // which is a declared dependency, and adding one is an architectural
      // decision rather than a side effect of wiring up a test runner.
      environment: 'node',
      include: ['tests/**/*.test.{ts,tsx}'],
      restoreMocks: true,
    },
  }),
);
