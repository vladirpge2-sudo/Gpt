import { ConnectorAdapter, ConnectorError } from './base.js';
import { hash } from '../ids.js';

export const OPS = Object.freeze({
  cwc: 'Chat Work Codex', github: 'GitHub', lovable: 'Lovable',
  supabase_test: 'Supabase de teste', supabase_native: 'Supabase nativo',
  luna: 'Luna'
});
export const isOps = target => Object.hasOwn(OPS, target);
export const PREFIX = 'BRIDGE_OPS_V1 ';
const safeId = x => typeof x === 'string' && /^[a-zA-Z0-9_-]{1,120}$/.test(x);
const allowedStatuses = new Set(['PASS','FAIL','BLOCKED']);
const parse = body => {
  if (typeof body !== 'string' || !body.startsWith(PREFIX) || body.length > 3000) return null;
  try { return JSON.parse(body.slice(PREFIX.length)); } catch { return null; }
};

export class OperationalGateway {
  constructor({ token = process.env.BRIDGE_OPS_GITHUB_TOKEN, repository = process.env.BRIDGE_OPS_PRIVATE_REPOSITORY,
    issue = Number(process.env.BRIDGE_OPS_ISSUE), ownerId = process.env.BRIDGE_OPS_OWNER_ID,
    trustedLogin = process.env.BRIDGE_OPS_TRUSTED_LOGIN, requestLogin = process.env.BRIDGE_OPS_REQUEST_LOGIN ?? trustedLogin, fetchImpl = fetch } = {}) {
    Object.assign(this, { token, repository, issue, ownerId, trustedLogin, requestLogin, fetch: fetchImpl });
  }
  configured() { return Boolean(this.token && /^[\w.-]+\/[\w.-]+$/.test(this.repository ?? '') &&
    Number.isSafeInteger(this.issue) && this.issue > 0 && this.ownerId && this.trustedLogin); }
  authorize(userId) {
    if (!this.configured()) throw new ConnectorError('Canal operacional privado não configurado.', 'ops_unconfigured');
    if (userId !== this.ownerId) throw Object.assign(new Error('Canal operacional fora do escopo da conta.'), { status: 403 });
  }
  async api(path, options = {}) {
    const response = await this.fetch('https://api.github.com' + path, { ...options,
      redirect: 'error', signal: AbortSignal.timeout(12000),
      headers: { authorization:'Bearer '+this.token, accept:'application/vnd.github+json',
        'x-github-api-version':'2022-11-28', ...(options.body ? {'content-type':'application/json'} : {}) } });
    if (!response.ok) throw new ConnectorError('Canal operacional HTTP '+response.status,'ops_http',response.status===429||response.status>=500);
    return response.json();
  }
  async assertPrivate() {
    const repo = await this.api('/repos/'+this.repository);
    if (repo.private !== true || repo.full_name?.toLowerCase() !== this.repository.toLowerCase())
      throw new ConnectorError('Canal deve pertencer ao repositório privado configurado.', 'ops_not_private');
  }
  async comments() {
    const items = [];
    for (let page=1;page<=20;page++) {
      const list = await this.api('/repos/'+this.repository+'/issues/'+this.issue+'/comments?per_page=100&page='+page);
      if (!Array.isArray(list)) throw new ConnectorError('Resposta de canal inválida.', 'ops_invalid_response');
      items.push(...list);
      if (list.length<100) return items;
    }
    throw new ConnectorError('Limite de paginação; reconciliar o canal antes de repetir.', 'ops_page_limit');
  }
  async request({target, userId, handoffId, correlationId, idempotencyKey}) {
    this.authorize(userId);
    if (!isOps(target) || !safeId(handoffId) || !safeId(correlationId)) throw new ConnectorError('Identificador inválido.', 'ops_invalid');
    const requestId = hash([userId,target,idempotencyKey].join(':'));
    await this.assertPrivate();
    const previous = (await this.comments()).find(c => {
      const p = parse(c.body); return p?.kind==='request' && p.requestId===requestId &&
        c.user?.login?.toLowerCase()===this.requestLogin.toLowerCase() && p.target===target && p.handoffId===handoffId && p.correlationId===correlationId;
    });
    if (previous) return {state:'working',providerRequestId:requestId,real:false};
    const payload = {kind:'request',operation:'health_metadata',target,requestId,handoffId,correlationId};
    try {
      await this.api('/repos/'+this.repository+'/issues/'+this.issue+'/comments',
        {method:'POST',body:JSON.stringify({body:PREFIX+JSON.stringify(payload)})});
    } catch (err) {
      if (err.retryable || !(err instanceof ConnectorError))
        return {state:'working',providerRequestId:requestId,real:false,deliveryState:'uncertain'};
      throw err;
    }
    return {state:'working',providerRequestId:requestId,real:false,deliveryState:'sent'};
  }
  async receipt(handoff, userId) {
    this.authorize(userId);
    await this.assertPrivate();
    const result = (await this.comments()).filter(c => c.user?.login?.toLowerCase()===this.trustedLogin.toLowerCase())
      .map(c=>parse(c.body)).find(p=>p?.kind==='receipt' && p.requestId===handoff.providerRequestId &&
        p.target===handoff.targetAssistant && p.handoffId===handoff.id && p.correlationId===handoff.correlationId &&
        allowedStatuses.has(p.status) && typeof p.evidence==='string' && p.evidence.length>0 && p.evidence.length<=1000 &&
        typeof p.checkedAt==='string' && Number.isFinite(Date.parse(p.checkedAt)) && Date.parse(p.checkedAt)>=Date.parse(handoff.createdAt)-60000);
    return result ?? null;
  }
}

export class OperationalConnector extends ConnectorAdapter {
  constructor(target, gateway) {
    super({id:target,label:OPS[target],capabilities:[{name:'health_metadata',description:'Solicita diagnóstico somente leitura ao CWC pelo canal privado; sem dados de alunos.'}]});
    this.gateway=gateway;
  }
  status() {
    const ready=this.gateway.configured()&&!this.revoked;
    return {...super.status(),available:ready,mode:'private_github_issue_cwc',verified:false,
      reason:ready?'Canal configurado; confirmação somente após recibo autenticado.':'Canal privado ou credencial específica ausente.'};
  }
  authorize(userId, content) {
    this.gateway.authorize(userId);
    if (this.revoked) throw new ConnectorError('Conector revogado.', 'revoked');
    // Only explicit health probes are transported. Never transmit conversation history or arbitrary SQL.
    const clean=String(content).replace(/^\s*@[\wÀ-ÿ_-]+\s*/u,'').trim();
    if (!/^(status|diagn[oó]stico|verificar|health|conex[aã]o)?[.!?]?$/iu.test(clean))
      throw Object.assign(new Error('Nesta rota use status ou diagnóstico. Nenhuma mensagem livre é enviada ao canal operacional.'),{status:400});
  }
  async send({userId,message,handoffId,correlationId,idempotencyKey}) {
    this.authorize(userId,message);
    return this.gateway.request({target:this.id,userId,handoffId,correlationId,idempotencyKey});
  }
  async receipt(handoff,userId) {
    if (this.revoked) throw new ConnectorError('Conector revogado.','revoked');
    return this.gateway.receipt(handoff,userId);
  }
}
