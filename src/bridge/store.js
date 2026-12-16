import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import { dirname } from 'node:path';

export class MemoryStore {
  constructor(seed = {}) {
    this.tables = new Map(Object.entries(seed).map(([key, rows]) => [key, structuredClone(rows)]));
  }
  rows(table) { if (!this.tables.has(table)) this.tables.set(table, []); return this.tables.get(table); }
  async insert(table, row) { const copy = structuredClone(row); this.rows(table).push(copy); await this.flush(); return structuredClone(copy); }
  async upsert(table, row, keys = ['id']) {
    const rows = this.rows(table); const index = rows.findIndex(existing => keys.every(key => existing[key] === row[key]));
    if (index >= 0) rows[index] = { ...rows[index], ...structuredClone(row) }; else rows.push(structuredClone(row));
    await this.flush(); return structuredClone(index >= 0 ? rows[index] : rows.at(-1));
  }
  async get(table, idValue) { return structuredClone(this.rows(table).find(row => row.id === idValue) ?? null); }
  async find(table, predicate) { return structuredClone(this.rows(table).find(predicate) ?? null); }
  async list(table, predicate = () => true) { return structuredClone(this.rows(table).filter(predicate)); }
  async update(table, idValue, patch) {
    const rows = this.rows(table); const index = rows.findIndex(row => row.id === idValue);
    if (index < 0) return null; rows[index] = { ...rows[index], ...structuredClone(patch) }; await this.flush(); return structuredClone(rows[index]);
  }
  async deleteWhere(table, predicate) { const before = this.rows(table); this.tables.set(table, before.filter(row => !predicate(row))); await this.flush(); return before.length - this.rows(table).length; }
  async flush() {}
  export() { return Object.fromEntries([...this.tables.entries()].map(([key, value]) => [key, structuredClone(value)])); }
}

export class JsonFileStore extends MemoryStore {
  constructor(path, seed = {}) { super(seed); this.path = path; this.flushTail = Promise.resolve(); }
  static async open(path) {
    try { return new JsonFileStore(path, JSON.parse(await readFile(path, 'utf8'))); }
    catch (error) { if (error.code !== 'ENOENT') throw error; return new JsonFileStore(path); }
  }
  async flush() {
    const snapshot=JSON.stringify(this.export(), null, 2);
    const save=async()=>{ await mkdir(dirname(this.path), { recursive: true });
      const temp = this.path+'.tmp';
      await writeFile(temp,snapshot,{mode:0o600}); await rename(temp,this.path); };
    const result=this.flushTail.then(save,save);
    this.flushTail=result.catch(()=>{});
    await result;
  }
}
