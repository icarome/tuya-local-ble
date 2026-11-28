"""The Tuya BLE integration."""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import asyncio
import logging
from typing import Callable
from datetime import datetime, timedelta
from threading import Event, Thread
import time

from homeassistant.components.lock import (
    LockEntityDescription,
    LockEntity,
    LockState,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.const import (
    STATE_UNKNOWN,
)

from .const import CONF_KEEP_CONNECTED, DOMAIN
from .devices import TuyaBLEData, TuyaBLEEntity, TuyaBLEProductInfo
from .tuya_ble import TuyaBLEDataPointType, TuyaBLEDevice

_LOGGER = logging.getLogger(__name__)

TuyaBLELockIsAvailable = Callable[["TuyaBLELock", TuyaBLEProductInfo], bool] | None

# Battery locks that sleep between commands: report state optimistically after
# a command, linger on the connection briefly, and stay "available" so HA lets
# the command path connect on demand.
OPTIMISTIC_PRODUCTS = ("ikphogdj", "j3n6jw2y")

from typing import Any

@dataclass
class TuyaBLELockMapping:
    dp_id: int
    dp_id_lock: int
    dp_id_unlock: int
    dp_id_nop: int
    keep_connect_timer: int
    description: LockEntityDescription
    force_add: bool = True
    keep_connect: bool = False
    dp_type: TuyaBLEDataPointType | None = None
    is_available: TuyaBLELockIsAvailable = None
    value_means_locked: bool = False
    unlock_dp_ids: tuple[int, ...] = (12, 13, 15)
    # Value written to the lock/unlock DP. Most locks take True for both
    # (momentary trigger); toggle-style DPs (e.g. passage mode) differ.
    dp_value_lock: bool = True
    dp_value_unlock: bool = True

@dataclass
class TuyaBLELockMapping(TuyaBLELockMapping):
    description: LockEntityDescription = field(
        default_factory=lambda: LockEntityDescription(
            key="push",
            translation_key="push",
        )
    )
    is_available: TuyaBLELockIsAvailable = 0

@dataclass
class TuyaBLECategoryLockMapping:
    products: dict[str, list[TuyaBLELockMapping]] | None = None
    mapping: list[TuyaBLELockMapping] | None = None


mapping: dict[str, TuyaBLECategoryLockMapping] = {
    "jtmspro": TuyaBLECategoryLockMapping(
        products={
            "rlyxv7pe":  # Gimdow Smart Lock
            [
                TuyaBLELockMapping(
                    dp_id_unlock=6,
                    dp_id_lock=46,
                    dp_id=47,
                    # refer to sdk, dp 52 is for deleting temp password
                    # should be safe as a dummy keep alive message
                    dp_id_nop=52,
                    keep_connect=True,
                    keep_connect_timer=60,
                    description=LockEntityDescription(
                        key="manual_lock"
                    ),
                ),
            ],
            "rppmvevx":  # Raykube A1 Ultra / A1 Pro Max TuyaOS FD50 lock
            [
                TuyaBLELockMapping(
                    dp_id_unlock=6,
                    dp_id_lock=46,
                    # DP 47 is standard Tuya lock_motor_state / door state.
                    # DP 56 was previously mapped here in error (passage/stay-open mode,
                    # not lock state), causing the lock to falsely report UNLOCKED on status queries.
                    dp_id=47,
                    value_means_locked=False,
                    dp_id_nop=8,
                    unlock_dp_ids=(12, 13, 15),
                    keep_connect=False,
                    keep_connect_timer=60,
                    description=LockEntityDescription(
                        key="manual_lock"
                    ),
                ),
            ],
            "y2yaegze":  # CTL20H SmartLock - TuyaOS FD50
            [
                TuyaBLELockMapping(
                    dp_id_unlock=6,
                    dp_id_lock=46,
                    # Physical DP47 is mirrored to synthetic DP118 by the
                    # Raykube V4 parser. 0=locked, 1=unlocked.
                    dp_id=118,
                    dp_id_nop=52,
                    keep_connect=False,
                    keep_connect_timer=60,
                    description=LockEntityDescription(
                        key="manual_lock"
                    ),
                ),
            ],
            "2ufqcqqi":  # K5 Smart Key Box - TuyaOS FD50 (classic login)
            [
                TuyaBLELockMapping(
                    dp_id_unlock=6,
                    dp_id_lock=46,
                    # Physical DP47 is mirrored to synthetic DP118 by the
                    # Raykube V4 parser. 0=locked, 1=unlocked.
                    dp_id=118,
                    dp_id_nop=52,
                    keep_connect=False,
                    keep_connect_timer=60,
                    description=LockEntityDescription(
                        key="manual_lock"
                    ),
                ),
            ],
            "ikphogdj":  # HL Knob-2, TuyaOS FD50 transport
            [
                TuyaBLELockMapping(
                    dp_id_unlock=6,
                    dp_id_lock=46,
                    # Confirmed via HCI capture: dp 47 (lock_motor_state) is
                    # the reliable state signal, including autonomous
                    # auto-lock events - dp 46 (manual_lock) only fires on
                    # commanded actions. Polarity confirmed twice: dp47=1
                    # after unlock, dp47=0 after lock/auto-lock.
                    dp_id=47,
                    value_means_locked=False,
                    dp_id_nop=52,
                    keep_connect=False,
                    keep_connect_timer=60,
                    description=LockEntityDescription(
                        key="manual_lock"
                    ),
                ),
            ],
            "j3n6jw2y":  # model e1n2uw7o, jtmspro schema without manual_lock
            [
                TuyaBLELockMapping(
                    # dp 78 = special_control (rw bool). Generic Tuya
                    # "special control" DP whose label the OEM can rename;
                    # on this lock it is used as passage mode (per owner).
                    # Unlock = passage mode ON, lock = passage mode OFF.
                    dp_id_unlock=78,
                    dp_value_unlock=True,
                    dp_id_lock=78,
                    dp_value_lock=False,
                    # State comes from dp 47 (lock_motor_state), not dp 78:
                    # the lock only echoes dp 78 right after a command and
                    # leaves it out of the status snapshot it sends on every
                    # connect, while dp 47 is always included. Verified on
                    # the device: passage on -> dp47 True, off -> dp47 False.
                    dp_id=47,
                    value_means_locked=False,
                    # dp 52 = temporary_password_delete; only used when
                    # keep_connect is True (it is not here).
                    dp_id_nop=52,
                    keep_connect=False,
                    keep_connect_timer=60,
                    description=LockEntityDescription(
                        key="manual_lock"
                    ),
                ),
            ],
            "vsf3sqif":  # EC-LOCK (BAFUWEIY fingerprint lock), jtmspro, same DP schema as c6hfl8bt
            [
                TuyaBLELockMapping(
                    dp_id_unlock=6,
                    dp_id_lock=46,
                    # Tuya cloud thing model: dp 47 = lock_motor_state (ro bool).
                    # Verified on hardware: remote lock and unlock work.
                    dp_id=47,
                    value_means_locked=False,
                    dp_id_nop=52,
                    keep_connect=False,
                    keep_connect_timer=60,
                    description=LockEntityDescription(
                        key="manual_lock"
                    ),
                ),
            ],
            "n1qxwwic":  # Evanshow Bluetooth lever handle, legacy A201 GATT
            [
                TuyaBLELockMapping(
                    dp_id_unlock=6,
                    dp_id_lock=46,
                    # DP47 lock_motor_state: False = locked (verified).
                    dp_id=47,
                    value_means_locked=False,
                    dp_id_nop=52,
                    keep_connect=False,
                    keep_connect_timer=60,
                    description=LockEntityDescription(
                        key="manual_lock"
                    ),
                ),
            ],
            "qymgyczo":  # Evanshow Bluetooth lever handle, FD50 + sec_key
            [
                TuyaBLELockMapping(
                    # Integration-side trigger; on the wire the unlock is a
                    # DP71 V4 write built from ble_unlock_check.
                    dp_id_unlock=6,
                    dp_id_lock=46,
                    # DP47 lock_motor_state: False = locked (verified).
                    dp_id=47,
                    value_means_locked=False,
                    dp_id_nop=52,
                    keep_connect=False,
                    keep_connect_timer=60,
                    description=LockEntityDescription(
                        key="manual_lock"
                    ),
                ),
            ],
            "c6hfl8bt":  # MYPIN HS0358 cabinet lock, TuyaOS FD50 transport
            [
                TuyaBLELockMapping(
                    dp_id_unlock=6,
                    dp_id_lock=46,
                    # Same standardized jtmspro/FD50 DP schema as ikphogdj/
                    # hc7n0urm (dp 47 = lock_motor_state); polarity not yet
                    # confirmed against physical unlock/lock for this device.
                    dp_id=47,
                    value_means_locked=False,
                    dp_id_nop=52,
                    keep_connect=False,
                    keep_connect_timer=60,
                    description=LockEntityDescription(
                        key="manual_lock"
                    ),
                ),
            ],
            "nglqaett":  # HTMCKM5 / B5
            [
                TuyaBLELockMapping(
                    # Integration-side trigger.
                    # Actual FD50 V4 unlock command is DP71.
                    dp_id_unlock=6,
                    # B5 schema has no manual_lock (DP46).
                    # Do not expose an unverified remote-lock command.
                    dp_id_lock=0,
                    # Verified on the actual B5:
                    # False = locked, True = unlocked.
                    dp_id=47,
                    value_means_locked=False,
                    # Required mapping fields; unused while keep_connect=False.
                    dp_id_nop=52,
                    keep_connect=False,
                    keep_connect_timer=60,
                    description=LockEntityDescription(
                        key="manual_lock"
                    ),
                ),
            ],
        }
    ), 
}


def get_mapping_by_device(device: TuyaBLEDevice) -> list[TuyaBLECategoryLockMapping]:
    category = mapping.get(device.category)
    if category is not None and category.products is not None:
        product_mapping = category.products.get(device.product_id)
        if product_mapping is not None:
            return product_mapping
        if category.mapping is not None:
            return category.mapping
        else:
            return []
    else:
        return []


class TuyaBLELock(TuyaBLEEntity, LockEntity, RestoreEntity):
    """Representation of a Tuya BLE Lock."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: DataUpdateCoordinator,
        device: TuyaBLEDevice,
        product: TuyaBLEProductInfo,
        mapping: TuyaBLELockMapping,
    ) -> None:
        super().__init__(hass, coordinator, device, product, mapping.description)
        self._mapping = mapping
        self._current_state = STATE_UNKNOWN
        self._target_state = None
        self._commanded = False
        self._commanded_timer = None
        self._datapoint_nop = None
        self._isjammed = False
        self._unsub_autolock = None
        self._unregister_device_callback: Callable[[], None] | None = None
        self._last_unlocked_by: str | None = None
        self._last_unlocked_user_id: int | None = None
        self._keep_connect_stop = Event()
        self._keep_connect_thread: Thread | None = None
        self._update_attrs()
        if mapping.keep_connect:
            self._datapoint_nop = device.datapoints.get_or_create(
                self._mapping.dp_id_nop,
                TuyaBLEDataPointType.DT_BOOL,
                False,
            )
            self._keep_connect_thread = Thread(
                target=self.send_nop_request,
                name=f"tuya-ble-keep-connect-{device.address}",
                daemon=True,
            )
            self._keep_connect_thread.start()

    async def async_added_to_hass(self) -> None:
        """Register callbacks when entity is added to hass."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            if last_state.state in (LockState.LOCKED, LockState.UNLOCKED):
                self._current_state = last_state.state
        elif self._device.product_id in ("hc7n0urm", "y2yaegze", "rppmvevx", "ikphogdj", "c6hfl8bt"):
            self._current_state = LockState.LOCKED
        self._update_attrs()
        self.async_write_ha_state()

        self._unregister_device_callback = self._device.register_callback(
            self._handle_device_datapoints
        )

    @callback
    def _schedule_autolock_timer(self, delay: float = 5.0, reset: bool = False) -> None:
        """Schedule automatic relock timer."""
        if self._unsub_autolock is not None:
            if not reset:
                # Timer is already running for this unlock event; do not restart/reset it
                return
            self._unsub_autolock()
            self._unsub_autolock = None
        dp_auto = self._device.datapoints[36] or self._device.datapoints[34]
        if dp_auto and isinstance(dp_auto.value, (int, float)) and dp_auto.value > 0:
            delay = float(dp_auto.value)
        _LOGGER.debug("%s: Scheduling auto-relock timer in %s seconds", self._device.address, delay)
        self._unsub_autolock = async_call_later(self._hass, delay, self._async_set_autolocked)

    @callback
    def _async_set_autolocked(self, _=None) -> None:
        """Callback when auto-relock timer expires."""
        self._unsub_autolock = None
        _LOGGER.debug("%s: Auto-relock timer fired, setting state to LOCKED", self._device.address)
        self._current_state = LockState.LOCKED
        self._attr_changed_by = "Auto-Lock"
        dp_state = self._device.datapoints[self._mapping.dp_id]
        if dp_state:
            dp_state._value = 0 if isinstance(dp_state.value, int) else self._mapping.value_means_locked
        self._update_attrs()
        self.async_write_ha_state()

    @callback
    def _handle_device_datapoints(self, datapoints: list[TuyaBLEDataPoint]) -> None:
        """Handle incoming datapoints directly from the device."""
        if not datapoints:
            return

        updated_ids = {dp.id for dp in datapoints}
        _LOGGER.debug(
            "%s: Lock received device datapoints: %s",
            self._device.address,
            updated_ids,
        )

        unlock_dps = [dp for dp in datapoints if dp.id in self._mapping.unlock_dp_ids]
        if unlock_dps:
            first_unlock = unlock_dps[0]
            method_name = {12: "Fingerprint", 13: "Keypad", 15: "NFC"}.get(first_unlock.id, f"DP {first_unlock.id}")
            self._last_unlocked_user_id = first_unlock.value if isinstance(first_unlock.value, int) else None
            if self._last_unlocked_user_id is not None:
                self._last_unlocked_by = f"{method_name} (User {self._last_unlocked_user_id})"
            else:
                self._last_unlocked_by = method_name
            self._attr_changed_by = self._last_unlocked_by

            _LOGGER.info(
                "%s: Lock unlocked via %s",
                self._device.address,
                self._last_unlocked_by,
            )
            self._current_state = LockState.UNLOCKED
            self._commanded = False
            self._isjammed = False

            # Update motor/lock state DP in device datapoints store
            dp_state = self._device.datapoints[self._mapping.dp_id]
            if dp_state:
                dp_state._value = 1 if isinstance(dp_state.value, int) else (not self._mapping.value_means_locked)
            else:
                self._device.datapoints.get_or_create(
                    self._mapping.dp_id,
                    self._mapping.dp_type or TuyaBLEDataPointType.DT_ENUM,
                    1 if not self._mapping.value_means_locked else 0,
                )

            self._schedule_autolock_timer(reset=True)
            self._update_attrs()
            self.async_write_ha_state()
            return

        if self._mapping.dp_id in updated_ids:
            self.update_device_state()
            self._update_attrs()
            self.async_write_ha_state()

    def send_nop_request(self):
        """Periodically touch a dummy DP to keep the BLE session alive."""
        while not self._keep_connect_stop.wait(self._mapping.keep_connect_timer):
            if self._datapoint_nop:
                self._hass.create_task(self._datapoint_nop.set_value(True))

    async def async_will_remove_from_hass(self) -> None:
        """Stop keepalive thread and callbacks when the entity is removed/reloaded."""
        if self._unregister_device_callback is not None:
            self._unregister_device_callback()
            self._unregister_device_callback = None
        if self._unsub_autolock is not None:
            self._unsub_autolock()
            self._unsub_autolock = None
        self._keep_connect_stop.set()
        thread = self._keep_connect_thread
        if thread is not None and thread.is_alive():
            await self._hass.async_add_executor_job(thread.join, 1.0)

    @property
    def is_locked(self) -> bool | None:
        """Return true if device is locked."""
        if self._current_state == STATE_UNKNOWN:
            return None
        return self._current_state == LockState.LOCKED

    @property
    def is_locking(self) -> bool:
        """Return true if device is locking."""
        return (
            self._current_state == LockState.UNLOCKED
            and self._target_state == LockState.LOCKED
            and self._commanded
        )

    @property
    def is_unlocking(self) -> bool:
        """Return true if device is unlocking."""
        return (
            self._current_state == LockState.LOCKED
            and self._target_state == LockState.UNLOCKED
            and self._commanded
        )

    @property
    def is_jammed(self) -> bool | None:
        """Return true if device is jammed."""
        return self._isjammed

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return entity specific state attributes."""
        attrs: dict[str, Any] = {}
        if self._last_unlocked_by is not None:
            attrs["last_unlocked_by"] = self._last_unlocked_by
        if self._last_unlocked_user_id is not None:
            attrs["last_unlocked_user_id"] = self._last_unlocked_user_id
        return attrs

    # Alarm properties
    @property
    def should_poll(self) -> bool: return False

    def _update_attrs(self) -> None:
        self._attr_is_locking = self.is_locking
        self._attr_is_unlocking = self.is_unlocking
        self._attr_is_locked = self.is_locked
        self._attr_is_unlocked = None if self.is_locked is None else not self.is_locked
        self._attr_is_jammed = self.is_jammed
        if not self._attr_changed_by:
            self._attr_changed_by = super().changed_by
        self._attr_extra_state_attributes = self.extra_state_attributes

    async def async_lock(self, **kwargs: Any) -> None:
        """Lock the device."""
        await self._set_lock_state(LockState.LOCKED)

    async def async_unlock(self, **kwargs: Any) -> None:
        """Unlock the device."""
        await self._set_lock_state(LockState.UNLOCKED)

    async def _set_lock_state(self, state: str) -> None:
        if state == LockState.UNLOCKED:
            dp_id = self._mapping.dp_id_unlock
        else:
            dp_id = self._mapping.dp_id_lock

        if not dp_id:
            # Product has no remote command DP for this action
            # (dp_id 0 in the mapping).
            raise HomeAssistantError(
                f"This lock does not support remote "
                f"{'lock' if state == LockState.LOCKED else 'unlock'}"
            )

        self._target_state = state
        self._update_attrs()
        self.async_write_ha_state()

        datapoint = self._device.datapoints.get_or_create(
            dp_id,
            TuyaBLEDataPointType.DT_BOOL,
            False,
        )

        if self._device.product_id in OPTIMISTIC_PRODUCTS:
            value = (
                self._mapping.dp_value_unlock
                if self._target_state == LockState.UNLOCKED
                else self._mapping.dp_value_lock
            )
            if datapoint.type in (TuyaBLEDataPointType.DT_RAW, TuyaBLEDataPointType.DT_BITMAP):
                # A raw DP would turn set_value(True) into bytes(True) ==
                # b"\x00". Send an explicit single byte instead.
                await datapoint.set_value(b"\x01" if value else b"\x00")
            else:
                await datapoint.set_value(value)
            # Sync the real state datapoint locally and linger briefly
            # (confirmed necessary for ikphogdj via HCI capture).
            if self._target_state == LockState.UNLOCKED:
                state_value = False if self._mapping.value_means_locked else True
            else:
                state_value = True if self._mapping.value_means_locked else False
            self._device.datapoints._update_from_device(
                self._mapping.dp_id, time.time(), 0, TuyaBLEDataPointType.DT_BOOL, state_value
            )
            self._current_state = self._target_state
            self._commanded = False
            self._isjammed = False
            self._update_attrs()
            self.async_write_ha_state()
            self._hass.create_task(self._after_command())
            return

        if self._device.product_id in ("hc7n0urm", "y2yaegze", "2ufqcqqi", "rppmvevx") and self._target_state == LockState.UNLOCKED:
            await datapoint.set_value(True)
            self._current_state = LockState.UNLOCKED
            self._attr_changed_by = "Home Assistant"
            self._last_unlocked_by = "Home Assistant"
            self._commanded = False
            self._isjammed = False
            dp_state = self._device.datapoints[self._mapping.dp_id]
            if dp_state:
                dp_state._value = 1 if isinstance(dp_state.value, int) else (not self._mapping.value_means_locked)
            else:
                self._device.datapoints.get_or_create(
                    self._mapping.dp_id,
                    self._mapping.dp_type or TuyaBLEDataPointType.DT_ENUM,
                    1 if not self._mapping.value_means_locked else 0,
                )
            self._schedule_autolock_timer(reset=True)
            self._update_attrs()
            self.async_write_ha_state()
            # These locks auto-relock after `auto_lock_time` but do not push a
            # lock-state update when they do, so HA would stay stuck showing
            # "unlocked". The BLE link is still open right after the command, so
            # re-query the real DP47 state once the auto-lock should have fired
            # (and once more as a safety net) instead of assuming anything.
            self._hass.async_create_task(self._recheck_state_after_autolock())
            return

        if self._device.product_id in ("hc7n0urm", "y2yaegze", "2ufqcqqi", "rppmvevx") and self._target_state == LockState.LOCKED:
            await datapoint.set_value(True)
            if self._unsub_autolock is not None:
                self._unsub_autolock()
                self._unsub_autolock = None
            self._current_state = LockState.LOCKED
            self._attr_changed_by = "Home Assistant"
            dp_state = self._device.datapoints[self._mapping.dp_id]
            if dp_state:
                dp_state._value = 0 if isinstance(dp_state.value, int) else self._mapping.value_means_locked
            self._commanded = False
            self._isjammed = False
            self._update_attrs()
            self.async_write_ha_state()
            return

        #Gimdow need true to activate lock/unlock commands
        self._hass.create_task(datapoint.set_value(True))
        self._commanded = True
        self._commanded_timer = datetime.now()


    async def _after_command(self) -> None:
        """While still connected after a command, ask the lock for a full
        status report (battery etc. are only sent in that report, not in
        the command echo), then linger briefly and disconnect."""
        try:
            await asyncio.wait_for(self._device.update(), 15)
        except Exception:  # noqa: BLE001 - best effort
            _LOGGER.debug("%s: post-command status refresh failed",
                          self._device.address, exc_info=True)
        await self._device.linger_connected(30)

    async def _recheck_state_after_autolock(self) -> None:
        """Re-read the real lock state after an auto-relock.

        These locks auto-relock `auto_lock_time` (DP36) seconds after an
        unlock but send no state push when they do. The BLE link is still open
        right after the unlock command, so request a fresh status report once
        the auto-lock should have fired (plus a safety-net second read a few
        seconds later). `device.update()` refreshes DP47 -> the synthetic DP118
        the entity reads, so the coordinator update then reflects the true
        state. Best effort: if auto-lock is disabled or the lock does not
        report the relock, the state simply stays as last observed - nothing is
        assumed.
        """
        dp36 = self._device.datapoints[36]
        auto_lock_time = int(dp36.value) if dp36 and dp36.value else 5
        # Clamp so a bogus value can't schedule an absurd delay.
        auto_lock_time = max(1, min(auto_lock_time, 120))
        # First read just after the auto-lock should have fired; second read a
        # few seconds later in case the first raced the relock.
        for delay in (auto_lock_time + 2, 4):
            await asyncio.sleep(delay)
            try:
                await asyncio.wait_for(self._device.update(), 15)
            except Exception:  # noqa: BLE001 - best effort
                _LOGGER.debug(
                    "%s: auto-lock state re-check failed",
                    self._device.address,
                    exc_info=True,
                )
                return

    def update_device_state(self):
        datapoint = self._device.datapoints[self._mapping.dp_id]
        if datapoint:
            is_set = bool(datapoint.value)
            if self._mapping.value_means_locked:
                self._current_state = LockState.LOCKED if is_set else LockState.UNLOCKED
            else:
                self._current_state = LockState.UNLOCKED if is_set else LockState.LOCKED
            if self._current_state == LockState.UNLOCKED:
                self._schedule_autolock_timer()
            elif self._current_state == LockState.LOCKED and self._unsub_autolock is not None:
                self._unsub_autolock()
                self._unsub_autolock = None
            if self._commanded:
                if ( self._current_state != self._target_state):
                    if ( datetime.now() > self._commanded_timer + timedelta(seconds = 12) ):
                        self._isjammed = True
                        self._commanded = False
                else:
                    self._commanded = False
                    self._isjammed = False

    @callback
    def _handle_coordinator_update(self) -> None:
        self.update_device_state()
        self._update_attrs()
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Return if entity is available."""
        if self._device.product_id in (
            "hc7n0urm",
            "y2yaegze",
            "nglqaett",
            "qymgyczo",
            "2ufqcqqi",
            "rppmvevx",
            "ikphogdj",
            "c6hfl8bt",
        ):
            # Battery locks sleep and may not keep an active BLE connection between
            # commands. Allow Home Assistant to call unlock; the command path will
            # establish a connection on demand.
            return True
        if self._device.product_id in OPTIMISTIC_PRODUCTS:
            # Same reasoning as hc7n0urm above
            return True
        result = super().available
        if result and self._mapping.is_available:
            result = self._mapping.is_available(self, self._product)
        return result


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Tuya BLE sensors."""
    data: TuyaBLEData = hass.data[DOMAIN][entry.entry_id]
    mappings = get_mapping_by_device(data.device)
    entities: list[TuyaBLELock] = []
    # Raykube: persistent connection is opt-in (default off). Gimdow keeps
    # hardcoded keep_connect=True for existing behavior.
    raykube_keep_connected = bool(entry.options.get(CONF_KEEP_CONNECTED, False))
    if data.device.product_id in ("hc7n0urm", "y2yaegze", "rppmvevx", "ikphogdj", "c6hfl8bt"):
        data.device.keep_connected = raykube_keep_connected
    for mapping in mappings:
        runtime_mapping = mapping
        if data.device.product_id in ("hc7n0urm", "y2yaegze", "2ufqcqqi", "rppmvevx"):
            runtime_mapping = replace(
                mapping,
                keep_connect=raykube_keep_connected,
            )
        if runtime_mapping.force_add or data.device.datapoints.has_id(
            runtime_mapping.dp_id, runtime_mapping.dp_type
        ):
            entities.append(
                TuyaBLELock(
                    hass,
                    data.coordinator,
                    data.device,
                    data.product,
                    runtime_mapping,
                )
            )
    async_add_entities(entities)
