"""Real WebSocket tests (Channels communicator)."""
import json

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase

from chat import consumers, realtime
from chat.models import ChatGroup, GroupMember, GroupMessage, Message
from chat.routing import websocket_urlpatterns

User = get_user_model()
APP = URLRouter(websocket_urlpatterns)


def mk(name):
    return User.objects.create_user(email=f'{name}@x.com', username=name, password='Pass123!',
                                    full_name=name.title(), is_verified=True)


async def connect(path, user=None):
    comm = WebsocketCommunicator(APP, path)
    comm.scope['user'] = user or __import__('django.contrib.auth.models', fromlist=['AnonymousUser']).AnonymousUser()
    ok, code = await comm.connect()
    return comm, ok, code


class DMConsumerTests(TransactionTestCase):
    def setUp(self):
        self.a, self.b = mk('alice'), mk('bob')

    async def test_anonymous_rejected(self):
        _, ok, code = await connect(f'/ws/dm/{self.b.pk}/')
        self.assertFalse(ok)

    async def test_self_and_unknown_user_rejected_and_disconnect_does_not_crash(self):
        # used to raise AttributeError in disconnect() (self.room never set)
        for target in (self.a.pk, 999999):
            comm, ok, code = await connect(f'/ws/dm/{target}/', self.a)
            self.assertFalse(ok)
            await comm.disconnect()

    async def test_message_roundtrip_and_persisted_and_marked_read(self):
        ca, ok, _ = await connect(f'/ws/dm/{self.b.pk}/', self.a)
        cb, ok2, _ = await connect(f'/ws/dm/{self.a.pk}/', self.b)
        self.assertTrue(ok and ok2)
        await ca.send_to(text_data=json.dumps({'type': 'message', 'body': '  hello  '}))
        seen = []
        for comm in (cb,):
            while True:
                m = json.loads(await comm.receive_from())
                if m['type'] == 'message':
                    seen.append(m); break
        self.assertEqual(seen[0]['body'], 'hello')
        self.assertEqual(seen[0]['sender_id'], self.a.pk)
        msg = await database_sync_to_async(Message.objects.get)(body='hello')
        await ca.disconnect(); await cb.disconnect()
        # receiver had the room open -> already read
        self.assertTrue(await database_sync_to_async(lambda: Message.objects.get(pk=msg.pk).is_read)())

    async def test_garbage_frames_are_ignored_and_connection_survives(self):
        ca, ok, _ = await connect(f'/ws/dm/{self.b.pk}/', self.a)
        for frame in ('not json', '[]', '"str"', '{"type":"message","body":123}',
                      '{"type":"message","body":["x"]}', '{"type":"typing","is_typing":"yes"}', '{"type":5}'):
            await ca.send_to(text_data=frame)
        await ca.send_to(text_data=json.dumps({'type': 'message', 'body': 'still alive'}))
        while True:
            m = json.loads(await ca.receive_from())
            if m['type'] == 'message':
                break
        self.assertEqual(m['body'], 'still alive')
        await ca.disconnect()

    async def test_spoofed_media_notify_is_ignored(self):
        ca, _, _ = await connect(f'/ws/dm/{self.b.pk}/', self.a)
        cb, _, _ = await connect(f'/ws/dm/{self.a.pk}/', self.b)
        await ca.send_to(text_data=json.dumps({
            'type': 'media_notify', 'id': 1, 'media_url': 'javascript:alert(1)', 'media_type': 'image'}))
        await ca.send_to(text_data=json.dumps({'type': 'message', 'body': 'marker'}))
        while True:
            m = json.loads(await cb.receive_from())
            if m['type'] == 'message':
                break
        self.assertEqual(m['body'], 'marker')          # the spoofed frame produced nothing before it
        self.assertEqual(m['media_url'], '')
        await ca.disconnect(); await cb.disconnect()

    async def test_oversized_body_truncated_and_flood_limited(self):
        ca, _, _ = await connect(f'/ws/dm/{self.b.pk}/', self.a)
        await ca.send_to(text_data=json.dumps({'type': 'message', 'body': 'x' * 9000}))
        while json.loads(await ca.receive_from())['type'] != 'message':
            pass
        self.assertEqual(len(await database_sync_to_async(lambda: Message.objects.get().body)()), consumers.MAX_MSG_LENGTH)
        for i in range(consumers.RATE_LIMIT_COUNT + 20):
            await ca.send_to(text_data=json.dumps({'type': 'message', 'body': f'spam{i}'}))
        await ca.disconnect()
        saved = await database_sync_to_async(Message.objects.count)()
        self.assertLessEqual(saved, consumers.RATE_LIMIT_COUNT)


class GroupConsumerTests(TransactionTestCase):
    def setUp(self):
        self.a, self.b, self.c = mk('alice'), mk('bob'), mk('carol')
        self.g = ChatGroup.objects.create(name='g', created_by=self.a)
        GroupMember.objects.create(group=self.g, user=self.a, role='admin')
        GroupMember.objects.create(group=self.g, user=self.b, role='member')

    async def test_non_member_rejected(self):
        _, ok, _ = await connect(f'/ws/group/{self.g.pk}/', self.c)
        self.assertFalse(ok)

    async def test_removed_member_is_disconnected_and_cannot_post(self):
        cb, ok, _ = await connect(f'/ws/group/{self.g.pk}/', self.b)
        self.assertTrue(ok)
        await database_sync_to_async(GroupMember.objects.filter(group=self.g, user=self.b).delete)()
        # what the remove_member view does:
        await database_sync_to_async(realtime.remove_user_from_group_room)(self.g.pk, self.b.pk)
        out = await cb.receive_output()
        self.assertEqual(out['type'], 'websocket.close')
        self.assertEqual(out['code'], consumers.CLOSE_FORBIDDEN)

    async def test_membership_rechecked_on_each_message(self):
        cb, _, _ = await connect(f'/ws/group/{self.g.pk}/', self.b)
        await database_sync_to_async(GroupMember.objects.filter(group=self.g, user=self.b).delete)()
        await cb.send_to(text_data=json.dumps({'type': 'message', 'body': 'sneaky'}))
        out = await cb.receive_output()
        self.assertEqual(out['type'], 'websocket.close')
        self.assertFalse(await database_sync_to_async(GroupMessage.objects.exists)())
