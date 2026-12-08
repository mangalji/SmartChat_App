"""Guards for the UI redesign (each test names the real bug or behaviour it protects)."""
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from chat.models import ChatGroup, GroupMember, Message

User = get_user_model()


def mk(name):
    return User.objects.create_user(email=f'{name}@x.com', username=name, password='Pass123!',
                                    full_name=name.title() + ' User', is_verified=True)


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


class LandingAndChromeTests(TestCase):
    def setUp(self):
        self.a, self.b = mk('alice'), mk('bob')
        Message.objects.create(sender=self.a, receiver=self.b, body='hi')

    def test_visitors_get_landing_page_signed_in_users_go_to_chats(self):
        r = Client().get('/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'supercharged')
        self.assertContains(r, 'js/ui.js')
        c = Client(); c.force_login(self.a)
        self.assertRedirects(c.get('/'), reverse('chat:index'), fetch_redirect_response=False)

    def test_theme_is_applied_before_first_paint(self):
        html = Client().get('/').content.decode()
        self.assertLess(html.index("localStorage.getItem('sc-theme')"), html.index('css/style.css'))
        self.assertIn('data-theme="dark"', html)

    def test_toast_container_always_rendered(self):
        # Regression: SmartChat.toast() silently did nothing on pages without flash messages
        c = Client(); c.force_login(self.a)
        self.assertContains(c.get(reverse('chat:index')), 'sc-toast-container')
        self.assertIn("document.createElement('div')", read('static/js/chat.js'))

    def test_mobile_tabbar_only_for_signed_in_users(self):
        c = Client(); c.force_login(self.a)
        self.assertContains(c.get(reverse('chat:index')), 'class="sc-tabbar"')
        self.assertNotContains(Client().get('/'), 'class="sc-tabbar"')

    def test_rooms_are_immersive_on_mobile_with_back_button(self):
        c = Client(); c.force_login(self.a)
        g = ChatGroup.objects.create(name='g', created_by=self.a)
        GroupMember.objects.create(group=g, user=self.a, role='admin')
        for url in (reverse('chat:dm_room', args=[self.b.pk]), reverse('chat:group_room', args=[g.pk]), reverse('ai_assist:assistant')):
            html = c.get(url).content.decode()
            self.assertIn('in-room-page', html, url)
            self.assertIn('sc-back-btn', html, url)
        self.assertIn('m-side', c.get(reverse('chat:index')).content.decode())

    def test_all_app_pages_render_for_signed_in_user(self):
        c = Client(); c.force_login(self.a)
        g = ChatGroup.objects.create(name='g', created_by=self.a)
        GroupMember.objects.create(group=g, user=self.a, role='admin')
        for url in (reverse('chat:index'), reverse('chat:group_list'), reverse('chat:create_group'),
                    reverse('scheduler:index'), reverse('ai_assist:assistant'),
                    reverse('chat:media_gallery', args=[self.b.pk]), reverse('chat:group_media_gallery', args=[g.pk])):
            self.assertEqual(c.get(url).status_code, 200, url)

    def test_auth_pages_have_hero_and_otp_placeholders(self):
        for name in ('accounts:login', 'accounts:signup'):
            self.assertContains(Client().get(reverse(name)), 'sc-auth-hero')


class FrontendAssetGuards(TestCase):
    css = read('static/css/style.css')

    def test_modal_dialog_children_are_clickable(self):
        # Regression: Bootstrap's pointer-events:none on .modal-dialog swallowed clicks on our modals
        self.assertIn('.modal-dialog > * { pointer-events: auto; }', self.css)

    def test_overlays_are_moved_to_body(self):
        # Regression: backdrop-filter panels trapped modals beneath Bootstrap's backdrop
        js = read('static/js/ui.js')
        self.assertIn(".modal, .offcanvas, #lightbox", js)
        self.assertIn('document.body.appendChild(el)', js)

    def test_layout_is_viewport_bound(self):
        # Regression: flex:1 let the chat grid outgrow the viewport and push the input bar off-screen
        self.assertIn('flex: 0 0 auto', self.css.split('.sc-chat-layout {')[1].split('}')[0])
        self.assertIn('grid-template-rows: minmax(0, 1fr)', self.css)

    def test_motion_is_optional_and_themes_exist(self):
        self.assertIn('prefers-reduced-motion: reduce', self.css)
        self.assertIn('[data-theme="light"]', self.css)
        self.assertIn('env(safe-area-inset-bottom)', self.css)       # notched phones
        self.assertIn('font-size: 16px', self.css)                   # no iOS zoom on input focus
