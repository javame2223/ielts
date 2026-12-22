#!/usr/bin/env python3
"""Builds ielts/IELTS_4_Skills.html and the modular web site from source/src."""
import base64, glob, hashlib, html, json, os, re, shutil
from urllib.parse import quote
from html.parser import HTMLParser
from gram_build import build_grammar, STAGES
from live_build import script as live_script

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "src")
OUT = os.path.join(ROOT, "IELTS_4_Skills.html")
E = html.escape

INSTR = {
    "TFNG": "Do the following statements agree with the information in the passage? Choose <b>TRUE</b>, <b>FALSE</b> or <b>NOT GIVEN</b>.",
    "YNNG": "Do the following statements agree with the views of the writer? Choose <b>YES</b>, <b>NO</b> or <b>NOT GIVEN</b>.",
    "TF": "Decide whether each statement is <b>TRUE</b> or <b>FALSE</b>.",
    "MCQ": "Choose the correct letter, <b>A</b>, <b>B</b>, <b>C</b> or <b>D</b>.",
    "GAP": "Complete the sentences. Write <b>NO MORE THAN TWO WORDS AND/OR A NUMBER</b> from the passage for each answer.",
    "SUM": "Complete the summary. Write <b>NO MORE THAN TWO WORDS AND/OR A NUMBER</b> from the passage for each answer.",
    "SHORT": "Answer the questions. Write <b>NO MORE THAN THREE WORDS AND/OR A NUMBER</b> from the passage for each answer.",
    "MATCH": "Which paragraph contains the following information? Choose the correct letter.",
    "HEAD": "Choose the correct heading for each paragraph from the list of headings below.",
    "MATCHF": "Look at the following statements and the list below. Match each statement with the correct letter.",
    "SENT": "Complete each sentence with the correct ending from the list below.",
    "LGAP": "Complete the notes. Write <b>NO MORE THAN TWO WORDS AND/OR A NUMBER</b> for each answer.",
    "LMCQ": "Choose the correct letter, <b>A</b>, <b>B</b> or <b>C</b>.",
    "LSHORT": "Answer the questions. Write <b>NO MORE THAN THREE WORDS AND/OR A NUMBER</b>.",
    "LMAP": "Label the map below. Choose the correct letter for each place.",
    "LMATCH": "What comment does the speaker make about each item? Choose the correct letter.",
}
FULL = {"T": "TRUE", "F": "FALSE", "NG": "NOT GIVEN", "Y": "YES", "N": "NO"}


def select(opts, aria=""):
    ar = f" aria-label='{E(aria)}'" if aria else ""
    return f"<select{ar}><option value=''>—</option>" + "".join(
        f"<option>{E(o)}</option>" for o in opts) + "</select>"


def render_questions(groups, nparas, errors, where):
    out, n = [], 0
    for kind, head, items in groups:
        if kind not in INSTR:
            errors.append(f"{where}: unknown question type {kind}")
            continue
        out.append(f"<div class='qgroup'><p class='instr'>{INSTR[kind]}</p>")
        heads = []
        if kind in ("HEAD", "MATCHF", "SENT", "LMATCH"):
            heads = [h.strip() for h in head.split(";") if h.strip()]
            out.append("<ul class='heads'>" + "".join(f"<li>{E(h)}</li>" for h in heads) + "</ul>")
        for it in items:
            n += 1
            parts = [p.strip() for p in it.split("|")]
            ans = parts[-1]
            body = parts[0]
            if len(parts) < 2 or not ans:
                errors.append(f"{where}: question {n} has no answer: {it}")
                continue
            ctrl, shown = "", ans
            aria = f"Question {n}"
            if kind in ("TFNG", "YNNG", "TF"):
                opts = {"TFNG": ["TRUE", "FALSE", "NOT GIVEN"], "YNNG": ["YES", "NO", "NOT GIVEN"], "TF": ["TRUE", "FALSE"]}[kind]
                if FULL.get(ans) not in opts:
                    errors.append(f"{where}: q{n} bad answer {ans}")
                shown = FULL.get(ans, ans)
                ctrl = select(opts, aria)
                q = f"{E(body)} {ctrl}"
            elif kind in ("MCQ", "LMCQ"):
                opts = parts[1:-1]
                letters = [o[0] for o in opts]
                if ans not in letters:
                    errors.append(f"{where}: q{n} MCQ answer {ans} not in options")
                q = (f"{E(body)} {select(letters, aria)}<ul class='opts'>" +
                     "".join(f"<li>{E(o)}</li>" for o in opts) + "</ul>")
            elif kind == "MATCH":
                letters = [chr(65 + i) for i in range(nparas)]
                if ans not in letters:
                    errors.append(f"{where}: q{n} MATCH answer {ans} out of range")
                q = f"{E(body)} {select(letters, aria)}"
            elif kind in ("HEAD", "MATCHF", "SENT", "LMATCH"):
                nums = [h.split(".")[0].strip() if kind == "HEAD" else h.split()[0].strip() for h in heads]
                if ans not in nums:
                    errors.append(f"{where}: q{n} {kind} answer {ans} not in list")
                q = f"{E(body)} {select(nums, aria)}"
            elif kind == "LMAP":
                opts = [h.strip() for h in head.split(";") if h.strip()]
                if ans not in opts:
                    errors.append(f"{where}: q{n} LMAP answer {ans} not in list")
                q = f"{E(body)} {select(opts, aria)}"
            else:  # gap / short
                inp = f"<input type='text' autocomplete='off' aria-label='{E(aria)}'>"
                if "____" in body:
                    q = E(body).replace("____", inp, 1)
                else:
                    q = f"{E(body)} {inp}"
            out.append(f"<div class='q' data-qt='{kind}' data-a=\"{E(shown)}\"><span class='n'>{n}</span> "
                       f"<span class='qt'>{q}</span> <span class='ans'>✔ {E(shown)}</span></div>")
        out.append("</div>")
    out.append("<div class='btns'><button class='chk'>Check</button>"
               "<button class='shw'>Show answers</button>"
               "<button class='rst'>Reset</button><span class='score'></span></div>")
    return "\n".join(out), n


def parse_blocks(text):
    blocks = re.split(r"(?m)^## ", text)
    return [b for b in blocks[1:] if b.strip()]


def parse_block(block):
    lines = block.split("\n")
    title = lines[0].strip()
    sec = {"body": []}
    groups, cur = [], "body"
    for ln in lines[1:]:
        if ln.startswith("@"):
            tag = ln[1:].strip()
            if tag.startswith("Q "):
                rest = tag[2:].strip().split(" ", 1)
                groups.append((rest[0], rest[1] if len(rest) > 1 else "", []))
                cur = "Q"
            else:
                key = tag.split(" ", 1)
                cur = key[0]
                sec.setdefault(cur, [])
                if len(key) > 1:
                    sec[cur].append(key[1])
        elif ln.strip():
            if cur == "Q":
                groups[-1][2].append(ln.strip())
            else:
                sec[cur].append(ln.strip())
    return title, sec, groups


def bold_vocab(par, words):
    for w in words:
        base = re.escape(w)
        par, k = re.subn(rf"(?<![\w>])({base}\w*)", r"<b class='vw'>\1</b>", par, count=1, flags=re.I)
        if k:
            words.remove(w)
            return bold_vocab(par, words)
    return par


def load_extensions(errors):
    """Extra paragraphs, words and questions per passage (src/x*.txt), keyed by passage title."""
    ext = {}
    for f in sorted(glob.glob(os.path.join(SRC, "x*.txt"))):
        for block in parse_blocks(open(f, encoding="utf-8").read()):
            title, sec, groups = parse_block(block)
            if title in ext:
                errors.append(f"extension '{title}' defined twice")
            ext[title] = (sec, groups)
    return ext


def apply_extension(paras, vocab_lines, groups, ext, errors, where):
    sec, new_groups = ext
    # lines after "@INSERT n" are collected under that key: first item is n, the rest are paragraphs
    extra = sec["INSERT"][1:] if sec.get("INSERT") else sec["body"]
    ins = int(sec["INSERT"][0]) if sec.get("INSERT") else len(paras) - 1
    if not 0 < ins <= len(paras):
        errors.append(f"{where}: bad @INSERT {ins}")
    shift = lambda letter: chr(ord(letter) + len(extra)) if ord(letter) - 65 >= ins else letter
    fixed = []
    for kind, head, items in groups:  # old questions keep pointing at the same paragraphs
        if kind == "MATCH":
            items = [it.rsplit("|", 1)[0] + "| " + shift(it.rsplit("|", 1)[1].strip()) for it in items]
        elif kind == "HEAD":
            items = [re.sub(r"^Paragraph ([A-Z])", lambda m: "Paragraph " + shift(m.group(1)), it) for it in items]
        fixed.append((kind, head, items))
    return paras[:ins] + extra + paras[ins:], vocab_lines + sec.get("V", []), fixed + new_groups


VOCAB = {"r": [], "w": []}


def context(paras, phrase):
    """First sentence of the text that contains the phrase (for flashcards)."""
    core = re.sub(r"\s*\(.*?\)", "", phrase).strip()
    parts = [x.strip() for x in core.split("…")]
    stem = lambda w: re.sub(r"(e|y|ies|es|s)$", "", w) if len(w) > 4 else w
    pats = [r"(?<![A-Za-z])" + r".{1,40}?".join(re.escape(x) for x in parts) + r"(?![A-Za-z])",
            r"(?<![A-Za-z])" + r".{1,40}?".join(re.escape(x) for x in parts),
            r"(?<![A-Za-z])" + r"[a-z]*\W+".join(re.escape(stem(w)) for w in " ".join(parts).split())]
    sents = [s.strip() for p in paras for s in re.split(r"(?<=[.!?])\s+", p)]
    for pat in pats:
        for s in sents:
            if re.search(pat, s, flags=re.I):
                return s
    return ""


def fold(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def build_reading(errors):
    units, meta, search, total_q = {}, [], [], 0
    num = 0
    exts = load_extensions(errors)
    used = set()
    for f in sorted(glob.glob(os.path.join(SRC, "r*.txt"))):
        for block in parse_blocks(open(f, encoding="utf-8").read()):
            num += 1
            title, sec, groups = parse_block(block)
            name, _, cat = [x.strip() for x in title.partition("|")]
            where = f"Reading {num} ({name})"
            paras, vlines = sec["body"], sec.get("V", [])
            if name in exts:
                used.add(name)
                paras, vlines, groups = apply_extension(paras, vlines, groups, exts[name], errors, where)
            vocab = [v.split("=", 1) for v in vlines]
            if len(vocab) < 6:
                errors.append(f"{where}: only {len(vocab)} vocab items")
            pending = [v[0].strip().split(" (")[0] for v in vocab]
            full = " ".join(paras).lower()
            for w in pending:
                if w.lower()[: max(3, len(w) - 2)] not in full:
                    errors.append(f"{where}: vocab '{w}' not found in text")
            ptxt = []
            for i, p in enumerate(paras):
                ptxt.append(f"<p><span class='pl'>{chr(65+i)}</span> {bold_vocab(E(p), pending)}</p>")
            qhtml, nq = render_questions(groups, len(paras), errors, where)
            total_q += nq
            for kind, _, items in groups:
                if kind in ("GAP", "SUM", "SHORT"):
                    for it in items:
                        a = it.split("|")[-1].strip()
                        if not any(x.strip().lower() in full for x in a.split("/")):
                            errors.append(f"{where}: answer '{a}' not in text")
            if nq < 8 or (name in exts and nq != 13):
                errors.append(f"{where}: {nq} questions")
            words = sum(len(p.split()) for p in paras)
            vhtml = "".join(f"<li><b>{E(a.strip())}</b> — {E(b.strip())}</li>" for a, b in vocab)
            for a, b in vocab:
                VOCAB["r"].append([a.strip(), b.strip(), context(paras, a.strip()), num])
                vtxt = f"{a.strip()} — {b.strip()}"
                search.append({"g": "Vocabulary", "t": vtxt, "s": f"Passage {num}. {name}",
                               "h": fold(vtxt), "go": f"#r{num}", "w": fold(vtxt)})
            k = f"r{num}"
            v_joined = " | ".join(a.strip() for a, _ in vocab)
            meta.append({"k": k, "n": num, "title": name, "cat": cat, "words": words, "nq": nq,
                         "qt": sorted(set(re.findall(r"data-qt='([^']+)'", qhtml)))})
            search.append({"g": "Reading", "t": f"Passage {num}. {name}", "s": cat,
                           "h": fold(f"{name} {cat} {v_joined} {' '.join(paras)}"), "go": f"#{k}", "w": fold(name)})
            units[k] = (
                f"<section class='unit reading active' id='{k}' data-k='{k}' data-n='{num}' data-title=\"{E(name)}\" "
                f"data-cat=\"{E(cat)}\" data-words='{words}'>"
                f"<div class='panes'><div class='pane pane-text'>"
                f"<details class='vocab' open><summary>Словарь к тексту ({len(vocab)})</summary><ul>{vhtml}</ul></details>"
                f"<div class='text'>{''.join(ptxt)}</div></div>"
                f"<div class='pane pane-q'><div class='qs'>{qhtml}</div></div></div></section>")
    for t in exts:
        if t not in used:
            errors.append(f"extension '{t}' matches no passage")
    # Automated validation for the official-length Academic Reading mock (last 3 passages: r103..r105)
    if len(meta) >= 105:
        off_set = meta[102:105]
        off_words = sum(x["words"] for x in off_set)
        off_qs = sum(x["nq"] for x in off_set)
        if off_qs != 40:
            errors.append(f"Official Reading Mock 35: expected 40 questions, got {off_qs}")
        if not (2150 <= off_words <= 2750):
            errors.append(f"Official Reading Mock 35: expected 2150-2750 words, got {off_words}")
        print(f"official reading mock 35: {off_words} words, {off_qs} questions ({[x['nq'] for x in off_set]})")
    return num, total_q, units, meta, search


def _parse_l_file(path):
    units = []
    for block in parse_blocks(open(path, encoding="utf-8").read()):
        title, sec, groups = parse_block(block)
        name, _, cat = [x.strip() for x in title.partition("|")]
        lines = []
        for ln in sec.get("S", []):
            m = re.match(r"^([A-Z][A-Za-z .]{0,18}):\s*(.*)$", ln)
            lines.append((m.group(1), m.group(2)) if m else ("", ln))
        voices = dict(x.split("=") for x in " ".join(sec.get("VOICES", [])).split())
        maps = []
        for ml in sec.get("MAP", []):
            mp = [x.strip() for x in ml.split("|")]
            if len(mp) >= 5:
                maps.append({"title": mp[0], "w": mp[1], "h": mp[2], "bg": mp[3], "spec": mp[4]})
        units.append({"name": name, "cat": cat, "ctx": " ".join(sec.get("CTX", [])),
                      "lines": lines, "voices": voices, "groups": groups, "maps": maps})
    return units


def listening_units():
    """All listening sections: Section 1..4 (stable l1..l50), then optional l_extra.txt."""
    units = []
    extra = []
    for f in sorted(glob.glob(os.path.join(SRC, "l*.txt"))):
        if os.path.basename(f) == "l_extra.txt":
            extra.extend(_parse_l_file(f))
        else:
            units.extend(_parse_l_file(f))
    units.sort(key=lambda u: u["cat"])
    return units + extra


def build_listening(errors):
    units_map, meta, search = {}, [], []
    units = listening_units()
    parent = os.path.dirname(ROOT)
    for num, u in enumerate(units, 1):
        name, cat = u["name"], u["cat"]
        where = f"Listening {num} ({name})"
        for sp, _ in u["lines"]:
            if sp not in u["voices"]:
                errors.append(f"{where}: no voice for speaker '{sp}'")
                break
        script = [f"<p data-sp=\"{E(sp)}\"><b>{E(sp)}{':' if sp else ''}</b> <span>{E(tx)}</span></p>"
                  for sp, tx in u["lines"]]
        script_txt = " ".join(f"{sp}: {tx}" for sp, tx in u["lines"])
        qhtml, nq = render_questions(u["groups"], 0, errors, where)
        if nq != 10:
            errors.append(f"{where}: {nq} questions (expected 10)")
        audio = f"audio/listening-{num:02d}.mp3"
        if not (os.path.exists(os.path.join(ROOT, audio)) or os.path.exists(os.path.join(parent, audio))):
            errors.append(f"{where}: missing {audio}")
        k = f"l{num}"
        meta.append({"k": k, "n": num, "title": name, "cat": cat,
                     "qt": sorted(set(re.findall(r"data-qt='([^']+)'", qhtml)))})
        search.append({"g": "Listening", "t": f"Listening {num}. {name}", "s": cat,
                       "h": fold(f"{name} {u['ctx']} {script_txt}"), "go": f"#{k}", "w": fold(name)})
        map_html = ""
        if u.get("maps"):
            map_html = "<div class='maps'>" + "".join(
                f"<canvas class='map' data-title=\"{E(mp['title'])}\" data-w='{E(mp['w'])}' data-h='{E(mp['h'])}' data-bg='{E(mp['bg'])}' data-map=\"{E(mp['spec'])}\"></canvas>"
                for mp in u["maps"]) + "</div>"
        units_map[k] = (
            f"<section class='unit listen active' id='{k}' data-k='{k}' data-n='{num}' data-title=\"{E(name)}\" "
            f"data-cat=\"{E(cat)}\"><p class='ctx'>{E(u['ctx'])}</p>"
            f"<div class='player'><audio controls preload='none' src='{audio}'></audio>"
            f"<label>Speed <select class='rate' aria-label='Playback speed'><option value='0.85'>0.85×</option>"
            f"<option value='1' selected>1×</option><option value='1.15'>1.15×</option></select></label>"
            f"<label class='exam-lbl'><input type='checkbox' class='exam-lock'> Exam mode (play once)</label>"
            f"<a class='dl' href='{audio}' download>mp3</a>"
            f"<span class='tts' hidden><button class='play'>▶ Play browser voice</button>"
            f"<button class='stop'>■ Stop</button></span><span class='synth-badge' title='Newly rendered neural voices (not copyrighted Cambridge recordings)'>AI neural audio</span><span class='pstat'></span></div>"
            f"{map_html}<div class='qs'>{qhtml}</div>"
            f"<details class='script'><summary>Transcript (open only after checking)</summary>"
            f"{''.join(script)}</details></section>")
    return len(units), units_map, meta, search


def vocab_html(line):
    items = [x.strip() for x in line.split(";") if x.strip()]
    return "; ".join(f"<b>{E(a.strip())}</b> — {E(c.strip())}" for a, _, c in (x.partition("=") for x in items))


def load_card_answers(errors):
    ans = {}
    for f in sorted(glob.glob(os.path.join(SRC, "a2*.txt"))):
        cur = None
        for ln in open(f, encoding="utf-8"):
            ln = ln.strip()
            if not ln:
                continue
            if ln.startswith("# "):
                cur = ans.setdefault(int(ln[2:]), {"A": "", "V": "", "G": "", "3": []})
            elif ln[:2] in ("A:", "V:", "G:"):
                cur[ln[0]] = ln[2:].strip()
            elif ln.startswith("3:"):
                cur["3"].append(ln[2:].strip())
            else:
                errors.append(f"{os.path.basename(f)}: unexpected line: {ln[:40]}")
    return ans


def build_cards(errors):
    out, n = [], 0
    answers = load_card_answers(errors)
    for ln in open(os.path.join(SRC, "cards.txt"), encoding="utf-8"):
        ln = ln.strip()
        if not ln:
            continue
        if "|" not in ln:
            out.append(f"<h4>{E(ln)}</h4>")
            continue
        n += 1
        topic, new, bullets, qs = [x.strip() for x in ln.split("|")]
        qs = [q.strip() for q in qs.split(";")]
        a = answers.get(n)
        model = ""
        if not a or not a["A"] or len(a["3"]) != len(qs):
            errors.append(f"Speaking card {n}: missing model answer or Part 3 answers")
        else:
            wc = len(a["A"].split())
            if not 140 <= wc <= 230:
                errors.append(f"Speaking card {n}: model answer is {wc} words")
            model = (f"<details class='model'><summary class='sp-m-sum'>Model answer (Band 8), examiner notes &amp; Part 3</summary>"
                     f"<div class='sp-p2-only'>"
                     f"<div class='sp-audio'><button type='button' class='sp-play' data-src='audio/sample/c-{n}.mp3' data-txt=\"{E(a['A'])}\">▶ Listen to sample</button>"
                     f"<select class='sp-rate' aria-label='Sample playback speed'><option value='0.85'>0.85×</option><option value='1' selected>1×</option><option value='1.15'>1.15×</option></select></div>"
                     f"<p>{E(a['A'])}</p><div class='note'><b>Словарь:</b> {vocab_html(a['V'])}</div>"
                     f"<div class='note'><b>Examiner breakdown:</b> {E(a['G'])}</div></div>"
                     f"<div class='sp-p3-only'><div class='note'><b>Part 3 — sample answers</b></div><ol class='p3'>"
                     + "".join(f"<li><i>{E(q)}</i><p>{E(x)}</p></li>" for q, x in zip(qs, a["3"])) + "</ol></div></details>")
        out.append(
            f"<div class='cue' id='c{n}' data-k='c{n}' data-title=\"{E(topic)}\"><b>{n}. {E(topic)}</b>{'<b class=new>NEW</b>' if new else ''}"
            "<div class='sp-p2-only'><div>You should say:</div><ul>" + "".join(f"<li>{E(b.strip())}</li>" for b in bullets.split(";")) +
            "</ul></div><div class='sp-p3-only'><div><i>Part 3:</i></div><ul>" + "".join(f"<li>{E(q)}</li>" for q in qs) + "</ul></div>" + model
            + f"<button class='done' data-k='c{n}'>Mark as done</button></div>")
    return "\n".join(out), n


def build_part1(errors):
    out, core_done = ["<h4>Core topics (always included)</h4>"], False
    pn = 0
    for block in parse_blocks(open(os.path.join(SRC, "p1.txt"), encoding="utf-8").read()):
        lines = [l.strip() for l in block.split("\n") if l.strip()]
        name, _, kind = [x.strip() for x in lines[0].partition("|")]
        if kind != "core" and not core_done:
            core_done = True
            out.append("<h4>Seasonal rotating topics</h4>")
        qa, voc, note = [], "", ""
        for l in lines[1:]:
            if l.startswith("Q:"):
                q, _, a = l[2:].partition("|")
                if not a.strip():
                    errors.append(f"Part 1 {name}: no answer for {q}")
                qa.append((q.strip(), a.strip()))
            elif l.startswith("V:"):
                voc = l[2:].strip()
            elif l.startswith("N:"):
                note = l[2:].strip()
        pn += 1
        qa_html = "".join(
            f"<p><i>{E(q)}</i><br>{E(a)} <button type='button' class='sp-play mini' data-src='audio/sample/p1-{pn}-{qi}.mp3' data-txt=\"{E(a)}\" aria-label='Play sample answer {qi}'>▶ Listen</button></p>"
            for qi, (q, a) in enumerate(qa, 1))
        out.append(
            f"<details class='model p1' id='p{pn}' data-k='p{pn}' data-title=\"Part 1: {E(name)}\"><summary><span class='t'>{E(name)}.</span> " + " · ".join(E(q) for q, _ in qa) + "</summary>"
            + qa_html
            + (f"<div class='note'><b>Словарь:</b> {vocab_html(voc)}</div>" if voc else "")
            + (f"<div class='note'><b>Breakdown:</b> {E(note)}</div>" if note else "")
            + f"<button class='done' data-k='p{pn}'>Mark as done</button></details>")
    return "\n".join(out)


def load_models(errors):
    models = {}
    for f in sorted(glob.glob(os.path.join(SRC, "e*.txt"))):
        cur = None
        for ln in open(f, encoding="utf-8"):
            ln = ln.rstrip("\n").strip()
            if not ln:
                continue
            if ln.startswith("# "):
                cur = models.setdefault(ln[2:].strip(), {"P": "", "E": [], "V": "", "N": ""})
            elif ln[:2] in ("P:", "E:", "V:", "N:"):
                if ln[0] == "E":
                    cur["E"].append(ln[2:].strip())
                else:
                    cur[ln[0]] = ln[2:].strip()
            else:
                errors.append(f"{os.path.basename(f)}: unexpected line: {ln[:40]}")
    return models


def build_wex(errors, fname="wex.txt"):
    """Interactive Writing exercises (src/wex*.txt), keyed by id."""
    out = {}
    for block in parse_blocks(open(os.path.join(SRC, fname), encoding="utf-8").read()):
        title, sec, groups = parse_block(block)
        name, _, key = [x.strip() for x in title.partition("|")]
        qhtml, nq = render_questions(groups, 0, errors, f"Exercise {key}")
        for kind, _, items in groups:
            if kind in ("GAP", "SHORT"):
                for it in items:
                    if "____" not in it.split("|")[0]:
                        errors.append(f"Exercise {key}: gap marker missing in: {it[:40]}")
        intro = "".join(f"<p>{E(x)}</p>" for x in sec.get("INTRO", []))
        out[key] = (f"<section class='unit wex' id='wx-{key}' data-k='wx-{key}' data-title=\"{E(name)}\">"
                    f"<h4>{E(name)}</h4>{intro}<div class='qs'>{qhtml}</div></section>")
    return out


def build_task1(errors):
    """Writing Task 1 section: layout + old and new practice cards + exercises, numbered in order."""
    rd = lambda n: open(os.path.join(SRC, n), encoding="utf-8").read()
    layout = rd("w1_layout.html")
    pieces = {}
    for f in ("w1_old.html", "w1_new.html"):
        for m in re.finditer(r"<!--(OLD|NEW):(\w+)-->\n(.*?)(?=\n<!--(?:OLD|NEW):|\Z)", rd(f), flags=re.S):
            pieces[(m.group(1), m.group(2))] = m.group(3).strip()
    wex = build_wex(errors)

    def sub(m):
        token = m.group(1)
        if token.startswith("WEX:"):
            key = token[4:]
            if key not in wex:
                errors.append(f"Task 1: missing exercise {key}"); return ""
            return wex.pop(key)
        kind, key = ("NEW", token[4:]) if token.startswith("NEW:") else ("OLD", token[3:])
        if (kind, key) not in pieces:
            errors.append(f"Task 1: missing {kind} {key}"); return ""
        return pieces.pop((kind, key))

    page = re.sub(r"\{\{(OLD\d+|NEW:\w+|WEX:\w+)\}\}", sub, layout)
    for k in list(pieces) + list(wex):
        errors.append(f"Task 1: unused piece {k}")
    n = [0]
    def num(m):
        n[0] += 1
        return f"<h3>Practice {n[0]} — "
    return re.sub(r"<h3>Practice(?: Task 1\.\d+)? — ", num, page)


def vocab_items(line):
    out = []
    for x in line.split(";"):
        a, _, c = x.strip().partition("=")
        if a.strip():
            mean, _, use = c.strip().partition(" — ")
            out.append((a.strip(), mean.strip(), use.strip()))
    return out


def highlight(paras, items, key, warn):
    """Wrap the first occurrence of each vocabulary phrase in the essay in <mark class=kw>."""
    text = "\n".join(paras)
    spans = []
    for phrase, _, _ in sorted(items, key=lambda x: -len(x[0])):
        core = re.sub(r"\s*\(.*?\)", "", phrase).strip()
        pat = r"(?<![A-Za-z])" + r".{1,40}?".join(re.escape(x.strip()) for x in core.split("…")) + r"(?![A-Za-z])"
        for m in re.finditer(pat, text, flags=re.I):
            if all(m.end() <= a or m.start() >= b for a, b in spans):
                spans.append((m.start(), m.end()))
                break
        else:
            warn.append(f"{key}: phrase not in text: {core}")
    spans.sort()
    html, pos = [], 0
    for a, b in spans:
        html.append(E(text[pos:a]) + "<mark class='kw'>" + E(text[a:b]) + "</mark>")
        pos = b
    html.append(E(text[pos:]))
    return ["<p>" + p + "</p>" for p in "".join(html).split("\n")]


def build_writing(errors):
    page = open(os.path.join(SRC, "writing.html"), encoding="utf-8").read()
    page = page.replace("{{TASK1}}", build_task1(errors))
    models = load_models(errors)
    used = set()

    def render(m):
        key = m.group(1)
        md = models.get(key)
        if not md or not md["E"]:
            errors.append(f"Writing: no model answer for {key}")
            return ""
        used.add(key)
        body = [p for p in md["E"]]
        letter = key.startswith("g")
        words = sum(len(p.split()) for p in (body[1:-2] if letter else body))
        lo, hi = (150, 230) if (letter or key.startswith("t")) else (250, 340)
        if not lo <= words <= hi:
            errors.append(f"Writing {key}: {words} words")
        items = vocab_items(md["V"])
        for a, m_, u_ in items:
            VOCAB["w"].append([a, m_ + (" — " + u_ if u_ else ""), context(body, a), key])
        if len(items) < 10:
            errors.append(f"Writing {key}: only {len(items)} vocabulary items")
        paras = "".join(highlight(body, items, key, errors))
        rows = "".join(f"<tr><td>{E(a)}</td><td>{E(m)}" + (f"<span class='u'>{E(u)}</span>" if u else "") + "</td></tr>" for a, m, u in items)
        return (f"<button class='done' data-k='w-{key}'>Mark as done</button>"
                f"<details class='model'><summary>Model answer (Band {8 if letter else 9}), {words} words — plan, vocabulary, breakdown</summary>"
                f"<div class='note'><b>Plan:</b> {E(md['P'])}</div><div class='essay'>{paras}</div>"
                f"<div class='note'><b>Полезная лексика из образца</b> (выделена в тексте)<div class='tw'><table class='vt'>{rows}</table></div></div>"
                f"<div class='note'><b>Examiner breakdown:</b> {E(re.sub(r'^\\d+ words?\\. ', '', md['N']))}</div></details>")

    page = re.sub(r"\{\{E:([A-Za-z0-9]+)\}\}", render, page)
    wex2 = build_wex(errors, "wex2.txt")
    def sub2(m):
        if m.group(1) not in wex2:
            errors.append(f"Writing: missing exercise {m.group(1)}"); return ""
        return wex2.pop(m.group(1))
    page = re.sub(r"\{\{WEX2:(\w+)\}\}", sub2, page)
    for k in wex2:
        errors.append(f"Writing: unused exercise {k}")
    for k in models:
        if k not in used:
            errors.append(f"Writing model {k} is not used on the page")
    return page


class _Node:
    __slots__ = ("tag", "attrs", "cls", "children", "text", "parent")
    def __init__(self, tag, attrs, parent=None):
        self.tag = tag
        self.attrs = attrs
        self.cls = set((attrs.get("class") or "").split())
        self.children = []
        self.text = []
        self.parent = parent

    def plain(self, skip=()):
        if self.tag in skip:
            return ""
        parts = list(self.text)
        for ch in self.children:
            parts.append(ch.plain(skip))
        return " ".join(p for p in parts if p)


class _TreeParser(HTMLParser):
    VOID = {"br", "hr", "img", "input", "meta", "link"}
    def __init__(self):
        super().__init__()
        self.root = _Node("root", {})
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        node = _Node(tag, ad, self.cur)
        self.cur.children.append(node)
        if tag not in self.VOID:
            self.cur = node

    def handle_endtag(self, tag):
        p = self.cur
        while p is not self.root and p.tag != tag:
            p = p.parent
        if p is not self.root:
            self.cur = p.parent

    def handle_data(self, data):
        if data.strip():
            self.cur.text.append(data.strip())


def _walk(node):
    yield node
    for ch in node.children:
        yield from _walk(ch)


def _closest(node, pred):
    p = node.parent
    while p:
        if pred(p):
            return p
        p = p.parent
    return None


def _find_first(node, pred):
    for n in _walk(node):
        if n is not node and pred(n):
            return n
    return None


def extract_doc_meta(writing_html, speaking_html):
    w_parser = _TreeParser(); w_parser.feed(writing_html)
    w_keys, w_search = [], []
    seen_w = set()
    for n in _walk(w_parser.root):
        if n.tag == "button" and "done" in n.cls:
            k = n.attrs.get("data-k", "")
            if k.startswith("w-") and k not in seen_w:
                seen_w.add(k)
                w_keys.append(k)
            host = _closest(n, lambda p: p.tag == "li" or "card" in p.cls)
            if not host:
                continue
            if host.tag == "li":
                q = host.plain(skip=("button", "details"))
            else:
                h3 = _find_first(host, lambda p: p.tag == "h3")
                tsk = _find_first(host, lambda p: "task" in p.cls)
                q = (h3.plain() if h3 else "") + ": " + (tsk.plain() if tsk else "")
            t = re.sub(r"\s+", " ", q).strip()
            ti = t[:160] + ("…" if len(t) > 160 else "")
            w_search.append({"g": "Writing", "t": ti, "s": "Writing",
                             "h": fold(t + " " + host.plain()), "v": "writing", "wk": k, "w": fold(ti)})

    s_parser = _TreeParser(); s_parser.feed(speaking_html)
    sp_keys, sp_search = [], []
    seen_sp = set()
    for n in _walk(s_parser.root):
        if n.tag == "button" and "done" in n.cls:
            k = n.attrs.get("data-k", "")
            if re.match(r"^[cp]\d+$", k) and k not in seen_sp:
                seen_sp.add(k)
                sp_keys.append(k)
        if "cue" in n.cls:
            ti = n.attrs.get("data-title", "")
            cid = n.attrs.get("id", "")
            sp_search.append({"g": "Speaking", "t": ti, "s": f"Part 2 · card {cid[1:]}",
                              "h": fold(n.plain()), "v": "speaking", "sid": cid, "w": fold(ti)})
        elif n.tag == "details" and "p1" in n.cls:
            ti = n.attrs.get("data-title", "")
            pid = n.attrs.get("id", "")
            sp_search.append({"g": "Speaking", "t": ti, "s": "Part 1",
                              "h": fold(n.plain()), "v": "speaking", "sid": pid, "w": fold(ti)})
    return w_keys, w_search, sp_keys, sp_search


def dump_js(obj):
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def build_idioms(errors):
    topics, items, seen = [], [], set()
    tidx = {}
    for fname in ("idioms_p1.txt", "idioms_p2.txt"):
        fpath = os.path.join(SRC, fname)
        if not os.path.exists(fpath):
            errors.append(f"Missing idioms file: {fname}")
            continue
        cur_t = None
        for ln in open(fpath, encoding="utf-8"):
            s = ln.strip()
            if not s:
                continue
            if s.startswith("## "):
                cur_t = s[3:].strip()
                if cur_t not in tidx:
                    tidx[cur_t] = len(topics)
                    topics.append(cur_t)
                continue
            if cur_t is None:
                continue
            parts = [p.strip() for p in s.split("|")]
            if len(parts) != 4 or not all(parts):
                errors.append(f"{fname}: malformed idiom line: {s[:60]}")
                continue
            key = parts[0].lower()
            if key in seen:
                continue
            seen.add(key)
            items.append([parts[0], parts[1], parts[2], parts[3], tidx[cur_t]])
    if len(items) < 500:
        errors.append(f"Idioms: expected >= 500 unique items, got {len(items)}")
    return {"topics": topics, "items": items}


def build_watch(idioms_data, errors):
    topics, items, seen = [], [], set()
    tidx = {}
    def add_item(phrase, ru, en_def, ex, topic, tip):
        key = re.sub(r"[^a-z0-9]+", " ", phrase.lower()).strip()
        if not key or key in seen:
            return False
        seen.add(key)
        if topic not in tidx:
            tidx[topic] = len(topics)
            topics.append(topic)
        items.append([phrase, ru, en_def, ex, tidx[topic], tip])
        return True
    for fname in ("watch_extra_1.txt", "watch_extra_2.txt"):
        fpath = os.path.join(SRC, fname)
        if not os.path.exists(fpath):
            errors.append(f"Missing watch phrases file: {fname}")
            continue
        for ln_no, raw in enumerate(open(fpath, encoding="utf-8"), 1):
            s = raw.strip()
            if not s or s.startswith("#"):
                continue
            parts = [p.strip() for p in s.split("|")]
            if len(parts) != 6 or not all(parts):
                errors.append(f"{fname}:{ln_no}: malformed watch phrase line (need 6 fields)")
                continue
            add_item(parts[0], parts[1], parts[2], parts[3], parts[4], parts[5])
    # Fill remaining slots up to 1,000 using existing Speaking idioms
    for x in idioms_data["items"]:
        if len(items) >= 1000:
            break
        tname = idioms_data["topics"][x[4]] if x[4] < len(idioms_data["topics"]) else "Speaking Idioms"
        tip = f"IELTS Speaking idiom ({tname}). Notice stress & linking when native speakers say it at natural pace."
        add_item(x[0], x[1], x[2], x[3], tname, tip)
    items = items[:1000]
    if len(items) < 1000:
        errors.append(f"Watch Analyzer: expected 1000 unique phrases, got {len(items)}")
    return {"topics": topics, "items": items}


def with_script_policy(document):
    # Browsers normalise line endings before matching inline script hashes.
    scripts = re.findall(r"<script>(.*?)</script>", document, re.S)
    if not scripts:
        raise ValueError("Expected application script")
    hashes = []
    for script in scripts:
        digest = hashlib.sha256(script.replace("\r\n", "\n").encode("utf-8")).digest()
        hashes.append("'sha256-" + base64.b64encode(digest).decode("ascii") + "'")
    return document.replace("{{SCRIPT_HASHES}}", " ".join(hashes), 1)


def main():
    errors = []
    os.makedirs(os.path.join(ROOT, "web"), exist_ok=True)
    nr, nq, r_units, r_meta, r_search = build_reading(errors)
    nl, l_units, l_meta, l_search = build_listening(errors)
    rd = lambda n: open(os.path.join(SRC, n), encoding="utf-8").read()
    page = rd("template.html")
    gt, gs = build_grammar(errors)
    gdata = {"stages": STAGES, "topics": [{k: x[k] for k in ("k", "n", "st", "title", "desc", "np", "nt", "pi")} for x in gt],
             "tests": [{k: x[k] for k in ("k", "st", "n", "title")} for x in gs]}
    g_units = {x["k"]: x["html"] for x in gt + gs}
    g_search = []
    for x in gt + gs:
        ti = f"{x['n']}. {x['title']}" if not x["k"].startswith("gs") else x["title"]
        g_search.append({"g": "Grammar", "t": ti, "s": x.get("desc") or "Grammar",
                         "h": fold(ti + " " + x.get("text", "")), "go": f"#{x['k']}", "w": fold(ti)})

    writing_html = build_writing(errors)
    speaking_html = rd("speaking.html").replace("{{CARDS}}", build_cards(errors)[0]).replace("{{PART1}}", build_part1(errors))
    w_keys, w_search, sp_keys, sp_search = extract_doc_meta(writing_html, speaking_html)
    idioms_data = build_idioms(errors)
    watch_data = build_watch(idioms_data, errors)
    def norm_phrase(s):
        return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    wa_by_key = {}
    for idx, x in enumerate(watch_data["items"]):
        wa_by_key[norm_phrase(x[0])] = (idx // 5 + 1, x)
    i_keys = set()
    i_search = []
    for x in idioms_data["items"]:
        pk = norm_phrase(x[0])
        i_keys.add(pk)
        hit = wa_by_key.get(pk)
        entry = {
            "g": "Idioms & Watch" if hit else "Idioms",
            "t": f"{x[0]} — {x[1]}",
            "s": (f"Day {hit[0]} · " if hit else "") + idioms_data["topics"][x[4]],
            "h": fold(f"{x[0]} {x[1]} {x[2]} {x[3]} {idioms_data['topics'][x[4]]}" + (f" day {hit[0]} {hit[1][5]}" if hit else "")),
            "go": f"#video={quote(x[0], safe='')}",
            "w": fold(x[0]),
        }
        if hit:
            entry["day"] = hit[0]
            entry["wgo"] = f"#watch={quote(hit[1][0], safe='')}"
            entry["vgo"] = f"#video={quote(x[0], safe='')}"
        i_search.append(entry)
    wa_search = [
        {"g": "Watch", "t": f"{x[0]} — {x[1]}", "s": f"Day {idx // 5 + 1} · {watch_data['topics'][x[4]]}",
         "h": fold(f"{x[0]} {x[1]} {x[2]} {x[3]} {x[5]} {watch_data['topics'][x[4]]} day {idx // 5 + 1}"),
         "go": f"#watch={quote(x[0], safe='')}", "day": idx // 5 + 1,
         "wgo": f"#watch={quote(x[0], safe='')}", "vgo": f"#video={quote(x[0], safe='')}",
         "w": fold(x[0])}
        for idx, x in enumerate(watch_data["items"]) if norm_phrase(x[0]) not in i_keys
    ]
    wv_search = [
        {"g": "Vocabulary", "t": f"{w[0]} — {w[1]}", "s": f"Writing model {w[3]}",
         "h": fold(f"{w[0]} {w[1]} {w[2]}"), "go": f"#w-{w[3]}", "w": fold(w[0])}
        for w in VOCAB["w"]
    ]
    ldata = live_script()
    search_index = r_search + l_search + w_search + wv_search + g_search + sp_search + i_search + wa_search
    mdata = {"r": r_meta, "l": l_meta, "w": w_keys, "sp": sp_keys, "g": gdata, "ni": len(idioms_data["items"]), "nw": len(watch_data["items"])}

    page = page.replace("{{NG}}", str(len(gt))).replace("{{NR}}", str(nr)).replace("{{NQ}}", str(nq)).replace("{{NL}}", str(nl))
    page = page.replace("{{MDATA}}", dump_js(mdata))
    head, body = page.split("<!--BODY-->")
    head_meta = (
        f"<meta name=\"description\" content=\"Free complete IELTS preparation trainer: {nr} Academic Reading passages, {nl} Listening recordings, Band 9 Writing models, Speaking audio answers, {len(idioms_data['items'])} Speaking idioms, Live Speaking AI examiner, {len(gt)} Grammar topics, and {len(VOCAB['r']) + len(VOCAB['w'])} vocabulary items.\">\n"
        "<meta name=\"referrer\" content=\"strict-origin-when-cross-origin\">\n"
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'self'; script-src 'self' {{SCRIPT_HASHES}} https://youglish.com https://*.youglish.com https://www.youtube.com; script-src-attr 'none'; worker-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob: https://*.ytimg.com https://youglish.com https://*.youglish.com; media-src 'self' blob: data: https://api.dictionaryapi.dev; frame-src 'self' https://www.youtube.com https://www.youtube-nocookie.com https://youglish.com https://*.youglish.com; connect-src 'self' https://youglish.com https://*.youglish.com https://api.dictionaryapi.dev https://api.mymemory.translated.net; object-src 'none'; base-uri 'none'; form-action 'none'\">\n"
        "<meta name=\"theme-color\" content=\"#EBF2FE\">\n"
        "<link rel=\"manifest\" href=\"manifest.webmanifest\">\n"
        "<link rel=\"icon\" type=\"image/svg+xml\" href=\"icon.svg\">\n"
        "<link rel=\"icon\" type=\"image/png\" sizes=\"192x192\" href=\"icon-192.png\">\n"
        "<link rel=\"apple-touch-icon\" sizes=\"180x180\" href=\"apple-touch-icon.png\">\n"
        "<meta property=\"og:type\" content=\"website\">\n"
        "<meta property=\"og:title\" content=\"IELTS Skills Pack — Free Band 9 Prep Studio\">\n"
        f"<meta property=\"og:description\" content=\"{nr} Reading passages, {nl} Cambridge-level Listening tracks, Writing Mock &amp; Writing9 grader, {len(idioms_data['items'])} Speaking idioms &amp; video finder, Live AI Examiner, and {len(gt)} Grammar lessons.\">\n"
        "<meta property=\"og:url\" content=\"https://ielts-daily.netlify.app/\">\n"
        "<meta property=\"og:image\" content=\"https://ielts-daily.netlify.app/og-image.png\">\n"
        "<meta name=\"twitter:card\" content=\"summary_large_image\">\n"
        "<meta name=\"twitter:title\" content=\"IELTS Skills Pack — Free Band 9 Prep Studio\">\n"
        "<meta name=\"twitter:image\" content=\"https://ielts-daily.netlify.app/og-image.png\">\n"
    )

    chunks = {
        "reading": r_units,
        "listening": l_units,
        "grammar": g_units,
        "writing": writing_html,
        "speaking": speaking_html,
        "idioms": idioms_data,
        "watch": watch_data,
        "live": ldata,
        "words": VOCAB,
        "search": search_index,
    }
    inline_chunks = "<script>\nwindow.__CHUNKS = " + dump_js(chunks) + ";\n</script>\n"
    note = " Audio files live in the <b>audio</b> folder next to this file."

    # 1) standalone single-file HTML (works directly from ./audio without extra data files)
    open(OUT, "w", encoding="utf-8").write(with_script_policy(
        "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1, viewport-fit=cover\">\n<meta name=\"color-scheme\" content=\"light dark\">\n"
        + head_meta + head + "</head>\n<body>\n" + inline_chunks + body.replace("{{AUDIONOTE}}", note) + "</body>\n</html>\n"))

    # 2) artifact web body
    web = re.sub(r"<a class='dl'[^>]*>mp3</a>", "", head_meta + head + inline_chunks + body.replace("{{AUDIONOTE}}", ""))
    open(os.path.join(ROOT, "web", "index.html"), "w", encoding="utf-8").write(with_script_policy(web))

    # 3) modular public website (GitHub Pages: repo root when audio/ lives there, else docs/)
    parent = os.path.dirname(ROOT)
    site = parent if os.path.exists(os.path.join(parent, "audio")) else os.path.join(parent, "docs")
    data_dir = os.path.join(site, "data")
    os.makedirs(data_dir, exist_ok=True)
    chunk_files = []
    for cname, cdata in chunks.items():
        cf = os.path.join(data_dir, f"{cname}.js")
        open(cf, "w", encoding="utf-8").write(
            f"window.__IELTS_CHUNK({json.dumps(cname)},{dump_js(cdata)});\n")
        chunk_files.append(f"./data/{cname}.js")
    idx_html = (
        "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1, viewport-fit=cover\">\n<meta name=\"color-scheme\" content=\"light dark\">\n"
        + head_meta + head + "</head>\n<body>\n" + body.replace("{{AUDIONOTE}}", "") + "</body>\n</html>\n")
    idx_html = with_script_policy(idx_html)
    open(os.path.join(site, "index.html"), "w", encoding="utf-8").write(idx_html)
    sw_template = rd("sw.js").replace("{{CHUNKS}}", json.dumps(chunk_files))
    version = hashlib.sha256((idx_html + sw_template).encode("utf-8"))
    for path in chunk_files:
        with open(os.path.join(site, path), encoding="utf-8") as chunk:
            version.update(chunk.read().encode("utf-8"))
    sw_js = sw_template.replace("{{VERSION}}", version.hexdigest()[:16])
    open(os.path.join(site, "sw.js"), "w", encoding="utf-8").write(sw_js)
    open(os.path.join(site, ".nojekyll"), "w").close()
    if site != parent:
        os.makedirs(os.path.join(site, "audio"), exist_ok=True)
        for f in glob.glob(os.path.join(ROOT, "audio", "*.mp3")) + glob.glob(os.path.join(ROOT, "audio", "sp", "*", "*.mp3")):
            dst = os.path.join(site, "audio", os.path.relpath(f, os.path.join(ROOT, "audio")))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(f):
                shutil.copyfile(f, dst)
    print(f"reading passages: {nr}, reading questions: {nq}, listening: {nl}, idioms: {len(idioms_data['items'])}, watch: {len(watch_data['items'])}")
    print(f"site index: {os.path.join(site, 'index.html')} ({os.path.getsize(os.path.join(site, 'index.html'))//1024} KB)")
    print(f"data chunks: {sum(os.path.getsize(os.path.join(data_dir, f)) for f in os.listdir(data_dir))//1024} KB total")
    for e in errors:
        print("ERROR:", e)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
