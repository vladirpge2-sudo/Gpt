# Relatório de testes — 11/12/2026

Comando: `npm run verify`

Resultado: **26 aprovados, 0 falhas, 0 pulados**. Lint, verificação estrutural e build também aprovados.

## Cobertura aprovada com adaptadores simulados/ambiente local

1. `@Dótz` a partir do ChatGPT.
2. `@ChatGPT` a partir do Dótz.
3. Botão/`forceTarget` pelo mesmo fluxo.
4. Ausência de participação sem chamado.
5. Contexto correto.
6. Arquivos e tarefas vinculados à thread.
7. Memória idempotente.
8. Persistência após reinício.
9. Falha de rede e fila controlada.
10. Resposta atrasada marcada como superada, sem substituir a nova.
11. Loop guard.
12. Revogação imediata.
13. Isolamento lógico entre contas.
14. Exportação e exclusão sem atingir outra conta.
15. Auditoria de criação e conclusão.
16. PWA responsiva, manifest e controles móveis.
17. OAI-PMH: Identify, formatos, paginação com token opaco, checkpoint, dedup e retomada.
18. MCP: as 12 ferramentas exigidas.

## Não comprovado como real

- Chamada real ChatGPT → Dótz → mesma thread.
- Chamada real Dótz → ChatGPT → mesma thread.
- RLS com JWTs reais de um Supabase de homologação.
- Coleta externa do endpoint OAI-PMH cadastrado.
- Alteração autônoma do IncluIA por linguagem natural, CI remoto e prévia.

Esses itens não foram convertidos em “PASS”; dependem das interfaces e credenciais listadas na matriz.
