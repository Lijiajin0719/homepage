/* ========== Main Interaction Script ========== */

(function () {
  'use strict';

  // Read once at load: reduced-motion users skip every animation below and
  // get the final, static state immediately.
  var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---------- Theme: system -> light -> dark ---------- */
  // Labels come from the data-label-* attributes rendered by the template,
  // so this file stays free of localized (non-ASCII) text.
  function initTheme() {
    const btn = document.getElementById('theme-toggle');
    if (!btn) return;

    const icons = document.querySelectorAll('[data-theme-icon]');

    function current() {
      try {
        return localStorage.getItem('theme') || 'system';
      } catch (e) {
        return 'system';
      }
    }

    function apply(mode) {
      const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
      const theme = mode === 'system' ? (prefersDark ? 'dark' : 'light') : mode;
      document.documentElement.setAttribute('data-theme', theme);

      // SVGElement has no `hidden` IDL attribute (it lives on HTMLElement),
      // so toggle the content attribute directly instead of using el.hidden.
      Array.prototype.forEach.call(icons, function (el) {
        if (el.getAttribute('data-theme-icon') === mode) {
          el.removeAttribute('hidden');
        } else {
          el.setAttribute('hidden', '');
        }
      });

      btn.setAttribute('aria-label', btn.getAttribute('data-label-' + mode));
    }

    btn.addEventListener('click', function () {
      const order = ['system', 'light', 'dark'];
      const next = order[(order.indexOf(current()) + 1) % order.length];
      try {
        localStorage.setItem('theme', next);
      } catch (e) {}
      apply(next);
    });

    // Apply before registering the media-query listener: on engines without
    // MediaQueryList#addEventListener the initial state must still be painted.
    apply(current());

    // Follow the OS only while the user has not picked a theme explicitly.
    // Registering the listener itself can throw a TypeError on old engines
    // (no addEventListener); an uncaught throw would abort the whole
    // DOMContentLoaded handler, killing navigation and filtering alike.
    try {
      window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function () {
        if (current() === 'system') apply('system');
      });
    } catch (e) {}
  }

  /* ---------- Navigation ---------- */
  function initNav() {
    var navbar = document.getElementById('navbar');
    var hamburger = document.getElementById('hamburger');
    var links = document.getElementById('nav-links');

    if (navbar) {
      var onScroll = function () {
        navbar.classList.toggle('scrolled', window.scrollY > 12);
      };
      window.addEventListener('scroll', onScroll, { passive: true });
      onScroll();
    }

    if (hamburger && links) {
      hamburger.addEventListener('click', function () {
        var open = links.classList.toggle('open');
        hamburger.classList.toggle('open', open);
        hamburger.setAttribute('aria-expanded', String(open));
      });
      // Close the drawer when one of its links is followed, and reset the
      // button (X morph back to bars) together with aria-expanded.
      links.addEventListener('click', function (e) {
        if (e.target.tagName !== 'A') return;
        links.classList.remove('open');
        hamburger.classList.remove('open');
        hamburger.setAttribute('aria-expanded', 'false');
      });
    }

    // Compare file names only: hrefs are relative ("index.html" on the
    // Chinese pages, "../index.html" on the English ones).
    var path = window.location.pathname.split('/').pop() || 'index.html';
    document.querySelectorAll('.nav-links a').forEach(function (a) {
      var href = a.getAttribute('href');
      if (!href) return;
      if (href.split('/').pop() === path) a.classList.add('active');
    });
  }

  /* ---------- Scroll reveal ---------- */
  function initReveal() {
    var items = document.querySelectorAll('.reveal');
    if (!items.length) return;
    if (reduceMotion || !('IntersectionObserver' in window)) {
      items.forEach(function (el) { el.classList.add('in'); });
      return;
    }
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        entry.target.classList.add('in');
        io.unobserve(entry.target);
      });
    }, { threshold: 0.12, rootMargin: '0px 0px -40px 0px' });
    items.forEach(function (el) { io.observe(el); });
  }

  /* ---------- Number counters ---------- */
  function initCounters() {
    var nodes = document.querySelectorAll('.stat-number[data-count]');
    nodes.forEach(function (node) {
      var target = parseInt(node.dataset.count, 10);
      if (isNaN(target) || reduceMotion) {
        node.textContent = node.dataset.count;
        return;
      }
      var start = performance.now();
      var duration = 900;
      function tick(now) {
        var p = Math.min(1, (now - start) / duration);
        var eased = 1 - Math.pow(1 - p, 3);
        node.textContent = String(Math.round(target * eased));
        if (p < 1) requestAnimationFrame(tick);
      }
      requestAnimationFrame(tick);
    });
  }

  /* ---------- Publication filter + search (FLIP) ---------- */
  // Category buttons and the search box share one writer: a single refresh()
  // owns card.hidden, the result count, the empty year groups and the FLIP.
  function initPubFilter() {
    var buttons = Array.prototype.slice.call(document.querySelectorAll('.filter-tag[data-filter]'));
    var cards = Array.prototype.slice.call(document.querySelectorAll('.pub-card[data-category]'));
    if (!buttons.length || !cards.length) return;

    var groups = Array.prototype.slice.call(document.querySelectorAll('.pub-year-group'));
    var input = document.getElementById('pub-search');
    var count = document.getElementById('pub-count');
    var tplCount = count ? (count.getAttribute('data-tpl-count') || '') : '';
    var tplEmpty = count ? (count.getAttribute('data-tpl-empty') || '') : '';
    var activeFilter = 'all';
    var flips = [];

    function refresh() {
      var query = input ? input.value.trim().toLowerCase() : '';

      // FLIP: measure the current layout first, then hide/show, then
      // animate each surviving card from its old offset back to zero.
      // Cancel in-flight FLIP animations first: a running transform offset
      // would contaminate the "first" rects on a rapid re-click.
      // Only our own FLIP animations may be cancelled: getAnimations() also
      // returns the CSS reveal-in animation, and cancelling that strips its
      // forward fill, leaving the card stuck at .reveal's opacity: 0.
      flips.forEach(function (a) { a.cancel(); });
      flips = [];
      var first = new Map();
      cards.forEach(function (card) {
        first.set(card, card.getBoundingClientRect());
      });

      var visible = 0;
      cards.forEach(function (card) {
        var matchFilter = activeFilter === 'all' || card.dataset.category === activeFilter;
        var matchQuery = !query || (card.dataset.search || '').indexOf(query) !== -1;
        card.hidden = !(matchFilter && matchQuery);
        if (!card.hidden) visible += 1;
      });

      // A year group disappears with its last surviving card.
      groups.forEach(function (group) {
        var inner = group.querySelectorAll('.pub-card');
        var hasVisible = false;
        for (var i = 0; i < inner.length; i += 1) {
          if (!inner[i].hidden) { hasVisible = true; break; }
        }
        group.hidden = !hasVisible;
      });

      if (count) {
        count.textContent = visible ? tplCount.replace('{n}', String(visible)) : tplEmpty;
      }

      if (reduceMotion || typeof cards[0].animate !== 'function') return;

      cards.forEach(function (card) {
        if (card.hidden) return;
        var start = first.get(card);
        // Cards that were hidden report a zero-size rect at (0, 0); FLIP-ing
        // from there would make them fly in from the viewport corner.
        if (!start || (!start.width && !start.height)) return;
        var last = card.getBoundingClientRect();
        var dx = start.left - last.left;
        var dy = start.top - last.top;
        if (dx || dy) {
          flips.push(card.animate(
            [{ transform: 'translate(' + dx + 'px,' + dy + 'px)' }, { transform: 'none' }],
            { duration: 320, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' }
          ));
        }
      });
    }

    buttons.forEach(function (btn) {
      btn.addEventListener('click', function () {
        var filter = btn.dataset.filter;
        if (!filter) return;
        buttons.forEach(function (b) {
          b.classList.toggle('active', b === btn);
          b.setAttribute('aria-pressed', String(b === btn));
        });
        activeFilter = filter;
        refresh();
      });
    });

    if (input) {
      var timer = null;
      input.addEventListener('input', function () {
        clearTimeout(timer);
        timer = setTimeout(refresh, 180);
      });
    }

    // Run once so the count and the empty state never depend on the user.
    refresh();
  }

  /* ---------- BibTeX panels ---------- */
  function initBibtex() {
    document.querySelectorAll('.bibtex-toggle').forEach(function (toggle) {
      toggle.addEventListener('click', function () {
        var panel = document.getElementById(toggle.getAttribute('aria-controls'));
        if (!panel) return;
        var open = panel.hidden;
        panel.hidden = !open;
        toggle.setAttribute('aria-expanded', String(open));
      });
    });

    document.querySelectorAll('.copy-bibtex').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var pre = document.getElementById(btn.getAttribute('data-target'));
        if (!pre || typeof navigator === 'undefined' || !navigator.clipboard) return;
        var original = btn.textContent;
        var copied = btn.getAttribute('data-copied') || original;
        navigator.clipboard.writeText(pre.textContent).then(function () {
          btn.textContent = copied;
          setTimeout(function () { btn.textContent = original; }, 1600);
        });
      });
    });
  }

  /* ---------- Pointer-following card glow ---------- */
  function initCardGlow() {
    if (reduceMotion) return;
    document.querySelectorAll('.card, .pub-card, .achieve-card').forEach(function (card) {
      card.addEventListener('pointermove', function (e) {
        var rect = card.getBoundingClientRect();
        card.style.setProperty('--mx', (e.clientX - rect.left) + 'px');
        card.style.setProperty('--my', (e.clientY - rect.top) + 'px');
      });
    });
  }

  /* ---------- Research section spy ---------- */
  function initSectionSpy() {
    var nav = document.querySelector('.project-nav');
    if (!nav || !('IntersectionObserver' in window)) return;
    var links = Array.prototype.slice.call(nav.querySelectorAll('a'));

    // 滚动越过标题后，横向导航条吸附到视口左侧、变成竖排。
    // 判定条件不是窗口宽度，而是左侧留白：轨道宽 13rem(208) + 左距 24 + 间隙 24。
    // 留白不够就不停靠，宁可保持横向条，也不让它压住正文。
    var RAIL_NEED = 224 + 40;
    var slot = document.getElementById('project-nav-slot');
    var pills = Array.prototype.slice.call(nav.querySelectorAll('a'));
    var stuckTop = parseFloat(window.getComputedStyle(nav).top) || 0;
    var docked = false;
    var ticking = false;

    function setDocked(next) {
      if (next === docked) return;
      // 先量再切：切到 fixed 后元素脱离文档流，slot 必须提前撑住原来的高度，
      // 否则下面的正文会突然往上跳一截。
      var first = pills.map(function (p) { return p.getBoundingClientRect(); });
      if (next && slot) slot.style.height = Math.round(nav.getBoundingClientRect().height) + 'px';
      nav.classList.toggle('stuck', next);
      docked = next;
      if (!next && slot) slot.style.height = '';
      if (reduceMotion) return;
      pills.forEach(function (p, i) {
        var last = p.getBoundingClientRect();
        var dx = first[i].left - last.left;
        var dy = first[i].top - last.top;
        if (!dx && !dy) return;
        p.animate(
          [{ transform: 'translate(' + dx + 'px,' + dy + 'px)' }, { transform: 'none' }],
          { duration: 420, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' }
        );
      });
    }

    function updateDock() {
      ticking = false;
      var box = (slot || nav).getBoundingClientRect();
      if (box.left < RAIL_NEED) {
        setDocked(false);
        return;
      }
      // 用 slot 而不是 nav 判断高度：nav 固定后它的 rect 恒在视口中部。
      setDocked(box.top <= stuckTop + 1);
    }

    window.addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(updateDock);
    }, { passive: true });
    window.addEventListener('resize', updateDock, { passive: true });
    updateDock();

    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        links.forEach(function (a) {
          var href = a.getAttribute('href');
          var active = href === '#' + entry.target.id;
          a.classList.toggle('active', active);
          if (active) {
            a.setAttribute('aria-current', 'location');
          } else {
            a.removeAttribute('aria-current');
          }
        });
      });
    }, { rootMargin: '-30% 0px -60% 0px' });
    links.forEach(function (a) {
      var href = a.getAttribute('href');
      // Only hash targets: querySelector('#') or a bare path would throw.
      if (!href || href.charAt(0) !== '#') return;
      var target = document.querySelector(href);
      if (target) io.observe(target);
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    initTheme();
    initNav();
    initReveal();
    initCounters();
    initPubFilter();
    initBibtex();
    initCardGlow();
    initSectionSpy();
    // Boot flag read by the inline <head> script: if it is still unset after
    // a grace period, that script drops the `js` class so the reveal content
    // cannot stay invisible when this file failed to run.
    window.__motionBoot = true;
  });
})();
