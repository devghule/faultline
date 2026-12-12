# ADR 0014: Stateless signed-cookie sessions

- **Status:** accepted (documents `apps/api/src/faultline_api/auth.py`)
- **Date:** 2026-12-12
- **Reversibility:** moderate (touches every authenticated request, but behind one dependency)

## Context
After GitHub OAuth we need to remember who the user is. Users are few (an allow-list).

## Options considered
1. **Signed cookie** (`itsdangerous`, 12 h max age, HTTP-only): no storage, no lookup per request.
2. **Server-side sessions table:** revocable instantly, audit of active sessions; one DB read per request.
3. **JWT access + refresh tokens:** suited to many clients/services; more moving parts, same revocation problem.

## Decision
Option 1, plus a GitHub login allow-list checked on every request (so removing someone from the
list locks them out immediately even with a valid cookie).

## Trade-offs
Gain: zero storage, horizontally scalable API replicas with no shared session store.
Give up: individual sessions cannot be revoked before expiry except by rotating `SESSION_SECRET`
(which logs everyone out). Roles are binary (signed-in vs guest).

## Consequences
- `SESSION_SECRET` is a crown-jewel secret; production startup refuses the default value.
- Cookie must be `Secure` + `SameSite` in production; state-changing routes require the
  `X-Requested-With: faultline` header (CSRF).

## Revisit when
- More than one team uses Faultline (needs roles / per-team scoping), or
- a requirement to revoke a single session or show "active sessions" appears.
