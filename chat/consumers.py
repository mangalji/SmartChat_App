import json
import logging
import time
from collections import deque

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.utils import timezone

from chat.realtime import dm_room_name, group_room_name

logger = logging.getLogger(__name__)
User = get_user_model()

# Maximum characters per chat message (prevents DB flooding)
MAX_MSG_LENGTH = 5000
# Per-connection flood control: at most RATE_LIMIT_COUNT frames per RATE_LIMIT_WINDOW seconds
RATE_LIMIT_COUNT = 30
RATE_LIMIT_WINDOW = 10.0

# WebSocket close codes (4000-4999 are application defined)
CLOSE_UNAUTHENTICATED = 4401
CLOSE_FORBIDDEN = 4403


class _FloodGuard:
    def __init__(self, count=RATE_LIMIT_COUNT, window=RATE_LIMIT_WINDOW):
        self.count, self.window, self.hits = count, window, deque()

    def allow(self):
        now = time.monotonic()
        while self.hits and now - self.hits[0] > self.window:
            self.hits.popleft()
        if len(self.hits) >= self.count:
            return False
        self.hits.append(now)
        return True


def _parse_frame(text_data):
    """Return the decoded JSON object of a frame, or None if it is malformed."""
    try:
        data = json.loads(text_data)
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _clean_body(data):
    body = data.get('body', '')
    return body.strip()[:MAX_MSG_LENGTH] if isinstance(body, str) else ''


def _message_payload(event):
    return {
        'type':        'message',
        'id':          event['id'],
        'body':        event.get('body', ''),
        'sender_id':   event['sender_id'],
        'sender_name': event['sender_name'],
        'timestamp':   event['timestamp'],
        'media_url':   event.get('media_url', ''),
        'media_type':  event.get('media_type', ''),
        'file_name':   event.get('file_name', ''),
    }


# ══════════════════════════════════════════════
#  1-on-1 Direct Message Consumer
# ══════════════════════════════════════════════
class DirectMessageConsumer(AsyncWebsocketConsumer):

    async def connect(self):
        self.room = None
        self.flood = _FloodGuard()
        self.me = self.scope['user']
        if not self.me.is_authenticated:
            await self.close(code=CLOSE_UNAUTHENTICATED)
            return

        self.other_id = int(self.scope['url_route']['kwargs']['user_id'])
        if self.other_id == self.me.pk or not await self._other_user_ok():
            await self.close(code=CLOSE_FORBIDDEN)
            return

        self.room = dm_room_name(self.me.pk, self.other_id)
        await self.channel_layer.group_add(self.room, self.channel_name)
        await self.accept()

        # Presence: tell the other side we are here and ask them to answer (so we learn if they are)
        await self.channel_layer.group_send(self.room, {
            'type': 'user_status', 'user_id': self.me.pk, 'status': 'online', 'ask': True,
        })

    async def disconnect(self, code):
        if not self.room:                 # connection was rejected before joining the room
            return
        await self.channel_layer.group_send(self.room, {
            'type': 'user_status', 'user_id': self.me.pk, 'status': 'offline',
        })
        await self.channel_layer.group_discard(self.room, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        data = _parse_frame(text_data)
        if data is None or not self.flood.allow():
            return
        msg_type = data.get('type', 'message')

        if msg_type == 'message':
            body = _clean_body(data)
            if not body:
                return
            msg = await self.save_message(body)
            if msg is None:
                return
            await self.channel_layer.group_send(self.room, {
                'type':        'chat_message',
                'id':          msg.id,
                'body':        body,
                'sender_id':   self.me.pk,
                'sender_name': f'@{self.me.username}',
                'timestamp':   msg.timestamp.isoformat(),
                'media_url':   '',
                'media_type':  '',
                'file_name':   '',
            })

        elif msg_type == 'typing':
            await self.channel_layer.group_send(self.room, {
                'type':      'typing_indicator',
                'user_id':   self.me.pk,
                'is_typing': data.get('is_typing') is True,
            })
        # Anything else (including the old client-supplied "media_notify") is ignored:
        # attachments are announced by the server itself once the upload has been validated.

    # ── group_send handlers ──
    async def chat_message(self, event):
        await self.send(text_data=json.dumps(_message_payload(event)))
        if event['sender_id'] != self.me.pk:
            # The other person has this room open -> it is read.
            await self.mark_read(event['id'])

    async def user_status(self, event):
        if event['user_id'] == self.me.pk:
            return
        await self.send(text_data=json.dumps({
            'type': 'status', 'user_id': event['user_id'], 'status': event['status'],
        }))
        if event.get('ask') and event['status'] == 'online':
            await self.channel_layer.group_send(self.room, {
                'type': 'user_status', 'user_id': self.me.pk, 'status': 'online',
            })

    async def typing_indicator(self, event):
        if event['user_id'] != self.me.pk:
            await self.send(text_data=json.dumps({
                'type': 'typing', 'user_id': event['user_id'], 'is_typing': event['is_typing'],
            }))

    # ── database helpers ──
    @database_sync_to_async
    def _other_user_ok(self):
        return User.objects.filter(pk=self.other_id, is_active=True).exists()

    @database_sync_to_async
    def save_message(self, body):
        from .models import Message
        try:
            return Message.objects.create(
                sender=self.me, receiver_id=self.other_id, body=body, timestamp=timezone.now())
        except IntegrityError:            # receiver was deleted meanwhile
            return None

    @database_sync_to_async
    def mark_read(self, message_id):
        from .models import Message
        Message.objects.filter(pk=message_id, receiver=self.me, is_read=False).update(is_read=True)


# ══════════════════════════════════════════════
#  Group Chat Consumer
# ══════════════════════════════════════════════
class GroupChatConsumer(AsyncWebsocketConsumer):

    async def connect(self):
        self.room = None
        self.flood = _FloodGuard()
        self.me = self.scope['user']
        if not self.me.is_authenticated:
            await self.close(code=CLOSE_UNAUTHENTICATED)
            return

        self.group_id = int(self.scope['url_route']['kwargs']['group_id'])
        if not await self.check_membership():
            await self.close(code=CLOSE_FORBIDDEN)
            return

        self.room = group_room_name(self.group_id)
        await self.channel_layer.group_add(self.room, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if self.room:
            await self.channel_layer.group_discard(self.room, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        data = _parse_frame(text_data)
        if data is None or not self.flood.allow():
            return
        msg_type = data.get('type', 'message')

        if msg_type == 'message':
            body = _clean_body(data)
            if not body:
                return
            # Membership is re-checked on every message: it may have been revoked after connecting.
            msg = await self.save_group_message(body)
            if msg is None:
                await self.close(code=CLOSE_FORBIDDEN)
                return
            await self.channel_layer.group_send(self.room, {
                'type':        'chat_message',
                'id':          msg.id,
                'body':        body,
                'sender_id':   self.me.pk,
                'sender_name': f'@{self.me.username}',
                'timestamp':   msg.timestamp.isoformat(),
                'media_url':   '',
                'media_type':  '',
                'file_name':   '',
            })

        elif msg_type == 'typing':
            await self.channel_layer.group_send(self.room, {
                'type':      'typing_indicator',
                'user_id':   self.me.pk,
                'name':      f'@{self.me.username}',
                'is_typing': data.get('is_typing') is True,
            })

    # ── group_send handlers ──
    async def chat_message(self, event):
        await self.send(text_data=json.dumps(_message_payload(event)))

    async def member_event(self, event):
        await self.send(text_data=json.dumps({
            'type': 'member_event', 'name': event['name'], 'action': event['action'],
        }))

    async def member_removed(self, event):
        """Sent by the remove/leave views: drop the revoked member's live connection."""
        if event['user_id'] == self.me.pk:
            await self.close(code=CLOSE_FORBIDDEN)

    async def typing_indicator(self, event):
        if event['user_id'] != self.me.pk:
            await self.send(text_data=json.dumps({
                'type': 'typing', 'name': event['name'], 'is_typing': event['is_typing'],
            }))

    # ── database helpers ──
    @database_sync_to_async
    def check_membership(self):
        from .models import GroupMember
        return GroupMember.objects.filter(group_id=self.group_id, user=self.me).exists()

    @database_sync_to_async
    def save_group_message(self, body):
        from .models import GroupMember, GroupMessage
        if not GroupMember.objects.filter(group_id=self.group_id, user=self.me).exists():
            return None
        try:
            return GroupMessage.objects.create(
                group_id=self.group_id, sender=self.me, body=body, timestamp=timezone.now())
        except IntegrityError:            # group was deleted meanwhile
            return None
