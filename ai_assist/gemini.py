"""
ai_assist/gemini.py

Gemini AI integration for SmartChat.
- get_suggestion()     : suggest a reply based on recent chat context
- detect_language()    : detect if context is Hindi or English
- get_suggestion_raw() : raw Gemini call with custom prompt
"""

import logging
import json
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from django.conf import settings

logger = logging.getLogger(__name__)

def _generate_content(prompt):
    api_key = settings.GROQ_API_KEY.strip()
    if not api_key:
        raise RuntimeError('GROQ_API_KEY is not set in .env')
    model = settings.GROQ_MODEL
    url = 'https://api.groq.com/openai/v1/chat/completions'
    payload = {
        'model': model, 'messages': [{'role': 'user', 'content': prompt}],
        'temperature': 0.7, 'max_tokens': 1024,
    }
    request = Request(url, data=json.dumps(payload).encode('utf-8'),
                      headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {api_key}'}, method='POST')
    for attempt in range(4):  # Initial request plus three automatic retries.
        try:
            with urlopen(request, timeout=120) as response:
                result = json.load(response)
            if 'error' in result:
                raise RuntimeError('Groq returned an error response')
            return result
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, RuntimeError) as exc:
            # Never log request headers or response bodies containing credentials.
            status = exc.code if isinstance(exc, HTTPError) else type(exc).__name__
            logger.warning('Groq attempt %s/4 failed (%s)', attempt + 1, status)
            if attempt == 3:
                raise RuntimeError('Groq failed after 4 attempts') from None
            time.sleep(2 ** attempt)


# ─────────────────────────────────────────────
#  Public API
# ─────────────────────────────────────────────

def detect_language(text: str) -> str:
    """
    Heuristic: if >15% of characters are Devanagari → 'hindi', else 'english'.
    Fast, no API call needed.
    """
    if not text:
        return 'english'
    devanagari = sum(1 for ch in text if '\u0900' <= ch <= '\u097f')
    return 'hindi' if (devanagari / max(len(text), 1)) > 0.15 else 'english'


def get_suggestion(context: str, other_name: str = 'them') -> str:
    """
    Generate a context-aware reply suggestion.

    Args:
        context:    Pipe-separated recent messages e.g. "Hey | How are you | I'm good"
        other_name: Name of the other person / group

    Returns:
        A short suggested reply string.
    """
    lang = detect_language(context)

    if lang == 'hindi':
        lang_instruction = (
            'Reply in Hindi (Devanagari script). '
            'Keep it conversational and natural.'
        )
    else:
        lang_instruction = (
            'Reply in English. '
            'Keep it conversational and natural.'
        )

    prompt = f"""You are helping someone reply in a chat conversation.

Recent messages (newest last):
{context}

The other person/group is: {other_name}

Your task:
- Suggest ONE short, friendly reply (max 2 sentences).
- {lang_instruction}
- Do NOT add quotes, prefixes like "Reply:", or explanations.
- Just output the reply text directly.
"""

    return _call_gemini(prompt, fallback=_mock_suggestion(context, lang))


def get_suggestion_raw(prompt: str) -> str:
    """Call Gemini with a fully custom prompt. Returns raw text."""
    return _call_gemini(prompt, fallback='')


# ─────────────────────────────────────────────
#  Internal helpers
# ─────────────────────────────────────────────

def _call_gemini(prompt: str, fallback: str = '') -> str:
    try:
        response = _generate_content(prompt)

        choices = response.get('choices', [])
        text = choices[0].get('message', {}).get('content', '').strip() if choices else ''
        if not text:
            logger.warning('Groq response empty.')
            return fallback

        # Strip common unwanted prefixes
        for prefix in ('Reply:', 'Suggested reply:', 'Response:', 'Answer:'):
            if text.lower().startswith(prefix.lower()):
                text = text[len(prefix):].strip()

        return text if text else fallback

    except RuntimeError as e:
        # API key missing / SDK not installed — use mock
        logger.warning('Groq unavailable: %s', e)
        return fallback

    except Exception:
        logger.exception('Groq API error')
        return fallback


def _mock_suggestion(context: str, lang: str) -> str:
    """
    Deterministic-ish fallback when Gemini is not available.
    Picks based on keywords in context.
    """
    import random

    ctx = context.lower()

    en_map = [
        (['hello', 'hi', 'hey'],              ['Hey! How are you?', 'Hi there!', 'Hello there!']),
        (['thanks', 'thank'],                  ['You are welcome!', 'Anytime!', 'Happy to help!']),
        (['how are you', 'how r u', 'kaise'], ['Doing great, thanks! You?', 'All good! How about you?']),
        (['meet', 'meeting', 'call'],          ['Sure, let me check my schedule.', 'Works for me!']),
        (['help', 'issue', 'problem'],         ['Sure, I can help with that!', 'Tell me more about the issue.']),
        (['ok', 'okay', 'sure', 'alright'],   ['Great!', 'Perfect!', 'Sounds good!']),
        (['bye', 'goodbye', 'later'],          ['Take care!', 'Bye! Talk soon.', 'See you!']),
    ]
    hi_map = [
        (['hello', 'hi', 'hey', 'namaste'],   ['Namaste! Kaise ho?', 'Haan, bolo!']),
        (['thanks', 'shukriya'],               ['Koi baat nahi!', 'Khushi hui!']),
        (['kaise', 'how'],                     ['Main theek hoon, aap batao?', 'Badhiya! Aap kaise ho?']),
        (['theek', 'ok', 'okay'],              ['Achha!', 'Theek hai!']),
        (['bye', 'alvida'],                    ['Theek hai, alvida!', 'Baad mein baat karte hain!']),
    ]

    pool = hi_map if lang == 'hindi' else en_map
    for keywords, options in pool:
        if any(kw in ctx for kw in keywords):
            return random.choice(options)

    generic_en = [
        'Sure, sounds good!',
        'Got it, I will look into it.',
        'Okay, let me check and get back to you.',
        'Thanks for letting me know!',
        'Interesting! Tell me more.',
        'Let me think about that.',
        'Absolutely!',
    ]
    generic_hi = [
        'Haan, bilkul!',
        'Theek hai, main dekhta hoon.',
        'Samajh gaya, thoda samay do.',
        'Batane ke liye shukriya!',
        'Accha vichar hai!',
    ]
    return random.choice(generic_hi if lang == 'hindi' else generic_en)
