/**
 * app.js — YouTubeScheduler Frontend Logic
 */

'use strict';

const API = '';
const REFRESH_MS = 8000;

let accounts              = [];
let allVideos             = [];
let activeAccount         = '';
let activeConfigAccount   = null;
let activeFilter          = 'all';
let countdownTarget       = null;
let countdownTimer        = null;
let autoRefreshTimer      = null;
let notifiedEmptyChannels = new Set();


// ══════════════════════════════════════════════════════════════════════════
//  PAGE NAVIGATION
// ══════════════════════════════════════════════════════════════════════════

function showPage(pageId) {
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));

  document.getElementById('page-' + pageId).classList.add('active');
  document.getElementById('nav-' + pageId).classList.add('active');

  if (pageId === 'dashboard') loadDashboard();
  if (pageId === 'queue')     loadQueue();
  if (pageId === 'logs')      loadLogs();
  if (pageId === 'settings')  { activeConfigAccount = null; loadSettings(); }
}

async function reloadCurrentPage() {
  const activePage = document.querySelector('.page.active')?.id || 'page-dashboard';
  if (activePage === 'page-dashboard') await loadDashboard();
  else if (activePage === 'page-queue') await loadQueue();
  else if (activePage === 'page-logs') await loadLogs();
  else if (activePage === 'page-settings' && !activeConfigAccount) await loadSettings();
  showToast('🔄 Refreshed!', 'success', 1500);
}


// ══════════════════════════════════════════════════════════════════════════
//  API HELPERS
// ══════════════════════════════════════════════════════════════════════════

async function apiFetch(path, options = {}) {
  try {
    const res = await fetch(API + path, {
      headers: { 'Content-Type': 'application/json' },
      ...options,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));
    return { ok: true, data };
  } catch (err) {
    return { ok: false, error: err.message };
  }
}

async function apiGet(path)        { return apiFetch(path); }
async function apiPost(path, body) { return apiFetch(path, { method: 'POST', body: JSON.stringify(body) }); }
async function apiDelete(path)     { return apiFetch(path, { method: 'DELETE' }); }


// ══════════════════════════════════════════════════════════════════════════
//  CHANNEL SELECTOR EVENT HANDLERS
// ══════════════════════════════════════════════════════════════════════════

function onDashboardAccountChange() {
  activeAccount = document.getElementById('dashboardAccountSelector').value;
  const qSel = document.getElementById('queueAccountSelector');
  if (qSel) qSel.value = activeAccount;
  loadDashboard();
}

function openChannelDashboard(channelId) {
  activeAccount = channelId;
  const dSel = document.getElementById('dashboardAccountSelector');
  const qSel = document.getElementById('queueAccountSelector');
  if (dSel) dSel.value = channelId;
  if (qSel) qSel.value = channelId;
  loadDashboard();
}

function backToAllChannels() {
  activeAccount = '';
  const dSel = document.getElementById('dashboardAccountSelector');
  const qSel = document.getElementById('queueAccountSelector');
  if (dSel) dSel.value = '';
  if (qSel) qSel.value = '';
  loadDashboard();
}

function onQueueAccountChange() {
  activeAccount = document.getElementById('queueAccountSelector').value;
  const dSel = document.getElementById('dashboardAccountSelector');
  if (dSel) dSel.value = activeAccount;
  updateQueueFolderInput();
  loadQueue();
}

function updateQueueFolderInput() {
  const folderInput = document.getElementById('folderInput');
  if (!folderInput) return;

  if (activeAccount) {
    const acc = accounts.find(a => a.username === activeAccount);
    folderInput.value = (acc && acc.video_folder) ? acc.video_folder : '';
  } else {
    folderInput.value = '';
  }
}


// ══════════════════════════════════════════════════════════════════════════
//  DASHBOARD
// ══════════════════════════════════════════════════════════════════════════

function formatPrivacyLabel(priv) {
  if (priv === 'public') return '🌐 Public (Direct)';
  if (priv === 'private') return '🔐 Private';
  return '🔒 Unlisted';
}

async function loadDashboard() {
  await fetchAccountsDataOnly();

  const overviewEl = document.getElementById('dashboardChannelsOverview');
  const detailEl   = document.getElementById('dashboardChannelDetail');
  const backBtn    = document.getElementById('btnBackAllChannels');

  if (!activeAccount) {
    if (overviewEl) overviewEl.style.display = 'block';
    if (detailEl)   detailEl.style.display   = 'none';
    if (backBtn)    backBtn.style.display    = 'none';
    renderDashboardChannelCards();
    const resOverview = await apiGet('/api/dashboard');
    if (resOverview.ok) {
      updateSchedulerUI(resOverview.data.scheduler);
      updateNetworkBanner(resOverview.data.internet_online !== false);
    }
    loadRecentLogs();
    return;
  }

  if (overviewEl) overviewEl.style.display = 'none';
  if (detailEl)   detailEl.style.display   = 'block';
  if (backBtn)    backBtn.style.display    = 'inline-flex';

  const url = `/api/dashboard?username=${encodeURIComponent(activeAccount)}`;
  const result = await apiGet(url);
  if (!result.ok) { showToast('Failed to load dashboard.', 'error'); return; }

  const { stats, scheduler, settings, internet_online = true } = result.data;
  updateNetworkBanner(internet_online);

  setText('statPending',  stats.pending  ?? '0');
  setText('statUploaded', stats.uploaded ?? '0');
  setText('statFailed',   stats.failed   ?? '0');

  const infoPic = document.getElementById('infoProfilePic');

  if (activeAccount) {
    const activeAcc = accounts.find(a => a.username === activeAccount);
    const channelName = activeAcc ? activeAcc.page_name : settings.account;

    setText('infoFolder',  settings.video_folder || 'Not set');
    setText('infoAccount', `📺 ${channelName}`);
    setText('infoPrivacy', formatPrivacyLabel(settings.privacy_status));

    if (infoPic) {
      infoPic.src = `/api/accounts/${encodeURIComponent(settings.account)}/profile-pic?t=` + Date.now();
      infoPic.onerror = function() { this.onerror = null; this.src = '/static/logo.png'; };
      infoPic.style.display = 'block';
    }

    setText('infoDelay', `${settings.min_delay} – ${settings.max_delay} min`);
    setText('infoAction',
      settings.after_upload === 'delete'
        ? '🗑️ Delete after upload'
        : '📦 Move to Uploaded folder'
    );
  } else {
    setText('infoFolder',  'Configured per-channel');
    setText('infoAccount', 'All Channels (Overview)');
    setText('infoPrivacy', 'Configured per-channel');

    if (infoPic) infoPic.style.display = 'none';

    setText('infoDelay',  'Configured per-channel');
    setText('infoAction', 'Configured per-channel');
  }

  setText('infoProxy', settings.current_proxy ? `${settings.current_proxy} (${settings.proxies_count} loaded)` : `None (${settings.proxies_count} loaded)`);

  if (stats.last_uploaded) {
    const t = formatDateTime(stats.last_uploaded.upload_time);
    setText('infoLastUpload', `${stats.last_uploaded.filename} (${t})`);
  } else {
    setText('infoLastUpload', '—');
  }

  updateSchedulerUI(scheduler);

  if (scheduler.next_upload_time) {
    countdownTarget = new Date(scheduler.next_upload_time);
    startCountdown();
  } else {
    countdownTarget = null;
    stopCountdown();
    setText('statCountdown', '—');

    if (activeAccount) {
      setText('statNextTime', scheduler.running ? (scheduler.status_message || 'Monitoring folder…') : 'Scheduler not running');
    } else {
      const runningAcc = accounts.find(a => a.running);
      setText('statNextTime', runningAcc ? 'Some monitors are active. Select channel for details.' : 'All schedulers are stopped.');
    }
  }

  loadRecentLogs();
}

function renderDashboardChannelCards() {
  const grid = document.getElementById('dashboardChannelsGrid');
  if (!grid) return;

  if (!accounts.length) {
    grid.innerHTML = `
      <div class="card" style="grid-column: 1 / -1; text-align: center; padding: 40px;">
        <div style="font-size: 40px; margin-bottom: 12px;">📺</div>
        <h3 style="margin-bottom: 8px;">No Connected YouTube Channels</h3>
        <p style="color: var(--text-muted); margin-bottom: 18px;">Go to Settings and connect your YouTube channel(s) to get started.</p>
        <button class="btn btn-primary" onclick="showPage('settings')">⚙️ Go to Settings</button>
      </div>
    `;
    return;
  }

  grid.innerHTML = accounts.map(acc => {
    const isEmptyQueue = (acc.pending_count === 0) && (acc.running || acc.video_folder);
    const hasFailed = (acc.failed_count || 0) > 0;
    const privLabel = formatPrivacyLabel(acc.privacy_status || 'unlisted');
    const statusStr = acc.running ? (acc.paused ? '⏸ Paused' : '🟢 Running') : '🔴 Stopped';
    let emptyBanner = '';
    if (isEmptyQueue && hasFailed) {
      emptyBanner = `<div class="empty-queue-alert" style="margin-top: 10px;">⚠️ ${acc.failed_count} video(s) failed to upload</div>`;
    } else if (isEmptyQueue) {
      emptyBanner = `<div class="empty-queue-alert" style="margin-top: 10px;">🚨 Boss, you have no video yet now</div>`;
    }

    return `
      <div class="account-card ${isEmptyQueue ? 'empty-queue' : ''}"
           onclick="openChannelDashboard('${escHtml(acc.username)}')"
           style="cursor: pointer; transition: transform 0.18s ease;">
        <div class="account-card-header">
          <img class="account-card-pic" src="/api/accounts/${encodeURIComponent(acc.username)}/profile-pic?t=${Date.now()}" onerror="this.onerror=null; this.src='/static/logo.png';" />
          <div class="account-card-info">
            <div class="account-card-username" title="${escHtml(acc.page_name)}">📺 ${escHtml(acc.page_name)}</div>
            <div class="account-card-status">${privLabel} • ${statusStr}</div>
          </div>
        </div>
        <div style="margin-top: 12px; font-size: 12px; color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
          📁 ${escHtml(acc.video_folder || 'Folder not set')}
        </div>
        ${emptyBanner}
        <div style="margin-top: 14px; display: flex; justify-content: space-between; align-items: center;">
          <span style="font-size: 12px; color: var(--text-secondary);">Pending: <strong>${acc.pending_count ?? 0}</strong></span>
          <span class="btn btn-outline btn-sm" style="pointer-events: none;">Open Channel →</span>
        </div>
      </div>
    `;
  }).join('');
}

async function loadRecentLogs() {
  const result = await apiGet('/api/logs?limit=8');
  if (!result.ok) return;
  renderLogs(result.data.logs, 'dashRecentLogs', 8);
}

async function manualRefreshDashboard() {
  await loadDashboard();
  showToast('Dashboard refreshed!', 'success', 1500);
}

function updateNetworkBanner(isOnline) {
  const banner = document.getElementById('offlineBanner');
  const txt = document.getElementById('statusText');
  const dot = document.getElementById('statusDot');
  if (!isOnline) {
    if (banner) banner.classList.add('show');
    if (dot) dot.className = 'status-dot error';
    if (txt) txt.textContent = 'Offline';
  } else {
    if (banner) banner.classList.remove('show');
  }
}

function updateSchedulerUI(scheduler) {
  const dot  = document.getElementById('statusDot');
  const txt  = document.getElementById('statusText');
  const info = document.getElementById('infoStatus');

  const { running, paused, status_message } = scheduler;

  dot.className = 'status-dot';
  if (running && !paused) { dot.classList.add('running');  txt.textContent = 'Running'; }
  else if (paused)        { dot.classList.add('paused');   txt.textContent = 'Paused'; }
  else                    { dot.classList.add('stopped');  txt.textContent = 'Stopped'; }

  if (activeAccount) {
    if (info) info.textContent = status_message || 'Idle';
    setDisabled('btnStart',  running);
    setDisabled('btnPause',  !running || paused);
    setDisabled('btnResume', !paused);
    setDisabled('btnStop',   !running);
  } else {
    const activeLoops = accounts.filter(a => a.running).length;
    const totalLoops = accounts.length;

    if (info) {
      info.textContent = activeLoops > 0
        ? `${activeLoops} of ${totalLoops} active monitors`
        : 'All schedulers are stopped';
    }

    if (activeLoops > 0) {
      dot.className = 'status-dot running';
      txt.textContent = `${activeLoops} Running`;
    } else {
      dot.className = 'status-dot stopped';
      txt.textContent = 'Stopped';
    }

    setDisabled('btnStart',  true);
    setDisabled('btnPause',  true);
    setDisabled('btnResume', true);
    setDisabled('btnStop',   true);
  }
}

function startCountdown() {
  if (countdownTimer) clearInterval(countdownTimer);
  tickCountdown();
  countdownTimer = setInterval(tickCountdown, 1000);
}

function stopCountdown() {
  if (countdownTimer) { clearInterval(countdownTimer); countdownTimer = null; }
}

function tickCountdown() {
  if (!countdownTarget) { stopCountdown(); return; }
  const diff = Math.max(0, countdownTarget - Date.now());
  const h    = Math.floor(diff / 3_600_000);
  const m    = Math.floor((diff % 3_600_000) / 60_000);
  const s    = Math.floor((diff % 60_000) / 1000);
  const hms  = [h, m, s].map(n => String(n).padStart(2, '0')).join(':');

  setText('statCountdown', hms);
  setText('statNextTime',  `Next upload at ${countdownTarget.toLocaleTimeString()}`);
  if (diff === 0) stopCountdown();
}


// ══════════════════════════════════════════════════════════════════════════
//  SCHEDULER CONTROLS
// ══════════════════════════════════════════════════════════════════════════

async function schedulerAction(action) {
  if (!activeAccount) {
    showToast('Please select a specific YouTube Channel from the dropdown first.', 'warning');
    return;
  }

  const result = await apiPost(`/api/accounts/${encodeURIComponent(activeAccount)}/scheduler/${action}`);
  if (result.ok) {
    showToast(result.data.message, result.data.ok ? 'success' : 'warning');
    await loadDashboard();
  } else {
    showToast(`Error: ${result.error}`, 'error');
  }
}

async function accountSchedulerAction(username, action) {
  const result = await apiPost(`/api/accounts/${encodeURIComponent(username)}/scheduler/${action}`);
  if (result.ok) {
    showToast(result.data.message, result.data.ok ? 'success' : 'warning');
    await loadAccounts();

    if (activeAccount === username || !activeAccount) {
      const activePage = document.querySelector('.page.active')?.id;
      if (activePage === 'page-dashboard') loadDashboard();
    }
  } else {
    showToast(`Error: ${result.error}`, 'error');
  }
}


// ══════════════════════════════════════════════════════════════════════════
//  FOLDER + RESCAN
// ══════════════════════════════════════════════════════════════════════════

async function setFolder() {
  if (!activeAccount) {
    showToast('Please select a specific YouTube Channel from the dropdown first.', 'warning');
    return;
  }

  const path = document.getElementById('folderInput').value.trim();
  if (!path) { showToast('Please enter a folder path.', 'warning'); return; }

  const result = await apiPost(`/api/accounts/${encodeURIComponent(activeAccount)}/folder`, { folder_path: path });
  if (result.ok) {
    showToast(result.data.message, 'success');
    loadQueue();
    loadDashboard();
  } else {
    showToast(`Error: ${result.error}`, 'error');
  }
}

async function rescanFolder() {
  const url = activeAccount ? `/api/videos/rescan?username=${encodeURIComponent(activeAccount)}` : '/api/videos/rescan';
  const result = await apiPost(url);
  if (result.ok) {
    showToast(result.data.message, 'success');
    loadQueue();
    loadDashboard();
  } else {
    showToast(`Error: ${result.error}`, 'error');
  }
}

async function browseFolder(inputId) {
  showToast('Opening folder browser...', 'info', 2000);
  const result = await apiPost('/api/choose-folder');
  if (result.ok && result.data.ok) {
    setVal(inputId, result.data.path);
    showToast('Folder selected!', 'success');
  } else if (result.data && result.data.message) {
    if (result.data.message !== 'Selection cancelled.') {
      showToast(result.data.message, 'warning');
    }
  } else {
    showToast(`Error: ${result.error || 'Failed to open folder picker.'}`, 'error');
  }
}


// ══════════════════════════════════════════════════════════════════════════
//  VIDEO QUEUE
// ══════════════════════════════════════════════════════════════════════════

async function loadQueue() {
  await fetchAccountsDataOnly();
  updateQueueFolderInput();

  const url = activeAccount ? `/api/videos?username=${encodeURIComponent(activeAccount)}` : '/api/videos';
  const result = await apiGet(url);
  if (!result.ok) { showToast('Failed to load queue.', 'error'); return; }

  allVideos = result.data.videos;
  renderQueue();
}

function filterQueue(status) {
  activeFilter = status;
  ['all', 'pending', 'uploaded', 'failed'].forEach(f => {
    const btn = document.getElementById('filter-' + f);
    if (btn) btn.style.borderColor = (f === status) ? 'var(--yt-1)' : '';
  });
  renderQueue();
}

function renderQueue() {
  const tbody = document.getElementById('queueTableBody');
  const videos = activeFilter === 'all'
    ? allVideos
    : allVideos.filter(v => v.status === activeFilter);

  if (!videos.length) {
    tbody.innerHTML = `
      <tr><td colspan="7">
        <div class="empty-state">
          <div class="empty-icon">🎞️</div>
          <h3>No videos found</h3>
          <p>${activeFilter === 'all' ? 'Select a monitored folder to queue your videos.' : `No ${activeFilter} videos.`}</p>
        </div>
      </td></tr>`;
    return;
  }

  tbody.innerHTML = videos.map((v, i) => {
    const acc = accounts.find(a => a.username === v.account_username);
    const channelName = acc ? acc.page_name : v.account_username;
    const publishBtn = (v.status === 'uploaded' && v.youtube_video_id)
      ? `<button class="btn btn-success btn-sm" onclick="publishVideo(${v.id})" title="Make Public on YouTube" style="margin-right:4px">🌐 Publish</button>`
      : '';

    return `
      <tr>
        <td style="color:var(--text-muted)">${i + 1}</td>
        <td>
          <div style="font-weight: 600; color: var(--text-primary); margin-bottom: 2px;">${escHtml(v.filename)}</div>
          <div style="font-size: 11px; color: var(--text-muted);" title="${escHtml(v.filepath)}">
            📺 ${escHtml(channelName)} • ${escHtml(v.filepath)}
          </div>
        </td>
        <td>${statusPill(v.status)}</td>
        <td style="text-align:center">${v.retry_count}</td>
        <td>${v.upload_time ? formatDateTime(v.upload_time) : '—'}</td>
        <td style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text-muted)"
            title="${escHtml(v.caption || '')}">
          ${escHtml((v.caption || '—').substring(0, 60))}${(v.caption || '').length > 60 ? '…' : ''}
        </td>
        <td style="white-space:nowrap">
          ${publishBtn}
          <button class="btn btn-danger btn-sm" onclick="removeVideo(${v.id})" title="Remove from queue">✕</button>
        </td>
      </tr>
    `;
  }).join('');
}

async function publishVideo(mediaId) {
  if (!confirm('Set this YouTube video to PUBLIC now?')) return;
  showToast('Publishing video on YouTube...', 'info');
  const result = await apiPost(`/api/videos/${mediaId}/publish`, { privacy_status: 'public' });
  if (result.ok && result.data.ok) {
    showToast('✅ ' + result.data.message, 'success');
  } else {
    showToast('❌ ' + (result.data?.message || result.error || 'Publish failed'), 'error');
  }
}

async function removeVideo(id) {
  if (!confirm('Remove this video from the queue? (The actual file will NOT be deleted.)')) return;
  const result = await apiDelete(`/api/videos/${id}`);
  if (result.ok) {
    showToast('Video removed from queue.', 'info');
    loadQueue();
    loadDashboard();
  } else {
    showToast(`Error: ${result.error}`, 'error');
  }
}

async function clearQueue() {
  const confirmMsg = activeAccount
    ? `Remove all videos for this channel from the queue? (The actual files will NOT be deleted.)`
    : 'Remove all videos for ALL channels from the queue? (The actual files will NOT be deleted.)';
  if (!confirm(confirmMsg)) return;

  const url = activeAccount ? `/api/videos/clear?username=${encodeURIComponent(activeAccount)}` : '/api/videos/clear';
  const result = await apiPost(url);
  if (result.ok && result.data.ok) {
    showToast(result.data.message, 'success');
    loadQueue();
    loadDashboard();
  } else {
    showToast(`Error: ${result.error || result.data?.message}`, 'error');
  }
}

function statusPill(status) {
  const map = {
    pending:   '<span class="pill pill-pending">⏳ Pending</span>',
    uploading: '<span class="pill pill-uploading">⬆ Uploading</span>',
    uploaded:  '<span class="pill pill-uploaded">✅ Done</span>',
    failed:    '<span class="pill pill-failed">❌ Failed</span>',
  };
  return map[status] || `<span class="pill">${status}</span>`;
}


// ══════════════════════════════════════════════════════════════════════════
//  LOGS
// ══════════════════════════════════════════════════════════════════════════

async function loadLogs() {
  const result = await apiGet('/api/logs?limit=100');
  if (!result.ok) { showToast('Failed to load logs.', 'error'); return; }
  renderLogs(result.data.logs, 'logList', 100);
}

function renderLogs(logs, containerId, limit) {
  const container = document.getElementById(containerId);
  if (!logs.length) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">📭</div>
        <h3>No logs yet</h3>
        <p>Activity logs will appear here.</p>
      </div>`;
    return;
  }

  container.innerHTML = logs.slice(0, limit).map(log => `
    <div class="log-entry log-${escHtml(log.level)}">
      <span class="log-time">${formatDateTime(log.created_at)}</span>
      <span class="log-level">${escHtml(log.level)}</span>
      <span class="log-msg">${escHtml(log.message)}</span>
    </div>
  `).join('');
}

async function clearLogs() {
  if (!confirm('Clear all activity logs?')) return;
  const result = await apiDelete('/api/logs');
  if (result.ok) {
    showToast('Logs cleared.', 'info');
    loadLogs();
  } else {
    showToast(`Error: ${result.error}`, 'error');
  }
}


// ══════════════════════════════════════════════════════════════════════════
//  SETTINGS & CHANNEL MANAGEMENT
// ══════════════════════════════════════════════════════════════════════════

async function loadSettings() {
  await loadAccounts();
  await loadGlobalSettings();
  await loadBrowserProfiles();
  const result = await apiGet('/api/dashboard');
  if (result.ok) {
    const { settings } = result.data;
    setText('settingsProxyCount', settings.proxies_count ?? '0');
    setText('settingsActiveProxy', settings.current_proxy ?? 'None');
  }
}

async function loadBrowserProfiles() {
  const sel = document.getElementById('importBrowserProfileSelect');
  if (!sel) return;
  const result = await apiGet('/api/browser-profiles');
  if (!result.ok) {
    sel.innerHTML = '<option value="">Failed to load profiles</option>';
    return;
  }
  const { chrome = [], firefox = [], last_used_chrome = '' } = result.data;
  const opts = [];
  chrome.forEach(p => {
    const tag = (p === last_used_chrome) ? ' (Last Used)' : '';
    opts.push(`<option value="chrome|${escHtml(p)}">🌐 Chrome — ${escHtml(p)}${tag}</option>`);
  });
  firefox.forEach((p, idx) => {
    const tag = (idx === 0) ? ' (Last Used)' : '';
    opts.push(`<option value="firefox|${escHtml(p)}">🦊 Firefox — ${escHtml(p)}${tag}</option>`);
  });
  sel.innerHTML = opts.length ? opts.join('') : '<option value="">No Chrome/Firefox profiles found</option>';
}

function showAlreadyConnectedPopup(msg) {
  const modal = document.getElementById('alreadyConnectedModal');
  const msgEl = document.getElementById('alreadyConnectedMsg');
  if (msgEl) msgEl.textContent = msg || 'This channel already connected. Please try another channel.';
  if (modal) modal.classList.add('show');
}

function closeAlreadyConnectedPopup() {
  const modal = document.getElementById('alreadyConnectedModal');
  if (modal) modal.classList.remove('show');
}

async function importBrowserProfile() {
  const val = getVal('importBrowserProfileSelect');
  if (!val || !val.includes('|')) {
    showToast('Please select a browser profile first.', 'warning');
    return;
  }
  const [browser, profile_name] = val.split('|');
  const label = getVal('importChannelLabel').trim();
  const btn = document.getElementById('btnImportProfile');
  if (btn) btn.disabled = true;

  showToast(`Importing ${browser} (${profile_name})...`, 'info', 6000);
  const result = await apiPost('/api/accounts/import-profile', { browser, profile_name, label });
  if (btn) btn.disabled = false;

  if (result.ok && result.data.ok) {
    showToast('✅ ' + result.data.message, 'success');
    setVal('importChannelLabel', '');
    activeConfigAccount = result.data.page_id || null;
    await loadAccounts();
    await loadDashboard();
  } else if (result.data?.already_connected) {
    showAlreadyConnectedPopup(result.data.message);
  } else {
    showToast('❌ ' + (result.data?.message || result.error || 'Import failed.'), 'error', 6000);
  }
}

async function loadGlobalSettings() {
  const result = await apiGet('/api/settings/global');
  if (result.ok) {
    setVal('headlessModeSelect', result.data.headless_browser ? 'true' : 'false');
  }
}

async function saveGlobalBrowserSettings() {
  const headless = getVal('headlessModeSelect') === 'true';
  const result = await apiPost('/api/settings/global', { headless_browser: headless });
  if (result.ok && result.data.ok) {
    showToast('✅ ' + result.data.message, 'success');
  } else {
    showToast(`❌ Error: ${result.error || result.data?.message}`, 'error');
  }
}

async function connectYouTubeBrowser() {
  const label = getVal('newChannelLabel').trim();
  const btn = document.getElementById('btnConnectBrowser');
  if (btn) btn.disabled = true;

  showToast('Opening Chrome... Please log into YouTube Studio in the popup window.', 'info', 8000);
  const result = await apiPost('/api/accounts/connect-browser', { label });

  if (btn) btn.disabled = false;

  if (result.ok && result.data.ok) {
    showToast('✅ ' + result.data.message, 'success');
    setVal('newChannelLabel', '');
    activeConfigAccount = result.data.page_id || null;
    await loadAccounts();
    await loadDashboard();
  } else if (result.data?.already_connected) {
    showAlreadyConnectedPopup(result.data.message);
  } else {
    showToast('❌ ' + (result.data?.message || result.error || 'Browser login failed.'), 'error', 5000);
  }
}

async function reloadProxies() {
  showToast('Reloading proxies...', 'info');
  const result = await apiPost('/api/proxies/reload');
  if (result.ok && result.data.ok) {
    showToast(result.data.message, 'success');
    setText('settingsProxyCount', result.data.proxies_count);
    await loadSettings();
    await loadDashboard();
  } else {
    showToast(`Error reloading proxies: ${result.error || result.data?.message}`, 'error');
  }
}

async function fetchAccountsDataOnly() {
  const result = await apiGet('/api/accounts');
  if (result.ok) {
    accounts = result.data.accounts;
    populateAccountSelectors();
    checkEmptyChannelsAndNotify();
  }
}

function checkEmptyChannelsAndNotify() {
  for (const acc of accounts) {
    const isEmpty = (acc.pending_count === 0) && (acc.running || acc.video_folder);
    if (isEmpty) {
      if (!notifiedEmptyChannels.has(acc.username)) {
        notifiedEmptyChannels.add(acc.username);
        if (acc.running) {
          showEmptyVideoPopup(acc);
        }
      }
    } else if (acc.pending_count > 0) {
      notifiedEmptyChannels.delete(acc.username);
    }
  }
}

function showEmptyVideoPopup(acc) {
  const modal = document.getElementById('emptyQueueModal');
  const iconEl = document.getElementById('emptyQueueModalIcon');
  const titleEl = document.getElementById('emptyQueueModalTitle');
  const msgEl = document.getElementById('emptyQueueModalMsg');
  const failedCnt = acc.failed_count || 0;
  const reason = acc.last_failed_reason || 'Unknown error';

  if (failedCnt > 0) {
    if (iconEl) iconEl.textContent = '⚠️';
    if (titleEl) titleEl.textContent = `${failedCnt} Video(s) Could Not Be Uploaded`;
    if (msgEl) {
      msgEl.textContent = `Channel "${acc.page_name}" has ${failedCnt} video(s) remaining in folder that failed after 3 attempts.\nReason: ${reason}`;
    }
    showToast(`⚠️ ${acc.page_name}: ${failedCnt} video(s) failed`, 'error', 6000);
  } else {
    if (iconEl) iconEl.textContent = '🚨';
    if (titleEl) titleEl.textContent = 'Boss, you have no video yet now';
    if (msgEl) {
      msgEl.textContent = `Channel "${acc.page_name}" has finished all videos in its folder. Please add more videos to continue uploading.`;
    }
    showToast(`🚨 ${acc.page_name}: Boss, you have no video yet now`, 'error', 6000);
  }
  if (modal) modal.classList.add('show');
}

function closeEmptyVideoPopup() {
  const modal = document.getElementById('emptyQueueModal');
  if (modal) modal.classList.remove('show');
}

async function loadAccounts() {
  const result = await apiGet('/api/accounts');
  if (!result.ok) { showToast('Failed to load channels.', 'error'); return; }

  accounts = result.data.accounts;
  populateAccountSelectors();
  renderAccountsList();
  checkEmptyChannelsAndNotify();

  if (activeConfigAccount) {
    const acc = accounts.find(a => a.username === activeConfigAccount);
    if (acc) {
      showConfigForm(acc);
    } else {
      activeConfigAccount = null;
      hideConfigForm();
    }
  } else {
    hideConfigForm();
  }
}

function populateAccountSelectors() {
  const dashSel = document.getElementById('dashboardAccountSelector');
  const queueSel = document.getElementById('queueAccountSelector');

  const dashVal = dashSel ? dashSel.value : '';
  const queueVal = queueSel ? queueSel.value : '';

  const optionsHtml = `
    <option value="">All Channels (Overview)</option>
    ${accounts.map(acc => `<option value="${escHtml(acc.username)}">📺 ${escHtml(acc.page_name)}</option>`).join('')}
  `;

  if (dashSel) {
    dashSel.innerHTML = optionsHtml;
    dashSel.value = activeAccount || dashVal || '';
  }
  if (queueSel) {
    queueSel.innerHTML = optionsHtml;
    queueSel.value = activeAccount || queueVal || '';
  }
}

function renderAccountsList() {
  const container = document.getElementById('accountsListContainer');
  if (!container) return;

  if (accounts.length === 0) {
    container.innerHTML = `
      <div style="grid-column: 1 / -1; text-align: center; padding: 24px; color: var(--text-muted);">
        <div style="font-size: 28px; margin-bottom: 8px;">📺</div>
        <p>No connected YouTube Channels. Connect your channel below to get started.</p>
      </div>
    `;
    return;
  }

  container.innerHTML = accounts.map(acc => {
    const isActive = activeConfigAccount === acc.username;
    const isEmptyQueue = (acc.pending_count === 0) && (acc.running || acc.video_folder);
    const hasFailed = (acc.failed_count || 0) > 0;
    let emptyAlertHtml = '';
    if (isEmptyQueue && hasFailed) {
      emptyAlertHtml = `<div class="empty-queue-alert">⚠️ ${acc.failed_count} video(s) failed: ${escHtml((acc.last_failed_reason || '').substring(0, 45))}</div>`;
    } else if (isEmptyQueue) {
      emptyAlertHtml = `<div class="empty-queue-alert">🚨 Boss, you have no video yet now</div>`;
    }

    let actionButtonsHtml = '';
    if (!acc.running) {
      actionButtonsHtml = `<button class="btn btn-primary btn-sm" onclick="accountSchedulerAction('${escHtml(acc.username)}', 'start')" style="justify-content: center; width: 100%;">▶ Start</button>`;
    } else if (acc.paused) {
      actionButtonsHtml = `
        <button class="btn btn-success btn-sm" onclick="accountSchedulerAction('${escHtml(acc.username)}', 'resume')" style="justify-content: center;">▶ Resume</button>
        <button class="btn btn-danger btn-sm" onclick="accountSchedulerAction('${escHtml(acc.username)}', 'stop')" style="justify-content: center;">⏹ Stop</button>
      `;
    } else {
      actionButtonsHtml = `
        <button class="btn btn-warning btn-sm" onclick="accountSchedulerAction('${escHtml(acc.username)}', 'pause')" style="justify-content: center;">⏸ Pause</button>
        <button class="btn btn-danger btn-sm" onclick="accountSchedulerAction('${escHtml(acc.username)}', 'stop')" style="justify-content: center;">⏹ Stop</button>
      `;
    }

    const gridCols = !acc.running ? '1fr 1fr' : '1.2fr 1fr 1fr';
    const privLabel = formatPrivacyLabel(acc.privacy_status || 'unlisted');

    return `
      <div class="account-card ${isActive ? 'active-config' : ''} ${isEmptyQueue ? 'empty-queue' : ''}" style="position: relative; padding-right: 48px;">
        <button class="btn btn-outline btn-sm" onclick="refreshChannelPic('${escHtml(acc.username)}')" title="Refresh channel profile picture" style="position: absolute; top: 16px; right: 48px; padding: 0; width: 26px; height: 26px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: 11px; line-height: 1; min-width: 26px;">🔄</button>
        <button class="btn btn-danger btn-sm" onclick="deleteAccount('${escHtml(acc.username)}')" title="Disconnect channel" style="position: absolute; top: 16px; right: 16px; padding: 0; width: 26px; height: 26px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: 11px; line-height: 1; min-width: 26px; border: 1px solid rgba(239,68,68,0.25);">✕</button>

        <div class="account-card-header">
          <img class="account-card-pic" src="/api/accounts/${encodeURIComponent(acc.username)}/profile-pic?t=${Date.now()}" onerror="this.onerror=null; this.src='/static/logo.png';" />
          <div class="account-card-info">
            <div class="account-card-username" title="${escHtml(acc.page_name)}">📺 ${escHtml(acc.page_name)}</div>
            <div class="account-card-status">
              ${privLabel} • ${acc.running ? (acc.paused ? '⏸ Paused' : '🟢 Running') : '🔴 Stopped'} • Pending: ${acc.pending_count ?? 0}
            </div>
          </div>
        </div>
        ${emptyAlertHtml}
        <div class="account-card-actions" style="margin-top: 12px; display: grid; grid-template-columns: ${gridCols}; gap: 8px;">
          <button class="btn btn-outline btn-sm" onclick="selectAccountConfig('${escHtml(acc.username)}')" style="justify-content: center;">⚙️ Settings</button>
          ${actionButtonsHtml}
        </div>
      </div>
    `;
  }).join('');
}

// Browser login handles channel connection via connectYouTubeBrowser()

async function refreshChannelPic(username) {
  showToast('Fetching channel profile picture...', 'info');
  const result = await apiPost(`/api/accounts/${encodeURIComponent(username)}/refresh-pic`, {});
  if (result.ok) {
    showToast('Profile picture updated!', 'success');
    await loadSettings();
  } else {
    showToast(result.error || 'Could not fetch profile picture', 'error');
  }
}

async function deleteAccount(username) {
  if (!confirm(`Disconnect and remove YouTube channel ${username}?`)) return;

  const result = await apiDelete(`/api/accounts/${encodeURIComponent(username)}`);
  if (result.ok) {
    showToast('Channel disconnected and removed.', 'info');
    if (activeConfigAccount === username) activeConfigAccount = null;
    if (activeAccount === username) activeAccount = '';
    await loadAccounts();
    await loadDashboard();
  } else {
    showToast(`Error: ${result.error}`, 'error');
  }
}

function selectAccountConfig(username) {
  activeConfigAccount = username;
  renderAccountsList();

  const acc = accounts.find(a => a.username === username);
  if (acc) {
    showConfigForm(acc);
    const mainEl = document.querySelector('.main-content');
    if (mainEl) mainEl.scrollTop = 0;
  }
}

function backToSettingsOverview() {
  activeConfigAccount = null;
  hideConfigForm();
  renderAccountsList();
}

function showConfigForm(acc) {
  const overview  = document.getElementById('settingsMainOverview');
  const container = document.getElementById('accountConfigContainer');
  const backBtn   = document.getElementById('btnBackSettings');

  if (overview)  overview.style.display = 'none';
  if (container) container.style.display = 'block';
  if (backBtn)   backBtn.style.display = 'inline-flex';

  setText('activeAccountTitle', `Configure Settings for 📺 ${acc.page_name}`);

  const activePic = document.getElementById('activeProfilePic');
  if (activePic) {
    activePic.src = `/api/accounts/${encodeURIComponent(acc.username)}/profile-pic?t=` + Date.now();
    activePic.onerror = function() { this.onerror = null; this.src = '/static/logo.png'; };
  }

  setVal('videoFolderInput',    acc.video_folder || '');
  setVal('uploadedFolderInput', acc.uploaded_folder || '');
  setVal('privacyStatusSelect', acc.privacy_status || 'unlisted');
  setVal('afterUploadSelect',   acc.after_upload_action || 'move');
  setVal('hashtagModeSelect',   acc.auto_hashtags === 1 ? 'auto' : 'fixed');
  toggleHashtagMode();
  setVal('customTitleInput',    acc.custom_title || '');
  setVal('customDescInput',     acc.custom_description || '');
  setVal('hashtagsInput',       acc.hashtags || '');
  setVal('schedulerModeSelect', acc.scheduler_mode || 'interval');
  toggleSchedulerMode();
  setVal('minDelayInput',       acc.min_delay_minutes ?? 0);
  setVal('maxDelayInput',       acc.max_delay_minutes ?? 1);
  setVal('dailyTargetInput',    acc.daily_target || 10);
  setVal('maxPerSlotInput',     acc.max_per_slot || 2);
}

function hideConfigForm() {
  const overview  = document.getElementById('settingsMainOverview');
  const container = document.getElementById('accountConfigContainer');
  const backBtn   = document.getElementById('btnBackSettings');

  if (overview)  overview.style.display = 'block';
  if (container) container.style.display = 'none';
  if (backBtn)   backBtn.style.display = 'none';
}

async function saveFolderSettings() {
  if (!activeConfigAccount) return;

  const videoFolder = getVal('videoFolderInput').trim();
  const uploadedFolder = getVal('uploadedFolderInput').trim();
  const privacyStatus = getVal('privacyStatusSelect') || 'unlisted';
  const afterUpload = getVal('afterUploadSelect');

  if (videoFolder) {
    showToast('Saving and scanning monitored video folder…', 'info');
    const folderResult = await apiPost(`/api/accounts/${encodeURIComponent(activeConfigAccount)}/folder`, { folder_path: videoFolder });
    if (!folderResult.ok) {
      showToast(`Error saving folder: ${folderResult.error}`, 'error');
      return;
    }
  } else {
    const clearResult = await apiPost(`/api/accounts/${encodeURIComponent(activeConfigAccount)}/settings`, { video_folder: '' });
    if (!clearResult.ok) {
      showToast(`Error clearing folder: ${clearResult.error}`, 'error');
      return;
    }
  }

  const settingsResult = await apiPost(`/api/accounts/${encodeURIComponent(activeConfigAccount)}/settings`, {
    uploaded_folder: uploadedFolder,
    after_upload_action: afterUpload,
    privacy_status: privacyStatus,
  });

  if (settingsResult.ok && settingsResult.data.ok) {
    showToast('Folder & Privacy settings updated!', 'success');
    await loadAccounts();
    if (activeAccount === activeConfigAccount || !activeAccount) {
      loadDashboard();
      loadQueue();
    }
  } else {
    showToast(`Error saving settings: ${settingsResult.error || settingsResult.data?.message}`, 'error');
  }
}

function toggleHashtagMode() {
  const mode = getVal('hashtagModeSelect');
  const fixedGroup = document.getElementById('fixedHashtagsGroup');
  const autoGroup = document.getElementById('autoHashtagsGroup');
  if (mode === 'auto') {
    if (fixedGroup) fixedGroup.style.display = 'none';
    if (autoGroup) autoGroup.style.display = 'block';
  } else {
    if (fixedGroup) fixedGroup.style.display = 'block';
    if (autoGroup) autoGroup.style.display = 'none';
  }
}

function toggleSchedulerMode() {
  const mode = getVal('schedulerModeSelect');
  const intervalGroup = document.getElementById('intervalModeGroup');
  const smartGroup = document.getElementById('smartModeGroup');
  if (mode === 'smart') {
    if (intervalGroup) intervalGroup.style.display = 'none';
    if (smartGroup) smartGroup.style.display = 'block';
  } else {
    if (intervalGroup) intervalGroup.style.display = 'block';
    if (smartGroup) smartGroup.style.display = 'none';
  }
}

async function saveAccountHashtags() {
  if (!activeConfigAccount) return;

  const mode = getVal('hashtagModeSelect');
  const autoHashtags = mode === 'auto' ? 1 : 0;
  const hashtags = getVal('hashtagsInput').trim();
  const custom_title = getVal('customTitleInput').trim();
  const custom_description = getVal('customDescInput').trim();
  const result = await apiPost(`/api/accounts/${encodeURIComponent(activeConfigAccount)}/settings`, {
    hashtags,
    auto_hashtags: autoHashtags,
    custom_title,
    custom_description,
  });

  if (result.ok && result.data.ok) {
    showToast('Title, Description & Tags saved!', 'success');
    await loadAccounts();
  } else {
    showToast(`Error saving tags: ${result.error || result.data?.message}`, 'error');
  }
}

async function saveTimingConfig() {
  if (!activeConfigAccount) return;

  const mode = getVal('schedulerModeSelect');
  const minDelay = parseInt(getVal('minDelayInput'), 10);
  const maxDelay = parseInt(getVal('maxDelayInput'), 10);
  const dailyTarget = parseInt(getVal('dailyTargetInput'), 10);
  const maxPerSlot = parseInt(getVal('maxPerSlotInput'), 10);

  const payload = { scheduler_mode: mode };

  if (mode === 'smart') {
    if (isNaN(dailyTarget) || dailyTarget < 1) {
      showToast('Please enter a valid daily target count (1 or more).', 'warning');
      return;
    }
    if (isNaN(maxPerSlot) || maxPerSlot < 1) {
      showToast('Please enter a valid maximum videos per slot (1 or more).', 'warning');
      return;
    }
    payload.daily_target = dailyTarget;
    payload.max_per_slot = maxPerSlot;
  } else {
    if (isNaN(minDelay) || isNaN(maxDelay) || minDelay < 0 || maxDelay < 0) {
      showToast('Please enter valid timing numbers (0 or more).', 'warning');
      return;
    }
    if (minDelay > maxDelay) {
      showToast('Min delay cannot exceed Max delay.', 'warning');
      return;
    }
    payload.min_delay_minutes = minDelay;
    payload.max_delay_minutes = maxDelay;
  }

  showToast('Saving timing & mode settings...', 'info');
  const result = await apiPost(`/api/accounts/${encodeURIComponent(activeConfigAccount)}/settings`, payload);

  if (result.ok && result.data.ok) {
    showToast('Timing & Mode settings updated!', 'success');
    await loadAccounts();
    if (activeAccount === activeConfigAccount || !activeAccount) {
      loadDashboard();
    }
  } else {
    showToast(`Error saving timing: ${result.error || result.data?.message}`, 'error');
  }
}


// ══════════════════════════════════════════════════════════════════════════
//  REFRESH & TIMINGS POLL
// ══════════════════════════════════════════════════════════════════════════

function startAutoRefresh() {
  if (autoRefreshTimer) clearInterval(autoRefreshTimer);
  autoRefreshTimer = setInterval(async () => {
    const activePage = document.querySelector('.page.active')?.id;
    if (activePage === 'page-dashboard') {
      await fetchAccountsDataOnly();
      if (!activeAccount) {
        renderDashboardChannelCards();
        const resOv = await apiGet('/api/dashboard');
        if (resOv.ok) {
          updateSchedulerUI(resOv.data.scheduler);
          updateNetworkBanner(resOv.data.internet_online !== false);
        }
        loadRecentLogs();
        return;
      }
      const url = `/api/dashboard?username=${encodeURIComponent(activeAccount)}`;
      const result = await apiGet(url);
      if (result.ok) {
        const { stats, scheduler, internet_online = true } = result.data;
        setText('statPending',  stats.pending  ?? '0');
        setText('statUploaded', stats.uploaded ?? '0');
        setText('statFailed',   stats.failed   ?? '0');
        updateSchedulerUI(scheduler);
        updateNetworkBanner(internet_online);
        loadRecentLogs();

        if (scheduler.next_upload_time) {
          countdownTarget = new Date(scheduler.next_upload_time);
          startCountdown();
        } else {
          countdownTarget = null;
          stopCountdown();
          setText('statCountdown', '—');
          if (activeAccount) {
            setText('statNextTime', scheduler.running ? (scheduler.status_message || 'Monitoring folder…') : 'Scheduler not running');
          } else {
            const activeLoops = accounts.filter(a => a.running).length;
            if (activeLoops === 0) setText('statNextTime', 'All schedulers are stopped.');
          }
        }
      }
    } else if (activePage === 'page-queue') {
      loadQueue();
    } else if (activePage === 'page-settings') {
      loadAccounts();
    }
  }, REFRESH_MS);
}


// ══════════════════════════════════════════════════════════════════════════
//  INIT
// ══════════════════════════════════════════════════════════════════════════

let pendingUpdateUrl      = '';

window.addEventListener('DOMContentLoaded', () => {
  showPage('dashboard');
  startAutoRefresh();
  setTimeout(() => checkAppUpdates(false), 3000);
});

async function checkAppUpdates(manual = false) {
  if (manual) showToast('Checking GitHub for updates...', 'info', 2500);
  const result = await apiGet('/api/update/check');
  if (!result.ok) {
    if (manual) showToast('Could not check for updates.', 'warning');
    return;
  }
  const d = result.data;
  if (d.current_version) setText('appCurrentVersion', 'v' + d.current_version);
  setText('appUpdateStatus', d.message || '');

  if (d.available && d.download_url) {
    pendingUpdateUrl = d.download_url;
    setText('updateModalTitle', `Update v${d.latest_version} Available!`);
    setText('updateModalMsg', `Current: v${d.current_version} → New: v${d.latest_version}. Your channels and videos will stay safe.`);
    const modal = document.getElementById('updateModal');
    if (modal) modal.classList.add('show');
  } else if (manual) {
    showToast(d.message || 'You are on the latest version!', 'success');
  }
}

function closeUpdateModal() {
  const modal = document.getElementById('updateModal');
  if (modal) modal.classList.remove('show');
}

async function applyAppUpdate() {
  if (!pendingUpdateUrl) return;
  const btn = document.getElementById('btnApplyUpdate');
  if (btn) { btn.disabled = true; btn.textContent = 'Downloading...'; }
  showToast('Downloading update... App will restart automatically.', 'info', 10000);
  const result = await apiPost('/api/update/apply', { download_url: pendingUpdateUrl });
  if (!result.ok || !result.data.ok) {
    showToast('❌ ' + (result.data?.message || result.error || 'Update failed'), 'error', 5000);
    if (btn) { btn.disabled = false; btn.textContent = '⬇️ Update & Restart'; }
  }
}


// ── Utilities ─────────────────────────────────────────────────────────────
function setText(id, val) { const el = document.getElementById(id); if (el) el.textContent = val; }
function setVal(id, val)  { const el = document.getElementById(id); if (el) el.value = val; }
function getVal(id)       { const el = document.getElementById(id); return el ? el.value : ''; }
function setDisabled(id, val) { const el = document.getElementById(id); if (el) el.disabled = val; }

function formatDateTime(isoStr) {
  if (!isoStr) return '—';
  try {
    const d = new Date(isoStr);
    if (isNaN(d.getTime())) return isoStr;
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const pad = (n) => String(n).padStart(2, '0');
    return `${months[d.getMonth()]} ${pad(d.getDate())}, ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  } catch (e) {
    return isoStr;
  }
}

function escHtml(str) {
  if (!str) return '';
  return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function showToast(msg, level = 'success', duration = 3500) {
  const container = document.getElementById('toastContainer');
  if (!container) return;

  const toast = document.createElement('div');
  toast.className = `toast toast-${level}`;
  toast.innerHTML = `<span>${escHtml(msg)}</span><button class="toast-close" onclick="this.parentElement.remove()">✕</button>`;

  container.appendChild(toast);
  setTimeout(() => { toast.classList.add('show'); }, 10);

  setTimeout(() => {
    toast.classList.remove('show');
    setTimeout(() => { toast.remove(); }, 300);
  }, duration);
}

function togglePasswordVisibility(inputId, btnEl) {
  const input = document.getElementById(inputId);
  if (!input) return;
  if (input.type === 'password') {
    input.type = 'text';
    btnEl.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" fill="currentColor" viewBox="0 0 16 16">
      <path d="M13.359 11.238C15.06 9.72 16 8 16 8s-3-5.5-8-5.5a18.828 18.828 0 0 0-2.79.188l.772.772a16.824 16.824 0 0 1 2.018-.16c2.12 0 3.879 1.168 5.168 2.457A13.134 13.134 0 0 1 14.828 8c-.058.087-.122.183-.195.288-.335.48-.83 1.12-1.465 1.755-.165.165-.337.328-.517.486l.708.709z"/>
      <path d="M11.297 9.176a3.5 3.5 0 0 0-4.474-4.474l.823.823a2.5 2.5 0 0 1 2.829 2.829l.822.822zm-2.943 1.91-.708-.707a2.5 2.5 0 0 1-2.908-2.908l-.708-.708a3.5 3.5 0 0 0 4.324 4.324z"/>
      <path d="M4.5 8a3.5 3.5 0 0 0 3.42 3.879l-.821-.821a2.5 2.5 0 0 1-2.599-2.599l-.821-.821A3.5 3.5 0 0 0 4.5 8zM10.103 12.11a11.348 11.348 0 0 1-2.103.104c-2.12 0-3.879-1.168-5.168-2.457A13.134 13.134 0 0 1 1.172 8c.196-.293.456-.634.784-.987l-.708-.708a12.867 12.867 0 0 0-.756.882L0 8s3 5.5 8 5.5c1.336 0 2.56-.3 3.633-.826l-.708-.708z"/>
      <path d="M13.646 14.354l-12-12 .708-.708 12 12-.708.708z"/>
    </svg>`;
  } else {
    input.type = 'password';
    btnEl.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" fill="currentColor" viewBox="0 0 16 16">
      <path d="M16 8s-3-5.5-8-5.5S0 8 0 8s3 5.5 8 5.5S16 8 16 8zM1.173 8a13.133 13.133 0 0 1 1.66-2.043C4.12 4.668 5.88 3.5 8 3.5c2.12 0 3.879 1.168 5.168 2.457A13.133 13.133 0 0 1 14.828 8c-.058.087-.122.183-.195.288-.335.48-.83 1.12-1.465 1.755C11.879 11.332 10.119 12.5 8 12.5c-2.12 0-3.879-1.168-5.168-2.457A13.134 13.134 0 0 1 1.172 8z"/>
      <path d="M8 5.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM4.5 8a3.5 3.5 0 1 1 7 0 3.5 3.5 0 0 1-7 0z"/>
    </svg>`;
  }
}
