# Matriz de capacidades — 11/12/2026

| Capacidade | ChatGPT oferece? | Dótz oferece? | Forma de conexão | Estado | Credencial/autorização pendente |
|---|---|---|---|---|---|
| Resposta síncrona | Sim | Não confirmada | Responses API / adaptador Dótz | ChatGPT implementado, não executado; Dótz bloqueado | `OPENAI_API_KEY`, `OPENAI_MODEL`; API oficial do Dot inexistente/indisponível |
| Gatilho assíncrono | Workspace Agent elegível | Dot não confirmado | Workspace Agents API | Implementado no adaptador compatível | API channel `agtch_…` e access token de workspace elegível |
| Devolver resposta ao mesmo chat | Sim via API própria | Somente por callback construído | MCP `report_result` | Implementado e testado com adaptador simulado | Agente publicado configurado para chamar o MCP |
| MCP remoto | Sim | Um Workspace Agent pode usar plugin MCP | `POST /mcp` | Implementado; 12 ferramentas testadas | URL HTTPS pública e autenticação do plugin |
| Memória/tarefas/arquivos compartilhados | Pela ponte | Pela ponte | Supabase + RLS | Modelo, API e testes locais implementados | Projeto Supabase de homologação e migração aplicada |
| Chat-to-Code IncluIA | Pela ponte | Pela ponte | GitHub API | Executor estruturado implementado; natural-language executor bloqueado | Token GitHub no servidor, CI e preview |
| Dados autorizados do IncluIA | Pela ponte | Pela ponte | API bidirecional existente do IncluIA | Adaptador implementado e testado com contrato simulado | URL e tokens distintos de homologação por direção |
| Coleta acadêmica | Pela ponte | Pela ponte | OAI-PMH | Coletor real implementado; teste externo bloqueado | Egress HTTPS/execução hospedada |
| Aprendizado de fluxos | Registro estruturado | Registro estruturado | workflow templates/runs | Aprovação obrigatória implementada no MCP | Nenhuma para homologação |

Nenhuma linha classificada como “implementada” equivale a integração ponta a ponta real sem credenciais e execução do provedor.
