from django.contrib import admin
from django.urls import path, re_path, include
from django.conf import settings
from django.conf.urls.static import static

from chat import views as chat_views
from smartchat import views as site_views

urlpatterns = [
    path('admin/',      admin.site.urls),
    path('',            site_views.landing, name='home'),
    path('accounts/',   include('accounts.urls',   namespace='accounts')),
    path('chat/',       include('chat.urls',        namespace='chat')),
    path('scheduler/',  include('scheduler.urls',   namespace='scheduler')),
    path('ai/',         include('ai_assist.urls',   namespace='ai_assist')),

    # Private chat attachments are NEVER served as plain static files: every request is
    # authorised against the conversation / group it belongs to.
    re_path(r'^media/(?P<path>(?:chat_media|group_media)/.+)$',
            chat_views.protected_media, name='protected_media'),
]

if settings.DEBUG:
    # Remaining public media (avatars) in development only.
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
