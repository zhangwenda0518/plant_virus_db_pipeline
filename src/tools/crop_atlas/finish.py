import time, json, hashlib, base64, gzip, subprocess, sys, os
from offline import sync, pages, dest, cache, out, put, here


def verify():
    manifest = json.loads(
        (dest / "manifest.js").read_text("utf8").split("=", 1)[1][:-1]
    )
    errors = []
    for key, sha in manifest.items():
        try:
            js = (dest / "layers" / (key + ".js")).read_bytes()
            raw = gzip.decompress(base64.b64decode(js.split(b'"')[1]))
            if len(raw) != 1944000 or hashlib.sha256(raw).hexdigest() != sha:
                raise ValueError("digest")
        except Exception:
            errors.append(key)
    return errors


if __name__ == "__main__":
    pages()
    for attempt in range(3):
        if attempt or "--resume" in sys.argv:
            proc = subprocess.Popen([sys.executable, str(here / "cache_all.py")])
        else:
            proc = None
        while True:
            n = sync()
            print("offline", n, flush=True)
            if proc is not None:
                if proc.poll() is not None:
                    break
            else:
                stats = json.loads((out / "agri-check.json").read_bytes())
                if stats["processed"] == 483:
                    break
                if time.time() - (out / "agri-check.json").stat().st_mtime > 1200:
                    raise RuntimeError("No progress for 20 minutes. Resume needed")
            time.sleep(15)
        if n == 483:
            break
        time.sleep(30)
    errors = verify()
    for k in errors:
        os.utime(cache / (k + ".json"), None)
    sync()
    errors = verify()
    tests = subprocess.run([sys.executable, str(here / "test_offline.py")]).returncode
    check = json.loads((out / "agri-check.json").read_bytes())
    success = check["verified"] == n == 483 and not errors and not tests
    put(
        dest / "verification.json",
        json.dumps(
            dict(
                complete=success,
                packed=n,
                errors=errors,
                browser_passed=not tests,
                source_verified=check["verified"],
            ),
            indent=2,
        ),
    )
    print("Complete:", success, flush=True)
    sys.exit(int(not success))
