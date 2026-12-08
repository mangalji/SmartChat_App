import logging

from apscheduler.schedulers.background import BackgroundScheduler

from .tasks import send_scheduled_messages

logger = logging.getLogger(__name__)
_scheduler = None


def start():
    """Start the background job once per process."""
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.add_job(
        send_scheduled_messages, 'interval', seconds=30,
        id='send_scheduled_messages', max_instances=1, coalesce=True, replace_existing=True,
    )
    _scheduler.start()
    logger.info('Scheduled-message worker started')
    return _scheduler
