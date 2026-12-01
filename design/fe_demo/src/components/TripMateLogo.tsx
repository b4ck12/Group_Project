import React from 'react';

interface TripMateLogoProps {
  size?: number;
  className?: string;
}

/**
 * Minimalist TripMate emblem in Deep Navy (#12305c):
 * a departure waypoint connected to a shared destination pin.
 */
export const TripMateLogo: React.FC<TripMateLogoProps> = ({ size = 24, className = '' }) => (
  <svg
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
    className={`shrink-0 ${className}`}
  >
    <path
      d="M14 3.25C10.96 3.25 8.5 5.71 8.5 8.75C8.5 12.35 14 17.5 14 17.5C14 17.5 19.5 12.35 19.5 8.75C19.5 5.71 17.04 3.25 14 3.25Z"
      stroke="#12305c"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
    <circle cx="14" cy="8.75" r="2" fill="#12305c" />
    <path d="M5 19.75H14" stroke="#12305c" strokeWidth="2" strokeLinecap="round" />
    <circle cx="5" cy="19.75" r="2" fill="#12305c" />
  </svg>
);
