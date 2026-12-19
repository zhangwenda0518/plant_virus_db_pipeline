"""Bundle explicitly listed editorial material, never a recursive directory copy."""
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from study import HERE, ROOT, require

ALLOWED = ('README.md','Coordinator.md','Study_protocol.md','Participant_information.md',
           'Release_gate.md','Contribution_matrix.md','Browser_checks.tsv','Guide_preview.png')


def bundle():
    contents={name:(HERE/name).read_bytes() for name in ALLOWED}
    contents['review-example.html']=(ROOT/'src/web/site/help/review-example.html').read_bytes()
    contents['SHA256SUMS.txt']=''.join(
        f'{sha256(data).hexdigest()}  {name}\n' for name,data in contents.items()).encode()
    buffer=BytesIO()
    with ZipFile(buffer,'w',compression=ZIP_DEFLATED) as z:
        for name,data in contents.items():z.writestr(name,data)
    with ZipFile(buffer) as z:
        require(set(z.namelist())==set(contents) and z.testzip() is None,'Invalid archive')
        for name,data in contents.items():require(z.read(name)==data,'Entry mismatch: '+name)
    return buffer.getvalue()


if __name__=='__main__':
    path=HERE.parent/'PVDB-WebServer-review-kit-v2.zip'
    data=bundle()
    with path.open('xb') as f:f.write(data)
    print(path.name, len(data), 'bytes; verified allowlist and readback')
