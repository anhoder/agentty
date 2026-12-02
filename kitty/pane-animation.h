/*
 * Copyright (C) 2026, Kovid Goyal <kovid at kovidgoyal.net>
 * Distributed under terms of the GPL3 license.
 */
#pragma once

#include <math.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef enum {
    PANE_ANIMATION_SPRING,
    PANE_ANIMATION_SMOOTH,
    PANE_ANIMATION_REVEAL,
    PANE_ANIMATION_FOCUS,
    PANE_ANIMATION_SLIDE,
    PANE_ANIMATION_CASCADE,
    PANE_ANIMATION_ELASTIC,
} PaneAnimationStyle;

typedef struct {
    double x, y, width, height;
} PaneAnimationRect;

typedef struct {
    double damping, frequency, sine_coefficient;
} PaneAnimationSpring;

typedef struct {
    uint64_t id;
    PaneAnimationRect from, target;
    PaneAnimationSpring position_spring, size_spring;
    PaneAnimationStyle style;
    PaneAnimationRect source;
    double delay, alpha_from, alpha_to;
    bool retiring, fade;
} PaneAnimationFrame;

typedef struct {
    PaneAnimationFrame *frames, *next_frames;
    size_t count, live_count, capacity;
    uint64_t tab_id, foreground_id, zoomed_id;
    int width, height;
    bool active, content_valid, reuse_content, partial_content, overlapping_content;
    bool stack_layout, capture_previous, capture_content;
    PaneAnimationStyle style;
    double started_at, duration, texture_used_at;
    uint32_t texture_id, framebuffer_id, previous_texture_id;
    int texture_width, texture_height;
} PaneAnimation;

static inline bool
pane_animation_rect_equal(PaneAnimationRect a, PaneAnimationRect b) {
    return a.x == b.x && a.y == b.y && a.width == b.width && a.height == b.height;
}

static inline double
pane_animation_damping(double travel, double percentage, double maximum) {
    double fraction = percentage / 100.;
    if (travel > 0 && maximum > 0) fraction = fmin(fraction, maximum / travel);
    if (!(fraction > 0)) return 1.;
    double logarithm = log(fmin(fraction, 0.999));
    return -logarithm / sqrt(M_PI * M_PI + logarithm * logarithm);
}

// Retain only reasonably sized textures between animations, for at most two
// seconds. Active animations still use the actual viewport size.
#define PANE_ANIMATION_TEXTURE_CACHE_BYTES (64ull * 1024 * 1024)
#define PANE_ANIMATION_TEXTURE_IDLE_SECONDS 2.

static inline PaneAnimationSpring
pane_animation_spring(double damping) {
    double frequency = damping >= 1. ? 0. : sqrt(1. - damping * damping);
    return (PaneAnimationSpring){damping, frequency, frequency > 0. ? damping / frequency : 0.};
}

static inline double
pane_animation_progress(double elapsed, double duration, const PaneAnimationSpring *spring) {
    if (elapsed >= duration) return 1.;
    if (elapsed <= 0) return 0.;
    double t = 12. * elapsed / duration;
    if (spring->damping >= 1.) return 1. - exp(-t) * (1. + t);
    return 1. - exp(-spring->damping * t) *
        (cos(spring->frequency * t) + spring->sine_coefficient * sin(spring->frequency * t));
}

static inline double
pane_animation_ease(double elapsed, double duration) {
    if (elapsed <= 0) return 0.;
    if (elapsed >= duration) return 1.;
    // Normalized exponential ease-out, with exact endpoints and no overshoot.
    return -expm1(-8. * elapsed / duration) / -expm1(-8.);
}

// Delay is a fraction of the total duration, never an added tail.
static inline double
pane_animation_frame_progress(const PaneAnimationFrame *frame, double elapsed, double duration) {
    if (elapsed <= frame->delay * duration) return 0.;
    if (elapsed >= duration) return 1.;
    return pane_animation_ease(elapsed - frame->delay * duration, duration * (1. - frame->delay));
}

static inline double
pane_animation_alpha(const PaneAnimationFrame *frame, double elapsed, double duration) {
    if (!frame->fade) return 1.;
    double p = pane_animation_frame_progress(frame, elapsed, duration);
    return frame->alpha_from + (frame->alpha_to - frame->alpha_from) * p;
}

// Move a sibling completely beyond the nearest edge in its direction away
// from the focused pane. Geometry remains unscaled throughout the flight.
static inline PaneAnimationRect
pane_animation_slide_rect(PaneAnimationRect rect, PaneAnimationRect origin, double width, double height) {
    double dx = rect.x + rect.width / 2. - origin.x - origin.width / 2.;
    double dy = rect.y + rect.height / 2. - origin.y - origin.height / 2.;
    if (fabs(dx) / fmax(1., width) >= fabs(dy) / fmax(1., height))
        rect.x = dx < 0 ? -rect.width : width;
    else rect.y = dy < 0 ? -rect.height : height;
    return rect;
}

static inline double
pane_animation_stagger(PaneAnimationRect rect, PaneAnimationRect origin, double width, double height) {
    double dx = rect.x + rect.width / 2. - origin.x - origin.width / 2.;
    double dy = rect.y + rect.height / 2. - origin.y - origin.height / 2.;
    return .24 * fmin(1., hypot(dx, dy) / fmax(1., hypot(width, height)));
}

static inline double
pane_animation_elastic_progress(double elapsed, double duration, double frequency) {
    if (elapsed <= 0) return 0.;
    if (elapsed >= duration) return 1.;
    double t = elapsed / duration;
    // The endpoint envelope removes the final snap of a truncated spring.
    return 1. - exp(-7. * t) * cos(frequency * t) * (1. - t);
}

static inline PaneAnimationRect
pane_animation_sample(const PaneAnimationFrame *frame, double elapsed, double duration) {
    double p = frame->style == PANE_ANIMATION_SPRING ?
        pane_animation_progress(elapsed, duration, &frame->position_spring) : pane_animation_frame_progress(frame, elapsed, duration);
    double s = frame->style != PANE_ANIMATION_SPRING || frame->position_spring.damping == frame->size_spring.damping ? p :
        pane_animation_progress(elapsed, duration, &frame->size_spring);
    double sx = frame->style == PANE_ANIMATION_ELASTIC ? pane_animation_elastic_progress(elapsed, duration, 11.) : s;
    double sy = frame->style == PANE_ANIMATION_ELASTIC ? pane_animation_elastic_progress(elapsed, duration, 8.) : s;
    PaneAnimationRect a = frame->from, b = frame->target;
    double width = fmax(0., a.width + (b.width - a.width) * sx);
    double height = fmax(0., a.height + (b.height - a.height) * sy);
    double cx = a.x + a.width / 2. + (b.x + b.width / 2. - a.x - a.width / 2.) * p;
    double cy = a.y + a.height / 2. + (b.y + b.height / 2. - a.y - a.height / 2.) * p;
    return (PaneAnimationRect){cx - width / 2., cy - height / 2., width, height};
}

static inline PaneAnimationRect
pane_animation_content_rect(const PaneAnimationFrame *frame, PaneAnimationRect presentation) {
    if (frame->style == PANE_ANIMATION_REVEAL) return frame->target;
    PaneAnimationRect source = frame->retiring ? frame->source : frame->target;
    return (PaneAnimationRect){presentation.x, presentation.y, source.width, source.height};
}

