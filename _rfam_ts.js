/**
 * Rfam text search - vanilla JS port of the original AngularJS text-search.js.
 * Queries EBI Search via the /ebeye_proxy endpoint and renders results with facets.
 */

(function () {
    'use strict';

    // -----------------------------------------------------------------------
    // Configuration
    // -----------------------------------------------------------------------
    var _ebiEndpoint = 'https://www.ebi.ac.uk';
    // Only accept the configured endpoint if it's a trusted EBI host (was missing wwwdev, so dev silently fell back to the prod default above).
    if (typeof window.EBI_SEARCH_ENDPOINT === 'string' &&
        /^https:\/\/(www|wwwdev)\.ebi\.ac\.uk(:\d+)?(\/|$)/.test(window.EBI_SEARCH_ENDPOINT)) {
        _ebiEndpoint = window.EBI_SEARCH_ENDPOINT.replace(/\/$/, '');
    }
    var EBI_SEARCH_BASE = _ebiEndpoint + '/ebisearch/ws/rest/rfam';

    var FIELDS = [
        'assembly_name', 'common_name', 'chromosome_name', 'description',
        'entry_type', 'length', 'name', 'num_3d_structures', 'num_families',
        'num_full', 'num_rfam_hits', 'num_seed', 'num_species', 'rna_type',
        'scientific_name', 'tax_string', 'alignment_type', 'evalue_score',
        'bit_score', 'truncated', 'seq_start', 'seq_end', 'rfamseq_acc',
    ];

    var FACET_FIELDS = [
        'entry_type', 'rna_type', 'TAXONOMY', 'popular_species',
        'has_3d_structure', 'author', 'has_pseudoknot',
        'pseudoknot_evidence', 'alignment_type',
    ];

    var PAGE_SIZE = 15;
    var DEFAULT_ORDERING = 'num_seed:descending,num_families:descending,bit_score:descending';

    // -----------------------------------------------------------------------
    // State
    // -----------------------------------------------------------------------
    var state = {
        query: '',
        results: null,          // full EBI Search response
        entries: [],            // accumulated entries (for "load more")
        facets: [],
        hitCount: null,
        searchInProgress: false,
        showError: false,
        ordering: DEFAULT_ORDERING,
        appliedFacets: [],      // [{id, value}]
        pubYesActive: false,    // true when "Publications available: Yes" filter is on
        cachedLitscan: null,    // litscan counts fetched during pre-render filter, reused for display
        ebeyeOffset: 0,         // how many EBI Search results have been fetched (may exceed entries.length when pubYesActive filters some out)
    };

    // -----------------------------------------------------------------------
    // DOM helpers
    // -----------------------------------------------------------------------
    function $(id) { return document.getElementById(id); }

    function show(el) { if (el) el.style.display = ''; }
    function hide(el) { if (el) el.style.display = 'none'; }

    function setText(el, text) { if (el) el.textContent = text; }
    function setHtml(el, html) { if (el) el.innerHTML = html; }

    function stripHtml(str) {
        return str ? String(str).replace(/<[^>]+>/gm, '') : '';
    }

    function sanitize(str) {
        // Allow highlight spans through but nothing else
        return str ? str.replace(/<(?!\/?span[^>]*>)[^>]+>/gm, '') : '';
    }

    function numberFormat(n) {
        if (n == null || n === '') return '';
        return Number(n).toLocaleString();
    }

    function abs(n) { return Math.abs(Number(n)); }

    function humanizeGenomeSize(bytes) {
        bytes = parseInt(bytes, 10);
        if (isNaN(bytes)) return bytes;
        var units = ['bp', 'kbp', 'Mbp', 'Gbp'];
        var i = 0;
        while (bytes >= 1000 && i < units.length - 1) {
            bytes /= 1000;
            i++;
        }
        return bytes.toFixed(1).replace(/\.0$/, '') + ' ' + units[i];
    }

    function isRnacentral(acc) {
        return /URS[0-9A-F]{10}_\d+/i.test(acc);
    }

    // -----------------------------------------------------------------------
    // Query helpers
    // -----------------------------------------------------------------------
    function getQueryParam(name) {
        var params = new URLSearchParams(window.location.search);
        return params.get(name) || '';
    }

    function setQueryParam(name, value) {
        var params = new URLSearchParams(window.location.search);
        params.set(name, value);
        var newUrl = window.location.pathname + '?' + params.toString();
        history.pushState({}, '', newUrl);
    }

    // -----------------------------------------------------------------------
    // Query preprocessing (mirrors old AngularJS preprocess_query)
    // -----------------------------------------------------------------------
    function preprocessQuery(query) {
        // Handle URS/taxid identifiers
        var ursTaxidMatch = query.match(/(URS[0-9A-F]{10})[\/\\_ ](\d+)/i);
        if (ursTaxidMatch) {
            query = ursTaxidMatch[1] + ' taxonomy:"' + ursTaxidMatch[2] + '"';
        }

        // Protect all range clauses (e.g. PUBMED:[* TO *], length:[100 TO 200]) from escaping
        var rangeClauses = [];
        query = query.replace(/\w+:\[[^\]]*\]/gi, function (match) {
            var token = '__range_' + rangeClauses.length + '__';
            rangeClauses.push(match.replace(/\bto\b/i, 'TO'));
            return token;
        });

        var words = query.match(/[^\s"]+|"[^"]*"/g);
        if (!words) return query;

        words = words.map(function (word) {
            if (/^(and|or|not)$/i.test(word)) {
                return word.toUpperCase();
            } else if (/\:$/.test(word)) {
                var term = word.replace(':', '');
                if (/^(pubmed|doi|taxonomy)$/i.test(term)) {
                    term = term.toUpperCase();
                }
                return term + ':';
            } else if (/\//.test(word)) {
                return escapeSearchTerm(word);
            } else if (/^".+?"$/.test(word)) {
                return word; // double-quoted, leave alone
            } else if (/\*$/.test(word)) {
                return escapeSearchTerm(word);
            } else if (/\)$/.test(word)) {
                return word;
            } else if (/[-_]/.test(word)) {
                return word;
            } else if (word.length < 3) {
                return word;
            } else {
                return escapeSearchTerm(word) + '*';
            }
        });

        query = words.join(' ');
        query = query.replace(/: /g, ':');

        rangeClauses.forEach(function (clause, i) {
            query = query.replace('__range_' + i + '__*', clause)
                         .replace('__range_' + i + '__', clause);
        });

        return query;
    }

    function escapeSearchTerm(term) {
        return term.replace(/[+\-&|!{}[\]^~?:\\\/]/g, '\\$&');
    }

    // -----------------------------------------------------------------------
    // EBI Search API call
    // -----------------------------------------------------------------------
    function buildEbeyeUrl(query, start, ordering) {
        var hlfields = FIELDS.join(',');
        var facetfields = FACET_FIELDS.join(',');
        var ebeye = EBI_SEARCH_BASE +
            '?query=' + encodeURIComponent(query) +
            '&format=json' +
            '&hlfields=' + hlfields +
            '&hlpretag=' + encodeURIComponent('<span class="rfam-search-highlight">') +
            '&hlposttag=' + encodeURIComponent('</span>') +
            '&facetcount=30' +
            '&facetfields=' + facetfields +
            '&size=' + PAGE_SIZE +
            '&start=' + (start || 0) +
            '&sort=' + encodeURIComponent(ordering || DEFAULT_ORDERING);
        return '/ebeye_proxy?url=' + encodeURIComponent(ebeye);
    }

    function fetchResults(query, start, ordering, append) {
        state.searchInProgress = true;
        state.showError = false;
        if (!append) {
            state.hitCount = null;
            state.entries = [];
            state.ebeyeOffset = 0;
        }
        renderStatus();

        var url = buildEbeyeUrl(query, start || 0, ordering || state.ordering);

        // Ensure we only ever fetch from our own proxy endpoint (same-origin, relative path)
        if (url.indexOf('/ebeye_proxy?') !== 0) {
            state.searchInProgress = false;
            state.showError = true;
            renderStatus();
            return;
        }

        fetch(url) // nosemgrep // nosec - URL validated to start with /ebeye_proxy? above
            .then(function (resp) {
                if (!resp.ok) throw new Error('HTTP ' + resp.status);
                return resp.json();
            })
            .then(function (data) {
                preprocessResults(data);
                var newEntries = data.entries || [];
                if (!append) {
                    state.facets = data.facets || [];
                    mergeSpeciesFacets();
                    orderFacets();
                }
                state.hitCount = data.hitCount || 0;
                var nextEbeyeOffset = (start || 0) + newEntries.length;

                if (!state.pubYesActive) {
                    // No publication filter — render immediately.
                    state.ebeyeOffset = nextEbeyeOffset;
                    state.entries = append ? state.entries.concat(newEntries) : newEntries;
                    state.searchInProgress = false;
                    updateSortOptions();
                    renderResults();
                    renderFacets();
                    renderPublicationsFacet();
                    renderStatus();
                    return;
                }

                // Publications:Yes is active — fetch live counts before rendering
                // so entries with no real publications are never shown.
                var familyAccs = newEntries
                    .filter(function (e) {
                        return e.fields && e.fields.entry_type && e.fields.entry_type[0] === 'Family';
                    })
                    .map(function (e) { return e.id; });

                var encoded = encodeURIComponent(familyAccs.join(','));
                var litscanPromise = familyAccs.length
                    ? fetch('/api/litscan-counts?accs=' + encoded).then(function (r) { return r.json(); }).catch(function () { return {}; })
                    : Promise.resolve({});
                litscanPromise.then(function (litscan) {
                    // Only keep families that have Europe PMC open-access publications
                    // (matching what "Open Access Publications" shows on the family page).
                    var filtered = newEntries.filter(function (e) {
                        if (!e.fields || !e.fields.entry_type || e.fields.entry_type[0] !== 'Family') return true;
                        return (litscan[e.id] || 0) > 0;
                    });
                    state.ebeyeOffset = nextEbeyeOffset;
                    var accumulated = append ? state.entries.concat(filtered) : filtered;

                    // If the filter removed too many results, auto-fetch the next EBI page
                    // so the user sees a full page of results without having to click "Load more".
                    if (accumulated.length < PAGE_SIZE && nextEbeyeOffset < state.hitCount && newEntries.length > 0) {
                        state.entries = accumulated;
                        fetchResults(query, nextEbeyeOffset, ordering, true);
                        return;
                    }

                    state.entries = accumulated;
                    state.cachedLitscan = null;  // force a combined fresh fetch in updateLitscanCounts for all accumulated entries
                    state.searchInProgress = false;
                    updateSortOptions();
                    renderResults();
                    renderFacets();
                    renderPublicationsFacet();
                    renderStatus();
                });
            })
            .catch(function () {
                state.searchInProgress = false;
                state.showError = true;
                renderStatus();
                renderError();
            });
    }

    // -----------------------------------------------------------------------
    // Result post-processing
    // -----------------------------------------------------------------------
    function preprocessResults(data) {
        (data.entries || []).forEach(function (entry) {
            // Use hlfields (highlights) instead of fields
            if (entry.highlights) {
                entry.fields = entry.highlights;
            }
            // Strip HTML from entry_type
            if (entry.fields && entry.fields.entry_type) {
                entry.fields.entry_type[0] = stripHtml(entry.fields.entry_type[0]);
            }
            // Split tax_string into array
            if (entry.fields && entry.fields.tax_string && entry.fields.tax_string[0]) {
                entry.fields.tax_string_array = entry.fields.tax_string[0]
                    .replace(/;\s*$/, '').split('; ');
            }
        });
    }

    function mergeSpeciesFacets() {
        var popularIdx = findFacetIndex('popular_species');
        if (popularIdx === -1) return;

        var popularSpecies = (state.facets[popularIdx].facetValues || []).map(function (fv) {
            return fv.label;
        });

        var taxonomyIdx = findFacetIndex('TAXONOMY');
        if (taxonomyIdx === -1) return;

        var otherSpecies = (state.facets[taxonomyIdx].facetValues || []).filter(function (fv) {
            return popularSpecies.indexOf(fv.label) === -1;
        });

        state.facets[taxonomyIdx].facetValues =
            state.facets[popularIdx].facetValues.concat(otherSpecies);

        state.facets.splice(popularIdx, 1);
    }

    function orderFacets() {
        state.facets.sort(function (a, b) {
            return FACET_FIELDS.indexOf(a.id) - FACET_FIELDS.indexOf(b.id);
        });
    }

    function findFacetIndex(id) {
        for (var i = 0; i < state.facets.length; i++) {
            if (state.facets[i].id === id) return i;
        }
        return -1;
    }

    // 'RF0*' is an internal placeholder meaning "no real query" — never treat it as real query text.
    function readBaseQuery() {
        var q = getQueryParam('q') || '';
        return q === 'RF0*' ? '' : q;
    }

    function isFacetApplied(facetId, facetValue) {
        var q = readBaseQuery();
        var re = new RegExp(facetId.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ':"' + // nosemgrep
            facetValue.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '"', 'i');
        return re.test(q);
    }

    function toggleFacet(facetId, facetValue) {
        var q = readBaseQuery();
        var facet = facetId + ':"' + facetValue + '"';
        var displayQ;

        if (isFacetApplied(facetId, facetValue)) {
            // Remove facet
            displayQ = q.replace(' AND ' + facet + ' AND ', ' AND ');
            displayQ = displayQ.replace(facet + ' AND ', '');
            displayQ = displayQ.replace(' AND ' + facet, '');
            displayQ = displayQ.replace(facet, '').trim();
        } else {
            displayQ = q ? q + ' AND ' + facet : facet;
        }
        q = displayQ || 'RF0*';

        setQueryParam('q', q);
        syncSearchInput(displayQ);
        runSearch(q);
    }

    function syncSearchInput(value) {
        var searchInput = $('rfam-search-input');
        if (searchInput) searchInput.value = value || '';
    }

    // -----------------------------------------------------------------------
    // Render functions
    // -----------------------------------------------------------------------

    function updateSortOptions() {
        var select = $('sort-select');
        if (!select) return;

        // Cache optgroup elements by label on first call
        if (!updateSortOptions._groups) {
            updateSortOptions._groups = {};
            Array.prototype.forEach.call(select.querySelectorAll('optgroup'), function (g) {
                updateSortOptions._groups[g.label.toLowerCase()] = g;
            });
        }
        var groups = updateSortOptions._groups;
        var order = ['family', 'genome', 'sequence'];

        var q = (state.query || '').toLowerCase();
        var isFamilyOnly   = q.indexOf('entry_type:"family"')   !== -1;
        var isGenomeOnly   = q.indexOf('entry_type:"genome"')   !== -1;
        var isSequenceOnly = q.indexOf('entry_type:"sequence"') !== -1;

        var visible = {
            family:   !isGenomeOnly   && !isSequenceOnly,
            genome:   !isFamilyOnly   && !isSequenceOnly,
            sequence: !isFamilyOnly   && !isGenomeOnly,
        };

        // Remove all groups then re-insert visible ones in the correct order
        order.forEach(function (label) {
            var g = groups[label];
            if (g && g.parentNode) g.parentNode.removeChild(g);
        });
        order.forEach(function (label) {
            if (visible[label] && groups[label]) select.appendChild(groups[label]);
        });

        // If the selected value was in a removed group, reset to the first available option
        if (!select.value) {
            var first = select.querySelector('option');
            if (first) {
                select.value = first.value;
                state.ordering = first.value || DEFAULT_ORDERING;
            }
        }
    }

    function renderStatus() {
        var spinner = $('search-spinner');
        var statusMsg = $('search-status-msg');
        var countEl = $('search-results-count');
        var resultsSection = $('search-results-section');
        var noResultsEl = $('search-no-results');
        var errorEl = $('search-error');
        var heading = $('results-heading');

        if (heading) heading.style.display = '';

        if (spinner) {
            spinner.style.display = state.searchInProgress ? '' : 'none';
        }
        if (statusMsg) {
            statusMsg.style.display = state.searchInProgress ? '' : 'none';
        }
        if (countEl) {
            if (state.hitCount !== null && state.hitCount > 0) {
                countEl.textContent = numberFormat(state.entries.length) +
                    (state.entries.length < state.hitCount
                        ? ' of ' + numberFormat(state.hitCount) : '');
                countEl.style.display = '';
            } else {
                countEl.style.display = 'none';
            }
        }
        if (resultsSection) {
            resultsSection.style.display =
                (state.hitCount !== null && !state.showError) ? '' : 'none';
        }
        if (noResultsEl) {
            noResultsEl.style.display =
                (state.hitCount === 0 && !state.searchInProgress && !state.showError) ? '' : 'none';
        }
        if (errorEl) {
            errorEl.style.display = state.showError ? '' : 'none';
        }

        var loadMoreBtn = $('load-more-btn');
        if (loadMoreBtn) {
            loadMoreBtn.style.display =
                (state.hitCount > state.entries.length && !state.searchInProgress) ? '' : 'none';
        }
    }

    function renderError() {
        var errorEl = $('search-error');
        if (errorEl) errorEl.style.display = '';
    }

    function updateLitscanCounts() {
        var accs = [];
        state.entries.forEach(function (entry) {
            var et = entry.fields && entry.fields.entry_type && entry.fields.entry_type[0];
            if (et === 'Family') accs.push(entry.id);
        });
        if (!accs.length) return;

        var encoded = encodeURIComponent(accs.join(','));
        var litscanPromise = state.cachedLitscan
            ? Promise.resolve(state.cachedLitscan)
            : fetch('/api/litscan-counts?accs=' + encoded).then(function (r) { return r.json(); }).catch(function () { return {}; });
        state.cachedLitscan = null;
        var litrefPromise = fetch('/api/lit-ref-counts?accs=' + encoded).then(function (r) { return r.json(); }).catch(function () { return {}; });
        Promise.all([litscanPromise, litrefPromise]).then(function (results) {
            var litscan = results[0];
            var litref  = results[1];
            accs.forEach(function (acc) {
                var n = litscan[acc] || 0;
                var m = litref[acc] || 0;

                var pubLi = document.getElementById('pub-count-' + acc);
                if (pubLi && n > 0) {
                    pubLi.querySelector('.pub-count-value').textContent = n;
                    pubLi.style.display = '';
                }

                var litrefLi = document.getElementById('litref-count-' + acc);
                if (litrefLi && m > 0) {
                    litrefLi.querySelector('.litref-count-value').textContent = m;
                    litrefLi.querySelector('.litref-count-label').textContent = m === 1 ? 'cross-reference' : 'cross-references';
                    litrefLi.style.display = '';
                }
            });
        });
    }

    function renderResults() {
        var listEl = $('search-results-list');
        if (!listEl) return;

        listEl.innerHTML = '';
        state.entries.forEach(function (entry) {
            var li = document.createElement('li');
            li.className = 'rfam-search-result';
            li.id = 'result-row-' + entry.id;
            li.innerHTML = buildResultHtml(entry);
            listEl.appendChild(li);
        });

        updateLitscanCounts();

        // Summary line
        var summaryEl = $('search-results-summary');
        if (summaryEl) {
            if (state.hitCount > state.entries.length) {
                summaryEl.textContent = 'Showing ' + numberFormat(state.entries.length) +
                    ' of ' + numberFormat(state.hitCount) + ' results';
                summaryEl.style.display = '';
            } else {
                summaryEl.style.display = 'none';
            }
        }
    }

    function renderPublicationsFacet() {
        var facetsEl = $('search-facets');
        if (!facetsEl) return;

        var q = state.query;
        if (!q) return;

        var pubYes = 'PUBMED:[* TO *]';
        var pubNo  = 'NOT PUBMED:[* TO *]';

        var isYes = q.indexOf(pubYes) !== -1 && q.indexOf(pubNo) === -1;
        var isNo  = q.indexOf(pubNo)  !== -1;

        // Strip any existing pub filter to get the base query for counting
        var baseQuery = q
            .replace(' AND ' + pubNo,  '').replace(pubNo  + ' AND ', '').replace(pubNo,  '')
            .replace(' AND ' + pubYes, '').replace(pubYes + ' AND ', '').replace(pubYes, '')
            .trim() || 'RF0*';

        function countUrl(cq) {
            return '/ebeye_proxy?url=' + encodeURIComponent(
                EBI_SEARCH_BASE + '?query=' + encodeURIComponent(cq) + '&format=json&size=0'
            );
        }

        function fetchCount(cq) {
            return fetch(countUrl(cq))
                .then(function (r) { return r.json(); })
                .then(function (d) { return d.hitCount || 0; });
        }

        Promise.all([
            fetchCount(baseQuery + ' AND ' + pubYes),
            fetchCount(baseQuery + ' AND ' + pubNo),
        ]).then(function (results) {
            var yesCount = results[0];
            var noCount  = results[1];

            var section = document.createElement('div');
            section.className = 'rfam-facet';

            var h3 = document.createElement('h3');
            h3.className = 'rfam-facet__heading';
            h3.textContent = 'Source publications available';
            section.appendChild(h3);

            var ul = document.createElement('ul');
            ul.className = 'rfam-facet__list';

            [['Yes', yesCount, isYes, pubYes, pubNo],
             ['No',  noCount,  isNo,  pubNo,  pubYes]].forEach(function (row) {
                var label = row[0], count = row[1], active = row[2],
                    addFilter = row[3], removeFilter = row[4];

                var li = document.createElement('li');
                li.className = 'rfam-facet__item';

                var lbl = document.createElement('label');
                lbl.className = 'rfam-facet__label';

                var cb = document.createElement('input');
                cb.type = 'checkbox';
                cb.checked = active;
                cb.addEventListener('change', function () {
                    var raw = readBaseQuery();
                    var stripped = raw
                        .replace(' AND ' + removeFilter, '').replace(removeFilter + ' AND ', '').replace(removeFilter, '')
                        .replace(' AND ' + addFilter,    '').replace(addFilter    + ' AND ', '').replace(addFilter,    '')
                        .trim();
                    var displayQ = active ? stripped : (stripped ? stripped + ' AND ' + addFilter : addFilter);
                    var updated = displayQ || 'RF0*';
                    setQueryParam('q', updated);
                    syncSearchInput(displayQ);
                    runSearch(updated);
                });

                lbl.appendChild(cb);
                lbl.appendChild(document.createTextNode(' ' + label + ' (' + numberFormat(count) + ')'));
                li.appendChild(lbl);
                ul.appendChild(li);
            });

            section.appendChild(ul);

            var poweredBy = facetsEl.querySelector('.rfam-facet__powered-by');
            if (poweredBy) {
                facetsEl.insertBefore(section, poweredBy);
            } else {
                facetsEl.appendChild(section);
            }
        }).catch(function () { /* silently ignore */ });
    }

    function buildResultHtml(entry) {
        var f = entry.fields || {};
        var id = entry.id || '';
        var entryType = (f.entry_type && f.entry_type[0]) ? f.entry_type[0] : '';
        var description = (f.description && f.description[0]) ? sanitize(f.description[0]) : id;
        var name = (f.name && f.name[0]) ? sanitize(f.name[0]) : '';

        var titleHtml = '';
        var badgeClass = 'rfam-badge rfam-badge--default';
        var detailHtml = '';

        if (entryType === 'Family') {
            titleHtml = '<a href="/family/' + id + '">' + description + '</a> <small>' + id + '</small>';
            badgeClass = 'rfam-badge rfam-badge--family';
            var rnaType = (f.rna_type && f.rna_type.length) ? f.rna_type.join('; ') : '';
            var numSeed = (f.num_seed && f.num_seed[0]) ? numberFormat(f.num_seed[0]) : '0';
            var numFull = (f.num_full && f.num_full[0]) ? numberFormat(f.num_full[0]) : '0';
            var numSpecies = (f.num_species && f.num_species[0]) ? numberFormat(f.num_species[0]) : '0';
            var num3d = (f.num_3d_structures && f.num_3d_structures[0]) ? parseInt(f.num_3d_structures[0], 10) : 0;
            detailHtml = '<ul class="rfam-inline-list">' +
                '<li><span class="rfam-badge rfam-badge--family">Family</span></li>' +
                '<li>' + name + '</li>' +
                '<li><em>' + sanitize(rnaType) + '</em></li>' +
                '</ul>' +
                '<ul class="rfam-inline-list">' +
                '<li><a href="/family/' + id + '#tabview=tab1">' + numSeed + ' seed sequences</a></li>' +
                '<li><a href="/family/' + id + '#tabview=tab1">' + numFull + ' full sequences</a></li>' +
                '<li><a href="/family/' + id + '#tabview=tab4">' + numSpecies + ' species</a></li>' +
                (num3d > 0 ? '<li><span class="rfam-badge rfam-badge--3d">3D</span> ' +
                    '<a href="/family/' + id + '#tabview=tab6">' + num3d + ' structure' +
                    (num3d > 1 ? 's' : '') + '</a></li>' : '') +
                '<li id="pub-count-' + id + '" style="display:none">' +
                    '<a class="pub-count-link" href="/family/' + id + '#tab-publications">' +
                        '<span class="pub-count-value"></span> <span class="pub-count-label">Open Access Publications</span>' +
                    '</a></li>' +
                '<li id="litref-count-' + id + '" style="display:none">' +
                    '<a href="/family/' + id + '#tab-references">' +
                        '<span class="litref-count-value"></span> <span class="litref-count-label">cross-references</span>' +
                    '</a></li>' +
                '</ul>';

        } else if (entryType === 'Clan') {
            titleHtml = '<a href="/clan/' + id + '">' + description + '</a> <small>' + id + '</small>';
            var numFamilies = (f.num_families && f.num_families[0]) ? numberFormat(f.num_families[0]) : '0';
            detailHtml = '<ul class="rfam-inline-list">' +
                '<li><span class="rfam-badge rfam-badge--clan">Clan</span></li>' +
                '<li>' + name + '</li>' +
                '</ul>' +
                '<p><strong>' + numFamilies + '</strong> families</p>';

        } else if (entryType === 'Motif') {
            titleHtml = '<a href="/motif/' + id + '">' + description + '</a> <small>' + id + '</small>';
            var numFamiliesM = (f.num_families && f.num_families[0]) ? numberFormat(f.num_families[0]) : '0';
            detailHtml = '<ul class="rfam-inline-list">' +
                '<li><span class="rfam-badge rfam-badge--motif">Motif</span></li>' +
                '<li>' + name + '</li>' +
                '</ul>' +
                '<p><strong>' + numFamiliesM + '</strong> families</p>';

        } else if (entryType === 'Genome') {
            var sciName = (f.scientific_name && f.scientific_name[0]) ? sanitize(f.scientific_name[0]) : id;
            var commonName = (f.common_name && f.common_name[0]) ? sanitize(f.common_name[0]) : '';
            var assemblyName = (f.assembly_name && f.assembly_name[0]) ? stripHtml(f.assembly_name[0]) : '';
            var genomeLen = (f.length && f.length[0]) ? humanizeGenomeSize(f.length[0]) : '';
            var numHits = (f.num_rfam_hits && f.num_rfam_hits[0]) ? numberFormat(f.num_rfam_hits[0]) : '0';
            var numFamiliesG = (f.num_families && f.num_families[0]) ? numberFormat(f.num_families[0]) : '0';
            titleHtml = '<a href="/genome/' + id + '">' + sciName + '</a>' +
                (commonName ? ' <small>' + commonName + '</small>' : '');
            var taxArray = f.tax_string_array || [];
            var taxLinks = taxArray.map(function (t) {
                return '<a href="/search?q=tax_string:&quot;' + encodeURIComponent(stripHtml(t)) +
                    '&quot;%20AND%20entry_type:%22Genome%22">' + sanitize(t) + '</a>';
            }).join(', ');
            detailHtml = '<ul class="rfam-inline-list">' +
                '<li><span class="rfam-badge rfam-badge--genome">Genome</span></li>' +
                (assemblyName ? '<li>' + assemblyName + '</li>' : '') +
                (genomeLen ? '<li><em>' + genomeLen + '</em></li>' : '') +
                '</ul>' +
                (taxLinks ? '<p>' + taxLinks + '</p>' : '') +
                '<p><a href="/search?q=' + id + '%20AND%20entry_type:%22Sequence%22"><strong>' +
                numHits + '</strong> sequences</a> from ' +
                '<a href="/search?q=' + id + '%20AND%20entry_type:%22Family%22"><strong>' +
                numFamiliesG + '</strong> families</a></p>';

        } else if (entryType === 'Sequence') {
            var rfamseqAcc = (f.rfamseq_acc && f.rfamseq_acc[0]) ? stripHtml(f.rfamseq_acc[0]) : '';
            var seqStart = (f.seq_start && f.seq_start[0]) ? f.seq_start[0] : '';
            var seqEnd = (f.seq_end && f.seq_end[0]) ? f.seq_end[0] : '';
            var alnType = (f.alignment_type && f.alignment_type[0]) ? stripHtml(f.alignment_type[0]) : '';
            var bitScore = (f.bit_score && f.bit_score[0]) ? f.bit_score[0] : '';
            var truncated = (f.truncated && f.truncated[0]) ? stripHtml(f.truncated[0]) : '0';
            var nucleotides = seqStart && seqEnd ? abs(seqEnd - seqStart) : '';

            if (isRnacentral(rfamseqAcc)) {
                titleHtml = '<a href="https://rnacentral.org/rna/' + rfamseqAcc + '" target="_blank">' +
                    description + '</a>';
            } else {
                titleHtml = '<a href="/accession/' + rfamseqAcc + '?seq_start=' + seqStart +
                    '&seq_end=' + seqEnd + '">' + description + '</a>';
            }

            var truncHtml = '';
            if (truncated !== '0') {
                var truncMsg = truncated === '5' ? "Truncated on 5' end" :
                    truncated === '3' ? "Truncated on 3' end" : "Truncated on both ends";
                truncHtml = '<li><span class="rfam-badge rfam-badge--danger">' + truncMsg + '</span></li>';
            }

            detailHtml = '<ul class="rfam-inline-list">' +
                '<li><span class="rfam-badge rfam-badge--default">Sequence</span></li>' +
                '<li>' + (isRnacentral(rfamseqAcc) ?
                    '<a href="https://rnacentral.org/rna/' + rfamseqAcc + '" target="_blank">' + rfamseqAcc + '</a>' :
                    '<a href="http://www.ebi.ac.uk/ena/data/view/' + rfamseqAcc + '" target="_blank">' + rfamseqAcc + '</a>') +
                '</li>' +
                '<li>' + numberFormat(seqStart) + ':' + numberFormat(seqEnd) + '</li>' +
                '</ul>' +
                '<ul class="rfam-inline-list">' +
                '<li><strong' + (alnType === 'seed' ? ' style="color: #28a745;"' : '') + '>' + alnType + '</strong> alignment</li>' +
                (bitScore ? '<li><strong>' + bitScore + '</strong> bits</li>' : '') +
                (nucleotides ? '<li><strong>' + numberFormat(nucleotides) + '</strong> nucleotides</li>' : '') +
                truncHtml +
                '</ul>';
        }

        // Thumbnail for families
        var thumbnailHtml = '';
        if (entryType === 'Family') {
            thumbnailHtml = '<div class="rfam-search-result__thumbnail">' +
                '<a href="/family/' + id + '#tabview=tab3">' +
                '<img src="/family/' + id + '/thumbnail" alt="' + id + ' secondary structure" ' +
                'style="max-width: 120px; max-height: 100px;">' +
                '</a></div>';
        }

        return '<div class="rfam-search-result__inner">' +
            (thumbnailHtml ? '<div class="rfam-search-result__with-thumbnail">' +
                thumbnailHtml + '<div class="rfam-search-result__body">' : '<div class="rfam-search-result__body">') +
            '<h4 class="rfam-search-result__title">' + titleHtml + '</h4>' +
            detailHtml +
            '</div>' +
            (thumbnailHtml ? '</div>' : '') +
            '</div>';
    }

    function renderFacets() {
        var facetsEl = $('search-facets');
        if (!facetsEl) return;

        facetsEl.innerHTML = '';
        var q = getQueryParam('q') || '';

        state.facets.forEach(function (facet) {
            if (!facet.facetValues || facet.facetValues.length === 0) return;

            var section = document.createElement('div');
            section.className = 'rfam-facet';

            var h3 = document.createElement('h3');
            h3.className = 'rfam-facet__heading';
            h3.textContent = facet.label || facet.id;
            section.appendChild(h3);

            var ul = document.createElement('ul');
            ul.className = 'rfam-facet__list';

            facet.facetValues.forEach(function (fv) {
                var applied = isFacetApplied(facet.id, fv.value);
                var li = document.createElement('li');
                li.className = 'rfam-facet__item';

                var label = document.createElement('label');
                label.className = 'rfam-facet__label';

                var cb = document.createElement('input');
                cb.type = 'checkbox';
                cb.checked = applied;
                cb.addEventListener('change', (function (fId, fVal) {
                    return function () { toggleFacet(fId, fVal); };
                })(facet.id, fv.value));

                label.appendChild(cb);
                label.appendChild(document.createTextNode(' ' + (fv.label || fv.value) +
                    ' (' + numberFormat(fv.count) + ')'));
                li.appendChild(label);
                ul.appendChild(li);
            });

            section.appendChild(ul);
            facetsEl.appendChild(section);
        });

        var poweredBy = document.createElement('p');
        poweredBy.className = 'rfam-facet__powered-by';
        poweredBy.innerHTML = 'Powered by <a href="' + (window.EBI_SEARCH_ENDPOINT || 'https://www.ebi.ac.uk') +
            '/ebisearch/metadata.ebi?db=rfam" target="_blank">EBI Search</a>';
        facetsEl.appendChild(poweredBy);
    }

    // Navigates to the standalone /search/export page, which does the actual fetching/progress/download.
    function goToExport(format) {
        var q = getQueryParam('q');
        if (!q) return;
        var params = new URLSearchParams();
        params.set('q', q);
        // NB: "filetype", not "format" — the latter is reserved by DRF's
        // content negotiation (URL_FORMAT_OVERRIDE) on the export view.
        params.set('filetype', format);
        params.set('sort', state.ordering || DEFAULT_ORDERING);
        window.location.href = '/search/export?' + params.toString();
    }

    // -----------------------------------------------------------------------
    // Main search runner
    // -----------------------------------------------------------------------
    function runSearch(rawQuery, append, start) {
        if (!rawQuery) return;
        state.query = preprocessQuery(rawQuery);
        state.pubYesActive = rawQuery.indexOf('PUBMED:[* TO *]') !== -1 &&
                             rawQuery.indexOf('NOT PUBMED:[* TO *]') === -1;
        document.title = 'Search: ' + rawQuery;
        fetchResults(state.query, start || 0, state.ordering, !!append);
    }

    // -----------------------------------------------------------------------
    // Page init
    // -----------------------------------------------------------------------
    function init() {
        var searchForm = $('rfam-search-form');
        var searchInput = $('rfam-search-input');
        var loadMoreBtn = $('load-more-btn');
        var sortSelect = $('sort-select');
        var exportDropdownBtn = $('export-dropdown-btn');
        var exportDropdownMenu = $('export-dropdown-menu');

        // Populate search input from URL
        var q = getQueryParam('q');
        if (searchInput && q) {
            searchInput.value = q;
        }

        // Handle search form submission
        if (searchForm) {
            searchForm.addEventListener('submit', function (e) {
                e.preventDefault();
                var val = searchInput ? searchInput.value.trim() : '';
                if (!val || val.length < 2) return;
                setQueryParam('q', val);
                runSearch(val);
            });
        }

        // Handle browser back/forward
        window.addEventListener('popstate', function () {
            var q = getQueryParam('q');
            if (searchInput) searchInput.value = q || '';
            if (q) {
                state.entries = [];
                runSearch(q);
            }
        });

        // Load more
        if (loadMoreBtn) {
            loadMoreBtn.addEventListener('click', function () {
                var q = getQueryParam('q');
                if (q) runSearch(preprocessQuery(q), true, state.ebeyeOffset);
            });
        }

        // Sort ordering
        if (sortSelect) {
            sortSelect.addEventListener('change', function () {
                state.ordering = sortSelect.value || DEFAULT_ORDERING;
                state.entries = [];
                var q = getQueryParam('q');
                if (q) runSearch(q);
            });
        }

        // Export dropdown — each option navigates to the standalone export page
        if (exportDropdownBtn && exportDropdownMenu) {
            exportDropdownBtn.addEventListener('click', function (e) {
                e.stopPropagation();
                exportDropdownMenu.style.display = exportDropdownMenu.style.display === 'none' ? '' : 'none';
            });
            document.addEventListener('click', function () {
                exportDropdownMenu.style.display = 'none';
            });
            Array.prototype.forEach.call(exportDropdownMenu.querySelectorAll('.rfam-export-option'), function (optBtn) {
                optBtn.addEventListener('click', function (e) {
                    e.stopPropagation();
                    goToExport(optBtn.getAttribute('data-format'));
                });
            });
        }

        // Auto-run search if query present in URL
        if (q) {
            runSearch(q);
        }
    }

    document.addEventListener('DOMContentLoaded', init);

})();
