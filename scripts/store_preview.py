"""Development-only entry point for private desktop tests."""
import sys

from scripts.store_app import initialize, run


def main() -> int:
    root = initialize()
    if sys.argv[1:2] == ["--check-update"]:
        from scripts.check_store import check_update
        return check_update(root)
    if sys.argv[1:2] == ["--check-preview"]:
        from scripts.check_store import check_preview
        return check_preview(root, sys.argv[2] if len(sys.argv) == 3 else None)
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
