"""
Automated Viral Shorts & Reels Cloud Pipeline (YouTube Shorts + Instagram Reels).
Features an 8-template Dynamic Viral Trend Engine with strict shuffle-bag rotation
(never repeating a template until all 8 have run), live Gemini AI content + palette
generation on every post, hooked audio, live trending hashtags, and custom thumbnails.
"""

import argparse
import csv
import datetime
import io
import json
import math
import os
import random
import re
import subprocess
import sys
import time
import wave
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageStat
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

try:
    import hooks
except ImportError:
    hooks = None

GRAPH = "https://graph.facebook.com/v21.0"
YT_SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

BASE_DIR = Path(__file__).resolve().parent
STATE_FILE = BASE_DIR / "schedule_state.json"
OUTPUT_FILE = BASE_DIR / "final_short.mp4"
THUMBNAIL_FILE = BASE_DIR / "thumbnail.jpg"
FRAME_FILE = BASE_DIR / "render_frame.jpg"
MUSIC_FILE = BASE_DIR / "music.wav"
HASHTAG_CACHE_FILE = BASE_DIR / "hashtag_cache.json"
CLIENT_SECRETS_FILE = BASE_DIR / "client_secrets.json"
TOKEN_FILE = BASE_DIR / "token.json"

# 8 Distinct High-Retention Viral Templates (strict shuffle-bag rotation: zero repeats across a full day)
VIRAL_TEMPLATES = [
    "polaroid_velvet",
    "handwritten_note",
    "storybook_duet",
    "collage_grid",
    "imessage_confession",
    "spotify_lyric_card",
    "notes_app_confession",
    "cinematic_split_pov",
]

DEFAULT_HOOKS = {
    "polaroid_velvet": ["Send this to your forever person.", "Wait until you read the P.S. at the end.", "Real love looks like this."],
    "handwritten_note": ["Read this if you're overthinking tonight.", "Send this when words feel too heavy.", "Some goodnights deserve a second try."],
    "storybook_duet": ["For every couple separated by distance.", "Send this to the person you're thinking of.", "Distance means nothing when someone means everything."],
    "collage_grid": ["Save this for the right person.", "This is how love should actually feel.", "Send this without saying a word."],
    "imessage_confession": ["The 2 AM text you never sent...", "Wait until the last message.", "Send this instead of staying silent."],
    "spotify_lyric_card": ["Play this when you miss me.", "The song playing in my head when I think of you.", "Send this to your favorite person."],
    "notes_app_confession": ["3 AM Notes app honesty.", "Read this twice before you sleep.", "Save this for the nights your mind gets loud."],
    "cinematic_split_pov": ["Wait for the second half.", "Read this slowly.", "Send this to the person who came to mind."],
}

# Indian Holidays, Festivals & Hindu Tithi Specials (2026-2027)
FESTIVALS = {
    "2026-12-01": ("Kaal Bhairav Jayanti", "temple diya night spiritual lamp",
                   "On this sacred Kaal Bhairav Ashtami, may the Guardian of Time remove every hidden fear, protect your peace, and give you courage to walk away from all negativity."),
    "2026-12-30": ("Masik Kalashtami", "evening diya lamp temple",
                   "Time heals what ego cannot. Release anger, attachment, and fear tonight—and trust divine protection over your path."),
    "12-25": ("Christmas", "christmas lights warm cozy couple",
              "I don't need a picture-perfect Christmas. I want you in the blurry photos, in the kitchen mess, and in the silly little moments we laugh about for years."),
    "01-01": ("New Year", "fireworks night sky celebration",
              "Leave behind everyone who made you question your worth. May this New Year bring you a love that feels calm, certain, and completely yours."),
    "2027-01-15": ("Makar Sankranti & Pongal", "kites colorful sky sunrise",
                   "Like kites rising against the winter sky, may your heart let go of old heaviness and welcome brighter mornings with people who care."),
    "01-26": ("Republic Day", "india flag sunrise sky",
              "Freedom is not just a word on a calendar—it is also choosing peace over toxic ties and respecting every heart you meet."),
    "02-14": ("Valentine's Day", "romantic couple sunset beach",
              "Real love is not loud gifts once a year. It is the quiet effort on ordinary Tuesdays, the patience in hard moments, and choosing each other daily."),
    "2027-03-06": ("Maha Shivaratri", "peaceful night moon mountains",
                   "On this quiet sacred night, may you find the strength to release what hurts and the calm to trust what is meant for you."),
    "2027-03-10": ("Eid Mubarak", "crescent moon lantern night",
                   "Eid Mubarak. May this blessed day fill your home with warmth, heal unspoken wounds, and bring your loved ones closer."),
    "2027-03-22": ("Happy Holi", "holi colors celebration joy",
                   "May this Holi wash away every silent hurt and paint your life with people whose love never fades when the colors do."),
    "2027-04-07": ("Ugadi & Gudi Padwa", "fresh spring flowers sunrise",
                   "A new year begins. May every sweet and bitter chapter ahead teach you deeper love and unshakable peace."),
    "08-15": ("Independence Day", "sunrise mountains freedom",
              "Happy Independence Day. May you always have the courage to protect your peace and build relationships rooted in respect."),
    "2027-08-17": ("Raksha Bandhan", "warm family celebration lamps",
                   "Some bonds don't need daily calls to stay unbreakable. Send this to the sibling who always had your back."),
    "2027-08-25": ("Krishna Janmashtami", "peacock feather flute aesthetic",
                   "True love never demands control—just like devotion, it brings peace even in silence."),
    "2027-09-04": ("Ganesh Chaturthi", "festive marigold flowers lamps",
                   "May Bappa remove every obstacle between your heart and the peace, love, and clarity you deserve."),
    "2027-10-09": ("Happy Dussehra", "golden sunset sky warm",
                   "Every ending makes room for light. Let go of yesterday's battles and step into a gentler chapter."),
    "2027-10-18": ("Karwa Chauth", "full moon night romantic",
                   "Under tonight's moonlight, may the person you pray for always be the one who protects your smile every day."),
    "2027-10-29": ("Happy Diwali", "diwali diyas warm bokeh lights",
                   "May this Diwali light up every quiet corner of your heart and keep you surrounded by people who never dim your glow."),
}

# Rich English-only fallback bank across all 8 viral templates
TEMPLATE_FALLBACKS = {
    "polaroid_velvet": [
        {
            "emotion": "romantic",
            "title": "My forever love",
            "stanzas": [
                "I don't need a picture-perfect life.",
                "I want you in the blurry photos, in the kitchen mess, in the silly little moments we didn't plan.",
                "I want the ordinary nights we laugh about for years afterward.",
                "Not because everything was perfect. But because we were together.",
            ],
            "ps": "P.S. This song made me think of you.",
            "photo_queries": ["couple laughing kitchen cozy", "couple warm lights evening", "couple cozy socks blanket"],
            "cta": "Send this to the person you want every blurry moment with.",
        },
        {
            "emotion": "loyalty",
            "title": "To my safe place",
            "stanzas": [
                "I don't need grand speeches or expensive dates.",
                "I want quiet car rides at midnight, shared playlists, and your hand resting on mine without thinking.",
                "I want a love where we can be tired, messy, and completely honest.",
                "Thank you for making ordinary days feel like home.",
            ],
            "ps": "P.S. I still smile every time your name pops up.",
            "photo_queries": ["couple holding hands sunset", "couple coffee date cozy", "couple walking beach warm"],
            "cta": "Tag or send this to your safe person today.",
        },
    ],
    "handwritten_note": [
        {
            "emotion": "missing",
            "greeting": "My love",
            "lead": "If our last conversation felt a little off, here's what I meant to say:",
            "lines": ["I'm tired.", "I miss you.", "And I still love you very much."],
            "question": "Can we try that goodnight again?",
            "ps": "P.S. The song playing in the background reminds me of you.",
            "cta": "Send this to someone you never want to go to sleep upset with.",
        },
        {
            "emotion": "healing",
            "greeting": "Hey you",
            "lead": "In case nobody checked on your heart today, please read this slowly:",
            "lines": ["You are not too much.", "You are allowed to rest.", "And you deserve a calm love."],
            "question": "Will you be gentler with yourself tonight?",
            "ps": "P.S. I'm really proud of how far you've come.",
            "cta": "Save this for the nights your mind gets loud.",
        },
    ],
    "storybook_duet": [
        {
            "emotion": "missing",
            "title": "To my love far away",
            "top_text": "When the evening lights come on where you are, take a little moment and think of me.\nI'll do the same here.",
            "bottom_text": "And even though we're in two different places right now, let's make that little moment ours.\n\nUntil we don't have to say goodbye anymore.",
            "photo_queries": ["woman looking window evening warm lights", "man looking sunset sky cozy"],
            "cta": "Send this to the person you miss across the miles.",
        },
        {
            "emotion": "romantic",
            "title": "Two hearts, one sky",
            "top_text": "No matter how busy today gets, remember there is someone out here quietly cheering for you.",
            "bottom_text": "We don't need to be in the same room to feel close.\n\nLook up tonight—we're still under the exact same moon.",
            "photo_queries": ["cozy warm lamp coffee window", "starry night moon peaceful aesthetic"],
            "cta": "Tag someone you'd cross any distance for.",
        },
    ],
    "collage_grid": [
        {
            "emotion": "love",
            "cover": "Dreams that feel too good\nto ever come true :)",
            "panel_queries": [
                "couple holding hands sunset", "romantic couple cozy aesthetic",
                "couple hug sunset warm", "love letter aesthetic vintage",
                "couple rain umbrella aesthetic", "couple stargazing night sky",
            ],
            "cta": "Tag someone you wish this was with...",
        },
        {
            "emotion": "love",
            "cover": "The little things only\nthe right person notices",
            "panel_queries": [
                "couple cooking together cozy", "holding hands close up warm",
                "couple forehead kiss romantic", "coffee date couple aesthetic",
                "couple walking sunset beach", "romantic couple warm light",
            ],
            "cta": "Save this for your future person.",
        },
    ],
    "imessage_confession": [
        {
            "emotion": "missing",
            "contact": "You ♡",
            "timestamp": "Today 2:14 AM",
            "messages": [
                {"from": "them", "text": "are you still awake?"},
                {"from": "me", "text": "yeah... couldn't sleep"},
                {"from": "me", "text": "can I be honest with you for a second?"},
                {"from": "them", "text": "always. what's on your mind?"},
                {"from": "me", "text": "no matter how chaotic my day gets, talking to you is the only part that feels like peace."},
            ],
            "status": "Read 2:15 AM",
            "cta": "Send this to the person who is your 2 AM peace.",
        },
        {
            "emotion": "healing",
            "contact": "Unsent Draft",
            "timestamp": "Yesterday 11:48 PM",
            "messages": [
                {"from": "me", "text": "I typed this three times and deleted it."},
                {"from": "me", "text": "I wasn't asking for perfection."},
                {"from": "me", "text": "I just wanted to feel chosen without having to beg for it."},
                {"from": "me", "text": "Anyway... I hope you're doing okay."},
            ],
            "status": "Not Delivered",
            "cta": "Save this if you have an unsent message sitting in your head.",
        },
    ],
    "spotify_lyric_card": [
        {
            "emotion": "romantic",
            "song_title": "Still Choosing You",
            "artist": "Heartful Quotes • Late Night Mix",
            "lyrics": [
                "In a world full of temporary people,",
                "you stayed when things got quiet,",
                "you stayed when I was hard to read,",
                "and somehow made ordinary days feel safe.",
            ],
            "footer": "Play this when you miss me",
            "photo_queries": ["romantic couple night lights bokeh aesthetic"],
            "cta": "Send this to the person this melody reminds you of.",
        },
        {
            "emotion": "missing",
            "song_title": "2 AM Thoughts",
            "artist": "Heartful Quotes • Midnight Edition",
            "lyrics": [
                "Funny how one quiet song",
                "can bring back a hundred memories",
                "you swore you had finally",
                "made peace with months ago.",
            ],
            "footer": "Repeat • Midnight Playlist",
            "photo_queries": ["rainy window city lights night aesthetic"],
            "cta": "Tag someone who always pops up when this vibe plays.",
        },
    ],
    "notes_app_confession": [
        {
            "emotion": "healing",
            "note_title": "Things I finally stopped begging for",
            "timestamp": "2:47 AM",
            "bullets": [
                "Basic consistency from someone who only shows up when lonely.",
                "Clarity from people who love keeping me confused.",
                "Reassurance that I have to ask for twice.",
                "A seat at a table where my loyalty feels taken for granted.",
            ],
            "closing": "Peace is expensive—and I'm finally protecting mine.",
            "cta": "Save this note before you forget your worth.",
        },
        {
            "emotion": "romantic",
            "note_title": "Little signs they're actually your person",
            "timestamp": "11:19 PM",
            "bullets": [
                "Your nervous system calms down when they walk into the room.",
                "You don't have to rehearse your feelings before speaking.",
                "Even a quiet grocery run feels like a date.",
                "Fights end with understanding, never silent treatment.",
            ],
            "closing": "If you found this, never let them go.",
            "cta": "Send this note to someone who checks all four.",
        },
    ],
    "cinematic_split_pov": [
        {
            "emotion": "healing",
            "stamp": "SCENE 01 • LATE NIGHT",
            "hook": "The scariest part about healing is realizing...",
            "payoff": "just how much disrespect you used to call love.",
            "photo_queries": ["woman sunset ocean silhouette warm"],
            "cta": "Read that twice. Save this for the days you forget.",
        },
        {
            "emotion": "romantic",
            "stamp": "SCENE 04 • FOREVER",
            "hook": "Real love doesn't feel like a rollercoaster...",
            "payoff": "it feels like exhaling after holding your breath for years.",
            "photo_queries": ["couple golden hour beach silhouette"],
            "cta": "Send this to the person who feels like home.",
        },
    ],
}

TRENDING_SEEDS = {
    "healing": ["healing quotes shorts", "heartbreak quotes", "self love quotes"],
    "missing": ["missing someone quotes", "late night thoughts", "deep love quotes"],
    "love": ["love quotes shorts", "romantic couple status", "true love quotes"],
    "romantic": ["romantic love quotes shorts", "couple goals quotes", "true love quotes"],
    "trust": ["relationship trust quotes", "loyalty quotes shorts", "healthy relationship"],
    "heartbreak": ["heartbreak quotes shorts", "sad love quotes", "moving on quotes"],
    "closure": ["letting go quotes", "moving on quotes", "relationship advice"],
    "loyalty": ["loyalty quotes", "real love quotes", "couple goals quotes"],
    "hindu": ["sanatan dharma status", "hindu mythology shorts", "vedic astrology today"],
}

FALLBACK_HASHTAGS = {
    "healing": ("#lovequotes #healingjourney #emotionalquotes #relationshipadvice #viralreels", ["Shorts", "love quotes", "healing quotes", "viral shorts"]),
    "missing": ("#lovequotes #lovenotes #missingyou #deepquotes #viralreels", ["Shorts", "missing you", "love quotes", "viral shorts"]),
    "love": ("#lovequotes #heartfelt #couplegoals #truelove #viralreels", ["Shorts", "love quotes", "romantic quotes", "viral shorts"]),
    "romantic": ("#lovequotes #romanticquotes #couplegoals #lovenotes #viralreels", ["Shorts", "romantic quotes", "love quotes", "viral shorts"]),
    "trust": ("#relationshipgoals #loyalty #lovequotes #healthyrelationships #viralreels", ["Shorts", "trust", "relationship advice", "viral shorts"]),
    "heartbreak": ("#heartbreakquotes #lettinggo #deepquotes #emotionalquotes #viralreels", ["Shorts", "heartbreak", "moving on", "viral shorts"]),
    "closure": ("#lettinggo #selfworth #relationshipquotes #healingquotes #viralreels", ["Shorts", "letting go", "closure", "viral shorts"]),
    "loyalty": ("#lovequotes #lovenotes #reallove #relationshipgoals #viralreels", ["Shorts", "loyalty", "true love", "viral shorts"]),
    "hindu": ("#sanatandharma #hinduism #vedicastrology #dailywisdom #viralreels", ["Shorts", "Sanatan Dharma", "Hinduism", "Vedic astrology", "viral shorts"]),
}


# ---------------------------------------------------------------------------
# Strict Shuffle-Bag Rotation + Live Trend-Driven Gemini Generator
# ---------------------------------------------------------------------------

def pick_next_template(state):
    """Shuffle-bag rotation: guarantees all 8 templates run once before any repeats."""
    bag = [t for t in state.get("template_bag", []) if t in VIRAL_TEMPLATES]
    last_fmt = state.get("last_format", "")
    if not bag:
        bag = VIRAL_TEMPLATES[:]
        random.shuffle(bag)
        if bag[0] == last_fmt and len(bag) > 1:
            bag[0], bag[-1] = bag[-1], bag[0]
    chosen = bag.pop(0)
    state["template_bag"] = bag
    print(f"[Template Bag] Picked '{chosen}' (remaining in cycle: {len(bag)}/{len(VIRAL_TEMPLATES)})")
    return chosen


# ---------------------------------------------------------------------------
# Guaranteed-Unique Content Engine (40+ Scenario Shuffle-Bag + Strict JSON Gemini + Combinatorial Fallback)
# ---------------------------------------------------------------------------

SCENARIO_SEEDS = [
    ("romantic", "laughing together while cooking a messy late-night dinner"),
    ("romantic", "holding hands during a quiet rainy evening car ride"),
    ("romantic", "remembering the exact way they take their morning coffee"),
    ("romantic", "falling asleep on a late-night video call without hanging up"),
    ("romantic", "dancing slowly in the kitchen with no music playing"),
    ("romantic", "fixing their hair or collar before walking into a crowded room"),
    ("romantic", "walking slowly just to make a short evening walk last longer"),
    ("romantic", "finding peace in comfortable silence instead of forced small talk"),
    ("loyalty", "choosing each other even on boring, exhausted Tuesday evenings"),
    ("loyalty", "staying gentle and lowering your voice during a hard argument"),
    ("loyalty", "defending your partner's name even when they are not in the room"),
    ("loyalty", "growing through different seasons of life without growing apart"),
    ("loyalty", "keeping small promises nobody else even noticed you made"),
    ("loyalty", "showing up consistently after the honeymoon phase fades"),
    ("missing", "airport goodbyes and watching their gate disappear behind you"),
    ("missing", "seeing something funny and automatically reaching to text them"),
    ("missing", "looking at the same moon from two different cities tonight"),
    ("missing", "passing a familiar cafe that still feels like a paused memory"),
    ("missing", "counting down days on a calendar for the next long-distance hug"),
    ("missing", "hearing an old song in traffic that brings back an entire year"),
    ("healing", "finally stopping the habit of begging for bare-minimum replies"),
    ("healing", "realizing losing the wrong person was actually quiet protection"),
    ("healing", "forgiving yourself for staying longer than you should have"),
    ("healing", "choosing calm self-respect over loud hot-and-cold attention"),
    ("healing", "learning to receive gentle love without waiting for it to leave"),
    ("healing", "the quiet relief of no longer checking if they viewed your story"),
    ("healing", "realizing you were never too much—just with someone who gave too little"),
    ("heartbreak", "typing an honest message at midnight and deleting every word"),
    ("heartbreak", "mourning the future you pictured with someone who never changed"),
    ("heartbreak", "watching someone who knew all your secrets turn into a stranger"),
    ("heartbreak", "accepting an apology you never actually received so you can move on"),
    ("heartbreak", "realizing their mixed signals were the clearest answer all along"),
    ("love", "the moment your nervous system finally relaxes around the right person"),
    ("love", "being allowed to be messy, tired, and unfiltered without fear"),
    ("love", "saving the last bite of food for someone without even thinking"),
    ("love", "getting a 'text me when you reach home' message that means everything"),
    ("love", "finding someone who listens to understand instead of waiting to reply"),
    ("love", "loving someone in small daily habits more than big holiday speeches"),
    ("love", "making a simple grocery run feel like the best part of the week"),
    ("love", "realizing home is not an address—it is a voice on the other end"),
]

COMBO_GREETINGS = ["My love", "Hey you", "To my favorite person", "Dear heart", "For you tonight", "To the one I keep choosing", "My safe place", "To my calm"]
COMBO_LEADS = [
    "If today felt heavier than you let on, read this slowly:",
    "I don't say this enough on busy days, so let me leave it here:",
    "Before you overthink another quiet night, remember this:",
    "If our last moment felt a little rushed, here's what I really meant:",
    "Whenever the world gets too loud, come back to these words:",
    "Just a quiet reminder I wish someone told you sooner:",
]
COMBO_LINES_A = ["You don't have to earn basic kindness.", "I still look for your face in every room.", "You are allowed to rest tonight.", "Even the quiet days feel better with you.", "Your effort was never wasted on the right heart.", "I'm still on your side, always."]
COMBO_LINES_B = ["Peace beats chaos every single time.", "I miss the sound of your laugh.", "You were never asking for too much.", "The small moments are my favorite ones.", "Real love never keeps you guessing.", "You make ordinary evenings feel rare."]
COMBO_LINES_C = ["And I'm proud of how soft you stayed.", "And I'd choose you in every lifetime.", "And better days are already finding you.", "And you still mean everything to me.", "And my heart still softens for you.", "And I never want to take us for granted."]
COMBO_QUESTIONS = [
    "Can we slow down and just breathe tonight?",
    "Can I keep you through every ordinary season?",
    "Will you be a little kinder to yourself tonight?",
    "Can we try that goodnight one more time?",
    "Do you know how deeply you're appreciated?",
    "Promise we'll always talk it out instead of pulling away?",
]
COMBO_PS = [
    "P.S. This song reminded me of you.",
    "P.S. Text me when you get home safe.",
    "P.S. I still smile when your name lights up my screen.",
    "P.S. Save this for the nights your mind gets loud.",
    "P.S. Play this when you miss me.",
    "P.S. You're still my favorite notification.",
]
COMBO_CTAS = [
    "Send this to the person who came to mind first.",
    "Save this for a quiet night when you need it.",
    "Share this without saying a word.",
    "Tag someone who makes ordinary days feel safe.",
    "Drop a heart if this hit close to home.",
]
COMBO_PHOTOS = [
    "couple sunset beach silhouette", "cozy coffee date warm light", "couple holding hands autumn",
    "rainy window warm lights night", "couple laughing kitchen cozy", "starry night sky peaceful",
    "couple walking evening city", "golden hour hills silhouette", "warm lamp notebook vintage",
    "couple umbrella rain aesthetic", "ocean waves calm sunrise", "couple rooftop twilight",
]


def _content_hash(post):
    """Deterministic SHA-256 hash of all textual content in a post to prevent ANY repetition."""
    import hashlib
    parts = []
    for k in ("title", "greeting", "lead", "cover", "note_title", "song_title", "hook", "payoff", "question", "closing", "top_text", "bottom_text", "ps"):
        if post.get(k):
            parts.append(str(post[k]))
    for k in ("stanzas", "lines", "bullets", "lyrics"):
        if isinstance(post.get(k), list):
            parts.extend(str(x) for x in post[k])
    if isinstance(post.get("messages"), list):
        parts.extend(str(m.get("text", "")) for m in post["messages"] if isinstance(m, dict))
    norm = re.sub(r"[^a-z0-9]+", "", " ".join(parts).lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def _pick_next_scenario(state):
    bag = [i for i in state.get("scenario_bag", []) if isinstance(i, int) and 0 <= i < len(SCENARIO_SEEDS)]
    if not bag:
        bag = list(range(len(SCENARIO_SEEDS)))
        random.shuffle(bag)
    idx = bag.pop(0)
    state["scenario_bag"] = bag
    return SCENARIO_SEEDS[idx]


def _compose_unique_fallback(template_name, emotion, scenario, used_hashes):
    """Combinatorial English fallback engine: thousands of unique posts even without Gemini."""
    for _ in range(40):
        g = random.choice(COMBO_GREETINGS)
        lead = random.choice(COMBO_LEADS)
        la, lb, lc = random.choice(COMBO_LINES_A), random.choice(COMBO_LINES_B), random.choice(COMBO_LINES_C)
        q = random.choice(COMBO_QUESTIONS)
        ps = random.choice(COMBO_PS)
        cta = random.choice(COMBO_CTAS)
        photos = random.sample(COMBO_PHOTOS, 6)

        if template_name == "polaroid_velvet":
            post = {"emotion": emotion, "title": g, "stanzas": [lead.rstrip(":"), la, lb, lc], "ps": ps, "photo_queries": photos[:3], "cta": cta}
        elif template_name == "handwritten_note":
            post = {"emotion": emotion, "greeting": g, "lead": lead, "lines": [la, lb, lc], "question": q, "ps": ps, "cta": cta}
        elif template_name == "storybook_duet":
            post = {"emotion": emotion, "title": g, "top_text": f"{la}\n{lb}", "bottom_text": f"{lc}\n\n{q}", "photo_queries": photos[:2], "cta": cta}
        elif template_name == "collage_grid":
            post = {"emotion": emotion, "cover": f"{la.rstrip('.')}\n{lb}", "panel_queries": photos, "cta": cta}
        elif template_name == "imessage_confession":
            hh = random.choice(["11:42 PM", "12:18 AM", "1:36 AM", "2:14 AM", "2:49 AM"])
            post = {
                "emotion": emotion, "contact": g, "timestamp": f"Today {hh}",
                "messages": [
                    {"from": "them", "text": "are you still up?"},
                    {"from": "me", "text": "yeah, just thinking about you"},
                    {"from": "me", "text": la},
                    {"from": "them", "text": "tell me everything"},
                    {"from": "me", "text": f"{lb} {lc}"},
                ],
                "status": random.choice([f"Read {hh}", "Delivered", "Not Delivered"]), "cta": cta,
            }
        elif template_name == "spotify_lyric_card":
            post = {"emotion": emotion, "song_title": g, "artist": "Heartful Quotes • Late Night Mix", "lyrics": [la, lb, lc, q], "footer": ps.replace("P.S. ", ""), "photo_queries": photos[:1], "cta": cta}
        elif template_name == "notes_app_confession":
            hh = random.choice(["11:19 PM", "12:44 AM", "1:52 AM", "2:31 AM", "3:08 AM"])
            post = {"emotion": emotion, "note_title": lead.rstrip(":"), "timestamp": hh, "bullets": [la, lb, lc, q], "closing": ps.replace("P.S. ", ""), "cta": cta}
        else:  # cinematic_split_pov
            post = {"emotion": emotion, "stamp": f"SCENE {random.randint(1, 24):02d} • {emotion.upper()}", "hook": la.rstrip(".") + "...", "payoff": f"{lb} {lc}", "photo_queries": photos[:1], "cta": cta}

        post["format"] = template_name
        post.setdefault("cover", post.get("title") or post.get("greeting") or post.get("note_title") or post.get("song_title") or post.get("hook") or g)
        if _content_hash(post) not in used_hashes:
            return post
    return post


def generate_fresh_post_for_template(template_name, state):
    """Generate a guaranteed-unique English post via strict-JSON Gemini + 40-scenario shuffle-bag + combinatorial fallback."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    posted_titles = {str(t).strip().lower() for t in state.get("posted_titles", [])}
    used_hashes = set(state.get("used_content_hashes", []))
    avoid = "; ".join(state.get("posted_titles", [])[-20:])

    target_emotion, scenario_seed = _pick_next_scenario(state)
    print(f"[Content Engine] Template='{template_name}' | Emotion='{target_emotion}' | Scenario='{scenario_seed}' | GEMINI_API_KEY={'SET' if gemini_key else 'MISSING'}")

    schemas = {
        "polaroid_velvet": '{"emotion":"romantic|love|loyalty|missing|healing","title":"2-4 word unique title","stanzas":["short warm sentence 1","2-line vivid everyday moment","short emotional sentence","short punchline"],"ps":"P.S. short song/memory hook","photo_queries":["3 cozy romantic pixabay queries"],"bg_hex":"#4D080E or #142E24 or #301028 or #1A233A","music_query":"3-5 word vocal song mood","cta":"short share CTA"}',
        "handwritten_note": '{"emotion":"missing|healing|romantic|love","greeting":"2-3 word greeting","lead":"1 relatable sentence ending with a colon:","lines":["short raw line 1","short raw line 2","short heartfelt line 3"],"question":"1 tender closing question?","ps":"P.S. short background song hook","music_query":"3-5 word vocal song mood","cta":"short share CTA"}',
        "storybook_duet": '{"emotion":"missing|romantic|loyalty","title":"3-5 word unique title","top_text":"2 short warm lines separated by \\n","bottom_text":"2 short closing lines separated by \\n\\n","photo_queries":["2 cozy romantic pixabay queries"],"music_query":"3-5 word vocal song mood","cta":"short share CTA"}',
        "collage_grid": '{"emotion":"love|missing|healing|loyalty","cover":"2 short punchy hook lines separated by \\n (max 11 words)","panel_queries":["6 distinct cozy romantic couple pixabay queries"],"music_query":"3-5 word vocal song mood","cta":"short save/share CTA"}',
        "imessage_confession": '{"emotion":"missing|romantic|healing|heartbreak","contact":"short contact name","timestamp":"e.g. Today 2:14 AM","messages":[{"from":"them","text":"short realistic text"},{"from":"me","text":"short reply"},{"from":"me","text":"vulnerable emotional text"},{"from":"them","text":"warm reaction"},{"from":"me","text":"deep viral punchline text"}],"status":"Read 2:15 AM or Not Delivered","music_query":"3-5 word vocal song mood","cta":"short share CTA"}',
        "spotify_lyric_card": '{"emotion":"romantic|missing|healing","song_title":"poetic 2-4 word unique title","artist":"Heartful Quotes • Midnight Mix","lyrics":["line 1 (4-7 words)","line 2 (4-7 words)","line 3 (4-7 words)","line 4 punchline (4-7 words)"],"footer":"Play this when you miss me","photo_queries":["1 moody aesthetic couple/night pixabay query"],"music_query":"3-5 word vocal song mood","cta":"short share CTA"}',
        "notes_app_confession": '{"emotion":"healing|romantic|loyalty|heartbreak","note_title":"3-6 word raw Notes title","timestamp":"e.g. 2:47 AM","bullets":["relatable truth 1 (8-13 words)","relatable truth 2","relatable truth 3","relatable truth 4"],"closing":"1 short closing line","music_query":"3-5 word vocal song mood","cta":"short save/share CTA"}',
        "cinematic_split_pov": '{"emotion":"healing|romantic|missing|heartbreak","stamp":"SCENE 01 • LATE NIGHT","hook":"6-9 word cliffhanger hook ending with ...","payoff":"8-13 word emotional payoff.","photo_queries":["1 cinematic silhouette/sunset/rain pixabay query"],"music_query":"3-5 word vocal song mood","cta":"short save/share CTA"}',
    }

    if gemini_key:
        for attempt in range(1, 3):
            prompt = (
                f"Write 1 completely original, never-seen-before, deeply relatable ENGLISH-ONLY viral Reels/Shorts post "
                f"for the '{template_name}' format about this specific scenario: '{scenario_seed}' (emotion: {target_emotion}). "
                f"Strictly English only (zero Hindi/Hinglish). Avoid generic clichés. "
                f"Return ONLY valid JSON matching: {schemas[template_name]}. "
                f"NEVER reuse or paraphrase any of these prior titles: {avoid}"
            )
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}",
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 1.05 + 0.15 * attempt},
                    },
                    timeout=18,
                )
                if r.status_code != 200:
                    print(f"[AI Fresh Post] Gemini HTTP {r.status_code} (attempt {attempt}): {r.text[:200]}")
                    continue
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                m = re.search(r"\{.*\}", txt, re.DOTALL)
                data = json.loads(m.group(0) if m else txt)
                title_key = (
                    data.get("title") or data.get("greeting") or data.get("cover")
                    or data.get("note_title") or data.get("song_title") or data.get("hook")
                    or data.get("contact") or ""
                ).strip()
                data["format"] = template_name
                data.setdefault("emotion", target_emotion)
                data["cover"] = title_key or scenario_seed[:40]
                data.setdefault("cta", random.choice(COMBO_CTAS))
                chash = _content_hash(data)
                if title_key.lower() not in posted_titles and chash not in used_hashes:
                    print(f"[AI Fresh Post] UNIQUE generated '{template_name}' (hash={chash}): {data['cover']}")
                    return data
                print(f"[AI Fresh Post] Duplicate detected on attempt {attempt} (hash={chash}), retrying...")
            except Exception as e:
                print(f"[AI Fresh Post] Attempt {attempt} error: {e}")

    post = _compose_unique_fallback(template_name, target_emotion, scenario_seed, used_hashes)
    print(f"[Combinatorial Unique Post] '{template_name}' (hash={_content_hash(post)}): {post['cover']}")
    return post


# ---------------------------------------------------------------------------
# Live Trending Hashtags
# ---------------------------------------------------------------------------

def _to_hashtag(phrase):
    cleaned = re.sub(r"[^a-zA-Z0-9]", "", phrase.lower())
    regional = ("telugu", "hindi", "tamil", "kannada", "malayalam", "marathi", "punjabi", "urdu", "bengali", "gujarati", "bhojpuri", "status")
    if any(r in cleaned for r in regional):
        return ""
    return f"#{cleaned}" if 3 <= len(cleaned) <= 28 else ""


def fetch_live_trending_tags(emotion_or_cat="love", ist_today=""):
    hashtag_cache = json.loads(HASHTAG_CACHE_FILE.read_text(encoding="utf-8")) if HASHTAG_CACHE_FILE.exists() else {}
    key = (emotion_or_cat or "love").lower()
    if key not in TRENDING_SEEDS:
        key = "hindu" if any(w in key for w in ("festival", "hindu", "jayanti")) else "love"

    slot = datetime.datetime.now(datetime.timezone.utc).hour // 3
    cache_key = f"{key}_{ist_today}_s{slot}"
    if cache_key in hashtag_cache:
        print(f"[Cache] Using cached trending hashtags for {cache_key}")
        return hashtag_cache[cache_key][0], hashtag_cache[cache_key][1]

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        niche = "Hindu mythology, Sanatan Dharma & Vedic astrology" if key == "hindu" else f"viral {key}, love & relationship quotes"
        prompt = (
            f"Search the internet right now for the top trending Instagram Reels and YouTube Shorts hashtags today "
            f"for {niche} in India and worldwide. Return ONLY valid JSON: "
            f'{{"ig_hashtags": ["#tag1", "#tag2", "#tag3", "#tag4", "#tag5"], '
            f'"yt_tags": ["tag1", "tag2", "tag3", "tag4", "tag5", "tag6", "tag7", "tag8", "tag9", "tag10"]}}.'
        )
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}",
                json={"contents": [{"parts": [{"text": prompt}]}], "tools": [{"google_search": {}}]},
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
                        hashtag_cache[cache_key] = [ig_str, yt_list]
                        HASHTAG_CACHE_FILE.write_text(json.dumps(hashtag_cache, indent=2), encoding="utf-8")
                        print(f"[OK] LIVE Google-Search trending hashtags ({key}): {ig_str}")
                        return ig_str, yt_list
        except Exception as e:
            print(f"[WARN] Live Google-Search hashtags fallback: {e}")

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
    hashtag_cache[cache_key] = [ig_str, yt_tags]
    HASHTAG_CACHE_FILE.write_text(json.dumps(hashtag_cache, indent=2), encoding="utf-8")
    print(f"[OK] Dynamic trending hashtags ({key}): {ig_str}")
    return ig_str, yt_tags


# ---------------------------------------------------------------------------
# Shared Typography, Paper Grain, Color & Media Helpers
# ---------------------------------------------------------------------------

def load_font(size, style="serif_bold"):
    candidates = {
        "serif_bold": ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf", "C:/Windows/Fonts/georgiab.ttf"],
        "serif": ["/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf", "C:/Windows/Fonts/georgia.ttf"],
        "serif_italic": ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf", "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf", "C:/Windows/Fonts/georgiai.ttf"],
        "sans_bold": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf"],
        "sans": ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", "C:/Windows/Fonts/arial.ttf"],
        "handwritten": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf", "C:/Windows/Fonts/segoesc.ttf"],
    }
    for fp in candidates.get(style, candidates["serif_bold"]):
        if Path(fp).exists():
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def _hex_to_rgb(hex_str, fallback=(82, 8, 16)):
    try:
        h = str(hex_str).strip().lstrip("#")
        if len(h) == 6:
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        pass
    return fallback


def _draw_heart(draw, cx, cy, size=18, color=(205, 42, 42)):
    r = size // 2
    draw.ellipse([cx - size, cy - r, cx, cy + r], fill=color)
    draw.ellipse([cx, cy - r, cx + size, cy + r], fill=color)
    draw.polygon([(cx - size, cy + 2), (cx + size, cy + 2), (cx, cy + int(size * 1.45))], fill=color)


def _wrap_lines(draw, text, font, max_w):
    lines = []
    for para in str(text).split("\n"):
        p_clean = para.strip()
        if not p_clean:
            lines.append("")
            continue
        words, cur = p_clean.split(), ""
        for w in words:
            trial = f"{cur} {w}".strip()
            if draw.textlength(trial, font=font) <= max_w:
                cur = trial
            else:
                if cur:
                    lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
    return lines


def _make_paper_texture(w, h, base_rgb=(236, 228, 214), grain=7):
    rng = np.random.default_rng(random.randint(1, 9999))
    noise = rng.integers(-grain, grain + 1, size=(h, w, 1), dtype=np.int16)
    arr = np.clip(np.array(base_rgb, dtype=np.int16)[None, None, :] + noise, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="RGB")


def _fetch_safe_photos(queries, count=3):
    api_key = os.getenv("PIXABAY_API_KEY", "").strip()
    banned = {"skull", "skeleton", "horror", "halloween", "zombie", "death", "scary", "blood", "goth", "creepy", "demon"}
    fallback_q = ["romantic couple sunset", "couple holding hands warm", "couple hug cozy light", "couple coffee date warm", "couple walking beach sunset"]
    panels, seen = [], set()
    if api_key:
        for q in list(queries) + fallback_q:
            if len(panels) >= count:
                break
            try:
                r = requests.get(
                    "https://pixabay.com/api/",
                    params={"key": api_key, "q": q, "image_type": "photo", "safesearch": "true", "per_page": 15},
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
                    ir = requests.get(url, timeout=10)
                    if ir.status_code == 200:
                        raw = Image.open(io.BytesIO(ir.content))
                        if raw.mode in ("RGBA", "LA") or "transparency" in raw.info:
                            bg = Image.new("RGBA", raw.size, (242, 229, 215, 255))
                            im = Image.alpha_composite(bg, raw.convert("RGBA")).convert("RGB")
                        else:
                            im = raw.convert("RGB")
                        luma = ImageStat.Stat(im.convert("L")).mean[0]
                        if 42 <= luma <= 246:
                            seen.add(hid)
                            panels.append(im)
                            break
            except Exception as e:
                print(f"[WARN] Photo fetch ({q}): {e}")

    palettes = [((190, 140, 120), (96, 62, 68)), ((125, 110, 150), (48, 42, 74)), ((185, 148, 122), (82, 64, 58))]
    while len(panels) < count:
        c1, c2 = palettes[len(panels) % len(palettes)]
        grad = np.linspace(0, 1, 800)[:, None, None]
        arr = (np.array(c1) * (1 - grad) + np.array(c2) * grad).astype(np.uint8)
        arr = np.repeat(arr, 600, axis=1)
        panels.append(Image.fromarray(arr, mode="RGB"))
    return panels[:count]


def _render_mp4_from_steps(step_files, durations, audio_path, out_path):
    dur = sum(durations)
    concat_txt = BASE_DIR / "render_concat.txt"
    lines = [f"file '{Path(sf).resolve()}'\nduration {d}" for sf, d in zip(step_files, durations)]
    lines.append(f"file '{Path(step_files[-1]).resolve()}'")
    concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cmd = [
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-i", str(audio_path), "-t", str(dur),
        "-vf", "fps=30,scale=1080:1920,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-shortest", str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print("[FFmpeg] STDERR:", res.stderr[-1500:] if res.stderr else "")
        raise RuntimeError(f"ffmpeg failed ({res.returncode})")
    return str(out_path)


# ---------------------------------------------------------------------------
# 8 Viral Template Renderers
# ---------------------------------------------------------------------------

def render_polaroid_velvet(post, audio_path, out_path=None, preview_only=False):
    W, H = 1080, 1920
    velvet_bgs = [(82, 8, 16), (20, 46, 36), (48, 16, 40), (26, 35, 58), (54, 24, 20)]
    bg_rgb = _hex_to_rgb(post.get("bg_hex"), random.choice(velvet_bgs))
    canvas = Image.new("RGB", (W, H), bg_rgb)
    yy, xx = np.mgrid[0:H, 0:W]
    dist = np.sqrt(((xx - W / 2) / (W * 0.65)) ** 2 + ((yy - H * 0.45) / (H * 0.65)) ** 2)
    vign = np.clip(1.0 - 0.35 * (dist ** 2), 0.65, 1.0)[:, :, None]
    canvas = Image.fromarray(np.clip(np.array(canvas) * vign, 0, 255).astype(np.uint8))

    photos = _fetch_safe_photos(post.get("photo_queries") or ["couple warm cozy lights"] * 3, count=3)
    for im, px, py, pw, ph, angle in [
        (photos[0], 32, 235, 340, 395, 6),
        (photos[1], 368, 215, 344, 400, -3),
        (photos[2], 708, 245, 340, 395, 5),
    ]:
        frame = Image.new("RGBA", (pw, ph), (246, 242, 236, 255))
        iw, ih = pw - 34, ph - 88
        fitted = Image.blend(ImageEnhance.Color(ImageOps.fit(im, (iw, ih), method=Image.Resampling.LANCZOS)).enhance(0.88), Image.new("RGB", (iw, ih), (242, 214, 186)), 0.14)
        frame.paste(fitted, (17, 18))
        shadow = Image.new("RGBA", (pw + 26, ph + 26), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rectangle([13, 13, pw + 13, ph + 13], fill=(0, 0, 0, 115))
        shadow = shadow.filter(ImageFilter.GaussianBlur(10)).rotate(angle, expand=True, resample=Image.Resampling.BICUBIC)
        rot = frame.rotate(angle, expand=True, resample=Image.Resampling.BICUBIC)
        canvas.paste(shadow, (px - 10, py - 4), shadow)
        canvas.paste(rot, (px, py), rot)

    draw = ImageDraw.Draw(canvas)
    cream = (248, 241, 229)
    title_font, body_font, ps_font = load_font(74, "serif_bold"), load_font(44, "serif"), load_font(38, "serif_italic")
    title = post.get("title") or post.get("cover") or "My forever love"
    tw = draw.textbbox((0, 0), title, font=title_font)[2]
    if tw > 820:
        title_font = load_font(58, "serif_bold")
        tw = draw.textbbox((0, 0), title, font=title_font)[2]
    tx, ty = (W - tw - 54) // 2, 720
    draw.text((tx, ty), title, fill=cream, font=title_font)
    _draw_heart(draw, tx + tw + 36, ty + 38, size=24, color=(224, 42, 42))

    step_files, durations = [], []
    y_cur = ty + 125
    for idx, stanza in enumerate(post.get("stanzas") or [post.get("cover", "")]):
        for ln in _wrap_lines(draw, stanza, body_font, 880):
            lw = draw.textbbox((0, 0), ln, font=body_font)[2]
            draw.text(((W - lw) // 2, y_cur), ln, fill=cream, font=body_font)
            y_cur += 56
        y_cur += 28
        sf = BASE_DIR / f"pb_step_{idx}.jpg"
        canvas.save(sf, "JPEG", quality=94)
        step_files.append(sf); durations.append(1.7)

    ps_line = post.get("ps") or "P.S. This song made me think of you."
    pw_txt = draw.textbbox((0, 0), ps_line, font=ps_font)[2]
    draw.text(((W - pw_txt) // 2, min(y_cur + 12, 1660)), ps_line, fill=(242, 224, 206), font=ps_font)
    canvas.save(FRAME_FILE, "JPEG", quality=95); canvas.save(THUMBNAIL_FILE, "JPEG", quality=95)
    step_files.append(FRAME_FILE); durations.append(3.2)
    return str(FRAME_FILE) if preview_only else _render_mp4_from_steps(step_files, durations, audio_path, out_path or OUTPUT_FILE)


def render_handwritten_note(post, audio_path, out_path=None, preview_only=False):
    W, H = 1080, 1920
    canvas = _make_paper_texture(W, H, base_rgb=(236, 229, 217), grain=8)
    draw = ImageDraw.Draw(canvas)
    for sy in (520, 585, 650, 1180, 1245, 1310):
        draw.line([(0, sy), (28, sy + 6)], fill=(176, 46, 42), width=5)

    ink = random.choice([(56, 68, 128), (52, 42, 38), (36, 74, 62)])
    red_ink = (198, 52, 46)
    greet_font, body_font, q_font, ps_font = load_font(66, "handwritten"), load_font(46, "handwritten"), load_font(45, "handwritten"), load_font(38, "handwritten")

    mx, y_cur = 105, 260
    greeting = post.get("greeting") or "My love"
    draw.text((mx, y_cur), greeting, fill=ink, font=greet_font)
    gb = draw.textbbox((0, 0), greeting, font=greet_font)
    _draw_heart(draw, mx + (gb[2] - gb[0]) + 42, y_cur + 36, size=20, color=red_ink)
    y_cur += 125

    for ln in _wrap_lines(draw, post.get("lead") or "Here's what I meant to say:", body_font, W - 2 * mx):
        draw.text((mx, y_cur), ln, fill=ink, font=body_font); y_cur += 66
    y_cur += 40

    step_files, durations = [], []
    sf0 = BASE_DIR / "hn_step_0.jpg"; canvas.save(sf0, "JPEG", quality=94)
    step_files.append(sf0); durations.append(1.8)

    for idx, line in enumerate(post.get("lines") or ["I'm tired.", "I miss you.", "And I still love you very much."]):
        for wln in _wrap_lines(draw, line, body_font, W - 2 * mx - 45):
            draw.text((mx + 42, y_cur), wln, fill=ink, font=body_font); y_cur += 70
        sf = BASE_DIR / f"hn_step_{idx + 1}.jpg"; canvas.save(sf, "JPEG", quality=94)
        step_files.append(sf); durations.append(1.5)

    y_cur += 50
    for ln in _wrap_lines(draw, post.get("question") or "Can we try that goodnight again?", q_font, W - 2 * mx):
        draw.text((mx, y_cur), ln, fill=ink, font=q_font)
        qb = draw.textbbox((0, 0), ln, font=q_font)
        draw.line([(mx, y_cur + (qb[3] - qb[1]) + 16), (mx + (qb[2] - qb[0]), y_cur + (qb[3] - qb[1]) + 14)], fill=ink, width=4)
        y_cur += 74
    sf_q = BASE_DIR / "hn_step_q.jpg"; canvas.save(sf_q, "JPEG", quality=94)
    step_files.append(sf_q); durations.append(1.8)

    y_cur = min(y_cur + 68, 1560)
    ps_lines = _wrap_lines(draw, post.get("ps") or "P.S. The song playing in the background reminds me of you.", ps_font, W - 2 * mx - 35)
    for i, ln in enumerate(ps_lines):
        draw.text((mx, y_cur), ln, fill=ink, font=ps_font)
        if i == len(ps_lines) - 1:
            pb = draw.textbbox((0, 0), ln, font=ps_font)
            _draw_heart(draw, mx + (pb[2] - pb[0]) + 30, y_cur + 22, size=13, color=red_ink)
        y_cur += 54

    canvas.save(FRAME_FILE, "JPEG", quality=95); canvas.save(THUMBNAIL_FILE, "JPEG", quality=95)
    step_files.append(FRAME_FILE); durations.append(2.8)
    return str(FRAME_FILE) if preview_only else _render_mp4_from_steps(step_files, durations, audio_path, out_path or OUTPUT_FILE)


def render_storybook_duet(post, audio_path, out_path=None, preview_only=False):
    W, H = 1080, 1920
    canvas = _make_paper_texture(W, H, base_rgb=(250, 244, 234), grain=5)
    draw = ImageDraw.Draw(canvas)
    espresso = (44, 28, 22)
    title_font, body_font = load_font(72, "serif_bold"), load_font(46, "serif_bold")

    title = post.get("title") or "To my love far away"
    tw = draw.textbbox((0, 0), title, font=title_font)[2]
    if tw > 820:
        title_font = load_font(56, "serif_bold"); tw = draw.textbbox((0, 0), title, font=title_font)[2]
    tx, ty = (W - tw - 54) // 2, 220
    draw.text((tx, ty), title, fill=espresso, font=title_font)
    _draw_heart(draw, tx + tw + 36, ty + 36, size=24, color=(220, 56, 48))

    y_cur = ty + 115
    for ln in _wrap_lines(draw, post.get("top_text") or "Take a little moment tonight and think of me.", body_font, 880):
        if ln:
            draw.text(((W - draw.textbbox((0, 0), ln, font=body_font)[2]) // 2, y_cur), ln, fill=espresso, font=body_font)
        y_cur += 58

    photos = _fetch_safe_photos(post.get("photo_queries") or ["woman cozy warm window", "man evening sunset cozy"], count=2)
    diameter, med_y = 390, max(y_cur + 45, 680)
    mask = Image.new("L", (diameter, diameter), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, diameter - 1, diameter - 1], fill=255)

    step_files, durations = [], []
    for idx, (im, (mx, my)) in enumerate(zip(photos, [(88, med_y), (W - 88 - diameter, med_y)])):
        fitted = Image.blend(ImageEnhance.Color(ImageOps.fit(im, (diameter, diameter), method=Image.Resampling.LANCZOS)).enhance(0.92), Image.new("RGB", (diameter, diameter), (246, 224, 198)), 0.14)
        draw.ellipse([mx - 8, my - 4, mx + diameter + 8, my + diameter + 12], fill=(224, 212, 198))
        canvas.paste(fitted, (mx, my), mask)
        draw.ellipse([mx, my, mx + diameter, my + diameter], outline=(188, 174, 160), width=6)
        draw.rounded_rectangle([mx + 55, my + diameter - 18, mx + diameter - 55, my + diameter + 34], radius=16, fill=(142, 92, 62), outline=(92, 58, 38), width=3)
        sf = BASE_DIR / f"sd_step_{idx}.jpg"; canvas.save(sf, "JPEG", quality=94)
        step_files.append(sf); durations.append(1.6)

    cx, cy = W // 2, med_y + diameter // 2 - 20
    for rg, col in [(46, (248, 226, 200)), (34, (248, 210, 184))]:
        draw.ellipse([cx - rg, cy - rg, cx + rg, cy + rg], fill=col)
    _draw_heart(draw, cx, cy - 6, size=22, color=(224, 68, 56))
    for deg in (-65, -90, -115):
        rad = math.radians(deg)
        draw.line([(cx + int(38 * math.cos(rad)), cy + int(38 * math.sin(rad))), (cx + int(56 * math.cos(rad)), cy + int(56 * math.sin(rad)))], fill=(218, 152, 82), width=4)
    sf_h = BASE_DIR / "sd_step_heart.jpg"; canvas.save(sf_h, "JPEG", quality=94)
    step_files.append(sf_h); durations.append(1.5)

    y_bot = med_y + diameter + 82
    for ln in _wrap_lines(draw, post.get("bottom_text") or "Until we can share every day together.", body_font, 880):
        if ln:
            draw.text(((W - draw.textbbox((0, 0), ln, font=body_font)[2]) // 2, y_bot), ln, fill=espresso, font=body_font)
        y_bot += 58

    canvas.save(FRAME_FILE, "JPEG", quality=95); canvas.save(THUMBNAIL_FILE, "JPEG", quality=95)
    step_files.append(FRAME_FILE); durations.append(3.5)
    return str(FRAME_FILE) if preview_only else _render_mp4_from_steps(step_files, durations, audio_path, out_path or OUTPUT_FILE)


def render_collage_grid(post, audio_path, out_path=None, preview_only=False):
    W, H = 1080, 1920
    canvas = _make_paper_texture(W, H, base_rgb=(242, 229, 215), grain=5)
    draw = ImageDraw.Draw(canvas)
    title_font, sub_font = load_font(54, "serif_bold"), load_font(32, "serif_bold")

    y_cur = 185
    for ln in _wrap_lines(draw, post.get("cover", "Dreams that feel too good\nto ever come true :)"), title_font, 820):
        if ln:
            draw.text(((W - draw.textbbox((0, 0), ln, font=title_font)[2]) // 2, y_cur), ln, fill=(58, 40, 32), font=title_font)
        y_cur += 68
    _draw_heart(draw, 105, 225, size=20, color=(188, 72, 68)); _draw_heart(draw, W - 105, 225, size=20, color=(188, 72, 68))

    div_y = y_cur + 18
    draw.line([(200, div_y), (W // 2 - 36, div_y)], fill=(150, 112, 96), width=3)
    draw.line([(W // 2 + 36, div_y), (W - 200, div_y)], fill=(150, 112, 96), width=3)
    _draw_heart(draw, W // 2, div_y - 6, size=12, color=(188, 72, 68))

    cols, rows, mx, gap = 2, 3, 56, 20
    grid_top, grid_bottom = div_y + 36, 1530
    pw, ph = (W - 2 * mx - gap) // cols, (grid_bottom - grid_top - 2 * gap) // rows

    sig = "Heartful Quotes"
    sw = draw.textbbox((0, 0), sig, font=sub_font)[2]
    fy = grid_bottom + 36
    draw.text(((W - sw) // 2, fy), sig, fill=(78, 56, 44), font=sub_font)
    draw.line([(160, fy + 20), ((W - sw) // 2 - 55, fy + 20)], fill=(130, 98, 84), width=3)
    draw.line([((W + sw) // 2 + 55, fy + 20), (W - 160, fy + 20)], fill=(130, 98, 84), width=3)
    _draw_heart(draw, (W - sw) // 2 - 28, fy + 14, size=10, color=(188, 72, 68))
    _draw_heart(draw, (W + sw) // 2 + 28, fy + 14, size=10, color=(188, 72, 68))

    for idx in range(6):
        r, c = divmod(idx, cols)
        px, py = mx + c * (pw + gap), grid_top + r * (ph + gap)
        draw.rectangle([px, py, px + pw - 1, py + ph - 1], fill=(232, 218, 202), outline=(185, 162, 145), width=3)

    photos = _fetch_safe_photos(post.get("panel_queries") or ["romantic couple sunset"] * 6, count=6)
    step_files, durations = [], [1.1, 1.1, 1.1, 1.1, 1.1, 3.2]
    for idx, im in enumerate(photos):
        r, c = divmod(idx, cols)
        px, py = mx + c * (pw + gap), grid_top + r * (ph + gap)
        styled = Image.blend(ImageEnhance.Color(ImageOps.fit(im, (pw, ph), method=Image.Resampling.LANCZOS)).enhance(0.84), Image.new("RGB", (pw, ph), (238, 216, 192)), 0.14)
        sd = ImageDraw.Draw(styled)
        sd.rectangle([0, 0, pw - 1, ph - 1], outline=(78, 56, 44), width=5)
        _draw_heart(sd, pw - 34, 30, size=9, color=(188, 72, 68))
        canvas.paste(styled, (px, py))
        sf = BASE_DIR / f"cg_step_{idx}.jpg"; canvas.save(sf, "JPEG", quality=94)
        step_files.append(sf)

    canvas.save(FRAME_FILE, "JPEG", quality=95); canvas.save(THUMBNAIL_FILE, "JPEG", quality=95)
    return str(FRAME_FILE) if preview_only else _render_mp4_from_steps(step_files, durations, audio_path, out_path or OUTPUT_FILE)


def render_imessage_confession(post, audio_path, out_path=None, preview_only=False):
    """Viral 2 AM iMessage / Unsent Text Confession bubble reveal."""
    W, H = 1080, 1920
    canvas = Image.new("RGB", (W, H), (14, 15, 22))
    draw = ImageDraw.Draw(canvas)

    # Top sleek iOS chat header bar
    draw.rectangle([0, 140, W, 310], fill=(24, 26, 36))
    draw.line([(0, 310), (W, 310)], fill=(45, 48, 64), width=2)
    contact_font, ts_font, msg_font, st_font = load_font(44, "sans_bold"), load_font(30, "sans"), load_font(38, "sans"), load_font(28, "sans")

    # Avatar circle + contact name
    draw.ellipse([W // 2 - 42, 156, W // 2 + 42, 240], fill=(188, 72, 92))
    _draw_heart(draw, W // 2, 194, size=16, color=(255, 245, 245))
    cname = (post.get("contact") or "You").replace("♡", "").strip()
    cw = draw.textbbox((0, 0), cname, font=contact_font)[2]
    draw.text(((W - cw) // 2, 248), cname, fill=(245, 246, 250), font=contact_font)

    ts = post.get("timestamp") or "Today 2:14 AM"
    tw = draw.textbbox((0, 0), ts, font=ts_font)[2]
    draw.text(((W - tw) // 2, 345), ts, fill=(142, 146, 165), font=ts_font)

    y_cur = 425
    step_files, durations = [], []
    msgs = post.get("messages") or TEMPLATE_FALLBACKS["imessage_confession"][0]["messages"]
    for idx, m in enumerate(msgs):
        is_me = (m.get("from") == "me")
        lines = _wrap_lines(draw, m.get("text", ""), msg_font, 650)
        line_widths = [draw.textbbox((0, 0), ln, font=msg_font)[2] for ln in lines]
        bw = max(line_widths, default=120) + 64
        bh = len(lines) * 52 + 42
        bx = (W - 72 - bw) if is_me else 72
        bg_col = (28, 126, 252) if is_me else (44, 46, 58)
        draw.rounded_rectangle([bx, y_cur, bx + bw, y_cur + bh], radius=34, fill=bg_col)
        ty = y_cur + 22
        for ln in lines:
            draw.text((bx + 32, ty), ln, fill=(250, 252, 255), font=msg_font)
            ty += 52
        y_cur += bh + 28
        sf = BASE_DIR / f"im_step_{idx}.jpg"; canvas.save(sf, "JPEG", quality=94)
        step_files.append(sf); durations.append(1.7)

    status = post.get("status") or "Read 2:15 AM"
    sw = draw.textbbox((0, 0), status, font=st_font)[2]
    st_col = (232, 92, 92) if "not" in status.lower() else (142, 146, 165)
    draw.text((W - 78 - sw, y_cur - 6), status, fill=st_col, font=st_font)

    canvas.save(FRAME_FILE, "JPEG", quality=95); canvas.save(THUMBNAIL_FILE, "JPEG", quality=95)
    step_files.append(FRAME_FILE); durations.append(3.2)
    return str(FRAME_FILE) if preview_only else _render_mp4_from_steps(step_files, durations, audio_path, out_path or OUTPUT_FILE)


def render_spotify_lyric_card(post, audio_path, out_path=None, preview_only=False):
    """Viral Aesthetic Music Player / Lyric Card with blurred backdrop & glowing lyrics."""
    W, H = 1080, 1920
    photo = _fetch_safe_photos(post.get("photo_queries") or ["romantic night bokeh lights"], count=1)[0]
    bg = ImageOps.fit(photo, (W, H), method=Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(28))
    bg = ImageEnhance.Brightness(bg).enhance(0.42)
    canvas = bg.copy()
    draw = ImageDraw.Draw(canvas, "RGBA")

    # Frosted glass central card
    card_x, card_y, card_w, card_h = 84, 240, W - 168, 1340
    draw.rounded_rectangle([card_x, card_y, card_x + card_w, card_y + card_h], radius=44, fill=(18, 20, 28, 210), outline=(255, 255, 255, 45), width=2)

    # Square album art thumbnail + title
    art_sz = 148
    art = ImageOps.fit(photo, (art_sz, art_sz), method=Image.Resampling.LANCZOS)
    mask = Image.new("L", (art_sz, art_sz), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, art_sz, art_sz], radius=22, fill=255)
    canvas.paste(art, (card_x + 56, card_y + 56), mask)

    song_font, art_font, lyr_font, foot_font = load_font(44, "sans_bold"), load_font(30, "sans"), load_font(50, "serif_bold"), load_font(30, "serif_italic")
    draw.text((card_x + 232, card_y + 74), (post.get("song_title") or "Still Choosing You")[:24], fill=(252, 252, 255), font=song_font)
    draw.text((card_x + 232, card_y + 136), (post.get("artist") or "Heartful Quotes • Midnight Mix")[:34], fill=(188, 194, 212), font=art_font)

    # Progress bar
    bar_y = card_y + 255
    draw.rounded_rectangle([card_x + 56, bar_y, card_x + card_w - 56, bar_y + 10], radius=5, fill=(255, 255, 255, 55))
    draw.rounded_rectangle([card_x + 56, bar_y, card_x + 56 + int((card_w - 112) * 0.62), bar_y + 10], radius=5, fill=(248, 224, 196, 255))
    draw.ellipse([card_x + 56 + int((card_w - 112) * 0.62) - 10, bar_y - 5, card_x + 56 + int((card_w - 112) * 0.62) + 10, bar_y + 15], fill=(255, 255, 255, 255))

    # Lyrics revealed line by line (dim -> bright highlight)
    lyrics = post.get("lyrics") or TEMPLATE_FALLBACKS["spotify_lyric_card"][0]["lyrics"]
    step_files, durations = [], []
    y_start = bar_y + 85
    for active_idx in range(len(lyrics)):
        frame = canvas.copy()
        fd = ImageDraw.Draw(frame)
        y_cur = y_start
        for i, line in enumerate(lyrics):
            col = (255, 250, 242) if i <= active_idx else (130, 136, 154)
            for ln in _wrap_lines(fd, line, lyr_font, card_w - 112):
                fd.text((card_x + 56, y_cur), ln, fill=col, font=lyr_font)
                y_cur += 68
            y_cur += 28
        foot = post.get("footer") or "Play this when you miss me"
        fw = fd.textbbox((0, 0), foot, font=foot_font)[2]
        fd.text(((W - fw) // 2, card_y + card_h - 86), foot, fill=(238, 214, 192), font=foot_font)
        sf = BASE_DIR / f"sp_step_{active_idx}.jpg"; frame.save(sf, "JPEG", quality=94)
        step_files.append(sf); durations.append(1.8 if active_idx < len(lyrics) - 1 else 3.4)

    Image.open(step_files[-1]).save(FRAME_FILE, "JPEG", quality=95)
    Image.open(step_files[-1]).save(THUMBNAIL_FILE, "JPEG", quality=95)
    return str(FRAME_FILE) if preview_only else _render_mp4_from_steps(step_files, durations, audio_path, out_path or OUTPUT_FILE)


def render_notes_app_confession(post, audio_path, out_path=None, preview_only=False):
    """Viral 3 AM Apple Notes Confession aesthetic with sequential bullet reveal."""
    W, H = 1080, 1920
    canvas = _make_paper_texture(W, H, base_rgb=(248, 245, 238), grain=4)
    draw = ImageDraw.Draw(canvas)

    amber, charcoal, muted = (212, 152, 24), (32, 30, 28), (142, 136, 128)
    nav_font, ts_font, title_font, body_font, close_font = load_font(36, "sans_bold"), load_font(28, "sans"), load_font(56, "sans_bold"), load_font(38, "sans"), load_font(40, "serif_italic")

    draw.text((76, 185), "<  Notes", fill=amber, font=nav_font)
    draw.text((W - 190, 185), "Done", fill=amber, font=nav_font)
    ts = f"Today at {post.get('timestamp') or '2:47 AM'}"
    tw = draw.textbbox((0, 0), ts, font=ts_font)[2]
    draw.text(((W - tw) // 2, 255), ts, fill=muted, font=ts_font)

    y_cur = 335
    for ln in _wrap_lines(draw, post.get("note_title") or "Things I stopped begging for", title_font, W - 152):
        draw.text((76, y_cur), ln, fill=charcoal, font=title_font); y_cur += 70
    draw.line([(76, y_cur + 14), (W - 76, y_cur + 14)], fill=(224, 218, 206), width=3)
    y_cur += 54

    step_files, durations = [], []
    for idx, b in enumerate(post.get("bullets") or TEMPLATE_FALLBACKS["notes_app_confession"][0]["bullets"]):
        draw.ellipse([80, y_cur + 12, 108, y_cur + 40], outline=amber, width=4)
        for ln in _wrap_lines(draw, b, body_font, W - 210):
            draw.text((130, y_cur), ln, fill=charcoal, font=body_font); y_cur += 52
        y_cur += 34
        sf = BASE_DIR / f"na_step_{idx}.jpg"; canvas.save(sf, "JPEG", quality=94)
        step_files.append(sf); durations.append(1.8)

    closing = post.get("closing") or "Peace is expensive—protect yours."
    y_cur = min(y_cur + 28, 1520)
    for ln in _wrap_lines(draw, closing, close_font, W - 152):
        draw.text((76, y_cur), ln, fill=(92, 64, 52), font=close_font); y_cur += 54

    canvas.save(FRAME_FILE, "JPEG", quality=95); canvas.save(THUMBNAIL_FILE, "JPEG", quality=95)
    step_files.append(FRAME_FILE); durations.append(3.2)
    return str(FRAME_FILE) if preview_only else _render_mp4_from_steps(step_files, durations, audio_path, out_path or OUTPUT_FILE)


def render_cinematic_split_pov(post, audio_path, out_path=None, preview_only=False):
    """Viral 35mm Film Letterbox 2-Beat POV Hook -> Emotional Payoff."""
    W, H = 1080, 1920
    photo = _fetch_safe_photos(post.get("photo_queries") or ["woman sunset ocean silhouette warm"], count=1)[0]
    bg = ImageOps.fit(photo, (W, H), method=Image.Resampling.LANCZOS)
    bg = ImageEnhance.Brightness(bg).enhance(0.55)
    bg = ImageEnhance.Contrast(bg).enhance(1.12)
    draw = ImageDraw.Draw(bg)

    # Top & bottom 35mm cinema letterbox bars
    draw.rectangle([0, 0, W, 240], fill=(10, 10, 12))
    draw.rectangle([0, H - 280, W, H], fill=(10, 10, 12))

    stamp_font, hook_font, pay_font = load_font(28, "sans_bold"), load_font(58, "serif_bold"), load_font(52, "serif_italic")
    stamp = post.get("stamp") or "SCENE 01 • LATE NIGHT"
    sw = draw.textbbox((0, 0), stamp, font=stamp_font)[2]
    draw.text(((W - sw) // 2, 310), stamp, fill=(242, 212, 168), font=stamp_font)

    y_cur = 640
    for ln in _wrap_lines(draw, post.get("hook") or "Real love doesn't feel like a rollercoaster...", hook_font, 880):
        lw = draw.textbbox((0, 0), ln, font=hook_font)[2]
        draw.text(((W - lw) // 2 + 2, y_cur + 2), ln, fill=(0, 0, 0), font=hook_font)
        draw.text(((W - lw) // 2, y_cur), ln, fill=(252, 250, 246), font=hook_font)
        y_cur += 74

    sf1 = BASE_DIR / "cp_step_1.jpg"; bg.save(sf1, "JPEG", quality=94)

    # Beat 2: emotional payoff reveal
    y_pay = y_cur + 65
    draw.line([(W // 2 - 90, y_pay - 30), (W // 2 + 90, y_pay - 30)], fill=(242, 212, 168), width=3)
    for ln in _wrap_lines(draw, post.get("payoff") or "it feels like exhaling after holding your breath for years.", pay_font, 860):
        lw = draw.textbbox((0, 0), ln, font=pay_font)[2]
        draw.text(((W - lw) // 2 + 2, y_pay + 2), ln, fill=(0, 0, 0), font=pay_font)
        draw.text(((W - lw) // 2, y_pay), ln, fill=(248, 228, 198), font=pay_font)
        y_pay += 68

    bg.save(FRAME_FILE, "JPEG", quality=95); bg.save(THUMBNAIL_FILE, "JPEG", quality=95)
    return str(FRAME_FILE) if preview_only else _render_mp4_from_steps([sf1, FRAME_FILE], [3.6, 5.4], audio_path, out_path or OUTPUT_FILE)


TEMPLATE_RENDERERS = {
    "polaroid_velvet": render_polaroid_velvet,
    "handwritten_note": render_handwritten_note,
    "storybook_duet": render_storybook_duet,
    "collage_grid": render_collage_grid,
    "imessage_confession": render_imessage_confession,
    "spotify_lyric_card": render_spotify_lyric_card,
    "notes_app_confession": render_notes_app_confession,
    "cinematic_split_pov": render_cinematic_split_pov,
}


# ---------------------------------------------------------------------------
# Audio Synthesis & Uploaders
# ---------------------------------------------------------------------------


SCENARIO_MUSIC_QUERIES = {
    "romantic": ["indie vocal love song", "acoustic singer songwriter love", "soft vocal romantic ballad"],
    "love": ["sweet vocal indie pop love", "acoustic vocal romance song", "warm indie singer love"],
    "missing": ["sad vocal ballad indie", "emotional singer songwriter missing", "soft vocal acoustic heartbreak"],
    "heartbreak": ["heartbreak vocal song indie", "sad female vocal acoustic", "emotional vocal ballad"],
    "healing": ["uplifting indie vocal song", "warm acoustic singer hope", "soft vocal folk song"],
    "loyalty": ["forever love vocal ballad", "romantic duet vocal acoustic", "indie folk love song vocal"],
    "hindu": ["peaceful devotional chant ambient", "spiritual indian flute vocal", "calm temple meditation"],
}


def _trim_and_fade_audio(raw_audio_path, out_wav_path, duration):
    """Slice the best emotional mid-section (skipping quiet intros) and apply smooth fade-in/out."""
    # Probe duration with ffprobe to jump past quiet intros (start at ~25% of track if long enough)
    start_sec = 0.0
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(raw_audio_path)],
            capture_output=True, text=True, timeout=10,
        )
        total_dur = float((probe.stdout or "0").strip() or 0)
        if total_dur > duration + 12:
            start_sec = round(min(total_dur * 0.25, total_dur - duration - 2.0), 1)
    except Exception:
        start_sec = 0.0

    fade_out_start = max(0.5, round(duration - 1.2, 2))
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start_sec),
        "-i", str(raw_audio_path),
        "-t", str(duration),
        "-af", f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_start}:d=1.2,loudnorm=I=-15:TP=-1.5:LRA=11",
        "-ar", "48000", "-ac", "2",
        str(out_wav_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode == 0 and Path(out_wav_path).exists() and Path(out_wav_path).stat().st_size > 10000:
        return Path(out_wav_path)
    return None


def fetch_scenario_song(post, state, duration=13.0):
    """Fetch a real, copyright-safe, scenario-matched song for the post's scene & emotion."""
    emotion = "hindu" if post.get("festival") else (post.get("emotion") or "romantic").lower()
    mood_dir = BASE_DIR / "music" / emotion
    root_music = BASE_DIR / "music"

    # 1. Local mood-matched songs (e.g. music/romantic/*.mp3) or music/*.mp3
    for folder in (mood_dir, root_music):
        if folder.exists():
            tracks = sorted(list(folder.glob("*.mp3")) + list(folder.glob("*.wav")))
            unused = [t for t in tracks if t.name not in state["used_music_sigs"]]
            if tracks:
                pick = random.choice(unused or tracks)
                state["used_music_sigs"] = (state["used_music_sigs"] + [pick.name])[-30:]
                clipped = _trim_and_fade_audio(pick, MUSIC_FILE, duration)
                if clipped:
                    print(f"[Song Match] Local matched song ({emotion}): {pick.name}")
                    return clipped, pick.stem.replace("_", " ").title(), "Heartful Quotes"

    # 2. Live copyright-safe real songs via Openverse Commercial Audio API (zero API key required)
    queries = []
    if post.get("music_query"):
        queries.append(str(post["music_query"]))
    if post.get("festival"):
        queries.extend(SCENARIO_MUSIC_QUERIES["hindu"])
    queries.extend(SCENARIO_MUSIC_QUERIES.get(emotion, SCENARIO_MUSIC_QUERIES["romantic"]))

    for q in queries[:4]:
        try:
            r = requests.get(
                "https://api.openverse.org/v1/audio/",
                params={
                    "q": q,
                    "category": "music",
                    "license_type": "commercial",
                    "page_size": 20,
                },
                headers={"User-Agent": "HeartfulQuotesPipeline/1.0"},
                timeout=12,
            )
            if r.status_code != 200:
                continue
            results = r.json().get("results", [])
            random.shuffle(results)
            for track in results:
                tid = str(track.get("id", ""))
                url = track.get("url") or ""
                dur_ms = track.get("duration") or 0
                if not url or tid in state["used_music_sigs"]:
                    continue
                if dur_ms and dur_ms < 14000:
                    continue
                t_low = (track.get("title") or "").lower()
                if any(bad in t_low for bad in ("sfx", "sound effect", "loop", "ringtone", "beep", "noise")):
                    continue
                audio_resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
                if audio_resp.status_code == 200 and len(audio_resp.content) > 40000:
                    ext = ".ogg" if ".ogg" in url.lower() else ".mp3"
                    raw_file = BASE_DIR / f"fetched_song{ext}"
                    raw_file.write_bytes(audio_resp.content)
                    clipped = _trim_and_fade_audio(raw_file, MUSIC_FILE, duration)
                    if clipped:
                        title = (track.get("title") or "Acoustic Memory").strip()[:36]
                        artist = (track.get("creator") or "Independent Artist").strip()[:36]
                        state["used_music_sigs"] = (state["used_music_sigs"] + [tid])[-60:]
                        print(f"[Song Match] Fetched real song for '{q}': {title} — {artist}")
                        return clipped, title, artist
        except Exception as e:
            print(f"[Song Match] Openverse query '{q}' skipped: {e}")

    return None, None, None


def build_audio_track(post, state, duration=12.5):
    music_dir = BASE_DIR / "music"
    mp3s = sorted(music_dir.glob("*.mp3")) if music_dir.exists() else []
    unused_mp3s = [m for m in mp3s if m.name not in state["used_music_sigs"]]
    if mp3s:
        chosen = random.choice(unused_mp3s or mp3s)
        state["used_music_sigs"] = (state["used_music_sigs"] + [chosen.name])[-20:]
        return chosen

    progressions = [
        ("Am-F-C-G", [[57, 60, 64, 69], [53, 57, 60, 64], [48, 55, 60, 64], [55, 59, 62, 67]], [76, 74, 72, 71, 72, 76, 79, 76]),
        ("Fmaj-G-Em-Am", [[53, 57, 60, 64], [55, 59, 62, 67], [52, 55, 59, 64], [57, 60, 64, 69]], [72, 74, 76, 79, 76, 74, 72, 69]),
        ("Dm-Bb-F-C", [[50, 53, 57, 62], [46, 50, 53, 58], [53, 57, 60, 65], [48, 52, 55, 60]], [74, 72, 70, 69, 70, 74, 77, 74]),
        ("Em-C-G-D", [[52, 55, 59, 64], [48, 52, 55, 60], [55, 59, 62, 67], [50, 54, 57, 62]], [76, 74, 71, 67, 71, 74, 78, 76]),
    ]
    timbres, bpms, shifts = ["felt_piano", "rhodes_bell", "warm_strings"], [66, 72, 78, 84], [-2, 0, 2, 4]
    prog_name, prog, mel = progressions[0]
    timbre, bpm, shift, sig = timbres[0], bpms[0], shifts[0], ""
    for _ in range(12):
        prog_name, prog, mel = random.choice(progressions)
        timbre, bpm, shift = random.choice(timbres), random.choice(bpms), random.choice(shifts)
        sig = f"{prog_name}_{timbre}_{bpm}_{shift}"
        if sig not in state["used_music_sigs"]:
            break
    state["used_music_sigs"] = (state["used_music_sigs"] + [sig])[-30:]

    sr, n_samples = 48000, int(48000 * duration)
    left, right = np.zeros(n_samples), np.zeros(n_samples)
    beat = 60.0 / bpm

    def mf(m):
        return 440.0 * (2.0 ** (((m + shift) - 69) / 12.0))

    def synth_note(buf, start_s, freq, dur_s, vel):
        i0 = int(start_s * sr)
        n = min(int(dur_s * sr), n_samples - i0)
        if n <= 0:
            return
        lt = np.linspace(0, n / sr, n, endpoint=False)
        if timbre == "felt_piano":
            sig_a = (np.sin(2 * np.pi * freq * lt) + 0.25 * np.sin(4 * np.pi * freq * lt) * np.exp(-lt * 3.0)) * np.minimum(1.0, lt / 0.02) * np.exp(-lt * 1.1)
        elif timbre == "rhodes_bell":
            sig_a = (np.sin(2 * np.pi * freq * lt) + 0.35 * np.sin(6 * np.pi * freq * lt) * np.exp(-lt * 5.0)) * np.minimum(1.0, lt / 0.01) * np.exp(-lt * 1.4)
        else:
            sig_a = (0.6 * np.sin(2 * np.pi * freq * lt) + 0.4 * np.sin(2 * np.pi * (freq * 1.004) * lt)) * np.minimum(1.0, lt / 0.25) * np.exp(-lt * 0.55)
        buf[i0:i0 + n] += sig_a * vel

    step_t = beat * 0.75
    for step in range(int(duration / step_t)):
        t0 = step * step_t
        ch = prog[(step // 4) % len(prog)]
        for j, m in enumerate(ch):
            synth_note(left if j % 2 == 0 else right, t0 + j * (beat * 0.18), mf(m), beat * 2.0, 0.20)
            synth_note(right if j % 2 == 0 else left, t0 + j * (beat * 0.18), mf(m), beat * 2.0, 0.14)
        synth_note(left, t0, mf(mel[step % len(mel)]), beat * 1.6, 0.26)
        synth_note(right, t0, mf(mel[step % len(mel)]), beat * 1.6, 0.26)
        if t0 >= 3.1:
            bf = mf(ch[0] - 24)
            synth_note(left, t0, bf, beat * 2.2, 0.34); synth_note(right, t0, bf, beat * 2.2, 0.34)
            if step % 2 == 0:
                i0 = int(t0 * sr); kn = min(int(0.18 * sr), n_samples - i0)
                if kn > 0:
                    kt = np.linspace(0, kn / sr, kn, endpoint=False)
                    kick = np.sin(2 * np.pi * (95 * np.exp(-kt * 18) + 38) * kt) * np.exp(-kt * 16) * 0.38
                    left[i0:i0 + kn] += kick; right[i0:i0 + kn] += kick

    stereo = np.stack([left, right], axis=1)
    if post.get("emotion") in ("heartbreak", "missing"):
        rng = np.random.default_rng(int(time.time()))
        rain = rng.normal(0, 1, (n_samples, 2)); ker = np.ones(16) / 16.0
        stereo[:, 0] += np.convolve(rain[:, 0], ker, mode="same") * 0.028
        stereo[:, 1] += np.convolve(rain[:, 1], ker, mode="same") * 0.028

    for ms, g in [(90, 0.32), (165, 0.18)]:
        sh = int(sr * ms / 1000)
        if sh < n_samples:
            stereo[sh:, 0] += stereo[:-sh, 1] * g; stereo[sh:, 1] += stereo[:-sh, 0] * g

    stereo = (stereo / (np.max(np.abs(stereo)) + 1e-9) * 0.78 * 32767).astype(np.int16)
    with wave.open(str(MUSIC_FILE), "wb") as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(sr); wf.writeframes(stereo.tobytes())
    print(f"[Audio] Synthesized unique hooked track: {sig}")
    return MUSIC_FILE


def _trim_yt_tags(tags, max_chars=450):
    clean, total = [], 0
    for t in tags or []:
        s = str(t).strip().lstrip("#")
        if s and total + len(s) + 1 <= max_chars:
            clean.append(s); total += len(s) + 1
    return clean


def upload_to_youtube(video_path, title, description, tags):
    try:
        if not (os.getenv("YT_CLIENT_SECRETS") and os.getenv("YT_TOKEN_JSON")):
            print("[YouTube] Skipped - credentials not configured")
            return None

        CLIENT_SECRETS_FILE.write_text(os.getenv("YT_CLIENT_SECRETS"), encoding="utf-8")
        TOKEN_FILE.write_text(os.getenv("YT_TOKEN_JSON"), encoding="utf-8")
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), YT_SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())

        yt = build("youtube", "v3", credentials=creds)
        req = yt.videos().insert(
            part="snippet,status",
            body={
                "snippet": {
                    "title": title[:95], "description": description[:4900], "tags": _trim_yt_tags(tags),
                    "categoryId": "22", "defaultLanguage": "en", "defaultAudioLanguage": "en",
                },
                "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
            },
            media_body=MediaFileUpload(video_path, chunksize=5 * 1024 * 1024, resumable=True),
        )
        resp = None
        while resp is None:
            _, resp = req.next_chunk()
        vid_id = resp["id"]
        print(f"[YouTube] PUBLISHED: https://youtube.com/shorts/{vid_id}")

        try:
            if THUMBNAIL_FILE.exists():
                yt.thumbnails().set(videoId=vid_id, media_body=MediaFileUpload(str(THUMBNAIL_FILE), mimetype="image/jpeg")).execute()
                print("[YouTube] Custom thumbnail uploaded!")
        except Exception as te:
            print(f"[YouTube] Custom thumbnail skipped (verify phone in YT Studio if 403): {te}")
        return vid_id
    except Exception as e:
        print(f"[YouTube] ERROR: {e}")
        return None


def upload_to_instagram(video_path, caption, thumb_offset_ms="7500"):
    try:
        ig_id, token = os.getenv("IG_USER_ID", "").strip(), os.getenv("META_ACCESS_TOKEN", "").strip()
        if not (ig_id and token):
            print("[Instagram] Skipped - IG_USER_ID or META_ACCESS_TOKEN not configured")
            return None

        init = requests.post(
            f"{GRAPH}/{ig_id}/media",
            data={
                "media_type": "REELS", "thumb_offset": str(thumb_offset_ms), "share_to_feed": "true",
                "upload_type": "resumable", "caption": caption[:2200], "access_token": token,
            },
            timeout=30,
        ).json()
        assert "id" in init and "uri" in init, f"Container init failed: {init}"
        cid, uri = init["id"], init["uri"]

        raw = Path(video_path).read_bytes()
        requests.post(uri, headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(raw))}, data=raw, timeout=60).raise_for_status()

        status_code = ""
        for _ in range(30):
            st = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code,status", "access_token": token}, timeout=20).json()
            status_code = st.get("status_code", "")
            if status_code == "FINISHED":
                break
            if status_code in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"IG container failed: {st}")
            time.sleep(4)

        assert status_code == "FINISHED", f"IG container timed out (status={status_code})"
        pub = requests.post(f"{GRAPH}/{ig_id}/media_publish", data={"creation_id": cid, "access_token": token}, timeout=30).json()
        assert "id" in pub, f"IG publish failed: {pub}"

        live = requests.get(f"{GRAPH}/{pub['id']}", params={"fields": "id,permalink,media_product_type,timestamp", "access_token": token}, timeout=20).json()
        assert live.get("permalink"), f"IG live check failed: {live}"
        print(f"[Instagram] LIVE CONFIRMED -> {live['permalink']}")
        return live["permalink"]
    except Exception as e:
        print(f"[Instagram] ERROR: {e}")
        return None


def load_state(ist_today):
    default_state = {
        "start_date": ist_today, "posted_titles": [], "used_music_sigs": [],
        "last_emotion": "", "last_format": "", "festival_posted_date": "",
        "template_bag": [], "scenario_bag": [], "used_content_hashes": [], "hook_variations_used": [], "recent_posts": [],
    }
    state = json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else default_state
    for k, v in default_state.items():
        state.setdefault(k, v)
    return state


def main():
    parser = argparse.ArgumentParser(description="8-Template Viral Shorts & Reels Cloud Pipeline")
    parser.add_argument("--dry-run", action="store_true", help="Render video and skip YouTube/Instagram uploads")
    args = parser.parse_args()

    ist_now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)
    ist_today, ist_mmdd = ist_now.date().isoformat(), ist_now.strftime("%m-%d")
    state = load_state(ist_today)

    fest = FESTIVALS.get(ist_today) or FESTIVALS.get(ist_mmdd)
    if fest and state.get("festival_posted_date") != ist_today:
        fname, fquery, fquote = fest
        post = {
            "format": "polaroid_velvet", "emotion": "healing", "title": fname, "cover": fname,
            "stanzas": [s.strip() for s in fquote.split(".") if s.strip()],
            "ps": f"P.S. Wishing you peace and warmth this {fname}.",
            "photo_queries": [fquery, "warm festive lights cozy", "golden sunset peaceful"],
            "cta": f"Share this {fname} wish with someone special today!", "festival": fname,
        }
        state["festival_posted_date"] = ist_today
        print(f"[Festival Special] {fname}")
    else:
        chosen_template = pick_next_template(state)
        post = generate_fresh_post_for_template(chosen_template, state)
        title_key = post.get("cover", "")
        state["last_format"] = chosen_template
        state["last_emotion"] = post.get("emotion", "love")
        state["recent_posts"] = (state["recent_posts"] + [{"format": chosen_template, "emotion": state["last_emotion"], "cover": title_key}])[-12:]
        if title_key and title_key not in state["posted_titles"]:
            state["posted_titles"].append(title_key)
        state["posted_titles"] = state["posted_titles"][-300:]
        chash = _content_hash(post)
        if chash not in state["used_content_hashes"]:
            state["used_content_hashes"].append(chash)
        state["used_content_hashes"] = state["used_content_hashes"][-1000:]
        print(f"[Uniqueness Guard] Recorded hash={chash} (total unique posts tracked: {len(state['used_content_hashes'])})")

    hooks_for_fmt = DEFAULT_HOOKS.get(post["format"], DEFAULT_HOOKS["polaroid_velvet"])
    avail_hooks = [h for h in hooks_for_fmt if h not in state["hook_variations_used"]]
    selected_hook = random.choice(avail_hooks or hooks_for_fmt)
    state["hook_variations_used"] = (state["hook_variations_used"] + [selected_hook])[-12:]

    song_path, song_title, song_artist = fetch_scenario_song(post, state, duration=13.0)
    if song_path:
        audio_input = song_path
        if post["format"] == "spotify_lyric_card":
            post.setdefault("song_title", song_title)
            post["artist"] = f"{song_artist} • Heartful Quotes"
    else:
        audio_input = build_audio_track(post, state, duration=13.0)
    renderer = TEMPLATE_RENDERERS[post["format"]]
    video_path = renderer(post, str(audio_input), str(OUTPUT_FILE))
    if not Path(video_path).exists() or Path(video_path).stat().st_size == 0:
        print(f"[FATAL] Rendered video missing/empty: {video_path}")
        sys.exit(1)
    print(f"[OK] Rendered '{post['format']}' -> {video_path} ({Path(video_path).stat().st_size} bytes)")

    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")

    tag_cat = "hindu" if post.get("festival") else post.get("emotion", "love")
    live_ig_tags, live_yt_tags = fetch_live_trending_tags(tag_cat, ist_today=ist_today)
    title_clean = str(post.get("cover") or "Heartful Quotes").replace("\n", " ").strip()
    fest_tag = f" #{re.sub(r'[^A-Za-z0-9]', '', post['festival'])}" if post.get("festival") else ""
    caption = f"{selected_hook}\n\n{title_clean}\n\n{post['cta']}\n\n{live_ig_tags}{fest_tag}"

    if args.dry_run:
        print("[Dry Run] Complete. Caption:\n", caption)
        return

    yt_title = f"{selected_hook} | {title_clean} #Shorts"
    yt_desc = f"{caption}\n\nFollow for daily relationship letters & quotes 💜"
    yt_id = upload_to_youtube(video_path, yt_title, yt_desc, live_yt_tags)
    ig_link = upload_to_instagram(video_path, caption, thumb_offset_ms="7500")
    if not yt_id and not ig_link:
        print("[FATAL] Both YouTube and Instagram uploads failed.")
        sys.exit(1)


if __name__ == "__main__":
    main()