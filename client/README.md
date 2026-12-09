# PolicyDesk client

React 18, TypeScript, Vite, Tailwind CSS 3, React Router 6, TanStack Query 5.

## Run it

```bash
npm install
cp .env.example .env     # VITE_USE_MOCK=true runs the UI on sample data, no backend needed
npm run dev              # http://localhost:5173
npm run build            # type-check and production build into dist/
```

Sign in with any email and password while `VITE_USE_MOCK=true`.

## Connect your backend

1. Set `VITE_USE_MOCK=false` in `.env`.
2. Dev: requests to `/api/*` are proxied to `http://localhost:8000` (edit `vite.config.ts`). Production: set `VITE_API_URL` to your API origin and enable CORS for the client origin.
3. Check the response shapes in `src/lib/types.ts` against your API. Chat and query fields follow your contract. These are **assumptions** to verify:
   - `POST /auth/login` returns `{ access_token, refresh_token? }`, then `GET /auth/me` returns `{ id, email, name?, role?, permissions[] }`
   - `POST /auth/refresh` accepts `{ refresh_token }`
   - List endpoints return either an array or `{ items, total?, page?, page_size? }`
   - `POST /documents` and `PUT /documents/{id}` take multipart form field `file`
   - `GET /admin/tickets?status=open|resolved`, `PATCH /admin/tickets/{id}` body `{ reply, status }`
   - `GET /admin/stats`, user and role payloads: see `Stats`, `AdminUser`, `Role`
   - `POST /queries/{id}/feedback` body `{ feedback: 'up' | 'down' | null }`
   - `POST /auth/change-password` body `{ current_password, new_password }`

Tokens are kept in `localStorage` for simplicity. For production consider httpOnly cookies.

## Structure

```
src/
  api/hooks.ts             TanStack Query hooks, one per endpoint
  lib/api.ts               fetch client, auth header, silent token refresh, PDF opener
  lib/auth.tsx             AuthProvider, useAuth(), can(...permissions)
  lib/mock.ts              in-memory sample backend (VITE_USE_MOCK)
  lib/types.ts             API types and the permission list
  lib/theme.ts             light/dark toggle (class strategy)
  components/ui.tsx        Button, Card, Badge, Tabs, Modal, Async states
  components/AppShell.tsx  sidebar (hides items you lack permission for), route guards
  pages/                   Home, Login, Health, Chat, MyQuestions, Account,
                           AdminDocuments, AdminTickets, AdminDashboard, AdminAccess
```

## Routes and permissions

| Route | Permission |
|---|---|
| `/`, `/login`, `/health` | public |
| `/chat` | `chat:ask` |
| `/my-questions` | `queries:read_own` |
| `/account` | `account:manage_own` |
| `/admin` | `documents:write` |
| `/admin/tickets` | `tickets:read` |
| `/admin/dashboard` | `admin:stats` |
| `/admin/access` | any of `users:read`, `roles:read`, `audit:read` |

## Theme

Colors are CSS variables in `src/index.css` (light and `.dark`), mapped to Tailwind names in `tailwind.config.js` (`bg`, `surface`, `ink`, `brand`, `hl`). Change `--brand` and `--hl` to re-skin the whole app. Fonts are Bricolage Grotesque and Hanken Grotesk, bundled through Fontsource.
