// SmartChat — global UI behaviour: theme, motion, micro-interactions.
// Everything here is progressive enhancement: the app works without it.
(function () {
  'use strict';
  const $  = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const finePointer = matchMedia('(hover: hover) and (pointer: fine)').matches;
  const root = document.documentElement;

  /* ── Theme (the first paint is set by an inline script in <head>) ── */
  function setTheme(t, animate) {
    if (animate && !reduce) { root.classList.add('theme-anim'); setTimeout(() => root.classList.remove('theme-anim'), 600); }
    root.dataset.theme = t; root.dataset.bsTheme = t;
    try { localStorage.setItem('sc-theme', t); } catch (e) { /* private mode */ }
    $('meta[name="theme-color"]')?.setAttribute('content', t === 'dark' ? '#06070d' : '#f3f4fb');
  }
  document.addEventListener('click', e => {
    if (e.target.closest('.sc-theme-toggle')) setTheme(root.dataset.theme === 'dark' ? 'light' : 'dark', true);
  });

  /* ── Overlays live directly under <body> ──
     Glass panels use backdrop-filter, which creates a stacking context + containing block;
     a modal/offcanvas/lightbox nested inside one would be trapped under Bootstrap's backdrop. */
  $$('.modal, .offcanvas, #lightbox').forEach(el => { if (el.parentElement !== document.body) document.body.appendChild(el); });

  /* ── Navbar shadow on scroll ── */
  const nav = $('.sc-navbar');
  if (nav) addEventListener('scroll', () => nav.classList.toggle('is-scrolled', scrollY > 6), { passive: true });

  /* ── Ripple ── */
  document.addEventListener('pointerdown', e => {
    const el = e.target.closest('.btn, .sc-icon-btn, .sc-send-btn, .sc-tab');
    if (!el || reduce) return;
    const r = el.getBoundingClientRect(), d = Math.max(r.width, r.height);
    const s = document.createElement('span');
    s.className = 'ripple';
    s.style.cssText = `width:${d}px;height:${d}px;left:${e.clientX - r.left - d / 2}px;top:${e.clientY - r.top - d / 2}px`;
    if (getComputedStyle(el).position === 'static') el.style.position = 'relative';
    el.appendChild(s); setTimeout(() => s.remove(), 650);
  });

  /* ── Cursor spotlight on cards ── */
  if (finePointer) {
    let raf;
    document.addEventListener('pointermove', e => {
      const el = e.target.closest?.('.sc-spot');
      if (!el) return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const r = el.getBoundingClientRect();
        el.style.setProperty('--mx', (e.clientX - r.left) + 'px');
        el.style.setProperty('--my', (e.clientY - r.top) + 'px');
      });
    });
  }

  /* ── 3-D tilt for the product mock-up + magnetic buttons ── */
  if (finePointer && !reduce) {
    $$('.sc-demo-stage').forEach(stage => {
      const demo = $('.sc-demo', stage);
      stage.addEventListener('pointermove', e => {
        const r = stage.getBoundingClientRect();
        const x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
        demo.style.transform = `rotateY(${x * 12}deg) rotateX(${-y * 10}deg) translateZ(0)`;
      });
      stage.addEventListener('pointerleave', () => { demo.style.transform = ''; });
    });
    $$('.sc-magnetic').forEach(b => {
      b.addEventListener('pointermove', e => {
        const r = b.getBoundingClientRect();
        b.style.transform = `translate(${(e.clientX - r.left - r.width / 2) * .18}px, ${(e.clientY - r.top - r.height / 2) * .28}px)`;
      });
      b.addEventListener('pointerleave', () => { b.style.transform = ''; });
    });
  }

  /* ── Scroll reveal ── */
  const revealEls = $$('[data-reveal]');
  if (revealEls.length) {
    if (!('IntersectionObserver' in window) || reduce) revealEls.forEach(el => el.classList.add('is-in'));
    else {
      const io = new IntersectionObserver(entries => entries.forEach(en => {
        if (en.isIntersecting) { en.target.classList.add('is-in'); io.unobserve(en.target); }
      }), { threshold: .12, rootMargin: '0px 0px -6% 0px' });
      revealEls.forEach(el => { if (el.dataset.delay) el.style.setProperty('--d', el.dataset.delay + 'ms'); io.observe(el); });
    }
  }

  /* ── Count-up numbers ── */
  $$('[data-count]').forEach(el => {
    const end = parseFloat(el.dataset.count), suffix = el.dataset.suffix || '', dec = (el.dataset.count.split('.')[1] || '').length;
    const run = () => {
      if (reduce) { el.textContent = end.toFixed(dec) + suffix; return; }
      const t0 = performance.now(), dur = 1600;
      (function tick(t) {
        const p = Math.min((t - t0) / dur, 1), v = end * (1 - Math.pow(1 - p, 4));
        el.textContent = v.toFixed(dec) + suffix; if (p < 1) requestAnimationFrame(tick);
      })(t0);
    };
    const io = new IntersectionObserver(([en]) => { if (en.isIntersecting) { run(); io.disconnect(); } }, { threshold: .5 });
    io.observe(el);
  });

  /* ── Typewriter ── */
  $$('[data-typewriter]').forEach(el => {
    let lines; try { lines = JSON.parse(el.dataset.typewriter); } catch (e) { return; }
    if (reduce) { el.firstChild ? 0 : el.prepend(lines[0]); return; }
    const out = document.createTextNode(''); el.prepend(out);
    let li = 0, ci = 0, del = false;
    (function step() {
      const full = lines[li];
      ci += del ? -1 : 1; out.nodeValue = full.slice(0, ci);
      let wait = del ? 18 : 42 + Math.random() * 40;
      if (!del && ci === full.length) { del = true; wait = 2200; }
      else if (del && ci === 0) { del = false; li = (li + 1) % lines.length; wait = 450; }
      setTimeout(step, wait);
    })();
  });

  /* ── Product demo loop (landing + auth hero) ── */
  $$('.sc-demo[data-demo]').forEach(demo => {
    const items = $$('.sc-demo-b', demo);
    if (reduce) { items.forEach(i => i.classList.add('show')); return; }
    const wait = ms => new Promise(r => setTimeout(r, ms));
    (async function loop() {
      for (;;) {
        for (const it of items) {
          if (it.classList.contains('r')) { demo.classList.add('is-typing'); await wait(950); demo.classList.remove('is-typing'); }
          else await wait(650);
          it.classList.add('show'); await wait(it.classList.contains('ai') ? 1800 : 1100);
        }
        await wait(3200); items.forEach(i => i.classList.remove('show')); await wait(700);
      }
    })();
  });

  /* ── Avatar colours: stable hue per person ── */
  const paint = el => {
    if (el.classList.contains('sc-avatar-group') || el.style.getPropertyValue('--h')) return;
    const c = (el.textContent.trim().charCodeAt(0) || 65);
    el.style.setProperty('--h', (c * 47) % 360);
  };
  $$('.sc-avatar, .sc-avatar-sm').forEach(paint);
  new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(n => {
    if (n.nodeType !== 1) return;
    if (n.matches?.('.sc-avatar, .sc-avatar-sm')) paint(n);
    n.querySelectorAll?.('.sc-avatar, .sc-avatar-sm').forEach(paint);
  }))).observe(document.body, { childList: true, subtree: true });

  /* ── Password: show/hide + strength meter ── */
  $$('.sc-auth-card input[type="password"]').forEach(inp => {
    const wrap = document.createElement('div'); wrap.className = 'sc-field-wrap';
    inp.parentNode.insertBefore(wrap, inp); wrap.appendChild(inp);
    const eye = document.createElement('button');
    eye.type = 'button'; eye.className = 'sc-icon-btn sc-eye'; eye.setAttribute('aria-label', 'Show password');
    eye.innerHTML = '<i class="bi bi-eye"></i>'; wrap.appendChild(eye);
    eye.addEventListener('click', () => {
      const show = inp.type === 'password'; inp.type = show ? 'text' : 'password';
      eye.innerHTML = `<i class="bi bi-eye${show ? '-slash' : ''}"></i>`;
    });
    if (inp.name === 'password' && inp.form?.querySelector('[name="confirm_password"]')) {
      const bar = document.createElement('div'); bar.className = 'sc-strength'; bar.innerHTML = '<i></i>'; wrap.after(bar);
      inp.addEventListener('input', () => {
        const v = inp.value; let s = 0;
        if (v.length >= 8) s++; if (/[a-z]/.test(v) && /[A-Z]/.test(v)) s++; if (/\d/.test(v)) s++; if (/[^A-Za-z0-9]/.test(v)) s++;
        const i = bar.firstChild; i.style.width = (v ? Math.max(s, 1) * 25 : 0) + '%';
        i.style.background = ['', 'var(--sc-danger)', 'var(--sc-warning)', 'var(--sc-accent-2)', 'var(--sc-success)'][v ? Math.max(s, 1) : 0];
      });
    }
  });

  /* ── Send-button "fly" feedback (room.js calls SmartChatUI.fly) ── */
  window.SmartChatUI = {
    fly(btn) { btn.classList.remove('fly'); void btn.offsetWidth; btn.classList.add('fly'); },
  };

  /* ── Accessibility: icon-only buttons/links get an accessible name from their title ── */
  $$('.sc-icon-btn[title]:not([aria-label])').forEach(el => el.setAttribute('aria-label', el.title));
  /* No "/" shortcut on touch devices */
  if (!finePointer) $$('#contact-search').forEach(el => { el.placeholder = 'Search people & groups…'; });

  /* ── Keyboard: "/" or Ctrl/⌘+K focuses search ── */
  document.addEventListener('keydown', e => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
    if ((e.key === '/' && !typing) || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k')) {
      const s = $('#contact-search'); if (s) { e.preventDefault(); s.focus(); s.select(); }
    }
  });

  /* ── Page-leave fade for browsers without cross-document view transitions ── */
  if (!reduce && !('startViewTransition' in document)) {
    document.addEventListener('click', e => {
      const a = e.target.closest('a[href]');
      if (!a || e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
      if (a.target || a.hasAttribute('download') || a.origin !== location.origin || a.hash || a.hasAttribute('data-open-scheduled') || a.hasAttribute('data-bs-toggle')) return;
      e.preventDefault(); document.body.classList.add('is-leaving');
      setTimeout(() => { location.href = a.href; }, 170);
    });
    addEventListener('pageshow', e => { if (e.persisted) document.body.classList.remove('is-leaving'); });
  }
})();
