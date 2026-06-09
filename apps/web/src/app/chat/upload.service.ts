import { Injectable, inject } from '@angular/core';
import { FETCH, ROBOCHAT_CONFIG } from './config';
import { IdentityService } from './identity.service';

/** One stored object returned by `POST /uploads`. */
export interface UploadedFile {
  key: string;
  url: string | null;
  filename: string;
  contentType: string;
}

/**
 * Uploads screenshot attachments to the backend `POST /uploads` endpoint.
 *
 * A plain multipart POST, decoupled from the SSE chat stream: the returned
 * object keys are held by the composer and threaded into the next `/chat`
 * request body. Authenticated with the same Bearer token as the chat stream;
 * the injected `FETCH` token lets tests stub the network like `ChatStreamService`.
 */
@Injectable({ providedIn: 'root' })
export class UploadService {
  private readonly config = inject(ROBOCHAT_CONFIG);
  private readonly fetchFn = inject(FETCH);
  private readonly identity = inject(IdentityService);

  async upload(files: File[]): Promise<UploadedFile[]> {
    const token = await this.identity.token();
    const form = new FormData();
    for (const file of files) {
      form.append('files', file, file.name);
    }
    const response = await this.fetchFn(`${this.config.apiBaseUrl}/uploads`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: form,
    });
    if (!response.ok) {
      throw new Error(`Upload failed with status ${response.status}`);
    }
    const body = (await response.json()) as { files: UploadedFile[] };
    return body.files;
  }
}
