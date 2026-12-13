# -*- coding: utf-8 -*-
"""第二轮审核专项测试：
- 方法名 mark_as_temp / make_as_temp 都能用
- 两个都没有时也不抛错
- 任何情况下都不改写 req.system_prompt
"""
import asyncio
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "_stub"))
sys.path.insert(0, ROOT)

import main as seele  # noqa: E402

PASS = FAIL = 0


def ck(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + "  " + str(detail))


class PartMark:
    def __init__(self, text=""):
        self.text = text
        self.marked = False

    def mark_as_temp(self):
        self.marked = True
        return self


class PartMake:
    def __init__(self, text=""):
        self.text = text
        self.marked = False

    def make_as_temp(self):
        self.marked = True
        return self


class PartNone:
    def __init__(self, text=""):
        self.text = text
        self.no_save = False


class Req:
    def __init__(self, with_parts=True):
        self.system_prompt = "原始人格，一个字都不该动"
        self.contexts = []
        self.image_urls = []
        self.prompt = ""
        if with_parts:
            self.extra_user_content_parts = []


class Ev:
    unified_msg_origin = "1:FriendMessage:10000"
    message_str = "说句脏话我听听"


class Ctx:
    persona_manager = None

    def get_using_provider(self, umo=""):
        return None


def make_plugin():
    p = seele.Seele.__new__(seele.Seele)
    p.context = Ctx()
    p.cfg = {**seele.DEFAULTS}
    p._dir = p._resolve_data_dir()
    p.store = seele.ST.Store(os.path.join(p._dir, "seele.db"))
    p.scorer = seele.R.Scorer(p.cfg)
    for a in ("_last_chosen", "_openers", "_level", "_last_image",
              "_play_until", "_persona_cache"):
        setattr(p, a, {})
    p._session = "1:FriendMessage:10000"
    p._task = None
    p._api = None
    return p


async def run():
    print("=" * 68)
    print("第二轮审核专项（方法名兼容 + 绝不动 system_prompt）")
    print("=" * 68)

    # ---- 1. _mark_temp 三种情形
    a = seele._mark_temp(PartMark("x"))
    ck("mark_as_temp 版本被调用", a.marked is True)

    b = seele._mark_temp(PartMake("x"))
    ck("make_as_temp 版本被调用", b.marked is True)

    c = seele._mark_temp(PartNone("x"))
    ck("两个都没有时不抛错", isinstance(c, PartNone))
    ck("两个都没有时置了内部标记", getattr(c, "_no_save", None) is True, getattr(c, "_no_save", None))

    # ---- 2. 注入：有 extra_user_content_parts
    p = make_plugin()
    req = Req()

    class TPFake:
        def __init__(self, text=""):
            self.text = text
            self.no_save = False

        def mark_as_temp(self):
            self.no_save = True
            return self

    old_tp = seele.TextPart
    seele.TextPart = TPFake
    try:
        before = req.system_prompt
        await p.inject(Ev(), req)
        ck("走了 extra_user_content_parts", len(req.extra_user_content_parts) == 1,
           len(req.extra_user_content_parts))
        ck("system_prompt 未被改写", req.system_prompt == before, req.system_prompt[:30])
        if req.extra_user_content_parts:
            ck("内容块标记为临时", req.extra_user_content_parts[0].no_save is True)

        # ---- 3. 用 make_as_temp 的 TextPart 也要能跑
        class TPMake:
            def __init__(self, text=""):
                self.text = text
                self.no_save = False

            def make_as_temp(self):
                self.no_save = True
                return self

        seele.TextPart = TPMake
        req2 = Req()
        before2 = req2.system_prompt
        await p.inject(Ev(), req2)
        ck("make_as_temp 版本注入成功", len(req2.extra_user_content_parts) == 1)
        ck("make_as_temp 版本 system_prompt 未动", req2.system_prompt == before2)
        ck("make_as_temp 版本已标记", req2.extra_user_content_parts[0].no_save is True)

        # ---- 4. 完全没有 extra_user_content_parts 字段
        seele.TextPart = TPFake
        req3 = Req(with_parts=False)
        before3 = req3.system_prompt
        await p.inject(Ev(), req3)
        ck("无该字段时不抛错", True)
        ck("无该字段时 system_prompt 仍未动", req3.system_prompt == before3,
           req3.system_prompt[:40])

        # ---- 5. TextPart 整个不可用
        seele.TextPart = None
        req4 = Req()
        before4 = req4.system_prompt
        await p.inject(Ev(), req4)
        ck("TextPart 不可用时 system_prompt 未动", req4.system_prompt == before4)
    finally:
        seele.TextPart = old_tp

    print()
    print("=" * 46)
    print(str(PASS) + "/" + str(PASS + FAIL) + " passed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
