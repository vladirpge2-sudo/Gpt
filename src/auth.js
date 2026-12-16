export async function authenticate(request, { fetchImpl = fetch } = {}) {
  const authorization = request.headers.authorization ?? '';
  const token = authorization.startsWith('Bearer ') ? authorization.slice(7) : null;
  if (process.env.NODE_ENV === 'test' || process.env.BRIDGE_AUTH_MODE === 'development') {
    if (!token?.startsWith('test:')) throw Object.assign(new Error('Autenticação de homologação ausente.'), { status: 401 });
    return { id: token.slice(5), email: null, mode: 'test' };
  }
  if (!process.env.SUPABASE_URL || !process.env.SUPABASE_ANON_KEY) throw Object.assign(new Error('Supabase Auth não configurado.'), { status: 503 });
  if (!token) throw Object.assign(new Error('Sessão ausente.'), { status: 401 });
  const response = await fetchImpl(`${process.env.SUPABASE_URL}/auth/v1/user`, { headers: { authorization: `Bearer ${token}`, apikey: process.env.SUPABASE_ANON_KEY } });
  if (!response.ok) throw Object.assign(new Error('Sessão inválida ou revogada.'), { status: 401 });
  const user = await response.json(); return { id: user.id, email: user.email, mode: 'supabase' };
}
