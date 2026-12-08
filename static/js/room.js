// SmartChat — shared logic for the 1-on-1 and group chat rooms.
// Usage (see room.html / group_room.html):  SmartChatRoom.init(<json_script config>)
(function () {
  'use strict';

  const CLOSE_NO_ACCESS = [4401, 4403];          // server refused / revoked access: do not reconnect
  const esc = s => SmartChat.esc(s);

  // Only same-origin attachment paths are ever put into src/href.
  const safeMediaUrl = u => (typeof u === 'string' && u.startsWith('/media/')) ? u : '';

  function init(cfg) {
    const $ = id => document.getElementById(id);
    const container = $('messages-container');
    const input     = $('msg-input');
    let socket, retry = 0, typingSentAt = 0, typingTimer, typingHideTimer, lastSuggestion = '';

    // ───────────── WebSocket (auto-reconnect with back-off) ─────────────
    function connect() {
      const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
      socket = new WebSocket(`${scheme}://${location.host}${cfg.wsPath}`);
      socket.onopen = () => { retry = 0; };
      socket.onmessage = e => {
        let data;
        try { data = JSON.parse(e.data); } catch { return; }
        if      (data.type === 'message')      appendBubble(data);
        else if (data.type === 'typing')       handleTyping(data);
        else if (data.type === 'status')       handleStatus(data);
        else if (data.type === 'member_event') handleMemberEvent(data);
      };
      socket.onclose = e => {
        if (CLOSE_NO_ACCESS.includes(e.code)) {
          SmartChat.toast('You no longer have access to this chat.', 'error');
          setTimeout(() => { location.href = cfg.homeUrl; }, 1500);
          return;
        }
        setTimeout(connect, Math.min(1000 * 2 ** retry++, 15000));
      };
    }
    connect();
    const isOpen = () => socket && socket.readyState === WebSocket.OPEN;

    // ───────────── Send text ─────────────
    function sendMessage() {
      const body = input.value.trim();
      if (!body) return;
      if (!isOpen()) { SmartChat.toast('Reconnecting… try again in a moment.', 'warning'); return; }
      socket.send(JSON.stringify({ type: 'message', body }));
      window.SmartChatUI?.fly($('send-btn'));
      input.value = '';
      input.style.height = 'auto';
    }
    $('send-btn').addEventListener('click', sendMessage);
    input.addEventListener('keydown', e => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); sendMessage(); }
    });

    // ───────────── Typing indicator ─────────────
    const sendTyping = on => { if (isOpen()) socket.send(JSON.stringify({ type: 'typing', is_typing: on })); };
    input.addEventListener('input', () => {
      const now = Date.now();
      if (now - typingSentAt > 2000) { sendTyping(true); typingSentAt = now; }   // throttled
      clearTimeout(typingTimer);
      typingTimer = setTimeout(() => { sendTyping(false); typingSentAt = 0; }, 1500);
    });

    function handleTyping(data) {
      const bar = $('typing-bar');
      clearTimeout(typingHideTimer);
      if (cfg.isGroup && data.name) $('typing-name').textContent = data.name;
      bar.style.display = data.is_typing ? 'block' : 'none';
      if (data.is_typing) typingHideTimer = setTimeout(() => { bar.style.display = 'none'; }, 3000);
    }

    // ───────────── Presence (DM) / member events (group) ─────────────
    function handleStatus(data) {
      if (cfg.isGroup || data.user_id !== cfg.otherId) return;
      const line = $('status-line');
      if (data.status === 'online') {
        line.innerHTML = '<span class="sc-online-dot"></span> Online';
        line.style.color = 'var(--sc-success)';
      } else {
        line.textContent = cfg.idleStatus || '';
        line.style.color = 'var(--sc-text-muted)';
      }
    }
    function handleMemberEvent(data) {
      const sys = document.createElement('div');
      sys.className = 'sc-date-divider';
      sys.innerHTML = `<span>${esc(data.name)} ${esc(data.action)}</span>`;
      container.appendChild(sys);
      SmartChat.scrollToBottom(container);
    }

    // ───────────── Scroll-to-bottom button ─────────────
    const fab = document.createElement('button');
    fab.type = 'button'; fab.className = 'sc-fab-down'; fab.setAttribute('aria-label', 'Scroll to latest message');
    fab.innerHTML = '<i class="bi bi-chevron-double-down"></i><span class="n"></span>';
    container.parentElement.appendChild(fab);
    let missed = 0;
    const nearBottom = () => container.scrollHeight - container.scrollTop - container.clientHeight < 160;
    const toBottom = () => container.scrollTo({ top: container.scrollHeight, behavior: 'smooth' });
    container.addEventListener('scroll', () => {
      const away = !nearBottom();
      fab.classList.toggle('show', away);
      if (!away) { missed = 0; fab.querySelector('.n').classList.remove('has'); }
    }, { passive: true });
    fab.addEventListener('click', toBottom);

    // ───────────── Render a bubble ─────────────
    function appendBubble(data) {
      // The sender's own upload arrives twice (HTTP response + server broadcast): show it once.
      if (data.id != null && container.querySelector(`[data-id="${Number(data.id)}"]`)) return;
      container.querySelector('.sc-empty-chat')?.remove();

      const isMine = data.sender_id === cfg.meId;
      const stick = isMine || nearBottom();          // don't yank the view if the user is reading older messages
      const time = new Date(data.timestamp).toLocaleTimeString('en-IN',
        { hour: '2-digit', minute: '2-digit', hour12: true });
      const row = document.createElement('div');
      row.className = `sc-msg-row ${isMine ? 'sent' : 'received'}`;
      if (data.id != null) row.dataset.id = Number(data.id);

      const url = safeMediaUrl(data.media_url);
      let inner;
      if (url) {
        const safeUrl = esc(url);
        inner = data.media_type === 'image'
          ? `<img src="${safeUrl}" class="sc-media-thumb" data-lightbox="${safeUrl}" alt="Image" />`
          : `<a href="${safeUrl}" target="_blank" rel="noopener" class="sc-file-pill text-decoration-none"
                style="color:inherit">${esc(data.file_name || 'File')}</a>`;
      } else {
        inner = esc(data.body).replace(/\n/g, '<br>');
      }

      const name = String(data.sender_name || '?').replace(/^@/, '');
      const avatar = (cfg.isGroup && !isMine)
        ? `<div class="sc-avatar me-2" style="width:28px;height:28px;font-size:11px;align-self:flex-end;flex-shrink:0">${esc(name.charAt(0).toUpperCase())}</div>` : '';
      const nameTag = (cfg.isGroup && !isMine)
        ? `<div style="font-size:0.7rem;font-weight:700;margin-bottom:3px;opacity:0.65">${esc(data.sender_name)}</div>` : '';

      row.innerHTML = `${avatar}<div class="sc-bubble ${isMine ? 'sent' : 'received'}">${nameTag}${inner}<span class="sc-time">${esc(time)}</span></div>`;
      container.appendChild(row);
      if (stick) toBottom();
      else { missed++; const n = fab.querySelector('.n'); n.textContent = missed > 99 ? '99+' : missed; n.classList.add('has'); fab.classList.add('show'); }
    }

    // ───────────── Lightbox (delegated: no inline onclick with URLs) ─────────────
    container.addEventListener('click', e => {
      const el = e.target.closest('[data-lightbox]');
      if (el) openLightbox(el.dataset.lightbox);
    });
    function openLightbox(src) {
      if (!safeMediaUrl(src)) return;
      $('lightbox-img').src = src;
      $('lightbox').style.display = 'flex';
      document.body.style.overflow = 'hidden';
    }
    function closeLightbox() {
      $('lightbox').style.display = 'none';
      document.body.style.overflow = '';
    }
    $('lightbox').addEventListener('click', closeLightbox);
    $('lightbox-img').addEventListener('click', e => e.stopPropagation());
    $('lightbox-close').addEventListener('click', closeLightbox);
    document.addEventListener('keydown', e => { if (e.key === 'Escape') closeLightbox(); });

    // ───────────── Media upload ─────────────
    $('media-upload').addEventListener('change', async function () {
      const file = this.files[0];
      if (!file) return;
      if (file.size > 10 * 1024 * 1024) { SmartChat.toast('File too large. Max 10 MB.', 'error'); this.value = ''; return; }

      const prog = $('upload-progress'), bar = $('upload-bar');
      prog.style.display = 'block'; bar.style.width = '40%';

      const fd = new FormData();
      fd.append('file', file);
      fd.append(cfg.isGroup ? 'group_id' : 'user_id', cfg.targetId);

      try {
        const res = await fetch(cfg.uploadUrl, { method: 'POST', headers: { 'X-CSRFToken': SmartChat.csrfToken() }, body: fd });
        bar.style.width = '100%';
        let data = {};
        try { data = await res.json(); } catch { /* non-JSON error page */ }
        if (!res.ok || data.error) SmartChat.toast(data.error || 'Upload failed. Try again.', 'error');
        else appendBubble({ ...data, type: 'message', body: '' });   // server also broadcasts; de-duplicated by id
      } catch {
        SmartChat.toast('Upload failed. Try again.', 'error');
      } finally {
        setTimeout(() => { prog.style.display = 'none'; bar.style.width = '0'; }, 600);
        this.value = '';
      }
    });

    // ───────────── AI suggest ─────────────
    $('ai-suggest-btn').addEventListener('click', async () => {
      const aiBar = $('ai-bar'), text = $('ai-text');
      aiBar.style.display = 'flex';
      text.textContent = 'Generating suggestion…';
      lastSuggestion = '';

      const context = [...container.querySelectorAll('.sc-bubble')].slice(-6).map(b => {
        const c = b.cloneNode(true);
        c.querySelectorAll('.sc-time').forEach(t => t.remove());
        return c.textContent.trim();
      }).filter(Boolean).join(' | ');

      try {
        const res = await fetch(cfg.aiUrl, {
          method: 'POST', headers: SmartChat.csrfHeaders(),
          body: JSON.stringify({ context, other_name: cfg.aiName }),
        });
        const d = await res.json();
        lastSuggestion = d.suggestion || '';
        text.textContent = lastSuggestion || d.error || 'Could not generate suggestion.';
      } catch {
        text.textContent = 'AI unavailable. Try again.';
      }
    });
    $('ai-use-btn').addEventListener('click', () => {
      if (lastSuggestion) { input.value = lastSuggestion; SmartChat.autoResize(input); }
      $('ai-bar').style.display = 'none';
      input.focus();
    });
    $('ai-dismiss-btn').addEventListener('click', () => { $('ai-bar').style.display = 'none'; });

    // ───────────── Scheduling ─────────────
    const scheduleModal = new bootstrap.Modal($('scheduleModal'));
    $('schedule-btn').addEventListener('click', () => {
      if (!input.value.trim()) { SmartChat.toast('Type a message first!', 'warning'); return; }
      $('schedule-time-input').value = SmartChat.localInputValue(1);
      scheduleModal.show();
    });
    $('confirm-schedule-btn').addEventListener('click', async () => {
      const body = input.value.trim();
      const picked = $('schedule-time-input').value;           // local wall-clock time, no zone
      const when = new Date(picked);
      if (!picked || isNaN(when)) { SmartChat.toast('Pick a date and time.', 'warning'); return; }
      if (when <= new Date())     { SmartChat.toast('Pick a time in the future.', 'warning'); return; }

      try {
        const res = await fetch(cfg.scheduleUrl, {
          method: 'POST', headers: SmartChat.csrfHeaders(),
          body: JSON.stringify({
            body,
            scheduled_time: when.toISOString(),                 // unambiguous UTC instant
            [cfg.isGroup ? 'group_id' : 'user_id']: cfg.targetId,
          }),
        });
        const d = await res.json();
        if (d.success) {
          SmartChat.toast(d.message, 'success');
          input.value = ''; input.style.height = 'auto';
          scheduleModal.hide();
        } else {
          SmartChat.toast(d.error || 'Failed to schedule message.', 'error');
        }
      } catch {
        SmartChat.toast('Failed to schedule message.', 'error');
      }
    });

    SmartChat.scrollToBottom(container);
  }

  window.SmartChatRoom = { init };
})();
