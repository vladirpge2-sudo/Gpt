import { createHash, randomUUID } from 'node:crypto';

export const id = (prefix) => `${prefix}_${randomUUID().replaceAll('-', '')}`;
export const hash = (value) => createHash('sha256').update(String(value)).digest('hex');
export const now = () => new Date().toISOString();
