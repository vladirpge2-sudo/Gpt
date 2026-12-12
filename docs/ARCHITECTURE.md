# Arquitetura do Chat Dótz

O `BridgeCore` não conhece detalhes de provedor. Os adaptadores expõem estado, capacidades e `send`. A menção ou o botão cria um handoff, um snapshot do contexto autorizado e um evento de auditoria. Sem menção ou botão, somente a mensagem local é registrada.

O ChatGPT usa a API oficial Responses. O Dótz pessoal não possui API pública confirmada. O adaptador `DotzConnector` aceita um Workspace Agent publicado com API channel e exige retorno explícito por `report_result`; ele não é apresentado como uma API do Dot.

O Supabase é o desenho de produção: Auth, PostgreSQL, Storage e RLS por proprietário. O armazenamento JSON existe apenas para homologação local. Segredos permanecem no servidor.

O `AcademicGateway` valida OAI-PMH, coleta incrementalmente, preserva checkpoint e `resumptionToken`, trata registros removidos e deduplica por DOI, Handle, identificador padrão ou fingerprint. Texto integral só deve ser baixado quando os direitos permitirem.

O `IncluiaConnector` reutiliza a API bidirecional já existente no IncluIA. Leitura e escrita usam tokens distintos, somente categorias permitidas e nunca acesso direto ao banco. O Chat Dótz não replica credenciais nem contorna as políticas do produto.

O `GitHubCodeExecutor` aceita mudança estruturada, cria branch isolada e PR draft. A geração de alterações por linguagem natural e o merge automático não são habilitados sem credenciais, CI, preview e política de risco comprovados.
