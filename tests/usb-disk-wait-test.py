#!/usr/bin/env python3
"""Host checks for the disk wait (branch firmware/lgr-usbwait).

Part 1 runs usbehci.c's attach_port and the disk wait against a model of the
EHCI root ports with devices plugged in and pulled out on a time line.
Part 2 runs usbmsc.c's readiness steps, the retry and the Apple partition
map test against scripted SCSI answers and disk images.
Part 3 runs usbmsc.c's whole Bulk-Only transport (CBW, data, CSW, clear
halt, reset recovery, REQUEST SENSE) and usb.c's clear_stall against a
model of a USB-SATA bridge: strict about the CBW (Bulk-Only Transport
6.2, 6.6.1), with data toggles, halts, a disk that spins up, and the
faults seen or suspected on the Xbox (W2 of queue 68, 2026-12-13).
No hardware claim: registers, time, transfers and the device tree are
replaced for the host. Run: python3 tests/usb-disk-wait-test.py
"""
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
CC = ['cc', '-std=gnu11', '-Wall', '-Wextra', '-Wno-unused-parameter',
      '-Wno-unused-function', '-Wno-sign-compare', '-Wno-int-to-pointer-cast',
      '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-g']


def cut(text, start, end):
    a = text.index(start)
    return text[a:text.index(end, a)]


def run(name, source):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / f'{name}.c').write_text(source)
        subprocess.run(CC + [str(path / f'{name}.c'), '-o', str(path / name)],
                       check=True)
        subprocess.run([str(path / name)], check=True)


# ---------------------------------------------------------------- part 1
ehci = (root / 'drivers/usbehci.c').read_text()
ehci_src = (cut(ehci, '#define CMD', 'static void clean(') +
            cut(ehci, 'static int is_bulk_storage(', 'int ob_usb_ehci_init(') +
            ehci[ehci.index('/*\n * The disk wait'):])

ehci_pre = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;
enum { FULL_SPEED = 0, LOW_SPEED = 1, HIGH_SPEED = 2 };
typedef enum { OHCI = 0, UHCI = 1, EHCI = 2, XHCI = 3 } hc_type;
typedef struct usbdev usbdev_t;
typedef struct usbdev_hc hci_t;
struct usbdev {
    hci_t *controller;
    int address, hub, port, speed;
    void *data;
    u8 *descriptor, *configuration;
};
struct usbdev_hc { hci_t *next; u32 reg_base; hc_type type;
                   usbdev_t *devices[128]; void *instance; };
typedef struct __attribute__((packed)) {
    u8 bLength, bDescriptorType; u16 bcdUSB;
    u8 bDeviceClass, bDeviceSubClass, bDeviceProtocol, bMaxPacketSize0;
    u16 idVendor, idProduct, bcdDevice;
    u8 iManufacturer, iProduct, iSerialNumber, bNumConfigurations;
} device_descriptor_t;
typedef struct __attribute__((packed)) {
    u8 bLength, bDescriptorType; u16 wTotalLength;
    u8 bNumInterfaces, bConfigurationValue, iConfiguration, bmAttributes, bMaxPower;
} configuration_descriptor_t;
typedef struct __attribute__((packed)) {
    u8 bLength, bDescriptorType, bInterfaceNumber, bAlternateSetting,
       bNumEndpoints, bInterfaceClass, bInterfaceSubClass, bInterfaceProtocol,
       iInterface;
} interface_descriptor_t;
typedef struct { int created, ud_index, map_entries; unsigned int wait_tries, resets; u8 transport_failed, sense[3]; } usbmsc_inst_t;
#define MSC_INST(dev) ((usbmsc_inst_t *)(dev)->data)
/* A big-endian firmware reads little-endian descriptors through this. */
#define __le16_to_cpu(x) ((u16)(x))
struct ehci_qh; struct ehci_td;

/* Time: microseconds; the timebase runs at 50 MHz as on the Xenon. */
static unsigned long long now_us;
unsigned long timer_freq = 50000000;
unsigned long long _get_ticks(void) { now_us += 1; return now_us * 50; }
static void mdelay(int ms) { now_us += (unsigned long long)ms * 1000; }
static long ms(void) { return (long)(now_us / 1000); }

static char log_text[65536];
static int printk(const char *fmt, ...)
{
    char line[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    assert(strlen(log_text) + strlen(line) < sizeof(log_text));
    strcat(log_text, line);
    assert(strlen(line) < 100);      /* the screen has no line wrap */
    return 0;
}
static int count(const char *s)
{
    int n = 0;
    for (const char *p = log_text; (p = strstr(p, s)); p++) n++;
    return n;
}

/* The port model: two controllers of four ports. */
#define PORTS 4
typedef struct {
    long plug, unplug, plug2;    /* ms; connected in [plug, unplug) and from plug2 */
    int speed;                   /* LOW_SPEED, FULL_SPEED or HIGH_SPEED */
    int storage, hub;            /* the class it reports */
    long ready;                  /* ms when its disk answers ready */
    int map;                     /* Apple map entries, 0 none */
    int enum_fails;              /* enumerations that fail first */
    int transport_fails;         /* enumerations whose device fails its transport */
    int detach_on_retry;         /* a retry detaches it */
    u16 vid, pid;
    /* register state and counters */
    int pe, pr, owner, csc, last, resets, attaches;
} port_t;
static port_t P[2][PORTS];
static u32 base[2] = { 0xEA003000, 0xEA005000 };
static int connected(port_t *p)
{
    return (ms() >= p->plug && ms() < p->unplug) || ms() >= p->plug2;
}
static port_t *port_of(volatile unsigned int *a, int *index)
{
    uintptr_t addr = (uintptr_t)a;
    for (int c = 0; c < 2; c++)
        if (addr >= base[c] + 0x44 && addr < base[c] + 0x44 + 4 * PORTS) {
            *index = (addr - base[c] - 0x44) / 4;
            return &P[c][*index];
        }
    assert(!"register outside the port model");
    return NULL;
}
static void settle(port_t *p)
{
    int now = connected(p);
    if (now != p->last) {
        p->csc = 1;
        if (!now) { p->pe = 0; p->owner = 0; }  /* EHCI 4.2.2 */
        p->last = now;
    }
}
static u32 in_le32(volatile unsigned int *a)
{
    int i; port_t *p = port_of(a, &i);
    settle(p);
    u32 v = (1 << 12) | p->owner << 13 | p->pr << 8 | p->pe << 2 | p->csc << 1;
    if (connected(p)) {
        v |= 1;
        if (!p->pe && !p->pr)
            v |= (p->speed == LOW_SPEED ? 1 : 2) << 10;
    }
    return v;
}
static void out_le32(volatile unsigned int *a, u32 v)
{
    int i; port_t *p = port_of(a, &i);
    settle(p);
    if (v & 2) p->csc = 0;                       /* write one to clear */
    if (v & 0x28) assert(!"a change bit other than the connect change was written");
    if (!(v & 4)) p->pe = 0;
    if ((v & (1 << 8)) && !p->pr) { p->pr = 1; p->resets++; }
    else if (!(v & (1 << 8)) && p->pr) {
        p->pr = 0;
        p->pe = connected(p) && p->speed == HIGH_SPEED;
    }
    p->owner = !!(v & (1 << 13));
    assert(v & (1 << 12));                       /* port power stays on */
}

/* The USB core and the storage driver, faked. */
hci_t *usb_hcs;
static hci_t C[3];
static int ud_next;
static port_t *dev_port(usbdev_t *d)
{
    int c = d->controller == &C[0] ? 0 : 1;
    return &P[c][d->port - 1];
}
static void make_disk(usbdev_t *d)
{
    MSC_INST(d)->created = 1;
    MSC_INST(d)->ud_index = ud_next++;
}
void usb_detach_device(hci_t *c, int a)
{
    usbdev_t *d = c->devices[a];
    assert(d);
    free(d->data); free(d->descriptor); free(d->configuration); free(d);
    c->devices[a] = NULL;
}
int usb_attach_device(hci_t *c, int hub, int port1, int speed)
{
    port_t *p = &P[c == &C[0] ? 0 : 1][port1 - 1];
    int a;
    assert(hub == 0 && speed == HIGH_SPEED && p->pe);
    p->attaches++;
    if (p->enum_fails > 0) { p->enum_fails--; return -1; }
    for (a = 1; c->devices[a]; a++) ;
    usbdev_t *d = calloc(1, sizeof(*d));
    d->controller = c; d->address = a; d->hub = 0; d->port = port1; d->speed = speed;
    device_descriptor_t *dd = calloc(1, sizeof(*dd));
    dd->idVendor = p->vid; dd->idProduct = p->pid;
    d->descriptor = (u8 *)dd;
    d->configuration = calloc(1, 32);
    d->configuration[0] = 9;
    interface_descriptor_t *in = (void *)(d->configuration + 9);
    in->bInterfaceClass = p->storage ? 8 : 9;
    in->bInterfaceProtocol = p->storage ? 0x50 : 0;
    c->devices[a] = d;
    if (p->storage) {                 /* usb_msc_init's readiness steps */
        d->data = calloc(1, sizeof(usbmsc_inst_t));
        MSC_INST(d)->ud_index = -1; MSC_INST(d)->map_entries = -2;
        if (p->transport_fails > 0) {  /* two reset recoveries, given up */
            p->transport_fails--;
            MSC_INST(d)->transport_failed = 1;
            mdelay(12000);
        } else if (p->ready <= ms() + 5000) {
            if (p->ready > ms()) now_us = (unsigned long long)p->ready * 1000;
            make_disk(d);
        } else
            mdelay(8000);             /* 50 TEST UNIT READY + 30 starts */
    }
    return a;
}
int usb_msc_disk_state(usbdev_t *d)
{
    if (!d || !d->data) return -1;
    return MSC_INST(d)->created ? 1 : 0;
}
int usb_msc_retry_disk(usbdev_t *d)
{
    port_t *p = dev_port(d);
    MSC_INST(d)->wait_tries++;
    if (MSC_INST(d)->transport_failed) {  /* fails again */
        mdelay(12000);
        return 0;
    }
    if (p->detach_on_retry) {
        usb_detach_device(d->controller, d->address);
        return -1;
    }
    if (p->ready <= ms() + 5000) {
        if (p->ready > ms()) now_us = (unsigned long long)p->ready * 1000;
        make_disk(d);
        return 1;
    }
    mdelay(5000);
    return 0;
}
static int map_reads;
int usb_msc_apple_map(usbdev_t *d)
{
    if (MSC_INST(d)->map_entries == -2) {
        map_reads++;
        MSC_INST(d)->map_entries = dev_port(d)->map;
        if (dev_port(d)->map)
            printk("Apple partition map on ud%d: %d entries\n",
                   MSC_INST(d)->ud_index, dev_port(d)->map);
    }
    return MSC_INST(d)->map_entries;
}
int usb_msc_ud_index(usbdev_t *d)
{
    return usb_msc_disk_state(d) == 1 ? MSC_INST(d)->ud_index : -1;
}
'''

ehci_test = r'''
#define CHECK(x) do { if (!(x)) { fputs(log_text, stderr); \
    fprintf(stderr, "failed: %s (line %d, at %ld ms)\n", #x, __LINE__, ms()); \
    abort(); } } while (0)
static ehci_t E[2];
static void boot(void)
{
    /* Tear down the last case. */
    for (int c = 0; c < 2; c++)
        for (int a = 1; a < 128; a++)
            if (C[c].devices[a]) usb_detach_device(&C[c], a);
    memset(C, 0, sizeof(C)); memset(E, 0, sizeof(E));
    now_us = 0; ud_next = 0; map_reads = 0; log_text[0] = 0;
    for (int c = 0; c < 2; c++) {
        E[c].op = base[c]; E[c].ports = PORTS;
        C[c].instance = &E[c]; C[c].reg_base = base[c]; C[c].type = EHCI;
    }
    C[2].type = OHCI;                /* instance NULL: must never be used */
    C[0].next = &C[1]; C[1].next = &C[2]; usb_hcs = &C[0];
}
static void unplugged(void)
{
    memset(P, 0, sizeof(P));
    for (int c = 0; c < 2; c++)
        for (int i = 0; i < PORTS; i++)
            P[c][i].plug = P[c][i].unplug = P[c][i].plug2 = 1L << 40;
}
static void plug(int c, int i, long at, int speed, int storage, long ready, int map,
                 u16 vid, u16 pid)
{
    port_t *p = &P[c][i];
    p->plug = at; p->unplug = 1L << 40; p->speed = speed; p->storage = storage;
    p->ready = ready; p->map = map; p->vid = vid; p->pid = pid;
}
static void stick(void) { plug(0, 0, 0, HIGH_SPEED, 1, 0, 0, 0x0781, 0x5567); }
static void startup(void)
{
    for (int c = 0; c < 2; c++)
        for (int i = 0; i < PORTS; i++)
            attach_port(&C[c], i);
}
/* "found after N s" counts from the wait's start, which follows the
 * start-up scan (under a second here): so the bounds below are one second
 * lower than the times on the model's clock. */
static long found_after(void)
{
    const char *p = strstr(log_text, "found after ");
    return p ? atol(p + 12) : -1;
}
static void check_count_lines(int expect)
{
    /* "N s left" lines: the seconds to the wait's end, at most 240. With
     * nothing plugged in (expect >= 0) they fall by ten from 120; a plug
     * moves the end (60 s after it), and a blocking retry shows less. */
    int n = 0, last = 130;
    for (const char *p = log_text; (p = strstr(p, "Disk wait: ")); p++) {
        int s;
        if (sscanf(p, "Disk wait: %d s left", &s) == 1) {
            assert(s > 0 && s <= 240);
            if (expect >= 0) assert(s < last && s % 10 == 0 && s <= 120);
            last = s; n++;
        }
    }
    if (expect >= 0) assert(n == expect);
}

int main(void)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    /* 1. The night's case: the stick alone at the start, the disk plugged
     *    in at 23 s on the other controller, ready at 31 s. */
    unplugged(); boot(); stick();
    plug(1, 1, 23000, HIGH_SPEED, 1, 31000, 3, 0x0bda, 0x9201);
    startup();
    CHECK(P[0][0].resets == 1 && P[0][0].attaches == 1);
    ob_usb_ehci_wait_for_disk();
    CHECK(P[0][0].resets == 1);                 /* the stick: no new reset */
    CHECK(P[1][1].resets == 1 && P[1][1].attaches == 1);
    CHECK(count("plug it in now") == 1);
    CHECK(count("ud0 (0781:5567) has no Apple partition map") == 1);
    CHECK(count("Disk wait: ud1 is 0bda:9201 on EHCI ea005000 port 2") == 1);
    CHECK(count("mac-boot tries ud1") == 0);
    CHECK(found_after() >= 30 && found_after() <= 37);
    CHECK(ms() < 40000);
    check_count_lines(-1);
    printf("case 1: found after %ld s, ended at %ld ms\n", found_after(), ms());

    /* 2. Nothing plugged in: the wait ends after 120 s with twelve count lines. */
    unplugged(); boot(); stick(); startup();
    ob_usb_ehci_wait_for_disk();
    CHECK(ms() >= 120000 && ms() < 121000);
    check_count_lines(12);
    CHECK(count("no disk with an Apple partition map or an HFS+ MBR entry in 120 s; going on") == 1);
    CHECK(P[0][0].resets == 1 && map_reads == 1);
    printf("case 2: timeout at %ld ms\n", ms());

    /* 3. The Tiger SSD in its port at the start: no wait. */
    unplugged(); boot(); stick();
    plug(1, 0, 0, HIGH_SPEED, 1, 0, 10, 0x152d, 0x0578);
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(count("plug it in now") == 0 && count("(no wait)") == 1);
    CHECK(count("Disk wait: ud1 is 152d:0578") == 1 && ms() < 1000);
    printf("case 3: no wait, %ld ms\n", ms());

    /* 4. A keyboard (low speed) at 5 s, a full-speed device at 7 s, then
     *    the disk at 10 s: the first two go to OHCI, never enumerated here. */
    unplugged(); boot(); stick();
    plug(0, 2, 5000, LOW_SPEED, 0, 0, 0, 0x045e, 0x0001);
    plug(0, 3, 7000, FULL_SPEED, 0, 0, 0, 0x045e, 0x0002);
    plug(1, 3, 10000, HIGH_SPEED, 1, 10000, 3, 0x0bda, 0x9201);
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(P[0][2].attaches == 0 && P[0][2].owner && P[0][2].resets == 0);
    CHECK(P[0][3].attaches == 0 && P[0][3].owner && P[0][3].resets == 1);
    CHECK(count("EHCI port 4: handed to OHCI") == 1);
    CHECK(found_after() >= 9 && found_after() <= 12);
    printf("case 4: keyboard and full-speed device left to OHCI, disk after %ld s\n",
           found_after());

    /* 5. A contact bounce of 50 ms at 5 s: never enumerated. */
    unplugged(); boot(); stick();
    plug(0, 1, 5000, HIGH_SPEED, 1, 0, 3, 0x0bda, 0x9201);
    P[0][1].unplug = 5050;
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(P[0][1].attaches == 0 && P[0][1].resets == 0);
    printf("case 5: bounce ignored\n");

    /* 6. Enumeration fails twice, then works. */
    unplugged(); boot(); stick();
    plug(0, 1, 3000, HIGH_SPEED, 1, 0, 3, 0x0bda, 0x9201);
    P[0][1].enum_fails = 2;
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(P[0][1].attaches == 3 && count("enumerating again (try 3)") == 1);
    CHECK(found_after() >= 2 && found_after() <= 6);
    printf("case 6: found after %d enumerations\n", P[0][1].attaches);

    /* 7. Enumeration always fails: three more tries, then the full wait. */
    unplugged(); boot(); stick();
    plug(0, 1, 3000, HIGH_SPEED, 1, 0, 3, 0x0bda, 0x9201);
    P[0][1].enum_fails = 1000;
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(P[0][1].attaches == 1 + 3 && ms() >= 120000);
    printf("case 7: gave up after %d enumerations\n", P[0][1].attaches);

    /* 8. Plugged in at 10 s and not ready, pulled out at 30 s, plugged in
     *    again at 40 s, ready at 44 s. */
    unplugged(); boot(); stick();
    plug(0, 1, 10000, HIGH_SPEED, 1, 44000, 3, 0x0bda, 0x9201);
    P[0][1].unplug = 30000; P[0][1].plug2 = 40000;
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(count("port 2: device gone") == 1 && P[0][1].resets == 2);
    CHECK(found_after() >= 43 && found_after() <= 48);  /* counted from the wait's start */
    CHECK(count("Disk wait: ud1 is 0bda:9201") == 1);
    printf("case 8: pulled out and plugged in again, found after %ld s\n",
           found_after());

    /* 9. The disk detaches during a retry: no use of the freed device. */
    unplugged(); boot(); stick();
    plug(0, 1, 2000, HIGH_SPEED, 1, 1L << 30, 3, 0x0bda, 0x9201);
    P[0][1].detach_on_retry = 1;
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(ms() >= 120000 && C[0].devices[2] == NULL);
    printf("case 9: detach during a retry handled\n");

    /* 10. A disk that is not ready for 60 s: retried, found, count lines
     *     still falling although one retry takes 5 s. */
    unplugged(); boot(); stick();
    plug(1, 2, 4000, HIGH_SPEED, 1, 64000, 3, 0x0bda, 0x9201);
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(found_after() >= 63 && found_after() <= 70);
    check_count_lines(-1);
    CHECK(count("not ready; asking again (try 1)") == 1);
    printf("case 10: slow disk found after %ld s\n", found_after());

    /* 11. A second disk with a map at the start that is not ud1: warned. */
    unplugged(); boot();
    plug(0, 0, 0, HIGH_SPEED, 1, 0, 5, 0x152d, 0x0578);   /* SSD first: ud0 */
    plug(1, 0, 0, HIGH_SPEED, 1, 0, 0, 0x0781, 0x5567);   /* stick: ud1 */
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(count("this disk is ud0; mac-boot tries ud1, then BootX on every USB disk") == 1);
    printf("case 11: warning when the map disk is not ud1\n");

    /* 12. A port with a device that failed at the start-up is not reset
     *     again (only ports plugged in during the wait get more tries). */
    unplugged(); boot(); stick();
    plug(0, 2, 0, HIGH_SPEED, 1, 0, 3, 0x1234, 0x5678);
    P[0][2].enum_fails = 1;
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(P[0][2].resets == 1 && P[0][2].attaches == 1 && ms() >= 120000);
    printf("case 12: start-up port left as it was\n");

    /* 13. A disk whose transport fails after reset recovery, twice: its
     *     port is reset and enumerated again; the third time it works. */
    unplugged(); boot(); stick();
    plug(1, 2, 10000, HIGH_SPEED, 1, 0, 3, 0x0bda, 0x9201);
    P[1][2].transport_fails = 2;
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(count("transport failed; resetting port 3\n") == 2);
    CHECK(count("enumerating again (try 2)") == 1 && count("enumerating again (try 3)") == 1);
    CHECK(P[1][2].resets == 3 && P[1][2].attaches == 3);
    CHECK(found_after() >= 30 && found_after() <= 40);
    check_count_lines(-1);
    printf("case 13: two port resets after failed transports, found after %ld s\n",
           found_after());

    /* 14. Plugged in at 115 s, ready at 140 s: the wait gives it 60 s
     *     after the plug (before this branch it ended at 120 s). */
    unplugged(); boot(); stick();
    plug(1, 2, 115000, HIGH_SPEED, 1, 140000, 3, 0x0bda, 0x9201);
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(found_after() >= 139 && found_after() <= 150);
    check_count_lines(-1);
    printf("case 14: plugged in at 115 s, found after %ld s\n", found_after());

    /* 15. A transport that never works, plugged in at 100 s: three port
     *     resets, then retries until 60 s after the last one; never more
     *     than 240 s (a running round may end later). */
    unplugged(); boot(); stick();
    plug(1, 2, 100000, HIGH_SPEED, 1, 0, 3, 0x0bda, 0x9201);
    P[1][2].transport_fails = 1000;
    startup(); ob_usb_ehci_wait_for_disk();
    CHECK(count("resetting port 3") == 3 && P[1][2].attaches == 4);
    CHECK(count("not ready (transport failed); asking again (try 1)") == 1);
    CHECK(count("; going on") == 1 && ms() >= 190000 && ms() < 252000);
    check_count_lines(-1);
    printf("case 15: transport never works: gave up at %ld ms\n", ms());

    boot();
    puts("disk wait tests passed");
    return 0;
}
'''

run('ehci-wait', ehci_pre + ehci_src + ehci_test)

# ---------------------------------------------------------------- part 2
msc = (root / 'drivers/usbmsc.c').read_text()
usb_h = (root / 'drivers/usb.h').read_text()
msc_src = (cut(msc, 'typedef struct {\n\tunsigned char command;\t//0\n\tunsigned char res1;\t//1\n\tunsigned int block;',
               '/**\n * Like readwrite_blocks, but for soft-sectors') +
           cut(msc, 'static int\ntest_unit_ready(usbdev_t *dev)', '//\n// OpenBIOS interface functions.') +
           cut(msc, '/* -1: not a storage device of this driver;',
               'static void\nusb_msc_poll(usbdev_t *dev)\n{'))
msc_pre = r'''
#include <assert.h>
#include <limits.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32;
typedef uint8_t u8;
typedef int8_t s8;
typedef struct usbdev usbdev_t;
struct usbdev { void *data; void (*destroy)(usbdev_t *); };
typedef struct { int unused; } endpoint_t;
''' + cut(usb_h, 'typedef struct {\n\tunsigned int blocksize;', '/* Possible values for quirks field. */') + \
    cut(usb_h, '/* Possible values for ready field. */', 'typedef enum { cbw_direction_data_in') + r'''
typedef enum { cbw_direction_data_in = 0x80, cbw_direction_data_out = 0 } cbw_direction;
enum { MSC_COMMAND_OK = 0, MSC_COMMAND_FAIL, MSC_COMMAND_DETACHED };
#define usb_debug(...) ((void)0)
static const int MAX_CHUNK_BYTES = 4096;   /* as usbmsc.c */
#define __be32_to_cpu(x) __builtin_bswap32(x)
#define __cpu_to_be32(x) __builtin_bswap32(x)
#define __cpu_to_be16(x) __builtin_bswap16(x)
static unsigned long elapsed_ms;
static void mdelay(int ms) { elapsed_ms += ms; }

static char log_text[16384];
static int printk(const char *fmt, ...)
{
    char line[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    assert(strlen(line) < 100);
    strcat(log_text, line);
    return 0;
}
static void usb_msc_destroy(usbdev_t *dev) { (void)dev; }
static int ud_next = 1;
static void usb_msc_create_disk(usbdev_t *dev)
{
    MSC_INST(dev)->usbdisk_created = 1;
    MSC_INST(dev)->ud_index = ud_next++;
}
static void detach(usbdev_t *dev) { free(dev->data); free(dev); }

/* Scripted answers: TEST UNIT READY fails tur_fails times, then answers;
 * a command whose code is in detach_cmd detaches the device. */
static int tur_fails, tur_no_media, rc_fails, detach_cmd = -1, cmds[256];
static int execute_command(usbdev_t *dev, cbw_direction dir, const u8 *cb, int cblen,
                           u8 *buf, int buflen, int residue_ok)
{
    cmds[cb[0]]++;
    if (cb[0] == detach_cmd) { detach(dev); return MSC_COMMAND_DETACHED; }
    switch (cb[0]) {
    case 0x00:
        if (tur_no_media) { MSC_INST(dev)->ready = USB_MSC_NOT_READY; return MSC_COMMAND_OK; }
        if (tur_fails > 0) { tur_fails--; return MSC_COMMAND_FAIL; }
        return MSC_COMMAND_OK;
    case 0x1b:
        return MSC_COMMAND_OK;
    case 0x25: {
        u32 v[2] = { __builtin_bswap32(624951296 - 1), __builtin_bswap32(512) };
        if (rc_fails > 0) { rc_fails--; return MSC_COMMAND_FAIL; }
        assert(buflen == 8);
        memcpy(buf, v, 8);
        return MSC_COMMAND_OK;
    }
    }
    assert(!"unexpected command");
    return MSC_COMMAND_FAIL;
}

/* Disk images for the map test. */
static u8 *img;
static unsigned int img_bs, img_blocks;
static int reads, fail_read_at = -1;
int readwrite_blocks(usbdev_t *dev, int start, int n, cbw_direction dir, u8 *buf)
{
    assert(dir == cbw_direction_data_in && n == 1);
    assert(MSC_INST(dev)->blocksize == img_bs);
    if (reads++ == fail_read_at) { detach(dev); return 1; }
    assert(start >= 0 && (unsigned int)start < img_blocks);
    memcpy(buf, img + (size_t)start * img_bs, img_bs);
    return 0;
}
'''

msc_test = r'''
#define CHECK(x) do { if (!(x)) { fputs(log_text, stderr); \
    fprintf(stderr, "failed: %s (line %d)\n", #x, __LINE__); abort(); } } while (0)
static int count(const char *s)
{
    int n = 0;
    for (const char *p = log_text; (p = strstr(p, s)); p++) n++;
    return n;
}
static usbdev_t *new_dev(unsigned int bs, int created)
{
    usbdev_t *d = calloc(1, sizeof(*d));
    d->destroy = usb_msc_destroy;
    d->data = calloc(1, sizeof(usbmsc_inst_t));
    MSC_INST(d)->blocksize = bs;
    MSC_INST(d)->usbdisk_created = created;
    MSC_INST(d)->ud_index = created ? 1 : -1;
    MSC_INST(d)->map_entries = -2;
    return d;
}
static void reset(void)
{
    log_text[0] = 0; reads = 0; fail_read_at = -1;
    tur_fails = tur_no_media = rc_fails = 0; detach_cmd = -1;
    memset(cmds, 0, sizeof(cmds)); elapsed_ms = 0;
}
static void image(unsigned int bs, unsigned int blocks)
{
    free(img);
    img_bs = bs; img_blocks = blocks;
    img = calloc(blocks, bs);
}
static void put16(u8 *p, unsigned int v) { p[0] = v >> 8; p[1] = v; }
static void put32(u8 *p, unsigned int v) { p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v; }
static void ddm(unsigned int map_bs) { put16(img, 0x4552); put16(img + 2, map_bs); }
static void mbr(unsigned int i, unsigned int type, unsigned int start, unsigned int len)
{
    u8 *e = img + 0x1be + 16 * i;
    e[4] = type;
    for (int k = 0; k < 4; k++) { e[8 + k] = start >> (8 * k); e[12 + k] = len >> (8 * k); }
    img[510] = 0x55; img[511] = 0xAA;
}
static void entry(unsigned int offset, unsigned int n, unsigned int start, unsigned int len,
                  const char *name, const char *type)
{
    u8 *p = img + offset;
    put16(p, 0x504d); put32(p + 4, n); put32(p + 8, start); put32(p + 12, len);
    strncpy((char *)p + 16, name, 32); strncpy((char *)p + 48, type, 32);
}

int main(void)
{
    usbdev_t *d;
    setvbuf(stdout, NULL, _IONBF, 0);

    /* A1: the Leopard disk's layout as the G5 showed it (entry 2 assumed
     * free). */
    reset(); image(512, 16); ddm(512);
    entry(512, 3, 1, 63, "Apple", "Apple_partition_map");
    entry(1024, 3, 64, 262144, "", "Apple_Free");
    entry(1536, 3, 262208, 624880000, "xBox Leopard", "Apple_HFS");
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 3 && reads == 4);
    CHECK(count("Apple partition map on ud1: 3 entries, 512-byte blocks\n") == 1);
    CHECK(count("  1: Apple_partition_map \"Apple\" at 1, 63 blocks (0 MiB)\n") == 1);
    CHECK(count("  2: Apple_Free \"\" at 64, 262144 blocks (128 MiB)\n") == 1);
    CHECK(count("  3: Apple_HFS \"xBox Leopard\" at 262208, 624880000 blocks (305117 MiB)\n") == 1);
    /* A9: asked again, the answer comes from memory. */
    CHECK(usb_msc_apple_map(d) == 3 && reads == 4);
    fputs(log_text, stdout);
    detach(d);

    /* A2: the boot stick: a FAT boot sector, no map. */
    reset(); image(512, 16);
    img[0] = 0xEB; img[1] = 0x3C; img[2] = 0x90; img[510] = 0x55; img[511] = 0xAA;
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 0 && reads == 2 && log_text[0] == 0);
    CHECK(usb_msc_apple_map(d) == 0 && reads == 2);
    detach(d);

    /* A3: a disk with 4096-byte sectors and a map in 512-byte blocks. */
    reset(); image(4096, 8); ddm(4096);
    entry(512, 2, 1, 7, "Apple", "Apple_partition_map");
    entry(1024, 2, 8, 1000, "Tiger", "Apple_HFS");
    d = new_dev(4096, 1);
    CHECK(usb_msc_apple_map(d) == 2);
    CHECK(count("2 entries, 512-byte blocks") == 1 && count("  2: Apple_HFS \"Tiger\" at 8, 1000 blocks") == 1);
    detach(d);

    /* A4: a map in 2048-byte blocks on a 512-byte disk (a CD image). */
    reset(); image(512, 32); ddm(2048);
    entry(2048, 2, 1, 3, "Apple", "Apple_partition_map");
    entry(4096, 2, 4, 1024, "Disc", "Apple_HFS");
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 2 && count("2048-byte blocks") == 1);
    CHECK(count("  2: Apple_HFS \"Disc\" at 4, 1024 blocks (2 MiB)") == 1);
    detach(d);

    /* A5: 4096-byte sectors and a map in 4096-byte blocks. */
    reset(); image(4096, 8); ddm(4096);
    entry(4096, 2, 1, 2, "Apple", "Apple_partition_map");
    entry(8192, 2, 3, 256, "Big", "Apple_HFS");
    d = new_dev(4096, 1);
    CHECK(usb_msc_apple_map(d) == 2 && count("  2: Apple_HFS \"Big\" at 3, 256 blocks (1 MiB)") == 1);
    detach(d);

    /* A6: forty entries: sixteen listed. */
    reset(); image(512, 64); ddm(512);
    for (unsigned int i = 1; i <= 40; i++)
        entry(512 * i, 40, 100 * i, 10, "p", "Apple_Free");
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 40 && reads == 17);
    CHECK(count("  16: Apple_Free") == 1 && count("  17: ") == 0);
    CHECK(count("  (24 entries not shown)\n") == 1);
    detach(d);

    /* A7: entry 3 has no signature: the list stops there. */
    reset(); image(512, 16); ddm(512);
    entry(512, 4, 1, 63, "Apple", "Apple_partition_map");
    entry(1024, 4, 64, 100, "A", "Apple_HFS");
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 4 && count("  3: no entry signature") == 1);
    CHECK(count("  4: ") == 0);
    detach(d);

    /* A8: the second read fails and detaches the device. */
    reset(); image(512, 16); ddm(512);
    entry(512, 3, 1, 63, "Apple", "Apple_partition_map");
    fail_read_at = 1;
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == -1);       /* d is freed: not touched again */
    CHECK(count("read failed while looking for a partition map") == 1);

    /* A10: names with bytes the screen cannot show. */
    reset(); image(512, 16); ddm(512);
    entry(512, 1, 1, 63, "A\x01" "B\x7f" "C", "Apple_partition_map");
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 1 && count("\"A?B?C\"") == 1);
    detach(d);

    /* A11, A12, A13: no node yet; a 256-byte block size; a count of 0. */
    reset(); d = new_dev(512, 0);
    CHECK(usb_msc_apple_map(d) == 0 && reads == 0); detach(d);
    reset(); d = new_dev(256, 1);
    CHECK(usb_msc_apple_map(d) == 0 && reads == 0); detach(d);
    reset(); image(512, 16); ddm(512);
    entry(512, 0, 1, 63, "Apple", "Apple_partition_map");
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 1 && count("1 entries") == 1); detach(d);

    /* M1: one USB disk alone (firmware/onedisk): an MBR with XeLL's FAT32
     * partition first and HFS+ (0xAF) second. Counted as found, from the
     * same two reads as any disk without an Apple map. */
    reset(); image(512, 16);
    mbr(0, 0x0C, 2048, 4194304); mbr(1, 0xAF, 4196352, 620000000);
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 1 && reads == 2);
    CHECK(count("MBR on ud1: entry 2 is HFS+ (0xAF) at 4196352, 620000000 blocks (302734 MiB)\n") == 1);
    CHECK(usb_msc_apple_map(d) == 1 && reads == 2);   /* from memory */
    detach(d);
    /* M2: the boot stick as it is (a FAT boot sector, one FAT32 entry
     * 0x0C): as before this branch, 0 from two reads, nothing shown. */
    reset(); image(512, 16);
    img[0] = 0xEB; img[1] = 0x3C; img[2] = 0x90; mbr(0, 0x0C, 32, 60125184);
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 0 && reads == 2 && log_text[0] == 0);
    detach(d);
    /* M3, M4: an HFS+ entry of length 0; an 0xAF entry without 0x55 0xAA. */
    reset(); image(512, 16); mbr(1, 0xAF, 4096, 0);
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 0 && log_text[0] == 0); detach(d);
    reset(); image(512, 16); mbr(1, 0xAF, 4096, 8192); img[511] = 0;
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 0 && log_text[0] == 0); detach(d);
    /* M5: an Apple map with an MBR in block 0 too (a hybrid disk): the map
     * wins, as in mac-parts; no MBR line. */
    reset(); image(512, 16); ddm(512);
    entry(512, 2, 1, 63, "Apple", "Apple_partition_map");
    entry(1024, 2, 64, 1000, "Leo", "Apple_HFS");
    mbr(1, 0xAF, 64, 1000);
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == 2 && count("MBR on") == 0); detach(d);
    /* M6: 4096-byte sectors: the table from block 0's first 512 bytes. */
    reset(); image(4096, 8); mbr(0, 0x0B, 1, 100); mbr(3, 0xAF, 128, 4096);
    d = new_dev(4096, 1);
    CHECK(usb_msc_apple_map(d) == 1 && count("entry 4 is HFS+ (0xAF) at 128, 4096 blocks (2 MiB)") == 1);
    detach(d);
    /* M7: the first read fails: -1 as before, no MBR line. */
    reset(); image(512, 16); mbr(1, 0xAF, 64, 1000); fail_read_at = 0;
    d = new_dev(512, 1);
    CHECK(usb_msc_apple_map(d) == -1 && count("MBR on") == 0);
    puts("map tests passed");

    /* R1, R2: not ready for 50 tries: START UNIT is sent; ready next time. */
    reset(); d = new_dev(512, 0); tur_fails = 50;
    CHECK(usb_msc_retry_disk(d) == 0 && cmds[0x1b] == 1 && cmds[0x25] == 0);
    CHECK(MSC_INST(d)->wait_tries == 1 && elapsed_ms == 5000);
    CHECK(usb_msc_retry_disk(d) == 1 && MSC_INST(d)->usbdisk_created);
    CHECK(usb_msc_ud_index(d) == ud_next - 1 && cmds[0x25] == 1);
    /* R6: a disk with a node: nothing is sent. */
    memset(cmds, 0, sizeof(cmds));
    CHECK(usb_msc_retry_disk(d) == 1 && cmds[0] == 0);
    detach(d);
    d = calloc(1, sizeof(*d));               /* not a storage device */
    CHECK(usb_msc_disk_state(d) == -1 && usb_msc_retry_disk(d) == -1 && cmds[0] == 0);
    free(d);

    /* R3: READ CAPACITY detaches the device. Before this branch the
     * readiness steps then wrote "not ready" into the freed device. */
    reset(); d = new_dev(512, 0); detach_cmd = 0x25;
    CHECK(usb_msc_retry_disk(d) == -1);
    /* R4, R5: TEST UNIT READY or the START UNIT after it detaches. */
    reset(); d = new_dev(512, 0); detach_cmd = 0x00;
    CHECK(usb_msc_retry_disk(d) == -1);
    reset(); d = new_dev(512, 0); tur_fails = 1000; detach_cmd = 0x1b;
    CHECK(usb_msc_retry_disk(d) == -1);
    /* R7: an empty card reader ("medium not present"): not ready at once. */
    reset(); d = new_dev(512, 0); tur_no_media = 1;
    CHECK(usb_msc_retry_disk(d) == 0 && elapsed_ms == 0 && cmds[0x1b] == 1);
    detach(d);
    /* READ CAPACITY failing 20 times: not ready, device kept. */
    reset(); d = new_dev(512, 0); rc_fails = 20;
    CHECK(usb_msc_retry_disk(d) == 0 && cmds[0x25] == 20 && !MSC_INST(d)->usbdisk_created);
    detach(d);
    puts("retry tests passed");
    free(img);
    return 0;
}
'''

run('msc-wait', msc_pre + msc_src + msc_test)

# ---------------------------------------------------------------- part 3
usb_c = (root / 'drivers/usb.c').read_text()
bulk_timeout = int(re.search(r'#define BULK_TIMEOUT_MS (\d+)', ehci).group(1))
bot_src_a = cut(msc, 'const int DEV_RESET = 0xff;', '//\n// OpenBIOS interface functions.')
bot_src_b = (cut(msc, 'void usb_msc_force_init(usbdev_t *dev, u32 quirks)',
                 '/*\n * For the disk wait (usbehci.c') +
             cut(msc, '/* -1: not a storage device of this driver;',
                 'static unsigned int apm_be16('))
bot_pre = r'''
#include <assert.h>
#include <limits.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;
typedef int8_t s8;
#define __cpu_to_le32(x) (x)
#define __le32_to_cpu(x) (x)
#define __cpu_to_le16(x) (x)
#define __be32_to_cpu(x) __builtin_bswap32(x)
#define __cpu_to_be32(x) __builtin_bswap32(x)
#define __cpu_to_be16(x) __builtin_bswap16(x)
#define HOST_TIMEOUT_MS %d     /* usbehci.c's BULK_TIMEOUT_MS */
#define usb_debug(...) ((void)0)
static long now_ms;
static void mdelay(int ms) { now_ms += ms; }
static void udelay(int us) { (void)us; }
static char log_text[65536];
static int printk(const char *fmt, ...)
{
    char line[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    assert(strlen(line) < 100);
    assert(strlen(log_text) + strlen(line) < sizeof(log_text));
    strcat(log_text, line);
    return 0;
}
''' % bulk_timeout + cut(usb_h, 'typedef enum { host_to_device = 0', 'typedef enum { OHCI = 0') + r'''
struct usbdev_hc {
    int (*bulk)(endpoint_t *ep, int size, u8 *data, int finalize);
    int (*control)(usbdev_t *dev, direction_t dir, int drlen, void *devreq,
                   int dlen, u8 *data);
};
''' + cut(usb_h, 'static inline unsigned char\ngen_bmRequestType',
          '/* default "set address" handler */') + \
    cut(usb_c, 'int\nclear_feature (usbdev_t *dev', '/* returns free address or -1 */') + r'''
void usb_detach_device(hci_t *c, int a);
static void usb_msc_destroy(usbdev_t *dev) { free(dev->data); dev->data = 0; }
static void usb_msc_create_disk(usbdev_t *dev)
{
    MSC_INST(dev)->usbdisk_created = 1;
    MSC_INST(dev)->ud_index = 1;
}
'''
bot_model = r'''
static void usb_msc_poll(usbdev_t *dev) { (void)dev; }

/* The bridge. */
typedef struct {
    int strict;          /* a CBW that is not meaningful: STALL until reset recovery */
    int old_layout;      /* bytes 13 and 14 as the big-endian bitfields sent them */
    int no_toggle_reset; /* CLEAR_FEATURE on an endpoint not halted keeps its toggle */
    int idle_in_stall;   /* an IN with no command: STALL (else NAK) */
    int need_inquiry;    /* commands before an INQUIRY are not meaningful */
    long ready_at;       /* ms: before it, 02/04/01 (becoming ready) */
    long hold_ms;        /* the first command's answer comes this late */
    int in_halt, out_halt, invalid, in_toggle, out_toggle, phase, inquired;
    int held, stopped;
    long hold_until;
    u8 data[64], csw[13], sense[3], last_cbw[31], start_byte4;
    int data_len;
    int cbws, not_meaningful, lost_cbws, bot_resets, clears;
    int stalls_in, stalls_in_not13, stalls_out, timeouts, cmds[256];
} bridge_t;
static bridge_t B;
static void bridge(void) { memset(&B, 0, sizeof(B)); B.strict = 1; }
static void port_reset(void)
{
    B.in_halt = B.out_halt = B.invalid = B.in_toggle = B.out_toggle = 0;
    B.phase = 0;
}
static int cdb_len(u8 op) { return op == 0x25 || op == 0x28 || op == 0x2a ? 10 : 6; }
static void sense(u8 k, u8 asc, u8 ascq) { B.sense[0] = k; B.sense[1] = asc; B.sense[2] = ascq; }

static int take_cbw(const u8 *raw, int size)
{
    u8 c[31], *cb = c + 15, op;
    u32 tag, want, residue, sig = 0x53425355;
    int status = 0, ready;
    assert(size == 31);
    memcpy(c, raw, 31);
    if (B.old_layout) {                  /* bCBWLUN:4, bCBWCBLength:5 on PowerPC */
        c[13] = (u8)(c[13] << 4);
        c[14] = (u8)(c[14] << 3);
    }
    memcpy(B.last_cbw, c, 31);
    B.cbws++;
    op = cb[0];
    if (memcmp(c, "USBC", 4) || (B.strict && (c[13] != 0 || (c[14] & 0xe0) ||
        c[14] != cdb_len(op) || (B.need_inquiry && !B.inquired && op != 0x12)))) {
        B.not_meaningful++;
        B.invalid = 1;                   /* BOT 6.6.1 */
        return 0;
    }
    B.cmds[op]++;
    memcpy(&tag, c + 4, 4);
    memcpy(&want, c + 8, 4);
    B.data_len = 0;
    ready = now_ms >= B.ready_at && !B.stopped;
    switch (op) {
    case 0x12:
        memset(B.data, 0, 36);
        memcpy(B.data + 8, "TOSHIBA MQ01ABD032      ", 24);
        B.data_len = 36; B.inquired = 1;
        break;
    case 0x00:
        if (!ready) { status = 1; sense(2, 4, B.stopped ? 2 : 1); }
        break;
    case 0x03:
        memset(B.data, 0, 18);
        B.data[0] = 0x70; B.data[2] = B.sense[0]; B.data[7] = 10;
        B.data[12] = B.sense[1]; B.data[13] = B.sense[2];
        B.data_len = 18;
        sense(0, 0, 0);
        break;
    case 0x1b:
        B.start_byte4 = cb[4];
        if (cb[4] & 0xf0) { status = 1; sense(5, 0x24, 0); }  /* power condition 8 */
        else B.stopped = !(cb[4] & 1);
        break;
    case 0x25:
        if (!ready) { status = 1; sense(2, 4, 1); break; }
        {
            u32 v[2] = { __builtin_bswap32(624951296 - 1), __builtin_bswap32(512) };
            memcpy(B.data, v, 8);
            B.data_len = 8;
        }
        break;
    default:
        status = 1; sense(5, 0x20, 0);
    }
    residue = want > (u32)B.data_len ? want - B.data_len : 0;
    memcpy(B.csw, &sig, 4); memcpy(B.csw + 4, &tag, 4); memcpy(B.csw + 8, &residue, 4);
    B.csw[12] = status;
    B.phase = (c[12] & 0x80) && want ? 1 : 2;
    if (B.hold_ms && !B.held) { B.held = 1; B.hold_until = now_ms + B.hold_ms; }
    return 0;
}

static int stall_in(int size)
{
    B.in_halt = 1;
    B.stalls_in++;
    if (size != 13) B.stalls_in_not13++;
    return -1;
}

static int fake_bulk(endpoint_t *ep, int size, u8 *data, int finalize)
{
    int n;
    const u8 *src;
    if (ep->direction == OUT) {
        if (B.out_halt || B.invalid) { B.out_halt = 1; B.stalls_out++; return -1; }
        if (ep->toggle != B.out_toggle) { ep->toggle ^= 1; B.lost_cbws++; return 0; }
        ep->toggle ^= 1; B.out_toggle ^= 1;
        assert(B.phase == 0);
        return take_cbw(data, size);
    }
    if (B.in_halt || B.invalid)
        return stall_in(size);
    if (B.phase == 0) {
        if (B.idle_in_stall)
            return stall_in(size);
        now_ms += HOST_TIMEOUT_MS; B.timeouts++;     /* NAK until the host stops */
        return -1;
    }
    if (B.hold_until > now_ms) {
        if (B.hold_until > now_ms + HOST_TIMEOUT_MS) {
            now_ms += HOST_TIMEOUT_MS; B.timeouts++;
            return -1;
        }
        now_ms = B.hold_until;
    }
    if (B.phase == 1) { n = B.data_len < size ? B.data_len : size; src = B.data; }
    else { assert(size >= 13); n = 13; src = B.csw; }
    B.phase = B.phase == 1 ? 2 : 0;
    if (ep->toggle != B.in_toggle) {     /* the host drops it as a repeat */
        B.in_toggle ^= 1;
        now_ms += HOST_TIMEOUT_MS; B.timeouts++;
        return -1;
    }
    memcpy(data, src, n);
    ep->toggle ^= 1; B.in_toggle ^= 1;
    return 0;
}

static int fake_control(usbdev_t *dev, direction_t dir, int drlen, void *devreq,
                        int dlen, u8 *data)
{
    dev_req_t *dr = devreq;
    assert(drlen == 8);
    if (dr->bRequest == GET_MAX_LUN && dr->bmRequestType == 0xa1) {
        assert(dlen == 1);
        data[0] = 0;
        return 0;
    }
    if (dr->bRequest == DEV_RESET && dr->bmRequestType == 0x21) {
        B.bot_resets++; B.invalid = 0; B.phase = 0;   /* toggles, halts stay (BOT 3.1) */
        return 0;
    }
    if (dr->bRequest == CLEAR_FEATURE && dr->bmRequestType == 0x02 &&
        dr->wValue == ENDPOINT_HALT) {
        int in = dr->wIndex == 0x81;
        int *halt = in ? &B.in_halt : &B.out_halt, *tog = in ? &B.in_toggle : &B.out_toggle;
        assert(in || dr->wIndex == 0x02);
        B.clears++;
        if (*halt || !B.no_toggle_reset) *tog = 0;
        *halt = 0;
        return 0;
    }
    assert(!"unexpected control request");
    return -1;
}

static hci_t HC = { fake_bulk, fake_control };
static usbdev_t *the_dev;
static int detaches;
void usb_detach_device(hci_t *c, int a)
{
    usbdev_t *d = the_dev;
    assert(c == &HC && d && d->address == a);
    d->destroy(d);
    free(d);
    the_dev = NULL;
    detaches++;
}
static usbdev_t *plug_dev(void)
{
    usbdev_t *d = calloc(1, sizeof(*d));
    d->controller = &HC; d->address = 2; d->port = 3; d->speed = 2;
    d->num_endp = 3;
    d->endpoints[0] = (endpoint_t){ d, 0, SETUP, 0, 64, CONTROL, 0 };
    d->endpoints[1] = (endpoint_t){ d, 0x81, IN, 0, 512, BULK, 0 };
    d->endpoints[2] = (endpoint_t){ d, 0x02, OUT, 0, 512, BULK, 0 };
    the_dev = d;
    return d;
}

#define CHECK(x) do { if (!(x)) { fputs(log_text, stderr); \
    fprintf(stderr, "failed: %s (line %d)\n", #x, __LINE__); abort(); } } while (0)
static int count(const char *s)
{
    int n = 0;
    for (const char *p = log_text; (p = strstr(p, s)); p++) n++;
    return n;
}
static void fresh(void) { log_text[0] = 0; now_ms = 0; detaches = 0; bridge(); }

int main(void)
{
    usbdev_t *d;
    int cbws;
    setvbuf(stdout, NULL, _IONBF, 0);

    /* B1: W2's photo. The strict bridge gets the CBW bytes the big-endian
     * bitfields made (bCBWCBLength 16 and a reserved bit for every
     * command): it stalls every status read, also after reset recovery;
     * bulk-out never fails; every stalled read but INQUIRY's data phase is
     * the 13-byte CSW (the photo's token 000d0d40). The round now gives up
     * after two reset recoveries instead of 50 TEST UNIT READYs. */
    fresh(); B.old_layout = 1;
    d = plug_dev(); usb_msc_force_init(d, 0);
    CHECK(the_dev == d && usb_msc_disk_state(d) == 0 && MSC_INST(d)->transport_failed);
    CHECK(B.cbws == 3 && B.not_meaningful == 3 && B.stalls_out == 0);
    CHECK(B.stalls_in == 7 && B.stalls_in_not13 == 1 && B.bot_resets == 3);
    CHECK(MSC_INST(d)->resets == 3 && count("reset recovery") == 3 && now_ms == 100);
    /* B8: the wait's retry of such a device: one round, no START UNIT. */
    cbws = B.cbws;
    CHECK(usb_msc_retry_disk(d) == 0 && B.cbws == cbws + 2 && MSC_INST(d)->transport_failed);
    usb_detach_device(&HC, 2);
    printf("B1: the old CBW bytes: %d stalled reads, %d of them the CSW, as in W2's photo\n",
           7, 6);

    /* B2: the same bridge with this branch's bytes and a disk that spins
     * up for 3 s: ready, no stall, no reset. */
    fresh(); B.ready_at = 3000;
    d = plug_dev(); usb_msc_force_init(d, 0);
    CHECK(usb_msc_disk_state(d) == 1 && B.not_meaningful == 0 && B.stalls_in == 0);
    CHECK(MSC_INST(d)->resets == 0 && !MSC_INST(d)->transport_failed);
    CHECK(B.cmds[0x12] == 1 && B.cmds[0x00] == 31 && B.cmds[0x03] == 30);
    CHECK(B.cmds[0x1b] == 1 && B.start_byte4 == 0x01 && B.cmds[0x25] == 1);
    CHECK(MSC_INST(d)->numblocks == 624951296 && MSC_INST(d)->blocksize == 512);
    CHECK(B.last_cbw[13] == 0 && B.last_cbw[14] == 10);   /* READ CAPACITY */
    CHECK(now_ms >= 3000 && now_ms <= 3100 && log_text[0] == 0);
    usb_detach_device(&HC, 2);
    printf("B2: this branch's bytes: ready after %ld ms, START byte 0x%02x\n",
           now_ms, B.start_byte4);

    /* B3: a bridge that takes nothing before an INQUIRY: INQUIRY is first. */
    fresh(); B.need_inquiry = 1;
    d = plug_dev(); usb_msc_force_init(d, 0);
    CHECK(usb_msc_disk_state(d) == 1 && B.not_meaningful == 0);
    usb_detach_device(&HC, 2);
    puts("B3: a bridge that wants INQUIRY first: ready");

    /* B4: the status held 25 s (past two 10 s waits), a bridge that keeps
     * its toggle on CLEAR_FEATURE and stalls an IN with no command: after
     * the reset recovery the bulk-out toggles stay apart, every CBW is
     * dropped, every status read stalls (W2's pattern by another way).
     * The round gives up; the port reset (the disk wait's next step)
     * brings it back. */
    fresh(); B.strict = 0; B.no_toggle_reset = 1; B.idle_in_stall = 1; B.hold_ms = 25000;
    d = plug_dev(); usb_msc_force_init(d, 0);
    CHECK(usb_msc_disk_state(d) == 0 && MSC_INST(d)->transport_failed);
    CHECK(B.lost_cbws == 2 && B.stalls_out == 0 && now_ms < 26000);
    usb_detach_device(&HC, 2);
    port_reset();
    d = plug_dev(); usb_msc_force_init(d, 0);
    CHECK(usb_msc_disk_state(d) == 1 && MSC_INST(d)->resets == 0);
    usb_detach_device(&HC, 2);
    printf("B4: toggles apart after reset recovery: gave up at %ld ms; after a port reset ready\n",
           now_ms);

    /* B5: the status held 8 s: inside this branch's 10 s, no reset. */
    fresh(); B.hold_ms = 8000;
    d = plug_dev(); usb_msc_force_init(d, 0);
    CHECK(usb_msc_disk_state(d) == 1 && MSC_INST(d)->resets == 0 && B.timeouts == 0);
    usb_detach_device(&HC, 2);
    puts("B5: status held 8 s: taken without a reset");

    /* B6: a disk that stays "becoming ready": its sense is kept for the
     * wait's line; the retry sends a real START UNIT (byte 4 = 0x01). */
    fresh(); B.ready_at = 1000000000;
    d = plug_dev(); usb_msc_force_init(d, 0);
    CHECK(usb_msc_disk_state(d) == 0 && !MSC_INST(d)->transport_failed);
    CHECK(MSC_INST(d)->sense[0] == 2 && MSC_INST(d)->sense[1] == 4 && MSC_INST(d)->sense[2] == 1);
    CHECK(usb_msc_retry_disk(d) == 0 && B.cmds[0x1b] == 1 && B.start_byte4 == 0x01);
    usb_detach_device(&HC, 2);
    puts("B6: not ready: sense 2/04/01 kept, START UNIT sent as 0x01");

    /* B7: a disk the bridge stopped (02/04/02 "initializing command
     * required"): the retry's START UNIT starts it; the next round finds
     * it ready. */
    fresh(); B.stopped = 1;
    d = plug_dev(); usb_msc_force_init(d, 0);
    CHECK(usb_msc_disk_state(d) == 0 && MSC_INST(d)->sense[2] == 2);
    CHECK(usb_msc_retry_disk(d) == 0 && !B.stopped);
    CHECK(usb_msc_retry_disk(d) == 1 && usb_msc_disk_state(d) == 1);
    usb_detach_device(&HC, 2);
    puts("B7: a stopped disk: started by the retry, ready the next round");

    puts("bridge tests passed");
    return 0;
}
'''
run('bot-bridge', bot_pre + bot_src_a + bot_model + bot_src_b)
