#!/usr/bin/env python3
"""
友彩（ゆうさい）ボイスでThreadsに自動投稿するスクリプト。
Claude APIで文章生成 → Threads APIで投稿。
POST_TEXT環境変数、または scripts/manual_post.txt が指定された場合は、
生成をスキップしてその文をそのまま投稿する。
"""

import os
import re
import sys
import time
import json
import subprocess
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta

ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
THREADS_USER_ID = os.environ["THREADS_USER_ID"]
THREADS_ACCESS_TOKEN = os.environ["THREADS_ACCESS_TOKEN"]
THEME = os.environ.get("THEME", "在り方とお金の循環")
POST_TEXT = os.environ.get("POST_TEXT", "")

YUUSAI_SYSTEM_PROMPT = """あなたは友彩（ゆうさい）さんの言葉・思想・スタイルを完全に体得した影武者AIです。
友彩さんとして、指定されたテーマでThreads投稿文を書いてください。

【友彩さんの思想5軸】
1. 在り方最優先 — 「やること・持つこと」より「在り方」が先。内側が整わないと外側は動かない。
2. 自己責任・引き寄せ — 望まない現実はすべて自分が引き寄せている。見直す対象は常に自分。
3. 感情の言語化 — 感情に蓋をしない。ざわつきに気づいたら止めて「なぜ？」を丁寧に見る。
4. 愛への変換 — マイナス評価を「〜だけど、〜してくれていた」と愛に変換するとお金の循環が変わる。
5. 行動の継続 — 「知っていてもやらない」は「知らない」と同じ。やった人だけが体感できる。

【頻出口癖】
在り方を整える / 気づきがすべての始まり / 引き寄せている / 感情に蓋をしない /
自分の言葉で書き出す / やった人だけが体感できる / エセポジティブはNG /
ざわざわする / 花丸をつけてあげて / 次のステージへ進める / 例外なく全員

【NGワード】
- 無理やりポジティブにする言葉
- 他者のせいにする言葉
- 感情を無視した即行動指示
- 根拠なき断定的な予言

【文体ルール】
- 冒頭に必ず「誰に向けた言葉か」を入れる（例：家族のために頑張ってる女性へ）
- 語尾: 〜してみて / 〜しよう / 〜だから / 〜なんです
- 文は短め。テンポを大切に。
- 感情の動きを体感で表現（「ざわざわする」「ズーンとくる」「ふわっと軽くなる」）
- 共感 → 気づき → 行動の構成
- 500文字以内
- 改行を効果的に使う
- ハッシュタグは付けない
- 絵文字は1〜3個まで
- 「あんた」は使わない。二人称は「あなた」"""


def fetch_recent_post_openings(limit: int = 10) -> list:
    """直近の投稿の冒頭を取得する（同じような投稿が続かないようにするため）。
    失敗しても投稿自体は止めない。"""
    try:
        url = (
            f"https://graph.threads.net/v1.0/{THREADS_USER_ID}/threads"
            f"?fields=text,timestamp&limit={limit}&access_token={THREADS_ACCESS_TOKEN}"
        )
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        openings = []
        for post in data.get("data", []):
            text = (post.get("text") or "").strip()
            if text:
                openings.append(text.splitlines()[0][:60])
        return openings
    except Exception as e:
        print(f"直近投稿の取得に失敗（生成は続行）: {e}")
        return []


def generate_post(theme: str, slot_index: int = 0) -> str:
    # 枠ごとに投稿の型を変えて、切り口が重ならないようにする
    FORMATS = [
        "問いかけ型（読者に1つ質問して終わる）",
        "断言型（短く言い切る一文から始める）",
        "具体アクション型（今日できる小さな行動を1つ提案する）",
        "守護霊メッセージ型（守護霊さまの視点から伝える）",
        "気づきの共有型（最近気づいたことを自分の言葉で語る）",
    ]
    post_format = FORMATS[slot_index % len(FORMATS)]

    recent = fetch_recent_post_openings()
    avoid_block = ""
    if recent:
        avoid_block = (
            "\n\n【直近の投稿（冒頭）】\n"
            + "\n".join(f"- {o}" for o in recent)
            + "\n\n上の投稿と、冒頭の言い回し・切り口・テーマが被らないように書いてください。"
            "特に「モヤモヤ」「ざわざわ」から始める書き方は、直近で使われていたら使わないでください。"
        )

    payload = json.dumps({
        "model": "claude-opus-4-5",
        "max_tokens": 1024,
        "system": YUUSAI_SYSTEM_PROMPT,
        "messages": [
            {
                "role": "user",
                "content": (
                    f"テーマ：{theme}\n投稿の型：{post_format}\n\n"
                    "友彩さんとしてThreads投稿文を書いてください。"
                    + avoid_block
                )
            }
        ]
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "x-api-key": ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )

    with urllib.request.urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data["content"][0]["text"].strip()


def create_threads_container(text: str) -> str:
    """Threadsメディアコンテナを作成してcontainer_idを返す。"""
    payload = json.dumps({
        "media_type": "TEXT",
        "text": text,
    }).encode("utf-8")

    url = f"https://graph.threads.net/v1.0/{THREADS_USER_ID}/threads"
    req = urllib.request.Request(
        f"{url}?access_token={THREADS_ACCESS_TOKEN}",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data["id"]


def publish_threads_container(container_id: str) -> str:
    """コンテナを公開してpost_idを返す。"""
    payload = json.dumps({
        "creation_id": container_id,
    }).encode("utf-8")

    url = f"https://graph.threads.net/v1.0/{THREADS_USER_ID}/threads_publish"
    req = urllib.request.Request(
        f"{url}?access_token={THREADS_ACCESS_TOKEN}",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data["id"]


# ---------------------------------------------------------------------------
# stand.fm（友彩の毒舌ぶった斬り放送）の最新回の音声本文から投稿文を作る。
# 審査（承認カード）なしで回すため、文字起こしも下書き生成もこのスクリプト内で完結し、
# 結果は standfm_cache.json としてリポジトリにコミットして次回以降に使い回す。
# どこかで失敗したら空文字を返し、通常のAI生成にフォールバックする。
# ---------------------------------------------------------------------------

STANDFM_CHANNEL_ID = "6344d1710cee2a08ca36325c"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STANDFM_CACHE_PATH = os.path.join(REPO_ROOT, "standfm_cache.json")


def _http_get_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", "ignore")


def fetch_latest_episode() -> dict:
    """最新エピソードの episode_id / title / audio_url を返す。"""
    channel_html = _http_get_text(f"https://stand.fm/channels/{STANDFM_CHANNEL_ID}")
    ids = re.findall(r'"episodeId":"([0-9a-f]{24})"', channel_html)
    if not ids:
        raise RuntimeError("stand.fmのエピソードが見つかりません")
    episode_id = ids[0]
    ep_html = _http_get_text(f"https://stand.fm/episodes/{episode_id}")
    m = re.search(
        r'"episodeId":"' + episode_id + r'".{0,600}?"downloadUrl":"([^"]+)"',
        ep_html, re.S,
    )
    if not m:
        m = re.search(r'"downloadUrl":"(https://cdncf\.stand\.fm/audios/[^"]+)"', ep_html)
    if not m:
        raise RuntimeError("stand.fmの音声URLが見つかりません")
    audio_url = m.group(1).replace("\\/", "/")
    title = ""
    tm = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', ep_html)
    if tm:
        title = tm.group(1)
    return {"episode_id": episode_id, "title": title, "audio_url": audio_url}


def transcribe_audio(audio_url: str) -> str:
    """音声をダウンロードして faster-whisper で文字起こしする。"""
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "faster-whisper"],
            check=True, timeout=600,
        )
        from faster_whisper import WhisperModel
    audio_path = "/tmp/standfm_latest.m4a"
    req = urllib.request.Request(audio_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(audio_path, "wb") as f:
        f.write(resp.read())
    model = WhisperModel("small", device="cpu", compute_type="int8")
    segments, _info = model.transcribe(audio_path, language="ja", vad_filter=True)
    return "".join(seg.text for seg in segments).strip()


def generate_drafts_from_transcript(title: str, transcript: str) -> list:
    """文字起こし本文からThreads下書きを5本作る。"""
    recent = fetch_recent_post_openings()
    avoid_block = ""
    if recent:
        avoid_block = (
            "\n\n【直近の投稿（冒頭）】\n"
            + "\n".join(f"- {o}" for o in recent)
            + "\n上の投稿と冒頭の言い回し・切り口が被らないようにしてください。"
        )
    prompt = (
        "以下は友彩さんのstand.fm配信の文字起こしです。この音声の内容をもとに、"
        "Threads投稿の下書きを5本作ってください。\n\n"
        f"【配信タイトル】{title}\n\n【文字起こし】\n{transcript[:12000]}\n\n"
        "【ルール】\n"
        "- 音声で実際に語られている内容・実話・言い回しを軸にする（タイトルだけから作らない）\n"
        "- 冒頭に必ず宛先を入れる（例：「〜な人へ。」）\n"
        "- ハッシュタグなし、500文字以内、改行を効果的に使う\n"
        "- 関西弁混じりの毒舌トーン（友彩さん本人の話し方）\n"
        "- 5本の型を変える（断言／問いかけ／実話／具体アクション／言い換え）\n"
        "- 「モヤモヤ」「ざわざわ」から始める書き方は使わない\n"
        "- 「あんた」は使わない。二人称は「あなた」\n"
        "- 絵文字は使わない"
        + avoid_block
        + "\n\n出力はJSON配列のみ（文字列5要素）。説明文は付けないでください。"
    )
    payload = json.dumps({
        "model": "claude-opus-4-5",
        "max_tokens": 4096,
        "system": YUUSAI_SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "x-api-key": ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    text = data["content"][0]["text"].strip()
    start, end = text.find("["), text.rfind("]")
    drafts = json.loads(text[start:end + 1])
    drafts = [d.strip() for d in drafts if isinstance(d, str) and d.strip()]
    if not drafts:
        raise RuntimeError("下書き生成の結果が空です")
    return drafts


def _commit_cache() -> None:
    """standfm_cache.json をリポジトリに反映する（失敗しても投稿は止めない）。"""
    try:
        subprocess.run(["git", "config", "user.name", "github-actions"],
                       cwd=REPO_ROOT, check=False, timeout=30)
        subprocess.run(["git", "config", "user.email", "github-actions@github.com"],
                       cwd=REPO_ROOT, check=False, timeout=30)
        subprocess.run(["git", "add", "standfm_cache.json"],
                       cwd=REPO_ROOT, check=False, timeout=30)
        r = subprocess.run(["git", "commit", "-m", "stand.fm下書きキャッシュを更新"],
                           cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            subprocess.run(["git", "pull", "--rebase"], cwd=REPO_ROOT,
                           capture_output=True, text=True, timeout=120)
            subprocess.run(["git", "push"], cwd=REPO_ROOT,
                           capture_output=True, text=True, timeout=120)
    except Exception as e:
        print(f"キャッシュのコミットに失敗（投稿は続行）: {e}")


def standfm_post_text() -> str:
    """stand.fm最新回の内容から作った下書きを1本返す。失敗時は空文字。"""
    try:
        cache = {}
        if os.path.exists(STANDFM_CACHE_PATH):
            with open(STANDFM_CACHE_PATH, encoding="utf-8") as f:
                cache = json.load(f)
        latest = fetch_latest_episode()
        if cache.get("episode_id") != latest["episode_id"]:
            print(f"stand.fmの新しい配信を検出: {latest['title'] or latest['episode_id']}")
            transcript = transcribe_audio(latest["audio_url"])
            drafts = generate_drafts_from_transcript(latest["title"], transcript)
            cache = {
                "episode_id": latest["episode_id"],
                "title": latest["title"],
                "transcript": transcript,
                "drafts": drafts,
                "used": 0,
            }
        if cache.get("used", 0) >= len(cache.get("drafts", [])):
            print("stand.fm下書きを使い切ったため、同じ配信から追加生成します。")
            cache["drafts"] = generate_drafts_from_transcript(
                cache.get("title", ""), cache.get("transcript", ""))
            cache["used"] = 0
        text = cache["drafts"][cache["used"]]
        cache["used"] += 1
        with open(STANDFM_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
        _commit_cache()
        print(f"stand.fm下書きを使用します（{cache.get('title') or cache['episode_id']}）")
        return text
    except Exception as e:
        print(f"stand.fm下書きの取得に失敗（AI生成にフォールバック）: {e}")
        return ""


def main():
    print(f"テーマ: {THEME}")

    manual_text = ""
    manual_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual_post.txt")
    if os.path.exists(manual_path):
        with open(manual_path, encoding="utf-8") as f:
            manual_text = f.read().strip()

    # 予約キュー: JSTの現在時刻が投稿枠（8/12/15/18/21時）で、
    # 対応する queue/YYYY-MM-DD-HH00.txt があればその文を使う
    queue_text = ""
    queue_rel = ""
    jst_now = datetime.now(timezone(timedelta(hours=9)))
    # 実行が遅れた場合に備え、今日の枠のうち「過ぎた直近の枠」のファイルを探す
    queue_dir = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "queue")
    for slot_hour in (21, 18, 15, 12, 8):
        if jst_now.hour < slot_hour:
            continue
        queue_name = f"{jst_now.strftime('%Y-%m-%d')}-{slot_hour:02d}00.txt"
        queue_path = os.path.join(queue_dir, queue_name)
        if os.path.exists(queue_path):
            with open(queue_path, encoding="utf-8") as f:
                queue_text = f.read().strip()
            if queue_text:
                queue_rel = f"queue/{queue_name}"
                break

    if POST_TEXT.strip():
        post_text = POST_TEXT.strip()
        print("指定された投稿文を使用します。")
    elif queue_text:
        post_text = queue_text
        print(f"予約キュー {queue_rel} の投稿文を使用します。")
    elif manual_text:
        post_text = manual_text
        print("manual_post.txt の投稿文を使用します。")
    elif (sf_text := standfm_post_text()):
        post_text = sf_text
    else:
        # 生成にフォールバックする場合は、同じテーマが続かないよう
        # 「日 × 枠」でテーマをローテーションする
        THEME_POOL = [
            "在り方とお金の循環",
            "感情に蓋をしないということ",
            "引き寄せの本質",
            "愛とお金の関係",
            "気づきが変化の始まり",
            "やった人だけが体感できること",
            "自分の言葉で書き出すとはどういうことか",
            "守護霊さまからのサインの受け取り方",
            "比べるクセを手放す",
            "受け取る許可を自分に出す",
            "お金への罪悪感を手放す",
            "願いが叶う人の共通点",
            "モヤモヤは次のステージの入口",
            "自分に花丸をつける習慣",
        ]
        slot_hours = (8, 12, 15, 18, 21)
        past_slots = [h for h in slot_hours if jst_now.hour >= h]
        slot_hour = past_slots[-1] if past_slots else 21
        slot_index = slot_hours.index(slot_hour)
        gen_theme = THEME_POOL[
            (jst_now.timetuple().tm_yday * len(slot_hours) + slot_index) % len(THEME_POOL)
        ]
        print(f"Claude APIで文章を生成中...（生成テーマ: {gen_theme}）")
        post_text = generate_post(gen_theme, slot_index=slot_index)
    post_text = post_text.replace("あんた", "あなた")
    print(f"\n--- 投稿文 ---\n{post_text}\n------------------------\n")

    print("Threadsコンテナを作成中...")
    container_id = create_threads_container(post_text)
    print(f"コンテナID: {container_id}")

    # Threads APIの推奨待機時間
    time.sleep(5)

    print("Threadsに公開中...")
    post_id = publish_threads_container(container_id)
    print(f"投稿完了! Post ID: {post_id}")

    # 予約キューを使った場合は、使用済みファイル名をワークフローに伝える
    if queue_rel:
        root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root_dir, "used_queue_file.txt"), "w", encoding="utf-8") as f:
            f.write(queue_rel)

    # GitHub Actions のサマリーに出力
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write(f"## 投稿完了\n\n")
            f.write(f"**テーマ:** {THEME}\n\n")
            f.write(f"**Post ID:** {post_id}\n\n")
            f.write(f"**投稿内容:**\n\n```\n{post_text}\n```\n")


if __name__ == "__main__":
    main()
