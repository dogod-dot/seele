# -*- coding: utf-8 -*-
"""Seele · 文本层：场景识别 + 守门 + 去重。

这里不写死任何角色设定。所有词表都可以被用户配置覆盖。
"""

from __future__ import annotations

import math
import re
import zlib
from collections import Counter

# ============================================================== 场景
# (场景名, 关键词)。用户可以在配置里追加，不需要改代码。
DEFAULT_SCENES = {
    "serious": (
        "帮我", "报错", "为什么报", "怎么做", "怎么改", "怎么定位", "怎么解决",
        "部署", "配置", "合同", "面试", "生病", "医院", "吃什么药", "发烧",
        "看病", "怎么写", "怎么弄", "报错了", "traceback", "error",
    ),
    "comfort": (
        "累", "烦", "难过", "哭", "压力", "焦虑", "丧", "分手", "失败",
        "迷茫", "崩溃", "失眠", "委屈",
    ),
    "fight": (
        "蠢", "傻", "垃圾", "废物", "滚", "配", "也就", "急了", "破防",
        "小丑", "菜",
    ),
    "meme": ("典", "绷", "抽象", "就这", "笑死", "逆天", "格局", "内味", "孝"),
    "flirt": ("想你", "喜欢", "抱抱", "亲亲", "孤单", "陪我", "撩我", "想我"),
    "evaluate": (
        "如何评价", "点评", "怎么样", "这图", "看图", "照片", "cos",
        "打分", "几几开", "什么水平",
    ),
}

STOP_WORDS = ("别损我", "正常说", "别玩梗", "别太抽象", "别骂了")


def detect_scene(text: str, scenes: dict | None = None) -> str:
    t = str(text or "")
    if any(k in t for k in STOP_WORDS):
        return "serious"
    for name, kws in (scenes or DEFAULT_SCENES).items():
        if any(k in t for k in kws):
            return name
    return "casual"


# ============================================================== 守门词表
AI_CLICHE = (
    "作为一个", "我理解你", "总的来说", "希望这对你有帮助", "首先", "其次",
    "需要注意的是", "综上所述", "有什么可以帮", "需要我帮你", "我很乐意",
    "你可以考虑", "建议你", "希望对你有",
)
# 空泛开场：定时器脸
BANNED_OPENERS = (
    "想你了", "想我了吗", "在干嘛", "在吗", "睡了吗", "吃了吗", "干嘛呢",
    "突然想到", "突然想", "我一直在想", "其实我一直觉得", "说起来",
    "今天过得怎么样", "有没有想我",
)
# 澄清式反击：像在打太极
DEFENSIVE = (
    "我又不是", "我又不吃这套", "别给我", "别拿", "少给我", "我这人",
    "说到底", "你别以为", "我不吃这一套", "我可没", "我从不", "说白了吧",
)
# 关门句：一句话把话掐死
GATE_CLOSE = (
    "别套我", "我不知道", "我一个字不知", "跟我没关系", "你问这个干嘛",
    "不方便说", "无可奉告", "我不能透露", "你别问了", "少打听", "关你什么事",
    "我不想听这个", "别跟我说这个", "换个话题", "我不想聊这个", "到此为止",
)
# 假引用：说她"前面列过"其实没列
FORWARD_REF = (
    "这三样", "这两样", "这几样", "这几种", "这三条", "这两条", "这几个",
    "上面说的", "刚才说的", "前面说的", "我列的", "刚才列的", "就这些",
)
# 书面腔：小说旁白，不是聊天
BOOKISH = (
    "我认", "忍了", "罢了", "终究", "原是", "倒也", "不过如此", "却也",
    "诚然", "固然", "想来", "算是吧", "何尝", "岂不",
)
# 自我消解：把火气收回去当好人
FLAT = (
    "我错了", "我下次", "别生气", "对不起", "我道歉", "我没有凶", "我改",
    "行行行我", "我服你", "佩服", "你真棒", "厉害了", "说真的", "我得说",
    "不得不承认",
)
# 服务腔：像在写工单
SERVICE_TONE = (
    "我看不到", "请提供", "请把", "把原文发", "需要你提供", "我帮你看看",
    "麻烦你", "希望你能", "不然我不知道", "否则我没法",
)

# ============================================================== 打标信号
PIC_DESC = (
    "头发", "眼睛", "脸", "手", "腿", "衣服", "裙子", "背景", "颜色",
    "画风", "线条", "上色", "构图", "有字", "写着", "姿势", "表情",
)
LIVELY = (
    "？", "你呢", "那你", "敢不敢", "要不要", "不是吧", "凭什么",
    "啊", "吧", "嘛", "哦豁", "啧", "哈", "笑死",
)
ATTITUDE = (
    "？", "！", "你倒是", "上哪", "谁", "屁", "才", "就这", "凭",
    "关你", "滚", "看个", "别让我", "你当", "搞什么", "什么玩意",
)


# ============================================================== 文本处理
def clean(text: str) -> str:
    t = (text or "").strip()
    t = re.sub(r"```.*?```", " ", t, flags=re.S)
    t = re.sub(r"\[[^\]]{0,20}\]", " ", t)
    t = re.sub(r"\*\*|__|\*", "", t)
    t = re.sub(r"^\s*[-*•]\s*", "", t)
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip(" ，,。.；;：:")


def strip_periods(text: str) -> str:
    out = []
    for ln in str(text or "").split("\n"):
        ln = ln.rstrip()
        while ln.endswith("。"):
            ln = ln[:-1].rstrip()
        out.append(ln)
    return "\n".join(out)


def split_for_send(text: str, max_lines: int = 6, max_len: int = 24) -> str:
    text = (text or "").strip()
    if not text or "\n" in text or len(text) <= 18:
        return text
    parts = [p for p in re.split(r"[，,]", text) if p.strip()]
    if len(parts) <= 1:
        return text
    lines, cur = [], ""
    for p in parts:
        if not cur:
            cur = p
        elif len(cur) + 1 + len(p) <= max_len:
            cur += "，" + p
        else:
            lines.append(cur)
            cur = p
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[: max_lines - 1] + ["，".join(lines[max_lines - 1:])]
    return "\n".join(lines)


def cjk_len(s: str) -> int:
    return len(re.sub(r"\s+", "", s or ""))


_CJK = re.compile(r"[\u4e00-\u9fff]")


def _grams(text: str, n: int = 2) -> list:
    t = re.sub(r"\s+", "", (text or "").lower())
    chars = [c for c in t if _CJK.match(c) or c.isalnum()]
    if len(chars) < 2:
        return chars
    return ["".join(chars[i:i + n]) for i in range(len(chars) - n + 1)]


def _vec(text: str, dim: int = 512) -> list:
    gs = _grams(text)
    if not gs:
        return [0.0] * dim
    v = [0.0] * dim
    for g, c in Counter(gs).items():
        v[zlib.crc32(g.encode("utf-8")) % dim] += 1.0 + math.log(c)
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]


def similarity(a: str, b: str) -> float:
    return float(sum(x * y for x, y in zip(_vec(a), _vec(b))))


def is_repeat(text: str, history: list, threshold: float = 0.72) -> tuple:
    best, best_s = "", 0.0
    for old in history or []:
        s = similarity(text, old)
        if s > best_s:
            best, best_s = old, s
    return best_s >= threshold, best, round(best_s, 3)


# ============================================================== 形态检测
_PARALLEL = re.compile(
    r"[^，。！？\n]{1,8}(怕|是|要|得|喜欢|总)[^，。！？\n]{0,12}、"
    r"[^，。！？\n]{1,8}(怕|是|要|得|喜欢|总)[^，。！？\n]{0,12}、"
)
_ABSTRACT_END = (
    "本质", "维度", "尺度", "当命", "一过界", "说到底", "归根结底",
    "一回事", "化水", "成灰", "都是这样",
)
_METAPHOR_WORD = ("像", "似的", "好比", "仿佛", "如同", "犹如")


def is_aphorism(text: str) -> str:
    """金句 / 排比检测。命中返回原因，否则返回空串。"""
    t = str(text or "")
    if _PARALLEL.search(t):
        return "三连排比"
    if t.count("、") >= 2 and len(t) < 40:
        return "堆砌并列"
    for k in _ABSTRACT_END:
        if k in t:
            return "抽象收束（" + k + "）"
    return ""


def has_metaphor(text: str) -> str:
    t = str(text or "")
    for w in _METAPHOR_WORD:
        if w in t:
            return "用了比喻（" + w + "）"
    return ""


# ============================================================== 综合守门
class Reject(ValueError):
    """守门拒绝，带原因。"""


def check_reply(
    text: str,
    *,
    history: list | None = None,
    dedup_similarity: float = 0.72,
    min_chars: int = 2,
    max_chars: int = 60,
) -> str:
    """出口总检查。通过返回清洗后的文本，否则抛 Reject。"""
    s = clean(text)
    if cjk_len(s) < min_chars:
        raise Reject("太短，说不出个东西")
    if cjk_len(s) > max_chars:
        raise Reject("太长（" + str(cjk_len(s)) + " 字），像写作文")

    low = s.lower()
    for bad in BANNED_OPENERS:
        if low.startswith(bad.lower()):
            raise Reject("空泛开头：" + bad)
    for bad in AI_CLICHE:
        if bad in s:
            raise Reject("AI 腔：" + bad)

    if history:
        rep, who, score = is_repeat(s, history, dedup_similarity)
        if rep:
            raise Reject("和之前说过的重复（" + str(score) + "）：" + who[:20])
    return s
