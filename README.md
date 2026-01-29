# N434E01 AHT20 Sensor & EBYTE DTU Gateway

This repository contains scripts to poll the **N434E01 (AHT20)** Temperature & Humidity sensor via Modbus RTU, and to interface with it remotely using an **EBYTE E840 DTU (EC05-485)** cellular gateway.

## Hardware Setup
1.  **Sensor**: N434E01 (Modbus RTU over RS485).
    *   Default Address: 1 (configurable)
    *   Baud: 9600-8-N-1 (default)
2.  **Gateway**: EBYTE E840 DTU / EC05-485.
    *   **Mode**: TCP Client (TCPC).
    *   **Modbus**: "Modbus TCP to RTU" enabled.
    *   **Heartbeat**: Enabled (Identity/IMEI), sent when idle.

## Scripts

### 1. `poll_aht20.py`
Directly polls the sensor connected to a local serial port (e.g., USB-RS485 adapter).

**Usage:**
```bash
# Poll default /dev/ttyUSB0
python3 poll_aht20.py

# Poll specific ID
python3 poll_aht20.py --id 2

# Check/Set Device ID
python3 poll_aht20.py --check-id
python3 poll_aht20.py --set-id <current_id> <new_id>
```

### 2. `gateway_server.py`
Acts as a **TCP Server** to receive connections from the EBYTE DTU. It polls the sensor through the established cellular TCP connection.

**Features:**
*   **Persist Connection**: Keeps the TCP socket open for continuous polling.
*   **Heartbeat Handling**: Automatically flushes stale Heartbeat/IMEI packets sent by the DTU during idle periods to prevent data corruption.
*   **Protocol**: Uses Modbus TCP framing (MBAP) which the DTU converts to Modbus RTU for the sensor.
*   **Validation**: Verifies Transaction IDs to ensure response matching.

**Usage:**
```bash
# Listen on port 5555 (default)
python3 gateway_server.py

# Custom port and poll interval (e.g., every 60 seconds)
python3 gateway_server.py --port 8888 --interval 60

# Adjust Registration Timeout (wait for initial IMEI)
python3 gateway_server.py --reg-timeout 15
```

## Technical Findings & Logic

### Sensor Register Map (N434E01)
*   **Temperature**: Input Register 0 (0x0000). Unit: 0.1°C (Signed).
*   **Humidity**: Input Register 1 (0x0001). Unit: 0.1% (Unsigned).
*   **Modbus Function**: 04 (Read Input Registers).

### EBYTE DTU Behavior
1.  **Modbus TCP Mode**: When "Modbus TCP to RTU" is enabled in the DTU, the server must talk **Modbus TCP** (HEAD+PDU). The DTU strips the header and sends raw RTU to the sensor.
2.  **Registration Packet**: Upon connection, the DTU sends its IMEI (ASCII). `gateway_server.py` waits 10s (default) to consume this.
3.  **Heartbeat/Idle Data**: When the connection is idle (e.g., polling interval > 30s), the DTU sends a Heartbeat packet (IMEI) to keep the NAT mapping alive.
    *   *Issue*: If the script blindly reads the socket, it might read this ASCII IMEI as a Modbus response, leading to data corruption.
    *   *Solution*: `gateway_server.py` flushes the input buffer immediately before sending a new command. It also validates the returned Transaction ID.
