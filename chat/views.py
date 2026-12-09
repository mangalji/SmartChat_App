import json
import logging
import mimetypes
import os
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db.models import Count, OuterRef, Q, Subquery
from django.db import transaction
from chat.models import GroupInvitation
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from accounts.utils import is_rate_limited
from chat import realtime
from chat.models import ChatGroup, GroupCall, GroupMember, GroupMessage, Message

logger = logging.getLogger(__name__)
User = get_user_model()

# ── Upload rules ─────────────────────────────────────────────
ALLOWED_IMAGE_TYPES = {'image/jpeg', 'image/png', 'image/gif', 'image/webp'}
ALLOWED_FILE_TYPES = {
    'application/pdf', 'application/msword',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/zip',
    'application/x-zip-compressed',      # what Chrome/Edge on Windows send for .zip
    'text/plain',
}
ALLOWED_IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.gif', '.webp'}
ALLOWED_FILE_EXTS = {'.pdf', '.doc', '.docx', '.zip', '.txt'}
ALLOWED_IMAGE_FORMATS = {'JPEG', 'PNG', 'GIF', 'WEBP'}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024          # 10 MB
MAX_IMAGE_PIXELS = 50_000_000                # decompression-bomb guard

# ── Misc limits ──────────────────────────────────────────────
HISTORY_LIMIT = 200            # messages rendered when a room opens
MAX_GROUP_NAME = 150
MAX_GROUP_DESC = 1000
MAX_MSG_LENGTH = 5000
MAX_PENDING_SCHEDULED = 100
MAX_SCHEDULE_HORIZON = timedelta(days=365)
AI_CONTEXT_CHARS = 1500


def _json_body(request):
    """Parsed JSON object from the request body, or None if it is not a JSON object."""
    try:
        data = json.loads(request.body or b'{}')
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ══════════════════════════════════════════════
# HOME / DM
# ══════════════════════════════════════════════
@login_required
def index(request):
    me = request.user
    return render(request, 'chat/index.html', {
        'conversations': _build_conversations(me),
        'my_groups':     _my_groups(me),
    })


@login_required
def dm_room(request, user_id):
    me = request.user
    other = get_object_or_404(User, pk=user_id, is_active=True)

    if other == me:
        messages.error(request, "You can't chat with yourself.")
        return redirect('chat:index')

    pair = Q(sender=me, receiver=other) | Q(sender=other, receiver=me)
    history = list(
        Message.objects.filter(pair).select_related('sender')
        .order_by('-timestamp', '-id')[:HISTORY_LIMIT]
    )
    history.reverse()

    Message.objects.filter(sender=other, receiver=me, is_read=False).update(is_read=True)

    return render(request, 'chat/room.html', {
        'room_config':   _room_config(me, is_group=False, target=other),
        'other':         other,
        'history':       history,
        'conversations': _build_conversations(me),
        'my_groups':     _my_groups(me),
        'room_type':     'dm',
    })


# ══════════════════════════════════════════════
# GROUPS
# ══════════════════════════════════════════════
@login_required
def group_list(request):
    me = request.user
    return render(request, 'chat/group_list.html', {
        'my_groups':     _my_groups(me),
        'conversations': _build_conversations(me),
    })


@login_required
def create_group(request):
    me = request.user
    contacts = _known_contacts(me)

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()
        member_ids = {i for i in map(_as_int, request.POST.getlist('members')) if i}

        error = None
        if not name:
            error = 'Group name is required.'
        elif len(name) > MAX_GROUP_NAME:
            error = f'Group name cannot exceed {MAX_GROUP_NAME} characters.'
        elif len(description) > MAX_GROUP_DESC:
            error = f'Description cannot exceed {MAX_GROUP_DESC} characters.'
        if error:
            messages.error(request, error)
            return render(request, 'chat/create_group.html', {'all_users': contacts})

        group = ChatGroup.objects.create(name=name, description=description, created_by=me)
        GroupMember.objects.create(group=group, user=me, role='admin')
        # Only people you already chat with can be added (keeps the user directory private).
        GroupMember.objects.bulk_create([
            GroupMember(group=group, user=u, role='member')
            for u in contacts.filter(pk__in=member_ids)
        ])

        messages.success(request, f'Group "{name}" created!')
        return redirect('chat:group_room', group_id=group.pk)

    return render(request, 'chat/create_group.html', {'all_users': contacts})


@login_required
def group_room(request, group_id):
    me = request.user
    group = get_object_or_404(ChatGroup, pk=group_id)

    membership = GroupMember.objects.filter(group=group, user=me).first()
    if not membership:
        messages.error(request, 'You are not a member of this group.')
        return redirect('chat:group_list')

    history = list(
        GroupMessage.objects.filter(group=group).select_related('sender')
        .order_by('-timestamp', '-id')[:HISTORY_LIMIT]
    )
    history.reverse()
    members = list(GroupMember.objects.filter(group=group).select_related('user'))
    active_call = GroupCall.objects.filter(group=group, ended_at__isnull=True).order_by('-started_at').first()

    non_members = []
    if membership.role == 'admin':
        member_ids = {m.user_id for m in members}
        non_members = [u for u in _known_contacts(me) if u.pk not in member_ids]

    return render(request, 'chat/group_room.html', {
        'room_config':   {**_room_config(me, is_group=True, target=group),
                          'activeCallMode': active_call.mode if active_call else None},
        'group':         group,
        'history':       history,
        'members':       members,
        'non_members':   non_members,
        'membership':    membership,
        'conversations': _build_conversations(me),
        'my_groups':     _my_groups(me),
        'room_type':     'group',
    })


def _admin_group_or_redirect(request, group_id, action):
    group = get_object_or_404(ChatGroup, pk=group_id)
    if not GroupMember.objects.filter(group=group, user=request.user, role='admin').exists():
        messages.error(request, f'Only admins can {action} members.')
        return group, redirect('chat:group_room', group_id=group_id)
    return group, None


@login_required
@require_POST
def add_member(request, group_id):
    group = get_object_or_404(ChatGroup, pk=group_id, members__user=request.user)
    identity = request.POST.get('username', '').strip().lstrip('@')
    # People naturally paste either a username or an email address; accept both.
    u = User.objects.filter(
        Q(username__iexact=identity) | Q(email__iexact=identity), is_active=True).first()
    if not u:
        messages.error(request, 'Username not found.')
    elif GroupMember.objects.filter(group=group, user=u).exists():
        messages.info(request, 'This user is already a member.')
    else:
        _, created = GroupInvitation.objects.get_or_create(
            group=group, recipient=u, defaults={'sender': request.user})
        messages.success(request, 'Invitation sent.' if created else 'An invitation is already pending.')
    return redirect('chat:group_room', group_id=group_id)


@login_required
@require_GET
def invitations(request):
    pending = GroupInvitation.objects.filter(recipient=request.user).select_related('group', 'sender')
    return render(request, 'chat/invitations.html', {'invitations': pending})


@login_required
@require_POST
def respond_invitation(request, invitation_id):
    action = request.POST.get('action')
    if action not in ('accept', 'decline'):
        return HttpResponse('Invalid action', status=400)
    with transaction.atomic():
        invitation = get_object_or_404(
            GroupInvitation.objects.select_for_update(), pk=invitation_id, recipient=request.user)
        group_id = invitation.group_id
        if action == 'accept':
            GroupMember.objects.get_or_create(group_id=group_id, user=request.user, defaults={'role': 'member'})
        invitation.delete()
    if action == 'accept':
        return redirect('chat:group_room', group_id=group_id)
    return redirect('chat:invitations')


@login_required
@require_POST
def remove_member(request, group_id):
    group, denied = _admin_group_or_redirect(request, group_id, 'remove')
    if denied:
        return denied

    uid = _as_int(request.POST.get('user_id'))
    u = User.objects.filter(pk=uid).first() if uid else None
    if not u:
        messages.error(request, 'User not found.')
    elif u == request.user:
        messages.error(request, 'You cannot remove yourself. Use Leave Group.')
    else:
        deleted, _ = GroupMember.objects.filter(group=group, user=u).delete()
        if deleted:
            messages.success(request, f'{u.full_name} removed.')
            realtime.remove_user_from_group_room(group.pk, u.pk)   # drop their live socket now
            realtime.announce_member_event(group.pk, u, 'was removed')
        else:
            messages.info(request, f'{u.full_name} is not a member.')
    return redirect('chat:group_room', group_id=group_id)


@login_required
@require_POST
def leave_group(request, group_id):
    me = request.user
    group = get_object_or_404(ChatGroup, pk=group_id)

    membership = GroupMember.objects.filter(group=group, user=me).first()
    if not membership:
        return redirect('chat:group_list')

    if membership.role == 'admin' and not GroupMember.objects.filter(
            group=group, role='admin').exclude(user=me).exists():
        next_member = (GroupMember.objects.filter(group=group).exclude(user=me)
                       .order_by('joined').first())
        if next_member:
            next_member.role = 'admin'
            next_member.save(update_fields=['role'])
        else:
            group.delete()                      # last person out
            messages.success(request, 'Group deleted as you were the last member.')
            return redirect('chat:group_list')

    name = group.name
    membership.delete()
    realtime.remove_user_from_group_room(group.pk, me.pk)
    realtime.announce_member_event(group.pk, me, 'left')
    messages.success(request, f'You left "{name}".')
    return redirect('chat:group_list')


# ══════════════════════════════════════════════
# UPLOADS + PROTECTED MEDIA
# ══════════════════════════════════════════════
@login_required
@require_POST
def upload_media(request):
    me = request.user
    file = request.FILES.get('file')

    if not file:
        return JsonResponse({'error': 'No file provided.'}, status=400)
    if file.size > MAX_UPLOAD_BYTES:
        return JsonResponse({'error': 'File too large. Max 10 MB.'}, status=400)

    content_type = (file.content_type or '').lower()
    _, ext = os.path.splitext(file.name.lower())

    # Both the declared content-type AND the extension must be allowed...
    if content_type in ALLOWED_IMAGE_TYPES and ext in ALLOWED_IMAGE_EXTS:
        media_type = 'image'
        # ...and for images the bytes must really be an image.
        try:
            from PIL import Image
            img = Image.open(file)
            fmt, (w, h) = img.format, img.size
            if fmt not in ALLOWED_IMAGE_FORMATS or w * h > MAX_IMAGE_PIXELS:
                raise ValueError('unsupported image')
            img.verify()
            file.seek(0)
        except Exception:
            return JsonResponse(
                {'error': 'Invalid image file. The file appears to be corrupted.'}, status=400)
    elif content_type in ALLOWED_FILE_TYPES and ext in ALLOWED_FILE_EXTS:
        media_type = 'file'
    else:
        return JsonResponse(
            {'error': 'Unsupported file type. Allowed: images, PDF, Word, ZIP, TXT.'}, status=400)

    user_id = request.POST.get('user_id')
    grp_id = request.POST.get('group_id')

    if user_id:
        receiver = User.objects.filter(pk=_as_int(user_id), is_active=True).first()
        if not receiver:
            return JsonResponse({'error': 'User not found.'}, status=404)
        if receiver == me:
            return JsonResponse({'error': "You can't send files to yourself."}, status=400)

        msg = Message.objects.create(sender=me, receiver=receiver, media=file, media_type=media_type)
        realtime.push_dm(msg)

    elif grp_id:
        group = ChatGroup.objects.filter(pk=_as_int(grp_id)).first()
        if not group:
            return JsonResponse({'error': 'Group not found.'}, status=404)
        if not GroupMember.objects.filter(group=group, user=me).exists():
            return JsonResponse({'error': 'Not a member.'}, status=403)

        msg = GroupMessage.objects.create(group=group, sender=me, media=file, media_type=media_type)
        realtime.push_group_message(msg)
    else:
        return JsonResponse({'error': 'Provide user_id or group_id.'}, status=400)

    return JsonResponse({
        'id':          msg.id,
        'media_url':   msg.media.url,
        'media_type':  media_type,
        'file_name':   msg.media_filename,
        'sender_id':   me.pk,
        'sender_name': f'@{me.username}',
        'timestamp':   msg.timestamp.isoformat(),
    })


@login_required
@require_GET
def protected_media(request, path):
    """
    Serve a chat attachment only to people who may see the message it belongs to:
    the two participants of a DM, or the members of a group.
    """
    me = request.user
    if path.startswith('chat_media/'):
        allowed = Message.objects.filter(media=path).filter(Q(sender=me) | Q(receiver=me)).exists()
    else:
        allowed = GroupMessage.objects.filter(media=path, group__members__user=me).exists()
    if not allowed or not default_storage.exists(path):
        raise Http404

    content_type = mimetypes.guess_type(path)[0] or 'application/octet-stream'
    is_image = content_type in ALLOWED_IMAGE_TYPES
    with default_storage.open(path, 'rb') as fh:
        response = HttpResponse(fh.read(), content_type=content_type)   # files are capped at 10 MB
    disposition = 'inline' if is_image else 'attachment'
    response['Content-Disposition'] = f'{disposition}; filename="{os.path.basename(path)}"'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Content-Security-Policy'] = "default-src 'none'; img-src 'self'; sandbox"
    response['Cache-Control'] = 'private, max-age=3600'
    return response


# ══════════════════════════════════════════════
# MEDIA GALLERIES
# ══════════════════════════════════════════════
@login_required
@require_GET
def media_gallery(request, user_id):
    me = request.user
    other = get_object_or_404(User, pk=user_id, is_active=True)

    media_qs = (Message.objects
                .filter(Q(sender=me, receiver=other) | Q(sender=other, receiver=me))
                .exclude(media='').exclude(media__isnull=True)
                .order_by('-timestamp').select_related('sender'))
    page_obj = Paginator(media_qs, 24).get_page(request.GET.get('page', 1))
    return render(request, 'chat/media_gallery.html', {'other': other, 'media_msgs': page_obj})


@login_required
@require_GET
def group_media_gallery(request, group_id):
    me = request.user
    group = get_object_or_404(ChatGroup, pk=group_id)

    if not GroupMember.objects.filter(group=group, user=me).exists():
        messages.error(request, 'Not a member.')
        return redirect('chat:group_list')

    media_qs = (GroupMessage.objects.filter(group=group)
                .exclude(media='').exclude(media__isnull=True)
                .order_by('-timestamp').select_related('sender'))
    page_obj = Paginator(media_qs, 24).get_page(request.GET.get('page', 1))
    return render(request, 'chat/group_media_gallery.html', {'group': group, 'media_msgs': page_obj})


# ══════════════════════════════════════════════
# AI SUGGEST
# ══════════════════════════════════════════════
@login_required
@require_POST
def ai_suggest(request):
    data = _json_body(request)
    if data is None:
        return JsonResponse({'error': 'Invalid request body.'}, status=400)

    if is_rate_limited(f'ai-rl:{request.user.pk}', settings.AI_RATE_LIMIT, 60):
        return JsonResponse({'error': 'Too many AI requests. Please wait a moment.'}, status=429)

    context = data.get('context')
    context = context.strip()[-AI_CONTEXT_CHARS:] if isinstance(context, str) else ''
    other_name = data.get('other_name')
    other_name = other_name.strip()[:80] if isinstance(other_name, str) and other_name.strip() else 'them'
    context = context or 'Start of conversation'

    from ai_assist.gemini import _mock_suggestion, detect_language, get_suggestion
    try:
        suggestion = get_suggestion(context, other_name)
    except Exception:
        logger.warning('ai_suggest fallback', exc_info=True)
        suggestion = _mock_suggestion(context, detect_language(context))
    return JsonResponse({'suggestion': suggestion})


# ══════════════════════════════════════════════
# SCHEDULED MESSAGES
# ══════════════════════════════════════════════
@login_required
@require_POST
def schedule_message(request):
    from scheduler.models import ScheduledMessage

    me = request.user
    data = _json_body(request)
    if data is None:
        return JsonResponse({'error': 'Invalid request body.'}, status=400)

    body = data.get('body')
    time_str = data.get('scheduled_time')
    if not isinstance(body, str) or not body.strip() or not isinstance(time_str, str) or not time_str:
        return JsonResponse({'error': 'Message and time are required.'}, status=400)
    body = body.strip()
    if len(body) > MAX_MSG_LENGTH:
        return JsonResponse({'error': f'Message too long (max {MAX_MSG_LENGTH} characters).'}, status=400)

    try:
        when = datetime.fromisoformat(time_str.strip().replace('Z', '+00:00'))
    except ValueError:
        return JsonResponse({'error': 'Invalid date/time.'}, status=400)
    if timezone.is_naive(when):                 # no offset given -> interpret in the server time zone
        when = timezone.make_aware(when)

    now = timezone.now()
    if when <= now:
        return JsonResponse({'error': 'Scheduled time must be in the future.'}, status=400)
    if when > now + MAX_SCHEDULE_HORIZON:
        return JsonResponse({'error': 'Scheduled time is too far in the future (max 1 year).'}, status=400)

    user_id, group_id = data.get('user_id'), data.get('group_id')
    if bool(user_id) == bool(group_id):
        return JsonResponse({'error': 'Provide exactly one of user_id or group_id.'}, status=400)

    receiver = group = None
    if user_id:
        receiver = User.objects.filter(pk=_as_int(user_id), is_active=True).exclude(pk=me.pk).first()
        if not receiver:
            return JsonResponse({'error': 'User not found.'}, status=404)
    else:
        group = ChatGroup.objects.filter(pk=_as_int(group_id)).first()
        if not group:
            return JsonResponse({'error': 'Group not found.'}, status=404)
        if not GroupMember.objects.filter(group=group, user=me).exists():
            return JsonResponse({'error': 'Not a member.'}, status=403)

    if ScheduledMessage.objects.filter(sender=me, is_sent=False).count() >= MAX_PENDING_SCHEDULED:
        return JsonResponse({'error': 'Too many pending scheduled messages.'}, status=400)

    sm = ScheduledMessage.objects.create(
        sender=me, body=body, scheduled_time=when, receiver=receiver, group=group)
    return JsonResponse({
        'success': True,
        'id': sm.id,
        'message': f'Message scheduled for {timezone.localtime(when).strftime("%d %b %Y, %I:%M %p")}',
    })


@login_required
@require_GET
def list_scheduled_messages(request):
    from scheduler.models import ScheduledMessage
    msgs = (ScheduledMessage.objects
            .filter(sender=request.user, is_sent=False)
            .select_related('receiver', 'group'))
    return JsonResponse({'results': [{
        'id':             m.id,
        'body':           m.body,
        'scheduled_time': m.scheduled_time.isoformat(),
        'target_name':    m.receiver.username if m.receiver else (m.group.name if m.group else '?'),
        'is_group':       m.group_id is not None,
    } for m in msgs]})


@login_required
@require_POST
def cancel_scheduled_message(request, msg_id):
    from scheduler.models import ScheduledMessage
    sm = get_object_or_404(ScheduledMessage, pk=msg_id, sender=request.user, is_sent=False)
    sm.delete()
    return JsonResponse({'success': True})


@login_required
@require_GET
def search_users(request):
    query = request.GET.get('q', '').strip().lower()
    if len(query) < 2:
        return JsonResponse({'results': []})

    users = (User.objects
             .filter(Q(username__icontains=query) | Q(full_name__icontains=query))
             .filter(is_active=True, is_verified=True)
             .exclude(pk=request.user.pk)[:10])
    return JsonResponse({'results': [{
        'id':        u.pk,
        'username':  u.username,
        'full_name': u.full_name,
        'avatar':    u.avatar.url if u.avatar else None,
    } for u in users]})


# ══════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════
def _room_config(me, is_group, target):
    """Everything room.js needs. Rendered with |json_script, so names can never break out of JS."""
    return {
        'meId':        me.pk,
        'isGroup':     is_group,
        'targetId':    target.pk,
        'otherId':     None if is_group else target.pk,
        'wsPath':      f'/ws/{"group" if is_group else "dm"}/{target.pk}/',
        'homeUrl':     reverse('chat:group_list' if is_group else 'chat:index'),
        'uploadUrl':   reverse('chat:upload_media'),
        'aiUrl':       reverse('chat:ai_suggest'),
        'scheduleUrl': reverse('chat:schedule_message'),
        'aiName':      target.name if is_group else target.full_name,
        'idleStatus':  '' if is_group else target.email,
        'iceServers':  settings.WEBRTC_ICE_SERVERS,
        'groupCallMaxParticipants': settings.GROUP_CALL_MAX_PARTICIPANTS,
    }


def _my_groups(me):
    return ChatGroup.objects.filter(members__user=me).prefetch_related('members')


def _known_contact_ids(me):
    sent = Message.objects.filter(sender=me).values_list('receiver_id', flat=True).distinct()
    received = Message.objects.filter(receiver=me).values_list('sender_id', flat=True).distinct()
    return set(sent) | set(received)


def _known_contacts(me):
    """Active, verified people `me` already chats with (the only ones offered for groups)."""
    return (User.objects.filter(pk__in=_known_contact_ids(me), is_active=True, is_verified=True)
            .exclude(pk=me.pk).order_by('full_name'))


def _unread_counts(me):
    """{sender_id: unread_count}"""
    return dict(
        Message.objects.filter(receiver=me, is_read=False)
        .values_list('sender_id').annotate(cnt=Count('id'))
    )


def _build_conversations(me):
    """People `me` has chatted with, newest conversation first, with last message + unread count."""
    ids = _known_contact_ids(me)
    if not ids:
        return []

    last_msg_sq = (Message.objects
                   .filter(Q(sender=me, receiver=OuterRef('pk')) | Q(sender=OuterRef('pk'), receiver=me))
                   .order_by('-timestamp', '-id').values('id')[:1])
    users = list(User.objects.filter(pk__in=ids, is_active=True)
                 .annotate(last_msg_id=Subquery(last_msg_sq)))

    msgs_map = Message.objects.in_bulk([u.last_msg_id for u in users if u.last_msg_id])
    unread = _unread_counts(me)

    result = [{
        'user':     u,
        'last_msg': msgs_map.get(u.last_msg_id),
        'unread':   unread.get(u.pk, 0),
    } for u in users]
    result.sort(key=lambda c: c['last_msg'].timestamp if c['last_msg'] else timezone.now(), reverse=True)
    return result
