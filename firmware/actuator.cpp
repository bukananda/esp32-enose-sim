/*
 * actuator.cpp - Driver Aktuator Termal & Pneumatik E-Nose Gaya Arduino-ESP32
 */
#include "actuator.h"
#include "board_pins.h"

#include <Arduino.h>
#include <math.h>
#include <string.h>

static ActuatorState g_act;

static float clamp01(float v) {
    if (v < 0.0f) return 0.0f;
    if (v > 1.0f) return 1.0f;
    return v;
}

void actuator_init(void) {
    memset(&g_act, 0, sizeof(g_act));

    /* PWM 10-bit @ 1 kHz untuk MOSFET pemanas pelat & sel */
    ledcAttach(PIN_HEATER_PLATE, HEATER_PWM_FREQ_HZ, HEATER_PWM_RES_BITS);
    ledcAttach(PIN_HEATER_CELL,  HEATER_PWM_FREQ_HZ, HEATER_PWM_RES_BITS);

    /* Pompa & 2 katup solenoid AirTAC 7 W */
    pinMode(PIN_PUMP, OUTPUT);
    pinMode(PIN_VALVE_V1, OUTPUT);
    pinMode(PIN_VALVE_V2, OUTPUT);

    actuator_safe_off();
    Serial.println("[ACT] Inisialisasi PWM (G25/G26) dan pneumatik (G27/G17/G23) -> aman LOW");
}

void actuator_safe_off(void) {
    g_act.plate_duty = 0.0f;
    g_act.cell_duty = 0.0f;
    g_act.pump = 0;
    g_act.v1 = 0;
    g_act.v2 = 0;
    g_act.active_path = AIR_PATH_OFF;
    g_act.valve_guard_ticks = 0;

    ledcWrite(PIN_HEATER_PLATE, 0);
    ledcWrite(PIN_HEATER_CELL, 0);
    digitalWrite(PIN_PUMP, LOW);
    digitalWrite(PIN_VALVE_V1, LOW);
    digitalWrite(PIN_VALVE_V2, LOW);
}

void actuator_set_heaters(float plate_duty_0_1, float cell_duty_0_1) {
    g_act.plate_duty = clamp01(plate_duty_0_1);
    g_act.cell_duty = clamp01(cell_duty_0_1);
    ledcWrite(PIN_HEATER_PLATE, (uint32_t)lroundf(g_act.plate_duty * (float)HEATER_PWM_MAX_DUTY));
    ledcWrite(PIN_HEATER_CELL,  (uint32_t)lroundf(g_act.cell_duty  * (float)HEATER_PWM_MAX_DUTY));
}

void actuator_control_thermal(float t_milk_c, float t_plate_c, float t_cell_c, bool heat_milk, bool heat_cell) {
    float d_plate = 0.0f;
    float d_cell = 0.0f;

    if (heat_milk && t_plate_c < 42.0f) {
        d_plate = (t_milk_c < 28.8f) ? 1.0f : clamp01((30.2f - t_milk_c) * 1.1f);
    }
    if (heat_cell && t_cell_c < 41.0f) {
        d_cell = clamp01((36.8f - t_cell_c) * 0.8f);
    }
    actuator_set_heaters(d_plate, d_cell);
}

void actuator_set_air_path(AirPathMode mode) {
    if (mode == g_act.active_path) return;

    /* Aturan interlock: matikan pompa terlebih dahulu saat berpindah katup */
    if (g_act.active_path != AIR_PATH_OFF && mode != AIR_PATH_OFF) {
        g_act.pump = 0;
        digitalWrite(PIN_PUMP, LOW);
        g_act.valve_guard_ticks = 1;
    } else {
        g_act.valve_guard_ticks = 0;
    }

    g_act.active_path = mode;
    if (mode == AIR_PATH_OFF) {
        g_act.v1 = 0;
        g_act.v2 = 0;
        g_act.pump = 0;
    } else if (mode == AIR_PATH_CLEAN_AIR) {
        g_act.v1 = 1;
        g_act.v2 = 0;
        g_act.pump = (g_act.valve_guard_ticks == 0) ? 1 : 0;
    } else {
        g_act.v1 = 0;
        g_act.v2 = 1;
        g_act.pump = (g_act.valve_guard_ticks == 0) ? 1 : 0;
    }

    digitalWrite(PIN_VALVE_V1, g_act.v1 ? HIGH : LOW);
    digitalWrite(PIN_VALVE_V2, g_act.v2 ? HIGH : LOW);
    digitalWrite(PIN_PUMP, g_act.pump ? HIGH : LOW);
}

void actuator_tick_1s(void) {
    if (g_act.valve_guard_ticks > 0) {
        g_act.valve_guard_ticks--;
        if (g_act.valve_guard_ticks == 0 && g_act.active_path != AIR_PATH_OFF) {
            g_act.pump = 1;
            digitalWrite(PIN_PUMP, HIGH);
        }
    }
}

const ActuatorState *actuator_get_state(void) {
    return &g_act;
}
