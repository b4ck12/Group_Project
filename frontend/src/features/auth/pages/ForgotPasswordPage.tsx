import { useState, type FormEvent } from 'react';
import { Button, Card } from '../../../components/ui/index.ts';

export interface ForgotPasswordPageProps {
  onGoLogin: () => void;
}

/**
 * ForgotPasswordPage (TASK-113).
 */
export function ForgotPasswordPage({ onGoLogin }: ForgotPasswordPageProps) {
  const [email, setEmail] = useState('');
  const [sent, setSent] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!email.trim()) return;
    try {
      await fetch('/api/v1/auth/forgot-password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: email.trim() }),
      });
    } catch {
      // Ignore network errors in standalone preview
    }
    setSent(true);
  };

  return (
    <div className="min-h-[calc(100dvh-60px)] bg-[#faf7f2] flex items-center justify-center p-4">
      <Card tone="pure" className="w-full max-w-[430px] p-6 space-y-4">
        <h2 className="text-[20px] font-semibold text-[#182230]">Đặt lại mật khẩu</h2>
        {sent ? (
          <div className="space-y-3">
            <p className="text-[13px] text-[#264e41]">
              Đã gửi liên kết đặt lại mật khẩu tới <strong>{email}</strong> (hiệu lực 15 phút).
            </p>
            <Button className="w-full" onClick={onGoLogin}>
              Quay lại đăng nhập
            </Button>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-3">
            <div>
              <label className="text-[12px] font-medium text-[#3e4c59] block mb-1">Email đăng ký</label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="hadanghuy@example.com"
                className="w-full h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
              />
            </div>
            <Button type="submit" className="w-full">
              Gửi mã xác nhận
            </Button>
            <Button type="button" variant="ghost" className="w-full" onClick={onGoLogin}>
              Quay lại đăng nhập
            </Button>
          </form>
        )}
      </Card>
    </div>
  );
}
