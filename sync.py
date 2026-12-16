#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlencode

BASE = Path(__file__).resolve().parent


def need(value, msg):
    if not value:
        raise ValueError(msg)


def dump(x):
    return json.dumps(x, ensure_ascii=False)


def load(file):
    return json.loads(Path(file).read_text())


def api(route, params, jar=None):
    cmd = [
        "curl",
        "-q",
        "-fsS",
        "--max-time",
        "15",
        "-H",
        "Referer: https://music.163.com/",
    ]
    if jar:
        cmd += ["-H", "x-os: web", "-b", str(jar)]
    if route.startswith("login/"):
        cmd += ["-c", str(jar)]
    p = subprocess.run(
        cmd + ["--data-binary", "@-", "https://music.163.com/api/" + route],
        input=urlencode(params),
        text=True,
        capture_output=True,
    )
    need(not p.returncode, "transport error " + route + " " + str(p.returncode))
    return json.loads(p.stdout)


def valid(a):
    need(isinstance(a, list) and 0 < len(a) <= 100, "require 1..100 tracks")
    need(len({t["apple"] for t in a}) == len(a), "duplicate source IDs")
    for i, t in enumerate(a):
        need(
            t["position"] == a[0]["position"] + i
            and t["favorite"] is True
            and t["seconds"] > 0
            and t["title"]
            and t["artist"],
            "invalid track " + str(i + 1),
        )
    return a


def scan(start, end, limit, playlist):
    need(1 <= limit <= 100, "limit 1..100")
    out = subprocess.check_output(
        [
            "osascript",
            "-l",
            "JavaScript",
            str(BASE / "music.js"),
            start,
            end,
            str(limit),
            playlist,
        ],
        timeout=150,
    )
    return valid(json.loads(out))


def norm(s):
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", s).casefold())


def simple(s):
    return re.split(r"\s*\(feat\.", s, flags=re.I)[0].strip()


def target(t):
    file = BASE / "aliases.json"
    aliases = load(file) if file.exists() else {}
    return aliases.get(
        t["artist"] + "|" + t["title"], [t["title"], t["artist"].split(" & ")[0]]
    )


def search(q):
    obj = api("cloudsearch/pc", dict(s=q, type=1, limit=12, offset=0, total="true"))
    need(
        obj.get("code") == 200 and "result" in obj,
        "search code " + str(obj.get("code")),
    )
    return [
        dict(
            id=r["id"],
            title=r["name"],
            artists=[a["name"] for a in r["ar"]],
            album=r["al"]["name"],
            seconds=round(r["dt"] / 1000),
        )
        for r in obj["result"].get("songs", [])
    ]


def choose(t, items):
    title, artist = target(t)
    hits = [
        r
        for r in items
        if norm(title) == norm(r["title"])
        and norm(artist) in map(norm, r["artists"])
        and abs(r["seconds"] - t["seconds"]) <= 2
    ]
    same = [
        r for r in hits if norm(t["album"]) and norm(t["album"]) == norm(r["album"])
    ]
    pool = same or hits
    if len(pool) != 1:
        return None
    r = pool[0]
    if not same and re.search(
        r"live|remix|cover|karaoke|instrumental|sped up|伴奏|翻唱", r["album"], re.I
    ):
        return None
    if not norm(title) or not norm(artist):
        return None
    if any(
        norm(a) not in map(norm, r["artists"]) for a in t["artist"].split(" & ")[1:]
    ):
        return None
    return r


STATE = Path(
    os.environ.get(
        "AM_SYNC_HOME", str(Path.home() / "Library/Application Support/am-sync")
    )
).resolve()
JAR = STATE / "session.cookies"


def save(path, obj):
    path = Path(path)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(f.name, path)


def details(ids):
    if not ids:
        return {}
    obj = api("v3/song/detail", dict(c=dump([dict(id=i) for i in ids])))
    need(obj.get("code") == 200, "detail failed")
    return {
        r["id"]: dict(
            id=r["id"],
            title=r["name"],
            artists=[a["name"] for a in r["ar"]],
            album=r["al"]["name"],
            seconds=round(r["dt"] / 1000),
        )
        for r in obj["songs"]
    }


def digest(obj):
    return hashlib.sha256(dump(obj).encode()).hexdigest()


def build(src, path, seed, quota):
    valid(src)
    need(
        all(
            k in {str(i) for i in range(1, len(src) + 1)} and type(v) is int and v > 0
            for k, v in seed.items()
        ),
        "invalid seed",
    )
    out = (
        load(path)
        if Path(path).exists()
        else [dict(source=t, status="pending") for t in src]
    )
    need([r["source"] for r in out] == src, "different source, use new plan file")
    known = details(list(seed.values()))
    save(path, out)
    for i, row in enumerate(out, 1):
        if row["status"] != "pending":
            continue
        t = row["source"]
        if str(i) in seed:
            items = [known[seed[str(i)]]]
        elif quota > 0:
            title, artist = target(t)
            time.sleep(2)
            items = search(simple(title) + " " + artist)
            quota -= 1
        else:
            continue
        match = choose(t, items)
        row.update(
            status="matched" if match else "review", match=match, candidates=items[:12]
        )
        save(path, out)
    return summary(out)


def summary(out):
    return dict(
        sha256=digest(out),
        **{
            k: sum(r["status"] == k for r in out)
            for k in ["pending", "matched", "review", "existing"]
        },
    )


def account(jar):
    need(
        jar.is_file() and not jar.is_symlink() and not jar.stat().st_mode & 0o077,
        "login required or insecure session",
    )
    uid = (api("w/nuser/account/get", {}, jar).get("account") or {}).get("id")
    need(type(uid) is int and uid > 0, "login required")
    return uid


def login(web=False):
    STATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    need(not STATE.stat().st_mode & 0o077, "private session directory required")
    with tempfile.TemporaryDirectory(dir=STATE) as d:
        jar = Path(d) / "cookies"
        if web:
            subprocess.run(
                ["swift", str(BASE / "login.swift"), str(jar)], check=True, timeout=420
            )
            uid = account(jar)
            os.replace(jar, JAR)
            return dict(uid=uid)
        key = api("login/qrcode/unikey", dict(type=3), jar)["unikey"]
        pic = Path(d) / "login.png"
        with pic.open("wb") as f:
            subprocess.run(
                ["swift", str(BASE / "qr.swift")],
                input=("https://music.163.com/login?codekey=" + key).encode(),
                stdout=f,
                check=True,
            )
        print(dump(dict(qr_file=str(pic), expires_seconds=120)), flush=True)
        for _ in range(40):
            time.sleep(3)
            response = api("login/qrcode/client/login", dict(key=key, type=3), jar)
            code = response["code"]
            if code == 803:
                uid = account(jar)
                os.replace(jar, JAR)
                return dict(uid=uid)
            need(code in (801, 802), "login code " + str(code))
        raise ValueError("QR expired")


def liked(ids):
    r = api("song/like/check", dict(trackIds=dump(ids)), JAR)
    need(r.get("code") == 200, "like check code " + str(r.get("code")))
    a = r.get("ids", r.get("data"))
    need(
        isinstance(a, list) and all(type(i) is int and i in ids for i in a),
        "unknown like response schema",
    )
    return set(a)


def check_many(ids):
    ids = list(dict.fromkeys(ids))
    found = set()
    for j in range(0, len(ids), 40):
        found.update(liked(ids[j : j + 40]))
    return found


def favorite_order(uid):
    """Only fetch ID/time order. Do not enumerate the library's song metadata."""
    playlists = api("user/playlist", dict(uid=uid, offset=0, limit=1), JAR)
    ids = [
        p["id"]
        for p in playlists.get("playlist", [])
        if p.get("specialType") == 5 and p.get("userId") == uid
    ]
    need(len(ids) == 1, "cannot identify favorites playlist")
    res = api("v6/playlist/detail", dict(id=ids[0], n=1, s=0), JAR)
    p = res.get("playlist", {})
    need(
        res.get("code") == 200
        and p.get("userId") == uid
        and p.get("specialType") == 5
        and p.get("id") == ids[0],
        "invalid favorites playlist",
    )
    order = [(k["id"], k["at"]) for k in p["trackIds"]]
    need(
        len(order) >= p["trackCount"]
        and all(type(i) is int and type(at) is int for i, at in order),
        "incomplete order data",
    )
    return order


def verify_order(before, after, added):
    need(
        [i for i, _ in after[: len(added)]] == list(reversed(added))
        and after[len(added) :] == before,
        "favorites order or timestamps changed; inspect snapshot before retrying",
    )


def identity(song):
    return norm(simple(song["title"])), norm(song["artists"][0])


def alternatives(row, extra=()):
    t = row["source"]
    title, artist = target(t)
    refs = [(norm(simple(title)), norm(artist), t["seconds"])]
    if row.get("match"):
        m = row["match"]
        refs.append((*identity(m), m["seconds"]))
    pool = row.get("candidates", []) + list(extra)
    if row.get("match"):
        pool.append(row["match"])
    for m in {m["id"]: m for m in pool}.values():
        if any(
            norm(simple(m["title"])) == name
            and ar in map(norm, m["artists"])
            and abs(m["seconds"] - seconds) <= 3
            for name, ar, seconds in refs
        ):
            yield m


def reconcile(out, uid, path):
    valid([r["source"] for r in out])
    need(account(JAR) == uid, "wrong account")
    order = favorite_order(uid)
    times = dict(order)
    old = check_many([m["id"] for r in out for m in alternatives(r)])
    need(old <= times.keys(), "inconsistent favorites data")
    for r in out:
        if r["status"] not in ("matched", "review", "existing"):
            continue
        found = sorted(
            (m for m in alternatives(r) if m["id"] in old), key=lambda m: times[m["id"]]
        )
        if found:
            r.update(
                status="existing",
                match=found[0],
                liked_editions=[m["id"] for m in found],
            )
        elif r["status"] == "existing":
            raise ValueError("previously liked song missing, review again")
    save(path, out)
    return summary(out)


def preflight(out, missing, before):
    known = {i for i, _ in before}
    planned = [
        r["match"]
        for r in out
        if r["status"] in ("matched", "existing") and r["match"]["id"] in known
    ]
    for row in out:
        if row["status"] != "matched" or row["match"]["id"] not in missing:
            continue
        m = row["match"]
        need(m["id"] not in known, "already in playlist; refresh")
        need(
            not any(
                identity(m) == identity(o) and abs(m["seconds"] - o["seconds"]) <= 3
                for o in planned
            ),
            "duplicate editions in batch",
        )
        planned.append(m)
        # Re-query even seeded plans and old plans with truncated candidate lists.
        time.sleep(2)
        hits = search(simple(m["title"]) + " " + m["artists"][0])
        need(hits, "empty edition search; review before applying")
        choices = list(alternatives(row, hits))
        hit_ids = {h["id"] for h in hits}
        need(
            any(x["id"] in hit_ids for x in choices),
            "edition search inconclusive",
        )
        need(
            not any(x["id"] in known for x in choices),
            "already liked edition found; review plan",
        )


def sync(out, uid, write=False):
    valid([r["source"] for r in out])
    need(account(JAR) == uid, "wrong account")
    covered = [r["match"]["id"] for r in out if r["status"] == "existing"]
    need(all(type(i) is int and i > 0 for i in covered), "invalid existing ID")
    need(
        set(covered) == check_many(covered),
        "previously liked song missing, review again",
    )
    pairs = [
        (r["source"], r["match"]) for r in reversed(out) if r["status"] == "matched"
    ]
    ids = list(dict.fromkeys(m["id"] for t, m in pairs))
    need(
        (ids or covered) and all(type(i) is int and i > 0 for i in ids),
        "no valid matches",
    )
    actual = details(ids)
    for t, m in pairs:
        need(
            m == actual.get(m["id"]) and choose(t, [m]) == m,
            "metadata mismatch " + str(m["id"]),
        )
    old = check_many(ids)
    options = {
        r["match"]["id"]: list(alternatives(r))
        for r in out
        if r["status"] == "matched" and r["match"]["id"] not in old
    }
    other = check_many([m["id"] for k, v in options.items() for m in v if m["id"] != k])
    need(not other, "another edition already liked, run reconcile")
    missing = [i for i in ids if i not in old]
    added = []
    report = {}
    if write:
        before = favorite_order(uid)
        need(
            (old | set(covered)) <= {i for i, _ in before},
            "inconsistent favorites data",
        )
        preflight(out, missing, before)
        snapshot = STATE / ("order-" + str(time.time_ns()) + ".json")
        if missing:
            save(
                snapshot,
                dict(uid=uid, order=before, planned=missing, sha256=digest(out)),
            )
            report["snapshot"] = str(snapshot)
        need(len(ids) == len(pairs), "duplicate target ID")
        for i in missing:
            need(account(JAR) == uid, "account changed")
            verify_order(before, favorite_order(uid), added)
            need(i not in liked([i]), "favorites changed; check before retrying")
            r = api("song/like", dict(trackId=i, like="true", userid=uid), JAR)
            need(
                r.get("code") == 200,
                "write uncertain " + str(i) + " check before retry",
            )
            time.sleep(2)
            need(i in liked([i]), "unverified " + str(i) + " stop and recheck")
            added.append(i)
            verify_order(before, favorite_order(uid), added)
            print(dump(dict(verified=i)), flush=True)
        verify_order(before, favorite_order(uid), added)
        report["order_verified"] = True
    return dict(
        sha256=digest(out),
        uid=uid,
        existing=sorted(set(covered) | old),
        missing_before=missing,
        added=added,
        **report,
    )


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(
        description="Apple Music 喜爱歌曲 → 网易云我喜欢的音乐",
        epilog="Agent 请先读 AGENTS.md。预览止于 check。详见 docs/cli.md。",
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    help_text = {
        "scan": "按首尾曲名读取本机 Music 快照（包含首尾）",
        "plan": "搜索网易云候选并断点保存，不写入收藏",
        "whoami": "确认当前网易云账号 UID",
        "web-login": "推荐登录方式，由用户在独立窗口扫码",
        "login": "生成临时登录二维码",
        "forget": "删除本地会话文件，保留顺序快照",
        "reconcile": "查找已收藏版本并更新本地计划",
        "check": "只读核对红心，输出待添加 ID 和计划摘要",
        "apply": "添加缺失红心并验证已有收藏顺序",
    }

    def command(name):
        return sub.add_parser(name, help=help_text[name], description=help_text[name])

    s = command("scan")
    for name in ["start", "end", "output"]:
        s.add_argument(name)
    s.add_argument("--playlist", default="喜爱歌曲")
    s.add_argument(
        "--limit",
        type=int,
        default=80,
        help="从列表顶部读取的最大条数，默认 80，上限 100",
    )
    b = command("plan")
    b.add_argument("source")
    b.add_argument("output")
    b.add_argument("--seed")
    b.add_argument("--quota", type=int, default=5, help="本轮最多搜索几首，默认 5")
    for name in ["login", "web-login", "whoami", "forget"]:
        command(name)
    for name in ["check", "apply", "reconcile"]:
        b = command(name)
        b.add_argument("plan")
        b.add_argument("--uid", type=int, required=True)
        if name == "apply":
            b.add_argument(
                "--confirm-sha256", required=True, help="最新 check 返回的完整 sha256"
            )
    a = p.parse_args()
    if a.cmd == "scan":
        tracks = scan(a.start, a.end, a.limit, a.playlist)
        save(a.output, tracks)
        return dict(
            count=len(tracks), start=tracks[0]["position"], end=tracks[-1]["position"]
        )
    if a.cmd == "plan":
        need(
            0 <= a.quota <= 100
            and Path(a.source).resolve() != Path(a.output).resolve(),
            "invalid quota or path",
        )
        return build(load(a.source), a.output, load(a.seed) if a.seed else {}, a.quota)
    if a.cmd in ("web-login", "login"):
        return login(a.cmd == "web-login")
    if a.cmd == "whoami":
        return dict(uid=account(JAR))
    if a.cmd == "forget":
        JAR.unlink(missing_ok=True)
        return dict(local_session_removed=True)
    out = load(a.plan)
    if a.cmd == "reconcile":
        return reconcile(out, a.uid, a.plan)
    if a.cmd == "apply":
        need(a.confirm_sha256 == digest(out), "plan changed")
        need(
            all(r["status"] in ("review", "matched", "existing") for r in out),
            "pending rows remain",
        )
    return sync(out, a.uid, a.cmd == "apply")


if __name__ == "__main__":
    try:
        print(dump(main()))
    except Exception as e:
        print(
            dump(dict(error=str(e) if type(e) is ValueError else type(e).__name__)),
            file=sys.stderr,
        )
        sys.exit(1)
