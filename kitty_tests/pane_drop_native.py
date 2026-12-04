#!/usr/bin/env python
# License: GPLv3 Copyright: 2026, kitty contributors

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from kitty.constants import is_macos, kitty_base_dir

from .base import BaseTest


class TestPaneDropNative(BaseTest):
    def test_hidden_navigation_keeps_terminal_viewport(self):
        if not shutil.which('clang'):
            self.skipTest('Viewport probe requires clang')
        root = Path(os.getcwd() if getattr(sys, 'frozen', False) else kitty_base_dir)
        source = (root / 'kitty/state.c').read_text()
        start = source.index('static unsigned\nvertical_tab_bar_cols(')
        end = source.index('\nvoid\nmark_os_window_for_close(', start)
        prelude = r'''
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#define MAX(a,b) ((a) > (b) ? (a) : (b))
#define MIN(a,b) ((a) < (b) ? (a) : (b))
#define OPT(x) options.x
#define TOP_EDGE 0
#define LEFT_EDGE 1
#define RIGHT_EDGE 2
#define BOTTOM_EDGE 3
typedef struct {unsigned left,top,right,bottom;} Region;
typedef struct {struct {unsigned cell_width,cell_height;} fcm;} Fonts;
typedef struct {
    unsigned viewport_width,viewport_height,num_tabs;
    bool has_too_few_tabs,agents_sidebar_enabled,tab_bar_overlay;
    unsigned agents_sidebar_cols; Fonts *fonts_data;
} OSWindow;
static struct {
    bool tab_bar_hidden; int tab_title_max_length,tab_bar_edge;
    struct {int outer,inner;} tab_bar_margin_height;
    struct {unsigned padding,min_cols;} vertical_tab_bar;
} options;
static int pt_to_px_for_os_window(int n,const OSWindow *w) {(void)w;return n;}
#define zero_at_ptr(p) (*(p)=(Region){0})
static void require(bool ok,const char *message) {if (!ok) {fprintf(stderr,"%s\n",message);exit(1);}}
'''
        scenario = r'''
int main(void) {
    Fonts fonts={.fcm={10,20}};
    OSWindow w={.viewport_width=1000,.viewport_height=800,.num_tabs=1,.fonts_data=&fonts};
    for (int edge=0;edge<4;edge++) for (int sidebar=0;sidebar<2;sidebar++) {
        options.tab_bar_edge=edge; options.tab_bar_margin_height.outer=3; options.tab_bar_margin_height.inner=5;
        options.tab_bar_hidden=true; w.agents_sidebar_enabled=sidebar; w.agents_sidebar_cols=20;
        w.tab_bar_overlay=true;
        Region central={0},bar={0}; os_window_regions(&w,&central,&bar);
        require(central.left==(sidebar ? 200u:0u) && central.top==0 && central.right==1000 && central.bottom==800,"drag navigation resized a terminal");
        require(bar.right>bar.left && bar.bottom>bar.top,"hidden drag navigation has no reachable target");
        w.tab_bar_overlay=false; os_window_regions(&w,&central,&bar);
        require(!bar.right && !bar.bottom,"cancel retained hidden navigation");
        require(central.left==(sidebar ? 200u:0u) && central.top==0 && central.right==1000 && central.bottom==800,"cancel changed terminal geometry");
    }
    puts("Hidden navigation: all edges, sidebar, cancel preserve viewport");
}
'''
        self.compile_probe(prelude + source[start:end] + scenario, [], 'c')

    def compile_probe(self, source, flags, extension):
        root = Path(os.getcwd() if getattr(sys, 'frozen', False) else kitty_base_dir)
        with tempfile.TemporaryDirectory(prefix='pane-drop-', dir=root / 'build') as directory:
            path = Path(directory)
            probe, executable = path / f'probe.{extension}', path / 'probe'
            probe.write_text(source)
            result = subprocess.run(['clang', '-O1', str(probe), *flags, '-o', str(executable)], capture_output=True, text=True, timeout=20)
            self.ae(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=5)
            self.ae(result.returncode, 0, result.stdout + result.stderr)
            print(result.stdout, end='')

    def test_target_placeholder_pixels_without_application_window(self):
        if not is_macos or not shutil.which('clang'):
            self.skipTest('Offscreen OpenGL probe requires macOS and clang')
        from kitty.shaders.slang import glsl_shaders, load_glsl_metadata

        root = Path(os.getcwd() if getattr(sys, 'frozen', False) else kitty_base_dir)
        source = (root / 'kitty/shaders.c').read_text()
        start = source.index('static void\ndraw_rounded_rect(')
        end = source.index('\n}', start) + 2
        preview = source.index('void\ndraw_pane_drop_preview(')
        preview_end = source.index('\n}', preview) + 2
        drag_source = source.index('void\ndraw_pane_drag_source(')
        drag_source_end = source.index('\n}', drag_source) + 2
        uniforms = load_glsl_metadata()['rounded_rect']['loose_uniforms']
        vertex, fragment = glsl_shaders('rounded_rect')
        prelude = r'''
#define GL_SILENCE_DEPRECATION
#include <OpenGL/OpenGL.h>
#include <OpenGL/gl3.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#define MIN(a,b) ((a)<(b)?(a):(b))
#define MAX(a,b) ((a)>(b)?(a):(b))
#define ROUNDED_RECT_PROGRAM 0
typedef uint32_t color_type;
typedef struct {unsigned left,top,right,bottom;} Region;
typedef struct {int left,top;unsigned width,height;} Viewport;
typedef struct {unsigned left,top,right,bottom;} WindowGeometry;
typedef struct {unsigned long long id;bool visible;struct {WindowGeometry geometry;} render_data;} Window;
typedef struct {unsigned num_windows;Window *windows;} Tab;
typedef struct {
    unsigned viewport_height,active_tab,num_tabs;Tab *tabs;
    struct {Region rectangle;color_type color;bool active;} pane_drop_preview;
} OSWindow;
static struct {struct {unsigned long long id;bool drag_started;} window_being_dragged;} global_state;
static GLuint program;
static void require(bool ok,const char *message) {if (!ok) {fprintf(stderr,"%s\n",message);exit(1);}}
static void bind_program(int p) {(void)p;glUseProgram(program);}
static GLint program_uniform_location(int p,const char *name);
static void color_vec4(GLint location,color_type color,float alpha) {
    float c[3]={(color>>16)&255,(color>>8)&255,color&255};
    for (int i=0;i<3;i++) {c[i]/=255.f;c[i]=c[i]<=.04045f?c[i]/12.92f:powf((c[i]+.055f)/1.055f,2.4f);}
    glUniform4f(location,c[0],c[1],c[2],alpha);
}
static void save_viewport_using_top_left_origin(int x,int y,int width,int height,unsigned framebuffer_height) {
    glViewport(x,framebuffer_height-y-height,width,height);
}
static void restore_viewport(void) {glViewport(0,0,160,120);}
static void draw_quad(bool blend,unsigned instances) {
    (void)instances;if(blend){glEnable(GL_BLEND);glBlendFunc(GL_ONE,GL_ONE_MINUS_SRC_ALPHA);}else glDisable(GL_BLEND);
    glDrawArrays(GL_TRIANGLE_FAN,0,4);
}
static GLuint shader(GLenum type,const char *source) {
    GLuint s=glCreateShader(type);glShaderSource(s,1,&source,NULL);glCompileShader(s);
    GLint ok;glGetShaderiv(s,GL_COMPILE_STATUS,&ok);
    if(!ok){char log[4096];glGetShaderInfoLog(s,sizeof(log),NULL,log);fprintf(stderr,"%s\n",log);exit(1);}
    return s;
}
'''
        prelude += '\nstatic const char *vertex_source=' + json.dumps(vertex) + ';\n'
        prelude += 'static const char *fragment_source=' + json.dumps(fragment) + ';\n'
        prelude += 'static GLint program_uniform_location(int p,const char *name) {(void)p;\n'
        prelude += ''.join(
            f'if(!strcmp(name,{json.dumps(name)}))return glGetUniformLocation(program,{json.dumps(uniform)});\n'
            for name, uniform in uniforms.items()
        )
        prelude += 'return -1;}\n'
        scenario = r'''
int main(void) {
    CGLPixelFormatAttribute attrs[]={kCGLPFAOpenGLProfile,(CGLPixelFormatAttribute)kCGLOGLPVersion_3_2_Core,
        kCGLPFAColorSize,(CGLPixelFormatAttribute)24,kCGLPFAAlphaSize,(CGLPixelFormatAttribute)8,0};
    CGLPixelFormatObj format;GLint count;CGLContextObj context;
    require(CGLChoosePixelFormat(attrs,&format,&count)==kCGLNoError,"No offscreen format");
    require(CGLCreateContext(format,NULL,&context)==kCGLNoError,"No offscreen context");
    CGLDestroyPixelFormat(format);CGLSetCurrentContext(context);
    program=glCreateProgram();GLuint vs=shader(GL_VERTEX_SHADER,vertex_source),fs=shader(GL_FRAGMENT_SHADER,fragment_source);
    glAttachShader(program,vs);glAttachShader(program,fs);glLinkProgram(program);
    GLint linked;glGetProgramiv(program,GL_LINK_STATUS,&linked);require(linked,"Link failed");
    GLuint texture,framebuffer,vao;glGenVertexArrays(1,&vao);glBindVertexArray(vao);
    glGenTextures(1,&texture);glBindTexture(GL_TEXTURE_2D,texture);glTexImage2D(GL_TEXTURE_2D,0,GL_SRGB8_ALPHA8,160,120,0,GL_RGBA,GL_UNSIGNED_BYTE,NULL);
    glGenFramebuffers(1,&framebuffer);glBindFramebuffer(GL_FRAMEBUFFER,framebuffer);
    glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,texture,0);
    require(glCheckFramebufferStatus(GL_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE,"Incomplete framebuffer");
    // The left pane spans x=20..80; its right-half drop target must not
    // tint the adjacent pane at x=80..140.
    OSWindow w={.viewport_height=120,.pane_drop_preview={.rectangle={50,10,80,110},.color=0x74b5ff,.active=true}};
    unsigned char pixels[160*120*4];
    for(int enabled=0;enabled<2;enabled++) {
        glDisable(GL_FRAMEBUFFER_SRGB);glClearColor(0,0,0,1);glClear(GL_COLOR_BUFFER_BIT);
        if(enabled)glEnable(GL_FRAMEBUFFER_SRGB);
        draw_pane_drop_preview(&w);
        require((glIsEnabled(GL_FRAMEBUFFER_SRGB)!=0)==(enabled!=0),"Changed sRGB state");
        glReadPixels(0,0,160,120,GL_RGBA,GL_UNSIGNED_BYTE,pixels);
        require(pixels[4*(60*160+65)+2]>30,"Placeholder fill missing");
        require(pixels[4*(60*160+54)+2]>pixels[4*(60*160+65)+2],"Placeholder outline missing");
        require(!pixels[4*(60*160+30)+2],"Placeholder escaped chosen half");
        require(!pixels[4*(60*160+100)+2],"Placeholder covered sibling pane");
    }
    if(getenv("KITTY_PANE_DROP_PREVIEW_RGBA")) {
        FILE *f=fopen(getenv("KITTY_PANE_DROP_PREVIEW_RGBA"),"wb");require(f!=NULL,"Cannot export pixels");
        fwrite(pixels,1,sizeof(pixels),f);fclose(f);
    }
    glDisable(GL_FRAMEBUFFER_SRGB);glClearColor(0,0,0,1);glClear(GL_COLOR_BUFFER_BIT);w.pane_drop_preview.active=false;draw_pane_drop_preview(&w);
    glReadPixels(0,0,160,120,GL_RGBA,GL_UNSIGNED_BYTE,pixels);require(!pixels[4*(60*160+65)+2],"Cancel retained placeholder");
    require(glGetError()==GL_NO_ERROR,"OpenGL error");
    Window panes[] = {{.id=10,.visible=true,.render_data.geometry={10,10,70,110}},
                      {.id=20,.visible=true,.render_data.geometry={80,10,150,110}}};
    Tab tab={.num_windows=2,.windows=panes}; w.tabs=&tab;w.num_tabs=1;
    // Only a started source drag dims its pane. Pending clicks, other panes,
    // hidden sources, release/cancel and stale source IDs remain unchanged.
    for (unsigned scenario=0;scenario<6;scenario++) {
        global_state.window_being_dragged.id=scenario==5?999:10;
        global_state.window_being_dragged.drag_started=scenario!=0 && scenario!=3;
        panes[0].visible=scenario!=4;
        glEnable(GL_FRAMEBUFFER_SRGB);glClearColor(0.1,0.1,0.1,1);glClear(GL_COLOR_BUFFER_BIT);
        glReadPixels(0,0,160,120,GL_RGBA,GL_UNSIGNED_BYTE,pixels);
        unsigned char baseline=pixels[4*(60*160+100)];
        glDisable(GL_FRAMEBUFFER_SRGB);
        draw_pane_drag_source(&w);
        glReadPixels(0,0,160,120,GL_RGBA,GL_UNSIGNED_BYTE,pixels);
        unsigned char *source_pixel=pixels+4*(60*160+40),*sibling_pixel=pixels+4*(60*160+100);
        require(abs(source_pixel[0]-source_pixel[1])<=1 && abs(source_pixel[1]-source_pixel[2])<=1,"Source tint is not gray");
        require(sibling_pixel[0]==baseline,"Drag dimming escaped source pane");
        require((source_pixel[0]>baseline+5)==(scenario==1||scenario==2),"Source drag dimming/restore state wrong");
        require(!glIsEnabled(GL_FRAMEBUFFER_SRGB),"Source dimming changed sRGB state");
    }
    puts("Placeholder pixels: exact region, translucent fill, outline, cancel, sRGB state passed");
    glDeleteProgram(program);glDeleteShader(vs);glDeleteShader(fs);
    glDeleteFramebuffers(1,&framebuffer);glDeleteTextures(1,&texture);glDeleteVertexArrays(1,&vao);
    CGLSetCurrentContext(NULL);CGLDestroyContext(context);return 0;
}
'''
        self.compile_probe(prelude + source[start:end] + source[preview:preview_end] + source[drag_source:drag_source_end] + scenario,
                           ['-framework', 'OpenGL'], 'c')
