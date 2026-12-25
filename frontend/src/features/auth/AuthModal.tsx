import React, { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import { TripMateLogo } from '../../components/TripMateLogo';
import { useTranslation } from '../../i18n/context.ts';
import { ApiError, setAuthToken, tripApi } from '../../lib/apiClient';
import type { UserResponse } from '../../types/index';

export interface AuthSuccessPayload {
  name: string;
  email: string;
  user?: UserResponse;
}

interface AuthModalProps {
  initialMode?: 'login' | 'signup';
  onClose: () => void;
  onSuccess: (account: AuthSuccessPayload) => void;
}

type AuthStep =
  | 'form'
  | 'verify-signup'
  | 'forgot-email'
  | 'forgot-otp'
  | 'forgot-new-password';

declare global {
  interface Window {
    google?: {
      accounts?: {
        id?: {
          initialize: (cfg: {
            client_id: string;
            callback: (resp: { credential?: string }) => void;
          }) => void;
          prompt: () => void;
        };
      };
    };
    FB?: {
      init: (cfg: { appId: string; cookie: boolean; xfbml: boolean; version: string }) => void;
      login: (
        cb: (resp: { authResponse?: { accessToken?: string } }) => void,
        opts?: { scope?: string }
      ) => void;
    };
  }
}

export const AuthModal: React.FC<AuthModalProps> = ({
  initialMode = 'login',
  onClose,
  onSuccess,
}) => {
  const { t, locale } = useTranslation();
  const isEn = locale === 'en';
  const [isSignUp, setIsSignUp] = useState(initialMode === 'signup');
  const [step, setStep] = useState<AuthStep>('form');

  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');

  const [otpCode, setOtpCode] = useState('');
  const [verifiedResetToken, setVerifiedResetToken] = useState('');
  const [newResetPassword, setNewResetPassword] = useState('');
  const [confirmResetPassword, setConfirmResetPassword] = useState('');
  const [resendCooldown, setResendCooldown] = useState(0);

  const [staySignedIn, setStaySignedIn] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');
  const [infoMsg, setInfoMsg] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    if (resendCooldown <= 0) return;
    const timer = window.setInterval(() => {
      setResendCooldown((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [resendCooldown]);

  const canSubmit = isSignUp
    ? Boolean(fullName.trim() && email.trim() && password.trim() && confirmPassword.trim())
    : Boolean(email.trim() && password.trim());

  const finalizeWithToken = async (
    accessToken: string | undefined,
    fallbackName: string,
    fallbackEmail: string
  ) => {
    if (accessToken) {
      setAuthToken(accessToken, staySignedIn);
    }
    let me: UserResponse | undefined;
    try {
      me = await tripApi.getMe();
    } catch {
      // Fallback gracefully if /users/me is unavailable
    }
    onSuccess({
      name: me?.full_name || fallbackName,
      email: me?.email || fallbackEmail,
      user: me,
    });
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    setInfoMsg('');
    if (!email.trim() || !password.trim()) return;

    if (isSignUp) {
      if (!fullName.trim()) {
        setErrorMsg(isEn ? 'Please enter your display name.' : 'Vui lòng nhập tên hiển thị.');
        return;
      }
      if (password.length < 8) {
        setErrorMsg(
          isEn
            ? 'Password must be at least 8 characters.'
            : 'Mật khẩu cần tối thiểu 8 ký tự.'
        );
        return;
      }
      if (password !== confirmPassword) {
        setErrorMsg(isEn ? 'Passwords do not match.' : 'Mật khẩu xác nhận chưa khớp.');
        return;
      }
    }

    setIsSubmitting(true);
    try {
      if (isSignUp) {
        const regData = await tripApi.register({
          email: email.trim(),
          full_name: fullName.trim(),
          password,
        });
        if (regData?.access_token) {
          await finalizeWithToken(regData.access_token, fullName.trim(), email.trim());
          return;
        }
        if (regData?.is_email_verified === false) {
          setOtpCode('');
          setResendCooldown(60);
          setInfoMsg(
            isEn
              ? `We sent a 6-digit verification code to ${email.trim()}.`
              : `Mã xác minh 6 chữ số đã được gửi tới ${email.trim()}.`
          );
          setStep('verify-signup');
          return;
        }
        const loginData = await tripApi.login({
          email: email.trim(),
          password,
        });
        await finalizeWithToken(loginData?.access_token, fullName.trim(), email.trim());
        return;
      }

      const loginData = await tripApi.login({
        email: email.trim(),
        password,
      });
      const fallbackName = email.split('@')[0].split('.')[0] || 'Member';
      await finalizeWithToken(loginData?.access_token, fallbackName, email.trim());
    } catch (err) {
      if (err instanceof ApiError) {
        if (!isSignUp && err.status === 403) {
          setOtpCode('');
          setResendCooldown(60);
          setInfoMsg(err.message);
          setStep('verify-signup');
          return;
        }
        setErrorMsg(err.message);
      } else {
        setErrorMsg(
          isEn
            ? 'Cannot reach authentication server. Please verify backend is running.'
            : 'Không thể kết nối máy chủ xác thực. Vui lòng kiểm tra backend.'
        );
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleVerifySignupOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    const cleanOtp = otpCode.replace(/\D/g, '');
    if (cleanOtp.length !== 6) {
      setErrorMsg(
        isEn ? 'Please enter the 6-digit verification code.' : 'Vui lòng nhập đủ mã xác minh 6 chữ số.'
      );
      return;
    }
    setIsSubmitting(true);
    try {
      const tokenData = await tripApi.verifyEmailOtp({
        email: email.trim(),
        otp_code: cleanOtp,
      });
      const fallbackName =
        fullName.trim() || email.split('@')[0].split('.')[0] || 'Member';
      await finalizeWithToken(tokenData?.access_token, fallbackName, email.trim());
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : isEn
            ? 'Verification failed. Please check the code and try again.'
            : 'Xác minh email thất bại. Vui lòng kiểm tra lại mã.'
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleResendSignupOtp = async () => {
    if (resendCooldown > 0 || isSubmitting || !email.trim()) return;
    setErrorMsg('');
    setInfoMsg('');
    setIsSubmitting(true);
    try {
      const res = await tripApi.resendVerificationOtp({ email: email.trim() });
      setResendCooldown(60);
      setOtpCode('');
      setInfoMsg(
        res?.message ||
          (isEn
            ? `Sent a new 6-digit code to ${email.trim()}.`
            : `Đã gửi lại mã xác minh 6 chữ số tới ${email.trim()}.`)
      );
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : isEn
            ? 'Could not resend verification code.'
            : 'Không thể gửi lại mã xác minh lúc này.'
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleGoogleLogin = () => {
    setErrorMsg('');
    setInfoMsg('');
    const googleClientId = import.meta.env.VITE_GOOGLE_CLIENT_ID;
    if (googleClientId && window.google?.accounts?.id) {
      window.google.accounts.id.initialize({
        client_id: googleClientId,
        callback: async ({ credential }) => {
          if (!credential) return;
          setIsSubmitting(true);
          try {
            const data = await tripApi.loginWithGoogle({ id_token: credential });
            await finalizeWithToken(
              data?.access_token,
              data?.user?.full_name || 'Google User',
              data?.user?.email || ''
            );
          } catch (err) {
            setErrorMsg(err instanceof ApiError ? err.message : 'Google Sign-In failed.');
          } finally {
            setIsSubmitting(false);
          }
        },
      });
      window.google.accounts.id.prompt();
      return;
    }

    setInfoMsg(
      isEn
        ? 'Google OAuth requires VITE_GOOGLE_CLIENT_ID configured in frontend/.env.'
        : 'Đăng nhập Google OAuth cần cấu hình VITE_GOOGLE_CLIENT_ID trong frontend/.env.'
    );
  };

  const handleFacebookLogin = () => {
    setErrorMsg('');
    setInfoMsg('');
    const fbAppId = import.meta.env.VITE_FACEBOOK_APP_ID;
    if (!fbAppId) {
      setInfoMsg(
        isEn
          ? 'Facebook OAuth requires VITE_FACEBOOK_APP_ID configured in frontend/.env.'
          : 'Đăng nhập Facebook OAuth cần cấu hình VITE_FACEBOOK_APP_ID trong frontend/.env.'
      );
      return;
    }

    const width = 560;
    const height = 660;
    const left = Math.max(0, Math.round(window.screenX + (window.outerWidth - width) / 2));
    const top = Math.max(0, Math.round(window.screenY + (window.outerHeight - height) / 2));
    const popup = window.open(
      '/api/v1/auth/facebook/start',
      'tripmate_facebook_oauth',
      `width=${width},height=${height},left=${left},top=${top},menubar=no,toolbar=no,status=no`
    );

    if (!popup) {
      window.location.href = '/api/v1/auth/facebook/start';
      return;
    }

    setIsSubmitting(true);
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data as
        | {
            type?: string;
            access_token?: string;
            error?: string;
            user?: { full_name?: string; email?: string };
          }
        | undefined;
      if (!data || data.type !== 'tripmate:facebook-oauth') return;

      window.removeEventListener('message', onMessage);
      window.clearInterval(pollClosed);

      if (data.error || !data.access_token) {
        setIsSubmitting(false);
        setErrorMsg(
          data.error || (isEn ? 'Facebook Sign-In failed.' : 'Đăng nhập Facebook thất bại.')
        );
        return;
      }

      finalizeWithToken(
        data.access_token,
        data.user?.full_name || 'Facebook User',
        data.user?.email || ''
      )
        .catch((err) => {
          setErrorMsg(err instanceof ApiError ? err.message : 'Facebook Sign-In failed.');
        })
        .finally(() => setIsSubmitting(false));
    };

    window.addEventListener('message', onMessage);
    const pollClosed = window.setInterval(() => {
      if (popup.closed) {
        window.clearInterval(pollClosed);
        window.removeEventListener('message', onMessage);
        setIsSubmitting(false);
      }
    }, 400);
  };

  const handleRequestResetOtp = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    setErrorMsg('');
    setInfoMsg('');
    if (!email.trim()) {
      setErrorMsg(isEn ? 'Please enter your email address.' : 'Vui lòng nhập email của bạn.');
      return;
    }
    setIsSubmitting(true);
    try {
      await tripApi.forgotPassword({ email: email.trim() });
      setOtpCode('');
      setVerifiedResetToken('');
      setResendCooldown(60);
      setInfoMsg(
        isEn
          ? `If ${email.trim()} is registered with email & password, a 6-digit code and reset link have been sent.`
          : `Nếu ${email.trim()} đăng ký bằng mật khẩu, mã xác minh 6 chữ số và liên kết khôi phục đã được gửi vào hộp thư.`
      );
      setStep('forgot-otp');
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : isEn
            ? `Cannot reach backend right now to send recovery code to ${email.trim()}.`
            : `Chưa kết nối được backend để gửi mã khôi phục tới ${email.trim()}.`
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleVerifyResetOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    const cleanOtp = otpCode.replace(/\D/g, '');
    if (cleanOtp.length !== 6) {
      setErrorMsg(
        isEn ? 'Please enter the 6-digit recovery code.' : 'Vui lòng nhập đủ mã xác minh 6 chữ số.'
      );
      return;
    }
    setIsSubmitting(true);
    try {
      const res = await tripApi.verifyResetOtp({
        email: email.trim(),
        otp_code: cleanOtp,
      });
      setVerifiedResetToken(res.reset_token);
      setNewResetPassword('');
      setConfirmResetPassword('');
      setInfoMsg(
        res.message ||
          (isEn
            ? 'Code verified. Please enter your new password.'
            : 'Xác minh mã thành công. Vui lòng tạo mật khẩu mới.')
      );
      setStep('forgot-new-password');
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : isEn
            ? 'Invalid or expired verification code.'
            : 'Mã xác minh không hợp lệ hoặc đã hết hạn.'
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleConfirmNewPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    if (newResetPassword.length < 8) {
      setErrorMsg(
        isEn
          ? 'New password must be at least 8 characters.'
          : 'Mật khẩu mới cần tối thiểu 8 ký tự.'
      );
      return;
    }
    if (newResetPassword !== confirmResetPassword) {
      setErrorMsg(isEn ? 'Passwords do not match.' : 'Mật khẩu xác nhận chưa khớp.');
      return;
    }
    setIsSubmitting(true);
    try {
      await tripApi.resetPassword({
        token: verifiedResetToken,
        new_password: newResetPassword,
      });
      setPassword('');
      setConfirmPassword('');
      setOtpCode('');
      setVerifiedResetToken('');
      setNewResetPassword('');
      setConfirmResetPassword('');
      setIsSignUp(false);
      setStep('form');
      setInfoMsg(
        isEn
          ? 'Password updated successfully! You can sign in with your new password.'
          : 'Đặt lại mật khẩu thành công! Bạn có thể đăng nhập bằng mật khẩu mới.'
      );
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : isEn
            ? 'Failed to update password. Please request a new code.'
            : 'Không thể đặt lại mật khẩu. Vui lòng yêu cầu gửi lại mã mới.'
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const modalTitle =
    step === 'verify-signup'
      ? isEn
        ? 'Verify Your Email'
        : 'Xác minh Email'
      : step === 'forgot-email'
        ? isEn
          ? 'Forgot Password'
          : 'Quên mật khẩu'
        : step === 'forgot-otp'
          ? isEn
            ? 'Enter Recovery Code'
            : 'Nhập mã khôi phục'
          : step === 'forgot-new-password'
            ? isEn
              ? 'Create New Password'
              : 'Tạo mật khẩu mới'
            : isSignUp
              ? t('auth.signupTitle')
              : t('auth.loginTitle');

  const modalSubtitle =
    step === 'verify-signup'
      ? isEn
        ? `Enter the 6-digit code sent to ${email.trim()} (valid for 15 minutes).`
        : `Nhập mã 6 chữ số vừa gửi tới ${email.trim()} (hiệu lực 15 phút).`
      : step === 'forgot-email'
        ? isEn
          ? 'Enter your registered email to receive a 6-digit verification code and recovery link.'
          : 'Nhập email đã đăng ký để nhận mã xác minh 6 chữ số và liên kết đặt lại mật khẩu.'
        : step === 'forgot-otp'
          ? isEn
            ? `Check ${email.trim()} for your 6-digit recovery code.`
            : `Kiểm tra hộp thư ${email.trim()} và nhập mã xác minh 6 chữ số.`
          : step === 'forgot-new-password'
            ? isEn
              ? 'Choose a strong new password with at least 8 characters.'
              : 'Nhập mật khẩu mới tối thiểu 8 ký tự cho tài khoản của bạn.'
            : '';

  return (
    <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-[#faf7f2] w-full max-w-[400px] rounded-[14px] border border-[#dfd7c9] px-7 py-8 relative">
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="tm-menu-item absolute top-4 right-4 p-1.5 rounded-[8px] text-[#52606d] hover:text-[#182230]"
        >
          <X className="w-4 h-4" />
        </button>

        <div className="flex flex-col items-center mb-6">
          <TripMateLogo size={26} />
          <h3 className="text-[24px] font-semibold text-[#182230] tracking-tight text-center mt-2.5">
            {modalTitle}
          </h3>
          {modalSubtitle && (
            <p className="text-[12.5px] text-[#52606d] text-center mt-1.5 leading-relaxed">
              {modalSubtitle}
            </p>
          )}
        </div>

        {step === 'verify-signup' && (
          <form onSubmit={handleVerifySignupOtp} className="space-y-3">
            <input
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              required
              value={otpCode}
              onChange={(e) => setOtpCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
              placeholder="000000"
              className="w-full h-12 px-4 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] focus:border-[#12305c] text-center text-[22px] font-mono font-bold tracking-[0.35em] text-[#12305c] placeholder:text-[#c7bfb1] focus:outline-none transition-colors"
            />

            {errorMsg && (
              <p className="text-[12px] text-[#c45a3c] bg-[#c45a3c]/8 px-3 py-2 rounded-[8px]">
                {errorMsg}
              </p>
            )}
            {infoMsg && (
              <p className="text-[12px] text-[#182230] bg-[#ebe3d5]/60 px-3 py-2 rounded-[8px]">
                {infoMsg}
              </p>
            )}

            <button
              type="submit"
              disabled={isSubmitting || otpCode.replace(/\D/g, '').length !== 6}
              className={`w-full h-11 rounded-[8px] text-[13.5px] font-semibold flex items-center justify-center transition-colors ${
                isSubmitting
                  ? 'bg-navy/80 text-canvas cursor-wait'
                  : otpCode.replace(/\D/g, '').length === 6
                    ? 'bg-navy text-canvas hover:bg-navy/90'
                    : 'bg-[#ebe3d5] text-[#6b7a88]'
              }`}
            >
              {isSubmitting
                ? t('auth.submitting')
                : isEn
                  ? 'Verify & Sign In'
                  : 'Xác minh & Đăng nhập'}
            </button>

            <div className="pt-1 flex items-center justify-between gap-2">
              <button
                type="button"
                disabled={resendCooldown > 0 || isSubmitting}
                onClick={handleResendSignupOtp}
                className="text-[12px] font-semibold text-navy hover:underline disabled:text-[#6b7a88] disabled:no-underline"
              >
                {resendCooldown > 0
                  ? isEn
                    ? `Resend code (${resendCooldown}s)`
                    : `Gửi lại mã (${resendCooldown}s)`
                  : isEn
                    ? 'Resend code'
                    : 'Gửi lại mã'}
              </button>

              <button
                type="button"
                onClick={() => {
                  setStep('form');
                  setOtpCode('');
                  setErrorMsg('');
                  setInfoMsg('');
                }}
                className="text-[12px] font-medium text-[#52606d] hover:text-[#182230]"
              >
                {isEn ? 'Change email' : 'Đổi email'}
              </button>
            </div>
          </form>
        )}

        {step === 'forgot-email' && (
          <form onSubmit={handleRequestResetOtp} className="space-y-3">
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder={t('auth.email').toUpperCase()}
              className="w-full h-11 px-4 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] hover:border-[#12305c]/40 focus:border-[#12305c] text-[13px] font-medium text-[#182230] placeholder:text-[11px] placeholder:font-semibold placeholder:tracking-wider placeholder:text-[#6b7a88] focus:outline-none transition-colors"
            />

            {errorMsg && (
              <p className="text-[12px] text-[#c45a3c] bg-[#c45a3c]/8 px-3 py-2 rounded-[8px]">
                {errorMsg}
              </p>
            )}

            <button
              type="submit"
              disabled={isSubmitting || !email.trim()}
              className={`w-full h-11 rounded-[8px] text-[13.5px] font-semibold flex items-center justify-center transition-colors ${
                isSubmitting
                  ? 'bg-navy/80 text-canvas cursor-wait'
                  : email.trim()
                    ? 'bg-navy text-canvas hover:bg-navy/90'
                    : 'bg-[#ebe3d5] text-[#6b7a88]'
              }`}
            >
              {isSubmitting
                ? t('auth.submitting')
                : isEn
                  ? 'Send 6-digit verification code'
                  : 'Gửi mã xác minh 6 chữ số'}
            </button>

            <div className="pt-2 flex justify-center">
              <button
                type="button"
                onClick={() => {
                  setStep('form');
                  setErrorMsg('');
                  setInfoMsg('');
                }}
                className="tm-menu-item px-2 py-1 rounded-[6px] text-[11px] font-semibold tracking-wider uppercase text-[#6b7a88] hover:text-ink"
              >
                {isEn ? 'Back to Sign in' : 'Quay lại Đăng nhập'}
              </button>
            </div>
          </form>
        )}

        {step === 'forgot-otp' && (
          <form onSubmit={handleVerifyResetOtp} className="space-y-3">
            <input
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              required
              value={otpCode}
              onChange={(e) => setOtpCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
              placeholder="000000"
              className="w-full h-12 px-4 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] focus:border-[#12305c] text-center text-[22px] font-mono font-bold tracking-[0.35em] text-[#12305c] placeholder:text-[#c7bfb1] focus:outline-none transition-colors"
            />

            {errorMsg && (
              <p className="text-[12px] text-[#c45a3c] bg-[#c45a3c]/8 px-3 py-2 rounded-[8px]">
                {errorMsg}
              </p>
            )}
            {infoMsg && (
              <p className="text-[12px] text-[#182230] bg-[#ebe3d5]/60 px-3 py-2 rounded-[8px]">
                {infoMsg}
              </p>
            )}

            <button
              type="submit"
              disabled={isSubmitting || otpCode.replace(/\D/g, '').length !== 6}
              className={`w-full h-11 rounded-[8px] text-[13.5px] font-semibold flex items-center justify-center transition-colors ${
                isSubmitting
                  ? 'bg-navy/80 text-canvas cursor-wait'
                  : otpCode.replace(/\D/g, '').length === 6
                    ? 'bg-navy text-canvas hover:bg-navy/90'
                    : 'bg-[#ebe3d5] text-[#6b7a88]'
              }`}
            >
              {isSubmitting
                ? t('auth.submitting')
                : isEn
                  ? 'Verify code'
                  : 'Xác minh mã'}
            </button>

            <div className="pt-1 flex items-center justify-between gap-2">
              <button
                type="button"
                disabled={resendCooldown > 0 || isSubmitting}
                onClick={() => void handleRequestResetOtp()}
                className="text-[12px] font-semibold text-navy hover:underline disabled:text-[#6b7a88] disabled:no-underline"
              >
                {resendCooldown > 0
                  ? isEn
                    ? `Resend code (${resendCooldown}s)`
                    : `Gửi lại mã (${resendCooldown}s)`
                  : isEn
                    ? 'Resend code'
                    : 'Gửi lại mã'}
              </button>

              <button
                type="button"
                onClick={() => {
                  setStep('forgot-email');
                  setOtpCode('');
                  setErrorMsg('');
                  setInfoMsg('');
                }}
                className="text-[12px] font-medium text-[#52606d] hover:text-[#182230]"
              >
                {isEn ? 'Change email' : 'Đổi email'}
              </button>
            </div>
          </form>
        )}

        {step === 'forgot-new-password' && (
          <form onSubmit={handleConfirmNewPassword} className="space-y-3">
            <input
              type="password"
              required
              minLength={8}
              value={newResetPassword}
              onChange={(e) => setNewResetPassword(e.target.value)}
              placeholder={isEn ? 'NEW PASSWORD · MIN 8 CHARS' : 'MẬT KHẨU MỚI · TỐI THIỂU 8 KÝ TỰ'}
              className="w-full h-11 px-4 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] focus:border-[#12305c] text-[13px] font-medium text-[#182230] placeholder:text-[11px] placeholder:font-semibold placeholder:tracking-wider placeholder:text-[#6b7a88] focus:outline-none transition-colors"
            />
            <input
              type="password"
              required
              minLength={8}
              value={confirmResetPassword}
              onChange={(e) => setConfirmResetPassword(e.target.value)}
              placeholder={isEn ? 'CONFIRM NEW PASSWORD' : 'XÁC NHẬN MẬT KHẨU MỚI'}
              className="w-full h-11 px-4 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] focus:border-[#12305c] text-[13px] font-medium text-[#182230] placeholder:text-[11px] placeholder:font-semibold placeholder:tracking-wider placeholder:text-[#6b7a88] focus:outline-none transition-colors"
            />

            {errorMsg && (
              <p className="text-[12px] text-[#c45a3c] bg-[#c45a3c]/8 px-3 py-2 rounded-[8px]">
                {errorMsg}
              </p>
            )}
            {infoMsg && (
              <p className="text-[12px] text-[#182230] bg-[#ebe3d5]/60 px-3 py-2 rounded-[8px]">
                {infoMsg}
              </p>
            )}

            <button
              type="submit"
              disabled={isSubmitting || !newResetPassword || !confirmResetPassword}
              className="w-full h-11 rounded-[8px] bg-navy text-canvas hover:bg-navy/90 text-[13.5px] font-semibold flex items-center justify-center transition-colors disabled:opacity-60"
            >
              {isSubmitting
                ? t('auth.submitting')
                : isEn
                  ? 'Update Password'
                  : 'Đặt lại mật khẩu'}
            </button>
          </form>
        )}

        {step === 'form' && (
          <>
            <form onSubmit={handleSubmit} className="space-y-3">
              {isSignUp && (
                <input
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder={t('auth.displayName').toUpperCase()}
                  className="w-full h-11 px-4 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] hover:border-[#12305c]/40 focus:border-[#12305c] text-[13px] font-medium text-[#182230] placeholder:text-[11px] placeholder:font-semibold placeholder:tracking-wider placeholder:text-[#6b7a88] focus:outline-none transition-colors"
                />
              )}

              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder={t('auth.email').toUpperCase()}
                className="w-full h-11 px-4 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] hover:border-[#12305c]/40 focus:border-[#12305c] text-[13px] font-medium text-[#182230] placeholder:text-[11px] placeholder:font-semibold placeholder:tracking-wider placeholder:text-[#6b7a88] focus:outline-none transition-colors"
              />

              <input
                type="password"
                required
                minLength={isSignUp ? 8 : undefined}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={t('auth.password').toUpperCase()}
                className="w-full h-11 px-4 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] hover:border-[#12305c]/40 focus:border-[#12305c] text-[13px] font-medium text-[#182230] placeholder:text-[11px] placeholder:font-semibold placeholder:tracking-wider placeholder:text-[#6b7a88] focus:outline-none transition-colors"
              />

              {isSignUp && (
                <input
                  type="password"
                  required
                  minLength={8}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder={t('auth.confirmPassword').toUpperCase()}
                  className="w-full h-11 px-4 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] hover:border-[#12305c]/40 focus:border-[#12305c] text-[13px] font-medium text-[#182230] placeholder:text-[11px] placeholder:font-semibold placeholder:tracking-wider placeholder:text-[#6b7a88] focus:outline-none transition-colors"
                />
              )}

              <div className="pt-1 grid grid-cols-2 gap-2.5">
                <button
                  type="button"
                  onClick={handleGoogleLogin}
                  disabled={isSubmitting}
                  className="h-10 rounded-[8px] border border-[#dfd7c9] bg-[#ffffff] hover:bg-[#f4efe6] hover:border-[#12305c]/30 text-[13px] font-medium text-[#182230] flex items-center justify-center gap-2 transition-colors"
                >
                  <svg className="w-4 h-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
                    <path
                      fill="#4285F4"
                      d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
                    />
                    <path
                      fill="#34A853"
                      d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
                    />
                    <path
                      fill="#FBBC05"
                      d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
                    />
                    <path
                      fill="#EA4335"
                      d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
                    />
                  </svg>
                  <span>{t('auth.googleBtn')}</span>
                </button>

                <button
                  type="button"
                  onClick={handleFacebookLogin}
                  disabled={isSubmitting}
                  className="h-10 rounded-[8px] border border-[#dfd7c9] bg-[#ffffff] hover:bg-[#f4efe6] hover:border-[#12305c]/30 text-[13px] font-medium text-[#182230] flex items-center justify-center gap-2 transition-colors"
                >
                  <svg className="w-4 h-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
                    <path
                      fill="#1877F2"
                      d="M24 12.073c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z"
                    />
                  </svg>
                  <span>{t('auth.facebookBtn')}</span>
                </button>
              </div>

              <label className="flex items-center gap-2.5 pt-1 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={staySignedIn}
                  onChange={(e) => setStaySignedIn(e.target.checked)}
                  className="w-4 h-4 rounded-[4px] accent-[#12305c]"
                />
                <span className="text-[13px] font-medium text-ink">{t('auth.staySignedIn')}</span>
              </label>

              {errorMsg && (
                <p className="text-[12px] text-terracotta font-medium text-center pt-1">
                  {errorMsg}
                </p>
              )}
              {infoMsg && (
                <p className="text-[12px] text-navy font-medium text-center pt-1">{infoMsg}</p>
              )}

              <div className="pt-3 pb-1">
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className={`w-full h-11 rounded-[8px] text-[13.5px] font-semibold flex items-center justify-center transition-colors ${
                    isSubmitting
                      ? 'bg-navy/80 text-canvas cursor-wait'
                      : canSubmit
                        ? 'bg-navy text-canvas hover:bg-navy/90'
                        : 'bg-[#ebe3d5] text-[#6b7a88] hover:bg-[#e3dac9]'
                  }`}
                >
                  {isSubmitting
                    ? t('auth.submitting')
                    : isSignUp
                      ? t('auth.signupSubmit')
                      : t('auth.loginSubmit')}
                </button>
              </div>
            </form>

            <div className="mt-4 flex flex-col items-center gap-1.5">
              {!isSignUp && (
                <button
                  type="button"
                  onClick={() => {
                    setErrorMsg('');
                    setInfoMsg('');
                    setOtpCode('');
                    setStep('forgot-email');
                  }}
                  className="tm-menu-item px-2 py-1 rounded-[6px] text-[11px] font-semibold tracking-wider uppercase text-[#6b7a88] hover:text-ink"
                >
                  {t('auth.cantSignIn')}
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  setErrorMsg('');
                  setInfoMsg('');
                  setIsSignUp(!isSignUp);
                }}
                className="tm-menu-item px-2 py-1 rounded-[6px] text-[11px] font-semibold tracking-wider uppercase text-[#6b7a88] hover:text-ink"
              >
                {isSignUp ? t('auth.switchLogin') : t('auth.switchSignup')}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
};
