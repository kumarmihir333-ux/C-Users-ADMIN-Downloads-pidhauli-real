(() => {
  const $ = (id) => document.getElementById(id);
  const KEY_NAME = 'pidhauli-arbitrage-admin';
  const quoteTypes = new Set(['surplus_supply', 'supply_offer', 'deficit_buyer', 'buyer_demand', 'demand_offer', 'backhaul_capacity', 'market_price']);
  const token = () => sessionStorage.getItem(KEY_NAME) || '';
  const headers = (json = false) => ({ ...(json ? { 'Content-Type': 'application/json' } : {}), ...(token() ? { 'X-Admin-Key': token() } : {}) });
  let adminAuthRequired = false;
  let cachedSignals = [];
  let cachedOpportunities = [];
  let cachedGaps = [];
  let gapsError = null;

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
    const visibleItems = $('includeDemoData').checked
      ? items
      : items.filter((item) => item.verification_status !== 'demo');
    $('opportunityCount').textContent = visibleItems.length;
    if (!visibleItems.length) {
      const message = items.length
        ? 'Only illustrative examples are available. Turn on “Show illustrative demo examples” to view them.'
        : 'No current opportunities. Add fresh seller-supply and buyer-demand quotes, then run a friction scan.';
      const blank = safe('div', 'empty-board', message);
      root.appendChild(blank); return;
    }
    for (const item of visibleItems) {
      const card = safe('article', `op-card ${item.verification_status === 'demo' ? 'demo' : ''}`);
      const head = safe('div', 'op-head');
      const title = safe('div', '');
      title.appendChild(safe('h3', 'op-title', item.title));
      title.appendChild(safe('div', 'op-route', `${item.origin} → ${item.destination} · ${Number(item.quantity_tonnes).toLocaleString('en-IN')} t · ${item.transport_mode.replaceAll('_', ' ')}`));
      head.appendChild(title);
      const badge = safe('span', `badge ${item.verification_status}`, item.verification_status === 'demo' ? 'DEMO ONLY' : item.verification_status.toUpperCase());
      head.appendChild(badge); card.appendChild(head);
      const figures = safe('div', 'op-figures');
      for (const [label, value, cl] of [['TRADE SURPLUS', currency(item.trade_surplus_after_fee_inr ?? item.net_profit_inr), 'profit'], ['NET MARGIN', percent(item.net_margin_pct), ''], ['BROKER FEE EST.', currency(item.broker_fee_estimate_inr), '']]) {
        const fig = safe('div', `figure ${cl}`); fig.appendChild(safe('span', '', label)); fig.appendChild(safe('strong', '', value)); figures.appendChild(fig);
      }
      card.appendChild(figures);
      const toggle = safe('button', 'calc-toggle', 'Show friction breakdown +'); toggle.type = 'button';
      const details = safe('div', 'calc-details'); details.hidden = true;
      const calculation = item.calculation || {};
      const rows = [['buy_price_inr_per_tonne', 'Buy price / tonne', currency(calculation.buy_price_inr_per_tonne)], ['haircut_sale_price_inr_per_tonne', 'Haircut sale price / tonne', currency(calculation.haircut_sale_price_inr_per_tonne)], ['distance_km', 'Estimated road distance', `${calculation.distance_km || 0} km · ${calculation.distance_source || 'n/a'}`], ['purchase_cost_inr', 'Purchase cost', currency(calculation.purchase_cost_inr)], ['transport_cost_inr', 'Freight + toll', currency(calculation.transport_cost_inr)], ['shrinkage_cost_inr', 'Shrinkage', currency(calculation.shrinkage_cost_inr)], ['mandi_cess_inr', 'Mandi cess', currency(calculation.mandi_cess_inr)], ['gst_inr', 'GST allowance', currency(calculation.gst_inr)], ['broker_fee_income_inr', 'Estimated broker fee', currency(calculation.broker_fee_income_inr)], ['broker_fee_inr_per_quintal', 'Broker fee / quintal', currency(calculation.broker_fee_inr_per_quintal)], ['total_cost_inr', 'Total estimated landed cost + fee', currency(calculation.total_cost_inr)]];
      for (const [, label, value] of rows) { const row = safe('div', 'calc-row'); row.appendChild(safe('span', '', label)); row.appendChild(safe('b', '', value)); details.appendChild(row); }
      toggle.addEventListener('click', () => { details.hidden = !details.hidden; toggle.textContent = details.hidden ? 'Show friction breakdown +' : 'Hide friction breakdown −'; });
      card.appendChild(toggle); card.appendChild(details);
      card.appendChild(safe('p', 'card-note', item.explanation));
      const actions = safe('div', 'card-actions');
      const wa = safe('a', '', 'Share deal card ↗'); wa.href = `https://wa.me/?text=${encodeURIComponent(`${item.title}\n${item.origin} → ${item.destination}\nEstimated trade surplus ${currency(item.trade_surplus_after_fee_inr ?? item.net_profit_inr)} · broker fee ${currency(item.broker_fee_estimate_inr)}\nPlanning estimate only; verify all inputs.`)}`; wa.target = '_blank'; wa.rel = 'noopener noreferrer'; actions.appendChild(wa);
      const feedback = safe('button', 'feedback', 'Report outcome'); feedback.type = 'button';
      feedback.addEventListener('click', async () => {
        if (adminAuthRequired && !token()) return openAdmin();
        const choice = window.prompt('Enter outcome: closed, fake_price, high_freight, or rejected');
        if (!['closed', 'fake_price', 'high_freight', 'rejected'].includes(choice)) return;
        const note = window.prompt('Optional note or actual price/freight details (up to 3000 characters):') || '';
        try { await api('/log-outcome', { method: 'POST', headers: headers(true), body: JSON.stringify({ opportunity_id: item.id, outcome: choice, note }) }); toast('Outcome recorded; calibration has been updated.'); await refresh(); }
        catch (error) { toast(error.message); }
      }); actions.appendChild(feedback);
      if (item.verification_status !== 'demo') {
        const operations = safe('button', 'feedback', 'Deal operations'); operations.type = 'button';
        operations.addEventListener('click', () => openDealOperations(item));
        actions.appendChild(operations);
      } else {
        actions.appendChild(safe('span', 'demo-operations', 'Demo only · no operations record'));
      }
      card.appendChild(actions);
      root.appendChild(card);
    }
  }

  function drawSignals(items) {
    const root = $('signalList'); root.replaceChildren();
    const district = $('districtFilter').value.trim().toLocaleLowerCase();
    const commodity = $('commodityFilter').value.trim().toLocaleLowerCase();
    const type = $('signalTypeFilter').value;
    const status = $('signalStatusFilter').value;
    const filtered = items.filter((item) => {
      if (!$('includeDemoData').checked && item.is_demo) return false;
      if (district && !(item.location || '').toLocaleLowerCase().includes(district)) return false;
      if (commodity && !(item.commodity || '').toLocaleLowerCase().includes(commodity)) return false;
      if (type && item.signal_type !== type) return false;
      const stale = quoteTypes.has(item.signal_type) && !item.is_fresh;
      if (status === 'fresh' && (!quoteTypes.has(item.signal_type) || stale)) return false;
      if (status === 'stale' && !stale) return false;
      if (status === 'verified' && !item.verified) return false;
      if (status === 'review' && (item.verified || stale || item.is_demo)) return false;
      return true;
    });
    $('signalResultsCount').textContent = `${filtered.length} matching · ${items.length} cached records`;
    if (!filtered.length) {
      const onlyHiddenDemos = items.length && !$('includeDemoData').checked
        && items.every((item) => item.is_demo);
      const message = onlyHiddenDemos
        ? 'Only illustrative demo records are cached. Turn on “Show illustrative demo examples” to view them.'
        : items.length ? 'No signals match these filters.'
        : 'No cached signals yet. Use Add data to harvest configured sources or submit a record.';
      root.appendChild(safe('div', 'empty-board', message));
      return;
    }
    for (const item of filtered) {
      const staleQuote = quoteTypes.has(item.signal_type) && !item.is_fresh;
      const row = safe('article', 'signal-row');
      const title = safe('div', ''); title.appendChild(safe('div', 'signal-title', item.title));
      title.appendChild(safe('div', 'signal-foot', `${item.location || 'Region not parsed'} · ${item.domain} · ${item.is_demo ? 'illustrative sample' : (staleQuote ? 'stale quote; ingest a current offer' : (item.observed_at || 'time unknown'))}`)); row.appendChild(title);
      row.appendChild(safe('div', 'signal-type', item.signal_type.replaceAll('_', ' ')));
      row.appendChild(safe('div', 'signal-source', item.source_name));
      const end = safe('div', '');
      end.appendChild(safe('span', `signal-status ${item.is_demo ? '' : (staleQuote ? 'stale' : (item.verified ? 'verified' : ''))}`, item.is_demo ? 'DEMO' : (staleQuote ? 'STALE' : (item.verified ? 'VERIFIED' : 'REVIEW'))));
      if (item.price_inr_per_tonne) end.appendChild(safe('div', 'signal-price', `${currency(item.price_inr_per_tonne)}/t`));
      if (!item.verified && !item.is_demo && !staleQuote) {
        const verify = safe('button', 'feedback', 'Verify'); verify.type = 'button'; verify.title = 'Records the supplied HTTPS evidence URL; independently check the source.';
        verify.addEventListener('click', async () => {
          if (adminAuthRequired && !token()) return openAdmin();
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

  function drawGaps(items, error = null) {
    const root = $('gapsList'); root.replaceChildren();
    if (error) {
      $('gapCount').textContent = 'Unavailable';
      root.appendChild(safe('div', 'empty-board', `Cross-source gap analysis is unavailable: ${error.message}`));
      return;
    }
    const visibleItems = $('includeDemoData').checked
      ? items
      : items.filter((item) => !item.is_demo);
    $('gapCount').textContent = `${visibleItems.length} pattern(s)`;
    if (!visibleItems.length) {
      const onlyHiddenDemos = items.length && !$('includeDemoData').checked
        && items.every((item) => item.is_demo);
      root.appendChild(safe('div', 'empty-board', onlyHiddenDemos
        ? 'Only illustrative patterns are available. Turn on “Show illustrative demo examples” to view them.'
        : 'No cross-source patterns in fresh cached records. Add current, location-specific signals to reveal gaps.'));
      return;
    }
    for (const item of visibleItems) {
      const card = safe('article', `gap-card${item.is_demo ? ' demo' : ''}`);
      const head = safe('div', 'gap-head');
      const title = safe('h3', 'gap-title', item.title);
      head.appendChild(title);
      head.appendChild(safe('span', `gap-kind${item.is_demo ? ' demo' : ''}`, item.kind.replaceAll('_', ' ')));
      card.appendChild(head);
      card.appendChild(safe('p', 'gap-summary', item.summary));
      const evidenceMeta = `${item.evidence_count} matching record(s) · ${item.source_labels} source label(s) shown · ${item.verified_shown_count} verified in shown evidence`;
      card.appendChild(safe('div', 'gap-meta', evidenceMeta));
      const next = safe('div', 'gap-next');
      next.appendChild(safe('strong', '', 'Next check'));
      next.appendChild(safe('span', '', item.next_step));
      card.appendChild(next);
      const evidenceList = safe('div', 'gap-evidence');
      for (const evidence of item.evidence || []) {
        const row = safe('div', 'gap-evidence-row');
        row.appendChild(safe('span', 'gap-evidence-title', evidence.title));
        const values = [];
        if (evidence.price_inr_per_tonne != null) values.push(`${currency(evidence.price_inr_per_tonne)}/t`);
        if (evidence.quantity_tonnes != null) values.push(`${Number(evidence.quantity_tonnes).toLocaleString('en-IN')} t`);
        row.appendChild(safe('span', 'gap-evidence-source',
          `${evidence.source_name || 'Unknown source'} · ${evidence.location || 'Location missing'}${values.length ? ` · ${values.join(' · ')}` : ''} · ${evidence.verified ? 'verified' : 'unverified'}`));
        evidenceList.appendChild(row);
      }
      card.appendChild(evidenceList);
      root.appendChild(card);
    }
  }

  function renderOperationHistory(events) {
    const root = $('operationHistory'); root.replaceChildren();
    if (!events.length) {
      root.appendChild(safe('div', 'empty-board', 'No deal operations have been recorded.'));
      return;
    }
    for (const event of events) {
      const entry = safe('article', 'operation-event');
      entry.appendChild(safe('div', 'operation-event-title',
        `${event.event_type.replaceAll('_', ' ')} · ${event.party || 'general'} · ${event.operator_name}`));
      entry.appendChild(safe('div', 'operation-event-date', event.created_at || 'Time unavailable'));
      if (event.result) entry.appendChild(safe('div', 'operation-event-result', event.result));
      entry.appendChild(safe('p', 'operation-event-note', event.note));
      const snapshot = event.snapshot || {};
      const snapshotText = [
        snapshot.stage ? `Stage: ${snapshot.stage.replaceAll('_', ' ')}` : '',
        snapshot.verified_stock_tonnes != null ? `Stock: ${snapshot.verified_stock_tonnes} t` : '',
        snapshot.moisture_pct != null ? `Moisture: ${snapshot.moisture_pct}%` : '',
        snapshot.payment_status && snapshot.payment_status !== 'unknown' ? `Payment: ${snapshot.payment_status}` : '',
      ].filter(Boolean).join(' · ');
      if (snapshotText) entry.appendChild(safe('div', 'operation-event-date', snapshotText));
      root.appendChild(entry);
    }
  }

  async function openDealOperations(item) {
    if (adminAuthRequired && !token()) return openAdmin();
    const dialog = $('operationsDialog');
    const form = $('operationsForm');
    form.reset();
    dialog.dataset.opportunityId = item.id;
    $('operationsTitle').textContent = `${item.commodity} · ${item.origin} → ${item.destination}`;
    $('operationsSummary').textContent = `${Number(item.quantity_tonnes).toLocaleString('en-IN')} t · ${item.verification_status.toUpperCase()} opportunity. Operator names are self-entered and are not authenticated identities.`;
    renderOperationHistory([]);
    dialog.showModal();
    try {
      const data = await api(`/opportunities/${encodeURIComponent(item.id)}/operations`, { headers: headers() });
      const row = data.case || {};
      const formValues = {
        operationOperator: row.assigned_operator,
        operationStock: row.verified_stock_tonnes,
        operationMoisture: row.moisture_pct,
        operationGrade: row.quality_grade,
        operationBuyPrice: row.agreed_buy_price_inr_per_tonne,
        operationSalePrice: row.agreed_sale_price_inr_per_tonne,
        operationFreight: row.confirmed_freight_inr_per_tonne,
        operationFeePercent: row.broker_fee_fraction == null ? '' : Number(row.broker_fee_fraction * 100).toFixed(2),
        operationFeePayer: row.broker_fee_payer,
        operationTermsReference: row.terms_reference,
        operationPaymentStatus: row.payment_status === 'unknown' ? '' : row.payment_status,
        operationPaymentReceived: row.payment_received_inr,
      };
      for (const [id, value] of Object.entries(formValues)) $(id).value = value ?? '';
      $('operationsSummary').textContent += ` Current stage: ${(row.stage || 'lead').replaceAll('_', ' ')}.`;
      renderOperationHistory(data.events || []);
    } catch (error) {
      toast(error.message);
    }
  }

  $('operationsClose').addEventListener('click', () => $('operationsDialog').close());
  $('operationsForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    const dialog = $('operationsDialog');
    const submitButton = event.currentTarget.querySelector('button[type="submit"]');
    const payload = {
      event_type: $('operationEventType').value,
      operator_name: $('operationOperator').value.trim(),
      note: $('operationNote').value.trim(),
    };
    const optionalText = {
      party: 'operationParty', result: 'operationResult', stage: 'operationStage',
      quality_grade: 'operationGrade', broker_fee_payer: 'operationFeePayer',
      terms_reference: 'operationTermsReference',
      payment_status: 'operationPaymentStatus',
    };
    for (const [key, id] of Object.entries(optionalText)) {
      const value = $(id).value.trim();
      if (value) payload[key] = value;
    }
    const numericFields = {
      verified_stock_tonnes: 'operationStock',
      moisture_pct: 'operationMoisture',
      agreed_buy_price_inr_per_tonne: 'operationBuyPrice',
      agreed_sale_price_inr_per_tonne: 'operationSalePrice',
      confirmed_freight_inr_per_tonne: 'operationFreight',
      payment_received_inr: 'operationPaymentReceived',
    };
    for (const [key, id] of Object.entries(numericFields)) {
      if ($(id).value !== '') payload[key] = Number($(id).value);
    }
    if ($('operationFeePercent').value !== '') {
      payload.broker_fee_fraction = Number($('operationFeePercent').value) / 100;
    }
    submitButton.disabled = true;
    try {
      await api(`/opportunities/${encodeURIComponent(dialog.dataset.opportunityId)}/operations`, {
        method: 'POST', headers: headers(true), body: JSON.stringify(payload),
      });
      toast('Operation saved to the deal audit history.');
      try {
        const data = await api(`/opportunities/${encodeURIComponent(dialog.dataset.opportunityId)}/operations`, { headers: headers() });
        renderOperationHistory(data.events || []);
        if (data.case) {
          $('operationOperator').value = data.case.assigned_operator || '';
          $('operationsSummary').textContent = `${data.opportunity.commodity} · ${data.opportunity.origin} → ${data.opportunity.destination} · ${Number(data.opportunity.quantity_tonnes).toLocaleString('en-IN')} t. Current stage: ${data.case.stage.replaceAll('_', ' ')}. Operator names are self-entered and are not authenticated identities.`;
        }
      } catch (error) {
        toast(`Saved, but history refresh failed: ${error.message}`);
      }
    } catch (error) {
      toast(error.message);
    } finally {
      submitButton.disabled = false;
    }
  });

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
      const [health, signals, opportunities, calibration, gapsResult] = await Promise.all([
        api('/health'), api('/signals?limit=200'), api('/arbitrage/scan?limit=30'), api('/calibration-stats'),
        api('/gaps').then((data) => ({ data }), (error) => ({ error })),
      ]);
      $('systemState').innerHTML = '<i class="good"></i> SYSTEM READY';
      adminAuthRequired = Boolean(health.admin_auth_required);
      $('adminOpen').hidden = !adminAuthRequired;
      $('signalCount').textContent = signals.count;
      cachedSignals = signals.signals || [];
      cachedOpportunities = opportunities.opportunities || [];
      cachedGaps = gapsResult.data?.gaps || [];
      gapsError = gapsResult.error || null;
      drawSignals(cachedSignals); drawOpportunities(cachedOpportunities); renderCalibration(calibration);
      drawGaps(cachedGaps, gapsError);
      const accessNotice = adminAuthRequired
        ? 'Admin-key protection is enabled.'
        : 'PUBLIC ACCESS: anyone can submit and change records, run scans, and trigger harvests. Do not enter sensitive information.';
      const dataNotice = health.gemini_configured
        ? 'Verify quotes, stock, and freight before acting.'
        : 'Local cost rules are active; verify quotes, stock, and freight before acting.';
      showBanner(`${accessNotice} ${dataNotice}`);
    } catch (error) {
      $('systemState').innerHTML = '<i class="bad"></i> CONNECTION ISSUE';
      $('opportunities').replaceChildren(safe('div', 'empty-board', error.message));
    }
  }
  function showBanner(text) { const node = $('banner'); node.textContent = text; node.hidden = false; }
  function activateTab(tab) {
    document.querySelectorAll('.dashboard-tab').forEach((item) => {
      const selected = item === tab;
      item.classList.toggle('active', selected);
      item.setAttribute('aria-selected', String(selected));
      item.tabIndex = selected ? 0 : -1;
      $(item.getAttribute('aria-controls')).hidden = !selected;
    });
  }
  const tabs = [...document.querySelectorAll('.dashboard-tab')];
  tabs.forEach((tab, index) => {
    tab.addEventListener('click', () => activateTab(tab));
    tab.addEventListener('keydown', (event) => {
      const next = event.key === 'ArrowRight' ? (index + 1) % tabs.length
        : event.key === 'ArrowLeft' ? (index + tabs.length - 1) % tabs.length
          : event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : -1;
      if (next < 0) return;
      event.preventDefault();
      tabs[next].focus();
      activateTab(tabs[next]);
    });
  });
  $('includeDemoData').addEventListener('change', () => {
    drawOpportunities(cachedOpportunities);
    drawSignals(cachedSignals);
    drawGaps(cachedGaps, gapsError);
  });
  ['districtFilter', 'commodityFilter'].forEach((id) => $(id).addEventListener('input', () => drawSignals(cachedSignals)));
  ['signalTypeFilter', 'signalStatusFilter'].forEach((id) => $(id).addEventListener('change', () => drawSignals(cachedSignals)));
  function openAdmin() { $('adminKey').value = token(); $('adminDialog').showModal(); }
  $('adminOpen').addEventListener('click', openAdmin);
  $('adminForm').addEventListener('submit', () => { const value = $('adminKey').value.trim(); if (value) sessionStorage.setItem(KEY_NAME, value); });
  $('clearAdmin').addEventListener('click', () => { sessionStorage.removeItem(KEY_NAME); $('adminKey').value = ''; $('adminDialog').close(); toast('Admin key cleared from this tab.'); });
  $('reloadButton').addEventListener('click', refresh);
  $('scanButton').addEventListener('click', async () => {
    if (adminAuthRequired && !token()) return openAdmin();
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
    if (adminAuthRequired && !token()) return openAdmin();
    $('harvestButton').disabled = true;
    try { const data = await api('/harvest/all', { method: 'POST', headers: headers(true), body: '{}' }); showBanner(`Harvested ${data.harvested} public record(s): ${data.new_signals} new, ${data.updated_signals} refreshed, ${data.unchanged_signals} unchanged. ${data.notice}`); await refresh(); }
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
    if (adminAuthRequired && !token()) return openAdmin();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    if (!form.get('text')?.trim() && !form.get('url')?.trim() && !form.get('file')?.size) return toast('Add text, a public HTTPS URL, or a supported file.');
    const submitButton = formElement.querySelector('button[type="submit"]');
    submitButton.disabled = true;
    try {
      const result = await api('/ingest/anything', { method: 'POST', headers: headers(), body: form });
      formElement.reset();
      $('selectedFile').textContent = 'PDF · image · voice · CSV · max 5 MB';
      toast(result.message || 'Signal ingested for review.');
      await refresh();
    } catch (error) {
      toast(error.message);
    } finally {
      submitButton.disabled = false;
    }
  });
  refresh();
})();
