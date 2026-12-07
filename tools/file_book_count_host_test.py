#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-Kiikoread-Personal-Study-1.0
"""Actual file-manager counts with the sliced directory walker; no list/result cap."""
from pathlib import Path
import subprocess,tempfile
from home_cover_cache_host_test import function
R=Path(__file__).resolve().parents[1]
u=r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "file_browser_load.h"
static int s_counts[3];
static bool s_counts_valid,s_book_count_incomplete;
static struct{bool mounted;}s_sd={true};
'''
u+=function('file_count_label',R/'main/apps/app_files.c')+'\n'
u+=r'''
static void count(const char *root) {
 file_load_request_t request={.kind=FILE_LOAD_COUNTS};
 for(int i=0;i<3;++i)snprintf(request.category_roots[i],sizeof(request.category_roots[i]),"%s",root);
 file_load_t *load=file_load_start(&request);assert(load&&atomic_load(&load->done));
 memcpy(s_counts,load->totals,sizeof(s_counts));s_book_count_incomplete=load->books_incomplete;
 s_counts_valid=true;file_load_release(load);
}
int main(int argc,char **argv){
 assert(argc==3);const char *root=argv[1];char label[48];s_counts[0]=999;
 file_count_label(0,label,sizeof(label));assert(!strcmp(label,"统计中"));
 count(root);assert(s_counts[0]==653&&!s_book_count_incomplete&&s_counts[1]==1&&s_counts[2]==1);
 file_count_label(0,label,sizeof(label));assert(!strcmp(label,"653 本"));
 char path[512];snprintf(path,sizeof(path),"%s/root.TXT",root);assert(!unlink(path));count(root);assert(s_counts[0]==652);
 s_sd.mounted=false;file_count_label(0,label,sizeof(label));assert(!strcmp(label,"0 本"));s_sd.mounted=true;
 count(argv[2]);assert(s_counts[0]==0&&s_book_count_incomplete);file_count_label(0,label,sizeof(label));assert(!strcmp(label,"0+ 本"));
 count("/does/not/exist");assert(s_counts[0]==0&&s_book_count_incomplete);
 puts("PASS: real background classification and recursive653-book count, recount, removed-card label and incomplete-depth/read errors");
}
'''
with tempfile.TemporaryDirectory(prefix='book-count-') as d:
 p=Path(d);root=p/'card';root.mkdir();deep=p/'deep';deep.mkdir()
 for i in range(650):
  parent=root/str(i%7)/'second'/'third';parent.mkdir(parents=True,exist_ok=True);(parent/f'{i}.epub').touch()
 for rel in ['root.TXT','0/second/同名.EPUB','1/second/同名.EPUB','font.ttf','picture.png','._ghost.txt','.hidden.txt']:(root/rel).touch()
 (root/'folder.epub').mkdir();(root/'.hidden').mkdir();(root/'.hidden/secret.epub').touch();(root/'cycle').symlink_to(root,target_is_directory=True)
 nested=deep
 for _ in range(35):nested=nested/'d';nested.mkdir()
 (nested/'too-deep.epub').touch();(p/'test.c').write_text(u)
 subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-I'+str(R/'main/apps'),'-I'+str(R/'components/read_pico_search/include'),str(p/'test.c'),str(R/'main/apps/file_search.c'),str(R/'main/apps/file_browser_load.c'),str(R/'components/read_pico_search/read_pico_search.c'),'-o',str(p/'test')],check=True)
 subprocess.run([str(p/'test'),str(root),str(deep)],check=True)
