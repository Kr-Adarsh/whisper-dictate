"""Text validation and the existing Whisper continuation formatting."""
import re


def is_valid_speech(text):
    clean = text.strip()
    if not clean or re.fullmatch(r'[\s\.,!?:;\-_~*]+', clean):
        return False
    if len(set(clean.replace(' ', ''))) <= 1 and len(clean) > 1:
        return False
    return any(c.isalnum() for c in clean)


def format_text_continuation(text, prev_text, is_english=True):
    if is_english:
        text = re.sub(r'[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]+', '', text)
    text = text.strip()
    if text and prev_text:
        last = prev_text.rstrip()[-1] if prev_text.rstrip() else ""
        if last not in (".", "!", "?", "\n") and text[0].isupper() and not text.startswith(("I ", "I'", "I’")):
            text = text[0].lower() + text[1:]
    return text
