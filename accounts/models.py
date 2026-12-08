import re

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone
from django.db.models.functions import Lower


class UserManager(BaseUserManager):
    def _unique_username(self, email):
        """Derive a unique, valid username (a-z0-9_, 3-30 chars) from an email address."""
        base = re.sub(r'[^a-z0-9_]', '_', email.split('@')[0].lower()).strip('_')[:24] or 'user'
        base = base.ljust(3, '0')
        candidate, n = base, 0
        while self.model.objects.filter(username=candidate).exists():
            n += 1
            candidate = f'{base}{n}'
        return candidate

    def create_user(self, email, username=None, password=None, **extra):
        if not email:
            raise ValueError('Email is required')
        email = self.normalize_email(email).lower()
        username = (username or self._unique_username(email)).lower()
        user = self.model(email=email, username=username, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, username=None, password=None, **extra):
        extra.setdefault('is_staff', True)
        extra.setdefault('is_superuser', True)
        extra.setdefault('is_verified', True)
        return self.create_user(email, username, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    email       = models.EmailField(unique=True)
    username    = models.CharField(max_length=50, unique=True, db_index=True)
    full_name   = models.CharField(max_length=150)
    phone       = models.CharField(max_length=20, blank=True)
    avatar      = models.ImageField(upload_to='avatars/', blank=True, null=True)
    is_verified = models.BooleanField(default=False)
    is_active   = models.BooleanField(default=True)
    is_staff    = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    USERNAME_FIELD  = 'email'
    REQUIRED_FIELDS = ['username', 'full_name']
    objects = UserManager()

    def __str__(self):
        return self.username or self.email

    class Meta:
        verbose_name = 'User'
        verbose_name_plural = 'Users'
        constraints = [
        models.UniqueConstraint(Lower('email'), name='uniq_user_email_ci'),
        models.UniqueConstraint(Lower('username'), name='uniq_user_username_ci'),
    ]


class OTP(models.Model):
    PURPOSE_CHOICES = [('signup', 'Signup'), ('login', 'Login')]
    user       = models.ForeignKey(User, on_delete=models.CASCADE, related_name='otps')
    code       = models.CharField(max_length=6)
    purpose    = models.CharField(max_length=10, choices=PURPOSE_CHOICES)
    is_used    = models.BooleanField(default=False)
    attempts   = models.PositiveSmallIntegerField(default=0)   # wrong guesses against THIS code
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.user.email} — {self.purpose}'

    class Meta:
        verbose_name = 'OTP'
        verbose_name_plural = 'OTPs'
        ordering = ['-created_at']
