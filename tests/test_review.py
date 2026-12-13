# -*- coding: utf-8 -*-
"""验证审核两条都真的改对了：
1. 注入走 extra_user_content_parts，system_prompt 一字不动
2. 数据目录在 data/plugin_data/astrbot_plugin_seele
"""
import asyncio
import io
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STUB = os.path.join(HERE, "_stub")
os.makedirs(os.path.join(STUB, "astrbot", "api"), exist_ok=True)
os.makedirs(os.path.join(STUB, "astrbot", "core", "agent"), exist_ok=True)
os.makedirs(os.path.join(STUB, "astrbot", "core", "utils"), exist_ok=True)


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
class AstrMessageEvent: pass
class _F:
    class EventMessageType: ALL = 1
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
# 模拟官方 TextPart：带 mark_as_temp
mk("astrbot/core/__init__.py", "")
mk("astrbot/core/agent/__init__.py", "")
mk("astrbot/core/agent/message.py", """
class TextPart:
    def __init__(self, text=""):
        self.text = text
        self.no_save = False
    def mark_as_temp(self):
        self.no_save = True
        return self
    def __repr__(self):
        return f"TextPart(text={self.text[:40]!r}, temp={self.no_save})"
""")
mk("astrbot/core/utils/__init__.py", "")
mk("astrbot/core/utils/astrbot_path.py", """
import os
def get_astrbot_plugin_data_path():
    return os.path.join(os.environ.get("FAKE_ROOT", os.getcwd()), "data", "plugin_data")
""")

os.environ["FAKE_ROOT"] = os.path.join(HERE, "_fake_root")
sys.path.insert(0, STUB)
sys.path.insert(0, ROOT)

import main as seele  # noqa: E402
from astrbot.core.agent.message import TextPart as TP  # noqa: E402

PASS = FAIL = 0


def ck(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + "  " + str(detail))


class FakeReq:
    def __init__(self):
        self.system_prompt = "原始人格文本，一个字都不该变"
        self.extra_user_content_parts = []
        self.contexts = []
        self.image_urls = []
        self.prompt = ""


class FakeEvent:
    unified_msg_origin = "1:FriendMessage:10000"
    message_str = "说句脏话我听听"


class FakeContext:
    persona_manager = None

    def get_using_provider(self, umo=""):
        return None


async def run():
    print("=" * 66)
    print("审核意见复核")
    print("=" * 66)

    p = seele.Seele.__new__(seele.Seele)
    p.context = FakeContext()
    p.cfg = {**seele.DEFAULTS}
    p._dir = p._resolve_data_dir()
    p.store = seele.ST.Store(os.path.join(p._dir, "seele.db"))
    p.scorer = seele.R.Scorer(p.cfg)
    p._last_chosen = {}
    p._openers = {}
    p._level = {}
    p._last_image = {}
    p._play_until = {}
    p._persona_cache = {}
    p._session = "1:FriendMessage:10000"
    p._task = None
    p._api = None

    # ---- 第一条：注入不改 system_prompt
    req = FakeReq()
    before = req.system_prompt
    await p.inject(FakeEvent(), req)

    ck("system_prompt 没被改", req.system_prompt == before,
       req.system_prompt[:40])
    ck("注入了临时内容块", len(req.extra_user_content_parts) >= 1,
       len(req.extra_user_content_parts))
    if req.extra_user_content_parts:
        part = req.extra_user_content_parts[0]
        ck("内容块是 TextPart", part.__class__.__name__ == "TextPart", type(part))
        ck("已标记为临时（不进历史）", getattr(part, "no_save", False) is True,
           getattr(part, "no_save", None))
        ck("内容里有说话要求", "怎么说话" in part.text, part.text[:40])

    # 玩梗场景也要注入
    req2 = FakeReq()
    ev2 = FakeEvent()
    ev2.message_str = "你去他屏幕上催他呀"
    await p.inject(ev2, req2)
    ck("玩梗场景 system_prompt 未动", req2.system_prompt == before)
    txt2 = "\n".join(x.text for x in req2.extra_user_content_parts)
    ck("玩梗指令进了临时块", "编设定" in txt2 or "论证" in txt2, txt2[:60])

    # ---- 第二条：数据目录
    ck("数据目录在 plugin_data 下",
       os.path.normpath(os.sep.join(["data", "plugin_data"])) in
       os.path.normpath(p._dir), p._dir)
    ck("目录名是插件名", p._dir.endswith("astrbot_plugin_seele"), p._dir)
    ck("目录已创建", os.path.isdir(p._dir), p._dir)
    ck("数据库在里面", os.path.exists(os.path.join(p._dir, "seele.db")))

    print()
    print("数据目录实际路径：" + p._dir)
    print()
    print("=" * 44)
    print(str(PASS) + "/" + str(PASS + FAIL) + " passed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
