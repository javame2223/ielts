#!/usr/bin/env python3
"""Renders every Listening section to audio/listening-NN.mp3 using Edge Neural voices
with Cambridge IELTS 16/18 calibrated studio acoustics and dynamic phrase pacing.

Usage:
  python gen_audio.py [--out DIR] [--force] [--manifest PATH] [only_number ...]
"""
import asyncio, hashlib, json, os, random, re, subprocess, sys, tempfile
import numpy as np
import edge_tts
from build import ROOT, listening_units

SR = 24000
FEMALE_POOL = [
    "en-GB-LibbyNeural",
    "en-GB-SoniaNeural",
    "en-GB-HollieNeural",
    "en-AU-NatashaNeural",
    "en-NZ-MollyNeural",
    "en-CA-ClaraNeural",
]
MALE_POOL = [
    "en-GB-RyanNeural",
    "en-GB-OliverNeural",
    "en-IE-ConnorNeural",
    "en-NZ-MitchellNeural",
    "en-AU-WilliamMultilingualNeural",
    "en-CA-LiamNeural",
]
NARRATOR = "en-GB-OliverNeural"

EQ_FEMALE = (
    "highpass=f=70,"
    "lowshelf=f=220:g=1.6:t=q:w=0.85,"
    "equalizer=f=650:t=o:w=1.1:g=-2.0,"
    "equalizer=f=2700:t=o:w=1.3:g=-1.8,"
    "highshelf=f=6800:g=-1.5,"
    "aecho=0.8:0.88:12:0.05"
)
EQ_MALE = (
    "highpass=f=65,"
    "lowshelf=f=230:g=2.8:t=q:w=0.85,"
    "equalizer=f=620:t=o:w=1.1:g=-2.4,"
    "equalizer=f=2600:t=o:w=1.3:g=-2.2,"
    "highshelf=f=6500:g=-1.8,"
    "aecho=0.8:0.88:12:0.05"
)
EQ = EQ_MALE + ",loudnorm=I=-17:TP=-1.5:LRA=7"

_REPAIR_RE = re.compile(
    r"\b(wait|hang on|sorry|actually|i mean|hmm|well,|uh\b|mm\b|however|in reality|"
    r"contrary to|turns out|instead|surprisingly|double [a-z]|quarter to|half past|"
    r"unless|except)\b|[A-Z],\s*[A-Z],\s*[A-Z]|\d",
    re.I,
)
_FAST_BRIDGE_RE = re.compile(
    r"^(good (morning|afternoon)|hello|hi|oh,|yeah|yes,|sure|right|okay|ok\b|"
    r"fair enough|got it|no problem|thanks|that's (fine|great)|sounds good|of course)\b",
    re.I,
)
_BACKCHANNEL_RE = re.compile(r"^(ha\b|mm+|oh, really|right\?|yeah,|sure\b|i see\b)", re.I)


def trim(arr, thr=0.005, pad=0.032):
    idx = np.where(np.abs(arr) > thr)[0]
    if not len(idx):
        return arr
    s = max(0, idx[0] - int(pad * 0.7 * SR))
    e = min(len(arr), idx[-1] + int(pad * SR))
    out = arr[s:e].copy()
    fade = min(int(0.008 * SR), len(out) // 4)
    if fade > 1:
        r = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        out[:fade] *= r
        out[-fade:] *= r[::-1]
    return out


def assign_voices(n, voices):
    vmap = {}
    f_idx, m_idx = n % len(FEMALE_POOL), n % len(MALE_POOL)
    for sp, g in voices.items():
        if g == "f":
            vmap[sp] = FEMALE_POOL[f_idx % len(FEMALE_POOL)]
            f_idx += 1
        else:
            vmap[sp] = MALE_POOL[m_idx % len(MALE_POOL)]
            m_idx += 1
    return vmap


def _split_clauses(text):
    raw_parts = [
        p.strip()
        for p in re.split(r"(?<!Mr)(?<!Ms)(?<!Dr)(?<!Mrs)(?<=[.!?])\s+|(?<=—)\s+|(?<=;)\s+", text.strip())
        if p.strip()
    ]
    merged = []
    for p in raw_parts:
        if merged and (len(merged[-1].split()) < 10 or len(merged[-1].split()) + len(p.split()) <= 26):
            merged[-1] = merged[-1] + " " + p
        else:
            merged.append(p)
    return merged or [text.strip()]


def build_segments(n, u, vmap):
    cat = u["cat"]
    turns = u["lines"]
    rnd = random.Random(n + 101)
    segs = [
        (NARRATOR, True, "-2%", "+0Hz", 0.25, f"{cat}. {u['ctx']} First, you have some time to look at questions one to ten."),
        (NARRATOR, True, "-2%", "+0Hz", 10.0, "Now listen carefully and answer questions one to ten."),
    ]
    total_words = sum(len(tx.split()) for _, tx in turns)
    words_so_far = 0
    mid_inserted = (cat == "Section 4")
    first_spoken = True
    lec_slow_toggle = False

    for ti, (sp, tx) in enumerate(turns):
        v = vmap[sp]
        is_male = v in MALE_POOL
        clauses = _split_clauses(tx)

        # Classify and merge consecutive clauses with same tempo bucket to minimize API handshakes
        bucketed = []
        for ci, cl in enumerate(clauses):
            if _REPAIR_RE.search(cl):
                cls = "slow"
            elif _FAST_BRIDGE_RE.match(cl) or (len(cl.split()) <= 11 and cat != "Section 4"):
                cls = "fast"
            elif cat == "Section 4":
                lec_slow_toggle = not lec_slow_toggle
                cls = "lslow" if lec_slow_toggle else "lfast"
            else:
                cls = "norm"
            if bucketed and bucketed[-1][0] == cls and len(bucketed[-1][1].split()) + len(cl.split()) <= 52:
                bucketed[-1] = (cls, bucketed[-1][1] + " " + cl)
            else:
                bucketed.append((cls, cl))

        for ci, (cls, cl) in enumerate(bucketed):
            if first_spoken:
                gap = 1.5
                first_spoken = False
            elif ci > 0:
                gap = rnd.uniform(0.18, 0.34)
            elif cat in ("Section 1", "Section 3") and _BACKCHANNEL_RE.match(cl) and rnd.random() < 0.45:
                gap = -0.05
            else:
                gap = rnd.uniform(0.14, 0.32) if cat in ("Section 1", "Section 3") else rnd.uniform(0.28, 0.48)

            if cls == "slow":
                rate, pitch = f"-{rnd.randint(5, 9)}%", "-1Hz"
                if gap > 0:
                    gap = max(gap, rnd.uniform(0.32, 0.48))
            elif cls == "fast":
                rate, pitch = f"+{rnd.randint(8, 13)}%", ("+1Hz" if "?" in cl else "+0Hz")
            elif cls == "lslow":
                rate, pitch = f"-{rnd.randint(4, 7)}%", "-1Hz"
            elif cls == "lfast":
                rate, pitch = f"+{rnd.randint(6, 11)}%", "+0Hz"
            else:
                rate, pitch = f"+{rnd.randint(2, 7)}%", "+0Hz"

            segs.append((v, is_male, rate, pitch, gap, cl))

        words_so_far += len(tx.split())
        if not mid_inserted and ti < len(turns) - 2 and words_so_far >= total_words * 0.48:
            mid_inserted = True
            segs.append((NARRATOR, True, "-2%", "+0Hz", 1.1,
                         "Before you hear the rest of the recording, you have some time to look at the remaining questions."))
            segs.append((NARRATOR, True, "-2%", "+0Hz", 4.2, "Now listen carefully."))
            first_spoken = True

    segs.append((NARRATOR, True, "-2%", "+0Hz", 1.8,
                 f"That is the end of {cat.lower()}. You now have half a minute to check your answers."))
    return segs


def _decode_eq(mp3_path, is_male):
    af = EQ_MALE if is_male else EQ_FEMALE
    p = subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", mp3_path, "-af", af, "-f", "f32le", "-ac", "1", "-ar", str(SR), "pipe:1"],
        capture_output=True, check=True,
    )
    return np.frombuffer(p.stdout, dtype=np.float32).copy()


async def _synth_seg(text, voice, is_male, rate, pitch, out_path, sem):
    pool = MALE_POOL if is_male else FEMALE_POOL
    candidates = [voice] + [v for v in pool if v != voice]
    last_err = None
    async with sem:
        for cand in candidates:
            for attempt in range(2):
                try:
                    tmp = out_path + f".{attempt}.mp3"
                    if os.path.exists(tmp):
                        os.remove(tmp)
                    c = edge_tts.Communicate(text, cand, rate=rate, pitch=pitch)
                    await asyncio.wait_for(c.save(tmp), timeout=14)
                    if os.path.exists(tmp) and os.path.getsize(tmp) > 250:
                        os.replace(tmp, out_path)
                        return
                except Exception as e:
                    last_err = e
                    await asyncio.sleep(0.4 * (attempt + 1))
    raise last_err


def _master_encode(pcm, out_mp3, n, title):
    rng = np.random.default_rng(n + 500)
    white = rng.standard_normal(len(pcm)).astype(np.float32)
    kern = np.ones(16, dtype=np.float32) / 16.0
    air = np.convolve(white, kern, mode="same").astype(np.float32)
    peak = float(np.max(np.abs(pcm)) + 1e-6)
    room_lvl = peak * (10 ** (-69.0 / 20.0)) * 2.5
    mixed = (pcm + air * room_lvl).astype(np.float32)
    tmp_out = out_mp3 + ".tmp.mp3"
    if os.path.exists(tmp_out):
        os.remove(tmp_out)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
         "-af", "loudnorm=I=-17:TP=-1.5:LRA=7", "-codec:a", "libmp3lame", "-b:a", "64k",
         "-metadata", f"title=Listening {n:02d}. {title}",
         "-metadata", "album=IELTS Skills Pack", "-metadata", f"track={n}", tmp_out],
        input=mixed.tobytes(), check=True,
    )
    os.replace(tmp_out, out_mp3)


def _unit_sig(u, vmap):
    payload = json.dumps({"v": 3, "cat": u["cat"], "ctx": u["ctx"], "vm": vmap, "lines": u["lines"]}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


async def render_unit(n, u, out_dir, manifest, man_path, man_lock, tts_sem, unit_sem, force=False):
    out = os.path.join(out_dir, f"listening-{n:02d}.mp3")
    vmap = assign_voices(n, u["voices"])
    sig = _unit_sig(u, vmap)
    if not force and manifest.get(str(n)) == sig and os.path.exists(out) and os.path.getsize(out) > 20000:
        print(f"{n:02d} {u['name']} [cached]", flush=True)
        return

    async with unit_sem:
        segs = build_segments(n, u, vmap)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            paths = [os.path.join(td, f"seg_{i:03d}.mp3") for i in range(len(segs))]
            await asyncio.gather(*(_synth_seg(tx, v, im, r, pi, p, tts_sem) for (v, im, r, pi, _, tx), p in zip(segs, paths)))
            parts = []
            for (_, im, _, _, gap_s, _), p in zip(segs, paths):
                pcm = trim(_decode_eq(p, im))
                if gap_s > 0:
                    parts.append(np.zeros(int(gap_s * SR), dtype=np.float32))
                elif gap_s < 0 and parts:
                    ov = min(int(abs(gap_s) * SR), len(parts[-1]) // 2, len(pcm) // 2)
                    if ov > 10:
                        parts[-1][-ov:] += pcm[:ov] * 0.85
                        pcm = pcm[ov:]
                parts.append(pcm)
            parts.append(np.zeros(int(0.6 * SR), dtype=np.float32))
            full = np.concatenate(parts)
            _master_encode(full, out, n, u["name"])
            async with man_lock:
                manifest[str(n)] = sig
                if man_path:
                    os.makedirs(os.path.dirname(man_path), exist_ok=True)
                    with open(man_path, "w", encoding="utf-8") as mf:
                        json.dump(manifest, mf, indent=2)
            print(f"{n:02d} {u['name']} [{u['cat']}] {len(full)/SR:.0f}s ({len(segs)} segs) {vmap}", flush=True)


async def amain():
    args = sys.argv[1:]
    out_dir = os.path.join(os.path.dirname(ROOT), "audio")
    if not os.path.exists(out_dir):
        out_dir = os.path.join(ROOT, "audio")
    force = "--force" in args
    if force:
        args.remove("--force")
    if "--out" in args:
        i = args.index("--out")
        out_dir = args[i + 1]
        del args[i:i + 2]
    man_path = os.path.join(tempfile.gettempdir(), "ielts_audio_v2_manifest.json")
    if "--manifest" in args:
        i = args.index("--manifest")
        man_path = args[i + 1]
        del args[i:i + 2]
    only = {int(x) for x in args}
    os.makedirs(out_dir, exist_ok=True)
    manifest = {}
    if os.path.exists(man_path) and not force:
        try:
            manifest = json.load(open(man_path, encoding="utf-8"))
        except Exception:
            manifest = {}

    tts_sem = asyncio.Semaphore(10)
    unit_sem = asyncio.Semaphore(4)
    man_lock = asyncio.Lock()
    units = listening_units()
    tasks = [
        render_unit(n, u, out_dir, manifest, man_path, man_lock, tts_sem, unit_sem, force=force)
        for n, u in enumerate(units, 1)
        if not only or n in only
    ]
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(amain())
