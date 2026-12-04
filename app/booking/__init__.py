"""Epic 3 booking module package exports."""

from app.booking.router import router as booking_router
from app.booking.service import (
    BookingAuthError,
    BookingError,
    BookingValidationError,
    EquipmentDisabledError,
    EquipmentNotFoundError,
    SlotConflictError,
    create_reservation,
    validate_booking_window,
)

__all__ = [
    "BookingAuthError",
    "BookingError",
    "BookingValidationError",
    "EquipmentDisabledError",
    "EquipmentNotFoundError",
    "SlotConflictError",
    "booking_router",
    "create_reservation",
    "validate_booking_window",
]
