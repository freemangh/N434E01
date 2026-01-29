#!/usr/bin/env python3
import argparse
import time
import sys
from pymodbus.client import ModbusSerialClient
from pymodbus.exceptions import ModbusException
from pymodbus.pdu import ExceptionResponse

def main():
    parser = argparse.ArgumentParser(description="Poll AHT20 sensor data from N434E01 Modbus RTU module.")
    parser.add_argument("--port", default="/dev/ttyUSB0", help="Serial port (default: /dev/ttyUSB0)")
    parser.add_argument("--baud", type=int, default=9600, help="Baud rate (default: 9600)")
    parser.add_argument("--parity", default="N", choices=["N", "E", "O"], help="Parity (default: N)")
    parser.add_argument("--bytesize", type=int, default=8, help="Byte size (default: 8)")
    parser.add_argument("--stopbits", type=int, default=1, help="Stop bits (default: 1)")
    parser.add_argument("--unit-id", type=int, default=1, help="Modbus Unit ID (default: 1)")
    parser.add_argument("--id", type=int, help="Alias for --unit-id")

    parser.add_argument("--interval", type=int, default=1, help="Polling interval in seconds (default: 1)")
    parser.add_argument("--check-id", action="store_true", help="Check the current device ID (requires only one device on bus)")
    parser.add_argument("--set-id", type=int, nargs=2, metavar=('CURRENT_ID', 'NEW_ID'), help="Set a new device ID. Usage: --set-id <current_id> <new_id>")
    
    args = parser.parse_args()

    # Handle alias
    target_unit_id = args.id if args.id is not None else args.unit_id

    print(f"Connecting to {args.port} at {args.baud} baud...")
    
    client = ModbusSerialClient(
        port=args.port,
        baudrate=args.baud,
        parity=args.parity,
        stopbits=args.stopbits,
        bytesize=args.bytesize,
        timeout=1
    )

    if not client.connect():
        print(f"Failed to connect to {args.port}")
        sys.exit(1)

    try:
        if args.check_id:
            print("Checking device ID (Broadcast)...")
            # Use broadcast address 0xFF to read register 0x00FD
            # The manual states the device will reply to this broadcast read with its ID.
            rr = client.read_holding_registers(address=0x00FD, count=1, slave=0xFF)
            if rr.isError():
                print(f"Error reading ID: {rr}")
            elif isinstance(rr, ExceptionResponse):
                print(f"Modbus Exception: {rr}")
            else:
                print(f"Current Device ID: {rr.registers[0]}")
            return

        if args.set_id is not None:
            current_id, new_id = args.set_id
            if not (1 <= new_id <= 247):
                print("Error: ID must be between 1 and 247.")
                sys.exit(1)
            
            print(f"Setting device ID from {current_id} to {new_id}...")
            # We use the current_id to set the new ID.
            rr = client.write_register(address=0x00FD, value=new_id, slave=current_id)
            if rr.isError():
                print(f"Error setting ID: {rr}")
            elif isinstance(rr, ExceptionResponse):
                print(f"Modbus Exception: {rr}")
            else:
                print(f"Successfully set Device ID to {new_id}. Please power cycle the device.")
            return

        print(f"Connected. Polling data from ID {target_unit_id} (Press Ctrl+C to stop)...")
        
        while True:
            # Read 2 input registers starting at address 0
            # Register 0: Temperature (0.1 deg C)
            # Register 1: Humidity (0.1 %RH)
            rr = client.read_input_registers(address=0, count=2, slave=target_unit_id)

            if rr.isError():
                print(f"Error reading registers: {rr}")
            elif isinstance(rr, ExceptionResponse):
                print(f"Modbus Exception: {rr}")
            else:
                # The manual says values are signed, but for humidity it's likely unsigned. 
                # Temperature is signed int16.
                # However, pymodbus registers are usually returned as unsigned 16-bit integers.
                # We need to handle sign for temperature manually if it's below 0.
                
                raw_temp = rr.registers[0]
                raw_hum = rr.registers[1]
                
                # Convert signed 16-bit int for temperature
                if raw_temp >= 0x8000:
                    temp_c = -((0xFFFF - raw_temp) + 1) / 10.0
                else:
                    temp_c = raw_temp / 10.0
                    
                hum_rh = raw_hum / 10.0
                
                print(f"[ID: {target_unit_id}] Temp: {temp_c:.1f}°C, Humidity: {hum_rh:.1f}%")

            time.sleep(args.interval)
            
    except KeyboardInterrupt:
        print("\nStopping...")
    except Exception as e:
        print(f"\nAn error occurred: {e}")
    finally:
        client.close()

if __name__ == "__main__":
    main()
