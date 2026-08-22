from __future__ import annotations

import os
import re
import shutil
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PlaybackSegment:
    path: Path
    started_at: float
    ended_at: float
    size: int


class LivePlaybackBuffer:
    """Disk-backed rolling buffer for an encoded live MPEG-TS stream."""

    def __init__(
        self,
        base_directory: Path | None,
        stream_id: str,
        max_bytes: int,
        segment_seconds: float = 2.0,
    ) -> None:
        self._base_directory = base_directory
        self._stream_id = re.sub(r'[^A-Za-z0-9_.-]', '_', stream_id)
        self._max_bytes = max_bytes
        self._segment_seconds = segment_seconds
        self._directory: Path | None = None
        self._segments: deque[PlaybackSegment] = deque()
        self._current_file = None
        self._current_path: Path | None = None
        self._current_started_at = 0.0
        self._current_size = 0
        self._total_size = 0
        self._enabled = False
        self._error: str | None = None
        self._initialize()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def error(self) -> str | None:
        return self._error

    def _initialize(self) -> None:
        if self._base_directory is None:
            return
        try:
            if not self._base_directory.is_dir():
                self._error = 'Playback buffer directory does not exist or is not a directory.'
                return
            if not os.access(self._base_directory, os.W_OK):
                self._error = 'Playback buffer directory is not writable.'
                return
            playback_root = self._base_directory / 'konomitv-playback'
            playback_root.mkdir(exist_ok=True)
            self._directory = playback_root / self._stream_id
            if self._directory.exists():
                shutil.rmtree(self._directory)
            self._directory.mkdir(parents=False)
            probe = self._directory / '.write-test'
            probe.write_bytes(b'')
            probe.unlink()
            self._enabled = True
        except OSError as ex:
            self._disable(str(ex))

    @staticmethod
    def cleanup_stale(base_directory: Path | None) -> None:
        """Remove only KonomiTV-owned leftovers below the configured directory."""
        if base_directory is None or not base_directory.is_dir() or not os.access(base_directory, os.W_OK):
            return
        playback_root = base_directory / 'konomitv-playback'
        if playback_root.is_dir():
            shutil.rmtree(playback_root, ignore_errors=True)

    def write(self, data: bytes, written_at: float | None = None) -> None:
        if not self._enabled or not data:
            return
        now = written_at if written_at is not None else time.time()
        try:
            if self._current_file is None:
                self._open_segment(now)
            elif now - self._current_started_at >= self._segment_seconds:
                self._close_segment(now)
                self._open_segment(now)
            assert self._current_file is not None
            self._current_file.write(data)
            self._current_size += len(data)
            self._total_size += len(data)
            self._trim()
            # 現在書き込み中のセグメントだけで上限を超えた場合も、いったん確定して削除対象にする
            if self._total_size > self._max_bytes:
                self._close_segment(now)
                self._trim()
        except OSError as ex:
            self._disable(str(ex))

    def _open_segment(self, started_at: float) -> None:
        assert self._directory is not None
        self._current_started_at = started_at
        self._current_size = 0
        self._current_path = self._directory / f'{int(started_at * 1000):013d}.ts'
        self._current_file = self._current_path.open('wb')

    def _close_segment(self, ended_at: float) -> None:
        if self._current_file is None or self._current_path is None:
            return
        self._current_file.flush()
        self._current_file.close()
        if self._current_size > 0:
            self._segments.append(PlaybackSegment(
                path=self._current_path,
                started_at=self._current_started_at,
                ended_at=ended_at,
                size=self._current_size,
            ))
        self._current_file = None
        self._current_path = None
        self._current_size = 0

    def _trim(self) -> None:
        while self._total_size > self._max_bytes and self._segments:
            segment = self._segments.popleft()
            try:
                segment.path.unlink(missing_ok=True)
            finally:
                self._total_size -= segment.size

    def snapshot(self) -> list[PlaybackSegment]:
        return list(self._segments)

    def status(self, now: float | None = None) -> dict[str, object]:
        current_time = now if now is not None else time.time()
        oldest_at = self._segments[0].started_at if self._segments else self._current_started_at or None
        available_seconds = max(0.0, current_time - oldest_at) if oldest_at is not None else 0.0
        return {
            'enabled': self._enabled,
            'error': self._error,
            'available_seconds': available_seconds,
            'oldest_at': oldest_at,
            'newest_at': current_time if self._enabled else None,
            'size_bytes': self._total_size,
            'max_bytes': self._max_bytes,
        }

    def close(self) -> None:
        try:
            self._close_segment(time.time())
        finally:
            if self._directory is not None:
                shutil.rmtree(self._directory, ignore_errors=True)
            self._segments.clear()
            self._total_size = 0
            self._enabled = False

    def _disable(self, error: str) -> None:
        self._error = error
        self.close()
