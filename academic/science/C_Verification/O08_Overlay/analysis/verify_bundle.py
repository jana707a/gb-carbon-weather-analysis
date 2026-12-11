"""Read-only CRC, exact inventory and SHA-256 verification of the review ZIP."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import stat
from zipfile import ZipFile

def validate(path):
    with ZipFile(path) as archive:
        members=archive.infolist()
        names={entry.filename for entry in members}
        if len(names)!=len(members) or archive.testzip() is not None:
            raise ValueError('Duplicate path or CRC error')
        for item in members:
            name=item.filename
            p=PurePosixPath(name)
            if p.is_absolute() or '..' in p.parts or p.as_posix()!=name or '\\' in name or item.is_dir() or stat.S_ISLNK(item.external_attr>>16):
                raise ValueError(f'Unsafe member: {name}')
        manifest={}
        for line in archive.read('SHA256SUMS.txt').decode('utf-8').splitlines():
            match=re.fullmatch(r'([a-f0-9]{64})  (.+)',line)
            if not match or match[2] in manifest:
                raise ValueError('Malformed or duplicate manifest record')
            manifest[match[2]]=match[1]
        if set(manifest)!=names-{'SHA256SUMS.txt'}:
            raise ValueError('Manifest inventory differs from ZIP')
        for name,value in manifest.items():
            if sha256(archive.read(name)).hexdigest()!=value:
                raise ValueError(f'SHA256 mismatch: {name}')
    return dict(result='PASS',crc='PASS',archive_members=len(names),verified_payloads=len(manifest),
                bytes=path.stat().st_size,sha256=sha256(path.read_bytes()).hexdigest())

if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('review_zip',type=Path)
    args=parser.parse_args()
    print(json.dumps(validate(args.review_zip),indent=2))
