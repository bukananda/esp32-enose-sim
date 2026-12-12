/*
 * testing/blink/blink.ino - Sketsa Blink Ringkas (Arduino-ESP32 di atas ESP-IDF)
 *
 * Bisa langsung di-upload lewat Arduino IDE / PlatformIO ke ESP32-WROOM-32 fisik,
 * dan langsung dijalankan di simulator kanvas web (tab Testing -> Blink).
 */
#include <Arduino.h>

#define LED_EXT 13

void setup() {
  Serial.begin(115200);
  pinMode(LED_BUILTIN, OUTPUT);
  pinMode(LED_EXT, OUTPUT);
}

void loop() {
  digitalWrite(LED_BUILTIN, HIGH);
  digitalWrite(LED_EXT, HIGH);
  Serial.println("LED GPIO2 & GPIO13 -> NYALA");
  delay(1000);

  digitalWrite(LED_BUILTIN, LOW);
  digitalWrite(LED_EXT, LOW);
  Serial.println("LED GPIO2 & GPIO13 -> MATI");
  delay(1000);
}
