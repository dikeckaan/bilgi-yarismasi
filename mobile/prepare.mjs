import { cp, readFile, writeFile } from 'node:fs/promises';

const endpoint = new URL(process.env.BILGI_API_URL || 'https://bilgi.kaandikec.com');
if (endpoint.protocol !== 'https:' || endpoint.href !== endpoint.origin + '/') {
  throw new Error('BILGI_API_URL yalnızca HTTPS kök adresi olmalı.');
}
await cp('../bilgi/static', 'www', {recursive:true});
const html = await readFile('www/index.html', 'utf8');
await writeFile('www/index.html', html.replaceAll('?v=__V__', '')
  .replace('<body>', `<body data-api="${endpoint.origin}">`));
