import { ConnectorAdapter, ConnectorError } from './base.js';

function outputText(payload) {
  if (payload.output_text) return payload.output_text;
  return (payload.output ?? []).flatMap(item => item.content ?? []).filter(item => item.type === 'output_text').map(item => item.text).join('\n');
}

export class OpenAIConnector extends ConnectorAdapter {
  constructor({ apiKey = process.env.OPENAI_API_KEY, model = process.env.OPENAI_MODEL, fetchImpl = fetch } = {}) {
    super({ id: 'chatgpt', label: 'ChatGPT', capabilities: [{ name: 'respond', description: 'Responder pelo endpoint oficial Responses', inputs: ['message', 'context'], outputs: ['text'] }] });
    this.apiKey = apiKey; this.model = model; this.fetch = fetchImpl;
  }
  status() { return { ...super.status(), available: !this.revoked && Boolean(this.apiKey && this.model), mode: 'responses_api', reason: !this.apiKey || !this.model ? 'OPENAI_API_KEY e OPENAI_MODEL ausentes' : null }; }
  async send({ message, context, correlationId }) {
    if (this.revoked) throw new ConnectorError('Acesso do ChatGPT revogado.', 'revoked');
    if (!this.apiKey || !this.model) throw new ConnectorError('ChatGPT não configurado no servidor.', 'missing_credentials');
    const response = await this.fetch('https://api.openai.com/v1/responses', {
      method: 'POST',
      headers: { 'content-type': 'application/json', authorization: `Bearer ${this.apiKey}` },
      body: JSON.stringify({ model: this.model, input: [{ role: 'system', content: 'Você participa de um handoff auditável. Responda apenas à solicitação, usando o contexto fornecido e sem inventar ações.' }, { role: 'user', content: JSON.stringify({ correlationId, context, request: message }) }] })
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new ConnectorError(payload.error?.message ?? `Falha HTTP ${response.status}`, 'openai_http_error', response.status >= 500 || response.status === 429);
    const text = outputText(payload);
    if (!text) throw new ConnectorError('Resposta vazia do ChatGPT.', 'empty_response');
    return { state: 'completed', text, providerRequestId: payload.id, real: true };
  }
}
