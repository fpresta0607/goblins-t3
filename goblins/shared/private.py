"""A folder that only its own user can read or change, on Windows, Linux and macOS."""

import os
import stat
import sys

from files import Refusal

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    ADMINISTRATORS, SYSTEM = "S-1-5-32-544", "S-1-5-18"
    A_FILE, OWNER, RULES, NOTHING_FROM_ABOVE, NEVER = 1, 1, 4, 0x80000000, 1
    windows, kernel = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    windows.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p]
    windows.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    windows.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    windows.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    windows.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    windows.GetSecurityDescriptorDacl.argtypes = [ctypes.c_void_p] * 4
    windows.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, *[ctypes.c_void_p] * 5]
    windows.TreeResetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, *[ctypes.c_void_p] * 4, wintypes.BOOL, ctypes.c_void_p,
        ctypes.c_int, ctypes.c_void_p]

    def must(is_done):
        if not is_done:
            raise ctypes.WinError(ctypes.get_last_error())

    def text_of(convert, *values):
        """The text that Windows makes of something, and then its memory is given back."""
        text = ctypes.c_void_p()
        must(convert(*values, ctypes.byref(text)))
        try:
            return ctypes.wstring_at(text)
        finally:
            kernel.LocalFree(text)

    def this_user():
        token, size = wintypes.HANDLE(), wintypes.DWORD()
        must(windows.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)))
        try:
            windows.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
            about = ctypes.create_string_buffer(size.value)
            must(windows.GetTokenInformation(token, 1, about, size, ctypes.byref(size)))
        finally:
            kernel.CloseHandle(token)
        return text_of(windows.ConvertSidToStringSidW, ctypes.c_void_p.from_buffer(about))

    def rules_of(descriptor):
        """As Windows writes them, without its note that something was inherited once."""
        def convert(text):
            return windows.ConvertSecurityDescriptorToStringSecurityDescriptorW(descriptor, 1, RULES, text, None)

        return text_of(convert).replace("D:PAI(", "D:P(")

    def look(folder):
        """The owner of this folder and the rules for it."""
        owner, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
        error = windows.GetNamedSecurityInfoW(
            str(folder), A_FILE, OWNER | RULES, ctypes.byref(owner), None, None, None, ctypes.byref(descriptor))
        if error:
            raise ctypes.WinError(error)
        try:
            return text_of(windows.ConvertSidToStringSidW, owner), rules_of(descriptor)
        finally:
            kernel.LocalFree(descriptor)

    def limit(folder, about):
        """One rule for this user, and everything below takes over just this one."""
        user, (owner, rules) = this_user(), look(folder)
        if owner not in (user, ADMINISTRATORS, SYSTEM):
            raise Refusal(f"{folder} belongs to somebody else")
        wanted, there, given, by_default = ctypes.c_void_p(), wintypes.BOOL(), ctypes.c_void_p(), wintypes.BOOL()
        must(windows.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            f"D:P(A;OICI;FA;;;{user})", 1, ctypes.byref(wanted), None))
        try:
            if rules == rules_of(wanted):
                return True
            must(windows.GetSecurityDescriptorDacl(
                wanted, ctypes.byref(there), ctypes.byref(given), ctypes.byref(by_default)))
            error = windows.TreeResetNamedSecurityInfoW(
                str(folder), A_FILE, RULES | NOTHING_FROM_ABOVE, None, None, given, None, False, None, NEVER, None)
            if error:
                raise ctypes.WinError(error)
            return look(folder)[1] == rules_of(wanted)
        finally:
            kernel.LocalFree(wanted)

    def is_link(about):
        """Also a junction, which is a folder for everybody who does not look twice."""
        return bool(about.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
else:
    def only_the_mode_counts(folder):
        """A Mac knows rights beside the mode, and they are stronger. A new folder takes them over from the one above it."""
        if sys.platform != "darwin":
            return True
        import subprocess  # On Linux a command of a chat needs none

        def is_free():
            """`ls` gives one line for the folder and one more for each such right. Looking is allowed to every chat."""
            shown = subprocess.run(["/bin/ls", "-lde", folder], capture_output=True, check=False).stdout
            return len(shown.splitlines()) == 1

        if is_free():
            return True
        subprocess.run(["/bin/chmod", "-N", folder], capture_output=True, check=False)
        return is_free()

    def limit(folder, about):
        if about.st_uid != os.getuid():
            raise Refusal(f"{folder} belongs to somebody else")
        if about.st_mode & 0o777 != 0o700:
            os.chmod(folder, 0o700)
        return os.lstat(folder).st_mode & 0o777 == 0o700 and only_the_mode_counts(folder)

    def is_link(about):
        return stat.S_ISLNK(about.st_mode)


def make_private(folder):
    """For everything below it too. Whoever calls this knows afterwards that nobody else can put anything there."""
    about = os.lstat(folder)
    if is_link(about) or not stat.S_ISDIR(about.st_mode):
        raise Refusal(f"{folder} is a link or no folder, and shared work needs one of its own")
    try:
        is_limited = limit(folder, about)
    except OSError as error:
        raise Refusal(f"{folder} cannot be made readable for this user only: {error}") from error
    if not is_limited:
        raise Refusal(f"{folder} cannot be made readable for this user only: its disk does not keep rights, or this "
                      "program may not change them")
