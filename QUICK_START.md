# Início rápido

1. Abra o MetaTrader 5.
2. Confirme que a conta está conectada.
3. Execute `run_dashboard.bat`.
4. Aguarde o navegador abrir em `http://127.0.0.1:5173`.

O inicializador cria três processos coordenados:

- worker operacional, único dono do MT5;
- API FastAPI local, sem acesso direto ao MT5;
- frontend React/Vite.

O worker publica snapshots em `data/operational_bridge/snapshot.json` e processa comandos enfileirados pela API. Após reiniciar, as automações começam **desarmadas**; use o botão de armamento depois de validar conta e snapshot.

Se o dashboard exibir `Operational worker stale`, abra `worker.log` e `api.log`. O launcher interrompe a inicialização quando o worker não publica um snapshot válido.
