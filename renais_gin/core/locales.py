"""Primary interface languages used when a visitor chooses a country.

These are practical defaults, not claims that every country has one national
language. The global language picker remains available for multilingual areas.
"""

LANGUAGE_NAMES = {
    "ar": "Arabic", "am": "Amharic", "az": "Azerbaijani", "bg": "Bulgarian",
    "bn": "Bengali", "cs": "Czech", "da": "Danish", "de": "German",
    "el": "Greek", "en": "English", "es": "Spanish", "et": "Estonian",
    "fa": "Persian", "fi": "Finnish", "fr": "French", "ha": "Hausa",
    "he": "Hebrew", "hi": "Hindi", "hr": "Croatian", "hu": "Hungarian",
    "hy": "Armenian", "id": "Indonesian", "ig": "Igbo", "is": "Icelandic",
    "it": "Italian", "ja": "Japanese", "ka": "Georgian", "km": "Khmer",
    "ko": "Korean", "lo": "Lao", "lt": "Lithuanian", "lv": "Latvian",
    "ms": "Malay", "my": "Burmese", "ne": "Nepali", "nl": "Dutch",
    "no": "Norwegian", "pl": "Polish", "ps": "Pashto", "pt": "Portuguese",
    "ro": "Romanian", "ru": "Russian", "si": "Sinhala", "sk": "Slovak",
    "sl": "Slovenian", "so": "Somali", "sq": "Albanian", "sr": "Serbian",
    "sv": "Swedish", "sw": "Swahili", "ta": "Tamil", "th": "Thai",
    "tl": "Filipino", "tr": "Turkish", "uk": "Ukrainian", "ur": "Urdu",
    "uz": "Uzbek", "vi": "Vietnamese", "yo": "Yoruba", "zh": "Chinese",
    "ca": "Catalan", "dv": "Dhivehi", "dz": "Dzongkha", "fo": "Faroese",
    "ga": "Irish", "gd": "Scottish Gaelic", "ht": "Haitian Creole",
    "kk": "Kazakh", "ky": "Kyrgyz", "mk": "Macedonian", "mn": "Mongolian",
    "mt": "Maltese", "sm": "Samoan", "st": "Southern Sotho", "tg": "Tajik",
    "ti": "Tigrinya", "tk": "Turkmen", "to": "Tongan", "xh": "Xhosa", "zu": "Zulu",
    "af": "Afrikaans", "bi": "Bislama", "eu": "Basque", "fj": "Fijian",
    "gl": "Galician", "jv": "Javanese", "lb": "Luxembourgish", "ln": "Lingala",
    "mi": "Māori", "ny": "Chichewa", "rn": "Kirundi", "rw": "Kinyarwanda",
    "sn": "Shona", "ss": "Swati", "su": "Sundanese", "tn": "Tswana",
    "ts": "Tsonga", "ve": "Venda", "kg": "Kongo", "te": "Telugu",
    "mr": "Marathi", "gu": "Gujarati", "kn": "Kannada", "ml": "Malayalam",
    "pa": "Punjabi", "or": "Odia", "as": "Assamese", "bs": "Bosnian",
    "zh-hans": "Simplified Chinese", "zh-hant": "Traditional Chinese",
    "pt-br": "Brazilian Portuguese", "pt-pt": "European Portuguese",
}

# ISO 3166-1 alpha-2 country code to the usual first-choice public language.
# Multilingual countries can select another language in the page's language menu.
COUNTRY_LANGUAGES = {}


def _assign(language, countries):
    for country in countries.split():
        COUNTRY_LANGUAGES[country] = language


_assign("en", "AG AI AS AU BB BM BS BZ CA CC CK CX DM FJ FM GB GD GG GH GI GM GU GY IE IM JE JM KI KN KY LC LR LS MH MP MS MU MW NA NG NF NR NU NZ PG PN PW SC SH SG SL SZ TC TK TT TV UG UM US VC VG VI VU WS ZA ZM ZW")
_assign("es", "AR BO CL CO CR CU DO EC ES GQ GT HN MX NI PA PE PR PY SV UY VE")
_assign("fr", "BF BJ BL CD CF CG CI CM DJ FR GA GF GN GP GQ HT KM LU MC MF MG ML MQ NC NE PF PM RE SC SN TD TG WF YT")
_assign("pt", "AO BR CV GW MZ PT ST TL")
_assign("de", "AT CH DE LI")
_assign("it", "IT SM VA")
_assign("nl", "AW BQ CW NL SR SX")
_assign("ar", "AE BH DZ EG IQ JO KW LB LY MA MR OM PS QA SA SD SY TN YE")
_assign("ru", "BY KG RU")
_assign("hi", "IN")
_assign("zh", "CN HK MO TW")
_assign("ja", "JP")
_assign("ko", "KP KR")
_assign("bn", "BD")
_assign("ur", "PK")
_assign("id", "ID")
_assign("ms", "BN MY")
_assign("tr", "TR")
_assign("fa", "AF IR")
_assign("sw", "KE TZ")
_assign("am", "ET")
_assign("th", "TH")
_assign("vi", "VN")
_assign("pl", "PL")
_assign("uk", "UA")
_assign("ro", "MD RO")
_assign("el", "CY GR")
_assign("he", "IL")
_assign("cs", "CZ")
_assign("hu", "HU")
_assign("sv", "SE")
_assign("no", "NO")
_assign("da", "DK")
_assign("fi", "FI")
_assign("sr", "RS")
_assign("hr", "HR")
_assign("sq", "AL XK")
_assign("bg", "BG")
_assign("sk", "SK")
_assign("sl", "SI")
_assign("et", "EE")
_assign("lv", "LV")
_assign("lt", "LT")
_assign("si", "LK")
_assign("ne", "NP")
_assign("my", "MM")
_assign("km", "KH")
_assign("lo", "LA")
_assign("tl", "PH")
_assign("so", "SO")
_assign("ha", "NE")
_assign("uz", "UZ")
_assign("az", "AZ")
_assign("ka", "GE")
_assign("hy", "AM")
_assign("ps", "AF")
_assign("is", "IS")
_assign("ca", "AD")
_assign("dz", "BT")
_assign("fo", "FO")
_assign("ht", "HT")
_assign("kk", "KZ")
_assign("ky", "KG")
_assign("mk", "MK")
_assign("mn", "MN")
_assign("mt", "MT")
_assign("dv", "MV")
_assign("ti", "ER")
_assign("tg", "TJ")
_assign("tk", "TM")
_assign("to", "TO")
_assign("sm", "WS")
_assign("st", "LS")
_assign("zu", "ZA")
_assign("xh", "ZA")
_assign("nl", "BE")
_assign("en", "GH NG ZA ZW")
_assign("en", "ZA")
_assign("bs", "BA")
_assign("sr", "ME")
_assign("sv", "AX")
_assign("da", "GL")
_assign("no", "SJ")
_assign("ga", "IE")
_assign("mt", "MT")
_assign("lb", "LU")
_assign("mi", "NZ")
_assign("rn", "BI")
_assign("rw", "RW")
_assign("sn", "ZW")
_assign("ny", "MW")
_assign("tn", "BW")
_assign("ss", "SZ")
_assign("af", "ZA")
_assign("mi", "NZ")
_assign("bi", "VU")
_assign("fj", "FJ")
_assign("ln", "CD CG")
_assign("kg", "CG")
_assign("eu", "ES")
_assign("gl", "ES")
_assign("lb", "LU")
_assign("te", "IN")
_assign("mr", "IN")
_assign("gu", "IN")
_assign("kn", "IN")
_assign("ml", "IN")
_assign("pa", "IN")
_assign("or", "IN")
_assign("as", "IN")
_assign("jv", "ID")
_assign("su", "ID")
# Prefer the broadest public default where a country has several official
# languages. The alternatives remain available from the global language menu.
_assign("es", "ES GQ")
_assign("hi", "IN")
_assign("id", "ID")
_assign("en", "NZ ZA")
_assign("fr", "CD CG")
_assign("en", "ZA")
_assign("ar", "EH")
_assign("en", "SS GS IO")
_assign("fr", "TF")
_assign("zh-hans", "CN")
_assign("zh-hant", "HK MO TW")
_assign("pt-br", "BR")
_assign("pt-pt", "PT")
