import { hash, id, now } from './ids.js';
import { CapabilityRegistry } from './capabilities.js';
import { isOps } from './connectors/operations.js';
const OPS_RECEIPT = Symbol('ops receipt');

const mentions = [{ regex: /@(?:cwc|chat-work-codex)\b/iu, target: 'cwc' }, { regex: /@github\b/iu, target: 'github' }, { regex: /@lovable\b/iu, target: 'lovable' }, { regex: /@supabase_test\b/iu, target: 'supabase_test' }, { regex: /@supabase_native\b/iu, target: 'supabase_native' }, { regex: /@luna\b/iu, target: 'luna' }, { regex: /@chatgpt\b/iu, target: 'chatgpt' }, { regex: /@d[oó]tz\b/iu, target: 'dotz' }];
export function detectSummon(text = '') { return mentions.find(item => item.regex.test(text))?.target ?? null; }

export class BridgeCore {
  constructor({ store, connectors = [], maxHops = 2 }) {
    this.store = store; this.connectors = new Map(connectors.map(connector => [connector.id, connector])); this.maxHops = maxHops; this.capabilities = new CapabilityRegistry(store); this.opsTail = Promise.resolve();
  }
  async initialize() {
    for (const connector of this.connectors.values()) {
      const prior = await this.store.get('connectors',connector.id); if (prior?.revoked) connector.revoke();
      await this.store.upsert('connectors', { id: connector.id, label: connector.label, ...connector.status(), updatedAt: now() });
      for (const capability of connector.capabilities) await this.capabilities.register(connector.id, capability);
    }
  }
  async audit(type, data) { return this.store.insert('audit_events', { id: id('audit'), type, at: now(), ...data }); }
  async ensureThread({ threadId, userId, originAssistant }) {
    const existing = threadId ? await this.store.get('threads', threadId) : null;
    if (existing && existing.userId !== userId) throw new Error('Thread não pertence a esta conta.');
    if (existing) return existing;
    return this.store.insert('threads', { id: threadId ?? id('thread'), userId, originAssistant, createdAt: now(), updatedAt: now() });
  }
  async contextFor(threadId, userId, limit = 40) {
    const messages = (await this.store.list('messages', row => row.threadId === threadId && row.userId === userId)).sort((a, b) => a.createdAt.localeCompare(b.createdAt)).slice(-limit);
    const tasks = await this.store.list('tasks', row => row.threadId === threadId && row.userId === userId && row.status !== 'deleted');
    const files = await this.store.list('files', row => row.threadId === threadId && row.userId === userId && !row.deletedAt);
    const memories = await this.store.list('memories', row => row.userId === userId && row.status === 'active' && (row.scope === 'global' || row.threadId === threadId));
    return { messages: messages.map(({ content, author, createdAt }) => ({ content, author, createdAt })), tasks, files, memories };
  }
  async serializeOps(fn) {
    const result=this.opsTail.then(fn,fn);
    this.opsTail=result.catch(()=>{});
    return result;
  }
  async sendMessage(input) {
    const target=input.forceTarget??detectSummon(input.content);
    return isOps(target) ? this.serializeOps(()=>this.sendMessageInternal(input)) : this.sendMessageInternal(input);
  }
  async sendMessageInternal({ userId, threadId, originAssistant, content, forceTarget = null, attachments = [], correlationId = id('corr'), hop = 0, requestKey = null }) {
    if (!userId || !originAssistant || !String(content).trim()) throw new Error('userId, originAssistant e content são obrigatórios.');
    const target = forceTarget ?? detectSummon(content);
    const candidate = target ? this.connectors.get(target) : null;
    if (target && !candidate) throw new Error('Conector desconhecido.');
    if (isOps(target)) {
      candidate.authorize(userId,content);
      if (hop >= this.maxHops) return { state:'blocked', reason:'loop_guard', threadId };
    }
    const thread = await this.ensureThread({ threadId, userId, originAssistant });
    const idempotencyKey = requestKey ? hash(JSON.stringify([userId,thread.id,target,requestKey])) : null;
    if (idempotencyKey) {
      const duplicate = await this.store.find('handoffs', row => row.userId===userId && row.threadId===thread.id && row.idempotencyKey===idempotencyKey);
      if (duplicate) return {state:duplicate.state,threadId:thread.id,handoff:duplicate,duplicate:true};
    }
    const message = await this.store.insert('messages', { id: id('msg'), userId, threadId: thread.id, author: originAssistant, content: String(content), attachments, createdAt: now(), correlationId });
    if (!target) { await this.audit('message.local_only', { userId, threadId: thread.id, messageId: message.id, correlationId }); return { state: 'local_only', threadId: thread.id, message }; }
    if (hop >= this.maxHops) { await this.audit('handoff.loop_blocked', { userId, threadId: thread.id, correlationId, hop }); return { state: 'blocked', reason: 'loop_guard', threadId: thread.id }; }
    const connector = this.connectors.get(target);
    if (!connector) throw new Error(`Conector desconhecido: ${target}`);
    const deliveryKey = idempotencyKey ?? hash(`${userId}:${thread.id}:${message.id}:${target}`);
    const sequence = (await this.store.list('handoffs', row => row.threadId === thread.id && row.targetAssistant === target)).length + 1;
    const handoff = await this.store.insert('handoffs', { id: id('handoff'), userId, threadId: thread.id, messageId: message.id, originAssistant, targetAssistant: target, state: 'calling', correlationId, hop, sequence, idempotencyKey:deliveryKey, createdAt: now(), updatedAt: now() });
    const context = isOps(target) ? {messages:[],tasks:[],files:[],memories:[]} : await this.contextFor(thread.id, userId);
    await this.store.insert('context_snapshots', { id: id('ctx'), userId, threadId: thread.id, handoffId: handoff.id, correlationId, data: context, createdAt: now() });
    await this.audit('handoff.created', { userId, threadId: thread.id, handoffId: handoff.id, correlationId, target, sharedCounts: Object.fromEntries(Object.entries(context).map(([key, value]) => [key, value.length])) });
    try {
      if (!connector.status().available) throw new Error(connector.status().reason ?? 'Conector indisponível.');
      const result = await connector.send({ userId, message: content, context, correlationId, handoffId: handoff.id, idempotencyKey:deliveryKey, hop: hop + 1 });
      if (result.state === 'completed') return this.reportResult({ userId, handoffId: handoff.id, correlationId, content: result.text, providerRequestId: result.providerRequestId, real: result.real });
      const updated = await this.store.update('handoffs', handoff.id, { state: result.state, providerRequestId: result.providerRequestId ?? null, conversationUrl: result.conversationUrl ?? null, ...(isOps(target)?{deliveryState:result.deliveryState??'sent'}:{}), updatedAt: now() });
      await this.audit('handoff.working', { userId, threadId: thread.id, handoffId: handoff.id, correlationId, target });
      return { state: result.state, threadId: thread.id, handoff: updated };
    } catch (error) {
      await this.store.update('handoffs', handoff.id, { state: 'failed', errorCode: error.code ?? 'connector_error', errorMessage: error.message, updatedAt: now() });
      await this.store.insert('failed_events', { id: id('failed'), userId, handoffId: handoff.id, correlationId, attempts: 1, retryable: Boolean(error.retryable), nextAttemptAt: error.retryable ? new Date(Date.now() + 1000).toISOString() : null, createdAt: now() });
      await this.audit('handoff.failed', { userId, threadId: thread.id, handoffId: handoff.id, correlationId, errorCode: error.code ?? 'connector_error' });
      return { state: 'failed', threadId: thread.id, handoff: await this.store.get('handoffs', handoff.id), error: error.message };
    }
  }
  async reportResult({ userId, handoffId, correlationId, content, providerRequestId = null, real = false, operationalStatus = null }, authority) {
    const handoff = await this.store.get('handoffs', handoffId);
    if (!handoff || handoff.userId !== userId || handoff.correlationId !== correlationId) throw new Error('Handoff inválido ou fora do escopo.');
    if (isOps(handoff.targetAssistant) && authority !== OPS_RECEIPT) throw Object.assign(new Error('Recibo operacional precisa ser validado no canal privado.'),{status:403});
    if (handoff.state === 'completed') return { state: 'completed', threadId: handoff.threadId, handoff, duplicate: true };
    const newer = await this.store.find('handoffs', row => row.threadId === handoff.threadId && row.targetAssistant === handoff.targetAssistant && (row.sequence ?? 0) > (handoff.sequence ?? 0) && row.state === 'completed');
    const message = await this.store.insert('messages', { id: id('msg'), userId, threadId: handoff.threadId, author: handoff.targetAssistant, content: String(content), createdAt: now(), correlationId, handoffId, superseded: Boolean(newer) });
    const updated = await this.store.update('handoffs', handoffId, { state: 'completed', resultMessageId: message.id, providerRequestId, real, ...(authority===OPS_RECEIPT?{operationalStatus}:{}), superseded: Boolean(newer), updatedAt: now() });
    await this.audit('handoff.completed', { userId, threadId: handoff.threadId, handoffId, correlationId, resultMessageId: message.id, real, superseded: Boolean(newer) });
    return { state: 'completed', threadId: handoff.threadId, handoff: updated, message };
  }
  async syncOperational(input) { return this.serializeOps(()=>this.syncOperationalInternal(input)); }
  async syncOperationalInternal({userId,handoffId}) {
    const handoff=await this.store.get('handoffs',handoffId);
    if (!handoff || handoff.userId!==userId || !isOps(handoff.targetAssistant)) throw Object.assign(new Error('Handoff operacional indisponível.'),{status:404});
    if (handoff.state!=='working') return {state:handoff.state,threadId:handoff.threadId,handoff,message:handoff.resultMessageId ? await this.store.get('messages',handoff.resultMessageId) : null};
    const receipt=await this.connector(handoff.targetAssistant).receipt(handoff,userId);
    if (!receipt) return {state:'working',threadId:handoff.threadId,handoff};
    const content=receipt.status+' — '+receipt.evidence+' ('+receipt.checkedAt+')';
    return this.reportResult({userId,handoffId,correlationId:handoff.correlationId,content,providerRequestId:handoff.providerRequestId,real:receipt.status==='PASS',operationalStatus:receipt.status},OPS_RECEIPT);
  }
  async saveMemory({ userId, threadId = null, content, scope = 'project', permission = 'private', source = 'mary', author = 'mary' }) {
    const contentHash = hash(`${userId}:${scope}:${threadId ?? ''}:${content}`);
    const existing = await this.store.find('memories', row => row.contentHash === contentHash && row.status === 'active');
    if (existing) return { ...existing, duplicate: true };
    const memory = await this.store.insert('memories', { id: id('memory'), userId, threadId, content, contentHash, scope, permission, source, author, version: 1, status: 'active', createdAt: now(), updatedAt: now() });
    await this.audit('memory.saved', { userId, memoryId: memory.id, threadId, scope }); return memory;
  }
  async createTask({ userId, threadId, title, details = '' }) { return this.store.insert('tasks', { id: id('task'), userId, threadId, title, details, status: 'open', version: 1, createdAt: now(), updatedAt: now() }); }
  async updateTask({ userId, taskId, patch }) { const task = await this.store.get('tasks', taskId); if (!task || task.userId !== userId) throw new Error('Tarefa indisponível.'); return this.store.update('tasks', taskId, { ...patch, version: task.version + 1, updatedAt: now() }); }
  async attachFile({ userId, threadId, name, storagePath, mimeType, checksum }) { return this.store.insert('files', { id: id('file'), userId, threadId, name, storagePath, mimeType, checksum, createdAt: now() }); }
  async connectorStatus() { return [...this.connectors.values()].map(connector => connector.status()); }
  connector(connectorId) { const connector = this.connectors.get(connectorId); if (!connector) throw new Error('Conector inexistente.'); return connector; }
  async revokeConnector(connectorId, userId) { const connector = this.connectors.get(connectorId); if (!connector) throw new Error('Conector inexistente.'); if (isOps(connectorId)) connector.gateway.authorize(userId); connector.revoke(); await this.store.update('connectors', connectorId, { revoked: true, available: false, updatedAt: now() }); await this.audit('connector.revoked', { userId, connectorId }); }
  async exportAccount(userId) {
    const tables = ['threads', 'messages', 'context_snapshots', 'handoffs', 'memories', 'tasks', 'files', 'workflow_templates', 'workflow_runs', 'audit_events', 'failed_events', 'code_changes'];
    const data = {}; for (const table of tables) data[table] = await this.store.list(table, row => row.userId === userId);
    return { exportedAt: now(), userId, formatVersion: 1, data };
  }
  async deleteAccount(userId) {
    const tables = ['messages', 'context_snapshots', 'handoffs', 'memories', 'tasks', 'files', 'workflow_runs', 'workflow_templates', 'failed_events', 'code_changes', 'audit_events', 'threads'];
    const deleted = {}; for (const table of tables) deleted[table] = await this.store.deleteWhere(table, row => row.userId === userId);
    return { userId, deletedAt: now(), deleted };
  }
}
