# -*- coding: utf-8 -*-
"""F310 跨进程共享帧总线（一张图三进程共用）。

背景（老板 2026-12-17：「三合一」「一图三进程共用」）：
  抓帧三方——① `fly_sweep.py` 主扫图；② `助手界面.pyw` 的 UI 雷达；③ 同进程的闪光
  现场探测——各自对同一个 hwnd 调 PrintWindow。F278 只做了**进程内**最近帧共享
  （`wgrab._LAST_FRAME`），F301 只把并发从"撞车"改成"排队"，本质仍是各抓各的。

本模块补的是**跨进程**那一层：任何进程抓到一帧成功后 `publish()` 一次，其它进程
`read()` / `read_pair()` 就能直接拿到同一张图，不再调 PrintWindow、不进抓帧锁。

设计口径（与老板的既有红线对齐）：
  · 只做"搬运"，不碰任何判定门限。strict 链路（主循环 / 点击 / 传送 / 闪光判定）
    是否吃共享帧，由调用方决定；本模块不替调用方做决定。
  · 帧必须带 `seq`（单调帧号）+ `ts`（时间戳）+ `hwnd` + `pid`，超龄 / 窗口不符一律
    当"没有帧"，绝不把旧帧或别的窗口画面冒充实时帧。
  · 双槽交替写（cur / prev），`read_pair()` 能同时拿到"这一帧"和"上一帧"——
    sparkle 的差分采样（`dd` 字段）靠这个保住，不会因为共用同一帧把差分抹成 0。
  · 全程 no-throw：共享内存建不起来（权限 / 非 Windows / 名字冲突）时静默降级，
    调用方回到自己抓帧的老路径，绝不因为总线本身阻断抓帧。
  · 紧急开关：环境变量 `FLY_FRAME_BUS=0` → 整个总线停用（等价 F310 之前的行为），
    现场 A/B 与出事止损都不用改代码、不用回滚文件。

实现：Windows 命名共享内存（CreateFileMappingW / MapViewOfFile），不落盘、不产生
临时文件，进程崩溃后残留由 `ts` 老化自然判死（同时头里带 `pid` 供取证）。
"""
import ctypes
import os
import struct
import threading
import time

BUS_NAME = "Local\\fly_sweep_frame_bus_v1"

# 固定画布上限：客户区实测 1600x900 / 1280x720，取 1920x1080 留余量。
# 尺寸变化不需要重建映射，头里带实际 w/h 即可，避免"分辨率一变总线就得重开"。
MAX_W = 1920
MAX_H = 1080
SLOT_BYTES = MAX_W * MAX_H * 3
HDR_PAD = 256
MAP_BYTES = HDR_PAD + SLOT_BYTES * 2

MAGIC = b"FSBUS01\x00"

# 8s:magic  I:ver  I:maxw  I:maxh  Q:seq  d:ts  Q:hwnd  I:w  I:h  I:cur  I:prev
# I:pid  I:flags
_HDR = struct.Struct("<8sIIIQdQIIIIII")
VER = 1
PAGE_READWRITE = 0x04
FILE_MAP_ALL_ACCESS = 0x001F0003 if os.name == "nt" else 0
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

_k32 = None
_lock = threading.Lock()
_state = {"addr": None, "hmap": None, "ok": False, "err": "", "warned": False,
          "pub": 0, "read": 0, "pair": 0, "miss": 0}


def enabled():
    """总线是否启用（环境变量 FLY_FRAME_BUS=0 时关闭）。"""
    return os.environ.get("FLY_FRAME_BUS", "1") not in ("0", "false", "False", "off")


def _kern():
    global _k32
    if _k32 is None:
        k = ctypes.windll.kernel32
        k.CreateFileMappingW.restype = ctypes.c_void_p
        k.CreateFileMappingW.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                         ctypes.c_uint32, ctypes.c_uint32,
                                         ctypes.c_uint32, ctypes.c_wchar_p]
        k.MapViewOfFile.restype = ctypes.c_void_p
        k.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32,
                                    ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
        k.UnmapViewOfFile.restype = ctypes.c_int
        k.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        k.CloseHandle.restype = ctypes.c_int
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        _k32 = k
    return _k32


def _attach():
    """惰性建立/打开总线映射。失败只返回 None，不抛。"""
    if not enabled():
        return None
    with _lock:
        if _state["addr"]:
            return _state["addr"]
        try:
            k = _kern()
            size = MAP_BYTES
            h = k.CreateFileMappingW(INVALID_HANDLE_VALUE, None, PAGE_READWRITE,
                                     (size >> 32) & 0xFFFFFFFF, size & 0xFFFFFFFF,
                                     BUS_NAME)
            if not h:
                _state["err"] = "CreateFileMappingW 失败 err=%s" % ctypes.get_last_error()
                return None
            addr = k.MapViewOfFile(h, FILE_MAP_ALL_ACCESS, 0, 0, size)
            if not addr:
                _state["err"] = "MapViewOfFile 失败"
                try:
                    k.CloseHandle(h)
                except Exception:
                    pass
                return None
            _state["hmap"] = h
            _state["addr"] = int(addr)
            _state["ok"] = True
            return _state["addr"]
        except Exception as e:
            _state["err"] = "%s: %s" % (type(e).__name__, e)
            return None


def _hdr(addr):
    try:
        raw = ctypes.string_at(addr, _HDR.size)
        v = _HDR.unpack(raw)
        return {"magic": v[0], "ver": v[1], "maxw": v[2], "maxh": v[3],
                "seq": v[4], "ts": v[5], "hwnd": v[6], "w": v[7], "h": v[8],
                "cur": v[9], "prev": v[10], "pid": v[11], "flags": v[12]}
    except Exception:
        return None


def _write_hdr(addr, d):
    raw = _HDR.pack(MAGIC, VER, MAX_W, MAX_H, int(d["seq"]), float(d["ts"]),
                    int(d["hwnd"]), int(d["w"]), int(d["h"]), int(d["cur"]),
                    int(d["prev"]), int(d["pid"]), int(d.get("flags", 0)))
    ctypes.memmove(addr, raw, len(raw))


# ------------------------------------------------------------------ 写侧
def publish(frame, hwnd=0):
    """把一帧登记成"当前共享帧"。frame 为 BGR / BGRX 的 ndarray（H, W, C）。

    返回 True 表示已发布；False 表示总线不可用 / 尺寸越界 / 数据异常
    —— 调用方不需要处理返回值，抓帧成功与否不取决于总线。
    """
    if frame is None or not enabled():
        return False
    addr = _attach()
    if not addr:
        return False
    try:
        import numpy as np
        a = frame
        if getattr(a, "ndim", 0) != 3:
            return False
        h, w, c = int(a.shape[0]), int(a.shape[1]), int(a.shape[2])
        if w <= 0 or h <= 0 or c <= 0 or c > 4:
            return False
        if w > MAX_W or h > MAX_H:
            return False
        if not a.flags["C_CONTIGUOUS"]:
            a = np.ascontiguousarray(a)
        old = _hdr(addr) or {}
        seq = int(old.get("seq") or 0)
        cur_old = int(old.get("cur") or 0) if seq else 0
        new = 1 - cur_old
        prev = cur_old if seq else new
        off = HDR_PAD + new * SLOT_BYTES
        ctypes.memmove(addr + off, a.ctypes.data, w * h * c)
        _write_hdr(addr, {"seq": seq + 1, "ts": time.time(), "hwnd": int(hwnd or 0),
                          "w": w, "h": h, "cur": new, "prev": prev,
                          "pid": os.getpid(),
                          "flags": 1 if seq else 0})
        _state["pub"] = int(_state.get("pub", 0)) + 1
        return True
    except Exception as e:
        _state["err"] = "%s: %s" % (type(e).__name__, e)
        return False


# ------------------------------------------------------------------ 读侧
def _snap(hwnd, max_age):
    """读一次头并做旧帧/窗口校验；返回 (addr, hdr) 或 (None, None)。"""
    addr = _attach()
    if not addr:
        return None, None
    h = _hdr(addr)
    if not h or h.get("seq", 0) <= 0 or h.get("magic") != MAGIC:
        _state["miss"] = int(_state.get("miss", 0)) + 1
        return None, None
    try:
        age = time.time() - float(h["ts"])
    except Exception:
        return None, None
    if age < -1.0 or age > float(max_age):
        _state["miss"] = int(_state.get("miss", 0)) + 1
        return None, None
    if hwnd and int(h.get("hwnd") or 0) != int(hwnd):
        _state["miss"] = int(_state.get("miss", 0)) + 1
        return None, None
    return addr, h


def _copy_slot(addr, slot, w, h):
    import numpy as np
    n = int(w) * int(h) * 3
    off = HDR_PAD + int(slot) * SLOT_BYTES
    raw = ctypes.string_at(addr + off, n)
    return np.frombuffer(raw, dtype=np.uint8).reshape(int(h), int(w), 3).copy()


def read(hwnd=0, max_age=0.8):
    """取当前共享帧（BGR ndarray 副本）；无帧 / 超龄 / 窗口不符 → None。

    双检 seq 防撕裂：拷数据前后 seq 不一致说明写者正在覆盖，重试一次再放弃。
    """
    if not enabled():
        return None
    for _ in range(3):
        addr, h = _snap(hwnd, max_age)
        if not addr:
            return None
        try:
            arr = _copy_slot(addr, h["cur"], h["w"], h["h"])
        except Exception:
            return None
        h2 = _hdr(addr)
        if not h2 or h2.get("seq") == h.get("seq"):
            _state["read"] = int(_state.get("read", 0)) + 1
            return arr
    return None


def read_pair(hwnd=0, max_age=0.8):
    """取 (当前帧, 上一帧, 帧号)。上一帧不可用时为 (cur, None, seq)。

    闪光差分（`dd`）必须靠"上一帧快照"才算得出来：三进程共用同一帧后，
    若读者只拿 cur 自己和自己比，差分恒为 0 —— 这里把 prev 一并给出来堵这个洞。
    """
    if not enabled():
        return None, None, 0
    for _ in range(3):
        addr, h = _snap(hwnd, max_age)
        if not addr:
            return None, None, 0
        try:
            cur = _copy_slot(addr, h["cur"], h["w"], h["h"])
            prev = None
            if int(h.get("flags") or 0) & 1 and int(h.get("prev", 0)) != int(h.get("cur", 0)):
                prev = _copy_slot(addr, h["prev"], h["w"], h["h"])
        except Exception:
            return None, None, 0
        h2 = _hdr(addr)
        if not h2 or h2.get("seq") == h.get("seq"):
            _state["pair"] = int(_state.get("pair", 0)) + 1
            return cur, prev, int(h.get("seq") or 0)
    return None, None, 0


def age(hwnd=0):
    """当前共享帧的年龄（秒）；无帧 / 窗口不符 → None。供取证与状态栏用。"""
    addr, h = _snap(hwnd, 1e9)
    if not addr:
        return None
    try:
        return time.time() - float(h["ts"])
    except Exception:
        return None


def info():
    """总线状态快照（取证用，不抛异常）。"""
    out = {"enabled": enabled(), "ok": bool(_state.get("ok")),
           "name": BUS_NAME, "err": _state.get("err", ""),
           "pub": _state.get("pub", 0), "read": _state.get("read", 0),
           "pair": _state.get("pair", 0), "miss": _state.get("miss", 0)}
    addr = _state.get("addr")
    if addr:
        h = _hdr(addr)
        if h:
            out.update({"seq": h["seq"], "hwnd": h["hwnd"], "w": h["w"], "h": h["h"],
                        "writer_pid": h["pid"], "prev_valid": bool(h["flags"] & 1),
                        "age": (time.time() - h["ts"]) if h["ts"] else None})
    return out


def status_text():
    d = info()
    if not d["enabled"]:
        return "帧总线：已关闭（FLY_FRAME_BUS=0）"
    if not d["ok"]:
        return "帧总线：不可用 %s" % (d.get("err") or "")
    if not d.get("seq"):
        return "帧总线：就绪（还没有帧）"
    return ("帧总线：seq=%s %sx%s 帧龄=%.2fs 写者pid=%s 发布%s/读%s/配对%s/未命中%s"
            % (d["seq"], d.get("w"), d.get("h"), d.get("age") or 0.0,
               d.get("writer_pid"), d["pub"], d["read"], d["pair"], d["miss"]))


def reset():
    """清掉帧头（只清头，不动数据区）。测试与"切图/重开游戏"时用。"""
    addr = _attach()
    if not addr:
        return False
    try:
        _write_hdr(addr, {"seq": 0, "ts": 0.0, "hwnd": 0, "w": 0, "h": 0,
                          "cur": 0, "prev": 0, "pid": 0, "flags": 0})
        return True
    except Exception:
        return False


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "read":
        print(status_text())
        a = read(max_age=3600)
        print("read ->", None if a is None else a.shape)
        c, p, s = read_pair(max_age=3600)
        print("read_pair ->", None if c is None else c.shape,
              None if p is None else p.shape, "seq=", s)
    else:
        print(status_text())
