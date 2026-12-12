# Início rápido

## 1. Prepare o ambiente

1. Abra o MetaTrader 5 e confirme que a conta está conectada.
2. Instale/use **Python 3.14** (`py -3.14 --version`). Neste host, `py -3` aponta para 3.15 e não é o interpretador suportado.
3. Se as dependências Python ainda não estiverem instaladas, execute:

   ```text
   install_dependencies.bat
   ```

4. Instale as dependências do frontend, caso necessário:

   ```bash
   npm install
   ```

5. Copie `.env.example` para `.env` e revise conta, servidor e caminho do MT5. O template mantém `OPERATIONAL_ALLOW_COMMANDS=false` e `NTFY_ENABLED=false`; não habilite comandos externos sem validar a intenção operacional. Revise também os limites pré-trade e a configuração Value Profile por ativo: valores preenchidos não são aceite operacional.
6. Opcional: copie `.env.ai.example` para `.env.ai` e configure os provedores desejados. Sem esse arquivo, a stack sobe, mas os recursos de IA permanecem desconfigurados/desligados.

## 2. Inicie a stack canônica

```text
run_dashboard.bat
```

Aguarde o navegador abrir em `http://127.0.0.1:5173`. O launcher reconstrói o frontend, aguarda snapshot do worker e `/health` da API e utiliza Python 3.14.

Em inicialização limpa, são **oito papéis** coordenados em sete entry points:

1. worker operacional, único dono do MT5;
2. API FastAPI local, sem acesso direto ao MT5;
3. supervisor ICT;
4. worker ICT filho do supervisor, somente leitura;
5. AI reviewer;
6. reconciliação forense;
7. calendar refresh;
8. frontend React/Vite.

O worker publica snapshots no bridge e processa comandos enfileirados pela API. O runtime em memória começa desarmado, mas `AutomationWatch` pode rearmar um plano habilitado persistido após restart/reconnect e amostra válida; falha de fechamento latched e recusa `PRE_TRADE_RISK` não são rearmadas automaticamente. **Salvar um plano habilitado também tenta armar.** Uma pré-configuração flat não deve ser confundida com uma operação que já teve posição.

## 3. Logs e parada

- Worker/API: `worker.log`, `api.log`.
- ICT/supervisor: `logs/ict_alerts.log`.
- IA: `logs/ict_ai.log`.
- Reconciliação: `logs/forensic.log`.
- Calendário: `logs/calendar.log`.
- Frontend: `web.log`.

Para encerrar a stack:

```text
stop_dashboard.bat
```

**Atenção ao alcance global:** o script encerra todas as instâncias de Vite Preview, listeners em 5173–5175/8000 e processos com os mesmos módulos, sem filtrar o diretório. Pode atingir EdgeFinder ou outro checkout; execute somente se essa parada ampla for intencional. Uma parada futura por PIDs/ownership está pendente em `docs/STATUS.md`.

Se o dashboard exibir `Operational worker stale`, comece por `worker.log` e `api.log`. O launcher interrompe a inicialização quando o worker não publica um snapshot válido. `start_services.bat` é um launcher parcial e não substitui `run_dashboard.bat`.
