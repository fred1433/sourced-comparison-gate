/* Browser and Node mirror of the prose check and of the exhibit check.
 * Same rules as claimgate/prose.py and claimgate/sources.py; tests/test_js_parity.py runs both
 * on the same cases and fails if they disagree. */
(function (root) {
  'use strict';
  const MAP = { '\u2018': "'", '\u2019': "'", '\u201b': "'", '\u2032': "'", '\u201c': '"', '\u201d': '"', '\u201f': '"', '\u2033': '"',
    '\u2010': '-', '\u2011': '-', '\u2012': '-', '\u2013': '-', '\u2014': '-', '\u2212': '-',
    '\u00a0': ' ', '\u2009': ' ', '\u202f': ' ', '\u200b': '', '\ufeff': '', '\u00ad': '' };
  const WORDS = { zero: '0', one: '1', two: '2', three: '3', four: '4', five: '5', six: '6', seven: '7', eight: '8', nine: '9', ten: '10',
    eleven: '11', twelve: '12', thirteen: '13', fourteen: '14', fifteen: '15', sixteen: '16', seventeen: '17', eighteen: '18',
    nineteen: '19', twenty: '20', thirty: '30', forty: '40', fifty: '50', sixty: '60', seventy: '70', eighty: '80', ninety: '90',
    hundred: '100', thousand: '1000', million: '1000000', billion: '1000000000', dozen: '12' };
  const NUM = /\d+(?:[.,]\d+)*/g;
  const WORD_RE = new RegExp('\\b(' + Object.keys(WORDS).join('|') + ')\\b', 'gi');
  const PLACEHOLDER = /\{\{(f|v):([A-Za-z0-9_\-]+)\}\}/g;
  const CAP = /(?<![\w'])([A-Z][A-Za-z0-9&]*(?:[-'][A-Za-z0-9]+)*)/g;
  const STOPWORDS = new Set(['I', 'Q', 'FAQ', 'Exhibit', 'PDF', 'API']);
  const LOWER = /(?<![\w'])([a-z][A-Za-z0-9&]*(?:[-'][A-Za-z0-9]+)*)/g;
  const COMMON = new Set('a about according across after against all along also although among an and another any are around as ask at be because been before being between beyond both but by can could despite did do does during each either even every few for from had has have he her here his how however i if in instead into is it its just less like many may might more most must neither no none nor not now of on one only onto or other others our over per same several she should since so some still such than that the their them then there therefore these they this those though through thus to today toward towards under unlike until upon us via was we were what whereas when where whether which while who whom whose why will with within without would yet you your'.split(' '));

  function ordinaryWords(texts) {
    const out = new Set(COMMON);
    for (const t of texts) for (const m of t.matchAll(LOWER)) out.add(m[1].toLowerCase());
    return out;
  }

  function normalize(text) {
    let t = '';
    for (const ch of text) t += (ch in MAP) ? MAP[ch] : ch;
    t = t.replace(/(\w)-\n(\w)/g, '$1$2');
    return t.replace(/\s+/g, ' ').trim();
  }

  function canon(tok) {
    tok = tok.replace(/,(?=\d{3}(?!\d))/g, '').replace(/,/g, '.');
    if (/^\d+\.\d+$/.test(tok)) {
      let [whole, frac] = tok.split('.');
      frac = frac.replace(/0+$/, '');
      return String(parseInt(whole, 10)) + (frac ? '.' + frac : '');
    }
    if (/^\d+$/.test(tok)) return String(parseInt(tok, 10));
    return tok;
  }

  function numbers(text) {
    const out = [];
    for (const m of normalize(text).matchAll(NUM)) out.push(canon(m[0]));
    for (const m of text.matchAll(WORD_RE)) out.push(WORDS[m[1].toLowerCase()]);
    return out;
  }

  function expand(text, facts, vendors) {
    return text.replace(PLACEHOLDER, (all, kind, key) => {
      if (kind === 'v') return vendors[key] ? vendors[key].name : all;
      return facts[key] ? facts[key].value : all;
    });
  }

  function escapeRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }

  function checkSentence(where, s, factsAll, verdicts, vendors, vocab) {
    const problems = [];
    const refs = s.refs || [];
    const editorial = !!s.editorial;
    const accepted = {};
    for (const k in factsAll) if ((verdicts[k] || {}).status === 'accepted') accepted[k] = factsAll[k];
    const text = expand(s.text, accepted, vendors);
    const bad = (code, detail) => problems.push({ where, code, detail, text });

    for (const m of text.matchAll(PLACEHOLDER)) bad('refs', `placeholder ${m[0]} has no accepted fact or vendor behind it`);
    for (const r of refs) {
      if (!(r in factsAll)) bad('refs', `cites ${r}, which is not in the fact table`);
      else if (!(r in accepted)) bad('refs', `cites ${r}, which the gate ${(verdicts[r] || {}).status || 'did not see'}`);
    }
    if (!editorial && !refs.length) bad('unsourced', 'claim cites no fact');

    const cited = refs.filter(r => r in accepted).map(r => accepted[r]);
    const numsOk = {};
    for (const f of cited) for (const n of numbers(f.value)) (numsOk[n] = numsOk[n] || new Set()).add(f.vendor);
    const spans = [];
    for (const vid in vendors) for (const m of text.matchAll(new RegExp(escapeRe(vendors[vid].name), 'g'))) spans.push([m.index, vid]);
    spans.sort((a, b) => a[0] - b[0]);
    const valueSpans = [];
    for (const f of cited) {
      if (!f.value) continue;
      for (const m of text.matchAll(new RegExp(escapeRe(f.value), 'g'))) valueSpans.push([m.index, m.index + m[0].length, f]);
    }
    valueSpans.sort((a, b) => a[0] - b[0] || (a[2].id < b[2].id ? -1 : a[2].id > b[2].id ? 1 : 0));
    const tokens = [];
    for (const m of text.matchAll(NUM)) tokens.push([m.index, m[0]]);
    for (const m of text.matchAll(WORD_RE)) tokens.push([m.index, m[0]]);
    tokens.sort((a, b) => a[0] - b[0] || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
    for (const [pos, tok] of tokens) {
      const n = numbers(tok)[0];
      if (editorial) { bad('numbers', `editorial text carries the number ${tok}`); continue; }
      if (!(n in numsOk)) { bad('numbers', `${tok} is not in any cited fact`); continue; }
      if (!valueSpans.some(([a, b]) => a <= pos && pos < b)) { bad('numbers', `${tok} matches a cited fact but stands outside its value`); continue; }
      const before = spans.filter(([p]) => p < pos).map(([, v]) => v);
      const owner = before.length ? before[before.length - 1] : null;
      if (owner && !numsOk[n].has(owner)) {
        const who = [...numsOk[n]].sort().map(v => vendors[v].name).join(', ');
        bad('owner', `${tok} comes from a fact about ${who}, but the sentence gives it to ${vendors[owner].name}`);
      }
    }

    for (const [a, , f] of valueSpans) {
      const before = spans.filter(([p]) => p < a).map(([, v]) => v);
      if (before.length && before[before.length - 1] !== f.vendor) {
        bad('owner', `the value of ${f.id} is about ${vendors[f.vendor].name}, but the sentence gives it to ${vendors[before[before.length - 1]].name}`);
      }
    }

    const vendorWords = new Set();
    for (const vid in vendors) for (const w of vendors[vid].name.split(/\s+/)) vendorWords.add(w);
    const quoteOf = {};
    for (const f of cited) quoteOf[f.vendor] = (quoteOf[f.vendor] || '') + ' ' + f.quote + ' ' + f.value;
    const quoteText = cited.map(f => f.quote + ' ' + f.value).join(' ');
    if (!vocab) vocab = ordinaryWords(Object.values(accepted).map(f => f.quote + ' ' + f.value).concat([text]));

    if (!editorial && refs.length) {
      const firsts = new Map();
      for (const [p, vid] of spans) if (!firsts.has(vid)) firsts.set(vid, p);
      const about = new Set(cited.map(f => f.vendor));
      for (const vid of [...firsts.keys()].sort((a, b) => firsts.get(a) - firsts.get(b))) {
        if (!about.has(vid)) { const name = vendors[vid].name; bad('names', `${name} is named, but no cited fact is about ${name}`); }
      }
    }

    const hasWord = (word, pool) => new RegExp('(?<![\\w])' + escapeRe(word) + '(?![\\w])').test(pool);
    const run = [];
    const flush = () => {
      if (run.length) {
        const [, , cls, owner, firstWord] = run[0];
        const joined = text.slice(run[0][0], run[run.length - 1][1]);
        if (cls === 'unknown') bad('names', `${joined} is not a vendor name and is not in a cited quote`);
        else if (cls === 'foreign') {
          const whose = [...new Set(cited.filter(f => hasWord(firstWord, f.quote + ' ' + f.value)).map(f => f.vendor))].sort();
          bad('owner', `${joined} comes from a quote about ${whose.map(v => vendors[v].name).join(', ')}, but the sentence gives it to ${vendors[owner].name}`);
        } else if (run.length >= 2 && !(owner ? (quoteOf[owner] || '') : quoteText).includes(joined)) {
          bad('names', `${joined} is not in a cited quote as written`);
        }
      }
      run.length = 0;
    };
    for (const m of text.matchAll(CAP)) {
      const word = m[1].replace(/'s$/, '');
      const start = m.index;
      const pre = text.slice(0, start).replace(/\s+$/, '');
      const atStart = pre === '' || /[.?!:]$/.test(pre);
      if (STOPWORDS.has(word) || vendorWords.has(word) || (atStart && vocab.has(word.toLowerCase()))) { flush(); continue; }
      if (word.length === 1 && quoteText.includes(word)) { flush(); continue; }
      const before = spans.filter(([p]) => p < start).map(([, v]) => v);
      const owner = before.length ? before[before.length - 1] : null;
      const pool = owner ? (quoteOf[owner] || '') : quoteText;
      let cls;
      if (editorial || !hasWord(word, quoteText)) cls = 'unknown';
      else if (hasWord(word, pool)) cls = 'ok';
      else cls = 'foreign';
      if (run.length && (text.slice(run[run.length - 1][1], start) !== ' ' || run[run.length - 1][2] !== cls)) flush();
      run.push([start, start + word.length, cls, owner, word]);
    }
    flush();
    return problems;
  }

  function* iterSentences(prose) {
    for (const b of prose.blocks) {
      const t = b.type;
      if (['title', 'meta', 'question', 'heading'].includes(t)) {
        yield [b.id, { text: b.text, refs: b.refs || [], editorial: !(b.refs && b.refs.length) }];
      } else if (t === 'answer') {
        for (let i = 0; i < b.sentences.length; i++) yield [`${b.id}.${i + 1}`, b.sentences[i]];
      } else if (t === 'table') {
        yield [`${b.id}.caption`, { text: b.caption, refs: b.caption_refs || [], editorial: !(b.caption_refs && b.caption_refs.length) }];
        for (const r of b.rows) {
          yield [`${b.id}.${r.id}.label`, { text: r.label, refs: [], editorial: true }];
          for (const v in r.cells) if (r.cells[v]) yield [`${b.id}.${r.id}.${v}`, r.cells[v]];
          if (r.ask) yield [`${b.id}.${r.id}.ask`, { text: r.ask, refs: [], editorial: true }];
        }
      } else if (t === 'faq') {
        yield [`${b.id}.heading`, { text: b.heading, refs: [], editorial: true }];
        for (let j = 0; j < b.items.length; j++) {
          const it = b.items[j];
          yield [`${b.id}.${j + 1}.q`, { text: it.q, refs: [], editorial: true }];
          for (let i = 0; i < it.a.length; i++) yield [`${b.id}.${j + 1}.${i + 1}`, it.a[i]];
        }
      }
    }
  }

  function checkProse(prose, factsAll, verdicts, vendors) {
    const accepted = {};
    for (const k in factsAll) if ((verdicts[k] || {}).status === 'accepted') accepted[k] = factsAll[k];
    const sentences = [...iterSentences(prose)];
    const vocab = ordinaryWords(Object.values(accepted).map(f => f.quote + ' ' + f.value)
      .concat(sentences.map(([, s]) => expand(s.text, accepted, vendors))));
    let out = [];
    for (const [where, s] of sentences) out = out.concat(checkSentence(where, s, factsAll, verdicts, vendors, vocab));
    return out;
  }

  async function sha256(text) {
    const buf = await root.crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
    return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, '0')).join('');
  }

  /* An exhibit holds: quote, excerpt and the fingerprint of the excerpt taken at freeze time. */
  async function verifyExhibit(ex) {
    const got = await sha256(ex.excerpt);
    return { fingerprint: got === ex.excerpt_sha256, quote: normalize(ex.excerpt).includes(normalize(ex.quote)), got };
  }

  const api = { normalize, numbers, expand, checkSentence, checkProse, sha256, verifyExhibit };
  root.ClaimGate = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
