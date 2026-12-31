export default async function proxy(request) {
  const token = process.env.QUENYA_ORIGIN_TOKEN;
  const base = new URL(process.env.QUENYA_AWS_ORIGIN);
  if (base.protocol !== 'https:' || !token || token.length < 32) {
    return new Response(null, { status: 503 });
  }
  const url = new URL(request.url);
  // Assign the path, never resolve an untrusted string as a hostname.
  base.pathname = url.pathname;
  base.search = url.search;
  const headers = new Headers(request.headers);
  const ip = headers.get('x-vercel-forwarded-for')?.split(',')[0].trim();
  if (!ip) return new Response(null, { status: 503 });
  for (const key of ['host', 'connection', 'content-length', 'forwarded',
    'x-real-ip', 'x-forwarded-for', 'x-forwarded-host']) headers.delete(key);
  headers.set('x-quenya-origin', token);
  headers.set('x-quenya-client', ip);
  const response = await fetch(base, {
    method: request.method, headers, redirect: 'manual', body: request.body, duplex: 'half',
  });
  const out = new Headers(response.headers);
  out.delete('x-quenya-origin');
  out.delete('content-encoding');
  out.delete('content-length');
  if (!url.pathname.startsWith('/img/')) out.set('cache-control', 'private, no-store');
  return new Response(response.body, { status: response.status, headers: out });
}

export const config = { runtime: "nodejs", matcher: ["/api/featured-outfits","/api/waitlist"] };
