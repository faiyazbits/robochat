# robochat-api

FastAPI backend, managed by [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                  # install deps + create .venv
uv run uvicorn robochat_api.main:app --reload --port 8000
uv run pytest                            # run tests (incl. SSE contract parity)
```

## `POST /chat`

Authenticates the caller via a signed JWT and streams the message back as SSE
`token` events terminated by a `done` event (pure echo — no LLM yet).

- **Header:** `Authorization: Bearer <jwt>` (HS256, must carry a `user_id`
  claim). Identity comes only from the token, never the body (ADR-0004).
- **Body:** `{ "message": "..." }`.
- **Response:** `text/event-stream` of `data: {"type":"token",...}` frames
  ending in `data: {"type":"done"}`. A missing/invalid/expired token → `401`.

### Config (`ROBOCHAT_*` env vars)

| Var | Default | Meaning |
| --- | --- | --- |
| `ROBOCHAT_JWT_SECRET` | `local-dev-jwt-secret-change-me` | HS256 signing secret |
| `ROBOCHAT_JWT_ALGORITHM` | `HS256` | JWT algorithm |
| `ROBOCHAT_JWT_USER_CLAIM` | `user_id` | claim holding the user id |
| `ROBOCHAT_CORS_ORIGINS` | `http://localhost:4200` | allowed CORS origins |

Mint a dev token:

```bash
uv run python -c "import jwt;print(jwt.encode({'user_id':'u1'}, 'local-dev-jwt-secret-change-me', algorithm='HS256'))"
```
