import React, { useState } from 'react';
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
  const [token, setToken] = useState(initialToken);
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [done, setDone] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    if (!token.trim()) {
      setErrorMsg(locale === 'en' ? 'Reset token is required.' : 'Vui lòng nhập mã đặt lại mật khẩu.');
      return;
    }
    if (newPassword.length < 8) {
      setErrorMsg(
        locale === 'en'
          ? 'New password must be at least 8 characters.'
          : 'Mật khẩu mới cần tối thiểu 8 ký tự.'
      );
      return;
    }
    if (newPassword !== confirmPassword) {
      setErrorMsg(locale === 'en' ? 'Passwords do not match.' : 'Mật khẩu xác nhận chưa khớp.');
      return;
    }
    setSubmitting(true);
    try {
      await tripApi.resetPassword({ token: token.trim(), new_password: newPassword });
      setDone(true);
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : locale === 'en'
          ? 'Failed to reset password. Token may be invalid or expired.'
          : 'Đặt lại mật khẩu thất bại. Mã token có thể không hợp lệ hoặc đã hết hạn.'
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
            {locale === 'en' ? 'Reset Password' : 'Đặt lại mật khẩu'}
          </h2>
          <p className="text-[13px] text-[#52606d] text-center mt-1">
            {locale === 'en'
              ? 'Enter your one-time recovery token and a new password (min 8 characters).'
              : 'Nhập mã khôi phục 1 lần từ email và mật khẩu mới (tối thiểu 8 ký tự).'}
          </p>
        </div>

        {done ? (
          <div className="text-center space-y-4">
            <div className="w-12 h-12 rounded-full bg-olive/10 text-olive flex items-center justify-center mx-auto">
              <CheckCircle2 className="w-6 h-6" />
            </div>
            <p className="text-[14px] font-medium text-[#182230]">
              {locale === 'en'
                ? 'Your password has been updated. You can sign in now.'
                : 'Đặt lại mật khẩu thành công. Bạn có thể đăng nhập ngay.'}
            </p>
            <button
              type="button"
              onClick={onBackToLogin}
              className="w-full h-11 rounded-[8px] bg-navy text-canvas text-[13px] font-semibold hover:bg-navy/90 transition-colors"
            >
              {locale === 'en' ? 'Back to Sign in' : 'Quay lại Đăng nhập'}
            </button>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-3">
            <input
              type="text"
              required
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder={locale === 'en' ? 'RECOVERY TOKEN' : 'MÃ KHÔI PHỤC (TOKEN)'}
              className="w-full h-11 px-4 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] focus:border-[#12305c] text-[13px] text-[#182230] focus:outline-none"
            />
            <input
              type="password"
              required
              minLength={8}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder={locale === 'en' ? 'NEW PASSWORD (MIN 8 CHARS)' : 'MẬT KHẨU MỚI (TỐI THIỂU 8 KÝ TỰ)'}
              className="w-full h-11 px-4 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] focus:border-[#12305c] text-[13px] text-[#182230] focus:outline-none"
            />
            <input
              type="password"
              required
              minLength={8}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder={locale === 'en' ? 'CONFIRM NEW PASSWORD' : 'XÁC NHẬN MẬT KHẨU MỚI'}
              className="w-full h-11 px-4 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] focus:border-[#12305c] text-[13px] text-[#182230] focus:outline-none"
            />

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
                  ? locale === 'en'
                    ? 'Updating...'
                    : 'Đang cập nhật...'
                  : locale === 'en'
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
              <span>{locale === 'en' ? 'Return to Home' : 'Quay về trang chủ'}</span>
            </button>
          </form>
        )}
      </div>
    </div>
  );
};
