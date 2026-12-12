/*
 * actuator.h - Driver Kendali Aktuator Termal & Jalur Udara (F1.1, F1.2, F2.3, F5.2)
 * Mengatur:
 *   - Pelat pemanas (GPIO25 LEDC CH0) & pemanas sel (GPIO26 LEDC CH1)
 *   - Pompa diafragma (GPIO27), Katup V1 udara bersih (GPIO17), Katup V2 gas cawan (GPIO23)
 *   - Aturan keselamatan Tabel 14: matikan pompa saat berganti katup & keluaran aman LOW saat reset/galat
 */
#ifndef ACTUATOR_H
#define ACTUATOR_H

#include <stdbool.h>
#include <stdint.h>

typedef enum {
    AIR_PATH_OFF = 0,       /* V1=0, V2=0, Pompa=0 */
    AIR_PATH_CLEAN_AIR = 1, /* V1=1, V2=0, Pompa=1 (garis dasar & pembilasan) */
    AIR_PATH_SAMPLE_GAS = 2 /* V1=0, V2=1, Pompa=1 (paparan headspace cawan) */
} AirPathMode;

typedef struct {
    float plate_duty;
    float cell_duty;
    int   pump;
    int   v1;
    int   v2;
    AirPathMode active_path;
    int   valve_guard_ticks; /* Jeda 1 tick pompa mati saat ganti jalur katup */
} ActuatorState;

void actuator_init(void);
void actuator_safe_off(void);
void actuator_set_heaters(float plate_duty_0_1, float cell_duty_0_1);
void actuator_control_thermal(float t_milk_c, float t_plate_c, float t_cell_c, bool heat_milk, bool heat_cell);
void actuator_set_air_path(AirPathMode mode);
void actuator_tick_1s(void);
const ActuatorState *actuator_get_state(void);

#endif /* ACTUATOR_H */
