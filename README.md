# Indo Maps Scraper

**Google Maps place scraper for Indonesia** — built with [Playwright](https://playwright.dev/python/). Collect business listings (name, rating, reviews, coordinates, URLs) from any search query, or run batch jobs across **7,000+ districts** using BPS/HDX administrative boundaries.

> Scraper Google Maps untuk Indonesia: kedai kopi, restoran, apotek, salon, atau kata kunci lain — per query manual atau per kecamatan/kabupaten/provinsi.

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Playwright](https://img.shields.io/badge/playwright-automation-green.svg)](https://playwright.dev/python/)

---

## Features

- **Flexible search** — any keyword: `kedai kopi`, `restoran padang`, `apotek 24 jam`, `bengkel motor`, etc.
- **Single query mode** — scrape one Google Maps search end-to-end
- **Indonesia region mode** — loop by district (`kecamatan`), regency (`kabupaten/kota`), or province
- **Resumable** — checkpoint file so long runs can continue after interruption
- **JSONL output** — one JSON object per line, easy to import into pandas / databases
- **Admin metadata** — each place includes province, regency, and district when using region mode

## Data extracted per place

| Field | Description |
|--------|-------------|
| `name` | Business name |
| `google_maps_url` | Direct Maps link |
| `latitude` / `longitude` | Coordinates from place URL |
| `rating` | Star rating |
| `total_reviews` | Review count |
| `top_comments` | Up to 3 review snippets (when visible) |
| `search_query` | Query used for this scrape |
| `region` | Admin codes & names (region mode only) |

## Quick start

### 1. Clone & install

```bash
git clone https://github.com/Gurizzu/indo-maps-scraper.git
cd indo-maps-scraper

python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

pip install -r requirements.txt
playwright install chromium
```

### 2. Single search (any category)

```bash
python main.py --query "kedai kopi Coblong Bandung" --max-results 5
python main.py --query "apotek Kimia Farma Surabaya" --max-results 10
python main.py --query "coworking space Jakarta Selatan" --max-results 5
```

Results append to `output/places.jsonl`.

### 3. Batch by region (Indonesia)

Prepare region data once (see [Region data](#region-data)), then:

```bash
# Coffee shops — 5 districts in West Java (trial)
python main.py --keyword "kedai kopi" --province "Jawa Barat" --limit 5

# Restaurants per regency
python main.py --keyword "restoran" --level regency --province "Bali" --limit 3

# Pharmacies per district
python main.py --keyword "apotek" --level district --province "DKI Jakarta" --limit 10 --max-results 8 --delay 5
```

## CLI reference

| Option | Description |
|--------|-------------|
| `--query` | Single Maps search; skips region loop |
| `--keyword` | Search term for region mode (default: `tempat usaha`) |
| `--level` | `district` \| `regency` \| `province` |
| `--province` | Filter one province, e.g. `Jawa Barat` |
| `--limit` | Max number of areas to process (testing) |
| `--max-results` | Max places per area (default: 5) |
| `--delay` | Seconds between areas (default: 3) |
| `--headless` | Run browser without UI (higher captcha risk) |
| `-o`, `--output` | Output JSONL path (default: `output/places.jsonl`) |
| `--checkpoint` | Resume state (default: `output/scrape_checkpoint.json`) |

## Region data

Administrative boundaries come from [HDX Indonesia district boundaries](https://data.humdata.org/) (BPS 2020). They are **not** committed to this repo (too large).

1. Place GeoJSON files under `region/indonesia-district-master/` (your existing folder structure).
2. Generate the properties index:

```bash
python extract_region_properties.py
```

This creates `region/indonesia_villages_properties.json` (~83k villages) used for district/regency/province loops.

## Project structure

```
indo-maps-scraper/
├── main.py                      # Playwright scraper & CLI
├── extract_region_properties.py # GeoJSON → properties JSON
├── requirements.txt
├── region/                      # Local only (gitignored)
│   ├── indonesia-district-master/
│   └── indonesia_villages_properties.json
└── output/                      # Scrape results (gitignored)
    ├── places.jsonl
    └── scrape_checkpoint.json
```

## Example output

```json
{
  "name": "Kopi Kenangan",
  "google_maps_url": "https://www.google.com/maps/place/...",
  "latitude": -6.9147,
  "longitude": 107.6098,
  "rating": 4.5,
  "total_reviews": 320,
  "top_comments": ["..."],
  "search_query": "kedai kopi Kecamatan Coblong Kota Bandung Jawa Barat",
  "region": {
    "district_code": "id3273200",
    "district": "Coblong",
    "regency": "Kota Bandung",
    "province": "Jawa Barat"
  }
}
```

## Important notes

- **Terms of use** — scraping Google Maps may violate [Google’s Terms of Service](https://policies.google.com/terms). Use responsibly, respect rate limits, and prefer official APIs for production.
- **Rate limiting** — use `--delay`, `--limit`, and `--province` for trials. Full national district runs take days.
- **Captcha** — `headless=False` is recommended; captchas may require manual solving.
- **Selectors** — Google Maps UI changes often; report issues if extraction breaks.

## Recommended GitHub topics

Add these in your repository **About → Topics** for discoverability:

`google-maps-scraper` `playwright` `web-scraping` `indonesia` `data-collection` `python` `maps` `poi` `business-listings` `kecamatan`

## License

MIT — see [LICENSE](LICENSE) if present, or add your preferred license before publishing.

## Contributing

Issues and PRs welcome. Please do not commit large GeoJSON dumps or scrape output files.

---

**Keywords:** Google Maps scraper Indonesia, Playwright Maps automation, scrape places Indonesia, data tempat usaha, scraper kedai kopi, scraper restoran, wilayah administrasi BPS, batch scrape Google Maps.
