import { ConnectorAdapter, ConnectorError } from './base.js';

export class MockConnector extends ConnectorAdapter {
  constructor(id, handler = async ({ message }) => ({ state: 'completed', text: `${id}: ${message}`, real: false })) { super({ id, label: id, capabilities: [{ name: 'respond', description: 'Adaptador de homologação' }] }); this.handler = handler; this.calls = []; }
  status() { return { ...super.status(), available: !this.revoked, mode: 'simulated' }; }
  async send(input) { if (this.revoked) throw new ConnectorError('Conector revogado.', 'revoked'); this.calls.push(structuredClone(input)); return this.handler(input); }
}
