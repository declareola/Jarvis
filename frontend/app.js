/* JARVIS frontend: plain JS, no build step, no external dependencies. */
(() => {
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  let token = sessionStorage.getItem('jarvis_token') || '';
  let status = null;
  let since = '';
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
      const d = await api('/api/bootstrap');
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
    refreshOmega(); startOmegaClock();
    try { if (localStorage.getItem('jarvis_wake') === '1') startWakeWord(true); } catch {}
    flushPendingChat();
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
    const integ = status.integrations || {};
    const voice = status.voice || {};
    $('#settings-status').innerHTML = Object.entries({
      'Mode': status.mode, 'Model': status.model, 'Provider': status.provider,
      'Web search': status.search_configured ? 'Configured' : 'Not configured',
      'Calendar': integ.calendar ? `Configured (${status.calendar_source || ''})` : 'Not configured',
      'Email read': integ.email_read ? 'Configured' : 'Not configured',
      'Email send': integ.email_send ? `Configured (${status.email_provider || ''})` : 'Not configured',
      'Voice': `Browser speech on · Server transcription ${voice.server_transcription ? 'installed' : 'not installed'} · Piper ${voice.server_speech ? 'configured' : 'not configured'} · Wake word ${voice.wakeword && voice.wakeword.available ? 'ready' : 'browser only'}`,
      'MCP servers': (status.mcp_servers || []).length ? status.mcp_servers.join(', ') : 'None configured',
      'Home Assistant': status.home_assistant_configured ? 'Configured' : 'Not configured',
      'Browser automation': status.browser ? (status.browser.available ? 'Ready' : status.browser.detail) : 'Unknown',
      'Mission Control': status.mission_control ? `${status.mission_control.tasks?.open || 0} open task(s), ${status.mission_control.missions?.active || 0} active mission(s), ${status.mission_control.assets?.total || 0} equipment asset(s)` : 'Unknown',
      'Breaking news': status.news ? (status.news.configured ? `${status.news.feeds} feed(s), every ${status.news.poll_every_minutes} min` : 'Off (set JARVIS_NEWS_ENABLED=1)') : 'Unknown',
      'Access': status.access ? `PWA ${status.access.pwa ? 'ready' : 'no'} · offline queue ${status.access.offline_chat_queue ? 'on' : 'off'} · web cron ${status.access.cron_tick ? 'on' : 'off (local loop runs chores)'}` : 'Unknown',
      'Document index': status.documents ? `${status.documents.files} file(s), ${status.documents.chunks} chunk(s)` : 'Unknown',
      'Embedding model': status.embed_model || '—',
      'Daily briefing time': status.briefing_time || '07:00',
      'Approved folders': (status.approved_dirs || []).join(', ') || 'None',
      'Lagos time': status.time_lagos,
    }).map(([k, v]) => `<div class="k">${esc(k)}</div><div>${esc(v)}</div>`).join('');
  }

  // ---- Interface layout (Sir-arranged; server-stored, survives refresh/logout) ----
  let appliedLayoutJson = '';
  async function applyUiLayout() {
    try {
      const layout = await api('/api/ui/layout');
      const key = JSON.stringify(layout);
      if (key === appliedLayoutJson) return;
      appliedLayoutJson = key;
      const nav = $('#nav');
      if (nav && Array.isArray(layout.tab_order)) {
        const byView = {};
        $$('.nav-item').forEach(b => { byView[b.dataset.view] = b; });
        layout.tab_order.forEach(v => { if (byView[v]) nav.appendChild(byView[v]); });
      }
      const hidden = new Set(layout.hidden_tabs || []);
      $$('.nav-item').forEach(b => { b.style.display = hidden.has(b.dataset.view) ? 'none' : ''; });
      document.body.classList.toggle('focus-mode', !!layout.focus_mode);
      const status = $('#layout-status');
      if (status) status.textContent = `Tabs: ${(layout.tab_order || []).filter(v => !hidden.has(v)).join(' · ') || 'default'}${layout.focus_mode ? ' · focus mode on' : ''}`;
      const activeBtn = $('.nav-item.active');
      if (activeBtn && hidden.has(activeBtn.dataset.view)) {
        const fallback = $$('.nav-item').find(b => !hidden.has(b.dataset.view) && b.dataset.view !== 'settings')
          || $$('.nav-item').find(b => !hidden.has(b.dataset.view));
        if (fallback) fallback.click();
      }
    } catch { /* layout must never break the app */ }
  }
  document.addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-layout-preset]');
    if (!btn) return;
    try {
      await api('/api/ui/layout', { method: 'PUT', body: { preset: btn.dataset.layoutPreset } });
      appliedLayoutJson = '';
      await applyUiLayout();
      toast('Interface layout updated, Sir.');
    } catch { toast('Could not update layout right now.'); }
  });
  applyUiLayout();
  setInterval(applyUiLayout, 30000);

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
    if (btn.dataset.view === 'briefing') refreshBriefing();
    if (btn.dataset.view === 'email') { refreshDrafts(); }
    if (btn.dataset.view === 'files') refreshFiles();
    if (btn.dataset.view === 'projects') refreshDecisions();
    if (btn.dataset.view === 'settings') { refreshBackups(); refreshMcp(); }
    if (btn.dataset.view === 'mission') refreshMissionControl();
    if (btn.dataset.view === 'wealth') refreshWealth();
    if (btn.dataset.view === 'omega') refreshOmega();
  });

  // ---- Chat ----
  function appendMessage(role, content) {
    const wrap = document.createElement('div');
    wrap.className = `msg ${role}`;
    wrap.innerHTML = `<div class="who">${role === 'user' ? 'Sir' : 'JARVIS'}</div><div class="bubble"></div>`;
    wrap.querySelector('.bubble').textContent = content;
    if (role === 'assistant') {
      const fb = document.createElement('div');
      fb.className = 'feedback-row';
      fb.innerHTML = '<button type="button" class="btn small ghost" data-fb="1">Helpful</button><button type="button" class="btn small ghost" data-fb="-1">Not helpful</button>';
      fb.addEventListener('click', async (e) => {
        const btn = e.target.closest('button');
        if (!btn || btn.disabled) return;
        try {
          await api('/api/feedback', { method: 'POST', body: { message_id: '', rating: Number(btn.dataset.fb), note: '' } });
          fb.innerHTML = '';
          const done = document.createElement('span');
          done.className = 'muted';
          done.textContent = btn.dataset.fb === '1' ? 'Thanks — noted as helpful.' : 'Thanks — JARVIS will review this pattern.';
          fb.appendChild(done);
        } catch (err) { toast('Could not save feedback: ' + err.message); }
      });
      wrap.appendChild(fb);
    }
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
  // ---- Offline send queue: messages composed without a connection are saved
  // on this device and delivered automatically when the connection returns.
  const QUEUE_KEY = 'jarvis_pending_chat';
  function loadPendingChat() { try { return JSON.parse(localStorage.getItem(QUEUE_KEY) || '[]'); } catch { return []; } }
  function savePendingChat(items) { try { localStorage.setItem(QUEUE_KEY, JSON.stringify(items)); } catch {} }
  function queuePendingChat(message) {
    const items = loadPendingChat();
    items.push({ message, queued_at: new Date().toISOString() });
    savePendingChat(items);
    updateConnPill();
  }
  let flushingChat = false;
  async function flushPendingChat() {
    if (flushingChat || !navigator.onLine) return;
    flushingChat = true;
    try {
      while (loadPendingChat().length && navigator.onLine) {
        const [first] = loadPendingChat();
        const ok = await deliverChatMessage(first.message, true);
        if (!ok) break; // still offline/unreachable: keep the queue intact
        savePendingChat(loadPendingChat().slice(1));
      }
    } finally { flushingChat = false; updateConnPill(); }
  }
  function updateConnPill() {
    const pill = $('#conn-pill'); const text = $('#conn-text');
    if (!pill || !text) return;
    const queued = loadPendingChat().length;
    const online = navigator.onLine;
    pill.classList.toggle('offline', !online);
    text.textContent = online ? (queued ? `Online · ${queued} queued` : 'Online') : (queued ? `Offline · ${queued} queued` : 'Offline');
  }

  $('#chat-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const input = $('#chat-input');
    const message = input.value.trim();
    if (!message) return;
    input.value = ''; input.style.height = 'auto';
    if (!navigator.onLine) {
      queuePendingChat(message);
      appendChip('Offline — message saved on this device. It will send automatically when you reconnect.', true);
      input.focus();
      return;
    }
    await deliverChatMessage(message, true);
  });

  async function deliverChatMessage(message, echoUser) {
    $('#send-btn').disabled = true;
    const userWrap = echoUser ? appendMessage('user', message) : null;
    const reply = appendMessage('assistant', '');
    let delivered = false;
    let replyText = '';
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    try {
      const res = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'text/event-stream', 'X-Jarvis-Token': token },
        body: JSON.stringify({ message, session_id: 'default', full_charter: $('#full-charter').checked, specialist: $('#specialist-select') ? $('#specialist-select').value : 'general' }),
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
            replyText += ev.text;
            $('#chat-messages').scrollTop = $('#chat-messages').scrollHeight;
          } else if (ev.type === 'tool') {
            // A model can emit a short preamble before requesting a tool. The
            // final assistant message is the persisted outcome, so replace that
            // preamble rather than leaving two contradictory replies on screen.
            if (!reply.dataset.toolSeen) {
              reply.querySelector('.bubble').textContent = '';
              reply.dataset.toolSeen = '1';
            }
            appendChip(`${ev.ok ? '✓' : '✕'} ${ev.name}${ev.error ? ' — ' + ev.error.slice(0, 110) : ''}`, !ev.ok);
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
            const spokenReply = replyText || reply.querySelector('.bubble').textContent;
            if (typeof conversation !== 'undefined' && conversation.active) {
              // Voice conversation: always speak the reply, then re-open the
              // mic for Sir's follow-up (unless he has switched wake off).
              noteAssistantReply(spokenReply);
              speakReply(spokenReply);
              scheduleFollowupListen();
            } else if ($('#read-aloud') && $('#read-aloud').checked) {
              speakText(spokenReply);
            }
          }
        }
      }
      delivered = true;
    } catch (err) {
      const networkError = err instanceof TypeError || /failed to fetch|network error|load failed/i.test(err.message || '');
      if (networkError) {
        if (userWrap) userWrap.remove();
        reply.remove();
        queuePendingChat(message);
        appendChip('Connection lost — message saved on this device and will send automatically when you reconnect.', true);
      } else {
        appendWarning('Connection error: ' + err.message);
      }
    } finally {
      $('#send-btn').disabled = false;
      $('#chat-input').focus();
    }
    return delivered;
  }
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
      const stale = (now - new Date(p.updated_at).getTime()) / 86400000 > 14;
      return `<div class="item"><div class="item-main">
        <div class="item-title">${esc(p.name)} <span class="tag ${stale ? 'warn' : ''}">${esc(p.status)}</span>${stale ? '<span class="tag warn">check before relying</span>' : ''}</div>
        <div>${esc(p.objective || 'No objective recorded')}</div>
        <div class="item-meta">Next action: ${esc(p.next_action || 'none')} · Updated ${timeShort(p.updated_at)}</div>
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
    try { await api('/api/reminders/' + btn.dataset.delRem, { method: 'DELETE' }); toast('Reminder deleted.'); await refreshReminders(); }
    catch (err) { toast(err.message); }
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
      const d = await api('/api/notifications' + (since ? '?since=' + encodeURIComponent(since) : ''));
      const notifications = [...(d.notifications || [])].sort((a, b) => a.created_at.localeCompare(b.created_at));
      notifications.forEach(n => toast(n.message));
      if (notifications.length) since = notifications[notifications.length - 1].created_at;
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
    await Promise.all([refreshMemories(), refreshProjects(), refreshReminders(), refreshApprovals(), refreshLog(), refreshPriorities(), refreshDecisions(), refreshDrafts(), refreshBackups()]);
    if ($('#view-briefing').classList.contains('active')) await refreshBriefing();
  }

  // ---- Voice: push-to-talk, wake word, read-aloud ----
  function voiceStatus(msg) {
    const el = $('#voice-status');
    if (el) {
      el.textContent = msg || '';
      el.classList.toggle('hidden', !msg);
    }
    const omegaEl = $('#omega-voice-status');
    if (omegaEl) {
      omegaEl.textContent = msg || '';
      omegaEl.classList.toggle('hidden', !msg);
    }
  }
  // Emotive speech filter (Stark detail): machine notation becomes spoken
  // language — percentages, currency, arrows and status tokens read naturally.
  function emotiveFilter(text) {
    return String(text || '')
      .replace(/->/g, ',')
      .replace(/≥/g, ' at least ')
      .replace(/≤/g, ' at most ')
      .replace(/\bOK\b/g, 'all right')
      .replace(/\d+(\.\d+)?%/g, (m) => `${parseFloat(m)} percent`)
      .replace(/₦/g, 'naira ')
      .replace(/&gt;/g, ' greater than ')
      .replace(/&lt;/g, ' less than ')
      .replace(/&amp;/g, ' and ');
  }

  function speakText(text) {
    const clean = String(text || '').trim().replace(/\s+/g, ' ');
    if (!clean) return;
    const filtered = emotiveFilter(clean);
    if ('speechSynthesis' in window) {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(filtered.slice(0, 4000));
      utter.lang = 'en-NG';
      window.speechSynthesis.speak(utter);
      return;
    }
    // Server Piper fallback (only when configured on the JARVIS machine).
    fetch('/api/voice/speak', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Jarvis-Token': token },
      body: JSON.stringify({ text: filtered.slice(0, 4000) }),
    }).then(async (res) => {
      if (!res.ok) throw new Error('unavailable');
      const blob = await res.blob();
      const audio = new Audio(URL.createObjectURL(blob));
      audio.play().catch(() => {});
    }).catch(() => toast('Read-aloud is not available in this browser and Piper is not configured.'));
  }
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let pttRecognition = null;
  let pttActive = false;
  let mediaRecorder = null;
  let mediaChunks = [];
  let mediaStream = null;

  async function submitVoiceText(text) {
    const clean = String(text || '').trim();
    if (!clean) { voiceStatus('No speech was heard.'); return; }
    // Voice commands land in chat so Sir sees the exchange, even when spoken
    // from the OMEGA dashboard.
    const omegaView = $('#view-omega');
    if (omegaView && omegaView.classList.contains('active')) omegaSwitchView('chat');
    const input = $('#chat-input');
    input.value = clean;
    voiceStatus(`Heard: “${clean}”`);
    $('#chat-form').requestSubmit();
  }

  function stopPushToTalk() {
    pttActive = false;
    $('#mic-btn').classList.remove('active');
    $('#mic-btn').textContent = 'Voice input';
    const omegaMic = $('#omega-mic-btn');
    if (omegaMic) omegaMic.classList.remove('active');
    resumeWakeLoop();
    if (pttRecognition) { try { pttRecognition.stop(); } catch {} pttRecognition = null; }
    if (mediaRecorder && mediaRecorder.state !== 'inactive') { try { mediaRecorder.stop(); } catch {} }
    if (mediaStream) { mediaStream.getTracks().forEach(t => t.stop()); mediaStream = null; }
  }

  async function togglePushToTalk() {
    if (pttActive) { stopPushToTalk(); return; }
    if (SR) {
      pauseWakeLoop();
      pttActive = true;
      $('#mic-btn').classList.add('active');
      $('#mic-btn').textContent = 'Listening…';
      const omegaMic = $('#omega-mic-btn');
      if (omegaMic) omegaMic.classList.add('active');
      voiceStatus('Listening. Speak now, then tap Voice input again to stop.');
      const rec = new SR();
      pttRecognition = rec;
      rec.lang = 'en-NG';
      rec.interimResults = true;
      rec.continuous = false;
      let finalText = '';
      rec.onresult = (e) => {
        let interim = '';
        for (const result of e.results) {
          if (result.isFinal) finalText += result[0].transcript;
          else interim += result[0].transcript;
        }
        if (interim) voiceStatus('Hearing: ' + interim);
      };
      rec.onerror = (e) => { voiceStatus('Voice input stopped (' + e.error + '). You can type instead.'); stopPushToTalk(); };
      rec.onend = () => {
        const wasActive = pttActive;
        stopPushToTalk();
        if (wasActive && finalText.trim()) submitVoiceText(finalText);
      };
      try { rec.start(); } catch { stopPushToTalk(); }
      return;
    }
    // Fallback: record and send to the server transcriber (faster-whisper).
    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      toast('Microphone access was refused. Type your message instead.');
      return;
    }
    pauseWakeLoop();
    pttActive = true;
    mediaChunks = [];
    $('#mic-btn').classList.add('active');
    $('#mic-btn').textContent = 'Recording…';
    const omegaMic = $('#omega-mic-btn');
    if (omegaMic) omegaMic.classList.add('active');
    voiceStatus('Recording. Tap Voice input again when finished.');
    mediaRecorder = new MediaRecorder(mediaStream);
    mediaRecorder.ondataavailable = (e) => { if (e.data.size) mediaChunks.push(e.data); };
    mediaRecorder.onstop = async () => {
      const wasActive = pttActive;
      stopPushToTalk();
      if (!wasActive || !mediaChunks.length) return;
      const blob = new Blob(mediaChunks, { type: mediaRecorder.mimeType || 'audio/webm' });
      const form = new FormData();
      form.append('audio', blob, 'jarvis-voice.webm');
      voiceStatus('Transcribing…');
      try {
        const res = await fetch('/api/voice/transcribe', { method: 'POST', headers: { 'X-Jarvis-Token': token }, body: form });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || 'Transcription failed');
        submitVoiceText(data.text);
      } catch (err) { voiceStatus(err.message); }
    };
    mediaRecorder.start();
  }
  $('#mic-btn').addEventListener('click', togglePushToTalk);

  // Voice activation: say "Hey JARVIS" (or "OK JARVIS") → JARVIS greets,
  // listens for the command, executes it in chat, then resumes listening.
  let wakeOn = false;
  let wakeRecognition = null;
  let commandRecognition = null;
  let commandTimer = null;
  let wakePausedByPtt = false;

  function setWakeUi() {
    const chatBtn = $('#wake-btn');
    if (chatBtn) {
      chatBtn.classList.toggle('on', wakeOn);
      chatBtn.textContent = wakeOn ? 'Wake word: On' : 'Wake word: Off';
    }
    const omegaBtn = $('#omega-wake-btn');
    if (omegaBtn) {
      omegaBtn.classList.toggle('on', wakeOn);
      omegaBtn.textContent = wakeOn ? 'Wake: On' : 'Wake: Off';
    }
    const view = $('#view-omega');
    if (view) view.classList.toggle('wake-listening', wakeOn);
  }

  function speakGreeting() {
    try {
      if (!('speechSynthesis' in window)) return;
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance('At your service, Sir.');
      utter.lang = 'en-NG';
      utter.rate = 1.02;
      window.speechSynthesis.speak(utter);
    } catch { /* greeting is a courtesy; activation never depends on it */ }
  }

  function flashActivated() {
    const view = $('#view-omega');
    if (!view) return;
    view.classList.add('jarvis-activated');
    setTimeout(() => view.classList.remove('jarvis-activated'), 2200);
  }

  function stopWakeWord(silent = false) {
    wakeOn = false;
    wakePausedByPtt = false;
    if (typeof conversation !== 'undefined') {
      conversation.active = false;
      conversation.awaitingFollowup = false;
    }
    try { localStorage.setItem('jarvis_wake', '0'); } catch {}
    if (commandTimer) { clearTimeout(commandTimer); commandTimer = null; }
    if (commandRecognition) { try { commandRecognition.abort(); } catch {} commandRecognition = null; }
    if (wakeRecognition) { try { wakeRecognition.abort(); } catch {} wakeRecognition = null; }
    setWakeUi();
    if (!silent) voiceStatus('Wake word off. Tap Wake to listen for “Hey JARVIS” again.');
  }

  function pauseWakeLoop() {
    if (!wakeOn) return;
    wakePausedByPtt = true;
    if (wakeRecognition) { try { wakeRecognition.abort(); } catch {} wakeRecognition = null; }
  }

  function resumeWakeLoop() {
    if (!wakeOn || pttActive || commandRecognition) return;
    if (typeof conversation !== 'undefined' && conversation.awaitingFollowup) return;
    wakePausedByPtt = false;
    startWakeLoop();
  }

  function finishCommand(text) {
    if (commandTimer) { clearTimeout(commandTimer); commandTimer = null; }
    if (commandRecognition) { try { commandRecognition.abort(); } catch {} commandRecognition = null; }
    const view = $('#view-omega');
    if (view) view.classList.remove('command-listening');
    if (text && text.trim()) {
      handleVoiceTurn(text.trim());
      voiceStatus(`Heard: “${text.trim()}”`);
    } else if (wakeOn) {
      voiceStatus('No command heard. Still listening for “Hey JARVIS”.');
    }
    // Resume wake listening after a short beat so the greeting/TTS tail and
    // JARVIS's own reply are not mistaken for a wake phrase.
    setTimeout(resumeWakeLoop, 1200);
  }

  function listenForCommand() {
    if (!SR) { finishCommand(''); return; }
    const view = $('#view-omega');
    if (view) view.classList.add('command-listening');
    const rec = new SR();
    commandRecognition = rec;
    rec.lang = 'en-NG';
    rec.interimResults = true;
    rec.continuous = false;
    let finalText = '';
    rec.onresult = (e) => {
      let interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        if (e.results[i].isFinal) finalText += e.results[i][0].transcript;
        else interim += e.results[i][0].transcript;
      }
      if (interim) voiceStatus('Hearing: ' + interim);
      if (finalText.trim()) finishCommand(finalText);
    };
    rec.onerror = (e) => {
      if (e.error === 'not-allowed') { toast('Microphone permission refused.'); stopWakeWord(); return; }
      finishCommand(finalText);
    };
    rec.onend = () => { if (commandRecognition === rec) finishCommand(finalText); };
    commandTimer = setTimeout(() => finishCommand(finalText), 9000);
    try { rec.start(); } catch { finishCommand(finalText); }
  }

  // ---- Multi-turn voice conversation (Stark-style continuity) ----
  // After a wake activation, JARVIS stays in conversation: follow-ups like
  // "and tomorrow?" or "what about the other one?" resolve against the last
  // exchange, and the mic re-opens briefly after each spoken reply. Sir ends
  // it by saying "stop" / "that's all", by silence, or by turning wake off.
  // Typed chat is untouched; every consequential command still passes the
  // normal approval gates inside the chat pipeline.
  const conversation = {
    active: false,
    awaitingFollowup: false,
    lastUser: '',
    lastAssistant: '',
  };

  function classifyUtterance(text) {
    const t = String(text || '').trim().toLowerCase().replace(/^jarvis[, ]+/, '');
    const words = t.split(/\s+/).filter(Boolean);
    if (/^(stop|never mind|that's all|that is all|no thanks|goodbye|bye)\b/.test(t)) return 'end';
    if (/^(hi+|hello|hey|good (morning|afternoon|evening)|how are you|how's it going)/.test(t) && words.length <= 6) return 'greeting';
    if (/^(yes|yeah|yep|ok|okay|sure|go ahead|please do|correct|absolutely|of course)\b/.test(t) && words.length <= 5) return 'ack';
    if (/^(and|then|what about|how about)\b/.test(t)) return 'followup';
    if (/\b(i meant|not that|the other one|that one|it|them|those|this)\b/.test(t) && words.length <= 9) return 'followup';
    if (/^(how|what|when|where|who|why|can|could|would|should|do|does|is|are|will|give me|show me|tell me)\b/.test(t)) {
      return conversation.active ? 'followup' : 'question';
    }
    return 'command';
  }

  function speakReply(text) {
    // Voice conversation replies are always spoken (that is the point of the
    // mode); typed chat keeps the read-aloud checkbox behaviour.
    speakText(text);
  }

  function handleVoiceTurn(rawText) {
    const text = String(rawText || '').trim().replace(/^jarvis[, ]+/i, '');
    if (!text) return;
    const intent = classifyUtterance(text);
    if (intent === 'end') {
      endConversation('Very well, Sir. Standing by.');
      return;
    }
    if (intent === 'greeting' && !conversation.active) {
      conversation.active = true;
      conversation.lastUser = text;
      const hour = new Date().getHours();
      const part = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
      const greeting = `${part}, Sir. Always a pleasure. What can I do for you?`;
      conversation.lastAssistant = greeting;
      speakReply(greeting);
      voiceStatus('In conversation. Speak freely — say “stop” to end.');
      scheduleFollowupListen();
      return;
    }
    if (intent === 'ack' && conversation.active && words_short(text)) {
      speakReply('Very good, Sir.');
      scheduleFollowupListen();
      return;
    }
    // Follow-ups and questions travel into chat with their antecedent attached
    // so elliptical speech ("and tomorrow?") resolves correctly.
    let payload = text;
    if (intent === 'followup' && conversation.lastUser) {
      payload = `(following up on my last voice message: “${conversation.lastUser}”) ${text}`;
    }
    conversation.active = true;
    conversation.lastUser = text;
    submitVoiceText(payload);
  }

  function words_short(text) {
    return String(text || '').trim().split(/\s+/).filter(Boolean).length <= 5;
  }

  function noteAssistantReply(text) {
    conversation.lastAssistant = String(text || '').slice(0, 400);
  }

  function endConversation(spokenLine) {
    conversation.active = false;
    conversation.awaitingFollowup = false;
    if (spokenLine) speakReply(spokenLine);
    voiceStatus('Standing by, Sir. Say “Hey JARVIS” when you need me.');
    setTimeout(resumeWakeLoop, 900);
  }

  function scheduleFollowupListen() {
    if (!conversation.active) return;
    conversation.awaitingFollowup = true;
    const reply = conversation.lastAssistant || '';
    // Estimate spoken duration (~15 chars/sec) so the mic opens just after
    // JARVIS finishes talking, never over its own voice.
    const waitMs = Math.min(20000, 900 + (reply.length / 15) * 1000);
    setTimeout(() => {
      if (conversation.active && wakeOn && !pttActive) listenForFollowup();
    }, waitMs);
  }

  function listenForFollowup() {
    if (!SR) { endConversation(''); return; }
    const view = $('#view-omega');
    if (view) view.classList.add('command-listening');
    voiceStatus('Listening for your reply, Sir. Say “stop” to end the conversation.');
    const rec = new SR();
    commandRecognition = rec;
    rec.lang = 'en-NG';
    rec.interimResults = true;
    rec.continuous = false;
    let finalText = '';
    let heard = false;
    rec.onresult = (e) => {
      let interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        if (e.results[i].isFinal) { finalText += e.results[i][0].transcript; heard = true; }
        else interim += e.results[i][0].transcript;
      }
      if (interim) voiceStatus('Hearing: ' + interim);
    };
    rec.onerror = (e) => {
      if (e.error === 'not-allowed') { toast('Microphone permission refused.'); stopWakeWord(); return; }
      settleFollowup(heard ? finalText : '');
    };
    rec.onend = () => { if (commandRecognition === rec) settleFollowup(heard ? finalText : ''); };
    try { rec.start(); } catch { settleFollowup(''); }
  }

  function settleFollowup(text) {
    if (commandRecognition) { try { commandRecognition.abort(); } catch {} commandRecognition = null; }
    const view = $('#view-omega');
    if (view) view.classList.remove('command-listening');
    conversation.awaitingFollowup = false;
    const clean = String(text || '').trim();
    if (clean) {
      handleVoiceTurn(clean);
    } else {
      // Silence ends the conversation politely and returns to wake-word watch.
      endConversation('');
    }
  }

  function activateJarvis(sameUtteranceCommand) {
    // Stop the wake loop while activated so we never hear ourselves.
    if (wakeRecognition) { try { wakeRecognition.abort(); } catch {} wakeRecognition = null; }
    flashActivated();
    speakGreeting();
    if (sameUtteranceCommand) {
      voiceStatus(`Heard: “${sameUtteranceCommand}”`);
      handleVoiceTurn(sameUtteranceCommand);
      setTimeout(resumeWakeLoop, 1500);
      return;
    }
    voiceStatus('At your service, Sir. Speak your command…');
    listenForCommand();
  }

  function startWakeLoop() {
    const rec = new SR();
    wakeRecognition = rec;
    rec.lang = 'en-NG';
    rec.interimResults = true;
    rec.continuous = true;
    rec.onresult = (e) => {
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const result = e.results[i];
        const transcript = result[0].transcript;
        const match = transcript.toLowerCase().match(/\bjarvis\b/);
        if (!match) continue;
        const after = transcript.slice(match.index + match[0].length).trim();
        if (result.isFinal && after) { activateJarvis(after); return; }
        if (!result.isFinal) { activateJarvis(''); return; }
        // Bare final "Hey JARVIS" with nothing after it: activate and listen.
        activateJarvis('');
        return;
      }
    };
    rec.onerror = (e) => {
      if (e.error === 'not-allowed') {
        toast('Microphone permission refused for wake word. Allow microphone access, then toggle Wake again.');
        stopWakeWord();
      }
    };
    rec.onend = () => {
      if (wakeOn && wakeRecognition === rec && !pttActive && !commandRecognition) {
        try { rec.start(); } catch {}
      }
    };
    try { rec.start(); } catch {
      voiceStatus('Wake word could not start here. Use the mic button, or tap Wake again.');
    }
  }

  function startWakeWord(auto = false) {
    if (!SR) {
      if (!auto) toast('Wake word needs the Web Speech API (Chrome or Edge). Server wake word (openWakeWord) can be enabled with the download_wake_models tool.');
      return;
    }
    wakeOn = true;
    try { localStorage.setItem('jarvis_wake', '1'); } catch {}
    setWakeUi();
    voiceStatus('Listening for “Hey JARVIS”… then speak your command.');
    startWakeLoop();
  }
  $('#wake-btn').addEventListener('click', () => (wakeOn ? stopWakeWord() : startWakeWord()));
  const omegaWakeBtn = $('#omega-wake-btn');
  if (omegaWakeBtn) omegaWakeBtn.addEventListener('click', () => (wakeOn ? stopWakeWord() : startWakeWord()));
  const omegaMicBtn = $('#omega-mic-btn');
  if (omegaMicBtn) omegaMicBtn.addEventListener('click', togglePushToTalk);

  // ---- Priorities ----
  async function refreshPriorities() {
    try {
      const d = await api('/api/priorities');
      const rows = d.priorities || [];
      $('#priority-list').innerHTML = rows.length ? rows.map(p => `
        <div class="item"><div class="item-main">
          <div class="item-title">${esc((['1st','2nd','3rd'][p.position - 1] || (p.position + '.')))} — ${esc(p.title)}${p.project_name ? ` <span class="tag">${esc(p.project_name)}</span>` : ''}</div>
          <div class="item-meta">Updated ${timeShort(p.updated_at)}</div>
        </div><div class="item-actions"><button class="btn small danger" data-del-prio="${esc(p.id)}">Clear</button></div></div>`).join('')
        : '<div class="empty">No priorities set yet. Add Sir’s top three above.</div>';
    } catch {}
  }
  $('#priority-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const title = $('#priority-title').value.trim();
    const projectName = $('#priority-project').value.trim();
    try {
      let projectId = '';
      if (projectName) {
        const found = await api('/api/projects?q=' + encodeURIComponent(projectName));
        const match = (found.projects || []).find(p => p.name.toLowerCase() === projectName.toLowerCase()) || (found.projects || [])[0];
        if (!match) { toast('No project with that name was found. Create it in Projects first, or leave the field blank.'); return; }
        projectId = match.id;
      }
      await api('/api/priorities', { method: 'POST', body: { position: Number($('#priority-position').value), title, project_id: projectId } });
      $('#priority-title').value = ''; $('#priority-project').value = '';
      toast('Priority saved, Sir.');
      await refreshPriorities();
      await refreshBriefing();
    } catch (err) { toast(err.message); }
  });
  $('#priority-list').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-del-prio]');
    if (!btn) return;
    try { await api('/api/priorities/' + btn.dataset.delPrio, { method: 'DELETE' }); await refreshPriorities(); await refreshBriefing(); }
    catch (err) { toast(err.message); }
  });

  // ---- Daily briefing ----
  function briefingList(items, render) {
    return items && items.length ? '<ul>' + items.map(render).join('') + '</ul>' : '<div class="muted">Nothing here.</div>';
  }
  async function refreshBriefing() {
    const body = $('#briefing-body');
    if (!body) return;
    try {
      const d = await api('/api/briefing?days=7');
      const b = d.briefing || {};
      const cal = b.calendar || {};
      const mail = b.email || {};
      const prios = (b.priorities || []).map(p => `<li><strong>${esc(p.title)}</strong>${p.project_name ? ' — ' + esc(p.project_name) : ''}</li>`).join('');
      body.innerHTML = `
        <div class="muted" style="margin-bottom:10px">${esc(b.date_lagos || '')} · Generated ${esc(b.generated_lagos || '')}</div>
        <div class="briefing-grid">
          <div class="card"><h4>Top priorities</h4>${prios ? '<ol style="margin:0;padding-left:18px;line-height:1.55">' + prios + '</ol>' : '<div class="muted">Not set yet.</div>'}
            ${b.recommended_next ? `<div class="briefing-note">Suggested next step: ${esc(b.recommended_next)}</div>` : ''}</div>
          <div class="card"><h4>Reminders</h4>
            ${briefingList([...(b.reminders?.due_now || []), ...(b.reminders?.due_today || [])], r => `<li>${esc(r.text)} — ${esc(r.due_lagos || r.due_at)}</li>`)}
            <div class="item-meta">Upcoming: ${esc((b.reminders?.upcoming || []).map(r => r.text).join('; ') || 'none')}</div></div>
          <div class="card"><h4>Approvals</h4>${b.pending_approval_count ? `${b.pending_approval_count} action(s) waiting for Sir. Open Approvals to decide.` : '<div class="muted">Nothing awaiting approval.</div>'}</div>
          <div class="card"><h4>Stale projects (check before relying)</h4>
            ${briefingList(b.stale_projects, p => `<li><strong>${esc(p.name)}</strong> — ${esc(p.status)}, ${p.days_since_update}d since update; next: ${esc(p.next_action || 'none')}</li>`)}
            <div class="item-meta">Fresh projects: ${esc((b.active_projects || []).map(p => p.name).join(', ') || 'none')} (${esc(b.project_count || 0)} total)</div></div>
          <div class="card"><h4>Tasks</h4>
            ${briefingList([...(b.tasks?.overdue || []), ...(b.tasks?.due_today || [])], t => `<li>${esc(t.title)} — due ${esc(t.due_lagos || t.due_at)}</li>`)}</div>
          <div class="card"><h4>Missions</h4>
            ${briefingList(b.missions?.active, m => `<li><strong>${esc(m.title)}</strong> — ${esc(m.progress?.done_steps ?? 0)}/${esc(m.progress?.total_steps ?? 0)} steps${m.next_step ? '; next: ' + esc(m.next_step.title) : ''}</li>`)}
            ${b.missions?.blocked_step_count ? `<div class="briefing-note">${esc(b.missions.blocked_step_count)} blocked step(s) need Sir's attention.</div>` : ''}</div>
          <div class="card"><h4>Equipment &amp; automation</h4>
            ${briefingList(b.equipment?.maintenance_due, a => `<li>Maintenance due: ${esc(a.name)}</li>`)}
            <div class="item-meta">${esc(b.equipment?.total ?? 0)} asset(s) · ${esc(b.equipment?.offline?.length ?? 0)} offline · ${esc(b.automation?.enabled_workflows ?? 0)} workflow(s) enabled${b.automation?.recent_failed_runs ? ' · ' + esc(b.automation.recent_failed_runs) + ' recent failed run(s)' : ''}</div></div>
          <div class="card"><h4>Life, money &amp; alerts</h4>
            ${(() => { const p = b.partner || {}; const life = p.life || {}; const fin = p.finance || {};
              const lines = [];
              (life.overdue_commitments || []).forEach(c => lines.push(`<li>Commitment overdue: ${esc(c.title)}</li>`));
              (life.dates_next_14d || []).forEach(d => lines.push(`<li>${esc(d.title)} — in ${esc(d.days_until)} day(s)</li>`));
              (fin.over_budget || []).forEach(x => lines.push(`<li>Over budget: ${esc(x.category)} (${esc(x.percent_used)}%)</li>`));
              (fin.overdue_invoices || []).forEach(i => lines.push(`<li>Invoice overdue: ${esc(i.number)} — ${esc(i.client)}</li>`));
              (p.opportunities_closing_14d || []).forEach(o => lines.push(`<li>Opportunity closing: ${esc(o.title)}</li>`));
              if (p.proactive?.critical) lines.push(`<li><strong>${esc(p.proactive.critical)} critical proactive alert(s)</strong> — see Mission Control.</li>`);
              if (p.intel?.verification_backlog) lines.push(`<li>${esc(p.intel.verification_backlog)} investigation(s) awaiting independent verification.</li>`);
              (b.recommended_actions || []).forEach(a => lines.push(`<li><strong>Recommended [${esc(a.priority)}]:</strong> ${esc(a.action)} — ${esc(a.reason)} <em>Owner: ${esc(a.owner)}. Still required: ${esc(a.information_required)}</em></li>`));
              (b.decisions_for_sir || []).forEach(a => lines.push(`<li><strong>Decision requiring Sir:</strong> ${esc(a)}</li>`));
              if (p.intel?.watch_reviews_overdue) lines.push(`<li>${esc(p.intel.watch_reviews_overdue)} intelligence watch review(s) overdue.</li>`);
              if (p.omega?.safety_mode && p.omega.safety_mode !== 'normal') lines.push(`<li><strong>Safety plane: ${esc(p.omega.safety_mode)}</strong>${p.omega.safety_reason ? ' — ' + esc(p.omega.safety_reason) : ''}</li>`);
              if (p.omega?.escalated_conflicts) lines.push(`<li>${esc(p.omega.escalated_conflicts)} agent conflict(s) escalated unresolved (OMEGA governance).</li>`);
              if (p.omega?.active_robot_missions) lines.push(`<li>${esc(p.omega.active_robot_missions)} active robot mission(s)${p.omega.robot_faults ? `, ${esc(p.omega.robot_faults)} fleet fault(s)` : ''}.</li>`);
              if (b.wealth?.top_opportunity) lines.push(`<li><strong>Top wealth opportunity:</strong> ${esc(b.wealth.top_opportunity.name)} (score ${esc(b.wealth.top_opportunity.score)}) — see Wealth command centre.</li>`);
              if (b.wealth?.deadlines_30d) lines.push(`<li><strong>${esc(b.wealth.deadlines_30d)} wealth deadline(s) within 30 days.</strong></li>`);
              return lines.length ? '<ul>' + lines.join('') + '</ul>' : '<div class="muted">Registers quiet. Open Mission Control for the full partner picture.</div>'; })()}
          </div>
          <div class="card"><h4>Breaking news</h4>
            ${b.news?.configured ? (b.news.has_breaking ? `<div class="briefing-note">${esc(b.news.breaking_count)} breaking item(s) since last seen:</div>` + briefingList(b.news.breaking, n => `<li><strong>${esc(n.title)}</strong> — ${esc(n.source || '')}</li>`) : briefingList((b.news.latest || []).slice(0, 5), n => `<li>${esc(n.title)} <span class="item-meta">(${esc(n.source || '')})</span></li>`)) : '<div class="muted">Not monitoring. Set JARVIS_NEWS_ENABLED=1 and JARVIS_NEWS_FEEDS.</div>'}</div>
          <div class="card"><h4>Calendar today</h4>
            ${cal.configured ? (cal.error ? `<div class="error">${esc(cal.error)}</div>` : briefingList(cal.today, ev => `<li>${esc(ev.title)} — ${esc(ev.start_lagos)}</li>`) + `<div class="item-meta">Next up: ${esc((cal.upcoming || []).slice(0,3).map(e => e.title).join('; ') || 'none')}</div>`) : '<div class="muted">Not configured. Set JARVIS_CALENDAR_ICS_URL, JARVIS_CALENDAR_ICS_FILE, or GOOGLE_ACCESS_TOKEN.</div>'}</div>
          <div class="card"><h4>Recent email</h4>
            ${mail.configured ? (mail.error ? `<div class="error">${esc(mail.error)}</div>` : briefingList(mail.recent, m => `<li>${esc(m.subject)} — ${esc(m.from)}</li>`)) : '<div class="muted">Not configured. Set GOOGLE_ACCESS_TOKEN or the JARVIS_IMAP_* settings.</div>'}</div>
        </div>
        ${(b.notes || []).map(n => `<div class="briefing-note">${esc(n)}</div>`).join('')}`;
    } catch (err) {
      body.innerHTML = `<div class="empty">Briefing could not be loaded: ${esc(err.message)}</div>`;
    }
  }
  $('#briefing-refresh').addEventListener('click', refreshBriefing);

  // ---- Decisions ----
  async function refreshDecisions() {
    try {
      const d = await api('/api/decisions');
      const rows = d.decisions || [];
      $('#decision-list').innerHTML = rows.length ? rows.slice(0, 30).map(x => `
        <div class="item"><div class="item-main">
          <div class="item-title">${esc(x.decision)}</div>
          ${x.reason ? `<div>${esc(x.reason)}</div>` : ''}
          <div class="item-meta">Recorded ${timeShort(x.created_at)}</div>
        </div></div>`).join('') : '<div class="empty">No decisions recorded yet.</div>';
    } catch {}
  }
  $('#decision-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = $('#decision-project').value.trim();
    try {
      const found = await api('/api/projects?q=' + encodeURIComponent(name));
      const match = (found.projects || []).find(p => p.name.toLowerCase() === name.toLowerCase()) || (found.projects || [])[0];
      if (!match) { toast('Project not found. Add it in the register first.'); return; }
      await api('/api/decisions', { method: 'POST', body: { project_id: match.id, decision: $('#decision-text').value, reason: $('#decision-reason').value } });
      $('#decision-text').value = ''; $('#decision-reason').value = '';
      toast('Decision recorded.');
      await refreshDecisions();
    } catch (err) { toast(err.message); }
  });

  // ---- Email & drafts ----
  async function loadInbox() {
    const q = $('#email-query').value.trim();
    $('#email-status').textContent = 'Loading inbox…';
    $('#email-list').innerHTML = '';
    try {
      const d = await api('/api/email?limit=15' + (q ? '&q=' + encodeURIComponent(q) : ''));
      $('#email-status').textContent = `Source: ${d.source || ''}${(d.warnings || []).length ? ' · ' + d.warnings.join(' ') : ''}`;
      $('#email-list').innerHTML = (d.messages || []).length ? d.messages.map(m => `
        <div class="item"><div class="item-main">
          <div class="item-title">${esc(m.subject)}</div>
          <div>${esc(m.snippet || '')}</div>
          <div class="item-meta">From ${esc(m.from)} · ${esc(m.date || '')}</div>
        </div></div>`).join('') : '<div class="empty">Inbox is empty for that search.</div>';
    } catch (err) {
      $('#email-status').textContent = '';
      $('#email-list').innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  }
  $('#email-search-form').addEventListener('submit', (e) => { e.preventDefault(); loadInbox(); });

  async function refreshDrafts() {
    try {
      const d = await api('/api/email/drafts');
      const rows = d.drafts || [];
      $('#badge-email').textContent = rows.filter(x => x.status === 'draft').length || '';
      $('#draft-list').innerHTML = rows.length ? rows.map(x => `
        <div class="item"><div class="item-main">
          <div class="item-title"><span class="tag ${x.status === 'draft' ? 'warn' : ''}">${esc(x.status)}</span>${esc(x.subject || '(no subject)')}</div>
          <div class="item-meta">To ${esc(x.to_addr)} · Updated ${timeShort(x.updated_at)}</div>
        </div><div class="item-actions">
          ${x.status === 'draft' ? `<button class="btn small primary" data-send-draft="${esc(x.id)}">Send</button>` : ''}
          <button class="btn small danger" data-del-draft="${esc(x.id)}">Delete</button>
        </div></div>`).join('') : '<div class="empty">No drafts saved yet.</div>';
    } catch {}
  }
  $('#draft-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await api('/api/email/drafts', { method: 'POST', body: { to: $('#draft-to').value, subject: $('#draft-subject').value, body: $('#draft-body').value } });
      $('#draft-to').value = $('#draft-subject').value = $('#draft-body').value = '';
      toast('Draft saved. Nothing sent.');
      await refreshDrafts();
    } catch (err) { toast(err.message); }
  });
  $('#draft-list').addEventListener('click', async (e) => {
    const del = e.target.closest('[data-del-draft]');
    if (del) {
      if (!confirm('Delete this draft, Sir?')) return;
      try { await api('/api/email/drafts/' + del.dataset.delDraft, { method: 'DELETE' }); toast('Draft deleted.'); await refreshDrafts(); }
      catch (err) { toast(err.message); }
      return;
    }
    const send = e.target.closest('[data-send-draft]');
    if (!send) return;
    try {
      const d = await api('/api/email/drafts/' + send.dataset.sendDraft + '/send', { method: 'POST' });
      if (d.approval_required) {
        const p = d.preview || {};
        const box = $('#draft-send-preview');
        box.innerHTML = `<div><strong>${esc(p.action)} to ${esc(p.target)}</strong></div><pre>${esc(p.content)}</pre>
          <div class="form-row"><button class="btn danger small" id="cancel-send-email">Cancel</button><button class="btn primary small" id="confirm-send-email">Approve &amp; send</button></div>`;
        box.classList.remove('hidden');
        const decide = async (approve) => {
          try {
            const result = await api(`/api/approvals/${d.approval_id}/decision`, { method: 'POST', body: { approve } });
            box.classList.add('hidden');
            toast(result.cancelled ? 'Sending cancelled. Draft kept.' : (result.result?.ok ? 'Email sent.' : 'Send failed: ' + (result.result?.error || 'unknown error')));
            await refreshDrafts(); await refreshApprovals();
          } catch (err) { toast(err.message); }
        };
        $('#confirm-send-email').onclick = () => decide(true);
        $('#cancel-send-email').onclick = () => decide(false);
        $('#cancel-send-email').focus();
      }
    } catch (err) { toast(err.message); }
  });

  // ---- Files ----
  let filesPath = '';
  async function refreshFiles() {
    try {
      const d = await api('/api/files' + (filesPath ? '?path=' + encodeURIComponent(filesPath) : ''));
      $('#files-current').textContent = 'Folder: ' + (d.path || '.') + ' (approved folders only)';
      $('#files-list').innerHTML = (d.entries || []).length ? d.entries.map(en => {
        const childPath = filesPath ? filesPath.replace(/\/?$/, '/') + en.name : en.name;
        if (en.type === 'folder') {
          return `<div class="item file-row" data-open-folder="${esc(childPath)}"><div class="item-main"><div class="item-title">${esc(en.name)} /</div><div class="item-meta">Folder</div></div></div>`;
        }
        if (en.type === 'blocked-link') {
          return `<div class="item"><div class="item-main"><div class="item-title">${esc(en.name)}</div><div class="item-meta">Link outside approved folders — refused</div></div></div>`;
        }
        const isImage = /\.(png|jpe?g|webp|gif)$/i.test(en.name);
        return `<div class="item"><div class="item-main file-row" data-read-file="${esc(childPath)}">
          <div class="item-title">${esc(en.name)}</div>
          <div class="item-meta">${en.size === null ? '' : en.size + ' bytes · '}Modified ${en.modified_at ? timeShort(en.modified_at) : 'unknown'}</div>
        </div><div class="item-actions">${isImage ? `<button class="btn small" data-describe-file="${esc(childPath)}">Describe</button>` : ''}<button class="btn small danger" data-del-file="${esc(childPath)}">Delete</button></div></div>`;
      }).join('') : '<div class="empty">This folder is empty.</div>';
    } catch (err) {
      $('#files-list').innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  }
  $('#files-refresh').addEventListener('click', refreshFiles);
  $('#files-up').addEventListener('click', () => {
    const parts = filesPath.split('/').filter(Boolean);
    parts.pop();
    filesPath = parts.join('/');
    refreshFiles();
  });
  $('#files-list').addEventListener('click', async (e) => {
    const folder = e.target.closest('[data-open-folder]');
    if (folder) { filesPath = folder.dataset.openFolder; $('#file-preview').classList.add('hidden'); await refreshFiles(); return; }
    const del = e.target.closest('[data-del-file]');
    if (del) {
      try {
        const d = await api('/api/files/delete', { method: 'POST', body: { path: del.dataset.delFile } });
        if (d.approval_required) {
          const p = d.preview || {};
          const box = $('#file-delete-preview');
          box.innerHTML = `<div><strong>${esc(p.action)}: ${esc(p.target)}</strong></div><pre>${esc(p.content)}</pre>
            <div class="form-row"><button class="btn danger small" id="cancel-del-file">Cancel</button><button class="btn primary small" id="confirm-del-file">Approve &amp; delete</button></div>`;
          box.classList.remove('hidden');
          const decide = async (approve) => {
            try {
              const result = await api(`/api/approvals/${d.approval_id}/decision`, { method: 'POST', body: { approve } });
              box.classList.add('hidden');
              toast(result.cancelled ? 'Deletion cancelled. File unchanged.' : (result.result?.ok ? 'File moved to JARVIS trash.' : 'Delete failed: ' + (result.result?.error || 'unknown error')));
              await refreshFiles(); await refreshApprovals();
            } catch (err) { toast(err.message); }
          };
          $('#confirm-del-file').onclick = () => decide(true);
          $('#cancel-del-file').onclick = () => decide(false);
          $('#cancel-del-file').focus();
        }
      } catch (err) { toast(err.message); }
      return;
    }
    const read = e.target.closest('[data-read-file]');
    if (read) {
      try {
        const d = await api('/api/files/read?path=' + encodeURIComponent(read.dataset.readFile));
        const box = $('#file-preview');
        box.innerHTML = `<div class="item-title">${esc(read.dataset.readFile)}${d.truncated ? ' (truncated at 100 KB)' : ''}</div><pre>${esc(d.content)}</pre>${(d.warnings || []).map(w => `<div class="briefing-note">${esc(w)}</div>`).join('')}`;
        box.classList.remove('hidden');
      } catch (err) { toast(err.message); }
    }
  });

  // ---- OMEGA Executive Dashboard (animated HUD, live data only) ----
  let omegaClockStarted = false;
  function startOmegaClock() {
    if (omegaClockStarted) return;
    omegaClockStarted = true;
    const tick = () => {
      const now = new Date();
      try {
        const clock = $('#omega-clock');
        const date = $('#omega-date');
        const greet = $('#omega-greeting');
        if (clock) clock.textContent = now.toLocaleTimeString('en-GB', { timeZone: 'Africa/Lagos', hour12: false });
        if (date) date.textContent = now.toLocaleDateString('en-GB', { timeZone: 'Africa/Lagos', weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
        if (greet) {
          const hour = Number(now.toLocaleString('en-GB', { timeZone: 'Africa/Lagos', hour: '2-digit', hour12: false }));
          greet.textContent = (hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening') + ', Sir';
        }
      } catch { /* clock is decoration; never break the app for it */ }
    };
    tick();
    setInterval(tick, 1000);
  }

  function omegaSwitchView(name) {
    const btn = document.querySelector(`.nav-item[data-view="${name}"]`);
    if (btn) btn.click();
  }

  function askJarvis(text) {
    const clean = String(text || '').trim();
    if (!clean) return;
    omegaSwitchView('chat');
    const input = $('#chat-input');
    if (input) { input.value = clean; }
    const form = $('#chat-form');
    if (form) form.requestSubmit();
  }

  function omegaCountUp(el, value, formatter) {
    if (!el) return;
    const target = Number(value) || 0;
    const t0 = performance.now();
    const step = (t) => {
      const p = Math.min(1, (t - t0) / 1100);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = formatter(target * eased);
      if (p < 1) requestAnimationFrame(step);
      else el.textContent = formatter(target);
    };
    requestAnimationFrame(step);
  }

  function omegaMoney(n, currency) {
    const v = Number(n) || 0;
    const formatted = v.toLocaleString('en-US', { maximumFractionDigits: v % 1 ? 2 : 0 });
    if (currency === 'USD') return '$' + formatted;
    return (currency ? currency + ' ' : '') + formatted;
  }

  async function refreshOmega() {
    const view = $('#view-omega');
    if (!view) return;
    if (!view.dataset.wired) {
      view.dataset.wired = '1';
      view.addEventListener('click', (e) => {
        const nav = e.target.closest('[data-nav]');
        if (nav) { omegaSwitchView(nav.dataset.nav); return; }
        const promptBtn = e.target.closest('[data-prompt]');
        if (promptBtn) { askJarvis(promptBtn.dataset.prompt); return; }
        if (e.target.closest('[data-focus-ask]')) {
          const input = $('#omega-ask-input');
          if (input) input.focus();
        }
      });
      const askForm = $('#omega-ask-form');
      if (askForm) askForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const input = $('#omega-ask-input');
        const text = input ? input.value.trim() : '';
        if (text) { askJarvis(text); input.value = ''; }
      });
      const exec = $('#omega-execute-btn');
      if (exec) exec.addEventListener('click', () => askJarvis(
        'Prepare today\'s execution plan from my briefing, top wealth opportunities and active projects. Prioritise the top three actions and list what needs my approval.'));
      const insightBtn = $('#omega-insight-btn');
      if (insightBtn) insightBtn.addEventListener('click', () => askJarvis(
        insightBtn.dataset.prompt || 'Prepare a detailed proposal and action plan for my top opportunity.'));
    }
    try {
      const [centre, daily, briefingRaw, health, projectsRaw] = await Promise.all([
        api('/api/wealth/command-centre').catch(() => ({})),
        api('/api/wealth/daily-briefing').catch(() => ({})),
        api('/api/briefing?days=7').catch(() => ({})),
        api('/api/health').catch(() => ({})),
        api('/api/projects').catch(() => ({})),
      ]);
      const b = briefingRaw.briefing || briefingRaw || {};
      const pos = centre.dashboard_1_wealth_position || {};
      const positions = pos.positions || [];
      const usdRows = positions.filter(p => String(p.currency || '').toUpperCase() === 'USD' && p.verified === 1);
      const usdNet = usdRows.reduce((s, p) => s + (p.kind === 'liability' ? -Number(p.amount || 0) : Number(p.amount || 0)), 0);
      const dash5 = centre.dashboard_5_wealth_target || {};
      const target = dash5.target || {};
      const targetAmt = Number(target.amount) || 1000000000;
      const targetCur = String(target.currency || 'USD').toUpperCase();
      const pct = targetAmt > 0 ? Math.max(0, (usdNet / targetAmt) * 100) : 0;
      const amountEl = $('#omega-wealth-amount');
      omegaCountUp(amountEl, usdNet, (v) => omegaMoney(Math.round(v), 'USD'));
      const sub = $('#omega-wealth-sub');
      if (sub) sub.textContent = usdRows.length
        ? `${pct >= 0.01 ? pct.toFixed(2) : pct.toFixed(4)}% verified USD net worth recorded`
        : 'No verified USD positions recorded yet';
      const bar = $('#omega-wealth-bar');
      if (bar) requestAnimationFrame(() => { bar.style.width = Math.min(100, pct) + '%'; });
      const foot = $('#omega-wealth-foot');
      if (foot) {
        const gap = dash5.gap_to_target;
        foot.textContent = target && target.amount
          ? `Target: ${omegaMoney(targetAmt, targetCur)} by ${target.target_date || '2027-12-31'}${target.confirmed === 1 ? ' (Confirmed)' : ' (Unconfirmed)'}${gap !== null && gap !== undefined ? ' · Gap ' + omegaMoney(gap, targetCur) : ''} · ${positions.length} position(s) recorded`
          : 'Target not set — Sir to confirm (USD 1 billion agreed Dec 2026; set it in Wealth 2027).';
      }

      const oppsBox = $('#omega-opps');
      const topOpps = daily.top_opportunities || ((centre.dashboard_3_opportunities || {}).top_scored || []).slice(0, 3);
      if (oppsBox) {
        oppsBox.innerHTML = topOpps.length ? topOpps.map((o, i) => {
          const score = Number(o.score ?? o.total_score ?? 0);
          const chip = score >= 70 ? '<span class="chip high">High</span>' : score >= 40 ? '<span class="chip med">Medium</span>' : '<span class="chip low">Scored</span>';
          const meta = o.deadline_at ? `Deadline: ${esc(String(o.deadline_at).slice(0, 10))}`
            : (o.amount_label && o.amount_label !== 'unknown' && o.amount_estimate ? `Value: ${esc(omegaMoney(o.amount_estimate, ''))} (${esc(o.amount_label)})`
            : `Amount ${esc(o.amount_label || 'unknown')} · score ${esc(score)}`);
          return `<div class="omega-opp"><div class="omega-opp-name"><span>${i + 1}. ${esc(o.name)}</span>${chip}</div><div class="omega-opp-meta">${meta}</div></div>`;
        }).join('') : '<div class="empty">No scored opportunities yet. Run a radar scan from Wealth 2027.</div>';
      }

      const bizBox = $('#omega-businesses');
      const businesses = ((centre.dashboard_2_revenue || {}).businesses_measured) || [];
      if (bizBox) {
        bizBox.innerHTML = businesses.length ? businesses.map(biz => {
          const nets = (biz.by_currency || []).map(c => `${esc(c.currency)} net ${esc(omegaMoney(c.net, c.currency))}`).join(' · ');
          return `<div class="omega-biz"><div class="omega-opp-name"><span>${esc(biz.business)}</span></div><div class="omega-opp-meta">${biz.transaction_count ? nets : 'No transactions recorded yet — honest zero baseline'}</div></div>`;
        }).join('') : '<div class="empty">No business measurement yet.</div>';
      }

      const opsBox = $('#omega-ops');
      if (opsBox) {
        try {
          const ops = await api('/api/ops/dashboard');
          if (ops && ops.overall) {
            const o = ops.overall;
            const conn = ops.connectivity || {};
            const exec = ops.execution || {};
            const doneToday = (exec.completed_today || []).length;
            const lastSync = conn.last_sync_at ? String(conn.last_sync_at).slice(0, 16).replace('T', ' ') : 'never recorded';
            opsBox.innerHTML = `
              <div class="omega-opp"><div class="omega-opp-name"><span>${esc(ops.mode || 'ONLINE')}</span><span class="omega-proj-status">${esc(o.active_projects || 0)} project(s)</span></div><div class="omega-opp-meta">${esc(o.active_tasks || 0)} active task(s) · ${esc(o.overdue_tasks || 0)} overdue · ${esc(o.blocked_tasks || 0)} blocked</div></div>
              <div class="omega-opp"><div class="omega-opp-name"><span>Today</span><span class="omega-proj-status">${esc(doneToday)} completed</span></div><div class="omega-opp-meta">${esc(o.awaiting_approval || 0)} awaiting Sir's approval · last sync ${esc(lastSync)} · ${esc(conn.pending_sync || 0)} queued</div></div>`;
          }
        } catch (e) { /* operations card is best-effort; lockdown/offline keeps the placeholder */ }
      }

      const projBox = $('#omega-projects');
      const projects = (b.active_projects && b.active_projects.length ? b.active_projects : (projectsRaw.projects || []));
      if (projBox) {
        projBox.innerHTML = projects.length ? projects.slice(0, 5).map(p => {
          const hasProgress = typeof p.progress === 'number';
          return `<div class="omega-proj"><div class="omega-proj-name"><span>${esc(p.name)}</span><span class="omega-proj-status">${esc(p.status || 'active')}${hasProgress ? ` · ${esc(p.progress)}%` : ''}</span></div>${hasProgress ? `<div class="hud-bar"><span style="width:${esc(Math.min(100, Math.max(0, p.progress)))}%"></span></div>` : ''}<div class="omega-proj-next">${esc(p.next_action || p.objective || '')}</div></div>`;
        }).join('') : '<div class="empty">No active projects recorded.</div>';
      }

      const briefBox = $('#omega-briefing-list');
      if (briefBox) {
        const actions = (b.recommended_actions || []).map(a => a.action).filter(Boolean);
        const decisions = (b.decisions_for_sir || []);
        const items = [...actions.map(t => ({ t, warn: false })), ...decisions.map(t => ({ t, warn: true }))].slice(0, 5);
        briefBox.innerHTML = items.length
          ? '<ul class="omega-checklist">' + items.map(i => `<li><span class="qa-check${i.warn ? ' warn' : ''}">✓</span><span>${esc(i.t)}</span></li>`).join('') + '</ul>'
          : '<div class="empty">Registers quiet. Open Briefing for the full picture.</div>';
      }

      const metricsBox = $('#omega-metrics');
      if (metricsBox) {
        const dash2 = centre.dashboard_2_revenue || {};
        const dash3 = centre.dashboard_3_opportunities || {};
        const won = (dash3.by_status || {}).won || 0;
        metricsBox.innerHTML = [
          ['Collected (invoices)', omegaMoney(dash2.collected_from_invoices || 0, '')],
          ['Opportunities recorded', dash3.total ?? 0],
          ['Opportunities won', won],
          ['Verified net worth (USD)', omegaMoney(usdNet, 'USD')],
          ['Pending approvals', b.pending_approval_count ?? 0],
        ].map(([k, v]) => `<div class="omega-metric"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join('');
      }

      const checks = health.checks || {};
      const okOf = (k) => checks[k] && checks[k].ok;
      const sysBox = $('#omega-system-status');
      if (sysBox) {
        const safetyMode = (((b.partner || {}).omega || {}).safety_mode) || 'normal';
        const item = (label, value, cls) => `<span><b>${esc(label)}:</b> <span class="${cls}">${esc(value)}</span></span>`;
        sysBox.innerHTML = [
          item('Database', okOf('database') ? 'OK' : 'Check', okOf('database') ? 'sys-ok' : 'sys-off'),
          item('Model', okOf('model_provider') ? 'Connected' : 'Offline', okOf('model_provider') ? 'sys-ok' : 'sys-off'),
          item('Search', checks.search && checks.search.ok ? 'Configured' : 'Set a provider', checks.search && checks.search.ok ? 'sys-ok' : 'sys-warn'),
          item('Safety plane', safetyMode === 'normal' ? 'Normal' : safetyMode, safetyMode === 'normal' ? 'sys-ok' : 'sys-warn'),
          item('Email', checks.email_read && checks.email_read.ok ? 'Configured' : 'Not set', checks.email_read && checks.email_read.ok ? 'sys-ok' : 'sys-off'),
        ].join('');
        const pill = $('#omega-online-pill');
        const pillText = $('#omega-online-text');
        const coreOk = okOf('database') && okOf('model_provider');
        if (pill) pill.classList.toggle('warn', !coreOk);
        if (pillText) pillText.textContent = coreOk ? 'All Systems Online' : 'Attention Needed';
      }

      const insightEl = $('#omega-insight');
      const insightBtn = $('#omega-insight-btn');
      const top = topOpps[0];
      const soon = (daily.approaching_deadlines || [])[0];
      const itech = businesses.find(x => x.business === 'ITECH GROUPS NIGERIA');
      const itechNet = itech && itech.by_currency && itech.by_currency[0]
        ? `${itech.by_currency[0].currency} net ${omegaMoney(itech.by_currency[0].net, itech.by_currency[0].currency)} from ${itech.transaction_count} recorded transaction(s)`
        : 'ITECH measurement at honest zero baseline (record transactions as they happen)';
      if (insightEl) {
        insightEl.textContent = top
          ? `The strongest scored opportunity is ${top.name} (${Number(top.score ?? top.total_score ?? 0)}/100)${soon ? `, with “${soon.name}” due in ${soon.days_remaining} day(s)` : ''}. ${itechNet}. Shall I prepare a detailed proposal and action plan?`
          : `No scored opportunities yet. ${itechNet}. Run a radar scan and I will rank what is live.`;
      }
      if (insightBtn && top) {
        insightBtn.dataset.prompt = `Prepare a detailed proposal and action plan for: ${top.name}. Include eligibility, gaps, required documents, budget outline, risks, and the next action. Draft only — do not submit anything.`;
      }
    } catch (err) {
      const insightEl = $('#omega-insight');
      if (insightEl) insightEl.textContent = 'Dashboard data could not be loaded: ' + err.message;
    }
  }

  // ---- Wealth 2027 (Billionaire charter) ----
  async function refreshWealth() {
    const box = $('#wealth-overview');
    if (!box) return;
    try {
      const [centre, daily] = await Promise.all([
        api('/api/wealth/command-centre'),
        api('/api/wealth/daily-briefing')]);
      const pos = centre.dashboard_1_wealth_position || {};
      const target = (centre.dashboard_5_wealth_target || {}).target || {};
      const gap = (centre.dashboard_5_wealth_target || {}).gap_to_target;
      const opps = (centre.dashboard_3_opportunities || {}).top_scored || [];
      const assessments = (centre.dashboard_4_projects || {}).assessments || [];
      const deadlines = daily.approaching_deadlines || [];
      const businesses = ((centre.dashboard_2_revenue || {}).businesses_measured) || [];
      box.innerHTML = `
        <div class="card"><h4>Verified net worth (mixed currencies — split before relying)</h4>
          <div class="briefing-note">${esc(pos.verified_net_worth_mixed_currencies ?? 0)}</div>
          <div class="item-meta">${esc(pos.warning || '')}</div></div>
        <div class="card"><h4>Businesses measured — how much has been made</h4>
          ${businesses.length ? '<ul>' + businesses.map(b => `<li><strong>${esc(b.business)}</strong>: ${b.transaction_count ? (b.by_currency || []).map(c => `${esc(c.currency)} net ${esc(c.net)} (in ${esc(c.income)} / out ${esc(c.expenses)})`).join('; ') : 'no transactions recorded yet — honest zero baseline'}</li>`).join('') + '</ul>'
            : '<div class="muted">No business measurement yet.</div>'}
          <div class="item-meta">Computed only from recorded transactions, per currency.</div></div>
        <div class="card"><h4>Billionaire target</h4>
          <div class="briefing-note">${target.status === 'not_set'
            ? 'Not set — Sir to confirm NGN 1bn vs USD 1bn (never assumed).'
            : `${esc(target.amount)} ${esc(target.currency || '')} by ${esc(target.target_date || '')}${target.confirmed ? '' : ' (UNCONFIRMED)'}`}</div>
          <div class="item-meta">${gap === null || gap === undefined ? 'Gap shown only for a confirmed target.' : 'Gap to target: ' + esc(gap)}</div></div>
        <div class="card"><h4>Top opportunities (score /100)</h4>
          ${opps.length ? '<ul>' + opps.map(o => `<li><strong>${esc(o.name)}</strong> — ${esc(o.organisation || '')} (score ${esc(o.total_score ?? 'unscored')}, amount ${esc(o.amount_label || 'unknown')})</li>`).join('') + '</ul>'
            : '<div class="muted">No opportunities recorded yet. Run a radar scan or add one via chat.</div>'}</div>
        <div class="card"><h4>Deadlines within 30 days</h4>
          ${deadlines.length ? '<ul>' + deadlines.map(d => `<li><strong>${esc(d.name)}</strong> — ${esc(d.deadline_at)} (in ${esc(d.days_remaining)} day(s))</li>`).join('') + '</ul>'
            : '<div class="muted">None recorded.</div>'}
          <div class="item-meta">${esc(centre.honesty_note || '')}</div></div>
        <div class="card"><h4>Commercialisation pipeline</h4>
          ${assessments.length ? '<ul>' + assessments.map(a => `<li><strong>${esc(a.project_name)}</strong> — class ${esc(a.classification)}, priority ${esc(a.priority)}: ${esc(a.buyer || 'buyer to validate')}</li>`).join('') + '</ul>'
            : '<div class="muted">Seed the charter projects via chat: “seed the billionaire charter data”.</div>'}</div>`;
    } catch (err) {
      box.innerHTML = `<div class="empty">Wealth centre could not be loaded: ${esc(err.message)}</div>`;
    }
  }
  document.addEventListener('click', (e) => {
    if (e.target && e.target.id === 'wealth-refresh') refreshWealth();
  });

  // ---- Mission Control ----
  function localIso(id) {
    const v = $(id)?.value;
    if (!v) return null;
    const d = new Date(v);
    return isNaN(d) ? null : d.toISOString();
  }
  function mcCard(title, value, sub) {
    return `<div class="card"><h4>${esc(title)}</h4><div style="font-size:24px;font-weight:650">${esc(value)}</div><div class="item-meta">${esc(sub || '')}</div></div>`;
  }
  function showApprovalPreview(box, d, after) {
    if (!d || !d.approval_required) return false;
    const p = d.preview || {};
    box.innerHTML = `<div><strong>${esc(p.action || 'Approval required')}: ${esc(p.target || '')}</strong></div><pre>${esc(p.content || '')}</pre>
      <div class="muted">${esc(p.note || '')}</div>
      <div class="form-row" style="margin-top:10px"><button class="btn danger small" data-approve="0">Cancel</button><button class="btn primary small" data-approve="1">Approve</button></div>`;
    box.classList.remove('hidden');
    const decide = async (approve) => {
      try {
        const result = await api(`/api/approvals/${d.approval_id}/decision`, { method: 'POST', body: { approve } });
        box.classList.add('hidden');
        toast(result.cancelled ? 'Cancelled. Nothing was changed.' : (result.result?.ok ? 'Approved and completed, Sir.' : 'Action failed: ' + (result.result?.error || 'unknown error')));
        await refreshApprovals();
        if (after) await after();
      } catch (err) { toast(err.message); }
    };
    box.querySelector('[data-approve="0"]').onclick = () => decide(false);
    box.querySelector('[data-approve="1"]').onclick = () => decide(true);
    box.querySelector('[data-approve="0"]').focus();
    return true;
  }
  function renderMissionSteps(missionId, steps) {
    const box = document.querySelector(`[data-mission-steps="${CSS.escape(missionId)}"]`);
    if (!box) return;
    const statuses = ['pending', 'in_progress', 'done', 'blocked', 'skipped'];
    box.innerHTML = (steps || []).map(s => `
      <div class="form-row" style="margin:6px 0">
        <span style="flex:1">${esc(s.title)} <span class="tag">${esc(s.specialist || 'general')}</span></span>
        <select data-step-status="${esc(s.id)}" data-mission="${esc(missionId)}">${statuses.map(st => `<option value="${st}" ${st === s.status ? 'selected' : ''}>${st.replace('_', ' ')}</option>`).join('')}</select>
      </div>`).join('')
      + `<form class="form-row mc-step-form" data-mission="${esc(missionId)}" style="margin-top:8px">
           <input class="mc-step-title" placeholder="New step title" required>
           <select class="mc-step-specialist"><option value="general">JARVIS</option><option value="operations">Operations</option><option value="security">Security</option><option value="intelligence">Intelligence</option><option value="research">Researcher</option><option value="tech">Tech Builder</option><option value="business">Business</option><option value="author">Author</option></select>
           <button class="btn small" type="submit">Add step</button>
         </form>`;
  }
  async function refreshDevicesCard() {
    const host = $('#devices-card');
    if (!host) return;
    try {
      const [caps, phone, node, doctor, google, microsoft, hub, social] = await Promise.all([
        api('/api/os/capabilities'),
        api('/api/phone/status'),
        api('/api/node/status'),
        api('/api/phone/doctor'),
        api('/api/apps/google/status'),
        api('/api/apps/microsoft/status'),
        api('/api/connectivity/report'),
        api('/api/apps/social/status'),
      ]);
      const socialLine = (social.platforms || []).map(p =>
        `${p.label}: ${p.authorised ? 'connected' : (p.client_configured ? 'client set' : 'not set')}`).join(' · ');
      const hubSummary = hub.summary || {};
      const hubLine = `External hub: ${hubSummary.connected || 0} connected · ${hubSummary.configured || 0} configured · ${hubSummary.not_configured || 0} not set up (Home Assistant, MQTT/IoT, MCP, webhooks…)`;
      const hubDetail = (hub.surfaces || []).map(s => `${s.surface}: ${s.state}`).join(' · ');
      const revSurface = (hub.surfaces || []).find(s => s.surface === 'reverse_engineering');
      const revLine = revSurface ? revSurface.detail : 'see connectivity report';
      const extSurface = (hub.surfaces || []).find(s => s.surface === 'external_stack');
      const extLine = extSurface ? extSurface.detail : 'see connectivity report';
      const verdicts = (caps.verdicts || []).map(v => `<div class="item-meta">${esc(v)}</div>`).join('');
      const devices = (phone.devices || []).map(d =>
        `<span class="tag ${d.state === 'device' ? '' : 'warn'}">${esc(d.state)}</span> ${esc(d.serial)}`).join(' · ')
        || '<span class="muted">none detected</span>';
      const nodeLine = node.configured
        ? (node.reachable ? `paired &amp; reachable — ${esc(node.url || '')}` : `paired but unreachable — ${esc(node.detail || '')}`)
        : 'not paired';
      host.innerHTML = `
        <div class="item"><div class="item-main">
          <div class="item-title">This machine</div>${verdicts}
        </div></div>
        <div class="item"><div class="item-main">
          <div class="item-title">Phone (ADB) ${phone.ready ? '<span class="tag">ready</span>' : '<span class="tag warn">not ready</span>'}</div>
          <div class="item-meta">${esc(phone.detail || '')}</div>
          <div class="item-meta">Devices: ${devices}</div>
        </div></div>
        <div class="item"><div class="item-main">
          <div class="item-title">Paired node</div>
          <div class="item-meta">${nodeLine}</div>
        </div></div>
        <div class="item"><div class="item-main">
          <div class="item-title">Phone doctor</div>
          <div class="item-meta">${esc(doctor.next_action_for_sir || '')}</div>
        </div></div>
        <div class="item"><div class="item-main">
          <div class="item-title">Google apps ${google.authorised ? '<span class="tag">connected</span>' : '<span class="tag warn">not connected</span>'}</div>
          <div class="item-meta">${esc(google.detail || '')} Gmail · Calendar · Drive · Sheets — guide: docs/APP_INTEGRATIONS.md</div>
        </div></div>
        <div class="item"><div class="item-main">
          <div class="item-title">Microsoft apps ${microsoft.authorised ? '<span class="tag">connected</span>' : '<span class="tag warn">not connected</span>'}</div>
          <div class="item-meta">${esc(microsoft.detail || '')} Outlook · OneDrive — guide: docs/APP_INTEGRATIONS.md</div>
        </div></div>
        <div class="item"><div class="item-main">
          <div class="item-title">Social platforms</div>
          <div class="item-meta">${esc(socialLine)}</div>
          <div class="item-meta">LinkedIn · X · Facebook/Instagram · YouTube · TikTok — CRUD is approval-gated; setup guide: docs/SOCIAL.md</div>
        </div></div>
        <div class="item"><div class="item-main">
          <div class="item-title">Reverse engineering (RAE + REA)</div>
          <div class="item-meta">${esc(revLine)}</div>
          <div class="item-meta">Website→API captures (RAE) and evidence-based app/binary analysis (REA) — guide: docs/REVERSE_ENGINEERING.md</div>
        </div></div>
        <div class="item"><div class="item-main">
          <div class="item-title">External stack (n8n · Postiz · MCP control)</div>
          <div class="item-meta">${esc(extLine)}</div>
          <div class="item-meta">Workflow webhooks, social sidecar and computer/phone MCP servers — guide: docs/EXTERNAL_STACK.md</div>
        </div></div>
        <div class="item"><div class="item-main">
          <div class="item-title">External hub verified</div>
          <div class="item-meta">${esc(hubLine)}</div>
          <div class="item-meta">${esc(hubDetail)}</div>
          <div class="item-meta">Ask JARVIS “connectivity report” for setup steps per surface — guide: docs/CONNECTIVITY.md</div>
        </div></div>`;
    } catch {
      host.innerHTML = '<div class="empty">Device status unavailable right now.</div>';
    }
  }

  async function refreshMissionControl() {
    try {
      const [d, contacts] = await Promise.all([api('/api/mission-control'), api('/api/contacts')]);
      refreshNews(); refreshLearning();
      refreshLifeCard(); refreshFinanceCard(); refreshPipelineCard(); refreshGuardCard(); refreshInstituteCard(); refreshStorageCard(); refreshDevicesCard();
      const o = d.overview || {};
      $('#mc-overview').innerHTML = [
        mcCard('Open tasks', o.tasks?.open ?? 0, `${o.tasks?.overdue ?? 0} overdue · ${o.tasks?.due_next_7_days ?? 0} due in 7 days`),
        mcCard('Active missions', o.missions?.active ?? 0, `${o.missions?.blocked_steps ?? 0} blocked step(s)`),
        mcCard('Equipment', o.assets?.total ?? 0, `${o.assets?.online ?? 0} online · ${o.assets?.offline ?? 0} offline · ${(o.assets?.maintenance_due || []).length} maintenance due`),
        mcCard('Workflows enabled', o.workflows?.enabled ?? 0, `${o.workflows?.recent_failed_runs ?? 0} of last 20 runs failed`),
        mcCard('Research reports', o.research_reports ?? 0, `${o.knowledge_links ?? 0} knowledge links`),
        mcCard('Integrity baselines', o.file_snapshots ?? 0, 'files under watch'),
      ].join('');
      const badge = $('#badge-mission');
      if (badge) badge.textContent = (o.tasks?.overdue || o.missions?.blocked_steps) ? `${(o.tasks?.overdue || 0) + (o.missions?.blocked_steps || 0)}` : '';
      const focus = d.executive_plan?.focus_now || [];
      $('#mc-focus-list').innerHTML = focus.length ? focus.map(f => `
        <div class="item"><div class="item-main"><div class="item-title"><span class="tag ${f.urgency === 'high' ? 'warn' : ''}">${esc(f.kind)}</span>${esc(f.title)}</div>
        <div class="item-meta">${esc(f.detail)}</div></div></div>`).join('') : '<div class="empty">Nothing pressing in the registers right now, Sir.</div>';

      const tasks = d.tasks || [];
      $('#task-list').innerHTML = tasks.length ? tasks.map(t => `
        <div class="item"><div class="item-main">
          <div class="item-title"><span class="tag">${esc(t.status.replace('_', ' '))}</span><span class="tag">${esc(t.priority)}</span>${esc(t.title)}${t.project_name ? ` <span class="tag">${esc(t.project_name)}</span>` : ''}</div>
          <div class="item-meta">${esc(t.details || '')}${t.due_at ? ' · Due ' + esc(t.due_at) : ''}</div></div>
          <div class="item-actions">${t.status !== 'done' ? `<button class="btn small" data-task-complete="${esc(t.id)}">Complete</button>` : ''}<button class="btn small danger" data-task-delete="${esc(t.id)}">Delete</button></div></div>`).join('')
        : '<div class="empty">No tasks yet. Add the first deadline above.</div>';

      const missions = d.missions || [];
      $('#mission-list').innerHTML = missions.length ? missions.map(m => {
        const p = m.progress || {};
        return `<div class="item"><div class="item-main">
          <div class="item-title"><span class="tag">${esc(m.status)}</span>${esc(m.title)}</div>
          <div class="item-meta">${esc(m.objective || '')} · ${esc(m.specialist || 'general')}${m.project_name ? ' · ' + esc(m.project_name) : ''} · ${p.done_steps ?? 0}/${p.total_steps ?? 0} steps (${p.percent ?? 0}%)${p.blocked_steps ? ' · ' + p.blocked_steps + ' blocked' : ''}</div>
          <div class="progress" style="margin-top:8px"><div style="width:${esc(p.percent ?? 0)}%"></div></div>
          <div data-mission-steps="${esc(m.id)}" style="margin-top:8px"></div>
          </div><div class="item-actions"><button class="btn small" data-mission-load="${esc(m.id)}">Steps</button>${m.status === 'active' ? `<button class="btn small" data-mission-pause="${esc(m.id)}">Pause</button>` : ''}<button class="btn small danger" data-mission-delete="${esc(m.id)}">Delete</button></div></div>`;
      }).join('') : '<div class="empty">No missions yet. Create one and JARVIS will draft the step plan.</div>';

      const workflows = d.workflows || [];
      $('#workflow-list').innerHTML = workflows.length ? workflows.map(w => {
        const def = w.definition || {};
        return `<div class="item"><div class="item-main">
          <div class="item-title"><span class="tag ${w.enabled ? '' : 'warn'}">${w.enabled ? 'enabled' : 'disabled'}</span>${esc(w.name)}</div>
          <div class="item-meta">${esc(w.description || '')} · ${(def.steps || []).length} step(s)${def.schedule ? ' · schedule ' + esc(def.schedule) : ''}${w.next_run_at ? ' · next ' + esc(w.next_run_at) : ''}</div>
          <pre>${esc((def.steps || []).map((s, i) => `${i + 1}. ${s.label || s.tool} [${s.tool}]`).join('\n'))}</pre></div>
          <div class="item-actions"><button class="btn small primary" data-workflow-run="${esc(w.name)}">Run</button><button class="btn small danger" data-workflow-delete="${esc(w.name)}">Delete</button></div></div>`;
      }).join('') : '<div class="empty">No workflows yet. Create one above; approval shows every step first.</div>';
      const runs = d.recent_runs || [];
      $('#workflow-runs').innerHTML = runs.length ? '<h4>Recent runs</h4>' + runs.slice(0, 8).map(r => `<div class="item"><div class="item-main"><div class="item-title"><span class="tag ${r.status === 'completed' ? '' : 'warn'}">${esc(r.status)}</span>${esc(r.workflow_id)}</div><div class="item-meta">Started ${esc(r.started_at || '')}</div></div></div>`).join('') : '';

      const assets = d.assets || [];
      $('#asset-list').innerHTML = assets.length ? assets.map(a => `
        <div class="item"><div class="item-main">
          <div class="item-title"><span class="tag">${esc(a.status)}</span><span class="tag">${esc(a.kind)}</span>${esc(a.name)}</div>
          <div class="item-meta">${esc(a.location || 'No location recorded')}${a.maintenance_due_at ? ' · Maintenance due ' + esc(a.maintenance_due_at) : ''}</div>
          <pre>${esc(JSON.stringify(a.telemetry || {}, null, 2))}</pre></div>
          <div class="item-actions"><button class="btn small danger" data-asset-delete="${esc(a.id)}">Remove</button></div></div>`).join('')
        : '<div class="empty">No equipment registered yet. Register computers, robots, vehicles, appliances and sensors here.</div>';
      const target = $('#asset-event-target');
      const prev = target.value;
      target.innerHTML = '<option value="">Select equipment…</option>' + assets.map(a => `<option value="${esc(a.id)}">${esc(a.name)}</option>`).join('');
      target.value = prev;

      const contactRows = contacts.contacts || [];
      $('#contact-list').innerHTML = contactRows.length ? contactRows.map(c => `
        <div class="item"><div class="item-main"><div class="item-title">${esc(c.name)}${c.organization ? ` <span class="tag">${esc(c.organization)}</span>` : ''}</div>
        <div class="item-meta">${esc(c.email || '')} ${esc(c.phone || '')} ${esc(c.notes || '')}</div></div>
        <div class="item-actions"><button class="btn small danger" data-contact-delete="${esc(c.id)}">Delete</button></div></div>`).join('')
        : '<div class="empty">No contacts yet.</div>';

      const reports = d.research_reports || [];
      $('#research-list').innerHTML = reports.length ? reports.slice(0, 10).map(r => `
        <div class="item"><div class="item-main"><div class="item-title">${esc(r.title)}</div><div class="item-meta">${esc(r.created_at || '')}</div></div>
        <div class="item-actions"><button class="btn small" data-report-load="${esc(r.id)}">Open</button></div></div>`).join('') : '<div class="empty">No research reports saved yet.</div>';

      const risks = d.risks?.risks || [];
      $('#mc-risks').innerHTML = risks.length ? risks.map(r => `
        <div class="item"><div class="item-main"><div class="item-title"><span class="tag warn">${esc(r.category)}</span>${esc(r.title)}</div>
        <div class="item-meta">${esc(r.evidence)} Mitigation: ${esc(r.mitigation)}</div></div></div>`).join('')
        : '<div class="empty">No risks derived from the registers right now.</div>';
    } catch (err) {
      $('#mc-overview').innerHTML = `<div class="empty">Mission Control could not be loaded: ${esc(err.message)}</div>`;
    }
  }
  // ---- Breaking news & learning cards (Mission Control) ----
  async function refreshNews() {
    const box = $('#news-output');
    if (!box) return;
    try {
      const [breaking, latest] = await Promise.all([api('/api/news/breaking?limit=5'), api('/api/news?limit=10')]);
      const list = (items, tag) => (items || []).length ? items.map(n => `
        <div class="item"><div class="item-main">
          <div class="item-title">${tag ? '<span class="tag warn">BREAKING</span>' : ''}${esc(n.title)}</div>
          <div class="item-meta">${esc(n.source || '')}${n.published_at ? ' · ' + esc(timeShort(n.published_at)) : ''} · fetched ${esc(timeShort(n.fetched_at))}${n.link ? ` · <a href="${esc(n.link)}" target="_blank" rel="noopener">source</a>` : ''}</div>
          ${n.summary ? `<div class="item-meta">${esc(String(n.summary).slice(0, 220))}</div>` : ''}
        </div></div>`).join('') : '<div class="empty">Nothing here yet.</div>';
      let html = '';
      if (!breaking.configured) html += '<div class="empty">Breaking-news monitoring is off. Set JARVIS_NEWS_ENABLED=1 and JARVIS_NEWS_FEEDS in .env (defaults: BBC, Al Jazeera, Premium Times, Guardian).</div>';
      html += `<h4>Breaking${breaking.unseen_count ? ` (${breaking.unseen_count} unseen)` : ''}</h4>` + list(breaking.items, true);
      html += '<h4 style="margin-top:12px">Latest headlines</h4>' + list(latest.items, false);
      box.innerHTML = html;
    } catch (err) { box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
  }
  async function refreshLearning() {
    const box = $('#learning-output');
    if (!box) return;
    try {
      const r = await api('/api/learning/review');
      const fb = r.feedback || {};
      const mu = r.memory_usage || {};
      const proposals = r.proposals || [];
      box.innerHTML = `<div class="muted">${esc(r.summary || '')}</div>`
        + `<div class="item-meta" style="margin-top:6px">Feedback: ${esc(fb.up ?? 0)} helpful · ${esc(fb.down ?? 0)} not helpful · Memories in active use: ${esc(mu.ever_used ?? 0)}/${esc(mu.total ?? 0)}${r.created_at ? ' · last review ' + esc(timeShort(r.created_at)) : ''}</div>`
        + (proposals.length ? proposals.map(p => `
          <div class="item"><div class="item-main">
            <div class="item-title"><span class="tag ${p.priority === 'high' ? 'warn' : ''}">${esc(p.priority)}</span>${esc(p.title)}</div>
            <div class="item-meta">${esc(p.evidence)}</div><div class="item-meta">${esc(p.action)}</div>
          </div></div>`).join('') : '<div class="empty">No improvement proposals right now.</div>');
    } catch (err) { box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
  }
  // ---- Operating-partner cards ----
  async function refreshLifeCard() {
    const box = $('#life-output');
    if (!box) return;
    try {
      const [dash, health] = await Promise.all([api('/api/life/dashboard'), api('/api/health-log/summary').catch(() => ({}))]);
      const habits = (dash.habits || []).map(h => `<span class="tag">${esc(h.name)} · streak ${esc(h.current_streak_days)}d · ${esc(h.this_week_days)}/${esc(h.target_per_week)} this week</span>`).join(' ');
      const sel = $('#habit-log-select');
      if (sel) sel.innerHTML = '<option value="">Select a habit to log…</option>' + (dash.habits || []).map(h => `<option value="${esc(h.id)}">${esc(h.name)}</option>`).join('');
      const sleep = health.trends?.sleep;
      box.innerHTML =
        `<div class="item-meta">Goals active: <strong>${esc(dash.goals?.count ?? 0)}</strong>${dash.goals?.no_progress_yet?.length ? ` · ${esc(dash.goals.no_progress_yet.length)} with no progress in 14d+` : ''} · Commitments overdue: <strong>${esc((dash.commitments?.overdue || []).length)}</strong> · Conflicts: <strong>${esc((dash.conflicts || []).length)}</strong></div>`
        + (habits ? `<div style="margin-top:6px">${habits}</div>` : '<div class="muted" style="margin-top:6px">No habits tracked yet — ask JARVIS to create one.</div>')
        + ((dash.important_dates_next_30d || []).length ? `<div class="item-meta" style="margin-top:6px">Coming up: ${(dash.important_dates_next_30d || []).map(d => `${esc(d.title)} (${esc(d.days_until)}d)`).join(' · ')}</div>` : '')
        + (sleep ? `<div class="item-meta" style="margin-top:6px">Sleep avg (7d): ${esc(sleep.avg_last_7d ?? '—')} ${esc(sleep.unit || 'h')} — organisational note only.</div>` : '');
    } catch (err) { box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
  }
  async function refreshFinanceCard() {
    const box = $('#finance-output');
    if (!box) return;
    try {
      const f = await api('/api/finance/overview');
      const net = Object.entries(f.net_last_30d || {}).map(([c, v]) => `${esc(c)} ${esc(v)}`).join(' · ') || 'no entries yet';
      const over = (f.budgets || []).filter(b => b.over_budget).map(b => esc(b.category)).join(', ');
      const overdue = (f.overdue_invoices || []).map(i => `${esc(i.number)} (${esc(i.client)}) ${esc(i.amount)}`).join(' · ');
      box.innerHTML =
        `<div class="item-meta">Net last 30d: <strong>${net}</strong> · Projected (unpaid invoices): ${esc(Object.entries(f.projected_income_unpaid_invoices || {}).map(([c, v]) => `${c} ${v}`).join(' · ') || '0')} · Committed debts: ${esc(Object.entries(f.committed_debts || {}).map(([c, v]) => `${c} ${v}`).join(' · ') || '0')}</div>`
        + (over ? `<div class="briefing-note">Over budget: ${over}</div>` : '')
        + (overdue ? `<div class="briefing-note">Overdue invoices: ${overdue}</div>` : '<div class="muted" style="margin-top:6px">No overdue invoices. JARVIS never moves money — records only.</div>');
    } catch (err) { box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
  }
  async function refreshPipelineCard() {
    const box = $('#pipeline-output');
    if (!box) return;
    try {
      const [opps, pipeline] = await Promise.all([api('/api/opportunities?status=new'), api('/api/business/pipeline')]);
      const oppList = (opps.opportunities || []).slice(0, 8).map(o => `
        <div class="item"><div class="item-main">
          <div class="item-title"><span class="tag">${esc(o.kind)}</span>${esc(o.title)} <span class="tag">score ${esc(o.score)}</span></div>
          <div class="item-meta">${esc(o.description || '')}${o.deadline_at ? ' · Deadline ' + esc(timeShort(o.deadline_at)) : ''}${o.source_url ? ` · <a href="${esc(o.source_url)}" target="_blank" rel="noopener">source</a>` : ''}</div>
        </div></div>`).join('');
      const followups = (pipeline.followups_due || []).map(l => `${esc(l.name)} (${esc(l.stage)})`).join(' · ');
      box.innerHTML = (oppList || '<div class="empty">No new opportunities yet. Run a web scan (needs a search provider) or record one in chat.</div>')
        + `<div class="item-meta" style="margin-top:6px">Pipeline: ${esc(pipeline.leads_total)} lead(s) · close rate ${esc(pipeline.close_rate_percent ?? '—')}%${followups ? ` · Follow-up due: ${followups}` : ''}${(pipeline.stale_leads_14d || []).length ? ` · ${esc(pipeline.stale_leads_14d.length)} stale lead(s)` : ''}</div>`;
    } catch (err) { box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
  }
  async function refreshGuardCard() {
    const box = $('#guard-output');
    if (!box) return;
    try {
      const [legal, rep, inv, sentinel] = await Promise.all([
        api('/api/legal/matters?status=open').catch(() => ({ matters: [] })),
        api('/api/reputation/report').catch(() => ({ brands: [] })),
        api('/api/cyber/inventory').catch(() => ({ items_total: 0 })),
        api('/api/sentinel/status').catch(() => null),
      ]);
      const matters = (legal.matters || []).slice(0, 5).map(m => `${esc(m.title)}${m.deadline_at ? ' (' + esc(timeShort(m.deadline_at)) + ')' : ''}`).join(' · ');
      const flagged = (rep.brands || []).flatMap(b => (b.flagged_suspicious || []).map(m => m.title)).slice(0, 3);
      box.innerHTML =
        `<div class="item-meta">Open legal matters: <strong>${esc((legal.matters || []).length)}</strong>${matters ? ` — ${matters}` : ''}</div>`
        + `<div class="item-meta" style="margin-top:4px">Brands tracked: <strong>${esc((rep.brands || []).length)}</strong>${flagged.length ? ` · Suspicious mentions: ${flagged.map(esc).join(' · ')}` : ''}</div>`
        + `<div class="item-meta" style="margin-top:4px">Connected-systems inventory: <strong>${esc(inv.items_total ?? 0)}</strong> item(s)${(inv.reviews_overdue || []).length ? ` · ${esc(inv.reviews_overdue.length)} review(s) overdue` : ''}</div>`
        + (sentinel ? `<div class="item-meta" style="margin-top:4px">Sentinel: <strong>${esc(sentinel.level)}</strong>${sentinel.lockdown?.active ? ' · <span class="tag warn">LOCKDOWN</span>' : ''}${sentinel.blind ? ' · blind to code tampering (no baseline)' : ''} — ${esc(sentinel.detail || '')}</div>` : '');
    } catch (err) { box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
  }
  async function refreshProactiveCard() {
    const box = $('#proactive-output');
    if (!box) return;
    try {
      const d = await api('/api/proactive/alerts');
      const alerts = d.alerts || [];
      box.innerHTML = alerts.length ? alerts.slice(0, 10).map(a => `
        <div class="item"><div class="item-main">
          <div class="item-title"><span class="tag ${a.priority === 'critical' ? 'warn' : ''}">${esc(a.priority)}</span>${esc(a.title)}</div>
          <div class="item-meta">${esc(a.detail || '')}</div>
        </div></div>`).join('') : '<div class="empty">All quiet — no proactive alerts right now.</div>';
    } catch (err) { box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
  }
  async function refreshEvolutionCard() {
    const box = $('#proactive-output');
    if (!box) return;
    try {
      const r = await api('/api/evolution/report');
      const cap = r.capability_map || {};
      const rates = r.completion_rates || {};
      const unreliable = (r.tool_reliability?.unreliable_tools || []).map(t => `${esc(t.tool)} (${esc(t.success_percent)}%)`).join(' · ');
      box.innerHTML =
        `<div class="item-meta">Divisions present: <strong>${esc(cap.present_count)}/${esc(cap.total)}</strong> · Tasks completed: ${esc(rates.tasks?.completion_percent ?? '—')}% · Research sourced: ${esc(rates.research_reports?.sourced_percent ?? '—')}%</div>`
        + `<div class="item-meta" style="margin-top:4px">${esc(r.learning_summary || '')}</div>`
        + (unreliable ? `<div class="briefing-note">Least reliable tools: ${unreliable}</div>` : '')
        + `<div class="muted" style="margin-top:4px">JARVIS measures and proposes only — code and permissions change through reviewed commits and Sir's approval.</div>`;
    } catch (err) { box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
  }
  const lifeRefreshBtn = $('#life-refresh');
  if (lifeRefreshBtn) lifeRefreshBtn.addEventListener('click', refreshLifeCard);
  const habitLogBtn = $('#habit-log-btn');
  if (habitLogBtn) habitLogBtn.addEventListener('click', async () => {
    const id = $('#habit-log-select')?.value;
    if (!id) { toast('Select a habit first.'); return; }
    try { await api(`/api/life/habits/${id}/log`, { method: 'POST', body: {} }); toast('Habit logged for today.'); await refreshLifeCard(); }
    catch (err) { toast('Could not log habit: ' + err.message); }
  });
  const financeRefreshBtn = $('#finance-refresh');
  if (financeRefreshBtn) financeRefreshBtn.addEventListener('click', refreshFinanceCard);
  const expenseForm = $('#expense-form');
  if (expenseForm) expenseForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await api('/api/finance/expenses', { method: 'POST', body: {
        title: $('#expense-title').value.trim(), amount: Number($('#expense-amount').value),
        kind: $('#expense-kind').value, category: $('#expense-category').value.trim() || 'general',
      } });
      expenseForm.reset();
      toast('Recorded in the finance register.');
      await refreshFinanceCard();
    } catch (err) { toast('Could not record: ' + err.message); }
  });
  const pipelineRefreshBtn = $('#pipeline-refresh');
  if (pipelineRefreshBtn) pipelineRefreshBtn.addEventListener('click', refreshPipelineCard);
  const oppScanBtn = $('#opp-scan');
  if (oppScanBtn) oppScanBtn.addEventListener('click', async () => {
    oppScanBtn.disabled = true;
    try {
      const r = await api('/api/opportunities/scan', { method: 'POST', body: { kind: $('#opp-scan-kind').value } });
      toast(`Scan complete: ${r.found} new opportunit(ies) scored and stored.`);
      await refreshPipelineCard();
    } catch (err) { toast('Opportunity scan: ' + err.message); }
    finally { oppScanBtn.disabled = false; }
  });
  const guardRefreshBtn = $('#guard-refresh');
  if (guardRefreshBtn) guardRefreshBtn.addEventListener('click', refreshGuardCard);
  const backupBtn = $('#backup-verify-btn');
  if (backupBtn) backupBtn.addEventListener('click', async () => {
    try {
      const r = await api('/api/cyber/backup-verify');
      toast(r.ok ? `Backup verified: integrity ${r.integrity_check}, ${r.tables} tables.` : ('Backup check: ' + (r.detail || r.error || 'not ok')));
    } catch (err) { toast('Backup verify failed: ' + err.message); }
  });
  const proactiveBtn = $('#proactive-scan');
  if (proactiveBtn) proactiveBtn.addEventListener('click', async () => {
    proactiveBtn.disabled = true;
    try {
      const r = await api('/api/proactive/scan', { method: 'POST', body: {} });
      toast(`Situational scan: ${r.alert_count} alert(s), ${r.notifications_sent} new notification(s).`);
      await refreshProactiveCard();
    } catch (err) { toast('Proactive scan failed: ' + err.message); }
    finally { proactiveBtn.disabled = false; }
  });
  const evolutionBtn = $('#evolution-refresh');
  if (evolutionBtn) evolutionBtn.addEventListener('click', refreshEvolutionCard);
  async function refreshInstituteCard() {
    const box = $('#intel-output');
    if (!box) return;
    try {
      const d = await api('/api/intel/dashboard');
      const bureaus = Object.values(d.bureaus || {}).filter(b => b.active > 0)
        .map(b => `${esc(b.name.replace('Bureau of ', ''))}: ${esc(b.active)}`).join(' · ') || 'no active investigations';
      const backlog = (d.verification_backlog || []).map(i => esc(i.title)).join(' · ');
      const products = d.products_by_status || {};
      const prodLine = Object.entries(products).filter(([, n]) => n > 0)
        .map(([s, n]) => `${esc(s)} ${esc(n)}`).join(' · ') || 'none yet';
      const watchOver = (d.watch_overdue || []).map(w => esc(w.topic)).join(' · ');
      box.innerHTML =
        `<div class="item-meta">Active by bureau — ${bureaus}</div>`
        + `<div class="item-meta" style="margin-top:4px">Evidence items: <strong>${esc(d.evidence_total)}</strong> · primary-source share ${esc(Math.round((d.primary_source_share || 0) * 100))}% · Products: ${prodLine}</div>`
        + (backlog ? `<div class="briefing-note">Awaiting independent verification: ${backlog}</div>` : '')
        + (watchOver ? `<div class="briefing-note">Watch reviews overdue: ${watchOver}</div>` : '')
        + `<div class="muted" style="margin-top:4px">Evidence before conclusions — nothing publishes without independent verification. Public lawful sources only.</div>`;
    } catch (err) { box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
  }
  const intelRefreshBtn = $('#intel-refresh');
  if (intelRefreshBtn) intelRefreshBtn.addEventListener('click', refreshInstituteCard);
  const investigationForm = $('#investigation-form');
  if (investigationForm) investigationForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const subject = $('#inv-subject').value.trim();
    const question = $('#inv-question').value.trim();
    try {
      const r = await api('/api/intel/investigations', { method: 'POST', body: {
        title: subject, subject_type: $('#inv-type').value, subject_name: subject,
        question, depth: $('#inv-depth').value } });
      const inv = r.investigation || {};
      toast(`Investigation opened (${esc(inv.bureau || '')}). JARVIS assigned the bureau and source plan.`);
      investigationForm.reset();
      await refreshInstituteCard();
    } catch (err) { toast('Could not open investigation: ' + err.message); }
  });

  async function refreshStorageCard() {
    const box = $('#storage-output');
    if (!box) return;
    try {
      const r = await api('/api/storage/report');
      const dbSize = ((r.database?.size_bytes || 0) / 1024 / 1024).toFixed(1);
      const free = r.disk?.free_bytes ? (r.disk.free_bytes / 1024 / 1024 / 1024).toFixed(1) + ' GB free' : '';
      const b = r.backups || {};
      const problems = (r.problems || []).map(p => `<div class="briefing-note">${esc(p)}</div>`).join('');
      const advice = (r.advice || []).slice(0, 2).map(p => `<div class="item-meta" style="margin-top:4px">${esc(p)}</div>`).join('');
      box.innerHTML =
        `<div class="item-meta">Database: <strong>${esc(dbSize)} MB</strong> · ${esc(r.database?.tables)} tables · integrity ${esc(r.database?.integrity_check)} (${esc(r.database?.journal_mode)}) · ${free}</div>`
        + `<div class="item-meta" style="margin-top:4px">Permissions — data dir ${esc(r.permissions?.data_dir)}, session token ${esc(r.permissions?.session_token)} · Backups: ${esc(b.plain_count)} plain, ${esc(b.encrypted_count)} encrypted${b.plain_latest_age_days != null ? ` (latest ${esc(b.plain_latest_age_days)}d old)` : ''} · Backup passphrase: ${r.passphrase?.configured ? 'configured (' + esc(r.passphrase.source) + ')' : '<strong>not configured</strong>'}</div>`
        + problems + advice
        + `<div class="muted" style="margin-top:4px">Only encrypted backups (.db.enc) may leave this machine. The passphrase never passes through chat — it lives in JARVIS_BACKUP_PASSPHRASE or data/backup_passphrase (0600).</div>`;
    } catch (err) { box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
  }
  const storageRefreshBtn = $('#storage-refresh');
  if (storageRefreshBtn) storageRefreshBtn.addEventListener('click', refreshStorageCard);
  const storageEncBtn = $('#storage-encrypted-btn');
  if (storageEncBtn) storageEncBtn.addEventListener('click', async () => {
    storageEncBtn.disabled = true;
    try {
      const r = await api('/api/storage/encrypted-backup', { method: 'POST', body: {} });
      toast(`Encrypted backup created: ${r.name || 'done'}`);
    } catch (err) {
      let gated = false;
      try { gated = JSON.parse(err.message)?.approval_required === true; } catch (_) { /* plain error text */ }
      if (gated) toast('Approval requested — approve "create_encrypted_backup" in Approvals to write the encrypted copy.');
      else toast('Encrypted backup: ' + err.message);
    } finally {
      storageEncBtn.disabled = false;
      await refreshStorageCard();
    }
  });

  const newsRefreshBtn = $('#news-refresh');
  if (newsRefreshBtn) newsRefreshBtn.addEventListener('click', refreshNews);
  const newsPollBtn = $('#news-poll');
  if (newsPollBtn) newsPollBtn.addEventListener('click', async () => {
    newsPollBtn.disabled = true;
    try {
      const r = await api('/api/news/poll', { method: 'POST', body: {} });
      toast(`Feeds polled: ${r.new_items} new item(s), ${r.breaking_new} breaking.`);
      await refreshNews();
    } catch (err) { toast('News poll failed: ' + err.message); }
    finally { newsPollBtn.disabled = false; }
  });
  const newsSeenBtn = $('#news-seen');
  if (newsSeenBtn) newsSeenBtn.addEventListener('click', async () => {
    try { await api('/api/news/seen', { method: 'POST', body: {} }); await refreshNews(); }
    catch (err) { toast('Could not mark news seen: ' + err.message); }
  });
  const learningRunBtn = $('#learning-run');
  if (learningRunBtn) learningRunBtn.addEventListener('click', async () => {
    learningRunBtn.disabled = true;
    try { await api('/api/learning/review', { method: 'POST', body: {} }); await refreshLearning(); toast('Learning review saved.'); }
    catch (err) { toast('Learning review failed: ' + err.message); }
    finally { learningRunBtn.disabled = false; }
  });

  $('#mc-refresh').addEventListener('click', refreshMissionControl);

  $('#task-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await api('/api/tasks', { method: 'POST', body: {
        title: $('#task-title').value.trim(), details: $('#task-details').value.trim(),
        project_id: $('#task-project').value.trim(), due_at: localIso('#task-due'), priority: $('#task-priority').value,
      }});
      e.target.reset();
      toast('Task added, Sir.');
      refreshMissionControl(); refreshBriefing();
    } catch (err) { toast(err.message); }
  });
  $('#task-list').addEventListener('click', async (e) => {
    const complete = e.target.closest('[data-task-complete]');
    const del = e.target.closest('[data-task-delete]');
    try {
      if (complete) { await api('/api/tasks/' + complete.dataset.taskComplete, { method: 'PATCH', body: { status: 'done' } }); toast('Task completed, Sir.'); }
      else if (del) { await api('/api/tasks/' + del.dataset.taskDelete, { method: 'DELETE' }); toast('Task deleted.'); }
      else return;
      refreshMissionControl(); refreshBriefing();
    } catch (err) { toast(err.message); }
  });

  $('#mission-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await api('/api/missions', { method: 'POST', body: {
        title: $('#mission-title').value.trim(), objective: $('#mission-objective').value.trim(),
        specialist: $('#mission-specialist').value, project_id: $('#mission-project').value.trim(),
      }});
      e.target.reset();
      toast('Mission created with a step plan, Sir. Open Steps to track it.');
      refreshMissionControl();
    } catch (err) { toast(err.message); }
  });
  $('#mission-list').addEventListener('click', async (e) => {
    const load = e.target.closest('[data-mission-load]');
    const pause = e.target.closest('[data-mission-pause]');
    const del = e.target.closest('[data-mission-delete]');
    try {
      if (load) {
        const d = await api('/api/missions/' + load.dataset.missionLoad);
        renderMissionSteps(load.dataset.missionLoad, (d.mission || {}).steps || []);
      } else if (pause) {
        await api('/api/missions/' + pause.dataset.missionPause, { method: 'PATCH', body: { status: 'paused' } });
        toast('Mission paused.');
        refreshMissionControl();
      } else if (del) {
        await api('/api/missions/' + del.dataset.missionDelete, { method: 'DELETE' });
        toast('Mission deleted.');
        refreshMissionControl();
      }
    } catch (err) { toast(err.message); }
  });
  $('#mission-list').addEventListener('change', async (e) => {
    const select = e.target.closest('[data-step-status]');
    if (!select) return;
    try {
      await api(`/api/missions/${select.dataset.mission}/steps/${select.dataset.stepStatus}`, { method: 'PATCH', body: { status: select.value } });
      toast('Step updated.');
      refreshMissionControl();
    } catch (err) { toast(err.message); }
  });
  $('#mission-list').addEventListener('submit', async (e) => {
    const form = e.target.closest('.mc-step-form');
    if (!form) return;
    e.preventDefault();
    try {
      await api(`/api/missions/${form.dataset.mission}/steps`, { method: 'POST', body: {
        title: form.querySelector('.mc-step-title').value.trim(), specialist: form.querySelector('.mc-step-specialist').value, detail: '',
      }});
      toast('Step added.');
      refreshMissionControl();
    } catch (err) { toast(err.message); }
  });

  $('#workflow-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    let definition;
    try { definition = JSON.parse($('#workflow-def').value); }
    catch { toast('Workflow definition is not valid JSON.'); return; }
    try {
      const d = await api('/api/workflows', { method: 'POST', body: {
        name: $('#workflow-name').value.trim(), description: $('#workflow-desc').value.trim(), definition,
      }});
      if (!showApprovalPreview($('#workflow-preview'), d, refreshMissionControl)) {
        toast('Workflow created, Sir.');
        refreshMissionControl();
      }
      await refreshApprovals();
    } catch (err) { toast(err.message); }
  });
  $('#workflow-list').addEventListener('click', async (e) => {
    const run = e.target.closest('[data-workflow-run]');
    const del = e.target.closest('[data-workflow-delete]');
    try {
      if (run) {
        const d = await api('/api/workflows/' + encodeURIComponent(run.dataset.workflowRun) + '/run', { method: 'POST' });
        if (!showApprovalPreview($('#workflow-preview'), d, refreshMissionControl)) toast('Workflow finished, Sir.');
      } else if (del) {
        const d = await api('/api/workflows/' + encodeURIComponent(del.dataset.workflowDelete), { method: 'DELETE' });
        if (!showApprovalPreview($('#workflow-preview'), d, refreshMissionControl)) toast('Workflow deleted.');
      } else return;
      await refreshApprovals();
    } catch (err) { toast(err.message); }
  });

  $('#asset-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await api('/api/assets', { method: 'POST', body: {
        name: $('#asset-name').value.trim(), kind: $('#asset-kind').value, location: $('#asset-location').value.trim(),
        status: $('#asset-status').value, telemetry: {}, maintenance_due_at: localIso('#asset-due'), notes: '',
      }});
      e.target.reset();
      toast('Equipment registered, Sir.');
      refreshMissionControl(); refreshBriefing();
    } catch (err) { toast(err.message); }
  });
  $('#asset-list').addEventListener('click', async (e) => {
    const del = e.target.closest('[data-asset-delete]');
    if (!del) return;
    try { await api('/api/assets/' + del.dataset.assetDelete, { method: 'DELETE' }); toast('Equipment removed from the register.'); refreshMissionControl(); }
    catch (err) { toast(err.message); }
  });
  $('#asset-event-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const target = $('#asset-event-target').value;
    if (!target) { toast('Select equipment first.'); return; }
    try {
      await api(`/api/assets/${target}/events`, { method: 'POST', body: {
        event_type: 'update', message: $('#asset-event-message').value.trim(), data: {}, telemetry: null,
        status: $('#asset-event-status').value || null,
      }});
      $('#asset-event-message').value = '';
      toast('Equipment event recorded.');
      refreshMissionControl();
    } catch (err) { toast(err.message); }
  });

  $('#contact-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await api('/api/contacts', { method: 'POST', body: {
        name: $('#contact-name').value.trim(), email: $('#contact-email').value.trim(), phone: $('#contact-phone').value.trim(),
        organization: $('#contact-org').value.trim(), notes: $('#contact-notes').value.trim(),
      }});
      e.target.reset();
      toast('Contact added, Sir.');
      refreshMissionControl();
    } catch (err) { toast(err.message); }
  });
  $('#contact-list').addEventListener('click', async (e) => {
    const del = e.target.closest('[data-contact-delete]');
    if (!del) return;
    try { await api('/api/contacts/' + del.dataset.contactDelete, { method: 'DELETE' }); toast('Contact deleted.'); refreshMissionControl(); }
    catch (err) { toast(err.message); }
  });

  function renderResearch(content) {
    const findings = (content.findings || []).map(f => `<li>${esc(f.text)} <span class="item-meta">${esc(f.citation || '')}</span></li>`).join('');
    const gaps = (content.gaps || []).map(g => `<li>${esc(g)}</li>`).join('');
    return `<div class="card"><div class="item-title">${esc(content.question || 'Research')}</div>
      <div class="item-meta">${content.source_count ?? 0} source(s) · ${esc(content.generated_at || '')}</div>
      <h4>Findings</h4>${findings ? '<ul>' + findings + '</ul>' : '<div class="muted">No findings were supported by the sources.</div>'}
      ${gaps ? '<h4>Gaps</h4><ul>' + gaps + '</ul>' : ''}</div>`;
  }
  $('#research-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const box = $('#research-result');
    box.innerHTML = '<div class="muted">Researching across local records and the web…</div>';
    try {
      const d = await api('/api/research', { method: 'POST', body: { question: $('#research-q').value.trim(), max_sources: 5, fetch_pages: 3 } });
      box.innerHTML = renderResearch(d.report_content || {});
      refreshMissionControl();
    } catch (err) { box.innerHTML = `<div class="error">${esc(err.message)}</div>`; }
  });
  $('#research-list').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-report-load]');
    if (!btn) return;
    try {
      const d = await api('/api/research/' + btn.dataset.reportLoad);
      $('#research-result').innerHTML = renderResearch((d.report || {}).content || {});
    } catch (err) { toast(err.message); }
  });

  async function refreshSystemIntelligence() {
    const box = $('#mc-system-output');
    box.innerHTML = '<div class="muted">Checking host, security posture and self-diagnostics…</div>';
    try {
      const [sys, audit, diag] = await Promise.all([
        api('/api/system/status?top=5'), api('/api/security/audit'), api('/api/system/diagnostics'),
      ]);
      const s = sys.system || {}; const a = audit.audit || {}; const g = diag.diagnostics || {};
      const findings = (a.findings || []).map(f => `<li><strong>${esc(f.name)}</strong> (${esc(f.status)}): ${esc(f.detail)}</li>`).join('');
      const backlog = (g.improvement_backlog || []).slice(0, 5).map(i => `<li><strong>${esc(i.priority)}</strong>: ${esc(i.title)} — ${esc(i.evidence)}</li>`).join('');
      const pkgs = Object.entries(g.packages || {}).map(([k, v]) => `<span class="tag ${v ? '' : 'warn'}">${esc(k)}: ${v ? 'installed' : 'missing'}</span>`).join(' ');
      box.innerHTML = `
        <div class="briefing-grid">
          ${mcCard('CPU', s.cpu?.percent != null ? s.cpu.percent + '%' : '—', `${s.cpu?.logical || 0} logical core(s)`)}
          ${mcCard('Memory used', s.memory?.percent_used != null ? s.memory.percent_used + '%' : '—', s.os ? `${esc(s.os.system)} · Python ${esc(s.os.python)}` : '')}
          ${mcCard('Security posture', a.posture || 'unknown', `${a.summary?.ok ?? 0} ok · ${a.summary?.warn ?? 0} warn · ${a.summary?.fail ?? 0} fail`)}
          ${mcCard('Database', g.database?.ok ? 'Healthy' : 'Check needed', `${g.tool_log?.failures_sampled ?? 0} failure-like log entries sampled`)}
        </div>
        <div style="margin-top:10px">${pkgs}</div>
        ${findings ? '<h4>Findings</h4><ul>' + findings + '</ul>' : '<div class="muted" style="margin-top:8px">No security findings, Sir.</div>'}
        ${backlog ? '<h4>Improvement backlog</h4><ul>' + backlog + '</ul>' : ''}`;
    } catch (err) { box.innerHTML = `<div class="error">${esc(err.message)}</div>`; }
  }
  $('#mc-system-refresh').addEventListener('click', refreshSystemIntelligence);

  async function refreshHome() {
    const box = $('#home-output');
    box.innerHTML = '<div class="muted">Checking Home Assistant…</div>';
    try {
      const st = await api('/api/home/status');
      if (!st.configured) { box.innerHTML = `<div class="muted">${esc(st.detail)}</div>`; return; }
      if (!st.reachable) { box.innerHTML = `<div class="error">Configured at ${esc(st.url)} but unreachable: ${esc(st.detail)}</div>`; return; }
      const d = await api('/api/home/entities?limit=30');
      const rows = (d.entities || []).map(en => `<div class="item"><div class="item-main"><div class="item-title">${esc(en.entity_id)}</div><div class="item-meta">State: ${esc(en.state)}${en.friendly_name ? ' · ' + esc(en.friendly_name) : ''}${en.unit ? ' · ' + esc(en.unit) : ''}</div></div></div>`).join('');
      box.innerHTML = `<div class="muted">${esc(st.detail)} · ${esc(d.count ?? 0)} entities shown</div><div class="list" style="margin-top:10px">${rows || '<div class="empty">No entities matched.</div>'}</div>`;
    } catch (err) { box.innerHTML = `<div class="error">${esc(err.message)}</div>`; }
  }
  $('#home-refresh').addEventListener('click', refreshHome);
  $('#home-service-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    let data = {};
    const raw = $('#home-data').value.trim();
    if (raw) { try { data = JSON.parse(raw); } catch { toast('Service data is not valid JSON.'); return; } }
    try {
      const d = await api('/api/home/service', { method: 'POST', body: {
        domain: $('#home-domain').value.trim(), service: $('#home-service').value.trim(),
        entity_id: $('#home-entity').value.trim(), data,
      }});
      if (!showApprovalPreview($('#home-preview'), d, refreshHome)) toast('Home Assistant call completed.');
      await refreshApprovals();
    } catch (err) { toast(err.message); }
  });

  async function refreshBrowserStatus() {
    try {
      const st = await api('/api/browser/status');
      $('#browser-output').innerHTML = `<div class="muted">${st.available ? 'Browser automation ready, Sir.' : esc(st.detail)}</div>`;
      return st;
    } catch (err) { $('#browser-output').innerHTML = `<div class="error">${esc(err.message)}</div>`; }
  }
  $('#browser-refresh').addEventListener('click', refreshBrowserStatus);
  $('#browser-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const box = $('#browser-output');
    box.innerHTML = '<div class="muted">Opening the page in Chromium…</div>';
    try {
      const d = await api('/api/browser/snapshot', { method: 'POST', body: { url: $('#browser-url').value.trim() } });
      const links = (d.links || []).slice(0, 15).map(l => `<li>${esc(l.text || l.href)} — ${esc(l.href)}</li>`).join('');
      box.innerHTML = `<div class="item-title">${esc(d.title || d.url)}</div><pre>${esc((d.text || '').slice(0, 4000))}</pre>${links ? '<h4>Links</h4><ul>' + links + '</ul>' : ''}`;
    } catch (err) { box.innerHTML = `<div class="error">${esc(err.message)}</div>`; }
  });

  // ---- Backups ----
  async function refreshBackups() {
    try {
      const d = await api('/api/backups');
      const rows = d.backups || [];
      $('#backup-list').innerHTML = rows.length ? rows.map(bk => `
        <div class="item"><div class="item-main">
          <div class="item-title">${esc(bk.name)}</div>
          <div class="item-meta">${bk.size} bytes · ${timeShort(bk.created_at)}</div>
        </div><div class="item-actions"><button class="btn small danger" data-restore="${esc(bk.name)}">Restore</button></div></div>`).join('')
        : '<div class="muted">No backups yet. Take one before big changes.</div>';
    } catch {}
  }
  $('#backup-btn').addEventListener('click', async () => {
    try {
      const d = await api('/api/backup', { method: 'POST' });
      toast('Backup saved: ' + d.backup.name);
      await refreshBackups();
    } catch (err) { toast(err.message); }
  });
  $('#backup-list').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-restore]');
    if (!btn) return;
    const phrase = prompt('Restore replaces the current database. Type RESTORE BACKUP to confirm:');
    if (phrase === null) return;
    try {
      await api('/api/backups/' + encodeURIComponent(btn.dataset.restore) + '/restore', { method: 'POST', body: { phrase } });
      toast('Database restored from backup.');
      entered = false;
      await Promise.all([loadMessages(), refreshAll(), refreshBriefing()]);
    } catch (err) { toast(err.message); }
  });

  // ---- MCP status ----
  async function refreshMcp(force = false) {
    const box = $('#mcp-list');
    if (!box) return;
    box.innerHTML = '<div class="muted">Discovering MCP tools (this starts the configured servers briefly)…</div>';
    try {
      const d = await api('/api/mcp' + (force ? '?force=1' : ''));
      const servers = d.configured || [];
      const tools = d.tools || [];
      box.innerHTML = (servers.length ? servers.map(s => `<div class="item"><div class="item-main"><div class="item-title">${esc(s.name)}</div><div class="item-meta">${esc(s.command)} ${esc((s.args || []).join(' '))}</div></div></div>`).join('') : '<div class="muted">No MCP servers configured. Copy <code>mcp_servers.example.json</code> to <code>data/mcp_servers.json</code> and edit the paths.</div>')
        + (tools.length ? tools.map(t => `<div class="item"><div class="item-main"><div class="item-title"><span class="tag ${t.read_only ? '' : 'warn'}">${t.read_only ? 'read-only' : 'needs approval'}</span>${esc(t.server)} / ${esc(t.tool)}</div><div class="item-meta">${esc(t.description || '')}</div></div></div>`).join('') : '')
        + (d.errors || []).map(x => `<div class="briefing-note">${esc(x)}</div>`).join('')
        + (!d.mcp_installed && servers.length ? '<div class="briefing-note">The Python mcp package is not installed on this machine (pip install -r requirements-local.txt).</div>' : '');
    } catch (err) {
      box.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  }
  $('#mcp-refresh').addEventListener('click', () => refreshMcp(true));

  // ---- Connection awareness, offline flush, PWA install ----
  window.addEventListener('online', () => { updateConnPill(); toast('Back online.'); flushPendingChat(); });
  window.addEventListener('offline', () => { updateConnPill(); toast('You are offline. Messages will queue on this device.'); });
  let deferredInstall = null;
  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();
    deferredInstall = e;
    const btn = $('#install-btn');
    if (btn) btn.classList.remove('hidden');
  });
  const installBtn = $('#install-btn');
  if (installBtn) installBtn.addEventListener('click', async () => {
    if (!deferredInstall) return;
    deferredInstall.prompt();
    try { await deferredInstall.userChoice; } catch {}
    deferredInstall = null;
    installBtn.classList.add('hidden');
  });
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/service-worker.js').catch(() => {});
  }
  updateConnPill();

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
