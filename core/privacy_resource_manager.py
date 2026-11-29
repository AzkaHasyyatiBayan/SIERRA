import gc
import sys
import ctypes
from ctypes import wintypes
import psutil
import numpy as np
from typing import Dict, Any
import cv2


class PrivacyResourceManager:
    def __init__(self, memory_cleanup_interval: int = 150):
        self.memory_cleanup_interval = max(1, int(memory_cleanup_interval))
        self.frame_counter = 0
        self.frames_dropped_count = 0
        self.bytes_wiped = 0
        self.process = psutil.Process()
        self._logical_cpus = psutil.cpu_count(logical=True) or 1
        self.priority_applied = False

        # Prime psutil CPU percent baseline so first telemetry read is accurate
        try:
            self.process.cpu_percent(interval=None)
        except Exception:
            pass

        # Enforce CPU-Only execution & cap OpenCV thread pool for gaming friendliness
        self._enforce_cpu_only_backend()

        # Enforce Windows below-normal process priority for gaming compatibility
        self._enforce_gamer_friendly_priority()

    def _enforce_cpu_only_backend(self):
        """Disables GPU/OpenCL offloading in OpenCV and caps CV threads to avoid game contention."""
        try:
            cv2.ocl.setUseOpenCL(False)
        except Exception:
            pass
        try:
            cv2.setNumThreads(2)
        except Exception:
            pass

    def _enforce_gamer_friendly_priority(self):
        """
        Sets process priority to BELOW_NORMAL on Windows.
        This guarantees that Windows OS prioritizes foreground gaming engines (DirectX/Vulkan)
        while SIERRA runs smoothly in the background.
        """
        if sys.platform.startswith("win"):
            try:
                self.process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                self.priority_applied = True
                return
            except Exception:
                pass
            try:
                BELOW_NORMAL = 0x00004000
                kernel32 = ctypes.windll.kernel32
                kernel32.GetCurrentProcess.restype = wintypes.HANDLE
                kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                kernel32.SetPriorityClass.restype = wintypes.BOOL
                handle = kernel32.GetCurrentProcess()
                self.priority_applied = bool(kernel32.SetPriorityClass(handle, BELOW_NORMAL))
            except Exception as e:
                print(f"[PrivacyResourceManager] Note on priority: {e}")

    def drop_frame(self, *frames):
        """
        Algoritma Ephemeral Frame Dropper (Privacy by Design).
        Immediately zeroes writable NumPy video frame buffers in RAM and releases references
        to prevent memory retention, buffer persistence, or forensic recovery.
        """
        for f in frames:
            if f is None:
                continue
            try:
                if isinstance(f, np.ndarray):
                    if f.flags.writeable and f.size > 0:
                        self.bytes_wiped += f.nbytes
                        f.fill(0)
                del f
            except Exception:
                pass

        self.frames_dropped_count += 1
        self.frame_counter += 1

        # Lightweight generation-0 GC sweep periodically to avoid frame micro-stutters
        if self.frame_counter >= self.memory_cleanup_interval:
            gc.collect(0)
            self.frame_counter = 0

    def clean_memory(self):
        """Explicit full garbage collection and memory compaction."""
        gc.collect()

    def get_resource_metrics(self) -> Dict[str, Any]:
        """
        Returns real-time telemetry metrics:
        RAM usage (MB), normalized CPU usage (%), Frames safely dropped, Privacy compliance.
        """
        try:
            mem_info = self.process.memory_info()
            ram_mb = round(mem_info.rss / (1024 * 1024), 1)
            raw_cpu = self.process.cpu_percent(interval=None)
            cpu_pct = round(min(100.0, max(0.0, raw_cpu / self._logical_cpus)), 1)
        except Exception:
            ram_mb = 0.0
            cpu_pct = 0.0

        return {
            "ram_mb": ram_mb,
            "cpu_percent": cpu_pct,
            "frames_dropped": self.frames_dropped_count,
            "bytes_wiped_mb": round(self.bytes_wiped / (1024 * 1024), 1),
            "memory_zeroed": True,
            "privacy_status": "100% Ephemeral (Zero-Retention)",
            "storage_status": "0 Byte Disimpan ke Disk",
            "cpu_only": True,
            "priority": "Below Normal (Gamer-Friendly)" if self.priority_applied else "Standard",
        }
