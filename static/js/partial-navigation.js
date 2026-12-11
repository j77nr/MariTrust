(() => {
  let activeRequest = null;

  const selectorsFor = (element) => {
    const owner = element.matches("[data-partial-targets]")
      ? element
      : element.closest("[data-partial-targets]");
    return owner?.dataset.partialTargets
      .split(",")
      .map((selector) => selector.trim())
      .filter(Boolean);
  };

  const announce = (message) => {
    const status = document.querySelector("[data-partial-status]");
    if (status) status.textContent = message;
  };

  const updatePartial = async (url, selectors, pushHistory) => {
    if (!selectors?.length) return;

    const destination = new URL(url, window.location.href);
    if (destination.origin !== window.location.origin) {
      window.location.assign(destination.href);
      return;
    }

    activeRequest?.abort();
    const request = new AbortController();
    activeRequest = request;
    const currentTargets = selectors.map((selector) => document.querySelector(selector));
    if (currentTargets.some((target) => !target)) {
      window.location.assign(destination.href);
      return;
    }
    currentTargets.forEach((target) => {
      target.setAttribute("aria-busy", "true");
      target.classList.add("is-partial-loading");
    });
    announce("Mise à jour des résultats…");

    try {
      const response = await fetch(destination.href, {
        headers: {
          Accept: "text/html",
          "X-Requested-With": "MariTrust-partial",
        },
        signal: request.signal,
      });
      if (!response.ok) throw new Error("La mise à jour des résultats a échoué.");

      const incomingDocument = new DOMParser().parseFromString(
        await response.text(),
        "text/html",
      );
      const replacements = selectors.map((selector) => {
        const current = document.querySelector(selector);
        const incoming = incomingDocument.querySelector(selector);
        if (!current || !incoming) {
          throw new Error(`Le fragment ${selector} est absent de la réponse.`);
        }
        return { current, incoming };
      });

      replacements.forEach(({ current, incoming }) => current.replaceWith(incoming));
      if (pushHistory) window.history.pushState({ partialNavigation: true }, "", destination.href);
      announce("Résultats actualisés.");
    } catch {
      if (request.signal.aborted) return;
      announce("La mise à jour a échoué. Rechargement de la page…");
      window.location.assign(destination.href);
    } finally {
      if (activeRequest === request) {
        activeRequest = null;
        selectors.forEach((selector) => {
          const target = document.querySelector(selector);
          if (target) {
            target.removeAttribute("aria-busy");
            target.classList.remove("is-partial-loading");
          }
        });
      }
    }
  };

  const formUrl = (form) => {
    const destination = new URL(form.action || window.location.href, window.location.href);
    destination.search = new URLSearchParams(new FormData(form)).toString();
    destination.hash = "";
    return destination.href;
  };

  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || form.method.toLowerCase() !== "get") return;
    const selectors = selectorsFor(form);
    if (!selectors) return;

    event.preventDefault();
    updatePartial(formUrl(form), selectors, true);
  });

  document.addEventListener("click", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    const link = target?.closest("a[data-partial-link]");
    if (
      !link
      || event.defaultPrevented
      || event.button !== 0
      || event.metaKey
      || event.ctrlKey
      || event.shiftKey
      || event.altKey
    ) return;

    const selectors = selectorsFor(link);
    if (!selectors) return;
    event.preventDefault();
    updatePartial(link.href, selectors, true);
  });

  document.addEventListener("click", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    const link = target?.closest("a[data-history-back]");
    if (
      !link
      || event.defaultPrevented
      || event.button !== 0
      || event.metaKey
      || event.ctrlKey
      || event.shiftKey
      || event.altKey
    ) return;

    if (window.history.length < 2 || !document.referrer) return;
    try {
      const previous = new URL(document.referrer);
      if (previous.origin === window.location.origin && previous.href !== window.location.href) {
        event.preventDefault();
        window.history.back();
      }
    } catch {
      // The link's href remains the fallback when the referrer cannot be parsed.
    }
  });

  window.addEventListener("popstate", () => {
    const owner = document.querySelector("[data-partial-targets]");
    const selectors = owner ? selectorsFor(owner) : null;
    if (selectors) updatePartial(window.location.href, selectors, false);
  });
})();
