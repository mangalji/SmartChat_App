"""Regression tests for the account/OTP bugs found in the audit."""
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import OTP
from accounts.utils import create_otp, verify_otp

User = get_user_model()


@override_settings(OTP_EMAIL_ASYNC=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AccountRegressionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(email='u@x.com', username='uuu', password='Pass123!',
                                             full_name='U Ser', is_verified=True)

    def _login(self, email='u@x.com', pw='Pass123!', client=None):
        return (client or Client()).post(reverse('accounts:login'), {'email': email, 'password': pw})

    def test_inactive_user_cannot_log_in(self):
        self.user.is_active = False
        self.user.save()
        self.assertEqual(OTP.objects.count(), 0)
        self._login()
        self.assertEqual(OTP.objects.count(), 0)          # no OTP is even sent

    def test_login_email_is_case_insensitive(self):
        self.assertEqual(self._login(email='U@X.com').status_code, 302)

    def test_wrong_guesses_are_counted_on_the_otp_not_the_session(self):
        otp = create_otp(self.user, 'login')
        wrong = '000000' if otp.code != '000000' else '111111'
        for i in range(5):
            ok, _ = verify_otp(self.user, wrong, 'login')
            self.assertFalse(ok)
        # Even the CORRECT code is now dead: new session / cleared cookies cannot reset this.
        ok, msg = verify_otp(self.user, otp.code, 'login')
        self.assertFalse(ok)

    def test_otp_cannot_be_used_twice(self):
        otp = create_otp(self.user, 'login')
        self.assertTrue(verify_otp(self.user, otp.code, 'login')[0])
        self.assertFalse(verify_otp(self.user, otp.code, 'login')[0])

    @override_settings(LOGIN_RATE_LIMIT=3)
    def test_login_is_rate_limited(self):
        codes = [self._login(pw='wrong').status_code for _ in range(5)]
        self.assertEqual(codes[-1], 429)

    def test_abandoned_signup_does_not_block_the_real_owner(self):
        data = {'full_name': 'Real Person', 'username': 'realp', 'email': 'real@x.com',
                'password': 'Test@1234', 'confirm_password': 'Test@1234'}
        Client().post(reverse('accounts:signup'), data)                 # attacker / abandoned attempt
        r = Client().post(reverse('accounts:signup'), {**data, 'full_name': 'Real Owner'})
        self.assertEqual(r.status_code, 302)                            # used to be "already taken" forever
        self.assertEqual(User.objects.get(email='real@x.com').full_name, 'Real Owner')

    def test_verified_email_and_username_stay_protected(self):
        r = Client().post(reverse('accounts:signup'), {
            'full_name': 'Dup', 'username': 'uuu', 'email': 'u@x.com',
            'password': 'Test@1234', 'confirm_password': 'Test@1234'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(User.objects.filter(email='u@x.com').count(), 1)

    def test_otp_codes_not_listed_in_admin(self):
        from django.contrib import admin
        from accounts.admin import OTPAdmin
        self.assertNotIn('code', OTPAdmin.list_display)
