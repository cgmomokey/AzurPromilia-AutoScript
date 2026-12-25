# -*- coding: utf-8 -*-
"""map_home.py —— 内置地图内核的唯一路径入口（老板铁律，见 REQUIREMENTS.md 〇I）。

★ 铁律（2026-12-08 老板多次强调，最高优先级）：
    MAP（APbetterMap）的**源码与全部数据已经拷进助手本体**，位置就是本文件旁边的
    ``fly_sweep/mapcore/``。所有地图相关功能一律读这里：

        mapcore/
            bsm/            ← APbetterMap 的纯逻辑 Python 包（mapdata/explore/poi/render/...）
            assets/         ← game_boundary.json 等资源
            data/           ← user.json / lan.json（历史配置，只读兼容）
            maps/           ← poi/ tiles/ cache/（含各区域底图 png），263MB
            config.json

★ 三条禁止（违反即为回归 BUG）：
    1. 禁止读取 ``J:\\GAL\\APbetterMap-*``、``J:\\GAL\\APbetterMap-src`` 等**机理目录**；
       一切走本模块的 MAP_CORE / MAP_MAPS / MAP_POI / MAP_CACHE / MAP_ASSETS。
    2. 禁止启动 APbetterMap.exe / app.py / 任何第二进程；禁止开第二个窗口。
    3. 禁止访问 http://127.0.0.1:8765 及其 /api/*（state/explore/sweep/pois...）。
       需要坐标走 ``locate_source.read_local()``；需要覆盖层/POI 走进程内
       ``bsm.store`` / ``bsm.explore`` / ``bsm.poi`` 直读。

用法：
    import map_home
    map_home.ensure_path()               # 把 mapcore 放进 sys.path，之后 import bsm.*
    import bsm.mapdata as md
    png = map_home.MAP_CACHE / "fls_z7_d2.png"
    bad = map_home.audit()               # 缺失清单，空 = 内置完整
"""

from __future__ import annotations

import os
import sys

FLY_DIR = os.path.dirname(os.path.abspath(__file__))

# 内置内核根：与 fly_sweep 同级下的 mapcore
MAP_CORE = os.path.join(FLY_DIR, "mapcore")
MAP_BSM_DIR = os.path.join(MAP_CORE, "bsm")
MAP_ASSETS = os.path.join(MAP_CORE, "assets")
MAP_DATA = os.path.join(MAP_CORE, "data")
MAP_MAPS = os.path.join(MAP_CORE, "maps")
MAP_POI = os.path.join(MAP_MAPS, "poi")
MAP_CACHE = os.path.join(MAP_MAPS, "cache")
MAP_TILES = os.path.join(MAP_MAPS, "tiles")
MAP_NATIVE = os.path.join(MAP_MAPS, "native")
MAP_LOGS = os.path.join(MAP_CORE, "logs")
MAP_BOUNDARY = os.path.join(MAP_ASSETS, "game_boundary.json")
MAP_CONFIG = os.path.join(MAP_CORE, "config.json")
MAP_USER = os.path.join(MAP_DATA, "user.json")

# 外部机理目录（**只用于报错提示，绝不再当数据源**）
LEGACY_ROOTS = (
    r"J:\GAL\APbetterMap-src",
    r"J:\GAL\APbetterMap-v1.7.9-蓝色星源扫图\APbetterMap",
    r"J:\GAL\APbetterMap-v1.7.3-蓝色星源扫图\APbetterMap",
)

_PATH_READY = [False]
_SHIM_READY = [False]


def _install_runtime_shims():
    """内置内核的运行期垫片（★ 2026-12-08）。

    ``mapcore/bsm`` 是按 Python 3.12+ 写的，用了 ``itertools.batched``。
    助手主链/UI 实际跑在 3.8~3.11 的解释器上，这里就地补一个等价实现，
    这样"内置"才真正不依赖外部某个特定 venv —— 不再需要借用 AP betterMap 的环境。
    """
    if _SHIM_READY[0]:
        return
    import itertools
    if not hasattr(itertools, "batched"):
        def batched(iterable, n):
            """itertools.batched 的等价实现（Python < 3.12）。"""
            if n < 1:
                raise ValueError("n must be at least one")
            it = iter(iterable)
            while True:
                chunk = tuple(itertools.islice(it, n))
                if not chunk:
                    return
                yield chunk
        itertools.batched = batched
    _SHIM_READY[0] = True


def ensure_path():
    """把内置内核放进 sys.path（并装好运行期垫片），之后 ``import bsm.*`` 走内置包。"""
    _install_runtime_shims()
    if _PATH_READY[0]:
        return MAP_CORE
    if MAP_CORE not in sys.path:
        sys.path.insert(0, MAP_CORE)
    # 把手抖塞进去的机理路径全部踢掉，保证 import 只能命中内置包
    sys.path[:] = [p for p in sys.path if not _is_legacy(p)]
    _PATH_READY[0] = True
    return MAP_CORE


def _is_legacy(p):
    try:
        pl = os.path.normcase(os.path.abspath(p))
    except Exception:
        return False
    for r in LEGACY_ROOTS:
        if pl == os.path.normcase(os.path.abspath(r)):
            return True
    return False


def audit():
    """自检：返回缺失项清单（空列表 = 内置完整）。启动时打一行日志用。"""
    need = [
        ("bsm 包", os.path.join(MAP_BSM_DIR, "__init__.py")),
        ("mapdata", os.path.join(MAP_BSM_DIR, "mapdata.py")),
        ("store", os.path.join(MAP_BSM_DIR, "store.py")),
        ("explore", os.path.join(MAP_BSM_DIR, "explore.py")),
        ("poi", os.path.join(MAP_BSM_DIR, "poi.py")),
        ("边界资源", MAP_BOUNDARY),
        ("POI 目录", MAP_POI),
        ("底图缓存", MAP_CACHE),
        ("切片目录", MAP_TILES),
    ]
    return [name for name, p in need if not os.path.exists(p)]


def region_basemap(region, zoom_tag="z7_d2"):
    """区域底图路径（内置）。不存在返回 None，不再回退机理目录。"""
    p = os.path.join(MAP_CACHE, "%s_%s.png" % (region, zoom_tag))
    return p if os.path.exists(p) else None


def describe():
    miss = audit()
    head = "内置地图内核：%s%s" % (MAP_CORE, "" if not miss else "（缺失：%s）" % "、".join(miss))
    return head


# ★ 导入即就绪：任何模块只要 ``import map_home``，内置内核路径与运行期垫片就都装好了，
#   调用方不需要再记得手写 ensure_path()（历史上漏写就会误 import 到外部队列目录）。
ensure_path()


if __name__ == "__main__":
    print(describe())
    for k in ("MAP_CORE", "MAP_ASSETS", "MAP_DATA", "MAP_MAPS", "MAP_POI", "MAP_CACHE", "MAP_TILES"):
        print("%-12s %s" % (k, globals()[k]))
    print("POI 文件：", len(os.listdir(MAP_POI)) if os.path.isdir(MAP_POI) else 0)
    print("cache 文件：", len(os.listdir(MAP_CACHE)) if os.path.isdir(MAP_CACHE) else 0)
