"""Regression tests for the bugs found in the full audit (each test names the bug it guards)."""
import io
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from chat.models import ChatGroup, GroupInvitation, GroupMember, GroupMessage, Message
from scheduler.models import ScheduledMessage
from scheduler.tasks import send_scheduled_messages

User = get_user_model()


def mk(name):
    return User.objects.create_user(
        email=f'{name}@x.com', username=name, password='Pass123!', full_name=name.title() + ' User',
        is_verified=True)


def png():
    buf = io.BytesIO()
    Image.new('RGB', (10, 10), 'red').save(buf, 'PNG')
    return buf.getvalue()


class ViewRegressionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.a, self.b, self.c = mk('alice'), mk('bob'), mk('carol')
        self.client = Client()
        self.client.force_login(self.a)
        Message.objects.create(sender=self.a, receiver=self.b, body='hi')
        Message.objects.create(sender=self.b, receiver=self.a, body='yo')

    # select_related('avatar') raised FieldError -> chat home / every room crashed once a chat existed
    def test_pages_render_when_conversations_exist(self):
        g = ChatGroup.objects.create(name='g', created_by=self.a)
        GroupMember.objects.create(group=g, user=self.a, role='admin')
        for url in (reverse('chat:index'), reverse('chat:group_list'),
                    reverse('chat:dm_room', args=[self.b.pk]),
                    reverse('chat:group_room', args=[g.pk]),
                    reverse('chat:media_gallery', args=[self.b.pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_unread_badge_and_mark_read(self):
        Message.objects.create(sender=self.b, receiver=self.a, body='third')
        r = self.client.get(reverse('chat:index'))
        self.assertEqual(r.context['conversations'][0]['unread'], 2)
        self.client.get(reverse('chat:dm_room', args=[self.b.pk]))
        self.assertFalse(Message.objects.filter(receiver=self.a, is_read=False).exists())

    # templates expected all_users / non_members that no view supplied -> group member UI was dead
    def test_group_member_pickers_are_populated_from_known_contacts(self):
        self.assertEqual(list(self.client.get(reverse('chat:create_group')).context['all_users']), [self.b])
        g = ChatGroup.objects.create(name='g', created_by=self.a)
        GroupMember.objects.create(group=g, user=self.a, role='admin')
        r = self.client.get(reverse('chat:group_room', args=[g.pk]))
        self.assertEqual(r.context['non_members'], [self.b])

    def test_add_member_only_known_contacts_and_bad_ids_do_not_crash(self):
        g = ChatGroup.objects.create(name='g', created_by=self.a)
        GroupMember.objects.create(group=g, user=self.a, role='admin')
        url = reverse('chat:add_member', args=[g.pk])
        self.client.post(url, {'username': ''})                      # malformed input: no 500
        self.client.post(url, {'username': self.c.username})         # stranger: refused
        self.assertFalse(GroupMember.objects.filter(group=g, user=self.c).exists())
        self.client.post(url, {'username': self.b.username})
        # Adding members now uses an explicit invitation; recipients accept it themselves.
        self.assertTrue(GroupInvitation.objects.filter(group=g, recipient=self.b, sender=self.a).exists())

    def test_create_group_name_too_long_is_rejected_not_500(self):
        r = self.client.post(reverse('chat:create_group'), {'name': 'x' * 151})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(ChatGroup.objects.count(), 0)

    # ---- scheduling ----
    def _sched(self, **kw):
        return self.client.post(reverse('chat:schedule_message'), json.dumps(kw), content_type='application/json')

    def test_schedule_accepts_browser_iso_utc_and_naive_local(self):
        future = timezone.now() + timedelta(hours=2)
        self.assertEqual(self._sched(body='x', scheduled_time=future.isoformat(), user_id=self.b.pk).status_code, 200)
        naive = (timezone.localtime() + timedelta(hours=3)).replace(tzinfo=None).isoformat(timespec='minutes')
        # used to be a 500 ("can't compare offset-naive and offset-aware datetimes")
        self.assertEqual(self._sched(body='x', scheduled_time=naive, user_id=self.b.pk).status_code, 200)

    def test_schedule_validation(self):
        future = (timezone.now() + timedelta(hours=1)).isoformat()
        past = (timezone.now() - timedelta(hours=1)).isoformat()
        self.assertEqual(self._sched(body='x', scheduled_time=past, user_id=self.b.pk).status_code, 400)
        self.assertEqual(self._sched(body='x', scheduled_time='garbage', user_id=self.b.pk).status_code, 400)
        self.assertEqual(self._sched(body='x', scheduled_time=future).status_code, 400)           # no target
        self.assertEqual(self._sched(body='x', scheduled_time=future, user_id=self.b.pk, group_id=1).status_code, 400)
        self.assertEqual(self._sched(body=['x'], scheduled_time=future, user_id=self.b.pk).status_code, 400)
        self.assertEqual(self._sched(body='x' * 5001, scheduled_time=future, user_id=self.b.pk).status_code, 400)
        self.assertEqual(self._sched(body='x', scheduled_time=future, user_id=self.a.pk).status_code, 404)  # self

    def test_cannot_schedule_into_group_you_are_not_in(self):
        g = ChatGroup.objects.create(name='private', created_by=self.b)
        GroupMember.objects.create(group=g, user=self.b, role='admin')
        future = (timezone.now() + timedelta(hours=1)).isoformat()
        self.assertEqual(self._sched(body='x', scheduled_time=future, group_id=g.pk).status_code, 403)

    # ---- attachments ----
    def _upload(self, client, **extra):
        return client.post(reverse('chat:upload_media'),
                           {'file': SimpleUploadedFile('p.png', png(), content_type='image/png'), **extra})

    def test_attachments_are_private_to_conversation_members(self):
        data = self._upload(self.client, user_id=self.b.pk).json()
        self.assertTrue(data['media_url'].startswith('/media/chat_media/'))
        self.assertEqual(data['file_name'].split('.')[-1], 'png')

        self.assertEqual(self.client.get(data['media_url']).status_code, 200)            # sender
        other = Client(); other.force_login(self.b)
        self.assertEqual(other.get(data['media_url']).status_code, 200)                  # receiver
        stranger = Client(); stranger.force_login(self.c)
        self.assertEqual(stranger.get(data['media_url']).status_code, 404)               # anyone else
        self.assertEqual(Client().get(data['media_url']).status_code, 302)               # anonymous -> login

    def test_group_attachments_need_membership_and_files_are_downloads(self):
        g = ChatGroup.objects.create(name='g', created_by=self.a)
        GroupMember.objects.create(group=g, user=self.a, role='admin')
        r = self.client.post(reverse('chat:upload_media'), {
            'group_id': g.pk,
            'file': SimpleUploadedFile('n.txt', b'<script>alert(1)</script>', content_type='text/plain')})
        url = r.json()['media_url']
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp['Content-Disposition'].startswith('attachment'))
        self.assertEqual(resp['X-Content-Type-Options'], 'nosniff')
        stranger = Client(); stranger.force_login(self.c)
        self.assertEqual(stranger.get(url).status_code, 404)

    def test_windows_zip_content_type_accepted_and_self_upload_refused(self):
        r = self.client.post(reverse('chat:upload_media'), {
            'user_id': self.b.pk,
            'file': SimpleUploadedFile('a.zip', b'PK\x03\x04', content_type='application/x-zip-compressed')})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self._upload(self.client, user_id=self.a.pk).status_code, 400)

    # ---- AI endpoints ----
    def test_ai_chat_rejects_malformed_payloads_without_500(self):
        url = reverse('ai_assist:chat')
        post = lambda body: self.client.post(url, body, content_type='application/json')  # noqa: E731
        self.assertEqual(post('[]').status_code, 400)
        self.assertEqual(post('{"message": 5}').status_code, 400)
        self.assertEqual(post(json.dumps({'message': 'x' * 4001})).status_code, 400)
        # history items that are not dicts used to raise AttributeError
        r = post(json.dumps({'message': 'hello', 'history': ['x', 5, None, {'role': 'user', 'text': 3}]}))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['reply'])                       # never an empty reply

    def test_ai_endpoints_are_rate_limited(self):
        url = reverse('ai_assist:chat')
        with override_settings(AI_RATE_LIMIT=2):
            codes = [self.client.post(url, json.dumps({'message': 'hi'}), content_type='application/json').status_code
                     for _ in range(4)]
        self.assertEqual(codes, [200, 200, 429, 429])

    def test_ai_suggest_validates_input(self):
        url = reverse('chat:ai_suggest')
        self.assertEqual(self.client.post(url, '[]', content_type='application/json').status_code, 400)
        r = self.client.post(url, json.dumps({'context': 5, 'other_name': ['x']}), content_type='application/json')
        self.assertEqual(r.status_code, 200)

    def test_search_requires_two_characters(self):
        self.assertEqual(self.client.get(reverse('chat:search_users'), {'q': 'b'}).json()['results'], [])
        self.assertEqual(len(self.client.get(reverse('chat:search_users'), {'q': 'bo'}).json()['results']), 1)


class SchedulerRegressionTests(TestCase):
    def setUp(self):
        self.a, self.b = mk('alice'), mk('bob')

    def _due(self, **kw):
        return ScheduledMessage.objects.create(
            sender=self.a, body='later', scheduled_time=timezone.now() - timedelta(seconds=5), **kw)

    def test_delivered_exactly_once_even_if_runner_fires_twice(self):
        self._due(receiver=self.b)
        send_scheduled_messages()
        send_scheduled_messages()             # a second instance / overlapping run
        self.assertEqual(Message.objects.filter(body='later').count(), 1)

    def test_dropped_when_sender_left_group(self):
        g = ChatGroup.objects.create(name='g', created_by=self.b)
        GroupMember.objects.create(group=g, user=self.b, role='admin')       # alice is NOT a member
        sm = self._due(group=g)
        send_scheduled_messages()
        self.assertFalse(GroupMessage.objects.exists())
        sm.refresh_from_db()
        self.assertTrue(sm.is_sent)           # consumed, not retried forever

    def test_group_message_delivered_for_member(self):
        g = ChatGroup.objects.create(name='g', created_by=self.a)
        GroupMember.objects.create(group=g, user=self.a, role='admin')
        self._due(group=g)
        send_scheduled_messages()
        self.assertEqual(GroupMessage.objects.filter(group=g, body='later').count(), 1)
