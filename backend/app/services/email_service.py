import asyncio
from email.message import EmailMessage
import logging
import smtplib

from app.core.config import settings

logger = logging.getLogger(__name__)
SMTP_TIMEOUT_SECONDS = 10

#Gửi email bất đồng bộ qua smtp
class EmailService:
    def _send_sync(self, msg: EmailMessage) -> None:
        with smtplib.SMTP(
            settings.SMTP_HOST,
            settings.SMTP_PORT,
            timeout=SMTP_TIMEOUT_SECONDS,
        ) as smtp:
            smtp.starttls()
            smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            smtp.send_message(msg)

    #Gửi email html ,trả false nếu dev chưa cấu hình smtp
    async def send_email(self, to_email: str, subject: str, html_body: str ) -> bool:
        if not settings.SMTP_USER or not settings.SMTP_PASSWORD:
            logger.warning("SMTP credentials not configured; skipped email to %s", to_email)
            return False

        sender = settings.EMAILS_FROM_EMAIL or settings.SMTP_USER
        sender_name = settings.EMAILS_FROM_NAME or "TripMate AI"
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = f"{sender_name} <{sender}>"
        msg["To"] = to_email
        msg.set_content("Vui lòng mở email bằng trình duyệt hỗ trợ HTML.")
        msg.add_alternative(html_body, subtype="html")

        try:
            await asyncio.to_thread(self._send_sync, msg)
        except (smtplib.SMTPException, OSError) as exc:
            logger.error("Failed to send email to %s: %s", to_email, exc)
            return False
        return True
    
    #GỬi link đặt lại mật khẩu 1 lần (resest sau 15p)
    async def send_password_reset_email(self, to_email: str, reset_token: str) ->bool:
        reset_url = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={reset_token}"
        html_body = (
            "<h3>TripMate AI - Đặt lại mật khẩu</h3>"
            "<p>Liên kết có hiệu lực trong <strong>15 phút</strong> và chỉ dùng 1 lần :</p>"
            f'<p><a href="{reset_url}">Đặt lại mật khẩu ngay</a></p>'
        )
        return await self.send_email(
            to_email=to_email,
            subject="[TripMate AI] Yêu cầu đặt lại mật khẩu", 
            html_body=html_body,
        )