# -*- coding: utf-8 -*-
"""Seele · 驱动层：六个驱动随时间涨落。

纯算术，不调模型，不花 token。所有速率都可以被配置覆盖。
"""

from __future__ import annotations

import math
import time

FIELDS = ("curiosity", "social", "expression", "play", "achievement", "sleepy")

# 每小时自然增长（已按"聊完 2-3 小时能重新想事"校准过）
RISE_PER_HOUR = {
    "curiosity": 0.150,
    "social": 0.220,
    "expression": 0.160,
    "play": 0.130,
    "achievement": 0.080,
    "sleepy": 0.030,
}

# 互动后的回落
SATISFY_ON_TALK = {
    "social": 0.30,
    "expression": 0.20,
    "curiosity": 0.07,
}


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(x)))


def circadian(hour: int) -> float:
    """昼夜系数：凌晨低落，下午最高。约 0.55 ~ 1.0"""
    phase = (hour - 15) / 24.0 * 2 * math.pi
    return 0.775 + 0.225 * math.cos(phase)


def tick(state: dict, now: float | None = None, rise: dict | None = None) -> dict:
    """按流逝时间推进所有驱动，返回新状态（不落库）。"""
    now = now or time.time()
    last = float(state.get("last_tick_at") or 0) or now
    hours = max(0.0, min(48.0, (now - last) / 3600.0))
    if hours <= 0:
        return {k: float(state.get(k, 0)) for k in FIELDS}

    rise = rise or RISE_PER_HOUR
    hour = time.localtime(now).tm_hour
    coef = circadian(hour)

    out = {}
    for k in FIELDS:
        v = float(state.get(k, 0.0))
        r = float(rise.get(k, RISE_PER_HOUR.get(k, 0.0)))
        if k == "sleepy":
            if 1 <= hour <= 6:
                v += r * hours * 3.2
            elif 7 <= hour <= 10:
                v -= 0.06 * hours
            else:
                v += r * hours * 0.5
        else:
            room = 1.0 - v
            v += r * hours * coef * (0.35 + 0.65 * room)
        out[k] = clamp(v)

    energy = float(state.get("energy", 80.0))
    if 1 <= hour <= 6:
        energy -= 1.2 * hours * 3.0
    else:
        energy += 1.5 * hours * coef
    out["energy"] = clamp(energy, 0.0, 100.0)
    out["mood"] = float(state.get("mood", 80.0))
    out["last_tick_at"] = now
    return out


def satisfy(state: dict, quality: str = "normal") -> dict:
    """聊完之后回落。quality: good / normal / bad"""
    factor = {"good": 1.35, "normal": 1.0, "bad": 0.55}.get(quality, 1.0)
    out = {}
    for k, drop in SATISFY_ON_TALK.items():
        out[k] = clamp(float(state.get(k, 0.0)) - drop * factor)
    out["play"] = clamp(float(state.get("play", 0.0)) - 0.05 * factor)
    out["sleepy"] = clamp(float(state.get("sleepy", 0.0)) - 0.10 * factor)
    mood = float(state.get("mood", 80.0))
    mood += {"good": 6.0, "normal": 1.5, "bad": -6.0}.get(quality, 0.0)
    out["mood"] = clamp(mood, 0.0, 100.0)
    out["last_talk_at"] = time.time()
    return out


def pressure(state: dict) -> dict:
    """换成"该不该动"的压力值。困了所有驱动打折。"""
    sleepy = float(state.get("sleepy", 0.0))
    energy = float(state.get("energy", 80.0))
    damp = 1.0 - 0.65 * max(0.0, sleepy - 0.35) - 0.4 * max(0.0, (40.0 - energy) / 40.0)
    damp = clamp(damp, 0.15, 1.0)
    out = {k: clamp(float(state.get(k, 0.0)) * damp) for k in FIELDS if k != "sleepy"}
    out["sleepy"] = sleepy
    out["_damp"] = round(damp, 3)
    return out


def top_drive(state: dict) -> tuple:
    p = pressure(state)
    items = [(k, v) for k, v in p.items() if not k.startswith("_") and k != "sleepy"]
    items.sort(key=lambda x: -x[1])
    return items[0] if items else ("curiosity", 0.0)


def should_think(state: dict, threshold: float = 0.50) -> bool:
    return top_drive(state)[1] >= threshold


def should_deep(state: dict) -> bool:
    """玩心或好奇任一够高，且不困。"""
    p = pressure(state)
    if p.get("sleepy", 1) > 0.45:
        return False
    return max(p.get("play", 0), p.get("curiosity", 0)) >= 0.55
