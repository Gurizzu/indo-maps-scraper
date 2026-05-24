import argparse
import asyncio
import json
import re
from pathlib import Path
from urllib.parse import unquote

from playwright.async_api import Page, async_playwright

# Judul sidebar hasil pencarian (ID/EN) — bukan nama toko
_SIDEBAR_TITLES = frozenset({"hasil", "results", "resultados", "ergebnisse"})

EXTRACT_PLACE_JS = """
() => {
  const skipTitles = new Set(['hasil', 'results', 'resultados', 'ergebnisse']);
  let name = null;
  for (const h1 of document.querySelectorAll('h1')) {
    const text = (h1.textContent || '').trim();
    if (text && !skipTitles.has(text.toLowerCase())) {
      name = text;
      break;
    }
  }

  let ratingLabel = '';
  for (const el of document.querySelectorAll('[aria-label]')) {
    const label = el.getAttribute('aria-label') || '';
    const lower = label.toLowerCase();
    if (
      (lower.includes('bintang') || lower.includes('star') || lower.includes('rating'))
      && (lower.includes('ulasan') || lower.includes('review') || /\\d/.test(label))
    ) {
      ratingLabel = label;
      break;
    }
  }

  const comments = [];
  const reviewSelectors = [
    'span.wiI76c',
    'span[class*="review"]',
    'div[class*="MyEned"] span',
  ];
  for (const sel of reviewSelectors) {
    for (const el of document.querySelectorAll(sel)) {
      const text = (el.textContent || '').trim();
      if (text && text.length > 15 && comments.length < 3) {
        comments.push(text);
      }
    }
    if (comments.length >= 3) break;
  }

  return { name, ratingLabel, comments };
}
"""

REGION_FILE = Path("region/indonesia_villages_properties.json")
DEFAULT_OUTPUT = Path("output/places.jsonl")
DEFAULT_CHECKPOINT = Path("output/scrape_checkpoint.json")
DEFAULT_KEYWORD = "tempat usaha"


def load_admin_areas(
    region_file: Path,
    *,
    level: str = "district",
    province: str | None = None,
) -> list[dict]:
    with region_file.open(encoding="utf-8") as f:
        villages = json.load(f)

    areas: dict[str, dict] = {}
    for row in villages:
        if province and row.get("province", "").lower() != province.lower():
            continue

        if level == "district":
            code = row.get("district_code")
            if not code:
                continue
            areas[code] = {
                "district_code": code,
                "district": row["district"],
                "regency_code": row.get("regency_code"),
                "regency": row["regency"],
                "province_code": row.get("province_code"),
                "province": row["province"],
            }
        elif level == "regency":
            code = row.get("regency_code")
            if not code:
                continue
            areas[code] = {
                "regency_code": code,
                "regency": row["regency"],
                "province_code": row.get("province_code"),
                "province": row["province"],
            }
        elif level == "province":
            code = row.get("province_code")
            if not code:
                continue
            areas[code] = {
                "province_code": code,
                "province": row["province"],
            }
        else:
            raise ValueError(f"Level tidak dikenal: {level}")

    return sorted(areas.values(), key=lambda a: next(iter(a.values())))


def build_search_query(area: dict, level: str, keyword: str) -> str:
    if level == "district":
        return f"{keyword} Kecamatan {area['district']} {area['regency']} {area['province']}"
    if level == "regency":
        return f"{keyword} {area['regency']} {area['province']}"
    return f"{keyword} {area['province']}"


def area_key(area: dict, level: str) -> str:
    if level == "district":
        return area["district_code"]
    if level == "regency":
        return area["regency_code"]
    return area["province_code"]


def load_checkpoint(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8") as f:
        return set(json.load(f))


def save_checkpoint(path: Path, done: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(sorted(done), f, ensure_ascii=False, indent=2)


def append_results(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def name_from_url(url: str) -> str | None:
    match = re.search(r"/maps/place/([^/@?]+)", url)
    if not match:
        return None
    return unquote(match.group(1).replace("+", " ")).strip()


def coords_from_url(url: str) -> tuple[float | None, float | None]:
    place_match = re.search(r"!3d(-?\d+\.?\d*)!4d(-?\d+\.?\d*)", url)
    if place_match:
        return float(place_match.group(1)), float(place_match.group(2))
    view_match = re.search(r"@(-?\d+\.?\d*),(-?\d+\.?\d*)", url)
    if view_match:
        return float(view_match.group(1)), float(view_match.group(2))
    return None, None


def parse_rating(rating_text: str) -> tuple[float, int]:
    if not rating_text:
        return 0.0, 0

    text = rating_text.replace("\u00a0", " ")
    rating_match = re.search(r"(\d+[.,]\d+|\d+)", text)
    rating = float(rating_match.group(1).replace(",", ".")) if rating_match else 0.0

    review_match = re.search(
        r"([\d][\d.,]*)\s*(ulasan|reviews?|opini|ratings?)",
        text,
        re.IGNORECASE,
    )
    total_reviews = 0
    if review_match:
        review_str = review_match.group(1).replace(".", "").replace(",", "")
        if review_str.isdigit():
            total_reviews = int(review_str)

    return rating, total_reviews


async def wait_for_place_panel(page: Page, timeout_ms: int = 12000) -> None:
    await page.wait_for_url(re.compile(r"/maps/place/"), timeout=timeout_ms)
    await page.wait_for_function(
        """() => {
          const skip = new Set(['hasil', 'results']);
          for (const h1 of document.querySelectorAll('h1')) {
            const t = (h1.textContent || '').trim().toLowerCase();
            if (t && !skip.has(t)) return true;
          }
          return false;
        }""",
        timeout=timeout_ms,
    )


async def extract_place_details(page: Page, current_url: str) -> dict:
    scraped = await page.evaluate(EXTRACT_PLACE_JS)

    name = scraped.get("name") or ""
    if not name or name.strip().lower() in _SIDEBAR_TITLES:
        name = name_from_url(current_url) or name

    lat, lon = coords_from_url(current_url)
    rating, total_reviews = parse_rating(scraped.get("ratingLabel") or "")

    return {
        "name": name,
        "latitude": lat,
        "longitude": lon,
        "rating": rating,
        "total_reviews": total_reviews,
        "top_comments": scraped.get("comments") or [],
    }


async def scrape_detailed_gmaps(
    search_query: str,
    max_results: int = 5,
    *,
    region: dict | None = None,
    headless: bool = False,
) -> list[dict]:
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=headless)
        context = await browser.new_context(viewport={"width": 1280, "height": 720})
        page = await context.new_page()

        url_encoded = search_query.replace(" ", "+")
        await page.goto(f"https://www.google.com/maps/search/{url_encoded}")
        await page.wait_for_timeout(5000)

        results_sidebar = "div[role='feed']"
        for _ in range(3):
            cards = await page.locator("a[href*='/maps/place/']").all()
            if len(cards) >= max_results:
                break
            sidebar = page.locator(results_sidebar)
            if await sidebar.count() > 0:
                await sidebar.evaluate("element => element.scrollBy(0, element.scrollHeight)")
                await page.wait_for_timeout(2000)

        cards = await page.locator("a[href*='/maps/place/']").all()
        places_data = []

        for card in cards[:max_results]:
            try:
                await card.click()
                try:
                    await wait_for_place_panel(page)
                except Exception:
                    await page.wait_for_timeout(4000)

                current_url = page.url
                details = await extract_place_details(page, current_url)

                place = {
                    **details,
                    "google_maps_url": current_url,
                    "search_query": search_query,
                }
                if region:
                    place["region"] = region

                places_data.append(place)
                print(
                    f"✓ {place['name']} | {place['rating']} ({place['total_reviews']} ulasan)"
                )

            except Exception as e:
                print(f"✗ Gagal detail tempat: {e}")
                continue

        await browser.close()
        return places_data


async def scrape_indonesia_by_region(
    *,
    region_file: Path,
    output: Path,
    checkpoint: Path,
    level: str,
    keyword: str,
    province: str | None,
    limit: int | None,
    max_results: int,
    delay_seconds: float,
    headless: bool,
) -> None:
    areas = load_admin_areas(region_file, level=level, province=province)
    if limit is not None:
        areas = areas[:limit]

    done = load_checkpoint(checkpoint)
    pending = [a for a in areas if area_key(a, level) not in done]

    print(f"Level: {level} | Total area: {len(areas)} | Sisa: {len(pending)}")
    if not pending:
        print("Semua area sudah selesai (cek checkpoint).")
        return

    for index, area in enumerate(pending, start=1):
        key = area_key(area, level)
        query = build_search_query(area, level, keyword)
        label = area.get("district") or area.get("regency") or area["province"]
        print(f"\n[{index}/{len(pending)}] {label} — {query}")

        try:
            results = await scrape_detailed_gmaps(
                query,
                max_results=max_results,
                region=area,
                headless=headless,
            )
            append_results(output, results)
            done.add(key)
            save_checkpoint(checkpoint, done)
            print(f"  → {len(results)} tempat disimpan")
        except Exception as e:
            print(f"  → Error area ini, lewati: {e}")

        if index < len(pending):
            await asyncio.sleep(delay_seconds)


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Scrape tempat di Google Maps — per query atau per wilayah Indonesia."
    )
    parser.add_argument(
        "--query",
        help="Query pencarian tunggal. Contoh: 'kedai kopi Coblong Bandung'",
    )
    parser.add_argument(
        "--keyword",
        default=DEFAULT_KEYWORD,
        help=(
            "Kata kunci untuk mode wilayah (digabung dengan nama kecamatan/kabupaten). "
            f"Default: '{DEFAULT_KEYWORD}'"
        ),
    )
    parser.add_argument(
        "--level",
        choices=("district", "regency", "province"),
        default="district",
        help="Granularitas wilayah dari data region (default: district/kecamatan)",
    )
    parser.add_argument(
        "--province",
        help="Batasi ke satu provinsi, misalnya 'Jawa Barat'",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Maksimal jumlah wilayah yang di-scrape (berguna untuk uji coba)",
    )
    parser.add_argument(
        "--max-results",
        type=int,
        default=5,
        help="Maksimal tempat per wilayah (default: 5)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=3.0,
        help="Jeda detik antar wilayah (default: 3)",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Jalankan browser tanpa UI (lebih rentan captcha)",
    )
    parser.add_argument(
        "--region-file",
        type=Path,
        default=REGION_FILE,
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
    )
    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=DEFAULT_CHECKPOINT,
    )
    args = parser.parse_args()

    if args.query:
        data = await scrape_detailed_gmaps(
            args.query,
            max_results=args.max_results,
            headless=args.headless,
        )
        append_results(args.output, data)
        print(f"\nSelesai: {len(data)} tempat → {args.output}")
        return

    if not args.region_file.exists():
        raise SystemExit(
            f"File region tidak ada: {args.region_file}\n"
            "Jalankan dulu: python extract_region_properties.py"
        )

    await scrape_indonesia_by_region(
        region_file=args.region_file,
        output=args.output,
        checkpoint=args.checkpoint,
        level=args.level,
        keyword=args.keyword,
        province=args.province,
        limit=args.limit,
        max_results=args.max_results,
        delay_seconds=args.delay,
        headless=args.headless,
    )


if __name__ == "__main__":
    asyncio.run(main())
