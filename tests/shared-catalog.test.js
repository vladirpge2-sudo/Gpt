import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createSharedAcademicReader } from '../src/academic/shared-catalog.js';
import { createBridgeServer } from '../src/app.js';

const settings = { enabled: true, projectUrl: 'https://test.supabase.co', publicKey: 'publishable-fake' };
const req = { authorization: 'Bearer synthetic.session.token', authMode: 'supabase', query: 'educação inclusiva', limit: 8 };
const row = { id: 'public-1', title: 'Educação inclusiva', organization: 'USP', url: 'https://example.org/article', year: 2026, topics: ['AEE'], privateTestField: 'never project' };

test('usa apenas a RPC do projeto e a sessão corrente; retorna metadados com proveniência', async () => {
  const read = createSharedAcademicReader({ ...settings, fetchImpl: async (url, opts) => {
    assert.equal(String(url), 'https://test.supabase.co/rest/v1/rpc/search_academic_evidence');
    assert.equal(opts.headers.authorization, req.authorization);
    assert.equal(opts.headers.apikey, settings.publicKey);
    assert.equal(opts.redirect, 'error');
    assert.deepEqual(JSON.parse(opts.body), { _query: req.query, _limit: 8 });
    return Response.json([row]);
  } });
  const result = await read(req);
  assert.equal(result.status, 'found');
  assert.equal(result.evidenceLevel, 'verified_metadata');
  assert.equal(result.records[0].url, row.url);
  assert.equal('privateTestField' in result.records[0], false);
});

test('distingue parcial, rejeitado, vazio e indisponível', async () => {
  const call = response => createSharedAcademicReader({ ...settings, fetchImpl: async () => response })(req);
  assert.equal((await call(Response.json([row, row]))).status, 'partial');
  assert.equal((await call(Response.json([{}]))).status, 'rejected');
  assert.equal((await call(Response.json([]))).status, 'empty');
  await assert.rejects(call(Response.json({}, { status: 503 })), { status: 503 });
});

test('sem habilitação ou sessão Supabase não chama a rede', async () => {
  const fetchImpl = async () => { assert.fail('não deve efetuar consulta'); };
  await assert.rejects(createSharedAcademicReader({ ...settings, enabled: false, fetchImpl })(req), { status: 503 });
  const read = createSharedAcademicReader({ ...settings, fetchImpl });
  await assert.rejects(read({ ...req, authMode: 'test' }), { status: 401 });
  await assert.rejects(read({ ...req, query: '', limit: 90 }), { status: 400 });
});

test('a rota de conhecimento não chama o conector municipal', async () => {
  const server = createBridgeServer({
    auth: async () => ({ id: 'test-user', mode: 'supabase' }),
    core: { connector: () => assert.fail('não deve acessar cadastros municipais') },
    sharedAcademicRead: async ({ query, authMode }) => ({ query, authMode }),
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const response = await fetch(new URL('/api/incluia/academic/search?q=AEE', 'http://127.0.0.1:' + server.address().port));
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { query: 'AEE', authMode: 'supabase' });
  } finally { await new Promise(resolve => server.close(resolve)); }
});
