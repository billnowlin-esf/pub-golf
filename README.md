# Pub Golf

Plan a pub golf round and keep score while you play.

- **Games:** set up a course (bars, drinks, pars), a player list and the
  penalties, then start. Past games stay as scorecards, and a new game can
  copy an old one.
- **Scoring:** anyone signed in can score for anyone. Strokes are sips and the
  lowest total against par wins. Scores entered with no signal are kept on the
  phone and sent later. Other phones update on their own.
- **The tab:** note what each hole's drinks cost and who paid; the Board adds
  it up.
- **Bars:** a shared list with a map of Chicago.
- **Crew:** an invite link and QR code, and a log of who changed what.
- **Looks:** light, dark or follow the phone, plus a festive theme shared by
  everyone.

Built on the [PWA template](docs/TEMPLATE.md) (its version is in `core/template_version.py`):
a FastAPI backend with SQLite on a Railway volume and a no-build vanilla JS
client that works offline.

Map tiles and bar search come from [OpenStreetMap](https://www.openstreetmap.org/copyright)
through the app's own server (`app/maps.py`), so phones only ever talk to this
app. [Leaflet](https://leafletjs.com) draws the map and is vendored in
`static/app/vendor/leaflet/`.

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

## Addresses

| Environment | Address |
|-------------|---------|
| staging     | https://web-staging-65459c14.up.railway.app |
| production  | https://pubgolf.billnowlin.com |

`billnowlin.com` is managed in Squarespace. To connect the production address:

1. In Railway, open the **production** environment, then the service's
   **Settings → Public Networking**. Click **+ Custom Domain**, enter
   `pubgolf.billnowlin.com`, and choose the same port as the existing domain.
   Railway then shows a CNAME record and a TXT record.
2. In Squarespace, go to **Domains → billnowlin.com → DNS → DNS Settings →
   Custom records → Add record**. Add each record Railway showed. In
   **Name**, leave off `.billnowlin.com`, because Squarespace adds it: the
   CNAME's name is `pubgolf`. Paste the value into **Data** for the CNAME, or
   **Text** for the TXT.
3. Wait for the green check in Railway. DNS can take up to 48 hours to spread,
   and the certificate usually follows within an hour of that.

Production serves the app only once `staging` has been merged into `main`.
More detail: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md#5-domain-deploy-and-check).

- [docs/TEMPLATE.md](docs/TEMPLATE.md): how the app is laid out, where your code goes, the
  rules for every change, and how to pull template updates.
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): setting up Railway.
- [CLAUDE.md](CLAUDE.md): current state, open questions and gotchas, for whoever works on it next.
