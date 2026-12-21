import React from 'react';
import { AlertTriangle, RotateCcw } from 'lucide-react';

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  ErrorBoundaryState
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, message: '' };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, message: error?.message || 'Unexpected application error' };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen bg-[#faf7f2] flex items-center justify-center p-6">
          <div className="max-w-md w-full bg-white border border-[#dfd7c9] rounded-xl p-6 text-center space-y-3">
            <div className="w-11 h-11 rounded-full bg-[#c45a3c]/10 text-[#c45a3c] flex items-center justify-center mx-auto">
              <AlertTriangle className="w-5 h-5" />
            </div>
            <h2 className="text-[18px] font-semibold text-[#182230]">Đã xảy ra lỗi hiển thị</h2>
            <p className="text-[13px] text-[#52606d] break-words">{this.state.message}</p>
            <button
              type="button"
              onClick={() => {
                this.setState({ hasError: false, message: '' });
                window.location.href = '/';
              }}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#12305c] text-white text-[13px] font-medium hover:opacity-90"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Tải lại trang chủ</span>
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
