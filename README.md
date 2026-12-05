# Pub Golf

Keep score at pub golf.

Built on the [PWA template](docs/TEMPLATE.md) (template 1.0.0):
a FastAPI backend with SQLite on a Railway volume and a no-build vanilla JS
client that works offline.

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
scripts/install-hooks.sh        # once per clone
.venv/bin/uvicorn app.main:app --no-proxy-headers --port 8080 --reload
.venv/bin/python -m pytest
```

## Branches

Changes go feature branch → pull request into **`staging`** → check on the
staging deployment → pull request from `staging` into **`main`**. Each branch
deploys its own Railway environment on every push. Merge with a merge commit,
never squash or rebase ([why](docs/DEPLOYMENT.md#branches-and-environments)).

| Branch    | Railway deployment | `APP_ENV`    |
|-----------|--------------------|--------------|
| `staging` | staging            | `staging`    |
| `main`    | main               | `production` |

Versions stay in 0.x until Pub Golf's first finished release, which will be 1.0.0.

- [docs/TEMPLATE.md](docs/TEMPLATE.md): how the app is laid out, where your code goes, the
  rules for every change, and how to pull template updates.
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): setting up Railway.
