"""Day 1: test the project's three API requests, without storing secrets or data."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'api_samples'
OUT.mkdir(exist_ok=True)

NOW = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
STAMP = NOW.strftime('%Y-%m-%dT%H:%MZ')

CASES = [
    ('carbon_48h', f'https://api.carbonintensity.org.uk/intensity/{STAMP}/fw48h', None,
     ['data']),
    ('generation_current', 'https://api.carbonintensity.org.uk/generation', None,
     ['data']),
    ('weather_london_48h', 'https://api.open-meteo.com/v1/forecast', {
        'latitude': 51.5074, 'longitude': -0.1278,
        'hourly': 'wind_speed_80m,wind_direction_80m,wind_speed_180m,wind_direction_180m,sunshine_duration',
        'forecast_hours': 48, 'timezone': 'GMT',
    }, ['hourly', 'hourly_units']),
    ('weather_manchester_48h', 'https://api.open-meteo.com/v1/forecast', {
        'latitude': 53.4808, 'longitude': -2.2426,
        'hourly': 'wind_speed_80m,wind_direction_80m,wind_speed_180m,wind_direction_180m,sunshine_duration',
        'forecast_hours': 48, 'timezone': 'GMT',
    }, ['hourly', 'hourly_units']),
    ('weather_edinburgh_48h', 'https://api.open-meteo.com/v1/forecast', {
        'latitude': 55.9533, 'longitude': -3.1883,
        'hourly': 'wind_speed_80m,wind_direction_80m,wind_speed_180m,wind_direction_180m,sunshine_duration',
        'forecast_hours': 48, 'timezone': 'GMT',
    }, ['hourly', 'hourly_units']),
]


def run_case(name, url, params, keys):
    print(f'\nChecking {name}...')
    try:
        response = requests.get(url, params=params,
                                headers={'Accept': 'application/json', 'User-Agent': 'GB-Energy-Student-Project/1.0'}, timeout=25)
        print('HTTP:', response.status_code)
        response.raise_for_status()
        payload = response.json()
        if payload.get('error'):
            raise ValueError(f'API error: {payload}')
        missing = [key for key in keys if key not in payload]
        if missing:
            raise ValueError(f'Missing top-level keys: {missing}')
        if name.startswith('weather_'):
            expected = ['time', 'wind_speed_80m', 'wind_direction_80m',
                        'wind_speed_180m', 'wind_direction_180m', 'sunshine_duration']
            missing = [k for k in expected if k not in payload['hourly']]
            if missing:
                raise ValueError(f'Missing hourly weather fields: {missing}')
            print('Weather hours:', len(payload['hourly']['time']))
            print('Units:', payload['hourly_units'])
        elif name == 'carbon_48h':
            data = payload['data']
            if not isinstance(data, list) or not data:
                raise ValueError('Expected nonempty intensity data array')
            print('Carbon intervals:', len(data), 'First:', json.dumps(data[0], ensure_ascii=False))
        else:
            mix = payload['data']
            if isinstance(mix, dict):
                print('Generation fuel categories:', len(mix.get('generationmix', [])))
            elif isinstance(mix, list) and mix:
                print('Generation fuel categories:', len(mix[0].get('generationmix', [])))
            else:
                raise ValueError('Unexpected generation data shape')
        (OUT / f'{name}.json').write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding='utf-8')
        print('PASS — saved sample')
        return True
    except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
        print('FAIL —', type(exc).__name__, str(exc)[:350])
        return False


if __name__ == '__main__':
    print('API check at:', datetime.now(timezone.utc).isoformat())
    results = [run_case(*case) for case in CASES]
    print(f'\nRESULT: {sum(results)}/{len(results)} passed')
    sys.exit(0 if all(results) else 1)
