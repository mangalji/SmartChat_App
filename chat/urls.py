from django.urls import path
from . import views

app_name = 'chat'

urlpatterns = [
    path('invitations/', views.invitations, name='invitations'),
    path('invitations/<int:invitation_id>/respond/', views.respond_invitation, name='respond_invitation'),
    path('',                                        views.index,               name='index'),
    path('dm/<int:user_id>/',                       views.dm_room,             name='dm_room'),
    path('dm/<int:user_id>/media/',                 views.media_gallery,       name='media_gallery'),
    path('groups/',                                 views.group_list,          name='group_list'),
    path('groups/create/',                          views.create_group,        name='create_group'),
    path('groups/<int:group_id>/',                  views.group_room,          name='group_room'),
    path('groups/<int:group_id>/add/',              views.add_member,          name='add_member'),
    path('groups/<int:group_id>/remove/',           views.remove_member,       name='remove_member'),
    path('groups/<int:group_id>/leave/',            views.leave_group,         name='leave_group'),
    path('groups/<int:group_id>/media/',            views.group_media_gallery, name='group_media_gallery'),
    path('upload/',                                 views.upload_media,        name='upload_media'),
    path('ai-suggest/',                             views.ai_suggest,          name='ai_suggest'),
    path('search-users/',                           views.search_users,        name='search_users'),
    path('schedule/',                               views.schedule_message,    name='schedule_message'),
    path('scheduled-list/',                         views.list_scheduled_messages, name='list_scheduled'),
    path('scheduled-cancel/<int:msg_id>/',           views.cancel_scheduled_message, name='cancel_scheduled'),
]
