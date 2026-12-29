"""Run discovery in a fresh process with the selected launcher's storage layout."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src import distribution


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("edition", choices=("exe", "msix"))
    args = parser.parse_args()
    with TemporaryDirectory() as profile:
        if args.edition == "msix":
            distribution.store_root = Path(profile) / "LocalState"
        from src import config
        if config.is_msix != (args.edition == "msix"):
            raise RuntimeError("Distribution selected too late")
        suite = unittest.defaultTestLoader.discover("tests")
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
