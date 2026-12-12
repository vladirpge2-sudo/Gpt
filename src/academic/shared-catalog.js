const fail = (message, status) => Object.assign(new Error(message), { status });

/** Read only public academic metadata through the user's own IncluIA session. */
export function createSharedAcademicReader({
  enabled = process.env.BRIDGE_SHARED_ACADEMIC_ENABLED === 'true',
  projectUrl = process.env.SUPABASE_URL,
  publicKey = process.env.SUPABASE_ANON_KEY,
  fetchImpl = fetch,
} = {}) {
  return async ({ authorization, authMode, query, limit = 8 }) => {
    if (!enabled || !projectUrl || !publicKey) throw fail('Acervo compartilhado não configurado.', 503);
    if (authMode !== 'supabase' || typeof authorization !== 'string' || !/^Bearer [\w.-]+$/.test(authorization)) {
      throw fail('Sessão Supabase necessária para consultar o acervo.', 401);
    }
    if (typeof query !== 'string' || !query.trim() || query.length > 160 || !Number.isInteger(limit) || limit < 1 || limit > 20) {
      throw fail('Informe um tema de até 160 caracteres e limite entre 1 e 20.', 400);
    }
    const target = new URL('/rest/v1/rpc/search_academic_evidence', projectUrl);
    if (target.protocol !== 'https:' || !/^[a-z0-9]+\.supabase\.co$/.test(target.hostname) || target.username || target.password || target.port) {
      throw fail('Projeto Supabase não configurado para o acervo.', 503);
    }
    let response;
    try {
      response = await fetchImpl(target, {
        method: 'POST', redirect: 'error', signal: AbortSignal.timeout(8000),
        headers: { authorization, apikey: publicKey, 'content-type': 'application/json' },
        body: JSON.stringify({ _query: query.trim(), _limit: limit }),
      });
    } catch { throw fail('Acervo compartilhado indisponível.', 503); }
    if (response.status === 401 || response.status === 403) throw fail('A sessão não tem acesso ao acervo.', response.status);
    if (!response.ok) throw fail('Acervo compartilhado indisponível.', 503);
    let rows;
    try { rows = await response.json(); } catch { throw fail('Resposta do acervo não reconhecida.', 503); }
    if (!Array.isArray(rows)) throw fail('Resposta do acervo não reconhecida.', 503);
    const isHttpUrl = value => { try { const u = new URL(value); return u.protocol === 'https:' && !u.username && !u.password; } catch { return false; } };
    const seen = new Set();
    const records = rows.slice(0, limit).flatMap(row => {
      if (!row || typeof row.id !== 'string' || !row.id || seen.has(row.id) || typeof row.title !== 'string' ||
          !row.title || typeof row.organization !== 'string' || !isHttpUrl(row.url)) return [];
      seen.add(row.id);
      return [{
        id: row.id, title: row.title, organization: row.organization, url: row.url,
        year: Number.isInteger(row.year) ? row.year : null,
        topics: Array.isArray(row.topics) ? row.topics.filter(x => typeof x === 'string').slice(0, 30) : [],
        scope: typeof row.scope === 'string' ? row.scope : '',
        limitations: typeof row.limitations === 'string' ? row.limitations : '',
      }];
    });
    const discarded = rows.slice(0, limit).length - records.length;
    return { status: discarded ? (records.length ? 'partial' : 'rejected') : (records.length ? 'found' : 'empty'), evidenceLevel: 'verified_metadata', source: 'incluia_academic_catalog', records };
  };
}
