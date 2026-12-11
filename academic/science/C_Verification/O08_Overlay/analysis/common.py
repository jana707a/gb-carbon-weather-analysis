from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import csv
import json

HOUR = timedelta(hours=1)
HALF = HOUR / 2
UTC = timezone.utc
FUELS = frozenset('biomass coal gas hydro imports nuclear other solar wind'.split())
CITIES = ('London', 'Manchester', 'Edinburgh')

def ensure(condition, message):
    if not condition:
        raise ValueError(message)

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def utc(text):
    date = datetime.fromisoformat(text)
    ensure(date.tzinfo is not None, f'No time zone: {text}')
    return date.astimezone(UTC)

def stamp(moment):
    return moment.isoformat().replace('+00:00', 'Z')

def json_read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'), parse_float=Decimal)

def rows(path, delimiter=','):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f, delimiter=delimiter))

def cell(value):
    if isinstance(value, datetime):
        return stamp(value)
    if isinstance(value, (tuple, list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    if isinstance(value, bool):
        return str(value).lower()
    return r'\N' if value is None else value

def csv_write(root, name, records, columns=None):
    with (root / f'{name}.csv').open('x', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=columns or list(records[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows({k: cell(v) for k, v in row.items()} for row in records)

def json_value(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return stamp(value)
    raise TypeError(f'Cannot encode {type(value).__name__}')

def json_write(root, name, values):
    (root / f'{name}.json').write_text(
        json.dumps(values, indent=2, sort_keys=True, default=json_value, ensure_ascii=False) + '\n',
        encoding='utf-8')
