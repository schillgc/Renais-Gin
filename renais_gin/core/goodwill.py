"""Build a cached goodwill digest from public Good News Network RSS feeds."""

import logging
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger(__name__)

_CACHE_SECONDS = 15 * 60
_FAILURE_CACHE_SECONDS = 60
_MAX_FEED_BYTES = 2_000_000
_FEEDS = {
    "world": "https://www.goodnewsnetwork.org/category/news/world/feed/",
    "us": "https://www.goodnewsnetwork.org/category/news/usa/feed/",
}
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
    "joy": ("joy", "celebrat", "birthday", "surprise", "reunited", "award", "hope"),
    "kindness": (
        "inspiring", "heroes", "volunteer", "donat", "rescue", "help", "kindness",
        "neighbor", "food bank", "adopt", "saved",
    ),
    "good_work": (
        "good earth", "science", "health", "kids", "school", "environment",
        "conservation", "research", "community", "restor", "protect",
    ),
}
_FOCUS_TERMS = {
    "environmental": ("good earth", "animals", "science", "environment", "forest", "river", "wildlife", "climate"),
    "community": ("inspiring", "heroes", "world", "usa", "health", "community", "neighbor", "volunteer"),
    "education": ("kids", "science", "school", "education", "student", "learn", "teacher", "research"),
    "other": (),
}


def _safe_country(country_code):
    if not isinstance(country_code, str):
        return ""
    value = country_code.strip().upper()
    return value if len(value) == 2 and value.isalpha() else ""


def _fetch_feed(feed_name, url, is_local=False):
    request = Request(
        url,
        headers={
            "User-Agent": "Renais-Gin/1.0 (dashboard public RSS reader)",
            "Accept": "application/rss+xml, application/xml, text/xml",
        },
    )
    try:
        with urlopen(request, timeout=6) as response:
            payload = response.read(_MAX_FEED_BYTES + 1)
        if len(payload) > _MAX_FEED_BYTES:
            raise ValueError("RSS feed exceeded the size limit")
        root = ElementTree.fromstring(payload)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, ElementTree.ParseError) as exc:
        logger.info("Goodwill %s RSS feed unavailable (%s).", feed_name, type(exc).__name__)
        return [], None

    channel = root.find("channel")
    if channel is None:
        return [], None

    updated_at = None
    build_date = channel.findtext("lastBuildDate")
    if build_date:
        try:
            updated_at = parsedate_to_datetime(build_date).astimezone().isoformat(timespec="minutes")
        except (TypeError, ValueError, OverflowError):
            pass

    articles = []
    for item in channel.findall("item")[:30]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not title or len(title) > 400 or len(link) > 2000:
            continue
        parsed_link = urlsplit(link)
        if (
            parsed_link.scheme != "https"
            or parsed_link.hostname not in {"www.goodnewsnetwork.org", "goodnewsnetwork.org"}
        ):
            continue
        topics = [
            (category.text or "").strip()
            for category in item.findall("category")
            if (category.text or "").strip()
        ]
        articles.append({
            "title": title,
            "url": link,
            "source": "Good News Network",
            "topics": topics,
            "is_local": is_local,
        })
    return articles, updated_at


def _category_for(article):
    searchable = " ".join([article["title"], *article["topics"]]).casefold()
    for category in ("kindness", "joy", "good_work"):
        if any(term in searchable for term in _CATEGORY_TERMS[category]):
            return category
    return "good_work"


def _focus_priority(article, focus):
    terms = _FOCUS_TERMS.get(focus, ())
    if not terms:
        return 1
    searchable = " ".join([article["title"], *article["topics"]]).casefold()
    return 0 if any(term in searchable for term in terms) else 1


def _load_articles(country_code):
    cache_key = f"goodwill-rss-v2-{country_code or 'global'}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    articles = []
    updated_at = None
    if country_code == "US":
        local_articles, updated_at = _fetch_feed("USA", _FEEDS["us"], is_local=True)
        articles.extend(local_articles)

    world_articles, world_updated_at = _fetch_feed("World", _FEEDS["world"])
    known_urls = {article["url"] for article in articles}
    articles.extend(article for article in world_articles if article["url"] not in known_urls)
    updated_at = updated_at or world_updated_at
    if not updated_at:
        updated_at = timezone.localtime().isoformat(timespec="minutes")

    result = {
        "articles": articles,
        "updated_at": updated_at,
        "available": bool(articles),
        "local_count": sum(article["is_local"] for article in articles),
    }
    cache.set(
        cache_key,
        result,
        _CACHE_SECONDS if articles else _FAILURE_CACHE_SECONDS,
    )
    return result


def get_goodwill_digest(country_code="", focus=""):
    """Return recent goodwill headlines and order them around a pledge focus."""
    country_code = _safe_country(country_code)
    if focus not in _FOCUS_TERMS:
        focus = ""

    feed = _load_articles(country_code)
    groups = {prompt["key"]: [] for prompt in _PROMPTS}
    ranked_articles = sorted(
        feed["articles"],
        key=lambda article: (
            _focus_priority(article, focus),
            not article["is_local"],
        ),
    )
    for article in ranked_articles:
        category = _category_for(article)
        if len(groups[category]) < 3:
            groups[category].append(article)

    return {
        "prompts": [
            {**prompt, "stories": groups[prompt["key"]]}
            for prompt in _PROMPTS
        ],
        "country_code": country_code,
        "local_count": feed["local_count"],
        "focus": focus,
        "feed_available": feed["available"],
        "updated_at": feed["updated_at"],
        "source_url": "https://www.goodnewsnetwork.org/more/rss-feeds/",
        "source_name": "Good News Network",
    }
