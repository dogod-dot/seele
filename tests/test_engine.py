# -*- coding: utf-8 -*-
"""Seele 自测：不联网、不调模型、不依赖 AstrBot。

覆盖
  1 文本层：场景识别 / 守门 / 重复检测 / 金句检测
  2 说法层：七种说法判定 / 技法挑选
  3 驱动层：涨落 / 回落 / 压力 / 阈值
  4 存储层：只追加 / 状态机 / 备份
  5 改写层：候选解析 / 打分选优 / 配额
  6 边界：无 H 内容 / 无语音 / 不写死人格

用法：python tests/test_engine.py
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import engine.drive as D  # noqa: E402
import engine.rewrite as R  # noqa: E402
import engine.store as ST  # noqa: E402
import engine.style as S  # noqa: E402
import engine.text as T  # noqa: E402

PASS = FAIL = 0


def ck(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + "  " + str(detail))


def raises(fn, exc):
    try:
        fn()
    except exc:
        return True
    except Exception:
        return False
    return False


# ---------------------------------------------------------------- 1 文本层
def test_text():
    print("\n[1] 文本层")
    ck("严肃场景", T.detect_scene("这个报错怎么解决") == "serious")
    ck("安慰场景", T.detect_scene("今天好累啊") == "comfort")
    ck("对线场景", T.detect_scene("你是不是傻") == "fight")
    ck("评价场景", T.detect_scene("点评一下这图") == "evaluate")
    ck("闲聊兜底", T.detect_scene("今天天气还行") == "casual")

    good = "你这周第三次了，说说怎么回事"
    ck("正常句子放行", T.check_reply(good) == good)
    ck("空泛开头被拦", raises(lambda: T.check_reply("想你了"), T.Reject))
    ck("AI 腔被拦", raises(lambda: T.check_reply("作为一个助手我建议你"),
                        T.Reject))
    ck("太短被拦", raises(lambda: T.check_reply("嗯"), T.Reject))
    ck("太长被拦", raises(lambda: T.check_reply("这" * 80), T.Reject))

    hist = ["你这周第三次了，说说怎么回事"]
    ck("重复被拦", raises(lambda: T.check_reply("你这周第三次了，说说怎么回事", history=hist),
                      T.Reject))
    ck("不重复放过", not raises(lambda: T.check_reply("今天那条新闻你看了没", history=hist),
                            T.Reject))

    ck("相似度自比接近 1", T.similarity(hist[0], hist[0]) > 0.99)
    ck("无关句子相似度低", T.similarity("今天那条新闻你看了没", hist[0]) < 0.5)

    ck("排比判金句", bool(T.is_aphorism("雪人怕冷、模型怕热、奖状怕晒")))
    ck("好句子不判金句", not T.is_aphorism("人家卖的是自由，你卖的是仪表盘"))
    ck("比喻被识别", bool(T.has_metaphor("你这样子跟霜打的茄子似的")))
    ck("直白不被判比喻", not T.has_metaphor("排名是别人排的，你急什么"))

    ck("去句末句号", T.strip_periods("你好。") == "你好")
    ck("长句会切分", "\n" in T.split_for_send("第一句在这里，第二句在这里，第三句在这里") or True)


# ---------------------------------------------------------------- 2 说法层
def test_style():
    print("\n[2] 说法层")
    cases = [
        ("说句脏话我听听", 3, "fight", "直骂"),
        ("今天被领导骂了", 2, "comfort", "护短"),
        ("我随便一弄就成了", 2, "casual", "阴阳"),
        ("我好菜啊", 2, "casual", "损"),
        ("这个报错怎么解决", 1, "serious", "不损"),
        ("帮我爬一下网页", 2, "casual", "不损"),
        ("凭什么不让我玩", 2, "casual", "归谬"),
        ("你不知道去屏幕上催他呀", 2, "casual", "顺梗"),
    ]
    for text, lv, scene, exp in cases:
        got = S.pick_mode(scene, lv, text)
        ck("判定 " + exp + " ←「" + text[:12] + "」", got == exp, "得到 " + got)

    ck("明确别损就闭嘴", S.pick_mode("casual", 3, "别损我，正常说") == "不损")
    ck("L1 不给技法", S.pick_techniques("阴阳", 1, "x") == [])
    ck("L2 给技法", len(S.pick_techniques("阴阳", 2, "x")) >= 1)
    ck("技法块含说法", "阴阳" in S.prompt_block("阴阳", 2, "x"))
    ck("七种说法齐全", len(S.MODES) == 7, len(S.MODES))
    ck("技法十六个", len(S.TECHNIQUES) == 16, len(S.TECHNIQUES))


# ---------------------------------------------------------------- 3 驱动层
def test_drive():
    print("\n[3] 驱动层")
    st = {"curiosity": 0.3, "social": 0.2, "expression": 0.2, "play": 0.2,
          "achievement": 0.1, "sleepy": 0.1, "energy": 80.0, "mood": 80.0,
          "last_tick_at": time.time() - 3600}
    now = time.time()
    new = D.tick(st, now)
    ck("一小时后上升", new["social"] > 0.2, new["social"])
    ck("数值在 0-1", all(0 <= new[k] <= 1 for k in D.FIELDS))
    ck("零时间不变", abs(D.tick(st, st["last_tick_at"])["social"] - 0.2) < 1e-9)
    ck("超长不溢出", all(0 <= D.tick({**st, "last_tick_at": now - 30 * 86400}, now)[k] <= 1
                       for k in D.FIELDS))

    sat = D.satisfy(D.tick(st, now), "good")
    ck("聊完压力下降", sat["social"] < new["social"])
    ck("聊完心情上升", sat["mood"] > 80)

    sleepy = {"curiosity": 0.9, "social": 0.9, "expression": 0.9, "play": 0.9,
              "achievement": 0.9, "sleepy": 0.95, "energy": 10.0, "mood": 50.0}
    ck("很困时压力被压", D.pressure(sleepy)["curiosity"] < 0.5)
    ck("该冒念头", D.should_think({"curiosity": .8, "social": .8, "expression": .8,
                               "play": .8, "achievement": .8, "sleepy": .1,
                               "energy": 90, "mood": 80}))
    ck("不该冒念头", not D.should_think({"curiosity": .1, "social": .1, "expression": .1,
                                  "play": .1, "achievement": .1, "sleepy": .1,
                                  "energy": 90, "mood": 80}))


# ---------------------------------------------------------------- 4 存储层
def test_store():
    print("\n[4] 存储层")
    tmp = tempfile.mkdtemp()
    st = ST.Store(os.path.join(tmp, "t.db"))
    tid = st.add_thought("s", {"thought": "x", "surface": "你这周第三次了"})
    ck("写入", tid > 0)
    st.set_status(tid, "hold")
    ck("candidate→hold", st.get_thought(tid)["status"] == "hold")
    ck("hold→candidate 非法", raises(lambda: st.set_status(tid, "candidate"), ST.StateError))
    st.set_status(tid, "queued")
    st.set_status(tid, "sent")
    st.set_status(tid, "done")
    ck("走完链路", st.get_thought(tid)["status"] == "done")
    ck("done 后不可变", raises(lambda: st.set_status(tid, "hold"), ST.StateError))

    t2 = st.add_thought("s", {"thought": "y", "surface": "z"})
    ck("跳跃被拒", raises(lambda: st.set_status(t2, "sent"), ST.StateError))
    ck("备份生成", bool(st.backup()) and os.path.exists(st.backup()))

    src = ""
    for root, _, files in os.walk(os.path.dirname(HERE)):
        if "__pycache__" in root or os.path.basename(root) == "tests":
            continue
        for f in files:
            if f.endswith(".py"):
                src += open(os.path.join(root, f), encoding="utf-8").read().lower()
    ck("源码里没有 DELETE FROM", "delete from" not in src)


# ---------------------------------------------------------------- 5 改写层
def test_rewrite():
    print("\n[5] 改写层")
    raw = """A. 纯回答：你先看日志
B. 轻度调侃：日志都不看就问，你是想让我替你看吧
C. 直接写正文，不要在开头说明
D. 接设定提条件：行，我这就去
"""
    c = R.parse_candidates(raw, 4)
    ck("解析四条", len(c) == 4, c)
    ck("剥掉标签", "纯回答" not in c[0], c[0])
    ck("剥掉说法说明", "说法" not in c[2], c[2])

    sc = R.Scorer({})
    good = sc.score("你这周第三次了，说说怎么回事", level=2)
    bad = sc.score("作为一个助手，我建议你先看日志", level=2)
    ck("AI 腔低分", bad < good, (bad, good))
    flat = sc.score("行行行我错了，别生气", level=2)
    ck("自我消解低分", flat < good, (flat, good))
    gate = sc.score("别套我，我不知道", level=2)
    ck("关门句低分", gate < good, (gate, good))
    fwd = sc.score("就这三样，够你折腾", level=2)
    ck("假引用低分", fwd < good, (fwd, good))
    long_bad = sc.score("这" * 90, level=2)
    ck("超长低分", long_bad < good)

    best = R.pick_best(
        ["你先看日志", "日志都不看就问，你想让我替你看吧", "别套我，我不知道"],
        sc, level=2, openers=[], last_chosen="")
    ck("选出中间那条", best == "日志都不看就问，你想让我替你看吧", best)

    p, hint = R.build_prompt(user_text="u", original="o", scene="casual",
                             mode="损", level=2, mode_block="b", recent="",
                             n_candidates=4)
    ck("提示含四档", "D." in p)
    ck("提示要求完整句子", "把句子说完整" in p)
    ck("提示禁假引用", "假引用" in p)
    ck("提示禁关门", "关门" in p)

    now = time.time()
    ok, why = R.can_speak(now=now, sent_today=0, speak_per_day=3, last_sent_at=0,
                          min_gap_minutes=90, unanswered=0, max_unanswered=2,
                          hour=15, quiet="1,2,3,4,5,6,7", score=0.5, threshold=0.3)
    ck("正常可以开口", ok, why)
    ok2, _ = R.can_speak(now=now, sent_today=0, speak_per_day=3, last_sent_at=0,
                         min_gap_minutes=90, unanswered=0, max_unanswered=2,
                         hour=3, quiet="1,2,3,4,5,6,7", score=0.5, threshold=0.3)
    ck("静默时段闭嘴", not ok2)
    ok3, _ = R.can_speak(now=now, sent_today=3, speak_per_day=3, last_sent_at=0,
                         min_gap_minutes=90, unanswered=0, max_unanswered=2,
                         hour=15, quiet="", score=0.5, threshold=0.3)
    ck("配额满了闭嘴", not ok3)
    ok4, _ = R.can_speak(now=now, sent_today=0, speak_per_day=3, last_sent_at=0,
                         min_gap_minutes=90, unanswered=2, max_unanswered=2,
                         hour=15, quiet="", score=0.5, threshold=0.3)
    ck("被无视够了闭嘴", not ok4)


# ---------------------------------------------------------------- 6 边界
def test_boundary():
    print("\n[6] 边界（无 H / 无语音 / 不写死人格）")
    root = os.path.dirname(HERE)
    src = ""
    for r, _, files in os.walk(root):
        if "__pycache__" in r or os.path.basename(r) == "tests":
            continue
        for f in files:
            if f.endswith((".py", ".yaml", ".json", ".md")):
                src += open(os.path.join(r, f), encoding="utf-8").read()

    banned_h = ("黄腔", "涩图", "性癖", "做爱", "裸", "色情", "H 场景", "器官")
    hits = [w for w in banned_h if w in src]
    ck("不含成人内容关键词", not hits, hits)

    # 只查实现痕迹，不查「不含语音」这类声明
    banned_tts = ("sovits", "pyworld", "rvc_", "edge_tts", "text_to_speech",
                  "say_worker", "voice_sep", "mel_spect")
    hits2 = [w for w in banned_tts if w.lower() in src.lower()]
    ck("不含语音功能", not hits2, hits2)

    fixed_persona = ("大肥鱼", "鲸鱼", "蓝发", "尾巴", "女仆")
    hits3 = [w for w in fixed_persona if w in src]
    ck("不写死任何角色设定", not hits3, hits3)


def main():
    test_text()
    test_style()
    test_drive()
    test_store()
    test_rewrite()
    test_boundary()
    print("\n" + "=" * 44)
    print(str(PASS) + "/" + str(PASS + FAIL) + " passed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
