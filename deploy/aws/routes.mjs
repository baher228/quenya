import { readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));
const match = {
  frontend: ['/api/:path*', '/img/:path*'],
  marketing: ['/api/featured-outfits', '/api/waitlist'],
};
const [site, dir] = process.argv.slice(2);
if (!Object.hasOwn(match, site) || !dir || resolve(dir) === resolve(root, site)) {
  throw Error('Specify frontend or marketing and a separate fresh deployment copy');
}
const file = join(dir, 'vercel.json');
const config = JSON.parse(readFileSync(file, 'utf8'));
if (config.rewrites.some(r => match[site].includes(r.source) || r.destination.includes('hstgr.cloud'))) {
  throw Error('Unexpected API rewrite in site configuration');
}
const middleware = readFileSync(new URL('origin.mjs', import.meta.url), 'utf8').replaceAll('\r\n', '\n');
writeFileSync(join(dir, 'middleware.js'), middleware +
  '\nexport const config = { runtime: "nodejs", matcher: ' + JSON.stringify(match[site]) + ' };\n', { flag: 'wx' });
