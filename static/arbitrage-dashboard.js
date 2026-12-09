(() => {
  const $ = (id) => document.getElementById(id);
  const KEY_NAME = 'pidhauli-arbitrage-admin';
  const token = () => sessionStorage.getItem(KEY_NAME) || '';
  const headers = (json = false) => ({ ...(json ? { 'Content-Type': 'application/json' } : {}), ...(token() ? { 'X-Admin-Key': token() } : {}) });

  function toast(message, timeout = 5000) {
    let node = document.querySelector('.toast');
    if (!node) { node = document.createElement('div'); node.className = 'toast'; document.body.appendChild(node); }
    node.textContent = message; node.hidden = false;
    clearTimeout(toast.timer); toast.timer = setTimeout(() => { node.hidden = true; }, timeout);
  }
  async function api(url, options = {}) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || data.message || `Request failed (${response.status})`);
    return data;
  }
  function safe(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  function currency(value) {
    return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(value || 0);
  }
  function percent(value) { return `${Number(value || 0).toFixed(1)}%`; }

  function drawOpportunities(items) {
    const root = $('opportunities'); root.replaceChildren();
    if (!items.length) {
      const blank = safe('div', 'empty-board', 'No saved spreads yet. Sample signals are loaded on first startup; click “Run friction scan” with an admin key to calculate the initial scenario.');
      root.appendChild(blank); return;
    }
    for (const item of items) {
      const card = safe('article', `op-card ${item.verification_status === 'demo' ? 'demo' : ''}`);
      const head = safe('div', 'op-head');
      const title = safe('div', '');
      title.appendChild(safe('h3', 'op-title', item.title));
      title.appendChild(safe('div', 'op-route', `${item.origin} → ${item.destination} · ${Number(item.quantity_tonnes).toLocaleString('en-IN')} t · ${item.transport_mode.replaceAll('_', ' ')}`));
      head.appendChild(title);
      const badge = safe('span', `badge ${item.verification_status}`, item.verification_status === 'demo' ? 'DEMO ONLY' : item.verification_status.toUpperCase());
      head.appendChild(badge); card.appendChild(head);
      const figures = safe('div', 'op-figures');
      for (const [label, value, cl] of [['GROSS SPREAD', percent(item.gross_margin_pct), ''], ['NET MARGIN', percent(item.net_margin_pct), ''], ['EST. NET PROFIT', currency(item.net_profit_inr), 'profit']]) {
        const fig = safe('div', `figure ${cl}`); fig.appendChild(safe('span', '', label)); fig.appendChild(safe('strong', '', value)); figures.appendChild(fig);
      }
      card.appendChild(figures);
      const toggle = safe('button', 'calc-toggle', 'Show friction breakdown +'); toggle.type = 'button';
      const details = safe('div', 'calc-details'); details.hidden = true;
      const calculation = item.calculation || {};
      const rows = [['buy_price_inr_per_tonne', 'Buy price / tonne', currency(calculation.buy_price_inr_per_tonne)], ['haircut_sale_price_inr_per_tonne', 'Haircut sale price / tonne', currency(calculation.haircut_sale_price_inr_per_tonne)], ['distance_km', 'Estimated road distance', `${calculation.distance_km || 0} km · ${calculation.distance_source || 'n/a'}`], ['purchase_cost_inr', 'Purchase cost', currency(calculation.purchase_cost_inr)], ['transport_cost_inr', 'Freight + toll', currency(calculation.transport_cost_inr)], ['shrinkage_cost_inr', 'Shrinkage', currency(calculation.shrinkage_cost_inr)], ['mandi_cess_inr', 'Mandi cess', currency(calculation.mandi_cess_inr)], ['gst_inr', 'GST allowance', currency(calculation.gst_inr)], ['broker_commission_inr', 'Broker commission', currency(calculation.broker_commission_inr)], ['total_cost_inr', 'Total estimated cost', currency(calculation.total_cost_inr)]];
      for (const [, label, value] of rows) { const row = safe('div', 'calc-row'); row.appendChild(safe('span', '', label)); row.appendChild(safe('b', '', value)); details.appendChild(row); }
      toggle.addEventListener('click', () => { details.hidden = !details.hidden; toggle.textContent = details.hidden ? 'Show friction breakdown +' : 'Hide friction breakdown −'; });
      card.appendChild(toggle); card.appendChild(details);
      card.appendChild(safe('p', 'card-note', item.explanation));
      const actions = safe('div', 'card-actions');
      const wa = safe('a', '', 'Share deal card ↗'); wa.href = `https://wa.me/?text=${encodeURIComponent(`${item.title}\n${item.origin} → ${item.destination}\nEstimated net margin ${percent(item.net_margin_pct)} · ${currency(item.net_profit_inr)}\nPlanning estimate only; verify all inputs.`)}`; wa.target = '_blank'; wa.rel = 'noopener noreferrer'; actions.appendChild(wa);
      const feedback = safe('button', 'feedback', 'Report outcome'); feedback.type = 'button';
      feedback.addEventListener('click', async () => {
        if (!token()) return openAdmin();
        const choice = window.prompt('Enter outcome: closed, fake_price, high_freight, or rejected');
        if (!['closed', 'fake_price', 'high_freight', 'rejected'].includes(choice)) return;
        const note = window.prompt('Optional note or actual price/freight details (up to 3000 characters):') || '';
        try { await api('/log-outcome', { method: 'POST', headers: headers(true), body: JSON.stringify({ opportunity_id: item.id, outcome: choice, note }) }); toast('Outcome recorded; calibration has been updated.'); await refresh(); }
        catch (error) { toast(error.message); }
      }); actions.appendChild(feedback); card.appendChild(actions);
      root.appendChild(card);
    }
  }

  function drawSignals(items) {
    const root = $('signalList'); root.replaceChildren();
    if (!items.length) { root.appendChild(safe('div', 'empty-board', 'No signals in the cache yet. Use the seeded demo signal set or harvest public feeds.')); return; }
    for (const item of items.slice(0, 30)) {
      const row = safe('article', 'signal-row');
      const title = safe('div', ''); title.appendChild(safe('div', 'signal-title', item.title));
      title.appendChild(safe('div', 'signal-foot', `${item.location || 'Region not parsed'} · ${item.domain} · ${item.is_demo ? 'illustrative sample' : (item.observed_at || 'time unknown')}`)); row.appendChild(title);
      row.appendChild(safe('div', 'signal-type', item.signal_type.replaceAll('_', ' ')));
      row.appendChild(safe('div', 'signal-source', item.source_name));
      const end = safe('div', '');
      end.appendChild(safe('span', `signal-status ${item.verified ? 'verified' : ''}`, item.is_demo ? 'DEMO' : (item.verified ? 'VERIFIED' : 'REVIEW')));
      if (item.price_inr_per_tonne) end.appendChild(safe('div', 'signal-price', `${currency(item.price_inr_per_tonne)}/t`));
      if (!item.verified && !item.is_demo) {
        const verify = safe('button', 'feedback', 'Verify'); verify.type = 'button'; verify.title = 'Requires admin key and HTTPS evidence';
        verify.addEventListener('click', async () => {
          if (!token()) return openAdmin();
          const evidence = item.source_url || window.prompt('Paste the HTTPS source or verification evidence URL');
          if (!evidence) return;
          const note = window.prompt('Optional verification note') || '';
          try { await api(`/signals/${encodeURIComponent(item.id)}/verify`, { method: 'POST', headers: headers(true), body: JSON.stringify({ evidence_url: evidence, note }) }); toast('Signal verified with evidence. Run a new friction scan to recalculate.'); await refresh(); }
          catch (error) { toast(error.message); }
        });
        end.appendChild(verify);
      }
      row.appendChild(end); root.appendChild(row);
    }
  }

  function renderCalibration(data) {
    $('closedCount').textContent = data.outcomes_count ?? '0';
    $('accuracy').textContent = data.favorable_close_rate == null ? '—' : percent(data.favorable_close_rate * 100);
    $('freightFactors').textContent = Object.keys(data.freight_multipliers || {}).length;
    $('sourceScores').textContent = Object.keys(data.source_trust_scores || {}).length;
    $('priceHaircuts').textContent = Object.keys(data.portal_price_haircut_pct || {}).length;
    $('marginError').textContent = data.closed_count ? percent(data.mean_absolute_price_error_pct) : '—';
  }

  async function refresh() {
    try {
      const [health, signals, opportunities, calibration] = await Promise.all([
        api('/health'), api('/signals?limit=60'), api('/arbitrage/scan?limit=30'), api('/calibration-stats'),
      ]);
      $('systemState').innerHTML = '<i class="good"></i> SYSTEM READY';
      $('signalCount').textContent = signals.count;
      $('opportunityCount').textContent = opportunities.count;
      drawSignals(signals.signals || []); drawOpportunities(opportunities.opportunities || []); renderCalibration(calibration);
      const demoCount = (opportunities.opportunities || []).filter((item) => item.verification_status === 'demo').length;
      showBanner(demoCount ? `${demoCount} illustrative scenario(s) shown. Values and margins are placeholders, not live market offers or verified freight. Confirm all inputs before acting.` : health.gemini_configured ? 'Market reads are served from cache. Admin-only actions refresh sources and analysis.' : 'Analysis runs with local cost rules because no Gemini key is configured.');
    } catch (error) {
      $('systemState').innerHTML = '<i class="bad"></i> CONNECTION ISSUE';
      $('opportunities').replaceChildren(safe('div', 'empty-board', error.message));
    }
  }
  function showBanner(text) { const node = $('banner'); node.textContent = text; node.hidden = false; }
  function openAdmin() { $('adminKey').value = token(); $('adminDialog').showModal(); }
  $('adminOpen').addEventListener('click', openAdmin);
  $('adminForm').addEventListener('submit', () => { const value = $('adminKey').value.trim(); if (value) sessionStorage.setItem(KEY_NAME, value); });
  $('clearAdmin').addEventListener('click', () => { sessionStorage.removeItem(KEY_NAME); $('adminKey').value = ''; $('adminDialog').close(); toast('Admin key cleared from this tab.'); });
  $('reloadButton').addEventListener('click', refresh);
  $('scanButton').addEventListener('click', async () => {
    if (!token()) return openAdmin();
    $('scanButton').disabled = true; $('scanButton').firstChild.textContent = 'Checking friction…';
    try {
      const data = await api('/arbitrage/scan', { method: 'POST', headers: headers(true), body: '{}' });
      const checks = (data.audit?.checks || []).slice(0, 3).join(' · ');
      showBanner(`${data.new_count || 0} new spread(s); ${data.count || 0} saved spread(s) reviewed. ${data.audit?.summary || ''} ${checks} ${data.telegram_alerts_sent ? `${data.telegram_alerts_sent} verified alerts sent.` : ''}`);
      toast('Scan complete. Review every assumption before action.'); await refresh();
    } catch (error) { toast(error.message); }
    finally { $('scanButton').disabled = false; $('scanButton').firstChild.textContent = 'Run friction scan '; }
  });
  $('harvestButton').addEventListener('click', async () => {
    if (!token()) return openAdmin();
    $('harvestButton').disabled = true;
    try { const data = await api('/harvest/all', { method: 'POST', headers: headers(true), body: '{}' }); showBanner(`Harvested ${data.harvested} public record(s), ${data.new_signals} new. ${data.notice}`); await refresh(); }
    catch (error) { toast(error.message); }
    finally { $('harvestButton').disabled = false; }
  });
  $('signalFile').addEventListener('change', () => { $('selectedFile').textContent = $('signalFile').files[0]?.name || 'PDF · image · voice · CSV · max 5 MB'; });
  const ingestPanel = document.querySelector('.ingest-panel');
  ['dragenter', 'dragover'].forEach((name) => ingestPanel.addEventListener(name, (event) => { event.preventDefault(); ingestPanel.classList.add('drop-active'); }));
  ['dragleave', 'drop'].forEach((name) => ingestPanel.addEventListener(name, (event) => { event.preventDefault(); ingestPanel.classList.remove('drop-active'); }));
  ingestPanel.addEventListener('drop', (event) => {
    const file = [...(event.dataTransfer?.files || [])].find((candidate) => candidate.size <= 5 * 1024 * 1024);
    if (!file) return toast('Drop a supported file under 5 MB.');
    const transfer = new DataTransfer(); transfer.items.add(file); $('signalFile').files = transfer.files;
    $('signalFile').dispatchEvent(new Event('change'));
  });
  $('ingestForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!token()) return openAdmin();
    const form = new FormData(event.currentTarget);
    if (!form.get('text')?.trim() && !form.get('url')?.trim() && !form.get('file')?.size) return toast('Add text, a public HTTPS URL, or a supported file.');
    try { const result = await api('/ingest/anything', { method: 'POST', headers: headers(), body: form }); toast(result.message || 'Signal ingested for review.'); event.currentTarget.reset(); $('selectedFile').textContent = 'PDF · image · voice · CSV · max 5 MB'; await refresh(); }
    catch (error) { toast(error.message); }
  });
  refresh();
})();
