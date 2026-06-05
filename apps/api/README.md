# robochat-api

FastAPI backend, managed by [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                  # install deps + create .venv
uv run uvicorn robochat_api.main:app --reload --port 8000
uv run pytest                            # run tests (incl. SSE contract parity)
```

The `/chat` SSE endpoint and JWT identity verification arrive in issue 02.
