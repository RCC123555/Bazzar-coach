# -*- coding: utf-8 -*-
"""等待游戏启动，跟踪 BepInEx 日志里的 BazaarCoach 行与探针文件。"""
import os, time, subprocess, sys, glob, io
GAME = r"D:\steam\steamapps\common\The Bazaar"
LOG = os.path.join(GAME, "BepInEx", "LogOutput.log")
PROBE_DIR = os.path.join(GAME, "BazaarCoach")
def running():
    try:
        out = subprocess.check_output(["tasklist"], stderr=subprocess.DEVNULL).decode("gbk", "ignore")
        return "TheBazaar" in out
    except Exception:
        return False
def main(timeout=1200):
    t0 = time.time(); pos = 0; started = False; saw_plugin = False; probes = set()
    print("[watch] 等待游戏启动...", flush=True)
    while time.time() - t0 < timeout:
        r = running()
        if r and not started:
            started = True
            print("[watch] 游戏进程出现 %s" % time.strftime("%H:%M:%S"), flush=True)
            try: pos = os.path.getsize(LOG)
            except OSError: pos = 0
        if started and os.path.exists(LOG):
            try:
                sz = os.path.getsize(LOG)
                if sz > pos:
                    with io.open(LOG, "r", encoding="utf-8", errors="ignore") as f:
                        f.seek(pos); chunk = f.read(); pos = f.tell()
                    for line in chunk.splitlines():
                        if "BazaarCoach" in line or "probe(" in line:
                            print("[log]", line[:400], flush=True)
                            if "loaded" in line: saw_plugin = True
            except OSError:
                pass
        for p in glob.glob(os.path.join(PROBE_DIR, "probe_*.txt")):
            if p not in probes:
                probes.add(p)
                print("[probe] %s (%d bytes)" % (p, os.path.getsize(p)), flush=True)
        if saw_plugin and probes:
            print("[watch] 插件已加载且探针已生成，退出监视。", flush=True); return 0
        time.sleep(2)
    print("[watch] 超时结束，started=%s saw_plugin=%s probes=%d" % (started, saw_plugin, len(probes)), flush=True)
    return 1
if __name__ == "__main__":
    sys.exit(main())
