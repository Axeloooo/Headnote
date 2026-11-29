/**
 * The demo has no sign-in. Each browser makes up a random token once, keeps it in localStorage and
 * sends it with every API call in the `X-Headnote-Session` header; the API shows a visitor only the
 * conversations and uploads made with their token.
 */
export const SESSION_HEADER = "X-Headnote-Session";
const STORAGE_KEY = "headnote.session";
const VALID = /^[A-Za-z0-9_-]{32,128}$/;

let fallback: string | undefined;

function randomToken(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function sessionToken(): string {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved && VALID.test(saved)) return saved;
    const token = randomToken();
    window.localStorage.setItem(STORAGE_KEY, token);
    return token;
  } catch {
    // Storage blocked (private mode, disabled cookies): keep a token for this page load only.
    fallback ??= randomToken();
    return fallback;
  }
}
