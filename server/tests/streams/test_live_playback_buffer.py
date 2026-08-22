import tempfile
import unittest
from pathlib import Path

from app.streams.LivePlaybackBuffer import LivePlaybackBuffer


class LivePlaybackBufferTest(unittest.TestCase):

    def test_disabled_without_directory(self) -> None:
        buffer = LivePlaybackBuffer(None, 'gr011-720p', 1024)
        self.assertFalse(buffer.enabled)
        buffer.write(b'data', 1.0)
        self.assertEqual(buffer.status(2.0)['size_bytes'], 0)

    def test_disabled_for_missing_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            missing = Path(temp) / 'missing'
            buffer = LivePlaybackBuffer(missing, 'gr011-720p', 1024)
            self.assertFalse(buffer.enabled)

    def test_rotates_and_trims_old_segments(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            buffer = LivePlaybackBuffer(Path(temp), 'gr011/720p', 8, segment_seconds=2.0)
            self.assertTrue(buffer.enabled)
            buffer.write(b'aaaa', 1.0)
            buffer.write(b'bbbb', 3.1)
            buffer.write(b'cccc', 5.2)
            segments = buffer.snapshot()
            self.assertLessEqual(buffer.status(5.2)['size_bytes'], 8)
            self.assertTrue(all(segment.path.exists() for segment in segments))
            self.assertNotIn('/', buffer._stream_id)
            buffer.close()
            self.assertEqual(list((Path(temp) / 'konomitv-playback').iterdir()), [])

    def test_close_removes_temporary_data(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            buffer = LivePlaybackBuffer(Path(temp), 'gr011-720p', 1024)
            buffer.write(b'data', 1.0)
            buffer.close()
            self.assertEqual(list((Path(temp) / 'konomitv-playback').iterdir()), [])

    def test_single_oversized_segment_does_not_exceed_limit(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            buffer = LivePlaybackBuffer(Path(temp), 'gr011-720p', 4)
            buffer.write(b'oversized', 1.0)
            self.assertLessEqual(buffer.status(1.0)['size_bytes'], 4)

    def test_startup_cleanup_only_removes_owned_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            unrelated = base / 'keep.txt'
            unrelated.write_text('keep')
            owned = base / 'konomitv-playback'
            owned.mkdir()
            (owned / 'stale.ts').write_bytes(b'stale')
            LivePlaybackBuffer.cleanup_stale(base)
            self.assertTrue(unrelated.exists())
            self.assertFalse(owned.exists())


if __name__ == '__main__':
    unittest.main()
