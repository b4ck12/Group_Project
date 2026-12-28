"""Built-in hotel search providers."""
from hotel_api.providers.agoda import AgodaProvider
from hotel_api.providers.airbnb import AirbnbProvider
from hotel_api.providers.base import BaseProvider
from hotel_api.providers.booking import BookingProvider
from hotel_api.providers.google_hotels import GoogleHotelsProvider
from hotel_api.providers.trip_com import TripComProvider

__all__ = [
    "BaseProvider",
    "AgodaProvider",
    "AirbnbProvider",
    "BookingProvider",
    "GoogleHotelsProvider",
    "TripComProvider",
]
