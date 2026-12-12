(function () {
  var toggle = document.getElementById('hdrToggle');
  var menu = document.getElementById('hdrMenu');
  if (toggle && menu) {
    toggle.addEventListener('click', function () {
      var isOpen = menu.classList.toggle('open');
      toggle.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    });
  }

  var flashes = document.querySelectorAll('[data-flash]');
  if (flashes.length) {
    setTimeout(function () {
      flashes.forEach(function (el) {
        el.style.opacity = '0';
        el.style.transition = 'opacity 0.3s ease';
        setTimeout(function () {
          if (el.parentNode) el.parentNode.removeChild(el);
        }, 300);
      });
    }, 6000);
  }

  var preloader = document.getElementById('pibPreloader');
  var preloaderText = document.getElementById('pibPreloaderText');

  function showPreloader(message) {
    if (!preloader) return;
    if (preloaderText) {
      preloaderText.textContent = message || 'Processing\u2026';
    }
    preloader.hidden = false;
    preloader.setAttribute('aria-hidden', 'false');
  }

  function hidePreloader() {
    if (!preloader) return;
    preloader.hidden = true;
    preloader.setAttribute('aria-hidden', 'true');
  }

  window.PIBPreloader = { show: showPreloader, hide: hidePreloader };

  document.addEventListener('submit', function (e) {
    if (e.defaultPrevented) return;
    var form = e.target;
    if (!form || form.hasAttribute('data-no-preloader')) return;
    if (form.getAttribute('target') === '_blank') return;
    showPreloader(form.getAttribute('data-loading-text') || 'Processing\u2026');
  });

  window.addEventListener('pageshow', function () {
    hidePreloader();
  });

  document.querySelectorAll('[data-audience-group]').forEach(function (group) {
    var allBox = group.querySelector('input[value="all"]');
    var tierBoxes = group.querySelectorAll('input[data-tier="tier"]');
    if (!allBox || !tierBoxes.length) return;
    allBox.addEventListener('change', function () {
      if (allBox.checked) {
        tierBoxes.forEach(function (box) { box.checked = false; });
      }
    });
    tierBoxes.forEach(function (box) {
      box.addEventListener('change', function () {
        if (box.checked) {
          allBox.checked = false;
        }
      });
    });
  });

  document.querySelectorAll('[data-mobile-collapse]').forEach(function (panel) {
    var toggleBtn = panel.querySelector('[data-collapse-toggle]');
    var body = panel.querySelector('[data-collapse-body]');
    var pill = panel.querySelector('[data-collapse-pill]');
    if (!toggleBtn || !body) return;
    var closedLabel = toggleBtn.getAttribute('data-closed-label') || '+ Expand';
    var openLabel = toggleBtn.getAttribute('data-open-label') || '− Close';

    function syncAria() {
      var isMobile = window.innerWidth <= 900;
      var collapsed = isMobile && body.classList.contains('is-collapsed');
      toggleBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      if (pill) pill.textContent = collapsed ? closedLabel : openLabel;
    }

    toggleBtn.addEventListener('click', function () {
      if (window.innerWidth > 900) return;
      body.classList.toggle('is-collapsed');
      syncAria();
    });

    window.addEventListener('resize', syncAria);
    syncAria();
  });

  var scrollContainer = document.querySelector('[data-preserve-scroll]');
  if (scrollContainer) {
    var scrollKey = scrollContainer.getAttribute('data-preserve-scroll');
    var storageKey = 'pib_admin_scroll_state';

    try {
      var savedRaw = sessionStorage.getItem(storageKey);
      if (savedRaw) {
        sessionStorage.removeItem(storageKey);
        var saved = JSON.parse(savedRaw);
        if (saved && saved.key === scrollKey) {
          requestAnimationFrame(function () {
            window.scrollTo(0, saved.windowY || 0);
            scrollContainer.scrollTop = saved.containerTop || 0;
            if (saved.nextId) {
              var nextEl = scrollContainer.querySelector('[data-entry-id="' + saved.nextId + '"]');
              if (nextEl) {
                nextEl.classList.add('is-next-focus');
                setTimeout(function () {
                  nextEl.classList.remove('is-next-focus');
                }, 1400);
              }
            }
          });
        }
      }
    } catch (err) {}

    document.addEventListener('submit', function (e) {
      if (e.defaultPrevented) return;
      var form = e.target;
      if (!form || (form.method || '').toLowerCase() !== 'post') return;
      var entry = form.closest('[data-entry-id]');
      var nextEl = null;
      if (entry) {
        nextEl = entry.nextElementSibling && entry.nextElementSibling.hasAttribute('data-entry-id')
          ? entry.nextElementSibling
          : (entry.previousElementSibling && entry.previousElementSibling.hasAttribute('data-entry-id')
            ? entry.previousElementSibling
            : null);
      }
      try {
        sessionStorage.setItem(storageKey, JSON.stringify({
          key: scrollKey,
          containerTop: scrollContainer.scrollTop,
          windowY: window.scrollY,
          nextId: nextEl ? nextEl.getAttribute('data-entry-id') : null
        }));
      } catch (err) {}
    });
  }
})();
