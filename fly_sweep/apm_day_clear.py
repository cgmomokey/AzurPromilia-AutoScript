# -*- coding: utf-8 -*-
"""APbetterMap 每日 04:00 进度清零（助手内嵌地图后由助手自己清，不杀 AP、不删文件）

老板第 5 步要求：每天 4 点后智能清除。

为什么不是老的 X06 做法：X06 是「停 APbetterMap -> 删 data/explored/*.png -> 起 APbetterMap」。
它已经作废，原因是：
  * 现在黄层根本不存 png 了，存在 data/user.json 的 explore_day / explored（zlib+base64 字符串）；
  * 助手内嵌地图（embed_map.py）后不再起 APbetterMap 第二进程，没人持有内存副本，
    不需要停进程再起；
  * 停 AP 会打断挂机，代价远大于收益。

清什么（两类都清，只清一类等于没清）：
  (a) 黄层 / 扫描覆盖：UserStore.ensure_explore_day(今天) —— AP 自己的跨日接口，
      day 变了就把 explored 全清、所有 ExploreGrid 重置；
  (b) 刷奇波记录：sweep.catches 清空，sweep.day 换新日。

安全闸：
  * APbetterMap.exe 正在运行时一律不动 —— 它有内存副本，清了会被写回，等于没清；
  * 动之前先把 user.json 备份成 data\\user.json.bak_YYYYmmdd_HHMMSS；
  * 只在扫图日真的变了（或 --force）时才写，其余情况一律跳过。

用法（用助手自带 Python 即可，bsm 已内置在 fly_sweep/mapcore）：
    python apm_day_clear.py                  # 跨日了才清
    python apm_day_clear.py status           # 只看现状
    python apm_day_clear.py clear --dry      # 只报告要清什么，不写
    python apm_day_clear.py clear --force    # 强制清（会丢当天扫描进度，慎用）
    python apm_day_clear.py clear --file X   # 指定别的 user.json（测试用）

退出码: 0 已清 / 3 跳过（同一天或 AP 在跑） / 1 失败
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys

DAY_CUT_HOUR = 4          # 扫图日分界，与 bsm.store / sparkle_state.py 一致
# ★ 2026-12-08 内置化（老板铁律）：存档根目录恒为助手自带 fly_sweep/mapcore，
#   不再读外部 J:\GAL\APbetterMap-src。
import map_home
AP_ROOT = map_home.MAP_CORE
AP_USER = os.path.join(AP_ROOT, "data", "user.json")
# ★ 2026-12-08 内置化（老板铁律）：存档就在本机 mapcore，没有"外部 AP 进程持有内存副本"
#   这个问题，所以不再检查 APbetterMap 进程。PROC_NAME 仅保留给历史排查脚本引用。
PROC_NAME = "APbetterMap.exe"

if AP_ROOT not in sys.path:
    sys.path.insert(0, AP_ROOT)


def game_day(now=None):
    """扫图日：时刻往前推 4 小时取日期（每天 04:00 翻篇）。"""
    now = now or datetime.datetime.now()
    return (now - datetime.timedelta(hours=DAY_CUT_HOUR)).strftime("%Y-%m-%d")


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def ap_running():
    """★ 2026-12-08 内置化：恒 False。地图内核跑在助手本进程里，不存在「外部地图进程持有内存副本」这回事；保留函数名只为历史脚本/回滚兼容。"""
    return False


def _ap_running_legacy():
    """（留档，不调用）原实现：查 tasklist 里有没有 APbetterMap.exe。"""
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq " + PROC_NAME, "/NH"],
                             capture_output=True, timeout=8, creationflags=0x08000000)
        text = (out.stdout or b"").decode("mbcs", "replace")
        return PROC_NAME.lower() in text.lower()
    except Exception:
        return False


def status(path=None):
    """当前进度快照，给 status 子命令和日志用。"""
    p = path or AP_USER
    d = _read_json(p) or {}
    explored = d.get("explored") or {}
    sweep = d.get("sweep") or {}
    return {
        "file": p,
        "exists": os.path.isfile(p),
        "running": False,      # ★ 内置化：不再把"外部 AP 是否在跑"当门槛
        "explore_day": d.get("explore_day") or "",
        "explored_regions": sorted(explored.keys()),
        "sweep_day": sweep.get("day") or "",
        "catches": len(sweep.get("catches") or []),
        "today": game_day(),
    }


def _backup(path):
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = "%s.bak_%s" % (path, stamp)
    shutil.copyfile(path, dst)
    return dst


def clear(force=False, dry=False, path=None):
    """跨日（或 force）时清零黄层与刷奇波记录。返回 (code, msg)。"""
    p = path or AP_USER
    st = status(p)
    if not st["exists"]:
        return 1, "找不到存档 %s" % p
    if st["running"]:      # 内置化后恒 False，保留分支仅为兼容旧逻辑
        return 3, "内置地图内核正被占用，跳过本次日清，下个 tick 再试"
    same_day = (st["explore_day"] == st["today"]
                and st["sweep_day"] == st["today"]
                and st["catches"] == 0)
    if same_day and not force:
        return 3, "已经是新的一天且没有残留（explore_day=%s, catches=0），无需清理" % st["today"]
    plan = ("将清：黄层 %s -> %s（区域 %s 全清）、刷奇波 %d 条"
            % (st["explore_day"] or "(空)", st["today"], st["explored_regions"] or "无", st["catches"]))
    if dry:
        return 0, "[dry] " + plan
    bak = _backup(p)
    try:
        from bsm import store as ap_store
        st_obj = ap_store.UserStore(p)
        rolled = st_obj.ensure_explore_day(st["today"])
        st_obj.data["sweep"]["catches"] = []
        st_obj.data["sweep"]["day"] = st["today"]
        st_obj.save()
    except Exception as exc:
        return 1, "清理失败 %s: %s（原档已备份 %s）" % (type(exc).__name__, exc, os.path.basename(bak))
    after = status(p)
    return 0, ("%s；ensure_explore_day=%s；备份 %s；清后 explore_day=%s catches=%d explored=%s"
               % (plan, "跨日已清" if rolled else "AP 认为同一天已清",
                  os.path.basename(bak), after["explore_day"], after["catches"],
                  after["explored_regions"] or "无"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="内置地图内核 每日 04:00 进度清零")
    ap.add_argument("cmd", nargs="?", default="clear", choices=["clear", "status"])
    ap.add_argument("--force", action="store_true", help="无视同一天，强制清（会丢当天进度）")
    ap.add_argument("--dry", action="store_true", help="只报告，不写文件")
    ap.add_argument("--file", default=None, help="指定 user.json（默认 AP 的 data/user.json）")
    ns = ap.parse_args(argv)
    if ns.cmd == "status":
        st = status(ns.file)
        print("存档: %s（存在=%s）" % (st["file"], st["exists"]))
        print("扫图日: explore_day=%s | sweep.day=%s | 今天=%s"
              % (st["explore_day"] or "(空)", st["sweep_day"] or "(空)", st["today"]))
        print("黄层区域: %s | 刷奇波记录: %d 条 | 外部地图进程: %s（内置化恒 False）"
              % (st["explored_regions"] or "无", st["catches"], st["running"]))
        return 0
    code, msg = clear(force=ns.force, dry=ns.dry, path=ns.file)
    print(msg)
    return code


if __name__ == "__main__":
    sys.exit(main())
