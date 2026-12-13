from .locales import COUNTRY_LANGUAGES, LANGUAGE_NAMES


def language_picker(request):
    """Share the automatic country-language map with the global language picker."""
    from django.conf import settings

    return {
        "country_languages": COUNTRY_LANGUAGES,
        "interface_languages": sorted(LANGUAGE_NAMES.items(), key=lambda item: item[1]),
        "interface_translation_enabled": settings.AI_ENABLED,
    }
