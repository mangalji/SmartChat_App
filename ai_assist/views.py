import json
import logging
from django.conf import settings
from django.shortcuts import render
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST, require_GET

from accounts.utils import is_rate_limited

logger = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 4000
MAX_HISTORY_TURNS = 6
MAX_TURN_CHARS = 2000

QUICK_PROMPTS = [
    {'label': 'Write a reply',      'hint': 'Compose a message',     'icon': 'chat-left-text',  'text': 'Help me write a polite reply to: '},
    {'label': 'Summarise',          'hint': 'Shorten long text',      'icon': 'file-text',       'text': 'Summarise this in 2 sentences: '},
    {'label': 'Make it formal',     'hint': 'Professional tone',      'icon': 'briefcase',       'text': 'Rewrite this in a formal tone: '},
    {'label': 'Make it casual',     'hint': 'Friendly tone',          'icon': 'emoji-smile',     'text': 'Rewrite this in a casual, friendly tone: '},
    {'label': 'Hindi mein likho',   'hint': 'Translate to Hindi',     'icon': 'translate',       'text': 'इसे हिंदी में लिखो: '},
    {'label': 'Fix grammar',        'hint': 'Correct mistakes',       'icon': 'spellcheck',      'text': 'Fix the grammar in this text: '},
    {'label': 'Schedule message',   'hint': 'Draft timed message',    'icon': 'clock',           'text': 'Write a message I can send tomorrow morning about: '},
    {'label': 'Apologise',          'hint': 'Apology message',        'icon': 'heart',           'text': 'Help me write a sincere apology for: '},
]


@login_required
@require_GET
def assistant_page(request):
    return render(request, 'ai_assist/assistant.html', {'prompts': QUICK_PROMPTS})


@login_required
@require_POST
def chat_with_ai(request):
    try:
        data = json.loads(request.body or b'{}')
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'error': 'Invalid JSON.'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'error': 'Invalid JSON.'}, status=400)

    message = data.get('message')
    message = message.strip() if isinstance(message, str) else ''
    if not message:
        return JsonResponse({'error': 'Empty message.'}, status=400)
    if len(message) > MAX_MESSAGE_CHARS:
        return JsonResponse({'error': f'Message too long (max {MAX_MESSAGE_CHARS} characters).'}, status=400)

    if is_rate_limited(f'ai-rl:{request.user.pk}', settings.AI_RATE_LIMIT, 60):
        return JsonResponse({'error': 'Too many AI requests. Please wait a moment.'}, status=429)

    # History comes from the browser: accept only well-formed, size-capped turns.
    history = data.get('history')
    history = history if isinstance(history, list) else []
    history_text = ''
    for turn in history[-MAX_HISTORY_TURNS:]:
        if not isinstance(turn, dict) or not isinstance(turn.get('text'), str):
            continue
        role = 'User' if turn.get('role') == 'user' else 'Assistant'
        history_text += f"{role}: {turn['text'][:MAX_TURN_CHARS]}\n"

    prompt = f"""You are SmartChat AI — a friendly, helpful assistant built into a chat app.
You support both English and Hindi. Always reply in the same language the user writes in,
unless they ask you to switch. Keep replies concise (2–4 sentences max unless asked for more).

{f'Conversation so far:{chr(10)}{history_text}' if history_text else ''}
User: {message}
Assistant:"""

    from ai_assist.gemini import _mock_suggestion, detect_language, get_suggestion_raw
    try:
        reply = get_suggestion_raw(prompt)
    except Exception:
        logger.warning('AI chat fallback triggered', exc_info=True)
        reply = ''
    if not reply:                       # Gemini unavailable / blocked / empty
        reply = _mock_suggestion(message, detect_language(message))

    return JsonResponse({'reply': reply, 'lang': detect_language(reply)})
