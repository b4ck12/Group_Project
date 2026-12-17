import { useState, type FormEvent } from 'react';
import { Button, Card } from '../../../components/ui/index.ts';

export interface FriendItem {
  id: string;
  name: string;
  email: string;
  homeCity: string;
  status: 'accepted' | 'pending_incoming' | 'pending_outgoing';
}

export interface FriendsPageProps {
  friends: FriendItem[];
  onAccept: (id: string) => void;
  onRemove: (id: string) => void;
  onAddFriend: (name: string, email: string) => void;
  onInviteToRoom: (friendId: string) => void;
}

/**
 * FriendsPage (TASK-216 FE-A).
 * Manages friend list, incoming friend requests, and 1-click room invites.
 */
export function FriendsPage({
  friends,
  onAccept,
  onRemove,
  onAddFriend,
  onInviteToRoom,
}: FriendsPageProps) {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !email.trim()) return;
    onAddFriend(name.trim(), email.trim());
    setName('');
    setEmail('');
  };

  const incoming = friends.filter((f) => f.status === 'pending_incoming');
  const accepted = friends.filter((f) => f.status === 'accepted');

  return (
    <div className="max-w-[820px] w-full mx-auto px-4 sm:px-6 py-8 space-y-6">
      <h2 className="text-[26px] font-semibold text-[#182230]">Bạn bè &amp; Lời mời</h2>

      <Card tone="pure" className="p-4">
        <form onSubmit={handleSubmit} className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Tên bạn bè..."
            className="flex-1 min-w-[150px] h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
          />
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="Email..."
            className="flex-1 min-w-[180px] h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
          />
          <Button type="submit">Gửi lời mời kết bạn</Button>
        </form>
      </Card>

      {incoming.length > 0 && (
        <Card tone="pure" className="p-4 space-y-2.5">
          <h3 className="text-[14px] font-semibold text-[#12305c]">
            Lời mời đang chờ ({incoming.length})
          </h3>
          {incoming.map((f) => (
            <div key={f.id} className="flex items-center justify-between gap-2 py-2 border-t border-[#e6dfd3]">
              <div>
                <div className="text-[13.5px] font-medium text-[#182230]">{f.name}</div>
                <div className="text-[12px] text-[#52606d]">{f.email}</div>
              </div>
              <div className="flex gap-1.5">
                <Button size="sm" onClick={() => onAccept(f.id)}>
                  Chấp nhận
                </Button>
                <Button size="sm" variant="ghost" onClick={() => onRemove(f.id)}>
                  Từ chối
                </Button>
              </div>
            </div>
          ))}
        </Card>
      )}

      <Card tone="pure" className="p-4 space-y-2.5">
        <h3 className="text-[14px] font-semibold text-[#182230]">
          Danh sách bạn bè ({accepted.length})
        </h3>
        <div className="divide-y divide-[#e6dfd3]">
          {accepted.map((f) => (
            <div key={f.id} className="py-2.5 flex items-center justify-between gap-2">
              <div>
                <div className="text-[13.5px] font-medium text-[#182230]">{f.name}</div>
                <div className="text-[12px] text-[#52606d]">
                  {f.email} · {f.homeCity}
                </div>
              </div>
              <div className="flex gap-1.5">
                <Button size="sm" variant="secondary" onClick={() => onInviteToRoom(f.id)}>
                  Mời vào phòng
                </Button>
                <Button size="sm" variant="ghost" onClick={() => onRemove(f.id)}>
                  Gỡ bạn
                </Button>
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
