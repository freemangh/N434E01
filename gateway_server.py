#!/usr/bin/env python3
import socket
import argparse
import time
import struct
import sys
import binascii

# CRC16-MODBUS Calculation
def crc16(data: bytes) -> bytes:
    crc = 0xFFFF
    for pos in data:
        crc ^= pos
        for _ in range(8):
            if (crc & 1) != 0:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return struct.pack('<H', crc)

def build_scan_command_rtu(unit_id):
    # 04: Read Input Registers, 00 00: Start Addr, 00 02: Count
    pdu = struct.pack('>BHH', 4, 0, 2)
    frame = struct.pack('B', unit_id) + pdu
    crc = crc16(frame)
    return frame + crc

def build_scan_command_tcp(unit_id, transaction_id):
    # Header: Transaction ID (2), Protocol (2, 0=Modbus), Length (2), Unit ID (1)
    # PDU: Func(1), Start(2), Count(2)
    pdu = struct.pack('>BHH', 4, 0, 2)
    header = struct.pack('>HHHB', transaction_id, 0, len(pdu) + 1, unit_id)
    return header + pdu

def main():
    parser = argparse.ArgumentParser(description="TCP Server for EBYTE DTU to poll AHT20.")
    parser.add_argument("--port", type=int, default=5555, help="Listen port (default: 5555)")
    parser.add_argument("--host", default="0.0.0.0", help="Listen host (default: 0.0.0.0)")
    parser.add_argument("--protocol", choices=["rtu", "tcp"], default="tcp", help="Modbus framing (default: tcp)")
    parser.add_argument("--unit-id", type=int, default=1, help="Target Unit ID (default: 1)")
    parser.add_argument("--interval", type=int, default=30, help="Polling interval seconds (default: 5)")
    parser.add_argument("--reg-timeout", type=float, default=10.0, help="Registration packet timeout seconds (default: 10.0)")
    args = parser.parse_args()

    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    
    try:
        server_socket.bind((args.host, args.port))
        server_socket.listen(1)
        print(f"Listening on {args.host}:{args.port} [{args.protocol.upper()}]...")
    except Exception as e:
        print(f"Failed to bind: {e}")
        return

    while True:
        print("Waiting for connection...")
        conn, addr = server_socket.accept()
        print(f"Connected by {addr}")
        
        # Set a timeout for socket operations
        conn.settimeout(args.reg_timeout)
        
        # Determine framing parameters
        is_rtu = (args.protocol == "rtu")
        transaction_id = 0

        try:
            # 1. Wait for Registration Packet (IMEI)
            print(f"Waiting for DTU Registration Packet (IMEI) for {args.reg_timeout}s...")
            try:
                reg_data = conn.recv(1024)
                if not reg_data:
                    print("Connection closed by peer during registration.")
                    conn.close()
                    continue
                
                # specific logic to extract IMEI
                # Assuming standard IMEI is 15 digits ASCII
                try:
                    imei_str = reg_data.decode('utf-8').strip()
                    # Filter for printable chars just in case
                    if imei_str.isprintable() and len(imei_str) >= 15:
                         print(f"Gateway IMEI: {imei_str}")
                    else:
                         print(f"Received Registration Data (Hex): {reg_data.hex().upper()}")
                except UnicodeDecodeError:
                    print(f"Received Registration Data (Hex): {reg_data.hex().upper()}")
                    
            except socket.timeout:
                print("Timeout waiting for registration packet. Proceeding anyway (or DTU is silent)...")
            
            # Reset timeout for polling responses
            conn.settimeout(5.0)

            while True:
                # 2. Flush Input Buffer (Clear Heartbeats)
                # If the interval is long, the DTU might have sent a Heartbeat (IMEI) while we slept.
                # We need to discard it before sending our request.
                try:
                    conn.settimeout(0.1) # Short timeout to check for data
                    while True:
                        dump = conn.recv(4096)
                        if not dump: break
                        
                        dump_msg = f"{dump.hex().upper()}"
                        try:
                            # Try to see if it's a clean ASCII string (like IMEI)
                            dump_ascii = dump.decode('utf-8').strip()
                            if dump_ascii.isprintable() and len(dump_ascii) > 0:
                                dump_msg += f" (ASCII: {dump_ascii})"
                        except:
                            pass
                            
                        print(f"Flushed stale data (Heartbeat?): {dump_msg}")
                except socket.timeout:
                    pass # Buffer empty
                except OSError:
                    pass 

                # Restore timeout
                conn.settimeout(5.0)

                # Build Request
                if is_rtu:
                    req_frame = build_scan_command_rtu(args.unit_id)
                else:
                    req_frame = build_scan_command_tcp(args.unit_id, transaction_id)
                    current_transaction_id = transaction_id
                    transaction_id = (transaction_id + 1) % 65535

                print(f"Sending: {req_frame.hex().upper()}")
                conn.sendall(req_frame)

                # Read Response
                expected_len = 9 if is_rtu else 13
                
                resp_data = b""
                try:
                    while len(resp_data) < expected_len:
                        chunk = conn.recv(expected_len - len(resp_data))
                        if not chunk:
                            raise ConnectionError("Connection closed by peer")
                        resp_data += chunk
                except socket.timeout:
                    print("Timeout waiting for response. Retrying...")
                    time.sleep(1)
                    continue
                
                print(f"Received: {resp_data.hex().upper()}")

                # Parse Data
                if is_rtu:
                    # Validate CRC
                    payload = resp_data[:-2]
                    recv_crc = resp_data[-2:]
                    calc_crc = crc16(payload)
                    if recv_crc != calc_crc:
                        print(f"CRC Error: Expected {calc_crc.hex()}, Got {recv_crc.hex()}")
                        time.sleep(args.interval)
                        continue
                        
                    data_bytes = resp_data[3:7] # Skip ID, Func, ByteCount
                else:
                    # Validate TCP Header
                    # Header: [TransH, TransL, ProtoH, ProtoL, LenH, LenL, UnitID]
                    if len(resp_data) >= 7:
                        recv_tid = struct.unpack('>H', resp_data[0:2])[0]
                        recv_proto = struct.unpack('>H', resp_data[2:4])[0]
                        
                        if recv_tid != current_transaction_id:
                            print(f"Transaction ID Mismatch: Expected {current_transaction_id}, Got {recv_tid}")
                            # Could be a heatbeat we missed flushing?
                            time.sleep(1)
                            continue
                            
                        if recv_proto != 0:
                            print(f"Protocol Error: Expected 0, Got {recv_proto}")
                            continue

                    data_bytes = resp_data[9:13] # Skip Header(7), Func(1), ByteCount(1)

                if len(data_bytes) == 4:
                    raw_temp = struct.unpack('>h', data_bytes[0:2])[0] # Signed 16-bit
                    raw_hum = struct.unpack('>H', data_bytes[2:4])[0]  # Unsigned 16-bit
                    
                    temp_c = raw_temp / 10.0
                    hum = raw_hum / 10.0
                    
                    print(f"[{time.strftime('%H:%M:%S')}] ID: {args.unit_id} Temp: {temp_c:.1f}°C, Humidity: {hum:.1f}%")
                else:
                    print("Error: responses data length incorrect.")

                time.sleep(args.interval)

        except socket.timeout:
            print("Socket timed out. DTU might be silent or disconnected.")
        except ConnectionError as e:
            print(f"Connection lost: {e}")
        except Exception as e:
            print(f"Error handling connection: {e}")
        finally:
            conn.close()
            print("Connection closed. Waiting for new connection...")
            # Prevent rapid loops
            time.sleep(1)

if __name__ == "__main__":
    main()
