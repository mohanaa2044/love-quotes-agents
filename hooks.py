#!/usr/bin/env python3
"""
Hook templates for YouTube Shorts / Instagram Reels.
Each hook type has multiple variations (max 8 words each).
"""

HOOK_TEMPLATES = {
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

# Max words per hook (enforced at selection)
MAX_HOOK_WORDS = 8


def get_random_hook(hook_type=None):
    """Return a random hook from the specified type or any type."""
    import random
    if hook_type and hook_type in HOOK_TEMPLATES:
        hooks = HOOK_TEMPLATES[hook_type]
    else:
        # Flatten all hooks
        hooks = [h for hooks in HOOK_TEMPLATES.values() for h in hooks]
    hook = random.choice(hooks)
    # Enforce max words
    words = hook.split()
    if len(words) > MAX_HOOK_WORDS:
        hook = " ".join(words[:MAX_HOOK_WORDS])
    return hook


def get_hook_type(hook):
    """Determine which hook type a given hook belongs to."""
    for htype, hooks in HOOK_TEMPLATES.items():
        if hook in hooks:
            return htype
    return "unknown"


def validate_hook(hook):
    """Check if hook is <= 8 words."""
    return len(hook.split()) <= MAX_HOOK_WORDS


if __name__ == "__main__":
    # Quick test
    for htype, hooks in HOOK_TEMPLATES.items():
        print(f"\n=== {htype.upper()} ===")
        for h in hooks[:3]:
            print(f"  [{len(h.split())} words] {h}")
    print("\n--- Random samples ---")
    for _ in range(6):
        h = get_random_hook()
        print(f"  [{len(h.split())} words] {h} ({get_hook_type(h)})")