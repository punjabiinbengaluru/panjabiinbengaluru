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
})();
