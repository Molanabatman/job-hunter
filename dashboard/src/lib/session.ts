import "server-only";

// The login cookie (SPEC.md section 6, Login): signed, http-only, 30 days.
// Value: "v1.<expiry in unix seconds>.<HMAC-SHA256 signature, base64url>".
// There is one user, so the cookie holds nothing but its expiry. Changing
// SESSION_SECRET logs every device out.

export const SESSION_COOKIE = "jh_session";
export const SESSION_DAYS = 30;
const VERSION = "v1";

function secret(): string | null {
  const value = process.env.SESSION_SECRET ?? "";
  return value.length >= 32 ? value : null; // too short means not configured: fail closed
}

function b64url(bytes: ArrayBuffer): string {
  return Buffer.from(bytes).toString("base64url");
}

async function key(value: string, usage: KeyUsage): Promise<CryptoKey> {
  return crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(value),
    { name: "HMAC", hash: "SHA-256" },
    false,
    [usage],
  );
}

export async function createSessionToken(now: number = Date.now()): Promise<{ token: string; expires: Date }> {
  const s = secret();
  if (!s) throw new Error("SESSION_SECRET is missing or shorter than 32 characters");
  const exp = Math.floor(now / 1000) + SESSION_DAYS * 24 * 3600;
  const payload = `${VERSION}.${exp}`;
  const sig = await crypto.subtle.sign("HMAC", await key(s, "sign"), new TextEncoder().encode(payload));
  return { token: `${payload}.${b64url(sig)}`, expires: new Date(exp * 1000) };
}

export async function verifySessionToken(token: string | undefined, now: number = Date.now()): Promise<boolean> {
  const s = secret();
  if (!s || !token) return false;
  const parts = token.split(".");
  if (parts.length !== 3 || parts[0] !== VERSION || !/^\d{1,12}$/.test(parts[1])) return false;
  if (Number(parts[1]) * 1000 <= now) return false;
  let sig: Uint8Array<ArrayBuffer>;
  try {
    sig = new Uint8Array(Buffer.from(parts[2], "base64url"));
  } catch {
    return false;
  }
  // Only the canonical encoding counts (base64url ignores the last character's spare bits).
  if (sig.length !== 32 || Buffer.from(sig).toString("base64url") !== parts[2]) return false;
  // crypto.subtle.verify compares in constant time.
  return crypto.subtle.verify(
    "HMAC",
    await key(s, "verify"),
    sig,
    new TextEncoder().encode(`${parts[0]}.${parts[1]}`),
  );
}
