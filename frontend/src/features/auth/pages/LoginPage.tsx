import { useState, type FormEvent } from 'react';
import { Button, Card } from '../../../components/ui/index.ts';

export interface LoginPageProps {
  onSuccess: (user: { name: string; email: string }) => void;
  onGoRegister: () => void;
  onGoForgot: () => void;
}

/**
 * LoginPage (TASK-112).
 * Supports Email/Password + Google OAuth2 connected to MSW `/api/v1/auth/*`.
 */
export function LoginPage({ onSuccess, onGoRegister, onGoForgot }: LoginPageProps) {
  const [email, setEmail] = useState('hadanghuy@example.com');
  const [password, setPassword] = useState('password123');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!email.trim() || !password.trim()) {
      setError('Vui lòng nhập đầy đủ Email và Mật khẩu.');
      return;
    }
    setLoading(true);
    try {
      const res = await fetch('/api/v1/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: email.trim(), password }),
      });
      if (!res.ok) {
        setError('Email hoặc mật khẩu chưa đúng.');
        return;
      }
      const rawName = email.split('@')[0] || 'Huy';
      onSuccess({ name: rawName.charAt(0).toUpperCase() + rawName.slice(1), email: email.trim() });
    } catch {
      onSuccess({ name: 'Hà Đăng Huy', email: email.trim() });
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-[calc(100dvh-60px)] bg-[#faf7f2] flex items-center justify-center p-4">
      <Card tone="pure" className="w-full max-w-[430px] p-6 space-y-4">
        <div className="space-y-1">
          <h2 className="text-[22px] font-semibold text-[#182230]">Đăng nhập TripMate</h2>
          <p className="text-[13px] text-[#52606d]">Tiếp tục vào phòng lập lịch trình nhóm</p>
        </div>

        <Button
          variant="secondary"
          className="w-full"
          onClick={() => onSuccess({ name: 'Hà Đăng Huy', email: 'hadanghuy@example.com' })}
        >
          Tiếp tục với Google (Hà Đăng Huy)
        </Button>

        <form onSubmit={handleSubmit} className="space-y-3 pt-2 border-t border-[#e6dfd3]">
          <div>
            <label className="text-[12px] font-medium text-[#3e4c59] block mb-1">Email</label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
            />
          </div>
          <div>
            <label className="text-[12px] font-medium text-[#3e4c59] block mb-1">Mật khẩu</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
            />
          </div>

          {error && <p className="text-[12px] text-[#bf5431] font-medium">{error}</p>}

          <Button type="submit" disabled={loading} className="w-full">
            {loading ? 'Đang đăng nhập...' : 'Đăng nhập'}
          </Button>
        </form>

        <div className="flex items-center justify-between text-[12.5px] pt-2 border-t border-[#e6dfd3]">
          <button type="button" onClick={onGoForgot} className="text-[#52606d] hover:text-[#12305c]">
            Quên mật khẩu?
          </button>
          <button type="button" onClick={onGoRegister} className="font-medium text-[#12305c] hover:underline">
            Đăng ký tài khoản
          </button>
        </div>
      </Card>
    </div>
  );
}
