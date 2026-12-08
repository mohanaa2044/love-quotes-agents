#!/usr/bin/env python3
"""
Quote database with original/public domain quotes + used-quotes deduplication.
"""

import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
QUOTES_FILE = BASE_DIR / "quotes_database.json"
USED_QUOTES_FILE = BASE_DIR / "used_quotes.json"

# Original/public domain quotes - organized by emotion/theme
QUOTES_DATABASE = {
    "love": [
        "Real love is not butterflies and dramatic promises that disappear in two weeks. It is someone checking if you reached home safely, remembering what makes you anxious, and staying calm when you shut down.",
        "Out of 8 billion people, my favorite sound is still your laugh.",
        "I don't want a perfect love. I just want us never giving up on each other.",
        "Notice who stays gentle with you even when you're hard to handle. Keep them forever.",
        "The green flag nobody talks about: They make you feel safe enough to be boring.",
        "Bare minimum? No. This is how love should feel.",
        "Not a temporary trend, I want a lifetime with you.",
        "Some people only stay beautiful in memories.",
        "The little things only the right person notices.",
        "POV: You finally found your calm after the chaos.",
    ],
    "healing": [
        "The scariest part about healing is realizing just how much disrespect you used to call love.",
        "You're not behind in life. You're exactly where you need to be to meet the people meant for you.",
        "The moment I stopped chasing people who were unsure about me, my whole life became calmer.",
        "Silence used to terrify me. Now it feels like self-respect.",
        "Closure isn't them apologizing. It's you accepting they never will and choosing peace anyway.",
        "You don't lose anyone—you just stop abandoning yourself to keep someone else comfortable.",
        "The right love feels like coming home to yourself, not losing yourself.",
        "Healing is not linear, and missing someone does not mean going back.",
        "Never shrink your heart just to fit inside someone else's convenience.",
        "One day it won't hurt anymore. You'll just smile and feel grateful you survived what almost broke you.",
    ],
    "missing": [
        "You don't miss them. You miss who you thought they were before they showed you who they actually are.",
        "Distance is hard, but losing you would be a hundred times harder.",
        "I have everything now, except peace without you.",
        "Some people only stay beautiful in memories.",
        "It's crazy how one person can be the reason you smile at your phone and also the reason you overthink at 3 AM.",
        "The 2 AM honesty nobody admits: you can go all day smiling, then 2 AM hits and one memory undoes weeks of pretending.",
        "Even months later, your name is first on their list. Some chapters stay open even when the book is closed.",
    ],
    "heartbreak": [
        "If they wanted to, they would. Mixed signals are just a polite way of saying no.",
        "Apologies without change are manipulation. Watch patterns, not sweet paragraphs.",
        "You can't love someone into loving you. Giving more never fixes someone who isn't ready.",
        "Losing the wrong person is protection. Time always proves why it didn't work out.",
        "The saddest part of growing up is watching someone you promised forever to slowly turn into a stranger.",
        "Love doesn't fix people. People fix people—when they want to.",
        "Potential is not a partner. Patterns are. Watch what they do, not what they say.",
        "If you have to convince someone to choose you, you've already lost yourself.",
    ],
    "trust": [
        "A relationship gets ten times stronger the day both people realize listening matters more than winning the argument.",
        "They notice when your tone changes. Even over text, they immediately ask if something is wrong.",
        "They remember tiny details—your favorite snack, your stress triggers, things you mentioned once.",
        "They make time even when busy. Nobody is ever too busy for someone they genuinely want.",
        "In a crowded room, their eyes still find yours first.",
        "Never explain your worth twice. The right person sees your value without a presentation.",
        "Match effort, not potential. Date who they are today, not who they might become.",
        "Walk away from hot-and-cold love. Peaceful love never keeps you guessing.",
        "Stop apologizing for having standards. Asking for basic respect is never asking for too much.",
        "Emotional maturity during fights: They talk it out instead of disappearing for days.",
    ],
    "loyalty": [
        "Not perfect. Just never giving up.",
        "Chaos outside. Peace with them.",
        "Everyone leaves. They stayed.",
        "Loud world. Quiet understanding.",
        "Hard days. Soft landings.",
        "Temporary feelings. Permanent choice.",
        "Broken past. Whole heart now.",
        "Looking for signs. Found safety.",
        "Chasing butterflies. Found home.",
        "Fairytale? No. Just real.",
    ],
}

# Short hooks for viral formats (from hooks.py but here for standalone)
SHORT_HOOKS = {
    "callout": [
        "Stop scrolling. This changed everything.",
        "POV: You finally found the answer.",
        "Save this before it disappears.",
        "The truth nobody tells you:",
        "Wait until you see #3.",
        "You need to hear this today.",
        "This will shift your perspective.",
        "Don't keep scrolling past this.",
        "Real talk — nobody says this.",
        "The one thing nobody talks about.",
    ],
    "time": [
        "One day this won't hurt anymore.",
        "5 years from now you'll understand.",
        "The moment everything clicked for me.",
        "At 2 AM, this thought hits different.",
        "Years later, I finally get it.",
        "What I wish I knew sooner.",
        "The night everything changed forever.",
        "Looking back, this was the sign.",
        "The day I stopped waiting.",
        "When the healing finally starts.",
    ],
    "send": [
        "Send this to someone who needs it.",
        "Tag the person who came to mind.",
        "Share this with your person.",
        "Forward this to your best friend.",
        "Send this without saying a word.",
        "The text you've been waiting to send.",
        "Screenshot this for your person.",
        "Drop this in your group chat.",
        "Send this to your forever person.",
        "Who needs to see this today?",
    ],
    "curiosity": [
        "The green flag everyone misses.",
        "Why the right ones stay quiet.",
        "What real love actually looks like.",
        "The silent sign they're your person.",
        "Why closure is a myth.",
        "The paradox nobody explains.",
        "What your attachment style reveals.",
        "The truth about mixed signals.",
        "Why you overthink the good ones.",
        "The pattern you keep repeating.",
    ],
    "contrast": [
        "Not perfect. Just never giving up.",
        "Chaos outside. Peace with them.",
        "Everyone leaves. They stayed.",
        "Loud world. Quiet understanding.",
        "Hard days. Soft landings.",
        "Temporary feelings. Permanent choice.",
        "Broken past. Whole heart now.",
        "Looking for signs. Found safety.",
        "Chasing butterflies. Found home.",
        "Fairytale? No. Just real.",
    ],
    "direct": [
        "You deserve peace, not confusion.",
        "Stop begging for bare minimum.",
        "Your person won't make you guess.",
        "Love shouldn't hurt this much.",
        "Choose the one who stays.",
        "You're not too much. They weren't enough.",
        "Basic respect isn't a favor.",
        "If they wanted to, they would.",
        "Your standards aren't too high.",
        "Walk away from hot and cold.",
    ],
}


def load_quotes_db():
    """Load or initialize the quotes database."""
    if QUOTES_FILE.exists():
        try:
            return json.loads(QUOTES_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    # Initialize with default
    db = {"quotes": QUOTES_DATABASE, "short_hooks": SHORT_HOOKS}
    save_quotes_db(db)
    return db


def load_used_quotes():
    """Load used quotes tracker."""
    if USED_QUOTES_FILE.exists():
        try:
            return set(json.loads(USED_QUOTES_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    return set()


def save_used_quotes(used_set):
    """Save used quotes tracker."""
    USED_QUOTES_FILE.write_text(json.dumps(list(used_set), indent=2), encoding="utf-8")


def save_quotes_db(db):
    """Save quotes database."""
    QUOTES_FILE.write_text(json.dumps(db, indent=2, ensure_ascii=False), encoding="utf-8")


def get_quote(emotion, used_quotes=None):
    """Get an unused quote for the given emotion."""
    if used_quotes is None:
        used_quotes = load_used_quotes()

    db = load_quotes_db()
    quotes = db.get("quotes", {}).get(emotion, [])

    # Filter unused
    unused = [q for q in quotes if q not in used_quotes]
    if not unused:
        # All used - reset and use all
        unused = quotes
        used_quotes.clear()

    import random
    quote = random.choice(unused)
    used_quotes.add(quote)
    save_used_quotes(used_quotes)
    return quote


def get_random_hook(hook_type=None):
    """Get a random hook, optionally filtered by type."""
    db = load_quotes_db()
    hooks = db.get("short_hooks", {})

    import random
    if hook_type and hook_type in hooks:
        return random.choice(hooks[hook_type])

    # Flatten all
    all_hooks = [h for hs in hooks.values() for h in hs]
    return random.choice(all_hooks)


def get_hook_type(hook):
    """Find which type a hook belongs to."""
    db = load_quotes_db()
    hooks = db.get("short_hooks", {})
    for htype, hlist in hooks.items():
        if hook in hlist:
            return htype
    return "unknown"


if __name__ == "__main__":
    # Test
    used = load_used_quotes()
    for emotion in ["love", "healing", "missing", "heartbreak", "trust", "loyalty"]:
        q = get_quote(emotion, used)
        print(f"[{emotion}] {q[:80]}...")
    print("\nHooks:")
    for _ in range(6):
        h = get_random_hook()
        print(f"  [{len(h.split())}w] {h} ({get_hook_type(h)})")