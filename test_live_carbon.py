
from datetime import datetime, timezone
import requests

now = datetime.now(timezone.utc)
now = now.replace(minute=0, second=0, microsecond=0)
stamp = now.strftime("%Y-%m-%dT%H:%MZ")

url = (
    f"https://api.carbonintensity.org.uk/"
    f"intensity/{stamp}/fw48h"
)

response = requests.get(
    url,
    headers={"Accept": "application/json"},
    timeout=25
)

response.raise_for_status()

data = response.json()["data"]

if not isinstance(data, list) or not data:
    raise ValueError("No carbon intensity records returned")

print("API connection successful")
print("Carbon records received:", len(data))
print("First record:", data[0])

