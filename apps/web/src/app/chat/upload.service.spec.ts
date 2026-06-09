import { TestBed } from '@angular/core/testing';
import { FETCH, ROBOCHAT_CONFIG } from './config';
import { IdentityService } from './identity.service';
import { UploadService } from './upload.service';

describe('UploadService', () => {
  function setup(fetchFn: typeof fetch) {
    TestBed.configureTestingModule({
      providers: [
        { provide: FETCH, useValue: fetchFn },
        {
          provide: ROBOCHAT_CONFIG,
          useValue: { apiBaseUrl: 'http://test.local', jwtSecret: 'test-secret' },
        },
      ],
    });
    TestBed.inject(IdentityService).setUsername('ada');
    return TestBed.inject(UploadService);
  }

  function pngFile(name: string): File {
    return new File([new Uint8Array([1, 2, 3])], name, { type: 'image/png' });
  }

  it('POSTs multipart with the auth header and returns the stored files', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const fakeFetch = ((url: string, init?: RequestInit) => {
      calls.push({ url, init });
      return Promise.resolve(
        new Response(
          JSON.stringify({
            files: [
              {
                key: 'screenshots/ada/abc-bug.png',
                url: null,
                filename: 'bug.png',
                contentType: 'image/png',
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        ),
      );
    }) as unknown as typeof fetch;

    const service = setup(fakeFetch);
    const result = await service.upload([pngFile('bug.png')]);

    expect(result).toEqual([
      {
        key: 'screenshots/ada/abc-bug.png',
        url: null,
        filename: 'bug.png',
        contentType: 'image/png',
      },
    ]);

    expect(calls.length).toBe(1);
    expect(calls[0].url).toBe('http://test.local/uploads');
    expect(calls[0].init?.method).toBe('POST');
    const headers = calls[0].init?.headers as Record<string, string>;
    expect(headers['Authorization']).toMatch(/^Bearer .+\..+\..+$/);
    expect(calls[0].init?.body).toBeInstanceOf(FormData);
  });

  it('throws on a non-OK response', async () => {
    const fakeFetch = (() =>
      Promise.resolve(new Response('boom', { status: 413 }))) as unknown as typeof fetch;

    const service = setup(fakeFetch);
    await expectAsync(service.upload([pngFile('big.png')])).toBeRejected();
  });
});
