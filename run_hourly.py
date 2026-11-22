import subprocess
import sys
import time
from pathlib import Path

INTERVAL_SECONDS = 3600
INGEST_SCRIPT = Path(__file__).resolve().parent / "ingest_data.py"


def main():
    while True:
        start_time = time.monotonic()

        print("Starting data ingestion...", flush=True)

        result = subprocess.run(
            [sys.executable, str(INGEST_SCRIPT)],
            check=False,
        )

        print(
            f"Ingestion finished with exit code {result.returncode}",
            flush=True,
        )
        if result.returncode == 0:
            print("Ingestion cycle completed successfully", flush=True)
        else:
            print(
                f"WARNING: Ingestion cycle failed "
                f"with exit code {result.returncode}",
                flush=True,
            )

        elapsed = time.monotonic() - start_time
        wait_seconds = max(0, INTERVAL_SECONDS - elapsed)

        print(
            f"Waiting {wait_seconds:.0f} seconds before next run...",
            flush=True,
        )
        time.sleep(wait_seconds)


if __name__ == "__main__":
    main()