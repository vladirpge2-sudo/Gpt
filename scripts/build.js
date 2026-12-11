import { cp, mkdir, readFile, writeFile } from 'node:fs/promises';

await mkdir('dist/public', { recursive: true });
await cp('public', 'dist/public', { recursive: true });
const pkg = JSON.parse(await readFile('package.json', 'utf8'));
await writeFile('dist/build.json', JSON.stringify({ name: pkg.name, version: pkg.version, builtAt: new Date().toISOString() }, null, 2));
console.log('Build estático criado em dist/.');
