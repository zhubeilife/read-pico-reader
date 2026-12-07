/* SPDX-License-Identifier: Apache-2.0 */
#pragma once

#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <sys/types.h>

#define FILE_MAX 512

typedef struct { char path[288]; off_t size; int64_t modified; bool is_dir, selected; } file_item_t;

typedef enum { FILE_LOAD_COUNTS, FILE_LOAD_FOLDER, FILE_LOAD_SEARCH } file_load_kind_t;

typedef struct {
    file_load_kind_t kind;
    int folder;
    bool directories_only;
    char root[288], query[65], category_roots[3][288];
} file_load_request_t;

typedef struct {
    file_load_request_t request;
    file_item_t *items;
    int totals[3];
    bool books_incomplete, open_failed, read_failed;
    atomic_int available;
    atomic_uint matches, errors;
    atomic_bool done, cancelled;
    atomic_uint references;
} file_load_t;

// The worker owns all directory handles. The UI may release its reference without waiting.
file_load_t *file_load_start(const file_load_request_t *request);
bool file_load_busy(void);
void file_load_cancel(file_load_t *load);
void file_load_release(file_load_t *load);
