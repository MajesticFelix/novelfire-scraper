# NovelFire Scraper

*Dataset Updated as of June 9, 2026*

A command-line tool that scrapes novel metadata from [NovelFire](https://novelfire.net) from their popular page and writes it to a JSONL file. Supports resumable runs, configurable rate limiting, and structured output for downstream processing.

## Requirements

- Python 3.8+
- `requests`
- `beautifulsoup4`

Install dependencies:

```bash
pip install requirements.txt
```

## Usage

```bash
python novelfire_scraper.py [OPTIONS]
```

Basic run with defaults (outputs to `novelfire.jsonl`):

```bash
python novelfire_scraper.py
```

Test run limited to 2 listing pages:

```bash
python novelfire_scraper.py --test-pages 2 --output test.jsonl
```

Custom output path with verbose logging:

```bash
python novelfire_scraper.py --output data/novels.jsonl --log-level DEBUG
```

## Options

| Flag | Default | Description |
|---|---|---|
| `--output` | `novelfire.jsonl` | Output file path |
| `--listing-url` | Popular novels URL | Listing URL template; must contain `{page}` |
| `--base-url` | `https://novelfire.net` | Base URL for resolving relative links |
| `--start-page` | `1` | Listing page to begin pagination from |
| `--test-pages` | *(unlimited)* | Cap pagination at this many pages (useful for dry runs) |
| `--delay` | `1.0` | Seconds to sleep before each request |
| `--timeout` | `30.0` | Per-request timeout in seconds |
| `--retries` | `3` | Number of attempts per URL before giving up |
| `--user-agent` | Chrome/125 UA string | HTTP User-Agent header |
| `--log-level` | `INFO` | Logging verbosity: `DEBUG`, `INFO`, `WARNING`, `ERROR` |

## Output Format

Each line of the output file is a JSON object representing one novel:

```json
{
  "source": "novelfire",
  "external_id": "some-novel-slug",
  "url": "https://novelfire.net/book/some-novel-slug",
  "identity": {
    "title": "Novel Title",
    "authors": ["Author Name"],
    "alt_titles": []
  },
  "content": {
    "description": "Novel synopsis...",
    "cover_url": "https://..."
  },
  "discovery": {
    "source_ranking": 42,
    "views": 1500000,
    "bookmarked_count": 12000
  },
  "classification": {
    "status": "ongoing",
    "categories": ["Action", "Fantasy"],
    "tags": ["magic", "reincarnation"]
  },
  "stats": {
    "chapter_count": 300,
    "rating": 4.5
  }
}
```

`status` is normalized to one of: `ongoing`, `completed`, `hiatus`, or `unknown`.

## Resuming Interrupted Runs

The scraper reads any existing output file on startup and skips URLs that have already been scraped. To resume a run, simply re-run with the same `--output` path — no extra flags needed.

## Scraping a Different Genre or Sort Order

The `--listing-url` flag accepts any NovelFire listing URL template, as long as it contains `{page}`. For example, to scrape completed fantasy novels sorted by rating:

```bash
python novelfire_scraper.py \
  --listing-url "https://novelfire.net/genre-fantasy/sort-rating/status-completed/all-novel?page={page}" \
  --output fantasy_completed.jsonl
```

## Notes

- The default `--delay` of 1 second between requests is intentionally conservative. Lowering it significantly may result in rate limiting or blocks.
- If a field is missing from a novel's page, the scraper logs a warning and continues rather than failing. Missing fields are stored as `null` in the output.
- The scraper appends to the output file, so multiple runs with the same path are safe.