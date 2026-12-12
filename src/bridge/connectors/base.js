export class ConnectorError extends Error {
  constructor(message, code = 'connector_error', retryable = false) { super(message); this.name = 'ConnectorError'; this.code = code; this.retryable = retryable; }
}

export class ConnectorAdapter {
  constructor({ id, label, capabilities = [] }) { this.id = id; this.label = label; this.capabilities = capabilities; this.revoked = false; }
  status() { return { id: this.id, label: this.label, available: !this.revoked, revoked: this.revoked, mode: 'contract' }; }
  revoke() { this.revoked = true; }
  restore() { this.revoked = false; }
  async send() { throw new ConnectorError('Conector sem implementação.', 'not_implemented'); }
}
