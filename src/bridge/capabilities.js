export class CapabilityRegistry {
  constructor(store) { this.store = store; }
  async register(connectorId, capability) {
    const row = { id: `${connectorId}:${capability.name}`, connectorId, available: true, ...capability };
    return this.store.upsert('capabilities', row, ['id']);
  }
  async list(connectorId) { return this.store.list('capabilities', row => !connectorId || row.connectorId === connectorId); }
  async setAvailability(id, available, reason = null) { return this.store.update('capabilities', id, { available, unavailableReason: reason }); }
}
