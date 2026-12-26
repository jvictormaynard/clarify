"""Windows process ownership for private desktop workers."""

import time


CREATE_SUSPENDED = 0x00000004


def start_windows_job(process):
    """Resume a suspended child only after it belongs to a kill-on-close job."""
    try:
        return _assign_and_resume(process)
    except BaseException:
        if process.poll() is None:
            process.kill()
        process.wait()
        raise


def _assign_and_resume(process):
    """Assign the suspended child to a kill-on-close job before it can fork."""
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("process_time", ctypes.c_int64),
            ("job_time", ctypes.c_int64),
            ("flags", wintypes.DWORD),
            ("min_working", ctypes.c_size_t),
            ("max_working", ctypes.c_size_t),
            ("active", wintypes.DWORD),
            ("affinity", ctypes.c_size_t),
            ("priority", wintypes.DWORD),
            ("scheduling", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("basic", BasicLimits),
            ("io", ctypes.c_uint64 * 6),
            ("process_memory", ctypes.c_size_t),
            ("job_memory", ctypes.c_size_t),
            ("peak_process", ctypes.c_size_t),
            ("peak_job", ctypes.c_size_t),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    limits = ExtendedLimits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (
        not job
        or not kernel.SetInformationJobObject(
            job, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        or not kernel.AssignProcessToJobObject(job, int(process._handle))
    ):
        if job:
            kernel.CloseHandle(job)
        raise OSError("Cannot isolate the child process")
    try:
        resume = ctypes.WinDLL("ntdll").NtResumeProcess
        resume.argtypes = [wintypes.HANDLE]
        if resume(int(process._handle)) != 0:
            raise OSError("Cannot resume the child process")
    except BaseException:
        kernel.CloseHandle(job)
        raise

    def close_tree():
        # Closing the Job kills descendants asynchronously. Wait for their
        # termination before deleting the private directory and Bun DLLs.
        class Accounting(ctypes.Structure):
            _fields_ = [
                (name, ctypes.c_int64)
                for name in ("user", "kernel", "period_user", "period_kernel")
            ] + [
                (name, wintypes.DWORD)
                for name in ("faults", "total", "active", "terminated")
            ]

        try:
            kernel.TerminateJobObject(job, 1)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                accounting = Accounting()
                if (
                    not kernel.QueryInformationJobObject(
                        job,
                        1,
                        ctypes.byref(accounting),
                        ctypes.sizeof(accounting),
                        None,
                    )
                    or not accounting.active
                ):
                    break
                time.sleep(0.025)
        finally:
            kernel.CloseHandle(job)

    return close_tree
