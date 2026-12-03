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