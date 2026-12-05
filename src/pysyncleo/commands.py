import logging
import struct
from typing import Any, ClassVar

from .enums import UdpCommandType
from .models import (
    CustomCommandField,
    DataSource,
    DiagnosticStatus,
    MapBaseData,
    MapLaserChunk,
    MultiStep,
    OpenMqttConfig,
)
from .utils import is_bit_enabled, to_signed

_LOGGER = logging.getLogger(__name__)


class UdpCommand:
    command_type: UdpCommandType | None = None

    COMMAND_REGISTRY: ClassVar[dict[UdpCommandType, type[UdpCommand]]] = {}

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)

        cmd_type = getattr(cls, "command_type", None)

        if cmd_type is not None:
            cls.COMMAND_REGISTRY[cmd_type] = cls

    def __init__(self, value: Any = None, byte_size: int = 1):
        self.value = value
        self.byte_size = byte_size

    def __repr__(self) -> str:
        type_str = self.command_type.name if self.command_type is not None else "None"

        if isinstance(self.value, bytes):
            val_str = f"0x{self.value.hex()}"
        elif isinstance(self.value, str):
            val_str = f"'{self.value}'"
        else:
            val_str = self.value

        return f"{self.__class__.__name__}(type={type_str}, value={val_str})"

    def serialize(self) -> bytes:
        return b""

    def deserialize(self, payload: bytes) -> None:
        pass

    @classmethod
    def from_bytes(cls, payload: bytes) -> UdpCommand | None:
        if not payload:
            return None

        command_type_id = payload[0]
        cmd_data = payload[1:]

        try:
            cmd_type = UdpCommandType(command_type_id)
        except ValueError:
            return None

        cmd_class = cls.COMMAND_REGISTRY.get(cmd_type)

        if not cmd_class:
            cmd = cls(value=cmd_data)
            cmd.command_type = cmd_type
            return cmd

        cmd = cmd_class()
        cmd.command_type = cmd_type
        cmd.deserialize(cmd_data)

        return cmd


class SyncleoBoolCommand(UdpCommand):
    """Handles 1-byte True/False toggles (0x00 or 0x01)"""

    def __init__(self, state: bool = False):
        super().__init__(state)

    def serialize(self) -> bytes:
        return struct.pack("<B", 1 if self.value else 0)

    def deserialize(self, payload: bytes) -> None:
        if len(payload) >= 1:
            self.value = bool(payload[0])


class SyncleoByteCommand(UdpCommand):
    """Handles 1-byte Unsigned Integers"""

    def __init__(self, val: int = 0):
        super().__init__(val)

    def serialize(self) -> bytes:
        return struct.pack("<B", int(self.value) & 0xFF)

    def deserialize(self, payload: bytes) -> None:
        if len(payload) >= 1:
            self.value = payload[0]


class SyncleoShortCommand(UdpCommand):
    """Handles 2-byte Unsigned Integers"""

    def __init__(self, val: int = 0):
        super().__init__(val)

    def serialize(self) -> bytes:
        return struct.pack("<H", int(self.value) & 0xFFFF)

    def deserialize(self, payload: bytes) -> None:
        if len(payload) >= 2:
            self.value = struct.unpack("<H", payload[:2])[0]


class SyncleoIntCommand(UdpCommand):
    """Handles 4-byte Unsigned Integers"""

    def __init__(self, val: int = 0):
        super().__init__(val)

    def serialize(self) -> bytes:
        return struct.pack("<I", int(self.value) & 0xFFFFFFFF)

    def deserialize(self, payload: bytes) -> None:
        if len(payload) >= 4:
            self.value = struct.unpack("<I", payload[:4])[0]


class SyncleoFloatCommand(UdpCommand):
    """
    Handles the custom Float (Integer Byte + Fraction Byte + Sign Bit) format.
    """

    def __init__(self, value: float = 0.0):
        super().__init__(value)

    def serialize(self) -> bytes:
        val = float(self.value)
        int_part, frac_part = divmod(round(abs(val) * 100), 100)

        frac_part = round((abs(val) - int_part) * 100)

        if val < 0:
            if int_part > 0:
                int_part = -int_part
            elif frac_part > 0:
                frac_part |= 0x80

        return struct.pack("<bB", int_part, frac_part)

    def deserialize(self, payload: bytes) -> None:
        if len(payload) >= 2:
            int_part = to_signed(payload[0])
            frac_part = payload[1]

            is_negative = (int_part < 0) or is_bit_enabled(frac_part, 7)
            actual_frac = (frac_part & 0x7F) % 100

            self.value = float(abs(int_part)) + (actual_frac / 100.0)

            if is_negative and self.value:
                self.value = -self.value


class SyncleoCompositeCommand(UdpCommand):
    """Base class for commands with multiple combined data types."""

    def __init__(self, *args):
        super().__init__(list(args))


class SyncleoRawCommand(UdpCommand):
    """Handles raw byte payloads without any specific structure."""

    def __init__(self, data: bytes = b""):
        super().__init__(data)

    def serialize(self) -> bytes:
        return self.value if isinstance(self.value, bytes) else b""

    def deserialize(self, payload: bytes) -> None:
        self.value = payload


class DeferredMappingCommand[T_Schema](UdpCommand):
    """Base class for UDP commands that defer payload parsing until a schema is provided."""

    def __init__(self, value: Any = None):
        super().__init__(value or {})
        self._raw_payload: bytes = b""

    def deserialize(self, payload: bytes) -> None:
        self._raw_payload = payload

    def map_features(self, schema: list[T_Schema]) -> None:
        """
        Re-maps the parsed payload to the actual schema.
        Call this after deserialization once the schema is known.
        """
        raise NotImplementedError


class CmdAccessControl(SyncleoBoolCommand):
    command_type = UdpCommandType.ACCESS_CONTROL


class CmdBacklight(SyncleoBoolCommand):
    command_type = UdpCommandType.BACKLIGHT


class CmdChildLock(SyncleoBoolCommand):
    command_type = UdpCommandType.CHILD_LOCK


class CmdFindMe(SyncleoBoolCommand):
    command_type = UdpCommandType.FIND_ME


class CmdKeepWarm(SyncleoBoolCommand):
    command_type = UdpCommandType.KEEP_WARM


class CmdIonization(SyncleoBoolCommand):
    command_type = UdpCommandType.IONIZATION


class CmdMapEdit(SyncleoBoolCommand):
    command_type = UdpCommandType.MAP_EDIT


class CmdSmartMode(SyncleoBoolCommand):
    command_type = UdpCommandType.SMART_MODE


class CmdTurbo(SyncleoBoolCommand):
    command_type = UdpCommandType.TURBO


class CmdUltraviolet(SyncleoBoolCommand):
    command_type = UdpCommandType.ULTRAVIOLET


class CmdVolume(SyncleoBoolCommand):
    command_type = UdpCommandType.VOLUME


class CmdWarmStream(SyncleoBoolCommand):
    command_type = UdpCommandType.WARM_STREAM


class CmdMode(SyncleoByteCommand):
    command_type = UdpCommandType.MODE


class CmdNight(SyncleoByteCommand):
    command_type = UdpCommandType.NIGHT


class CmdRecipeId(SyncleoByteCommand):
    command_type = UdpCommandType.RECIPE_ID


class CmdRecipeStep(SyncleoByteCommand):
    command_type = UdpCommandType.RECIPE_STEP


class CmdError(SyncleoByteCommand):
    command_type = UdpCommandType.ERROR


class CmdSpeed(SyncleoByteCommand):
    command_type = UdpCommandType.SPEED


class CmdMultiStepCurrent(SyncleoByteCommand):
    command_type = UdpCommandType.MULTI_STEP_CURRENT


class CmdBattery(SyncleoByteCommand):
    command_type = UdpCommandType.BATTERY


class CmdBatteryState(SyncleoByteCommand):
    command_type = UdpCommandType.BATTERY_STATE


class CmdCurrentUser(SyncleoByteCommand):
    command_type = UdpCommandType.CURRENT_USER


class CmdTank(SyncleoByteCommand):
    command_type = UdpCommandType.TANK


class CmdDamper(SyncleoByteCommand):
    command_type = UdpCommandType.DAMPER


class CmdBss(SyncleoByteCommand):
    command_type = UdpCommandType.BSS


class CmdPlaceholder1(SyncleoByteCommand):
    command_type = UdpCommandType.PLACEHOLDER_1


class CmdPlaceholder2(SyncleoByteCommand):
    command_type = UdpCommandType.PLACEHOLDER_2


class CmdPlaceholder3(SyncleoByteCommand):
    command_type = UdpCommandType.PLACEHOLDER_3


class CmdAmount(SyncleoShortCommand):
    command_type = UdpCommandType.AMOUNT


class CmdPressure(SyncleoShortCommand):
    command_type = UdpCommandType.PRESSURE


class CmdCO2(SyncleoShortCommand):
    command_type = UdpCommandType.CO2


class CmdCurrentPower(SyncleoShortCommand):
    command_type = UdpCommandType.CURRENT_POWER


class CmdPM2(SyncleoShortCommand):
    command_type = UdpCommandType.PM2


class CmdAmperage(SyncleoShortCommand):
    command_type = UdpCommandType.CURRENT_AMPERAGE


class CmdCleanTime(SyncleoShortCommand):
    command_type = UdpCommandType.CLEAN_TIME


class CmdDeviceType(SyncleoShortCommand):
    command_type = UdpCommandType.DEVICE_TYPE


class CmdVoltage(SyncleoShortCommand):
    command_type = UdpCommandType.VOLTAGE


class CmdWeight(SyncleoShortCommand):
    command_type = UdpCommandType.WEIGHT


class CmdPlaceholder4(SyncleoShortCommand):
    command_type = UdpCommandType.PLACEHOLDER_4


class CmdPlaceholder5(SyncleoShortCommand):
    command_type = UdpCommandType.PLACEHOLDER_5


class CmdPlaceholder6(SyncleoShortCommand):
    command_type = UdpCommandType.PLACEHOLDER_6


class CmdCleanArea(SyncleoIntCommand):
    command_type = UdpCommandType.CLEAN_AREA


class CmdMapCurrent(SyncleoIntCommand):
    command_type = UdpCommandType.CURRENT_MAP


class CmdGyroscope(SyncleoIntCommand):
    command_type = UdpCommandType.GYROSCOPE


class CmdTargetTime(SyncleoIntCommand):
    command_type = UdpCommandType.TARGET_TIME


class CmdDelayStart(SyncleoIntCommand):
    command_type = UdpCommandType.DELAY_START


class CmdTotalTime(SyncleoIntCommand):
    command_type = UdpCommandType.TOTAL_TIME


class CmdStatistics(SyncleoIntCommand):
    command_type = UdpCommandType.STATISTICS


class CmdPlaceholder7(SyncleoIntCommand):
    command_type = UdpCommandType.PLACEHOLDER_7


class CmdPlaceholder8(SyncleoIntCommand):
    command_type = UdpCommandType.PLACEHOLDER_8


class CmdPlaceholder9(SyncleoIntCommand):
    command_type = UdpCommandType.PLACEHOLDER_9


class CmdTargetTemperature(SyncleoFloatCommand):
    command_type = UdpCommandType.TARGET_TEMPERATURE


class CmdTargetHumidity(SyncleoFloatCommand):
    command_type = UdpCommandType.TARGET_HUMIDITY


class CmdCurrentHumidity(SyncleoFloatCommand):
    command_type = UdpCommandType.CURRENT_HUMIDITY


class CmdCurrentTemperature(SyncleoFloatCommand):
    command_type = UdpCommandType.TEMPERATURE


class CmdCleanRooms(SyncleoRawCommand):
    command_type = UdpCommandType.CLEAN_ROOMS


class CmdContour(SyncleoRawCommand):
    command_type = UdpCommandType.CONTOUR


class CmdDeviceDiagnostic(SyncleoRawCommand):
    command_type = UdpCommandType.DEVICE_DIAGNOSTIC


class CmdFirmwareSlots(SyncleoRawCommand):
    command_type = UdpCommandType.FIRMWARE_SLOTS


class CmdFoundObjects(SyncleoRawCommand):
    command_type = UdpCommandType.FOUND_OBJECTS


class CmdGetUserList(SyncleoRawCommand):
    command_type = UdpCommandType.GET_USER_LIST


class CmdJoystick(SyncleoRawCommand):
    command_type = UdpCommandType.JOYSTICK


class CmdLang(SyncleoRawCommand):
    command_type = UdpCommandType.LANG


class CmdLocation(SyncleoRawCommand):
    command_type = UdpCommandType.LOCATION


class CmdLocationDelete(SyncleoRawCommand):
    command_type = UdpCommandType.LOCATION_DELETE


class CmdMapData(SyncleoRawCommand):
    command_type = UdpCommandType.MAP_DATA


class CmdMapFurniture(SyncleoRawCommand):
    command_type = UdpCommandType.MAP_FURNITURE


class CmdMapGoArea(SyncleoRawCommand):
    command_type = UdpCommandType.MAP_GO_AREA


class CmdMapLongData(SyncleoRawCommand):
    command_type = UdpCommandType.MAP_LONG_DATA


class CmdMapMcuFurniture(SyncleoRawCommand):
    command_type = UdpCommandType.MAP_MCU_FURNITURE


class CmdMapNoGoArea(SyncleoRawCommand):
    command_type = UdpCommandType.MAP_NO_GO_AREA


class CmdMapRooms(SyncleoRawCommand):
    command_type = UdpCommandType.MAP_ROOMS


class CmdMapTarget(SyncleoRawCommand):
    command_type = UdpCommandType.MAP_TARGET


class CmdMergeRooms(SyncleoRawCommand):
    command_type = UdpCommandType.MERGE_ROOMS


class CmdMultiStep(UdpCommand):
    command_type = UdpCommandType.MULTI_STEP

    def __init__(self, step_data: MultiStep | None = None):
        super().__init__(step_data or MultiStep())
        self.programs_level: int = 0
        self.feature_sizes: dict[str, int] = {}
        self._raw_tail: bytes = b""

    @property
    def step_data(self) -> MultiStep:
        return self.value

    def set_profile(self, programs_level: int, feature_sizes: dict[str, int]) -> None:
        """
        Configures the byte sizes for serialization and parses any pending raw bytes.
        :param feature_sizes: An ordered dict of {feature_name: byte_size} provided by the client.
        """
        self.programs_level = programs_level
        self.feature_sizes = feature_sizes

        if isinstance(self.value, MultiStep) and self._raw_tail:
            tail = self._raw_tail
            self.value.program = tail[:programs_level]
            offset = programs_level

            for feature, size in feature_sizes.items():
                if offset + size > len(tail):
                    break

                chunk = tail[offset : offset + size]
                self.value.values[feature] = int.from_bytes(
                    chunk[:size], byteorder="little", signed=False
                )
                offset += size

            self._raw_tail = b""

    def serialize(self) -> bytes:
        payload = bytearray()
        data = self.value

        payload.append(data.flags & 0xFF)
        payload.append(data.total_steps & 0xFF)
        payload.append(data.step & 0xFF)

        prog = data.program
        if len(prog) < self.programs_level:
            prog += b"\x00" * (self.programs_level - len(prog))
        elif len(prog) > self.programs_level:
            prog = prog[: self.programs_level]
        payload.extend(prog)

        for feature, size in self.feature_sizes.items():
            val = data.values.get(feature, 0)
            mask = (1 << (size * 8)) - 1
            payload.extend(
                (val & mask).to_bytes(size, byteorder="little", signed=False)
            )

        return bytes(payload)

    def deserialize(self, payload: bytes) -> None:
        if len(payload) < 3:
            return

        self._raw_tail = payload[3:]
        self.value = MultiStep(
            flags=payload[0],
            total_steps=payload[1],
            step=payload[2],
            program=b"",
            values={},
        )


class CmdNotification(SyncleoRawCommand):
    command_type = UdpCommandType.NOTIFICATION


class CmdProxyData(SyncleoRawCommand):
    command_type = UdpCommandType.PROXY_DATA


class CmdProxyDevices(SyncleoRawCommand):
    command_type = UdpCommandType.PROXY_DEVICES


class CmdProxyLink(SyncleoRawCommand):
    command_type = UdpCommandType.PROXY_LINK


class CmdScheduleSet(SyncleoRawCommand):
    command_type = UdpCommandType.SCHEDULE_SET


class CmdScheduleRemove(SyncleoRawCommand):
    command_type = UdpCommandType.SCHEDULE_REMOVE


class CmdSmartButton(SyncleoRawCommand):
    command_type = UdpCommandType.SMART_BUTTON


class CmdSplitRoom(SyncleoRawCommand):
    command_type = UdpCommandType.SPLIT_ROOM


class CmdUpdateUser(SyncleoRawCommand):
    command_type = UdpCommandType.UPDATE_USER


class CmdUserProgramData(SyncleoRawCommand):
    command_type = UdpCommandType.USER_PROGRAM_DATA


class CmdVirtualWall(SyncleoRawCommand):
    command_type = UdpCommandType.VIRTUAL_WALL


class CmdWifiList(SyncleoRawCommand):
    command_type = UdpCommandType.WIFI_LIST


class CmdWifiStatus(SyncleoRawCommand):
    command_type = UdpCommandType.WIFI_STATUS


class CmdHandshake(UdpCommand):
    command_type = UdpCommandType.HANDSHAKE

    def __init__(self, token: bytes = b""):
        super().__init__(token)

    def serialize(self) -> bytes:
        return self.value if isinstance(self.value, bytes) else b""

    def deserialize(self, payload: bytes) -> None:
        if len(payload) < 21:
            return

        self.protocol_version = struct.unpack("<H", payload[0:2])[0]
        self.fw_major = payload[2]
        self.fw_minor = payload[3]
        self.mode = payload[4]
        self.token = payload[5:21]

        self.value = self.token


class CmdTimeSync(SyncleoCompositeCommand):
    command_type = UdpCommandType.TIME_SYNC

    def __init__(self, timestamp: int = 0, offset: int = 0):
        super().__init__(timestamp, offset)

    def serialize(self) -> bytes:
        return struct.pack("<Ih", int(self.value[0]), int(self.value[1]))


class CmdCustomCommand(DeferredMappingCommand[CustomCommandField]):
    _STRUCT_FORMATS: ClassVar[dict[int, str]] = {1: "<B", 2: "<h", 4: "<i", 8: "<d"}

    def __init__(
        self,
        command_type: UdpCommandType = UdpCommandType.PING,
        value: dict[CustomCommandField, float] | None = None,
    ):
        super().__init__(value or {})
        self.command_type = command_type

    def serialize(self) -> bytes:
        payload = bytearray()
        for field, val in self.value.items():
            struct_format = self._STRUCT_FORMATS.get(field.size)
            if not struct_format:
                continue

            value: int | float
            match field.size:
                case 1:
                    value = int(val) & 0xFF
                case 2 | 4:
                    value = int(val)
                case 8:
                    value = float(val)
                case _:
                    value = 0.0

            payload.extend(struct.pack(struct_format, value))

        return bytes(payload)

    def map_features(self, fields: list[CustomCommandField]) -> None:
        if not self._raw_payload:
            return
        self.value = {}
        offset = 0

        for field in fields:
            if offset + field.size > len(self._raw_payload):
                break

            chunk = self._raw_payload[offset : offset + field.size]
            struct_format = self._STRUCT_FORMATS.get(field.size)

            val = struct.unpack(struct_format, chunk)[0] if struct_format else 0.0

            self.value[field] = float(val)
            offset += field.size


class CmdDataSource(DeferredMappingCommand[str]):
    command_type = UdpCommandType.DATA_SOURCE
    _MAC_LENGTH = 6
    _FEATURE_PAYLOAD_SIZE = 14
    _EMPTY_MAC = b"\x00" * _MAC_LENGTH
    _FORMAT = f"<{_MAC_LENGTH}s{_MAC_LENGTH}sH"

    def __init__(self, subscribe_features: dict[str, DataSource | None] | None = None):
        super().__init__(subscribe_features or {})

    def serialize(self) -> bytes:
        payload = bytearray()

        for source in self.value.values():
            if source is None:
                payload.extend(b"\x00" * self._FEATURE_PAYLOAD_SIZE)
                continue

            mac = bytes.fromhex(source.mac.replace(":", ""))
            if not source.host:
                first_address = mac
                second_address = self._EMPTY_MAC
            else:
                first_address = bytes.fromhex(source.host.replace(":", ""))
                second_address = mac

            payload.extend(
                struct.pack(
                    self._FORMAT, first_address, second_address, source.device_type
                )
            )

        return bytes(payload)

    def map_features(self, supported_features: list[str]) -> None:
        if not self._raw_payload:
            return

        self.value = {}
        num_chunks = len(self._raw_payload) // self._FEATURE_PAYLOAD_SIZE

        for i in range(num_chunks):
            feature_key = (
                supported_features[i] if i < len(supported_features) else f"feature_{i}"
            )

            offset = i * self._FEATURE_PAYLOAD_SIZE
            chunk = self._raw_payload[offset : offset + self._FEATURE_PAYLOAD_SIZE]
            first_address, second_address, device_type = struct.unpack(
                self._FORMAT, chunk
            )

            if first_address == self._EMPTY_MAC and second_address == self._EMPTY_MAC:
                source = None
            elif second_address == self._EMPTY_MAC:
                source = DataSource(
                    mac=first_address.hex(":"), device_type=device_type, host=None
                )
            else:
                source = DataSource(
                    mac=second_address.hex(":"),
                    device_type=device_type,
                    host=first_address.hex(),
                )

            self.value[feature_key] = source


class CmdExpendables(SyncleoCompositeCommand):
    command_type = UdpCommandType.EXPENDABLES

    def serialize(self) -> bytes:
        if not self.value:
            return b""
        return b"".join(struct.pack("<H", val) for val in self.value)

    def deserialize(self, payload: bytes) -> None:
        count = len(payload) // 2

        if count == 0:
            self.value = []
            return

        if len(payload) % 2 != 0:
            _LOGGER.warning(
                "CmdExpendables received malformed payload of length %d. Truncating.",
                len(payload),
            )
        clean_payload = payload[: count * 2]
        self.value = list(struct.unpack(f"<{count}H", clean_payload))


class CmdOpenMqtt(UdpCommand):
    command_type = UdpCommandType.OPEN_MQTT

    def __init__(self, config: OpenMqttConfig | None = None):
        super().__init__(config or OpenMqttConfig())

    def serialize(self) -> bytes:
        cfg: OpenMqttConfig = self.value

        host_b = (cfg.host.encode("utf-8") if cfg.host else b"")[:255]
        user_b = (cfg.username.encode("utf-8") if cfg.username else b"")[:255]
        pass_b = (cfg.password.encode("utf-8") if cfg.password else b"")[:255]

        secure_val = 1 if cfg.secure else 0
        port_val = cfg.port if cfg.port > 0 else (8883 if cfg.secure else 1883)

        return (
            struct.pack("<BH", secure_val, port_val)
            + bytes([len(host_b)])
            + host_b
            + bytes([len(user_b)])
            + user_b
            + bytes([len(pass_b)])
            + pass_b
        )

    def deserialize(self, payload: bytes) -> None:
        if len(payload) < 6:
            return

        secure_byte, port = struct.unpack_from("<BH", payload, 0)
        ptr = 3

        def read_string(p: int) -> tuple[str, int]:
            if p >= len(payload):
                return "", p
            length = payload[p]
            p += 1
            data = payload[p : p + length].decode("utf-8", errors="ignore")
            return data, p + length

        host, ptr = read_string(ptr)
        username, ptr = read_string(ptr)
        password, ptr = read_string(ptr)

        enabled = bool(secure_byte or port != 0 or host or username or password)

        self.value = OpenMqttConfig(
            secure=(secure_byte != 0),
            host=host,
            port=port,
            username=username,
            password=password,
            enabled=enabled,
        )


class CmdTargetId(UdpCommand):
    command_type = UdpCommandType.TARGET_ID

    def __init__(self, target_id: bytes = b""):
        super().__init__(self._prepare_value(target_id))

    def serialize(self) -> bytes:
        return self.value

    def deserialize(self, payload: bytes) -> None:
        self.value = self._prepare_value(payload)

    def _prepare_value(self, value: bytes) -> bytes:
        return value[:16].ljust(16, b"\x00")


class CmdUUID(UdpCommand):
    command_type = UdpCommandType.UUID

    def __init__(self):
        super().__init__(value=0xFFFFFFFFFFFFFFFF)

    def deserialize(self, payload: bytes) -> None:
        if len(payload) != 8:
            _LOGGER.warning(
                "CmdUuid received payload length %d (expected 8). Ignoring.",
                len(payload),
            )
            return

        self.value = struct.unpack(">Q", payload)[0]


class CmdInitDiagnostic(UdpCommand):
    command_type = UdpCommandType.DIAGNOSTIC

    def __init__(self, mode: int = 0, ssid: str = ""):
        self.mode = mode
        self.ssid = ssid
        self.status: DiagnosticStatus | None = None
        super().__init__(mode)

    def serialize(self) -> bytes:
        if self.mode == -2:
            ssid_bytes = self.ssid.encode("utf-8")
            return bytes([self.mode & 0xFF, len(ssid_bytes) & 0xFF]) + ssid_bytes
        return bytes([self.mode & 0xFF])

    def deserialize(self, payload: bytes) -> None:
        if len(payload) == 0:
            return

        self.mode = payload[0]

        if self.mode == 0 and len(payload) >= 15:
            bits = payload[1]
            self.status = DiagnosticStatus(
                hotspot_up=is_bit_enabled(bits, 0),
                wifi_configured=is_bit_enabled(bits, 1),
                wifi_connected=is_bit_enabled(bits, 2),
                mqtt_connected=is_bit_enabled(bits, 3),
                rssi=payload[2],
                wifi_bssid=payload[3:9],
            )

            ssid_len = payload[9]
            if ssid_len > 0:
                self.status.ssid = (
                    payload[10 : 10 + ssid_len].decode("utf-8", "ignore").strip()
                )

            ptr = 10 + ssid_len
            if len(payload) >= ptr + 5:
                self.status.gw_ping, self.status.gw_loss, self.status.mqtt_ping = (
                    struct.unpack("<hbh", payload[ptr : ptr + 5])
                )

            self.value = self.status


class CmdBaseMap(UdpCommand):
    command_type = UdpCommandType.BASE_MAP

    def __init__(self, value: MapBaseData | None = None):
        super().__init__(value or MapBaseData())

    def deserialize(self, payload: bytes) -> None:
        if len(payload) == 6:
            x, y, angle = struct.unpack("<hhh", payload)
            self.value = MapBaseData(x, y, angle - 90, False)
        else:
            self.value = MapBaseData(is_deleted=True)


class CmdMapAngle(SyncleoShortCommand):
    command_type = UdpCommandType.MAP_ANGLE

    def deserialize(self, payload: bytes) -> None:
        if len(payload) > 0:
            self.value = int.from_bytes(payload, byteorder="little", signed=False) % 360


class CmdMapLazer(UdpCommand):
    command_type = UdpCommandType.MAP_LASER

    def __init__(self, chunk: MapLaserChunk | None = None):
        super().__init__(chunk or MapLaserChunk())

    def deserialize(self, payload: bytes) -> None:
        if len(payload) > 2:
            self.value = MapLaserChunk(payload[0], payload[1], payload[2:])


class CmdPing(UdpCommand):
    command_type = UdpCommandType.PING

    def __init__(self):
        super().__init__(None)


class CmdVideoStreamPing(UdpCommand):
    command_type = UdpCommandType.VIDEO_STREAM_PING

    def __init__(self):
        super().__init__(None)


class CmdProgramData(UdpCommand):
    command_type = UdpCommandType.PROGRAM_DATA

    def __init__(self, data: bytes = b"", mode: int = 0):
        self.mode = mode
        self.data = data
        super().__init__(self.mode.to_bytes(1, byteorder="little") + self.data)

    def serialize(self) -> bytes:
        return self.mode.to_bytes(1, byteorder="little") + self.data

    def deserialize(self, payload: bytes) -> None:
        self.value = payload
        if len(payload) >= 1:
            self.mode = payload[0]
            self.data = payload[1:]
