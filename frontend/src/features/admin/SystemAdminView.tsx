import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  ArrowLeft,
  Cpu,
  Globe2,
  Loader2,
  Lock,
  RefreshCw,
  Search,
  Shield,
  ShieldAlert,
  Trash2,
  Users,
  Wifi,
} from 'lucide-react';
import { useTranslation } from '../../i18n/context.ts';
import {
  ApiError,
  tripApi,
  type AdminDashboardStatsDto,
  type AdminEventDto,
  type AdminTokenUsageDto,
  type AdminUserDto,
} from '../../lib/apiClient';
import type { SystemRole } from '../../types/index';

interface SystemAdminViewProps {
  currentUserId?: string;
  systemRole: SystemRole;
  onBackToTrips: () => void;
}

type AdminSectionTab = 'overview' | 'users' | 'rooms' | 'tokens';

export const SystemAdminView: React.FC<SystemAdminViewProps> = ({
  currentUserId,
  systemRole,
  onBackToTrips,
}) => {
  const { locale } = useTranslation();
  const isEn = locale === 'en';
  const [section, setSection] = useState<AdminSectionTab>('overview');
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');
  const [notice, setNotice] = useState('');
  const [userSearch, setUserSearch] = useState('');
  const [roomSearch, setRoomSearch] = useState('');

  const [stats, setStats] = useState<AdminDashboardStatsDto | null>(null);
  const [users, setUsers] = useState<AdminUserDto[]>([]);
  const [events, setEvents] = useState<AdminEventDto[]>([]);
  const [tokenUsage, setTokenUsage] = useState<AdminTokenUsageDto | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setErrorMsg('');
    try {
      const [s, u, e, tok] = await Promise.all([
        tripApi.getAdminDashboardStats(),
        tripApi.listAdminUsers(),
        tripApi.listAdminEvents(),
        tripApi.getAdminTokenUsage(),
      ]);
      setStats(s);
      setUsers(u);
      setEvents(e);
      setTokenUsage(tok);
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.message
          : isEn
          ? 'Failed to load system admin metrics from backend.'
          : 'Không thể tải dữ liệu quản trị hệ thống từ backend.'
      );
    } finally {
      setLoading(false);
    }
  }, [isEn]);

  useEffect(() => {
    if (systemRole === 'ADMIN') {
      void loadAll();
    } else {
      setLoading(false);
    }
  }, [systemRole, loadAll]);

  const filteredUsers = useMemo(() => {
    const q = userSearch.trim().toLowerCase();
    if (!q) return users;
    return users.filter(
      (u) =>
        u.full_name.toLowerCase().includes(q) ||
        u.email.toLowerCase().includes(q) ||
        u.role.toLowerCase().includes(q)
    );
  }, [users, userSearch]);

  const filteredEvents = useMemo(() => {
    const q = roomSearch.trim().toLowerCase();
    if (!q) return events;
    return events.filter(
      (e) =>
        e.name.toLowerCase().includes(q) ||
        (e.destination || '').toLowerCase().includes(q) ||
        (e.creator_email || '').toLowerCase().includes(q)
    );
  }, [events, roomSearch]);

  const handleToggleRole = async (u: AdminUserDto) => {
    const nextRole: SystemRole = u.role === 'ADMIN' ? 'USER' : 'ADMIN';
    setErrorMsg('');
    setNotice('');
    try {
      const updated = await tripApi.updateAdminUserRole(u.id, nextRole);
      setUsers((prev) => prev.map((item) => (item.id === u.id ? updated : item)));
      setNotice(
        isEn
          ? `Updated ${u.email} role to ${nextRole}.`
          : `Đã cập nhật quyền của ${u.email} thành ${nextRole}.`
      );
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : 'Update failed.');
    }
  };

  const handleDeleteUser = async (u: AdminUserDto) => {
    setErrorMsg('');
    setNotice('');
    try {
      await tripApi.deleteAdminUser(u.id);
      setUsers((prev) => prev.filter((item) => item.id !== u.id));
      setNotice(isEn ? `Deleted user ${u.email}.` : `Đã xóa tài khoản ${u.email}.`);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : 'Delete failed.');
    }
  };

  const handleDeleteEvent = async (ev: AdminEventDto) => {
    setErrorMsg('');
    setNotice('');
    try {
      await tripApi.deleteAdminEvent(ev.id);
      setEvents((prev) => prev.filter((item) => item.id !== ev.id));
      setNotice(isEn ? `Deleted room "${ev.name}".` : `Đã xóa phòng "${ev.name}".`);
    } catch (err) {
      setErrorMsg(err instanceof ApiError ? err.message : 'Delete failed.');
    }
  };

  if (systemRole !== 'ADMIN') {
    return (
      <div className="min-h-[calc(100vh-56px)] bg-canvas flex items-center justify-center p-6">
        <div className="max-w-md w-full bg-pureWhite border border-ash rounded-xl p-7 text-center space-y-3">
          <div className="w-12 h-12 rounded-full bg-terracotta/10 text-terracotta flex items-center justify-center mx-auto">
            <ShieldAlert className="w-6 h-6" />
          </div>
          <h2 className="text-[19px] font-semibold text-ink">
            {isEn ? 'System Admin Access Required' : 'Yêu cầu quyền Quản trị Hệ thống (Web Admin)'}
          </h2>
          <p className="text-[13px] text-slate leading-relaxed">
            {isEn
              ? 'This dashboard is restricted to platform administrators (SystemRole.ADMIN). Room hosts manage their own rooms via Room Admin.'
              : 'Khu vực này chỉ dành cho Quản trị viên toàn hệ thống (SystemRole.ADMIN). Trưởng nhóm phòng chuyến đi sử dụng mục Quản lý phòng riêng.'}
          </p>
          <button
            type="button"
            onClick={onBackToTrips}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-navy text-pureWhite text-[13px] font-medium hover:bg-navy/90 transition-colors"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>{isEn ? 'Back to My Trips' : 'Quay về Danh sách chuyến đi'}</span>
          </button>
        </div>
      </div>
    );
  }

  const totalTokens = (stats?.total_input_tokens || 0) + (stats?.total_output_tokens || 0);

  return (
    <div className="min-h-[calc(100vh-56px)] bg-canvas py-6 px-4 sm:px-6 lg:px-8">
      <div className="max-w-6xl mx-auto space-y-5">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-4 border-b border-ash">
          <div>
            <div className="inline-flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-navy mb-1">
              <Shield className="w-3.5 h-3.5" />
              <span>{isEn ? 'Platform System Admin' : 'Quản trị toàn hệ thống · Web Admin'}</span>
              {stats?.environment && (
                <span className="px-2 py-0.5 rounded bg-surface border border-ash text-slate normal-case">
                  {stats.environment}
                </span>
              )}
            </div>
            <h1 className="text-[24px] font-semibold text-ink tracking-tight">
              {isEn ? 'TripMate Platform Console' : 'Bảng điều khiển hệ thống TripMate'}
            </h1>
            <p className="text-[13px] text-slate mt-0.5">
              {isEn
                ? 'Monitor users, trip rooms, live WebSocket sessions, and AI token consumption across the entire platform.'
                : 'Giám sát người dùng, tất cả phòng chuyến đi, kết nối WebSocket trực tuyến và lưu lượng AI Token toàn web.'}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={loadAll}
              disabled={loading}
              className="px-3 py-2 rounded-lg border border-ash bg-pureWhite hover:bg-surface text-[12.5px] font-medium text-ink inline-flex items-center gap-1.5 transition-colors"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
              <span>{isEn ? 'Refresh' : 'Làm mới'}</span>
            </button>
            <button
              type="button"
              onClick={onBackToTrips}
              className="px-3.5 py-2 rounded-lg bg-navy text-pureWhite hover:bg-navy/90 text-[12.5px] font-medium inline-flex items-center gap-1.5 transition-colors"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>{isEn ? 'My Trips' : 'Chuyến đi'}</span>
            </button>
          </div>
        </div>

        {errorMsg && (
          <div className="px-4 py-2.5 rounded-lg bg-terracotta/10 border border-terracotta/30 text-[13px] text-terracotta">
            {errorMsg}
          </div>
        )}
        {notice && (
          <div className="px-4 py-2.5 rounded-lg bg-olive/10 border border-olive/30 text-[13px] text-olive">
            {notice}
          </div>
        )}

        {/* Section Tabs */}
        <div className="flex flex-wrap gap-1.5 border-b border-ash pb-3">
          {(
            [
              { id: 'overview', label: isEn ? 'Overview' : 'Tổng quan', icon: Activity },
              { id: 'users', label: `${isEn ? 'Users' : 'Người dùng'} (${users.length})`, icon: Users },
              { id: 'rooms', label: `${isEn ? 'All Rooms' : 'Tất cả phòng'} (${events.length})`, icon: Globe2 },
              { id: 'tokens', label: isEn ? 'AI Tokens & Logs' : 'Lưu lượng AI Token', icon: Cpu },
            ] as const
          ).map((tab) => {
            const Icon = tab.icon;
            const active = section === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setSection(tab.id)}
                className={`px-3.5 py-2 rounded-lg text-[13px] font-medium inline-flex items-center gap-1.5 transition-colors ${
                  active
                    ? 'bg-navy text-pureWhite'
                    : 'bg-pureWhite border border-ash text-ink hover:bg-surface'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>

        {loading && !stats ? (
          <div className="py-16 flex items-center justify-center gap-2 text-slate text-[13px]">
            <Loader2 className="w-4 h-4 animate-spin" />
            <span>{isEn ? 'Loading telemetry...' : 'Đang tải dữ liệu hệ thống...'}</span>
          </div>
        ) : (
          <>
            {/* KPI Cards */}
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
              <div className="bg-pureWhite border border-ash rounded-xl p-4">
                <div className="flex items-center justify-between text-slate text-[12px]">
                  <span>{isEn ? 'Total Users' : 'Tổng người dùng'}</span>
                  <Users className="w-4 h-4 text-navy" />
                </div>
                <div className="text-[26px] font-semibold text-ink mt-1.5">{stats?.total_users ?? 0}</div>
                <div className="text-[11.5px] text-slate mt-1">
                  {stats?.admin_users ?? 0} {isEn ? 'System Admins' : 'Quản trị hệ thống'}
                </div>
              </div>

              <div className="bg-pureWhite border border-ash rounded-xl p-4">
                <div className="flex items-center justify-between text-slate text-[12px]">
                  <span>{isEn ? 'Trip Rooms' : 'Phòng chuyến đi'}</span>
                  <Globe2 className="w-4 h-4 text-navy" />
                </div>
                <div className="text-[26px] font-semibold text-ink mt-1.5">{stats?.total_events ?? 0}</div>
                <div className="text-[11.5px] text-slate mt-1">
                  {stats?.total_plans ?? 0} {isEn ? 'plans' : 'lịch trình'} · {stats?.total_memories ?? 0}{' '}
                  {isEn ? 'memories' : 'nhật ký'}
                </div>
              </div>

              <div className="bg-pureWhite border border-ash rounded-xl p-4">
                <div className="flex items-center justify-between text-slate text-[12px]">
                  <span>{isEn ? 'Live WebSocket' : 'WebSocket trực tuyến'}</span>
                  <Wifi className="w-4 h-4 text-olive" />
                </div>
                <div className="text-[26px] font-semibold text-ink mt-1.5">{stats?.online_users ?? 0}</div>
                <div className="text-[11.5px] text-slate mt-1">
                  {stats?.active_ws_rooms ?? 0} {isEn ? 'active rooms' : 'phòng đang mở'} ·{' '}
                  {stats?.total_messages ?? 0} {isEn ? 'messages' : 'tin nhắn'}
                </div>
              </div>

              <div className="bg-pureWhite border border-ash rounded-xl p-4">
                <div className="flex items-center justify-between text-slate text-[12px]">
                  <span>{isEn ? 'AI Tokens Used' : 'Tổng AI Token'}</span>
                  <Cpu className="w-4 h-4 text-navy" />
                </div>
                <div className="text-[26px] font-semibold text-ink mt-1.5">
                  {totalTokens.toLocaleString()}
                </div>
                <div className="text-[11.5px] text-slate mt-1">
                  {stats?.total_ai_calls ?? 0} {isEn ? 'calls' : 'lượt gọi'} · {stats?.avg_latency_ms ?? 0} ms
                </div>
              </div>
            </div>

            {/* OVERVIEW */}
            {section === 'overview' && (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="bg-pureWhite border border-ash rounded-xl p-5">
                  <h3 className="text-[15px] font-semibold text-ink mb-3">
                    {isEn ? 'Role Separation Architecture' : 'Phân tách 2 cấp Quản trị (RBAC)'}
                  </h3>
                  <div className="space-y-3 text-[13px]">
                    <div className="p-3 rounded-lg bg-canvas border border-ash">
                      <div className="font-semibold text-navy">
                        1. {isEn ? 'Web / System Admin (SystemRole.ADMIN)' : 'Quản trị hệ thống (SystemRole.ADMIN)'}
                      </div>
                      <p className="text-slate text-[12.5px] mt-0.5">
                        {isEn
                          ? 'Platform-wide access via /admin: manage all user accounts, system roles, all trip rooms, WebSocket concurrency, and AI token telemetry.'
                          : 'Toàn quyền cấp nền tảng tại /admin: quản lý toàn bộ tài khoản người dùng, phân quyền ADMIN/USER, giám sát mọi phòng và lưu lượng AI Token.'}
                      </p>
                    </div>
                    <div className="p-3 rounded-lg bg-canvas border border-ash">
                      <div className="font-semibold text-ink">
                        2. {isEn ? 'Room Admin / Host (EventRole.HOST)' : 'Quản trị phòng / Trưởng nhóm (EventRole.HOST)'}
                      </div>
                      <p className="text-slate text-[12.5px] mt-0.5">
                        {isEn
                          ? 'Scoped to a specific trip room via /room-admin: approve/reject join requests, invite members, assign MEMBER/VIEWER roles, lock macro & final itinerary.'
                          : 'Phạm vi từng phòng chuyến đi tại /room-admin: duyệt đơn xin vào phòng, tạo link mời, đổi quyền thành viên, khóa hướng đi và chốt lịch cuối.'}
                      </p>
                    </div>
                  </div>
                </div>

                <div className="bg-pureWhite border border-ash rounded-xl p-5">
                  <h3 className="text-[15px] font-semibold text-ink mb-3">
                    {isEn ? 'AI Token Breakdown by Agent' : 'Phân bổ AI Token theo Agent'}
                  </h3>
                  {tokenUsage && tokenUsage.by_agent.length > 0 ? (
                    <div className="space-y-2.5">
                      {tokenUsage.by_agent.map((item) => {
                        const agentTotal = item.input_tokens + item.output_tokens;
                        const pct = totalTokens > 0 ? Math.min(100, Math.round((agentTotal / totalTokens) * 100)) : 0;
                        return (
                          <div key={item.agent_name} className="space-y-1">
                            <div className="flex items-center justify-between text-[12.5px]">
                              <span className="font-medium text-ink">{item.agent_name}</span>
                              <span className="text-slate">
                                {agentTotal.toLocaleString()} tok · {item.call_count} {isEn ? 'calls' : 'lượt'} · {item.avg_duration_ms}ms
                              </span>
                            </div>
                            <div className="h-2 rounded-full bg-surface overflow-hidden">
                              <div className="h-full bg-navy rounded-full" style={{ width: `${Math.max(4, pct)}%` }} />
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="text-[13px] text-slate">
                      {isEn ? 'No AI agent invocations logged yet.' : 'Chưa có lượt gọi AI Agent nào được ghi nhận.'}
                    </p>
                  )}
                </div>
              </div>
            )}

            {/* USERS TABLE */}
            {section === 'users' && (
              <div className="bg-pureWhite border border-ash rounded-xl overflow-hidden">
                <div className="p-4 border-b border-ash flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <h3 className="text-[15px] font-semibold text-ink">
                    {isEn ? 'All Registered Users' : 'Danh sách toàn bộ người dùng'}
                  </h3>
                  <div className="relative w-full sm:w-64">
                    <Search className="w-3.5 h-3.5 text-slate absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={userSearch}
                      onChange={(e) => setUserSearch(e.target.value)}
                      placeholder={isEn ? 'Search email or name...' : 'Tìm theo email hoặc tên...'}
                      className="w-full h-9 pl-8 pr-3 rounded-lg border border-ash bg-canvas text-[12.5px] text-ink focus:outline-none focus:border-navy"
                    />
                  </div>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-[13px]">
                    <thead>
                      <tr className="border-b border-ash bg-canvas/70 text-[11.5px] uppercase tracking-wider text-slate">
                        <th className="py-2.5 px-4">{isEn ? 'User' : 'Người dùng'}</th>
                        <th className="py-2.5 px-4">Provider</th>
                        <th className="py-2.5 px-4">{isEn ? 'Rooms' : 'Số phòng'}</th>
                        <th className="py-2.5 px-4">{isEn ? 'System Role' : 'Quyền hệ thống'}</th>
                        <th className="py-2.5 px-4 text-right">{isEn ? 'Actions' : 'Thao tác'}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-ash">
                      {filteredUsers.map((u) => (
                        <tr key={u.id} className="hover:bg-canvas/50">
                          <td className="py-3 px-4">
                            <div className="font-medium text-ink">{u.full_name}</div>
                            <div className="text-[12px] text-slate">{u.email}</div>
                          </td>
                          <td className="py-3 px-4">
                            <span className="px-2 py-0.5 rounded bg-surface border border-ash text-[11px] font-medium text-ink">
                              {u.provider}
                            </span>
                          </td>
                          <td className="py-3 px-4 text-ink">{u.event_count}</td>
                          <td className="py-3 px-4">
                            <span
                              className={`px-2 py-0.5 rounded text-[11px] font-semibold ${
                                u.role === 'ADMIN'
                                  ? 'bg-navy text-pureWhite'
                                  : 'bg-surface text-slate border border-ash'
                              }`}
                            >
                              {u.role}
                            </span>
                          </td>
                          <td className="py-3 px-4 text-right">
                            <div className="inline-flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => handleToggleRole(u)}
                                className="px-2.5 py-1 rounded-md border border-ash bg-pureWhite hover:bg-surface text-[11.5px] font-medium text-ink"
                              >
                                {u.role === 'ADMIN'
                                  ? isEn
                                    ? 'Set USER'
                                    : 'Hạ về USER'
                                  : isEn
                                  ? 'Promote ADMIN'
                                  : 'Cấp ADMIN'}
                              </button>
                              {u.id !== currentUserId && (
                                <button
                                  type="button"
                                  onClick={() => handleDeleteUser(u)}
                                  title={isEn ? 'Delete user' : 'Xóa tài khoản'}
                                  className="p-1.5 rounded-md border border-ash text-terracotta hover:bg-terracotta/10"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* ALL ROOMS TABLE */}
            {section === 'rooms' && (
              <div className="bg-pureWhite border border-ash rounded-xl overflow-hidden">
                <div className="p-4 border-b border-ash flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <h3 className="text-[15px] font-semibold text-ink">
                    {isEn ? 'All Platform Trip Rooms' : 'Tất cả phòng chuyến đi trên hệ thống'}
                  </h3>
                  <div className="relative w-full sm:w-64">
                    <Search className="w-3.5 h-3.5 text-slate absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={roomSearch}
                      onChange={(e) => setRoomSearch(e.target.value)}
                      placeholder={isEn ? 'Search room or destination...' : 'Tìm tên phòng, điểm đến...'}
                      className="w-full h-9 pl-8 pr-3 rounded-lg border border-ash bg-canvas text-[12.5px] text-ink focus:outline-none focus:border-navy"
                    />
                  </div>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-[13px]">
                    <thead>
                      <tr className="border-b border-ash bg-canvas/70 text-[11.5px] uppercase tracking-wider text-slate">
                        <th className="py-2.5 px-4">{isEn ? 'Room' : 'Phòng'}</th>
                        <th className="py-2.5 px-4">{isEn ? 'Host / Creator' : 'Người tạo'}</th>
                        <th className="py-2.5 px-4">{isEn ? 'Members' : 'Thành viên'}</th>
                        <th className="py-2.5 px-4">{isEn ? 'Status' : 'Trạng thái'}</th>
                        <th className="py-2.5 px-4 text-right">{isEn ? 'Action' : 'Thao tác'}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-ash">
                      {filteredEvents.map((ev) => (
                        <tr key={ev.id} className="hover:bg-canvas/50">
                          <td className="py-3 px-4">
                            <div className="font-medium text-ink">{ev.name}</div>
                            <div className="text-[11.5px] text-slate">
                              {ev.destination || '—'} · {ev.scope}
                            </div>
                          </td>
                          <td className="py-3 px-4 text-slate">{ev.creator_email || '—'}</td>
                          <td className="py-3 px-4 text-ink">{ev.member_count}</td>
                          <td className="py-3 px-4">
                            {ev.final_locked ? (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-olive/10 text-olive text-[11px] font-semibold">
                                <Lock className="w-3 h-3" /> Finalized
                              </span>
                            ) : ev.macro_locked ? (
                              <span className="px-2 py-0.5 rounded bg-navy/10 text-navy text-[11px] font-semibold">
                                Macro Locked
                              </span>
                            ) : (
                              <span className="px-2 py-0.5 rounded bg-surface text-slate border border-ash text-[11px]">
                                Planning
                              </span>
                            )}
                          </td>
                          <td className="py-3 px-4 text-right">
                            <button
                              type="button"
                              onClick={() => handleDeleteEvent(ev)}
                              className="px-2.5 py-1 rounded-md border border-ash text-terracotta hover:bg-terracotta/10 text-[11.5px] font-medium inline-flex items-center gap-1"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                              <span>{isEn ? 'Delete' : 'Xóa'}</span>
                            </button>
                          </td>
                        </tr>
                      ))}
                      {filteredEvents.length === 0 && (
                        <tr>
                          <td colSpan={5} className="py-8 text-center text-slate">
                            {isEn ? 'No rooms found.' : 'Chưa có phòng nào.'}
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* TOKENS & RECENT LOGS */}
            {section === 'tokens' && (
              <div className="bg-pureWhite border border-ash rounded-xl overflow-hidden">
                <div className="p-4 border-b border-ash flex items-center justify-between">
                  <div>
                    <h3 className="text-[15px] font-semibold text-ink">
                      {isEn ? 'Recent AI Agent Invocations' : 'Nhật ký tiêu thụ AI Token gần đây'}
                    </h3>
                    <p className="text-[12px] text-slate">
                      Input: {(tokenUsage?.total_input_tokens ?? 0).toLocaleString()} · Output:{' '}
                      {(tokenUsage?.total_output_tokens ?? 0).toLocaleString()}
                    </p>
                  </div>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-[12.5px]">
                    <thead>
                      <tr className="border-b border-ash bg-canvas/70 text-[11px] uppercase tracking-wider text-slate">
                        <th className="py-2.5 px-4">Agent</th>
                        <th className="py-2.5 px-4">Input</th>
                        <th className="py-2.5 px-4">Output</th>
                        <th className="py-2.5 px-4">{isEn ? 'Latency' : 'Độ trễ'}</th>
                        <th className="py-2.5 px-4">{isEn ? 'Status' : 'Trạng thái'}</th>
                        <th className="py-2.5 px-4">{isEn ? 'Time' : 'Thời gian'}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-ash">
                      {(tokenUsage?.recent_logs || []).map((log) => (
                        <tr key={log.id} className="hover:bg-canvas/50">
                          <td className="py-2.5 px-4 font-medium text-ink">{log.agent_name}</td>
                          <td className="py-2.5 px-4 text-ink">{log.input_tokens.toLocaleString()}</td>
                          <td className="py-2.5 px-4 text-ink">{log.output_tokens.toLocaleString()}</td>
                          <td className="py-2.5 px-4 text-slate">{log.duration_ms} ms</td>
                          <td className="py-2.5 px-4">
                            <span
                              className={`px-2 py-0.5 rounded text-[11px] font-medium ${
                                log.status === 'success'
                                  ? 'bg-olive/10 text-olive'
                                  : 'bg-terracotta/10 text-terracotta'
                              }`}
                            >
                              {log.status}
                            </span>
                          </td>
                          <td className="py-2.5 px-4 text-slate">
                            {new Date(log.created_at).toLocaleString()}
                          </td>
                        </tr>
                      ))}
                      {(tokenUsage?.recent_logs || []).length === 0 && (
                        <tr>
                          <td colSpan={6} className="py-8 text-center text-slate">
                            {isEn ? 'No AI logs recorded yet.' : 'Chưa có nhật ký AI Token nào.'}
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
};
