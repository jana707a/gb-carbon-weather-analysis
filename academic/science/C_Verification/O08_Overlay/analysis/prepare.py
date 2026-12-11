from argparse import ArgumentParser
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
import csv, json, os, re, stat
from zipfile import ZipFile

INPUT_PIN = 'bc697ecaf8267212049bb8dcb96e1e5e6be90301ff02514cd278013a078e71ff'
def h(b): return sha256(b).hexdigest()
def check(raw, target=None, manifest='SHA256SUMS.txt'):
    with ZipFile(BytesIO(raw)) as z:
        assert z.testzip() is None
        names = {}
        for i in z.infolist():
            p = PurePosixPath(i.filename)
            assert not p.is_absolute() and '..' not in p.parts and '\\' not in i.filename
            assert i.filename not in names and not stat.S_ISLNK(i.external_attr >> 16)
            if not i.is_dir():
                assert p.as_posix() == i.filename
                names[i.filename] = z.read(i)
        checks = {}
        if manifest and manifest in names:
            for line in names[manifest].decode('utf-8-sig').splitlines():
                if not line.strip(): continue
                m = re.fullmatch(r'([0-9a-fA-F]{64}) [ *](.+)', line)
                assert m, line
                val, key = m.groups()
                assert key not in checks and h(names[key]) == val.lower(), key
                checks[key] = val.lower()
            assert set(checks) == set(names) - {manifest}, (target, set(names) - set(checks))
        elif manifest:
            print('No root manifest',target)
        if target:
            for key, val in names.items():
                dest = Path(target) / key
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(val)
        return dict(bytes=len(raw),files=len(names),crc='PASS',manifest=len(checks),sha256=h(raw))
if __name__ == '__main__':
    parser = ArgumentParser(description='Verify the pinned input, then extract to a new scratch path.')
    parser.add_argument('input_zip', type=Path)
    parser.add_argument('new_scratch_directory', type=Path)
    args = parser.parse_args()
    raw = args.input_zip.read_bytes()
    assert h(raw) == INPUT_PIN, 'Unexpected closure input archive'
    args.new_scratch_directory.mkdir(parents=True, exist_ok=False)
    os.chdir(args.new_scratch_directory)
    states = {'input':check(raw,'input')}
    with Path('input/INPUT_SOURCE_INDEX.csv').open(encoding='utf-8-sig', newline='') as stream:
        index = list(csv.DictReader(stream))
    keys = {r['archive_path'] for r in index}
    assert len(keys) == len(index) == 23
    assert keys == {p.relative_to('input').as_posix() for p in Path('input').rglob('*') if p.is_file()
                    and p.name not in {'SHA256SUMS.txt','INPUT_SOURCE_INDEX.csv'}}
    for row in index:
        evidence = (Path('input') / row['archive_path']).read_bytes()
        assert len(evidence) == int(row['bytes']) and h(evidence) == row['sha256']
    states['input_index'] = dict(rows=len(index), status='PASS')
    for folder, label in [('reference','ref'),('historical','history')]:
        for zfile in sorted(Path('input',folder).glob('*.zip')):
            label2 = (
                'o08' if 'Offline_Analysis_Review' in zfile.name else
                'supplement' if 'C2_I03' in zfile.name else
                'technical' if 'Final_Technical' in zfile.name else
                'prefreeze' if 'PreFreeze' in zfile.name else
                'v58' if 'Gap_Review' in zfile.name else
                'd14' if 'D14_' in zfile.name else 'remediation'
            )
            states[zfile.relative_to('input').as_posix()] = check(zfile.read_bytes(),label2)
    c2 = Path('supplement/Stage_C2_Supplemental_Actual_v01')
    c2_manifest = {}
    for line in (c2/'SHA256SUMS.txt').read_text(encoding='utf-8-sig').splitlines():
        if not line.strip(): continue
        value,key=line.split('  ',1)
        assert Path(key).name == key and key not in c2_manifest
        c2_manifest[key]=value.lower()
    assert set(c2_manifest) == {q.name for q in c2.iterdir() if q.is_file() and q.name!='SHA256SUMS.txt'}
    assert len(c2_manifest)==12 and all(h((c2/key).read_bytes())==value for key,value in c2_manifest.items())
    states['C2_original_manifest'] = dict(manifest=12,status='PASS',sha256=h((c2/'SHA256SUMS.txt').read_bytes()))
    path = Path('technical/source/Day5_Verified_Source.zip')
    states[str(path)] = check(path.read_bytes(),'frozen')
    Path('source_checks.json').write_text(json.dumps(states,indent=2,sort_keys=True)+'\n')
    print(json.dumps(states,indent=2))
