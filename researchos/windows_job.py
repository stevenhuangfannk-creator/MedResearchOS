"""Assign a gated subprocess to a kill-on-close Windows job before it starts work."""
import ctypes
import os
from ctypes import wintypes as w


class Limits(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", w.DWORD),
                ("min_ws", ctypes.c_size_t), ("max_ws", ctypes.c_size_t), ("active", w.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD)]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [("basic", Limits), ("io_counters", ctypes.c_uint64 * 6),
                ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]


class WindowsJob:
    def __init__(self, pid):
        self.handle = None
        if os.name != "nt":
            return
        kernel = self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        for name, args, returns in (
            ("CreateJobObjectW", [w.LPVOID, w.LPCWSTR], w.HANDLE),
            ("SetInformationJobObject", [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD], w.BOOL),
            ("OpenProcess", [w.DWORD, w.BOOL, w.DWORD], w.HANDLE),
            ("AssignProcessToJobObject", [w.HANDLE, w.HANDLE], w.BOOL),
            ("CloseHandle", [w.HANDLE], w.BOOL),
        ):
            fn = getattr(kernel, name)
            fn.argtypes, fn.restype = args, returns
        job = kernel.CreateJobObjectW(None, None)
        if not job:
            return
        info = ExtendedLimits()
        info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        process = kernel.OpenProcess(0x0101, False, pid)  # SET_QUOTA | TERMINATE
        try:
            if (process and kernel.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
                    and kernel.AssignProcessToJobObject(job, process)):
                self.handle = job
        finally:
            if process:
                kernel.CloseHandle(process)
            if not self.handle:
                kernel.CloseHandle(job)

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None
