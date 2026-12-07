/* SPDX-License-Identifier: Apache-2.0 */
#include "read_pico_sd_cancel.h"

#include "diskio.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

// The browser and space worker can each have one read scope. The scope stays
// registered until its own task has closed all handles and unwound FatFs.
static portMUX_TYPE s_lock = portMUX_INITIALIZER_UNLOCKED;
static struct {
    TaskHandle_t task;
    bool (*cancelled)(void *);
    void *context;
} s_scopes[2];

void read_pico_sd_cancelable_begin(bool (*cancelled)(void *), void *context) {
    const TaskHandle_t task = xTaskGetCurrentTaskHandle();
    portENTER_CRITICAL(&s_lock);
    for (unsigned i = 0; i < sizeof(s_scopes) / sizeof(*s_scopes); ++i) {
        if (!s_scopes[i].task) {
            s_scopes[i].task = task;
            s_scopes[i].cancelled = cancelled;
            s_scopes[i].context = context;
            break;
        }
    }
    portEXIT_CRITICAL(&s_lock);
}

void read_pico_sd_cancelable_end(void) {
    const TaskHandle_t task = xTaskGetCurrentTaskHandle();
    portENTER_CRITICAL(&s_lock);
    for (unsigned i = 0; i < sizeof(s_scopes) / sizeof(*s_scopes); ++i)
        if (task && s_scopes[i].task == task) s_scopes[i].task = NULL;
    portEXIT_CRITICAL(&s_lock);
}

DRESULT __real_ff_disk_read(BYTE drive, BYTE *buffer, LBA_t sector, UINT count);
DRESULT __wrap_ff_disk_read(BYTE drive, BYTE *buffer, LBA_t sector, UINT count) {
    const TaskHandle_t task = xTaskGetCurrentTaskHandle();
    bool (*cancelled)(void *) = NULL;
    void *context = NULL;
    portENTER_CRITICAL(&s_lock);
    for (unsigned i = 0; i < sizeof(s_scopes) / sizeof(*s_scopes); ++i) {
        if (task && s_scopes[i].task == task) {
            cancelled = s_scopes[i].cancelled;
            context = s_scopes[i].context;
            break;
        }
    }
    portEXIT_CRITICAL(&s_lock);
    // FatFs clears its sector cache and releases the volume mutex when the read
    // fails. Leave the in-flight sector and all other tasks' I/O alone.
    if (cancelled && cancelled(context)) return RES_ERROR;
    return __real_ff_disk_read(drive, buffer, sector, count);
}
