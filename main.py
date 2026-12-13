# -*- coding: utf-8 -*-
"""Seele · 语言与内驱力引擎（AstrBot 插件入口）

做三件事：
1. 把模型回复改写成聊天口气（四候选打分）
2. 按场景选说法（七种嘴 + 十六技法）
3. 六驱动推动她自己冒念头，可以憋着，也可以在允许时主动开口

边界：
- 不写死任何人格，全部读你自己配在 AstrBot 里的人格
- 不含语音合成
- 不含任何性相关内容
- 任何异常都降级：保留原始回复，不阻断对话
"""

from __future__ import annotations

import asyncio
import os
import re
import time

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

# 逐轮临时内容必须走 extra_user_content_parts，不能改写 system_prompt，
# 否则会破坏模型侧的上下文缓存命中率。
try:
    from astrbot.core.agent.message import TextPart
except Exception:  # noqa: BLE001
    TextPart = None  # 老版本降级

try:
    from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path
except Exception:  # noqa: BLE001
    get_astrbot_plugin_data_path = None

try:
    from .engine import drive as D
    from .engine import rewrite as R
    from .engine import store as ST
    from .engine import style as S
    from .engine import text as T
    from .engine import think as TH
except Exception:  # noqa: BLE001
    from engine import drive as D          # type: ignore
    from engine import rewrite as R        # type: ignore
    from engine import store as ST         # type: ignore
    from engine import style as S          # type: ignore
    from engine import text as T           # type: ignore
    from engine import think as TH         # type: ignore

DEFAULTS = {
    "enabled": True,
    "persona_mode": "auto",
    "persona_id": "",
    "tone_notes": "",
    "profanity_level": 2,
    "profanity_words": "",
    "profanity_insults": "",
    "rewrite_enabled": True,
    "rewrite_timeout": 14,
    "candidates": 4,
    "max_chars": 50,
    "split_enabled": True,
    "memory_enabled": True,
    "image_context_enabled": True,
    "drives_enabled": True,
    "tick_minutes": 15,
    "think_threshold": 0.5,
    "deep_enabled": True,
    "deep_per_day": 2,
    "deep_min_gap_hours": 8,
    "shallow_per_day": 10,
    "proactive_enabled": False,
    "speak_per_day": 3,
    "speak_min_gap_minutes": 90,
    "quiet_hours": "1,2,3,4,5,6,7",
    "max_unanswered": 2,
    "speak_threshold": 0.3,
    "dedup_days": 30,
    "dedup_similarity": 0.72,
    "backup_keep": 14,
}

BASE_REQUIREMENT = (
    "【怎么说话】你是在聊天软件上跟对方打字，不是回答问题。"
    "一条 15-35 字，最多三句，可以连发。"
    "想说什么就说什么，有情绪就发出来。"
    "说人话：句子要有主语，把话说完整，像跟人聊天。"
    "别写小说旁白——不搞三字并列，不用「我认」「忍了」「罢了」这种收束。"
    "不介绍自己，不背简历，不解释能力，不总结，不问「需要帮忙吗」。"
    "对方说难听的就怼回去，不许消解。"
    "要活泼：可以反问他、顺着他的话玩、夸张、损自己一句。"
    "别每次都只是否认和表明立场，那是最闷的。"
    "他在编设定或者讲段子，你就接着玩。"
    "遇到离谱场景，不许用现实逻辑去拆。"
    "不许假引用，要提就当场直接说出来。"
)


def _mark_temp(part):
    """把内容块标记为「仅本轮有效，不进历史」。

    不同版本方法名不一致（上游源码是 mark_as_temp，部分文档写作 make_as_temp），
    谁存在就调谁；都不存在时直接置内部标记，绝不抛错、也绝不回退去改 system_prompt。
    """
    for name in ("mark_as_temp", "make_as_temp"):
        fn = getattr(part, name, None)
        if callable(fn):
            try:
                return fn()
            except Exception:  # noqa: BLE001
                continue
    for attr in ("_no_save", "no_save"):
        try:
            setattr(part, attr, True)
        except Exception:  # noqa: BLE001
            pass
    return part


@register("astrbot_plugin_seele", "狗魔番茄酱",
          "语言表达 + 内驱力引擎：说人话、看场合、自己会想", "1.0.2",
          "https://github.com/dogod-dot/seele")
class Seele(Star):
    def __init__(self, context: Context, config: dict | None = None):
        super().__init__(context)
        self.context = context
        self.cfg = {**DEFAULTS, **(config or {})}
        self._dir = self._resolve_data_dir()
        self.store = ST.Store(os.path.join(self._dir, "seele.db"),
                              int(self._num("backup_keep", 14)))
        try:
            self.store.backup()
        except Exception:  # noqa: BLE001
            pass

        self.scorer = R.Scorer(self.cfg)
        self._last_chosen: dict = {}
        self._openers: dict = {}
        self._level: dict = {}
        self._last_image: dict = {}
        self._play_until: dict = {}
        self._persona_cache: dict = {}
        self._session = ""
        self._task = None
        self._api = None
        self._start_loop()
        logger.info("[seele] 已加载")

    # ------------------------------------------------ 数据目录
    PLUGIN_NAME = "astrbot_plugin_seele"

    def _resolve_data_dir(self) -> str:
        """插件数据放在 data/plugin_data/<插件名>，随 AstrBot 一起迁移和审计。"""
        if get_astrbot_plugin_data_path is not None:
            try:
                p = os.path.join(get_astrbot_plugin_data_path(), self.PLUGIN_NAME)
                os.makedirs(p, exist_ok=True)
                return p
            except Exception as exc:  # noqa: BLE001
                logger.warning("[seele] 取 plugin_data 目录失败，回退到插件目录: %s", exc)
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        os.makedirs(p, exist_ok=True)
        return p

    # ------------------------------------------------ 配置
    def _cfg(self, k, d=None):
        v = self.cfg.get(k, DEFAULTS.get(k, d))
        return d if v is None else v

    def _num(self, k, d=0):
        try:
            return float(self.cfg.get(k, DEFAULTS.get(k, d)))
        except Exception:  # noqa: BLE001
            return float(d)

    def _bool(self, k, d=False) -> bool:
        v = self.cfg.get(k, DEFAULTS.get(k, d))
        if isinstance(v, str):
            return v.strip().lower() in ("1", "true", "yes", "on")
        return bool(v)

    # ------------------------------------------------ 人格
    async def _persona(self, event=None) -> str:
        pm = getattr(self.context, "persona_manager", None)
        if pm is None:
            return ""
        pid = str(self._cfg("persona_id", "") or "").strip()
        mode = str(self._cfg("persona_mode", "auto") or "auto").lower()

        if mode == "custom" and pid:
            if pid in self._persona_cache:
                return self._persona_cache[pid]
            try:
                p = pm.get_persona_v3_by_id(pid)
                txt = getattr(p, "system_prompt", "") or ""
                self._persona_cache[pid] = txt
                return txt
            except Exception as exc:  # noqa: BLE001
                logger.debug("[seele] 取人格失败 %s: %s", pid, exc)
                return ""

        # auto：跟随当前会话
        umo = getattr(event, "unified_msg_origin", "") if event else self._session
        if not umo:
            return ""
        try:
            res = await pm.resolve_selected_persona(
                umo=umo, conversation_persona_id=None,
                platform_name=getattr(event, "get_platform_name", lambda: "")() or "",
            )
            p = res[1] if len(res) > 1 else None
            return getattr(p, "system_prompt", "") or "" if p else ""
        except Exception as exc:  # noqa: BLE001
            logger.debug("[seele] 解析人格失败: %s", exc)
            return ""

    # ------------------------------------------------ LLM
    async def _llm(self, prompt: str, system: str, umo: str = "") -> str:
        provider = None
        try:
            provider = self.context.get_using_provider(umo=umo or self._session)
        except Exception:  # noqa: BLE001
            try:
                provider = self.context.get_using_provider()
            except Exception:  # noqa: BLE001
                provider = None
        if provider is None:
            raise RuntimeError("拿不到 LLM provider")
        resp = await asyncio.wait_for(
            provider.text_chat(prompt=prompt, system_prompt=system, contexts=[]),
            timeout=self._num("rewrite_timeout", 14),
        )
        return (getattr(resp, "completion_text", "") or "").strip()

    # ------------------------------------------------ 强度
    def _intensity(self, text: str, scene: str) -> int:
        t = str(text or "")
        if any(k in t for k in ("别损我", "正常说", "别玩梗", "别骂了")):
            return 0
        if scene == "comfort":
            return 0
        base = int(self._num("profanity_level", 2))
        if any(k in t for k in ("上点强度", "嘴臭一点", "来对线", "骂我", "开骂",
                                "损我两句", "讨骂", "你说呀倒是", "试试骂",
                                "快骂", "骂呀", "得骂", "该骂", "骂两句")):
            return 3
        if any(k in t for k in ("我是不是", "肯定", "绝对", "稳了", "碾压", "闭眼")):
            return max(base, 2)
        if scene in ("fight", "meme"):
            return max(base, 2)
        if scene == "serious":
            return min(base, 1)
        return base

    # ------------------------------------------------ 钩子 1：生成前
    @filter.on_llm_request()
    async def inject(self, event: AstrMessageEvent, req) -> None:
        if not self._bool("enabled", True):
            return
        try:
            session = event.unified_msg_origin
            self._session = session
            user_text = getattr(event, "message_str", "") or ""

            extra = []
            notes = str(self._cfg("tone_notes", "") or "").strip()
            extra.append(notes if notes else BASE_REQUIREMENT)

            # 他发了图
            if self._bool("image_context_enabled", True):
                has_img = False
                try:
                    iu = getattr(req, "image_urls", None) or []
                    if isinstance(iu, list) and iu:
                        has_img = True
                except Exception:  # noqa: BLE001
                    pass
                if not has_img:
                    for m in (getattr(req, "contexts", None) or [])[-3:]:
                        c = m.get("content") if isinstance(m, dict) else None
                        if isinstance(c, list) and any(
                            isinstance(p, dict) and p.get("type") in ("image_url", "image")
                            for p in c
                        ):
                            has_img = True
                            break
                if has_img:
                    self._last_image[session] = time.time()
                    extra.append(R.IMAGE_DIRECTIVE.strip())
                    logger.info("[seele] 检测到图片，已注入看图指令")

            # 他在玩 / 编设定
            try:
                if S.is_playful(user_text):
                    self._play_until[session] = time.time() + 180
                if time.time() < self._play_until.get(session, 0):
                    extra.append(R.PLAY_DIRECTIVE.strip())
            except Exception:  # noqa: BLE001
                pass

            if extra:
                text = "\n".join(extra)[:1600]
                parts = getattr(req, "extra_user_content_parts", None)
                if TextPart is not None and isinstance(parts, list):
                    # 正路：逐轮临时内容块，不进历史、不动 system_prompt
                    parts.append(_mark_temp(TextPart(text=text)))
                else:
                    # 该版本不支持就本轮不注入。绝不改写 system_prompt，
                    # 那会让模型侧上下文缓存整段失效。
                    logger.debug("[seele] 该版本无 extra_user_content_parts，本轮跳过注入")
        except Exception as exc:  # noqa: BLE001
            logger.debug("[seele] 注入失败: %s", exc)

    # ------------------------------------------------ 钩子 2：回复后改写
    @filter.on_llm_response()
    async def rewrite(self, event: AstrMessageEvent, resp) -> None:
        if not self._bool("enabled", True) or not self._bool("rewrite_enabled", True):
            return
        session = event.unified_msg_origin
        try:
            user_text = getattr(event, "message_str", "") or ""
            scene = T.detect_scene(user_text)
            prefs = {}
            level = self._intensity(user_text, scene)
            self._level[session] = level

            original = (getattr(resp, "completion_text", "") or "").strip()
            if not original or len(original) > 800:
                return

            persona = await self._persona(event)
            mode = S.pick_mode(scene, level, user_text)
            n = int(self._num("candidates", 4))
            prompt, sys_hint = R.build_prompt(
                user_text=user_text, original=original, scene=scene, mode=mode,
                level=level, mode_block=S.prompt_block(mode, level, user_text),
                recent=self._last_chosen.get(session, ""), n_candidates=n,
            )
            raw = ""
            cands = []
            # 空响应常见成因：推理过程吃光了 max_tokens。重试一次就够
            for attempt in range(2):
                try:
                    raw = await self._llm(prompt, "你是中文口语改写器，" + sys_hint, session)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("[seele] 候选生成失败(%d/2): %s", attempt + 1, exc)
                    continue
                cands = R.parse_candidates(raw, limit=max(3, n))
                if cands:
                    break
                logger.info("[seele] 候选为空，重试(%d/2)", attempt + 1)
            if not cands:
                logger.info("[seele] 两次都没拿到候选，保留原回复")
                return

            image_recent = (time.time() - self._last_image.get(session, 0)) < 120
            chosen = R.pick_best(
                cands, self.scorer, level=level,
                openers=self._openers.setdefault(session, []),
                last_chosen=self._last_chosen.get(session, ""),
                image_recent=image_recent,
            ) or original

            # 严肃场景优先用干净的 A
            if scene == "serious" and cands:
                first = cands[0].strip()
                if first and not any(k in first for k in ("（", "【", "*")):
                    chosen = first

            chosen = T.strip_periods(chosen)
            if self._bool("split_enabled", True):
                chosen = T.split_for_send(chosen)
            if not chosen:
                return

            resp.completion_text = chosen
            self._last_chosen[session] = chosen
            ops = self._openers.setdefault(session, [])
            ops.append(chosen[:4])
            del ops[:-8]
        except Exception as exc:  # noqa: BLE001
            logger.warning("[seele] 改写异常，保留原回复: %s", exc)

    # ------------------------------------------------ 收到消息：记账
    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_message(self, event: AstrMessageEvent) -> None:
        if not self._bool("enabled", True) or not self._bool("drives_enabled", True):
            return
        try:
            session = event.unified_msg_origin
            self._session = session
            text = (getattr(event, "message_str", "") or "").strip()
            scope = session

            self.store.touch(scope, "last_talk_at")
            st = self.store.drives(scope)
            if any(w in text for w in ("滚", "闭嘴", "别烦", "不想理")):
                quality = "bad"
            elif len(text) >= 8:
                quality = "good"
            else:
                quality = "normal"
            self.store.save_drives(scope, D.satisfy(st, quality))
            self._remember(text)

            last = self.store.last_sent_thought(scope)
            if last and not self.store.has_outcome(last["id"]):
                delay = max(0.0, time.time() - float(last["delivered_at"] or time.time()))
                self.store.add_outcome(
                    scope, last["id"], engaged=(delay < 900 and len(text) >= 2),
                    ignored=(delay >= 1800), delay=delay, reply_len=len(text))
        except Exception as exc:  # noqa: BLE001
            logger.debug("[seele] on_message: %s", exc)

    # ------------------------------------------------ 后台：驱动 / 念头
    def _start_loop(self) -> None:
        if not self._bool("drives_enabled", True):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            logger.warning("[seele] 无事件循环，内驱力未启动，等 loaded 再试")
            return
        self._task = loop.create_task(self._loop())

    @filter.on_astrbot_loaded()
    async def _on_loaded(self):
        if self._bool("drives_enabled", True) and (self._task is None or self._task.done()):
            self._start_loop()

    async def _loop(self) -> None:
        await asyncio.sleep(25)
        while True:
            try:
                if self._bool("enabled", True) and self._bool("drives_enabled", True):
                    await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("[seele] tick 异常: %s", exc)
            await asyncio.sleep(max(60, int(self._num("tick_minutes", 15)) * 60))

    async def _tick(self) -> None:
        scope = self._session
        if not scope:
            return
        now = time.time()
        st = self.store.drives(scope)
        new = D.tick(st, now)
        self.store.save_drives(scope, new)
        self.store.touch(scope, "last_tick_at")
        st = {**st, **new}

        self.store.decay_stale(scope, 3.0)

        if not D.should_think(st, self._num("think_threshold", 0.5)):
            return

        persona = await self._persona()
        if not persona:
            logger.debug("[seele] 没有可用人格，跳过冒念头")
            return

        drive, pressure = D.top_drive(st)
        seeds = TH.pick_seeds(self._user_lines(), self._world_lines())

        got = None
        try:
            want_deep = (
                self._bool("deep_enabled", True)
                and D.should_deep(st)
                and self.store.count_today(scope, "deep") < int(self._num("deep_per_day", 2))
            )
            if want_deep:
                got = await TH.deep_roam(lambda p, s: self._llm(p, s, scope),
                                         persona, st, drive, pressure, seeds)
                if got is None:
                    logger.info("[seele] 深念头没撞出来: %s", TH.LAST_REASON)
                    return
            elif self.store.count_today(scope, "shallow") < int(self._num("shallow_per_day", 10)):
                got = await TH.gen_shallow(lambda p, s: self._llm(p, s, scope),
                                           persona, st, drive, pressure, seeds,
                                           int(self._num("max_chars", 50)))
        except TH.GenError as exc:
            logger.info("[seele] 生成被丢弃: %s", exc)
            return
        except Exception as exc:  # noqa: BLE001
            logger.warning("[seele] 生成异常: %s", exc)
            return
        if not got:
            return

        history = self.store.recent_surfaces(scope, int(self._num("dedup_days", 30)))
        try:
            got["surface"] = T.check_reply(
                got["surface"], history=history,
                dedup_similarity=self._num("dedup_similarity", 0.72),
                max_chars=int(self._num("max_chars", 50)) + 20)
        except T.Reject as exc:
            logger.info("[seele] 守门拦下: %s", exc)
            return

        tid = self.store.add_thought(scope, got)
        logger.info("[seele] 新念头 #%s depth=%s surface=%s",
                    tid, got["depth"], got["surface"])

        plan = self._decide(scope, st, tid)
        try:
            self.store.set_score(tid, plan.get("score", 0.0))
            if plan["action"] == "speak":
                await self._speak(tid, got["surface"])
            else:
                self.store.set_status(tid, "hold", outcome=plan.get("reason", "")[:40])
        except ST.StateError as exc:
            logger.warning("[seele] 状态机拒绝: %s", exc)

    def _decide(self, scope: str, st: dict, tid: int) -> dict:
        now = time.time()
        hour = time.localtime(now).tm_hour
        pending = [t for t in self.store.recent(scope, limit=10)
                   if t["status"] in ("candidate", "hold")]
        if not pending:
            return {"action": "none", "score": 0.0, "reason": ""}
        if not self._bool("proactive_enabled", False):
            p = D.pressure(st)
            sc = R.score_thought(drive_pressure=max(p.values()) if p else 0.4,
                                 value=0.55, freshness=0.6,
                                 interrupt_cost=1.0)
            return {"action": "hold", "score": sc, "reason": "主动发言未开启"}

        best = None
        for t in pending:
            p = D.pressure(st)
            dp = float(p.get(t["drive"], 0.0)) or 0.4
            cost = R.interrupt_cost(
                now=now, last_talk_at=float(st.get("last_talk_at") or 0), hour=hour,
                unanswered_streak=self.store.unanswered_streak(scope),
                sent_today=self.store.count_today(scope, "speak"))
            sc = R.score_thought(drive_pressure=dp, value=float(t["value"]),
                                 freshness=float(t["freshness"]), cost=cost,
                                 attempts=int(t["attempts"]),
                                 depth_bonus=0.12 if t["depth"] == "deep" else 0.0)
            if best is None or sc > best[0]:
                best = (sc, t)
        score, thought = best

        ok, why = R.can_speak(
            now=now, sent_today=self.store.count_today(scope, "speak"),
            speak_per_day=int(self._num("speak_per_day", 3)),
            last_sent_at=self.store.last_sent_at(scope),
            min_gap_minutes=int(self._num("speak_min_gap_minutes", 90)),
            unanswered=self.store.unanswered_streak(scope),
            max_unanswered=int(self._num("max_unanswered", 2)),
            hour=hour, quiet=str(self._cfg("quiet_hours", "")),
            score=score, threshold=self._num("speak_threshold", 0.3))
        return {"action": "speak" if ok else "hold", "score": score,
                "reason": why, "tid": thought["id"]}

    # ------------------------------------------------ 发送
    async def _api_client(self):
        if self._api is not None:
            return self._api
        try:
            platform = self.context.get_platform("aiocqhttp")
            api = getattr(platform, "get_client", lambda: None)()
            if api is not None and hasattr(api, "call_action"):
                self._api = api
                return api
        except Exception:  # noqa: BLE001
            pass
        return None

    async def _speak(self, tid: int, text: str) -> None:
        scope = self._session
        api = await self._api_client()
        if api is None:
            self.store.log_send(scope, tid, text, False, "无可用客户端")
            self.store.set_status(tid, "hold", outcome="发不出去")
            return
        m = re.search(r"(\d{5,12})$", scope or "")
        try:
            if m and "FriendMessage" in scope:
                await api.call_action("send_private_msg", user_id=int(m.group(1)),
                                      message=text)
            elif m:
                await api.call_action("send_group_msg", group_id=int(m.group(1)),
                                      message=text)
            else:
                raise RuntimeError("无法解析会话 id")
        except Exception as exc:  # noqa: BLE001
            logger.warning("[seele] 发送失败: %s", exc)
            self.store.log_send(scope, tid, text, False, str(exc))
            self.store.set_status(tid, "hold", outcome="发送失败")
            return
        self.store.log_send(scope, tid, text, True, "")
        self.store.set_status(tid, "queued")
        self.store.set_status(tid, "sent")
        self.store.set_status(tid, "done", outcome="delivered")
        logger.info("[seele] 主动发出: %s", text)

    # ------------------------------------------------ 素材
    def _user_lines(self) -> list:
        if not self._bool("memory_enabled", True):
            return []
        try:
            p = os.path.join(self._dir, "user_lines.txt")
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    return [x.strip() for x in f if x.strip()][-200:]
        except Exception:  # noqa: BLE001
            pass
        return []

    def _world_lines(self) -> list:
        try:
            p = os.path.join(self._dir, "world_lines.txt")
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    return [x.strip() for x in f if x.strip()][-50:]
        except Exception:  # noqa: BLE001
            pass
        return []

    def _remember(self, text: str) -> None:
        if not text or len(text) < 6:
            return
        try:
            p = os.path.join(self._dir, "user_lines.txt")
            lines = self._user_lines()
            lines.append(text[:80])
            with open(p, "w", encoding="utf-8") as f:
                f.write("\n".join(lines[-300:]))
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------ 指令
    @filter.command("seele")
    async def cmd_status(self, event: AstrMessageEvent):
        """seele：看引擎状态"""
        scope = self._session or event.unified_msg_origin
        st = self.store.drives(scope)
        p = D.pressure(st)
        name, val = D.top_drive(st)
        yield event.plain_result(
            "Seele 状态\n"
            "改写：" + ("开" if self._bool("rewrite_enabled", True) else "关")
            + "｜内驱力：" + ("开" if self._bool("drives_enabled", True) else "关")
            + "｜主动发言：" + ("开" if self._bool("proactive_enabled", False) else "关")
            + "\n驱动：好奇 " + format(st["curiosity"], ".2f")
            + " 社交 " + format(st["social"], ".2f")
            + " 表达 " + format(st["expression"], ".2f")
            + " 玩心 " + format(st["play"], ".2f")
            + " 成就 " + format(st["achievement"], ".2f")
            + " 困倦 " + format(st["sleepy"], ".2f")
            + "\n最高驱动：" + name + " " + format(val, ".2f")
            + "｜抑制系数 " + str(p.get("_damp"))
            + "\n今天：浅念头 " + str(self.store.count_today(scope, "shallow"))
            + " 深念头 " + str(self.store.count_today(scope, "deep"))
            + " 开口 " + str(self.store.count_today(scope, "speak"))
        )

    @filter.command("想法")
    async def cmd_thoughts(self, event: AstrMessageEvent):
        """想法：看她最近攒了哪些念头"""
        scope = self._session or event.unified_msg_origin
        rows = self.store.recent(scope, limit=6)
        if not rows:
            yield event.plain_result("还没攒下念头。")
            return
        lines = []
        for r in rows:
            tag = "深" if r["depth"] == "deep" else "浅"
            lines.append("#" + str(r["id"]) + " [" + tag + "/" + r["status"] + "] "
                         + (r["surface"] or "")[:32])
        yield event.plain_result("最近的念头：\n" + "\n".join(lines))

    @filter.command("冒一个")
    async def cmd_force(self, event: AstrMessageEvent):
        """冒一个：立刻让她想一个念头给你看（不发出去）"""
        scope = self._session or event.unified_msg_origin
        persona = await self._persona(event)
        if not persona:
            yield event.plain_result("读不到人格，先在 AstrBot 里配一个。")
            return
        st = self.store.drives(scope)
        drive, pressure = D.top_drive(st)
        seeds = TH.pick_seeds(self._user_lines(), self._world_lines())
        try:
            got = await TH.gen_shallow(lambda p, s: self._llm(p, s, scope),
                                       persona, st, drive, max(pressure, 0.8), seeds,
                                       int(self._num("max_chars", 50)))
        except TH.GenError as exc:
            yield event.plain_result("这次没想出来：" + str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            yield event.plain_result("出错了：" + str(exc))
            return
        if not got:
            yield event.plain_result("这会儿真没什么好说的。")
            return
        history = self.store.recent_surfaces(scope, int(self._num("dedup_days", 30)))
        try:
            got["surface"] = T.check_reply(got["surface"], history=history,
                                           max_chars=int(self._num("max_chars", 50)) + 20)
        except T.Reject as exc:
            yield event.plain_result("想到一句但被自己拦了：" + str(exc))
            return
        tid = self.store.add_thought(scope, got)
        self.store.set_status(tid, "hold", outcome="手动测试")
        yield event.plain_result("念头#" + str(tid) + "｜起因：" + (got.get("seed_a") or "")[:26])
        yield event.plain_result("想的是：" + got["thought"])
        yield event.plain_result("准备说：" + got["surface"])

    async def terminate(self):
        if self._task:
            self._task.cancel()
        logger.info("[seele] 已停止")

