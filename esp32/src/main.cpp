#include <Arduino.h>
#include <SPI.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiManager.h>

// GxEPD2 includes
#define ENABLE_GxEPD2_GFX 0
#include <GxEPD2_7c.h>
#include <epd7c/GxEPD2_730c_ACeP_730.h>

// Fonts for fallback error messages
#include <Fonts/FreeSansBold9pt7b.h>
#include <Fonts/FreeSansBold12pt7b.h>

// E-type panel color mapping (verified working)
#define EPD_BLACK   GxEPD_BLACK
#define EPD_WHITE   GxEPD_WHITE
#define EPD_YELLOW  GxEPD_GREEN
#define EPD_RED     GxEPD_BLUE
#define EPD_BLUE    GxEPD_YELLOW
#define EPD_GREEN   GxEPD_ORANGE

// --- Pin definitions ---
#define EPD_MOSI  14
#define EPD_SCK   13
#define EPD_CS    15
#define EPD_DC    27
#define EPD_RST   26
#define EPD_BUSY  25

// --- Configuration ---
#define DASHBOARD_URL     "http://raspberrypi.local:5050/dashboard.bin"
#define SLEEP_MINUTES     30
#define QUIET_START_HOUR  22  // inclusive: from 22:00 onwards
#define QUIET_END_HOUR    6   // exclusive: until 06:00
#define NTP_SERVER        "pool.ntp.org"
// Europe/Berlin: CET-1 with CEST DST (last Sun Mar -> last Sun Oct)
#define TZ_INFO           "CET-1CEST,M3.5.0,M10.5.0/3"
#define FRAMEBUFFER_SIZE  (800 * 480 / 2)  // 192000 bytes
#define PAGE_HEIGHT       (480 / 4)        // 120 rows per page
#define PAGE_SIZE         (800 * PAGE_HEIGHT / 2)  // 48000 bytes per page

// --- Deep sleep ---
#define uS_TO_S_FACTOR 1000000ULL
RTC_DATA_ATTR int bootCount = 0;

// --- Display ---
SPIClass hspi(HSPI);
GxEPD2_7C<GxEPD2_730c_ACeP_730, GxEPD2_730c_ACeP_730::HEIGHT / 8>
    display(GxEPD2_730c_ACeP_730(EPD_CS, EPD_DC, EPD_RST, EPD_BUSY));

// Page buffer: heap-allocated during fetchAndDisplay to avoid DRAM BSS overflow
static uint8_t *pageBuf = nullptr;

// ============================================================
// Show a local error message on the e-paper display
// ============================================================
void showError(const char *line1, const char *line2 = nullptr)
{
    display.setFullWindow();
    display.firstPage();
    do {
        display.fillScreen(EPD_WHITE);

        display.setTextColor(EPD_RED);
        display.setFont(&FreeSansBold12pt7b);
        int16_t tbx, tby;
        uint16_t tbw, tbh;
        display.getTextBounds(line1, 0, 0, &tbx, &tby, &tbw, &tbh);
        display.setCursor((800 - tbw) / 2 - tbx, 200);
        display.print(line1);

        if (line2) {
            display.setTextColor(EPD_BLACK);
            display.setFont(&FreeSansBold9pt7b);
            display.getTextBounds(line2, 0, 0, &tbx, &tby, &tbw, &tbh);
            display.setCursor((800 - tbw) / 2 - tbx, 260);
            display.print(line2);
        }
    } while (display.nextPage());
    display.hibernate();
}

// ============================================================
// Connect to WiFi via WiFiManager (captive portal on first use)
// ============================================================
bool connectWiFi()
{
    WiFiManager wm;
    wm.setConfigPortalTimeout(180);  // 3 min timeout for captive portal
    wm.setConnectTimeout(15);

    Serial.println("WiFiManager: connecting...");
    bool connected = wm.autoConnect("Dashboard-Setup");

    if (connected) {
        Serial.print("WiFi connected, IP: ");
        Serial.println(WiFi.localIP());
    } else {
        Serial.println("WiFi connection failed");
    }
    return connected;
}

// ============================================================
// Fetch framebuffer from Pi and stream to display page-by-page
// ============================================================
bool fetchAndDisplay()
{
    HTTPClient http;
    http.setConnectTimeout(10000);
    http.setTimeout(60000);  // 60s — large download

    Serial.printf("Fetching: %s\n", DASHBOARD_URL);
    http.begin(DASHBOARD_URL);

    int httpCode = http.GET();
    if (httpCode == 204) {
        // Server says: nobody home / no refresh needed. Skip display update.
        Serial.println("HTTP 204: no refresh needed (nobody home)");
        http.end();
        return true;
    }
    if (httpCode != 200) {
        Serial.printf("HTTP error: %d\n", httpCode);
        http.end();
        return false;
    }

    int contentLength = http.getSize();
    Serial.printf("Content-Length: %d (expected %d)\n", contentLength, FRAMEBUFFER_SIZE);

    if (contentLength > 0 && contentLength != FRAMEBUFFER_SIZE) {
        Serial.println("ERROR: unexpected payload size");
        http.end();
        return false;
    }

    WiFiClient *stream = http.getStreamPtr();
    if (!stream) {
        Serial.println("ERROR: no stream");
        http.end();
        return false;
    }

    // Heap-allocate page buffer (freed at end)
    pageBuf = (uint8_t *)malloc(PAGE_SIZE);
    if (!pageBuf) {
        Serial.println("ERROR: failed to allocate page buffer");
        http.end();
        return false;
    }

    // Initialize display for paged native write
    display.epd2.setPaged();

    // Stream 4 pages of 48KB each
    const int numPages = 4;
    bool success = true;

    for (int page = 0; page < numPages && success; page++) {
        Serial.printf("Page %d/%d: reading %d bytes...\n", page + 1, numPages, PAGE_SIZE);

        int bytesRead = 0;
        uint32_t startMs = millis();

        while (bytesRead < PAGE_SIZE) {
            if (millis() - startMs > 30000) {  // 30s timeout per page
                Serial.println("ERROR: page read timeout");
                success = false;
                break;
            }

            int available = stream->available();
            if (available > 0) {
                int toRead = min(available, PAGE_SIZE - bytesRead);
                int got = stream->readBytes(pageBuf + bytesRead, toRead);
                bytesRead += got;
            } else {
                if (!stream->connected() && bytesRead < PAGE_SIZE) {
                    Serial.printf("ERROR: connection lost at byte %d\n", bytesRead);
                    success = false;
                    break;
                }
                delay(1);
            }
        }

        if (success) {
            display.epd2.writeNative(pageBuf, nullptr, 0, page * PAGE_HEIGHT,
                                      800, PAGE_HEIGHT, false, false, false);
            Serial.printf("Page %d written to display\n", page + 1);
        }
    }

    http.end();
    free(pageBuf);
    pageBuf = nullptr;

    if (success) {
        display.epd2.refresh(false);  // blocks until refresh complete (~30s)
        Serial.println("Display refreshed");
        display.hibernate();
        Serial.println("Display hibernated");
    }

    return success;
}

// ============================================================
// Enter deep sleep — honours quiet hours (22:00–06:00 sleeps until 6 AM)
// ============================================================
void goToSleep()
{
    uint64_t sleep_us = (uint64_t)SLEEP_MINUTES * 60ULL * uS_TO_S_FACTOR;

    // Try to honour quiet hours if NTP gave us valid local time
    time_t now;
    struct tm tm_now;
    time(&now);
    if (now > 1700000000 && localtime_r(&now, &tm_now)) {
        int h = tm_now.tm_hour;
        bool in_quiet = (h >= QUIET_START_HOUR) || (h < QUIET_END_HOUR);
        if (in_quiet) {
            // Compute seconds until QUIET_END_HOUR:00 local time
            struct tm tm_wake = tm_now;
            tm_wake.tm_hour = QUIET_END_HOUR;
            tm_wake.tm_min = 0;
            tm_wake.tm_sec = 0;
            time_t wake_t = mktime(&tm_wake);
            if (wake_t <= now) {
                // Wake-up time is earlier today -> add 24h
                wake_t += 24 * 3600;
            }
            int64_t diff_s = (int64_t)(wake_t - now);
            if (diff_s < 60) diff_s = 60;          // sanity floor
            if (diff_s > 9 * 3600) diff_s = 9 * 3600;  // sanity cap (9h)
            sleep_us = (uint64_t)diff_s * uS_TO_S_FACTOR;
            Serial.printf("Quiet hours: sleeping until %02d:00 (%lld min)\n",
                          QUIET_END_HOUR, (long long)(diff_s / 60));
        } else {
            Serial.printf("Sleeping for %d minutes (local %02d:%02d)...\n",
                          SLEEP_MINUTES, h, tm_now.tm_min);
        }
    } else {
        Serial.printf("Sleeping for %d minutes (no time sync)...\n", SLEEP_MINUTES);
    }

    esp_sleep_enable_timer_wakeup(sleep_us);

    // BOOT button (GPIO0) as wake source
    esp_sleep_enable_ext0_wakeup(GPIO_NUM_0, LOW);

    Serial.flush();
    esp_deep_sleep_start();
}

// ============================================================
void setup()
{
    Serial.begin(115200);
    bootCount++;
    Serial.printf("\n=== Dashboard Boot #%d ===\n", bootCount);

    esp_sleep_wakeup_cause_t wakeReason = esp_sleep_get_wakeup_cause();
    if (wakeReason == ESP_SLEEP_WAKEUP_EXT0) {
        Serial.println("Woke by BOOT button press");
    } else if (wakeReason == ESP_SLEEP_WAKEUP_TIMER) {
        Serial.println("Woke by timer");
    } else {
        Serial.println("Fresh boot / power-on");
    }

    // Init display SPI
    hspi.begin(EPD_SCK, -1, EPD_MOSI, EPD_CS);
    display.epd2.selectSPI(hspi, SPISettings(4000000, MSBFIRST, SPI_MODE0));
    display.init(115200, true, 2, false);

    // Step 1: Connect WiFi
    if (!connectWiFi()) {
        showError("No WiFi", "Connect to 'Dashboard-Setup' AP");
        goToSleep();
        return;
    }

    // Step 1b: NTP sync (fast, non-blocking — best effort).
    // We always render after waking — `goToSleep()` then takes care of
    // sleeping straight through to QUIET_END_HOUR if we're in quiet hours.
    configTzTime(TZ_INFO, NTP_SERVER);
    {
        time_t now = 0;
        for (int i = 0; i < 20; ++i) {  // up to ~2s
            time(&now);
            if (now > 1700000000) break;
            delay(100);
        }
        if (now > 1700000000) {
            struct tm tm_now;
            localtime_r(&now, &tm_now);
            Serial.printf("Time synced: %04d-%02d-%02d %02d:%02d local\n",
                          tm_now.tm_year + 1900, tm_now.tm_mon + 1, tm_now.tm_mday,
                          tm_now.tm_hour, tm_now.tm_min);
        } else {
            Serial.println("NTP sync timed out (will use fixed sleep interval)");
        }
    }

    // Step 2: Fetch and display dashboard
    if (!fetchAndDisplay()) {
        showError("Server unreachable", DASHBOARD_URL);
        goToSleep();
        return;
    }

    // Step 3: Sleep
    goToSleep();
}

void loop()
{
    // Never reached — deep sleep restarts from setup()
}
