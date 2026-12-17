"""Check an environment's configuration for production, before you deploy.

    APP_ENV=production python -m scripts.check_production_config            # reads the environment / .env
    python -m scripts.check_production_config --env-file path/to/prod.env

Runs the same gate the API runs at startup (which refuses to boot on an ERROR). Exit code 1 if any ERROR.
Prints only names and reasons: never a secret value.
"""

import argparse
import sys

from pydantic import ValidationError

from app.core.config import Settings
from app.core.prodcheck import check_production


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--env-file", help="a dotenv file to read instead of the process environment / .env"
    )
    args = parser.parse_args()
    try:
        settings = Settings(_env_file=args.env_file) if args.env_file else Settings()
    except ValidationError as exc:
        print("CONFIG INVALID: the application would not start with this configuration:")
        for err in exc.errors():
            where = ".".join(str(p) for p in err["loc"]) or "settings"
            print(
                f"  - {where}: {err['msg']}"
            )  # the message names the problem; input values are not printed
        return 1

    report = check_production(settings)
    for w in report.warnings:
        print(f"WARNING: {w}")
    for e in report.errors:
        print(f"ERROR:   {e}")
    if report.ok:
        print(f"\nOK: no errors ({len(report.warnings)} warning(s)). APP_ENV={settings.app_env}")
        return 0
    print(f"\nFAILED: {len(report.errors)} error(s). The API would refuse to start.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
