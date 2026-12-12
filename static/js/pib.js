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
})();
