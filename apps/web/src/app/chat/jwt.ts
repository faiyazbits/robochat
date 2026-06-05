/**
 * Hand-rolled HS256 JWT signer built on the Web Crypto API — zero dependencies.
 *
 * This is a **local-only dev harness** that fakes the host app's identity: the
 * standalone web app signs the same kind of token the real host would inject,
 * so the backend's `Authorization: Bearer` path is exercised end-to-end. The
 * dev secret lives in the frontend on purpose; this is never a production path.
 */

/** Base64url-encode bytes (no padding), per the JWT spec. */
function base64url(bytes: Uint8Array): string {
  let binary = '';
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

/** Base64url-encode a UTF-8 string. */
function base64urlString(value: string): string {
  return base64url(new TextEncoder().encode(value));
}

/**
 * Mint a signed HS256 JWT for `payload`, adding `iat` (now) and a short `exp`
 * (now + 1h) so the token looks real and exercises the backend's expiry path.
 */
export async function mintHs256(
  payload: Record<string, unknown>,
  secret: string,
): Promise<string> {
  const header = { alg: 'HS256', typ: 'JWT' };
  const now = Math.floor(Date.now() / 1000);
  const claims = { iat: now, exp: now + 3600, ...payload };

  const signingInput = `${base64urlString(JSON.stringify(header))}.${base64urlString(
    JSON.stringify(claims),
  )}`;

  const key = await crypto.subtle.importKey(
    'raw',
    new TextEncoder().encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign'],
  );
  const signature = await crypto.subtle.sign(
    'HMAC',
    key,
    new TextEncoder().encode(signingInput),
  );

  return `${signingInput}.${base64url(new Uint8Array(signature))}`;
}
