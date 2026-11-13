// Light eight LEDs on GPIO 16-23, then turn them off and on each time the
// host raises event bit 0. Plain C: no inline assembly beyond bio.h.
#include <stdint.h>

#include "bio.h" // this must always be first

#ifndef LED_PINS
#define LED_PINS 0x00FF0000u
#endif
#define WAKE_EVENT 0x1u

void main(void) {
    set_event_mask(WAKE_EVENT);
    set_gpio_mask(LED_PINS);
    set_output_pins(LED_PINS);
    while (1) {
        set_gpio_pins(LED_PINS);
        event_status();
        clear_event_bits(WAKE_EVENT);
        clear_gpio_pins_n(~LED_PINS);
        event_status();
        clear_event_bits(WAKE_EVENT);
    }
}
