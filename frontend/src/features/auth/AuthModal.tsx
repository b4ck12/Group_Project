import React, { useState } from 'react';
import { X, Mail, Lock, User } from 'lucide-react';
import { TripMateLogo } from '../../components/TripMateLogo';
import { useTranslation } from '../../i18n/context.ts';

interface AuthModalProps {
  initialMode?: 'login' | 'signup';
  onClose: () => void;
  onSuccess: (account: { name: string; email: string }) => void;
}

export const AuthModal: React.FC<AuthModalProps> = ({
  initialMode = 'login',
  onClose,
  onSuccess,
}) => {
  const { t } = useTranslation();
  const [isSignUp, setIsSignUp] = useState(initialMode === 'signup');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    if (!email.trim() || !password.trim()) return;
    if (isSignUp) {
      if (!fullName.trim()) {
        setErrorMsg('Vui lòng nhập tên hiển thị.');
        return;
      }
      if (password.length < 6) {
        setErrorMsg('Mật khẩu cần ít nhất 6 ký tự.');
        return;
      }
      if (password !== confirmPassword) {
        setErrorMsg('Mật khẩu xác nhận chưa khớp.');
        return;
      }
    }

    setIsSubmitting(true);
    try {
      const endpoint = isSignUp ? '/api/v1/auth/register' : '/api/v1/auth/login';
      const payload = isSignUp
        ? { email: email.trim(), password, display_name: fullName.trim() }
        : { email: email.trim(), password };
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        setErrorMsg(body?.detail || (isSignUp ? 'Đăng ký thất bại.' : 'Email hoặc mật khẩu không đúng.'));
        return;
      }
      const data = await res.json().catch(() => ({}));
      if (data?.access_token) {
        localStorage.setItem('tripmate_access_token', data.access_token);
      }
      const resolvedName =
        data?.user?.display_name ||
        (isSignUp ? fullName.trim() : email.split('@')[0].split('.')[0] || 'Thành viên');
      onSuccess({
        name: resolvedName,
        email: data?.user?.email || email.trim(),
      });
    } catch {
      setErrorMsg('Không thể kết nối máy chủ xác thực. Vui lòng kiểm tra backend.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleGoogleLogin = () => {
    setErrorMsg('Đăng nhập Google OAuth cần cấu hình Google Client ID trên backend.');
  };

  return (
    <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-pureWhite w-full max-w-[440px] rounded-[16px] border border-[#dfd7c9] p-6 sm:p-7 relative">
        <button
          type="button"
          onClick={onClose}
          aria-label="Đóng đăng nhập"
          className="absolute top-4 right-4 p-1.5 rounded-[8px] text-muted hover:text-ink hover:bg-surface transition-colors"
        >
          <X className="w-4 h-4" />
        </button>

        <div className="mb-5">
          <div className="flex items-center gap-2 mb-3">
            <TripMateLogo size={24} />
            <span className="text-[15px] font-semibold tracking-tight text-ink">TripMate</span>
          </div>
          <h3 className="text-[22px] font-medium text-ink tracking-tight leading-snug">
            {isSignUp ? t('auth.signupTitle') : t('auth.loginTitle')}
          </h3>
        </div>

        <button
          type="button"
          onClick={handleGoogleLogin}
          className="w-full h-10 px-4 rounded-[8px] border border-[#dfd7c9] bg-canvas hover:bg-surface text-[13px] font-medium text-ink flex items-center justify-center gap-2.5 transition-colors"
        >
          <svg className="w-4 h-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
            <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" />
            <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" />
            <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z" />
            <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z" />
          </svg>
          <span>{t('auth.googleBtn')}</span>
        </button>

        <div className="relative my-4 text-center">
          <div className="absolute inset-0 flex items-center">
            <div className="w-full border-t border-ash"></div>
          </div>
          <span className="relative px-3 bg-pureWhite text-[12px] text-muted">{t('auth.orEmail')}</span>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3">
          {isSignUp && (
            <div>
              <label className="text-[12px] font-medium text-graphite block mb-1">{t('auth.displayName')}</label>
              <div className="relative">
                <input
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Nguyễn Văn A"
                  className="w-full h-10 pl-9 pr-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink placeholder:text-muted focus:outline-none focus:border-navy"
                />
                <User className="w-4 h-4 text-muted absolute left-3 top-3" />
              </div>
            </div>
          )}

          <div>
            <label className="text-[12px] font-medium text-graphite block mb-1">{t('auth.email')}</label>
            <div className="relative">
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="ten@example.com"
                className="w-full h-10 pl-9 pr-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink placeholder:text-muted focus:outline-none focus:border-navy"
              />
              <Mail className="w-4 h-4 text-muted absolute left-3 top-3" />
            </div>
          </div>

          <div>
            <label className="text-[12px] font-medium text-graphite block mb-1">{t('auth.password')}</label>
            <div className="relative">
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full h-10 pl-9 pr-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink placeholder:text-muted focus:outline-none focus:border-navy"
              />
              <Lock className="w-4 h-4 text-muted absolute left-3 top-3" />
            </div>
          </div>

          {isSignUp && (
            <div>
              <label className="text-[12px] font-medium text-graphite block mb-1">{t('auth.confirmPassword')}</label>
              <div className="relative">
                <input
                  type="password"
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full h-10 pl-9 pr-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink placeholder:text-muted focus:outline-none focus:border-navy"
                />
                <Lock className="w-4 h-4 text-muted absolute left-3 top-3" />
              </div>
            </div>
          )}

          {errorMsg && (
            <p className="text-[12px] text-terracotta font-medium">{errorMsg}</p>
          )}

          <button
            type="submit"
            disabled={isSubmitting}
            className="w-full h-10 mt-1 rounded-[8px] bg-navy hover:bg-navy/90 disabled:opacity-60 text-canvas font-medium text-[13px] transition-colors flex items-center justify-center"
          >
            {isSubmitting ? t('auth.submitting') : isSignUp ? t('auth.signupSubmit') : t('auth.loginSubmit')}
          </button>
        </form>

        <div className="mt-4 pt-3 border-t border-ash text-center text-[13px] text-muted">
          <span>{isSignUp ? t('auth.hasAccount') : t('auth.noAccount')}</span>{' '}
          <button
            type="button"
            onClick={() => setIsSignUp(!isSignUp)}
            className="font-medium text-navy hover:underline ml-1"
          >
            {isSignUp ? t('auth.switchLogin') : t('auth.switchSignup')}
          </button>
        </div>
      </div>
    </div>
  );
};
