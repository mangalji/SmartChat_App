import logging

from django.db import close_old_connections, transaction
from django.utils import timezone

from chat import realtime
from chat.models import GroupMember, GroupMessage, Message
from .models import ScheduledMessage

logger = logging.getLogger(__name__)


def send_scheduled_messages():
    """
    Deliver every scheduled message that is due.

    Safe to run from several processes at once: each message is "claimed" with an atomic
    UPDATE ... WHERE is_sent = 0 inside the same transaction that creates the chat message,
    so exactly one runner wins and a crash mid-way rolls the claim back (it is retried).
    """
    close_old_connections()          # this runs in a background thread: avoid stale database connections
    try:
        due_ids = list(ScheduledMessage.objects
                       .filter(scheduled_time__lte=timezone.now(), is_sent=False)
                       .values_list('pk', flat=True)[:200])
        for pk in due_ids:
            try:
                _deliver(pk)
            except Exception:
                logger.exception('Error sending scheduled message %s', pk)
    finally:
        close_old_connections()


def _deliver(pk):
    pushed = None
    with transaction.atomic():
        claimed = ScheduledMessage.objects.filter(pk=pk, is_sent=False).update(is_sent=True)
        if not claimed:
            return                                   # another runner got it first
        sm = ScheduledMessage.objects.select_related('sender', 'receiver', 'group').get(pk=pk)
        now = timezone.now()

        if not sm.sender.is_active:
            logger.info('Dropping scheduled message %s: sender is inactive', pk)
        elif sm.receiver_id:
            if sm.receiver.is_active:
                pushed = ('dm', Message.objects.create(
                    sender=sm.sender, receiver=sm.receiver, body=sm.body, timestamp=now))
            else:
                logger.info('Dropping scheduled message %s: receiver is inactive', pk)
        elif sm.group_id:
            # The sender may have left / been removed since scheduling it.
            if GroupMember.objects.filter(group=sm.group, user=sm.sender).exists():
                pushed = ('group', GroupMessage.objects.create(
                    group=sm.group, sender=sm.sender, body=sm.body, timestamp=now))
            else:
                logger.info('Dropping scheduled message %s: sender no longer in group', pk)

    # Push over WebSocket only after the transaction committed.
    if pushed:
        kind, msg = pushed
        (realtime.push_dm if kind == 'dm' else realtime.push_group_message)(msg)
        logger.info('Sent scheduled message %s', pk)
