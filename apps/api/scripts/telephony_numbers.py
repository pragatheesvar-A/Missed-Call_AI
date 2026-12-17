"""Operator tool: approve, disable or list the telephony numbers businesses have connected.

    python -m scripts.telephony_numbers list
    python -m scripts.telephony_numbers approve <number-id>
    python -m scripts.telephony_numbers disable <number-id>

In production a business that registers its number (for Exotel: its ExoPhone) in Settings gets a **pending**
number: calls to it are ignored. A business's ExoPhone is public, so anyone could otherwise register it first
and receive that business's missed callers. Approve it here AFTER checking, in the provider's dashboard, that
the number really belongs to that business's account. Uses DATABASE_URL; prints ids, numbers and names.
"""

import argparse
import asyncio
import sys
from uuid import UUID

from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import Business, BusinessPhoneNumber
from app.db.session import get_sessionmaker


async def run(args: argparse.Namespace) -> int:
    get_settings()
    maker = get_sessionmaker()
    async with maker() as session:
        if args.command == "list":
            rows = (
                await session.execute(
                    select(BusinessPhoneNumber, Business.name)
                    .join(Business, Business.id == BusinessPhoneNumber.business_id)
                    .order_by(BusinessPhoneNumber.status, BusinessPhoneNumber.created_at)
                )
            ).all()
            if not rows:
                print("No telephony numbers connected.")
            for number, business in rows:
                print(
                    f"{number.id}  {number.status:<8} {number.provider:<7} {number.phone}  "
                    f"business={business!r}  business_id={number.business_id}"
                )
            return 0
        try:
            number_id = UUID(args.number_id)
        except ValueError:
            print("number-id must be a UUID (see `list`)", file=sys.stderr)
            return 2
        number = await session.get(BusinessPhoneNumber, number_id)
        if number is None:
            print("No such number.", file=sys.stderr)
            return 1
        number.status = "active" if args.command == "approve" else "disabled"
        await session.commit()
        print(f"{args.command}d: {number.id} ({number.phone}) is now {number.status}")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    for name in ("approve", "disable"):
        sub.add_parser(name).add_argument("number_id")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
