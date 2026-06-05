import { mintHs256 } from './jwt';

/** Decode a base64url segment back to its JSON object. */
function decodeSegment(segment: string): Record<string, unknown> {
  const base64 = segment.replace(/-/g, '+').replace(/_/g, '/');
  return JSON.parse(atob(base64));
}

describe('mintHs256', () => {
  it('produces a three-segment token with the expected header and claims', async () => {
    const token = await mintHs256({ user_id: 'ada' }, 'local-dev-jwt-secret-change-me');

    const [headerSeg, payloadSeg, signatureSeg] = token.split('.');
    expect(headerSeg).toBeTruthy();
    expect(payloadSeg).toBeTruthy();
    expect(signatureSeg).toBeTruthy();

    const header = decodeSegment(headerSeg);
    expect(header).toEqual({ alg: 'HS256', typ: 'JWT' });

    const claims = decodeSegment(payloadSeg);
    expect(claims['user_id']).toBe('ada');
    expect(typeof claims['iat']).toBe('number');
    expect(typeof claims['exp']).toBe('number');
    expect(claims['exp'] as number).toBeGreaterThan(claims['iat'] as number);
  });

  it('produces a different signature for a different secret', async () => {
    const a = await mintHs256({ user_id: 'ada' }, 'secret-a');
    const b = await mintHs256({ user_id: 'ada' }, 'secret-b');
    expect(a.split('.')[2]).not.toBe(b.split('.')[2]);
  });
});
