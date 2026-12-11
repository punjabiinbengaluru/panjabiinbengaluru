/* Punjabi in Bengaluru — Minimal Client Runtime */
(function () {
  var preloader = document.getElementById("pib-preloader");

  function showPreloader() {
    if (preloader) {
      preloader.classList.add("is-active");
      preloader.setAttribute("aria-busy", "true");
    }
  }

  function hidePreloader() {
    if (preloader) {
      preloader.classList.remove("is-active");
      preloader.setAttribute("aria-busy", "false");
    }
  }

  window.PIB = {
    showPreloader: showPreloader,
    hidePreloader: hidePreloader,
  };

  /* Clear preloader on initial load & browser back/forward cache restore */
  hidePreloader();
  window.addEventListener("pageshow", function () {
    hidePreloader();
  });

  /* Mobile navigation drawer toggle */
  var menuBtn = document.getElementById("pib-menu-btn");
  var mobileMenu = document.getElementById("pib-mobile-menu");
  if (menuBtn && mobileMenu) {
    menuBtn.addEventListener("click", function () {
      var isOpen = mobileMenu.classList.toggle("is-open");
      menuBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
    });
  }

  /* Auto-dismiss flash alerts after 6s, allow manual close */
  document.querySelectorAll(".alert-close").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var alertEl = btn.closest(".alert");
      if (alertEl) alertEl.remove();
    });
  });
  setTimeout(function () {
    document.querySelectorAll(".messages-container .alert").forEach(function (el) {
      el.remove();
    });
  }, 6000);

  /* Trigger round-seal preloader on validated form submissions */
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form || form.tagName !== "FORM") return;
    if (form.dataset.noPreloader === "true") return;
    setTimeout(function () {
      if (!event.defaultPrevented) {
        showPreloader();
      }
    }, 0);
  });

  /* Trigger round-seal preloader on internal navigations (excluding downloads/anchors/new tabs) */
  document.addEventListener("click", function (event) {
    if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    var link = event.target && event.target.closest ? event.target.closest("a[href]") : null;
    if (!link) return;

    var href = link.getAttribute("href") || "";
    if (
      !href ||
      href.startsWith("#") ||
      href.startsWith("mailto:") ||
      href.startsWith("tel:") ||
      href.startsWith("javascript:") ||
      link.target === "_blank" ||
      link.hasAttribute("download") ||
      link.dataset.noPreloader === "true" ||
      href.indexOf("/export") !== -1
    ) {
      return;
    }
    if (link.origin && link.origin !== window.location.origin) {
      return;
    }
    showPreloader();
  });
})();
