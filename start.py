"""Cross-platform single-command launcher for FrostWatch (Windows, macOS, Linux)."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent


def run(cmd: list[str], cwd: Path | None = None) -> None:
    print(f"> {' '.join(cmd)}")
    subprocess.run(cmd, cwd=str(cwd) if cwd else None, check=True)


def setup_local_envs() -> None:
    """Create backend/.venv (if missing), install Python deps, and install frontend node_modules."""
    backend_dir = ROOT_DIR / "backend"
    venv_dir = backend_dir / ".venv"
    venv_python = (
        venv_dir / "Scripts" / "python.exe"
        if os.name == "nt"
        else venv_dir / "bin" / "python"
    )

    if not venv_python.exists():
        print("Creating backend/.venv ...")
        run([sys.executable, "-m", "venv", str(venv_dir)])

    run([str(venv_python), "-m", "pip", "install", "-r", str(backend_dir / "requirements.txt")])

    frontend_dir = ROOT_DIR / "frontend"
    npm_cmd = shutil.which("npm")
    if npm_cmd and not (frontend_dir / "node_modules").exists():
        run([npm_cmd, "install"], cwd=frontend_dir)
    elif not npm_cmd:
        print("Note: npm not found on host; skipping local frontend node_modules install.")


def wait_for_api(url: str = "http://localhost:8000/health/ready", timeout_s: int = 90) -> None:
    print(f"Waiting for API readiness at {url} ...")
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as resp:
                if resp.status == 200:
                    print("API, PostgreSQL, and Redis are ready.")
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        time.sleep(2)
    raise TimeoutError(f"API did not become ready within {timeout_s}s")


def main() -> int:
    parser = argparse.ArgumentParser(description="Start FrostWatch locally via Docker Compose.")
    parser.add_argument(
        "--setup-local",
        action="store_true",
        help="Also create backend/.venv, install backend requirements, and install frontend node_modules on host.",
    )
    args = parser.parse_args()

    try:
        if args.setup_local:
            setup_local_envs()
        run(["docker", "compose", "up", "--build", "-d"], cwd=ROOT_DIR)
        wait_for_api()
        run(["docker", "compose", "exec", "-T", "api", "alembic", "upgrade", "head"], cwd=ROOT_DIR)
        run(["docker", "compose", "exec", "-T", "api", "python", "-m", "app.seed"], cwd=ROOT_DIR)
        print("\nFrostWatch is running:")
        print("  Frontend UI : http://localhost:5173")
        print("  API Docs    : http://localhost:8000/docs")
        print("  Health      : http://localhost:8000/health/ready")
        return 0
    except subprocess.CalledProcessError as exc:
        print(f"Command failed with exit code {exc.returncode}", file=sys.stderr)
        return exc.returncode
    except Exception as exc:  # noqa: BLE001
        print(f"Startup failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
