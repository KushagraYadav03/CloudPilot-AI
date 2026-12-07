import subprocess
import sys
from pathlib import Path


def test_local_remediation_dry_run_only_targets_backend():
    project_dir = Path(__file__).resolve().parents[2]
    script = project_dir / "scripts" / "restart_local_backend.py"

    result = subprocess.run(
        [sys.executable, str(script), "--dry-run"],
        cwd=project_dir,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "docker compose restart backend" in result.stdout
    assert "no service was restarted" not in result.stdout


def test_local_remediation_cancels_without_confirmation():
    project_dir = Path(__file__).resolve().parents[2]
    script = project_dir / "scripts" / "restart_local_backend.py"

    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=project_dir,
        input="no\n",
        check=True,
        capture_output=True,
        text=True,
    )

    assert "Cancelled; no service was restarted." in result.stdout
