"""
Helpers for pushing events to WebSocket groups from ordinary (sync) code:
views, the scheduler, management commands.
"""
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

logger = logging.getLogger(__name__)


def dm_room_name(id1, id2):
    a, b = sorted([int(id1), int(id2)])
    return f'dm_{a}_{b}'


def group_room_name(group_id):
    return f'group_{int(group_id)}'


def _send(room, event):
    layer = get_channel_layer()
    if layer is None:
        return
    try:
        async_to_sync(layer.group_send)(room, event)
    except Exception:
        # Real-time delivery is best-effort; the message is already safely in the database.
        logger.warning('Could not push event to %s', room, exc_info=True)


def message_event(msg, sender):
    """Serialise a Message/GroupMessage into the `chat_message` consumer event."""
    return {
        'type':        'chat_message',
        'id':          msg.id,
        'body':        msg.body,
        'sender_id':   sender.pk,
        'sender_name': f'@{sender.username}',
        'timestamp':   msg.timestamp.isoformat(),
        'media_url':   msg.media.url if msg.media else '',
        'media_type':  msg.media_type or '',
        'file_name':   msg.media_filename if msg.media else '',
    }


def push_dm(msg):
    _send(dm_room_name(msg.sender_id, msg.receiver_id), message_event(msg, msg.sender))


def push_group_message(msg):
    _send(group_room_name(msg.group_id), message_event(msg, msg.sender))


def remove_user_from_group_room(group_id, user_id):
    """Close that user's open sockets for the group (membership was revoked)."""
    _send(group_room_name(group_id), {'type': 'member_removed', 'user_id': int(user_id)})


def announce_member_event(group_id, user, action):
    _send(group_room_name(group_id), {
        'type': 'member_event', 'user_id': user.pk,
        'name': f'@{user.username}', 'action': action,
    })
