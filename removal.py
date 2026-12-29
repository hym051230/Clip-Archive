"""Move explicitly reviewed, unchanged recordings to the Windows Recycle Bin."""
from __future__ import annotations

from collections import Counter
from contextlib import closing
import ctypes as ct
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import threading
import time
from uuid import UUID

from cleanup import _checked_path, _metadata, _plain

_INVALID = "请选择 1 至 500 条不同的原始录像。"
_STALE = "确认已过期或选择已变更，请重新检查。"
_TTL = 180
_PTR = ct.c_void_p
_STATUS = ct.c_int32
_DWORD = ct.c_uint32
_ABORT = -2147467260  # E_ABORT
_RECYCLE = 0x80  # TSF_DELETE_RECYCLE_IF_POSSIBLE
# FOFX_RECYCLEONDELETE, FOFX_EARLYFAILURE, FOF_NO_CONNECTED_ELEMENTS,
# FOF_NORECURSION, FOF_WANTNUKEWARNING, FOF_NOERRORUI, FOF_NOCONFIRMATION, FOF_SILENT
_FLAGS = 0x80000 | 0x100000 | 0x2000 | 0x1000 | 0x4000 | 0x400 | 0x10 | 0x4


def _fixed(path):
    if os.name != "nt" or not re.fullmatch(r"[a-zA-Z]:", path.drive):
        return False
    return ct.windll.kernel32.GetDriveTypeW(path.anchor) == 3  # DRIVE_FIXED


def _identity(path):
    # Check every ancestor again just before the shell acts. Do not follow
    # parent junctions, symbolic links, cloud placeholders or a hard link.
    if any(not _plain(p, True) for p in reversed(path.parents)):
        raise ValueError
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError
    return info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino, info.st_ctime_ns


def _gone(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        pass
    return False


def _guid(value):
    return ct.create_string_buffer(UUID(value).bytes_le, 16)


def _method(obj, index, *params):
    """Bound COM method, HRESULT return unless ignored (IUnknown.Release)."""
    table = ct.cast(obj, ct.POINTER(ct.POINTER(_PTR))).contents
    return ct.WINFUNCTYPE(_STATUS, _PTR, *params)(table[index])


class _RecycleGuard:
    """IFileOperationProgressSink. Veto any non-recycle operation before it starts."""

    def __init__(self, path, identity):
        self.path, self.identity = path, identity
        self.refs = 1
        self.accepted = self.recycled = False
        # Only the delete and IUnknown callbacks are needed. Use the real
        # signatures for every vtable member, including unused operations.
        void = lambda *args: 0
        veto = lambda *args: _ABORT

        def callback(method, *args):
            return ct.WINFUNCTYPE(_STATUS, _PTR, *args)(method)

        ptr, num = _PTR, _DWORD
        self.callbacks = [
            callback(self.query, ptr, ct.POINTER(ptr)), callback(self.retain), callback(self.release),
            callback(void), callback(void, _STATUS),
            callback(veto, num, ptr, ptr), callback(void, num, ptr, ptr, _STATUS, ptr),
            callback(veto, num, ptr, ptr, ptr), callback(void, num, ptr, ptr, ptr, _STATUS, ptr),
            callback(veto, num, ptr, ptr, ptr), callback(void, num, ptr, ptr, ptr, _STATUS, ptr),
            callback(self.before, num, ptr), callback(self.after, num, ptr, _STATUS, ptr),
            callback(veto, num, ptr, ptr), callback(void, num, ptr, ptr, ptr, num, _STATUS, ptr),
            callback(void, num, num), callback(void), callback(void), callback(void),
        ]
        self.table = (ptr * len(self.callbacks))(*(ct.cast(fn, ptr) for fn in self.callbacks))
        self.pointer = ct.pointer(ct.cast(self.table, ptr))

    def query(self, this, iid, out):
        out[0] = None
        if ct.string_at(iid, 16) not in (UUID("00000000-0000-0000-C000-000000000046").bytes_le,
                                         UUID("04b0f1a7-9490-44bc-96e1-4296a31252e2").bytes_le):
            return -2147467262  # E_NOINTERFACE
        out[0] = this
        self.retain(this)
        return 0

    def retain(self, this):
        self.refs += 1
        return self.refs

    def release(self, this):
        self.refs -= 1
        return self.refs

    def before(self, this, flags, item):
        try:
            if not item or self.accepted or not (flags & _RECYCLE):
                return _ABORT
            # IShellItem.GetDisplayName(SIGDN_FILESYSPATH) identifies the
            # exact item the shell intends to remove, including on a retry.
            name = _PTR()
            get_name = _method(item, 5, _DWORD, ct.POINTER(_PTR))
            if get_name(item, 0x80058000, ct.byref(name)) != 0 or not name.value:
                return _ABORT
            try:
                if Path(ct.wstring_at(name)) != self.path or _identity(self.path) != self.identity:
                    return _ABORT
            finally:
                ct.windll.ole32.CoTaskMemFree(name)
        except Exception:
            return _ABORT
        self.accepted = True
        return 0

    def after(self, this, flags, item, result, recycled):
        # The shell supplies a destination IShellItem only for recycled files.
        self.recycled = self.accepted and result >= 0 and bool(recycled)
        return 0


def _recycle(path, identity):
    """One shell operation per item. There is deliberately no unlink fallback."""
    if (os.name != "nt" or sys.getwindowsversion().major < 10 or not _fixed(path)
            or _identity(path) != identity):
        return False
    ole = ct.windll.ole32
    if ole.CoInitializeEx(None, 2) not in (0, 1):  # COINIT_APARTMENTTHREADED
        return False
    operation, item = _PTR(), _PTR()
    try:
        clsid = _guid("3ad05575-8857-4850-9277-11b85bdb8e09")
        iid = _guid("947aab5f-0a5c-4c13-b4d6-4bf7836fc9f8")
        if ole.CoCreateInstance(clsid, None, 1, iid, ct.byref(operation)) != 0:
            return False
        shell_item = _guid("43826d1e-e718-42ee-bc55-a1e261c37bfe")
        if ct.windll.shell32.SHCreateItemFromParsingName(str(path), None, shell_item, ct.byref(item)) != 0:
            return False
        guard = _RecycleGuard(path, identity)
        # IFileOperation: SetOperationFlags, DeleteItem, PerformOperations,
        # GetAnyOperationsAborted. Even a successful HRESULT can mean abort.
        if _method(operation, 5, _DWORD)(operation, _FLAGS) != 0:
            return False
        if _method(operation, 18, _PTR, _PTR)(operation, item, guard.pointer) != 0:
            return False
        result = _method(operation, 21)(operation)
        aborted = _STATUS(1)
        status = _method(operation, 22, ct.POINTER(_STATUS))(operation, ct.byref(aborted))
        return result == status == 0 and not aborted.value and guard.recycled and _gone(path)
    finally:
        for obj in (operation, item):
            if obj:
                _method(obj, 2)(obj)
        ole.CoUninitialize()


def _valid(ids):
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 500
            or any(not isinstance(i, str) or not re.fullmatch("[a-f0-9]{24}", i) for i in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError(_INVALID)


def _inspect(row, expected, roots, excluded):
    if not row or row["size"] != expected["size"] or row["modified"] / 1e9 != expected["mtime"]:
        return "changed", None
    path = Path(row["path"])
    if (not path.is_absolute() or not _fixed(path) or ".." in path.parts or ":" in path.name
            or any(p in excluded for p in path.parents)):
        return "unsafe", None
    try:
        identity = _identity(path)
        _checked_path(row, roots)
    except FileNotFoundError:
        return "changed", None
    except (ValueError, OSError, RuntimeError):
        return "unsafe", None
    if identity[:2] != (row["size"], row["modified"]):
        return "changed", None
    return "", identity


def _row(db, key):
    return db.execute("""SELECT * FROM clips WHERE active=1 AND id=? AND
        NOT EXISTS (SELECT 1 FROM held_recordings WHERE id=clips.id)""", (key,)).fetchone()


class Removal:
    """One-use review tokens bind selections to the current file identities."""

    def __init__(self, archive, projects):
        self.archive, self.projects = archive, projects
        self.lock = threading.Lock()
        self.pending = {}

    def _used(self):
        return {source["id"] for project in self.projects.list() for source in project["sources"]}

    def review(self, items):
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError(_INVALID)
        _valid([item.get("id") for item in items])
        if any(set(item) != {"id", "size", "mtime"} or type(item["size"]) is not int
               or not 0 < item["size"] < 2**53 or type(item["mtime"]) not in (int, float)
               or not -1e12 < item["mtime"] < 1e12 for item in items):
            raise ValueError(_INVALID)
        response, snapshots = [], {}
        with self.archive._scan_lock, closing(self.archive._connect()) as db:
            used = self._used()
            roots = {Path(p) for p in self.archive.roots()}
            excluded = self.archive.exclusions()
            for item in items:
                key = item["id"]
                row = _row(db, key)
                reason, identity = _inspect(row, item, roots, excluded)
                favorite, title = _metadata(row) if row else (False, "")
                response.append(dict(id=key, path=row["path"] if row else "", title=title,
                                     size=item["size"], favorite=favorite, used=key in used, reason=reason))
                snapshots[key] = (dict(item), identity, favorite, key in used, reason)
        token = secrets.token_hex(24)
        with self.lock:
            now = time.monotonic()
            self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
            if len(self.pending) >= 16:
                self.pending.pop(next(iter(self.pending)))
            self.pending[token] = (now + _TTL, snapshots)
        return dict(token=token, expires=time.time() + _TTL, rows=response)

    def apply(self, token, ids, includeFavorites=False, includeUsed=False):
        _valid(ids)
        if (not isinstance(token, str) or type(includeFavorites) is not bool or type(includeUsed) is not bool):
            raise ValueError(_STALE)
        with self.lock:
            request = self.pending.pop(token, None)
        if not request or request[0] <= time.monotonic() or not set(ids).issubset(request[1]):
            raise ValueError(_STALE)
        deleted, skipped = [], Counter()
        with self.archive._scan_lock, closing(self.archive._connect()) as db:
            roots = {Path(p) for p in self.archive.roots()}
            excluded = self.archive.exclusions()
            used = self._used()
            for key in ids:
                expected, identity, star, referenced, reason = request[1][key]
                row = _row(db, key)
                if not reason:
                    reason, current = _inspect(row, expected, roots, excluded)
                    if not reason and current != identity:
                        reason = "changed"
                if not reason and _metadata(row)[0] and not (star and includeFavorites):
                    reason = "favorite"
                if not reason and key in used and not (referenced and includeUsed):
                    reason = "used"
                if not reason:
                    path = Path(row["path"])
                    try:
                        if not _recycle(path, identity) or not _gone(path):
                            reason = "recycle"
                    except (ValueError, OSError, RuntimeError):
                        reason = "recycle"
                if reason:
                    skipped[reason] += 1
                else:
                    # Preserve edits and annotations for a later restore + rescan.
                    with db:
                        db.execute("UPDATE clips SET active=0 WHERE id=? AND modified=? AND size=?",
                                   (key, row["modified"], row["size"]))
                    deleted.append(key)
        return dict(changed=len(deleted), skipped=len(ids)-len(deleted),
                    reasons=dict(skipped), deleted=deleted)
