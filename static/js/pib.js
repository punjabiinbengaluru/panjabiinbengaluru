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

  /* ---------- PWA Service Worker & Install Prompt ---------- */
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('/sw.js').catch(function () {});
    });
  }

  var installEl = document.getElementById('pibInstallPrompt');
  if (installEl) {
    var isStandalone = window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
    var ua = navigator.userAgent || '';
    var isIOS = /iPad|iPhone|iPod/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    var isAndroid = /Android/i.test(ua);
    var isMobileOrTablet = isIOS || isAndroid || window.matchMedia('(pointer: coarse)').matches;
    var dismissKey = 'pib_install_dismissed_at';
    var cooldownMs = 7 * 24 * 60 * 60 * 1000;
    var deferredPrompt = null;

    var installBtn = document.getElementById('pibInstallBtn');
    var closeBtn = document.getElementById('pibInstallClose');
    var laterBtn = document.getElementById('pibInstallLater');
    var stepsBox = document.getElementById('pibInstallSteps');
    var stepsText = document.getElementById('pibInstallStepsText');

    function wasRecentlyDismissed() {
      try {
        var ts = parseInt(localStorage.getItem(dismissKey) || '0', 10);
        return ts && (Date.now() - ts) < cooldownMs;
      } catch (err) {
        return false;
      }
    }

    function showInstallPopup() {
      if (isStandalone || !isMobileOrTablet || wasRecentlyDismissed()) return;
      installEl.hidden = false;
      requestAnimationFrame(function () {
        installEl.classList.add('is-visible');
      });
    }

    function dismissInstallPopup() {
      installEl.classList.remove('is-visible');
      try {
        localStorage.setItem(dismissKey, String(Date.now()));
      } catch (err) {}
      setTimeout(function () {
        installEl.hidden = true;
      }, 340);
    }

    window.addEventListener('beforeinstallprompt', function (e) {
      e.preventDefault();
      deferredPrompt = e;
      showInstallPopup();
    });

    window.addEventListener('appinstalled', function () {
      deferredPrompt = null;
      installEl.classList.remove('is-visible');
      installEl.hidden = true;
    });

    if (!isStandalone && isMobileOrTablet && !wasRecentlyDismissed()) {
      setTimeout(function () {
        if (!deferredPrompt && (isIOS || isAndroid)) {
          showInstallPopup();
        }
      }, 1600);
    }

    if (installBtn) {
      installBtn.addEventListener('click', function () {
        if (deferredPrompt) {
          deferredPrompt.prompt();
          deferredPrompt.userChoice.then(function (choice) {
            deferredPrompt = null;
            if (choice && choice.outcome === 'accepted') {
              installEl.classList.remove('is-visible');
              installEl.hidden = true;
            }
          }).catch(function () {});
        } else if (stepsBox && stepsText) {
          if (isIOS) {
            stepsText.innerHTML = '1. Tap the <strong>Share</strong> icon in your browser bar.<br>2. Scroll down and tap <strong>Add to Home Screen</strong>.';
          } else {
            stepsText.innerHTML = '1. Tap your browser menu (<strong>&#8942;</strong>).<br>2. Choose <strong>Install app</strong> or <strong>Add to Home screen</strong>.';
          }
          stepsBox.hidden = false;
          installBtn.textContent = 'Got it';
          installBtn.addEventListener('click', dismissInstallPopup, { once: true });
        }
      });
    }

    if (closeBtn) closeBtn.addEventListener('click', dismissInstallPopup);
    if (laterBtn) laterBtn.addEventListener('click', dismissInstallPopup);
  }

  /* ---------- Web Push Event Notifications ---------- */
  var notifyEl = document.getElementById('pibNotifyPrompt');
  if ('serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window) {
    function urlBase64ToUint8Array(base64String) {
      var padding = '='.repeat((4 - (base64String.length % 4)) % 4);
      var base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
      var rawData = atob(base64);
      var outputArray = new Uint8Array(rawData.length);
      for (var i = 0; i < rawData.length; i++) {
        outputArray[i] = rawData.charCodeAt(i);
      }
      return outputArray;
    }

    function subscribeUserToPush() {
      return navigator.serviceWorker.ready
        .then(function (reg) {
          return reg.pushManager.getSubscription().then(function (existing) {
            if (existing) return existing;
            return fetch('/api/push/vapid-public-key')
              .then(function (res) {
                if (!res.ok) throw new Error('No VAPID key');
                return res.json();
              })
              .then(function (data) {
                if (!data || !data.publicKey) throw new Error('Missing publicKey');
                return reg.pushManager.subscribe({
                  userVisibleOnly: true,
                  applicationServerKey: urlBase64ToUint8Array(data.publicKey)
                });
              });
          });
        })
        .then(function (subscription) {
          if (!subscription) return;
          return fetch('/api/push/subscribe', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ subscription: subscription.toJSON ? subscription.toJSON() : subscription })
          });
        });
    }

    if (Notification.permission === 'granted') {
      subscribeUserToPush().catch(function () {});
    } else if (notifyEl && Notification.permission === 'default') {
      var notifyDismissKey = 'pib_notify_dismissed_at';
      var notifyCooldownMs = 7 * 24 * 60 * 60 * 1000;
      var notifyBtn = document.getElementById('pibNotifyBtn');
      var notifyClose = document.getElementById('pibNotifyClose');
      var notifyLater = document.getElementById('pibNotifyLater');

      function wasNotifyDismissed() {
        try {
          var ts = parseInt(localStorage.getItem(notifyDismissKey) || '0', 10);
          return ts && (Date.now() - ts) < notifyCooldownMs;
        } catch (err) {
          return false;
        }
      }

      function showNotifyPopup() {
        if (wasNotifyDismissed()) return;
        if (installEl && !installEl.hidden) return;
        notifyEl.hidden = false;
        requestAnimationFrame(function () {
          notifyEl.classList.add('is-visible');
        });
      }

      function dismissNotifyPopup() {
        notifyEl.classList.remove('is-visible');
        try {
          localStorage.setItem(notifyDismissKey, String(Date.now()));
        } catch (err) {}
        setTimeout(function () {
          notifyEl.hidden = true;
        }, 340);
      }

      setTimeout(showNotifyPopup, 2600);

      if (notifyBtn) {
        notifyBtn.addEventListener('click', function () {
          Notification.requestPermission().then(function (permission) {
            if (permission === 'granted') {
              subscribeUserToPush().catch(function () {});
            }
            dismissNotifyPopup();
          }).catch(function () {
            dismissNotifyPopup();
          });
        });
      }
      if (notifyClose) notifyClose.addEventListener('click', dismissNotifyPopup);
      if (notifyLater) notifyLater.addEventListener('click', dismissNotifyPopup);
    }
  }
})();
