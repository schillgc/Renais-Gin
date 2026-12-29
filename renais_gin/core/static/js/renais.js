document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("textarea[data-max-length]").forEach((textarea) => {
        const maxLength = Number.parseInt(textarea.dataset.maxLength, 10);
        if (!Number.isFinite(maxLength) || maxLength < 1) {
            return;
        }

        if (textarea.nextElementSibling?.classList.contains("character-counter")) {
            return;
        }
        const counter = document.createElement("div");
        counter.className = "form-text text-end character-counter";
        textarea.insertAdjacentElement("afterend", counter);

        const updateCounter = () => {
            const length = textarea.value.length;
            counter.textContent = `${length}/${maxLength} characters`;
            counter.style.color = length > maxLength * 0.9
                ? "#dc3545"
                : length > maxLength * 0.75
                    ? "#ffc107"
                    : "#6c757d";
        };

        textarea.addEventListener("input", updateCounter);
        updateCounter();
    });

    const holidayHero = document.querySelector("[data-holiday-experience]");
    if (holidayHero) {
        initializeHolidayExperience(holidayHero);
    }

    const goodwillFeed = document.querySelector("[data-goodwill-feed]");
    if (goodwillFeed) {
        initializeGoodwillFeed(goodwillFeed);
    }

    const ginFlight = document.querySelector("[data-gin-flight]");
    if (ginFlight) {
        initializeGinFlightBuilder(ginFlight);
    }

    const ginMarket = document.querySelector("[data-gin-market]");
    if (ginMarket) {
        initializeGinMarketGuide(ginMarket);
    }

    const coach = document.getElementById("pledge-ai-coach");
    if (!coach) {
        return;
    }

    const requestButton = document.getElementById("pledge-ai-request");
    const consentCheckbox = document.getElementById("pledge-ai-consent");
    const feedback = document.getElementById("pledge-ai-feedback");
    const pledgeForm = document.getElementById("pledge-submission-form");
    if (!requestButton || !consentCheckbox || !feedback || !pledgeForm) {
        return;
    }

    requestButton.addEventListener("click", async () => {
        feedback.textContent = "";
        if (!consentCheckbox.checked) {
            feedback.textContent = "Consent is required before sending your draft.";
            return;
        }

        const csrfToken = pledgeForm.querySelector('[name="csrfmiddlewaretoken"]')?.value;
        const pledgeText = pledgeForm.querySelector('[name="pledge_text"]')?.value ?? "";
        const impactPlan = pledgeForm.querySelector('[name="impact_plan"]')?.value ?? "";
        if (!csrfToken || !coach.dataset.endpoint) {
            feedback.textContent = "Unable to start a secure request. Reload the page and try again.";
            return;
        }

        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), 55_000);
        requestButton.disabled = true;
        coach.setAttribute("aria-busy", "true");
        feedback.textContent = "Requesting suggestions...";

        try {
            const response = await fetch(coach.dataset.endpoint, {
                method: "POST",
                credentials: "same-origin",
                signal: controller.signal,
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken,
                },
                body: JSON.stringify({
                    pledge_text: pledgeText,
                    impact_plan: impactPlan,
                    consent: true,
                }),
            });
            const data = await response.json().catch(() => null);
            if (!response.ok) {
                throw new Error(
                    typeof data?.error === "string"
                        ? data.error
                        : "AI feedback is temporarily unavailable."
                );
            }
            if (typeof data?.feedback !== "string") {
                throw new Error("AI feedback is temporarily unavailable.");
            }
            feedback.textContent = data.feedback;
        } catch (error) {
            feedback.textContent = error?.name === "AbortError"
                ? "The request timed out. Try again later."
                : error?.message && error.message !== "Failed to fetch"
                    ? error.message
                    : "AI feedback is temporarily unavailable.";
        } finally {
            window.clearTimeout(timeout);
            consentCheckbox.checked = false;
            requestButton.disabled = false;
            coach.removeAttribute("aria-busy");
        }
    });
});

/**
 * Cap a tasting flight at three bottles and summarize the selection.
 * @param {HTMLElement} builder - Root element carrying the data hooks.
 */
function initializeGinFlightBuilder(builder) {
    const choices = Array.from(builder.querySelectorAll("[data-gin-flight-choice]"));
    const result = builder.querySelector("[data-gin-flight-result]");
    if (!result || !choices.length) return;

    const update = (changed) => {
        const selected = choices.filter((choice) => choice.checked);
        if (selected.length > 3) {
            changed.checked = false;
            result.textContent = "A tasting flight fits three bottles. Remove one before adding another.";
            return;
        }
        if (!selected.length) {
            result.textContent = "Choose up to three bottles below.";
            return;
        }
        result.textContent = `Your flight: ${selected.map((choice) => `${choice.value} (${choice.dataset.style})`).join(" · ")}`;
    };

    builder.addEventListener("change", (event) => {
        if (event.target.matches("[data-gin-flight-choice]")) update(event.target);
    });
}

/**
 * Show per-market alcohol purchase guidance, persisted locally.
 * @param {HTMLElement} guide - Root element carrying the data hooks.
 */
function initializeGinMarketGuide(guide) {
    const select = guide.querySelector("[data-gin-market-select]");
    const detail = guide.querySelector("[data-gin-market-detail]");
    if (!select || !detail) return;

    const guidance = {
        US: "Alcohol shipping and retail rules vary by state. Check that the seller can legally deliver to your destination and meets local age-verification requirements.",
        UK: "Check the retailer's postcode coverage, purchase-age checks and current delivery terms before ordering.",
        EU: "Cross-border alcohol sales, taxes and delivery rules vary by country. Confirm the rules for your destination with the seller.",
        other: "Confirm local purchase-age and import rules, and check that the retailer can legally ship to your destination.",
    };

    try {
        const saved = window.localStorage.getItem("renais-gin-market");
        if (saved && Object.hasOwn(guidance, saved)) select.value = saved;
    } catch {
        // The guide still works when browser storage is unavailable.
    }
    detail.textContent = guidance[select.value] || guidance.other;
    select.addEventListener("change", () => {
        detail.textContent = guidance[select.value] || guidance.other;
        try {
            window.localStorage.setItem("renais-gin-market", select.value);
        } catch {
            // Selection remains useful for this page view.
        }
    });
}

/**
 * Region picker + upcoming-holiday banner/gallery.
 * @param {HTMLElement} hero - Root element carrying the data hooks.
 */
function initializeHolidayExperience(hero) {
    const regionSelect = hero.querySelector("#holiday-region-select");
    const banner = hero.querySelector("#holiday-banner");
    const gallery = hero.querySelector("#holiday-gallery");
    const artNote = hero.querySelector("#holiday-art-note");
    if (!regionSelect || !banner || !gallery || !artNote) {
        return;
    }

    const supportedRegions = new Set(
        Array.from(regionSelect.options, (option) => option.value).filter(Boolean)
    );
    const regionNames = (() => {
        try {
            return new Intl.DisplayNames([navigator.language], { type: "region" });
        } catch {
            return null;
        }
    })();
    const regionNameOverrides = {
        CD: "Democratic Republic of the Congo",
        CG: "Republic of the Congo",
        FM: "Federated States of Micronesia",
        KP: "North Korea",
        KR: "South Korea",
    };
    const regionOptions = Array.from(regionSelect.options);
    const placeholderOption = regionOptions.shift();
    const countryFlag = (countryCode) => {
        const code = countryCode === "UK" ? "GB" : countryCode;
        if (!/^[A-Z]{2}$/.test(code)) return "";
        return String.fromCodePoint(
            ...Array.from(code, (letter) => 127397 + letter.charCodeAt(0))
        );
    };
    const safeRegionName = (code) => {
        try {
            return regionNames?.of(code);
        } catch {
            return undefined;
        }
    };
    regionOptions.forEach((option) => {
        const localizedName = regionNameOverrides[option.value]
            || safeRegionName(option.value);
        if (localizedName && localizedName.toUpperCase() !== option.value) {
            option.textContent = `${countryFlag(option.value)} ${localizedName}`;
        } else {
            option.textContent = `${countryFlag(option.value)} ${option.textContent}`;
        }
    });
    const regionCollator = new Intl.Collator(undefined, { sensitivity: "base" });
    regionOptions.sort((first, second) =>
        regionCollator.compare(first.textContent, second.textContent)
        || first.value.localeCompare(second.value)
    );
    regionSelect.replaceChildren(...[placeholderOption, ...regionOptions].filter(Boolean));

    const getRegion = (value) => {
        let code = typeof value === "string" ? value.toUpperCase() : "";
        if (code === "UK" && supportedRegions.has("GB")) {
            code = "GB";
        }
        return supportedRegions.has(code) ? code : "";
    };
    const getStoredRegion = () => {
        try {
            return getRegion(window.localStorage.getItem("renais-holiday-region"));
        } catch {
            return "";
        }
    };
    const browserRegion = (() => {
        const locales = navigator.languages?.length
            ? navigator.languages
            : [navigator.language];
        for (const locale of locales) {
            try {
                const region = getRegion(new Intl.Locale(locale).region);
                if (region) {
                    return region;
                }
            } catch {
                const region = getRegion(locale.match(/-([A-Za-z]{2})(?:-|$)/)?.[1]);
                if (region) {
                    return region;
                }
            }
        }
        return "";
    })();
    const initialRegion = getStoredRegion()
        || getRegion(hero.dataset.profileCountry)
        || getRegion(hero.dataset.geolocationCountry)
        || browserRegion;

    let activeRequest = 0;
    const loadHolidays = async (countryCode) => {
        const requestId = ++activeRequest;
        banner.hidden = false;
        banner.textContent = "Finding upcoming celebrations...";
        gallery.hidden = true;
        gallery.replaceChildren();
        artNote.hidden = true;
        hero.setAttribute("aria-busy", "true");
        hero.removeAttribute("data-season");

        try {
            const localNow = new Date();
            const localDate = [
                localNow.getFullYear(),
                String(localNow.getMonth() + 1).padStart(2, "0"),
                String(localNow.getDate()).padStart(2, "0"),
            ].join("-");
            const endpoint = new URL(hero.dataset.holidayEndpoint, window.location.origin);
            endpoint.searchParams.set("country", countryCode);
            endpoint.searchParams.set("today", localDate);
            const response = await fetch(endpoint, {
                credentials: "same-origin",
                signal: AbortSignal.timeout?.(15_000),
            });
            const data = await response.json().catch(() => null);
            if (!response.ok || !Array.isArray(data?.holidays)) {
                throw new Error("Holiday information is unavailable.");
            }
            if (requestId !== activeRequest) {
                return;
            }

            const firstHoliday = data.holidays[0];
            const allowedSeasons = new Set([
                "new-year", "winter", "spring", "summer", "autumn",
            ]);
            if (firstHoliday && allowedSeasons.has(firstHoliday.season)) {
                hero.dataset.season = firstHoliday.season;
            }
            const regionName = typeof data.country_name === "string"
                ? data.country_name
                : safeRegionName(countryCode) || countryCode;
            const imageGenerationAvailable = data.image_generation_available === true;
            if (firstHoliday) {
                const holidayDate = new Date(`${firstHoliday.date}T12:00:00`);
                const formattedDate = Number.isNaN(holidayDate.getTime())
                    ? firstHoliday.date
                    : new Intl.DateTimeFormat(navigator.language, {
                        dateStyle: "long",
                    }).format(holidayDate);
                banner.textContent = `Upcoming in ${regionName}: ${firstHoliday.name} · ${formattedDate}`;
                artNote.textContent = imageGenerationAvailable
                    ? "The configured image generator creates a country-specific picture for each holiday. Generated pictures are cached to avoid repeat requests; they are creative interpretations, not official cultural depictions."
                    : "AI picture generation is not configured on this server. These locally styled scenes are placeholders; no external image service is contacted.";
                const imageTasks = [];
                data.holidays.forEach((holiday, index) => {
                    if (
                        !holiday ||
                        typeof holiday.name !== "string"
                        || typeof holiday.date !== "string"
                        || !/^\d{4}-\d{2}-\d{2}$/.test(holiday.date)
                    ) {
                        return;
                    }
                    const card = document.createElement("article");
                    card.className = index === 0
                        ? "holiday-card holiday-card--featured"
                        : "holiday-card";
                    const art = document.createElement("div");
                    art.className = "holiday-card__art";
                    if (allowedSeasons.has(holiday.season)) {
                        art.dataset.season = holiday.season;
                    }
                    const image = document.createElement("img");
                    image.alt = `Holiday artwork for ${holiday.name} in ${regionName}`;
                    image.loading = index === 0 ? "eager" : "lazy";
                    image.decoding = "async";
                    image.hidden = true;
                    const status = document.createElement("span");
                    status.className = "holiday-card__status";
                    status.setAttribute("role", "status");
                    status.textContent = imageGenerationAvailable
                        ? "Generating a country-specific AI picture..."
                        : "AI picture generator not configured";
                    art.append(image, status);

                    const details = document.createElement("div");
                    details.className = "holiday-card__details";
                    const name = document.createElement("h2");
                    name.textContent = holiday.name;
                    const date = document.createElement("time");
                    date.dateTime = holiday.date;
                    const displayDate = new Date(`${holiday.date}T12:00:00`);
                    date.textContent = Number.isNaN(displayDate.getTime())
                        ? holiday.date
                        : new Intl.DateTimeFormat(navigator.language, {
                            dateStyle: "long",
                        }).format(displayDate);
                    details.append(name, date);

                    const artDirection = holiday.art_direction
                        && typeof holiday.art_direction === "object"
                        ? holiday.art_direction
                        : {};
                    if (typeof artDirection.goodwill === "string") {
                        const goodwill = document.createElement("p");
                        goodwill.className = "holiday-card__goodwill";
                        goodwill.textContent = artDirection.goodwill;
                        details.append(goodwill);
                    }
                    if (typeof artDirection.local_cue === "string" && artDirection.local_cue) {
                        const localCue = document.createElement("p");
                        localCue.className = "holiday-card__local-cue";
                        localCue.textContent = artDirection.local_cue;
                        details.append(localCue);
                    }
                    card.append(art, details);
                    gallery.append(card);

                    if (imageGenerationAvailable) {
                        imageTasks.push(
                            requestHolidayImage(hero, countryCode, localDate, holiday.date)
                            .then((imageURL) => {
                                if (requestId !== activeRequest) {
                                    return;
                                }
                                image.addEventListener("error", () => {
                                    image.hidden = true;
                                    status.textContent = "AI picture unavailable · local scene shown";
                                    card.classList.add("uses-fallback");
                                }, { once: true });
                                image.addEventListener("load", () => {
                                    status.hidden = true;
                                }, { once: true });
                                image.src = imageURL;
                                image.hidden = false;
                                card.classList.add("has-image");
                            })
                            .catch(() => {
                                if (requestId !== activeRequest) {
                                    return;
                                }
                                status.textContent = "AI picture unavailable · local scene shown";
                                card.classList.add("uses-fallback");
                            })
                        );
                    } else {
                        card.classList.add("uses-fallback");
                    }
                });
                gallery.dataset.count = String(gallery.childElementCount);
                gallery.hidden = gallery.childElementCount === 0;
                artNote.hidden = gallery.hidden;
                await Promise.allSettled(imageTasks);
            } else {
                banner.textContent = `No upcoming public holidays are listed in the next 60 days for ${regionName}.`;
            }
        } catch {
            if (requestId === activeRequest) {
                banner.textContent = "Upcoming celebrations are temporarily unavailable.";
            }
        } finally {
            if (requestId === activeRequest) {
                hero.removeAttribute("aria-busy");
            }
        }
    };

    regionSelect.value = initialRegion;
    regionSelect.addEventListener("change", () => {
        const region = getRegion(regionSelect.value);
        document.dispatchEvent(new CustomEvent("renais:region-change", {
            detail: { region },
        }));
        try {
            if (region) {
                window.localStorage.setItem("renais-holiday-region", region);
            } else {
                window.localStorage.removeItem("renais-holiday-region");
            }
        } catch {
            // Region selection still works for this page when storage is unavailable.
        }
        if (region) {
            loadHolidays(region);
        } else {
            activeRequest += 1;
            hero.removeAttribute("data-season");
            hero.removeAttribute("aria-busy");
            banner.hidden = true;
            gallery.hidden = true;
            gallery.replaceChildren();
            artNote.hidden = true;
        }
    });

    if (initialRegion) {
        loadHolidays(initialRegion);
    }
}

/**
 * Fetch and render the goodwill news digest for the selected region.
 * @param {HTMLElement} feed - Root element carrying the data hooks.
 */
function initializeGoodwillFeed(feed) {
    const container = feed.querySelector("[data-goodwill-prompts]");
    const updated = feed.querySelector("[data-goodwill-updated]");
    if (!container || !updated) {
        return;
    }
    let requestId = 0;

    const loadDigest = async (countryCode = "") => {
        const currentRequest = ++requestId;
        feed.setAttribute("aria-busy", "true");
        updated.textContent = "Finding recent stories…";
        try {
            if (!feed.dataset.endpoint) throw new Error("The news digest is unavailable.");
            const endpoint = new URL(feed.dataset.endpoint, window.location.origin);
            if (/^[A-Z]{2}$/.test(countryCode)) {
                endpoint.searchParams.set("country", countryCode);
            }
            const response = await fetch(endpoint, {
                credentials: "same-origin",
                headers: { Accept: "application/json" },
                signal: AbortSignal.timeout?.(15_000),
            });
            const data = await response.json().catch(() => null);
            if (!response.ok || !Array.isArray(data?.prompts)) {
                throw new Error("The news digest is unavailable.");
            }
            if (currentRequest !== requestId) return;
            container.replaceChildren();
            const fragment = document.createDocumentFragment();
            let storyCount = 0;
            data.prompts.forEach((prompt) => {
                if (!prompt || typeof prompt !== "object") return;
                const card = document.createElement("article");
                card.className = "goodwill-prompt";
                const title = document.createElement("h3");
                title.textContent = typeof prompt.title === "string" ? prompt.title : "A moment to reflect";
                const hint = document.createElement("p");
                hint.className = "goodwill-prompt__hint";
                hint.textContent = typeof prompt.hint === "string" ? prompt.hint : "Take a moment to notice the good around you.";
                card.append(title, hint);

                const stories = Array.isArray(prompt.stories) ? prompt.stories.slice(0, 3) : [];
                if (stories.length) {
                    const list = document.createElement("ul");
                    list.className = "goodwill-stories";
                    stories.forEach((story) => {
                        if (!story || typeof story.title !== "string" || typeof story.url !== "string") return;
                        let storyUrl;
                        try {
                            storyUrl = new URL(story.url);
                        } catch {
                            return;
                        }
                        if (storyUrl.protocol !== "https:") return;
                        const item = document.createElement("li");
                        const link = document.createElement("a");
                        link.href = storyUrl.href;
                        link.target = "_blank";
                        link.rel = "noopener noreferrer";
                        link.textContent = story.title;
                        const source = document.createElement("span");
                        const locality = story.is_local === true ? " · USA" : "";
                        source.textContent = `${typeof story.source === "string" ? story.source : "News source"}${locality}`;
                        item.append(link, source);
                        list.append(item);
                        storyCount += 1;
                    });
                    if (list.childElementCount) card.append(list);
                }
                fragment.append(card);
            });
            container.append(fragment);
            if (data.feed_available !== true) {
                container.textContent = "The news source is temporarily unavailable. Your reflection prompts are still ready; check back shortly for headlines.";
            } else if (!storyCount) {
                const empty = document.createElement("p");
                empty.className = "goodwill-feed__empty";
                empty.textContent = "No recent headlines fit these reflection themes yet. The prompts are here whenever you need them.";
                container.append(empty);
            }
            const updatedAt = Date.parse(data.updated_at || "");
            updated.textContent = Number.isNaN(updatedAt)
                ? "Recently indexed"
                : `Updated ${new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(updatedAt)}`;
        } catch {
            if (currentRequest === requestId) {
                container.textContent = "The news feed is temporarily unavailable. Your reflection prompts are still ready: notice joy, kindness, and something you did well.";
                updated.textContent = "Headlines unavailable";
            }
        } finally {
            if (currentRequest === requestId) feed.removeAttribute("aria-busy");
        }
    };

    const selectedRegion = document.querySelector("#holiday-region-select")?.value || "";
    loadDigest(selectedRegion);
    document.addEventListener("renais:region-change", (event) => {
        loadDigest(event.detail?.region || "");
    });
}

/**
 * Poll for generated holiday artwork until ready or timed out.
 * @param {HTMLElement} hero - Holiday section root (endpoint/CSRF hooks).
 * @param {string} countryCode - ISO region code.
 * @param {string} today - Local date, YYYY-MM-DD.
 * @param {string} holidayDate - Holiday date, YYYY-MM-DD.
 * @returns {Promise<string>} Same-origin artwork URL.
 */
async function requestHolidayImage(hero, countryCode, today, holidayDate) {
    const endpoint = new URL(
        hero.dataset.holidayImageEndpoint,
        window.location.origin
    );
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 70_000);
    try {
        for (let attempt = 0; attempt < 40; attempt += 1) {
            const response = await fetch(endpoint, {
                method: "POST",
                credentials: "same-origin",
                signal: controller.signal,
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": hero.dataset.csrfToken,
                },
                body: JSON.stringify({
                    country: countryCode,
                    today,
                    holiday_date: holidayDate,
                }),
            });
            if (response.status === 202) {
                await new Promise((resolve) => window.setTimeout(resolve, 1500));
                continue;
            }
            const data = await response.json().catch(() => null);
            if (response.ok && data?.status === "ready" && typeof data.url === "string") {
                const imageURL = new URL(data.url, window.location.origin);
                if (imageURL.origin === window.location.origin) {
                    return imageURL.toString();
                }
            }
            throw new Error("Holiday artwork is unavailable.");
        }
        throw new Error("Holiday artwork is still being generated.");
    } finally {
        window.clearTimeout(timeout);
    }
}
