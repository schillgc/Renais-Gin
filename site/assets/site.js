(() => {
  "use strict";

  const demo = {
    bottles: [],
    pledges: [],
    nextPledgeNumber: 1,
  };

  const bottleForm = document.querySelector("#bottle-form");
  const bottleFields = document.querySelector("#bottle-demo-fields");
  const bottleSelect = document.querySelector("#bottle-id");
  const registeredBottles = document.querySelector("#registered-bottles");
  const bottleCountLabel = document.querySelector("#bottle-count-label");
  const pledgeForm = document.querySelector("#pledge-form");
  const pledgeFields = document.querySelector("#pledge-demo-fields");
  const pledgeLocked = document.querySelector("#pledge-locked");
  const pledgeBottleSelect = document.querySelector("#pledge-bottle");
  const pledgeText = document.querySelector("#pledge-text");
  const impactPlan = document.querySelector("#impact-plan");
  const pledgeLength = document.querySelector("#pledge-length");
  const pledgeList = document.querySelector("#pledge-list");
  const statusMessage = document.querySelector("#demo-status");
  const metricBottles = document.querySelector("#metric-bottles");
  const metricPledges = document.querySelector("#metric-pledges");
  const metricVotes = document.querySelector("#metric-votes");
  const resetButton = document.querySelector("#reset-demo");

  // The demo is optional page furniture: if any required hook is absent
  // (partial template, CMS preview), leave the page untouched instead of
  // throwing and breaking unrelated scripts.
  const requiredElements = [
    bottleForm, bottleFields, bottleSelect, registeredBottles, bottleCountLabel,
    pledgeForm, pledgeFields, pledgeLocked, pledgeBottleSelect, pledgeText,
    impactPlan, pledgeLength, pledgeList, statusMessage, metricBottles,
    metricPledges, metricVotes, resetButton,
  ];
  if (requiredElements.some((element) => !element)) {
    return;
  }

  const demoIds = new Set(["RG-DEMO-001", "RG-DEMO-002", "RG-DEMO-003"]);
  const reviewers = ["Demo reviewer 1", "Demo reviewer 2", "Demo reviewer 3"];
  const impactLabels = {
    community: "Community",
    environmental: "Environment",
    education: "Education",
    other: "Other",
  };

  /**
   * Announce a demo state change in the live status region.
   * @param {string} message - Human-readable status text.
   */
  function setStatus(message) {
    statusMessage.textContent = message;
  }

  /**
   * Create an element with text-only content (never parsed as HTML).
   * @param {string} tag - Element tag name.
   * @param {string} [className] - Class attribute value.
   * @param {string} [content] - Text content.
   * @returns {HTMLElement} The new element.
   */
  function makeElement(tag, className, content) {
    const element = document.createElement(tag);
    if (className) {
      element.className = className;
    }
    if (content !== undefined) {
      element.textContent = content;
    }
    return element;
  }

  function updateMetrics() {
    metricBottles.textContent = String(demo.bottles.length);
    metricPledges.textContent = String(demo.pledges.length);
    metricVotes.textContent = String(
      demo.pledges.reduce((total, pledge) => total + pledge.votes.length, 0)
    );
    bottleCountLabel.textContent = String(demo.bottles.length);
  }

  function renderBottles() {
    bottleFields.disabled = false;
    pledgeFields.disabled = demo.bottles.length === 0;
    registeredBottles.replaceChildren();

    if (demo.bottles.length === 0) {
      registeredBottles.append(makeElement("li", "empty-row", "No sample bottles registered yet."));
    } else {
      const fragment = document.createDocumentFragment();
      for (const bottleId of demo.bottles) {
        const row = makeElement("li");
        row.append(
          makeElement("code", "", bottleId),
          makeElement("span", "", "Registered in this demo")
        );
        fragment.append(row);
      }
      registeredBottles.append(fragment);
    }

    Array.from(bottleSelect.options).forEach((option) => {
      if (option.value) {
        option.disabled = demo.bottles.includes(option.value);
      }
    });

    const options = demo.bottles.map((bottleId) => {
      const option = document.createElement("option");
      option.value = bottleId;
      option.textContent = bottleId;
      return option;
    });
    pledgeBottleSelect.replaceChildren(...options);

    pledgeLocked.hidden = demo.bottles.length > 0;
    pledgeForm.hidden = demo.bottles.length === 0;
    updateMetrics();
  }

  function pledgeStatus(pledge) {
    const approvals = pledge.votes.filter((vote) => vote.approval).length;
    const rejections = pledge.votes.length - approvals;
    if (approvals >= 3) {
      return { label: "Approved in demo", kind: "approved", closed: true };
    }
    if (rejections >= 3) {
      return { label: "Rejected in demo", kind: "rejected", closed: true };
    }
    if (pledge.votes.length >= reviewers.length) {
      return { label: "No consensus in demo", kind: "closed", closed: true };
    }
    return { label: "Needs review", kind: "", closed: false };
  }

  function renderPledges() {
    pledgeList.replaceChildren();

    if (demo.pledges.length === 0) {
      const empty = makeElement("div", "empty-activity");
      empty.append(
        makeElement("span", "empty-symbol", "—"),
        makeElement("p", "", "Your demo pledges will appear here.")
      );
      pledgeList.append(empty);
      updateMetrics();
      return;
    }

    demo.pledges.forEach((pledge) => {
      const card = makeElement("article", "pledge-item");
      const details = makeElement("div");
      const status = pledgeStatus(pledge);
      const statusPill = makeElement("span", `status-pill${status.kind ? ` is-${status.kind}` : ""}`, status.label);
      const title = makeElement("h4", "", pledge.bottleId);
      const promise = makeElement("p", "", pledge.text);
      const plan = makeElement("p", "", `Plan: ${pledge.plan}`);
      const meta = makeElement("div", "pledge-item-meta");
      const focus = makeElement("span", "meta-chip", impactLabels[pledge.impactType]);
      meta.append(focus, makeElement("span", "meta-chip", "Browser-only sample"));

      const approvals = pledge.votes.filter((vote) => vote.approval).length;
      const rejections = pledge.votes.length - approvals;
      const voteCount = makeElement("div", "vote-count");
      voteCount.append(
        makeElement("span", "", `Simulated approvals: ${approvals}`),
        makeElement("span", "", `Simulated rejections: ${rejections}`)
      );

      details.append(statusPill, title, promise, plan, meta, voteCount);

      const actions = makeElement("div", "vote-actions");
      const approveButton = makeElement("button", "", "Simulate approval");
      const rejectButton = makeElement("button", "", "Simulate rejection");
      const limit = makeElement("span", "vote-limit", `${pledge.votes.length} / ${reviewers.length} demo votes`);
      approveButton.type = "button";
      rejectButton.type = "button";
      approveButton.disabled = status.closed;
      rejectButton.disabled = status.closed;
      approveButton.dataset.demoVote = "approve";
      rejectButton.dataset.demoVote = "reject";
      approveButton.dataset.pledgeId = String(pledge.id);
      rejectButton.dataset.pledgeId = String(pledge.id);
      actions.append(approveButton, rejectButton, limit);

      card.append(details, actions);
      pledgeList.append(card);
    });

    updateMetrics();
  }

  function castDemoVote(pledgeId, approval) {
    const pledge = demo.pledges.find((item) => item.id === pledgeId);
    if (!pledge || pledgeStatus(pledge).closed) {
      return;
    }

    const reviewer = reviewers[pledge.votes.length];
    pledge.votes.push({ reviewer, approval });
    const state = pledgeStatus(pledge);
    renderPledges();
    setStatus(`${reviewer} cast a simulated ${approval ? "approval" : "rejection"}. Status: ${state.label.toLowerCase()}.`);
  }

  // One delegated listener survives pledge re-renders; no per-card
  // listeners to leak or rebind.
  pledgeList.addEventListener("click", (event) => {
    const button = event.target.closest("[data-demo-vote]");
    if (!button || button.disabled) {
      return;
    }
    castDemoVote(Number(button.dataset.pledgeId), button.dataset.demoVote === "approve");
  });

  bottleForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const bottleId = bottleSelect.value;

    if (!demoIds.has(bottleId) || demo.bottles.includes(bottleId)) {
      setStatus("Choose an available sample bottle ID.");
      return;
    }

    demo.bottles.push(bottleId);
    bottleForm.reset();
    renderBottles();
    setStatus(`${bottleId} was added to this browser-only demo.`);
  });

  pledgeText.addEventListener("input", () => {
    pledgeLength.textContent = `${pledgeText.value.length} / 500`;
  });

  pledgeForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const formData = new FormData(pledgeForm);
    const bottleId = String(formData.get("bottleId") ?? "");

    if (!demo.bottles.includes(bottleId)) {
      setStatus("Register a sample bottle before adding a pledge.");
      return;
    }
    if (demo.pledges.some((pledge) => pledge.bottleId === bottleId)) {
      setStatus("This demo allows one pledge per sample bottle. Register another bottle to try again.");
      return;
    }

    const pledgeTextValue = String(formData.get("pledgeText") || "").trim();
    const impactPlanValue = String(formData.get("impactPlan") || "").trim();
    const impactType = String(formData.get("impactType") || "");
    if (pledgeTextValue.length < 20 || pledgeTextValue.length > 500) {
      setStatus("Your pledge must contain between 20 and 500 characters.");
      pledgeText.focus();
      return;
    }
    if (impactPlanValue.length < 20 || impactPlanValue.length > 800) {
      setStatus("Your action plan must contain between 20 and 800 characters.");
      impactPlan.focus();
      return;
    }
    if (!Object.hasOwn(impactLabels, impactType)) {
      setStatus("Choose a valid focus area.");
      return;
    }

    const pledge = {
      id: demo.nextPledgeNumber,
      bottleId,
      text: pledgeTextValue,
      plan: impactPlanValue,
      impactType,
      votes: [],
    };

    demo.nextPledgeNumber += 1;
    demo.pledges.push(pledge);
    pledgeForm.reset();
    pledgeLength.textContent = "0 / 500";
    renderPledges();
    setStatus("Pledge added to this page's memory. It was not submitted to a real review service.");
  });

  resetButton.addEventListener("click", () => {
    demo.bottles = [];
    demo.pledges = [];
    demo.nextPledgeNumber = 1;
    bottleForm.reset();
    pledgeForm.reset();
    pledgeLength.textContent = "0 / 500";
    renderBottles();
    renderPledges();
    setStatus("Demo reset. No data had been saved.");
  });

  renderBottles();
  renderPledges();
})();
