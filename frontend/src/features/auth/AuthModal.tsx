import React, { useState } from 'react';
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
  const [isSignUp, setIsSignUp] = useState(initialMode === 'signup');
  const [isForgotMode, setIsForgotMode] = useState(false);
  const [devResetUrl, setDevResetUrl] = useState('');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [staySignedIn, setStaySignedIn] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');
  const [infoMsg, setInfoMsg] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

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
        setErrorMsg(
          locale === 'en' ? 'Please enter your display name.' : 'Vui lòng nhập tên hiển thị.'
        );
        return;
      }
      if (password.length < 8) {
        setErrorMsg(
          locale === 'en'
            ? 'Password must be at least 8 characters.'
            : 'Mật khẩu cần tối thiểu 8 ký tự.'
        );
        return;
      }
      if (password !== confirmPassword) {
        setErrorMsg(
          locale === 'en' ? 'Passwords do not match.' : 'Mật khẩu xác nhận chưa khớp.'
        );
        return;
      }
    }

    setIsSubmitting(true);
    try {
      let accessToken: string | undefined;
      if (isSignUp) {
        const regData = await tripApi.register({
          email: email.trim(),
          full_name: fullName.trim(),
          password,
        });
        accessToken = regData?.access_token;
        if (!accessToken) {
          // Real backend POST /auth/register returns 201 UserResponse; immediately sign in to obtain JWT + refresh cookie
          const loginData = await tripApi.login({
            email: email.trim(),
            password,
          });
          accessToken = loginData?.access_token;
        }
      } else {
        const loginData = await tripApi.login({
          email: email.trim(),
          password,
        });
        accessToken = loginData?.access_token;
      }

      const fallbackName = isSignUp
        ? fullName.trim()
        : email.split('@')[0].split('.')[0] || 'Member';
      await finalizeWithToken(accessToken, fallbackName, email.trim());
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg(
          locale === 'en'
            ? 'Cannot reach authentication server. Please verify backend is running.'
            : 'Không thể kết nối máy chủ xác thực. Vui lòng kiểm tra backend.'
        );
      }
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
      locale === 'en'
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
        locale === 'en'
          ? 'Facebook OAuth requires VITE_FACEBOOK_APP_ID configured in frontend/.env.'
          : 'Đăng nhập Facebook OAuth cần cấu hình VITE_FACEBOOK_APP_ID trong frontend/.env.'
      );
      return;
    }

    // Use standard OAuth2 Authorization Code popup flow (works on both http://localhost and https://)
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
          data.error ||
            (locale === 'en' ? 'Facebook Sign-In failed.' : 'Đăng nhập Facebook thất bại.')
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

  const handleForgotPassword = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    setErrorMsg('');
    setInfoMsg('');
    setDevResetUrl('');
    if (!email.trim()) {
      setErrorMsg(
        locale === 'en'
          ? 'Please enter your email address.'
          : 'Vui lòng nhập email của bạn.'
      );
      return;
    }
    setIsSubmitting(true);
    try {
      const res = await tripApi.forgotPassword({ email: email.trim() });
      setInfoMsg(
        res?.message ||
          (locale === 'en'
            ? `Recovery instructions sent to ${email.trim()} if registered.`
            : `Nếu ${email.trim()} đã đăng ký, hướng dẫn đặt lại mật khẩu đã được gửi.`)
      );
      if (res?.dev_reset_token) {
        setDevResetUrl(`/reset-password?token=${encodeURIComponent(res.dev_reset_token)}`);
      }
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : locale === 'en'
          ? `Cannot reach backend right now to send recovery link to ${email.trim()}.`
          : `Chưa kết nối được backend để gửi email khôi phục tới ${email.trim()}.`
      );
    } finally {
      setIsSubmitting(false);
    }
  };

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
            {isForgotMode
              ? locale === 'en'
                ? 'Reset Password'
                : 'Quên mật khẩu'
              : isSignUp
                ? t('auth.signupTitle')
                : t('auth.loginTitle')}
          </h3>
          {isForgotMode && (
            <p className="text-[12.5px] text-[#52606d] text-center mt-1.5">
              {locale === 'en'
                ? 'Enter your registered email to receive a one-time reset link.'
                : 'Nhập email đã đăng ký để nhận liên kết đặt lại mật khẩu.'}
            </p>
          )}
        </div>

        {isForgotMode ? (
          <form onSubmit={handleForgotPassword} className="space-y-3">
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
            {infoMsg && (
              <div className="text-[12px] text-[#182230] bg-[#ebe3d5]/60 px-3 py-2.5 rounded-[8px] space-y-2">
                <p>{infoMsg}</p>
                {devResetUrl && (
                  <button
                    type="button"
                    onClick={() => {
                      window.history.pushState({}, '', devResetUrl);
                      window.dispatchEvent(new PopStateEvent('popstate'));
                      onClose();
                    }}
                    className="w-full h-9 rounded-[7px] bg-navy text-canvas text-[12.5px] font-semibold hover:bg-navy/90 transition-colors"
                  >
                    {locale === 'en' ? 'Reset password now' : 'Đặt lại mật khẩu ngay'}
                  </button>
                )}
              </div>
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
                : locale === 'en'
                  ? 'Send recovery link'
                  : 'Gửi liên kết khôi phục'}
            </button>

            <div className="pt-2 flex justify-center">
              <button
                type="button"
                onClick={() => {
                  setIsForgotMode(false);
                  setErrorMsg('');
                  setInfoMsg('');
                  setDevResetUrl('');
                }}
                className="tm-menu-item px-2 py-1 rounded-[6px] text-[11px] font-semibold tracking-wider uppercase text-[#6b7a88] hover:text-ink"
              >
                {locale === 'en' ? 'Back to Sign in' : 'Quay lại Đăng nhập'}
              </button>
            </div>
          </form>
        ) : (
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
                <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" />
                <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" />
                <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z" />
                <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z" />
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
            <p className="text-[12px] text-terracotta font-medium text-center pt-1">{errorMsg}</p>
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
                setDevResetUrl('');
                setIsForgotMode(true);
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
