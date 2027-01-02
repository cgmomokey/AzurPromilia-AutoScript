# -*- coding: utf-8 -*-
"""sparkle_samples 旧截图清理（F383）。

背景（2026-12-23 老板）：打开 `marks\\sparkle_samples` 发现垃圾截图堆了很久，最长十天前。
事实核实：项目里唯一的自动清理是 `temp_clean.py`，它**只清 fly_sweep\\temp\\ 下的图片**，
且注释写明「绝不进 marks/」，默认关闭（UI 里 auto_clean 默认 False、keep_days=3）。
所以 `marks\\sparkle_samples` **从来没有被任何策略清过**，既不是 3 天也不是 1 天。

本脚本口径（★ F384 2026-12-23 老板拍板后改写）：
  - 默认 **dry-run**，只打印会删多少、能回收多少 MB，不动任何文件；
  - 真删必须显式 `--apply`；
  - 默认 `--days 1`：**只保留当天**（04:00 起算的游戏日，与 embed_map/_game_day 同口径），
    之前的所有截图一律删；
  - 默认 **不保留** `tag=="judge"` 真样本（老板口径「全删除了，就保留当天的」）；
    `--keep-judge` 可临时恢复旧行为；
  - `--keep-days-in-index`：samples.jsonl 同步重写，剔除指向已删 png 的记录；
  - 只处理 SAMPLE_DIR 顶层、扩展名 .png/.jpg，不递归、不碰其它目录。
  - 每天 04:00 日切时由 sparkle_watch._roll_samples_clean() 自动 `--days 1 --apply` 跑一次，
    即「每天 4 点刷新地图的时候顺带把以前的截图删除」。

用法：
  python sparkle_samples_clean.py                 # 预演（默认只留当天）
  python sparkle_samples_clean.py --apply          # 真删：只留当天
  python sparkle_samples_clean.py --days 7 --apply # 临时放宽到 7 天
"""
import argparse
import io
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_DIR = os.path.join(HERE, "marks", "sparkle_samples")
INDEX = os.path.join(SAMPLE_DIR, "samples.jsonl")


def load_index():
    recs, bad = [], 0
    if not os.path.isfile(INDEX):
        return recs, bad
    with io.open(INDEX, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                recs.append(json.loads(line))
            except Exception:
                bad += 1
    return recs, bad


def game_day_start(now=None):
    """★ F384：扫图日起点（04:00 翻篇），与 embed_map._game_day / apm_day_clear 同口径。

    `--days 1` 时 cutoff 就是「今天 04:00」，即只保留当天；比 mtime-24h 更贴合老板
    「每天 4 点刷新地图的时候顺带删以前的截图」这句话。
    """
    now = time.time() if now is None else now
    lt = time.localtime(now - 4 * 3600)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 4, 0, 0, 0, 0, -1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=1.0,
                    help="保留最近 N 天（默认 1＝只留当天，04:00 起算的游戏日）")
    ap.add_argument("--apply", action="store_true", help="真删（默认只预演）")
    ap.add_argument("--keep-judge", dest="keep_judge", action="store_true", default=False,
                    help="保留 tag=judge 真样本（默认关：F384 起只留当天，不再特殊保留任何旧样本）")
    ap.add_argument("--no-keep-judge", dest="keep_judge", action="store_false")
    args = ap.parse_args()

    if not os.path.isdir(SAMPLE_DIR):
        print("目录不存在: %s" % SAMPLE_DIR)
        return 1
    recs, bad = load_index()
    # png -> 记录（含 tag），用于 judge 判定
    by_file = {}
    for r in recs:
        for k in ("crop", "zoom"):
            p = r.get(k)
            if p:
                by_file[os.path.normcase(os.path.abspath(p))] = r

    # ★ F384：cutoff 按「游戏日」算，不是简单 now-24h
    cutoff = game_day_start() - (args.days - 1.0) * 86400.0
    todo, keep_judge_n, keep_recent_n, other_n = [], 0, 0, 0
    freed = 0
    all_files = 0
    for name in os.listdir(SAMPLE_DIR):
        p = os.path.join(SAMPLE_DIR, name)
        if not os.path.isfile(p):
            continue
        if os.path.splitext(name)[1].lower() not in (".png", ".jpg", ".jpeg"):
            continue
        all_files += 1
        try:
            stt = os.stat(p)
        except OSError:
            continue
        r = by_file.get(os.path.normcase(os.path.abspath(p)))
        if args.keep_judge and r is not None and str(r.get("tag")) == "judge":
            keep_judge_n += 1
            continue
        if stt.st_mtime >= cutoff:
            keep_recent_n += 1
            continue
        todo.append(p)
        freed += stt.st_size

    print("目录: %s" % SAMPLE_DIR)
    print("图片总数 %d ｜ 索引记录 %d 条（坏行 %d）" % (all_files, len(recs), bad))
    print("保留：判据真样本 %d 张 ｜ 最近 %.1f 天内 %d 张" % (keep_judge_n, args.days, keep_recent_n))
    print("待删：%d 张，可回收 %.1f MB" % (len(todo), freed / 1048576.0))
    if todo:
        oldest = min(todo, key=lambda x: os.stat(x).st_mtime)
        print("最老待删: %s (%s)" % (oldest, time.strftime(
            "%Y-%m-%d %H:%M", time.localtime(os.stat(oldest).st_mtime))))
    if not args.apply:
        print("\n[预演] 未删除任何文件。确认后加 --apply 真删。")
        return 0
    if not todo:
        print("无需删除。")
        return 0

    gone = set(os.path.normcase(os.path.abspath(p)) for p in todo)
    n_del = 0
    for p in todo:
        try:
            os.remove(p)
            n_del += 1
        except OSError:
            pass
    print("已删除 %d 张，回收约 %.1f MB" % (n_del, freed / 1048576.0))

    # 同步重写索引：剔除 crop/zoom 已被删掉的记录
    kept, dropped = [], 0
    for r in recs:
        c = r.get("crop")
        z = r.get("zoom")
        ck = os.path.normcase(os.path.abspath(c)) if c else ""
        zk = os.path.normcase(os.path.abspath(z)) if z else ""
        alive = (not ck or ck not in gone) and (not zk or zk not in gone)
        if alive:
            kept.append(r)
        else:
            dropped += 1
    if dropped:
        bak = INDEX + ".bak_F383_" + time.strftime("%Y%m%d_%H%M%S")
        try:
            import shutil
            shutil.copyfile(INDEX, bak)
            tmp = INDEX + ".tmp_F383"
            with io.open(tmp, "w", encoding="utf-8") as f:
                for r in kept:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            os.replace(tmp, INDEX)
            print("索引已重写：保留 %d 条，剔除 %d 条（备份 %s）"
                  % (len(kept), dropped, os.path.basename(bak)))
        except OSError as e:
            print("索引重写失败（png 已删，索引仍含失效记录）: %r" % (e,))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
