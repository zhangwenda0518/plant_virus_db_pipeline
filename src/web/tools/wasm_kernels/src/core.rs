//! Core comparative-genomics / evolutionary-dynamics kernels.
//!
//! Input format (plain text):
//!   >name1
//!   ACGT...
//!   >name2
//!   ...
//!   #META
//!   name1<TAB>2010.5<TAB>Asia
//!   #WINDOW
//!   200
//!
//! - Sequences may be aligned or not; statistics that need columns use the
//!   common prefix, and all site-level statistics use pairwise deletion.
//! - META is optional. Date is a decimal year; location is a free string.
//! - WINDOW is optional (default 200 nt; 0 disables the window scan).
//!
//! Output is a single JSON object.

use std::collections::HashMap;

const BASES: [u8; 4] = [b'A', b'C', b'G', b'T'];

// Standard genetic code in A,C,G,T index order (b0*16 + b1*4 + b2).
const AA_STR: &[u8; 64] = b"KNKNTTTTRSRSIIMIQHQHPPPPRRRRLLLLEDEDAAAAGGGGVVVV*Y*YSSSS*CWCLFLF";

#[derive(Clone)]
pub struct Rec {
    pub name: String,
    pub seq: Vec<u8>,
}

#[derive(Clone, Default)]
pub struct Meta {
    pub date: Option<f64>,
    pub location: Option<String>,
}

pub struct Input {
    pub recs: Vec<Rec>,
    pub meta: HashMap<String, Meta>,
    pub window: usize,
}

#[inline]
fn is_gap(b: u8) -> bool {
    b == b'-' || b == b'.'
}

#[inline]
fn base_idx(b: u8) -> Option<usize> {
    match b {
        b'A' => Some(0),
        b'C' => Some(1),
        b'G' => Some(2),
        b'T' => Some(3),
        _ => None,
    }
}

#[inline]
fn aa(codon: usize) -> u8 {
    AA_STR[codon]
}

#[inline]
fn get_base(codon: usize, pos: usize) -> usize {
    match pos {
        0 => codon / 16,
        1 => (codon / 4) % 4,
        _ => codon % 4,
    }
}

#[inline]
fn set_base(codon: usize, pos: usize, val: usize) -> usize {
    match pos {
        0 => val * 16 + (codon % 16),
        1 => (codon / 16) * 16 + val * 4 + (codon % 4),
        _ => (codon / 4) * 4 + val,
    }
}

fn codon_name(mut idx: usize) -> String {
    let mut s = [b'A'; 3];
    for k in (0..3).rev() {
        s[k] = BASES[idx & 3];
        idx >>= 2;
    }
    String::from_utf8_lossy(&s).to_string()
}

fn jstr(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn num(x: f64, digits: usize) -> String {
    if x.is_finite() {
        format!("{:.*}", digits, x)
    } else {
        "null".to_string()
    }
}

fn opt_num(x: Option<f64>, digits: usize) -> String {
    match x {
        Some(v) => num(v, digits),
        None => "null".to_string(),
    }
}

pub fn parse_input(text: &str) -> Input {
    let mut recs: Vec<Rec> = Vec::new();
    let mut name = String::new();
    let mut seq: Vec<u8> = Vec::new();
    let mut meta: HashMap<String, Meta> = HashMap::new();
    let mut mode_meta = false;
    let mut mode_window = false;
    let mut window = 200usize;

    let push_rec = |name: &mut String, seq: &mut Vec<u8>, recs: &mut Vec<Rec>| {
        if !name.is_empty() || !seq.is_empty() {
            recs.push(Rec {
                name: std::mem::take(name),
                seq: std::mem::take(seq),
            });
        }
    };

    for raw in text.lines() {
        let line = raw.trim();
        if line.is_empty() {
            continue;
        }
        if mode_window {
            if let Ok(v) = line.parse::<usize>() {
                window = v;
            }
            mode_window = false;
            continue;
        }
        if line.eq_ignore_ascii_case("#META") {
            push_rec(&mut name, &mut seq, &mut recs);
            mode_meta = true;
            mode_window = false;
            continue;
        }
        if let Some(rest) = line.strip_prefix("#WINDOW") {
            if let Ok(v) = rest.trim().parse::<usize>() {
                window = v;
            } else {
                mode_window = true;
            }
            continue;
        }
        if mode_meta {
            if line.starts_with('#') {
                continue;
            }
            let parts: Vec<&str> = line.split('\t').collect();
            if parts.is_empty() {
                continue;
            }
            let key = parts[0].trim().to_string();
            if key.is_empty() {
                continue;
            }
            let date = parts.get(1).and_then(|s| s.trim().parse::<f64>().ok());
            let location = parts.get(2).map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
            meta.insert(key, Meta { date, location });
            continue;
        }
        if let Some(rest) = line.strip_prefix('>') {
            push_rec(&mut name, &mut seq, &mut recs);
            name = rest.split_whitespace().next().unwrap_or("").to_string();
        } else {
            for b in line.bytes() {
                let u = b.to_ascii_uppercase();
                if u.is_ascii_alphabetic() || u == b'-' || u == b'.' || u == b'*' {
                    seq.push(u);
                }
            }
        }
    }
    push_rec(&mut name, &mut seq, &mut recs);
    Input { recs, meta, window }
}

fn syn_sites(codon: usize) -> f64 {
    let mut s = 0.0;
    for pos in 0..3 {
        let cur = get_base(codon, pos);
        let mut syn = 0;
        for alt in 0..4 {
            if alt == cur {
                continue;
            }
            let c = set_base(codon, pos, alt);
            if aa(c) == aa(codon) {
                syn += 1;
            }
        }
        s += syn as f64 / 3.0;
    }
    s
}

fn permutations(items: &[usize]) -> Vec<Vec<usize>> {
    if items.len() <= 1 {
        return vec![items.to_vec()];
    }
    let mut out = Vec::new();
    for i in 0..items.len() {
        let mut rest = Vec::with_capacity(items.len() - 1);
        for (j, &v) in items.iter().enumerate() {
            if j != i {
                rest.push(v);
            }
        }
        for mut p in permutations(&rest) {
            let mut cur = vec![items[i]];
            cur.append(&mut p);
            out.push(cur);
        }
    }
    out
}

/// NG86 codon difference with path averaging over the shortest substitution paths.
fn codon_diff(a: usize, b: usize) -> (f64, f64) {
    let pos: Vec<usize> = (0..3).filter(|&p| get_base(a, p) != get_base(b, p)).collect();
    if pos.is_empty() {
        return (0.0, 0.0);
    }
    let mut syn_sum = 0.0;
    let mut non_sum = 0.0;
    let mut paths = 0.0;
    for perm in permutations(&pos) {
        let mut cur = a;
        let mut syn = 0.0;
        let mut non = 0.0;
        let mut path_ok = true;
        for &p in &perm {
            let target = get_base(b, p);
            let nxt = set_base(cur, p, target);
            // NG86 excludes pathways through stop codons.
            if aa(cur) == b'*' || aa(nxt) == b'*' {
                path_ok = false;
                break;
            }
            if aa(nxt) == aa(cur) {
                syn += 1.0;
            } else {
                non += 1.0;
            }
            cur = nxt;
        }
        if path_ok {
            syn_sum += syn;
            non_sum += non;
            paths += 1.0;
        }
    }
    if paths == 0.0 {
        return (0.0, pos.len() as f64);
    }
    (syn_sum / paths, non_sum / paths)
}

fn jc(p: f64) -> Option<f64> {
    if p.is_finite() && p >= 0.0 && p < 0.75 {
        Some(-0.75 * (1.0 - 4.0 / 3.0 * p).ln())
    } else {
        None
    }
}

fn fu_fs(n: usize, k: usize) -> Option<f64> {
    if n < 2 || k < 1 || k >= n {
        return None;
    }
    let mut lo = 1e-8f64;
    let mut hi = (n as f64 * 10.0).max(1e3);
    for _ in 0..200 {
        let mid = (lo * hi).sqrt();
        let e: f64 = (0..n).map(|i| mid / (mid + i as f64)).sum();
        if e < k as f64 {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    let theta = (lo * hi).sqrt();
    let mut p = vec![0.0f64; n + 1];
    p[1] = 1.0;
    for j in 2..=n {
        let mut new = vec![0.0f64; n + 1];
        let repeat = (j as f64 - 1.0) / (theta + j as f64 - 1.0);
        let new_allele = theta / (theta + j as f64 - 1.0);
        for kk in 1..=j {
            new[kk] = repeat * p[kk]
                + if kk > 1 {
                    new_allele * p[kk - 1]
                } else {
                    0.0
                };
        }
        p = new;
    }
    let cum: f64 = p[1..=k].iter().sum();
    if cum > 0.0 {
        Some(cum.ln())
    } else {
        None
    }
}

pub fn run(text: &str) -> String {
    let inp = parse_input(text);
    let recs = &inp.recs;
    let n = recs.len();
    let lmax = recs.iter().map(|r| r.seq.len()).max().unwrap_or(0);
    let lmin = recs.iter().map(|r| r.seq.len()).min().unwrap_or(0);
    let window = inp.window;

    // ---------- pairwise: identity, mismatch, Ts/Tv, pi (pairwise deletion) ----------
    let mut matrix = vec![vec![0.0f64; n]; n];
    for i in 0..n {
        matrix[i][i] = 100.0;
    }
    let mut id_sum = 0.0f64;
    let mut id_pairs = 0usize;
    let mut id_min = 100.0f64;
    let mut id_max = 0.0f64;
    let mut hist: Vec<u64> = vec![0; lmin + 1];
    let mut ts = 0u64;
    let mut tv = 0u64;
    let mut pi_pair_sum = 0.0f64;
    let mut pi_pair_n = 0usize;

    for i in 0..n {
        for j in (i + 1)..n {
            let a = &recs[i].seq;
            let b = &recs[j].seq;
            let l = a.len().min(b.len());
            let mut matches = 0u64;
            let mut comparable = 0u64;
            let mut acgt_comp = 0u64;
            let mut acgt_diff = 0u64;
            for pos in 0..l {
                let x = a[pos];
                let y = b[pos];
                if is_gap(x) || is_gap(y) {
                    continue;
                }
                comparable += 1;
                if x == y {
                    matches += 1;
                } else {
                    if let (Some(p), Some(q)) = (base_idx(x), base_idx(y)) {
                        let transition = (p == 0 && q == 2)
                            || (p == 2 && q == 0)
                            || (p == 1 && q == 3)
                            || (p == 3 && q == 1);
                        if transition {
                            ts += 1;
                        } else {
                            tv += 1;
                        }
                    }
                }
                if base_idx(x).is_some() && base_idx(y).is_some() {
                    acgt_comp += 1;
                    if x != y {
                        acgt_diff += 1;
                    }
                }
            }
            let pct = if comparable == 0 {
                0.0
            } else {
                matches as f64 / comparable as f64 * 100.0
            };
            matrix[i][j] = pct;
            matrix[j][i] = pct;
            if comparable > 0 {
                id_sum += pct;
                id_pairs += 1;
                if pct < id_min {
                    id_min = pct;
                }
                if pct > id_max {
                    id_max = pct;
                }
            }
            if (acgt_diff as usize) < hist.len() {
                hist[acgt_diff as usize] += 1;
            }
            if acgt_comp > 0 {
                pi_pair_sum += acgt_diff as f64 / acgt_comp as f64;
                pi_pair_n += 1;
            }
        }
    }
    let id_mean = if id_pairs > 0 { id_sum / id_pairs as f64 } else { 0.0 };
    let (id_min_out, id_max_out, id_mean_out) = if id_pairs > 0 {
        (id_min, id_max, id_mean)
    } else if n == 1 {
        (100.0, 100.0, 100.0)
    } else {
        (0.0, 0.0, 0.0)
    };
    let pi_pair = if pi_pair_n > 0 {
        pi_pair_sum / pi_pair_n as f64
    } else {
        0.0
    };

    // ---------- per-site stats: S, mpd sum, entropy, composition ----------
    let mut base_counts = [0u64; 4];
    let mut s_sites = 0usize;
    let mut mpd_sum = 0.0f64;
    let mut max_called = 0usize;
    let mut entropy_sum = 0.0f64;
    let mut entropy_sites = 0usize;
    let mut sfs: Vec<u64> = vec![0; lmax / 2 + 2];
    let mut gc3_total = 0u64;
    let mut gc3_gc = 0u64;
    let mut codon_counts = [0u64; 64];
    let mut codon_total = 0u64;
    let mut dinuc_counts = [[0u64; 4]; 4];
    let mut dinuc_total = 0u64;

    for r in recs {
        for &b in &r.seq {
            if let Some(k) = base_idx(b) {
                base_counts[k] += 1;
            }
        }
        let s = &r.seq;
        let mut i = 0usize;
        while i + 2 < s.len() {
            if let (Some(a), Some(b), Some(c)) =
                (base_idx(s[i]), base_idx(s[i + 1]), base_idx(s[i + 2]))
            {
                codon_counts[a * 16 + b * 4 + c] += 1;
                codon_total += 1;
                if i % 3 == 0 {
                    gc3_total += 1;
                    if c == 1 || c == 2 {
                        gc3_gc += 1;
                    }
                }
            }
            i += 3;
        }
        for w in s.windows(2) {
            if let (Some(a), Some(b)) = (base_idx(w[0]), base_idx(w[1])) {
                dinuc_counts[a][b] += 1;
                dinuc_total += 1;
            }
        }
    }

    for pos in 0..lmax {
        let mut counts = [0u32; 4];
        let mut called = 0u32;
        for r in recs {
            if pos < r.seq.len() {
                if let Some(k) = base_idx(r.seq[pos]) {
                    counts[k] += 1;
                    called += 1;
                }
            }
        }
        if called as usize > max_called {
            max_called = called as usize;
        }
        if called >= 2 {
            let alleles = counts.iter().filter(|&&c| c > 0).count();
            if alleles > 1 {
                s_sites += 1;
            }
            let np = called as f64 * (called as f64 - 1.0) / 2.0;
            let same: f64 = counts
                .iter()
                .map(|&c| c as f64 * (c as f64 - 1.0) / 2.0)
                .sum();
            if np > 0.0 {
                mpd_sum += (np - same) / np;
            }
            let mut h = 0.0;
            for &c in &counts {
                if c > 0 {
                    let p = c as f64 / called as f64;
                    h -= p * p.ln();
                }
            }
            entropy_sum += h;
            entropy_sites += 1;
            // folded site-frequency spectrum: minor allele count
            let maxc = counts.iter().copied().max().unwrap_or(0);
            let minor = called - maxc;
            let bin = minor.min(called - minor) as usize;
            if bin > 0 && bin < sfs.len() {
                sfs[bin] += 1;
            }
        }
    }

    let nt_total: u64 = base_counts.iter().sum();
    let gc = if nt_total > 0 {
        (base_counts[1] + base_counts[2]) as f64 / nt_total as f64
    } else {
        0.0
    };
    let gc3 = if gc3_total > 0 {
        gc3_gc as f64 / gc3_total as f64
    } else {
        0.0
    };
    let tstv = if tv > 0 { ts as f64 / tv as f64 } else { f64::NAN };

    // ---------- diversity ----------
    let n_eff = if max_called > 0 { max_called } else { n };
    let mut a1 = 0.0f64;
    let mut a2 = 0.0f64;
    for i in 1..n_eff {
        let x = i as f64;
        a1 += 1.0 / x;
        a2 += 1.0 / (x * x);
    }
    let theta_w_abs = if a1 > 0.0 { s_sites as f64 / a1 } else { 0.0 };
    let theta_w_site = if lmax > 0 { theta_w_abs / lmax as f64 } else { 0.0 };
    let tajima_d: Option<f64> = if s_sites > 0 && n_eff >= 2 && a1 > 0.0 {
        let nf = n_eff as f64;
        let b1 = (nf + 1.0) / (3.0 * (nf - 1.0));
        let b2 = 2.0 * (nf * nf + nf + 3.0) / (9.0 * nf * (nf - 1.0));
        let c1 = b1 - 1.0 / a1;
        let c2 = b2 - (nf + 2.0) / (a1 * nf) + a2 / (a1 * a1);
        let e1 = c1 / a1;
        let e2 = c2 / (a1 * a1 + a2);
        let s = s_sites as f64;
        let var = e1 * s + e2 * s * (s - 1.0);
        if var > 0.0 {
            Some((mpd_sum - theta_w_abs) / var.sqrt())
        } else {
            None
        }
    } else {
        None
    };

    let mut haps: HashMap<Vec<u8>, usize> = HashMap::new();
    for r in recs {
        *haps.entry(r.seq.clone()).or_insert(0) += 1;
    }
    let n_haps = haps.len();
    let hd = if n > 1 {
        1.0 - haps
            .values()
            .map(|&f| f as f64 * (f as f64 - 1.0))
            .sum::<f64>()
            / (n as f64 * (n as f64 - 1.0))
    } else {
        0.0
    };
    let k_avg = pi_pair * lmax as f64;

    // ---------- Fst (haplotype frequencies, Nei) ----------
    let mut group_map: HashMap<String, Vec<usize>> = HashMap::new();
    for (i, r) in recs.iter().enumerate() {
        if let Some(m) = inp.meta.get(&r.name) {
            if let Some(loc) = &m.location {
                group_map.entry(loc.clone()).or_default().push(i);
            }
        }
    }
    let used_n: usize = group_map.values().map(|v| v.len()).sum();
    let fst_json = if group_map.len() >= 2 && used_n >= 2 {
        let mut groups_out: Vec<(String, usize, f64)> = Vec::new();
        let mut hs = 0.0f64;
        for (g, idxs) in group_map.iter() {
            let ng = idxs.len() as f64;
            let mut counts: HashMap<Vec<u8>, usize> = HashMap::new();
            for &i in idxs {
                *counts.entry(recs[i].seq.clone()).or_insert(0) += 1;
            }
            let mut h = 1.0f64;
            for &c in counts.values() {
                let p = c as f64 / ng;
                h -= p * p;
            }
            hs += (ng / used_n as f64) * h;
            groups_out.push((g.clone(), idxs.len(), h));
        }
        let mut total: HashMap<Vec<u8>, usize> = HashMap::new();
        for idxs in group_map.values() {
            for &i in idxs {
                *total.entry(recs[i].seq.clone()).or_insert(0) += 1;
            }
        }
        let mut ht = 1.0f64;
        for &c in total.values() {
            let p = c as f64 / used_n as f64;
            ht -= p * p;
        }
        let fst_v = if ht > 0.0 { Some((ht - hs) / ht) } else { None };
        let mut js = String::new();
        js.push_str(&format!(
            "{{\"n_groups\":{},\"n_used\":{},\"n_unassigned\":{},\"Hs\":{},\"Ht\":{},\"Fst\":{},\"groups\":[",
            group_map.len(),
            used_n,
            n - used_n,
            num(hs, 6),
            num(ht, 6),
            opt_num(fst_v, 4)
        ));
        for (k, (g, ng, h)) in groups_out.iter().enumerate() {
            if k > 0 {
                js.push(',');
            }
            js.push_str(&format!("{{\"name\":{},\"n\":{},\"Hs\":{}}}", jstr(g), ng, num(*h, 6)));
        }
        js.push_str("]}");
        js
    } else {
        "null".to_string()
    };

    // ---------- RSCU / ENC ----------
    let mut families: HashMap<u8, Vec<usize>> = HashMap::new();
    for idx in 0..64usize {
        let a = aa(idx);
        if a != b'*' {
            families.entry(a).or_default().push(idx);
        }
    }
    let mut rscu = vec![f64::NAN; 64];
    for (_a, codons) in families.iter() {
        let total: u64 = codons.iter().map(|&c| codon_counts[c]).sum();
        let fsize = codons.len() as f64;
        for &c in codons {
            rscu[c] = if total > 0 {
                codon_counts[c] as f64 * fsize / total as f64
            } else {
                0.0
            };
        }
    }
    // ENC (Wright): group families by size 2/3/4/6.
    let mut f_by_size: HashMap<usize, Vec<f64>> = HashMap::new();
    for (_a, codons) in families.iter() {
        let total: u64 = codons.iter().map(|&c| codon_counts[c]).sum();
        if total > 1 {
            let mut sum_p2 = 0.0;
            for &c in codons {
                let p = codon_counts[c] as f64 / total as f64;
                sum_p2 += p * p;
            }
            let nf = total as f64;
            let f = (nf * sum_p2 - 1.0) / (nf - 1.0);
            f_by_size.entry(codons.len()).or_default().push(f);
        }
    }
    let avg_f = |size: usize| -> Option<f64> {
        let v = f_by_size.get(&size)?;
        if v.is_empty() {
            None
        } else {
            Some(v.iter().sum::<f64>() / v.len() as f64)
        }
    };
    let enc: Option<f64> = (|| {
        let f2 = avg_f(2)?;
        let f3 = avg_f(3)?;
        let f4 = avg_f(4)?;
        let f6 = avg_f(6)?;
        if f2 <= 0.0 || f3 <= 0.0 || f4 <= 0.0 || f6 <= 0.0 {
            return None;
        }
        let mut e = 2.0 + 9.0 / f2 + 1.0 / f3 + 5.0 / f4 + 3.0 / f6;
        if e > 61.0 {
            e = 61.0;
        }
        Some(e)
    })();

    // ---------- Ka/Ks (NG86) ----------
    let mut ka_pairs: Vec<(usize, usize, Option<f64>, Option<f64>, Option<f64>)> = Vec::new();
    let ka_limit = 120usize;
    if n >= 2 && n <= ka_limit && lmin >= 3 {
        for i in 0..n {
            for j in (i + 1)..n {
                let a = &recs[i].seq;
                let b = &recs[j].seq;
                let l = a.len().min(b.len());
                let ncod = l / 3;
                let mut s_sites_k = 0.0f64;
                let mut n_sites_k = 0.0f64;
                let mut sd = 0.0f64;
                let mut nd = 0.0f64;
                let mut used = 0usize;
                for c in 0..ncod {
                    let p = c * 3;
                    let ca = (base_idx(a[p]), base_idx(a[p + 1]), base_idx(a[p + 2]));
                    let cb = (base_idx(b[p]), base_idx(b[p + 1]), base_idx(b[p + 2]));
                    if let (Some(x0), Some(x1), Some(x2), Some(y0), Some(y1), Some(y2)) =
                        (ca.0, ca.1, ca.2, cb.0, cb.1, cb.2)
                    {
                        let ia = x0 * 16 + x1 * 4 + x2;
                        let ib = y0 * 16 + y1 * 4 + y2;
                        if aa(ia) == b'*' || aa(ib) == b'*' {
                            continue;
                        }
                        used += 1;
                        let sa = syn_sites(ia);
                        let sb = syn_sites(ib);
                        s_sites_k += (sa + sb) / 2.0;
                        n_sites_k += 3.0 - (sa + sb) / 2.0;
                        if ia != ib {
                            let (ds, dn) = codon_diff(ia, ib);
                            sd += ds;
                            nd += dn;
                        }
                    }
                }
                let (dn_opt, ds_opt, om_opt) = if used > 0 && s_sites_k > 0.0 && n_sites_k > 0.0 {
                    let ps = sd / s_sites_k;
                    let pn = nd / n_sites_k;
                    let ds_v = jc(ps);
                    let dn_v = jc(pn);
                    let om = match (dn_v, ds_v) {
                        (Some(dnv), Some(dsv)) if dsv > 0.0 => Some(dnv / dsv),
                        _ => None,
                    };
                    (dn_v, ds_v, om)
                } else {
                    (None, None, None)
                };
                ka_pairs.push((i, j, dn_opt, ds_opt, om_opt));
            }
        }
    }
    let mut dn_sum = 0.0f64;
    let mut ds_sum = 0.0f64;
    let mut dn_n = 0usize;
    let mut ds_n = 0usize;
    for &(_, _, dn, ds, _) in &ka_pairs {
        if let Some(v) = dn {
            dn_sum += v;
            dn_n += 1;
        }
        if let Some(v) = ds {
            ds_sum += v;
            ds_n += 1;
        }
    }
    let mean_dn = if dn_n > 0 { Some(dn_sum / dn_n as f64) } else { None };
    let mean_ds = if ds_n > 0 { Some(ds_sum / ds_n as f64) } else { None };
    // MMPV/DnaSP口径：omega = mean(dN) / mean(dS)，不是逐对 omega 的均值。
    let mean_omega = match (mean_dn, mean_ds) {
        (Some(dn), Some(ds)) if ds > 0.0 => Some(dn / ds),
        _ => None,
    };

    // ---------- window scan ----------
    let mut windows_json = String::new();
    if window > 0 && lmax > 0 {
        let mut first = true;
        let mut start = 0usize;
        while start < lmax {
            let end = (start + window).min(lmax);
            let mut psum = 0.0f64;
            let mut pn = 0usize;
            for i in 0..n {
                for j in (i + 1)..n {
                    let a = &recs[i].seq;
                    let b = &recs[j].seq;
                    let hi = end.min(a.len()).min(b.len());
                    let mut comp = 0u64;
                    let mut diff = 0u64;
                    for pos in start..hi {
                        if base_idx(a[pos]).is_some() && base_idx(b[pos]).is_some() {
                            comp += 1;
                            if a[pos] != b[pos] {
                                diff += 1;
                            }
                        }
                    }
                    if comp > 0 {
                        psum += diff as f64 / comp as f64;
                        pn += 1;
                    }
                }
            }
            let wpi = if pn > 0 { psum / pn as f64 } else { 0.0 };
            let mut ws = 0usize;
            let mut went = 0.0f64;
            let mut went_n = 0usize;
            for pos in start..end {
                let mut counts = [0u32; 4];
                let mut called = 0u32;
                for r in recs {
                    if pos < r.seq.len() {
                        if let Some(k) = base_idx(r.seq[pos]) {
                            counts[k] += 1;
                            called += 1;
                        }
                    }
                }
                if called >= 2 {
                    if counts.iter().filter(|&&c| c > 0).count() > 1 {
                        ws += 1;
                    }
                    let mut h = 0.0;
                    for &c in &counts {
                        if c > 0 {
                            let p = c as f64 / called as f64;
                            h -= p * p.ln();
                        }
                    }
                    went += h;
                    went_n += 1;
                }
            }
            if !first {
                windows_json.push(',');
            }
            first = false;
            windows_json.push_str(&format!(
                "{{\"start\":{},\"end\":{},\"pi\":{},\"S\":{},\"entropy\":{}}}",
                start,
                end,
                num(wpi, 6),
                ws,
                num(if went_n > 0 { went / went_n as f64 } else { 0.0 }, 4)
            ));
            start = end;
        }
    }

    // ---------- emit JSON ----------
    let mut o = String::with_capacity(8192 + n * n * 8);
    o.push('{');
    o.push_str(&format!("\"n_seqs\":{},", n));
    o.push_str(&format!("\"n_sites\":{},", lmax));
    o.push_str(&format!("\"window\":{},", window));

    o.push_str("\"identity\":{");
    o.push_str(&format!("\"min_pct\":{},", num(id_min_out, 2)));
    o.push_str(&format!("\"max_pct\":{},", num(id_max_out, 2)));
    o.push_str(&format!("\"mean_pct\":{},", num(id_mean_out, 2)));
    if n <= 200 {
        o.push_str("\"matrix_pct\":[");
        for i in 0..n {
            if i > 0 {
                o.push(',');
            }
            o.push('[');
            for j in 0..n {
                if j > 0 {
                    o.push(',');
                }
                o.push_str(&num(matrix[i][j], 2));
            }
            o.push(']');
        }
        o.push_str("],");
    } else {
        o.push_str("\"matrix_omitted\":true,");
    }
    o.push_str("\"names\":[");
    for (i, r) in recs.iter().enumerate() {
        if i > 0 {
            o.push(',');
        }
        o.push_str(&jstr(&r.name));
    }
    o.push_str("]},");

    o.push_str("\"composition\":{");
    o.push_str(&format!("\"A\":{},", base_counts[0]));
    o.push_str(&format!("\"C\":{},", base_counts[1]));
    o.push_str(&format!("\"G\":{},", base_counts[2]));
    o.push_str(&format!("\"T\":{},", base_counts[3]));
    o.push_str(&format!("\"GC\":{},", num(gc, 4)));
    o.push_str(&format!("\"GC3\":{},", num(gc3, 4)));
    o.push_str(&format!("\"TsTv\":{}", num(tstv, 4)));
    o.push_str("},");

    o.push_str("\"codon_usage\":{");
    o.push_str(&format!("\"n_codons\":{},", codon_total));
    o.push_str("\"enc\":");
    o.push_str(&opt_num(enc, 2));
    o.push_str(",\"counts\":{");
    for idx in 0..64 {
        if idx > 0 {
            o.push(',');
        }
        o.push_str(&format!("{}:{}", jstr(&codon_name(idx)), codon_counts[idx]));
    }
    o.push_str("},\"rscu\":{");
    for idx in 0..64 {
        if idx > 0 {
            o.push(',');
        }
        o.push_str(&format!("{}:{}", jstr(&codon_name(idx)), opt_num(if rscu[idx].is_finite() { Some(rscu[idx]) } else { None }, 3)));
    }
    o.push_str("}},");

    o.push_str("\"dinucleotide_odds\":{");
    let mut first = true;
    for a in 0..4 {
        for b in 0..4 {
            if dinuc_total == 0 {
                continue;
            }
            let fxy = dinuc_counts[a][b] as f64 / dinuc_total as f64;
            let fx = base_counts[a] as f64 / nt_total as f64;
            let fy = base_counts[b] as f64 / nt_total as f64;
            let odds = if fx > 0.0 && fy > 0.0 {
                fxy / (fx * fy)
            } else {
                f64::NAN
            };
            if !first {
                o.push(',');
            }
            first = false;
            let name = format!("{}{}", BASES[a] as char, BASES[b] as char);
            o.push_str(&format!("{}:{}", jstr(&name), num(odds, 4)));
        }
    }
    o.push_str("},");

    o.push_str("\"ka_ks\":{");
    o.push_str(&format!("\"n_pairs\":{},", ka_pairs.len()));
    o.push_str(&format!("\"mean_dn\":{},", opt_num(mean_dn, 4)));
    o.push_str(&format!("\"mean_ds\":{},", opt_num(mean_ds, 4)));
    o.push_str(&format!("\"mean_omega\":{},", opt_num(mean_omega, 4)));
    o.push_str("\"pairs\":[");
    for (k, &(i, j, dn, ds, om)) in ka_pairs.iter().enumerate() {
        if k > 0 {
            o.push(',');
        }
        o.push_str(&format!(
            "[{},{},{},{},{}]",
            i,
            j,
            opt_num(dn, 4),
            opt_num(ds, 4),
            opt_num(om, 4)
        ));
    }
    o.push_str("]},");

    o.push_str("\"diversity\":{");
    o.push_str(&format!("\"S\":{},", s_sites));
    o.push_str(&format!("\"pi\":{},", num(pi_pair, 6)));
    o.push_str(&format!("\"theta_w\":{},", num(theta_w_abs, 6)));
    o.push_str(&format!("\"theta_w_site\":{},", num(theta_w_site, 6)));
    o.push_str(&format!("\"tajima_d\":{},", opt_num(tajima_d, 4)));
    o.push_str(&format!("\"fu_fs\":{},", opt_num(fu_fs(n, n_haps), 4)));
    o.push_str(&format!("\"haplotypes\":{},", n_haps));
    o.push_str(&format!("\"Hd\":{},", num(hd, 6)));
    o.push_str(&format!("\"k\":{},", num(k_avg, 4)));
    o.push_str(&format!("\"mean_entropy\":{},", num(if entropy_sites > 0 { entropy_sum / entropy_sites as f64 } else { 0.0 }, 4)));
    o.push_str("\"mismatch_hist\":[");
    let mut first = true;
    for (d, &c) in hist.iter().enumerate() {
        if c == 0 {
            continue;
        }
        if !first {
            o.push(',');
        }
        first = false;
        o.push_str(&format!("[{},{}]", d, c));
    }
    o.push_str("],\"sfs_folded\":[");
    let mut first_sfs = true;
    for (b, &c) in sfs.iter().enumerate() {
        if b == 0 || c == 0 {
            continue;
        }
        if !first_sfs {
            o.push(',');
        }
        first_sfs = false;
        o.push_str(&format!("[{},{}]", b, c));
    }
    o.push_str("],\"fst\":");
    o.push_str(&fst_json);
    o.push_str("},");

    o.push_str("\"windows\":[");
    o.push_str(&windows_json);
    o.push_str("],");

    o.push_str("\"meta\":{");
    let n_dates = inp.meta.values().filter(|m| m.date.is_some()).count();
    let n_locs = inp.meta.values().filter(|m| m.location.is_some()).count();
    o.push_str(&format!("\"count_dates\":{},", n_dates));
    o.push_str(&format!("\"count_locations\":{},", n_locs));
    o.push_str("\"items\":{");
    let mut first = true;
    for (name, m) in inp.meta.iter() {
        if m.date.is_none() && m.location.is_none() {
            continue;
        }
        if !first {
            o.push(',');
        }
        first = false;
        o.push_str(&jstr(name));
        o.push_str(":{");
        o.push_str(&format!("\"date\":{},", opt_num(m.date, 4)));
        o.push_str(&format!("\"location\":{}", match &m.location {
            Some(s) => jstr(s),
            None => "null".to_string(),
        }));
        o.push('}');
    }
    o.push_str("}}");

    o.push('}');
    o
}
