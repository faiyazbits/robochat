import { Injectable, inject, signal } from '@angular/core';
import { ROBOCHAT_CONFIG } from './config';
import { mintHs256 } from './jwt';

/**
 * Fakes the host app's identity in this standalone harness: the typed username
 * becomes the `user_id` claim of a locally-minted dev JWT (see `jwt.ts`).
 */
@Injectable({ providedIn: 'root' })
export class IdentityService {
  private readonly config = inject(ROBOCHAT_CONFIG);

  /** The current host username, driven by the harness input. */
  readonly username = signal<string>('');

  setUsername(name: string): void {
    this.username.set(name);
  }

  /** Mint a bearer token for the current username. */
  async token(): Promise<string> {
    const user = this.username().trim();
    if (!user) {
      throw new Error('Cannot mint a token without a username');
    }
    return mintHs256({ user_id: user }, this.config.jwtSecret);
  }
}
