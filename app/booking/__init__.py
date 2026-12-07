"""Epic 3 booking module package exports."""

from app.booking.router import router as booking_router
from app.booking.service import (
    BookingAuthError,
    BookingError,
    BookingValidationError,
    EquipmentDisabledError,
    EquipmentNotFoundError,
    SlotConflictError,
    build_schedule_quick_dates,
    create_reservation,
    get_equipment_schedule,
    parse_schedule_date,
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
    "build_schedule_quick_dates",
    "create_reservation",
    "get_equipment_schedule",
    "parse_schedule_date",
    "validate_booking_window",
]
