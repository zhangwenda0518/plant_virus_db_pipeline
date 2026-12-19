/* Plant Virus DB static API shim.
 *
 * Reads the pre-built shards under docs/api/v1/ (manifest, skeleton, family,
 * genus, unassigned, search) without requiring the Flask gateway.
 *
 * Safety: by default this script does NOT touch window.fetch.  It only
 * installs an interceptor when window.PVDB_STATIC_API === true, and even then
 * it only handles the /api/v1/static/ prefix; every other request is passed
 * through untouched.
 *
 * API:
 *   window.PVDBStatic.manifest()              -> manifest document
 *   window.PVDBStatic.skeleton()              -> skeleton document
 *   window.PVDBStatic.family(slugOrName)      -> merged family document
 *   window.PVDBStatic.genus(family, genus)    -> merged genus document
 *   window.PVDBStatic.species(name)           -> one lean species record
 *
 * Missing documents resolve to null (404 semantics); network failures reject
 * with an Error.  Paths are derived from this script's src so the site can be
 * deployed under a sub-path.
 */
(function (global) {
  'use strict';

  var MARKER = '/api/v1/static/';
  var API_VERSION = '1.0';

  function findScript() {
    if (document.currentScript) {
      return document.currentScript;
    }
    var scripts = document.getElementsByTagName('script');
    for (var i = scripts.length - 1; i >= 0; i--) {
      if (/static-api\.js(?:[?#]|$)/.test(scripts[i].src || '')) {
        return scripts[i];
      }
    }
    return null;
  }

  function resolveBase() {
    try {
      // Pages can point at a statically served copy of the shards (the live
      // site proxies /api/v1/ to the gateway, so docs/api/v1 needs its own
      // read-only route there).
      if (global.PVDB_STATIC_API_BASE) {
        return String(global.PVDB_STATIC_API_BASE).replace(/\/+$/, '');
      }
      var el = findScript();
      var scriptUrl = el && el.src ? el.src : new URL('js/static-api.js', document.baseURI).href;
      return new URL('../api/v1/', scriptUrl).href.replace(/\/+$/, '');
    } catch (err) {
      return new URL('api/v1/', document.baseURI).href.replace(/\/+$/, '');
    }
  }

  var BASE = resolveBase();
  var nativeFetch = typeof global.fetch === 'function' ? global.fetch.bind(global) : null;
  var cache = {};
  var pending = {};

  function has(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }

  function urlFor(rel) {
    return BASE + '/' + String(rel || '').replace(/^\/+/, '');
  }

  function relFromPath(path) {
    var value = String(path || '').replace(/^\/+/, '');
    if (value.indexOf('api/v1/') === 0) {
      return value.slice('api/v1/'.length);
    }
    return value;
  }

  function fold(value) {
    return String(value == null ? '' : value).replace(/\s+/g, ' ').trim().toLowerCase();
  }

  function slugify(value) {
    var text = String(value == null ? '' : value).trim().toLowerCase();
    try {
      text = text.normalize('NFKC');
    } catch (err) {
      /* older engines: keep the raw string */
    }
    text = text.replace(/[^a-z0-9\u4e00-\u9fff]+/g, '_').replace(/^_+|_+$/g, '');
    return text || 'unassigned';
  }

  function bucketFor(key) {
    var first = key.charAt(0);
    return /[a-z0-9]/.test(first) ? first : '#';
  }

  function fetchJson(rel) {
    if (!nativeFetch) {
      return Promise.reject(new Error('fetch is not available in this browser'));
    }
    return nativeFetch(urlFor(rel), { cache: 'no-cache' }).then(function (response) {
      if (response.status === 404) {
        return null;
      }
      if (!response.ok) {
        throw new Error('HTTP ' + response.status + ' while loading ' + rel);
      }
      return response.json();
    });
  }

  function cached(key, loader) {
    if (has(cache, key)) {
      return Promise.resolve(cache[key]);
    }
    if (pending[key]) {
      return pending[key];
    }
    pending[key] = Promise.resolve().then(loader).then(function (value) {
      cache[key] = value;
      delete pending[key];
      return value;
    }, function (err) {
      delete pending[key];
      throw err;
    });
    return pending[key];
  }

  function shardDoc(path) {
    var rel = relFromPath(path);
    return cached('shard:' + rel, function () {
      return fetchJson(rel);
    });
  }

  function mergeSplit(path, indexDoc) {
    if (!indexDoc) {
      return null;
    }
    if (!indexDoc.split) {
      indexDoc.shard = path;
      return indexDoc;
    }
    var parts = indexDoc.parts || [];
    if (!parts.length) {
      indexDoc.shard = path;
      return indexDoc;
    }
    return Promise.all(parts.map(function (part) {
      return shardDoc(part.path);
    })).then(function (docs) {
      for (var i = 0; i < docs.length; i++) {
        if (!docs[i]) {
          return null;
        }
      }
      var species = [];
      var seen = {};
      docs.forEach(function (doc) {
        (doc.species || []).forEach(function (rec) {
          var key = fold(rec.name);
          if (!seen[key]) {
            seen[key] = true;
            species.push(rec);
          }
        });
      });
      var merged = {
        family: indexDoc.family,
        count: indexDoc.count,
        genera: indexDoc.genera || [],
        split: true,
        shard: path,
        parts: parts,
        species: species
      };
      if (indexDoc.genus != null) {
        merged.genus = indexDoc.genus;
      }
      return merged;
    });
  }

  function loadResource(path) {
    return shardDoc(path).then(function (doc) {
      return mergeSplit(path, doc);
    });
  }

  function manifest() {
    return cached('manifest', function () {
      return fetchJson('manifest.json');
    });
  }

  function skeleton() {
    return cached('skeleton', function () {
      return fetchJson('skeleton.json');
    });
  }

  function family(slugOrName) {
    var wanted = slugify(slugOrName);
    return skeleton().then(function (sk) {
      if (!sk || !sk.families) {
        return null;
      }
      var entry = null;
      for (var i = 0; i < sk.families.length; i++) {
        if (slugify(sk.families[i].family) === wanted) {
          entry = sk.families[i];
          break;
        }
      }
      if (!entry) {
        return null;
      }
      return loadResource(entry.shard);
    });
  }

  function genus(familyName, genusName) {
    var wanted = slugify(genusName);
    var familyWanted = familyName ? slugify(familyName) : null;
    return skeleton().then(function (sk) {
      if (!sk || !sk.genera) {
        return null;
      }
      var entry = null;
      for (var i = 0; i < sk.genera.length; i++) {
        var candidate = sk.genera[i];
        if (slugify(candidate.genus) !== wanted) {
          continue;
        }
        if (familyWanted && slugify(candidate.family) !== familyWanted) {
          continue;
        }
        entry = candidate;
        break;
      }
      if (!entry) {
        return null;
      }
      return loadResource(entry.shard);
    });
  }

  function species(name) {
    var key = fold(name);
    if (!key) {
      return Promise.resolve(null);
    }
    return cached('search', function () {
      return fetchJson('search/index.json');
    }).then(function (index) {
      if (!index || !index.buckets) {
        return null;
      }
      var wantedBucket = bucketFor(key);
      var bucket = null;
      for (var i = 0; i < index.buckets.length; i++) {
        if (index.buckets[i].bucket === wantedBucket) {
          bucket = index.buckets[i];
          break;
        }
      }
      if (!bucket) {
        return null;
      }
      return cached('bucket:' + bucket.path, function () {
        return fetchJson(relFromPath(bucket.path));
      }).then(function (bucketDoc) {
        var shard = bucketDoc && bucketDoc.entries ? bucketDoc.entries[key] : null;
        if (!shard) {
          return null;
        }
        return shardDoc(shard).then(function (doc) {
          var items = doc && doc.species;
          if (!items) {
            return null;
          }
          for (var j = 0; j < items.length; j++) {
            if (fold(items[j].name) === key) {
              return items[j];
            }
          }
          return null;
        });
      });
    });
  }

  function jsonResponse(body, status) {
    return new Response(JSON.stringify(body), {
      status: status,
      headers: { 'Content-Type': 'application/json; charset=utf-8' }
    });
  }

  function handleStatic(rest) {
    var segments = String(rest || '').split('/').filter(function (part) {
      return part !== '';
    }).map(function (part) {
      try {
        return decodeURIComponent(part);
      } catch (err) {
        return part;
      }
    });
    var head = segments[0];
    var result;

    if (segments.length === 1 && head === 'manifest') {
      result = manifest();
    } else if (segments.length === 1 && head === 'skeleton') {
      result = skeleton();
    } else if (segments.length >= 2 && head === 'family') {
      result = family(segments.slice(1).join('/'));
    } else if (segments.length >= 3 && head === 'genus') {
      result = genus(segments[1], segments.slice(2).join('/'));
    } else if (segments.length >= 2 && head === 'species') {
      result = species(segments.slice(1).join('/'));
    } else {
      return Promise.resolve({ status: 404, body: { error: 'not_found', path: rest } });
    }

    return result.then(function (doc) {
      if (doc == null) {
        return { status: 404, body: { error: 'not_found', path: rest } };
      }
      return { status: 200, body: doc };
    }, function (err) {
      return {
        status: 503,
        body: { error: 'static_api_unavailable', path: rest, detail: String(err && err.message || err) }
      };
    });
  }

  function installInterceptor() {
    if (!global.fetch || global.fetch.__pvdbStaticWrapped) {
      return false;
    }
    var originalFetch = global.fetch;
    var wrapped = function (input, init) {
      var rawUrl = typeof input === 'string' ? input : (input && input.url) || String(input);
      var pathname;
      try {
        pathname = new URL(rawUrl, document.baseURI).pathname;
      } catch (err) {
        pathname = rawUrl;
      }
      var at = pathname.indexOf(MARKER);
      if (at === -1) {
        return originalFetch.call(global, input, init);
      }
      var rest = pathname.slice(at + MARKER.length).replace(/^\/+|\/+$/g, '');
      return handleStatic(rest).then(function (result) {
        return jsonResponse(result.body, result.status);
      }, function () {
        return jsonResponse({ error: 'static_api_unavailable', path: rest }, 503);
      });
    };
    wrapped.__pvdbStaticWrapped = true;
    global.fetch = wrapped;
    return true;
  }

  var api = {
    version: API_VERSION,
    baseUrl: BASE,
    slugify: slugify,
    manifest: manifest,
    skeleton: skeleton,
    family: family,
    genus: genus,
    species: species,
    enabled: function () {
      return !!(global.fetch && global.fetch.__pvdbStaticWrapped);
    },
    enable: function () {
      if (global.PVDB_STATIC_API !== true) {
        return false;
      }
      return installInterceptor();
    }
  };

  global.PVDBStatic = api;

  if (global.PVDB_STATIC_API === true) {
    installInterceptor();
  }
})(typeof window !== 'undefined' ? window : this);
