# Holster Index

A static site that compares pistol holsters from these shops:

- Safariland
- Tier 1 Concealed
- LAS Concealment
- T.REX Arms
- Tenicor
- QVO Tactical

MWT is linked on the About page and is not in the index: its Shopify product feed does not return a catalog.

Each listing keeps the shop's price, stock, shipping lead time, and carry style (IWB, appendix, OWB, alt carry, duty), plus gun fitment normalized to a make and model. `holsters.py` is a Python 3 standard-library scraper and site builder. It reads and writes `data/products.json` and writes the site to `dist/` (including `.nojekyll`, `robots.txt`, `sitemap.xml`, `llms.txt`, and `data/*.json`).

The committed `data/products.json` is a fallback from a scrape on 2026-11-29. GitHub Actions deploys from `master` (the default branch) on every push, on manual dispatch, and daily at 13:00 UTC. A scrape that fails, times out, or returns more than 30% fewer listings than the committed file is discarded and the build uses that file.

## Run locally

```bash
python3 holsters.py scrape
python3 holsters.py build --base-url=https://ramsay.xyz/vYh0avqVvvxurX3GNYYQH3a9jvubMcGST5MsohKYeQ2ZkwQzAy8RY
```

`python3 holsters.py all --base-url=URL` scrapes and then builds. Preview the result with:

```bash
python3 -m http.server -d dist
```

Then open http://localhost:8000.
