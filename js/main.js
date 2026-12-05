/* ========== Main Interaction Script ========== */

document.addEventListener('DOMContentLoaded', function () {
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
    // 监听器注册本身可能抛 TypeError（旧引擎没有 addEventListener），
    // 不捕获会中断整个 DOMContentLoaded 处理器，导航与筛选全部失效。
    try {
      window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function () {
        if (current() === 'system') apply('system');
      });
    } catch (e) {}
  }

  initTheme();

  /* ---------- Active Nav Link ---------- */
  // 导航链接是相对路径（中文页 "index.html"，英文页 "../index.html"），
  // 因此比较文件名而不是整条 href。
  let currentFile = window.location.pathname.split('/').pop();
  if (!currentFile) currentFile = 'index.html';
  const navLinks = document.querySelectorAll('.nav-links a');

  navLinks.forEach(function (link) {
    const href = link.getAttribute('href') || '';
    const target = href.split('/').pop();
    if (target && target === currentFile) {
      link.classList.add('active');
    }
  });

  /* ---------- Navbar Scroll Shadow ---------- */
  const navbar = document.getElementById('navbar');

  function handleScroll() {
    if (!navbar) return;
    navbar.classList.toggle('scrolled', window.scrollY > 10);
  }

  window.addEventListener('scroll', handleScroll, { passive: true });

  // Initial check in case page is loaded scrolled down
  handleScroll();

  /* ---------- Hamburger Menu ---------- */
  const hamburger = document.getElementById('hamburger');
  const navLinksEl = document.getElementById('nav-links');

  if (hamburger && navLinksEl) {
    hamburger.addEventListener('click', function () {
      hamburger.classList.toggle('open');
      navLinksEl.classList.toggle('show');
    });

    // Close mobile menu when a nav link is clicked
    navLinksEl.querySelectorAll('a').forEach(function (link) {
      link.addEventListener('click', function () {
        hamburger.classList.remove('open');
        navLinksEl.classList.remove('show');
      });
    });
  }

  /* ---------- Publication Filter ---------- */
  const filterTags = document.querySelectorAll('.filter-tag');
  const pubCards = document.querySelectorAll('.pub-card');

  filterTags.forEach(function (tag) {
    tag.addEventListener('click', function () {
      // Remove active from all filter tags
      filterTags.forEach(function (t) {
        t.classList.remove('active');
        t.setAttribute('aria-pressed', 'false');
      });

      // Add active to clicked tag
      tag.classList.add('active');
      tag.setAttribute('aria-pressed', 'true');

      const filter = tag.getAttribute('data-filter');

      // Show/hide pub cards based on data-category
      pubCards.forEach(function (card) {
        if (filter === 'all' || card.getAttribute('data-category') === filter) {
          card.classList.remove('hidden');
        } else {
          card.classList.add('hidden');
        }
      });
    });
  });

  /* ---------- Research Nav Smooth Scroll ---------- */
  const researchNavItems = document.querySelectorAll('.research-nav-item');

  researchNavItems.forEach(function (item) {
    item.addEventListener('click', function () {
      // Update active class
      researchNavItems.forEach(function (nav) {
        nav.classList.remove('active');
      });
      item.classList.add('active');

      // Smooth scroll to target section
      const scrollTarget = item.getAttribute('data-scroll');
      if (scrollTarget) {
        const targetEl = document.getElementById(scrollTarget);
        if (targetEl) {
          const offset = 80; // Account for fixed navbar
          const targetPosition =
            targetEl.getBoundingClientRect().top + window.scrollY - offset;
          window.scrollTo({
            top: targetPosition,
            behavior: 'smooth',
          });
        }
      }
    });
  });
});
