# -*- coding: utf-8 -*-
"""Seele · 改写层：四条候选 → 打分挑一条。

核心立场（有数据支撑）
- 规则加得越多，人味掉得越快。只保留真正决定「像不像人」的几条。
- 生成时给方向，改写时只做短化 + 去 AI 腔，不做二次创作。
"""

from __future__ import annotations

import re
import time

import engine.style as S
import engine.text as T

# 通用脏字表（用户可在配置里覆盖）
DEFAULT_INTERJECTION = ("妈的", "他妈", "卧槽", "我操", "草", "艹", "操", "tmd", "他妈的")
DEFAULT_INSULT = (
    "傻逼", "弱智", "废物", "蠢货", "白痴", "智障", "贱", "滚",
    "你他妈", "你妈的", "你丫", "什么玩意", "没救了",
    "犯贱", "不要脸", "没脑子", "脑子进水", "缺心眼", "有毛病",
    "神经病", "二百五", "厚脸皮", "欠收拾", "嘴欠", "闲得慌",
)

# 指代"上文列过"但其实没列
_FORWARD_RE = re.compile(r"这[两三四五几](样|条|个|种|点)")


def _split(v) -> tuple:
    if not v:
        return ()
    if isinstance(v, (list, tuple)):
        return tuple(str(x).strip() for x in v if str(x).strip())
    return tuple(x.strip() for x in re.split(r"[,，、\s]+", str(v)) if x.strip())


def parse_candidates(raw: str, limit: int = 4) -> list:
    out = []
    for line in (raw or "").splitlines():
        m = re.match(r"^\s*[A-Da-d][.、)：:]\s*(.+)$", line.strip())
        if not m:
            continue
        c = m.group(1).strip()
        c = re.sub(
            r"^(纯回答|轻度调侃|重度调侃|调侃|锐评|用梗|用旧梗|骂|直骂|阴阳|损|"
            r"回答|接梗|回怼|选项[ABC一二三]?)\s*[：:]\s*", "", c).strip()
        c = re.sub(r"^[（(【\[][^）)】\]]{0,12}[）)】\]]\s*", "", c)
        c = re.sub(r"^(按|照|用|依|根据)?(上面|上述|前面)?的?说法[^：:]{0,6}[：:]\s*", "", c)
        if 2 <= len(c) <= 300:
            out.append(c)

    # 容错：模型没写 A/B/C 前缀时，把有内容的行直接当候选
    if not out:
        for line in (raw or "").splitlines():
            t = re.sub(r"^\s*(\d+[.、)]|[-*•])\s*", "", line.strip())
            t = re.sub(
                r"^(纯回答|轻度调侃|重度调侃|调侃|锐评|用梗|骂|直骂|阴阳|损|"
                r"回答|接梗|回怼)\s*[：:]\s*", "", t).strip()
            if 4 <= len(t) <= 200 and not t.endswith("："):
                out.append(t)
    return out[:limit]


class Scorer:
    """打分器。所有词表可从配置注入，插件不写死任何角色。"""

    def __init__(self, cfg: dict):
        self.interjection = _split(cfg.get("profanity_words")) or DEFAULT_INTERJECTION
        self.insult = _split(cfg.get("profanity_insults")) or DEFAULT_INSULT
        self.max_chars = int(cfg.get("max_chars", 50) or 50)

    def score(self, cand: str, *, level: int = 2, session_openers: list | None = None,
              last_chosen: str = "", image_recent: bool = False) -> float:
        s = 0.0
        text = re.sub(r"\s+", "", cand)
        n = len(text)

        # 长度：像打字，不像写作文
        pen = 0.0
        if n > self.max_chars + 15:
            pen = 4.0
        elif n > self.max_chars:
            pen = 1.5
        elif n < 8:
            pen = 1.0
        if image_recent:
            pen = 0.0        # 看图说话本来就长
        s -= pen

        # AI 腔
        if any(k in cand for k in T.AI_CLICHE):
            s -= 5.0

        # 反手夸对方 / 自我消解
        if any(k in cand for k in T.FLAT):
            s -= 3.5
        # 服务腔
        if any(k in cand for k in T.SERVICE_TONE):
            s -= 2.5
        # 澄清式打太极
        if any(k in cand for k in T.DEFENSIVE):
            s -= 2.5
        # 关门句
        if any(k in cand for k in T.GATE_CLOSE):
            s -= 4.0
        # 假引用
        if any(k in cand for k in T.FORWARD_REF) or _FORWARD_RE.search(cand):
            s -= 4.5
        # 书面腔 / 三字并列
        if any(k in cand for k in T.BOOKISH):
            s -= 3.0
        if re.search(r"[\u4e00-\u9fff]{1,3}、[\u4e00-\u9fff]{1,3}、", cand):
            s -= 2.5

        # 态度：有脏字是加分，不是污点
        has_ins = any(w in cand for w in self.insult)
        has_dirty = has_ins or any(w in cand for w in self.interjection)
        att = any(k in cand for k in T.ATTITUDE)
        if level >= 3:
            if has_ins:
                s += 4.0
            elif has_dirty:
                s += 0.5
            elif att:
                s += 0.5
            else:
                s -= 2.5
        elif level == 2:
            if has_ins:
                s += 2.0
            elif has_dirty:
                s += 1.5
            elif att:
                s += 1.2
        elif level == 1:
            if att:
                s += 0.6
            if has_dirty:
                s -= 3.0
        else:
            if att:
                s += 0.4
            if has_dirty:
                s -= 4.0

        # 活力：会玩、会反问、会夸张
        live = sum(1 for k in T.LIVELY if k in cand)
        if live >= 4:
            s += 2.0
        elif live >= 2:
            s += 1.2

        # 重复
        head = cand.strip()[:6]
        if head and head in (session_openers or [])[-4:]:
            s -= 2.0
        if last_chosen and cand.strip() == last_chosen.strip():
            s -= 3.0

        return s


def build_prompt(*, user_text: str, original: str, scene: str, mode: str, level: int,
                 mode_block: str, recent: str, n_candidates: int,
                 play_directive: str = "", image_directive: str = "") -> str:
    """组装改写提示。越短越好——长提示会把她压平。"""
    if n_candidates >= 4:
        style_lines = """四条要有区别，四种不同的劲儿：
A. 就直接答，不损
B. 短，带点态度
C. 最冲的那种，可以带脏字
D. 接着他的话往下玩。挑一种：
   ①接设定提条件（先答应，再要东西）
   ②把处境讲成段子（具体动作＋荒诞比喻）
   ③装傻但留钩子（不关门）
   ④反向索取（想知道？先说你能给我什么）
   ⑤顺着推到更大"""
        sys_hint = "只输出四行候选，A 到 D。"
    else:
        style_lines = """三条要有区别：
A. 就直接答，不损
B. 短，带点态度
C. 最冲的那种，可以带脏字"""
        sys_hint = "只输出三行候选。"

    return (
        "把这条回复改成聊天口气，输出候选。\n\n"
        "场景：" + scene + "\n说法：" + mode + "\n" + mode_block + "\n"
        "他刚说：" + user_text + "\n原回复：" + original + "\n"
        "最近说过（别重复）：" + (recent or "（无）") + "\n"
        + (play_directive or "") + (image_directive or "")
        + "\n" + style_lines + "\n\n"
        "要求：\n"
        "- 每条像说话那样把句子说完整，别省主语\n"
        "- 别几条都是「否认加表态」，那样最闷。至少要有一条在玩\n"
        "- 可以反问，可以用「你呢」「敢不敢」「要不要」把球踢回去\n"
        "- 不许假引用（「就这三样」「上面说的那些」），要提就当场直接说出来\n"
        "- 不许关门：别写「我不知道」「别套我」「跟我没关系」这类把话掐死的句子\n"
        "- 不许自我介绍、不许解释自己是什么、不许背设定\n"
        "- 不许夸对方、不许消解冲突\n"
        "- 不许出现：作为一个／我理解你／总的来说／需要我帮你\n"
        "- 句末不写句号\n"
    ), sys_hint


PLAY_DIRECTIVE = (
    "\n他刚才在编设定/开玩笑。接着他的设定往下演，不要论证能不能做到。\n"
    "禁止说：我做不到／我进不去／这不现实。做法：先答应 → 自己加码 → 自嘲一句收尾。\n"
)

IMAGE_DIRECTIVE = (
    "\n他刚发了图，你看得见。先把图里具体的东西说出来——颜色、穿着、姿势、"
    "表情、画风、有没有字，至少提两处细节；然后再给评价。\n"
)


def pick_best(cands: list, scorer: Scorer, *, level: int, openers: list,
              last_chosen: str, image_recent: bool = False) -> str:
    if not cands:
        return ""
    scored = sorted(
        ((scorer.score(c, level=level, session_openers=openers,
                       last_chosen=last_chosen, image_recent=image_recent), c)
         for c in cands),
        key=lambda x: (x[0], -T.cjk_len(x[1])),
        reverse=True,
    )
    return scored[0][1]


def interrupt_cost(*, now: float, last_talk_at: float, hour: int,
                   unanswered_streak: int, sent_today: int,
                   user_said_busy: bool = False) -> float:
    """打扰成本：越大越不该开口。"""
    cost = 1.0
    if last_talk_at and (now - last_talk_at) < 600:
        cost *= 0.35
    if 1 <= hour <= 6:
        cost *= 5.0
    elif hour in (0, 7):
        cost *= 2.0
    if unanswered_streak >= 1:
        cost *= 2.0 ** min(3, unanswered_streak)
    if sent_today >= 2:
        cost *= 1.6
    if user_said_busy:
        cost *= 5.0
    return round(cost, 3)


def score_thought(*, drive_pressure: float, value: float, freshness: float,
                  cost: float, attempts: int = 0, depth_bonus: float = 0.0) -> float:
    cost = max(0.05, float(cost)) * (1.0 + 0.8 * max(0, attempts))
    raw = max(0.0, drive_pressure) * max(0.0, value) * max(0.05, freshness)
    return round(raw / cost + depth_bonus, 4)


def can_speak(*, now: float, sent_today: int, speak_per_day: int, last_sent_at: float,
              min_gap_minutes: int, unanswered: int, max_unanswered: int,
              hour: int, quiet: str, score: float, threshold: float) -> tuple:
    try:
        qh = {int(x) for x in str(quiet or "").replace("，", ",").split(",") if x.strip()}
    except Exception:  # noqa: BLE001
        qh = set()
    if hour in qh:
        return False, "静默时段 " + str(hour) + " 点"
    if sent_today >= speak_per_day:
        return False, "今天已开口 " + str(sent_today) + " 次"
    gap = (now - (last_sent_at or 0)) / 60.0
    if last_sent_at and gap < min_gap_minutes:
        return False, "距上次开口只有 " + str(int(gap)) + " 分钟"
    if unanswered >= max_unanswered:
        return False, "连续 " + str(unanswered) + " 次没被理"
    if score < threshold:
        return False, "分数 " + format(score, ".2f") + " 不到门槛"
    return True, "可以"
