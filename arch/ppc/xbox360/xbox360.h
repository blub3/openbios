/*
 *	<xbox360.h>
 *
 *   Copyright (C) 2026 John Davis
 *
 *   This program is free software; you can redistribute it and/or
 *   modify it under the terms of the GNU General Public License
 *   version 2
 *
 */

#ifndef _H_XBOX360
#define _H_XBOX360

#define XBOX360_RAM_SIZE            0x20000000
#define XBOX360_FB_SIZE             0x1000000 // Direct framebuffer + space for bounce buffer used in XNU (8MB x2, good for 1920x1080x32)
#define XBOX360_FB_BASE             (XBOX360_RAM_SIZE - XBOX360_FB_SIZE)
#define XBOX360_RAM_SIZE_ACTUAL     XBOX360_FB_BASE

#define XBOX360_SMC_BASE            0xEA001000
#define XBOX360_GPU_BASE            0xEC800000

#define XBOX360_IC_PHYS             0x0000020000050000ULL
#define XBOX360_IC_VIRT             0xF0000000

/* Time base. XBOX360_TIMEBASE_FREQ is the firmware's own count: udelay
 * (drivers/timer.c) waits timer_freq / 1000000 whole ticks per microsecond,
 * and the client interface's "milliseconds" (methods.c) divides by it.
 * XBOX360_TIMEBASE_DECLARED is what the device tree tells BootX and Tiger
 * (/cpus/PowerPC,Xenon timebase-frequency). XBOX360_BUS_FREQ is the
 * bus-frequency property, 4 x 50 MHz as declared since the first xbox360
 * build. Documentation/xbox360/timebase.md. */
#define XBOX360_TIMEBASE_FREQ       50000000
/* 3,192,000,000 / 64: libxenon's rate (drivers/ppc/timebase.h, 2011,
 * "preciser frequency"); XeLL and the Linux port declare 50 MHz. The
 * console's clock lost 0.22% against 50 MHz on 2026-12-06. A candidate
 * until a console test measures the drift with it. */
#define XBOX360_TIMEBASE_DECLARED   49875000
#define XBOX360_BUS_FREQ            200000000
#define XBOX360_CPU_FREQ            3200000000
#define XBOX360_CPU_NAME            "PowerPC,Xenon"
#define XBOX360_RAM_TYPE            "GDDR3"

extern unsigned int xbox360_video_width;
extern unsigned int xbox360_video_height;

/* Numbers for the property xbox360-trace in /chosen (ofmem.c, init.c).
 * htab: what the page table area held when the firmware arrived, as
 * [part][kind]; part 0: the first 64 KiB, part 1: the other 192 KiB of the
 * 256 KiB the processor searches; kind 0: entries with the valid bit, kind
 * 1: of those, entries shaped like the ones this firmware writes.
 * evictions: how often hash_page wrote over an entry. ic_*: the interrupt
 * controller's entry (slot at setup, valid entries of its group before,
 * page faults on its page). group_*: the writes into its group. */
extern unsigned int xbox360_trace_htab[2][2];
extern unsigned int xbox360_trace_evictions;
extern unsigned int xbox360_trace_ic_faults;
extern int xbox360_trace_ic_slot_at_setup;
extern int xbox360_trace_ic_group_on_arrival;
extern unsigned int xbox360_trace_group_writes;
extern unsigned int xbox360_trace_group_log[8];
extern unsigned int xbox360_trace_ic_overwriter;
int xbox360_trace_ic_slot(int *valid);

#include "kernel.h"

#endif
