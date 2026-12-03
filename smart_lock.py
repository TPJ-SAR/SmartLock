"""
smart_lock.py - A basic smart lock: tap a card on the RC522 reader, and the lock opens if the card is authorized.

What it does:
  - Reads each card tapped on the reader (rc522.py) and checks its UID in Supabase (check_card in
    supabase/schema.sql). Supabase also logs the tap, so the web page (web/index.html) shows it live.
  - If SUPABASE_URL is empty or Supabase can't be reached, the UID is checked against AUTHORIZED_CARDS instead.
  - Opening means switching LOCK_GPIO on for UNLOCK_SECONDS (wire a relay module, an electric strike or simply an
    LED to it), then switching it off again.
  - Every event goes through report_event(). For now it only prints.

RC522 wiring (3.3 V only): SDA -> GPIO8, SCK -> GPIO11, MOSI -> GPIO10, MISO -> GPIO9, RST -> GPIO25, IRQ unused.
Enable SPI first: sudo raspi-config -> Interface Options -> SPI -> Yes, then reboot.

Files: rc522.py (RFID reader driver) must be in the same folder.
Run:   python3 smart_lock.py        (Ctrl+C to stop)
"""

import json
import time
import urllib.error
import urllib.request

from gpiozero import DigitalOutputDevice

from rc522 import RC522


# ---------------- Settings ----------------
# Supabase: Project Settings -> API. Leave SUPABASE_URL empty to use only AUTHORIZED_CARDS
SUPABASE_URL = ""       # e.g. "https://abcd1234.supabase.co"
SUPABASE_KEY = ""       # anon / publishable key (it can only call check_card, not read the card list)

AUTHORIZED_CARDS = {
    # Offline backup list, used when Supabase isn't set up or can't be reached
    # UID (as printed by rc522.py)  : who it belongs to
    "AC6E3234": "Card in Supabase",
}

LOCK_GPIO = 17          # Pi pin 11. HIGH = unlocked. Use a relay module or transistor for a real lock, never the pin directly
UNLOCK_SECONDS = 5      # How long the lock stays open
CARD_GONE_POLLS = 3     # A card counts as removed after this many empty reads in a row (see read_uid in rc522.py)
LOOP_DELAY = 0.05       # 50 ms between checks: fast enough to feel instant, light on the CPU


def check_card_online(uid):
    """Ask Supabase whether this UID may open the lock (and log the tap).
    Returns True or False, or None if Supabase isn't set up or didn't answer."""
    if not SUPABASE_URL:
        return None
    headers = {"apikey": SUPABASE_KEY, "Content-Type": "application/json"}
    if not SUPABASE_KEY.startswith("sb_"):
        headers["Authorization"] = f"Bearer {SUPABASE_KEY}"  # Older anon keys (JWTs) also go here
    request = urllib.request.Request(
        f"{SUPABASE_URL.rstrip('/')}/rest/v1/rpc/check_card",
        data=json.dumps({"p_uid": uid}).encode(),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return json.load(response) is True   # The function returns a plain true or false
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        report_event("SUPABASE_ERROR", str(error))
        return None


def report_event(kind, detail=""):
    """Record one event. Replace or extend this to send events somewhere else."""
    stamp = time.strftime("%H:%M:%S")
    print(f"[{stamp}] {kind} {detail}".rstrip())


class SmartLock:
    def __init__(self):
        self.reader = RC522()
        self.lock = DigitalOutputDevice(LOCK_GPIO, initial_value=False)  # Start locked

        self.card_present = None     # UID of the card on the reader right now, so one tap counts once
        self.card_misses = 0

    # ---------- Lock output ----------

    def unlock(self, reason):
        report_event("UNLOCKED", reason)
        self.lock.on()
        time.sleep(UNLOCK_SECONDS)   # Simple version: the reader is not checked while the door is open
        self.lock.off()
        report_event("LOCKED")

    # ---------- RFID ----------

    def check_card(self):
        uid = self.reader.read_uid()
        if uid is None:
            # A card left on the reader doesn't answer every time, so wait for several misses before
            # deciding it's gone. Only then can the same card trigger the lock again
            self.card_misses += 1
            if self.card_misses >= CARD_GONE_POLLS:
                self.card_present = None
            return

        self.card_misses = 0
        if uid == self.card_present:
            return                   # Same card still on the reader: already handled
        self.card_present = uid

        allowed = check_card_online(uid)
        source = "Supabase"
        if allowed is None:          # Not set up or offline: fall back to the local list
            allowed = uid in AUTHORIZED_CARDS
            source = "local list"

        if allowed:
            self.unlock(f"card {uid} ({source})")
        else:
            report_event("CARD_REFUSED", f"{uid} ({source})")

    # ---------- Main loop ----------

    def run(self):
        report_event("READY", self.reader.info)
        while True:
            self.check_card()
            time.sleep(LOOP_DELAY)

    def close(self):
        self.lock.off()              # Leave the door locked when the program stops
        self.lock.close()
        self.reader.close()


if __name__ == "__main__":
    smart_lock = SmartLock()
    try:
        smart_lock.run()
    except KeyboardInterrupt:
        pass
    finally:
        smart_lock.close()
