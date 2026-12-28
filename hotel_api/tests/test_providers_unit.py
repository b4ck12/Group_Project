"""Offline unit tests for provider parsers and HotelClient aggregation."""
import base64
import json

from hotel_api.models import HotelListing, SearchQuery
from hotel_api.providers.agoda import AgodaProvider
from hotel_api.providers.airbnb import AirbnbProvider
from hotel_api.providers.booking import BookingProvider
from hotel_api.providers.google_hotels import GoogleHotelsProvider
from hotel_api.providers.trip_com import TripComProvider


def test_airbnb_parser_extracts_listings_and_booking_url():
    raw_id = base64.b64encode(b"StayListing:34372247").decode()
    fake_state = {
        "niobeClientData": [
            [
                "StaysSearch:{}",
                {
                    "data": {
                        "presentation": {
                            "staysSearch": {
                                "results": {
                                    "searchResults": [
                                        {
                                            "title": "Phòng tại An Hải Đông",
                                            "nameLocalized": {
                                                "localizedStringWithTranslationPreference": "Nhà của Felix"
                                            },
                                            "avgRatingLocalized": "4,84 (150)",
                                            "demandStayListing": {"id": raw_id},
                                            "structuredDisplayPrice": {
                                                "primaryLine": {
                                                    "discountedPrice": "740.000\u00a0₫",
                                                    "originalPrice": "839.067\u00a0₫",
                                                    "qualifier": "cho 2 đêm",
                                                }
                                            },
                                        }
                                    ]
                                }
                            }
                        }
                    }
                },
            ]
        ]
    }
    html = f'<script id="data-deferred-state-0" type="application/json">{json.dumps(fake_state)}</script>'
    q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17", adults=2)
    items = AirbnbProvider.parse_search_html(html, q)
    assert len(items) == 1
    it = items[0]
    assert it.provider == "airbnb"
    assert it.hotel_id == "34372247"
    assert it.name == "Nhà của Felix"
    assert it.total_price == 740000.0
    assert it.price_per_night == 370000.0
    assert it.rating == 4.84
    assert it.review_count == 150
    assert it.is_available is True
    assert "airbnb.com.vn/rooms/34372247" in it.booking_url


def test_agoda_parser_extracts_price_availability_and_reviews():
    fake_json = {
        "data": {
            "citySearch": {
                "properties": [
                    {
                        "propertyId": 43387,
                        "content": {
                            "informationSummary": {
                                "localeName": "Bamboo Green Riverside Hotel",
                                "displayName": "Bamboo Green Riverside Hotel",
                                "rating": 2.0,
                                "address": {
                                    "address": "158 Bach Dang",
                                    "city": {"name": "Da Nang"},
                                    "country": {"name": "Vietnam"},
                                },
                                "geoInfo": {"latitude": 16.0678, "longitude": 108.2208},
                            },
                            "reviews": {"cumulative": {"score": 6.8, "reviewCount": 404}},
                            "images": {"hotelImages": [{"urls": [{"value": "//pix.agoda.net/img.jpg"}]}]},
                        },
                        "pricing": {
                            "isAvailable": True,
                            "offers": [
                                {
                                    "roomOffers": [
                                        {
                                            "room": {
                                                "availableRooms": 2,
                                                "name": "Standard Double",
                                                "pricing": [
                                                    {
                                                        "currency": "VND",
                                                        "price": {
                                                            "perRoomPerNight": {
                                                                "inclusive": {"display": 380000.0},
                                                                "exclusive": {"display": 330000.0},
                                                            }
                                                        },
                                                    }
                                                ],
                                            }
                                        }
                                    ]
                                }
                            ],
                        },
                    }
                ]
            }
        }
    }
    q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17", adults=2)
    items = AgodaProvider.parse_search_response(fake_json, q)
    assert len(items) == 1
    it = items[0]
    assert it.provider == "agoda"
    assert it.hotel_id == "43387"
    assert it.name == "Bamboo Green Riverside Hotel"
    assert it.price_per_night == 380000.0
    assert it.total_price == 760000.0
    assert it.is_available is True
    assert it.available_rooms == 2
    assert it.rating == 6.8
    assert it.review_count == 404
    assert "agoda.com" in it.booking_url


def test_google_hotels_entity_parser_extracts_phone_website_and_ota_links():
    fake_html = """
    <html>
      <head><title>Hanami Hotel Danang – khách sạn trên Google</title></head>
      <body>
        <a href="tel:0905432992">0905 432 992</a>
        <a href="https://hanamihotel.com/">Website</a>
        <span>4,6</span> <span>2.472 bài đánh giá</span>
        <span>590.472 ₫</span>
        <a href="https://www.booking.com/searchresults.vi.html?dest_id%3D3052669%26highlighted_hotels%3D3052669">Booking</a>
        <a href="https://www.agoda.com/vi-vn/partners/partnersearch.aspx?site_id%3D1917614">Agoda</a>
        <a href="https://www.traveloka.com/vi-vn/hotel/search?hotelId%3D3000020006993">Traveloka</a>
      </body>
    </html>
    """
    detail = GoogleHotelsProvider.parse_entity_html("ChoI5YLtvoXGzcuLARoNL2cvMTFnZmhkazVxaxAB", fake_html)
    assert detail.name == "Hanami Hotel Danang"
    assert detail.phone == "0905432992"
    assert detail.website == "https://hanamihotel.com/"
    assert detail.reviews is not None
    assert detail.reviews.score == 4.6
    assert detail.reviews.count == 2472
    partners = {o.partner for o in detail.booking_offers}
    assert "Booking.com" in partners
    assert "Agoda" in partners
    assert "Traveloka" in partners


def test_google_hotels_search_parser_extracts_real_names():
    fake_html = '''
    <a aria-label="Hanami Hotel Danang" href="/travel/hotels/entity/ChoI5YLtvoXGzcuLARoNL2cvMTFnZmhkazVxaxAB?q=Da+Nang"></a>
    <a aria-label="Khách sạn Novotel Đà Nẵng" href="/travel/hotels/entity/ChkItfCgx-LT75bVARoML2cvMTF4Y3h4XzRoEAE?q=Da+Nang"></a>
    '''
    q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17")
    items = GoogleHotelsProvider.parse_search_html(fake_html, q)
    assert len(items) == 2
    assert items[0].name == "Hanami Hotel Danang"
    assert items[1].name == "Khách sạn Novotel Đà Nẵng"


def test_google_hotels_reviews_parser_extracts_real_google_maps_reviews():
    inner_payload = [
        [
            [
                [
                    ["Google", None, [], 1, -1],
                    [
                        ["Long Quang Pham", "https://www.google.com/maps/contrib/123?hl=vi", []],
                        "6 ngày trước",
                        [1, 5],
                        [[[1, "Phòng cũ nhưng lễ tân nhiệt tình,<br>vị trí gần biển."]]],
                    ],
                ],
                [
                    ["Tripadvisor", None, [], 2, -1],
                    [
                        ["haip758", "", []],
                        "2 tuần trước",
                        [5, 5],
                        [[[1, "Không gian yên tĩnh, sạch sẽ, wifi mạnh."]]],
                    ],
                ],
            ]
        ]
    ]
    batchexecute_text = ")]}'\n\n1234\n" + json.dumps([["wrb.fr", "ocp93e", json.dumps(inner_payload)]])
    reviews = GoogleHotelsProvider.parse_reviews_response(batchexecute_text)
    assert len(reviews) == 2
    assert reviews[0].source == "Google"
    assert reviews[0].author == "Long Quang Pham"
    assert reviews[0].author_url == "https://www.google.com/maps/contrib/123?hl=vi"
    assert reviews[0].date == "6 ngày trước"
    assert reviews[0].rating == 1.0
    assert reviews[0].scale == 5.0
    assert "gần biển" in reviews[0].text
    assert "<br>" not in reviews[0].text
    assert "\n" in reviews[0].text
    assert reviews[1].source == "Tripadvisor"
    assert reviews[1].rating == 5.0


def test_agoda_reviews_parser_extracts_real_guest_reviews():
    fake_json = {
        "hotelName": "Golden Lotus Grand Da Nang",
        "commentList": {
            "comments": [
                {
                    "rating": 9.2,
                    "formattedReviewDate": "December 21, 2026",
                    "reviewTitle": "Great stay",
                    "reviewComments": "Rooms are spacious and staff is super friendly.",
                    "reviewerInfo": {
                        "displayMemberName": "Vasileios",
                        "roomTypeName": "Superior City View",
                    },
                }
            ]
        },
    }
    reviews = AgodaProvider.parse_reviews_response(fake_json)
    assert len(reviews) == 1
    r = reviews[0]
    assert r.source == "Agoda"
    assert r.author == "Vasileios"
    assert r.rating == 9.2
    assert r.scale == 10.0
    assert r.date == "December 21, 2026"
    assert r.title == "Great stay"
    assert r.room_type == "Superior City View"
    assert "spacious" in r.text


def test_agoda_rooms_parser_extracts_all_room_types():
    fake_secondary = {
        "hotelId": 33985059,
        "hotelInfo": {"name": "Golden Lotus Grand Da Nang"},
        "roomGridData": {
            "masterRooms": [
                {
                    "name": "Phòng Cao Cấp Hướng Thành Phố",
                    "rooms": [
                        {
                            "availability": 7,
                            "currency": "USD",
                            "isBreakfastIncluded": True,
                            "isFreeCancellation": True,
                            "inclusivePrice": {"display": 71.72},
                            "totalPrice": {"display": 143.45},
                        }
                    ],
                },
                {
                    "name": "Suite Toàn Cảnh",
                    "rooms": [
                        {
                            "availability": 2,
                            "currency": "USD",
                            "isBreakfastIncluded": False,
                            "isFreeCancellation": False,
                            "inclusivePrice": {"display": 113.23},
                            "totalPrice": {"display": 226.46},
                        }
                    ],
                },
            ]
        },
    }
    rooms = AgodaProvider.parse_rooms_response(fake_secondary)
    assert len(rooms) == 2
    assert rooms[0].name == "Phòng Cao Cấp Hướng Thành Phố"
    assert rooms[0].available_rooms == 7
    assert rooms[0].is_available is True
    assert rooms[0].price_per_night == 71.72
    assert rooms[0].total_price == 143.45
    assert rooms[0].currency == "USD"
    assert rooms[0].breakfast_included is True
    assert rooms[0].refundable is True
    assert rooms[1].available_rooms == 2
    assert rooms[1].breakfast_included is False


def test_trip_com_parser_extracts_hotel_list():
    payload = {
        "hotelList": [
            {
                "hotelInfo": {
                    "summary": {"hotelId": "126920936"},
                    "statusInfo": {"status": 1, "buttonContent": "Xem Phòng Trống"},
                    "nameInfo": {"name": "Atour Hotel Test", "enName": "Atour Hotel Test"},
                    "hotelImages": {"url": "https://ak-d.tripcdn.com/images/test.jpg"},
                    "commentInfo": {"commentScore": "4.8", "commenterNumber": "120"},
                    "positionInfo": {"address": "Da Nang, Vietnam"},
                },
                "roomInfo": [{"priceInfo": {"price": 850000}}],
            }
        ]
    }
    chunk_str = json.dumps(payload)
    escaped = json.dumps(chunk_str)
    fake_html = f'<script>self.__next_f.push([1,{escaped}])</script>'
    q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17", adults=2)
    items = TripComProvider.parse_search_html(fake_html, q)
    assert len(items) == 1
    it = items[0]
    assert it.provider == "trip_com"
    assert it.hotel_id == "126920936"
    assert it.name == "Atour Hotel Test"
    assert it.is_available is True
    assert "trip.com" in it.booking_url


def test_booking_card_parser_extracts_price_rating_and_url():
    card_data = [
        {
            "title": "Moonlight Hotel Da Nang",
            "href": "https://www.booking.com/hotel/vn/moonlight-da-nang.vi.html?checkin=2027-01-15",
            "price_text": "VND\u00a0421.200",
            "review_text": "Đạt điểm 8,3\n8,3\nRất tốt\n58 đánh giá",
            "avail_text": "Miễn phí hủy\nChúng tôi còn 1 với giá này\n2 đêm, 2 người lớn",
            "address": "Sông Hàn, Đà Nẵng",
            "image_url": "https://cf.bstatic.com/xdata/images/hotel/square240/123.jpg",
        }
    ]
    q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17", adults=2)
    items = BookingProvider.parse_cards(card_data, q)
    assert len(items) == 1
    it = items[0]
    assert it.provider == "booking"
    assert it.hotel_id == "moonlight-da-nang"
    assert it.name == "Moonlight Hotel Da Nang"
    assert it.total_price == 421200.0
    assert it.price_per_night == 210600.0
    assert it.rating == 8.3
    assert it.rating_scale == 10.0
    assert it.review_count == 58
    assert it.available_rooms == 1
    assert it.is_available is True
    assert "booking.com/hotel/vn/moonlight-da-nang" in it.booking_url


def test_booking_nflt_builder_from_search_filter():
    from hotel_api.models import SearchFilter

    f = SearchFilter(
        min_stars=4.0,
        min_rating=8.0,
        property_types=["hotel", "resort"],
        facilities=["BREAKFAST", "FREE_CANCEL", "POOL"],
        min_price=500_000,
        max_price=2_000_000,
    )
    nflt = BookingProvider.build_nflt(f, currency="VND")
    assert "class=4" in nflt
    assert "class=5" in nflt
    assert "review_score=80" in nflt
    assert "ht_id=204" in nflt
    assert "ht_id=206" in nflt
    assert "mealplan=1" in nflt
    assert "fc=2" in nflt
    assert "hotelfacility=433" in nflt
    assert "price=VND-500000-2000000-1" in nflt
