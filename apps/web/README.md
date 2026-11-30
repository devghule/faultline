# apps/web

Incident UI: React 19 + Vite + TanStack Query, TypeScript strict.

```bash
task web:dev      # http://localhost:5173, /api/* is proxied to the Faultline API on :8000
task web:check    # prettier, eslint (strict type-checked), tsc, vitest, build (same as CI)
```

Layout: `components/` (UI), `hooks/` (React Query hooks), `services/` (API calls),
`types/` (API contracts), `lib/` (http client, query client). Keep pages thin.

TypeScript is pinned to 6.0 because typescript-eslint does not support 7.x yet.
