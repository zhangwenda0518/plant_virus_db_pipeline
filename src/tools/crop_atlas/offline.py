from pathlib import Path
import gzip, base64, json, hashlib, re, sys, time, os

here = Path(__file__).resolve().parent
root = here.parents[2]
cache = root / ".cache/zabel"
out = root / "data/out/distribution"
dest = out / "agriculture"
tiles = dest / "layers"
tiles.mkdir(parents=True, exist_ok=True)


def put(p, b):
    if isinstance(b, str):
        b = b.encode()
    tmp = p.with_suffix("." + str(os.getpid()) + ".tmp")
    tmp.write_bytes(b)
    tmp.replace(p)


def pages():
    g = (out / "crop-atlas.html").read_text("utf8")
    g = g.replace(
        "</head>",
        "<style>header,#selectCrop,.navCrop,#catalog{display:none!important}.intro{margin-top:8px}</style></head>",
    )
    g = g.replace("$('cropRows').onclick=e=>{", "$('cropRows').onclick=e=>{").replace(
        "if(b){selectCrop(+b.dataset.index);",
        "if(b){parent.postMessage({gardner:+b.dataset.index},'*');return;",
    )
    put(dest / "gardner.html", g)
    z = (here / "zabel.html").read_text("utf8")
    names = re.search("names='([^']+)'", z)[1].split("|")
    z = z.replace(
        "</style>", "header{display:none}body{margin:8px auto}</style>"
    ).replace("首次读取需联网，成功后缓存到本机。", "仅显示已校验的离线缓存。")
    z = z.replace(
        "<section>左", '<section><button id="apply">加载对比</button>左'
    ).replace("请确认网络和本地服务后重试。", "该组合未缓存或校验失败，请更换条件。")
    z = z.replace("$('crop').value=9", "$('crop').value=location.hash.slice(1)||9")
    z = (
        z[: z.index("async function layer")]
        + (here / "read.js").read_text("utf8")
        + z[z.index("let tile=document") :]
    )
    z = z.replace(
        "};load();",
        """};
 $('apply').onclick=load;
 const n=$('crop').value;
 const keys=Object.keys(manifest).filter(k=>k.startsWith(n+'-')).sort();
 if(keys.length){
 let [,a,b]=keys[0].split('-'),[,c,d]=(keys[1]||keys[0]).split('-');
 $('a').value=a;$('b').value=b;$('c').value=c;$('d').value=d;
 load();
 }else $('mask').textContent='此作物暂无已校验的本地图层';
 """,
    ).replace("<script>", '<script src="manifest.js"></script><script>')
    put(dest / "zabel.html", z)
    put(
        dest / "index.html",
        (here / "unified.html")
        .read_text("utf8")
        .replace("__NAMES__", json.dumps(names, ensure_ascii=False)),
    )


def sync():
    manifest = {}
    for p in cache.glob("*-*-*.json"):
        k = p.stem
        meta = json.loads(p.read_bytes())
        target = tiles / (k + ".js")
        if not target.exists() or target.stat().st_mtime_ns < p.stat().st_mtime_ns:
            data = p.with_suffix(".bin").read_bytes()
            if hashlib.sha256(data).hexdigest() != meta["sha256"]:
                continue
            encoded = base64.b64encode(
                gzip.compress(data, compresslevel=4, mtime=0)
            ).decode()
            put(target, 'window.packed="' + encoded + '";')
        manifest[k] = meta["sha256"]
    put(dest / "manifest.js", "const manifest=" + json.dumps(manifest) + ";")
    return len(manifest)


if __name__ == "__main__":
    pages()
    while True:
        n = sync()
        print(n, flush=True)
        if n == 483 or "--watch" not in sys.argv:
            break
        time.sleep(12)
