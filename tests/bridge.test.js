import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { BridgeCore, detectSummon } from '../src/bridge/core.js';
import { MemoryStore, JsonFileStore } from '../src/bridge/store.js';
import { MockConnector } from '../src/bridge/connectors/mock.js';

async function fixture(overrides = {}) {
  const store = overrides.store ?? new MemoryStore();
  const chatgpt = overrides.chatgpt ?? new MockConnector('chatgpt');
  const dotz = overrides.dotz ?? new MockConnector('dotz');
  const core = new BridgeCore({ store, connectors: [chatgpt, dotz], maxHops: 2 }); await core.initialize();
  return { store, chatgpt, dotz, core };
}

test('detecta as duas menções com e sem acento', () => { assert.equal(detectSummon('@Dótz veja isto'), 'dotz'); assert.equal(detectSummon('@Dotz veja isto'), 'dotz'); assert.equal(detectSummon('@ChatGPT revise'), 'chatgpt'); assert.equal(detectSummon('só conversa'), null); });

test('@Dótz chama o conector e devolve a resposta na mesma thread', async () => {
  const { core, dotz } = await fixture(); const result = await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: '@Dótz continue' });
  assert.equal(result.state, 'completed'); assert.equal(result.message.author, 'dotz'); assert.equal(dotz.calls.length, 1); assert.equal(result.message.threadId, result.threadId);
});

test('@ChatGPT chama o conector no sentido inverso', async () => {
  const { core, chatgpt } = await fixture(); const result = await core.sendMessage({ userId: 'mary', originAssistant: 'dotz', content: '@ChatGPT revise' });
  assert.equal(result.state, 'completed'); assert.equal(chatgpt.calls.length, 1); assert.equal(result.message.author, 'chatgpt');
});

test('botão usa forceTarget e o mesmo fluxo', async () => {
  const { core, dotz } = await fixture(); const result = await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: 'continue', forceTarget: 'dotz' });
  assert.equal(result.state, 'completed'); assert.equal(dotz.calls.length, 1);
});

test('sem chamado o segundo assistente não participa', async () => {
  const { core, dotz, chatgpt } = await fixture(); const result = await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: 'anote isto' });
  assert.equal(result.state, 'local_only'); assert.equal(dotz.calls.length + chatgpt.calls.length, 0);
});

test('contexto correto, arquivos e tarefas seguem vinculados à thread', async () => {
  const { core, dotz } = await fixture(); const first = await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: 'contexto inicial' });
  await core.createTask({ userId: 'mary', threadId: first.threadId, title: 'Retestar' }); await core.attachFile({ userId: 'mary', threadId: first.threadId, name: 'evidencia.pdf', storagePath: 'private/evidencia.pdf', mimeType: 'application/pdf', checksum: 'abc' });
  await core.sendMessage({ userId: 'mary', threadId: first.threadId, originAssistant: 'chatgpt', content: '@Dótz execute' });
  const context = dotz.calls[0].context; assert.equal(context.tasks[0].title, 'Retestar'); assert.equal(context.files[0].name, 'evidencia.pdf'); assert.ok(context.messages.some(item => item.content === 'contexto inicial'));
});

test('memória é idempotente e não duplica', async () => {
  const { core, store } = await fixture(); const a = await core.saveMemory({ userId: 'mary', content: 'Professor soberano', scope: 'global' }); const b = await core.saveMemory({ userId: 'mary', content: 'Professor soberano', scope: 'global' });
  assert.equal(a.id, b.id); assert.equal((await store.list('memories')).length, 1); assert.equal(b.duplicate, true);
});

test('reiniciar com JsonFileStore preserva o estado', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'chat-dotz-')); const path = join(dir, 'data.json');
  try { const firstStore = await JsonFileStore.open(path); const { core } = await fixture({ store: firstStore }); const result = await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: 'persistir' }); const secondStore = await JsonFileStore.open(path); assert.equal((await secondStore.get('threads', result.threadId)).id, result.threadId); assert.doesNotReject(() => readFile(path, 'utf8')); } finally { await rm(dir, { recursive: true, force: true }); }
});

test('falha de rede entra na fila controlada', async () => {
  const dotz = new MockConnector('dotz', async () => { const error = new Error('rede indisponível'); error.retryable = true; error.code = 'network'; throw error; }); const { core, store } = await fixture({ dotz });
  const result = await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: '@Dótz tente' }); assert.equal(result.state, 'failed'); const failed = await store.list('failed_events'); assert.equal(failed.length, 1); assert.equal(failed[0].retryable, true); assert.ok(failed[0].nextAttemptAt);
});

test('resposta atrasada não sobrescreve a mais recente', async () => {
  const dotz = new MockConnector('dotz', async () => ({ state: 'working', real: false })); const { core, store } = await fixture({ dotz });
  const a = await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: '@Dótz primeira' }); const b = await core.sendMessage({ userId: 'mary', threadId: a.threadId, originAssistant: 'chatgpt', content: '@Dótz segunda' });
  await core.reportResult({ userId: 'mary', handoffId: b.handoff.id, correlationId: b.handoff.correlationId, content: 'nova' }); const late = await core.reportResult({ userId: 'mary', handoffId: a.handoff.id, correlationId: a.handoff.correlationId, content: 'antiga' });
  assert.equal(late.message.superseded, true); assert.equal((await store.list('messages', row => row.threadId === a.threadId)).at(-1).content, 'antiga');
});

test('loop guard impede repasse infinito', async () => { const { core } = await fixture(); const result = await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: '@Dótz ciclo', hop: 2 }); assert.equal(result.state, 'blocked'); assert.equal(result.reason, 'loop_guard'); });

test('revogação interrompe imediatamente o acesso', async () => { const { core, dotz } = await fixture(); await core.revokeConnector('dotz', 'mary'); const result = await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: '@Dótz bloqueado' }); assert.equal(result.state, 'failed'); assert.equal(dotz.calls.length, 0); });

test('isolamento por conta impede leitura cruzada da thread', async () => { const { core } = await fixture(); const thread = await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: 'privado' }); await assert.rejects(() => core.sendMessage({ userId: 'outra', threadId: thread.threadId, originAssistant: 'chatgpt', content: 'invadir' }), /não pertence/); });

test('auditoria reconstrói criação e conclusão do handoff', async () => { const { core, store } = await fixture(); const result = await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: '@Dótz audite' }); const events = await store.list('audit_events', row => row.handoffId === result.handoff.id); assert.deepEqual(events.map(x => x.type), ['handoff.created', 'handoff.completed']); });

test('exportação e exclusão da conta funcionam sem atingir outra conta', async () => {
  const { core, store } = await fixture(); await core.sendMessage({ userId: 'mary', originAssistant: 'chatgpt', content: 'meu dado' }); await core.sendMessage({ userId: 'outra', originAssistant: 'chatgpt', content: 'dado alheio' });
  const exported = await core.exportAccount('mary'); assert.equal(exported.data.messages[0].content, 'meu dado'); assert.equal(exported.data.messages.some(x => x.content === 'dado alheio'), false);
  await core.deleteAccount('mary'); assert.equal((await store.list('messages', row => row.userId === 'mary')).length, 0); assert.equal((await store.list('messages', row => row.userId === 'outra')).length, 1);
});
