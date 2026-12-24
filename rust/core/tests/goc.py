"""Sinh ca đối chiếu từ bản Python: in JSON [{f, a, r}]. Chạy từ thư mục repo. Dùng cả timeline thật trong output/ nếu có."""
import copy, glob, json, random, sys
sys.path.insert(0, ".")
from src.timeline import autofit as af, commands as cm, snapping as sn
from src.timeline.model import Project
from src.utils.review_table import parse_time
from src.utils.text_utils import ensure_sentence_end

R, out = random.Random(7), []
def add(f, a, r): out.append({"f": f, "a": a, "r": r})
def clips(p): return [[c.id, c.start_ms, c.speed, c.trim_in_ms, c.trim_out_ms, c.target_start_ms, c.target_end_ms] for c in p.dub_track.clips]
def ngau(n):
    t, cl = R.choice([0, 0, 500]), []
    for i in range(n):
        d = R.randint(200, 4000); raw = R.randint(100, 6000); a = {"id": R.choice([i + 1, i + 1, n - i]), "raw_audio": f"a{i}.wav", "start_ms": max(0, t + R.randint(-300, 900)), "raw_duration_ms": raw,
            "speed": round(R.uniform(.2, 4.2), R.randint(1, 6)), "volume": round(R.uniform(0, 3.5), 4), "mute": R.random() < .1, "target": {"start_ms": t, "end_ms": t + d}, "text": R.choice(["Xin chào.", "ừ", "", "Đi  thôi!"])}
        if R.random() < .5: a["trim_in_ms"] = R.randint(0, 900)
        if R.random() < .5: a["trim_out_ms"] = R.randint(0, 900)
        if R.random() < .3: a["voice_text"] = "Xin chào."
        if R.random() < .1: del a["target"]
        elif R.random() < .1: del a["target"]["end_ms"]
        cl.append(a); t += d + R.choice([0, 0, 50, 700])
    p = {"version": 2, "video": "v.mp4", "fps": R.choice([30, 23.976, 0]), "source_volume": R.uniform(0, 1.2), "music_volume": R.uniform(0, 5), "tracks": [{"id": "A2", "type": "dub", "clips": cl}], "scene_cuts": [5, 1, 5]}
    if R.random() < .3: p["video_speed"] = R.choice([1, .1, 2.345, None, 9])
    if R.random() < .5: p["subtitles"] = [{"id": i + 1, "start_ms": c["start_ms"], "end_ms": c["start_ms"] + R.randint(0, 2500), "text": c["text"], "clip_id": R.choice([c["id"], None])} for i, c in enumerate(cl)]
    return p
that = [json.load(open(f, encoding="utf-8")) for f in sorted(glob.glob("output/*/dub_timeline.json"))[:3]]
v1 = [{"video": "x.mp4", "entries": [{"start": R.uniform(0, 90), "end": R.uniform(0, 90), "duration": R.uniform(0, 9), "audio": "a.wav", "text": "à"} for _ in range(9)]} for _ in range(20)]
for d in that + v1 + [ngau(R.randint(1, 9)) for _ in range(200)]: add("project", d, Project.from_dict(copy.deepcopy(d)).to_dict())
for d in that + [ngau(R.randint(1, 9)) for _ in range(250)]:
    d = Project.from_dict(d).to_dict(); mk = lambda: Project.from_dict(copy.deepcopy(d))
    s, b = R.choice([1.3, 1.2, 2.0, 1.15]), R.random() < .7
    p = mk(); r = af.autofit_track(p.dub_track.clips, s, b); add("autofit", [d, s, b], [clips(p), r.fitted_count, r.borrowed_count, r.red_clip_ids])
    p = mk(); k = R.choice([None, p.dub_track.clips[0].id, 9999]); r = af.pack_left(p.dub_track.clips, k); add("pack", [d, k], [clips(p), r.moved_count, r.recovered_ms, r.max_lag_after_ms])
    p = mk(); c = p.dub_track.clips[0]; t = c.start_ms + R.randint(-900, 5000); add("trim", [d, t], [list(cm.compute_trim_left(c, t)), list(cm.compute_trim_right(c, t))])
    p = mk(); c = p.dub_track.clips[0]; t = c.start_ms + R.randint(0, max(1, c.duration_ms)); k = cm.make_split_clip_command(p.dub_track, c.id, t); k and k.execute() if hasattr(k, "execute") else k and k.apply(); add("split", [d, t], [k is not None, clips(p)])
    p = mk()
    if len(p.subtitles) < 40:
        ids = R.sample([x.id for x in p.subtitles], R.randint(1, len(p.subtitles))); t = R.randint(-4000, 4000); k = cm.make_move_subtitles_command(p, ids, t); (k.execute if hasattr(k, "execute") else k.apply)(); add("move_subs", [d, ids, t], [[x.id, x.start_ms, x.end_ms] for x in p.subtitles])
        p = mk(); i = R.randrange(len(p.subtitles)); x = p.subtitles[i]; t = x.start_ms + R.randint(-3000, 5000); add("sub_trim", [d, i, t], [list(cm.compute_sub_trim_left(p, x, t)), list(cm.compute_sub_trim_right(p, x, t))])
for _ in range(200):
    v = sorted({R.randint(0, 3000) for _ in range(R.randint(1, 12))}); a = [R.randint(0, 3000), R.randint(1, 900), v]; add("snap", a, list(sn.snap_clip_move(*a, 80)))
for t in ["", "  ", "Đi thôi", "Đi thôi,", "Hả ?", "Anh nói: “đi!”", "a , b ;c", "...", "- ", "x\u2026)", "ừ\x1fà", "。", "Được rồi —", "kết.\u00a0", "(a)", "“a”", "5 .", "'"]: add("end", t, ensure_sentence_end(t))
for t in ["12.5", "12,5", "1:02.5", "1:02:03.25", "", " 7 ", "a", "-1", "1:2:3:4", "1: 2", "0", "inf", "1:-2"]:
    try: r = parse_time(t)
    except ValueError: r = "loi"
    add("time", t, r)
sys.stdout.reconfigure(encoding="utf-8"); json.dump(out, sys.stdout, ensure_ascii=False)
