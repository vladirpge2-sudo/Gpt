import { hash, id, now } from '../bridge/ids.js';

const decode = value => String(value ?? '').replaceAll('&amp;', '&').replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&quot;', '"').replaceAll('&#39;', "'").trim();
const values = (xml, tag) => [...xml.matchAll(new RegExp(`<${tag}(?:\\s[^>]*)?>([\\s\\S]*?)<\\/${tag}>`, 'gi'))].map(match => decode(match[1].replace(/<[^>]+>/g, '')));
const first = (xml, tag) => values(xml, tag)[0] ?? null;

export function parseIdentify(xml) {
  const error = first(xml, 'error'); if (error) throw new Error(`OAI-PMH: ${error}`);
  return { repositoryName: first(xml, 'repositoryName'), baseURL: first(xml, 'baseURL'), protocolVersion: first(xml, 'protocolVersion'), earliestDatestamp: first(xml, 'earliestDatestamp'), deletedRecord: first(xml, 'deletedRecord'), granularity: first(xml, 'granularity') };
}
export function parseMetadataFormats(xml) { return [...xml.matchAll(/<metadataFormat>([\s\S]*?)<\/metadataFormat>/gi)].map(match => ({ prefix: first(match[1], 'metadataPrefix'), schema: first(match[1], 'schema'), namespace: first(match[1], 'metadataNamespace') })); }
export function parseSets(xml) { return [...xml.matchAll(/<set>([\s\S]*?)<\/set>/gi)].map(match => ({ spec: first(match[1], 'setSpec'), name: first(match[1], 'setName') })); }
export function parseRecords(xml) {
  const records = [...xml.matchAll(/<record>([\s\S]*?)<\/record>/gi)].map(match => {
    const block = match[1], header = block.match(/<header(?:\s[^>]*)?>([\s\S]*?)<\/header>/i)?.[1] ?? block;
    const identifiers = values(block, '(?:dc:)?identifier');
    const persistent = identifiers.find(value => /(?:doi\.org|hdl\.handle\.net|handle\/|^10\.\d{4,9}\/)/i.test(value)) ?? identifiers[0] ?? null;
    const doi = identifiers.map(value => value.match(/10\.\d{4,9}\/[-._;()/:A-Z0-9]+/i)?.[0]).find(Boolean) ?? null;
    const handle = identifiers.find(value => /hdl\.handle\.net|handle\//i.test(value)) ?? null;
    return {
      sourceIdentifier: first(header, 'identifier'), datestamp: first(header, 'datestamp'), deleted: /status=["']deleted["']/i.test(block),
      title: first(block, '(?:dc:)?title'), creators: values(block, '(?:dc:)?creator'), subjects: values(block, '(?:dc:)?subject'), description: first(block, '(?:dc:)?description'),
      publisher: first(block, '(?:dc:)?publisher'), date: first(block, '(?:dc:)?date'), type: first(block, '(?:dc:)?type'), language: first(block, '(?:dc:)?language'), rights: values(block, '(?:dc:)?rights'),
      identifiers, persistent, doi, handle
    };
  });
  return { records, resumptionToken: first(xml, 'resumptionToken') };
}

export function dedupKey(record) {
  if (record.doi) return `doi:${record.doi.toLowerCase()}`;
  if (record.handle) return `handle:${record.handle.toLowerCase()}`;
  const standard = record.identifiers?.find(value => /(?:isbn|issn)/i.test(value)); if (standard) return `standard:${standard.toLowerCase()}`;
  return `fingerprint:${hash([record.title?.toLowerCase(), ...(record.creators ?? []).map(x => x.toLowerCase()), record.publisher?.toLowerCase(), record.date?.slice(0, 4)].filter(Boolean).join('|'))}`;
}

export class AcademicGateway {
  constructor({ store, fetchImpl = fetch }) { this.store = store; this.fetch = fetchImpl; }
  async request(source, params) {
    const url = new URL(source.baseUrl); for (const [key, value] of Object.entries(params)) if (value) url.searchParams.set(key, value);
    const response = await this.fetch(url, { headers: { accept: 'application/xml,text/xml;q=0.9' } });
    if (!response.ok) { const error = new Error(`OAI HTTP ${response.status}`); error.retryable = response.status >= 500 || response.status === 429; throw error; }
    return response.text();
  }
  async validate(source) {
    const [identifyXml, formatsXml, setsXml] = await Promise.all([
      this.request(source, { verb: 'Identify' }), this.request(source, { verb: 'ListMetadataFormats' }), this.request(source, { verb: 'ListSets' }).catch(() => '<sets/>')
    ]);
    const result = { identify: parseIdentify(identifyXml), formats: parseMetadataFormats(formatsXml), sets: parseSets(setsXml), checkedAt: now() };
    await this.store.upsert('academic_sources', { ...source, id: source.id, protocol: 'OAI-PMH', health: 'healthy', metadataFormats: result.formats, sets: result.sets, lastCheckedAt: result.checkedAt, lastFailure: null });
    return result;
  }
  async harvest(source, { from = null, until = null, set = null, metadataPrefix = 'oai_dc', maxPages = 100 } = {}) {
    const checkpoint = await this.store.find('academic_checkpoints', row => row.sourceId === source.id);
    let token = null, page = 0, collected = 0, deduplicated = 0, removed = 0, latest = checkpoint?.lastDatestamp ?? null;
    try {
      do {
        if (++page > maxPages) throw new Error('Limite de páginas excedido.');
        const params = token ? { verb: 'ListRecords', resumptionToken: token } : { verb: 'ListRecords', metadataPrefix, from: from ?? checkpoint?.overlapFrom ?? null, until, set };
        const parsed = parseRecords(await this.request(source, params)); token = parsed.resumptionToken;
        for (const record of parsed.records) {
          const key = dedupKey(record), existing = await this.store.find('academic_records', row => row.dedupKey === key);
          if (record.deleted) { if (existing) await this.store.update('academic_records', existing.id, { deletedAt: now(), updatedAt: now() }); removed++; continue; }
          const sourceRef = { sourceId: source.id, sourceIdentifier: record.sourceIdentifier, harvestedAt: now() };
          if (existing) { await this.store.update('academic_records', existing.id, { ...record, sources: [...(existing.sources ?? []).filter(item => item.sourceId !== source.id), sourceRef], updatedAt: now() }); deduplicated++; }
          else await this.store.insert('academic_records', { id: id('study'), dedupKey: key, ...record, sources: [sourceRef], fullTextStatus: 'metadata_only', createdAt: now(), updatedAt: now() });
          collected++; if (!latest || record.datestamp > latest) latest = record.datestamp;
        }
        await this.store.upsert('academic_checkpoints', { id: source.id, sourceId: source.id, resumptionToken: token, lastDatestamp: latest, overlapFrom: latest ? new Date(new Date(latest).getTime() - 86400000).toISOString().slice(0, 10) : null, updatedAt: now() });
      } while (token);
      await this.store.upsert('academic_sources', { ...source, id: source.id, health: 'healthy', lastProcessedAt: now(), checkpoint: latest, collectedCount: collected, lastFailure: null });
      return { sourceId: source.id, pages: page, collected, deduplicated, removed, checkpoint: latest };
    } catch (error) {
      await this.store.upsert('academic_sources', { ...source, id: source.id, health: 'degraded', lastFailure: error.message, lastProcessedAt: now() });
      await this.store.insert('failed_events', { id: id('failed'), kind: 'academic_harvest', sourceId: source.id, resumptionToken: token, retryable: Boolean(error.retryable), createdAt: now() });
      throw error;
    }
  }
  async search(query, limit = 10) {
    const terms = query.toLocaleLowerCase('pt-BR').split(/\s+/).filter(Boolean);
    const rows = await this.store.list('academic_records', row => !row.deletedAt);
    return rows.map(row => ({ ...row, score: terms.reduce((score, term) => score + `${row.title} ${row.description} ${(row.subjects ?? []).join(' ')}`.toLocaleLowerCase('pt-BR').split(term).length - 1, 0) })).filter(row => row.score > 0).sort((a, b) => b.score - a.score).slice(0, limit);
  }
}

export const initialAcademicSources = [{
  id: 'usp-comunicacao-educacao', institution: 'Universidade de São Paulo', repository: 'Revista Comunicação & Educação', baseUrl: 'https://www.revistas.usp.br/comueduc/oai', protocol: 'OAI-PMH', license: 'metadados conforme resposta OAI; verificar direitos por item', accessPolicy: 'público', rateLimit: 'conservador: 1 requisição por vez', health: 'unverified_runtime'
}];
