# T15: Frontend scaffold and login
Depends on: T01 (login contract is defined in T03: POST /auth/login {email,password} -> {access_token})

`frontend/` with Vite + React + TypeScript, react-router, and a typed API client (fetch wrapper that adds the JWT and redirects to /login on 401).
Login page, protected routes, a layout with nav (Positions, Candidates). API base URL from `VITE_API_URL`. Vitest + Testing Library.

Acceptance criteria
1. Unauthenticated access to any route redirects to /login; successful login stores the token and lands on Positions.
2. A 401 from the API logs out.
3. Component tests for login and the route guard.
Out of scope: styling beyond a clean, accessible default (labels, focus, contrast).
