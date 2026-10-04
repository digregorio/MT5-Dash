# Development guide

## Run the standalone frontend

From this directory:

```bash
npm install
npm run dev
```

The Vite app uses port `5174` so it does not collide with the current dashboard’s frontend port.

## Build

```bash
npm run build
```

## Planned API

The independent API will run on port `8174` and expose only read-only market-intelligence endpoints. See [`docs/API_SPEC.md`](docs/API_SPEC.md).

## Fixture-first workflow

1. Add or update a fixture under `data/fixtures`.
2. Validate it against the canonical data schema.
3. Implement or update the domain factor calculation.
4. Add a golden score test.
5. Render the fixture in the UI.
6. Add provider integration only after the fixture path is stable.

## Repository boundary

Do not import or modify the root project’s:

- MT5 worker;
- trade safety/automation services;
- operational command routes;
- account/position UI;
- notification execution paths.

If a read-only market-data adapter is needed later, implement it locally under this project and expose only canonical observations.

## Environment

Copy `.env.example` to `.env` only after provider and licensing decisions are approved. Never commit `.env` or API keys.
