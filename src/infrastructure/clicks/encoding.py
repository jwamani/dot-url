import json
from datetime import datetime
from uuid import UUID

from src.domain.entities.click import Click

# Raise the version when the stored format changes.
STREAM = "clicks:v1"
FIELD = b"click"
# Only for visits that are traced.
TRACE_FIELD = b"trace"


def encode(click: Click) -> str:
    return json.dumps(
        [
            click.id.hex,
            click.link_id.hex,
            click.clicked_at.isoformat(),
            click.ip_hash,
            click.user_agent,
        ]
    )


def decode(payload: bytes) -> Click:
    click_id, link_id, clicked_at, ip_hash, user_agent = json.loads(payload)
    return Click(
        id=UUID(click_id),
        link_id=UUID(link_id),
        clicked_at=datetime.fromisoformat(clicked_at),
        ip_hash=ip_hash,
        user_agent=user_agent,
    )
