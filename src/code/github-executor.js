import { id, now } from '../bridge/ids.js';

export class GitHubCodeExecutor {
  constructor({ token = process.env.GITHUB_TOKEN, allowedRepositories = (process.env.GITHUB_ALLOWED_REPOSITORIES ?? '').split(',').map(x => x.trim()).filter(Boolean), fetchImpl = fetch, store }) { this.token = token; this.allowed = new Set(allowedRepositories); this.fetch = fetchImpl; this.store = store; }
  status() { return { available: Boolean(this.token && this.allowed.size), mode: 'github_contents_api', allowedRepositories: [...this.allowed] }; }
  async api(path, options = {}) {
    const response = await this.fetch(`https://api.github.com${path}`, { ...options, headers: { accept: 'application/vnd.github+json', authorization: `Bearer ${this.token}`, 'x-github-api-version': '2022-11-28', ...(options.headers ?? {}) } });
    const payload = await response.json().catch(() => ({})); if (!response.ok) throw new Error(payload.message ?? `GitHub HTTP ${response.status}`); return payload;
  }
  authorize(repository) { if (!this.token) throw new Error('GITHUB_TOKEN ausente.'); if (!this.allowed.has(repository)) throw new Error('Repositório fora da lista autorizada.'); }
  async executeStructuredChange({ userId, repository, title, description, files, base = 'main', runWorkflow = null }) {
    this.authorize(repository); if (!Array.isArray(files) || !files.length) throw new Error('A mudança precisa conter arquivos completos e revisados.');
    const [owner, repo] = repository.split('/'); const baseRef = await this.api(`/repos/${owner}/${repo}/git/ref/heads/${encodeURIComponent(base)}`);
    const branch = `chat-dotz/${new Date().toISOString().replace(/[:.]/g, '-').toLowerCase()}-${id('chg').slice(-8)}`;
    await this.api(`/repos/${owner}/${repo}/git/refs`, { method: 'POST', body: JSON.stringify({ ref: `refs/heads/${branch}`, sha: baseRef.object.sha }) });
    const changed = [];
    for (const file of files) {
      let current = null; try { current = await this.api(`/repos/${owner}/${repo}/contents/${file.path}?ref=${encodeURIComponent(branch)}`); } catch (error) { if (!/Not Found/i.test(error.message)) throw error; }
      const payload = { message: `${title}: ${file.path}`, content: Buffer.from(file.content).toString('base64'), branch, ...(current?.sha ? { sha: current.sha } : {}) };
      const result = await this.api(`/repos/${owner}/${repo}/contents/${file.path}`, { method: 'PUT', body: JSON.stringify(payload) }); changed.push({ path: file.path, commitSha: result.commit.sha });
    }
    if (runWorkflow) await this.api(`/repos/${owner}/${repo}/actions/workflows/${encodeURIComponent(runWorkflow)}/dispatches`, { method: 'POST', body: JSON.stringify({ ref: branch }) });
    const pr = await this.api(`/repos/${owner}/${repo}/pulls`, { method: 'POST', body: JSON.stringify({ title, body: `${description}\n\nCriado pelo Chat-to-Code Executor. A integração automática permanece bloqueada até os gates de CI e revisão de risco.`, head: branch, base, draft: true }) });
    const result = { id: id('change'), userId, repository, branch, baseSha: baseRef.object.sha, files: changed, pullRequest: pr.html_url, state: 'awaiting_ci', createdAt: now() };
    await this.store?.insert('code_changes', result); await this.store?.insert('audit_events', { id: id('audit'), type: 'code.change_created', userId, repository, branch, pullRequest: pr.number, at: now() }); return result;
  }
}
