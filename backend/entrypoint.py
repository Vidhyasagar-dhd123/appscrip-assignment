"""Container entrypoint: optionally runs migrations + seed, then execs Uvicorn."""
import os
import subprocess
import sys


def main() -> None:
    if os.environ.get("AUTO_MIGRATE_AND_SEED", "false").lower() in {"1", "true", "yes"}:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
        subprocess.run([sys.executable, "-m", "app.seed"], check=True)

    port = os.environ.get("PORT", "8000")
    os.execvp(
        "uvicorn",
        ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", port],
    )


if __name__ == "__main__":
    main()
