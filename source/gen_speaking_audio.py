#!/usr/bin/env python3
"""Generates MP3 audio for Speaking Part 1/Part 2 sample answers and extra Listening sections using edge-tts."""
import asyncio, glob, os, re, subprocess, sys, tempfile
import edge_tts

ROOT = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(ROOT)
SRC = os.path.join(ROOT, "src")
AUDIO = os.path.join(REPO, "audio") if os.path.exists(os.path.join(REPO, "audio")) else os.path.join(ROOT, "audio")

VOICES = [
    "en-GB-HollieNeural",
    "en-GB-OliverNeural",
    "en-AU-NatashaNeural",
    "en-AU-WilliamMultilingualNeural",
    "en-US-AvaMultilingualNeural",
    "en-US-AndrewMultilingualNeural",
]

LISTEN_VOICES = {
    "f": "en-GB-HollieNeural",
    "m": "en-GB-OliverNeural",
    "n": "en-GB-OliverNeural",
}


async def synth_text(text, voice, out_path, rate="+0%", sem=None):
    if os.path.exists(out_path) and os.path.getsize(out_path) > 1000:
        return False
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    async def run():
        for attempt in range(4):
            try:
                tmp = out_path + ".tmp.mp3"
                if os.path.exists(tmp):
                    os.remove(tmp)
                comm = edge_tts.Communicate(text, voice, rate=rate)
                await asyncio.wait_for(comm.save(tmp), timeout=45)
                if os.path.exists(tmp) and os.path.getsize(tmp) > 500:
                    os.replace(tmp, out_path)
                    print(f"  ok: {os.path.basename(out_path)}", flush=True)
                    return True
            except Exception as e:
                if attempt == 3:
                    raise
                await asyncio.sleep(1.2 * (attempt + 1))
        return False
    if sem:
        async with sem:
            return await run()
    return await run()


def parse_speaking_tasks():
    tasks = []
    p1_raw = open(os.path.join(SRC, "p1.txt"), encoding="utf-8").read()
    blocks = re.split(r"(?m)^## ", p1_raw)[1:]
    for ti, block in enumerate(blocks, 1):
        qi = 0
        for ln in block.split("\n"):
            ln = ln.strip()
            if ln.startswith("Q:"):
                qi += 1
                _, _, ans = ln[2:].partition("|")
                ans = ans.strip()
                if ans:
                    voice = VOICES[(ti + qi) % len(VOICES)]
                    out = os.path.join(AUDIO, "sample", f"p1-{ti}-{qi}.mp3")
                    tasks.append((ans, voice, out))
    for f in sorted(glob.glob(os.path.join(SRC, "a2*.txt"))):
        cur = None
        for ln in open(f, encoding="utf-8"):
            ln = ln.strip()
            if ln.startswith("# "):
                cur = int(ln[2:])
            elif ln.startswith("A:") and cur:
                ans = ln[2:].strip()
                voice = VOICES[cur % len(VOICES)]
                out = os.path.join(AUDIO, "sample", f"c-{cur}.mp3")
                tasks.append((ans, voice, out))
    return tasks


async def build_extra_listening():
    path = os.path.join(SRC, "l_extra.txt")
    if not os.path.exists(path):
        return
    raw = open(path, encoding="utf-8").read()
    blocks = re.split(r"(?m)^## ", raw)[1:]
    for idx, block in enumerate(blocks, 51):
        out = os.path.join(AUDIO, f"listening-{idx:02d}.mp3")
        if os.path.exists(out) and os.path.getsize(out) > 10000:
            continue
        lines = block.split("\n")
        title, _, cat = [x.strip() for x in lines[0].partition("|")]
        ctx, voices, turns, cur = "", {}, [], None
        for ln in lines[1:]:
            s = ln.strip()
            if s.startswith("@CTX "):
                ctx = s[5:].strip()
            elif s.startswith("@VOICES "):
                voices = dict(x.split("=") for x in s[8:].split())
            elif s.startswith("@S"):
                cur = "S"
            elif s.startswith("@"):
                cur = None
            elif cur == "S" and s:
                m = re.match(r"^([A-Za-z .]{1,20}):\s*(.*)$", s)
                turns.append((m.group(1), m.group(2)) if m else ("", s))
        with tempfile.TemporaryDirectory() as td:
            seg_files = []
            async def add_seg(text, voice, silence_after=0.45, rate="-4%"):
                p = os.path.join(td, f"seg_{len(seg_files):03d}.mp3")
                await synth_text(text, voice, p, rate=rate)
                seg_files.append((p, silence_after))

            await add_seg(f"{cat}. {ctx}", LISTEN_VOICES["n"], silence_after=1.0, rate="-6%")
            await add_seg("First, you have some time to look at questions one to ten.", LISTEN_VOICES["n"], silence_after=8.0, rate="-6%")
            await add_seg("Now listen carefully and answer questions one to ten.", LISTEN_VOICES["n"], silence_after=1.2, rate="-6%")
            for sp, tx in turns:
                g = voices.get(sp, "f")
                v = LISTEN_VOICES.get(g, LISTEN_VOICES["f"])
                if sp == "Liam":
                    v = "en-AU-WilliamMultilingualNeural"
                await add_seg(tx, v, silence_after=0.45, rate="-3%")
            await add_seg(f"That is the end of {cat.lower()}. You now have half a minute to check your answers.", LISTEN_VOICES["n"], silence_after=0.6, rate="-6%")

            # Concatenate via ffmpeg filter_complex to insert clean pauses and normalize loudness
            inputs = []
            filt = []
            for i, (p, sil) in enumerate(seg_files):
                inputs.extend(["-i", p])
                filt.append(f"[{i}:a]apad=pad_dur={sil}[a{i}]")
            concat_in = "".join(f"[a{i}]" for i in range(len(seg_files)))
            fc = ";".join(filt) + f";{concat_in}concat=n={len(seg_files)}:v=0:a=1,loudnorm=I=-19:TP=-2:LRA=7[out]"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", fc,
                            "-map", "[out]", "-ac", "1", "-ar", "24000", "-codec:a", "libmp3lame", "-b:a", "64k", out], check=True)
            print(f"Generated {out} ({os.path.getsize(out)//1024} KB)", flush=True)


async def main():
    sem = asyncio.Semaphore(6)
    tasks = parse_speaking_tasks()
    print(f"Speaking sample audio targets: {len(tasks)}", flush=True)
    res = await asyncio.gather(*(synth_text(txt, v, out, rate="+0%", sem=sem) for txt, v, out in tasks))
    print(f"Speaking MP3s created: {sum(1 for x in res if x)} / {len(tasks)}", flush=True)
    await build_extra_listening()


if __name__ == "__main__":
    asyncio.run(main())
