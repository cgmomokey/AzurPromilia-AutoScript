# -*- coding: utf-8 -*-
"""temp_clean —— 扫图临时截图定期清理（F159，2026-12-09 老板要求）。

背景：飞行扫图持续抓帧用于视觉定位/碰撞判据/失锁兜底，截图落在 fly_sweep/temp。
实测 2026-12-09 统计：temp 已达 ~5.0GB / 12000 个文件，且这块没有任何定期删除逻辑。
老板问题 5：「一直截屏监控会不会耗费很大存储空间，有定期删除的功能吗？」

策略（F444 2026-12-25 老板：「这种数据保留一天就够」「运行1年还得了」）：
  * 递归清 <fly_sweep>/temp 下**及其所有子目录**的图片（.png/.jpg/.jpeg）——
    旧版只看 temp 根目录，子目录 tpchk/fade/boss_warn*/nofly_shot/ladder 等
    实测攒了 ~2.1GB 一张没清过，这是「图片量太大」的主因；
  * 按 mtime 保留最近 keep_days 天；keep_days<=0 表示不清理；
    源码版默认 3 天（留给数据测试），公开版默认 1 天；
  * 白名单只保留最新一份：now_frame*.png、aa_失锁兜底_end*、*mosaic*；
  * 跳过以 "_" 开头的目录（_bak_*/_stage 人工备份）与 __pycache__ / backup_index；
  * 绝不进 marks/（闪光命中证据）、records/、logs/、output/、data/、mapcore/、cov/、maps/；
  * 默认 dry_run=True，只统计不删；UI 勾选「自动清理旧截图」或在命令行显式给天数
    （视为老板授权）才真删。

用法：
    python temp_clean.py --days 3            # 预览
    python temp_clean.py --days 3 --apply    # 真删
"""

import argparse
import fnmatch
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TEMP_DIR = os.path.join(HERE, "temp")

KEEP_NAME_PATTERNS = ("now_frame*.png", "*mosaic*", "aa_失锁兜底_end*")
EXT_OK = (".png", ".jpg", ".jpeg")
# F444：递归清理时跳过的目录——以 "_" 开头的是人工备份（_bak_*、_stage），
# 以及 __pycache__ / backup_index 这类非图片缓存。
SKIP_DIR_PREFIX = ("_",)
SKIP_DIR_NAMES = ("__pycache__", "backup_index")


def scan(days=3.0, temp_dir=None):
    """返回 (hit_list, total_files, total_bytes)；hit_list 元素 (path, size, mtime)。

    F444：改为**递归**扫描 temp 下所有子目录（旧版 os.listdir 只看一层，
    子目录里的旧图永远清不掉）。跳过目录见 SKIP_DIR_PREFIX / SKIP_DIR_NAMES。
    """
    root = temp_dir or TEMP_DIR
    if not os.path.isdir(root):
        return [], 0, 0
    cut = time.time() - max(0.0, float(days)) * 86400.0
    hits = []
    n_all = 0
    b_all = 0
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs
                   if not d.startswith(SKIP_DIR_PREFIX) and d not in SKIP_DIR_NAMES]
        for name in files:
            p = os.path.join(cur, name)
            n_all += 1
            try:
                st = os.stat(p)
            except Exception:
                continue
            b_all += st.st_size
            if os.path.splitext(name)[1].lower() not in EXT_OK:
                continue
            if any(fnmatch.fnmatch(name.lower(), pat.lower()) for pat in KEEP_NAME_PATTERNS):
                continue
            if st.st_mtime >= cut:
                continue
            hits.append((p, st.st_size, st.st_mtime))
    return hits, n_all, b_all


def clean(days=3.0, apply=False, temp_dir=None, log=None):
    """按保留天数清理 temp 图。返回 dict(days, apply, files, bytes, total_files, total_bytes, errors)。"""
    hits, n_all, b_all = scan(days, temp_dir)
    nbytes = sum(h[1] for h in hits)
    out = dict(days=days, apply=bool(apply), files=len(hits), bytes=nbytes,
               total_files=n_all, total_bytes=b_all, errors=0)
    say = log or (lambda m: print(m))
    say("   🧹 截图清理：temp 共 %d 个文件 / %.1f MB；超过 %.1f 天的图 %d 个 / %.1f MB"
        % (n_all, b_all / 1048576.0, days, len(hits), nbytes / 1048576.0))
    if not apply:
        say("   🧹 预览模式（未删除）。需要真删请加 --apply，或在界面勾选「自动清理旧截图」")
        return out
    for p, _s, _m in hits:
        try:
            os.remove(p)
        except Exception:
            out["errors"] += 1
    say("   🧹 已删除 %d 个旧截图（%.1f MB），失败 %d 个；temp 剩余 %d 个文件"
        % (len(hits) - out["errors"], nbytes / 1048576.0, out["errors"], n_all - len(hits) + out["errors"]))
    return out


def main():
    ap = argparse.ArgumentParser(description="清理 fly_sweep/temp 旧截图")
    ap.add_argument("--days", type=float, default=3.0)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    clean(days=a.days, apply=a.apply)


if __name__ == "__main__":
    main()
