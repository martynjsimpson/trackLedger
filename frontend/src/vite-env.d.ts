/// <reference types="vite/client" />

/** Web image version, baked in at build time by vite.config.ts. */
declare const __WEB_VERSION__: string;
/** Commit SHA of the web image build, when available. */
declare const __WEB_BUILD_SHA__: string | null;
