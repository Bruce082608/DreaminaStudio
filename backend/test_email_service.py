import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend import email_service


class TencentSesEmailServiceTest(unittest.TestCase):
    def ses_environment(self):
        return {
            "DREAMINA_EMAIL_DELIVERY_MODE": "tencent_ses",
            "TENCENTCLOUD_SECRET_ID": "test-secret-id",
            "TENCENTCLOUD_SECRET_KEY": "test-secret-key",
            "DREAMINA_SES_REGION": "ap-hongkong",
            "DREAMINA_SES_FROM_EMAIL": "verify@mail.dreamer3.com",
            "DREAMINA_SES_FROM_NAME": "Dreamina Studio",
            "DREAMINA_SES_TEMPLATE_ID": "123456",
            "DREAMINA_SES_TEMPLATE_CODE_KEY": "code",
            "DREAMINA_SES_TEMPLATE_MINUTES_KEY": "minutes",
            "DREAMINA_SES_SUBJECT": "Dreamina Studio 注册验证码",
        }

    def test_send_verification_email_uses_trigger_template_and_returns_ids(self):
        with (
            patch.dict(os.environ, self.ses_environment(), clear=True),
            patch.object(email_service.ses_client, "SesClient") as client_class,
        ):
            client_class.return_value.SendEmail.return_value = SimpleNamespace(
                MessageId="qcloud-message-123",
                RequestId="qcloud-request-456",
            )

            receipt = email_service.send_verification_email(
                recipient="creator@example.com",
                code="038421",
                expires_minutes=5,
                purpose="register",
                production=True,
            )

        request = client_class.return_value.SendEmail.call_args.args[0]
        self.assertEqual(receipt.provider, "tencent_ses")
        self.assertEqual(receipt.message_id, "qcloud-message-123")
        self.assertEqual(receipt.request_id, "qcloud-request-456")
        self.assertEqual(request.Destination, ["creator@example.com"])
        self.assertEqual(request.TriggerType, 1)
        self.assertEqual(request.Template.TemplateID, 123456)
        self.assertEqual(
            json.loads(request.Template.TemplateData),
            {"code": "038421", "minutes": "5"},
        )
        self.assertEqual(
            request.FromEmailAddress,
            "Dreamina Studio <verify@mail.dreamer3.com>",
        )

    def test_reset_mail_uses_reset_subject(self):
        with (
            patch.dict(os.environ, self.ses_environment(), clear=True),
            patch.object(email_service.ses_client, "SesClient") as client_class,
        ):
            client_class.return_value.SendEmail.return_value = SimpleNamespace(MessageId="test", RequestId="test")
            email_service.send_verification_email(
                recipient="creator@example.com", code="038421", expires_minutes=5,
                purpose="reset_password", production=True,
            )
        self.assertIn("重置密码", client_class.return_value.SendEmail.call_args.args[0].Subject)

    def test_production_ses_rejects_missing_credentials(self):
        environment = self.ses_environment()
        environment["TENCENTCLOUD_SECRET_KEY"] = ""
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(
                email_service.EmailDeliveryError,
                "credentials are not configured",
            ):
                email_service.EmailDeliveryConfig.from_environment(production=True)

    def test_production_rejects_console_mode(self):
        with patch.dict(
            os.environ,
            {"DREAMINA_EMAIL_DELIVERY_MODE": "console"},
            clear=True,
        ):
            with self.assertRaisesRegex(
                email_service.EmailDeliveryError,
                "cannot use console mode",
            ):
                email_service.EmailDeliveryConfig.from_environment(production=True)


if __name__ == "__main__":
    unittest.main()
