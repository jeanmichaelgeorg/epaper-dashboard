# E-Paper Dashboard

A smart home dashboard running on a **Waveshare 7.3" ACeP 6-color e-paper display** (800x480) driven by an ESP32, with a Raspberry Pi rendering server.

The ESP32 is a thin client -- it fetches a pre-rendered framebuffer from the Pi every 30 minutes, writes it to the display, and goes back to deep sleep. The Pi collects data from multiple sources, renders a portrait-mode dashboard with Pillow, quantizes it to the 6-color palette using Floyd-Steinberg dithering, and serves the packed framebuffer over HTTP.

## What it shows

- **Weather** -- current temperature, wind, and a multi-day forecast chart (Open-Meteo + wetteronline.de)
- **Train departures** -- next 2 departures from Schondorf (RB67 to Geltendorf) and Turkenfeld (S4 to Munich), via DB IRIS-TTS API with realtime delays
- **Heating** -- oil tank level and predicted reorder date (from a local heating dashboard)
- **Robot vacuum** -- next scheduled cleaning (from a local Roborock API)
- **Ammersee** -- water temperature from GKD Bayern Stegen station
- **Sunrise/sunset** -- via astral
- **Presence-aware** -- skips display refresh when nobody is home (Home Assistant)

## Architecture

```
ESP32 + e-paper                    Raspberry Pi
+-----------------+     HTTP      +------------------+
| Fetch .bin      | <-----------> | Flask server     |
| Write to panel  |   192KB      | Pillow renderer  |
| Deep sleep 30m  |              | Data collectors  |
+-----------------+              +------------------+
                                       |
                            +----------+----------+
                            |          |          |
                        Open-Meteo  DB IRIS  Home Assistant
                        wetteronline Roborock  Heating API
                        GKD Bayern   astral
```

## Hardware

- **Display**: Waveshare 7.3" ACeP (6-color: black, white, red, yellow, blue, green)
- **Controller**: ESP32-DevKitC (HSPI)
- **Server**: Raspberry Pi (any model with network access)

### ESP32 pin mapping

| Signal | GPIO |
|--------|------|
| MOSI   | 14   |
| SCK    | 13   |
| CS     | 15   |
| DC     | 27   |
| RST    | 26   |
| BUSY   | 25   |

## Project structure

```
esp32/                      ESP32 PlatformIO firmware
  platformio.ini
  src/main.cpp

server/                     Raspberry Pi Flask application
  server.py                 Flask app, caching, prewarm logic
  renderer.py               Pillow layout engine (480x800 portrait)
  palette.py                6-color quantization + framebuffer packing
  config.yaml               Secrets and configuration (not in git)
  requirements.txt
  deploy.sh                 rsync deploy script
  epaper-dashboard.service  systemd unit file
  data_sources/
    transit.py              DB IRIS-TTS timetable + realtime
    weather.py              Open-Meteo + wetteronline chart
    heating.py              Oil tank level + prediction
    roborock.py             Vacuum schedule
    ammersee.py             GKD Bayern water temperature
    presence.py             Home Assistant presence detection
    watering.py             Watering system (stub)
    sun.py                  Sunrise/sunset via astral
  templates/
    dashboard.html          Web preview page
  static/
    style.css
```

## Setup

### ESP32

1. Install [PlatformIO](https://platformio.org/)
2. Open `esp32/` as a PlatformIO project
3. Build and flash:
   ```
   cd esp32
   pio run -t upload
   ```
4. On first boot, the ESP32 creates a WiFi AP ("ESP32-Dashboard"). Connect to it and enter your WiFi credentials.

### Raspberry Pi

1. Install Python 3 and pip
2. Install dependencies:
   ```
   cd server
   pip install -r requirements.txt
   ```
3. Create `config.yaml` from the example:
   ```
   cp config.yaml.example config.yaml
   ```
   Edit it with your tokens and Home Assistant URL.
4. Run the server:
   ```
   python server.py
   ```
   Or install the systemd service:
   ```
   sudo cp epaper-dashboard.service /etc/systemd/system/
   sudo systemctl enable --now epaper-dashboard
   ```

### Endpoints

| Endpoint          | Description                          |
|-------------------|--------------------------------------|
| `/`               | Web preview with auto-refresh        |
| `/dashboard.png`  | Current dashboard as PNG             |
| `/dashboard.bin`  | Raw framebuffer for ESP32 (192KB)    |
| `/status`         | Health check / cache status          |

## How it works

1. **Data collection** -- the server fetches data from all sources with per-source caching (transit: 10min, heating: 24h on disk, weather chart: 30min)
2. **Rendering** -- Pillow draws a 480x800 portrait layout with Roboto fonts
3. **Quantization** -- Floyd-Steinberg dithering maps the image to 6 colors, then packs two pixels per byte (native nibble format)
4. **Serving** -- the ESP32 fetches the 192KB framebuffer via HTTP and writes it page-by-page to the display using GxEPD2
5. **Sleep** -- the ESP32 sleeps for 30 minutes; during quiet hours (22:00-06:00) it sleeps until 6 AM
6. **Prewarm** -- the server arms a timer 28 minutes after each ESP32 poll to pre-warm the cache before the next request

## Display notes

- The ACeP panel has no native grey -- grey tones are simulated via Floyd-Steinberg dithering of black and white pixels
- Full refresh takes ~30 seconds (panel characteristic)
- The panel is rated for ~100k refreshes; at 32/day that's ~8.5 years
- E-type panels have swapped color register mappings compared to standard ACeP -- the firmware handles this with color constant remapping

## License

MIT
