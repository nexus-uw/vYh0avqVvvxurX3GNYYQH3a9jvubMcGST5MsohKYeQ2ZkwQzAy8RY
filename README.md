# Holster Index

A static site that compares pistol holsters from five shops:

- Safariland
- Tier 1 Concealed
- LAS Concealment
- T.REX Arms
- Tenicor

Each listing keeps the shop's price, stock, shipping lead time, and carry style (IWB, appendix, OWB, alt carry, duty), plus gun fitment normalized to a make and model. `holsters.py` is a Python 3 standard-library scraper and site builder. It reads and writes `data/products.json` and writes the site to `dist/` (including `.nojekyll`, `robots.txt`, `sitemap.xml`, `llms.txt`, and `data/*.json`).

The committed `data/products.json` is a fallback from a scrape on 2026-11-29. GitHub Actions rebuilds the site on a push to `main` or `master`, on manual dispatch, and daily. Pages only accepts a deploy from the default branch, `master`, so that is the run that publishes. A scrape that fails, or that returns more than 30% fewer listings than the committed file, is discarded and the build uses the committed data.

## Run locally

```bash
python3 holsters.py scrape
python3 holsters.py build --base-url=https://nexus-uw.github.io/vYh0avqVvvxurX3GNYYQH3a9jvubMcGST5MsohKYeQ2ZkwQzAy8RY
```

`python3 holsters.py all --base-url=URL` scrapes and then builds. Preview the result with:

```bash
python3 -m http.server -d dist
```

Then open http://localhost:8000.
