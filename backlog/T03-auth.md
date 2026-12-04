# T03: Minimal HR authentication
Depends on: T02

`POST /auth/login` (email+password -> JWT), a `get_current_user` dependency, and a CLI/script `create_user <email>` that prompts for a password.
Hash with argon2 or bcrypt. There is no self-signup. Apply the dependency to a router prefix so later routers are protected by default.

Acceptance criteria
1. Valid login returns a JWT with expiry; wrong password and unknown email both return 401 with the same message.
2. A protected test route returns 401 without a token or with an expired/forged one, 200 with a valid one.
3. Passwords are never stored or logged in clear.
Out of scope: roles, refresh tokens, password reset.
