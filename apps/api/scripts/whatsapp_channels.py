"""Operator tool: approve, disable or list the WhatsApp numbers businesses have connected.

    python -m scripts.whatsapp_channels list
    python -m scripts.whatsapp_channels approve <channel-id>
    python -m scripts.whatsapp_channels disable <channel-id>

In production a business that connects a WhatsApp number in Settings gets a **pending** connection that
carries no traffic. You approve it here, AFTER checking in Meta's WhatsApp Manager that the phone number
ID really belongs to that business's WhatsApp Business Account and is reachable with your system-user
token. Uses DATABASE_URL from the environment/.env; prints ids and the business name, never tokens.
"""

import argparse
import asyncio
import sys
from uuid import UUID

from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import Business, MessagingChannel
from app.db.session import get_sessionmaker


async def run(args: argparse.Namespace) -> int:
    get_settings()
    maker = get_sessionmaker()
    async with maker() as session:
        if args.command == "list":
            rows = (
                await session.execute(
                    select(MessagingChannel, Business.name)
                    .join(Business, Business.id == MessagingChannel.business_id)
                    .where(MessagingChannel.provider == "whatsapp_cloud")
                    .order_by(MessagingChannel.status, MessagingChannel.created_at)
                )
            ).all()
            if not rows:
                print("No WhatsApp numbers connected.")
            for channel, business in rows:
                print(
                    f"{channel.id}  {channel.status:<9} phone_number_id={channel.sender_id}  "
                    f"business={business!r}  business_id={channel.business_id}"
                )
            return 0
        try:
            channel_id = UUID(args.channel_id)
        except ValueError:
            print("channel-id must be a UUID (see `list`)", file=sys.stderr)
            return 2
        channel = await session.get(MessagingChannel, channel_id)
        if channel is None or channel.provider != "whatsapp_cloud":
            print("No such WhatsApp connection.", file=sys.stderr)
            return 1
        channel.status = "active" if args.command == "approve" else "disabled"
        channel.last_error = None
        channel.last_error_at = None
        await session.commit()
        print(
            f"{args.command}d: {channel.id} (phone_number_id={channel.sender_id}) is now {channel.status}"
        )
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    for name in ("approve", "disable"):
        sub.add_parser(name).add_argument("channel_id")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
