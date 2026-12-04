"""
Modbus basic utility functions.

This module provides essential utility functions for working with the Modbus protocol, specifically
for serial communication. It includes routines for setting up connections, reading and writing
register values, and handling exceptions gracefully. These functions leverage the `pymodbus`
library and aim to simplify interactions with Modbus-compatible devices.

Dependencies:
    - pymodbus: A popular Python library for implementing Modbus clients and servers.

Functions:
    - modbus_connection_config(con_params: SerialConnectionMinimalConfigModel) -> dict:
        Prepares a dictionary of parameters for establishing a Modbus connection over
        a serial interface.
    - modbus_connection(client: AsyncModbusSerialClient):
        Asynchronous context manager that connects once and keeps the connection open
        for the duration of the block, closing it on exit.
    - modbus_read_registers(con_params: ..., start_register: int = 0, ...)
        -> list[int] | None: Reads payload from Modbus holding or input registers.
    - modbus_read_input_registers(con_params: ..., start_register: int = 0, ...)
        -> list[int] | None: Reads payload specifically from Modbus input registers.
    - modbus_read_holding_registers(con_params: ..., start_register: int = 0, ...)
        -> list[int] | None: Reads payload specifically from Modbus holding registers.
    - modbus_write_registers(con_params: ..., register: int, value: list[int], ...)
        -> list[int] | None: Writes payload to Modbus registers.

These functions facilitate robust and efficient Modbus communication, ensuring proper error
handling and adherence to Modbus specifications.

This module simplifies working with Modbus by abstracting low-level details, allowing developers to
focus on higher-level tasks such as retrieving or updating device states.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from pymodbus import FramerType, ModbusException
from pymodbus.client import AsyncModbusSerialClient
from pymodbus.framer import FRAMER_NAME_TO_CLASS, FramerBase
from pymodbus.pdu import DecodePDU, ModbusPDU
from pymodbus.transaction import TransactionManager

from ..config import SerialConnectionMinimalConfigModel
from ..config.defaults import DEFAULT_FRAMER, DEFAULT_TIMEOUT
from .exceptions import ModbusOperationError


def modbus_connection_config(con_params: SerialConnectionMinimalConfigModel) -> dict:
    """
    Prepare dict for Modbus connection over serial interface.

    This function generates a dictionary containing the necessary parameters for connecting
    to a Modbus device via a serial interface. It validates the input configuration and fills in
    default values for missing fields.

    Args:
        con_params (SerialConnectionMinimalConfigModel): Configuration object specifying serial
            connection settings such as baud rate, parity, etc.

    Returns:
        dict: Dictionary of validated and completed connection parameters.

    Raises:
        TypeError: If the input parameter is not of the expected type.

    Notes:
        - Missing timeout and framer settings are filled with defaults.
        - Supported framer types include ASCII and RTU, mapped to corresponding `FramerType` enums.
    """
    keys: tuple[str, ...] = (
        "port",
        "baudrate",
        "bytesize",
        "stopbits",
        "parity",
        "timeout",
        "framer",
    )
    if not isinstance(con_params, SerialConnectionMinimalConfigModel):
        raise TypeError("Invalid type for Modbus client config.")
    params_dict = con_params.to_dict()
    if "timeout" not in params_dict:
        params_dict["timeout"] = DEFAULT_TIMEOUT
    if "framer" not in params_dict:
        params_dict["framer"] = DEFAULT_FRAMER
    if params_dict["framer"] == "RTU":
        params_dict["framer"] = FramerType.RTU
    elif params_dict["framer"] == "ASCII":
        params_dict["framer"] = FramerType.ASCII
    else:
        ## Fallback framer
        params_dict["framer"] = FramerType.ASCII
    return {k: params_dict[k] for k in keys}


def modbus_get_client(
    con_params: SerialConnectionMinimalConfigModel,
    custom_framer: type[FramerBase] | None = None,
    custom_decoder: type[DecodePDU] | None = None,
    custom_response: list[type[ModbusPDU]] | None = None,
    label: str | None = None,
    retries: int = 3,
) -> AsyncModbusSerialClient:
    """
    Creates and configures an asynchronous Modbus serial client with optional customizations.

    This function initializes an `AsyncModbusSerialClient` instance using the provided connection
    parameters. It allows for customization of the framer, decoder, and response handling.
    If no custom components are provided, default implementations are used.

    Args:
        con_params (SerialConnectionMinimalConfigModel):
            A model containing the minimal configuration parameters required for establishing
            a serial connection.
        custom_framer (type[FramerBase] | None):
            An optional custom framer class to be used for framing Modbus messages.
            If not provided, a default framer is selected based on the `framer` parameter
            in `con_params`.
        custom_decoder (type[DecodePDU] | None):
            An optional custom decoder class to be used for decoding Modbus Protocol
            Data Units (PDUs). If not provided, the default `DecodePDU` is used.
        custom_response (list[type[ModbusPDU]] | None):
            An optional list of custom Modbus PDU response types to be registered with the client.
            These are used to handle specific types of Modbus responses.
        label (str | None):
            An optional label for the client. If not provided, the default label "RS485" is used.
        retries (int, optional):
            The number of retries the transaction manager performs before giving up.
            Defaults to 3.

    Returns:
        AsyncModbusSerialClient:
            A fully configured asynchronous Modbus serial client instance, ready for communication.
    """
    modbus_params = modbus_connection_config(con_params)
    if label is None:
        label = "RS485"
    client = AsyncModbusSerialClient(name=label, **modbus_params)
    if custom_decoder:
        decoder = custom_decoder(False)
    else:
        decoder = DecodePDU(False)
    if custom_framer:
        framer_instance = custom_framer(decoder)
    else:
        framer_instance = (FRAMER_NAME_TO_CLASS[modbus_params["framer"]])(DecodePDU(False))
    client.ctx = TransactionManager(
        client.comm_params,
        framer_instance,
        retries=retries,
        is_server=False,
        trace_packet=None,
        trace_pdu=None,
        trace_connect=None,
    )
    if custom_response:
        for custom_response_item in custom_response:
            client.register(custom_response_item)
    return client


@asynccontextmanager
async def modbus_connection(
    client: AsyncModbusSerialClient,
) -> AsyncIterator[AsyncModbusSerialClient]:
    """
    Connect once and keep the connection open for the duration of the block.

    Args:
        client (AsyncModbusSerialClient):
            The asynchronous Modbus serial client to connect and hold open.

    Yields:
        AsyncModbusSerialClient: The same connected client.

    Notes:
        - The connection is closed when the block exits, even on error.
        - Pair with ``manage_connection=False`` on the modbus wrappers so they
          do not connect/close per operation.
    """
    await client.connect()
    try:
        yield client
    finally:
        client.close()


async def modbus_execute(
    client: AsyncModbusSerialClient,
    request: ModbusPDU,
    no_response_expected: bool = False,
    logger: logging.Logger | None = None,
    raise_on_error: bool = True,
    manage_connection: bool = True,
) -> ModbusPDU | None:
    """
    Executes a Modbus request asynchronously using the provided client and handles the response.

    This function connects to the Modbus device, sends the request, and processes the response.
    It handles Modbus exceptions and logs errors if a logger is provided. The connection is always
    closed after execution, regardless of success or failure.

    Args:
        client (AsyncModbusSerialClient):
            The asynchronous Modbus serial client used to communicate with the Modbus device.
        request (ModbusPDU):
            The Modbus Protocol Data Unit (PDU) representing the request to be sent to the device.
        no_response_expected (bool, optional):
            If True, indicates that no response is expected from the device. Defaults to False.
        logger (logging.Logger | None, optional):
            An optional logger instance for logging errors and exceptions. If not provided,
            no logging is performed.
        raise_on_error (bool, optional):
            If True, raises `ModbusOperationError` on failure instead of returning None.
            Defaults to True. Pass False to restore the legacy `None`-returning behavior.
        manage_connection (bool, optional):
            If True, connects before executing and closes after. Defaults to True. Pass False
            when the client is managed by a surrounding ``modbus_connection`` context.

    Returns:
        ModbusPDU | None:
            The response from the Modbus device as a Modbus PDU. Returns None if an error occurs,
            no response is expected, or if the client fails to connect.

    Raises:
        ModbusException:
            If an error occurs during the execution of the Modbus request.
        ModbusOperationError:
            If `raise_on_error` is True and the request fails to connect, execute, or the device
            returns an error response.

    Notes:
        - The function ensures that the client connection is closed after execution, even if an
          error occurs.
        - If `no_response_expected` is True, the function will not wait for or process a response
          from the device.
        - Errors and exceptions are logged if a logger is provided.
    """
    if manage_connection:
        await client.connect()
    if not client.connected:
        if no_response_expected:
            return None
        if raise_on_error:
            raise ModbusOperationError(
                f"{client.comm_params.comm_name}: Failed to connect to Modbus device"
            )
        return None
    try:
        response = await client.execute(no_response_expected, request)
    except ModbusException as e:
        if not no_response_expected:
            if logger:
                logger.error(
                    "%s: Modbus Exception on request execute %s",
                    client.comm_params.comm_name,
                    e,
                )
            if raise_on_error:
                raise ModbusOperationError(
                    f"{client.comm_params.comm_name}: Modbus exception on request execute: {e}",
                    getattr(e, "exception_code", None),
                ) from e
        return None
    finally:
        if manage_connection:
            client.close()
    if no_response_expected:
        return None
    if response.isError():
        if logger:
            logger.error(
                "%s: Received exception from device (%s)",
                client.comm_params.comm_name,
                response,
            )
        if raise_on_error:
            raise ModbusOperationError(
                f"{client.comm_params.comm_name}: Received exception from device: {response}",
                response.exception_code,
            )
        return None
    return response


async def modbus_read_registers(
    client: AsyncModbusSerialClient,
    start_register: int = 0,
    count: int = 1,
    device_id: int = 1,
    holding: bool = True,
    max_count: int = 0,
    logger: logging.Logger | None = None,
    raise_on_error: bool = True,
    manage_connection: bool = True,
) -> list[int] | None:
    """
    Reads a sequence of Modbus registers asynchronously using the provided client.

    This function connects to the Modbus device, reads either holding or input registers starting
    from the specified address, and returns the register values. It handles Modbus exceptions and
    logs errors if a logger is provided. The connection is always closed after execution,
    regardless of success or failure.

    Args:
        client (AsyncModbusSerialClient):
            The asynchronous Modbus serial client used to communicate with the Modbus device.
        start_register (int, optional):
            The starting address of the register(s) to read. Defaults to 0.
        count (int, optional):
            The number of registers to read. Defaults to 1.
        device_id (int, optional):
            The device_id ID of the Modbus device. Defaults to 1.
        holding (bool, optional):
            If True, reads holding registers. If False, reads input registers. Defaults to True.
        max_count (int, optional):If greater than zero it determines max chunk size, in which
            registers will be read. Defaults to zero (read all at once).
        logger (logging.Logger, optional):
            An optional logger instance for logging errors and exceptions. If not provided,
            no logging is performed.
        raise_on_error (bool, optional):
            If True, raises `ModbusOperationError` on failure instead of returning None.
            Defaults to True. Pass False to restore the legacy `None`-returning behavior.
        manage_connection (bool, optional):
            If True, connects before reading and closes after. Defaults to True. Pass False when
            the client is managed by a surrounding ``modbus_connection`` context.

    Returns:
        list[int] | None:
            A list of register values if the read operation is successful. Returns None if an
            error occurs, the client fails to connect, or the response does not contain valid
            register payload.

    Raises:
        ModbusException:
            If an error occurs during the execution of the Modbus read operation.
        ModbusOperationError:
            If `raise_on_error` is True and the read fails to connect, raises a Modbus exception,
            receives an error response, or returns no register payload.

    Notes:
        - The function ensures that the client connection is closed after execution, even if an
          error occurs.
        - Errors and exceptions are logged if a logger is provided.
        - The function distinguishes between holding and input registers based on the `holding`
          argument.
    """
    if manage_connection:
        await client.connect()
    if not client.connected:
        if raise_on_error:
            raise ModbusOperationError(
                f"{client.comm_params.comm_name}: Failed to connect to Modbus device"
            )
        return None
    try:
        responses: list[ModbusPDU] = []
        current_start: int = start_register
        registers_read: int = 0
        while registers_read < count:
            if max_count < 1:
                chunk_size = count
            else:
                chunk_size = min(max_count, count - registers_read)
            if holding:
                response = await client.read_holding_registers(
                    current_start, count=chunk_size, device_id=device_id
                )
            else:
                response = await client.read_input_registers(
                    current_start, count=chunk_size, device_id=device_id
                )
            responses.append(response)
            registers_read += chunk_size
            current_start += chunk_size
    except ModbusException as e:
        if logger:
            logger.error(
                "%s: Modbus Exception on read input registers %s",
                client.comm_params.comm_name,
                e,
            )
        if raise_on_error:
            raise ModbusOperationError(
                f"{client.comm_params.comm_name}: Modbus exception on read registers: {e}",
                getattr(e, "exception_code", None),
            ) from e
        return None
    finally:
        if manage_connection:
            client.close()
    registers: list[int] = []
    for response in responses:
        if response.isError():
            if logger:
                logger.error(
                    "%s: Received exception from device (%s)",
                    client.comm_params.comm_name,
                    response,
                )
            if raise_on_error:
                raise ModbusOperationError(
                    f"{client.comm_params.comm_name}: Received exception from device: {response}",
                    response.exception_code,
                )
            return None
        if hasattr(response, "registers"):
            registers += response.registers
    if registers:
        return registers
    if raise_on_error:
        raise ModbusOperationError(f"{client.comm_params.comm_name}: No registers returned")
    return None


async def modbus_read_input_registers(
    client: AsyncModbusSerialClient,
    start_register: int = 0,
    count: int = 1,
    device_id: int = 1,
    max_count: int = 0,
    logger: logging.Logger | None = None,
    raise_on_error: bool = True,
    manage_connection: bool = True,
) -> list[int] | None:
    """
    Reads a sequence of Modbus input registers asynchronously using the provided client.

    This function is a convenience wrapper around `modbus_read_registers` specifically for reading
    input registers. It logs the operation if a logger is provided and delegates the actual reading
    to `modbus_read_registers`.

    Args:
        client (AsyncModbusSerialClient):
            The asynchronous Modbus serial client used to communicate with the Modbus device.
        start_register (int, optional):
            The starting address of the input register(s) to read. Defaults to 0.
        count (int, optional):
            The number of input registers to read. Defaults to 1.
        device_id (int, optional):
            The device_id ID of the Modbus device. Defaults to 1.
        max_count (int, optional):If greater than zero it determines max chunk size, in which
            registers will be read. Defaults to zero (read all at once).
        logger (logging.Logger, optional):
            An optional logger instance for logging debug information and errors. If not provided,
            no logging is performed.
        raise_on_error (bool, optional):
            If True, raises `ModbusOperationError` on failure instead of returning None.
            Defaults to True. Pass False to restore the legacy `None`-returning behavior.
        manage_connection (bool, optional):
            If True, connects before reading and closes after. Defaults to True. Pass False when
            the client is managed by a surrounding ``modbus_connection`` context.

    Returns:
        list[int] | None:
            A list of input register values if the read operation is successful. Returns None if an
            error occurs, the client fails to connect, or the response does not contain valid
            register payload.

    Notes:
        - This function specifically reads input registers by setting `holding=False` in the
          underlying `modbus_read_registers` call.
        - Errors and exceptions are logged if a logger is provided.
        - The function ensures that the client connection is closed after execution, even if
          an error occurs.
    """
    if logger:
        logger.debug(
            "%s: Reading input registers, start: %i, count: %i",
            client.comm_params.comm_name,
            start_register,
            count,
        )
    return await modbus_read_registers(
        client,
        start_register,
        count,
        device_id,
        holding=False,
        max_count=max_count,
        logger=logger,
        raise_on_error=raise_on_error,
        manage_connection=manage_connection,
    )


async def modbus_read_holding_registers(
    client: AsyncModbusSerialClient,
    start_register: int = 0,
    count: int = 1,
    device_id: int = 1,
    max_count: int = 0,
    logger: logging.Logger | None = None,
    raise_on_error: bool = True,
    manage_connection: bool = True,
) -> list[int] | None:
    """
    Reads a sequence of Modbus holding registers asynchronously using the provided client.

    This function is a convenience wrapper around `modbus_read_registers` specifically for reading
    holding registers. It logs the operation if a logger is provided and delegates the actual
    reading to `modbus_read_registers`.

    Args:
        client (AsyncModbusSerialClient):
            The asynchronous Modbus serial client used to communicate with the Modbus device.
        start_register (int, optional):
            The starting address of the holding register(s) to read. Defaults to 0.
        count (int, optional):
            The number of holding registers to read. Defaults to 1.
        device_id (int, optional):
            The device_id ID of the Modbus device. Defaults to 1.
        max_count (int, optional):If greater than zero it determines max chunk size, in which
            registers will be read. Defaults to zero (read all at once).
        logger (logging.Logger, optional):
            An optional logger instance for logging debug information and errors. If not provided,
            no logging is performed.
        raise_on_error (bool, optional):
            If True, raises `ModbusOperationError` on failure instead of returning None.
            Defaults to True. Pass False to restore the legacy `None`-returning behavior.
        manage_connection (bool, optional):
            If True, connects before reading and closes after. Defaults to True. Pass False when
            the client is managed by a surrounding ``modbus_connection`` context.

    Returns:
        list[int] | None:
            A list of holding register values if the read operation is successful. Returns None if
            an error occurs, the client fails to connect, or the response does not contain valid
            register payload.

    Notes:
        - This function specifically reads holding registers by setting `holding=True` in the
          underlying `modbus_read_registers` call.
        - Errors and exceptions are logged if a logger is provided.
        - The function ensures that the client connection is closed after execution,
          even if an error occurs.
    """
    if logger:
        logger.debug(
            "%s: Reading holding registers, start: %i, count: %i",
            client.comm_params.comm_name,
            start_register,
            count,
        )
    return await modbus_read_registers(
        client,
        start_register,
        count,
        device_id,
        holding=True,
        max_count=max_count,
        logger=logger,
        raise_on_error=raise_on_error,
        manage_connection=manage_connection,
    )


async def modbus_write_registers(
    client: AsyncModbusSerialClient,
    register: int,
    value: list[int],
    device_id: int = 1,
    max_count: int = 0,
    logger: logging.Logger | None = None,
    no_response_expected: bool = False,
    raise_on_error: bool = True,
    manage_connection: bool = True,
) -> list[int] | None:
    """
    Writes a sequence of values to Modbus holding registers asynchronously using the provided
    client.

    This function connects to the Modbus device, writes the provided values to the specified
    holding registers, and handles the response. It logs the operation and any errors if a logger
    is provided. The connection is always closed after execution, regardless of success or failure.

    Args:
        client (AsyncModbusSerialClient):
            The asynchronous Modbus serial client used to communicate with the Modbus device.
        register (int):
            The starting address of the holding register(s) to write to.
        value (List[int]):
            A list of values to write to the holding registers.
        device_id (int, optional):
            The device_id ID of the Modbus device. Defaults to 1.
        max_count (int, optional):If greater than zero it determines max chunk size, in which
            registers will be written. Defaults to zero (write all at once).
        logger (logging.Logger, optional):
            An optional logger instance for logging debug information and errors. If not provided,
            no logging is performed.
        no_response_expected (bool):
            If True, do not wait for the device_id response. Defaults to False.
        raise_on_error (bool, optional):
            If True, raises `ModbusOperationError` on failure instead of returning None.
            Defaults to True. Pass False to restore the legacy `None`-returning behavior.
        manage_connection (bool, optional):
            If True, connects before writing and closes after. Defaults to True. Pass False when
            the client is managed by a surrounding ``modbus_connection`` context.

    Returns:
        list[int] | None:
            A list of written register values if the write operation is successful. Returns None if
            an error occurs, the client fails to connect, or `no_response_expected` is True.

    Raises:
        ModbusException:
            If an error occurs during the execution of the Modbus write operation.
        ModbusOperationError:
            If `raise_on_error` is True and the write fails (raises a Modbus exception or receives
            an error response). Not raised when `no_response_expected` is True.

    Notes:
        - The function ensures that the client connection is closed after execution, even if an
          error occurs.
        - Errors and exceptions are logged if a logger is provided.
        - A successful multi-register write (FC16) does not echo the written values in the response;
          in that case the values passed to `value` are returned.
    """
    if logger:
        logger.debug(
            "%s: Writing payload to registers %i-%i",
            client.comm_params.comm_name,
            register,
            register + len(value),
        )
    if manage_connection:
        await client.connect()
    try:
        responses: list[ModbusPDU] = []
        current_address = register
        registers_written: int = 0
        while registers_written < len(value):
            if max_count < 1:
                chunk_size = len(value)
            else:
                chunk_size = min(max_count, len(value) - registers_written)
            response = await client.write_registers(
                current_address,
                value[registers_written : registers_written + chunk_size],
                device_id=device_id,
                no_response_expected=no_response_expected,
            )
            registers_written += chunk_size
            current_address += chunk_size
            if not no_response_expected:
                responses.append(response)
    except ModbusException as e:
        if not no_response_expected:
            if logger:
                logger.error(
                    "%s: Modbus Exception on write register %s",
                    client.comm_params.comm_name,
                    e,
                )
            if raise_on_error:
                raise ModbusOperationError(
                    f"{client.comm_params.comm_name}: Modbus exception on write register: {e}",
                    getattr(e, "exception_code", None),
                ) from e
            return None
    finally:
        if manage_connection:
            client.close()
    registers: list[int] = []
    for response in responses:
        if response.isError():
            if not no_response_expected:
                if logger:
                    logger.error(
                        "%s: Received exception from device (%s)",
                        client.comm_params.comm_name,
                        response,
                    )
                if raise_on_error:
                    raise ModbusOperationError(
                        f"{client.comm_params.comm_name}: "
                        f"Received exception from device: {response}",
                        response.exception_code,
                    )
            return None
        if hasattr(response, "registers"):
            registers += response.registers
    if registers:
        return registers
    if no_response_expected:
        return None
    return value


async def modbus_write_register(
    client: AsyncModbusSerialClient,
    register: int,
    value: int,
    device_id: int = 1,
    logger: logging.Logger | None = None,
    no_response_expected: bool = False,
    raise_on_error: bool = True,
    manage_connection: bool = True,
) -> int | None:
    """
    Writes a value to Modbus holding register asynchronously using the provided
    client.

    This function connects to the Modbus device, writes the provided values to the specified
    holding registers, and handles the response. It logs the operation and any errors if a logger
    is provided. The connection is always closed after execution, regardless of success or failure.

    Args:
        client (AsyncModbusSerialClient):
            The asynchronous Modbus serial client used to communicate with the Modbus device.
        register (int):
            The address of the holding register to write to.
        value (int):
            A value to write to the holding register.
        device_id (int, optional):
            The device_id ID of the Modbus device. Defaults to 1.
        logger (logging.Logger, optional):
            An optional logger instance for logging debug information and errors. If not provided,
            no logging is performed.
        no_response_expected (bool):
            If True, do not wait for the device_id response. Defaults to False.
        raise_on_error (bool, optional):
            If True, raises `ModbusOperationError` on failure instead of returning None.
            Defaults to True. Pass False to restore the legacy `None`-returning behavior.
        manage_connection (bool, optional):
            If True, connects before writing and closes after. Defaults to True. Pass False when
            the client is managed by a surrounding ``modbus_connection`` context.

    Returns:
        int | None:
            A written register value if the write operation is successful. Returns None if
            an error occurs, the client fails to connect, or the response does not contain valid
            register payload.

    Raises:
        ModbusException:
            If an error occurs during the execution of the Modbus write operation.
        ModbusOperationError:
            If `raise_on_error` is True and the write fails (raises a Modbus exception, receives
            an error response, or returns no register echo). Not raised when
            `no_response_expected` is True.

    Notes:
        - The function ensures that the client connection is closed after execution, even if an
          error occurs.
        - Errors and exceptions are logged if a logger is provided.
        - The function writes to holding register and expects a response containing the written
          value.
    """
    if logger:
        logger.debug("%s: Writing payload to register %i", client.comm_params.comm_name, register)
    if manage_connection:
        await client.connect()
    try:
        response = await client.write_register(
            register,
            value,
            device_id=device_id,
            no_response_expected=no_response_expected,
        )
    except ModbusException as e:
        if manage_connection:
            client.close()
        if not no_response_expected:
            if logger:
                logger.error(
                    "%s: Modbus Exception on write register %s",
                    client.comm_params.comm_name,
                    e,
                )
            if raise_on_error:
                raise ModbusOperationError(
                    f"{client.comm_params.comm_name}: Modbus exception on write register: {e}",
                    getattr(e, "exception_code", None),
                ) from e
        return None
    if manage_connection:
        client.close()
    if no_response_expected:
        return None
    if response.isError():
        if logger:
            logger.error(
                "%s: Received exception from device (%s)",
                client.comm_params.comm_name,
                response,
            )
        if raise_on_error:
            raise ModbusOperationError(
                f"{client.comm_params.comm_name}: Received exception from device: {response}",
                response.exception_code,
            )
        return None
    if hasattr(response, "registers"):
        return response.registers[0]
    if raise_on_error:
        raise ModbusOperationError(f"{client.comm_params.comm_name}: No register written")
    return None
