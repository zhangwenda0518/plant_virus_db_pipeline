"""Public web checks without credentials; run from each monitoring location."""
import datetime, json, sys, time, urllib.request


def check():
    failed = 0
    for host in ('plantvirusdb.top','www.plantvirusdb.top'):
        origin = 'https://' + host
        for path in ('/', '/analyze/', '/api/v1/'):
            start = time.monotonic()
            result = {'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(), 'url':origin+path}
            try:
                with urllib.request.urlopen(origin+path,timeout=8) as r:
                    data = r.read(500000)
                    result['status'] = r.status
                    if r.geturl() != origin+path or r.status != 200:
                        raise ValueError('unexpected redirect or status')
                    if path == '/api/v1/':
                        if json.loads(data)['base_url'].rstrip('/') != origin+'/api/v1':
                            raise ValueError('incorrect public API base')
                    elif b'site-nav.js' not in data:
                        raise ValueError('missing site navigation')
            except Exception as exc:
                failed += 1
                result['error'] = str(exc)[:150]
            result['ms'] = round(1000*(time.monotonic()-start))
            print(json.dumps(result),flush=True)
    return int(bool(failed))


if __name__=='__main__':
    sys.exit(check())
