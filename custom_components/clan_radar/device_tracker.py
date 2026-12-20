"""One location entity per family member."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util.location import distance

from .const import DOMAIN, SIGNAL_MEMBER_ADDED, SIGNAL_MEMBER_UPDATED
from .hub import KMH_TO_MPH, ClanRadar, member_device_info

# How far apart (metres, on top of both accuracies) two trackers must be before they count as disagreeing.
APART_M = 200


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    fl: ClanRadar = entry.runtime_data
    async_add_entities(MemberTracker(fl, mid) for mid in fl.members)

    @callback
    def _added(mid: str) -> None:
        async_add_entities([MemberTracker(fl, mid)])

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_MEMBER_ADDED, _added))


class MemberTracker(TrackerEntity):
    _attr_has_entity_name = True
    _attr_name = None  # the entity is named after the member's device: just their name
    _attr_should_poll = False

    def __init__(self, fl: ClanRadar, mid: str) -> None:
        self._fl = fl
        self._mid = mid
        self._attr_unique_id = f"{DOMAIN}_{mid}"
        self.entity_id = f"device_tracker.{DOMAIN}_{mid}"
        self._attr_device_info = member_device_info(fl.members[mid])

    @property
    def available(self) -> bool:
        return self._mid in self._fl.members

    @property
    def _p(self) -> dict[str, Any] | None:
        return self._fl.last.get(self._mid)

    @property
    def source_type(self) -> SourceType:
        return SourceType.GPS

    # Where they're shown: while parked, the spot their sure readings agree on, so one rough reading never puts
    # them at the neighbours' (hub.pin). Moving, the newest reading as before.
    @property
    def latitude(self) -> float | None:
        pin = self._fl.pin(self._mid)
        return pin["lat"] if pin else None

    @property
    def longitude(self) -> float | None:
        pin = self._fl.pin(self._mid)
        return pin["lon"] if pin else None

    @property
    def location_accuracy(self) -> float:
        pin = self._fl.pin(self._mid)
        return float(pin["acc"]) if pin and pin.get("acc") is not None else 0

    @property
    def icon(self) -> str:
        return "mdi:human-child" if self._fl.members.get(self._mid, {}).get("kid") else "mdi:account"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self._mid not in self._fl.members:
            return {}
        info = self._fl.member_info(self._mid)
        p = self._p or {}
        attrs = {
            "member_id": self._mid,
            "status": info["status"],
            "mode": info["mode"],
            "watching": info["watching"],
            "platform": info.get("platform"),
            "connected": info["connected"],
            "motion": info.get("motion"),  # drive, drive_stopped, walk or stop (movement.py)
            # Their own Home (#116). The tracker's state still says "home" only in zone.home, so Home Assistant's
            # "is anyone home" stays about the family's house.
            "home_zone": info["home_zone"],
        }
        if info.get("travel"):
            attrs["travel_zone"] = info["travel"]["zone"]
            attrs["travel_until"] = datetime.fromtimestamp(info["travel"]["until"], timezone.utc).isoformat()
        if info.get("app_backup"):
            attrs["backup"] = "home_assistant_app_active" if info.get("app_backup_active") else "home_assistant_app"
        if info.get("since"):  # when they arrived where they are now (stay.py)
            attrs["since"] = datetime.fromtimestamp(info["since"], timezone.utc).isoformat()
        if info.get("quiet"):  # no_signal or phone_dead, while the status stays at the place they're at
            attrs["quiet"] = info["quiet"]
        if p:
            attrs["last_seen"] = datetime.fromtimestamp(p["tst"], timezone.utc).isoformat()
            if info.get("checked"):
                attrs["last_checked"] = datetime.fromtimestamp(info["checked"], timezone.utc).isoformat()
            if p.get("vel") is not None:
                attrs["speed_mph"] = round(max(0.0, p["vel"]) * KMH_TO_MPH, 1)
                attrs["speed"] = round(max(0.0, p["vel"]) / 3.6, 2)  # m/s, like the mobile app
            if p.get("cog") is not None:
                attrs["heading"] = p["cog"]
            if p.get("alt") is not None:
                attrs["altitude"] = p["alt"]
            attrs["charging"] = self._fl.battery(self._mid)[1]
        dh = self._fl.drive.get(self._mid)
        if dh:
            attrs["drive_home_miles"] = dh["miles"]
            attrs["drive_home_minutes"] = dh["minutes"]
        return attrs

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_MEMBER_UPDATED.format(self._mid), self._update)
        )

    @callback
    def _update(self) -> None:
        if self._mid not in self._fl.members:
            self.hass.async_create_task(self.async_remove(force_remove=True))
            return
        if self._overtaken():
            self._fl.held.add(self._mid)  # the card shows the live status from member_info meanwhile
            return
        self._fl.held.discard(self._mid)
        self.async_write_ha_state()

    def _overtaken(self) -> bool:
        """True when another tracker on the same person has since moved somewhere else.

        Home Assistant's person goes with whichever GPS tracker was written last, and this one is written every
        30 seconds. When OwnTracks missed a trip (or sent it hours late), that put the person back at the old spot
        although their Home Assistant app had already reported the new one. So this tracker isn't written while the
        other one has the newer position, until a newer point comes in here. In every other case, and for everyone
        with one tracker, nothing is different. (Found and first fixed by lewisfab: #85, #86.)
        """
        p = self._p
        moved = False
        for person in self.hass.states.async_all("person"):
            trackers = person.attributes.get("device_trackers") or []
            if self.entity_id not in trackers:
                continue
            for trk in trackers:
                st = self.hass.states.get(trk) if trk != self.entity_id else None
                if st is None or st.attributes.get("source_type") != SourceType.GPS:
                    continue
                lat, lon = st.attributes.get("latitude"), st.attributes.get("longitude")
                if lat is None or lon is None:
                    continue
                # Only a change of position counts. A restart or reload writes the old one again with a new time.
                seen = self._fl.other_seen.get(trk)
                if seen is None or seen[:2] != (lat, lon):
                    at = st.last_updated.timestamp() if seen else 0.0
                    seen = self._fl.other_seen[trk] = (lat, lon, at)
                if p is None or seen[2] <= p["tst"]:
                    continue
                apart = distance(p["lat"], p["lon"], lat, lon)
                slack = APART_M + float(p.get("acc") or 0) + float(st.attributes.get("gps_accuracy") or 0)
                moved = moved or (apart is not None and apart > slack)
        return moved
