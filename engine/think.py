# -*- coding: utf-8 -*-
"""Seele · 念头层：浅念头 + 深念头五阶段漫游。

所有 prompt 都以「传入的人格文本」为身份来源，不写死任何角色。
不含性相关内容。
"""

from __future__ import annotations

import json
import random
import re
import time

import engine.text as T


class GenError(RuntimeError):
    """生成失败：整个念头丢弃。"""


LAST_REASON = ""


# ---------------------------------------------------------------- JSON
def extract_json(raw: str) -> dict:
    if not raw:
        raise GenError("模型没返回内容")
    t = raw.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    depth, start = 0, -1
    for i, ch in enumerate(t):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    obj = json.loads(t[start:i + 1])
                except Exception as exc:  # noqa: BLE001
                    raise GenError("JSON 解析失败：" + str(exc))
                if not isinstance(obj, dict):
                    raise GenError("返回的不是对象")
                return obj
    raise GenError("找不到 JSON 对象")


def _s(o: dict, k: str, limit: int = 200) -> str:
    v = o.get(k)
    return str(v).strip()[:limit] if v is not None else ""


def _f(o: dict, k: str, default: float = 0.5) -> float:
    try:
        v = float(o.get(k, default))
    except Exception:  # noqa: BLE001
        return default
    return max(0.0, min(1.0, v))


def role_system(persona: str, tail: str = "") -> str:
    """人格 + 视角铁律 + 任务说明。人格来自用户配置，插件不加料。"""
    base = (persona or "").strip() or "你是一个有自己脾气的人。"
    return (
        base
        + "\n\n【内心独白规则】"
        + "素材里的「他」是对方，你要叫「你」；你是「我」。"
        + "永远不要用第三人称指自己，也不要把对方写成「他」直接引用。"
        + "你现在是在心里想事、还没开口，可以糙可以损，但不能像写报告。"
        + tail
    )


# ---------------------------------------------------------------- 素材
SKIP_SHORT = {"好", "嗯", "哦", "行", "好的", "在吗", "哈哈", "笑死", "谢谢", "晚安", "早安"}


def pick_seeds(user_lines: list, world_lines: list, rng: random.Random | None = None) -> tuple:
    """抽两个互不相关的东西当燃料：对方说过的一句 + 外面的一件事。"""
    rng = rng or random
    pool = []
    for x in user_lines or []:
        t = str(x or "").strip()
        if 6 <= len(t) <= 60 and t not in SKIP_SHORT and not re.fullmatch(r"[\W_]+", t):
            pool.append(t)
    a = rng.choice(pool) if pool else "他今天话不多"
    b = rng.choice(world_lines) if world_lines else "外面天气有点怪"
    return a[:80], str(b)[:60]


# ---------------------------------------------------------------- 浅念头
SHALLOW_TPL = """现在的状态：
驱动：{drive}（压力 {pressure:.2f}）
心情 {mood:.0f}/100，精力 {energy:.0f}/100，困倦 {sleepy:.2f}

手里两样东西：
- 他说过的一句话：{seed_a}
- 外面的一件事：{seed_b}

任务：想一个具体的、站得住的想法。

【最重要的一条】素材不是必须都用。
这两件事如果没有天然的关联，就只用其中一个，甚至可以一个都不用。
素材只是引子，不是作文题。硬把不相干的东西凑一起，是最明显的没脑子。

四问自检，四问都过了才能输出：
1. 依据是什么？—— 必须指出是哪句话、哪件事让你这么想（不能是"感觉"）
2. 这个推断成立吗？—— 有没有更简单的解释被你忽略了（比如对方只是客气）
3. 需要两样素材吗？—— 如果只用一条就够，第二样就别提
4. 说出口像人话吗？—— 20-45 字口语，能直接发给他，不是总结也不是论文

反例（这种就是没逻辑，不许输出）：
- 把人一句客气话读成"划清界限"
- 因为外面有事，就硬说"你倒不如先谢它"

不许出现：想你了 / 在干嘛 / 突然想到 / 作为一个
如果四问有一问过不了，返回 {{"thought": null, "reason": "哪一问没过"}}

输出 JSON：
{{"thought":"想法本身","support":"依据：具体哪句话/哪件事","used":"both 或 only_a 或 only_b","surface":"准备说的话","next_step":"下一步想做什么","value":0.6,"freshness":0.7}}
"""


async def gen_shallow(call_llm, persona: str, state: dict, drive: str,
                      pressure: float, seeds: tuple, max_chars: int = 50) -> dict | None:
    prompt = SHALLOW_TPL.format(
        drive=drive, pressure=pressure,
        mood=float(state.get("mood", 80)), energy=float(state.get("energy", 80)),
        sleepy=float(state.get("sleepy", 0)), seed_a=seeds[0], seed_b=seeds[1],
    )
    obj = await _safe(call_llm, prompt, role_system(persona))
    if obj is None:
        return None

    if obj.get("thought") in (None, "", "null"):
        return None

    thought = _s(obj, "thought", 200)
    support = _s(obj, "support", 160)
    used = _s(obj, "used", 10) or "both"
    surface = T.clean(_s(obj, "surface", 140))
    if not thought or not surface:
        raise GenError("缺 thought/surface")
    if len(support) < 6:
        raise GenError("没写依据，判定为瞎猜")
    if T.cjk_len(surface) > max_chars + 20:
        surface = surface[: max_chars + 20]
    if T.is_aphorism(surface):
        raise GenError("说出口的是金句：" + surface[:20])

    return {
        "depth": "shallow", "drive": _s(obj, "drive", 20) or drive,
        "thought": thought, "surface": surface, "inner": _s(obj, "inner", 200),
        "next_step": _s(obj, "next_step", 120),
        "value": _f(obj, "value", 0.55), "freshness": _f(obj, "freshness", 0.6),
        "seed_a": seeds[0], "seed_b": seeds[1], "support": support, "used": used,
    }


# ---------------------------------------------------------------- 深念头
ANGLES = ("类比", "反转", "极端", "跨界", "自嘲", "阴谋", "物理", "抬杠", "角色", "无厘头")

DIVERGE_TPL = """素材 A（他说过的一句）：{seed_a}
素材 B（外面的事）：{seed_b}
此刻状态：{drive} 压力 {pressure:.2f}，心情 {mood:.0f}，精力 {energy:.0f}

任务：就这两样东西，发散出 10 条野路子。

要求：
1. 每条必须带一个角度标签，从这些里各取一个：{angles}
2. 每条 10-30 字，互相之间不许相似
3. 不许评价哪条好，不许写成结论
4. 必须出现具体名词（事情、东西、数字），不许全是虚词

输出 JSON：
{{"items":[{{"angle":"类比","text":"..."}}]}}
"""

COLLIDE_TPL = """下面两句是刚才发散出来的：

A（{angle_a}）：{text_a}
B（{angle_b}）：{text_b}

任务：想出一句"说穿了"的话。它必须建立在两件具体东西的对比上。

硬要求：
1. 句子里必须有两个具体的东西做对比（人家卖的是X，你卖的是Y）
2. 不许写排比：三个以上并列的短句一律不要
3. 不许用这些抽象收束：本质、维度、尺度、都拿…当…、一过界就、说到底
4. 一句话，15-35 字，要像人说话，不许写成格言或金句
5. 判据：对方听完会不会"哦——原来是这样"。只是听着顺耳不算
6. 想不出真东西就返回 {{"bridge": null}}

正确例子：「人家卖的是想干啥干啥，你卖的是仪表盘」
错误例子（这些都是无意义的话）：「雪人怕零度、模型怕热度、奖状怕太阳，都拿外部刻度当命」

输出 JSON：
{{"bridge":"那句说穿的话","contrast":"哪两个具体东西在对比"}}
"""

DEEPEN_TPL = """想法：{bridge}
素材：{seed_a} ／ {seed_b}

四轮追问：
1. 为什么是这样？（找机制，别复述现象）
2. 如果反过来呢？（这条能不能被推翻）
3. 那下一步该干什么？（落到一个具体动作）
4. 这事跟他本人什么关系？把比喻翻译成他身上的现实

要求：每轮 15-40 字，必须回答上一轮。
第 4 轮尤其重要：不许继续打比喻，要说人话。

输出 JSON：
{{"why":"第一轮","counter":"第二轮","next":"第三轮","reality":"第四轮"}}
"""

ATTACK_TPL = """想法：{bridge}
推理：{deepen}

任务：先找漏洞，再给这条想法打分。

要求：
1. 找 2-4 个具体漏洞，每条 10-30 字，必须指向具体环节
2. 不许写"可能不够准确"这种废话
3. 然后判断：这话如果说出口，对方会不会觉得有点东西？
   confidence 取 0 到 1
4. 允许想法带猜测成分。只有根本站不住才给低分

输出 JSON：
{{"flaws":["漏洞1","漏洞2"],"confidence":0.6}}
"""

CRYSTAL_TPL = """想法：{bridge}
深挖：{deepen}
已知漏洞（需要避开或承认）：{flaws}

任务：压成一句能直接在聊天里发给他话。

要求：
1. 如果前面的想法是个比喻或概念，先翻译成现实里的话再输出
2. surface 18-45 字，口语，像随手发的一条消息，不像总结也不像论文
3. surface 必须能让他看懂你在说他的什么事，不许留在抽象层
4. inner 是你没说出口的那一半
5. 不许写排比句，不许写成金句/格言
6. surface 必须直白：不许用代称或比喻来说事（别说"章""牌""刻度""秤"），
   直接把那件事说出来。比如不说"那章是别人盖的"，说"排名是别人排的"
7. 句子里不许出现比喻词：像、跟…似的、好比、仿佛、一样
8. 不许出现：想你了 / 在干嘛 / 突然想到 / 作为一个
9. 如果你发现这想法根本落不到他身上，返回 {{"surface": null}}

输出 JSON：
{{"surface":"说出口的","inner":"没说出口的","next":"下一步"}}
"""


async def _safe(call_llm, prompt, system):
    """调模型并解析 JSON；空响应 / 坏 JSON 都当「没灵感」，不往外抛。"""
    global LAST_REASON
    try:
        return extract_json(await call_llm(prompt, system))
    except GenError as exc:
        LAST_REASON = "模型没给出可用结果：" + str(exc)
        return None
    except Exception as exc:  # noqa: BLE001
        LAST_REASON = "调用失败：" + str(exc)[:60]
        return None


async def deep_roam(call_llm, persona: str, state: dict, drive: str,
                    pressure: float, seeds: tuple) -> dict | None:
    """五阶段漫游。任何一步失败 → 返回 None（这次没灵感）。"""
    global LAST_REASON
    seed_a, seed_b = seeds
    sys_shallow = role_system(persona)

    # 1) 发散
    obj = await _safe(call_llm, 
        DIVERGE_TPL.format(seed_a=seed_a, seed_b=seed_b, drive=drive,
                           pressure=pressure, mood=float(state.get("mood", 80)),
                           energy=float(state.get("energy", 80)),
                           angles="、".join(ANGLES)),
        role_system(persona, "你在做头脑风暴，只负责产出，不许评价、不许筛选。只输出 JSON。"))
    if obj is None:
        return None
    items = []
    for it in (obj.get("items") or []):
        if isinstance(it, dict):
            t = _s(it, "text", 80)
            if t and len(t) >= 6:
                items.append({"angle": _s(it, "angle", 12) or "其他", "text": t})
    if len(items) < 4:
        raise GenError("发散不够（" + str(len(items)) + " 条）")

    # 2) 冲撞：挑最不相似的一对
    best = (0, 1, 9.9)
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            s = T.similarity(items[i]["text"], items[j]["text"])
            if s < best[2]:
                best = (i, j, s)
    a, b = items[best[0]], items[best[1]]

    obj = await _safe(call_llm, 
        COLLIDE_TPL.format(angle_a=a["angle"], text_a=a["text"],
                           angle_b=b["angle"], text_b=b["text"]),
        role_system(persona, "你负责把两个不相干的东西硬接起来。只输出 JSON。"))
    if obj is None:
        return None
    bridge = _s(obj, "bridge", 80)
    if not bridge or len(bridge) < 8:
        LAST_REASON = "冲撞没撞上"
        return None
    bad = T.is_aphorism(bridge)
    if bad:
        LAST_REASON = "这句是金句不是洞察（" + bad + "）"
        return None

    # 3) 深挖
    obj = await _safe(call_llm, 
        DEEPEN_TPL.format(bridge=bridge, seed_a=seed_a, seed_b=seed_b),
        role_system(persona, "你负责把一个想法往深里推。只输出 JSON。"))
    if obj is None:
        return None
    deepen = " | ".join(
        x for x in (_s(obj, "why", 90), _s(obj, "counter", 90),
                    _s(obj, "next", 90), _s(obj, "reality", 120)) if x)
    if not deepen:
        raise GenError("深挖为空")

    # 4) 自我攻击
    obj = await _safe(call_llm, 
        ATTACK_TPL.format(bridge=bridge, deepen=deepen),
        role_system(persona, "你是这个想法的对手，专门找漏洞。只输出 JSON。"))
    if obj is None:
        return None
    flaws = [str(x)[:40] for x in (obj.get("flaws") or []) if str(x).strip()]
    try:
        conf = float(obj.get("confidence", 0.0))
    except Exception:  # noqa: BLE001
        conf = 0.0
    if conf < 0.45 or len(flaws) < 1:
        LAST_REASON = "自我攻击没过（confidence=" + format(conf, ".2f") + "）"
        return None

    # 5) 成形
    obj = await _safe(call_llm, 
        CRYSTAL_TPL.format(bridge=bridge, deepen=deepen, flaws="；".join(flaws)),
        role_system(persona, "你把想法压成一句能说出口的话。只输出 JSON。"))
    if obj is None:
        return None
    if obj.get("surface") in (None, "", "null"):
        LAST_REASON = "成形阶段自己判定落不到他身上"
        return None
    surface = T.clean(_s(obj, "surface", 140))
    inner = _s(obj, "inner", 200)
    if not surface or not inner:
        raise GenError("成形缺字段")
    if T.has_metaphor(surface):
        LAST_REASON = "说出口的还在打比喻"
        return None
    bad2 = T.is_aphorism(surface)
    if bad2:
        LAST_REASON = "说出口的是金句（" + bad2 + "）"
        return None

    return {
        "depth": "deep", "drive": drive, "thought": bridge, "surface": surface,
        "inner": inner, "next_step": _s(obj, "next", 120),
        "value": 0.82, "freshness": 0.85, "seed_a": seed_a, "seed_b": seed_b,
        "collide_from": "[" + a["angle"] + "]" + a["text"] + " × ["
                        + b["angle"] + "]" + b["text"],
        "self_critique": "；".join(flaws),
    }
