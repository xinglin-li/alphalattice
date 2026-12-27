/* glyphs.js -- the marks of what AlphaLattice is made of: one drawing each on a 36 by 36 grid, in one hue and two paler tones of
 * it (`is-mid`, `is-soft`); what is cut out of a shape has the page's own ground (`is-cut`). A hue is a kind of use, and none of
 * them says how a thing stands: teal for studies, blue for looking at data, amber for lessons and risk, violet for strategies, pink
 * for models. NOTICE names the source of the form. */
const PLUS = '<circle class="is-ground" cx="27" cy="27" r="6.5"/><path class="is-line" d="M27 23.8v6.4M23.8 27h6.4"/>';
const LAYERS = '<path class="is-soft" d="M18 7l11 5.5-11 5.5L7 12.5z"/><path class="is-line is-mid" d="M7 18l11 5.5L29 18"/><path class="is-line" d="M7 23.5L18 29l11-5.5"/>';
const NODES = '<path class="is-line is-soft" d="M11.5 24L18 11.5 25 24z"/><circle cx="18" cy="11" r="4.2"/><circle class="is-mid" cx="11" cy="24.5" r="4.2"/><circle class="is-mid" cx="25" cy="24.5" r="4.2"/>';
const BARS = '<rect class="is-soft" x="8" y="19.5" width="5" height="8.5" rx="1.6"/><rect class="is-mid" x="15.5" y="13.5" width="5" height="14.5" rx="1.6"/><rect x="23" y="8" width="5" height="20" rx="1.6"/>';
const STORE = '<path class="is-mid" d="M8.5 11.5v13c0 2.2 4.3 4 9.5 4s9.5-1.8 9.5-4v-13z"/><ellipse class="is-ground" cx="18" cy="11.5" rx="9.5" ry="4"/><ellipse class="is-soft" cx="18" cy="11.5" rx="9.5" ry="4"/><path class="is-line is-cut" d="M8.5 18c0 2.2 4.3 4 9.5 4s9.5-1.8 9.5-4"/>';
const SHEET = '<path class="is-mid" d="M10 7.5h10.5l6 6v13a2 2 0 0 1-2 2H10a2 2 0 0 1-2-2v-17a2 2 0 0 1 2-2z"/><path d="M20.5 7.5v4.5a1.5 1.5 0 0 0 1.5 1.5h4.5z"/><path class="is-line is-cut" d="M12.5 18H22M12.5 23H19"/>';
const GLYPHS = {
  look: ['blue', '<path class="is-line is-wide" d="M7 25.5L14.5 17.5L19.5 21.5L29 10.5"/>'],
  compare: ['blue', '<rect x="8" y="8" width="8.5" height="20" rx="2.2"/><rect class="is-soft" x="19.5" y="15" width="8.5" height="13" rx="2.2"/>'],
  relate: ['blue', '<circle class="is-mid" cx="13.5" cy="18" r="7"/><circle class="is-soft" cx="22.5" cy="18" r="7"/><path d="M18 12.64a7 7 0 0 1 0 10.72a7 7 0 0 1 0-10.72z"/>'],
  range: ['blue', '<path class="is-soft" d="M16 18.5L29 9V28z"/><path class="is-line" d="M7 23L11.5 17.5L16 18.5L29 16"/>'],
  sql: ['blue', STORE],
  table: ['blue', '<rect class="is-soft" x="7.5" y="9" width="21" height="18" rx="2.4"/><path d="M7.5 15v-3.6A2.4 2.4 0 0 1 9.9 9h16.2a2.4 2.4 0 0 1 2.4 2.4V15z"/><path class="is-line is-cut" d="M8.5 21h19M15 16v10"/>'],
  risk: ['amber', '<path class="is-mid" d="M18 6.5l10 3.6v7.4c0 6-4.2 10-10 12-5.8-2-10-6-10-12v-7.4z"/><path class="is-line is-cut" d="M18 13v6M18 22.8v.2"/>'],
  factor: ['teal', BARS],
  judge: ['teal', '<circle cx="18" cy="18" r="10.5"/><path class="is-line is-cut" d="M13 18.4l3.6 3.6 6.6-7.2"/>'],
  search: ['teal', '<circle class="is-line is-mid is-wide" cx="16" cy="16" r="7.2"/><path class="is-line is-wide" d="M22 22l6 6"/>'],
  filing: ['teal', SHEET],
  record: ['amber', '<rect class="is-mid" x="8.5" y="7" width="17" height="22" rx="2.6"/><path class="is-line is-cut" d="M13 13.5h8M13 18.5h5"/><path class="is-edged" d="M29 15.5L20.5 24l-1 3.6 3.6-1 8.5-8.5z"/>'],
  recall: ['amber', '<rect class="is-mid" x="7.5" y="7.5" width="17" height="21" rx="2.6"/><path class="is-line is-cut" d="M12 13.5h8M12 18h4"/><circle class="is-line is-ground" cx="22.5" cy="22" r="5"/><path class="is-line" d="M26.3 25.8l3 3"/>'],
  directions: ['amber', '<circle class="is-line is-mid" cx="18" cy="18" r="10"/><path d="M23.5 12.5l-3.2 7.8-7.8 3.2 3.2-7.8z"/>'],
  known: ['amber', '<path class="is-mid" d="M8 9.5c4-1.6 7.5-1 10 1.2v17c-2.5-2.2-6-2.8-10-1.2z"/><path d="M28 9.5c-4-1.6-7.5-1-10 1.2v17c2.5-2.2 6-2.8 10-1.2z"/>'],
  strategy: ['violet', LAYERS],
  model: ['pink', NODES],
  prices: ['blue', STORE],
  filings: ['blue', SHEET],
  app: ['grey', '<rect x="7" y="8.5" width="22" height="19" rx="3"/><path class="is-line is-cut" d="M12 15l3.5 3-3.5 3M18.5 21.5H24"/>'],
  'new-strategy': ['violet', LAYERS + PLUS],
  'new-model': ['pink', NODES + PLUS],
  'new-factor': ['teal', BARS + PLUS],
  'new-source': ['blue', STORE + PLUS],
};
const glyph = (name) => { const [hue, drawn] = GLYPHS[name]; return html`<svg class="glyph is-${hue}" viewBox="0 0 36 36" aria-hidden="true">${raw(drawn)}</svg>`; };
