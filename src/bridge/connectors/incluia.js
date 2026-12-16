import { ConnectorAdapter, ConnectorError } from './base.js';

const categories = new Set(['estudantes', 'matriculas', 'escolas', 'turmas']);
const importEntities = new Set(['schools', 'students']);

export class IncluiaConnector extends ConnectorAdapter {
  constructor({ baseUrl = process.env.INCLUIA_BASE_URL, readToken = process.env.INCLUIA_READ_TOKEN, writeToken = process.env.INCLUIA_WRITE_TOKEN, fetchImpl = fetch } = {}) {
    super({ id: 'incluia', label: 'IncluIA', capabilities: [
      { name: 'read_authorized_category', description: 'Consulta projeções autorizadas de escolas, estudantes, matrículas e turmas' },
      { name: 'import_authorized_records', description: 'Envia lote idempotente autorizado para a API municipal do IncluIA' }
    ] });
    this.baseUrl = baseUrl?.replace(/\/$/, ''); this.readToken = readToken; this.writeToken = writeToken; this.fetch = fetchImpl;
  }
  status() { const configured = Boolean(this.baseUrl && (this.readToken || this.writeToken)); return { ...super.status(), available: !this.revoked && configured, mode: 'incluia_existing_bidirectional_api', canRead: Boolean(this.readToken), canWrite: Boolean(this.writeToken), reason: configured ? null : 'URL e tokens de homologação do IncluIA ausentes.' }; }
  async request(path, { method = 'GET', token, body } = {}) {
    if (this.revoked) throw new ConnectorError('Acesso do IncluIA revogado.', 'revoked');
    if (!this.baseUrl || !token) throw new ConnectorError('Conector IncluIA sem credencial para esta direção.', 'missing_credentials');
    const response = await this.fetch(`${this.baseUrl}${path}`, { method, headers: { authorization: `Bearer ${token}`, accept: 'application/json', ...(body ? { 'content-type': 'application/json' } : {}) }, body: body ? JSON.stringify(body) : undefined, redirect: 'error' });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new ConnectorError(payload.error ?? `IncluIA HTTP ${response.status}`, 'incluia_http_error', response.status === 429 || response.status >= 500);
    return payload;
  }
  async listCategory(category, { cursor = 0 } = {}) { if (!categories.has(category)) throw new ConnectorError('Categoria não autorizada pelo contrato.', 'category_not_allowed'); return this.request(`/api/public/integrations/${category}?cursor=${Number(cursor)}`, { token: this.readToken }); }
  async importBatch(batch) {
    if (!Array.isArray(batch?.records) || batch.records.some(record => !importEntities.has(record.entity))) throw new ConnectorError('Lote contém entidade fora do contrato do IncluIA.', 'entity_not_allowed');
    return this.request('/api/public/integrations/import', { method: 'POST', token: this.writeToken, body: batch });
  }
  async send() { throw new ConnectorError('IncluIA é um sistema conectado, não um assistente invocável por menção.', 'not_an_assistant'); }
}
