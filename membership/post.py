#!/usr/bin/env python3
"""멤버Ship선장 인스타 릴스 + 스레드 자동 게시.

queue.json 의 항목을 publish_at(KST) 이 지나고, 유튜브 영상이 공개된 뒤에 올린다.
  - 인스타: 유튜브와 같은 영상을 릴스로 (요약 캡션 + 저장 유도)
  - 스레드: 후킹 한 줄 + 짧은 요약 글, 첫 댓글 = 그 편 유튜브 쇼츠 링크
yt_id 가 비어 있으면 채널 RSS 에서 제목으로 찾는다(공개된 영상만 RSS 에 나온다).
한 번 실행에 한 항목만 처리한다. 게시 기록은 state.json.

켜짐/꺼짐: membership/enabled.txt 첫 줄이 "on" 일 때만 게시.
환경변수: MEMBER_IG_TOKEN, MEMBER_TH_TOKEN (없으면 그 플랫폼은 건너뜀), REPO
사용: python3 membership/post.py --run | --preview
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
KST = dt.timezone(dt.timedelta(hours=9))
REPO = os.environ.get("REPO", "Kim-beomjun-0112/seoul-reels")
IG_TOKEN = os.environ.get("MEMBER_IG_TOKEN", "").strip()
TH_TOKEN = os.environ.get("MEMBER_TH_TOKEN", "").strip()
IG_API = "https://graph.instagram.com/v21.0"
TH_API = "https://graph.threads.net/v1.0"
CHANNEL_ID = "UC7Xa2y54eyQ0GChtVVPGg_Q"
CHANNEL = f"https://www.youtube.com/channel/{CHANNEL_ID}"


def norm(t):
    return "".join(t.split()).lower()


def rss_ids():
    """채널 RSS(공개 영상) → {정규화 제목: 영상ID}"""
    import re, html
    u = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
            x = r.read().decode("utf-8", "replace")
    except Exception as e:
        print("RSS 실패:", e)
        return {}
    out = {}
    for ent in x.split("<entry>")[1:]:
        vid = re.search(r"<yt:videoId>([^<]+)</yt:videoId>", ent)
        tit = re.search(r"<title>([^<]*)</title>", ent)
        if vid and tit:
            out[norm(html.unescape(tit.group(1)))] = vid.group(1)
    return out


def jload(name, default):
    p = os.path.join(HERE, name)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else default


def jsave(name, data):
    with open(os.path.join(HERE, name), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def call(base, method, path, token, **params):
    params["access_token"] = token
    data = urllib.parse.urlencode(params).encode()
    url = f"{base}/{path}"
    if method == "GET":
        url += "?" + data.decode()
        data = None
    req = urllib.request.Request(url, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:400]
        raise RuntimeError(f"{method} {path} → {e.code}: {body}")


def media_urls(path):
    ref = os.environ.get("GITHUB_SHA", "main")  # 커밋 고정 → jsDelivr 캐시 문제 없음
    return [f"https://cdn.jsdelivr.net/gh/{REPO}@{ref}/membership/{path}",
            f"https://raw.githubusercontent.com/{REPO}/main/membership/{path}"]


def yt_public(vid):
    u = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(f"https://www.youtube.com/watch?v={vid}")
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
            return r.status == 200
    except Exception:
        return False


def wait_ready(base, cid, token, field, ok, bad, limit=240):
    t0 = time.time()
    while time.time() - t0 < limit:
        info = call(base, "GET", cid, token, fields=field + (",status" if field == "status_code" else ""))
        st = info.get(field, "")
        if st in ok:
            return
        if st in bad:
            raise RuntimeError(f"컨테이너 처리 실패: {st} {info.get('status', '')}")
        time.sleep(10)
    raise RuntimeError("컨테이너 처리 시간 초과")


# ------------------------------------------------------------------ 인스타
def post_ig(item):
    last = None
    for vurl, curl in zip(media_urls(item["video"]), media_urls(item["cover"])):
        try:
            c = call(IG_API, "POST", "me/media", IG_TOKEN, media_type="REELS", video_url=vurl,
                     cover_url=curl, caption=item["ig_caption"], share_to_feed="true")
            wait_ready(IG_API, c["id"], IG_TOKEN, "status_code", {"FINISHED"}, {"ERROR", "EXPIRED"})
            p = call(IG_API, "POST", "me/media_publish", IG_TOKEN, creation_id=c["id"])
            return p["id"]
        except Exception as e:
            last = e
            print("인스타 시도 실패:", e)
    raise last


# ------------------------------------------------------------------ 스레드
def post_th(item):
    """본문 = 후킹 + 요약 글(텍스트), 첫 댓글 = 유튜브 쇼츠 링크."""
    link = f"https://youtube.com/shorts/{item['yt_id']}"
    c = call(TH_API, "POST", "me/threads", TH_TOKEN, media_type="TEXT", text=item["th_text"])
    time.sleep(5)
    pid = call(TH_API, "POST", "me/threads_publish", TH_TOKEN, creation_id=c["id"])["id"]
    # 첫 댓글: 유튜브 풀버전 링크 (링크 카드 → 실패 시 일반 글)
    reply = f"영상으로 한 번에 보기 👉 {link}\n더 많은 멤버십 혜택: {CHANNEL}"
    if item.get("th_reply"):  # 소개글 등: 첫 댓글 직접 지정
        reply, link = item["th_reply"], item.get("th_link", CHANNEL)
    time.sleep(5)
    for extra in ({"link_attachment": link}, {}):
        try:
            r = call(TH_API, "POST", "me/threads", TH_TOKEN, media_type="TEXT", text=reply,
                     reply_to_id=pid, **extra)
            time.sleep(3)
            call(TH_API, "POST", "me/threads_publish", TH_TOKEN, creation_id=r["id"])
            break
        except Exception as e:
            print("댓글 실패:", e)
    return pid


# ------------------------------------------------------------------ 실행
def due_items(queue, state, now):
    for it in sorted(queue, key=lambda x: x["publish_at"]):
        s = state.get(it["ep"], {})
        need_ig = it.get("ig") is True and not s.get("ig") and s.get("ig_fail", 0) < 3
        need_th = it.get("threads") is True and not s.get("th")
        if (need_ig or need_th) and dt.datetime.fromisoformat(it["publish_at"]) <= now:
            yield it, need_ig, need_th


def run(preview=False):
    queue = jload("queue.json", [])
    state = jload("state.json", {})
    now = dt.datetime.now(KST)
    if preview:
        for it in queue:
            print(f"── {it['ep']}  {it['publish_at']}  yt={it['yt_id']}  ig={it.get('ig')} th={it.get('threads')}  기록={state.get(it['ep'], {})}")
            print("[인스타]\n" + it["ig_caption"] + "\n[스레드]\n" + it["th_text"] + "\n")
        return
    if open(os.path.join(HERE, "enabled.txt")).read().strip().splitlines()[0].strip() != "on":
        print("꺼져 있음")
        return
    for name, base, tok in (("인스타", IG_API, IG_TOKEN), ("스레드", TH_API, TH_TOKEN)):
        if tok:
            try:
                print(name, "토큰 OK:", call(base, "GET", "me", tok, fields="username").get("username"))
            except Exception as e:
                print(name, "토큰 오류:", e)
    ids = None
    for it, need_ig, need_th in due_items(queue, state, now):
        if not it.get("yt_id") and it.get("kind") != "intro":
            ids = rss_ids() if ids is None else ids
            it["yt_id"] = ids.get(norm(it["title"]), "")
            if not it["yt_id"]:
                print(f"{it['ep']}: RSS 에 아직 없음(비공개·미업로드) → 대기")
                continue
        if it.get("kind") != "intro" and not yt_public(it["yt_id"]):
            print(f"{it['ep']}: 유튜브 아직 비공개 → 대기")
            continue
        s = state.setdefault(it["ep"], {})
        ok = True
        if need_ig and IG_TOKEN:
            try:
                s["ig"] = post_ig(it)
                s["ig_at"] = now.isoformat(timespec="minutes")
                print(f"{it['ep']}: 인스타 게시 {s['ig']}")
            except Exception as e:
                print(f"{it['ep']}: 인스타 실패 {e}")
                s["ig_fail"] = s.get("ig_fail", 0) + 1
                ok = False
            jsave("state.json", state)
        if need_th and TH_TOKEN:
            try:
                s["th"] = post_th(it)
                s["th_at"] = now.isoformat(timespec="minutes")
                print(f"{it['ep']}: 스레드 게시 {s['th']}")
            except Exception as e:
                print(f"{it['ep']}: 스레드 실패 {e}")
                ok = False
            jsave("state.json", state)
        if ok:
            break  # 한 번에 한 편만 (실패한 편은 다음 실행에 다시 시도하고, 뒤 편이 막히지 않게 넘어감)
    else:
        print("올릴 차례인 항목 없음")


if __name__ == "__main__":
    run(preview="--preview" in sys.argv)
