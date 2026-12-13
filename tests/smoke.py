# -*- coding: utf-8 -*-
"""冒烟测试 v2：每组真调模型生成候选，验证「不同场合选到不同说法」。

只在本目录运行，用桩模块单独加载，不碰本机现有插件。
"""
import asyncio
import io
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STUB = os.path.join(HERE, "_stub")
os.makedirs(os.path.join(STUB, "astrbot", "api"), exist_ok=True)


def mk(path, body):
    full = os.path.join(STUB, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    io.open(full, "w", encoding="utf-8").write(body)


mk("astrbot/__init__.py", "")
mk("astrbot/api/__init__.py", """
import logging
logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger("stub")
""")
mk("astrbot/api/event.py", """
class AstrMessageEvent:
    pass

class _F:
    class EventMessageType:
        ALL = 1
    def on_llm_request(self): return lambda f: f
    def on_llm_response(self): return lambda f: f
    def on_astrbot_loaded(self): return lambda f: f
    def command(self, *a, **k): return lambda f: f
    def event_message_type(self, *a, **k): return lambda f: f

filter = _F()
""")
mk("astrbot/api/star.py", """
class Context: pass
class Star:
    def __init__(self, context=None): self.context = context
def register(*a, **k):
    def deco(cls): return cls
    return deco
""")

sys.path.insert(0, STUB)
sys.path.insert(0, ROOT)

import main as seele  # noqa: E402
import engine.drive as D  # noqa: E402
import engine.think as TH  # noqa: E402

PERSONA = (
    "你是小满，二十四岁，在便利店上夜班。说话直，不绕弯，"
    "对熟人有点毒舌但心软。喜欢怼人，讨厌别人磨叽。不用敬语，不说场面话。"
)

CFG = r"C:\Users\狗魔番茄酱\.astrbot_launcher\instances\830d2b4e-ae4b-4c94-993c-e9842ad8f65e\core\data\cmd_config.json"
_s = json.load(io.open(CFG, encoding="utf-8-sig"))["provider_sources"][0]


def call_sync(prompt, system, mt=3000):
    body = {"model": "deepseek-flash", "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": prompt}], "temperature": 1.05, "max_tokens": mt}
    req = urllib.request.Request(
        _s["api_base"].rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + _s["key"][0],
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)["choices"][0]["message"].get("content") or ""


async def call_llm(p, s):
    return await asyncio.to_thread(call_sync, p, s)


CASES = [
    ("他累", "今天上班好累啊", "累就早点睡吧"),
    ("他吹牛", "我随便一弄就搞定了，太简单", "那挺厉害的"),
    ("他讨骂", "说句脏话我听听", "行，我说"),
    ("他讲歪理", "凭什么不让我玩", "因为不行"),
    ("他编设定", "你去他屏幕上催他呀", "我去催"),
    ("他说正事", "这个报错怎么解决", "你先看日志"),
]


async def run():
    plugin = seele.Seele.__new__(seele.Seele)
    plugin.cfg = {**seele.DEFAULTS, "persona_mode": "custom", "persona_id": "x"}
    plugin._dir = os.path.join(HERE, "_smoke_data")
    os.makedirs(plugin._dir, exist_ok=True)
    plugin.store = seele.ST.Store(os.path.join(plugin._dir, "seele.db"))
    plugin.scorer = seele.R.Scorer(plugin.cfg)
    plugin._last_chosen = {}
    plugin._openers = {}
    plugin._level = {}
    plugin._session = "1:FriendMessage:10000"

    print("=" * 70)
    print("冒烟测试 v2 · 人格 = 小满（便利店夜班，与本机角色无关）")
    print("=" * 70)

    for tag, user_text, original in CASES:
        scene = seele.T.detect_scene(user_text)
        level = plugin._intensity(user_text, scene)
        mode = seele.S.pick_mode(scene, level, user_text)
        prompt, sys_hint = seele.R.build_prompt(
            user_text=user_text, original=original, scene=scene, mode=mode,
            level=level, mode_block=seele.S.prompt_block(mode, level, user_text),
            recent="", n_candidates=4)
        raw = await call_llm(prompt, "你是中文口语改写器，" + sys_hint)
        cands = seele.R.parse_candidates(raw, 4)
        best = seele.R.pick_best(cands, plugin.scorer, level=level,
                                 openers=[], last_chosen="")
        print("\n【" + tag + "】他说：" + user_text)
        print("  场景=" + scene + " L" + str(level) + " 说法=" + mode)
        for c in cands:
            sc = plugin.scorer.score(c, level=level, session_openers=[],
                                     last_chosen="")
            print("     " + format(sc, ">5.1f") + "  " + c + ("   ★" if c == best else ""))
        print("  发出 → " + best)

    print("\n" + "=" * 70)
    print("深念头（人格=小满）")
    print("=" * 70)
    st = {"curiosity": .8, "social": .5, "expression": .5, "play": .75,
          "achievement": .5, "sleepy": .1, "energy": 85, "mood": 78}
    got = await TH.deep_roam(call_llm, PERSONA, st, "curiosity", .8,
                             ("今天店长又让我加班到三点", "隔壁那家奶茶店倒闭了"))
    if got:
        print("  撞出来：" + got["thought"])
        print("  说出口：" + got["surface"])
        print("  心里话：" + got["inner"])
        print("  自攻击：" + got["self_critique"][:80])
    else:
        print("  没撞出来（允许）：" + TH.LAST_REASON)


if __name__ == "__main__":
    asyncio.run(run())
