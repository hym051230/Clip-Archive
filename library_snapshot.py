"""Bounded, process-local library views for the desktop and browser clients."""

from __future__ import annotations

import gzip
import json
import zlib
from contextlib import closing


class _Rebuild(Exception):
    """A narrow refresh is insufficient. Re-read a complete SQLite snapshot."""


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


class LibrarySnapshot:
    # Keep a single compressed response and an ordered ID -> digest index.
    # No retained clip dictionaries, uncompressed paths or per-client history.
    MAX_PAYLOAD = 4 * 1024 * 1024
    MAX_ROWS = 32768

    def __init__(self):
        self.revision = -1
        self._index = None
        self._payload = self._base = None

    def render(self, archive, info, since=None, edited=(), *, only_edits=False):
        """The server serializes renders, never socket writes, under its snapshot lock."""
        current = info["revision"]
        if self.revision == current:
            if since == current and self._index is not None:
                return gzip.compress(_encode(dict(info, base=since, clips=[], removed=[])), compresslevel=1)
            if self._payload is not None and (self._base is None or self._base == since):
                return self._payload

        # No history replay. A stale client, lost state, restart or oversize
        # library gets an authoritative full response with no "base" field.
        base = since if (self._index is not None and since == self.revision < current) else None
        try:
            data, index = self._build(archive, info, base, edited, only_edits)
        except _Rebuild:
            base = None
            data, index = self._build(archive, info, base, (), False)

        # A second window might request a full view after a delta, while an
        # analysis has committed but not yet signalled its revision. If the
        # views differ, never use this ambiguous revision as a patch base.
        if self.revision == current and index != self._index:
            index = None
        self._index = index
        self.revision = current
        self._base = base
        self._payload = data if len(data) <= self.MAX_PAYLOAD else None
        return data

    def _build(self, archive, info, base, edited, only_edits):
        previous = {} if base is None else self._index
        # Editing labels and correcting markers never move rows. A scan,
        # restore, deduplication or analysis pass instead compares every ID.
        subset = edited if base is not None and edited and only_edits else None
        index = previous.copy() if subset else {}
        remaining = set(subset or ())
        compressor = zlib.compressobj(level=1, wbits=31)
        result = bytearray()
        block = bytearray(_encode(info)[:-1] + b',"clips":[')
        first = True
        with closing(archive.grid_rows(previous, subset, edited)) as rows:
            for key, stamp, item in rows:
                if subset:
                    if key not in remaining or key not in previous:
                        raise _Rebuild
                    remaining.remove(key)
                if index is not None:
                    if not subset and len(index) >= self.MAX_ROWS:
                        if base is not None:
                            raise _Rebuild
                        index = None
                    else:
                        index[key] = stamp
                if item is None:
                    continue
                if not first:
                    block.extend(b",")
                first = False
                block.extend(_encode(item))
                if len(block) >= 65536:
                    result.extend(compressor.compress(block))
                    block.clear()
        if remaining:
            raise _Rebuild
        block.extend(b"]")
        if base is not None:
            removed = [] if subset else [key for key in previous if key not in index]
            tail = dict(base=base, removed=removed)
            if not subset and list(previous) != list(index):
                tail["order"] = list(index)
            block.extend(b"," + _encode(tail)[1:-1])
        block.extend(b"}")
        result.extend(compressor.compress(block))
        result.extend(compressor.flush())
        return result, index
