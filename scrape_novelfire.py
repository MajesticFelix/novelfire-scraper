#!/usr/bin/env python3
"""Scrape NovelFire novel metadata into JSONL."""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup


SOURCE = "novelfire"
BASE_URL = "https://novelfire.net"
DEFAULT_LISTING_URL = (
    "https://novelfire.net/genre-all/sort-popular/status-all/all-novel?page={page}"
)
DEFAULT_OUTPUT = "novelfire.jsonl"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0 Safari/537.36"
)

logger = logging.getLogger("novelfire_scraper")


def text_or_none(node: Any) -> str | None:
    if node is None:
        return None
    text = node.get_text(" ", strip=True)
    return text or None


def log_missing(field: str, url: str) -> None:
    logger.warning("Missing field %s for %s", field, url)


def parse_external_id(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    if "/book/" not in path:
        return path.rsplit("/", 1)[-1] or url
    return path.rsplit("/book/", 1)[-1]


def parse_float(value: str | None) -> float | None:
    if not value:
        return None
    match = re.search(r"\d+(?:\.\d+)?", value.replace(",", ""))
    if not match:
        return None
    return float(match.group(0))


def parse_count(value: str | None) -> int | None:
    if not value:
        return None
    match = re.search(r"(\d+(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*([KMB])?", value, re.I)
    if not match:
        return None
    number = float(match.group(1).replace(",", ""))
    suffix = (match.group(2) or "").upper()
    multiplier = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(suffix, 1)
    return int(number * multiplier)


def normalize_status(value: str | None) -> str:
    if not value:
        return "unknown"
    normalized = value.strip().lower()
    if "ongoing" in normalized:
        return "ongoing"
    if "complete" in normalized:
        return "completed"
    if "hiatus" in normalized:
        return "hiatus"
    return "unknown"


def parse_listing_links(html: str, base_url: str = BASE_URL) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    links: list[str] = []
    seen: set[str] = set()

    for anchor in soup.select("ul.novel-list li.novel-item a[href]"):
        href = anchor.get("href", "")
        absolute_url = urljoin(base_url, href)
        if "/book/" not in urlparse(absolute_url).path:
            continue
        if absolute_url in seen:
            continue
        seen.add(absolute_url)
        links.append(absolute_url)

    return links


def parse_stat(soup: BeautifulSoup, label: str) -> str | None:
    for span in soup.select("div.header-stats span"):
        small = text_or_none(span.find("small"))
        if small and small.strip().lower() == label.lower():
            return text_or_none(span.find("strong"))
    return None


def parse_description(soup: BeautifulSoup) -> str | None:
    content = soup.select_one("div.summary div.content")
    if content is None:
        return None
    paragraphs = [p.get_text(" ", strip=True) for p in content.find_all("p")]
    paragraphs = [p for p in paragraphs if p]
    if paragraphs:
        return "\n\n".join(paragraphs)
    text = content.get_text("\n", strip=True)
    return text or None


def parse_list_items(container: Any) -> list[str]:
    if container is None:
        return []
    items = [li.get_text(" ", strip=True) for li in container.select("ul li")]
    return [item for item in items if item]


def parse_novel_detail(html: str, url: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    external_id = parse_external_id(url)

    title = text_or_none(soup.select_one("h1.novel-title"))
    if title is None:
        log_missing("title", url)
        title = external_id

    cover_img = soup.select_one("figure.cover img")
    cover_src = None
    if cover_img:
        cover_src = cover_img.get("src") or cover_img.get("data-src") or cover_img.get("data-original")
    cover_url = urljoin(url, cover_src) if cover_src else None
    if cover_url is None:
        log_missing("cover_url", url)

    authors = [
        author.get_text(" ", strip=True)
        for author in soup.select('span[itemprop="author"]')
        if author.get_text(" ", strip=True)
    ]
    if not authors:
        log_missing("authors", url)

    description = parse_description(soup)
    if description is None:
        log_missing("description", url)

    rank_text = text_or_none(soup.select_one("div.rank strong"))
    ranking = parse_count(rank_text)
    if ranking is None:
        log_missing("ranking", url)

    rating = parse_float(text_or_none(soup.select_one("strong.nub")))
    if rating is None:
        log_missing("rating", url)

    chapter_count = parse_count(parse_stat(soup, "Chapters"))
    if chapter_count is None:
        log_missing("chapter_count", url)

    views = parse_count(parse_stat(soup, "Views"))
    if views is None:
        log_missing("views", url)

    bookmarked_count = parse_count(parse_stat(soup, "Bookmarked"))
    if bookmarked_count is None:
        log_missing("bookmarked_count", url)

    status = normalize_status(parse_stat(soup, "Status"))

    categories = soup.select_one("div.categories")
    genres = parse_list_items(categories)
    if not genres:
        log_missing("genres", url)

    tags = parse_list_items(soup.select_one("div.tags"))
    if not tags:
        log_missing("tags", url)

    return {
        "source": SOURCE,
        "external_id": external_id,
        "url": url,

        "identity": {
            "title": title,
            "authors": authors,
            "alt_titles": []
        },

        "content": {
            "description": description,
            "cover_url": cover_url
        },

        "discovery": {
            "source_ranking": ranking,
            "views": views,
            "bookmarked_count": bookmarked_count
        },

        "classification": {
            "status": status,
            "categories": genres,
            "tags": tags
        },

        "stats": {
            "chapter_count": chapter_count,
            "rating": rating
        }
    }


def load_scraped_urls(path: str | Path) -> set[str]:
    output_path = Path(path)
    if not output_path.exists():
        return set()

    scraped: set[str] = set()
    with output_path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("Skipping malformed JSONL line %s in %s", line_number, output_path)
                continue
            url = record.get("url")
            if isinstance(url, str) and url:
                scraped.add(url)
    return scraped


def write_jsonl_record(handle: Any, record: dict[str, Any]) -> None:
    handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    handle.flush()


def fetch_html(
    session: requests.Session,
    url: str,
    *,
    timeout: float,
    retries: int,
    delay: float,
) -> str:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        if delay > 0:
            time.sleep(delay)
        try:
            response = session.get(url, timeout=timeout)
            response.raise_for_status()
            return response.text
        except requests.RequestException as exc:
            last_error = exc
            if attempt >= retries:
                break
            sleep_for = delay * attempt if delay > 0 else attempt
            logger.warning(
                "Request failed for %s on attempt %s/%s: %s; retrying in %.1fs",
                url,
                attempt,
                retries,
                exc,
                sleep_for,
            )
            time.sleep(sleep_for)
    raise RuntimeError(f"Failed to fetch {url} after {retries} attempts") from last_error


def collect_all_links(
    session: requests.Session,
    listing_url: str,
    *,
    start_page: int,
    max_pages: int | None,
    base_url: str,
    timeout: float,
    retries: int,
    delay: float,
) -> list[str]:
    all_links: list[str] = []
    seen: set[str] = set()
    page = start_page
    pages_fetched = 0

    while True:
        if max_pages is not None and pages_fetched >= max_pages:
            logger.info("Reached test page limit of %s listing pages", max_pages)
            break

        url = listing_url.format(page=page)
        logger.info("Fetching listing page %s: %s", page, url)
        html = fetch_html(session, url, timeout=timeout, retries=retries, delay=delay)
        pages_fetched += 1
        page_links = parse_listing_links(html, base_url=base_url)
        logger.info("Found %s novel links on listing page %s", len(page_links), page)
        if not page_links:
            break

        for link in page_links:
            if link not in seen:
                seen.add(link)
                all_links.append(link)
        page += 1

    return all_links


def scrape(args: argparse.Namespace) -> None:
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update({"User-Agent": args.user_agent})

    scraped_urls = load_scraped_urls(output_path)
    logger.info("Loaded %s already scraped URLs from %s", len(scraped_urls), output_path)

    links = collect_all_links(
        session,
        args.listing_url,
        start_page=args.start_page,
        max_pages=args.test_pages,
        base_url=args.base_url,
        timeout=args.timeout,
        retries=args.retries,
        delay=args.delay,
    )
    logger.info("Collected %s total novel links", len(links))

    scraped_count = 0
    skipped_count = 0
    with output_path.open("a", encoding="utf-8") as handle:
        for index, url in enumerate(links, 1):
            if url in scraped_urls:
                skipped_count += 1
                logger.info("Skipping already scraped URL %s/%s: %s", index, len(links), url)
                continue

            logger.info("Scraping novel %s/%s: %s", index, len(links), url)
            try:
                html = fetch_html(
                    session,
                    url,
                    timeout=args.timeout,
                    retries=args.retries,
                    delay=args.delay,
                )
                record = parse_novel_detail(html, url)
                write_jsonl_record(handle, record)
                scraped_urls.add(url)
                scraped_count += 1
            except Exception:
                logger.exception("Failed to scrape %s", url)

    logger.info("Done. Scraped %s novels; skipped %s existing novels.", scraped_count, skipped_count)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scrape NovelFire novel metadata into JSONL.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--output", default=DEFAULT_OUTPUT, help="JSONL output path")
    parser.add_argument(
        "--listing-url",
        default=DEFAULT_LISTING_URL,
        help="Listing URL template; must include {page}",
    )
    parser.add_argument("--base-url", default=BASE_URL, help="Base URL for relative links")
    parser.add_argument("--start-page", type=int, default=1, help="Listing page to start from")
    parser.add_argument(
        "--test-pages",
        type=int,
        default=None,
        help="Limit listing pagination to this many pages for test runs",
    )
    parser.add_argument("--delay", type=float, default=1.0, help="Seconds to sleep before each request")
    parser.add_argument("--timeout", type=float, default=30.0, help="Request timeout in seconds")
    parser.add_argument("--retries", type=int, default=3, help="Request attempts per URL")
    parser.add_argument("--user-agent", default=USER_AGENT, help="HTTP user agent")
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(message)s",
    )

    if "{page}" not in args.listing_url:
        parser.error("--listing-url must contain {page}")
    if args.start_page < 1:
        parser.error("--start-page must be >= 1")
    if args.retries < 1:
        parser.error("--retries must be >= 1")
    if args.test_pages is not None and args.test_pages < 1:
        parser.error("--test-pages must be >= 1")
    if args.delay < 0:
        parser.error("--delay must be >= 0")

    scrape(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
