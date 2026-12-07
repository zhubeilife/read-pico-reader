/* SPDX-License-Identifier: Apache-2.0 */
#include "file_browser_load.h"

#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>

#include "file_search.h"
#ifdef ESP_PLATFORM
#include "esp_heap_caps.h"
#include "read_pico_sd_cancel.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#endif

static atomic_bool s_worker_busy;

static bool supported(int folder, const char *name) {
    if (!name[0] || name[0] == '.') return false;
    const char *ext = strrchr(name, '.');
    if (!ext) return false;
    if (folder == 0) return !strcasecmp(ext, ".epub") || !strcasecmp(ext, ".txt");
    if (folder == 1) return !strcasecmp(ext, ".jpg") || !strcasecmp(ext, ".jpeg") ||
                            !strcasecmp(ext, ".png") || !strcasecmp(ext, ".webp") || !strcasecmp(ext, ".xth");
    return !strcasecmp(ext, ".ttf") || !strcasecmp(ext, ".otf");
}

static void load_yield(void) {
#ifdef ESP_PLATFORM
    vTaskDelay(1);
#endif
}

static void load_folder(file_load_t *load) {
    const file_load_request_t *request = &load->request;
    DIR *dir = opendir(request->root);
    if (!dir) { load->open_failed = true; return; }
    int count = 0;
    unsigned visited = 0;
    while (count < FILE_MAX && !atomic_load(&load->cancelled)) {
        errno = 0;
        const struct dirent *entry = readdir(dir);
        if (!entry) { load->read_failed = errno != 0; break; }
        if (++visited % 24 == 0) load_yield();
        if (entry->d_name[0] == '.') continue;
        file_item_t *item = &load->items[count];
        int length = snprintf(item->path, sizeof(item->path), "%s/%s", request->root, entry->d_name);
        if (length < 0 || length >= (int)sizeof(item->path)) continue;
        if (atomic_load(&load->cancelled)) break;
        struct stat info;
        bool is_dir = false, is_file = false;
        item->modified = 0;
        item->size = 0;
        if (stat(item->path, &info) == 0) {
            is_dir = S_ISDIR(info.st_mode);
            is_file = S_ISREG(info.st_mode);
            item->size = info.st_size;
            item->modified = info.st_mtime;
        } else if (!atomic_load(&load->cancelled)) {
            DIR *probe = opendir(item->path);
            if (probe) { is_dir = true; closedir(probe); }
        }
        if ((!is_dir && !is_file) || (request->directories_only && !is_dir)) continue;
        if (request->folder != 3 && !(request->folder == 0 && is_dir) &&
            (!is_file || !supported(request->folder, entry->d_name))) continue;
        item->is_dir = is_dir;
        ++count;
    }
    closedir(dir);
    atomic_store(&load->available, count);
}

static void count_category(file_load_t *load, int folder) {
    DIR *dir = opendir(load->request.category_roots[folder]);
    if (!dir) return;
    unsigned visited = 0;
    const struct dirent *entry;
    while (!atomic_load(&load->cancelled) && (entry = readdir(dir))) {
        if (supported(folder, entry->d_name)) ++load->totals[folder];
        if (++visited % 24 == 0) load_yield();
    }
    closedir(dir);
}

static void count_book(const char *path, const struct stat *info, void *context) {
    file_load_t *load = context;
    if (!S_ISREG(info->st_mode)) return;
    const char *relative = path + strlen(load->request.category_roots[0]);
    for (const char *p = relative; *p; ++p) if (*p == '/' && p[1] == '.') return;
    const char *name = strrchr(path, '/');
    if (supported(0, name ? name + 1 : path)) ++load->totals[0];
}

static void collect_match(const char *path, const struct stat *info, void *context) {
    file_load_t *load = context;
    int count = atomic_load(&load->available);
    if (count == FILE_MAX) return;
    file_item_t *item = &load->items[count];
    snprintf(item->path, sizeof(item->path), "%s", path);
    item->size = info->st_size;
    item->modified = info->st_mtime;
    item->is_dir = S_ISDIR(info->st_mode);
    // Published entries remain immutable while the UI copies them.
    atomic_store(&load->available, count + 1);
}

static void walk_tree(file_load_t *load, bool counts) {
    file_search_t *search = counts ? file_search_begin_all(load->request.category_roots[0], count_book, load) :
                            file_search_begin(load->request.root, load->request.query, collect_match, load);
    if (!search) {
        load->open_failed = true;
        load->books_incomplete = counts;
        return;
    }
    file_search_stats_t stats;
    do {
        if (atomic_load(&load->cancelled)) break;
        file_search_step(search, 24);
        stats = file_search_stats(search);
        if (!counts) {
            atomic_store(&load->matches, stats.matched);
            atomic_store(&load->errors, stats.errors);
        }
        if (stats.done) break;
        load_yield();
    } while (true);
    load->books_incomplete = counts && file_search_stats(search).errors != 0;
    file_search_close(search);
}

void file_load_release(file_load_t *load) {
    if (atomic_fetch_sub(&load->references, 1) == 1) {
        free(load->items);
        free(load);
    }
}

void file_load_cancel(file_load_t *load) {
    if (!load) return;
    atomic_store(&load->cancelled, true);
    file_load_release(load);
}

#ifdef ESP_PLATFORM
static bool load_cancelled(void *context) {
    const file_load_t *load = context;
    return atomic_load(&load->cancelled);
}
#endif

static void run_load(file_load_t *load) {
#ifdef ESP_PLATFORM
    read_pico_sd_cancelable_begin(load_cancelled, load);
#endif
    if (!atomic_load(&load->cancelled)) {
        switch (load->request.kind) {
        case FILE_LOAD_COUNTS:
            for (int folder = 1; folder <= 2 && !atomic_load(&load->cancelled); ++folder)
                count_category(load, folder);
            if (!atomic_load(&load->cancelled)) walk_tree(load, true);
            break;
        case FILE_LOAD_FOLDER:
            load_folder(load);
            break;
        case FILE_LOAD_SEARCH:
            walk_tree(load, false);
            break;
        }
    }
#ifdef ESP_PLATFORM
    read_pico_sd_cancelable_end();
#endif
    atomic_store(&load->done, true);
    atomic_store(&s_worker_busy, false);
    file_load_release(load);
}

#ifdef ESP_PLATFORM
static void file_load_task(void *arg) {
    run_load(arg);
    vTaskDelete(NULL);
}
#endif

bool file_load_busy(void) {
    return atomic_load(&s_worker_busy);
}

file_load_t *file_load_start(const file_load_request_t *request) {
    if (atomic_exchange(&s_worker_busy, true)) return NULL;
#ifdef ESP_PLATFORM
    file_load_t *load = heap_caps_calloc(1, sizeof(*load), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (load && request->kind != FILE_LOAD_COUNTS)
        load->items = heap_caps_calloc(FILE_MAX, sizeof(*load->items), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
#else
    file_load_t *load = calloc(1, sizeof(*load));
    if (load && request->kind != FILE_LOAD_COUNTS) load->items = calloc(FILE_MAX, sizeof(*load->items));
#endif
    if (!load || (request->kind != FILE_LOAD_COUNTS && !load->items)) {
        free(load);
        atomic_store(&s_worker_busy, false);
        return NULL;
    }
    load->request = *request;
    atomic_init(&load->available, 0);
    atomic_init(&load->matches, 0);
    atomic_init(&load->errors, 0);
    atomic_init(&load->done, false);
    atomic_init(&load->cancelled, false);
    atomic_init(&load->references, 2);
#ifdef ESP_PLATFORM
    if (xTaskCreate(file_load_task, "file_load", 6144, load, 1, NULL) != pdPASS) {
        atomic_store(&load->references, 1);
        file_load_release(load);
        atomic_store(&s_worker_busy, false);
        return NULL;
    }
#else
    run_load(load);
#endif
    return load;
}
