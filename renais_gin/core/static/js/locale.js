document.addEventListener("DOMContentLoaded", () => {
    const languageSelect = document.getElementById("interface-language");
    const status = document.getElementById("translation-status");
    const retryButton = document.getElementById("translation-retry");
    const endpoint = document.documentElement.dataset.translationEndpoint;
    const enabled = document.documentElement.dataset.translationEnabled === "true";
    const countryLanguagesNode = document.getElementById("country-language-map");
    if (!languageSelect || !status || !endpoint || !countryLanguagesNode) return;

    let countryLanguages = {};
    try {
        const parsed = JSON.parse(countryLanguagesNode.textContent ?? "");
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return;
        countryLanguages = parsed;
    } catch {
        return;
    }
    // Cache the option set once; hasLanguage/languageLabel run on every scan.
    const languageOptions = Array.from(languageSelect.options);
    const languageValues = new Set(languageOptions.map((option) => option.value));

    const textSources = new WeakMap();
    const attributeSources = new WeakMap();
    const translated = new Map();
    const textNodes = new Set();
    const elements = new Set();
    let selectedLanguage = "en";
    let automatic = true;
    let countryLanguageFallback = false;
    let requestInProgress = false;
    let rescanNeeded = false;
    let scanTimer = null;
    const translateTitle = !/^\/circles\/\d+\/?$/.test(window.location.pathname);
    const originalTitle = document.title;

    const preferredCountry = () => {
        let storedRegion = "";
        try { storedRegion = window.localStorage.getItem("renais-holiday-region") || ""; } catch { /* optional storage */ }
        const region = document.getElementById("holiday-region-select")?.value
            || storedRegion
            || document.querySelector("[data-profile-country]")?.dataset.profileCountry
            || document.querySelector("[data-geolocation-country]")?.dataset.geolocationCountry
            || "";
        return region.toUpperCase();
    };
    const browserLanguage = () => {
        let locale;
        try { locale = new Intl.Locale(navigator.language || "en"); } catch { return "en"; }
        let language = locale.language.toLowerCase();
        if (language === "zh") {
            language = locale.script?.toLowerCase() === "hant"
                || ["tw", "hk", "mo"].includes(locale.region?.toLowerCase())
                ? "zh-hant"
                : "zh-hans";
        } else if (language === "pt" && locale.region) {
            const variant = `pt-${locale.region.toLowerCase()}`;
            if (hasLanguage(variant)) language = variant;
        }
        return hasLanguage(language) ? language : "en";
    };
    const languageForCountry = (country) => {
        const language = countryLanguages[country];
        countryLanguageFallback = Boolean(country && (!language || !hasLanguage(language)));
        return language && hasLanguage(language) ? language : browserLanguage();
    };
    const hasLanguage = (language) => languageValues.has(language);
    const languageLabel = (language) =>
        languageOptions.find((option) => option.value === language)?.textContent || language;
    const setLanguageStatus = (message, retry = false) => {
        status.textContent = message;
        if (retryButton) retryButton.hidden = !retry;
    };
    const setCookie = (language) => {
        const secure = window.location.protocol === "https:" ? "; Secure" : "";
        document.cookie = `django_language=${encodeURIComponent(language)}; Max-Age=31536000; Path=/; SameSite=Lax${secure}`;
    };
    const sourceText = (node) => {
        if (!textSources.has(node)) textSources.set(node, node.nodeValue);
        return textSources.get(node);
    };
    const optionFlag = (node, source) => {
        if (node.parentElement?.tagName !== "OPTION") return "";
        return /^([\u{1F1E6}-\u{1F1FF}]{2})\s+/u.exec(source.trim())?.[1] || "";
    };
    const translationSource = (node, source) =>
        source.trim().slice(optionFlag(node, source).length).trim();
    const sourceAttribute = (element, name) => {
        let sources = attributeSources.get(element);
        if (!sources) {
            sources = new Map();
            attributeSources.set(element, sources);
        }
        if (!sources.has(name)) sources.set(name, element.getAttribute(name));
        return sources.get(name);
    };
    const isPrivate = (element) => Boolean(element?.closest(
        "[data-translation-private], [data-translation-ignore], script, style, noscript"
    ));

    const collect = () => {
        for (const node of textNodes) if (!node.isConnected) textNodes.delete(node);
        for (const element of elements) if (!element.isConnected) elements.delete(element);
        const pending = new Map();
        if (translateTitle && originalTitle.trim()) pending.set(originalTitle.trim(), originalTitle.trim());
        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        let node;
        while ((node = walker.nextNode())) {
            if (!node.parentElement || isPrivate(node.parentElement)) continue;
            const source = sourceText(node);
            if (!source?.trim() || !/[\p{L}]/u.test(source)) continue;
            textNodes.add(node);
            const translation = translationSource(node, source);
            if (translation) pending.set(translation, translation);
        }
        document.body.querySelectorAll("[alt], [title], [placeholder], [aria-label]").forEach((element) => {
            if (isPrivate(element)) return;
            ["alt", "title", "placeholder", "aria-label"].forEach((name) => {
                if (!element.hasAttribute(name)) return;
                const source = sourceAttribute(element, name);
                if (!source?.trim() || !/[\p{L}]/u.test(source)) return;
                elements.add(element);
                pending.set(source.trim(), source.trim());
            });
        });
        return [...pending.keys()].filter((value) => !translated.has(`${selectedLanguage}\n${value}`));
    };

    const csrfToken = () => document.querySelector("#language-csrf [name=csrfmiddlewaretoken]")?.value || "";
    const translateBatch = async (strings, language) => {
        const response = await fetch(endpoint, {
            method: "POST",
            credentials: "same-origin",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": csrfToken(),
            },
            body: JSON.stringify({ language, strings }),
        });
        const data = await response.json().catch(() => null);
        if (!response.ok || !data?.translations || typeof data.translations !== "object") {
            throw new Error(data?.error || "Translation is temporarily unavailable.");
        }
        Object.entries(data.translations).forEach(([source, value]) => {
            if (typeof value === "string") translated.set(`${language}\n${source}`, value);
        });
    };
    const applyTranslations = () => {
        const translatedTitle = translated.get(`${selectedLanguage}\n${originalTitle.trim()}`);
        if (translateTitle && translatedTitle) document.title = translatedTitle;
        else if (translateTitle) document.title = originalTitle;
        textNodes.forEach((node) => {
            if (!node.isConnected || isPrivate(node.parentElement)) return;
            const source = sourceText(node);
            const leading = source.match(/^\s*/)?.[0] || "";
            const trailing = source.match(/\s*$/)?.[0] || "";
            const flag = optionFlag(node, source);
            const translation = translationSource(node, source);
            const value = translated.get(`${selectedLanguage}\n${translation}`);
            const nextValue = value
                ? `${leading}${flag ? `${flag} ` : ""}${value}${trailing}`
                : source;
            // Writing an identical value still queues a characterData
            // mutation, which would reschedule scans forever.
            if (node.nodeValue !== nextValue) node.nodeValue = nextValue;
        });
        elements.forEach((element) => {
            if (!element.isConnected || isPrivate(element)) return;
            ["alt", "title", "placeholder", "aria-label"].forEach((name) => {
                if (!element.hasAttribute(name)) return;
                const source = sourceAttribute(element, name);
                if (typeof source !== "string") return;
                const value = translated.get(`${selectedLanguage}\n${source.trim()}`);
                const nextValue = value || source;
                if (element.getAttribute(name) !== nextValue) {
                    element.setAttribute(name, nextValue);
                }
            });
        });
    };
    const scanAndTranslate = async () => {
        if (requestInProgress) {
            rescanNeeded = true;
            return;
        }
        requestInProgress = true;
        const requestedLanguage = selectedLanguage;
        try {
            const missing = collect();
            if (!enabled && requestedLanguage !== "en" && missing.length) {
                document.documentElement.lang = "en";
                setLanguageStatus("Translation needs a configured AI provider. The page is shown in its original language.", true);
                return;
            }
            for (let index = 0; index < missing.length; index += 60) {
                await translateBatch(missing.slice(index, index + 60), requestedLanguage);
                if (selectedLanguage !== requestedLanguage) {
                    rescanNeeded = true;
                    return;
                }
            }
            applyTranslations();
            document.documentElement.lang = requestedLanguage;
            const fallbackNote = automatic && countryLanguageFallback
                ? " No country default is listed, so the browser language is used."
                : "";
            const completionMessage = requestedLanguage === "en"
                ? "Page language: English."
                : `Page translated into ${languageLabel(requestedLanguage)}.`;
            setLanguageStatus(`${completionMessage}${fallbackNote}`);
        } catch (error) {
            document.documentElement.lang = "en";
            setLanguageStatus(
                error instanceof Error && error.message
                    ? error.message
                    : "Translation is temporarily unavailable.",
                true
            );
        } finally {
            requestInProgress = false;
            if (rescanNeeded) {
                rescanNeeded = false;
                scheduleScan();
            }
        }
    };
    const scheduleScan = () => {
        window.clearTimeout(scanTimer);
        scanTimer = window.setTimeout(scanAndTranslate, 500);
    };
    const chooseLanguage = (language, byCountry) => {
        const previousLanguage = selectedLanguage;
        automatic = byCountry;
        if (!byCountry) countryLanguageFallback = false;
        selectedLanguage = hasLanguage(language)
            ? language
            : "en";
        document.documentElement.lang = "en";
        setCookie(selectedLanguage);
        if (selectedLanguage !== "en" && enabled) {
            setLanguageStatus("Interface text is sent to the configured AI provider for translation; personal pledge and tasting text stays on this page.");
        }
        if (automatic) {
            languageSelect.value = "auto";
            try { window.localStorage.removeItem("renais-ui-language"); } catch { /* optional storage */ }
        } else {
            languageSelect.value = selectedLanguage;
            try { window.localStorage.setItem("renais-ui-language", selectedLanguage); } catch { /* optional storage */ }
        }
        if (requestInProgress && selectedLanguage !== previousLanguage) rescanNeeded = true;
        applyTranslations();
        scheduleScan();
    };

    retryButton?.addEventListener("click", () => {
        setLanguageStatus("Retrying translation…");
        scheduleScan();
    });

    languageSelect.addEventListener("change", () => {
        if (languageSelect.value === "auto") {
            const country = preferredCountry();
            chooseLanguage(country ? languageForCountry(country) : browserLanguage(), true);
            return;
        }
        chooseLanguage(languageSelect.value, false);
    });
    document.addEventListener("renais:region-change", (event) => {
        const region = event.detail?.region || "";
        const language = region ? languageForCountry(region) : browserLanguage();
        if (!region) countryLanguageFallback = false;
        chooseLanguage(language, true);
    });
    document.addEventListener("renais:country-ready", (event) => {
        const region = event.detail?.region || preferredCountry();
        const language = region ? languageForCountry(region) : browserLanguage();
        if (!region) countryLanguageFallback = false;
        chooseLanguage(language, true);
    });

    let savedLanguage = "";
    try { savedLanguage = window.localStorage.getItem("renais-ui-language") || ""; } catch { /* optional storage */ }
    if (savedLanguage && hasLanguage(savedLanguage)) {
        chooseLanguage(savedLanguage, false);
    } else {
        const country = preferredCountry();
        const language = country ? languageForCountry(country) : browserLanguage();
        chooseLanguage(language, true);
    }

    const observer = new MutationObserver((mutations) => {
        if (mutations.some((mutation) => mutation.type === "childList" || mutation.type === "characterData")) {
            scheduleScan();
        }
    });
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });
});
