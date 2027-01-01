#!/usr/bin/env python3
"""Sonde UDP de test : joue le rôle du simulateur pendant quelques secondes.

- Écoute sur le port 5001 (tensions envoyées par le firmware)
- Envoie des trames capteurs sur 127.0.0.1:5000 (redirectées par QEMU hostfwd
  vers le port 5000 de l'ESP32)
- Affiche les tensions reçues
"""
import socket
import struct
import sys
import time

sys.path.insert(0, "shared")
from protocol import SensorFrame, VoltageFrame  # noqa: E402

SIM_PORT = 5001
ESP_ADDR = ("127.0.0.1", 5000)

rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
rx.bind(("0.0.0.0", SIM_PORT))
rx.settimeout(0.5)

tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

print(f"[SONDE] Écoute sur :{SIM_PORT}, envoi capteurs vers {ESP_ADDR}", flush=True)
received = 0
sent = 0
t0 = time.time()
theta = 0.0
while time.time() - t0 < 8.0:
    # Envoyer une trame capteur (ia, ib, ic, theta_m) — moteur qui tourne
    theta += 0.05
    frame = SensorFrame(ia=0.5, ib=-0.25, ic=-0.25, theta_m=theta)
    tx.sendto(frame.pack(), ESP_ADDR)
    sent += 1

    # Écouter les tensions (borné : le firmware émet en continu à 100 Hz)
    for _ in range(20):
        try:
            data, addr = rx.recvfrom(64)
            v = VoltageFrame.unpack(data)
            received += 1
            if received <= 5 or received % 50 == 0:
                print(f"[SONDE] Tension reçue de {addr}: va={v.va:.2f} vb={v.vb:.2f} vc={v.vc:.2f}", flush=True)
        except socket.timeout:
            break
    time.sleep(0.01)

print(f"[SONDE] Terminé : {sent} trames capteurs envoyées, {received} trames tensions reçues", flush=True)
sys.exit(0 if received > 0 else 1)
