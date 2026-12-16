import { ConnectorAdapter, ConnectorError } from './base.js';

export class DotzConnector extends ConnectorAdapter {
  constructor({ triggerId = process.env.DOTZ_WORKSPACE_AGENT_TRIGGER_ID, accessToken = process.env.DOTZ_WORKSPACE_AGENT_ACCESS_TOKEN, publicBaseUrl = process.env.PUBLIC_BASE_URL, fetchImpl = fetch } = {}) {
    super({ id: 'dotz', label: 'Dótz', capabilities: [{ name: 'respond_async', description: 'Acionar um Workspace Agent publicado e receber retorno via report_result', inputs: ['message', 'context', 'callback'], outputs: ['pending', 'result'] }] });
    this.triggerId = triggerId; this.accessToken = accessToken; this.publicBaseUrl = publicBaseUrl; this.fetch = fetchImpl;
  }
  status() {
    const configured = Boolean(this.triggerId && this.accessToken && this.publicBaseUrl);
    return { ...super.status(), available: !this.revoked && configured, mode: configured ? 'workspace_agent_callback' : 'blocked_no_dot_api', reason: configured ? null : 'Dótz não expõe API pública; faltam Workspace Agent/API channel e callback MCP.' };
  }
  async send({ message, context, correlationId, handoffId, idempotencyKey }) {
    if (this.revoked) throw new ConnectorError('Acesso do Dótz revogado.', 'revoked');
    if (!this.status().available) throw new ConnectorError(this.status().reason, 'dotz_unavailable');
    const input = [
      'Você está atendendo a um handoff do Chat Dótz.',
      `Correlação: ${correlationId}`,
      `Handoff: ${handoffId}`,
      `Solicitação: ${message}`,
      `Contexto autorizado: ${JSON.stringify(context)}`,
      `Ao concluir, use a ferramenta MCP report_result com handoffId=${handoffId}, correlationId=${correlationId} e o resultado. Não crie outro handoff.`
    ].join('\n');
    const response = await this.fetch(`https://api.chatgpt.com/v1/workspace_agents/${encodeURIComponent(this.triggerId)}/trigger`, {
      method: 'POST',
      headers: { authorization: `Bearer ${this.accessToken}`, 'content-type': 'application/json', 'idempotency-key': idempotencyKey, 'openai-beta': 'workspace_agent_runs=v1' },
      body: JSON.stringify({ conversation_key: correlationId, input })
    });
    const payload = await response.json().catch(() => ({}));
    if (response.status !== 202) throw new ConnectorError(payload.error?.message ?? `Falha HTTP ${response.status}`, 'workspace_agent_trigger_failed', response.status >= 500 || response.status === 429);
    return { state: 'working', providerRequestId: payload.run_id ?? null, conversationUrl: payload.conversation_url ?? null, real: true };
  }
}
