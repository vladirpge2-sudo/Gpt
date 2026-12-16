# Chat Dótz — Bridge Core

Ponte bidirecional, independente por padrão, entre ChatGPT e Dótz. O segundo assistente só participa por menção (`@ChatGPT`, `@Dótz`) ou pelo botão **Chamar o outro**.

## Estado técnico verificado

- Bridge Core, adaptadores, handoff, contexto, capacidades, memória, tarefas, arquivos, auditoria, idempotência, retry e loop guard implementados.
- API REST e servidor MCP com 12 ferramentas implementados.
- Interface PWA responsiva em português, com autenticação Supabase e estados de conexão.
- Migração PostgreSQL/Supabase com pgvector, busca textual, RLS, trilha de autoria e catálogo acadêmico.
- ChatGPT: adaptador real para Responses API, dependente de credencial e modelo configurados no servidor.
- Dótz pessoal: bloqueado por ausência de API pública confirmada. Há adaptador real compatível com Workspace Agent publicado + API channel + callback MCP `report_result`, que não deve ser confundido com uma API do Dot.
- Academic Gateway: OAI-PMH incremental implementado; endpoint da Revista Comunicação & Educação/USP registrado, mas a coleta externa real não foi executada neste ambiente.
- Chat-to-Code: criação real de branch e PR via GitHub Contents API implementada para mudanças estruturadas; geração autônoma por linguagem natural e integração automática permanecem desativadas até credenciais e gates de CI/preview.

## Executar

```bash
cp .env.example .env
npm run verify
BRIDGE_AUTH_MODE=development npm start
```

Abra `http://localhost:3000`. Em homologação, o formulário aceita qualquer e-mail e cria apenas um token local `test:`. Em produção, configure Supabase e nunca habilite `BRIDGE_AUTH_MODE=development`.

## Publicar com segurança

1. Crie um Supabase de homologação separado e aplique `db/migrations/001_bridge_core.sql`.
2. Configure apenas segredos de homologação no servidor.
3. Execute `npm run verify`.
4. Publique a branch de homologação e valide Auth/RLS com duas contas reais.
5. Configure ChatGPT Responses e, se elegível, um Workspace Agent Dótz com callback MCP.
6. Só depois promova a mesma revisão; mantenha a versão anterior pronta para rollback.

### Integração operacional com CWC
O canal existente pode encaminhar diagnósticos para o Chat Work Codex e receber recibos, usando somente uma issue de um repositório privado expressamente autorizado. Consulte a seção de diagnóstico em docs/API.md. A configuração não comprova conexão; um recibo só é concluído quando correlacionado e validado. A conexão com os conectores oficiais ocorre na sessão CWC; o aplicativo não recebe tokens Supabase/Lovable de outros sistemas. Luna permanece uma rota de diagnóstico até que uma inferência autenticada seja comprovada. Nenhum ambiente de produção é alterado por essas rotas.
