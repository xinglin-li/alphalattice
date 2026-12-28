/* A capability's run: its parameters as its manifest declares them, and the receipt of a run. The form is the capability's input
 * schema read as fields: a string, integer, number or boolean parameter, or an array of them, is a field of its own; any other
 * parameter goes in one JSON field. A run answers its receipt, or the Host's refusal by name. It stands last on the capability's
 * own page (`LiveShelf`); what a model may be read with (`live-ranking.js`) comes from the same list, read once a visit, and only
 * once one of the two asks for it. */
const LivePlugins = (() => {
  const pages = new Set(['plugins']);
  const S = {body: null, error: '', loading: false, ticket: 0, ran: null}; // `ran`: the last run, with the capability it was of
  const SCALARS = new Set(['string', 'integer', 'number', 'boolean']);
  /* The capability whose page is open: by its key on the shelf, or by its id, as addresses had it before. */
  const addressed = () => { const at = hashParams(), key = at.get('card') || ''; return at.get('capability') || key.slice(key.indexOf(':') + 1); };
  async function ensure() {
    if (S.body || S.loading || S.error) return;
    const ticket = ++S.ticket; S.loading = true;
    try { const b = await Data.read('/api/plugins'); if (ticket === S.ticket) S.body = b; }
    catch (e) { if (ticket === S.ticket) S.error = e.message; }
    finally { if (ticket === S.ticket) { S.loading = false; if (pages.has(app.page)) render(); else patchMain(); } }
  }
  function leave() { S.ticket++; S.body = null; S.error = ''; S.loading = false; if (!S.ran?.busy) S.ran = null; }
  function refresh() { leave(); render(); }
  /* Each parameter with the field it takes: its own for a scalar or an array of scalars, else the JSON field. */
  const kindOf = (spec) => spec.type === 'array' && SCALARS.has(spec.items?.type) ? 'array' : SCALARS.has(spec.type) ? spec.type : '';
  const params = (p) => Object.entries(p.input_schema?.properties || {}).map(([name, spec]) => ({name, spec, kind: kindOf(spec), required: (p.input_schema.required || []).includes(name)}));
  /* Each control carries the schema's names in quoted, escaped slots; a boolean is true, false or not given. */
  function control({name, spec, kind, required}) {
    const id = 'plugin-' + name, item = spec.items?.type || '', label = html`<span class="mono">${name}</span>${required ? ' *' : ''}`;
    const input = kind === 'boolean'
      ? html`<select id="${id}" class="ui-field" data-plugin-param="${name}" data-kind="${kind}" data-item="${item}"><option value=""></option><option value="true">true</option><option value="false">false</option></select>`
      : html`<input id="${id}" class="ui-field" type="${kind === 'integer' || kind === 'number' ? 'number' : 'text'}" data-plugin-param="${name}" data-kind="${kind}" data-item="${item}">`;
    const hint = kind === 'array' ? t('plugins.label.array_hint') : spec.description || '';
    return html`<div class="field"><label for="${id}">${label}</label>${input}${hint ? html`<small>${hint}</small>` : ''}</div>`;
  }
  const typed = (kind, text) => kind === 'integer' ? Number.parseInt(text, 10) : kind === 'number' ? Number(text) : kind === 'boolean' ? text === 'true' : text;
  /* The parameters as the form holds them: each field by its kind, an empty one not given; the JSON field's beside them. */
  function values() {
    const all = {...JSON.parse($('#plugin-params')?.value || '{}')};
    for (const el of $$('[data-plugin-param]')) {
      const {pluginParam: name, kind, item} = el.dataset, text = el.value.trim();
      if (!text) continue;
      all[name] = kind === 'array' ? text.split(',').map((v) => typed(item, v.trim())) : typed(kind, text);
    }
    return all;
  }
  /* The form is read before the page repaints, which replaces its controls. */
  async function run() {
    const p = (S.body?.capabilities || []).find((x) => x.capability === addressed());
    if (!p || S.ran?.busy) return;
    const ran = S.ran = {of: p.capability, busy: false, receipt: null, refused: ''};
    let payload;
    try { payload = {capability: p.capability, params: values()}; }
    catch (e) { ran.refused = e.message; render(); return; }
    ran.busy = true; render();
    try { ran.receipt = (await Data.post('/api/plugins/run', payload)).receipt; }
    catch (e) { ran.refused = e.message; }
    finally { ran.busy = false; if (pages.has(app.page)) render(); }
  }
  function receipt(r) {
    return panel(t('Receipt'), '', html`${kv([[t('Status'), codeWords(r.status)], [t('plugins.label.idempotency_key'), hashCell(r.idempotency_key)], [t('Run time'), durationText(r.wall_ms)], [t('Output'), html`<pre class="code-block">${JSON.stringify(r.output, null, 2)}</pre>`]], 'kv-columns')}`);
  }
  /* The last part of a capability's page: what stops it from being read, its form, and the receipt of its last run. */
  function form(id) {
    void ensure();
    const ran = S.ran?.of === id ? S.ran : {};
    const p = (S.body?.capabilities || []).filter((x) => x.capability === id)[0];
    const top = html`${S.error ? notRead(t('plugins.label.not_read'), S.error, explainCode(S.error), btn(t('Read again'), 'plugins-refresh', '', 'button compact')) : ''}${ran.refused ? notRead(t('plugins.label.run_refused'), ran.refused, explainCode(ran.refused)) : ''}`;
    if (!p) return html`${top}${S.error || S.body ? '' : skeleton('rows')}`;
    const fields = params(p), own = fields.filter((f) => f.kind), others = fields.filter((f) => !f.kind);
    const json = others.length ? html`<div class="field"><label for="plugin-params">${t('plugins.label.other_params')}: <span class="mono">${others.map((f) => f.name).join(', ')}</span></label><textarea id="plugin-params" class="ui-field" rows="4">{}</textarea></div>` : '';
    const run = panel(t('Run'), html`${codeWords(p.effect_mode)} \u00b7 ${t('plugins.label.form_note')}`, html`${own.map(control)}${json}${typedBtn(t('Run'), 'plugin-run', '', 'button primary', S.ran?.busy ? 'Waiting for the product owner' : '')}`);
    return html`${top}${run}${ran.receipt ? receipt(ran.receipt) : ''}`;
  }
  async function answer(value) {
    const [id, choice] = value.split(':');
    const decision = (Data.decisions() || []).find((row) => row.kind === 'PLUGIN_ACTIVATION' && row.decision_id === id);
    const request = decision?.next_requests?.[choice];
    if (request?.operation !== 'DECISION_ANSWER') return;
    try {
      await Data.post(Data.route(request.operation), request);
      notify(t('plugins.activation.recorded'));
    } catch (e) { // as a question's answer: why it was not taken is said before the rows are read again
      void Data.refreshDecisions().then(() => render());
      throw e;
    }
    await Data.refreshDecisions();
    render();
  }
  return {pages, all: () => S.body ? S.body.capabilities || [] : S.error ? [] : null, ensure, leave, refresh, form, run, answer};
})();
