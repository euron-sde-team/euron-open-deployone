/**
 * The one-time confirmation token only ever exists in the browser that prepared the
 * release: the API returns it once and never again. It is kept for this tab only
 * (sessionStorage), so a second step is possible on this page and nowhere else.
 */
const key = (id: string) => `deployone.confirm.${id}`;

export function rememberToken(id: string, token: string): void {
  try {
    sessionStorage.setItem(key(id), token);
  } catch {
    /* storage blocked: the person confirms right away in the same dialog */
  }
}

export function tokenFor(id: string): string | null {
  try {
    return sessionStorage.getItem(key(id));
  } catch {
    return null;
  }
}

export function forgetToken(id: string): void {
  try {
    sessionStorage.removeItem(key(id));
  } catch {
    /* nothing to forget */
  }
}
