# Código legado isolado

Esta pasta contém código histórico que não faz parte do projeto operacional.

## Regra

Não iniciar, importar, testar ou alterar estes módulos para operar o Dash atual.

O runtime oficial está na raiz do repositório e é composto por:

- `services.operational_worker`: único dono da conexão MT5;
- `api.main`: API bridge-only;
- `src/`: console React/Vite;
- `services.ict.alert_worker`: alertas somente leitura;
- `jobs.calendar_refresh`: atualização dedicada do calendário.

O código nesta pasta não é fonte de verdade para automações, ordens, estados ou validações financeiras.
