/* SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include <stdbool.h>

// Limit cooperative cancellation to the calling background task's FatFs reads.
void read_pico_sd_cancelable_begin(bool (*cancelled)(void *), void *context);
void read_pico_sd_cancelable_end(void);
