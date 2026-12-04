"""Tests for the strict Modbus error contract (``raise_on_error`` / ``ModbusOperationError``)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pymodbus import ModbusException
from pymodbus.pdu import ExceptionResponse, ModbusPDU

try:
    from src.scietex.hal.serial import ModbusOperationError as TopLevelError
    from src.scietex.hal.serial.client import RS485Client
    from src.scietex.hal.serial.config import ModbusSerialConnectionConfig as Config
    from src.scietex.hal.serial.utilities import ModbusOperationError
    from src.scietex.hal.serial.utilities.modbus import (
        modbus_execute,
        modbus_get_client,
        modbus_read_registers,
        modbus_write_register,
        modbus_write_registers,
    )
except ModuleNotFoundError:
    from scietex.hal.serial import ModbusOperationError as TopLevelError
    from scietex.hal.serial.client import RS485Client
    from scietex.hal.serial.config import ModbusSerialConnectionConfig as Config
    from scietex.hal.serial.utilities import ModbusOperationError
    from scietex.hal.serial.utilities.modbus import (
        modbus_execute,
        modbus_get_client,
        modbus_read_registers,
        modbus_write_register,
        modbus_write_registers,
    )


NONEXISTENT_PORT = "/dev/nonexistent_port_xyz"


class _CodedModbusException(ModbusException):
    """A pymodbus exception that carries an exception code, like a device error."""

    def __init__(self, message: str, exception_code: int) -> None:
        super().__init__(message)
        self.exception_code = exception_code


def _stub_client(**responses: object) -> AsyncMock:
    """Return a connected client mock whose named async methods return ``responses``."""
    client = AsyncMock()
    client.connected = True
    client.comm_params = SimpleNamespace(comm_name="TEST")
    for name, response in responses.items():
        setattr(client, name, AsyncMock(return_value=response))
    return client


def _client_config() -> Config:
    """Return a config pointing at a port that does not exist, so connections fail fast."""
    return Config(NONEXISTENT_PORT, timeout=0.5)


def test_modbus_operation_error_importable() -> None:
    """The exception is reachable from ``utilities`` and re-exported at top level."""
    assert TopLevelError is ModbusOperationError
    assert issubclass(ModbusOperationError, Exception)


@pytest.mark.asyncio
async def test_read_returns_none_on_failure_when_raise_on_error_false() -> None:
    """``raise_on_error=False`` restores the legacy behavior: a failed read returns None."""
    client = modbus_get_client(_client_config())
    result = await modbus_read_registers(
        client, start_register=0, count=1, device_id=1, raise_on_error=False
    )
    assert result is None


@pytest.mark.asyncio
async def test_read_raises_on_error_by_default() -> None:
    """A failed read raises ``ModbusOperationError`` by default (no ``raise_on_error`` arg)."""
    client = modbus_get_client(_client_config())
    with pytest.raises(ModbusOperationError):
        await modbus_read_registers(client, start_register=0, count=1, device_id=1)


@pytest.mark.asyncio
async def test_read_raises_on_error_when_enabled() -> None:
    """``raise_on_error=True`` turns the same failure into ``ModbusOperationError``."""
    client = modbus_get_client(_client_config())
    with pytest.raises(ModbusOperationError):
        await modbus_read_registers(
            client, start_register=0, count=1, device_id=1, raise_on_error=True
        )


@pytest.mark.asyncio
async def test_write_no_response_expected_returns_none() -> None:
    """A no-response write is not a failure, even with ``raise_on_error=True``."""
    client = modbus_get_client(_client_config())
    result = await modbus_write_registers(
        client,
        register=0,
        value=[1, 2],
        device_id=1,
        no_response_expected=True,
        raise_on_error=True,
    )
    assert result is None


@pytest.mark.asyncio
async def test_write_register_no_response_expected_returns_none() -> None:
    """Single-register no-response write is not a failure, even with ``raise_on_error=True``."""
    client = modbus_get_client(_client_config())
    result = await modbus_write_register(
        client,
        register=0,
        value=1,
        device_id=1,
        no_response_expected=True,
        raise_on_error=True,
    )
    assert result is None


@pytest.mark.asyncio
async def test_client_write_registers_raises_instead_of_fallback() -> None:
    """``RS485Client.write_registers`` raises instead of falling back to a read."""
    client = RS485Client(_client_config())
    with pytest.raises(ModbusOperationError):
        await client.write_registers(0, [1, 2, 3], raise_on_error=True)


@pytest.mark.asyncio
async def test_client_write_registers_raises_by_default() -> None:
    """``RS485Client.write_registers`` raises on failure by default (no ``raise_on_error`` arg)."""
    client = RS485Client(_client_config())
    with pytest.raises(ModbusOperationError):
        await client.write_registers(0, [1, 2, 3])


@pytest.mark.asyncio
async def test_client_write_registers_returns_none_when_raise_on_error_false() -> None:
    """``raise_on_error=False`` keeps the legacy write->read fallback (returns None)."""
    client = RS485Client(_client_config())
    result = await client.write_registers(0, [1, 2, 3], raise_on_error=False)
    assert result is None


@pytest.mark.asyncio
async def test_client_write_registers_fallback_reads_back_when_raise_on_error_false() -> None:
    """``raise_on_error=False`` fires the write->read fallback and returns the read result."""
    client = RS485Client(_client_config())
    with patch.object(client, "read_registers", new=AsyncMock(return_value=[1, 2, 3])) as mock_read:
        result = await client.write_registers(0, [1, 2, 3], raise_on_error=False)
    assert result == [1, 2, 3]
    mock_read.assert_awaited_once_with(0, count=3, holding=True, signed=False, raise_on_error=False)


@pytest.mark.asyncio
async def test_client_read_success_with_raise_on_error(rs485_srv, client_config):
    """``raise_on_error=True`` returns the value on a successful read instead of raising."""
    await rs485_srv.start()
    client = RS485Client(client_config)
    result = await client.read_register(0, raise_on_error=True)
    assert result == 1
    await client.close()
    await rs485_srv.stop()


@pytest.mark.asyncio
async def test_client_write_success_with_raise_on_error(rs485_srv, client_config):
    """``raise_on_error=True`` returns the value on a successful write instead of raising."""
    await rs485_srv.start()
    client = RS485Client(client_config)
    result = await client.write_register(0, 7, raise_on_error=True)
    assert result == 7
    await client.close()
    await rs485_srv.stop()


@pytest.mark.asyncio
async def test_modbus_write_register_no_response_expected_connected(rs485_srv, client_config):
    """A no-response write against a live server returns None instead of crashing."""
    await rs485_srv.start()
    client = modbus_get_client(client_config)
    result = await modbus_write_register(
        client,
        register=0,
        value=1,
        device_id=1,
        no_response_expected=True,
        raise_on_error=True,
    )
    assert result is None
    await rs485_srv.stop()


def test_operation_error_without_code_is_none() -> None:
    """Single-argument construction keeps working and leaves ``exception_code`` unset."""
    exc = ModbusOperationError("boom")
    assert str(exc) == "boom"
    assert exc.exception_code is None


@pytest.mark.asyncio
async def test_connection_failure_has_no_exception_code() -> None:
    """A transport-level failure carries no device exception code."""
    client = modbus_get_client(_client_config())
    with pytest.raises(ModbusOperationError) as exc_info:
        await modbus_read_registers(client, start_register=0, count=1, device_id=1)
    assert exc_info.value.exception_code is None


@pytest.mark.asyncio
async def test_execute_error_response_carries_exception_code() -> None:
    """An error response exposes its exception code and keeps the message unchanged."""
    response = ExceptionResponse(0x03, exception_code=0x02)
    client = _stub_client(execute=response)
    with pytest.raises(ModbusOperationError) as exc_info:
        await modbus_execute(client, ModbusPDU(), manage_connection=False)
    assert exc_info.value.exception_code == 2
    assert str(exc_info.value) == f"TEST: Received exception from device: {response}"


@pytest.mark.asyncio
async def test_read_error_response_carries_exception_code() -> None:
    """The read wrapper forwards the exception code from the error response."""
    response = ExceptionResponse(0x03, exception_code=0x02)
    client = _stub_client(read_holding_registers=response)
    with pytest.raises(ModbusOperationError) as exc_info:
        await modbus_read_registers(client, count=1, manage_connection=False)
    assert exc_info.value.exception_code == 2
    assert str(exc_info.value) == f"TEST: Received exception from device: {response}"


@pytest.mark.asyncio
async def test_write_registers_error_response_carries_exception_code() -> None:
    """The multi-register write forwards the exception code from the error response."""
    response = ExceptionResponse(0x10, exception_code=0x02)
    client = _stub_client(write_registers=response)
    with pytest.raises(ModbusOperationError) as exc_info:
        await modbus_write_registers(client, register=0, value=[1], manage_connection=False)
    assert exc_info.value.exception_code == 2
    assert str(exc_info.value) == f"TEST: Received exception from device: {response}"


@pytest.mark.asyncio
async def test_write_register_error_response_carries_exception_code() -> None:
    """The single-register write forwards the exception code from the error response."""
    response = ExceptionResponse(0x06, exception_code=0x02)
    client = _stub_client(write_register=response)
    with pytest.raises(ModbusOperationError) as exc_info:
        await modbus_write_register(client, register=0, value=1, manage_connection=False)
    assert exc_info.value.exception_code == 2
    assert str(exc_info.value) == f"TEST: Received exception from device: {response}"


@pytest.mark.asyncio
async def test_execute_modbus_exception_forwards_exception_code() -> None:
    """A pymodbus exception carrying ``exception_code`` forwards it to the library error."""
    client = _stub_client()
    client.execute.side_effect = _CodedModbusException("boom", 0x06)
    with pytest.raises(ModbusOperationError) as exc_info:
        await modbus_execute(client, ModbusPDU(), manage_connection=False)
    assert exc_info.value.exception_code == 6


@pytest.mark.asyncio
async def test_execute_modbus_exception_without_code_is_none() -> None:
    """A pymodbus exception without ``exception_code`` leaves the attribute unset."""
    client = _stub_client()
    client.execute.side_effect = ModbusException("boom")
    with pytest.raises(ModbusOperationError) as exc_info:
        await modbus_execute(client, ModbusPDU(), manage_connection=False)
    assert exc_info.value.exception_code is None
