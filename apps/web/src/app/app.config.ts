import { ApplicationConfig, provideZoneChangeDetection } from '@angular/core';
import { provideRouter } from '@angular/router';

import { routes } from './app.routes';
import { FETCH, ROBOCHAT_CONFIG } from './chat/config';

export const appConfig: ApplicationConfig = {
  providers: [
    provideZoneChangeDetection({ eventCoalescing: true }),
    provideRouter(routes),
    {
      provide: ROBOCHAT_CONFIG,
      useValue: {
        apiBaseUrl: 'http://localhost:8000',
        jwtSecret: 'local-dev-jwt-secret-change-me',
      },
    },
    { provide: FETCH, useValue: fetch.bind(globalThis) },
  ],
};
