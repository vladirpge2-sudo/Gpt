import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize } from 'node:path';
import { isOps } from './bridge/connectors/operations.js';
import { authenticate } from './auth.js';
import { handleMcp } from './mcp.js';
import { initialAcademicSources } from './academic/oai.js';

const mime = { '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.json': 'application/json; charset=utf-8', '.webmanifest': 'application/manifest+json' };
const json = (response, status, body, headers = {}) => { response.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', ...headers }); response.end(JSON.stringify(body)); };
async function body(request) { const chunks = []; let size = 0; for await (const chunk of request) { size += chunk.length; if (size > 2_000_000) throw Object.assign(new Error('Corpo excede 2 MB.'), { status: 413 }); chunks.push(chunk); } return chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : {}; }

export function createBridgeServer({ core, academic, codeExecutor, publicDir = join(process.cwd(), 'public'), auth = authenticate } = {}) {
  return createServer(async (request, response) => {
    const url = new URL(request.url, 'http://localhost');
    try {
      if (request.method === 'GET' && url.pathname === '/api/status') return json(response, 200, { ok: true, service: 'chat-dotz-bridge', connectors: await core.connectorStatus(), codeExecutor: codeExecutor.status(), academicSources: await core.store.list('academic_sources') });
      if (request.method === 'GET' && url.pathname === '/api/public-config') return json(response, 200, { supabaseUrl: process.env.SUPABASE_URL ?? null, supabaseAnonKey: process.env.SUPABASE_ANON_KEY ?? null, developmentAuth: process.env.BRIDGE_AUTH_MODE === 'development' });
      if (request.method === 'POST' && url.pathname === '/mcp') {
        const user = await auth(request); const payload = await body(request);
        if (payload.method === 'tools/call') payload.params = { ...payload.params, arguments: { ...(payload.params?.arguments ?? {}), userId: user.id } };
        return json(response, 200, await handleMcp(core, payload));
      }
      if (url.pathname.startsWith('/api/')) {
        const user = await auth(request); const input = request.method === 'GET' ? Object.fromEntries(url.searchParams) : await body(request);
        if (request.method === 'POST' && url.pathname === '/api/messages') return json(response, 200, await core.sendMessage({ ...input, userId: user.id }));
        if (request.method === 'GET' && url.pathname === '/api/context') return json(response, 200, await core.contextFor(input.threadId, user.id));
        if (request.method === 'POST' && url.pathname === '/api/memories') return json(response, 200, await core.saveMemory({ ...input, userId: user.id }));
        if (request.method === 'POST' && url.pathname === '/api/tasks') return json(response, 200, await core.createTask({ ...input, userId: user.id }));
        if (request.method === 'GET' && url.pathname === '/api/operations/pending') return json(response,200,(await core.store.list('handoffs',row=>row.userId===user.id && row.threadId===input.threadId && row.state==='working' && isOps(row.targetAssistant))).map(({id,targetAssistant})=>({id,targetAssistant})));
        if (request.method === 'POST' && url.pathname === '/api/operations/sync') return json(response, 200, await core.syncOperational({userId:user.id,handoffId:input.handoffId}));
        if (request.method === 'POST' && url.pathname === '/api/results') return json(response, 200, await core.reportResult({ ...input, userId: user.id }));
        if (request.method === 'GET' && url.pathname === '/api/audit') return json(response, 200, await core.store.list('audit_events', row => row.userId === user.id && (!input.threadId || row.threadId === input.threadId)));
        if (request.method === 'GET' && url.pathname === '/api/account/export') return json(response, 200, await core.exportAccount(user.id), { 'content-disposition': 'attachment; filename="chat-dotz-export.json"' });
        if (request.method === 'DELETE' && url.pathname === '/api/account') return json(response, 200, await core.deleteAccount(user.id));
        if (request.method === 'POST' && url.pathname === '/api/academic/validate') return json(response, 200, await academic.validate(input.source));
        if (request.method === 'POST' && url.pathname === '/api/academic/harvest') return json(response, 200, await academic.harvest(input.source, input.options));
        if (request.method === 'GET' && url.pathname === '/api/academic/search') return json(response, 200, await academic.search(input.q ?? '', Number(input.limit ?? 10)));
        if (request.method === 'GET' && url.pathname.startsWith('/api/incluia/')) {
          const category = decodeURIComponent(url.pathname.split('/').at(-1)); const result = await core.connector('incluia').listCategory(category, { cursor: Number(input.cursor ?? 0) });
          await core.audit('incluia.category_read', { userId: user.id, category, itemCount: result.items?.length ?? 0 }); return json(response, 200, result);
        }
        if (request.method === 'POST' && url.pathname === '/api/incluia/import') {
          const result = await core.connector('incluia').importBatch(input); await core.audit('incluia.batch_imported', { userId: user.id, recordCount: input.records?.length ?? 0 }); return json(response, 200, result);
        }
        if (request.method === 'POST' && url.pathname === '/api/code/structured-change') return json(response, 202, await codeExecutor.executeStructuredChange({ ...input, userId: user.id }));
        if (request.method === 'DELETE' && url.pathname.startsWith('/api/connectors/')) { await core.revokeConnector(decodeURIComponent(url.pathname.split('/').at(-1)), user.id); return json(response, 200, { revoked: true }); }
        return json(response, 404, { error: 'Rota não encontrada.' });
      }
      if (request.method !== 'GET') return json(response, 405, { error: 'Método não permitido.' });
      const requested = url.pathname === '/' ? 'index.html' : normalize(url.pathname).replace(/^[/\\]+/, '');
      if (requested.includes('..')) return json(response, 400, { error: 'Caminho inválido.' });
      const file = await readFile(join(publicDir, requested)); response.writeHead(200, { 'content-type': mime[extname(requested)] ?? 'application/octet-stream', 'x-content-type-options': 'nosniff' }); response.end(file);
    } catch (error) { json(response, error.status ?? 500, { error: error.message }); }
  });
}

export async function seedDefaults(store) { for (const source of initialAcademicSources) await store.upsert('academic_sources', source); }
