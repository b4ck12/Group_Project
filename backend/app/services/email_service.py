import asyncio
from email.message import EmailMessage
from html import escape
import logging
import smtplib
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)
SMTP_TIMEOUT_SECONDS = 12


def _build_auth_email_html(
    *,
    heading: str,
    intro_html: str,
    otp_code: Optional[str] = None,
    cta_label: Optional[str] = None,
    cta_url: Optional[str] = None,
    footer_note: str = "Nếu bạn không thực hiện yêu cầu này, vui lòng bỏ qua email để bảo vệ tài khoản.",
) -> str:
    safe_heading = escape(heading)
    safe_footer = escape(footer_note)

    otp_block = ""
    if otp_code:
        safe_otp = escape(otp_code)
        otp_block = (
            "<div style='margin:20px 0;padding:18px 20px;background:#faf7f2;"
            "border:1px dashed #12305c;border-radius:10px;text-align:center;'>"
            "<div style='font-size:12px;font-weight:600;letter-spacing:0.08em;"
            "text-transform:uppercase;color:#52606d;margin-bottom:6px;'>"
            "Mã xác minh 6 chữ số"
            "</div>"
            f"<div style='font-size:30px;font-weight:700;letter-spacing:0.28em;"
            f"color:#12305c;font-family:Consolas,monospace;'>{safe_otp}</div>"
            "</div>"
        )

    cta_block = ""
    if cta_label and cta_url:
        safe_label = escape(cta_label)
        safe_url = escape(cta_url, quote=True)
        cta_block = (
            "<p style='margin:22px 0;'>"
            f"<a href='{safe_url}' style='display:inline-block;padding:12px 22px;"
            "background:#12305c;color:#faf7f2;text-decoration:none;border-radius:8px;"
            f"font-weight:600;font-size:14px;'>{safe_label}</a>"
            "</p>"
            "<p style='font-size:12.5px;color:#52606d;word-break:break-all;'>"
            f'Hoặc mở trực tiếp liên kết: <a href="{safe_url}">{safe_url}</a>'
            "</p>"
        )

    return (
        "<div style='font-family:system-ui,-apple-system,Arial,sans-serif;max-width:560px;"
        "margin:0 auto;padding:28px;border:1px solid #dfd7c9;border-radius:14px;"
        "background:#ffffff;color:#182230;'>"
        f"<h2 style='margin:0 0 14px 0;font-size:20px;color:#12305c;'>TripMate AI — {safe_heading}</h2>"
        f"{intro_html}"
        f"{otp_block}"
        f"{cta_block}"
        "<hr style='border:none;border-top:1px solid #ebe3d5;margin:22px 0 14px 0;'/>"
        f"<p style='font-size:12px;color:#6b7a88;margin:0;'>{safe_footer}</p>"
        "</div>"
    )


class EmailService:
    """Gửi email bất đồng bộ qua SMTP (hỗ trợ cả STARTTLS cổng 587 và SSL cổng 465)."""

    def _resolve_password(self) -> str:
        raw_pw = (settings.SMTP_PASSWORD or "").strip()
        if "gmail.com" in (settings.SMTP_HOST or "").lower():
            return raw_pw.replace(" ", "")
        return raw_pw

    def _send_sync(self, msg: EmailMessage) -> None:
        smtp_user = settings.SMTP_USER.strip()
        smtp_pass = self._resolve_password()
        if int(settings.SMTP_PORT) == 465:
            with smtplib.SMTP_SSL(
                settings.SMTP_HOST,
                settings.SMTP_PORT,
                timeout=SMTP_TIMEOUT_SECONDS,
            ) as smtp:
                smtp.login(smtp_user, smtp_pass)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(
                settings.SMTP_HOST,
                settings.SMTP_PORT,
                timeout=SMTP_TIMEOUT_SECONDS,
            ) as smtp:
                smtp.starttls()
                smtp.login(smtp_user, smtp_pass)
                smtp.send_message(msg)

    async def send_email(
        self,
        to_email: str,
        subject: str,
        html_body: str,
        plain_body: Optional[str] = None,
    ) -> bool:
        if not (settings.SMTP_USER or "").strip() or not (settings.SMTP_PASSWORD or "").strip():
            logger.warning("SMTP credentials not configured; skipped email to %s", to_email)
            return False

        sender = (settings.EMAILS_FROM_EMAIL or "").strip() or settings.SMTP_USER.strip()
        sender_name = (settings.EMAILS_FROM_NAME or "").strip() or "TripMate AI"
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = f"{sender_name} <{sender}>"
        msg["To"] = to_email
        msg.set_content(plain_body or "Vui lòng mở email bằng ứng dụng hỗ trợ hiển thị HTML.")
        msg.add_alternative(html_body, subtype="html")

        try:
            await asyncio.to_thread(self._send_sync, msg)
        except (smtplib.SMTPException, OSError) as exc:
            logger.error("Failed to send email to %s: %s", to_email, exc)
            return False
        return True

    async def send_email_verification_code(
        self,
        to_email: str,
        full_name: str,
        otp_code: str,
    ) -> bool:
        """Gửi mã xác minh email 6 chữ số khi đăng ký tài khoản (hiệu lực 15 phút)."""
        safe_name = escape(full_name or "bạn")
        intro_html = (
            f"<p style='font-size:14px;line-height:1.6;'>Xin chào <strong>{safe_name}</strong>,</p>"
            "<p style='font-size:14px;line-height:1.6;'>"
            "Cảm ơn bạn đã đăng ký tài khoản trên <strong>TripMate AI</strong>. "
            "Vui lòng nhập mã xác minh gồm <strong>6 chữ số</strong> bên dưới để kích hoạt tài khoản "
            "(mã có hiệu lực trong <strong>15 phút</strong>):"
            "</p>"
        )
        html_body = _build_auth_email_html(
            heading="Xác minh địa chỉ Email",
            intro_html=intro_html,
            otp_code=otp_code,
            footer_note="Nếu bạn không đăng ký tài khoản TripMate AI, vui lòng bỏ qua email này.",
        )
        plain_body = (
            f"Xin chào {full_name},\n"
            f"Mã xác minh email TripMate AI của bạn là: {otp_code} (hiệu lực 15 phút)."
        )
        return await self.send_email(
            to_email=to_email,
            subject=f"[TripMate AI] Mã xác minh email của bạn: {otp_code}",
            html_body=html_body,
            plain_body=plain_body,
        )

    async def send_password_reset_email(
        self,
        to_email: str,
        reset_token: str,
        otp_code: Optional[str] = None,
    ) -> bool:
        """Gửi mã OTP 6 số kèm liên kết đặt lại mật khẩu 1 lần (hiệu lực 15 phút)."""
        reset_url = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={reset_token}"
        intro_html = (
            "<p style='font-size:14px;line-height:1.6;'>"
            "Chúng tôi nhận được yêu cầu đặt lại mật khẩu cho tài khoản TripMate AI của bạn. "
            "Mã xác minh và liên kết bên dưới có hiệu lực trong <strong>15 phút</strong> và chỉ sử dụng <strong>1 lần</strong>:"
            "</p>"
        )
        html_body = _build_auth_email_html(
            heading="Đặt lại mật khẩu",
            intro_html=intro_html,
            otp_code=otp_code,
            cta_label="Đặt lại mật khẩu ngay",
            cta_url=reset_url,
        )
        plain_lines = ["TripMate AI - Yêu cầu đặt lại mật khẩu (hiệu lực 15 phút):"]
        if otp_code:
            plain_lines.append(f"Mã xác minh 6 số: {otp_code}")
        plain_lines.append(f"Liên kết khôi phục: {reset_url}")
        return await self.send_email(
            to_email=to_email,
            subject=(
                f"[TripMate AI] Mã khôi phục mật khẩu: {otp_code}"
                if otp_code
                else "[TripMate AI] Yêu cầu đặt lại mật khẩu"
            ),
            html_body=html_body,
            plain_body="\n".join(plain_lines),
        )
