#!/usr/bin/env python3
"""경제용어사전(eco_word_0112) 인스타 예고편 릴스 자동 게시.
queue.json 항목을 publish_at(KST)이 지나면 한 번에 한 편 올린다. 기록: state.json
켜짐/꺼짐: eco/enabled.txt 첫 줄 "on". 토큰: SEOUL_IG_TOKEN (같은 계정)
사용: python3 eco/post.py --run | --check
"""
import datetime as dt, json, os, sys, time, urllib.error, urllib.parse, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__))
KST = dt.timezone(dt.timedelta(hours=9))
REPO = os.environ.get("REPO", "Kim-beomjun-0112/seoul-reels")
TOK = os.environ.get("SEOUL_IG_TOKEN", "").strip()
API = "https://graph.instagram.com/v21.0"

def jl(n, d):
    p = os.path.join(HERE, n)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else d

def js(n, x):
    json.dump(x, open(os.path.join(HERE, n), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

def call(method, path, **p):
    p["access_token"] = TOK
    data = urllib.parse.urlencode(p).encode(); url = f"{API}/{path}"
    if method == "GET": url += "?" + data.decode(); data = None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method), timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path} → {e.code}: {e.read().decode(errors='replace')[:300]}")

def urls(path):
    ref = os.environ.get("GITHUB_SHA", "main")
    return [f"https://cdn.jsdelivr.net/gh/{REPO}@{ref}/eco/{path}",
            f"https://raw.githubusercontent.com/{REPO}/main/eco/{path}"]

def post(it):
    last = None
    for u in urls(it["video"]):
        try:
            c = call("POST", "me/media", media_type="REELS", video_url=u, caption=it["caption"], share_to_feed="true")
            t0 = time.time()
            while time.time() - t0 < 240:
                st = call("GET", c["id"], fields="status_code,status").get("status_code")
                if st == "FINISHED": break
                if st in ("ERROR", "EXPIRED"): raise RuntimeError(f"처리 실패 {st}")
                time.sleep(10)
            else:
                raise RuntimeError("처리 시간 초과")
            return call("POST", "me/media_publish", creation_id=c["id"])["id"]
        except Exception as e:
            last = e; print("시도 실패:", e)
    raise last

def main():
    state = jl("state.json", {})
    if not TOK:
        print("토큰 없음"); return
    try:
        state["_check"] = {"user": call("GET", "me", fields="username").get("username"),
                           "at": dt.datetime.now(KST).isoformat(timespec="minutes")}
    except Exception as e:
        state["_check"] = {"error": str(e)[:200], "at": dt.datetime.now(KST).isoformat(timespec="minutes")}
    print(state["_check"]); js("state.json", state)
    if "--check" in sys.argv or "error" in state["_check"]: return
    if open(os.path.join(HERE, "enabled.txt")).read().split()[0] != "on":
        print("꺼져 있음"); return
    now = dt.datetime.now(KST)
    for it in sorted(jl("queue.json", []), key=lambda x: x["publish_at"]):
        s = state.get(it["ep"], {})
        if s.get("ig") or s.get("fail", 0) >= 3 or dt.datetime.fromisoformat(it["publish_at"]) > now:
            continue
        s = state.setdefault(it["ep"], {})
        try:
            s["ig"] = post(it); s["at"] = now.isoformat(timespec="minutes"); print(it["ep"], "게시", s["ig"])
        except Exception as e:
            s["fail"] = s.get("fail", 0) + 1; print(it["ep"], "실패", e)
        js("state.json", state)
        break
    else:
        print("올릴 차례 없음")

if __name__ == "__main__":
    main()
