// SmartChat — Global JS utilities

const SmartChat = {
  // Format timestamp to HH:MM
  formatTime(dateStr) {
    const d = new Date(dateStr);
    return d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: true });
  },

  // Auto-resize textarea
  autoResize(el) {
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 120) + 'px';
  },

  // Scroll chat to bottom
  scrollToBottom(el) {
    if (el) el.scrollTop = el.scrollHeight;
  },

  // Show a temporary toast (in case backend messages aren't available)
  toast(msg, type = 'info') {
    let wrap = document.querySelector('.sc-toast-container');
    if (!wrap) {                       // pages without flash messages have no container yet
      wrap = document.createElement('div');
      wrap.className = 'sc-toast-container position-fixed top-0 end-0 p-3';
      document.body.appendChild(wrap);
    }
    const id = 'toast-' + Date.now();
    const icons = { success: 'check-circle', error: 'exclamation-circle', info: 'info-circle', warning: 'exclamation-triangle' };
    const escaped = String(msg ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
    wrap.insertAdjacentHTML('beforeend', `
      <div id="${id}" class="toast show align-items-center sc-toast sc-toast-${type}" role="alert">
        <div class="d-flex">
          <div class="toast-body">
            <i class="bi bi-${icons[type] || 'info-circle'} me-2"></i>${escaped}
          </div>
          <button type="button" class="btn-close me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button>
        </div>
      </div>`);
    setTimeout(() => document.getElementById(id)?.remove(), 4000);
  },

  getCookie(name) {
    const v = document.cookie.match('(^|;) ?' + name + '=([^;]*)(;|$)');
    return v ? v[2] : null;
  },

  // CSRF token for fetch(). In production the csrftoken cookie is HttpOnly (so JS cannot read
  // it); the token is therefore also rendered into <meta name="csrf-token"> by base.html.
  csrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return (meta && meta.content) || this.getCookie('csrftoken') || '';
  },

  csrfHeaders() {
    return { 'Content-Type': 'application/json', 'X-CSRFToken': this.csrfToken() };
  },

  // HTML-escape text before putting it into innerHTML / attributes
  esc(s) {
    return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
                          .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  },

  // <input type="datetime-local"> value for "now + hours", in the user's LOCAL time
  // (toISOString() would give UTC and shift the default by the user's UTC offset)
  localInputValue(hoursAhead = 1) {
    const d = new Date(Date.now() + hoursAhead * 3600e3);
    d.setMinutes(0, 0, 0);
    const p = n => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
  },
};

// Global textarea auto-resize
document.addEventListener('input', e => {
  if (e.target.classList.contains('sc-msg-input')) {
    SmartChat.autoResize(e.target);
  }
});
