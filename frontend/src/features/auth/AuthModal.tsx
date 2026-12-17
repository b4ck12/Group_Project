import React, { useState } from 'react';
import { ArrowRight, X } from 'lucide-react';
import { TripMateLogo } from '../../components/TripMateLogo';
import { useTranslation } from '../../i18n/context.ts';
import { ApiError, setAuthToken, tripApi } from '../../lib/apiClient';

interface AuthModalProps {
  initialMode?: 'login' | 'signup';
  onClose: () => void;
  onSuccess: (account: { name: string; email: string }) => void;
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
  }
}

export const AuthModal: React.FC<AuthModalProps> = ({
  initialMode = 'login',
  onClose,
  onSuccess,
}) => {
  const { t, locale } = useTranslation();
  const [isSignUp, setIsSignUp] = useState(initialMode === 'signup');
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

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    setInfoMsg('');
    if (!email.trim() || !password.trim()) return;
    if (isSignUp) {
      if (!fullName.trim()) {
        setErrorMsg(locale === 'en' ? 'Please enter your display name.' : 'Vui lòng nhập tên hiển thị.');
        return;
      }
      if (password.length < 6) {
        setErrorMsg(locale === 'en' ? 'Password must be at least 6 characters.' : 'Mật khẩu cần ít nhất 6 ký tự.');
        return;
      }
      if (password !== confirmPassword) {
        setErrorMsg(locale === 'en' ? 'Passwords do not match.' : 'Mật khẩu xác nhận chưa khớp.');
        return;
      }
    }

    setIsSubmitting(true);
    try {
      const data = isSignUp
        ? await tripApi.register({
            email: email.trim(),
            full_name: fullName.trim(),
            password,
          })
        : await tripApi.login({
            email: email.trim(),
            password,
          });

      if (data?.access_token && staySignedIn) {
        setAuthToken(data.access_token);
      }

      const resolvedName =
        data?.user?.full_name ||
        (isSignUp ? fullName.trim() : email.split('@')[0].split('.')[0] || 'Member');
      onSuccess({
        name: resolvedName,
        email: data?.user?.email || email.trim(),
      });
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
            if (data?.access_token && staySignedIn) {
              setAuthToken(data.access_token);
            }
            onSuccess({
              name: data?.user?.full_name || 'Google User',
              email: data?.user?.email || '',
            });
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

  const handleForgotPassword = async () => {
    setErrorMsg('');
    setInfoMsg('');
    if (!email.trim()) {
      setInfoMsg(
        locale === 'en'
          ? 'Enter your email above, then click again to receive a recovery link.'
          : 'Nhập email của bạn ở trên rồi bấm lại để nhận liên kết khôi phục.'
      );
      return;
    }
    try {
      await tripApi.forgotPassword({ email: email.trim() });
      setInfoMsg(
        locale === 'en'
          ? `Recovery instructions sent to ${email.trim()} if registered.`
          : `Nếu ${email.trim()} đã đăng ký, hướng dẫn đặt lại mật khẩu đã được gửi.`
      );
    } catch {
      setInfoMsg(
        locale === 'en'
          ? `Cannot reach backend right now to send recovery link to ${email.trim()}.`
          : `Chưa kết nối được backend để gửi email khôi phục tới ${email.trim()}.`
      );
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
            {isSignUp ? t('auth.signupTitle') : t('auth.loginTitle')}
          </h3>
        </div>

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
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder={t('auth.password').toUpperCase()}
            className="w-full h-11 px-4 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] hover:border-[#12305c]/40 focus:border-[#12305c] text-[13px] font-medium text-[#182230] placeholder:text-[11px] placeholder:font-semibold placeholder:tracking-wider placeholder:text-[#6b7a88] focus:outline-none transition-colors"
          />

          {isSignUp && (
            <input
              type="password"
              required
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder={t('auth.confirmPassword').toUpperCase()}
              className="w-full h-11 px-4 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] hover:border-[#12305c]/40 focus:border-[#12305c] text-[13px] font-medium text-[#182230] placeholder:text-[11px] placeholder:font-semibold placeholder:tracking-wider placeholder:text-[#6b7a88] focus:outline-none transition-colors"
            />
          )}

          <div className="pt-1">
            <button
              type="button"
              onClick={handleGoogleLogin}
              className="w-full h-10 rounded-[8px] border border-[#dfd7c9] bg-[#ffffff] hover:bg-[#f4efe6] hover:border-[#12305c]/30 text-[13px] font-medium text-[#182230] flex items-center justify-center gap-2 transition-colors"
            >
              <svg className="w-4 h-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
                <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" />
                <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" />
                <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z" />
                <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z" />
              </svg>
              <span>{t('auth.googleBtn')}</span>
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

          <div className="pt-4 pb-2 flex justify-center">
            <button
              type="submit"
              disabled={isSubmitting}
              aria-label={isSignUp ? t('auth.signupSubmit') : t('auth.loginSubmit')}
              className={`w-14 h-14 rounded-[16px] flex items-center justify-center transition-all ${
                canSubmit
                  ? 'bg-navy text-canvas hover:bg-navy/90'
                  : 'bg-pureWhite border-2 border-[#dfd7c9] text-[#9aa5b1]'
              }`}
            >
              <ArrowRight className="w-5 h-5" />
            </button>
          </div>
        </form>

        <div className="mt-4 flex flex-col items-center gap-1.5">
          {!isSignUp && (
            <button
              type="button"
              onClick={handleForgotPassword}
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
      </div>
    </div>
  );
};
