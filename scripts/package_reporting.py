from pathlib import Path
import hashlib
import subprocess
import sys
import tempfile
import zipfile


def build(output):
    tag = 'pvdp-reporting-1.0.0'
    guide = 'publication/pvdp-release/' + tag + '/'
    site = 'src/web/site/help/'
    paths = {
        'LICENSE': 'LICENSE',
        'verify_pair.py': 'publication/nar-pvdp-20261218/verify_pair.py',
        'verify_saved.py': 'publication/public-edition-20261218/verify_saved.py',
        **{n: guide + n for n in ('README.md', 'README.zh-CN.md', 'CITATION.cff')},
    }
    for ext in ('csv', 'json'):
        name = 'qa-study-20261218.' + ext
        paths[name] = site + name
    for kind in ('source', 'check'):
        name = site + 'catalogue-' + kind + '-20261218.json'
        paths[name] = name
    files = {n: subprocess.check_output(['git', 'show', 'HEAD:' + p])
             for n, p in paths.items()}
    files['SHA256SUMS.txt'] = ''.join(
        hashlib.sha256(b).hexdigest() + '  ' + n + '\n'
        for n, b in sorted(files.items())).encode()
    output.mkdir(exist_ok=True, parents=True)
    archive = output / (tag + '.zip')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with zipfile.ZipFile(root / archive.name, 'w') as z:
            for name, body in sorted(files.items()):
                info = zipfile.ZipInfo(tag + '/' + name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                z.writestr(info, body)
        with zipfile.ZipFile(root / archive.name) as z:
            z.extractall(root)
        for program in ['verify_pair.py', 'verify_saved.py']:
            subprocess.run([sys.executable, '-I', program], cwd=root / tag, check=True)
        body = (root / archive.name).read_bytes()
    digest = hashlib.sha256(body).hexdigest()
    artifacts = [(archive, body), (output / 'SHA256SUMS.txt',
                 (digest + '  ' + archive.name + '\n').encode())]
    for path, content in artifacts:
        if path.exists() and path.read_bytes() != content:
            raise FileExistsError(path)
    for path, content in artifacts:
        if not path.exists():
            with path.open('xb') as stream:
                stream.write(content)
    print(digest, archive)


if __name__ == '__main__':
    build(Path(sys.argv[1]))
