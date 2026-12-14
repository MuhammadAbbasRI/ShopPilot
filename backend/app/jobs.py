"""Jobs that run on a timer (WBS Week 3 Draft bill + Week 4 Payments and jobs).

Run from inside backend/:
    python -m app.jobs expire-bills             sent invoices not confirmed in time -> 'expired'
    python -m app.jobs weekly-summary           work out each shop's weekly WhatsApp summary (nothing is sent)
    python -m app.jobs weekly-summary --send    ... and send it (needs WA_ACCESS_TOKEN, WA_PHONE_NUMBER_ID
                                                and Sarab's approved "weekly_summary" template)

On the test server a timer starts the same jobs through POST /api/v1/jobs/{name}
(.github/workflows/backend-jobs.yml). The API also expires a shop's invoices whenever its bills are read,
sent or confirmed, so a late timer never shows a wrong status.
"""
import json
import sys

from sqlalchemy import text

from .db import engine
from .services import weekly_summary


def expire_bills() -> int:
    with engine.begin() as conn:
        return conn.execute(text("SELECT expire_old_bills()")).scalar_one()


def main(argv: list[str]) -> int:
    args = argv[1:]
    if args == ["expire-bills"]:
        print(f"Expired {expire_bills()} invoice(s) that were not confirmed in time.")
        return 0
    if args and args[0] == "weekly-summary" and set(args[1:]) <= {"--send"}:
        with engine.begin() as conn:
            result = weekly_summary.run(conn, send="--send" in args)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if "--send" in args and not result["sending"]:
            print("Nothing was sent: WA_ACCESS_TOKEN and WA_PHONE_NUMBER_ID are not set.")
        return 0
    print("Usage: python -m app.jobs expire-bills | weekly-summary [--send]")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
