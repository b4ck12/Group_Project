import React, { useEffect, useState } from 'react';
import { ArrowLeft, CheckCircle2, KeyRound } from 'lucide-react';
import { TripMateLogo } from '../../components/TripMateLogo';
import { useTranslation } from '../../i18n/context.ts';
import { ApiError, tripApi } from '../../lib/apiClient';

interface ResetPasswordViewProps {
  initialToken?: string;
  onBackToLogin: () => void;
}

export const ResetPasswordView: React.FC<ResetPasswordViewProps> = ({
  initialToken = '',
  onBackToLogin,
}) => {
  const { locale } = useTranslation();
  const isEn = locale === 'en';
  const [token, setToken] = useState(initialToken);
  const [email, setEmail] = useState('');
  const [otpCode, setOtpCode] = useState('');
  const [useManualToken, setUseManualToken] = useState(Boolean(initialToken.trim()));
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [done, setDone] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (initialToken && initialToken.trim()) {
      setToken(initialToken.trim());
      setUseManualToken(true);
    }
  }, [initialToken]);

  const hasUrlToken = Boolean(initialToken && initialToken.trim());

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');

    if (newPassword.length < 8) {
      setErrorMsg(
        isEn
          ? 'New password must be at least 8 characters.'
          : 'Mật khẩu mới cần tối thiểu 8 ký tự.'
      );
      return;
    }
    if (newPassword !== confirmPassword) {
      setErrorMsg(isEn ? 'Passwords do not match.' : 'Mật khẩu xác nhận chưa khớp.');
      return;
    }

    setSubmitting(true);
    try {
      let activeToken = token.trim();
      if (!useManualToken) {
        const cleanOtp = otpCode.replace(/\D/g, '');
        if (!email.trim() || cleanOtp.length !== 6) {
          setErrorMsg(
            isEn
              ? 'Enter your email and 6-digit verification code.'
              : 'Vui lòng nhập email và đủ mã xác minh 6 chữ số.'
          );
          setSubmitting(false);
          return;
        }
        const verified = await tripApi.verifyResetOtp({
          email: email.trim(),
          otp_code: cleanOtp,
        });
        activeToken = verified.reset_token;
      } else if (!activeToken) {
        setErrorMsg(isEn ? 'Reset token is required.' : 'Vui lòng nhập mã đặt lại mật khẩu.');
        setSubmitting(false);
        return;
      }

      await tripApi.resetPassword({ token: activeToken, new_password: newPassword });
      setDone(true);
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : isEn
            ? 'Failed to reset password. Code or link may be invalid or expired.'
            : 'Đặt lại mật khẩu thất bại. Mã xác minh hoặc liên kết không hợp lệ hoặc đã hết hạn.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-[calc(100vh-64px)] bg-[#faf7f2] flex items-center justify-center p-4">
      <div className="w-full max-w-[420px] rounded-[14px] border border-[#dfd7c9] bg-[#ffffff] px-7 py-8">
        <div className="flex flex-col items-center mb-6">
          <TripMateLogo size={26} />
          <h2 className="text-[22px] font-semibold text-[#182230] mt-3">
            {isEn ? 'Reset Password' : 'Đặt lại mật khẩu'}
          </h2>
          <p className="text-[13px] text-[#52606d] text-center mt-1">
            {hasUrlToken
              ? isEn
                ? 'Your email recovery link is verified. Enter your new password below.'
                : 'Liên kết khôi phục từ email đã sẵn sàng. Vui lòng nhập mật khẩu mới (tối thiểu 8 ký tự).'
              : isEn
                ? 'Enter your email + 6-digit recovery code and a new password.'
                : 'Nhập email + mã xác minh 6 chữ số từ hộp thư và mật khẩu mới.'}
          </p>
        </div>

        {done ? (
          <div className="text-center space-y-4">
            <div className="w-12 h-12 rounded-full bg-olive/10 text-olive flex items-center justify-center mx-auto">
              <CheckCircle2 className="w-6 h-6" />
            </div>
            <p className="text-[14px] font-medium text-[#182230]">
              {isEn
                ? 'Your password has been updated. You can sign in now.'
                : 'Đặt lại mật khẩu thành công. Bạn có thể đăng nhập ngay.'}
            </p>
            <button
              type="button"
              onClick={onBackToLogin}
              className="w-full h-11 rounded-[8px] bg-navy text-canvas text-[13px] font-semibold hover:bg-navy/90 transition-colors"
            >
              {isEn ? 'Back to Sign in' : 'Quay lại Đăng nhập'}
            </button>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-3">
            {!hasUrlToken && !useManualToken && (
              <>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder={isEn ? 'REGISTERED EMAIL' : 'EMAIL ĐÃ ĐĂNG KÝ'}
                  className="w-full h-11 px-4 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] focus:border-[#12305c] text-[13px] text-[#182230] focus:outline-none"
                />
                <input
                  type="text"
                  inputMode="numeric"
                  maxLength={6}
                  required
                  value={otpCode}
                  onChange={(e) => setOtpCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                  placeholder={isEn ? '6-DIGIT RECOVERY CODE' : 'MÃ XÁC MINH 6 CHỮ SỐ'}
                  className="w-full h-11 px-4 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] focus:border-[#12305c] text-[14px] font-mono font-semibold tracking-[0.2em] text-[#12305c] focus:outline-none"
                />
              </>
            )}

            {!hasUrlToken && useManualToken && (
              <input
                type="text"
                required
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder={isEn ? 'RECOVERY TOKEN' : 'TOKEN KHÔI PHỤC'}
                className="w-full h-11 px-4 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] focus:border-[#12305c] text-[13px] text-[#182230] focus:outline-none"
              />
            )}

            <input
              type="password"
              required
              minLength={8}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder={isEn ? 'NEW PASSWORD · MIN 8 CHARS' : 'MẬT KHẨU MỚI · TỐI THIỂU 8 KÝ TỰ'}
              className="w-full h-11 px-4 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] focus:border-[#12305c] text-[13px] text-[#182230] focus:outline-none"
            />
            <input
              type="password"
              required
              minLength={8}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder={isEn ? 'CONFIRM NEW PASSWORD' : 'XÁC NHẬN MẬT KHẨU MỚI'}
              className="w-full h-11 px-4 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] focus:border-[#12305c] text-[13px] text-[#182230] focus:outline-none"
            />

            {!hasUrlToken && (
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => {
                    setUseManualToken((v) => !v);
                    setErrorMsg('');
                  }}
                  className="text-[11.5px] font-medium text-navy hover:underline"
                >
                  {useManualToken
                    ? isEn
                      ? 'Use 6-digit email code instead'
                      : 'Nhập bằng mã OTP 6 số từ email'
                    : isEn
                      ? 'Have a recovery token?'
                      : 'Nhập bằng chuỗi token khôi phục'}
                </button>
              </div>
            )}

            {errorMsg && (
              <p className="text-[12px] text-terracotta font-medium text-center pt-1">{errorMsg}</p>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="w-full h-11 mt-2 rounded-[8px] bg-navy text-canvas text-[13px] font-semibold hover:bg-navy/90 transition-colors flex items-center justify-center gap-2 disabled:opacity-60"
            >
              <KeyRound className="w-4 h-4" />
              <span>
                {submitting
                  ? isEn
                    ? 'Updating...'
                    : 'Đang cập nhật...'
                  : isEn
                    ? 'Confirm New Password'
                    : 'Xác nhận mật khẩu mới'}
              </span>
            </button>

            <button
              type="button"
              onClick={onBackToLogin}
              className="w-full h-10 rounded-[8px] text-[12px] font-medium text-[#52606d] hover:text-[#182230] flex items-center justify-center gap-1.5"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>{isEn ? 'Return to Home' : 'Quay về trang chủ'}</span>
            </button>
          </form>
        )}
      </div>
    </div>
  );
};
