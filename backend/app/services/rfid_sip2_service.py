# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""SIP2 protocol client and RFID reader connection manager."""

import asyncio
import contextlib
from app.core.logging import get_logger
import socket
from typing import Optional
from ..models.rfid import (
    RFIDReader,
    RFIDProtocol,
)
from app.core.datetime_utils import utc_now

logger = get_logger(__name__)


# ============ SIP2 Protocol Implementation ============


class SIP2Client:
    # SIP2 Message codes
    PATRON_STATUS_REQUEST = "23"
    PATRON_STATUS_RESPONSE = "24"
    CHECKOUT = "11"
    CHECKOUT_RESPONSE = "12"
    CHECKIN = "09"
    CHECKIN_RESPONSE = "10"
    ITEM_INFO_REQUEST = "17"
    ITEM_INFO_RESPONSE = "18"
    SC_STATUS = "99"
    ACS_STATUS = "98"

    def __init__(
        self,
        host: str,
        port: int,
        institution_id: str = "LSC",
        terminal_password: str = "",
        timeout: float = 5.0,
    ):
        self.host = host
        self.port = port
        self.institution_id = institution_id
        self.terminal_password = terminal_password
        self.timeout = timeout
        self._socket: Optional[socket.socket] = None
        self._sequence = 0

    async def connect(self) -> bool:
        try:
            loop = asyncio.get_event_loop()
            self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._socket.settimeout(self.timeout)
            await loop.run_in_executor(None, self._socket.connect, (self.host, self.port))
            logger.info(f"SIP2 connected to {self.host}:{self.port}")
            return True
        except (socket.error, ConnectionError, OSError, TimeoutError) as e:
            logger.error(
                f"SIP2 connection failed: {e}",
                extra={"error_type": type(e).__name__, "host": self.host, "port": self.port},
            )
            return False

    async def disconnect(self):
        if self._socket:
            # Socket cleanup errors are non-critical.
            with contextlib.suppress(socket.error, OSError):
                self._socket.close()
            self._socket = None

    def _build_message(self, command: str, fields: dict) -> str:
        self._sequence = (self._sequence + 1) % 10

        message_parts = [command]
        for key, value in fields.items():
            if value is not None:
                message_parts.append(f"{key}{value}|")

        message = "".join(message_parts)
        # Add sequence and checksum
        message += f"AY{self._sequence}AZ"
        checksum = self._calculate_checksum(message)
        message += checksum
        return message + "\r"

    def _calculate_checksum(self, message: str) -> str:
        total = sum(ord(c) for c in message)
        checksum = (~total + 1) & 0xFFFF
        return f"{checksum:04X}"

    def _parse_response(self, response: str) -> dict:
        result = {"raw": response, "code": response[:2] if len(response) >= 2 else ""}

        # Parse fixed fields based on response type
        # Parse variable fields (|XX value|)
        parts = response.split("|")
        for part in parts[1:]:
            if len(part) >= 2:
                field_id = part[:2]
                field_value = part[2:]
                result[field_id] = field_value

        return result

    async def _send_receive(self, message: str) -> Optional[dict]:
        if not self._socket:
            return None

        try:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, self._socket.sendall, message.encode("utf-8"))

            response = await loop.run_in_executor(None, self._socket.recv, 4096)
            return self._parse_response(response.decode("utf-8"))
        except Exception as e:  # noqa: BLE001 -- protocol boundary: socket/decode errors must not drop SIP2 connection state
            logger.error(f"SIP2 communication error: {e}")
            return None

    async def checkout_item(
        self, patron_id: str, item_barcode: str, no_block: bool = False
    ) -> dict:
        fields = {
            "AO": self.institution_id,
            "AA": patron_id,
            "AB": item_barcode,
            "AC": self.terminal_password,
        }

        # Build checkout message (11)
        now = utc_now()
        date_str = now.strftime("%Y%m%d    %H%M%S")
        nb_flag = "Y" if no_block else "N"

        message = f"{self.CHECKOUT}{nb_flag}N{date_str}"
        for key, value in fields.items():
            message += f"|{key}{value}"
        message += f"|AY{self._sequence}AZ"
        message += self._calculate_checksum(message) + "\r"

        response = await self._send_receive(message)
        if response and response.get("code") == self.CHECKOUT_RESPONSE:
            return {
                "success": response.get("raw", "")[2] == "1",
                "message": response.get("AF", ""),
                "due_date": response.get("AH", ""),
            }
        return {"success": False, "message": "SIP2 communication failed"}

    async def checkin_item(self, item_barcode: str, return_location: str = "") -> dict:
        fields = {
            "AO": self.institution_id,
            "AB": item_barcode,
            "AC": self.terminal_password,
            "AP": return_location,
        }

        now = utc_now()
        date_str = now.strftime("%Y%m%d    %H%M%S")

        message = f"{self.CHECKIN}NN{date_str}{date_str}"
        for key, value in fields.items():
            if value:
                message += f"|{key}{value}"
        message += f"|AY{self._sequence}AZ"
        message += self._calculate_checksum(message) + "\r"

        response = await self._send_receive(message)
        if response and response.get("code") == self.CHECKIN_RESPONSE:
            return {
                "success": response.get("raw", "")[2] == "1",
                "message": response.get("AF", ""),
                "alert": response.get("raw", "")[3] == "Y",
            }
        return {"success": False, "message": "SIP2 communication failed"}

    async def get_item_info(self, item_barcode: str) -> dict:
        now = utc_now()
        date_str = now.strftime("%Y%m%d    %H%M%S")

        message = f"{self.ITEM_INFO_REQUEST}{date_str}"
        message += f"|AO{self.institution_id}"
        message += f"|AB{item_barcode}"
        message += f"|AC{self.terminal_password}"
        message += f"|AY{self._sequence}AZ"
        message += self._calculate_checksum(message) + "\r"

        response = await self._send_receive(message)
        if response and response.get("code") == self.ITEM_INFO_RESPONSE:
            return {
                "found": True,
                "title": response.get("AJ", ""),
                "circulation_status": response.get("raw", "")[2:4]
                if len(response.get("raw", "")) > 3
                else "",
                "location": response.get("AQ", ""),
            }
        return {"found": False}


# ============ Reader Connection Manager ============


class RFIDReaderManager:
    _connections: dict[int, SIP2Client] = {}

    @classmethod
    async def get_client(cls, reader: RFIDReader) -> Optional[SIP2Client]:
        if reader.id in cls._connections:
            return cls._connections[reader.id]

        if reader.protocol == RFIDProtocol.SIP2:
            if not reader.ip_address or not reader.port:
                return None

            client = SIP2Client(
                host=reader.ip_address,
                port=reader.port,
                institution_id="LSC",
                terminal_password=reader.password or "",
            )

            if await client.connect():
                cls._connections[reader.id] = client
                return client

        # For other protocols, implement as needed
        return None

    @classmethod
    async def disconnect_reader(cls, reader_id: int):
        if reader_id in cls._connections:
            await cls._connections[reader_id].disconnect()
            del cls._connections[reader_id]

    @classmethod
    async def disconnect_all(cls):
        for client in cls._connections.values():
            await client.disconnect()
        cls._connections.clear()
