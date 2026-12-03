document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("textarea[data-max-length]").forEach((textarea) => {
        const maxLength = Number.parseInt(textarea.dataset.maxLength, 10);
        if (!Number.isFinite(maxLength) || maxLength < 1) {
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
        if (!csrfToken) {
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
            feedback.textContent = error.name === "AbortError"
                ? "The request timed out. Try again later."
                : error.message === "Failed to fetch"
                    ? "AI feedback is temporarily unavailable."
                    : error.message || "AI feedback is temporarily unavailable.";
        } finally {
            window.clearTimeout(timeout);
            consentCheckbox.checked = false;
            requestButton.disabled = false;
            coach.removeAttribute("aria-busy");
        }
    });
});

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
    regionSelect.querySelectorAll("option[value]").forEach((option) => {
        if (option.value && regionNames) {
            option.textContent = regionNames.of(option.value) || option.value;
        }
    });

    const getRegion = (value) => {
        const code = typeof value === "string" ? value.toUpperCase() : "";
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
        try {
            return getRegion(new Intl.Locale(navigator.language).region);
        } catch {
            return getRegion(navigator.language.match(/-([A-Za-z]{2})(?:-|$)/)?.[1]);
        }
    })();
    const initialRegion = getStoredRegion()
        || getRegion(hero.dataset.profileCountry)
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
            const response = await fetch(endpoint, { credentials: "same-origin" });
            const data = await response.json();
            if (!response.ok || !Array.isArray(data.holidays)) {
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
            const regionName = regionNames?.of(countryCode) || countryCode;
            if (firstHoliday) {
                const holidayDate = new Date(`${firstHoliday.date}T12:00:00`);
                const formattedDate = Number.isNaN(holidayDate.getTime())
                    ? firstHoliday.date
                    : new Intl.DateTimeFormat(navigator.language, {
                        dateStyle: "long",
                    }).format(holidayDate);
                banner.textContent = `Coming up in ${regionName}: ${firstHoliday.name} - ${formattedDate}`;
                const imageTasks = [];
                data.holidays.forEach((holiday) => {
                    if (
                        typeof holiday.name !== "string"
                        || typeof holiday.date !== "string"
                        || !/^\d{4}-\d{2}-\d{2}$/.test(holiday.date)
                    ) {
                        return;
                    }
                    const card = document.createElement("article");
                    card.className = "holiday-card";
                    const art = document.createElement("div");
                    art.className = "holiday-card__art";
                    if (allowedSeasons.has(holiday.season)) {
                        art.dataset.season = holiday.season;
                    }
                    const image = document.createElement("img");
                    image.alt = `Festive artwork for ${holiday.name}`;
                    image.loading = "lazy";
                    image.decoding = "async";
                    image.hidden = true;
                    const status = document.createElement("span");
                    status.className = "holiday-card__status";
                    status.setAttribute("role", "status");
                    status.textContent = "Creating festive artwork...";
                    art.append(image, status);

                    const details = document.createElement("div");
                    details.className = "holiday-card__details";
                    const name = document.createElement("h2");
                    name.textContent = holiday.name;
                    const date = document.createElement("time");
                    date.dateTime = holiday.date;
                    date.textContent = holiday.date;
                    details.append(name, date);
                    card.append(art, details);
                    gallery.append(card);

                    imageTasks.push(
                        requestHolidayImage(hero, countryCode, localDate, holiday.date)
                            .then((imageURL) => {
                                if (requestId !== activeRequest) {
                                    return;
                                }
                                image.src = imageURL;
                                image.hidden = false;
                                card.classList.add("has-image");
                                status.hidden = true;
                            })
                            .catch(() => {
                                status.textContent = "Seasonal artwork";
                                card.classList.add("uses-fallback");
                            })
                    );
                });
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

async function requestHolidayImage(hero, countryCode, today, holidayDate) {
    const endpoint = new URL(
        hero.dataset.holidayImageEndpoint,
        window.location.origin
    );
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 70_000);
    try {
        for (let attempt = 0; attempt < 4; attempt += 1) {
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
                await new Promise((resolve) => window.setTimeout(resolve, 1200));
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