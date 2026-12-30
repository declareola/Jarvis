/* JARVIS frontend: plain JS, no build step, no external dependencies. */
(() => {
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  let token = sessionStorage.getItem('jarvis_token') || '';
  let status = null;
  let since = '';
  let lastNotificationId = '';
  let entered = false;

  function esc(str) {
    return String(str ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }
  function toast(msg) {
    const el = $('#toast');
    el.textContent = msg;
    el.classList.remove('hidden');
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.add('hidden'), 3800);
  }
  async function api(path, opts = {}) {
    const headers = { ...(opts.headers || {}) };
    if (token) headers['X-Jarvis-Token'] = token;
    if (opts.body && typeof opts.body !== 'string') {
      headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(opts.body);
    }
    const res = await fetch(path, { ...opts, headers });
    if (res.status === 401) { showGate('Invalid session token.'); throw new Error('Unauthorized'); }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
    return data;
  }
  function showGate(err = '') {
    $('#shell').classList.add('hidden');
    $('#gate').classList.remove('hidden');
    $('#gate-error').textContent = err;
  }
  function timeShort(iso) {
    try { return new Date(iso).toLocaleString('en-NG', { timeZone: 'Africa/Lagos', day:'numeric', month:'short', hour:'numeric', minute:'2-digit' }) + ' WAT'; }
    catch { return iso || ''; }
  }

  // ---- Gate ----
  $('#gate-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const t = $('#gate-token').value.trim();
    if (!t) return;
    token = t;
    try { await api('/api/auth'); sessionStorage.setItem('jarvis_token', token); enter(); }
    catch { /* showGate called */ }
  });
  $('#gate-bootstrap').addEventListener('click', async () => {
    try {
      const d = await api('/api/bootstrap', { method: 'POST' });
      token = d.token;
      sessionStorage.setItem('jarvis_token', token);
      enter();
    } catch (err) { $('#gate-error').textContent = err.message; }
  });

  async function enter() {
    if (entered) return;
    entered = true;
    $('#gate').classList.add('hidden');
    $('#shell').classList.remove('hidden');
    try { await loadStatus(); } catch {}
    await Promise.all([loadMessages(), refreshAll()]);
    pollNotifications();
    setInterval(refreshApprovals, 12000);
    setInterval(pollNotifications, 15000);
    setInterval(() => { $('#clock').textContent = timeShort(new Date().toISOString()); }, 30000);
    $('#clock').textContent = timeShort(new Date().toISOString());
  }

  async function loadStatus() {
    status = await api('/api/status');
    $('#status-text').textContent = status.provider === 'ollama' ? `Local · ${status.model}` : `Hosted · ${status.model}`;
    $('#chat-sub').textContent = status.search_configured
      ? `Model: ${status.model} · Web search configured · Times in Africa/Lagos`
      : `Model: ${status.model} · Web search not configured · Times in Africa/Lagos`;
    $('#settings-status').innerHTML = Object.entries({
      'Mode': status.mode, 'Model': status.model, 'Provider': status.provider,
      'Web search': status.search_configured ? 'Configured' : 'Not configured',
      'Approved folders': (status.approved_dirs || []).join(', ') || 'None',
      'Lagos time': status.time_lagos,
    }).map(([k, v]) => `<div class="k">${esc(k)}</div><div>${esc(v)}</div>`).join('');
  }

  // ---- Navigation ----
  $('#nav').addEventListener('click', (e) => {
    const btn = e.target.closest('.nav-item');
    if (!btn) return;
    $$('.nav-item').forEach(b => b.classList.remove('active'));
    $$('.view').forEach(v => v.classList.remove('active'));
    btn.classList.add('active');
    $('#view-' + btn.dataset.view).classList.add('active');
    if (btn.dataset.view === 'approvals') {
      refreshApprovals().then(() => {
        const cancel = $('#approval-list .default-cancel');
        if (cancel) cancel.focus();
      });
    }
    if (btn.dataset.view === 'log') refreshLog();
  });

  // ---- Chat ----
  function appendMessage(role, content) {
    const wrap = document.createElement('div');
    wrap.className = `msg ${role}`;
    wrap.innerHTML = `<div class="who">${role === 'user' ? 'Sir' : 'JARVIS'}</div><div class="bubble"></div>`;
    wrap.querySelector('.bubble').textContent = content;
    $('#chat-messages').appendChild(wrap);
    $('#chat-messages').scrollTop = $('#chat-messages').scrollHeight;
    return wrap;
  }
  function appendChip(text, bad = false) {
    const el = document.createElement('div');
    el.className = 'tool-chip' + (bad ? ' bad' : '');
    el.textContent = text;
    $('#chat-messages').appendChild(el);
    $('#chat-messages').scrollTop = $('#chat-messages').scrollHeight;
  }
  function appendWarning(text) {
    const el = document.createElement('div');
    el.className = 'warning-card';
    el.textContent = text;
    $('#chat-messages').appendChild(el);
    $('#chat-messages').scrollTop = $('#chat-messages').scrollHeight;
  }
  async function loadMessages() {
    const d = await api('/api/chat');
    $('#chat-messages').innerHTML = '';
    (d.messages || []).forEach(m => appendMessage(m.role, m.content));
  }
  $('#new-chat').addEventListener('click', async () => {
    if (!confirm('Start a new chat? This clears the current conversation history.')) return;
    await api('/api/chat', { method: 'DELETE' });
    $('#chat-messages').innerHTML = '';
    toast('New conversation started.');
  });
  $('#chat-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('#chat-form').requestSubmit(); }
    if (e.key === 'Enter' && e.shiftKey) return;
    const el = e.target;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 180) + 'px';
  });
  $('#chat-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const input = $('#chat-input');
    const message = input.value.trim();
    if (!message) return;
    input.value = ''; input.style.height = 'auto';
    $('#send-btn').disabled = true;
    appendMessage('user', message);
    const reply = appendMessage('assistant', '');
    try {
      const res = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'text/event-stream', 'X-Jarvis-Token': token },
        body: JSON.stringify({ message, session_id: 'default' }),
      });
      if (res.status === 401) { showGate('Invalid session token.'); return; }
      if (!res.ok) {
        const error = await res.json().catch(() => ({}));
        throw new Error(error.detail || `Request failed (${res.status})`);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const blocks = buffer.split('\n\n');
        buffer = blocks.pop() || '';
        for (const block of blocks) {
          const line = block.split('\n').find(l => l.startsWith('data: '));
          if (!line) continue;
          const ev = JSON.parse(line.slice(6));
          if (ev.type === 'delta') {
            reply.querySelector('.bubble').textContent += ev.text;
            $('#chat-messages').scrollTop = $('#chat-messages').scrollHeight;
          } else if (ev.type === 'tool') {
            // A model can emit a short preamble before requesting a tool. The
            // final assistant message is the persisted outcome, so replace that
            // preamble rather than leaving two contradictory replies on screen.
            if (!reply.dataset.toolSeen) {
              reply.querySelector('.bubble').textContent = '';
              reply.dataset.toolSeen = '1';
            }
            const memory = ev.name === 'save_memory' && ev.ok ? ev.data?.memory : null;
            const detail = memory ? ` — Saved: ${memory.content.slice(0, 140)}` : (ev.error ? ' — ' + ev.error.slice(0, 110) : '');
            appendChip(`${ev.ok ? '✓' : '✕'} ${ev.name}${detail}`, !ev.ok);
          } else if (ev.type === 'warning') {
            appendWarning((ev.messages || []).join(' '));
          } else if (ev.type === 'approval_required') {
            appendWarning('Approval required. Nothing was changed. Review it in Approvals.');
            await refreshApprovals();
            setApprovalBanner(ev.preview);
          } else if (ev.type === 'error') {
            appendWarning(ev.message);
          } else if (ev.type === 'done') {
            await refreshAll();
          }
        }
      }
    } catch (err) {
      appendWarning('Connection error: ' + err.message);
    } finally {
      $('#send-btn').disabled = false;
      $('#chat-input').focus();
    }
  });
  function setApprovalBanner(preview) {
    const b = $('#approval-banner');
    if (!preview) { b.classList.add('hidden'); return; }
    b.innerHTML = `<span>${esc(preview.action)} · ${esc(preview.target)} — awaiting your decision.</span><button class="btn small" id="go-approvals">Review</button>`;
    b.classList.remove('hidden');
    $('#go-approvals').onclick = () => $$('.nav-item').find(n => n.dataset.view === 'approvals').click();
  }

  // ---- Memories ----
  async function refreshMemories() {
    const q = $('#memory-search').value.trim();
    const d = await api('/api/memories' + (q ? '?q=' + encodeURIComponent(q) : ''));
    $('#badge-memory').textContent = (d.memories || []).length;
    $('#memory-list').innerHTML = (d.memories || []).length ? d.memories.map(m => `
      <div class="item"><div class="item-main">
        <div class="item-title"><span class="tag">${esc(m.category)}</span>${esc(m.content)}</div>
        <div class="item-meta">Source: ${esc(m.source)} · Updated ${timeShort(m.updated_at)}${m.expires_at ? ' · Expires ' + timeShort(m.expires_at) : ''}</div>
      </div><div class="item-actions">
        <button class="btn small" data-edit-mem="${esc(m.id)}">Edit</button>
        <button class="btn small danger" data-del-mem="${esc(m.id)}">Delete</button>
      </div></div>`).join('') : '<div class="empty">No memories found.</div>';
  }
  $('#memory-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await api('/api/memories', { method: 'POST', body: { category: $('#memory-category').value, content: $('#memory-content').value, source: 'told by Sir' } });
      $('#memory-content').value = '';
      toast('Memory saved, Sir.');
      await refreshMemories();
    } catch (err) { toast(err.message); }
  });
  $('#memory-search').addEventListener('input', () => refreshMemories());
  $('#memory-list').addEventListener('click', async (e) => {
    const del = e.target.closest('[data-del-mem]');
    if (del) {
      if (!confirm('Delete this memory, Sir?')) return;
      try { await api('/api/memories/' + del.dataset.delMem, { method: 'DELETE' }); toast('Memory deleted.'); await refreshMemories(); }
      catch (err) { toast(err.message); }
      return;
    }
    const edit = e.target.closest('[data-edit-mem]');
    if (edit) {
      const content = prompt('Updated memory text:');
      if (content === null) return;
      try { await api('/api/memories/' + edit.dataset.editMem, { method: 'PATCH', body: { content } }); toast('Updated.'); await refreshMemories(); }
      catch (err) { toast(err.message); }
    }
  });

  // ---- Projects ----
  async function refreshProjects() {
    const q = $('#project-search').value.trim();
    const d = await api('/api/projects' + (q ? '?q=' + encodeURIComponent(q) : ''));
    const now = Date.now();
    $('#project-list').innerHTML = (d.projects || []).length ? d.projects.map(p => {
      const stale = (now - new Date(p.status_updated_at || p.updated_at).getTime()) / 86400000 > 14;
      return `<div class="item"><div class="item-main">
        <div class="item-title">${esc(p.name)} <span class="tag ${stale ? 'warn' : ''}">${esc(p.status)}</span>${stale ? '<span class="tag warn">check before relying</span>' : ''}</div>
        <div>${esc(p.objective || 'No objective recorded')}</div>
        <div class="item-meta">Next action: ${esc(p.next_action || 'none')} · Updated ${timeShort(p.updated_at)} · Status checked ${timeShort(p.status_updated_at || p.updated_at)}</div>
      </div><div class="item-actions">
        <button class="btn small" data-edit-proj="${esc(p.id)}" data-next="${esc(p.next_action)}">Edit next</button>
      </div></div>`;
    }).join('') : '<div class="empty">No projects found.</div>';
  }
  $('#project-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await api('/api/projects', { method: 'POST', body: { name: $('#project-name').value, objective: $('#project-objective').value, next_action: $('#project-next').value } });
      $('#project-name').value = $('#project-objective').value = $('#project-next').value = '';
      toast('Project added.'); await refreshProjects();
    } catch (err) { toast(err.message); }
  });
  $('#project-search').addEventListener('input', () => refreshProjects());
  $('#project-list').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-edit-proj]');
    if (!btn) return;
    const next = prompt('Next action:', btn.dataset.next || '');
    if (next === null) return;
    try {
      const result = await api('/api/projects/' + btn.dataset.editProj, { method: 'PATCH', body: { next_action: next } });
      if (result.approval_required) {
        toast('Review the project edit in Approvals. Nothing changed yet.');
        await refreshApprovals();
        $$('.nav-item').find(n => n.dataset.view === 'approvals').click();
      } else {
        toast('Project updated.');
        await refreshProjects();
      }
    } catch (err) { toast(err.message); }
  });

  // ---- Reminders ----
  async function refreshReminders() {
    const d = await api('/api/reminders');
    $('#reminder-list').innerHTML = (d.reminders || []).length ? d.reminders.map(r => `
      <div class="item"><div class="item-main">
        <div class="item-title">${esc(r.text)}</div>
        <div class="item-meta">${esc(r.due_lagos)} · ${esc(r.state)}</div>
      </div><div class="item-actions"><button class="btn small danger" data-del-rem="${esc(r.id)}">Delete</button></div></div>`).join('') : '<div class="empty">No pending reminders.</div>';
  }
  $('#reminder-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const d = await api('/api/reminders', { method: 'POST', body: { text: $('#reminder-text').value, time: $('#reminder-time').value } });
      const p = d.preview;
      const box = $('#reminder-preview');
      box.innerHTML = `<div><strong>Confirm this Lagos time, Sir:</strong> ${esc(p.target || p.lagos_time)}<br>${esc(p.content)}</div>
        <div class="form-row" style="margin-top:10px"><button class="btn danger small" id="cancel-rem">Cancel</button><button class="btn primary small" id="confirm-rem">Approve & save</button></div>`;
      box.classList.remove('hidden');
      const decide = async (approve) => {
        try {
          const result = await api(`/api/approvals/${d.approval_id}/decision`, { method: 'POST', body: { approve } });
          box.classList.add('hidden');
          $('#reminder-text').value = $('#reminder-time').value = '';
          toast(result.cancelled ? 'Reminder cancelled. Nothing was saved.' : (result.result?.ok ? 'Reminder saved.' : 'Reminder failed: ' + (result.result?.error || 'unknown error')));
          await refreshReminders();
          await refreshApprovals();
        } catch (err) { toast(err.message); }
      };
      $('#confirm-rem').onclick = () => decide(true);
      $('#cancel-rem').onclick = () => decide(false);
      $('#cancel-rem').focus();
    } catch (err) { toast(err.message); }
  });
  $('#reminder-list').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-del-rem]');
    if (!btn) return;
    if (!confirm('Delete this reminder, Sir?')) return;
    try {
      const result = await api('/api/reminders/' + btn.dataset.delRem, { method: 'DELETE' });
      if (result.approval_required) {
        toast('Review the reminder deletion in Approvals. Nothing was deleted yet.');
        await refreshApprovals();
        $$('.nav-item').find(n => n.dataset.view === 'approvals').click();
      } else {
        toast('Reminder deleted.');
        await refreshReminders();
      }
    } catch (err) { toast(err.message); }
  });

  // ---- Approvals ----
  async function refreshApprovals() {
    try {
      const d = await api('/api/approvals');
      const rows = d.approvals || [];
      $('#badge-approvals').textContent = rows.length || '';
      setApprovalBanner(rows.length ? rows[0].preview : null);
      $('#approval-list').innerHTML = rows.length ? rows.map(a => {
        const p = a.preview || {};
        return `<div class="item"><div class="item-main">
          <div class="item-title"><span class="tag warn">${esc(p.action || a.tool)}</span>${esc(p.target || '')}</div>
          <pre>${esc(p.content || '')}</pre>
          ${p.note ? `<div class="item-meta">${esc(p.note)}</div>` : ''}
          <div class="item-meta">Requested ${timeShort(a.created_at)} · ${p.lagos_time ? esc(p.lagos_time) : ''}</div>
        </div><div class="item-actions">
          <button class="btn danger small default-cancel" data-appr="${esc(a.id)}" data-approve="0">Cancel</button>
          <button class="btn primary small" data-appr="${esc(a.id)}" data-approve="1">Approve</button>
        </div></div>`;
      }).join('') : '<div class="empty">Nothing awaiting approval.</div>';
    } catch {}
  }
  $('#approval-list').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-appr]');
    if (!btn) return;
    const approve = btn.dataset.approve === '1';
    if (approve && !confirm('Approve this action, Sir?')) return;
    try {
      const d = await api(`/api/approvals/${btn.dataset.appr}/decision`, { method: 'POST', body: { approve } });
      toast(d.cancelled ? 'Cancelled. Nothing changed.' : (d.result?.ok ? 'Action completed.' : 'Action failed: ' + (d.result?.error || 'unknown error')));
      await refreshApprovals(); await refreshAll();
    } catch (err) { toast(err.message); }
  });

  // ---- Log ----
  async function refreshLog() {
    const d = await api('/api/log?limit=80');
    $('#log-list').innerHTML = (d.entries || []).length ? d.entries.map(l => `
      <div class="item"><div class="item-main">
        <div class="item-title"><span class="tag ${l.approved ? '' : 'warn'}">${esc(l.tool)}</span>${l.approved ? 'Approved' : 'Read / gated'}</div>
        <div class="item-meta">Input: ${esc(l.input).slice(0, 180)}</div>
        <div class="item-meta">Result: ${esc(l.result).slice(0, 240)}</div>
        <div class="item-meta">${timeShort(l.created_at)}</div>
      </div></div>`).join('') : '<div class="empty">No tool calls recorded yet.</div>';
  }

  async function pollNotifications() {
    try {
      const params = new URLSearchParams();
      if (since) params.set('since', since);
      if (lastNotificationId) params.set('last_id', lastNotificationId);
      const query = params.toString();
      const d = await api('/api/notifications' + (query ? '?' + query : ''));
      // The API orders equal timestamps by insertion sequence. Do not re-sort
      // them by random IDs, which could reverse the cursor order.
      const notifications = d.notifications || [];
      notifications.forEach(n => toast(n.message));
      if (notifications.length) {
        const latest = notifications[notifications.length - 1];
        since = latest.created_at;
        lastNotificationId = latest.id;
      }
      if (notifications.length) await refreshApprovals();
    } catch {}
  }

  $('#export-btn').addEventListener('click', async () => {
    try {
      const d = await api('/api/export');
      const blob = new Blob([JSON.stringify(d, null, 2)], { type: 'application/json' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'jarvis-export-' + new Date().toISOString().slice(0, 10) + '.json';
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (err) { toast(err.message); }
  });
  $('#wipe-btn').addEventListener('click', async () => {
    try {
      await api('/api/data', { method: 'DELETE', body: { phrase: $('#wipe-phrase').value } });
      $('#wipe-phrase').value = '';
      toast('All JARVIS data deleted.');
      await Promise.all([loadMessages(), refreshAll()]);
    } catch (err) { toast(err.message); }
  });

  async function refreshAll() {
    await Promise.all([refreshMemories(), refreshProjects(), refreshReminders(), refreshApprovals(), refreshLog()]);
  }

  // ---- Boot ----
  (async () => {
    try {
      const s = await fetch('/api/status').then(r => r.json());
      if (token) {
        const check = await fetch('/api/auth', { headers: { 'X-Jarvis-Token': token } });
        if (check.ok) return enter();
        token = ''; sessionStorage.removeItem('jarvis_token');
      }
      if (s.local_bootstrap) $('#gate-bootstrap').classList.remove('hidden');
      showGate('');
    } catch { showGate('Cannot reach JARVIS backend.'); }
  })();
})();
