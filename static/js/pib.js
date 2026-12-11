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
})();
