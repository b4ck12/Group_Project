import React, { useState } from 'react';
import {
  ArrowRight,
  Check,
  Coins,
  CreditCard,
  Crown,
  QrCode,
  ShieldCheck,
  Smartphone,
  X,
  Zap,
} from 'lucide-react';
import {
  SUBSCRIPTION_PLANS,
  TOKEN_PACKS,
  TOKEN_RATE_PER_1000_VND,
} from '../data/mockData';
import {
  BillingTransaction,
  PaymentGatewayId,
  PlanTier,
  WalletState,
} from '../types';
import { CustomSelect } from './CustomSelect';

interface BillingViewProps {
  wallet: WalletState;
  onSelectGateway: (gateway: PaymentGatewayId) => void;
  onTogglePayAsYouGo: (enabled: boolean) => void;
  onUpdateAutoTopUp: (amountVnd: number, capVnd: number) => void;
  onCompleteCheckout: (
    tx: Omit<BillingTransaction, 'id' | 'createdAt' | 'status'>,
    upgradeTier?: PlanTier
  ) => void;
  onOpenPaymentSettings: () => void;
}

interface PendingCheckoutItem {
  title: string;
  type: BillingTransaction['type'];
  amountVnd: number;
  tokensAdded: number;
  upgradeTier?: PlanTier;
}

const PAYMENT_METHODS: { id: PaymentGatewayId; label: string }[] = [
  { id: 'card', label: 'Visa •••• 4242' },
  { id: 'vietqr', label: 'Chuyển khoản VietQR' },
  { id: 'momo', label: 'Ví MoMo' },
  { id: 'vnpay', label: 'VNPay QR' },
];

const PLAN_LABEL: Record<PlanTier, string> = {
  free: 'Miễn phí',
  vip: 'VIP Cá nhân',
  team: 'Team Pro',
};

const METHOD_SHORT: Record<PaymentGatewayId, string> = {
  vietqr: 'Chuyển khoản VietQR',
  momo: 'Ví MoMo',
  vnpay: 'VNPay QR',
  card: 'Visa •••• 4242',
};

const formatVnd = (n: number) => `${n.toLocaleString('vi-VN')}đ`;

export const BillingView: React.FC<BillingViewProps> = ({
  wallet,
  onSelectGateway,
  onTogglePayAsYouGo,
  onUpdateAutoTopUp,
  onCompleteCheckout,
  onOpenPaymentSettings,
}) => {
  const [subTab, setSubTab] = useState<'vip' | 'tokens' | 'payg'>('vip');
  const [selectedPackId, setSelectedPackId] = useState<string>(TOKEN_PACKS[1].id);
  const [customVndInput, setCustomVndInput] = useState<string>('50000');
  const [checkoutItem, setCheckoutItem] = useState<PendingCheckoutItem | null>(null);
  const [checkoutMethod, setCheckoutMethod] = useState<PaymentGatewayId>(wallet.preferredGateway);
  const [paidNotice, setPaidNotice] = useState<string | null>(null);

  const selectedPack = TOKEN_PACKS.find((p) => p.id === selectedPackId) || TOKEN_PACKS[0];
  const parsedCustomVnd = Math.max(0, parseInt(customVndInput.replace(/\D/g, ''), 10) || 0);
  const estimatedCustomTokens = Math.round((parsedCustomVnd / 1000) * TOKEN_RATE_PER_1000_VND);
  const estMonthlySpendVnd = Math.round((wallet.monthlyUsedTokens / TOKEN_RATE_PER_1000_VND) * 1000);
  const supportsAutoCharge =
    wallet.preferredGateway === 'card' || wallet.preferredGateway === 'momo';

  const openCheckout = (item: PendingCheckoutItem) => {
    setCheckoutMethod(wallet.preferredGateway);
    setCheckoutItem(item);
  };

  const handleConfirmPayment = () => {
    if (!checkoutItem) return;
    onSelectGateway(checkoutMethod);
    onCompleteCheckout(
      {
        title: checkoutItem.title,
        type: checkoutItem.type,
        amountVnd: checkoutItem.amountVnd,
        tokensAdded: checkoutItem.tokensAdded,
        gateway: checkoutMethod,
      },
      checkoutItem.upgradeTier
    );
    setPaidNotice(
      `Đã thanh toán ${formatVnd(checkoutItem.amountVnd)} bằng ${METHOD_SHORT[checkoutMethod]} (+${checkoutItem.tokensAdded.toLocaleString('vi-VN')} token).`
    );
    setCheckoutItem(null);
    setTimeout(() => setPaidNotice(null), 4000);
  };

  return (
    <div className="max-w-[1160px] w-full mx-auto px-5 sm:px-8 lg:px-16 py-10 space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-[28px] lg:text-[34px] font-semibold text-ink tracking-[-0.025em] leading-tight">
            Gói VIP &amp; Nạp Token
          </h2>
        </div>

        <button
          type="button"
          onClick={onOpenPaymentSettings}
          className="h-9 px-3.5 rounded-[8px] border border-[#dfd7c9] bg-pureWhite hover:bg-surface text-[13px] font-medium text-ink inline-flex items-center gap-1.5 transition-colors"
        >
          <CreditCard className="w-3.5 h-3.5 text-navy" />
          <span>Phương thức &amp; Lịch sử giao dịch</span>
          <ArrowRight className="w-3.5 h-3.5 text-muted" />
        </button>
      </div>

      {/* Summary Strip */}
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-5 sm:p-6 grid grid-cols-1 sm:grid-cols-3 gap-6">
        <div>
          <span className="text-[13px] text-muted block">Gói hiện tại</span>
          <strong className="text-[22px] font-semibold text-ink block mt-0.5">
            {PLAN_LABEL[wallet.planTier]}
          </strong>
        </div>

        <div>
          <span className="text-[13px] text-muted block">Số dư Token</span>
          <strong className="text-[22px] font-semibold text-navy block mt-0.5 tabular-nums">
            {wallet.tokenBalance.toLocaleString('vi-VN')} token
          </strong>
        </div>

        <div>
          <span className="text-[13px] text-muted block">Pay-as-you-go</span>
          <strong
            className={`text-[22px] font-semibold block mt-0.5 ${
              wallet.payAsYouGoEnabled ? 'text-moss' : 'text-graphite'
            }`}
          >
            {wallet.payAsYouGoEnabled
              ? `Tự nạp ${formatVnd(wallet.autoTopUpAmountVnd)}`
              : 'Đang tắt'}
          </strong>
        </div>
      </div>

      {/* Main Single Outer Panel — 3 cleanly separated tabs */}
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-6 space-y-6">
        <div
          role="tablist"
          aria-label="Chọn hình thức sử dụng"
          className="flex flex-wrap items-center gap-6 border-b border-ash"
        >
          <button
            type="button"
            role="tab"
            aria-selected={subTab === 'vip'}
            onClick={() => setSubTab('vip')}
            className={`pb-3.5 text-[14px] border-b-2 transition-colors inline-flex items-center gap-2 ${
              subTab === 'vip'
                ? 'border-navy text-ink font-semibold'
                : 'border-transparent text-muted hover:text-ink font-medium'
            }`}
          >
            <Crown className="w-4 h-4" />
            <span>Gói VIP</span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={subTab === 'tokens'}
            onClick={() => setSubTab('tokens')}
            className={`pb-3.5 text-[14px] border-b-2 transition-colors inline-flex items-center gap-2 ${
              subTab === 'tokens'
                ? 'border-navy text-ink font-semibold'
                : 'border-transparent text-muted hover:text-ink font-medium'
            }`}
          >
            <Coins className="w-4 h-4" />
            <span>Mua Token</span>
          </button>

          <button
            type="button"
            role="tab"
            aria-selected={subTab === 'payg'}
            onClick={() => setSubTab('payg')}
            className={`pb-3.5 text-[14px] border-b-2 transition-colors inline-flex items-center gap-2 ${
              subTab === 'payg'
                ? 'border-navy text-ink font-semibold'
                : 'border-transparent text-muted hover:text-ink font-medium'
            }`}
          >
            <Zap className="w-4 h-4" />
            <span>Pay-as-you-go</span>
          </button>
        </div>

        {paidNotice && (
          <div className="px-4 py-2.5 rounded-[8px] bg-moss/10 text-moss text-[13.5px] font-medium flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 shrink-0" />
            <span>{paidNotice}</span>
          </div>
        )}

        {/* TAB 1: VIP Monthly Subscriptions */}
        {subTab === 'vip' && (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-8 md:divide-x md:divide-ash">
            {SUBSCRIPTION_PLANS.map((plan, idx) => {
              const isCurrent = wallet.planTier === plan.id;
              return (
                <div
                  key={plan.id}
                  className={`${idx > 0 ? 'md:pl-8' : ''} flex flex-col justify-between space-y-5`}
                >
                  <div className="space-y-4">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-[17px] font-semibold text-ink">{plan.name}</h3>
                      {plan.badge && (
                        <span className="px-2 py-0.5 rounded-full bg-navy/10 text-navy text-[11px] font-semibold">
                          {plan.badge}
                        </span>
                      )}
                    </div>

                    <div>
                      <strong className="text-[28px] font-semibold text-ink tabular-nums">
                        {plan.priceVnd === 0 ? '0đ' : formatVnd(plan.priceVnd)}
                      </strong>
                      <span className="text-[13px] text-muted"> / tháng</span>
                      <p className="text-[13px] text-muted mt-1">{plan.summary}</p>
                    </div>

                    <ul className="space-y-2.5 pt-1">
                      {plan.features.map((feat) => (
                        <li
                          key={feat}
                          className="text-[13.5px] text-ink flex items-start gap-2"
                        >
                          <Check className="w-4 h-4 text-moss shrink-0 mt-0.5" />
                          <span>{feat}</span>
                        </li>
                      ))}
                    </ul>
                  </div>

                  <div>
                    {isCurrent ? (
                      <button
                        type="button"
                        disabled
                        className="w-full h-10 rounded-[8px] bg-surface text-muted text-[13.5px] font-medium cursor-default"
                      >
                        Đang sử dụng
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() =>
                          openCheckout({
                            title: `Nâng cấp gói ${plan.name} (+${plan.monthlyTokens.toLocaleString('vi-VN')} token)`,
                            type: 'vip_plan',
                            amountVnd: plan.priceVnd,
                            tokensAdded: plan.monthlyTokens,
                            upgradeTier: plan.id,
                          })
                        }
                        className="w-full h-10 rounded-[8px] bg-navy hover:bg-navyLight text-pureWhite text-[13.5px] font-medium transition-colors"
                      >
                        {plan.priceVnd === 0 ? 'Chuyển về Miễn phí' : `Nâng cấp ${plan.name}`}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* TAB 2: Dedicated Prepaid Token Packs */}
        {subTab === 'tokens' && (
          <div className="max-w-2xl space-y-5">
            <div>
              <h3 className="text-[16px] font-semibold text-ink">Mua gói Token cố định</h3>
              <p className="text-[13px] text-muted mt-0.5">
                Token cộng dồn vào số dư, không hết hạn theo tháng.
              </p>
            </div>

            <div role="radiogroup" aria-label="Chọn gói token" className="space-y-2">
              {TOKEN_PACKS.map((pack) => {
                const selected = selectedPackId === pack.id;
                return (
                  <button
                    key={pack.id}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    onClick={() => setSelectedPackId(pack.id)}
                    className={`w-full text-left px-4 py-3.5 -mx-4 rounded-[10px] flex items-center justify-between gap-4 transition-colors ${
                      selected ? 'bg-navy/[0.06]' : 'hover:bg-canvas'
                    }`}
                  >
                    <span className="flex items-start gap-3 min-w-0">
                      <span
                        className={`mt-0.5 w-4 h-4 rounded-full border-2 flex items-center justify-center shrink-0 ${
                          selected ? 'border-navy' : 'border-graphite/35'
                        }`}
                      >
                        {selected && <span className="w-2 h-2 rounded-full bg-navy" />}
                      </span>
                      <span className="min-w-0">
                        <span className="block text-[14.5px] font-semibold text-ink">
                          {pack.label}
                        </span>
                        <span className="block text-[12.5px] text-muted mt-0.5">
                          {pack.note}
                        </span>
                      </span>
                    </span>
                    <strong className="text-[16px] font-semibold text-navy shrink-0 tabular-nums">
                      {formatVnd(pack.priceVnd)}
                    </strong>
                  </button>
                );
              })}
            </div>

            <div className="pt-1 flex flex-wrap items-center justify-between gap-3">
              <span className="text-[12.5px] text-muted">
                Thanh toán qua <strong className="text-ink">{METHOD_SHORT[wallet.preferredGateway]}</strong>
              </span>
              <button
                type="button"
                onClick={() =>
                  openCheckout({
                    title: `Mua ${selectedPack.label}`,
                    type: 'token_pack',
                    amountVnd: selectedPack.priceVnd,
                    tokensAdded: selectedPack.tokens,
                  })
                }
                className="h-10 px-6 rounded-[8px] bg-navy hover:bg-navyLight text-pureWhite text-[14px] font-medium transition-colors"
              >
                Mua {selectedPack.label} · {formatVnd(selectedPack.priceVnd)}
              </button>
            </div>
          </div>
        )}

        {/* TAB 3: Dedicated Pay-As-You-Go Tab */}
        {subTab === 'payg' && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 lg:divide-x lg:divide-ash">
            {/* Left: Custom Top-up ("Hết bao nhiêu nạp bấy nhiêu") */}
            <div className="lg:col-span-6 space-y-4">
              <div>
                <h3 className="text-[16px] font-semibold text-ink">
                  Nạp theo mức dùng thực tế
                </h3>
                <p className="text-[13px] text-muted mt-0.5">
                  Đơn giá cố định <strong>1.000đ = 2.500 token</strong>. Nạp bao nhiêu dùng bấy nhiêu.
                </p>
              </div>

              <div className="flex flex-wrap gap-2">
                {['10000', '20000', '50000', '100000'].map((amt) => (
                  <button
                    key={amt}
                    type="button"
                    onClick={() => setCustomVndInput(amt)}
                    className={`h-9 px-3.5 rounded-[8px] text-[13px] font-medium transition-colors ${
                      customVndInput === amt
                        ? 'bg-navy text-pureWhite'
                        : 'bg-surface text-ink hover:bg-ash/60'
                    }`}
                  >
                    {formatVnd(Number(amt))}
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-2">
                <input
                  type="text"
                  inputMode="numeric"
                  value={customVndInput}
                  onChange={(e) => setCustomVndInput(e.target.value)}
                  aria-label="Nhập số tiền muốn nạp"
                  placeholder="VD: 40000"
                  className="flex-1 h-10 px-3.5 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink tabular-nums focus:outline-none focus:border-navy"
                />
                <button
                  type="button"
                  disabled={parsedCustomVnd < 10000}
                  onClick={() =>
                    openCheckout({
                      title: `Nạp Pay-as-you-go (${formatVnd(parsedCustomVnd)})`,
                      type: 'pay_as_you_go',
                      amountVnd: parsedCustomVnd,
                      tokensAdded: estimatedCustomTokens,
                    })
                  }
                  className={`h-10 px-5 rounded-[8px] text-[13.5px] font-medium shrink-0 transition-colors ${
                    parsedCustomVnd >= 10000
                      ? 'bg-navy hover:bg-navyLight text-pureWhite'
                      : 'bg-surface text-muted cursor-not-allowed'
                  }`}
                >
                  Nạp ngay
                </button>
              </div>

              <p className="text-[13px] text-muted">
                Quy đổi:{' '}
                <strong className="text-moss tabular-nums">
                  +{estimatedCustomTokens.toLocaleString('vi-VN')} token
                </strong>{' '}
                {parsedCustomVnd < 10000 && '(tối thiểu 10.000đ)'}
              </p>

              <div className="pt-3 border-t border-ash flex items-center justify-between text-[13px]">
                <span className="text-muted">Đã dùng tháng này</span>
                <span className="font-medium text-ink tabular-nums">
                  {wallet.monthlyUsedTokens.toLocaleString('vi-VN')} token (~{formatVnd(estMonthlySpendVnd)})
                </span>
              </div>
            </div>

            {/* Right: Auto-recharge & Monthly Limit */}
            <div className="lg:col-span-6 lg:pl-8 space-y-5">
              <div className="flex items-center justify-between gap-4">
                <div className="min-w-0">
                  <h3 className="text-[15.5px] font-semibold text-ink">
                    Tự động nạp khi dưới 10.000 token
                  </h3>
                  <p className="text-[12.5px] text-muted mt-0.5">
                    {supportsAutoCharge
                      ? `Tự động trừ qua ${METHOD_SHORT[wallet.preferredGateway]} khi số dư thấp.`
                      : 'VietQR / VNPay không hỗ trợ trừ tự động. Hãy chọn Thẻ Visa hoặc Ví MoMo.'}
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  disabled={!supportsAutoCharge}
                  aria-checked={supportsAutoCharge && wallet.payAsYouGoEnabled}
                  aria-label="Tự động nạp khi dưới 10.000 token"
                  onClick={() => onTogglePayAsYouGo(!wallet.payAsYouGoEnabled)}
                  className={`w-11 h-6 rounded-full p-0.5 transition-colors shrink-0 ${
                    supportsAutoCharge && wallet.payAsYouGoEnabled ? 'bg-navy' : 'bg-[#d6cfc2]'
                  } ${!supportsAutoCharge ? 'opacity-50 cursor-not-allowed' : ''}`}
                >
                  <span
                    className={`block w-5 h-5 rounded-full bg-pureWhite transition-transform ${
                      supportsAutoCharge && wallet.payAsYouGoEnabled
                        ? 'translate-x-5'
                        : 'translate-x-0'
                    }`}
                  />
                </button>
              </div>

              {!supportsAutoCharge && (
                <div>
                  <button
                    type="button"
                    onClick={() => {
                      onSelectGateway('card');
                      onTogglePayAsYouGo(true);
                    }}
                    className="h-9 px-3.5 rounded-[8px] bg-navy/10 hover:bg-navy text-navy hover:text-pureWhite text-[12.5px] font-medium transition-colors"
                  >
                    Dùng Visa •••• 4242 &amp; Bật tự động nạp
                  </button>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <div>
                  <label className="text-[12.5px] text-muted block mb-1.5">Mỗi lần tự nạp</label>
                  <CustomSelect
                    value={String(wallet.autoTopUpAmountVnd)}
                    onChange={(val) =>
                      onUpdateAutoTopUp(Number(val), wallet.payAsYouGoCapVnd)
                    }
                    ariaLabel="Chọn mức tự động nạp"
                    options={[
                      { value: '10000', label: '10.000đ (+25K token)' },
                      { value: '20000', label: '20.000đ (+50K token)' },
                      { value: '50000', label: '50.000đ (+125K token)' },
                    ]}
                  />
                </div>

                <div>
                  <label className="text-[12.5px] text-muted block mb-1.5">Hạn mức tối đa / tháng</label>
                  <CustomSelect
                    value={String(wallet.payAsYouGoCapVnd)}
                    onChange={(val) =>
                      onUpdateAutoTopUp(wallet.autoTopUpAmountVnd, Number(val))
                    }
                    ariaLabel="Chọn hạn mức tối đa mỗi tháng"
                    options={[
                      { value: '100000', label: '100.000đ / tháng' },
                      { value: '200000', label: '200.000đ / tháng' },
                      { value: '500000', label: '500.000đ / tháng' },
                    ]}
                  />
                </div>
              </div>

              <div className="pt-2 flex items-center justify-between gap-2 text-[13px]">
                <span className="text-muted">
                  Phương thức mặc định: <strong className="text-ink">{METHOD_SHORT[wallet.preferredGateway]}</strong>
                </span>
                <button
                  type="button"
                  onClick={onOpenPaymentSettings}
                  className="text-navy font-medium hover:underline"
                >
                  Đổi phương thức
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Checkout Confirmation Modal */}
      {checkoutItem && (
        <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-pureWhite border border-[#dfd7c9] rounded-2xl max-w-md w-full overflow-hidden">
            <div className="px-6 py-4 border-b border-ash flex items-center justify-between">
              <div className="flex items-center gap-2">
                <CreditCard className="w-4 h-4 text-navy" />
                <h3 className="text-[15.5px] font-semibold text-ink">Xác nhận thanh toán</h3>
              </div>
              <button
                type="button"
                onClick={() => setCheckoutItem(null)}
                className="p-1.5 rounded-lg hover:bg-surface"
              >
                <X className="w-4 h-4 text-graphite" />
              </button>
            </div>

            <div className="p-6 space-y-5">
              <div className="flex items-start justify-between gap-3 pb-4 border-b border-ash">
                <div className="min-w-0">
                  <p className="text-[14px] font-semibold text-ink">{checkoutItem.title}</p>
                  <p className="text-[12.5px] text-moss font-medium mt-0.5 tabular-nums">
                    +{checkoutItem.tokensAdded.toLocaleString('vi-VN')} token
                  </p>
                </div>
                <strong className="text-[18px] font-semibold text-navy shrink-0 tabular-nums">
                  {formatVnd(checkoutItem.amountVnd)}
                </strong>
              </div>

              <div className="space-y-2">
                <span className="text-[12.5px] font-medium text-muted block">
                  Phương thức thanh toán
                </span>
                <div className="grid grid-cols-2 gap-1.5">
                  {PAYMENT_METHODS.map((pm) => (
                    <button
                      key={pm.id}
                      type="button"
                      onClick={() => setCheckoutMethod(pm.id)}
                      className={`h-9 px-3 rounded-[8px] text-[12.5px] font-medium transition-colors text-left truncate ${
                        checkoutMethod === pm.id
                          ? 'bg-navy text-pureWhite'
                          : 'bg-surface text-ink hover:bg-ash/60'
                      }`}
                    >
                      {pm.label}
                    </button>
                  ))}
                </div>
              </div>

              {checkoutMethod === 'vietqr' && (
                <div className="p-4 rounded-[10px] bg-canvas flex items-center gap-4">
                  <div className="w-20 h-20 rounded-[8px] bg-pureWhite border border-[#dfd7c9] flex items-center justify-center shrink-0">
                    <QrCode className="w-14 h-14 text-navy" strokeWidth={1.5} />
                  </div>
                  <div className="text-[12px] space-y-1 min-w-0">
                    <p className="font-semibold text-ink">MB Bank · TRIPMATE AI</p>
                    <p className="font-mono text-ink">STK: 0987 654 321</p>
                    <p className="text-muted truncate">Nội dung: TM-{checkoutItem.amountVnd}</p>
                  </div>
                </div>
              )}

              {(checkoutMethod === 'momo' || checkoutMethod === 'vnpay') && (
                <div className="p-4 rounded-[10px] bg-canvas flex items-center gap-3.5">
                  <div className="w-11 h-11 rounded-[10px] bg-pureWhite border border-[#dfd7c9] text-navy flex items-center justify-center shrink-0">
                    <Smartphone className="w-5 h-5" />
                  </div>
                  <div className="text-[12.5px] min-w-0">
                    <p className="font-semibold text-ink">
                      Mở ứng dụng {METHOD_SHORT[checkoutMethod]} để xác nhận
                    </p>
                    <p className="text-muted">Số dư được cộng ngay sau khi hoàn tất.</p>
                  </div>
                </div>
              )}

              {checkoutMethod === 'card' && (
                <div className="p-4 rounded-[10px] bg-canvas flex items-center justify-between gap-3 text-[13px]">
                  <div>
                    <p className="font-semibold text-ink">Visa •••• 4242</p>
                    <p className="text-[12px] text-muted">Hết hạn 08/29 · Nguyễn Minh An</p>
                  </div>
                  <span className="text-[11.5px] font-medium text-navy">Thẻ đã lưu</span>
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setCheckoutItem(null)}
                  className="h-10 px-4 rounded-[8px] text-[13px] font-medium text-muted hover:text-ink"
                >
                  Hủy
                </button>
                <button
                  type="button"
                  onClick={handleConfirmPayment}
                  className="h-10 px-5 rounded-[8px] bg-navy hover:bg-navyLight text-pureWhite text-[13.5px] font-medium transition-colors"
                >
                  Xác nhận thanh toán
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
