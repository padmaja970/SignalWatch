from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from stock_signal_scanner.config import CST

LOGGER = logging.getLogger(__name__)

# Market hours: 8:40, 10:40, 12:40, 14:40 CST (40 min after hour, post-open)
CRON_HOURS = "8,10,12,14"
CRON_MINUTE = "40"
# Post-market accuracy review at 16:00 CST
ACCURACY_HOUR = "16"


def start_scheduler(job: Callable[[], object], accuracy_job: Callable[[], object] | None = None) -> None:
    scheduler = BackgroundScheduler(timezone=CST)

    # Main watchlist scan
    scheduler.add_job(
        job,
        CronTrigger(hour=CRON_HOURS, minute=CRON_MINUTE, timezone=CST),
        id="stock_signal_scan",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )

    # Post-market accuracy review
    if accuracy_job:
        scheduler.add_job(
            accuracy_job,
            CronTrigger(hour=ACCURACY_HOUR, minute=0, timezone=CST),
            id="accuracy_review",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )

    scheduler.start()
    LOGGER.info("Scheduler started scan_times=%s:%s accuracy_hour=%s timezone=CST", CRON_HOURS, CRON_MINUTE, ACCURACY_HOUR)
    print(f"Scan at {CRON_HOURS}:{CRON_MINUTE} CST. Accuracy review at {ACCURACY_HOUR}:00 CST. Press Ctrl+C to stop.")

    # Run once now if within market hours
    now = datetime.now(CST)
    if now.hour in {int(h) for h in CRON_HOURS.split(",")} and now.minute >= int(CRON_MINUTE):
        job()

    try:
        while True:
            time.sleep(5)
    except (KeyboardInterrupt, SystemExit):
        LOGGER.info("Scheduler stopping")
        scheduler.shutdown(wait=False)
