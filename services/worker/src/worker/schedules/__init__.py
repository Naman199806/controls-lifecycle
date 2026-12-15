"""Scheduled reports and notifications (brief 109).

Kinds: end-of-shift report (to the line's owners and the next shift), daily line digest (line owner), weekly
plant story (manager), "my work today" (maintenance, 06:00), alerts (critical fault, OEM service bulletin, spare
below minimum; immediate), monthly OEM stats (OEM portal users). Channels: in-app, email (SMTP per tenant),
Microsoft Teams and Slack incoming webhooks. Outbound only.

Numbers come from fixed rules (``rules.shift``, ``rules.kpi``, store counts); ``ai.features.digest`` may only
word them, citing figure ids. Read-only toward the plant.
"""
from worker.schedules import content, timing
from worker.schedules.channels import MemorySink, MemorySinks, OutMessage, SendError, real_sink
from worker.schedules.jobs import (StoreEventRepo, StoreFacts, StoreOemRepo, StoreRepo, notifications_tick, queue_tick_all,
                                  set_clock, tick_all)
from worker.schedules.run import FLOOD_LIMIT, Tick, run_oem_tick, run_tick

__all__ = ["StoreEventRepo", "queue_tick_all", "FLOOD_LIMIT", "MemorySink", "MemorySinks", "OutMessage", "SendError", "StoreFacts", "StoreOemRepo",
           "StoreRepo", "Tick", "content", "notifications_tick", "real_sink", "run_oem_tick", "run_tick", "set_clock",
           "tick_all", "timing"]
