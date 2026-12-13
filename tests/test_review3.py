# -*- coding: utf-8 -*-
"""第三轮审核专项：数据目录绝不落插件目录。"""
import asyncio
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "_stub"))
sys.path.insert(0, ROOT)
import tempfile
os.environ.setdefault("FAKE_ROOT", os.path.join(tempfile.gettempdir(), "seele_fake_root"))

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


async def run():
    print("=" * 66)
    print("第三轮审核专项（数据目录无回退）")
    print("=" * 66)

    p = seele.Seele.__new__(seele.Seele)
    p.cfg = {**seele.DEFAULTS}
    path = p._resolve_data_dir()

    norm = os.path.normpath(path)
    plugin_dir = os.path.normpath(ROOT)

    ck("路径含 data/plugin_data",
       os.path.join("data", "plugin_data") in norm, norm)
    ck("目录名是插件名", norm.endswith("astrbot_plugin_seele"), norm)
    ck("不在插件源码目录下", not norm.startswith(plugin_dir), norm)
    ck("目录已创建", os.path.isdir(norm), norm)

    store = seele.ST.Store(os.path.join(norm, "seele.db"))
    tid = store.add_thought("s", {"thought": "t", "surface": "测试用的一句话"})
    ck("数据库写在 plugin_data 下",
       os.path.exists(os.path.join(norm, "seele.db")), norm)
    ck("念头能读写", store.get_thought(tid)["surface"] == "测试用的一句话")

    # 源码静态检查：不该再有「插件目录 + data」的写法
    src = io.open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
    ck("无 abspath(__file__) 拼 data 的回退",
       'os.path.dirname(os.path.abspath(__file__)), "data"' not in src)
    ck("_resolve_data_dir 内不含 __file__",
       "__file__" not in src.split("def _resolve_data_dir")[1].split("def ")[0])

    # 缺失 API 时必须显式报错，而不是偷偷写插件目录
    old = seele.get_astrbot_plugin_data_path
    seele.get_astrbot_plugin_data_path = None
    try:
        try:
            p._resolve_data_dir()
            ck("缺 API 时报错", False, "居然没报错")
        except RuntimeError:
            ck("缺 API 时报错（不偷偷回退）", True)
        except Exception as exc:  # noqa: BLE001
            ck("缺 API 时报错", False, type(exc).__name__)
    finally:
        seele.get_astrbot_plugin_data_path = old

    print()
    print("实际数据目录：" + norm)
    print()
    print("=" * 44)
    print(str(PASS) + "/" + str(PASS + FAIL) + " passed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
