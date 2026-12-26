# DocIntel Web

Next.js 14 (App Router) frontend for the EKOS for Engineering platform. Implements **MTS §1.4** (Tech Stack) and **Phase 6 §3** (frontend module).

## Sprint 0 status

- Next.js 14 App Router scaffold.
- TypeScript strict mode.
- Tailwind CSS + shadcn/ui design tokens.
- TanStack Query for client cache.
- Zustand for UI state.
- Theme support (light/dark).
- API client stub.
- Layout + root page only — no business pages yet.

## Sprint 1+

- Authentication (Auth0) routes.
- Library, chat, search, admin pages.

## Layout

```
apps/web/
├── src/
│   ├── app/
│   │   ├── layout.tsx          # Root layout (RSC)
│   │   ├── page.tsx            # Landing
│   │   ├── globals.css
│   │   ├── providers.tsx      # React Query + theme
│   │   └── api/health/route.ts # /api/health
│   ├── components/             # shadcn-based UI
│   ├── lib/                    # client utils, api-client
│   ├── types/                  # shared TS types
│   └── styles/
├── public/
└── tests/                      # Vitest unit + Playwright e2e
```

## Which MTS section this implements

- **MTS §2.2** — Service responsibilities (web tier).
- **MTS §6** — engineering rules (lint, type-check, formatter).
- **MTS §7** — testing strategy (Vitest + Playwright).
- **Phase 6 §3** — frontend foundation.

## Running locally

```bash
cd apps/web
pnpm install
pnpm dev
# → http://localhost:3000
```

Or via Docker Compose from the repo root:

```bash
make up
```