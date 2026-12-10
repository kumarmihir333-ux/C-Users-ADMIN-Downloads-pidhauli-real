(() => {
  const $ = (id) => document.getElementById(id);
  const keyName = 'pidhauli-admin-key';
  const quoteTypes = new Set(['market_price', 'surplus_supply', 'supply_offer', 'deficit_buyer', 'buyer_demand', 'demand_offer']);
  let adminAuthRequired = false;
  let records = [];
  let toastTimer;

  function token() {
    try { return sessionStorage.getItem(keyName) || ''; } catch (_) { return ''; }
  }

  function headers(json = false) {
    const result = {};
    if (json) result['Content-Type'] = 'application/json';
    if (token()) result['X-Admin-Key'] = token();
    return result;
  }

  async function api(path, options = {}) {
    const response = await fetch(`/arbitrage${path}`, options);
    let body;
    try {
      body = await response.json();
    } catch (error) {
      throw new Error(`Server returned invalid JSON: ${error.message}`);
    }
    if (!response.ok) throw new Error(body.error || `Request failed (${response.status})`);
    return body;
  }

  function safe(tag, className = '', text = '') {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = text;
    return node;
  }

  function toast(message) {
    $('toast').textContent = message;
    $('toast').hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { $('toast').hidden = true; }, 4200);
  }

  function openAdmin() {
    const dialog = $('adminDialog');
    $('adminKey').value = token();
    if (!dialog.open) dialog.showModal();
  }

  function activateTab(tabName) {
    const isData = tabName === 'data';
    $('tabData').classList.toggle('active', isData);
    $('tabData').setAttribute('aria-selected', String(isData));
    $('tabSignals').classList.toggle('active', !isData);
    $('tabSignals').setAttribute('aria-selected', String(!isData));
    $('dataView').hidden = !isData;
    $('signalsView').hidden = isData;
  }

  function renderRecords() {
    const root = $('signalList');
    root.replaceChildren();
    const district = $('districtFilter').value.toLowerCase();
    const commodity = $('commodityFilter').value.trim().toLowerCase();
    const type = $('signalTypeFilter').value;
    const status = $('signalStatusFilter').value;
    const visible = records.filter((item) => {
      if (item.is_demo) return false;
      if (district && !(item.location || '').toLowerCase().includes(district)) return false;
      if (commodity && !(item.commodity || '').toLowerCase().includes(commodity)
        && !(item.title || '').toLowerCase().includes(commodity)) return false;
      if (type && item.signal_type !== type) return false;
      if (status === 'verified' && !item.verified) return false;
      if (status === 'review' && item.verified) return false;
      return true;
    });

    $('signalResultsCount').textContent = `${visible.length} records · ${records.filter((item) => !item.is_demo).length} saved`;
    if (!visible.length) {
      root.appendChild(safe('div', 'empty-board', records.length
        ? 'No saved records match these filters.'
        : 'No records are saved yet. Collect a source or submit a record for review.'));
      return;
    }

    for (const item of visible) {
      const staleQuote = quoteTypes.has(item.signal_type) && !item.is_fresh;
      const row = safe('article', 'signal-row');
      const title = safe('div');
      title.appendChild(safe('div', 'signal-title', item.title || 'Untitled record'));
      title.appendChild(safe('div', 'signal-foot', `${item.location || 'Place not recorded'} · ${item.domain || 'source type unknown'} · ${item.observed_at || 'date unknown'}`));
      row.appendChild(title);
      row.appendChild(safe('div', 'signal-type', (item.signal_type || 'record').replaceAll('_', ' ')));
      row.appendChild(safe('div', 'signal-source', item.source_name || 'Source not recorded'));
      const end = safe('div');
      const label = staleQuote ? 'STALE' : (item.verified ? 'VERIFIED' : 'REVIEW');
      end.appendChild(safe('span', `signal-status ${item.verified ? 'verified' : (staleQuote ? 'stale' : '')}`, label));
      if (item.price_inr_per_tonne) {
        end.appendChild(safe('div', 'signal-price', `${Number(item.price_inr_per_tonne).toLocaleString('en-IN')}/t`));
      }
      if (!item.verified && !staleQuote) {
        const verify = safe('button', 'feedback', 'Verify');
        verify.type = 'button';
        verify.title = 'Provide an HTTPS source or verification evidence URL.';
        verify.addEventListener('click', async () => {
          if (adminAuthRequired && !token()) return openAdmin();
          const evidence = item.source_url || window.prompt('Paste the HTTPS source or verification evidence URL');
          if (!evidence) return;
          const note = window.prompt('Optional verification note') || '';
          try {
            await api(`/signals/${encodeURIComponent(item.id)}/verify`, {
              method: 'POST',
              headers: headers(true),
              body: JSON.stringify({ evidence_url: evidence, note }),
            });
            toast('Record verified with evidence.');
            await refresh();
          } catch (error) {
            toast(error.message);
          }
        });
        end.appendChild(verify);
      }
      row.appendChild(end);
      root.appendChild(row);
    }
  }

  async function refresh() {
    try {
      const [health, result] = await Promise.all([api('/health'), api('/signals?limit=200')]);
      adminAuthRequired = Boolean(health.admin_auth_required);
      $('adminOpen').hidden = !adminAuthRequired;
      $('systemState').innerHTML = '<i class="good"></i> DATA STORE CONNECTED';
      records = result.signals || [];
      renderRecords();
    } catch (error) {
      $('systemState').innerHTML = '<i class="bad"></i> DATA STORE UNAVAILABLE';
      $('signalList').replaceChildren(safe('div', 'empty-board', error.message));
      $('signalResultsCount').textContent = '';
    }
  }

  $('tabData').addEventListener('click', () => activateTab('data'));
  $('tabSignals').addEventListener('click', () => activateTab('signals'));
  $('reloadButton').addEventListener('click', refresh);
  for (const id of ['districtFilter', 'commodityFilter', 'signalTypeFilter', 'signalStatusFilter']) {
    $(id).addEventListener('input', renderRecords);
    $(id).addEventListener('change', renderRecords);
  }

  $('adminOpen').addEventListener('click', openAdmin);
  $('adminForm').addEventListener('submit', (event) => {
    event.preventDefault();
    try {
      sessionStorage.setItem(keyName, $('adminKey').value.trim());
    } catch (_) {
      toast('This browser does not allow session storage.');
      return;
    }
    $('adminDialog').close();
    refresh();
  });
  $('clearAdmin').addEventListener('click', () => {
    try { sessionStorage.removeItem(keyName); } catch (_) { /* Storage is optional. */ }
    $('adminKey').value = '';
    $('adminDialog').close();
    refresh();
  });

  $('harvestButton').addEventListener('click', async () => {
    if (adminAuthRequired && !token()) return openAdmin();
    const button = $('harvestButton');
    button.disabled = true;
    try {
      const result = await api('/harvest/all', {
        method: 'POST',
        headers: headers(true),
        body: JSON.stringify({}),
      });
      toast(result.message || 'Source collection finished.');
      activateTab('signals');
      await refresh();
    } catch (error) {
      toast(error.message);
    } finally {
      button.disabled = false;
    }
  });

  $('signalFile').addEventListener('change', (event) => {
    const file = event.target.files[0];
    $('selectedFile').textContent = file ? `${file.name} · ${(file.size / 1024 / 1024).toFixed(2)} MB` : 'PDF · image · voice · CSV · max 5 MB';
  });

  $('ingestForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    if (adminAuthRequired && !token()) return openAdmin();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    if (!form.get('text')?.trim() && !form.get('url')?.trim() && !form.get('file')?.size) {
      return toast('Add text, a public HTTPS URL, or a supported file.');
    }
    const button = formElement.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      const result = await api('/ingest/anything', { method: 'POST', headers: headers(), body: form });
      formElement.reset();
      $('selectedFile').textContent = 'PDF · image · voice · CSV · max 5 MB';
      toast(result.message || 'Record submitted for review.');
      activateTab('signals');
      await refresh();
    } catch (error) {
      toast(error.message);
    } finally {
      button.disabled = false;
    }
  });

  refresh();
})();
