/* ============================================================================
 * logger.cpp -- WB55 as a shunt-voltage data logger.  AN INSTRUMENT, NOT A
 * DEVICE UNDER TEST.
 *
 * Artifact component: code/ackwait-energy/devices/wb55-802154/logger-wb55/.
 * It is filed here because it shares the board with the (unmeasured) 802.15.4
 * leg, not because it is part of it.  Use it as a substitute for the Rigol
 * scope when capturing the ESP ACK-wait plateaus: 12-bit ADC, 50 ms bins.
 *
 * Input:   analog shunt voltage on A0, the node's marker level on D2.
 * Output:  CSV over the ST-Link VCP at 115200, one line per 50 ms bin.
 * Invoke:  pio run -t upload -t monitor   from this directory (see platformio.ini).
 *          It OVERWRITES the Experiment 1 benchmark on the WB55.
 * ---------------------------------------------------------------------------
 *
 * Wiring (all three grounds must meet at the PSU negative terminal):
 *   WB55 GND      -> PSU negative / shunt leg on the PSU side
 *   WB55 pin A0   -> shunt leg on the ESP-board side  (0..~350 mV positive)
 *   WB55 pin D2   -> ESP marker pin (D1/GPIO5 on the ESP8266)
 *
 * Output over the ST-Link VCP at 115200: one CSV line per 50 ms bin:
 *   t_ms,marker,mean_mV,max_mV,n
 * where mean/max are the shunt voltage in millivolts (x1000 fixed point
 * avoided: printed with 3 decimals), marker is the ESP marker level.
 * The host parses plateau structure (blip counts) from the marker column.
 */
#include <Arduino.h>

#define ADC_PIN   A0
#define MARK_PIN  D2
#define BIN_MS    50
#define VREF_MV   3300.0f

void setup()
{
    Serial.begin(115200);
    pinMode(MARK_PIN, INPUT);
    analogReadResolution(12);
    Serial.println("# wb55 shunt logger v1: t_ms,marker,mean_mV,max_mV,n");
}

void loop()
{
    static uint32_t bin_start = millis();
    static uint64_t acc = 0;
    static uint32_t n = 0;
    static uint16_t peak = 0;

    uint16_t raw = analogRead(ADC_PIN);
    acc += raw;
    if (raw > peak) peak = raw;
    n++;

    uint32_t now = millis();
    if (now - bin_start >= BIN_MS) {
        float mean_mv = (float)((double)acc / n) * (VREF_MV / 4095.0f);
        float max_mv  = (float)peak * (VREF_MV / 4095.0f);
        int mark = digitalRead(MARK_PIN);
        Serial.print(now);        Serial.print(',');
        Serial.print(mark);       Serial.print(',');
        Serial.print(mean_mv, 3); Serial.print(',');
        Serial.print(max_mv, 2);  Serial.print(',');
        Serial.println(n);
        bin_start = now;
        acc = 0; n = 0; peak = 0;
    }
}
