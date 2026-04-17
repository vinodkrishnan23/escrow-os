import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

log = logging.getLogger(__name__)
scheduler = AsyncIOScheduler()

# Cure-period checker interval (minutes) — spec MVP; not env-configured
CURE_CHECK_INTERVAL_MINUTES = 60


def _cure_period_checker(deal_id: str) -> None:
    log.debug("cure_period_checker deal=%s", deal_id)


def _balance_alert_checker(deal_id: str) -> None:
    log.debug("balance_alert_checker deal=%s", deal_id)


def unregister_deal_compliance_jobs(deal_id: str) -> None:
    """Remove scheduled compliance jobs for a deal (no-op if jobs were never registered)."""
    for jid in (f"cure-{deal_id}", f"balalert-{deal_id}"):
        try:
            scheduler.remove_job(jid)
        except Exception:
            log.debug("scheduler.remove_job(%s) skipped", jid)


def register_deal_compliance_jobs(deal_id: str) -> None:
    scheduler.add_job(
        _cure_period_checker,
        "interval",
        minutes=max(1, CURE_CHECK_INTERVAL_MINUTES),
        args=[deal_id],
        id=f"cure-{deal_id}",
        replace_existing=True,
    )
    scheduler.add_job(
        _balance_alert_checker,
        "interval",
        days=1,
        args=[deal_id],
        id=f"balalert-{deal_id}",
        replace_existing=True,
    )
    log.info("APScheduler jobs registered for deal %s", deal_id)


def start_scheduler() -> None:
    if not scheduler.running:
        scheduler.start()


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
