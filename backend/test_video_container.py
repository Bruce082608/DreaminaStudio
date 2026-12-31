"""Video container checks shared by the provider and local Worker tests."""
import base64
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from backend.provider_media import is_mp4

# Two real silent blue frames, generated entirely locally. Keep the fixture usable
# on installations without ffmpeg. Reproduce with:
# ffmpeg -f lavfi -i color=blue:s=16x16:r=2:d=1 -an -c:v mpeg4 -flags:v +bitexact
#   -fflags +bitexact -map_metadata -1 -movflags +faststart blue.mp4
MP4_BYTES = base64.b64decode(
    b"AAAAHGZ0eXBpc29tAAACAGlzb21pc28ybXA0MQAAAydtb292AAAAbG12aGQAAAAAAAAAAAAAAAAAAAPoAAAD6AABAAABAAAA"
    b"AAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAC"
    b"AAACdnRyYWsAAABcdGtoZAAAAAMAAAAAAAAAAAAAAAEAAAAAAAAD6AAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAAAAAAAAAAAAA"
    b"AAEAAAAAAAAAAAAAAAAAAEAAAAAAEAAAABAAAAAAACRlZHRzAAAAHGVsc3QAAAAAAAAAAQAAA+gAAAAAAAEAAAAAAe5tZGlh"
    b"AAAAIG1kaGQAAAAAAAAAAAAAAAAAAEAAAABAAFXEAAAAAAAtaGRscgAAAAAAAAAAdmlkZQAAAAAAAAAAAAAAAFZpZGVvSGFu"
    b"ZGxlcgAAAAGZbWluZgAAABR2bWhkAAAAAQAAAAAAAAAAAAAAJGRpbmYAAAAcZHJlZgAAAAAAAAABAAAADHVybCAAAAABAAAB"
    b"WXN0YmwAAADZc3RzZAAAAAAAAAABAAAAyW1wNHYAAAAAAAAAAQAAAAAAAAAAAAAAAAAAAAAAEAAQAEgAAABIAAAAAAAAAAEK"
    b"TGF2YyBtcGVnNAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAY//8AAABPZXNkcwAAAAADgICAPgABAASAgIAwIBEAAAAAAw1AAAAA"
    b"2AWAgIAeAAABsAEAAAG1iRMAAAEAAAABIADEjYgAFQCEAhRjBoCAgAECAAAAEHBhc3AAAAABAAAAAQAAABRidHJ0AAAAAAAD"
    b"DUAAAADYAAAAGHN0dHMAAAAAAAAAAQAAAAIAACAAAAAAFHN0c3MAAAAAAAAAAQAAAAEAAAAcc3RzYwAAAAAAAAABAAAAAQAA"
    b"AAIAAAABAAAAHHN0c3oAAAAAAAAAAAAAAAIAAAAUAAAABwAAABRzdGNvAAAAAAAAAAEAAANTAAAAPXVkdGEAAAA1bWV0YQAA"
    b"AAAAAAAhaGRscgAAAAAAAAAAbWRpcmFwcGwAAAAAAAAAAAAAAAAIaWxzdAAAAAhmcmVlAAAAI21kYXQAAAGzABAHAAABthYF"
    b"GCobYHgFrwAAAbZfAjc="
)
FTYP = MP4_BYTES[:int.from_bytes(MP4_BYTES[:4], "big")]
MDAT_START = MP4_BYTES.index(b"mdat") - 4


class VideoContainerTest(unittest.TestCase):
    def test_receipt_needs_a_video_track_and_complete_media_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "movie.mp4"
            for label, data in (
                ("old transport stub", FTYP + bytes(64)),
                ("no track", FTYP + (16).to_bytes(4, "big") + b"mdat" + bytes(8)),
                ("opaque metadata", MP4_BYTES.replace(b"trak", b"free")),
                ("audio track", MP4_BYTES.replace(b"vide", b"soun")),
                ("missing metadata", MP4_BYTES.replace(b"moov", b"free")),
                ("missing payload", MP4_BYTES[:MDAT_START]),
                ("cut media", MP4_BYTES[:-1]),
                ("partial trailing box", MP4_BYTES + b"123"),
            ):
                with self.subTest(label=label):
                    path.write_bytes(data)
                    self.assertFalse(is_mp4(path))
            for data in (MP4_BYTES, MP4_BYTES[:MDAT_START] + bytes(4) + MP4_BYTES[MDAT_START+4:]):
                path.write_bytes(data)
                self.assertTrue(is_mp4(path))

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required to generate ISO media controls")
    def test_real_audio_only_audio_first_and_fragmented_containers(self):
        with tempfile.TemporaryDirectory() as folder:
            video = Path(folder) / "video.mp4"
            video.write_bytes(MP4_BYTES)
            audio = ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=1"]
            source = ["-i", str(video)]
            for label, args, expected in (
                ("audio", [*audio, "-c:a", "aac"], False),
                ("both", [*audio, *source, "-map", "0:a", "-map", "1:v", "-c:a", "aac", "-c:v", "copy"], True),
                ("fragmented", [*source, "-c:v", "copy", "-movflags", "+frag_keyframe+empty_moov"], True),
            ):
                with self.subTest(label=label):
                    path = video.with_name(label + ".mp4")
                    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", *args, str(path)],
                                   timeout=15, check=True, capture_output=True)
                    self.assertEqual(is_mp4(path), expected)
