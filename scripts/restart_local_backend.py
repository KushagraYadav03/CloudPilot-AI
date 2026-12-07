import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


PROJECT_DIR = Path(__file__).resolve().parents[1]
RESTART_COMMAND = [
    "docker",
    "compose",
    "-f",
    "docker-compose.yml",
    "-f",
    "docker-compose.observability.yml",
    "restart",
    "backend",
]


def _api_port() -> int:
    value = os.getenv("CLOUDPILOT_API_HOST_PORT", "").strip()
    env_file = PROJECT_DIR / ".env"
    if not value and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, separator, configured_value = line.partition("=")
            if separator and key.strip() == "CLOUDPILOT_API_HOST_PORT":
                value = configured_value.strip().strip("\"'")
                break
    if not value:
        value = "8001"
    if not value.isdecimal() or not 1 <= int(value) <= 65535:
        raise ValueError("CLOUDPILOT_API_HOST_PORT must be a valid TCP port.")
    return int(value)


def _wait_for_health(port: int) -> None:
    deadline = time.monotonic() + 60
    url = f"http://127.0.0.1:{port}/health"
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=2) as response:
                if response.status == 200:
                    print("Backend health check passed.")
                    return
        except (OSError, URLError):
            time.sleep(2)
    raise RuntimeError("Backend did not become healthy within 60 seconds.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Restart only the local CloudPilot backend after operator approval."
        )
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the fixed Compose action without running it.",
    )
    args = parser.parse_args()

    print("Fixed action: docker compose restart backend")
    if args.dry_run:
        return 0

    confirmation = input(
        "After approving the incident, type RESTART to continue: "
    )
    if confirmation != "RESTART":
        print("Cancelled; no service was restarted.")
        return 0

    try:
        subprocess.run(RESTART_COMMAND, cwd=PROJECT_DIR, check=True)
        _wait_for_health(_api_port())
    except FileNotFoundError as error:
        raise RuntimeError(
            "Docker CLI was not found. Install/start Docker Desktop first."
        ) from error
    except subprocess.CalledProcessError as error:
        raise RuntimeError(
            f"Docker Compose restart failed with exit code {error.returncode}."
        ) from error
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError) as error:
        print(f"Local remediation failed: {error}", file=sys.stderr)
        raise SystemExit(1) from error
