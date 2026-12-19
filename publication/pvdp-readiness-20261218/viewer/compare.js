/* Offline bibliography comparison. No I/O or browser dependencies. */
'use strict';
const PVDPCompare = (() => {
  const columns = ['row','pmid','doi','local_year','med_status','med_doi','med_year',
    'crossref_status','crossref_doi','online_year','print_year'];
  const compact = columns.filter(k => k !== 'row' && !k.endsWith('_status'));
  const outcomes = ['identity','med_year_relation','online_relation','year_interpretation'];
  const states = new Set(['ok','not_indexed','request_failed','not_returned','ambiguous',
    'invalid_response','http_error','not_compared']);
  const relation = (x, y) => !x || !y ? 'unavailable' : x === y ? 'same' : 'different';

  function classify(r) {
    const a = r.local_year, b = r.online_year, c = r.print_year;
    let outcome = 'incomplete';
    if (a && b && c) {
      if (b === c) outcome = a === b ? 'both' : 'neither_same_dates';
      else if (a === b) outcome = 'online_only';
      else if (a === c) outcome = 'print_only';
      else outcome = 'neither';
    }
    return {...r, identity: relation(r.doi,r.med_doi), med_year_relation: relation(a,r.med_year),
      online_relation: relation(a,b), year_interpretation: outcome};
  }

  function parse(text) {
    function fail(code, line=0) {
      throw Object.assign(new Error(code), {code, line});
    }
    if (typeof text !== 'string' || text.length > 2*1024*1024) fail('size');
    const lines = text.replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n').replace(/\n+$/,'').split('\n');
    if (lines.length < 2 || lines.length > 1001) fail('size');
    const header = lines.shift();
    const format = header === compact.join('\t') ? compact : columns;
    if (header !== format.join('\t')) fail('header',1);
    const pmids = new Set(), ids = new Set();
    return lines.map((line, index) => {
      const n = index+2, cells = line.split('\t');
      if (cells.length !== format.length) fail('columns',n);
      const r = Object.fromEntries(format.map((key,j)=>[key,cells[j].trim()]));
      if (format === compact) {
        r.row = 'L' + String(index+1).padStart(3,'0');
        r.med_status = (r.med_doi || r.med_year) ? 'ok' : 'not_compared';
        r.crossref_status = (r.crossref_doi || r.online_year || r.print_year) ? 'ok' : 'not_compared';
      }
      if (!/^L[0-9]{3,4}$/.test(r.row) || !/^[1-9][0-9]{0,8}$/.test(r.pmid)) fail('id',n);
      if (pmids.has(r.pmid) || ids.has(r.row)) fail('repeat',n);
      pmids.add(r.pmid); ids.add(r.row);
      for (const key of ['local_year','med_year','print_year','online_year']) {
        if (r[key] && !/^[1-9][0-9]{3}$/.test(r[key])) fail('year',n);
      }
      for (const key of ['doi','med_doi','crossref_doi']) {
        const v = r[key].replace(/^(?:doi:\s*|https?:\/\/(?:dx\.)?doi\.org\/)/i,'').toLowerCase();
        if ((r[key] && !/^10\.[0-9]{4,9}\/[!-~]+$/.test(v)) || v.length>256) fail('doi',n);
        r[key] = v;
      }
      if (!states.has(r.med_status) || !states.has(r.crossref_status) ||
          (r.med_status !== 'ok' && (r.med_doi || r.med_year)) ||
          (r.crossref_status !== 'ok' && (r.crossref_doi || r.online_year || r.print_year))) fail('status',n);
      if (r.crossref_status === 'ok' && (!r.doi || r.doi !== r.med_doi || r.doi !== r.crossref_doi)) fail('join',n);
      return classify(r);
    });
  }

  function summary(rows) {
    const count = f => rows.filter(f).length;
    const out = {n: rows.length, med_returned: count(r=>r.med_status==='ok'),
      crossref_returned: count(r=>r.crossref_status==='ok')};
    for (const key of outcomes) {
      const labels = key === 'year_interpretation'
        ? ['both','online_only','print_only','neither','neither_same_dates','incomplete']
        : ['same','different','unavailable'];
      out[key] = Object.fromEntries(labels.map(label=>[label,count(r=>r[key]===label)]));
    }
    out.two_dates_present = count(r=>r.online_year && r.print_year);
    out.two_dates_differ = count(r=>r.online_year && r.print_year && r.online_year!==r.print_year);
    out.online_disagreement_matches_print = count(r=>r.online_relation==='different' && r.local_year===r.print_year);
    return out;
  }

  function tsv(rows, fields=columns.concat(outcomes)) {
    return [fields.join('\t'), ...rows.map(r=>fields.map(k=>r[k]).join('\t'))].join('\n')+'\n';
  }
  return {parse, summary, tsv, compact, columns, outcomes};
})();
if (typeof module === 'object' && module.exports) module.exports = PVDPCompare;
