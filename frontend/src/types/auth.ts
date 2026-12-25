/**
 * TypeScript interfaces for Auth & User APIs.
 * Mirrors backend Pydantic schemas: schemas/user.py
 * Endpoints: api-design-guide.md Section 2 & 3 — /api/v1/auth, /api/v1/users
 */

// --- Enums ---
export type SystemRole = 'USER' | 'ADMIN';
export type AuthProvider = 'LOCAL' | 'GOOGLE' | 'FACEBOOK';

// --- Requests ---
export interface LoginRequest {
  email: string;
  password: string;
}

export interface RegisterRequest {
  email: string;
  full_name: string;
  password: string;
}

export interface GoogleLoginRequest {
  id_token?: string;
  code?: string;
}

export interface FacebookLoginRequest {
  access_token: string;
}

export interface ForgotPasswordRequest {
  email: string;
}

export interface VerifyEmailOtpRequest {
  email: string;
  otp_code: string;
}

export interface ResendEmailOtpRequest {
  email: string;
}

export interface VerifyResetOtpRequest {
  email: string;
  otp_code: string;
}

export interface VerifyResetOtpResponse {
  valid: boolean;
  reset_token: string;
  message: string;
}

export interface ResetPasswordRequest {
  token: string;
  new_password: string;
}

export interface UserUpdateRequest {
  full_name?: string | null;
  avatar_url?: string | null;
  dietary_preferences?: Record<string, unknown> | null;
  app_settings?: Record<string, unknown> | null;
  bio?: string | null;
  quote?: string | null;
  cover_url?: string | null;
  interests?: string[] | null;
  photos?: string[] | null;
}

export type UserProfileUpdateRequest = UserUpdateRequest;

// --- Responses ---
export interface TokenResponse {
  access_token: string;
  token_type: 'bearer';
  refresh_token?: string | null;
}

export interface UserPostDto {
  id: string;
  user_id: string;
  author_name: string;
  author_avatar?: string | null;
  content: string;
  image_url?: string | null;
  location?: string | null;
  likes: string[];
  created_at: string;
}

export interface PublicUserProfileDto {
  id: string;
  friend_code: string;
  full_name: string;
  email: string;
  avatar_url?: string | null;
  cover_url?: string | null;
  bio?: string | null;
  quote?: string | null;
  interests: string[];
  dietary_tags: string[];
  photos: string[];
  posts: UserPostDto[];
  friendship_status: 'self' | 'none' | 'accepted' | 'pending_in' | 'pending_out';
  friend_count: number;
  trips_count: number;
}

export interface UserResponse {
  id: string;
  email: string;
  full_name: string;
  avatar_url: string | null;
  dietary_preferences?: Record<string, unknown> | null;
  app_settings?: Record<string, unknown> | null;
  bio?: string | null;
  quote?: string | null;
  cover_url?: string | null;
  interests?: string[];
  photos?: string[];
  provider: AuthProvider;
  role: SystemRole;
  is_email_verified?: boolean;
  created_at: string; // ISO 8601
  updated_at?: string; // ISO 8601
}
