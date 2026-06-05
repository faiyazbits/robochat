import { InjectionToken } from '@angular/core';

/** Runtime configuration for the chat widget. */
export interface RobochatConfig {
  /** Base URL of the Robochat API (no trailing slash). */
  apiBaseUrl: string;
  /**
   * Shared HS256 dev secret used to mint the host-identity JWT in this
   * standalone harness. Local-only — see `jwt.ts`. Must match the backend's
   * `ROBOCHAT_JWT_SECRET`.
   */
  jwtSecret: string;
}

/** DI token carrying the widget's runtime configuration. */
export const ROBOCHAT_CONFIG = new InjectionToken<RobochatConfig>('ROBOCHAT_CONFIG', {
  providedIn: 'root',
  factory: () => ({
    apiBaseUrl: 'http://localhost:8000',
    jwtSecret: 'local-dev-jwt-secret-change-me',
  }),
});

/**
 * Injectable `fetch`. Defaults to the global, and is the seam tests override
 * with a fake returning a controllable `ReadableStream`.
 */
export const FETCH = new InjectionToken<typeof fetch>('FETCH', {
  providedIn: 'root',
  factory: () => fetch.bind(globalThis),
});
