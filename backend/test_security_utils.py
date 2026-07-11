import time
import unittest

from backend.security_utils import (
    BoundedFailureLimiter,
    detect_image_type,
    extract_client_ip,
    sign_download_path,
    verify_download_signature,
)


class SecurityUtilsTest(unittest.TestCase):
    def test_proxy_header_is_only_used_when_explicitly_trusted(self):
        self.assertEqual(
            extract_client_ip("127.0.0.1", "198.51.100.10", trust_proxy_headers=False),
            "127.0.0.1",
        )
        self.assertEqual(
            extract_client_ip("127.0.0.1", "198.51.100.10", trust_proxy_headers=True),
            "198.51.100.10",
        )
        self.assertEqual(
            extract_client_ip("127.0.0.1", "not-an-ip", trust_proxy_headers=True),
            "unknown",
        )

    def test_failure_limiter_is_bounded_and_expires_entries(self):
        limiter = BoundedFailureLimiter(window_seconds=10, max_attempts=2, max_keys=2)
        limiter.record_failure("one", now=100)
        limiter.record_failure("two", now=100)
        limiter.record_failure("three", now=100)
        self.assertEqual(limiter.key_count, 2)

        limiter.record_failure("three", now=101)
        allowed, retry_after = limiter.is_allowed("three", now=102)
        self.assertFalse(allowed)
        self.assertGreater(retry_after, 0)
        self.assertTrue(limiter.is_allowed("three", now=112)[0])

    def test_signed_download_rejects_tampering_and_expiry(self):
        expires_at = int(time.time()) + 60
        signature = sign_download_path("run/video.mp4", expires_at, "secret")
        self.assertTrue(
            verify_download_signature("run/video.mp4", expires_at, signature, "secret")
        )
        self.assertFalse(
            verify_download_signature("run/other.mp4", expires_at, signature, "secret")
        )
        self.assertFalse(
            verify_download_signature("run/video.mp4", 1, signature, "secret")
        )

    def test_image_type_uses_file_signature(self):
        self.assertEqual(detect_image_type(b"\xff\xd8\xffpayload"), "image/jpeg")
        self.assertEqual(detect_image_type(b"\x89PNG\r\n\x1a\npayload"), "image/png")
        self.assertEqual(detect_image_type(b"RIFF\x00\x00\x00\x00WEBPpayload"), "image/webp")
        self.assertIsNone(detect_image_type(b"not-an-image"))


if __name__ == "__main__":
    unittest.main()
