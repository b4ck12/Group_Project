import type { HTMLAttributes, ReactNode } from 'react';

export type CardTone = 'pure' | 'nested' | 'sand';

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  tone?: CardTone;
  children: ReactNode;
}

const TONE_CLASSES: Record<CardTone, string> = {
  pure: 'bg-[#ffffff] border border-[#dfd7c9] shadow-[0_1px_2px_rgba(24,34,48,0.04)]',
  nested: 'bg-[#faf7f2] border border-[#e6dfd3]',
  sand: 'bg-[#f4efe6] border border-[#dfd7c9]',
};

/**
 * Three-tier warm-paper Card container (TASK-011).
 */
export function Card({ tone = 'pure', className = '', children, ...rest }: CardProps) {
  return (
    <div className={`rounded-[12px] ${TONE_CLASSES[tone]} ${className}`} {...rest}>
      {children}
    </div>
  );
}
