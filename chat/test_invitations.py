from django.test import TestCase, RequestFactory
from django.http import Http404
from chat.views import respond_invitation, add_member
from django.contrib.auth import get_user_model
from django.urls import reverse
from chat.models import ChatGroup, GroupMember, GroupInvitation


class InvitationTests(TestCase):
    def setUp(self):
        self.a = get_user_model().objects.create_user('a@example.com', username='alice')
        self.b = get_user_model().objects.create_user('b@example.com', username='bob')
        self.g = ChatGroup.objects.create(name='Group', created_by=self.a)
        GroupMember.objects.create(group=self.g, user=self.a, role='member')

    def test_member_invites_and_only_recipient_accepts(self):
        self.client.force_login(self.a)
        url = reverse('chat:add_member', args=[self.g.pk])
        self.client.post(url, {'username': 'BOB'})
        self.client.post(url, {'username': 'bob'})
        self.assertEqual(GroupInvitation.objects.count(), 1)
        self.assertFalse(GroupMember.objects.filter(user=self.b).exists())
        invitation = GroupInvitation.objects.get()
        respond = reverse('chat:respond_invitation', args=[invitation.pk])
        request = RequestFactory().post(respond, {'action': 'accept'})
        request.user = self.a
        with self.assertRaises(Http404):
            respond_invitation(request, invitation.pk)
        self.client.force_login(self.b)
        self.assertEqual(self.client.get(respond).status_code, 405)
        self.client.post(respond, {'action': 'accept'})
        self.assertTrue(GroupMember.objects.filter(group=self.g, user=self.b).exists())
        self.assertFalse(GroupInvitation.objects.exists())

    def test_outsider_cannot_invite_and_decline_does_not_join(self):
        self.client.force_login(self.b)
        request = RequestFactory().post('/', {'username': 'alice'})
        request.user = self.b
        with self.assertRaises(Http404):
            add_member(request, self.g.pk)
        invitation = GroupInvitation.objects.create(group=self.g, sender=self.a, recipient=self.b)
        self.client.post(reverse('chat:respond_invitation', args=[invitation.pk]), {'action': 'decline'})
        self.assertFalse(GroupMember.objects.filter(user=self.b).exists())
        self.assertFalse(GroupInvitation.objects.exists())
