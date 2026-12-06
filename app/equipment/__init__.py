"""Epic 2: Shared equipment catalog and lifecycle management (Owner: Yao Zhengwei)."""

from app.equipment.router import router as equipment_router
from app.equipment.service import (
    EquipmentAuthError,
    EquipmentError,
    EquipmentNotFoundError,
    EquipmentPermissionError,
    EquipmentValidationError,
    create_equipment,
    get_equipment_detail,
    list_equipment,
    set_equipment_status,
    update_equipment,
)

__all__ = [
    "EquipmentAuthError",
    "EquipmentError",
    "EquipmentNotFoundError",
    "EquipmentPermissionError",
    "EquipmentValidationError",
    "create_equipment",
    "equipment_router",
    "get_equipment_detail",
    "list_equipment",
    "set_equipment_status",
    "update_equipment",
]
