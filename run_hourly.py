import subprocess
import sys
import time
from pathlib import Path

INTERVAL_SECONDS = 3600
CYCLE_TIMEOUT_SECONDS = 300
INGEST_SCRIPT = Path(__file__).resolve().parent / "ingest_data.py"


def run_cycle(*, clock=time.monotonic, execute=subprocess.run):
    """Run and reap one child before returning the wait until the next cycle."""
    started = clock()
    print("Starting data ingestion...", flush=True)
    try:
        result = execute([sys.executable, str(INGEST_SCRIPT)], check=False, timeout=CYCLE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        print("WARNING: Ingestion cycle timed out and its child was reaped", flush=True)
    except OSError as error:
        print(f"WARNING: Ingestion could not start: {type(error).__name__}", flush=True)
    else:
        if result.returncode == 0:
            print("Ingestion cycle completed successfully", flush=True)
        else:
            print(f"WARNING: Ingestion cycle failed with exit code {result.returncode}", flush=True)
    return max(0, INTERVAL_SECONDS - (clock() - started))


def main():
    while True:
        wait_seconds = run_cycle()
        print(f"Waiting {wait_seconds:.0f} seconds before next run...", flush=True)
        time.sleep(wait_seconds)


if __name__ == "__main__":
    main()
