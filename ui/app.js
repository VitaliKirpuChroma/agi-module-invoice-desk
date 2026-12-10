// Invoice Desk's page: invoices with status and totals, an editor with a live preview laid out like the PDF, clients, receivables and revenue, and the business profile.
(function () {
  'use strict';
  const { h, api, toast, guard, table, empty, badge, actions } = window.kit;
  const app = document.getElementById('app');
  const LANGS = [['en', 'English'], ['de', 'Deutsch'], ['fr', 'Français'], ['es', 'Español'], ['et', 'Eesti']];
  const MODES = [['standard', 'Standard VAT'], ['reverse_charge', 'Reverse charge'], ['exempt', 'VAT exempt']];
  const STATES = { draft: ['Draft', ''], issued: ['Open', 'info'], sent: ['Sent', 'info'], paid: ['Paid', 'ok'], overdue: ['Overdue', 'bad'], cancelled: ['Cancelled', ''], accepted: ['Accepted', 'ok'] };
  let show = null;
  let filter = 'all';
  let editing = null;

  function money(value, cur) {
    const n = Number(value || 0);
    let digits = 2;
    try { digits = new Intl.NumberFormat(undefined, { style: 'currency', currency: cur }).resolvedOptions().maximumFractionDigits; } catch (e) { digits = 2; }
    return n.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits }) + ' ' + (cur || '');
  }
  function sums(byCur) { const k = Object.keys(byCur || {}); return k.length ? k.map((c) => money(byCur[c], c)).join(' · ') : '0'; }
  function stateBadge(r) {
    if (r.kind === 'credit_note') return badge('Credit note', 'warn');
    const [text, kind] = STATES[r.state] || [r.state, ''];
    const part = r.kind === 'invoice' && ['issued', 'sent', 'overdue'].includes(r.state) && Number(r.paid) > 0;
    return h('span', null, badge(text, kind), part ? h('span', null, ' ', badge('part paid', 'warn')) : null);
  }
  function field(label, input, hint) { return h('label', { class: 'k-field' }, h('span', { text: label }), input, hint ? h('span', { class: 'id-hint', text: hint }) : null); }
  function input(value, attrs) { return h('input', Object.assign({ class: 'k-input', value: value == null ? '' : String(value) }, attrs || {})); }
  function select(options, value) { const s = h('select', { class: 'k-select' }, options.map(([v, t]) => h('option', { value: v, text: t }))); s.value = value || options[0][0]; return s; }
  function area(value, rows) { const t = h('textarea', { class: 'k-input', rows: rows || 3 }); t.value = value || ''; return t; }
  function localDay() { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; }
  function loading() { return h('div', { class: 'k-empty' }, h('span', { class: 'k-spin' })); }

  async function invoices() {
    app.replaceChildren(loading());
    const [sum, list] = await Promise.all([api('api/summary'), api('api/invoices', { query: { status: filter } })]).catch((e) => { toast(e.message, 'error'); return [null, null]; });
    if (!sum) return;
    if (!sum.setup) {
      app.replaceChildren(h('div', { class: 'k-card' }, empty('Set up your business first', 'Your name, address and IBAN go on every invoice. It takes a minute.', h('button', { class: 'k-btn k-btn--primary', text: 'Set up business', onclick: () => show('business') }))));
      return;
    }
    const stat = (value, label, cls) => h('div', { class: 'k-card ' + (cls || '') }, kit.stat(value, label));
    const stats = h('div', { class: 'id-stats' },
      stat(sums(sum.open), `Open · ${sum.counts.open} invoice${sum.counts.open === 1 ? '' : 's'}`),
      stat(sums(sum.overdue), `Overdue · ${sum.counts.overdue}`, sum.counts.overdue ? 'is-bad' : ''),
      stat(sums(sum.paid_this_year), `Paid in ${sum.year}`, 'is-ok'),
      stat(String(sum.counts.draft), 'Drafts'));
    const chips = h('div', { class: 'id-chips' }, [['all', 'All'], ['draft', 'Drafts'], ['open', 'Open'], ['overdue', 'Overdue'], ['paid', 'Paid'], ['cancelled', 'Cancelled']].map(([id, label]) =>
      h('button', { class: 'id-chip' + (filter === id ? ' is-on' : ''), text: label, onclick: () => { filter = id; invoices(); } })));
    const rows = list.documents;
    const body = rows.length ? table(rows, [
      { label: 'Number', render: (r) => h('span', { class: 'id-num', text: r.label }) },
      { label: 'Type', render: (r) => r.kind === 'invoice' ? 'Invoice' : r.kind === 'quote' ? 'Quote' : 'Credit note' },
      { label: 'Client', key: 'client' },
      { label: 'Date', render: (r) => r.issue_date || '' },
      { label: 'Due', render: (r) => r.due_date || '' },
      { label: 'Total', num: true, render: (r) => money(r.gross, r.currency) },
      { label: 'Balance', num: true, render: (r) => Number(r.balance) ? money(r.balance, r.currency) : '' },
      { label: 'Status', render: stateBadge },
    ], { onclick: (r) => openDoc(r.id), height: 'calc(100vh - 290px)' })
      : empty(filter === 'all' ? 'No invoices yet' : 'Nothing here', filter === 'all' ? 'Make your first invoice: pick a client, add lines, press Create.' : 'Try another filter.',
        filter === 'all' ? h('button', { class: 'k-btn k-btn--primary', text: 'New invoice', onclick: () => newInvoice() }) : null);
    app.replaceChildren(stats, h('div', { class: 'k-card' }, h('div', { class: 'k-row', style: { marginBottom: '10px' } }, h('h2', { class: 'k-grow', text: 'Invoices, quotes and credit notes' }), chips), body));
  }

  function download(d) {
    if (d.number && d.pdf) toast('Its PDF is in your work folder: ' + d.pdf, 'ok', 9000);
    else guard(() => kit.download(`api/invoices/${d.id}/pdf`));
  }

  async function openDoc(id) {
    const d = await guard(() => api('api/invoices/' + id));
    if (!d) return;
    const paper = h('div', { class: 'id-detail' });
    paper.innerHTML = d.html;
    const buttons = [h('button', { class: 'k-btn', text: '⤓ Save PDF', title: 'Saved to your work folder', onclick: () => download(d) })];
    const act = async (status, extra, okText) => {
      const r = await guard(() => api(`api/invoices/${d.id}/mark`, { body: Object.assign({ status }, extra || {}) }), okText);
      if (r) { close(); if (r.credit_note) toast('Credit note ' + r.credit_note + ' made', 'ok'); refresh(); }
    };
    if (d.status === 'draft') {
      buttons.push(h('button', { class: 'k-btn', text: 'Edit', onclick: () => { close(); newInvoice(d); } }));
      buttons.push(h('button', { class: 'k-btn k-btn--primary', text: 'Make final', onclick: () => act('final', null, 'Numbered') }));
    }
    if (['issued'].includes(d.status)) buttons.push(h('button', { class: 'k-btn', text: 'Mark sent', onclick: () => act('sent', null, 'Marked sent') }));
    if (d.kind === 'invoice' && ['issued', 'sent'].includes(d.status)) {
      const amount = input(d.balance, { type: 'number', step: '0.01', style: { width: '110px' } });
      const date = input(localDay(), { type: 'date' });
      buttons.push(h('span', { class: 'k-row' }, amount, date, h('button', { class: 'k-btn k-btn--primary', text: 'Record payment', onclick: () => act('paid', { amount: amount.value, date: date.value }, 'Payment recorded') })));
    }
    if (d.kind === 'quote' && ['issued', 'sent'].includes(d.status)) {
      buttons.push(h('button', { class: 'k-btn k-btn--primary', text: 'Turn into invoice', onclick: () => { close(); newInvoice(Object.assign({}, d, { id: null, status: 'draft', kind: 'invoice', from_quote: d.number })); } }));
    }
    if (d.status !== 'cancelled' && d.kind !== 'credit_note') {
      buttons.push(h('button', { class: 'k-btn k-btn--danger', text: 'Cancel…', onclick: async () => {
        const ok = await kit.confirm(d.number ? `Cancel ${d.number}? A credit note is made for it; nothing is deleted.` : 'Cancel this draft?', 'Cancel it', 'danger');
        if (ok) act('cancelled', null, 'Cancelled');
      } }));
    }
    const info = [];
    if (d.payments && d.payments.length) info.push(h('div', { class: 'k-small k-muted', text: 'Payments: ' + d.payments.map((p) => `${p.date} ${money(p.amount, d.currency)}${p.note ? ' (' + p.note + ')' : ''}`).join(', ') }));
    if (d.pdf) info.push(h('div', { class: 'k-small k-muted', title: d.pdf, text: 'Saved as ' + d.pdf.split(/[\\/]/).pop() + ' in your work folder' }));
    const root = h('div', { class: 'k-sheet id-sheet', onclick: (e) => { if (e.target === root) close(); } },
      h('div', { class: 'k-sheet__box', role: 'dialog' },
        h('header', null, h('h3', { class: 'k-grow', text: (d.kind === 'quote' ? 'Quote ' : d.kind === 'credit_note' ? 'Credit note ' : 'Invoice ') + d.label + ' · ' + d.client_name }), stateBadge(d), h('button', { class: 'k-btn k-btn--ghost', text: '✕', onclick: () => close() })),
        h('div', null, h('div', { class: 'k-row', style: { marginBottom: '12px' } }, buttons), info, paper)));
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    function close() { root.remove(); document.removeEventListener('keydown', onKey); }
    document.addEventListener('keydown', onKey);
    document.body.append(root);
  }

  async function newInvoice(from) {
    editing = from || null;
    const [biz, cl] = await Promise.all([api('api/business'), api('api/clients')]).catch((e) => { toast(e.message, 'error'); return [null, null]; });
    if (!biz) return;
    if (!biz.name) { show('business'); toast('Set up your business first', 'info'); return; }
    if (show && location.hash !== '#new') { show('new', true); }
    const d = from || {};
    const listId = 'id-clients';
    const datalist = h('datalist', { id: listId }, cl.clients.map((c) => h('option', { value: c.name })));
    const client = input(d.client_name || '', { list: listId, placeholder: 'Client name (new names are added)' });
    const kind = select([['invoice', 'Invoice'], ['quote', 'Quote']], d.kind || 'invoice');
    const currency = input(d.currency || '', { placeholder: biz.currency, maxlength: 3 });
    const language = select([['', 'Client or default']].concat(LANGS), d.language || '');
    const mode = select([['', 'Client or standard']].concat(MODES), d.vat_mode || '');
    const due = input(d.due_days == null ? '' : d.due_days, { type: 'number', min: 0, max: 365, placeholder: String(biz.payment_days) });
    const notes = area(d.notes || '', 2);
    const tbody = h('div', { class: 'id-lines' });
    const preview = h('div', { class: 'id-paperwrap' }, loading());
        function addLine(l) {
      l = l || {};
      const cells = {
        description: area(l.description || '', 1), qty: input(l.qty || '1', { class: 'k-input num' }), unit: input(l.unit || '', { placeholder: 'h' }),
        price: input(l.price || '', { class: 'k-input num', placeholder: '0.00' }), discount: input(l.discount && l.discount !== '0' ? l.discount : '', { class: 'k-input num', placeholder: '0' }),
        vat_rate: input(l.vat_rate == null ? '' : l.vat_rate, { class: 'k-input num', placeholder: biz.vat_rate }),
      };
      cells.description.placeholder = 'Description';
      const small = (label, el) => h('label', { class: 'id-cell' }, h('span', { text: label }), el);
      const tr = h('div', { class: 'id-line' },
        h('div', { class: 'id-line__desc' }, cells.description, h('button', { class: 'k-btn k-btn--ghost', title: 'Remove line', text: '✕', onclick: () => { tr.remove(); changed(); } })),
        h('div', { class: 'id-line__nums' }, small('Qty', cells.qty), small('Unit', cells.unit), small('Price', cells.price), small('Disc %', cells.discount), small('VAT %', cells.vat_rate)));
      tr._cells = cells;
      tbody.append(tr);
      return cells;
    }
    function items() {
      return [...tbody.children].map((tr) => { const c = tr._cells; const o = {}; for (const k of Object.keys(c)) o[k] = c[k].value.trim(); return o; })
        .filter((o) => o.description || o.price);
    }
    function payload() {
      const p = { client: client.value.trim(), kind: kind.value, currency: currency.value.trim(), language: language.value, vat_mode: mode.value, due_days: due.value, notes: notes.value.trim(), items: items() };
      if (editing && editing.id && editing.status === 'draft') p.draft_id = editing.id;
      return p;
    }
    let timer = null;
    let seq = 0;
    function changed() {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const mine = ++seq;
        try {
          const r = await api('api/preview', { body: payload() });
          if (mine !== seq) return;
          preview.innerHTML = r.html;
        } catch (e) { if (mine === seq) preview.replaceChildren(empty('No preview', e.message)); }
      }, 250);
    }
    (d.lines && d.lines.length ? d.lines : [{}]).forEach(addLine);
    const form = h('div', { class: 'k-card id-form' },
      h('h2', { text: editing && editing.id ? `Edit draft #${editing.id}` : (d.from_quote ? `Invoice from quote ${d.from_quote}` : 'New invoice') }),
      field('Client', client), datalist,
      h('div', { class: 'k-grid' }, field('Type', kind), field('Currency', currency), field('Due in days', due), field('Language', language), field('VAT', mode)),
      h('div', null, h('span', { class: 'id-hint', text: 'Lines (prices before VAT)' }), tbody),
      h('div', { class: 'k-row' }, h('button', { class: 'k-btn', text: '+ Add line', onclick: () => { addLine().description.focus(); changed(); } })),
      field('Notes on the invoice', notes, 'A project name, PO number or thank-you. Payment terms come from your business profile.'),
      h('div', { class: 'k-row k-row--end' },
        h('button', { class: 'k-btn', text: 'Save draft', onclick: () => save(true) }),
        h('button', { class: 'k-btn k-btn--primary', text: kind.value === 'quote' ? 'Create quote' : 'Create invoice', onclick: () => save(false) })));
    kind.addEventListener('change', () => { form.querySelector('.k-btn--primary').textContent = kind.value === 'quote' ? 'Create quote' : 'Create invoice'; });
    form.addEventListener('input', changed);
    form.addEventListener('change', changed);
    async function save(draft) {
      const p = payload();
      if (!p.client) { toast('Pick or type a client', 'error'); client.focus(); return; }
      if (!p.items.length) { toast('Add at least one line with a description and price', 'error'); return; }
      p.draft = draft;
      if (d.from_quote && !draft) p.from_quote = d.from_quote;
      const r = await guard(() => api('api/invoices', { body: p }));
      if (!r) return;
      (r.said || []).forEach((s) => toast(s, 'info', 6000));
      toast(draft ? `Draft #${r.document.id} saved` : `${r.document.number} created`, 'ok');
      editing = null;
      filter = draft ? 'draft' : 'all';
      show('invoices');
      openDoc(r.document.id);
    }
    app.replaceChildren(h('div', { class: 'id-split' }, form, preview));
    changed();
  }

  async function clients() {
    app.replaceChildren(loading());
    const r = await guard(() => api('api/clients'));
    if (!r) return;
    const add = h('button', { class: 'k-btn k-btn--primary', text: '+ Add client', onclick: () => editClient({}) });
    const body = r.clients.length ? table(r.clients, [
      { label: 'Name', key: 'name' }, { label: 'Email', key: 'email' }, { label: 'VAT ID', key: 'vat_id' },
      { label: 'Currency', render: (c) => c.currency || '' }, { label: 'VAT', render: (c) => c.vat_mode ? c.vat_mode.replace('_', ' ') : '' },
      { label: 'Invoices', num: true, key: 'invoices' }, { label: 'Owes', num: true, render: (c) => Object.keys(c.open).length ? sums(c.open) : '' },
    ], { onclick: editClient, height: 'calc(100vh - 220px)' }) : empty('No clients yet', 'Add one, or just type a new name when you make an invoice.', null);
    app.replaceChildren(h('div', { class: 'k-card' }, h('div', { class: 'k-row', style: { marginBottom: '10px' } }, h('h2', { class: 'k-grow', text: 'Clients' }), add), body));
  }

  async function editClient(c) {
    const f = {
      name: input(c.name), email: input(c.email, { type: 'email' }), address: area(c.address, 3), vat_id: input(c.vat_id), country: input(c.country, { maxlength: 2, placeholder: 'DE' }),
      currency: input(c.currency, { maxlength: 3, placeholder: 'default' }), language: select([['', 'Default']].concat(LANGS), c.language), vat_mode: select([['', 'Standard']].concat(MODES), c.vat_mode),
      payment_days: input(c.payment_days == null ? '' : c.payment_days, { type: 'number', min: 0, max: 365, placeholder: 'default' }), notes: area(c.notes, 2),
    };
    const box = h('div', { class: 'id-form' }, field('Name', f.name), field('Address', f.address), h('div', { class: 'k-grid' }, field('Email', f.email), field('VAT ID', f.vat_id), field('Country', f.country), field('Currency', f.currency), field('Language', f.language), field('VAT', f.vat_mode), field('Due in days', f.payment_days)), field('Private notes', f.notes),
      h('span', { class: 'id-hint', text: 'Reverse charge: for business clients in another EU country; their VAT ID is printed and VAT is 0%.' }));
    const ok = await kit.sheet(c.id ? 'Edit ' + c.name : 'New client', box, [['Cancel', false], ['Save', true, 'primary']]);
    if (!ok) return;
    const body = { id: c.id || null };
    for (const k of Object.keys(f)) body[k] = f[k].value.trim();
    if (await guard(() => api('api/clients', { body }), 'Client saved')) clients();
  }

  async function reports() {
    app.replaceChildren(loading());
    const year = new Date().getFullYear();
    const from = input(year + '-01-01', { type: 'date' });
    const to = input(localDay(), { type: 'date' });
    const group = select([['month', 'By month'], ['client', 'By client'], ['vat_rate', 'By VAT rate']], 'month');
    const out = h('div');
    const aging = h('div');
    async function run(csv) {
      const r = await guard(() => api('api/revenue', { query: { from: from.value, to: to.value, group_by: group.value, csv: csv ? '1' : '' } }));
      if (!r) return;
      if (csv && r.files.length) toast('CSV written: ' + r.files.join(' and '), 'ok', 9000);
      const rows = r.rows.map((x) => Object.assign({}, x));
      out.replaceChildren(rows.length ? table(rows, [
        { label: group.options[group.selectedIndex].text.replace('By m', 'M').replace('By c', 'C').replace('By V', 'V'), key: 'group' }, { label: 'Docs', num: true, key: 'documents' },
        { label: 'Net', num: true, render: (x) => money(x.net, x.currency) }, { label: 'VAT', num: true, render: (x) => money(x.vat, x.currency) }, { label: 'Gross', num: true, render: (x) => money(x.gross, x.currency) },
      ]) : empty('No final invoices in this period'),
      h('div', { class: 'k-row', style: { marginTop: '8px' } }, Object.entries(r.totals).map(([c, t]) => h('b', { text: `Total ${money(t.net, c)} net · ${money(t.vat, c)} VAT · ${money(t.gross, c)}` }))));
    }
    const rec = await guard(() => api('api/receivables'));
    if (rec) {
      const cols = [['not_due', 'Not due'], ['0-30', '0–30'], ['31-60', '31–60'], ['61-90', '61–90'], ['90+', '90+']];
      aging.replaceChildren(rec.clients.length ? table(rec.clients, [{ label: 'Client', key: 'client' }].concat(cols.map(([k, l]) => ({ label: l, num: true, render: (x) => Number(x[k]) ? money(x[k], x.currency) : '' })), [{ label: 'Total', num: true, render: (x) => money(x.total, x.currency) }]))
        : empty('Nobody owes you anything', 'Unpaid invoices show here by how late they are.'));
    }
    group.addEventListener('change', () => run(false));
    from.addEventListener('change', () => run(false));
    to.addEventListener('change', () => run(false));
    app.replaceChildren(
      h('div', { class: 'k-card' }, h('h2', { text: 'Receivables by days past due' }), aging),
      h('div', { class: 'k-card' }, h('h2', { text: 'Revenue' }), h('div', { class: 'k-row', style: { marginBottom: '10px' } }, field('From', from), field('To', to), field('Group', group), h('span', { class: 'k-grow' }),
        h('button', { class: 'k-btn', text: 'Write CSV for accountant', onclick: () => run(true) })), out));
    run(false);
  }

  async function business() {
    app.replaceChildren(loading());
    const b = await guard(() => api('api/business'));
    if (!b) return;
    const f = {
      name: input(b.name), address: area(b.address, 3), email: input(b.email), phone: input(b.phone), website: input(b.website), vat_id: input(b.vat_id), reg_no: input(b.reg_no),
      iban: input(b.iban, { placeholder: 'DE89 3704 0044 0532 0130 00' }), bic: input(b.bic), bank: input(b.bank), currency: input(b.currency, { maxlength: 3 }), language: select(LANGS, b.language),
      payment_days: input(b.payment_days, { type: 'number', min: 0, max: 365 }), vat_rate: input(b.vat_rate), terms: input(b.terms, { placeholder: 'Payment terms: 14 days net.' }), footer: input(b.footer),
    };
    const logoBox = h('div', { class: 'k-row' });
    function drawLogo(path) {
      logoBox.replaceChildren(path ? h('span', { class: 'k-small k-muted', text: 'Logo: ' + path.split(/[\\/]/).pop() }) : h('span', { class: 'k-small k-muted', text: 'No logo: your name is printed instead.' }),
        path ? h('button', { class: 'k-btn k-btn--ghost', text: 'Remove', onclick: async () => { const r = await guard(() => api('api/logo/remove', { body: {} }), 'Logo removed'); if (r) drawLogo(r.logo); } }) : null);
    }
    drawLogo(b.logo);
    const drop = kit.dropZone(h('div', { text: 'Drop a PNG or JPEG logo here, or ', style: { cursor: 'pointer' } }, h('a', { href: '#', 'data-pick': '', text: 'choose one', onclick: (e) => e.preventDefault() })), async (files) => {
      const r = await guard(() => api('api/logo', { body: files[0] }), 'Logo saved');
      if (r) drawLogo(r.logo);
    });
    const save = async () => {
      const body = {};
      for (const k of Object.keys(f)) body[k] = f[k].value.trim();
      if (await guard(() => api('api/business', { body }), 'Saved')) business();
    };
    app.replaceChildren(h('div', { class: 'k-card id-form', style: { maxWidth: '860px' } },
      h('h2', { text: 'Your business' }), h('p', { class: 'id-hint', text: 'Printed on every new invoice. Final invoices keep the details they were made with.' }),
      field('Name', f.name), field('Address', f.address),
      h('div', { class: 'k-grid' }, field('Email', f.email), field('Phone', f.phone), field('Website', f.website), field('VAT ID', f.vat_id), field('Registration no.', f.reg_no)),
      h('h3', { text: 'Getting paid' }),
      h('p', { class: 'id-hint', text: 'With an IBAN, euro invoices carry a GiroCode (SEPA QR) that banking apps scan to pay.' }),
      h('div', { class: 'k-grid' }, field('IBAN', f.iban), field('BIC', f.bic), field('Bank', f.bank)),
      h('div', { class: 'k-grid' }, field('Currency', f.currency), field('Language', f.language), field('Due in days', f.payment_days), field('Default VAT %', f.vat_rate)),
      field('Payment terms line', f.terms), field('Footer', f.footer),
      h('h3', { text: 'Logo' }), logoBox, drop,
      h('div', { class: 'k-row k-row--end' }, h('button', { class: 'k-btn k-btn--primary', text: 'Save', onclick: save }))));
  }

  function refresh() { if (show) show(location.hash.slice(1) || 'invoices'); }

  actions(h('button', { class: 'k-btn k-btn--primary', text: '+ New invoice', onclick: () => { editing = null; show('new'); } }));
  const views = { invoices, new: () => newInvoice(editing), clients, reports, business };
  let quiet = false;
  const opened = /^#doc=(\d+)$/.exec(location.hash); // a link like #doc=12 opens that document over the list
  show = kit.tabs([['invoices', 'Invoices'], ['new', 'New invoice'], ['clients', 'Clients'], ['reports', 'Reports'], ['business', 'Business']], (id, keep) => { if (!quiet) views[id](); });
  const tabShow = show;
  show = (id, silent) => { quiet = !!silent; tabShow(id); quiet = false; };
  if (opened) openDoc(Number(opened[1]));
})();
