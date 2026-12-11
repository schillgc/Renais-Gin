"""Curate a small, cached set of recent goodwill reporting from GDELT."""

import json
import logging
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.core.cache import cache

logger = logging.getLogger(__name__)

_ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"
_CACHE_SECONDS = 15 * 60
_QUERY = (
    '"community garden" OR "food bank" OR "mutual aid" OR '
    '"volunteers" OR "community-led" OR "restoration project" OR '
    '"school opens" OR "free clinic" OR "wildlife rescue" OR '
    '"clean water" OR "disaster relief" OR "community raises"'
)
_PROMPTS = (
    {
        "key": "joy",
        "title": "What brought joy or hope?",
        "hint": "Notice a bright spot in the world, then name something small that brought you joy today.",
    },
    {
        "key": "kindness",
        "title": "Where did you see kindness?",
        "hint": "Look for care between people, and remember a moment of kindness you gave or received.",
    },
    {
        "key": "good_work",
        "title": "What good work happened?",
        "hint": "Recognize effort that helped someone or something, and one thing you feel good about doing.",
    },
)
_CATEGORY_TERMS = {
    "joy": ("celebrat", "reopen", "award", "festival", "joy", "hope", "success"),
    "kindness": ("volunteer", "mutual aid", "donat", "help", "rescue", "care", "food bank"),
    "good_work": ("restore", "clean water", "school", "clinic", "garden", "community", "project"),
}


def _safe_country(country_code):
    if not isinstance(country_code, str):
        return ""
    value = country_code.strip().upper()
    return value if len(value) == 2 and value.isalpha() else ""


def _fetch_articles(country_code):
    params = {
        "query": _QUERY,
        "mode": "ArtList",
        "format": "json",
        "sort": "DateDesc",
        "maxrecords": "30",
    }
    if country_code:
        params["query"] = f"({_QUERY}) sourcecountry:{country_code}"
    request = Request(
        f"{_ENDPOINT}?{urlencode(params)}",
        headers={"User-Agent": "Renais-Gin/1.0 (public goodwill headlines)"},
    )
    try:
        with urlopen(request, timeout=4) as response:
            payload = json.loads(response.read(512_000))
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        logger.info("Goodwill headlines are temporarily unavailable: %s", type(exc).__name__)
        return []

    articles = payload.get("articles", []) if isinstance(payload, dict) else []
    cleaned = []
    for article in articles[:30] if isinstance(articles, list) else []:
        if not isinstance(article, dict):
            continue
        title = article.get("title")
        url = article.get("url")
        if not isinstance(title, str) or not title.strip() or len(title) > 400:
            continue
        if not isinstance(url, str) or not url.startswith("https://") or len(url) > 2000:
            continue
        domain = article.get("domain")
        if not isinstance(domain, str) or len(domain) > 150:
            domain = "News source"
        seen = article.get("seendate", "")
        cleaned.append({
            "title": title.strip(),
            "url": url,
            "source": domain,
            "seen": seen[:20] if isinstance(seen, str) else "",
            "country": article.get("sourcecountry", ""),
        })
    return cleaned


def _category_for(article):
    title = article["title"].casefold()
    for category, terms in _CATEGORY_TERMS.items():
        if any(term in title for term in terms):
            return category
    return "good_work"


def get_goodwill_digest(country_code=""):
    """Return a short digest, falling back to global headlines on local gaps."""
    country_code = _safe_country(country_code)
    cache_key = f"goodwill-digest-v1-{country_code or 'global'}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    articles = _fetch_articles(country_code)
    local_count = len(articles)
    if country_code and local_count < 6:
        seen_urls = {article["url"] for article in articles}
        articles.extend(
            article for article in _fetch_articles("")
            if article["url"] not in seen_urls
        )

    groups = {prompt["key"]: [] for prompt in _PROMPTS}
    for article in articles:
        article["category"] = _category_for(article)
        group = groups[article["category"]]
        if len(group) < 3:
            group.append(article)

    result = {
        "prompts": [
            {**prompt, "stories": groups[prompt["key"]]}
            for prompt in _PROMPTS
        ],
        "country_code": country_code,
        "local_count": local_count,
        "updated_at": datetime.now().astimezone().isoformat(timespec="minutes"),
        "source_url": "https://www.gdeltproject.org/",
    }
    cache.set(cache_key, result, _CACHE_SECONDS)
    return result
