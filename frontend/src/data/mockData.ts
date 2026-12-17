import {
  Destination,
  Stop,
  ChecklistItem,
  ChatMessage,
  ProposalOption,
  PlanVersionSnapshot,
  TripEvent,
  AgentFlightOption,
  AgentHotelOption,
  HotelSelection,
  UserProfile,
  AppSettings,
  FriendContact,
  WalletState,
  PlanTier,
} from '../types';
import hoiAnMock from './mockTest.json';

export const DEFAULT_USER_PROFILE: UserProfile = {
  fullName: 'Nguyễn Minh An',
  shortName: 'An',
  email: 'an.nguyen@gmail.com',
  homeCity: 'Hà Nội',
  emergencyContact: '0912 345 678',
  dietaryTags: ['Không giới hạn', 'Ưu tiên quán sạch sẽ'],
  pacePreference: 'Nhẹ nhàng (đi bộ gần)',
  transportPreference: 'Đi bộ & Xe nhóm',
  defaultBudget: '4.500.000đ / người',
};

export const DEFAULT_APP_SETTINGS: AppSettings = {
  showAgentTrace: true,
  showAllPlanDetails: false,
  weatherRainAlert: true,
  joinRequestAlert: true,
  defaultInvitePolicy: 'APPROVAL_REQUIRED',
  defaultAllowGuestPreview: true,
  friendRequestPolicy: 'MANUAL_CONFIRM',
  currencyLabel: 'VND (đ)',
  distanceUnit: 'km & phút đi bộ',
  defaultExportFormat: 'Tệp lịch (.ics)',
};

export const TOKEN_RATE_PER_1000_VND = 2500;

export interface SubscriptionPlanSpec {
  id: PlanTier;
  name: string;
  priceVnd: number;
  monthlyTokens: number;
  badge?: string;
  summary: string;
  features: string[];
}

export const SUBSCRIPTION_PLANS: SubscriptionPlanSpec[] = [
  {
    id: 'free',
    name: 'Miễn phí',
    priceVnd: 0,
    monthlyTokens: 50000,
    summary: 'Khởi tạo phòng nhóm & dùng thử @TripMate.',
    features: [
      '50.000 token dùng thử @TripMate',
      'Tối đa 3 phòng nhóm đang mở',
      'Bản đồ cụm & bình chọn cơ bản',
    ],
  },
  {
    id: 'vip',
    name: 'VIP Cá nhân',
    priceVnd: 79000,
    monthlyTokens: 500000,
    badge: 'Phổ biến',
    summary: 'Duy trì server tốc độ cao cho trưởng nhóm đi thường xuyên.',
    features: [
      '500.000 token Agent mỗi tháng',
      'Không giới hạn số phòng & thành viên',
      'Ưu tiên xử lý tuyến & cảnh báo thời tiết thực',
    ],
  },
  {
    id: 'team',
    name: 'Team Pro',
    priceVnd: 199000,
    monthlyTokens: 1800000,
    summary: 'Quỹ token dùng chung cho nhóm lớn & câu lạc bộ.',
    features: [
      '1.800.000 token dùng chung cả nhóm',
      'Đồng bộ lịch sử phiên bản không giới hạn',
      'Hỗ trợ Pay-as-you-go liên tục không ngắt quãng',
    ],
  },
];

export const TOKEN_PACKS = [
  {
    id: 'pack-50k',
    label: '50.000 token',
    tokens: 50000,
    priceVnd: 25000,
    note: '~100 lượt hỏi đáp & gợi ý điểm cùng @TripMate',
  },
  {
    id: 'pack-200k',
    label: '200.000 token',
    tokens: 200000,
    priceVnd: 89000,
    note: 'Tiết kiệm 11% · Đủ cho cả nhóm đi nhiều chặng',
  },
  {
    id: 'pack-1m',
    label: '1.000.000 token',
    tokens: 1000000,
    priceVnd: 390000,
    note: 'Tiết kiệm 22% · Token cộng dồn không hết hạn',
  },
];

export const INITIAL_WALLET_STATE: WalletState = {
  planTier: 'free',
  tokenBalance: 125000,
  monthlyUsedTokens: 18500,
  payAsYouGoEnabled: false,
  payAsYouGoCapVnd: 200000,
  autoTopUpAmountVnd: 20000,
  preferredGateway: 'vietqr',
  transactions: [
    {
      id: 'tx-2',
      title: 'Nạp gói 50.000 token (+ thưởng mở tài khoản)',
      type: 'token_pack',
      amountVnd: 25000,
      tokensAdded: 75000,
      gateway: 'vietqr',
      status: 'success',
      createdAt: 'Hôm qua · 14:20',
    },
    {
      id: 'tx-1',
      title: 'Kích hoạt gói Miễn phí · Tặng 50.000 token đầu tiên',
      type: 'vip_plan',
      amountVnd: 0,
      tokensAdded: 50000,
      gateway: 'vietqr',
      status: 'success',
      createdAt: '10/11 · 09:00',
    },
  ],
};

export const INITIAL_FRIENDS: FriendContact[] = [
  { id: 'fr-1', name: 'Minh', note: 'Ăn chay không cay, đi bộ gần', mutualCount: 4, status: 'accepted', online: true },
  { id: 'fr-2', name: 'Huyền', note: 'Cafe thoáng mát, hóng gió', mutualCount: 3, status: 'accepted', online: true },
  { id: 'fr-3', name: 'Bảo', note: 'Nhóm Đà Lạt · điều phối xe 7 chỗ', mutualCount: 5, status: 'accepted', online: true },
  { id: 'fr-4', name: 'Dương', note: 'Nhóm Phú Quốc · Nam Đảo', mutualCount: 2, status: 'accepted', online: false },
  { id: 'fr-req-1', name: 'Ngọc Hà', note: 'Bạn chung nhóm Đà Lạt với Linh', mutualCount: 3, status: 'pending_incoming', requestedAt: '2 giờ trước' },
  { id: 'fr-req-2', name: 'Khánh Duy', note: 'Cùng nhóm chạy bộ Hồ Tây', mutualCount: 1, status: 'pending_incoming', requestedAt: 'Hôm qua' },
];

export const SAMPLE_FLIGHT_OPTIONS: AgentFlightOption[] = [
  {
    id: 'fl-vn163',
    airline: 'Vietnam Airlines',
    code: 'VN163 / VN174',
    route: 'Hà Nội (HAN) ↔ Đà Nẵng (DAD)',
    departTime: 'Đi 06:30 – 07:50',
    returnTime: 'Về 16:15 – 17:40',
    price: '1.850.000đ khứ hồi / ng',
    note: 'Kèm 23kg hành lý ký gửi, khớp xe đón 08:00 tại sân bay',
  },
  {
    id: 'fl-vj507',
    airline: 'Vietjet Air',
    code: 'VJ507 / VJ518',
    route: 'Hà Nội (HAN) ↔ Đà Nẵng (DAD)',
    departTime: 'Đi 08:15 – 09:35',
    returnTime: 'Về 17:00 – 18:20',
    price: '1.490.000đ khứ hồi / ng',
    note: 'Tiết kiệm nhất, có 7kg xách tay tiêu chuẩn',
  },
  {
    id: 'fl-qh103',
    airline: 'Bamboo Airways',
    code: 'QH103 / QH114',
    route: 'Hà Nội (HAN) ↔ Đà Nẵng (DAD)',
    departTime: 'Đi 07:10 – 08:30',
    returnTime: 'Về 16:45 – 18:05',
    price: '1.680.000đ khứ hồi / ng',
    note: 'Giờ bay ổn định, ít trễ chuyến buổi sáng',
  },
];

export const SAMPLE_HOTEL_OPTIONS: AgentHotelOption[] = [
  {
    id: 'ht-little-riverside',
    name: 'Little Riverside Hội An · Khách sạn ven sông',
    area: 'Minh An, Phố Cổ Hội An',
    distance: 'Đi bộ 350m ra Chùa Cầu',
    pricePerNight: '1.150.000đ / đêm',
    perPersonEst: '~760.000đ / ng (2 đêm)',
    note: 'Phòng rộng gần sông Hoài, có riêng thực đơn bữa sáng chay không cay',
    amenities: ['Ăn sáng chay', 'Gửi đồ sớm', 'Gần Phố Cổ'],
  },
  {
    id: 'ht-anio-boutique',
    name: 'Anio Boutique Hội An',
    area: 'Cẩm Châu, Hội An',
    distance: 'Đi bộ 550m vào Phố Cổ',
    pricePerNight: '980.000đ / đêm',
    perPersonEst: '~650.000đ / ng (2 đêm)',
    note: 'Không gian yên tĩnh, có xe đạp miễn phí dạo làng rau Trà Quế',
    amenities: ['Hồ bơi', 'Xe đạp miễn phí', 'Yên tĩnh'],
  },
  {
    id: 'ht-hoi-an-home',
    name: 'Maison Phố Cổ Homestay',
    area: 'Trần Phú, Minh An',
    distance: 'Đi bộ 180m',
    pricePerNight: '720.000đ / đêm',
    perPersonEst: '~480.000đ / ng (2 đêm)',
    note: 'Nằm ngay trục phố đi bộ, tiết kiệm chi phí nhất cho nhóm 3 người',
    amenities: ['Ngay phố đi bộ', 'Phòng 3 giường', 'Giá tốt'],
  },
];

export const DEFAULT_HOIAN_HOTEL: HotelSelection = {
  name: 'Little Riverside Hội An · Khách sạn ven sông',
  area: 'Minh An, Phố Cổ Hội An',
  distanceToCenter: 'Cách Chùa Cầu 350m',
  checkIn: '12/12 (gửi đồ 09:15)',
  checkOut: '14/12 (12:00)',
  pricePerNight: '1.150.000đ / đêm',
  perPersonEst: '~760.000đ / ng (2 đêm)',
  amenities: ['Ăn sáng chay', 'Gửi hành lý sớm'],
};

export const SPOTLIGHT_PHOTO = {
  id: 'f178793136',
  src: 'assets/img/photo-f178793136.webp',
  srcset: 'assets/img/photo-f178793136-500.webp 500w, assets/img/photo-f178793136-960.webp 960w, assets/img/photo-f178793136.webp 1280w',
  width: 1280,
  height: 853,
  alt: 'Làng chài Sakrisoy soi bóng trên mặt vịnh xanh ngọc dưới dãy núi tuyết Lofoten, Na Uy',
};

export const LANTERN_FEATURE_PHOTO = {
  id: 'f67525416',
  src: 'assets/img-stops/photo-f67525416.webp',
  srcset: 'assets/img-stops/photo-f67525416-500.webp 500w, assets/img-stops/photo-f67525416-960.webp 960w, assets/img-stops/photo-f67525416.webp 1280w',
  width: 1280,
  height: 853,
  alt: 'Đèn lồng lụa đỏ tỏa ánh sáng ấm áp tại phố cổ Hội An về đêm',
};

export const CURATED_DESTINATIONS: Destination[] = [
  // === VIỆT NAM ===
  {
    id: 'hoian',
    name: 'Phố Cổ Hội An',
    province: 'Quảng Nam',
    country: 'Việt Nam',
    region: 'vietnam',
    coords: '15.8801° N, 108.3380° E',
    tag: 'Di sản & Ẩm thực',
    tilt: '0deg',
    image: 'assets/img/photo-f196906146.webp',
    srcset: 'assets/img/photo-f196906146-500.webp 500w, assets/img/photo-f196906146-960.webp 960w, assets/img/photo-f196906146.webp 1280w',
    width: 1280,
    height: 826,
    alt: 'Sông Thu Bồn phẳng lặng phản chiếu dãy nhà tường vàng cổ kính và thuyền gỗ Hội An',
    postmark: 'VN · QUẢNG NAM',
    desc: 'Phố cổ bên sông Thu Bồn với cụm điểm dừng đi bộ ≤ 2.5km, ẩm thực Cao Lầu và hoạt động thả hoa đăng.',
    suggestedDuration: '3 ngày 2 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'halong',
    name: 'Vịnh Hạ Long',
    province: 'Quảng Ninh',
    country: 'Việt Nam',
    region: 'vietnam',
    coords: '20.9101° N, 107.1839° E',
    tag: 'Biển đảo & Du thuyền',
    tilt: '0deg',
    image: 'assets/img/photo-f86306067.webp',
    srcset: 'assets/img/photo-f86306067-500.webp 500w, assets/img/photo-f86306067-960.webp 960w, assets/img/photo-f86306067.webp 1280w',
    width: 1280,
    height: 853,
    alt: 'Cột buồm gỗ lướt qua vùng núi đá vôi mờ sương sớm trên Vịnh Hạ Long',
    postmark: 'VN · QUẢNG NINH',
    desc: 'Hành trình du thuyền ngủ đêm giữa hàng nghìn đảo đá vôi, chèo kayak hang Luồn và tắm biển Ti Tốp.',
    suggestedDuration: '2 ngày 1 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'ninhbinh',
    name: 'Tràng An Ninh Bình',
    province: 'Ninh Bình',
    country: 'Việt Nam',
    region: 'vietnam',
    coords: '20.2506° N, 105.9745° E',
    tag: 'Sinh thái & Hang động',
    tilt: '0deg',
    image: 'assets/img/photo-f67525414.webp',
    srcset: 'assets/img/photo-f67525414-500.webp 500w, assets/img/photo-f67525414-960.webp 960w, assets/img/photo-f67525414.webp 1280w',
    width: 1280,
    height: 853,
    alt: 'Thuyền nan lướt trên dòng sông Ngô Đồng giữa thung lũng núi đá vôi xanh thẫm tại Ninh Bình',
    postmark: 'VN · NINH BÌNH',
    desc: 'Đi thuyền xuyên hang động đá vôi Tràng An, đạp xe qua đồng lúa Tam Cốc và ngắm toàn cảnh Hang Múa.',
    suggestedDuration: '1 ngày (Dã ngoại)',
    suggestedScope: 'DAY_HANGOUT'
  },
  {
    id: 'taybac',
    name: 'Ruộng bậc thang Tây Bắc',
    province: 'Lào Cai & Sơn La',
    country: 'Việt Nam',
    region: 'vietnam',
    coords: '22.3364° N, 103.8438° E',
    tag: 'Trekking & Mùa nước đổ',
    tilt: '0deg',
    image: 'assets/img/photo-f105606766-960.webp',
    srcset: 'assets/img/photo-f105606766-500.webp 500w, assets/img/photo-f105606766-960.webp 960w',
    width: 960,
    height: 640,
    alt: 'Các tầng ruộng bậc thang ngập nước mùa đổ ải óng ánh dưới nắng trên triền núi Tây Bắc',
    postmark: 'VN · TÂY BẮC',
    desc: 'Cung trekking nhẹ qua bản làng, nghỉ homestay săn mây và chia sẻ bữa tối lẩu cá hồi vùng cao.',
    suggestedDuration: '3 ngày 2 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'danang',
    name: 'Đà Nẵng',
    province: 'Đà Nẵng',
    country: 'Việt Nam',
    region: 'vietnam',
    coords: '16.0544° N, 108.2022° E',
    tag: 'Biển & Đô thị trẻ',
    tilt: '0deg',
    image: 'assets/img/photo-f108162444.webp',
    srcset: 'assets/img/photo-f108162444-500.webp 500w, assets/img/photo-f108162444-960.webp 960w, assets/img/photo-f108162444.webp 1280w',
    width: 1280,
    height: 853,
    alt: 'Cầu Rồng bắc qua sông Hàn rực sáng dưới bầu trời hoàng hôn cam tím tại Đà Nẵng',
    postmark: 'VN · ĐÀ NẴNG',
    desc: 'Thành phố biển sôi động, dễ ghép tour bán đảo Sơn Trà, Ngũ Hành Sơn hoặc nối tuyến thẳng về Hội An.',
    suggestedDuration: '3 ngày 2 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'hue',
    name: 'Cố Đô Huế',
    province: 'Thừa Thiên Huế',
    country: 'Việt Nam',
    region: 'vietnam',
    coords: '16.4637° N, 107.5909° E',
    tag: 'Hoàng thành & Nhã nhạc',
    tilt: '0deg',
    image: 'assets/img/photo-f85839492.webp',
    srcset: 'assets/img/photo-f85839492-500.webp 500w, assets/img/photo-f85839492-960.webp 960w, assets/img/photo-f85839492.webp 1280w',
    width: 1280,
    height: 853,
    alt: 'Con đường lát gạch ven hào nước hướng vào lầu Ngũ Phụng của Đại Nội Huế',
    postmark: 'VN · CỐ ĐÔ HUẾ',
    desc: 'Lịch trình chậm qua Đại Nội, lăng tẩm triều Nguyễn và trải nghiệm ẩm thực cung đình truyền thống.',
    suggestedDuration: '2 ngày 1 đêm',
    suggestedScope: 'VACATION'
  },

  // === ĐÔNG NAM Á ===
  {
    id: 'luangprabang',
    name: 'Luang Prabang',
    province: 'Luang Prabang',
    country: 'Lào',
    region: 'asean',
    coords: '19.8845° N, 102.1350° E',
    tag: 'Phố di sản bên Mekong',
    tilt: '0deg',
    image: 'assets/img/photo-f64701641-960.webp',
    srcset: 'assets/img/photo-f64701641-500.webp 500w, assets/img/photo-f64701641-960.webp 960w',
    width: 960,
    height: 636,
    alt: 'Toàn cảnh phố cổ Luang Prabang mái ngói đỏ nép mình bên sông Nam Khan và dãy núi xanh',
    postmark: 'LA · MEKONG',
    desc: 'Nhịp sống tĩnh tại bên ngã ba sông Mekong – Nam Khan, chùa cổ mái cong và thác Kuang Si xanh ngọc.',
    suggestedDuration: '4 ngày 3 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'bali',
    name: 'Ubud, Bali',
    province: 'Bali',
    country: 'Indonesia',
    region: 'asean',
    coords: '8.5069° S, 115.2625° E',
    tag: 'Thiên nhiên & Nghỉ dưỡng',
    tilt: '0deg',
    image: 'assets/img/photo-f152722165-960.webp',
    srcset: 'assets/img/photo-f152722165-500.webp 500w, assets/img/photo-f152722165-960.webp 960w',
    width: 960,
    height: 640,
    alt: 'Ruộng bậc thang xanh mướt xen kẽ những rặng dừa nhiệt đới tại vùng cao nguyên Bali',
    postmark: 'ID · BALI',
    desc: 'Tụ điểm nhóm bạn yêu thiên nhiên, cân bằng giữa ruộng bậc thang Tegalalang, villa riêng và ẩm thực lành mạnh.',
    suggestedDuration: '4 ngày 3 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'singapore',
    name: 'Marina Bay, Singapore',
    province: 'Marina Bay',
    country: 'Singapore',
    region: 'asean',
    coords: '1.2834° N, 103.8607° E',
    tag: 'Đô thị & Bảo tàng',
    tilt: '0deg',
    image: 'assets/img/photo-f137548489.webp',
    srcset: 'assets/img/photo-f137548489-500.webp 500w, assets/img/photo-f137548489-960.webp 960w, assets/img/photo-f137548489.webp 1280w',
    width: 1280,
    height: 727,
    alt: 'Cầu xoắn ốc Helix rực ánh đèn nối tới Marina Bay Sands và bảo tàng ArtScience tại Singapore',
    postmark: 'SG · SINGAPORE',
    desc: 'Phối hợp tuyến MRT quanh vịnh Marina, bảo tàng ArtScience và phương án trú mưa ở Gardens by the Bay.',
    suggestedDuration: '3 ngày 2 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'chiangmai',
    name: 'Chiang Mai',
    province: 'Chiang Mai',
    country: 'Thái Lan',
    region: 'asean',
    coords: '18.7883° N, 98.9853° E',
    tag: 'Chùa cổ & Cà phê phố cũ',
    tilt: '0deg',
    image: 'assets/img/photo-f110678324.webp',
    srcset: 'assets/img/photo-f110678324-500.webp 500w, assets/img/photo-f110678324-960.webp 960w, assets/img/photo-f110678324.webp 1280w',
    width: 1280,
    height: 853,
    alt: 'Bên trong điện thờ mạ vàng truyền thống tại chùa Wat Phra Sing ở trung tâm cổ trấn Chiang Mai',
    postmark: 'TH · CHIANG MAI',
    desc: 'Đi bộ quanh khu thành cổ Wat Phra Sing, chọn quán cà phê Nimman và chợ đêm cuối tuần theo cụm gần.',
    suggestedDuration: '4 ngày 3 đêm',
    suggestedScope: 'VACATION'
  },

  // === THẾ GIỚI ===
  {
    id: 'kyoto',
    name: 'Kyoto',
    province: 'Kansai',
    country: 'Nhật Bản',
    region: 'world',
    coords: '35.0394° N, 135.7292° E',
    tag: 'Chùa Vàng & Phố trà đạo',
    tilt: '0deg',
    image: 'assets/img/photo-kyoto-kinkakuji.jpg',
    srcset: 'assets/img/photo-kyoto-kinkakuji-500.jpg 500w, assets/img/photo-kyoto-kinkakuji-960.jpg 960w, assets/img/photo-kyoto-kinkakuji.jpg 1280w',
    width: 1280,
    height: 800,
    alt: 'Chùa Vàng Kinkaku-ji phản chiếu lung linh trên mặt hồ Kyoko-chi giữa rừng thông tại Kyoto',
    postmark: 'JP · KYOTO',
    desc: 'Hành trình qua Chùa Vàng Kinkaku-ji, phố cổ Higashiyama, rừng cổng đỏ Fushimi Inari và thưởng trà Uji.',
    suggestedDuration: '5 ngày 4 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'santorini',
    name: 'Oia, Santorini',
    province: 'Cyclades',
    country: 'Hy Lạp',
    region: 'world',
    coords: '36.4618° N, 25.3753° E',
    tag: 'Địa Trung Hải & Hoàng hôn',
    tilt: '0deg',
    image: 'assets/img/photo-f159090912.webp',
    srcset: 'assets/img/photo-f159090912-500.webp 500w, assets/img/photo-f159090912-960.webp 960w, assets/img/photo-f159090912.webp 1280w',
    width: 1280,
    height: 853,
    alt: 'Những mái vòm xanh cobalt và nhà vách trắng nằm trên triền vách đá nhìn ra vịnh biển Santorini',
    postmark: 'GR · AEGEAN',
    desc: 'Phân chia hợp lý khung giờ tham quan tránh nắng gắt, chốt nhà hàng vách đá nhìn ra biển Aegean.',
    suggestedDuration: '4 ngày 3 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'dolomites',
    name: 'Dãy núi Dolomites',
    province: 'South Tyrol',
    country: 'Ý',
    region: 'world',
    coords: '46.5405° N, 11.8768° E',
    tag: 'Alps & Săn bình minh',
    tilt: '0deg',
    image: 'assets/img/photo-f114984120.webp',
    srcset: 'assets/img/photo-f114984120-500.webp 500w, assets/img/photo-f114984120-960.webp 960w, assets/img/photo-f114984120.webp 1280w',
    width: 1280,
    height: 853,
    alt: 'Ánh hoàng hôn nhuộm cam hồng các đỉnh đá vôi sắc nhọn nhô lên trên biển mây rừng thông Dolomites',
    postmark: 'IT · DOLOMITES',
    desc: 'Phối hợp cung đường lái xe qua đèo núi và phương án thay thế hồ Braies trong ngày thời tiết nhiều sương.',
    suggestedDuration: '4 ngày 3 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'positano',
    name: 'Positano, Amalfi',
    province: 'Campania',
    country: 'Ý',
    region: 'world',
    coords: '40.6281° N, 14.4850° E',
    tag: 'Bờ biển & Đường bộ ven vách',
    tilt: '0deg',
    image: 'assets/img/photo-f168876815.webp',
    srcset: 'assets/img/photo-f168876815-500.webp 500w, assets/img/photo-f168876815-960.webp 960w, assets/img/photo-f168876815.webp 1280w',
    width: 1280,
    height: 962,
    alt: 'Ngôi làng nhiều màu sắc xếp tầng dọc sườn núi đá lao xuống bãi biển Positano vùng Amalfi',
    postmark: 'IT · AMALFI',
    desc: 'Điều phối giờ phà biển và điểm dừng ngắm cảnh ven đường đèo cho nhóm đi bằng tàu hoặc xe thuê.',
    suggestedDuration: '3 ngày 2 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'cappadocia',
    name: 'Cappadocia',
    province: 'Nevsehir',
    country: 'Thổ Nhĩ Kỳ',
    region: 'world',
    coords: '38.6431° N, 34.8289° E',
    tag: 'Khinh khí cầu & Thung lũng đá',
    tilt: '0deg',
    image: 'assets/img/photo-f71433262-960.webp',
    srcset: 'assets/img/photo-f71433262-500.webp 500w, assets/img/photo-f71433262-960.webp 960w',
    width: 960,
    height: 653,
    alt: 'Những quả khinh khí cầu rực rỡ bay trên các cột đá núi lửa thung lũng Cappadocia lúc bình minh',
    postmark: 'TR · ANATOLIA',
    desc: 'Xây sẵn phương án dự phòng ngày gió lớn hoãn bay để nhóm vẫn trọn vẹn khám phá thành phố ngầm.',
    suggestedDuration: '3 ngày 2 đêm',
    suggestedScope: 'VACATION'
  },
  {
    id: 'hallstatt',
    name: 'Làng Hồ Hallstatt',
    province: 'Salzkammergut',
    country: 'Áo',
    region: 'world',
    coords: '47.5622° N, 13.6493° E',
    tag: 'Làng cổ & Hồ núi Alps',
    tilt: '0deg',
    image: 'assets/img/photo-f80248676-960.webp',
    srcset: 'assets/img/photo-f80248676-500.webp 500w, assets/img/photo-f80248676-960.webp 960w',
    width: 960,
    height: 539,
    alt: 'Dãy nhà gỗ mái nhọn ven hồ xanh lục bình yên dựa lưng vào sườn rừng thông Hallstatt, Áo',
    postmark: 'AT · HALLSTATT',
    desc: 'Lịch trình tham quan trong ngày kết hợp tuyến tàu hỏa từ Salzburg và cáp treo mỏ muối.',
    suggestedDuration: '1 ngày (Dã ngoại)',
    suggestedScope: 'DAY_HANGOUT'
  }
];

export const VIETNAM_COLLAGE_DESTINATIONS: Destination[] = CURATED_DESTINATIONS.slice(0, 6);

export const ALL_DAY_1_STOPS: Stop[] = hoiAnMock.day1Stops as Stop[];
export const INITIAL_STOPS: Stop[] = ALL_DAY_1_STOPS.slice(0, 2);
export const INITIAL_REVEALED_STOPS: Stop[] = [...INITIAL_STOPS];

export const ALL_DAY_2_STOPS: Stop[] = hoiAnMock.day2Stops as Stop[];
export const INITIAL_DAY_2_REVEALED_STOPS: Stop[] = ALL_DAY_2_STOPS.slice(0, 1);

export const ALL_DAY_3_STOPS: Stop[] = hoiAnMock.day3Stops as Stop[];
export const INITIAL_DAY_3_REVEALED_STOPS: Stop[] = ALL_DAY_3_STOPS.slice(0, 1);

export const PROPOSALS: Record<string, ProposalOption> = hoiAnMock.proposals as Record<string, ProposalOption>;

export const INITIAL_VERSION_HISTORY: PlanVersionSnapshot[] = [
  {
    version: 'v1',
    stageLabel: 'Khung hướng đi & chọn quán từng ngày',
    status: 'VOTING',
    createdAt: '09:05 · Chọn hướng Phố Cổ',
    note: 'Cả nhóm thống nhất hướng Di sản & Ẩm thực Phố Cổ và bắt đầu chọn quán ăn, điểm tham quan cho 3 ngày.',
    day1Summary: [
      { name: 'Ga Đà Nẵng -> Hội An', time: '08:00 - 09:15', status: 'SELECTED_AFTER_VOTE' },
      { name: 'Bữa sáng: Bánh Mì Phố Cổ (2 gợi ý)', time: '09:30 - 10:30', status: 'VOTING_OPEN' },
      { name: 'Cụm Di Sản & Hội Quán (2 gợi ý)', time: '10:45 - 12:00', status: 'VOTING_OPEN' },
      { name: 'Bữa Trưa: Chay & Mặn (2 gợi ý)', time: '12:15 - 14:15', status: 'VOTING_OPEN' },
      { name: 'Chiều 14:45 (3 gợi ý)', time: '14:45 - 16:45', status: 'VOTING_OPEN' },
      { name: 'Đêm Hoa Đăng Sông Hoài', time: '18:15 - 20:30', status: 'VOTING_OPEN' }
    ]
  }
];

export const INITIAL_CHECKLIST: ChecklistItem[] = [
  { id: 1, text: 'Đặt xe 7 chỗ đón ga/sân bay Đà Nẵng về Phố Cổ', category: 'Di chuyển', assignedTo: 'An', done: true },
  { id: 2, text: 'Xác nhận bàn riêng món chay & không ớt tại Bếp Cuốn', category: 'Ăn uống', assignedTo: 'Minh', done: false },
  { id: 3, text: 'Chuẩn bị ô gọn nhẹ & áo mưa mỏng cho khung chiều 15:30', category: 'Hành lý', assignedTo: 'Huyền', done: false },
  { id: 4, text: 'Mua vé tham quan Phố Cổ Hội An (120.000đ/người)', category: 'Vé & Hồ sơ', assignedTo: 'An', done: true }
];

export const INITIAL_CHAT_MESSAGES: ChatMessage[] = [
  {
    id: 1,
    sender: 'user',
    name: 'An (Trưởng phòng)',
    time: '09:00',
    text: 'T vừa mở phòng Hội An 3N2Đ cuối tuần tới nè. Minh với Huyền nhắn thử thời gian, ngân sách hay món kiêng ở đây nhé, lúc nào cần gợi ý lịch thì mình gọi @TripMate.',
  },
];

export const MEMBER_DESIRES = [
  { name: 'An', color: 'bg-navy text-white', want: 'Thích chụp ảnh Phố Cổ, thử Cao Lầu và đi thuyền sông Hoài' },
  { name: 'Minh', color: 'bg-moss text-white', want: 'Ăn chay trường, kiêng đồ cay hoàn toàn và ngại di chuyển xa' },
  { name: 'Huyền', color: 'bg-terracotta text-white', want: 'Nhịp vừa sức, thích cafe thoáng mát và hóng gió biển' }
];

export interface DemoStep {
  stepIndex: number;
  badge: string;
  label: string;
  userPrompt: string;
  title: string;
  actor: string;
  desc: string;
}

export const DEMO_SCENARIO_STEPS: DemoStep[] = hoiAnMock.demoScenarioSteps as DemoStep[];

export interface DestinationSamplePreset {
  day1Stops: Stop[];
  day2Stops: Stop[];
  day3Stops: Stop[];
  introMessages: ChatMessage[];
}

const buildGenericStop = (
  id: string,
  name: string,
  time: string,
  category: Stop['category'],
  address: string,
  cost: string,
  image: string,
  desc: string,
  lat: number,
  lng: number,
  distance: string,
  duration: string,
  mode: string
): Stop => ({
  id,
  name,
  time,
  category,
  categoryTag: category === 'food' ? 'ẨM THỰC' : category === 'indoor' ? 'TRONG NHÀ' : 'THAM QUAN',
  categoryColor: category === 'food' ? 'bg-terracotta text-white' : category === 'indoor' ? 'bg-moss text-white' : 'bg-navy text-white',
  address,
  cost,
  image,
  desc,
  lat,
  lng,
  transitFromPrev: { distance, duration, mode, haversineOk: true },
  votesUp: 3,
  votesDown: 0,
  hearts: 2,
  voters: ['An', 'Minh', 'Huyền'],
  isSlotConfirmed: true,
  status: 'SELECTED_AFTER_VOTE',
});

export function getDestinationSamplePreset(destinationName: string): DestinationSamplePreset | null {
  const nameLower = destinationName.toLowerCase();
  const dest = CURATED_DESTINATIONS.find((d) => nameLower.includes(d.name.toLowerCase()) || d.name.toLowerCase().includes(nameLower));
  if (!dest || dest.id === 'hoian') return null;

  if (dest.id === 'kyoto') {
    return {
      day1Stops: [
        buildGenericStop('ky-1', 'Chùa Vàng Kinkaku-ji', '08:30 - 10:30', 'sightseeing', '1 Kinkakujicho, Kita Ward, Kyoto', '500 JPY (~85.000đ)', 'assets/img/photo-kyoto-kinkakuji.jpg', 'Đi sớm tránh đông khách để chụp toàn cảnh chùa vàng soi bóng xuống hồ Kyoko-chi.', 35.0394, 135.7292, 'Xuất phát', '15 phút', 'Tàu & Bus nội đô'),
        buildGenericStop('ky-2', 'Chợ Ẩm Thực Nishiki (Có món chay Shojin)', '11:30 - 13:30', 'food', 'Nakagyo Ward, Kyoto', '1.800 JPY (~300.000đ)', 'assets/img/photo-kyoto-kinkakuji-960.jpg', 'Khu chợ có mái che dài 400m với nhiều quầy đậu hũ, bánh matcha và hải sản nướng.', 35.0050, 135.7649, '5.2 km', '22 phút', 'Tuyến Bus 205'),
        buildGenericStop('ky-3', 'Phố Cổ Higashiyama & Chùa Kiyomizu-dera', '14:30 - 17:30', 'sightseeing', 'Higashiyama Ward, Kyoto', '400 JPY (~70.000đ)', 'assets/img/photo-f48572112.webp', 'Dạo dốc đá lát Sannenzaka, uống trà matcha truyền thống và ngắm hoàng hôn từ ban công gỗ.', 34.9949, 135.7850, '2.1 km', '18 phút', 'Đi bộ ven sông Kamo'),
      ],
      day2Stops: [
        buildGenericStop('ky-4', 'Đền Fushimi Inari Taisha (Nghìn Cổng Đỏ)', '07:30 - 10:00', 'sightseeing', '68 Fukakusa Yabunouchicho, Fushimi, Kyoto', 'Miễn phí', 'assets/img/photo-kyoto-kinkakuji-960.jpg', 'Đi bộ xuyên dãy cổng torii đỏ rực vào buổi sáng mát.', 34.9671, 135.7727, '3.5 km', '12 phút', 'Tàu JR Nara Line'),
      ],
      day3Stops: [
        buildGenericStop('ky-5', 'Rừng Tre Arashiyama & Cầu Togetsukyo', '08:30 - 12:00', 'outdoor', 'Ukyo Ward, Kyoto', 'Miễn phí', 'assets/img/photo-f48572112.webp', 'Tản bộ giữa hàng tre xanh cao vút và ăn trưa đậu hũ Yudofu bên sông Katsura.', 35.0168, 135.6713, '11 km', '28 phút', 'Tàu JR Sagano Line'),
      ],
      introMessages: [
        { id: 101, sender: 'user', name: 'An (Trưởng phòng)', time: '09:00', text: 'T vừa mở lịch mẫu Kyoto 5N4Đ nè! Ngày 1 đi Kinkaku-ji buổi sáng rồi trưa ghé chợ Nishiki có mái che luôn.' },
        { id: 102, sender: 'friend', name: 'Minh', time: '09:02', text: 'Chợ Nishiki có nhiều món đậu hũ chay truyền thống của Kyoto á, t thấy hợp lý quá!' },
        { id: 103, sender: 'friend', name: 'Huyền', time: '09:03', text: 'Chiều dạo Higashiyama ngắm hoàng hôn nữa là chuẩn bài. Có muốn thêm quán trà Uji nào không mọi người?' },
      ],
    };
  }

  if (dest.id === 'singapore') {
    return {
      day1Stops: [
        buildGenericStop('sg-1', 'Cầu Xoắn Ốc Helix & ArtScience Museum', '09:30 - 12:00', 'indoor', '6 Bayfront Ave, Marina Bay, Singapore', '30 SGD (~560.000đ)', 'assets/img/photo-f137548489.webp', 'Đi bộ qua cầu Helix, tham quan triển lãm ánh sáng tương tác trong nhà mát mẻ.', 1.2863, 103.8593, 'Xuất phát', '8 phút', 'MRT Bayfront'),
        buildGenericStop('sg-2', 'Lau Pa Sat Hawker Centre (Chay & Mặn)', '12:30 - 14:00', 'food', '18 Raffles Quay, Singapore', '15 SGD (~280.000đ)', 'assets/img/photo-f137548489-960.webp', 'Khu ẩm thực đa dạng có quầy cơm gà Hải Nam lẫn quầy chay Ấn Độ / Hoa ngồi chung bàn.', 1.2805, 103.8504, '1.2 km', '14 phút', 'Đi bộ có mái che'),
        buildGenericStop('sg-3', 'Gardens by the Bay · Cloud Forest', '15:00 - 18:30', 'indoor', '18 Marina Gardens Dr, Singapore', '32 SGD (~600.000đ)', 'assets/img/photo-f137548489.webp', 'Nhà kính thác nước mát lạnh tránh nắng chiều và ngắm màn trình diễn ánh sáng Supertree lúc tối.', 1.2816, 103.8636, '1.6 km', '10 phút', 'MRT Bayfront'),
      ],
      day2Stops: [
        buildGenericStop('sg-4', 'Phố Sắc Màu Haji Lane & Kampong Glam', '10:00 - 13:00', 'sightseeing', 'Haji Lane, Bugis, Singapore', 'Miễn phí', 'assets/img/photo-f137548489-960.webp', 'Dạo phố tranh tường, uống cà phê thủ công và mua quà lưu niệm.', 1.3008, 103.8588, '2.4 km', '12 phút', 'MRT Bugis'),
      ],
      day3Stops: [
        buildGenericStop('sg-5', 'Jewel Changi Rain Vortex', '10:00 - 13:30', 'indoor', '78 Airport Blvd, Singapore', 'Miễn phí', 'assets/img/photo-f137548489.webp', 'Chiêm ngưỡng thác nước trong nhà cao nhất thế giới trước giờ ra cửa bay.', 1.3602, 103.9898, '16 km', '25 phút', 'MRT Changi'),
      ],
      introMessages: [
        { id: 201, sender: 'user', name: 'An (Trưởng phòng)', time: '09:00', text: 'Lịch mẫu Marina Bay Singapore 3N2Đ đây nè! Mấy điểm đều nối thẳng MRT với lối đi bộ có mái che.' },
        { id: 202, sender: 'friend', name: 'Huyền', time: '09:02', text: 'Chiều vào Cloud Forest mát rượi luôn khỏi sợ nắng hay mưa rào đột xuất.' },
      ],
    };
  }

  // Dynamic authentic preset for any other VN / ASEAN / World destination using its real lat/lng from CURATED_DESTINATIONS
  const [latStr, lngStr] = dest.coords.split(',');
  const latVal = parseFloat(latStr) * (latStr.includes('S') ? -1 : 1) || 16.0544;
  const lngVal = parseFloat(lngStr) * (lngStr.includes('W') ? -1 : 1) || 108.2022;

  return {
    day1Stops: [
      buildGenericStop(`${dest.id}-1`, `Điểm đón trung tâm ${dest.name}`, '09:00 - 11:30', 'sightseeing', `${dest.province}, ${dest.country}`, 'Theo thực tế', dest.image, dest.desc, latVal, lngVal, 'Xuất phát', '10 phút', 'Di chuyển trung tâm'),
      buildGenericStop(`${dest.id}-2`, `Ẩm thực địa phương tại ${dest.name}`, '12:00 - 13:45', 'food', `Khu trung tâm ${dest.province}`, '250.000đ / ng', dest.image, `Quán ăn đặc sản bản địa có tùy chọn tách món cay và phần ăn chay cho nhóm.`, latVal + 0.0045, lngVal + 0.0038, '0.7 km', '9 phút', 'Đi bộ'),
      buildGenericStop(`${dest.id}-3`, `Điểm ngắm cảnh chiều ${dest.name}`, '15:00 - 17:30', 'outdoor', `${dest.province}, ${dest.country}`, '150.000đ / ng', dest.image, `Không gian mở ngắm cảnh hoàng hôn đẹp nhất tại ${dest.name}, có điểm trú mưa gần kề.`, latVal - 0.0038, lngVal + 0.0052, '0.9 km', '11 phút', 'Đi bộ / Xe điện'),
    ],
    day2Stops: [
      buildGenericStop(`${dest.id}-4`, `Khám phá vùng lân cận ${dest.name}`, '09:00 - 15:00', 'sightseeing', `${dest.province}, ${dest.country}`, '350.000đ / ng', dest.image, `Trải nghiệm văn hóa và cảnh quan thiên nhiên đặc trưng của ${dest.country}.`, latVal + 0.008, lngVal - 0.004, '1.5 km', '15 phút', 'Xe nhóm'),
    ],
    day3Stops: [
      buildGenericStop(`${dest.id}-5`, `Cà phê sáng & Mua quà ${dest.name}`, '09:00 - 11:30', 'indoor', `Trung tâm ${dest.province}`, '120.000đ / ng', dest.image, `Nghỉ ngơi thư giãn tổng kết chuyến đi trước khi ra sân bay / ga tàu.`, latVal - 0.002, lngVal - 0.003, '0.8 km', '10 phút', 'Đi bộ'),
    ],
    introMessages: [
      { id: 301, sender: 'user', name: 'An (Trưởng phòng)', time: '09:00', text: `T vừa mở phòng mẫu ${dest.name} (${dest.suggestedDuration || '3 ngày 2 đêm'}) cho cả nhóm xem thử nè!` },
      { id: 302, sender: 'friend', name: 'Huyền', time: '09:02', text: `Nhìn bản đồ ${dest.name} các điểm gom gần nhau gọn ghẽ ghê. Mọi người xem thêm bớt điểm nào thì nhắn vào đây nhé.` },
    ],
  };
}

export const INITIAL_TRIP_EVENTS: TripEvent[] = [
  {
    id: 'trip-hoian',
    title: 'Phố Cổ Hội An · 3 ngày 2 đêm',
    destination: 'Phố Cổ Hội An',
    startDate: '2026-12-12',
    endDate: '2026-12-14',
    duration: '3 ngày 2 đêm',
    scope: 'VACATION',
    coverImage: 'assets/img/photo-f196906146.webp',
    status: 'PLANNING',
    invitePolicy: 'APPROVAL_REQUIRED',
    allowGuestPreview: true,
    members: [
      { id: 'm1', name: 'An (Bạn)', role: 'host', note: 'Chụp ảnh Phố Cổ, thử Cao Lầu', joinedAt: '08:50' },
      { id: 'm2', name: 'Minh', role: 'member', note: 'Ăn chay không cay, đi bộ gần', joinedAt: '08:55' },
      { id: 'm3', name: 'Huyền', role: 'member', note: 'Cafe thoáng mát, gió biển', joinedAt: '08:58' },
    ],
    joinRequests: [
      {
        id: 'req-1',
        name: 'Tuấn Anh',
        note: 'Mình là bạn cấp 3 của Minh, xin vào xem lịch để ghép đi chung Ngày 2 nhé!',
        requestedAt: '09:12',
        status: 'pending',
      },
    ],
    planStage: 'proposals',
    selectedProposalKey: 'A',
    planVersionLabel: 'Bản 1 · Đang bình chọn',
    isFinalLocked: false,
    hotelInfo: DEFAULT_HOIAN_HOTEL,
    day1Stops: INITIAL_REVEALED_STOPS,
    day2Stops: ALL_DAY_2_STOPS.slice(0, 1),
    day3Stops: ALL_DAY_3_STOPS.slice(0, 1),
    messages: INITIAL_CHAT_MESSAGES,
    checklist: INITIAL_CHECKLIST,
    memories: [
      {
        id: 'mem-ha-1',
        title: 'Đêm hoa đăng sông Hoài & bữa cơm chung bàn tại Phố Cổ',
        locationArea: 'Phố Cổ Hội An',
        rating: 5,
        author: 'An',
        stopName: 'Bờ sông Hoài · Hội An',
        dayLabel: 'Ngày 1 · Buổi tối',
        caption: 'Đi bộ dọc trục Trần Phú chưa tới 800m đã gom đủ Hội Quán, Bếp Cuốn có riêng suất chay cho Minh và bến thuyền Bạch Đằng. Lúc trời kéo mưa nhẹ 15:30 cả nhóm chuyển thẳng vào Nhà Cổ Tấn Ký cách 300m nên không lỡ một nhịp nào.',
        image: 'assets/img-stops/photo-f67525416.webp',
        createdAt: 'Hôm nay · 09:20',
        likes: ['Minh', 'Huyền'],
        comments: [
          { id: 'c1', author: 'Huyền', text: 'Ánh đèn lồng buổi tối đẹp quá, nhớ giữ lịch thuyền 18h30 cho nhóm sau nhé!', time: '09:22' },
        ],
      },
      {
        id: 'mem-ha-2',
        title: 'Sáng sớm làng gốm Thanh Hà ven sông Thu Bồn',
        locationArea: 'Phố Cổ Hội An',
        rating: 5,
        author: 'Minh',
        stopName: 'Làng Gốm Thanh Hà · Hội An',
        dayLabel: 'Ngày 3 · Buổi sáng',
        caption: 'Không khí buổi sáng ở làng gốm rất dịu và ít đông, nghệ nhân hướng dẫn tận tình cách chuốt đất sét. Sau đó ghé quán trà thảo mộc nghỉ chân trước khi xe đón ra sân bay Đà Nẵng.',
        image: 'assets/img-stops/photo-f154802554-960.webp',
        createdAt: 'Hôm nay · 10:15',
        likes: ['An'],
        comments: [],
      },
    ],
    ratings: [
      {
        id: 'rat-ha-1',
        member: 'Minh',
        rating: 5,
        favoriteStop: 'Bếp Cuốn Hội An',
        review: 'Lịch trình gom cụm đi bộ rất vừa sức, có sẵn gợi ý món chay riêng ngồi chung bàn.',
        time: '09:30',
      },
    ],
  },
  {
    id: 'trip-dalat',
    title: 'Đà Lạt Mùa Hoa · 4 ngày 3 đêm',
    destination: 'Đà Lạt',
    startDate: '2026-11-15',
    endDate: '2026-11-18',
    duration: '4 ngày 3 đêm',
    scope: 'VACATION',
    coverImage: 'assets/img/photo-f105606766-960.webp',
    status: 'COMPLETED',
    invitePolicy: 'OPEN_FRIENDS',
    allowGuestPreview: true,
    members: [
      { id: 'dl1', name: 'Bảo', role: 'host', note: 'Trưởng nhóm điều phối xe 7 chỗ', joinedAt: '10/11' },
      { id: 'dl2', name: 'An (Bạn)', role: 'member', note: 'Chụp ảnh & tổng hợp nhật ký', joinedAt: '10/11' },
      { id: 'dl3', name: 'Linh', role: 'member', note: 'Thích cafe view thung lũng', joinedAt: '11/11' },
      { id: 'dl4', name: 'Huy', role: 'member', note: 'Lẩu gà lá é buổi tối', joinedAt: '11/11' },
      { id: 'dl5', name: 'Trang', role: 'member', note: 'Đi cùng lịch trình nhóm', joinedAt: '12/11' },
    ],
    joinRequests: [],
    planStage: 'finalized',
    selectedProposalKey: 'A',
    planVersionLabel: 'Bản 2 · Đã chốt',
    isFinalLocked: true,
    day1Stops: [
      buildGenericStop('dl-s1', 'Hồ Xuân Hương & Quảng trường Lâm Viên', '08:30 - 11:00', 'outdoor', 'Trung tâm TP. Đà Lạt', 'Miễn phí', 'assets/img/photo-f105606766-960.webp', 'Tập trung đón nhóm 5 người, chụp ảnh và uống sữa đậu nành nóng.', 11.9404, 108.4383, 'Xuất phát', '10 phút', 'Xe 7 chỗ'),
      buildGenericStop('dl-s2', 'Lẩu Gà Lá É Tao Ngộ', '12:00 - 13:45', 'food', 'Đường 3 Tháng 4, Đà Lạt', '140.000đ / ng', 'assets/img-stops/photo-f105753425.webp', 'Bữa trưa ấm bụng giữa tiết trời se lạnh, gần trung tâm.', 11.9345, 108.4451, '1.4 km', '8 phút', 'Xe 7 chỗ'),
    ],
    day2Stops: [
      buildGenericStop('dl-s3', 'Đồi Chè Cầu Đất & Cafe Gỗ', '07:00 - 11:30', 'sightseeing', 'Xuân Trường, Đà Lạt', '90.000đ / ng', 'assets/img/photo-f105606766-960.webp', 'Săn mây sớm và thưởng thức cà phê rang xay tại đồi chè.', 11.8832, 108.5321, '22 km', '35 phút', 'Xe nhóm'),
    ],
    day3Stops: [
      buildGenericStop('dl-s4', 'Chợ Đà Lạt · Mua đặc sản & Trả phòng', '09:00 - 12:00', 'indoor', 'Nguyễn Thị Minh Khai, Đà Lạt', 'Tùy chọn', 'assets/img/photo-f67525414.webp', 'Mua dâu tây, mứt hoa quả và ra sân bay Liên Khương.', 11.9422, 108.4372, '1.1 km', '6 phút', 'Đi bộ'),
    ],
    messages: [
      { id: 801, sender: 'user', name: 'An (Trưởng phòng)', time: '14/11', text: 'Nhóm 5 người Đà Lạt đã chốt xong lịch trình 4N3Đ rồi nhé, mọi người xem lại tab Ngày 1-3.' },
      { id: 802, sender: 'friend', name: 'Linh', time: '18/11', text: 'Chuyến đi xong xuôi vui quá! Mình vừa đăng ảnh check-in đồi chè sang mục Kỷ niệm & Đánh giá nhé.' },
    ],
    checklist: [
      { id: 21, text: 'Đặt villa 5 người gần Hồ Xuân Hương', category: 'Lưu trú', assignedTo: 'An', done: true },
      { id: 22, text: 'Thuê xe 7 chỗ đi Cầu Đất', category: 'Di chuyển', assignedTo: 'Bảo', done: true },
      { id: 23, text: 'Mang áo khoác giữ ấm 14°C', category: 'Hành trang', assignedTo: 'Cả nhóm', done: true },
    ],
    memories: [
      {
        id: 'mem-dl-1',
        title: 'Săn mây lúc 7 giờ sáng trên Đồi Chè Cầu Đất',
        locationArea: 'Đà Lạt',
        rating: 5,
        author: 'Linh',
        stopName: 'Đồi Chè Cầu Đất · Đà Lạt',
        dayLabel: 'Ngày 2 · 07:30',
        caption: 'Buổi sáng sương giăng nhẹ trên từng luống chè xanh mướt, cả 5 người kịp lưu lại tấm ảnh chung dưới ánh nắng đầu ngày rồi ghé quán gỗ uống cà phê rang xay.',
        image: 'assets/img/photo-f105606766-960.webp',
        createdAt: '18/11 · 19:40',
        likes: ['An', 'Bảo', 'Huy'],
        comments: [
          { id: 'dlc1', author: 'Bảo', text: 'Góc này ánh sáng đẹp thật sự, chuyến sau đi Tây Bắc tiếp nhé!', time: '18/11 · 20:05' },
        ],
      },
      {
        id: 'mem-dl-2',
        title: 'Chiều dạo bờ Hồ Xuân Hương & nồi lẩu gà nóng',
        locationArea: 'Đà Lạt',
        rating: 5,
        author: 'Huy',
        stopName: 'Hồ Xuân Hương · Đà Lạt',
        dayLabel: 'Ngày 1 · 17:15',
        caption: 'Hoàng hôn bên bờ hồ rất dịu trong tiết trời se lạnh 16°C, cả nhóm đi bộ vòng quảng trường rồi ghé đường 3 Tháng 4 ăn tối ngay gần khách sạn.',
        image: 'assets/img/photo-f67525414.webp',
        createdAt: '18/11 · 20:15',
        likes: ['An', 'Linh'],
        comments: [],
      },
    ],
    ratings: [
      {
        id: 'rat-dl-1',
        member: 'Bảo',
        rating: 5,
        favoriteStop: 'Đồi Chè Cầu Đất & Cafe Gỗ',
        review: 'Nhờ gom cụm hợp lý nên nhóm 5 người không bị trễ giờ săn mây.',
        time: '19/11',
      },
      {
        id: 'rat-dl-2',
        member: 'Linh',
        rating: 5,
        favoriteStop: 'Hồ Xuân Hương & Quảng trường Lâm Viên',
        review: 'Ảnh kỷ niệm và đánh giá lưu riêng tách khỏi chat tìm lại rất tiện!',
        time: '19/11',
      },
    ],
  },
  {
    id: 'trip-phuquoc',
    title: 'Phú Quốc Biển Đảo · 3 ngày 2 đêm',
    destination: 'Phú Quốc',
    startDate: '2027-01-10',
    endDate: '2027-01-12',
    duration: '3 ngày 2 đêm',
    scope: 'VACATION',
    coverImage: 'assets/img/photo-f108162444.webp',
    status: 'PLANNING',
    invitePolicy: 'APPROVAL_REQUIRED',
    allowGuestPreview: true,
    members: [
      { id: 'pq1', name: 'Dương', role: 'host', note: 'Trưởng nhóm đặt phòng biển Nam Đảo', joinedAt: 'Hôm qua' },
      { id: 'pq2', name: 'An (Bạn)', role: 'guest', note: 'Đang xem qua lịch trình', joinedAt: 'Hôm nay' },
      { id: 'pq3', name: 'Hà', role: 'member', note: 'Ngắm hoàng hôn bãi biển', joinedAt: 'Hôm qua' },
      { id: 'pq4', name: 'Khánh', role: 'member', note: 'Bún quậy Kiến Xây', joinedAt: 'Hôm qua' },
      { id: 'pq5', name: 'Lan', role: 'member', note: 'Đi cáp treo Hòn Thơm', joinedAt: 'Hôm nay' },
      { id: 'pq6', name: 'Minh', role: 'member', note: 'Ăn chay phần riêng', joinedAt: 'Hôm nay' },
      { id: 'pq7', name: 'Nam', role: 'member', note: 'Chợ đêm Dương Đông', joinedAt: 'Hôm nay' },
      { id: 'pq8', name: 'Vy', role: 'member', note: 'Chụp ảnh hoàng hôn', joinedAt: 'Hôm nay' },
    ],
    joinRequests: [
      {
        id: 'pq-req-1',
        name: 'Quốc Bảo',
        note: 'Xin vào phòng Phú Quốc tháng 1/2027 cùng team 8 người nhé An!',
        requestedAt: '10:05',
        status: 'pending',
      },
    ],
    planStage: 'proposals',
    selectedProposalKey: 'B',
    planVersionLabel: 'Bản 1 · Đang bình chọn',
    isFinalLocked: false,
    day1Stops: [
      buildGenericStop('pq-s1', 'Dương Đông · Bún Quậy & Check-in Resort', '10:30 - 13:30', 'food', 'Dương Đông, Phú Quốc', '120.000đ / ng', 'assets/img/photo-f108162444.webp', 'Ăn trưa nhẹ rồi nhận phòng cho đoàn 8 người.', 10.2179, 103.9574, 'Xuất phát', '15 phút', 'Xe 16 chỗ'),
    ],
    day2Stops: [
      buildGenericStop('pq-s2', 'Cáp Treo Hòn Thơm & Nam Đảo', '08:30 - 15:30', 'outdoor', 'An Thới, Phú Quốc', '650.000đ / ng', 'assets/img/photo-f85839492.webp', 'Trải nghiệm tuyến cáp treo vượt biển và lặn ngắm san hô.', 10.0235, 104.0176, '24 km', '32 phút', 'Xe 16 chỗ'),
    ],
    day3Stops: [
      buildGenericStop('pq-s3', 'Chợ Đêm & Mua Nước Mắm Truyền Thống', '09:00 - 11:30', 'indoor', 'Dương Đông, Phú Quốc', '200.000đ / ng', 'assets/img/photo-f108162444.webp', 'Tham quan nhà thùng nước mắm trước giờ ra sân bay.', 10.2211, 103.9612, '2.0 km', '8 phút', 'Xe nhóm'),
    ],
    messages: [
      { id: 901, sender: 'user', name: 'An (Trưởng phòng)', time: '10:00', text: 'Nhóm 8 người Phú Quốc tháng 1/2027 đang mở bình chọn hướng đi nhé mọi người!' },
      { id: 902, sender: 'friend', name: 'Dương', time: '10:03', text: 'Mình chọn phương án Nam Đảo đi cáp treo Hòn Thơm nha, có sẵn xe 16 chỗ đón đoàn.' },
    ],
    checklist: [
      { id: 31, text: 'Đặt xe 16 chỗ cho đoàn 8 người', category: 'Di chuyển', assignedTo: 'An', done: false },
      { id: 32, text: 'Xác nhận vé cáp treo Hòn Thơm', category: 'Vé tham quan', assignedTo: 'Lan', done: false },
    ],
    memories: [
      {
        id: 'mem-pq-1',
        title: 'Cáp treo Hòn Thơm & hoàng hôn biển Dương Đông',
        locationArea: 'Phú Quốc',
        rating: 5,
        author: 'Dương',
        stopName: 'Hòn Thơm · Phú Quốc',
        dayLabel: 'Tiền trạm Nam Đảo',
        caption: 'Khảo sát trước tuyến xe 16 chỗ từ Dương Đông xuống ga An Thới chỉ mất khoảng 30 phút, cáp treo vượt biển ngắm toàn cảnh quần đảo Nam Phú Quốc rất thoáng.',
        image: 'assets/img/photo-f108162444.webp',
        createdAt: 'Hôm qua · 17:45',
        likes: ['Lan', 'Hà'],
        comments: [],
      },
    ],
    ratings: [
      {
        id: 'rat-pq-1',
        member: 'Dương',
        rating: 5,
        favoriteStop: 'Cáp Treo Hòn Thơm & Nam Đảo',
        review: 'Đoàn 8 người đi xe 16 chỗ ghép tuyến Nam Đảo cực kỳ gọn giờ.',
        time: 'Hôm qua',
      },
    ],
  },
];
