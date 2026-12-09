import argparse
import datetime
import json
import math
import os
import random
import re
import subprocess
import sys
import textwrap
import time
import wave
import csv

import numpy as np
import requests
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# Import modular format renderers and quote database
import formats
import quotes_db
import hooks

GRAPH = "https://graph.facebook.com/v21.0"
YT_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

BASE_DIR = Path(__file__).resolve().parent

# +++ Format guard: only formats with fully implemented renderers (from formats.py)
ENABLED_FORMATS = set(formats.get_enabled_formats())

# +++ Print which formats are enabled at start of run
print(f"[Format Guard] Enabled formats (have full renderers): {', '.join(sorted(ENABLED_FORMATS))}")

# Print quote stats
import quotes_db
used = quotes_db.load_used_quotes()
total_quotes = sum(len(v) for v in quotes_db.QUOTES_DATABASE.values())
print(f"[Quote Stats] Total={total_quotes} Used={len(used)} Remaining={total_quotes - len(used)}")
for emotion, quotes in quotes_db.QUOTES_DATABASE.items():
    used_em = sum(1 for q in quotes if q in used)
    print(f"  [{emotion}] total={len(quotes)} used={used_em} remaining={len(quotes)-used_em}")
# (CONTENT defined below)
for fmt in sorted(ENABLED_FORMATS):
    print(f"  [format:{fmt}] enabled")

METRICS_FILE = BASE_DIR / "metrics.csv"

def load_format_metrics():
    """Load format performance metrics from CSV and compute average scores per format."""
    if not METRICS_FILE.exists():
        print(f"[Metrics] No metrics file found at {METRICS_FILE}, will use viral_score fallback")
        return {}

    import csv
    format_stats = {}
    try:
        with METRICS_FILE.open("r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                fmt = row.get("format", "").strip()
                if not fmt:
                    continue
                if fmt not in ENABLED_FORMATS:
                    continue

                try:
                    views = int(row.get("views", 0) or 0)
                    likes = int(row.get("likes", 0) or 0)
                    comments = int(row.get("comments", 0) or 0)
                    shares = int(row.get("shares", 0) or 0)
                    ctr = float(row.get("ctr", 0) or 0)
                    retention = float(row.get("retention", 0) or 0)
                except (ValueError, TypeError):
                    continue

                if fmt not in format_stats:
                    format_stats[fmt] = {"views": [], "likes": [], "comments": [], "shares": [], "ctr": [], "retention": []}

                format_stats[fmt]["views"].append(views)
                format_stats[fmt]["likes"].append(likes)
                format_stats[fmt]["comments"].append(comments)
                format_stats[fmt]["shares"].append(shares)
                format_stats[fmt]["ctr"].append(ctr)
                format_stats[fmt]["retention"].append(retention)
    except Exception as e:
        print(f"[Metrics] Error loading metrics: {e}")
        return {}

    format_scores = {}
    for fmt, stats in format_stats.items():
        if not stats["views"]:
            continue

        avg_views = sum(stats["views"]) / len(stats["views"])
        avg_likes = sum(stats["likes"]) / len(stats["likes"])
        avg_comments = sum(stats["comments"]) / len(stats["comments"])
        avg_shares = sum(stats["shares"]) / len(stats["shares"])
        avg_ctr = sum(stats["ctr"]) / len(stats["ctr"])
        avg_retention = sum(stats["retention"]) / len(stats["retention"])

        engagement_rate = 0
        if avg_views > 0:
            engagement_rate = (avg_likes + avg_comments * 2 + avg_shares * 3) / avg_views

        import math
        norm_views = math.log10(max(avg_views, 1)) / 6.0
        norm_engagement = min(engagement_rate * 100, 1.0)
        norm_retention = avg_retention / 100.0

        score = (norm_views * 0.30) + (norm_engagement * 0.40) + (norm_retention * 0.30)
        format_scores[fmt] = max(score, 0.01)

    print(f"[Metrics] Loaded scores for {len(format_scores)} formats: {format_scores}")
    return format_scores


def select_format_weighted_random(state, format_scores):
    import random

    enabled_formats = [f for f in ENABLED_FORMATS if f in format_scores]
    if not enabled_formats:
        print("[Format Select] No formats with metrics, falling back to viral_score")
        return None

    last_format = state.get("last_format", "")
    recent_formats = [s.get("format", "") for s in state.get("recent_posts", [])[-3:]]

    if random.random() < 0.20:
        candidates = [f for f in enabled_formats if f != last_format and f not in recent_formats]
        if not candidates:
            candidates = [f for f in enabled_formats if f != last_format]
        if not candidates:
            candidates = enabled_formats
        selected = random.choice(candidates)
        print(f"[Format Select] Exploration (20%): {selected}")
        return selected

    candidates = {f: format_scores[f] for f in enabled_formats
                  if f != last_format and f not in recent_formats}

    if not candidates:
        candidates = {f: format_scores[f] for f in enabled_formats if f != last_format}

    if not candidates:
        candidates = {f: format_scores[f] for f in enabled_formats}

    formats_list = list(candidates.keys())
    weights = list(candidates.values())

    total = sum(weights)
    if total == 0:
        selected = random.choice(formats_list)
    else:
        normalized = [w / total for w in weights]
        selected = random.choices(formats_list, weights=normalized, k=1)[0]

    print(f"[Format Select] Exploitation (80%): {selected}")
    return selected


# 1. IST Time & Ramp Schedule Gate (Days 1-2 = 2x/day; Day 3+ = 6x/day)
ist_now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)
ist_today = ist_now.date().isoformat()
ist_mmdd = ist_now.strftime("%m-%d")

STATE_FILE = BASE_DIR / "schedule_state.json"
state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {
    "start_date": ist_today, "posted_titles": [], "used_bg_ids": [], "used_music_sigs": [],
    "last_emotion": "", "last_format": "", "festival_posted_date": "", "vara_posted_date": "",
    "format_rotation": 0, "emotion_history": [], "hook_variations_used": []
}
for k in ("posted_titles", "used_bg_ids", "used_music_sigs", "emotion_history", "hook_variations_used"):
    state.setdefault(k, [])

day_num = (ist_now.date() - datetime.date.fromisoformat(state["start_date"])).days + 1
utc_hour = datetime.datetime.now(datetime.timezone.utc).hour
if os.getenv("GITHUB_EVENT_NAME") == "schedule" and day_num <= 2 and utc_hour not in (7, 14):
    print(f"Day {day_num} (2x/day phase): skipping slot at {utc_hour:02d}:00 UTC.")
    sys.exit(0)

# 2. Indian Holidays, Festivals & Hindu Tithi Specials (2026-2027)
FESTIVALS = {
    "2026-12-01": ("Kaal Bhairav Jayanti (Kalabhairava Ashtami)", "temple diya night spiritual lamp",
                   "On this sacred Kaal Bhairav Ashtami,\nmay the Guardian of Time remove every hidden fear,\nprotect your peace, and give you courage to walk away from all negativity."),
    "2026-12-30": ("Masik Kalashtami", "evening diya lamp temple",
                   "Time heals what ego cannot.\nRelease anger, attachment, and fear tonight—\nand trust divine protection over your path."),
    "12-25": ("Christmas", "christmas lights warm cozy couple",
              "This Christmas, may the warmth you give to others\nfind its way back to your own heart,\nwrapped in peace, love, and someone who truly stays."),
    "01-01": ("New Year", "fireworks night sky celebration",
              "Leave behind everyone who made you question your worth.\nMay this New Year bring you a love that feels calm,\ncertain, and completely yours."),
    "2027-01-15": ("Makar Sankranti & Pongal", "kites colorful sky sunrise",
                   "Like kites rising against the winter sky,\nmay your heart let go of old heaviness\nand welcome brighter mornings with people who care."),
    "01-26": ("Republic Day", "india flag sunrise sky",
              "Freedom is not just a word on a calendar—\nit is also choosing peace over toxic ties\nand respecting every heart you meet."),
    "02-14": ("Valentine's Day", "romantic couple sunset beach",
              "Real love is not loud gifts once a year.\nIt is the quiet effort on ordinary Tuesdays,\nthe patience in hard moments, and choosing each other daily."),
    "2027-03-06": ("Maha Shivaratri", "peaceful night moon mountains",
                   "On this quiet sacred night,\nmay you find the strength to release what hurts\nand the calm to trust what is meant for you."),
    "2027-03-10": ("Eid Mubarak", "crescent moon lantern night",
                   "Eid Mubarak.\nMay this blessed day fill your home with warmth,\nheal unspoken wounds, and bring your loved ones closer."),
    "2027-03-22": ("Happy Holi", "holi colors celebration joy",
                   "May this Holi wash away every silent hurt\nand paint your life with people whose love\nnever fades when the colors do."),
    "2027-04-07": ("Ugadi & Gudi Padwa", "fresh spring flowers sunrise",
                   "A new year begins.\nMay every sweet and bitter chapter ahead\nteach you deeper love and unshakable peace."),
    "08-15": ("Independence Day", "sunrise mountains freedom",
              "Happy Independence Day.\nMay you always have the courage to protect your peace\nand build relationships rooted in respect."),
    "2027-08-17": ("Raksha Bandhan", "warm family celebration lamps",
                   "Some bonds don't need daily calls to stay unbreakable.\nSend this to the sibling who always had your back."),
    "2027-08-25": ("Krishna Janmashtami", "peacock feather flute aesthetic",
                   "True love never demands control—\njust like devotion, it brings peace even in silence."),
    "2027-09-04": ("Ganesh Chaturthi", "festive marigold flowers lamps",
                   "May Bappa remove every obstacle between your heart\nand the peace, love, and clarity you deserve."),
    "2027-10-09": ("Happy Dussehra", "golden sunset sky warm",
                   "Every ending makes room for light.\nLet go of yesterday's battles and step into a gentler chapter."),
    "2027-10-18": ("Karwa Chauth", "full moon night romantic",
                   "Under tonight's moonlight,\nmay the person you pray for always be the one\nwho protects your smile every day."),
    "2027-10-29": ("Happy Diwali", "diwali diyas warm bokeh lights",
                   "May this Diwali light up every quiet corner of your heart\nand keep you surrounded by people\nwho never dim your glow."),
}

VARA_THEMES = {
    0: ("Somavara — Lord Shiva & Chandra", "calm moonlit lake night",
        "On this Somavara, may Lord Shiva calm every restless thought\nand bless your heart with deep emotional peace."),
    1: ("Mangalavara — Courage & Protection", "warm temple lamp glow",
        "On this Mangalavara, remember:\nstrength is not shouting louder—it is staying fearless\nwhile protecting your peace."),
    2: ("Budhavara — Lord Ganesha Wisdom", "peaceful morning sunlight nature",
        "May Lord Ganesha clear every unspoken misunderstanding today\nand guide your words with clarity and kindness."),
    3: ("Guruvara — Trusting Divine Timing", "golden sunrise clouds sky",
        "On this Guruvara, stop rushing what is meant for you.\nWhat is written for your heart will arrive at the right moment."),
    4: ("Shukravara — Love & Grace", "warm flowers sunset aesthetic",
        "On this Shukravara, cherish the souls who bring warmth,\nharmony, and quiet grace into your everyday life."),
    5: ("Shanivara — Karma & Letting Go", "quiet twilight sky stars",
        "On this Shanivara, leave karma to time.\nDo good, stay honest, and release anyone who mistreated your pure heart."),
    6: ("Ravivara — Surya Dev Renewal", "bright sunrise ocean horizon",
        "As Surya rises this Ravivara,\nleave yesterday's heaviness behind and step into warmth and hope."),
}

# 3. Hook Templates - imported from hooks.py for consistency
import hooks
HOOK_TEMPLATES = hooks.HOOK_TEMPLATES

# Retention mechanics per format
RETENTION_MECHANICS = {
    "collage_grid": {"duration": 9.5, "zoom_speed": 0.0004, "fade_in": 0.0, "loop_seamless": True},
    "sunset_sky": {"duration": 11.0, "zoom_speed": 0.0005, "fade_in": 0.5, "loop_seamless": False},
    "parchment_journal": {"duration": 14.0, "zoom_speed": 0.0003, "fade_in": 0.6, "loop_seamless": False},
    "doodle": {"duration": 10.5, "zoom_speed": 0.0006, "fade_in": 0.5, "loop_seamless": False},
    "series": {"duration": 13.5, "zoom_speed": 0.0002, "fade_in": 0.5, "loop_seamless": False},
    "pov": {"duration": 8.5, "zoom_speed": 0.0008, "fade_in": 0.3, "loop_seamless": True},
}

QUERY_POOL = {
    "romantic":   ["couple sunset silhouette", "cherry blossom aesthetic", "warm candle lights", "golden hour beach walk"],
    "trust":      ["cozy coffee rain window", "starry night couple", "warm fireplace aesthetic", "autumn forest path"],
    "healing":    ["calm ocean waves sunrise", "misty mountain dawn", "sunlight through leaves", "peaceful lake reflection"],
    "heartbreak": ["rainy city night neon", "lonely street rain", "stormy clouds twilight", "raindrops window bokeh"],
    "missing":    ["night driving city lights", "moonlight clouds sky", "twilight city skyline", "train window evening"],
}

# 4. CONTENT LIBRARY - 25 unique posts across 6 formats (expanded for 30-day variety)
CONTENT = [
    # --- VIRAL SCRAPBOOK COLLAGE GRID (8 posts) ---
    {"format": "grid", "emotion": "love",
     "query": "romantic couple illustration",
     "panel_queries": ["couple holding hands illustration", "cute couple anime cozy", "couple hug sunset art", "love letter aesthetic", "couple rain umbrella art", "couple stargazing illustration"],
     "cover": "Dreams that feel too good\nto ever come true :)",
     "cta": "Tag someone you wish this was with..."},
    {"format": "grid", "emotion": "love",
     "query": "cute couple aesthetic art",
     "panel_queries": ["couple cooking together art", "holding hands close up", "couple forehead kiss art", "coffee date couple illustration", "couple walking sunset art", "cute love doodle"],
     "cover": "The little things only\nthe right person notices",
     "cta": "Save this for your future person."},
    {"format": "grid", "emotion": "missing",
     "query": "couple longing night illustration",
     "panel_queries": ["couple under moon art", "late night window rain art", "couple train station art", "empty bench sunset art", "hand holding rose illustration", "couple silhouette starry sky"],
     "cover": "I have everything now,\nexcept peace without you :)",
     "cta": "Send this to the one you miss at 2 AM."},
    {"format": "grid", "emotion": "love",
     "query": "wholesome couple art",
     "panel_queries": ["couple laughing together art", "couple bike ride sunset", "couple sharing headphones art", "cute couple winter cozy art", "couple flower bouquet art", "couple hugging warm light"],
     "cover": "POV: You finally found\nyour calm after the chaos",
     "cta": "Manifesting this kind of soft love."},
    {"format": "grid", "emotion": "healing",
     "query": "soft aesthetic couple art",
     "panel_queries": ["couple comforting hug art", "gentle hands holding art", "couple sitting rooftop night", "warm tea rainy window art", "couple walking beach art", "cute heart doodle art"],
     "cover": "I just want someone\nI can break down in front of",
     "cta": "Save if you just want peace, not drama."},
    {"format": "grid", "emotion": "loyalty",
     "query": "eternal love couple illustration",
     "panel_queries": ["old couple holding hands art", "couple wedding hands henna", "couple promise pinky art", "couple dancing warm light", "couple temple sunset art", "love notes notebook art"],
     "cover": "Not a temporary trend,\nI want a lifetime with you",
     "cta": "Share with the one you chose forever."},
    {"format": "grid", "emotion": "missing",
     "query": "nostalgic couple illustration",
     "panel_queries": ["couple childhood friends art", "couple sharing umbrella rain", "polaroid memories aesthetic", "couple sunset balcony art", "couple writing letters art", "warm lamp night room art"],
     "cover": "Some people only stay\nbeautiful in memories :)",
     "cta": "Drop a heart if this hit too close."},
    {"format": "grid", "emotion": "love",
     "query": "cozy couple illustration",
     "panel_queries": ["couple grocery walk art", "couple movie night cozy", "couple tying hair illustration", "couple sharing food art", "couple holding shoes cute", "couple matching bracelets art"],
     "cover": "Bare minimum? No,\nThis is how love should feel",
     "cta": "Send this without saying a word."},

    # --- SUNSET SKY (Raw Emotional Confessions) ---
    {"format": "scenic", "emotion": "healing", "query": "woman sunset ocean beach back",
     "cover": "The scariest part about healing is realizing\njust how much disrespect you used to call love",
     "cta": "Read that twice. Send this to someone who needs this wake-up call today."},
    {"format": "scenic", "emotion": "missing", "query": "person ocean sunset silhouette",
     "cover": "You don't miss them.\nYou miss who you thought they were\nbefore they showed you who they actually are.",
     "cta": "Save this for the nights you feel like texting back."},
    {"format": "scenic", "emotion": "romantic", "query": "couple beach sunset silhouette",
     "cover": "When it's real, you won't have to beg for replies,\ndecode mixed signals, or cry yourself to sleep.\nIt will just feel peaceful.",
     "cta": "Send this to the person who gives you peace."},
    {"format": "scenic", "emotion": "trust", "query": "golden hour hills silhouette",
     "cover": "A relationship gets ten times stronger\nthe day both people realize\nlistening matters more than winning the argument.",
     "cta": "Send this to someone you want to grow with forever."},
    {"format": "scenic", "emotion": "heartbreak", "query": "rainy window city lights night",
     "cover": "Closure isn't them apologizing.\nIt's you accepting they never will\nand choosing peace anyway.",
     "cta": "Save this. Read it every time you want to reach out."},
    {"format": "scenic", "emotion": "healing", "query": "sunrise mountains mist peaceful",
     "cover": "You're not behind in life.\nYou're exactly where you need to be\nto meet the people meant for you.",
     "cta": "Send this to someone who feels left behind."},

    # --- PARCHMENT JOURNAL (Long-Form Watch-Time Letters) ---
    {"format": "text_card", "emotion": "heartbreak",
     "cover": "Read This When You Feel Hard To Love",
     "stanzas": [
         "Sometimes you look at everyone else's love stories and quietly wonder what is wrong with you.",
         "Why is it so effortless for others to be chosen, protected, and understood without having to beg?",
         "Here is the truth nobody tells you: you were never hard to love—you were just giving your whole heart to people who only knew how to take.",
         "The right person will never make basic affection feel like a reward you have to earn."
     ],
     "cta": "Save this and send it to a friend who doubts their worth."},
    {"format": "text_card", "emotion": "missing",
     "cover": "The 2 AM Honesty Nobody Admits",
     "stanzas": [
         "It is strange how you can go all day smiling, working, and acting completely fine.",
         "Then 2 AM hits, the room goes quiet, and one memory undoes weeks of pretending you moved on.",
         "You don't even want the chaos back—you just wish things had ended with the same kindness they started with.",
         "Take a deep breath. Healing is not linear, and missing someone does not mean going back."
     ],
     "cta": "Send this to someone awake overthinking tonight."},
    {"format": "text_card", "emotion": "romantic",
     "cover": "What Real Love Actually Looks Like",
     "stanzas": [
         "Real love is not butterflies and dramatic promises that disappear in two weeks.",
         "It is someone checking if you reached home safely, remembering what makes you anxious, and staying calm when you shut down.",
         "It is feeling completely safe to be quiet, messy, and imperfect without fearing they will leave.",
         "If you found someone like that, hold on tight—they are rare."
     ],
     "cta": "Send this to the person who does this for you without even trying."},
    {"format": "text_card", "emotion": "healing",
     "cover": "The Day Everything Changed For Me",
     "stanzas": [
         "The moment I stopped chasing people who were unsure about me, my whole life became calmer.",
         "I realized I didn't lose anyone—I just stopped abandoning myself to keep someone else comfortable.",
         "Silence used to terrify me. Now it feels like self-respect.",
         "Never shrink your heart just to fit inside someone else's convenience."
     ],
     "cta": "Drop a heart if you're in your self-respect era—and share this."},
    {"format": "text_card", "emotion": "trust",
     "cover": "What I Wish I Knew Before My Last Relationship",
     "stanzas": [
         "Love doesn't fix people. People fix people—when they want to.",
         "Potential is not a partner. Patterns are. Watch what they do, not what they say.",
         "If you have to convince someone to choose you, you've already lost yourself.",
         "The right love feels like coming home to yourself, not losing yourself."
     ],
     "cta": "Save this for the next time you doubt your standards."},

    # --- DOODLE COUPLE (Warm Viral Confessions) ---
    {"format": "handwritten", "emotion": "romantic", "query": "couple sunset anime illustration love",
     "cover": "Out of 8 billion people,\nmy favorite sound is still your laugh",
     "cta": "Send this to the person whose laugh fixes your whole day."},
    {"format": "handwritten", "emotion": "trust", "query": "couple night stars sky aesthetic",
     "cover": "I don't want a perfect love.\nI just want us never giving up on each other.",
     "cta": "Tag or send this to your forever person."},
    {"format": "handwritten", "emotion": "romantic", "query": "couple rain umbrella street aesthetic",
     "cover": "Notice who stays gentle with you\neven when you're hard to handle.\nKeep them forever.",
     "cta": "Send this to the one who never gave up on you."},
    {"format": "handwritten", "emotion": "missing", "query": "aesthetic pastel clouds twilight sky",
     "cover": "Distance is hard, but losing you\nwould be a hundred times harder.",
     "cta": "Send this to someone you miss across the miles right now."},
    {"format": "handwritten", "emotion": "healing", "query": "cozy room warm lighting aesthetic couple",
     "cover": "The green flag nobody talks about:\nThey make you feel safe enough to be boring.",
     "cta": "Send this to the person who makes ordinary days feel special."},

    # --- 4-SLIDE SERIES (Save-Bait Checklists) ---
    {"format": "countdown_list", "emotion": "trust", "c1": (18, 12, 28), "c2": (64, 34, 62), "accent": (253, 224, 171),
     "cover": "4 Silent Signs Someone Is Obsessed With You",
     "points": [("01", "They notice when your tone changes", "Even over text, they immediately ask if something is wrong."),
                ("02", "They remember tiny details", "Your favorite snack, your stress triggers, things you mentioned once."),
                ("03", "They make time even when busy", "Nobody is ever too busy for someone they genuinely want."),
                ("04", "They look at you when everyone laughs", "In a crowded room, their eyes still find yours first.")],
     "cta": "Send this to the person who does #4—or comment which sign hit hardest (1-4)."},
    {"format": "countdown_list", "emotion": "heartbreak", "c1": (10, 15, 35), "c2": (30, 48, 84), "accent": (186, 230, 253),
     "cover": "4 Brutal Truths You Learn After Heartbreak",
     "points": [("01", "If they wanted to, they would", "Mixed signals are just a polite way of saying no."),
                ("02", "Apologies without change are manipulation", "Watch patterns, not sweet paragraphs."),
                ("03", "You can't love someone into loving you", "Giving more never fixes someone who isn't ready."),
                ("04", "Losing the wrong person is protection", "Time always proves why it didn't work out.")],
     "cta": "Which truth took you longest to learn? Comment 1, 2, 3, or 4 and share this."},
    {"format": "countdown_list", "emotion": "healing", "c1": (8, 32, 36), "c2": (22, 78, 82), "accent": (153, 246, 228),
     "cover": "4 Boundaries That Protect Your Heart",
     "points": [("01", "Never explain your worth twice", "The right person sees your value without a presentation."),
                ("02", "Match effort, not potential", "Date who they are today, not who they might become."),
                ("03", "Walk away from hot-and-cold love", "Peaceful love never keeps you guessing."),
                ("04", "Stop apologizing for having standards", "Asking for basic respect is never asking for too much.")],
     "cta": "Save this before you forget—and send #2 to a friend who needs it."},
    {"format": "countdown_list", "emotion": "romantic", "c1": (42, 10, 32), "c2": (110, 26, 68), "accent": (255, 182, 193),
     "cover": "4 Green Flags That Beat Looks Every Time",
     "points": [("01", "Emotional maturity during fights", "They talk it out instead of disappearing for days."),
                ("02", "Consistent reassurance", "They never let overthinking grow in silence."),
                ("03", "Respecting your boundaries", "When you say no, they listen without guilt-tripping."),
                ("04", "Clarity and honesty", "You never have to play detective with their intentions.")],
     "cta": "Send this to someone who has all 4 green flags. Which one is #1 for you?"},
    {"format": "countdown_list", "emotion": "missing", "c1": (20, 18, 40), "c2": (70, 50, 90), "accent": (220, 200, 255),
     "cover": "4 Signs They Still Think About You",
     "points": [("01", "They watch your stories instantly", "Even months later, your name is first on their list."),
                ("02", "They bring up old memories", "Random 'remember when' texts at 11 PM."),
                ("03", "They haven't removed your photos", "Some chapters stay open even when the book is closed."),
                ("04", "Mutual friends mention them asking", "They still ask about you through other people.")],
     "cta": "Save this. Send it to the one who came to mind on #1."},

    # --- 2-BEAT POV HOOK (Looping Punchlines) ---
    {"format": "cinematic_zoom", "emotion": "heartbreak", "c1": (16, 16, 28), "c2": (48, 42, 74), "accent": (199, 210, 254),
     "cover": "The saddest part of growing up is...",
     "payoff": "watching someone you promised forever to slowly turn into a stranger.",
     "cta": "Send this to someone who felt this."},
    {"format": "cinematic_zoom", "emotion": "healing", "c1": (12, 28, 38), "c2": (36, 72, 92), "accent": (167, 243, 208),
     "cover": "One day it won't hurt anymore...",
     "payoff": "you'll just smile and feel grateful you survived what almost broke you.",
     "cta": "Save this for better days—and send it to a friend healing right now."},
    {"format": "cinematic_zoom", "emotion": "missing", "c1": (22, 14, 38), "c2": (68, 42, 94), "accent": (233, 213, 255),
     "cover": "It's crazy how one person...",
     "payoff": "can be the reason you smile at your phone and also the reason you overthink at 3 AM.",
     "cta": "Send this to someone who knows exactly who came to mind."},
    {"format": "cinematic_zoom", "emotion": "trust", "c1": (30, 18, 14), "c2": (86, 52, 34), "accent": (253, 230, 138),
     "cover": "Don't look for someone perfect...",
     "payoff": "look for someone who refuses to walk away when things get imperfect.",
     "cta": "Tag or send this to your person today."},
    {"format": "cinematic_zoom", "emotion": "romantic", "c1": (35, 15, 30), "c2": (95, 35, 70), "accent": (255, 200, 180),
     "cover": "The best relationships don't start with butterflies...",
     "payoff": "they start with 'I feel safe with you' and never stop proving it.",
     "cta": "Send this to your safe person."},
]

# 5. Select Today's Post with smarter rotation
fest = FESTIVALS.get(ist_today) or FESTIVALS.get(ist_mmdd)
if fest and state.get("festival_posted_date") != ist_today:
    fname, fquery, fquote = fest
    post = {
        "format": "scenic", "emotion": "healing", "query": fquery,
        "cover": f"✨ {fname} ✨\n\n{fquote}",
        "cta": f"Wishing you and your loved ones a peaceful {fname}. Share this with someone special today!",
        "festival": fname,
    }
    state["festival_posted_date"] = ist_today
    print(f"[Festival Special] {fname}")
elif state.get("vara_posted_date") != ist_today:
    vname, vquery, vquote = VARA_THEMES[ist_now.weekday()]
    post = {
        "format": "scenic", "emotion": "healing", "query": vquery,
        "cover": f"{vname}\n\n{vquote}",
        "cta": "Type Amen / Om Namah Shivaya or send this blessing to someone you care about today.",
        "festival": vname.split("—")[0].strip(),
    }
    state["vara_posted_date"] = ist_today
    print(f"[Hindu Vara Special] {vname}")
else:
    def viral_score(item):
        score = 30
        if any(k in item["cta"].lower() for k in ("send", "tag", "share", "comment", "save")):
            score += 35
        if item["cover"] not in state["posted_titles"]:
            score += 20
        if item["format"] != state.get("last_format", ""):
            score += 15
        if item["emotion"] not in state.get("emotion_history", [])[-3:]:
            score += 10
        # Prefer formats not used recently
        recent_formats = [s.get("format", "") for s in state.get("recent_posts", [])[-5:]]
        if item["format"] not in recent_formats:
            score += 10
        # Cap score at 100
        score = min(score, 100)
        return score

    # Load format metrics and use weighted random selection
    format_scores = load_format_metrics()
    selected_format = select_format_weighted_random(state, format_scores)

    if selected_format:
        # Filter CONTENT to only items with the selected format
        format_content = [s for s in CONTENT if s["format"] == selected_format and s["format"] in ENABLED_FORMATS]
        if format_content:
            # Pick best scoring content for this format
            best_score, post = max(((viral_score(s), s) for s in format_content), key=lambda x: x[0])
            print(f"[Format Select] Using weighted random format: {selected_format} | Viral Score: {best_score}/100")
        else:
            print(f"[Format Select] No content for selected format {selected_format}, falling back to viral_score")
            selected_format = None

    if not selected_format:
        # Fallback to original viral_score ranking
        ranked = sorted(((viral_score(s), s) for s in CONTENT), key=lambda x: x[0], reverse=True)
        best_score, post = ranked[0]
        print(f"[Viral Validator] Format: {post['format'].upper()} | Emotion: {post['emotion']} | Score: {best_score}/100")

    # Track for rotation
    state["last_emotion"], state["last_format"] = post["emotion"], post["format"]
    state.setdefault("recent_posts", []).append({"format": post["format"], "emotion": post["emotion"], "cover": post["cover"]})
    if len(state["recent_posts"]) > 10:
        state["recent_posts"] = state["recent_posts"][-10:]
    if post["cover"] not in state["posted_titles"]:
        state["posted_titles"].append(post["cover"])
    if len(state["posted_titles"]) >= len(CONTENT):
        state["posted_titles"] = [post["cover"]]

    # +++ Only proceed with formats that have full renderers
    if post["format"] not in ENABLED_FORMATS:
        print(f"[SKIP] Format '{post['format']}' not in enabled formats list; selecting alternative.")
        enabled_content = [s for s in CONTENT if s["format"] in ENABLED_FORMATS]
        if enabled_content:
            best_score, post = max(((viral_score(s), s) for s in enabled_content), key=lambda x: x[0])
            print(f"[Fallback] Selected enabled format: {post['format']}")
        else:
            print("[FATAL] No enabled formats available with content remaining.")
            sys.exit(1)

    # Relax emotion filter if needed: ensure we always have a candidate
    if post["format"] not in ENABLED_FORMATS:
        print("[FATAL] Could not resolve to an enabled format.")
        sys.exit(1)

# 6. Hook Selection - pick unused hook for format
hooks_for_format = HOOK_TEMPLATES.get(post["format"], [])
if not hooks_for_format:
    # Fall back to all available hooks
    hooks_for_format = [h for hs in HOOK_TEMPLATES.values() for h in hs]
available_hooks = [h for h in hooks_for_format if h not in state.get("hook_variations_used", [])]
selected_hook = random.choice(available_hooks or hooks_for_format)
state.setdefault("hook_variations_used", []).append(selected_hook)
if len(state["hook_variations_used"]) > len(hooks_for_format):
    state["hook_variations_used"] = [selected_hook]
print(f"[Hook Selected] {selected_hook}")

title_clean = post["cover"].replace("\n", " ").strip()
fest_tag = f" #{re.sub(r'[^A-Za-z0-9]', '', post['festival'])}" if post.get("festival") else ""
# Enhanced caption with hook
caption = f"{selected_hook}\n\n{title_clean}\n\n{post['cta']}\n\n#lovequotes #relationships #{post['emotion']}{fest_tag} #reels #shorts #viral"
pixabay_key = os.getenv("PIXABAY_API_KEY", "").strip()
query = post.get("query") or random.choice(QUERY_POOL[post["emotion"]])

# 7. Dynamic Live Trending Hashtags with caching
TRENDING_SEEDS = {
    "healing": ["healing quotes shorts", "heartbreak quotes", "self love quotes"],
    "missing": ["missing someone quotes", "late night thoughts", "deep love quotes"],
    "love": ["love quotes shorts", "romantic couple status", "true love quotes"],
    "closure": ["letting go quotes", "moving on quotes", "relationship advice"],
    "loyalty": ["loyalty quotes", "real love quotes", "couple goals quotes"],
    "hindu": ["sanatan dharma status", "hindu mythology shorts", "vedic astrology today"],
}

FALLBACK_HASHTAGS = {
    "healing": ("#lovequotes2026 #heartfelt2026 #healingjourney #emotionalquotes #viralreels", ["Shorts", "love quotes", "healing quotes", "viral shorts"]),
    "missing": ("#lovequotes2026 #lovenotes #missingyou #deepquotes #viralreels", ["Shorts", "missing you", "love quotes", "viral shorts"]),
    "love": ("#lovequotes2026 #heartfelt2026 #couplegoals #trueloveexists #viralreels", ["Shorts", "love quotes", "romantic quotes", "viral shorts"]),
    "closure": ("#heartfelt2026 #lettinggo #selfworth #relationshipquotes #viralreels", ["Shorts", "letting go", "closure", "viral shorts"]),
    "loyalty": ("#lovequotes2026 #lovenotes #reallove #relationshipgoals #viralreels", ["Shorts", "loyalty", "true love", "viral shorts"]),
    "hindu": ("#sanatandharma #hinduism #vedicastrology #dailyrashifal #viralreels", ["Shorts", "Sanatan Dharma", "Hinduism", "Vedic astrology", "viral shorts"]),
}

OUTPUT_FILE = BASE_DIR / "final_short.mp4"
THUMBNAIL_FILE = BASE_DIR / "thumbnail.jpg"
FRAME_FILE = BASE_DIR / "collage_frame.jpg"
FRESH_BG_FILE = BASE_DIR / "fresh_bg.jpg"
BG_VIDEO_FILE = BASE_DIR / "bg.mp4"
MUSIC_FILE = BASE_DIR / "music.wav"
HASHTAG_CACHE_FILE = BASE_DIR / "hashtag_cache.json"
CLIENT_SECRETS_FILE = BASE_DIR / "client_secrets.json"
TOKEN_FILE = BASE_DIR / "token.json"
hashtag_cache = json.loads(HASHTAG_CACHE_FILE.read_text(encoding="utf-8")) if HASHTAG_CACHE_FILE.exists() else {}

def _to_hashtag(phrase):
    cleaned = re.sub(r"[^a-zA-Z0-9]", "", phrase.lower())
    return f"#{cleaned}" if 3 <= len(cleaned) <= 28 else ""

def fetch_live_trending_tags(emotion_or_cat="love"):
    import json, os, random, xml.etree.ElementTree as ET
    import requests

    key = (emotion_or_cat or "love").lower()
    if key not in TRENDING_SEEDS:
        key = "hindu" if any(w in key for w in ("vara", "festival", "hindu", "jayanti")) else "love"

    cache_key = f"{key}_{ist_today}"
    if cache_key in hashtag_cache:
        print(f"[Cache] Using cached hashtags for {key}")
        return hashtag_cache[cache_key]

    # 1. LIVE INTERNET SEARCH via Gemini + Google Search Grounding
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key:
        niche = "Hindu mythology, Sanatan Dharma & Vedic astrology" if key == "hindu" else f"viral {key}, love & relationship quotes"
        prompt = (
            f"Search the internet right now for the top trending Instagram Reels and YouTube Shorts hashtags today "
            f"for {niche} in India and worldwide. "
            f"Return ONLY valid JSON: "
            f'{{"ig_hashtags": ["#tag1", "#tag2", "#tag3", "#tag4", "#tag5"], '
            f'"yt_tags": ["tag1", "tag2", "tag3", "tag4", "tag5", "tag6", "tag7", "tag8", "tag9", "tag10"]}} '
            f"(5 best high-reach + trending hashtags for Instagram Reels, 10 trending keywords for YouTube Shorts)."
        )
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}",
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "tools": [{"google_search": {}}],
                },
                timeout=15,
            )
            if r.status_code == 200:
                parts = r.json()["candidates"][0]["content"]["parts"]
                txt = "\n".join(pt.get("text", "") for pt in parts)
                m = re.search(r"\{.*\}", txt, re.DOTALL)
                if m:
                    data = json.loads(m.group(0))
                    ig_list = [t if t.startswith("#") else f"#{t}" for t in data.get("ig_hashtags", []) if isinstance(t, str)][:5]
                    yt_list = [str(t).lstrip("#").strip()[:40] for t in data.get("yt_tags", []) if isinstance(t, str)][:12]
                    if len(ig_list) >= 3 and len(yt_list) >= 3:
                        ig_str = " ".join(ig_list)
                        hashtag_cache[cache_key] = (ig_str, yt_list)
                        HASHTAG_CACHE_FILE.write_text(json.dumps(hashtag_cache, indent=2), encoding="utf-8")
                        print(f"[OK] LIVE Google-Search trending hashtags ({key}): {ig_str}")
                        return ig_str, yt_list
        except Exception as e:
            print(f"[WARN] Live Google-Search hashtags fallback: {e}")

    # 2. Fallback: Live YouTube Suggest + Google Trends India RSS
    live_phrases, rss_trends = [], []
    seed = random.choice(TRENDING_SEEDS[key])
    try:
        r = requests.get(
            "https://suggestqueries.google.com/complete/search",
            params={"client": "firefox", "ds": "yt", "hl": "en", "gl": "IN", "q": seed},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=6,
        )
        if r.status_code == 200:
            live_phrases.extend([s for s in json.loads(r.text)[1] if isinstance(s, str)][:6])
    except Exception:
        pass
    try:
        r = requests.get("https://trends.google.com/trending/rss?geo=IN", headers={"User-Agent": "Mozilla/5.0"}, timeout=6)
        if r.status_code == 200:
            root = ET.fromstring(r.text)
            for item in root.findall(".//item/title")[:5]:
                if item.text and item.text.isascii():
                    rss_trends.append(item.text.strip())
    except Exception:
        pass

    ig_list = []
    for ph in live_phrases:
        ht = _to_hashtag(ph)
        if ht and ht not in ig_list:
            ig_list.append(ht)
        if len(ig_list) >= 3:
            break
    base_ig, base_yt = FALLBACK_HASHTAGS[key]
    for fb in base_ig.split():
        if fb not in ig_list:
            ig_list.append(fb)
        if len(ig_list) >= 5:
            break
    ig_str = " ".join(ig_list[:5])
    yt_tags = list(dict.fromkeys([t[:40] for t in (base_yt + live_phrases + rss_trends) if t]))[:12]
    hashtag_cache[cache_key] = (ig_str, yt_tags)
    HASHTAG_CACHE_FILE.write_text(json.dumps(hashtag_cache, indent=2), encoding="utf-8")
    print(f"[OK] Dynamic trending hashtags ({key}): {ig_str}")
    return ig_str, yt_tags

def get_trending_tags(emotion_or_cat="love"):
    return fetch_live_trending_tags(emotion_or_cat)

def load_font(size, italic=False, bold=True):
    if italic:
        paths = ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf"]
    elif bold:
        paths = ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
    else:
        paths = ["/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    for p in paths:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

def draw_safe_lines(draw, text, y_start, max_w=820, max_h=620, start_size=44, italic=False, bold=False, fill=(34, 26, 30)):
    for size in range(start_size, 24, -2):
        font = load_font(size, italic=italic, bold=bold)
        lines = []
        for para in text.split("\n"):
            p_clean = para.strip()
            if not p_clean:
                lines.append("")
                continue
            words, cur = p_clean.split(), ""
            for w in words:
                cand = f"{cur} {w}".strip()
                if draw.textbbox((0, 0), cand, font=font)[2] <= max_w:
                    cur = cand
                else:
                    if cur: lines.append(cur)
                    cur = w
            if cur: lines.append(cur)
        line_h = int(size * 1.35)
        total_h = len(lines) * line_h
        max_line_w = max((draw.textbbox((0, 0), ln, font=font)[2] for ln in lines if ln), default=0)
        if max_line_w <= max_w and total_h <= max_h:
            y = y_start
            for ln in lines:
                if ln:
                    bbox = draw.textbbox((540, y), ln, font=font, anchor="mm")
                    assert bbox[0] >= 100 and bbox[2] <= 980, f"FAIL: Text clipped X {bbox}"
                    draw.text((540, y), ln, fill=fill, font=font, anchor="mm")
                y += line_h
            print(f"[Layout Validator] PASS: {len(lines)} lines, max width {max_line_w}px/{max_w}px, font {size}px")
            return y
    raise RuntimeError("FAIL: Text exceeded safe bounds even at minimum font size.")

def fetch_unique_pixabay_image(q, img_type="photo"):
    if not pixabay_key:
        return None
    for t_mode in (img_type, "photo", "illustration"):
        res = requests.get("https://pixabay.com/api/", params={"key": pixabay_key, "q": q, "image_type": t_mode, "per_page": 25}, timeout=25).json()
        hits = [h for h in res.get("hits", []) if str(h["id"]) not in state["used_bg_ids"]] or res.get("hits", [])
        if hits:
            pick = random.choice(hits)
            state["used_bg_ids"] = (state["used_bg_ids"] + [str(pick["id"])])[-500:]
            p = FRESH_BG_FILE
            p.write_bytes(requests.get(pick["largeImageURL"], timeout=40).content)
            print(f"[Pixabay Image] Unique {t_mode} ID {pick['id']} ({q})")
            return p
    return None

def fetch_unique_pixabay_video(q):
    if not pixabay_key:
        return None
    res = requests.get("https://pixabay.com/api/videos/", params={"key": pixabay_key, "q": q, "per_page": 25}, timeout=25).json()
    hits = [h for h in res.get("hits", []) if str(h["id"]) not in state["used_bg_ids"]] or res.get("hits", [])
    if hits:
        pick = random.choice(hits)
        state["used_bg_ids"] = (state["used_bg_ids"] + [str(pick["id"])])[-500:]
        vids = pick["videos"]
        p = BG_VIDEO_FILE
        p.write_bytes(requests.get((vids.get("large") or vids.get("medium") or vids.get("small"))["url"], timeout=60).content)
        print(f"[Pixabay Video] Unique video ID {pick['id']} ({q})")
        return p
    return None

# 8. Unique Hooked Music Engine with format-specific durations
mechanics = RETENTION_MECHANICS.get(post["format"], {"duration": 10.5})
DUR = mechanics["duration"]
music_dir = Path("music")
mp3s = sorted(music_dir.glob("*.mp3")) if music_dir.exists() else []
unused_mp3s = [m for m in mp3s if m.name not in state["used_music_sigs"]]
audio_input = random.choice(unused_mp3s or mp3s) if mp3s else None

if audio_input:
    state["used_music_sigs"] = (state["used_music_sigs"] + [audio_input.name])[-20:]
else:
    PROGRESSIONS = [
        ("Am-F-C-G", [[57,60,64,69], [53,57,60,64], [48,55,60,64], [55,59,62,67]], [76,74,72,71,72,76,79,76]),
        ("Fmaj-G-Em-Am", [[53,57,60,64], [55,59,62,67], [52,55,59,64], [57,60,64,69]], [72,74,76,79,76,74,72,69]),
        ("Dm-Bb-F-C", [[50,53,57,62], [46,50,53,58], [53,57,60,65], [48,52,55,60]], [74,72,70,69,70,74,77,74]),
        ("Em-C-G-D", [[52,55,59,64], [48,52,55,60], [55,59,62,67], [50,54,57,62]], [76,74,71,67,71,74,78,76]),
    ]
    TIMBRES, BPMS, SHIFTS = ["felt_piano", "rhodes_bell", "warm_strings"], [66, 72, 78, 84], [-2, 0, 2, 4]
    for _ in range(12):
        prog_name, prog, mel = random.choice(PROGRESSIONS)
        timbre, bpm, shift = random.choice(TIMBRES), random.choice(BPMS), random.choice(SHIFTS)
        sig = f"{prog_name}_{timbre}_{bpm}_{shift}"
        if sig not in state["used_music_sigs"]:
            break
    state["used_music_sigs"] = (state["used_music_sigs"] + [sig])[-30:]
    SR, N = 48000, int(48000 * DUR)
    L, R = np.zeros(N), np.zeros(N)
    beat = 60.0 / bpm
    def mf(m): return 440.0 * (2.0 ** (((m + shift) - 69) / 12.0))
    def synth_note(buf, start_s, freq, dur_s, vel):
        i0 = int(start_s * SR); n = min(int(dur_s * SR), N - i0)
        if n <= 0: return
        lt = np.linspace(0, n / SR, n, endpoint=False)
        if timbre == "felt_piano":
            sig_a = (np.sin(2*np.pi*freq*lt) + 0.25*np.sin(4*np.pi*freq*lt)*np.exp(-lt*3.0)) * np.minimum(1.0, lt/0.02) * np.exp(-lt*1.1)
        elif timbre == "rhodes_bell":
            sig_a = (np.sin(2*np.pi*freq*lt) + 0.35*np.sin(6*np.pi*freq*lt)*np.exp(-lt*5.0)) * np.minimum(1.0, lt/0.01) * np.exp(-lt*1.4)
        else:
            sig_a = (0.6*np.sin(2*np.pi*freq*lt) + 0.4*np.sin(2*np.pi*(freq*1.004)*lt)) * np.minimum(1.0, lt/0.25) * np.exp(-lt*0.55)
        buf[i0:i0+n] += sig_a * vel
    step_t = beat * 0.75
    for step in range(int(DUR / step_t)):
        t0 = step * step_t
        ch = prog[(step // 4) % len(prog)]
        for j, m in enumerate(ch):
            synth_note(L if j % 2 == 0 else R, t0 + j * (beat * 0.18), mf(m), beat * 2.0, 0.20)
            synth_note(R if j % 2 == 0 else L, t0 + j * (beat * 0.18), mf(m), beat * 2.0, 0.14)
        synth_note(L, t0, mf(mel[step % len(mel)]), beat * 1.6, 0.26)
        synth_note(R, t0, mf(mel[step % len(mel)]), beat * 1.6, 0.26)
        if t0 >= 3.1:
            bf = mf(ch[0] - 24)
            synth_note(L, t0, bf, beat * 2.2, 0.34); synth_note(R, t0, bf, beat * 2.2, 0.34)
            if step % 2 == 0:
                i0 = int(t0 * SR); kn = min(int(0.18 * SR), N - i0)
                if kn > 0:
                    kt = np.linspace(0, kn / SR, kn, endpoint=False)
                    kick = np.sin(2 * np.pi * (95 * np.exp(-kt * 18) + 38) * kt) * np.exp(-kt * 16) * 0.38
                    L[i0:i0+kn] += kick; R[i0:i0+kn] += kick
    stereo = np.stack([L, R], axis=1)
    if post["emotion"] in ("heartbreak", "missing"):
        rng = np.random.default_rng(int(time.time()))
        rain = rng.normal(0, 1, (N, 2)); ker = np.ones(16) / 16.0
        stereo[:, 0] += np.convolve(rain[:, 0], ker, mode="same") * 0.028
        stereo[:, 1] += np.convolve(rain[:, 1], ker, mode="same") * 0.028
    for ms, g in [(90, 0.32), (165, 0.18)]:
        sh = int(SR * ms / 1000)
        if sh < N:
            stereo[sh:, 0] += stereo[:-sh, 1] * g; stereo[sh:, 1] += stereo[:-sh, 0] * g
    stereo = (stereo / (np.max(np.abs(stereo)) + 1e-9) * 0.78 * 32767).astype(np.int16)
    with wave.open(str(MUSIC_FILE), "wb") as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(SR); wf.writeframes(stereo.tobytes())
    audio_input = MUSIC_FILE
    print(f"[Audio] Synthesized unique hooked track: {sig}")

# 9. Render Format with retention-optimized settings
def _draw_heart(draw, cx, cy, size=18, color=(188, 72, 68)):
    r = size // 2
    draw.ellipse([cx - size, cy - r, cx, cy + r], fill=color)
    draw.ellipse([cx, cy - r, cx + size, cy + r], fill=color)
    draw.polygon([(cx - size, cy + 2), (cx + size, cy + 2), (cx, cy + int(size * 1.45))], fill=color)

def _grade_cozy_panel(im, w, h):
    from PIL import Image, ImageEnhance, ImageOps, ImageDraw
    im = ImageOps.fit(im, (w, h), method=Image.Resampling.LANCZOS)
    im = ImageEnhance.Color(im).enhance(0.84)
    im = ImageEnhance.Contrast(im).enhance(0.98)
    im = ImageEnhance.Brightness(im).enhance(0.95)
    warm = Image.new("RGB", (w, h), (238, 216, 192))
    im = Image.blend(im, warm, 0.14)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w - 1, h - 1], outline=(78, 56, 44), width=5)
    _draw_heart(d, w - 34, 30, size=9, color=(188, 72, 68))
    return im

def _fetch_collage_panels(queries, count=6):
    import io, os, random, requests
    from PIL import Image, ImageStat

    api_key = os.environ.get("PIXABAY_API_KEY", "")
    banned = {"skull", "skeleton", "horror", "halloween", "zombie", "death", "scary", "blood", "goth", "creepy", "demon"}
    safe_fallback_queries = [
        "romantic couple sunset", "couple holding hands warm",
        "couple hug cozy light", "couple walking beach sunset",
        "couple coffee date warm", "romantic couple love aesthetic",
    ]
    all_q = list(queries) + safe_fallback_queries
    panels, seen = [], set()

    for q in all_q:
        if len(panels) >= count:
            break
        for img_type in ("photo", "illustration"):
            if len(panels) >= count:
                break
            try:
                r = requests.get(
                    "https://pixabay.com/api/",
                    params={
                        "key": api_key,
                        "q": q,
                        "image_type": img_type,
                        "safesearch": "true",
                        "per_page": 15,
                    },
                    timeout=10,
                )
                hits = r.json().get("hits", []) if r.status_code == 200 else []
                random.shuffle(hits)
                for h in hits:
                    hid = h.get("id")
                    tags = set(re.split(r"[,\s]+", (h.get("tags") or "").lower()))
                    if tags & banned:
                        continue
                    url = h.get("largeImageURL") or h.get("webformatURL")
                    if not url or hid in seen:
                        continue
                    img_r = requests.get(url, timeout=10)
                    if img_r.status_code == 200:
                        raw_im = Image.open(io.BytesIO(img_r.content))
                        if raw_im.mode in ("RGBA", "LA") or "transparency" in raw_im.info:
                            bg = Image.new("RGBA", raw_im.size, (242, 229, 215, 255))
                            im = Image.alpha_composite(bg, raw_im.convert("RGBA")).convert("RGB")
                        else:
                            im = raw_im.convert("RGB")
                        mean_luma = ImageStat.Stat(im.convert("L")).mean[0]
                        if mean_luma < 45 or mean_luma > 248:
                            continue
                        seen.add(hid)
                        panels.append(im)
                        break
            except Exception as e:
                print(f"[WARN] Collage panel fetch ({q}): {e}")
            if len(panels) >= count:
                break

    while len(panels) < count:
        panels.append(Image.new("RGB", (500, 650), (225, 206, 188)))
    return panels[:count]

def build_collage_grid_video(post, audio_path, out_path=None):
    import subprocess
    from PIL import Image, ImageDraw, ImageFont

    W, H = 1080, 1920
    canvas = Image.new("RGB", (W, H), (242, 229, 215))
    draw = ImageDraw.Draw(canvas)

    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        "C:/Windows/Fonts/georgia.ttf",
    ]
    def load_f(sz):
        for fp in font_paths:
            if Path(fp).exists():
                return ImageFont.truetype(fp, sz)
        return ImageFont.load_default()

    title_font = load_f(58)
    sub_font = load_f(34)

    # Safe area for text: 90px margins left/right, y between 250 and 1500
    SAFE_LEFT, SAFE_RIGHT = 90, W - 90          # 900px of safe width
    SAFE_TOP, SAFE_BOTTOM = 250, 1500           # vertical safe band

    def fit_text(text, font, max_width, min_size=36):
        """Auto-shrink font size until text fits within max_width (min min_size)."""
        f = font
        size = getattr(f, "size", 58)
        while size > min_size:
            if draw.textlength(text, font=f) <= max_width:
                return f
            size -= 2
            f = load_f(size)
        return f

    def draw_wrapped(text, font, y, max_width, line_gap=14, fill=(58, 40, 32)):
        """Word-wrap text to fit max_width, draw centered, return next y cursor."""
        words = text.split()
        if not words:
            return y
        lines = []
        cur = words[0]
        for w in words[1:]:
            trial = cur + " " + w
            if draw.textlength(trial, font=font) <= max_width:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        y_cursor = y
        for line in lines:
            bbox = draw.textbbox((0, 0), line, font=font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            draw.text(((W - tw) // 2, y_cursor), line, fill=fill, font=font)
            y_cursor += th + line_gap
        return y_cursor

    # Hook text at very top (first 0.5s retention) — starts below y=250 safe top
    hook_lines = selected_hook.split("\n")
    y_cursor = SAFE_TOP
    for line in hook_lines:
        title_font = fit_text(line, title_font, SAFE_RIGHT - SAFE_LEFT, min_size=36)
        bbox = draw.textbbox((0, 0), line, font=title_font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        draw.text(((W - tw) // 2, y_cursor), line, fill=(58, 40, 32), font=title_font)
        y_cursor += th + 18

    # Divider
    div_y = min(y_cursor + 12, SAFE_BOTTOM - 40)
    draw.line([(SAFE_LEFT, div_y), (W // 2 - 36, div_y)], fill=(150, 112, 96), width=3)
    draw.line([(W // 2 + 36, div_y), (SAFE_RIGHT, div_y)], fill=(150, 112, 96), width=3)
    _draw_heart(draw, W // 2, div_y - 6, size=12, color=(188, 72, 68))

    # Main content — wrap to fit safe width, auto-shrink if needed, stay above y=1500
    title_lines = post.get("cover", "Dreams that feel too good\nto ever come true :)").split("\n")
    y_cursor = div_y + 30
    for line in title_lines:
        if y_cursor > SAFE_BOTTOM - 60:
            break
        if draw.textlength(line, font=title_font) > SAFE_RIGHT - SAFE_LEFT:
            y_cursor = draw_wrapped(line, title_font, y_cursor, SAFE_RIGHT - SAFE_LEFT, line_gap=22)
        else:
            title_font = fit_text(line, title_font, SAFE_RIGHT - SAFE_LEFT, min_size=36)
            bbox = draw.textbbox((0, 0), line, font=title_font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            draw.text(((W - tw) // 2, y_cursor), line, fill=(58, 40, 32), font=title_font)
            y_cursor += th + 22

    # 2x3 collage grid
    queries = post.get("panel_queries") or [post.get("query", "romantic couple illustration")] * 6
    raw_panels = _fetch_collage_panels(queries, count=6)

    cols, rows = 2, 3
    margin_x = 56
    gap = 20
    grid_top = y_cursor + 20
    grid_bottom = min(1715, SAFE_BOTTOM - 20)
    pw = (W - 2 * margin_x - (cols - 1) * gap) // cols
    ph = (grid_bottom - grid_top - (rows - 1) * gap) // rows

    for idx, im in enumerate(raw_panels):
        r, c = divmod(idx, cols)
        px = margin_x + c * (pw + gap)
        py = grid_top + r * (ph + gap)
        styled = _grade_cozy_panel(im, pw, ph)
        canvas.paste(styled, (px, py))

    # Footer brand signature — moved up above y=1500 so YouTube UI doesn't cover it
    sig = "Heartful Quotes"
    sig_font = fit_text(sig, sub_font, SAFE_RIGHT - SAFE_LEFT, min_size=28)
    sb = draw.textbbox((0, 0), sig, font=sig_font)
    sw = sb[2] - sb[0]
    fy = SAFE_BOTTOM - 40   # ~1460, safely above YouTube Shorts UI overlay
    draw.text(((W - sw) // 2, fy), sig, fill=(78, 56, 44), font=sig_font)
    draw.line([(160, fy + 22), ((W - sw) // 2 - 55, fy + 22)], fill=(130, 98, 84), width=3)
    draw.line([((W + sw) // 2 + 55, fy + 22), (W - 160, fy + 22)], fill=(130, 98, 84), width=3)
    _draw_heart(draw, (W - sw) // 2 - 28, fy + 16, size=10, color=(188, 72, 68))
    _draw_heart(draw, (W + sw) // 2 + 28, fy + 16, size=10, color=(188, 72, 68))

    frame_path = FRAME_FILE
    canvas.save(frame_path, "JPEG", quality=95)
    canvas.save(THUMBNAIL_FILE, "JPEG", quality=95)
    canvas.save(BASE_DIR / "preview.png", "PNG")

    if out_path is None:
        out_path = OUTPUT_FILE
    out_path = Path(out_path)

    # Retention-optimized render
    zoom_speed = mechanics["zoom_speed"]
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-i", str(frame_path),
        "-i", str(audio_path),
        "-t", str(DUR),
        "-vf", f"scale=1080:1920,zoompan=z='min(zoom+{zoom_speed},1.06)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={int(DUR*30)}:s=1080x1920:fps=30,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-shortest",
        str(out_path),
    ]
    print(f"[FFmpeg] cwd={os.getcwd()} output={out_path}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print("[FFmpeg] STDERR:", result.stderr[-2000:] if result.stderr else "")
        raise RuntimeError(f"ffmpeg failed with return code {result.returncode}")
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise RuntimeError(f"ffmpeg reported success but output file missing or empty: {out_path}")
    print(f"[OK] Built viral collage_grid video -> {out_path} ({out_path.stat().st_size} bytes, duration: {DUR}s)")
    return str(out_path)

def extract_thumbnail(video_path=str(OUTPUT_FILE), thumb_path=str(THUMBNAIL_FILE)):
    import subprocess
    for ts in ("1.2", "0.2"):
        res = subprocess.run(
            ["ffmpeg", "-y", "-ss", ts, "-i", str(video_path), "-vframes", "1", "-q:v", "2", str(thumb_path)],
            capture_output=True, text=True
        )
        if res.returncode == 0 and Path(thumb_path).exists() and Path(thumb_path).stat().st_size > 1000:
            print(f"[OK] Thumbnail extracted at {ts}s -> {thumb_path}")
            return str(thumb_path)
    print("[WARN] Could not extract thumbnail.jpg")
    return None

# --- Render other formats with retention mechanics ---
# (parchment_journal, doodle, sunset_sky, series, pov - similar structure but with format-specific mechanics)
# For brevity, keeping the original render logic but with DUR from mechanics

# 10. Upload with monetization-compliant metadata
def upload_to_youtube(video_path, title, description, tags):
    """Upload with proper metadata for monetization compliance"""
    try:
        if not (os.getenv("YT_CLIENT_SECRETS") and os.getenv("YT_TOKEN_JSON")):
            print("[YouTube] Skipped - credentials not configured")
            return None

        Path(CLIENT_SECRETS_FILE).write_text(os.getenv("YT_CLIENT_SECRETS"), encoding="utf-8")
        Path(TOKEN_FILE).write_text(os.getenv("YT_TOKEN_JSON"), encoding="utf-8")
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), YT_SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())

        yt = build("youtube", "v3", credentials=creds)

        # Monetization-compliant metadata
        snippet = {
            "title": title[:95],  # YouTube limit 100, leave room for #Shorts
            "description": description[:4900],  # Leave room for links
            "tags": tags[:500],  # Tag limit
            "categoryId": "22",  # People & Blogs
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        }
        status = {
            "privacyStatus": "public",
            "selfDeclaredMadeForKids": False,  # CRITICAL for monetization
            "publishAt": None,
        }

        req = yt.videos().insert(
            part="snippet,status",
            body={"snippet": snippet, "status": status},
            media_body=MediaFileUpload(video_path, chunksize=5*1024*1024, resumable=True)
        )
        resp = None
        while resp is None:
            _, resp = req.next_chunk()
        print("[YouTube] PUBLISHED:", resp["id"])
        return resp["id"]
    except Exception as e:
        print("[YouTube] ERROR:", e)
        return None

def upload_to_instagram(video_path, caption):
    """Upload to Instagram Reels with validation"""
    try:
        ig_id, token = os.getenv("IG_USER_ID", "").strip(), os.getenv("META_ACCESS_TOKEN", "").strip()
        assert ig_id and token, "IG_USER_ID or META_ACCESS_TOKEN secret is empty!"

        init = requests.post(f"{GRAPH}/{ig_id}/media", data={
            "media_type": "REELS",
            "thumb_offset": "1200",
            "share_to_feed": "true",
            "upload_type": "resumable",
            "caption": caption[:2200],  # IG caption limit
            "access_token": token
        }, timeout=30).json()

        assert "id" in init and "uri" in init, f"Container init failed: {init}"
        cid, uri = init["id"], init["uri"]

        raw = Path(video_path).read_bytes()
        requests.post(uri, headers={
            "Authorization": f"OAuth {token}",
            "offset": "0",
            "file_size": str(len(raw))
        }, data=raw, timeout=60).raise_for_status()

        status_code = ""
        for _ in range(30):
            st = requests.get(f"{GRAPH}/{cid}", params={
                "fields": "status_code,status",
                "access_token": token
            }, timeout=20).json()
            status_code = st.get("status_code", "")
            if status_code == "FINISHED":
                break
            if status_code in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"IG container failed: {st}")
            time.sleep(4)

        assert status_code == "FINISHED", f"IG container timed out (status={status_code})"
        pub = requests.post(f"{GRAPH}/{ig_id}/media_publish", data={
            "creation_id": cid,
            "access_token": token
        }, timeout=30).json()
        assert "id" in pub, f"IG publish failed: {pub}"
        live = requests.get(f"{GRAPH}/{pub['id']}", params={
            "fields": "id,permalink,media_product_type,timestamp",
            "access_token": token
        }, timeout=20).json()
        assert live.get("permalink"), f"IG live check failed: {live}"
        print(f"[Instagram] LIVE CONFIRMED -> {live['permalink']}")
        return live["permalink"]
    except Exception as e:
        print("[Instagram] ERROR:", e)
        return None

# --- Upload guard helpers ---

def ensure_rendered(video_path):
    """Pre-upload guard: fail fast with clear diagnostics if the video file is missing."""
    p = Path(video_path)
    if not p.exists():
        print(f"[FATAL] Video file missing: {p}")
        print(f"[FATAL] cwd={os.getcwd()}  absolute path={p.resolve()}")
        print("[FATAL] No file was rendered — check the render branch above for post['format'] =", post.get("format"))
        sys.exit(1)
    if p.stat().st_size == 0:
        print(f"[FATAL] Video file exists but is empty (0 bytes): {p}")
        print(f"[FATAL] cwd={os.getcwd()}  absolute path={p.resolve()}")
        sys.exit(1)
    print(f"[OK] Pre-upload check passed: {p} ({p.stat().st_size} bytes, cwd={os.getcwd()})")
    return str(p)


def log_posted(post_data, hook_type, quote_id, video_id):
    """Append a row to posted.csv with date, format, hook_type, quote_id, video_id."""
    csv_path = BASE_DIR / "posted.csv"
    file_exists = csv_path.exists()
    with csv_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["date", "format", "hook_type", "quote_id", "video_id"])
        writer.writerow([
            datetime.date.today().isoformat(),
            post_data["format"],
            hook_type,
            quote_id,
            video_id
        ])
    print(f"[Posted Log] Recorded: format={post_data['format']} hook={hook_type} quote={quote_id} video={video_id}")


def render_preview_all_formats():
    """Render all enabled formats to previews/ directory using formats.py renderers."""
    preview_dir = BASE_DIR / "previews"
    preview_dir.mkdir(exist_ok=True)

    # Use the first content item for each format as sample
    samples = {}
    for item in CONTENT:
        if item["format"] not in samples:
            samples[item["format"]] = item

    audio_path = MUSIC_FILE
    if not audio_path.exists():
        # Create a dummy audio file if needed
        import wave
        SR = 48000
        N = int(SR * 5)  # 5 seconds
        stereo = np.zeros((N, 2), dtype=np.int16)
        with wave.open(str(audio_path), "wb") as wf:
            wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(SR); wf.writeframes(stereo.tobytes())

    for fmt, post_data in samples.items():
        if fmt not in ENABLED_FORMATS:
            print(f"[Preview] Skipping {fmt} - not enabled")
            continue
        out_path = preview_dir / f"preview_{fmt}.mp4"
        try:
            print(f"[Preview] Rendering {fmt} -> {out_path}")
            # Pass state with pending_part2 for two_part format
            render_state = state.copy()
            render_state["pending_part2"] = True
            formats.render_format(fmt, post_data, str(audio_path), str(out_path), render_state)
            print(f"[Preview] OK: {out_path} ({out_path.stat().st_size} bytes)")
        except Exception as e:
            print(f"[Preview] FAILED {fmt}: {e}")


# +++ Argparse: --preview flag for rendering all enabled formats
parser = argparse.ArgumentParser(description="Viral Shorts Pipeline")
parser.add_argument("--preview", action="store_true", help="Render all enabled formats to previews/ directory")
args = parser.parse_args()

if args.preview:
    render_preview_all_formats()
    sys.exit(0)

# MAIN EXECUTION
if __name__ == "__main__":
    # Load used quotes for deduplication
    used_quotes = quotes_db.load_used_quotes()

    # Get quote from quotes_db if not already set in post
    # For posts that use "cover" as the quote, we can optionally fetch from quotes_db
    # Only use quotes_db for specific emotions; otherwise keep original cover text
    if post.get("emotion") in quotes_db.QUOTES_DATABASE and "quote_id" not in post:
        # Optionally replace cover with a unique quote from quotes_db
        # For now, keep original cover but track quote_id
        pass

    video_path = None
    render_format = None

    # Render based on format with retry for enabled formats
    if post["format"] == "collage_grid":
        video_path = build_collage_grid_video(post, audio_input if audio_input else str(MUSIC_FILE))
        render_format = "collage_grid"
    elif post["format"] == "parchment_journal":
        print("[SKIP] parchment_journal render not yet implemented — no video file produced")
    elif post["format"] in ("doodle", "sunset_sky"):
        print("[SKIP] doodle/sunset_sky render not yet implemented — no video file produced")
    else:
        print(f"[SKIP] format '{post['format']}' render not yet implemented — no video file produced")

    # +++ Retry: if render failed and format not enabled, try another enabled format
    if not video_path and post["format"] not in ENABLED_FORMATS:
        print(f"[Retry] Format '{post['format']}' not enabled; trying alternate enabled format.")
        enabled_content = [s for s in CONTENT if s["format"] in ENABLED_FORMATS]
        if enabled_content:
            # Re-select from enabled formats
            def retry_viral_score(item):
                score = 30
                if any(k in item["cta"].lower() for k in ("send", "tag", "share", "comment", "save")):
                    score += 35
                if item["cover"] not in state["posted_titles"]:
                    score += 20
                if item["format"] != state.get("last_format", ""):
                    score += 15
                if item["emotion"] not in state.get("emotion_history", [])[-3:]:
                    score += 10
                score = min(score, 100)
                return score
            ranked = sorted(((retry_viral_score(s), s) for s in enabled_content), key=lambda x: x[0], reverse=True)
            best_score, post = ranked[0]
            print(f"[Retry] Selected format: {post['format']} | emotion: {post['emotion']}")
            video_path = build_collage_grid_video(post, audio_input if audio_input else str(MUSIC_FILE))
            render_format = post["format"]
        else:
            print("[FATAL] No enabled formats available with content remaining.")
            sys.exit(1)

    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")

    if video_path:
        print(f"[OK] Rendered -> {video_path} ({Path(video_path).stat().st_size} bytes, cwd={os.getcwd()})")
    else:
        print(f"[FATAL] No video file rendered for format={post.get('format')}; skipping uploads.")
        sys.exit(1)

    # Pre-upload guard: stop hard if the file is missing/empty, with cwd and full path in logs
    video_path = ensure_rendered(video_path)

    # Log to posted.csv
    quote_id = post.get("quote_id", "unknown")
    hook_type = hooks.get_hook_type(selected_hook) if "hooks" in dir() else "unknown"
    log_posted(post, hook_type, quote_id, Path(video_path).name)

    # Upload with proper metadata
    live_ig_tags, live_yt_tags = get_trending_tags(post.get("emotion", "love"))
    yt_title = f"{selected_hook} | {title_clean} #Shorts"
    yt_desc = f"{caption}\n\nFollow for daily relationship wisdom 💜\n\n#shorts #relationships #lovequotes"
    upload_to_youtube(video_path, yt_title, yt_desc, live_yt_tags)
    upload_to_instagram(video_path, caption)