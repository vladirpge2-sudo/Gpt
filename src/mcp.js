export const mcpTools = [
  ['list_capabilities', 'Lista capacidades expostas e sua disponibilidade', {}],
  ['summon_assistant', 'Chama ChatGPT/Dótz ou solicita diagnóstico operacional via CWC', { threadId: 'string', originAssistant: 'string', target: 'string', message: 'string' }],
  ['send_message', 'Registra mensagem e detecta menções', { threadId: 'string', originAssistant: 'string', content: 'string' }],
  ['read_shared_context', 'Lê contexto autorizado da thread', { threadId: 'string' }],
  ['save_memory', 'Salva memória versionada e deduplicada', { content: 'string' }],
  ['create_task', 'Cria tarefa vinculada à thread', { threadId: 'string', title: 'string' }],
  ['update_task', 'Atualiza tarefa com nova versão', { taskId: 'string', patch: 'object' }],
  ['attach_file', 'Registra arquivo já salvo em storage autorizado', { threadId: 'string', name: 'string', storagePath: 'string' }],
  ['report_result', 'Devolve resultado assíncrono de um handoff', { handoffId: 'string', correlationId: 'string', content: 'string' }],
  ['sync_operational_result', 'Confere recibo autenticado de diagnóstico CWC', { handoffId:'string' }],
  ['get_connector_status', 'Mostra saúde e modo dos conectores', {}],
  ['run_workflow', 'Executa fluxo aprovado', { workflowId: 'string', input: 'object' }],
  ['get_audit_history', 'Lê auditoria da conta/thread', { threadId: 'string' }]
].map(([name, description, properties]) => ({ name, description, inputSchema: { type: 'object', properties: Object.fromEntries(Object.entries(properties).map(([key, type]) => [key, { type }])), additionalProperties: true } }));

const result = value => ({ content: [{ type: 'text', text: JSON.stringify(value) }], structuredContent: value });

export async function callMcpTool(core, name, args) {
  switch (name) {
    case 'list_capabilities': return result(await core.capabilities.list(args.connectorId));
    case 'summon_assistant': return result(await core.sendMessage({ ...args, content: args.message, forceTarget: args.target }));
    case 'send_message': return result(await core.sendMessage(args));
    case 'read_shared_context': return result(await core.contextFor(args.threadId, args.userId));
    case 'save_memory': return result(await core.saveMemory(args));
    case 'create_task': return result(await core.createTask(args));
    case 'update_task': return result(await core.updateTask(args));
    case 'attach_file': return result(await core.attachFile(args));
    case 'report_result': return result(await core.reportResult(args));
    case 'sync_operational_result': return result(await core.syncOperational({userId:args.userId,handoffId:args.handoffId}));
    case 'get_connector_status': return result(await core.connectorStatus());
    case 'get_audit_history': return result(await core.store.list('audit_events', row => row.userId === args.userId && (!args.threadId || row.threadId === args.threadId)));
    case 'run_workflow': {
      const workflow = await core.store.get('workflow_templates', args.workflowId); if (!workflow || workflow.status !== 'approved') throw new Error('Fluxo inexistente ou não aprovado por Mary.');
      const run = { id: `run_${crypto.randomUUID()}`, workflowId: workflow.id, userId: args.userId, input: args.input, state: 'queued', createdAt: new Date().toISOString() };
      await core.store.insert('workflow_runs', run); return result(run);
    }
    default: throw new Error(`Ferramenta MCP desconhecida: ${name}`);
  }
}

export async function handleMcp(core, payload) {
  const base = { jsonrpc: '2.0', id: payload.id ?? null };
  try {
    if (payload.method === 'initialize') return { ...base, result: { protocolVersion: '2025-06-18', capabilities: { tools: { listChanged: false } }, serverInfo: { name: 'chat-dotz-bridge', version: '2.0.0' } } };
    if (payload.method === 'tools/list') return { ...base, result: { tools: mcpTools } };
    if (payload.method === 'tools/call') return { ...base, result: await callMcpTool(core, payload.params?.name, payload.params?.arguments ?? {}) };
    return { ...base, error: { code: -32601, message: 'Método não encontrado.' } };
  } catch (error) { return { ...base, error: { code: -32000, message: error.message } }; }
}
