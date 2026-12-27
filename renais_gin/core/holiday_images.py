"""Cached holiday artwork from optional Cloudflare or local image models."""

import base64
import binascii
from contextlib import nullcontext
from datetime import timedelta
import hashlib
import json
import logging
import secrets
from threading import RLock
from urllib.error import URLError
from urllib.request import Request, urlopen

import pycountry
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import connections, transaction
from django.utils import timezone

from .models import AIUsageDailyQuota, AIUsageRecord, HolidayImageCache


logger = logging.getLogger(__name__)

_CLOUDFLARE_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
_MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_MAX_IMAGE_BYTES = 6 * 1024 * 1024
_PENDING_TIMEOUT = timedelta(minutes=3)
_FAILURE_COOLDOWN = timedelta(minutes=15)
_PROMPT_VERSION = "holiday-art-v6"
_SQLITE_WRITE_LOCK = RLock()

_HOLIDAY_MOODS = (
    (
        ("lunar new year", "chinese new year", "seollal", "tet"),
        "renewal, family connection, generosity, and hopeful beginnings",
    ),
    (
        ("diwali", "deepavali"),
        "light overcoming darkness, generosity, learning, and joyful renewal",
    ),
    (
        ("eid",),
        "gratitude, hospitality, generosity, and caring for one's community",
    ),
    (
        ("hanukkah",),
        "resilience, hope, family connection, and the warmth of shared light",
    ),
    (
        ("christmas",),
        "peace, generosity, compassion, and the warmth of community",
    ),
    (
        ("thanksgiving",),
        "gratitude, generosity, and welcoming care around a shared table",
    ),
    (
        ("martin luther king",),
        "nonviolent civic action, dignity, service, and care for neighbors",
    ),
    (
        ("valentine",),
        "kindness, affection, friendship, and care in all forms",
    ),
    (
        ("easter",),
        "hope, renewal, compassion, and the joy of springtime",
    ),
    (
        ("independence day", "national day"),
        "shared civic hope, peaceful community pride, and care for one another",
    ),
    (
        ("new year",),
        "hopeful renewal, joy, shared aspirations, and welcoming new beginnings",
    ),
)

_COUNTRY_NAME_OVERRIDES = {
    "CD": "Democratic Republic of the Congo",
    "CG": "Republic of the Congo",
    "EH": "Western Sahara",
    "FM": "Federated States of Micronesia",
    "KP": "North Korea",
    "KR": "South Korea",
    "UK": "United Kingdom",
    "XK": "Kosovo",
}

_COUNTRY_HOLIDAY_CUES = (
    (
        "US",
        ("christmas",),
        "a decorated evergreen tree with handmade ornaments beside a warm shared community meal",
    ),
    (
        "US",
        ("new year's day",),
        "a close view of a rose-covered Rose Parade float with neighbors gathered along its route",
    ),
    (
        "US",
        ("martin luther king",),
        "neighbors assembling food boxes together at a community service project, without portraits or slogans",
    ),
    ("PH", ("christmas",), "glowing parol star lanterns in neighborhood windows"),
    (
        "IN",
        ("diwali", "deepavali"),
        "small glowing diyas, colorful rangoli patterns, and marigold garlands",
    ),
    (
        "JP",
        ("new year",),
        "kadomatsu pine-and-bamboo arrangements and shimenawa decorations",
    ),
    (
        "CN",
        ("lunar new year", "chinese new year"),
        "red lanterns, seasonal blossoms, and a welcoming family reunion",
    ),
    (
        "VN",
        ("tet", "lunar new year"),
        "regionally fitting peach blossoms in the north or yellow apricot blossoms in the south",
    ),
    (
        "KR",
        ("seollal", "lunar new year"),
        "family greetings and a shared bowl of tteokguk",
    ),
    (
        "MX",
        ("christmas",),
        "poinsettias and warm candlelight from a community posada",
    ),
    (
        "US",
        ("thanksgiving",),
        "a shared autumn harvest meal and neighbors sharing food, without colonial imagery",
    ),
    (
        "CA",
        ("thanksgiving",),
        "a regional autumn harvest table and neighbors sharing food, without U.S. Thanksgiving symbols",
    ),
    (
        "AU",
        ("christmas",),
        "a warm-season evening gathering with native foliage and no winter snow",
    ),
    (
        "ZA",
        ("christmas",),
        "bright southern-summer botanicals and an outdoor shared meal",
    ),
    (
        "GB",
        ("christmas",),
        "evergreen decorations and festive table crackers, with no printed text",
    ),
    (
        "DE",
        ("christmas",),
        "a candlelit seasonal market stall with evergreen and handcrafted decorations",
    ),
)


class HolidayImageError(Exception):
    """Raised when an image provider cannot return a valid image."""


def _configured_providers():
    provider = settings.HOLIDAY_IMAGE_PROVIDER
    if provider == "disabled":
        return ()
    if provider == "cloudflare":
        return ("cloudflare",)
    if provider == "local":
        return ("local",)

    providers = []
    if settings.AI_CLOUDFLARE_ACCOUNT_ID and settings.AI_CLOUDFLARE_API_TOKEN:
        providers.append("cloudflare")
    if settings.HOLIDAY_IMAGE_LOCAL_URL:
        providers.append("local")
    return tuple(providers)


def is_image_generation_available():
    return bool(_configured_providers())


def country_display_name(country_code):
    country_code = country_code.upper()
    country = pycountry.countries.get(alpha_2=country_code)
    return (
        _COUNTRY_NAME_OVERRIDES.get(country_code)
        or (country.common_name if country and hasattr(country, "common_name") else None)
        or (country.name if country else f"country identified by ISO code {country_code}")
    )


def holiday_art_direction(country_code, holiday):
    holiday_name = holiday["name"][:120]
    holiday_lower = holiday_name.casefold()
    goodwill = next(
        (
            goodwill
            for keywords, goodwill in _HOLIDAY_MOODS
            if any(keyword in holiday_lower for keyword in keywords)
        ),
        "kindness, gratitude, peace, generosity, and a welcoming sense of community",
    )
    local_cue = next(
        (
            cue
            for region, keywords, cue in _COUNTRY_HOLIDAY_CUES
            if region == country_code.upper()
            and any(keyword in holiday_lower for keyword in keywords)
        ),
        "",
    )
    return {
        "country_name": country_display_name(country_code),
        "goodwill": goodwill,
        "local_cue": local_cue,
    }


def _cache_key(country_code, holiday):
    identity = "\0".join((
        _PROMPT_VERSION,
        country_code,
        holiday["date"],
        holiday["name"],
        holiday["season"],
    ))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _build_prompt(country_code, holiday):
    holiday_name = holiday["name"][:120]
    direction = holiday_art_direction(country_code, holiday)
    country_name = direction["country_name"]
    goodwill = direction["goodwill"]
    local_cue = direction["local_cue"]
    local_cue_instruction = (
        f" For this country and holiday, include this recognizable local detail: "
        f"{local_cue}. "
        if local_cue
        else ""
    )
    return (
        f"Create a beautiful, richly detailed, photorealistic editorial photograph for "
        f"{holiday_name} in {country_name} (ISO 3166-1 alpha-2: {country_code}), "
        f"during the local {holiday['season']} season. Convey {goodwill}. "
        f"{local_cue_instruction}"
        "Make the holiday and country unmistakable through one or two widely "
        "recognized, locally appropriate celebration details, materials, "
        "seasonal plants, foods, lighting, or architecture—not generic global "
        "holiday clip art. Choose imagery that is genuinely associated with "
        "this specific holiday in this country; do not invent customs or mix "
        "unrelated religious or cultural symbols. Traditions vary among "
        "communities and families, so be welcoming without implying everyone "
        "celebrates in the same way. Respect sacred symbols and avoid costume "
        "caricatures, stereotypes, or exoticizing people. Use the supplied "
        "season accurately; do not assume snow or cold weather. If people "
        "appear, show a small, diverse, non-identifiable community sharing "
        "kindness or celebration. Make the holiday's defining object, activity, "
        "or gathering the central visual focus. Keep the scene grounded and "
        "foreground-led with its defining practice, objects, decorations, food, "
        "crafts, architecture, or community gathering. Never make the sky, "
        "stars, moon, celestial effects, fireworks, or generic lights the main "
        "or only subject, regardless of holiday. If relevant, keep them small "
        "and distant behind a clear grounded celebration. No sky-only "
        "compositions. Photorealistic editorial photography, landscape composition, "
        "natural directional light, authentic tactile materials, thoughtful color, "
        "crisp realistic detail. Avoid illustration, painting, and infographic styles. "
        "No text, letters, logos, labels, watermark, alcohol, or recognizable "
        "faces. Decorative artwork only."
    )


def _read_json_response(request, timeout):
    try:
        with urlopen(request, timeout=timeout) as response:
            response_body = response.read(_MAX_RESPONSE_BYTES + 1)
    except (OSError, TimeoutError, URLError) as exc:
        raise HolidayImageError("The image provider is unavailable.") from exc

    if len(response_body) > _MAX_RESPONSE_BYTES:
        raise HolidayImageError("The image provider returned an oversized response.")
    try:
        result = json.loads(response_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HolidayImageError("The image provider returned invalid data.") from exc
    if not isinstance(result, dict):
        raise HolidayImageError("The image provider returned invalid data.")
    return result


def _post_json(url, payload, headers=None, timeout=60):
    request_headers = {"Content-Type": "application/json"}
    if headers:
        request_headers.update(headers)
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=True).encode("utf-8"),
        headers=request_headers,
        method="POST",
    )
    return _read_json_response(request, timeout)


def _post_multipart(url, fields, headers=None, timeout=60):
    boundary = f"----renais-gin-{secrets.token_hex(16)}"
    parts = []
    for name, value in fields.items():
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    parts.append(f"--{boundary}--\r\n".encode("ascii"))

    request_headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
    }
    if headers:
        request_headers.update(headers)
    request = Request(
        url,
        data=b"".join(parts),
        headers=request_headers,
        method="POST",
    )
    return _read_json_response(request, timeout)


def _decode_image(encoded):
    if not isinstance(encoded, str):
        raise HolidayImageError("The image provider returned invalid image data.")
    if encoded.startswith("data:"):
        _, separator, encoded = encoded.partition(",")
        if not separator:
            raise HolidayImageError("The image provider returned invalid image data.")
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HolidayImageError("The image provider returned invalid image data.") from exc

    if not image_bytes or len(image_bytes) > _MAX_IMAGE_BYTES:
        raise HolidayImageError("The image provider returned an invalid image size.")
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return image_bytes, "image/jpeg", "jpg"
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return image_bytes, "image/png", "png"
    raise HolidayImageError("The image provider returned an unsupported image.")


def _generate_cloudflare_image(prompt, cache_key):
    result = _post_multipart(
        (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{settings.AI_CLOUDFLARE_ACCOUNT_ID}/ai/run/{_CLOUDFLARE_MODEL}"
        ),
        {
            "prompt": prompt,
            "width": 1024,
            "height": 768,
            "seed": int(cache_key[:8], 16),
        },
        headers={
            "Authorization": f"Bearer {settings.AI_CLOUDFLARE_API_TOKEN}",
        },
    )
    image = result.get("result")
    if result.get("success") is not True or not isinstance(image, dict):
        raise HolidayImageError("The image provider returned invalid data.")
    return _decode_image(image.get("image"))


def _generate_local_image(prompt):
    result = _post_json(
        f"{settings.HOLIDAY_IMAGE_LOCAL_URL}/sdapi/v1/txt2img",
        {
            "prompt": prompt,
            "negative_prompt": "text, letters, logo, label, watermark, blurry, low quality",
            "steps": 20,
            "width": 768,
            "height": 512,
            "cfg_scale": 6.5,
            "batch_size": 1,
            "n_iter": 1,
        },
    )
    images = result.get("images")
    if not isinstance(images, list) or not images:
        raise HolidayImageError("The local image provider returned invalid data.")
    return _decode_image(images[0])


def _reserve_cloudflare_quota():
    today = timezone.localdate()
    with _database_write_lock():
        quota, _ = AIUsageDailyQuota.objects.get_or_create(
            provider="cloudflare",
            usage_date=today,
        )
        with transaction.atomic():
            quota = AIUsageDailyQuota.objects.select_for_update().get(pk=quota.pk)
            if quota.image_request_count >= settings.HOLIDAY_IMAGE_DAILY_LIMIT:
                return False
            quota.image_request_count += 1
            quota.save(update_fields=["image_request_count"])
            return True


def _generate_image(country_code, holiday, cache_key, providers):
    prompt = _build_prompt(country_code, holiday)
    for provider in providers:
        if provider == "cloudflare":
            if not _reserve_cloudflare_quota():
                continue

        try:
            if provider == "cloudflare":
                generated = _generate_cloudflare_image(prompt, cache_key)
            else:
                generated = _generate_local_image(prompt)
            image_bytes, image_type, extension = generated
        except HolidayImageError:
            logger.info("Holiday image provider failed; trying the next provider.")
            continue
        return image_bytes, image_type, extension, provider
    raise HolidayImageError("No configured image provider returned an image.")


def _claim_cache_entry(cache_key):
    now = timezone.now()
    with _database_write_lock():
        asset, created = HolidayImageCache.objects.get_or_create(
            cache_key=cache_key,
        )
        with transaction.atomic():
            asset = HolidayImageCache.objects.select_for_update().get(pk=asset.pk)

            if (
                asset.status == "ready"
                and asset.image_file
                and default_storage.exists(asset.image_file.name)
            ):
                return asset, "ready"
            if (
                asset.status == "pending"
                and not created
                and now - asset.updated_at < _PENDING_TIMEOUT
            ):
                return asset, "pending"
            if (
                asset.status == "failed"
                and asset.retry_after
                and asset.retry_after > now
            ):
                return asset, "failed"

            asset.status = "pending"
            asset.retry_after = None
            asset.save(update_fields=["status", "retry_after", "updated_at"])
            return asset, "claimed"


def _reserve_user_request(user, provider):
    """Reserve a per-user hourly request slot for holiday image generation.

    Uses database row locking to serialize concurrent requests from the same
    account, preventing race conditions when multiple requests arrive
    simultaneously. Returns the created AIUsageRecord, or None if the hourly
    limit has been reached.
    """
    hour_ago = timezone.now() - timedelta(hours=1)
    with _database_write_lock(), transaction.atomic():
        # Lock the user row to serialize concurrent requests from the same account;
        # without this, concurrent requests can all pass the same count.
        user = get_user_model().objects.select_for_update().get(pk=user.pk)
        recent_requests = AIUsageRecord.objects.filter(
            user=user,
            feature="holiday_image",
            requested_at__gte=hour_ago,
        ).count()
        if recent_requests >= settings.HOLIDAY_IMAGE_USER_HOURLY_LIMIT:
            return None
        return AIUsageRecord.objects.create(
            user=user,
            provider=provider,
            feature="holiday_image",
        )


def _mark_failed(asset):
    with _database_write_lock(), transaction.atomic():
        asset.status = "failed"
        asset.retry_after = timezone.now() + _FAILURE_COOLDOWN
        asset.save(update_fields=["status", "retry_after", "updated_at"])


def _mark_rate_limited(asset):
    with _database_write_lock(), transaction.atomic():
        asset.status = "failed"
        asset.retry_after = timezone.now()
        asset.save(update_fields=["status", "retry_after", "updated_at"])


def _database_write_lock():
    if connections["default"].vendor == "sqlite":
        return _SQLITE_WRITE_LOCK
    return nullcontext()


def get_or_generate_holiday_image(user, country_code, holiday):
    """Return a cached image, or generate and persist it using configured providers."""
    cache_key = _cache_key(country_code, holiday)
    existing = HolidayImageCache.objects.filter(cache_key=cache_key).first()
    if (
        existing
        and existing.status == "ready"
        and existing.image_file
        and default_storage.exists(existing.image_file.name)
    ):
        return existing, "ready"

    providers = _configured_providers()
    if not providers:
        return None, "unavailable"

    asset, state = _claim_cache_entry(cache_key)
    if state != "claimed":
        return asset, state

    usage_record = _reserve_user_request(user, providers[0])
    if usage_record is None:
        _mark_rate_limited(asset)
        return asset, "rate-limited"

    try:
        image_bytes, image_type, extension, provider = _generate_image(
            country_code,
            holiday,
            cache_key,
            providers,
        )
        asset.image_file.save(
            f"{cache_key}.{extension}",
            ContentFile(image_bytes),
            save=False,
        )
        with _database_write_lock(), transaction.atomic():
            asset.image_type = image_type
            asset.provider = provider
            asset.status = "ready"
            asset.retry_after = None
            asset.save(update_fields=[
                "image_file",
                "image_type",
                "provider",
                "status",
                "retry_after",
                "updated_at",
            ])
            usage_record.provider = provider
            usage_record.save(update_fields=["provider"])
        return asset, "ready"
    except (HolidayImageError, OSError):
        _mark_failed(asset)
        logger.info("Holiday image generation failed; using seasonal CSS fallback.")
        return asset, "unavailable"
