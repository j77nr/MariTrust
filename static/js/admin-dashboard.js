document.addEventListener("change", (event) => {
  const control = event.target;
  if (!(control instanceof HTMLSelectElement) || !control.matches("[data-admin-auto-submit]")) {
    return;
  }

  control.form?.requestSubmit();
});

(() => {
  const navigation = document.querySelector(".mt-admin-nav");
  if (!navigation) return;

  const links = Array.from(navigation.querySelectorAll("a"));
  const activate = (activeLink) => {
    links.forEach((link) => {
      const isActive = link === activeLink;
      link.classList.toggle("is-active", isActive);
      if (isActive) {
        link.setAttribute("aria-current", "page");
      } else {
        link.removeAttribute("aria-current");
      }
    });
  };

  const syncWithLocation = () => {
    const activeLink = links.find((link) => {
      const target = new URL(link.href, window.location.href);
      return target.origin === window.location.origin
        && target.pathname === window.location.pathname
        && target.hash === window.location.hash;
    });
    activate(activeLink || links[0]);
  };

  navigation.addEventListener("click", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    const link = target?.closest("a");
    if (
      !link
      || event.defaultPrevented
      || event.button !== 0
      || event.metaKey
      || event.ctrlKey
      || event.shiftKey
      || event.altKey
    ) return;
    activate(link);
  });

  window.addEventListener("hashchange", syncWithLocation);
  window.addEventListener("popstate", syncWithLocation);
  syncWithLocation();
})();
