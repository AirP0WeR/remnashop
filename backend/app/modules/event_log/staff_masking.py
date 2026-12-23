from app.core.actor import Actor
from app.core.events import payload_user_ids, visible_event_ip, visible_payload
from app.modules.event_log.dto import EventLogEntryDto
from app.modules.event_log.repository import EventLogRepository


async def mask_staff_data(
    repository: EventLogRepository, reader: Actor, entries: list[EventLogEntryDto]
) -> list[EventLogEntryDto]:
    user_ids = {e.actor_id for e in entries if e.actor_id is not None}
    roles = await repository.roles_of(
        user_ids.union(*(payload_user_ids(e.payload) for e in entries))
    )
    return [
        entry.model_copy(
            update={
                "ip_address": visible_event_ip(
                    reader,
                    entry.event_type,
                    entry.payload,
                    entry.ip_address,
                    roles.get(entry.actor_id) if entry.actor_id is not None else None,
                ),
                "payload": visible_payload(reader, entry.payload, roles),
            }
        )
        for entry in entries
    ]
