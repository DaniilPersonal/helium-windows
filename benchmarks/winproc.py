"""Windows process-tree control and system information through ctypes.

The browser is started suspended inside a job object, so every descendant is
counted, CPU time includes processes that have already exited, and the whole
tree is killed when the job closes.
"""
import ctypes
import platform
import subprocess
import sys
import winreg
from ctypes import wintypes as w

if sys.platform != "win32":
    raise ImportError("winproc requires Windows")

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
version_dll = ctypes.WinDLL("version", use_last_error=True)


def _api(library, name, restype, *argtypes):
    function = getattr(library, name)
    function.restype, function.argtypes = restype, argtypes
    return function


CreateJobObject = _api(kernel32, "CreateJobObjectW", w.HANDLE, w.LPVOID, w.LPCWSTR)
SetJobInfo = _api(kernel32, "SetInformationJobObject", w.BOOL,
                  w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD)
QueryJobInfo = _api(kernel32, "QueryInformationJobObject", w.BOOL,
                    w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, w.LPVOID)
AssignToJob = _api(kernel32, "AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)
TerminateJob = _api(kernel32, "TerminateJobObject", w.BOOL, w.HANDLE, w.UINT)
OpenProcess = _api(kernel32, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
CloseHandle = _api(kernel32, "CloseHandle", w.BOOL, w.HANDLE)
GetMemory = _api(psapi, "GetProcessMemoryInfo", w.BOOL, w.HANDLE, w.LPVOID, w.DWORD)
ResumeProcess = _api(ntdll, "NtResumeProcess", ctypes.c_long, w.HANDLE)


def _check(ok):
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    return ok


class _BasicLimits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", w.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", w.DWORD), ("Affinity", ctypes.c_size_t),
                ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [("Basic", _BasicLimits), ("IoInfo", ctypes.c_uint64 * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


class _Accounting(ctypes.Structure):
    _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                ("ThisPeriodUserTime", ctypes.c_int64),
                ("ThisPeriodKernelTime", ctypes.c_int64),
                ("PageFaults", w.DWORD), ("TotalProcesses", w.DWORD),
                ("ActiveProcesses", w.DWORD), ("TerminatedProcesses", w.DWORD)]


class _PidList(ctypes.Structure):
    _fields_ = [("Assigned", w.DWORD), ("InList", w.DWORD),
                ("Pids", ctypes.c_size_t * 2048)]


_SIZE_FIELDS = ["PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
                "PrivateUsage"]


class _MemoryEx(ctypes.Structure):
    _fields_ = ([("cb", w.DWORD), ("PageFaultCount", w.DWORD)] +
                [(name, ctypes.c_size_t) for name in _SIZE_FIELDS])


class _MemoryEx2(ctypes.Structure):
    _fields_ = (_MemoryEx._fields_ +
                [("PrivateWorkingSetSize", ctypes.c_size_t),
                 ("SharedCommitUsage", ctypes.c_uint64)])


class ProcessTree:
    def __init__(self, args):
        self.job = _check(CreateJobObject(None, None))
        limits = _ExtendedLimits()
        limits.Basic.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        _check(SetJobInfo(self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
        self.process = subprocess.Popen(
            args, creationflags=0x4,  # CREATE_SUSPENDED
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            _check(AssignToJob(self.job, int(self.process._handle)))
        except OSError:
            self.process.kill()
            raise

    def resume(self):
        if ResumeProcess(int(self.process._handle)) < 0:
            raise OSError("could not resume the browser process")

    def cpu_seconds(self):
        info = _Accounting()
        _check(QueryJobInfo(self.job, 1, ctypes.byref(info), ctypes.sizeof(info), None))
        return (info.TotalUserTime + info.TotalKernelTime) / 1e7

    def _pids(self):
        info = _PidList()
        _check(QueryJobInfo(self.job, 3, ctypes.byref(info), ctypes.sizeof(info), None))
        return info.Pids[:info.InList]

    def memory(self):
        """Sum memory over every live process in the tree, in bytes.

        working_set counts shared pages once per process. private_bytes is
        committed private memory. private_working_set (Task Manager's figure)
        is omitted on Windows versions that cannot report it.
        """
        totals = {"process_count": 0, "working_set": 0, "private_bytes": 0}
        private_ws, has_private_ws = 0, True
        for pid in self._pids():
            handle = OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
            if not handle:
                if ctypes.get_last_error() == 87:  # already exited
                    continue
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                info = _MemoryEx2(cb=ctypes.sizeof(_MemoryEx2))
                if not GetMemory(handle, ctypes.byref(info), info.cb):
                    has_private_ws = False
                    info = _MemoryEx(cb=ctypes.sizeof(_MemoryEx))
                    _check(GetMemory(handle, ctypes.byref(info), info.cb))
                totals["process_count"] += 1
                totals["working_set"] += info.WorkingSetSize
                totals["private_bytes"] += info.PrivateUsage
                if has_private_ws:
                    private_ws += info.PrivateWorkingSetSize
            finally:
                CloseHandle(handle)
        if has_private_ws:
            totals["private_working_set"] = private_ws
        return totals

    def wait(self, timeout):
        self.process.wait(timeout)

    def close(self):
        if self.job:
            TerminateJob(self.job, 1)
            CloseHandle(self.job)
            self.job = None
        self.process.wait(30)


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("Length", w.DWORD), ("Load", w.DWORD)] + [
        (name, ctypes.c_uint64) for name in (
            "TotalPhys", "AvailPhys", "TotalPageFile", "AvailPageFile",
            "TotalVirtual", "AvailVirtual", "AvailExtended")]


class _Power(ctypes.Structure):
    _fields_ = [("ACLine", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryPercent", ctypes.c_ubyte), ("Saver", ctypes.c_ubyte),
                ("LifeTime", w.DWORD), ("FullLifeTime", w.DWORD)]


def system_info():
    memory = _MemoryStatus(Length=ctypes.sizeof(_MemoryStatus))
    _check(kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)))
    power = _Power()
    _check(kernel32.GetSystemPowerStatus(ctypes.byref(power)))
    kernel32.GetTickCount64.restype = ctypes.c_uint64
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    try:
        plan = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True,
                              text=True, errors="replace", timeout=15).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        plan = ""
    return {"os": platform.platform(), "os_build": platform.version(),
            "machine": platform.machine(), "cpu": cpu,
            "ram_bytes": memory.TotalPhys, "ram_available_bytes": memory.AvailPhys,
            "power_plan": plan,
            "on_ac_power": {0: False, 1: True}.get(power.ACLine),
            "battery_saver": bool(power.Saver),
            "uptime_seconds": kernel32.GetTickCount64() // 1000}


def file_version(path):
    """Return the executable's version resource, or None."""
    size = version_dll.GetFileVersionInfoSizeW(str(path), None)
    if not size:
        return None
    data = ctypes.create_string_buffer(size)
    value, length = ctypes.c_void_p(), w.UINT()
    if not (version_dll.GetFileVersionInfoW(str(path), 0, size, data) and
            version_dll.VerQueryValueW(data, "\\", ctypes.byref(value),
                                       ctypes.byref(length))):
        return None
    fields = ctypes.cast(value, ctypes.POINTER(w.DWORD))
    high, low = fields[2], fields[3]
    return f"{high >> 16}.{high & 0xFFFF}.{low >> 16}.{low & 0xFFFF}"
