/** `/q/{code}`: the short link a machine QR code can carry (brief 132). The code is the machine label's token
 *  (brief 110), so it resolves exactly like `/floor/t/{token}`. Served as `redirects()` in next.config.ts: no new
 *  app route. A code that cannot be a label token goes to the floor app. Temporary (307): a label can be revoked. */
export const QR_PATH_RE = "[A-Za-z0-9_-]{22,64}";  // same as TOKEN_RE in ./logic

export interface QrRedirect { source: string; destination: string; permanent: false }

export function qrRedirects(): QrRedirect[] {
  return [
    { source: `/q/:code(${QR_PATH_RE})`, destination: "/floor/t/:code", permanent: false },
    { source: "/q/:rest*", destination: "/floor", permanent: false },
  ];
}
