import type { ButtonHTMLAttributes, ReactNode } from 'react';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';
export type ButtonSize = 'sm' | 'md' | 'lg';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  children: ReactNode;
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary: 'bg-[#12305c] text-[#ffffff] hover:bg-[#12305c]/90 border border-transparent',
  secondary:
    'bg-[#ffffff] text-[#182230] hover:bg-[#f4efe6] border border-[#dfd7c9]',
  ghost: 'bg-transparent text-[#3e4c59] hover:text-[#182230] hover:bg-[#f4efe6] border border-transparent',
  danger: 'bg-[#bf5431] text-[#ffffff] hover:bg-[#bf5431]/90 border border-transparent',
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: 'h-8 px-3 text-[12px] rounded-[8px]',
  md: 'h-10 px-4 text-[13px] rounded-[8px]',
  lg: 'h-11 px-5 text-[14px] rounded-[10px]',
};

/**
 * Accessible TripMate Button component (TASK-011).
 * Meets WCAG AA contrast and provides clear focus-visible ring.
 */
export function Button({
  variant = 'primary',
  size = 'md',
  className = '',
  type = 'button',
  children,
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      className={`inline-flex items-center justify-center gap-1.5 font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#d99726] disabled:opacity-50 disabled:cursor-not-allowed ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
      {...rest}
    >
      {children}
    </button>
  );
}
