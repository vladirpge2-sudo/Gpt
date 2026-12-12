import { readFile, readdir } from 'node:fs/promises';
import { join } from 'node:path';

async function files(dir) {
  const result = [];
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) result.push(...await files(path));
    else if (entry.name.endsWith('.js')) result.push(path);
  }
  return result;
}

const required = ['src/bridge/core.js', 'src/mcp.js', 'src/academic/oai.js', 'db/migrations/001_bridge_core.sql'];
for (const path of required) await readFile(path, 'utf8');
for (const path of await files('src')) {
  const source = await readFile(path, 'utf8');
  if (/\b(eval|new Function)\s*\(/.test(source)) throw new Error(`Construção insegura em ${path}`);
}
console.log(`Typecheck estrutural: ${required.length} artefatos obrigatórios presentes.`);
