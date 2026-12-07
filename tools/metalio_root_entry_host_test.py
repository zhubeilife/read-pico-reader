#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-Kiikoread-Personal-Study-1.0
"""Run both real Files page lifecycles and interrupt a worker inside simulated FatFs I/O."""
from pathlib import Path
import subprocess
import tempfile

from home_cover_cache_host_test import function

ROOT = Path(__file__).resolve().parents[1]
UNIT = r'''
#include <assert.h>
#include <dirent.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "diskio.h"
#include "file_browser_load.h"
#include "freertos/task.h"
#define ESP_OK 0
#define ESP_ERR_NOT_FINISHED 2
#define UI_PAGER_NONE -1
#define UI_KEYBOARD_CHANGED 1
#define APP_REDRAW_NONE 0
#define APP_REDRAW_PAGE 1
#define FILE_VIEW_LIST 0
#define FILE_VIEW_MOVE 1
#define FILE_VIEW_RENAME 2
#define FILE_VIEW_SEARCH 3
#define FILE_VIEW_ACTIONS 4

typedef int esp_err_t;
typedef int app_redraw_t;
typedef struct { bool touched; int count,x,y; } touch_t;
typedef struct { int unused; } app_desc_t;
const app_desc_t app_book = {0};
typedef struct {int64_t now_ms; bool consumed,released; touch_t *touch; const app_desc_t *request_app;} app_ctx_t;
typedef struct {
    bool mounted,space_valid;
    int space_error;
    uint64_t filesystem_bytes,free_bytes;
} read_pico_sd_info_t;
static read_pico_sd_info_t s_sd;
static file_load_t *s_file_load;
static file_item_t *s_files, *s_batch, s_book_action, s_selected;
static int s_pager_pressed,s_requested_folder=-1,s_folder,s_view,s_page,s_count,s_counts[3];
static unsigned s_batch_count,s_search_matches,s_search_errors;
static bool s_pager_paint_pending,s_delete_confirm,s_scan_pending,s_sd_format_confirm;
static bool s_counts_dirty,s_counts_valid,s_book_count_incomplete,s_waiting_for_mount;
static bool s_book_action_move,s_book_action_active,s_file_selecting,s_batch_running,s_batch_move;
static int s_move_origin_folder;
static int64_t s_space_poll_ms,s_load_retry_ms,s_search_painted_ms;
static char s_dir[288],s_move_origin_dir[288],s_message[96],s_sd_notice[64],s_file_query[65],s_search_root[288];
static char roots[3][288];
static unsigned opens, reads, probes, cancelled_space;
static bool mounted=true, interrupt_open;
static void (*queued)(void *);
static void *queued_arg;
static int current_task=1;
static app_ctx_t ctx={.now_ms=10};

static void read_pico_sd_start_probe(void){++probes;}
static int read_pico_sd_get_info(read_pico_sd_info_t *info){info->mounted=mounted;return mounted?ESP_OK:ESP_ERR_NOT_FINISHED;}
static void read_pico_sd_cancel_space_refresh(void){++cancelled_space;}
static int read_pico_sd_start_space_refresh(void){return ESP_ERR_NOT_FINISHED;}
static int ui_keyboard_hold_tick(bool b,int x,int y,int64_t ms){(void)b;(void)x;(void)y;(void)ms;return 0;}
static int ui_keyboard_idle_tick(bool b,int64_t ms){(void)b;(void)ms;return 0;}
static void ui_keyboard_end(void){}
static int rename_paint(app_ctx_t *c,bool b){(void)c;(void)b;return APP_REDRAW_NONE;}
static int file_batch_tick(void){assert(0);return APP_REDRAW_NONE;}
static void copy_utf8(char *out,size_t cap,const char *text){snprintf(out,cap,"%s",text);}
static const char *folder_root(int folder){assert(folder>=0&&folder<3);return roots[folder];}
static unsigned file_selected_count(void){return 0;}
static bool file_batch_prepare(void){return true;}
static void file_selection_restore(void){}
static int file_pager_pages(void){return s_count?2:1;}
static int compare_files(const void *a,const void *b){return strcmp(((const file_item_t *)a)->path,((const file_item_t *)b)->path);}
static void start_move(void){assert(0);}
static void editor_start(void){assert(0);}
static bool files_alloc(void){if(!s_files)s_files=calloc(FILE_MAX,sizeof(*s_files));return s_files!=NULL;}

int xTaskCreate(void (*task)(void *),const char *name,int stack,void *arg,int priority,void *handle){
    (void)name;(void)stack;(void)priority;(void)handle;assert(!queued);
    queued=task;queued_arg=arg;return pdPASS;
}
void vTaskDelay(int ticks){(void)ticks;}
void vTaskDelete(void *task){(void)task;}
TaskHandle_t xTaskGetCurrentTaskHandle(void){return (void *)(uintptr_t)current_task;}
DRESULT __real_ff_disk_read(BYTE drive,BYTE *data,LBA_t sector,UINT count){
    (void)drive;(void)data;(void)sector;(void)count;++reads;return RES_OK;
}
static void run_worker(void){
    assert(queued&&file_load_busy());
    void (*task)(void *)=queued;void *arg=queued_arg;queued=NULL;current_task=2;
    task(arg);current_task=1;assert(!file_load_busy());
}
static void on_enter(app_ctx_t *);
static app_redraw_t on_tick(app_ctx_t *);
static void files_exit(app_ctx_t *);
static bool files_navigation_enabled(app_ctx_t *);
DIR *test_opendir(const char *path){
    ++opens;
    assert(current_task==2);
    assert(__wrap_ff_disk_read(0,NULL,0,1)==RES_OK);
    if(interrupt_open){
        interrupt_open=false;current_task=1;
        const unsigned before=cancelled_space;
        assert(files_navigation_enabled(&ctx));
        files_exit(&ctx);
        assert(!s_file_load&&cancelled_space==before+1&&file_load_busy());
        assert(__wrap_ff_disk_read(0,NULL,0,1)==RES_OK);
        s_requested_folder=2;on_enter(&ctx);
        assert(s_folder==2&&s_scan_pending&&files_navigation_enabled(&ctx));
        assert(on_tick(&ctx)==APP_REDRAW_NONE&&!queued);
        current_task=2;
        const unsigned forwarded=reads;
        assert(__wrap_ff_disk_read(0,NULL,0,1)==RES_ERROR&&reads==forwarded);
        return NULL;
    }
    return opendir(path);
}
'''
MAIN = r'''
int main(int argc,char **argv){
    assert(argc==4);
    for(int i=0;i<3;++i)snprintf(roots[i],sizeof(roots[i]),"%s",argv[i+1]);
    on_enter(&ctx);
    assert(probes==1&&opens==0&&s_folder<0&&!s_file_load&&files_navigation_enabled(&ctx));
    assert(on_tick(&ctx)==APP_REDRAW_NONE&&queued&&opens==0);
    files_exit(&ctx);
    run_worker();assert(opens==0&&!s_file_load);

    s_requested_folder=0;on_enter(&ctx);
    assert(s_scan_pending&&opens==0&&on_tick(&ctx)==APP_REDRAW_NONE&&queued);
    interrupt_open=true;run_worker();
    assert(s_folder==2&&s_scan_pending&&!s_count&&!s_file_load);
    assert(on_tick(&ctx)==APP_REDRAW_NONE&&queued);
    run_worker();
    assert(on_tick(&ctx)==APP_REDRAW_PAGE&&!s_scan_pending&&s_count==1);
    assert(strstr(s_files[0].path,"new.ttf")&&!strstr(s_files[0].path,"old.epub"));
    files_exit(&ctx);

    mounted=false;s_requested_folder=0;on_enter(&ctx);
    assert(s_waiting_for_mount&&on_tick(&ctx)==APP_REDRAW_NONE&&!queued);
    mounted=true;assert(on_tick(&ctx)==APP_REDRAW_PAGE&&!s_waiting_for_mount);
    assert(on_tick(&ctx)==APP_REDRAW_NONE&&queued);
    run_worker();assert(on_tick(&ctx)==APP_REDRAW_PAGE&&s_count==1&&strstr(s_files[0].path,"old.epub"));
    files_exit(&ctx);
    puts("PASS: first frame without directory I/O; tab switch during a sector read; stale results discarded; new folder and mount retry work");
}
'''

with tempfile.TemporaryDirectory(prefix='files-page-switch-') as raw:
    work = Path(raw)
    for index, name in enumerate(('old.epub', 'photo.png', 'new.ttf')):
        folder = work / f'dir{index}'
        folder.mkdir()
        (folder / name).touch()
    (work / 'freertos').mkdir()
    (work / 'freertos/FreeRTOS.h').write_text('''#pragma once
#define pdPASS 1
#define portMUX_INITIALIZER_UNLOCKED 0
typedef int portMUX_TYPE;
#define portENTER_CRITICAL(p) ((void)(p))
#define portEXIT_CRITICAL(p) ((void)(p))
''')
    (work / 'freertos/task.h').write_text('''#pragma once
#include "FreeRTOS.h"
typedef void *TaskHandle_t;
TaskHandle_t xTaskGetCurrentTaskHandle(void);
int xTaskCreate(void (*)(void *),const char *,int,void *,int,void *);
void vTaskDelay(int);
void vTaskDelete(void *);
''')
    (work / 'diskio.h').write_text('''#pragma once
#include <stddef.h>
typedef unsigned char BYTE;
typedef unsigned LBA_t;
typedef unsigned UINT;
typedef enum { RES_OK,RES_ERROR } DRESULT;
DRESULT __wrap_ff_disk_read(BYTE,BYTE *,LBA_t,UINT);
''')
    (work / 'esp_heap_caps.h').write_text('''#pragma once
#include <stdlib.h>
#define MALLOC_CAP_SPIRAM 1
#define MALLOC_CAP_8BIT 2
#define heap_caps_calloc(n,s,c) calloc(n,s)
''')
    (work / 'loader.c').write_text('#define ESP_PLATFORM 1\n#define opendir test_opendir\n#include "file_browser_load.c"\n')
    for source in ('main/apps/app_files.c', 'boards/pico/src/main/apps/app_files.c'):
        path = ROOT / source
        if not path.exists():
            continue
        code = UNIT
        for name in ('file_search_stop', 'scan_folder', 'file_search_notice', 'file_load_publish', 'file_load_queue',
                     'on_enter', 'on_tick', 'files_navigation_enabled', 'files_before_lock', 'files_exit'):
            code += function(name, path) + '\n'
        (work / 'test.c').write_text(code + MAIN)
        binary = work / 'test'
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                        '-I'+str(work), '-I'+str(ROOT/'main/apps'), '-I'+str(ROOT/'components/read_pico/include'),
                        '-I'+str(ROOT/'components/read_pico_search/include'), str(work/'test.c'), str(work/'loader.c'),
                        str(ROOT/'main/apps/file_search.c'), str(ROOT/'components/read_pico_search/read_pico_search.c'),
                        str(ROOT/'components/read_pico/read_pico_sd_cancel.c'), '-o', str(binary)], check=True)
        subprocess.run([str(binary), *(str(work/f'dir{i}') for i in range(3))], check=True, timeout=10)
