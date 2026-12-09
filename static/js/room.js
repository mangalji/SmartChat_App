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
    const callBtn = $('voice-call-btn');
    const videoCallBtn = $('video-call-btn');
    const modeToggleBtn = $('call-mode-toggle-btn');
    const hangupBtn = $('voice-hangup-btn');
    const activeCallControls = $('active-call-controls');
    const activeHangupBtn = $('active-hangup-btn');
    const rejoinBanner = $('call-rejoin-banner');
    const rejoinBtn = $('call-rejoin-btn');
    let peer = null, localStream = null, callMode = 'audio', isCallStarter = false;
    const groupPeers = new Map();
    let groupCallActive = false;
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
        else if (data.type === 'call_signal')  handleCallSignal(data.signal, data.sender_id);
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

    const rtcConfig = { iceServers: Array.isArray(cfg.iceServers) && cfg.iceServers.length
      ? cfg.iceServers : [{ urls: 'stun:stun.l.google.com:19302' }] };
    function sendSignal(signal) { if (isOpen()) socket.send(JSON.stringify({ type: 'call_signal', signal })); }
    async function ensureLocalStream(mode = 'audio') {
      if (!localStream) localStream = await navigator.mediaDevices.getUserMedia({ audio: true, video: mode === 'video' });
      return localStream;
    }
    function showVideoPanel(show) {
      const panel = $('video-call-panel');
      if (!panel) return;
      panel.classList.toggle('d-none', !show);
      if (show) $('video-local').srcObject = localStream;
      else {
        $('video-local').srcObject = null;
        const remote = $('video-remote');
        if (remote) remote.srcObject = null;
        $('video-remote-grid')?.replaceChildren();
      }
    }
    function setupPeer() {
      peer = new RTCPeerConnection(rtcConfig);
      peer.onicecandidate = e => { if (e.candidate) sendSignal({ type: 'ice-candidate', candidate: e.candidate }); };
      peer.ontrack = e => {
        const stream = e.streams[0];
        const audio = $('voice-remote-audio');
        audio.srcObject = stream;
        audio.muted = callMode === 'video';
        if (callMode === 'video') $('video-remote').srcObject = stream;
      };
      peer.onconnectionstatechange = () => { if (['failed', 'disconnected', 'closed'].includes(peer.connectionState)) endCall(false); };
      return peer;
    }
    async function startCall(mode = 'audio') {
      if (cfg.isGroup) return startGroupCall(mode);
      if (peer) return;
      try {
        isCallStarter = true; callMode = mode; await ensureLocalStream(mode); showVideoPanel(mode === 'video');
        setupPeer(); localStream.getTracks().forEach(t => peer.addTrack(t, localStream));
        const offer = await peer.createOffer(); await peer.setLocalDescription(offer);
        sendSignal({ type: 'call-offer', callType: mode, sdp: peer.localDescription });
        updateCallControls(true);
      } catch (e) { SmartChat.toast(`${mode === 'video' ? 'Camera and microphone' : 'Microphone'} permission is required for calls.`, 'error'); endCall(false); }
    }
    function updateCallControls(active) {
      callBtn?.classList.toggle('d-none', active);
      videoCallBtn?.classList.toggle('d-none', active);
      hangupBtn?.classList.toggle('d-none', !active);
      activeCallControls?.classList.toggle('d-none', !active);
      modeToggleBtn?.classList.toggle('d-none', !active || !isCallStarter);
      if (modeToggleBtn) {
        modeToggleBtn.title = callMode === 'video' ? 'Switch to voice' : 'Switch to video';
        modeToggleBtn.innerHTML = callMode === 'video' ? '<i class="bi bi-mic"></i>' : '<i class="bi bi-camera-video"></i>';
      }
    }
    async function switchCallMode() {
      if (!isCallStarter) return;
      const nextMode = callMode === 'video' ? 'audio' : 'video';
      try {
        const nextStream = await navigator.mediaDevices.getUserMedia({ audio: true, video: nextMode === 'video' });
        const connections = cfg.isGroup ? [...groupPeers.values()] : (peer ? [peer] : []);
        for (const connection of connections) {
          const senders = connection.getSenders();
          const audio = senders.find(s => s.track?.kind === 'audio');
          const video = senders.find(s => s.track?.kind === 'video');
          if (audio) await audio.replaceTrack(nextStream.getAudioTracks()[0]);
          if (video) await video.replaceTrack(nextStream.getVideoTracks()[0] || null);
          else if (nextMode === 'video') connection.addTrack(nextStream.getVideoTracks()[0], nextStream);
        }
        localStream?.getTracks().forEach(track => track.stop());
        localStream = nextStream; callMode = nextMode; showVideoPanel(nextMode === 'video');
        sendSignal({ type: 'call-mode-change', callType: nextMode });
        if (cfg.isGroup) {
          for (const userId of groupPeers.keys()) await offerGroupPeer(userId);
        } else if (peer) {
          const offer = await peer.createOffer(); await peer.setLocalDescription(offer);
          sendSignal({ type: 'call-offer', callType: nextMode, sdp: peer.localDescription });
        }
        updateCallControls(true);
      } catch { SmartChat.toast('Could not switch call mode.', 'error'); }
    }
    function createGroupPeer(userId) {
      const old = groupPeers.get(userId);
      if (old) return old;
      const connection = new RTCPeerConnection(rtcConfig);
      groupPeers.set(userId, connection);
      localStream.getTracks().forEach(track => connection.addTrack(track, localStream));
      connection.onicecandidate = e => { if (e.candidate) sendSignal({ type: 'ice-candidate', to: userId, candidate: e.candidate }); };
      connection.ontrack = e => {
        if (callMode === 'video') {
          let video = document.getElementById(`video-remote-${userId}`);
          if (!video) {
            video = document.createElement('video'); video.id = `video-remote-${userId}`;
            video.autoplay = true; video.playsInline = true; video.muted = false;
            document.getElementById('video-remote-grid')?.appendChild(video);
          }
          video.srcObject = e.streams[0];
          video.play().catch(() => {
            // The user accepted/started the call, so retry once after the next frame
            // for browsers that attach the video track slightly later than audio.
            requestAnimationFrame(() => video.play().catch(() => {}));
          });
          return;
        }
        let audio = document.getElementById(`voice-remote-audio-${userId}`);
        if (!audio) {
          audio = document.createElement('audio'); audio.id = `voice-remote-audio-${userId}`;
          audio.autoplay = true; document.getElementById('voice-remote-audios').appendChild(audio);
        }
        audio.srcObject = e.streams[0];
      };
      connection.onconnectionstatechange = () => {
        if (['failed', 'closed'].includes(connection.connectionState)) closeGroupPeer(userId);
      };
      return connection;
    }
    function closeGroupPeer(userId) {
      const connection = groupPeers.get(userId);
      connection?.close(); groupPeers.delete(userId);
      document.getElementById(`voice-remote-audio-${userId}`)?.remove();
      document.getElementById(`video-remote-${userId}`)?.remove();
    }
    async function offerGroupPeer(userId) {
      const connection = createGroupPeer(userId);
      const offer = await connection.createOffer(); await connection.setLocalDescription(offer);
      sendSignal({ type: 'call-offer', to: userId, sdp: connection.localDescription });
    }
    async function startGroupCall(mode = 'audio', starter = true) {
      try {
        isCallStarter = starter; callMode = mode; await ensureLocalStream(mode); groupCallActive = true;
        showVideoPanel(mode === 'video'); updateCallControls(true);
        sendSignal({ type: 'call-join', callType: mode, initiator: starter });
      } catch {
        SmartChat.toast(`${mode === 'video' ? 'Camera and microphone' : 'Microphone'} permission is required for calls.`, 'error'); endCall(false);
      }
    }
    function offerRejoin() {
      if (!cfg.isGroup || !cfg.activeCallMode || groupCallActive) return;
      const mode = cfg.activeCallMode === 'video' ? 'video' : 'audio';
      $('call-rejoin-text').textContent = `${mode === 'video' ? 'Video' : 'Voice'} call in progress`;
      rejoinBanner?.classList.remove('d-none');
      rejoinBtn?.addEventListener('click', () => {
        rejoinBanner.classList.add('d-none'); startGroupCall(mode, false);
      }, { once: true });
    }
    async function handleGroupCallSignal(signal, senderId) {
      if (signal.to && Number(signal.to) !== Number(cfg.meId)) return;
      if (signal.type === 'call-join') {
        if (groupPeers.size >= (cfg.groupCallMaxParticipants || 6) - 1) {
          sendSignal({ type: 'call-reject', to: senderId, reason: 'group-full' });
          return;
        }
        if (!groupCallActive) {
          const incomingMode = signal.callType === 'video' ? 'video' : 'audio';
          if (!confirm(`A group ${incomingMode} call has started. Join?`)) return;
          await startGroupCall(incomingMode, false);
        }
        // Everyone already in the call offers a connection to the new participant.
        if (senderId !== cfg.meId) await offerGroupPeer(senderId);
      } else if (signal.type === 'call-leave') {
        closeGroupPeer(senderId);
      } else if (signal.type === 'call-reject' && signal.reason === 'group-full') {
        if (!groupPeers.size) {
          SmartChat.toast('This group call already has the 6-participant limit.', 'warning');
          endCall(false);
        }
      } else if (signal.type === 'call-offer') {
        if (!groupCallActive) return;
        const connection = createGroupPeer(senderId);
        await connection.setRemoteDescription(signal.sdp);
        const answer = await connection.createAnswer(); await connection.setLocalDescription(answer);
        sendSignal({ type: 'call-answer', to: senderId, sdp: connection.localDescription });
      } else if (signal.type === 'call-answer') {
        const connection = groupPeers.get(senderId);
        if (connection) await connection.setRemoteDescription(signal.sdp);
      } else if (signal.type === 'ice-candidate') {
        const connection = groupPeers.get(senderId);
        if (connection) { try { await connection.addIceCandidate(signal.candidate); } catch { /* stale candidate */ } }
      }
    }
    async function handleCallSignal(signal, senderId) {
      if (!signal || !signal.type) return;
      if (cfg.isGroup) return handleGroupCallSignal(signal, senderId);
      if (signal.type === 'call-end' || signal.type === 'call-reject') { endCall(false); return; }
      if (signal.type === 'call-offer') {
        if (peer) return;
        callMode = signal.callType === 'video' ? 'video' : 'audio';
        if (!confirm(`Incoming ${callMode} call. Accept?`)) { sendSignal({ type: 'call-reject' }); return; }
        try {
          await ensureLocalStream(callMode); showVideoPanel(callMode === 'video');
          setupPeer(); localStream.getTracks().forEach(t => peer.addTrack(t, localStream));
          await peer.setRemoteDescription(signal.sdp);
          const answer = await peer.createAnswer(); await peer.setLocalDescription(answer);
          sendSignal({ type: 'call-answer', sdp: peer.localDescription });
          updateCallControls(true);
        } catch { sendSignal({ type: 'call-reject' }); endCall(false); }
      } else if (signal.type === 'call-answer' && peer) {
        await peer.setRemoteDescription(signal.sdp);
      } else if (signal.type === 'ice-candidate' && peer) {
        try { await peer.addIceCandidate(signal.candidate); } catch { /* stale candidate */ }
      }
    }
    function endCall(notify = true) {
      // Reset controls first, even if a browser throws while releasing media tracks.
      updateCallControls(false);
      if (cfg.isGroup) {
        if (notify && groupCallActive) sendSignal({ type: 'call-leave' });
        [...groupPeers.keys()].forEach(closeGroupPeer);
        groupCallActive = false;
      } else if (notify && peer) sendSignal({ type: 'call-end' });
      localStream?.getTracks().forEach(t => t.stop()); localStream = null;
      peer?.close(); peer = null;
      const directRemoteAudio = $('voice-remote-audio');
      if (directRemoteAudio) { directRemoteAudio.srcObject = null; directRemoteAudio.muted = false; }
      try { showVideoPanel(false); } catch { /* controls are already reset */ }
      callMode = 'audio';
    }
    callBtn?.addEventListener('click', () => startCall('audio'));
    videoCallBtn?.addEventListener('click', () => startCall('video'));
    hangupBtn?.addEventListener('click', () => endCall());
    activeHangupBtn?.addEventListener('click', () => endCall());
    offerRejoin();
    window.addEventListener('pagehide', () => {
      if (isOpen() && (peer || groupCallActive)) {
        sendSignal({ type: cfg.isGroup ? 'call-leave' : 'call-end' });
      }
    });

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

      // Build one continuous conversation segment from the click time. A >10 minute
      // break ends the segment; short segments fall back to the latest 10 messages.
      const now = Date.now();
      const rows = [...container.querySelectorAll('.sc-msg-row')].map(row => ({
        row, time: Date.parse(row.dataset.timestamp || '')
      })).filter(item => Number.isFinite(item.time));
      let selected = [];
      for (let i = rows.length - 1; i >= 0; i--) {
        if (selected.length && selected[0].time - rows[i].time > 10 * 60 * 1000) break;
        selected.unshift(rows[i]);
      }
      if (selected.length < 5) {
        selected = rows.slice(-10);
      } else if (selected.length > 10) {
        selected = selected.filter(item => now - item.time <= 5 * 60 * 1000);
      }
      const context = selected.map(({ row }) => {
        const c = row.querySelector('.sc-bubble').cloneNode(true);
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
