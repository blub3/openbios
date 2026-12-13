/*
 * Polling EHCI control/bulk driver for Xbox 360.
 * SPDX-License-Identifier: GPL-2.0-or-later
 *
 * Scope: directly attached high-speed storage. Low/full-speed root devices
 * are handed to companions. Periodic transfers and hub TTs are not supported.
 * All DMA objects occupy private 128-byte cache lines on Xenon.
 *
 * Branch firmware/lgr-usbwait adds the disk wait at the end of this file:
 * for test files only, never a default.
 */
#include "config.h"
#include <asm/io.h>
#include <libopenbios/bindings.h>
#include <libopenbios/ofmem.h>
#include "libc/byteorder.h"
#include "libc/vsprintf.h"
#include "drivers/usb.h"
#include "usb.h"
#include "pci.h"
#include "timer.h"

#define CMD 0x00
#define STS 0x04
#define INTR 0x08
#define SEGMENT 0x10
#define ASYNC 0x18
#define CF 0x40
#define PORT 0x44
#define RUN 1
#define RESET 2
#define ASE (1 << 5)
#define HALTED (1 << 12)
#define ASS (1 << 15)
#define ACTIVE (1 << 7)
#define ERRORS 0x7c
#define OWNER (1 << 13)
#define CHANGE 0x2a
#define BUFFER_SIZE 16384

struct ehci_td {
    u32 next, alternate, token, buffer[5], high[5];
    u32 padding[19];
};
struct ehci_qh {
    u32 link, endpoint, caps, current;
    u32 next, alternate, token, buffer[5], high[5];
    u32 padding[15];
};
typedef char ehci_td_size_check[sizeof(struct ehci_td) == 128 ? 1 : -1];
typedef char ehci_qh_size_check[sizeof(struct ehci_qh) == 128 ? 1 : -1];

typedef struct {
    u32 op;
    unsigned int ports;
    int failed;
    int traced;
    struct ehci_qh *qh;
    struct ehci_td *td;
    u8 *buffer;
    u32 seen;          /* Ports with a device, handled by attach_port. */
    u32 late;          /* Of those, ports plugged in during the disk wait. */
    u8 tries[16];      /* The disk wait's tries per late port. */
    u32 fail_token;    /* The last failed transfer's token, and where: */
    int fail_where;    /* address << 8 | endpoint; repeats are counted. */
    unsigned int fail_same;
} ehci_t;

/* How long a transfer may stay active. A storage device may hold its status
 * while its disk spins up (Linux waits for it up to the SCSI command's
 * timeout); control transfers keep the 2 s they always had. */
#define CONTROL_TIMEOUT_MS 2000
#define BULK_TIMEOUT_MS 10000

static u32 rd(ehci_t *e, unsigned int offset)
{
    return in_le32((volatile unsigned int *)(e->op + offset));
}
static void wr(ehci_t *e, unsigned int offset, u32 value)
{
    out_le32((volatile unsigned int *)(e->op + offset), value);
}
static int wait_bits(ehci_t *e, unsigned int offset, u32 mask, u32 value)
{
    int i;
    for (i = 0; i < 1000; i++) {
        if ((rd(e, offset) & mask) == value)
            return 0;
        mdelay(1);
    }
    return -1;
}
static void clean(void *p, unsigned int size)
{
    unsigned int i;
    for (i = 0; i < size; i += 128)
        __asm__ volatile("dcbf 0,%0" : : "r"((char *)p + i) : "memory");
    __asm__ volatile("sync" : : : "memory");
}
static void invalidate(void *p, unsigned int size)
{
    /* These private cache lines were flushed before DMA submission and are
     * only read by the CPU until the schedule stops. No dirty CPU data can
     * overwrite a DMA result, so writeback-and-invalidate is safe here too.
     * Avoid the invalidate-only instruction in this Xenon bring-up path.
     */
    clean(p, size);
}
static void *dma_alloc(unsigned int size)
{
    void *p = NULL;
    if (ofmem_posix_memalign(&p, 128, size))
        return NULL;
    memset(p, 0, size);
    return p;
}

/* One qTD on a self-linked asynchronous QH. Return actual byte count.
 * DMA allocations remain pinned if the controller cannot be stopped. */
static int transfer(usbdev_t *dev, int endpoint, int packet, int pid,
                    int toggle, void *data, int size)
{
    ehci_t *e = dev->controller->instance;
    struct ehci_qh *qh = e->qh;
    struct ehci_td *td = e->td;
    u32 address, token = ACTIVE;
    int i, result = -1;
    int limit = (endpoint & 15) ? BULK_TIMEOUT_MS : CONTROL_TIMEOUT_MS;
    if (e->failed || size < 0 || size > BUFFER_SIZE || packet <= 0)
        return -1;
    if (!e->traced) printk("EHCI first transfer: preparing DMA\n");
    memset(qh, 0, sizeof(*qh));
    memset(td, 0, sizeof(*td));
    memset(e->buffer, 0, BUFFER_SIZE);
    if (size && pid != 1)
        memcpy(e->buffer, data, size);
    address = virt_to_phys(e->buffer);
    td->next = td->alternate = __cpu_to_le32(1);
    td->token = __cpu_to_le32(((u32)toggle << 31) | ((u32)size << 16) |
                            (3 << 10) | (pid << 8) | ACTIVE);
    td->buffer[0] = __cpu_to_le32(address);
    for (i = 1; i < 5; i++)
        td->buffer[i] = __cpu_to_le32((address & ~4095U) + i * 4096);
    qh->link = __cpu_to_le32(virt_to_phys(qh) | 2);
    qh->endpoint = __cpu_to_le32(dev->address | ((endpoint & 15) << 8) |
                       (2 << 12) | (1 << 14) | (1 << 15) | (packet << 16));
    qh->caps = __cpu_to_le32(1U << 30);
    qh->next = __cpu_to_le32(virt_to_phys(td));
    qh->alternate = __cpu_to_le32(1);
    if (!e->traced) printk("EHCI first transfer: flushing DMA\n");
    clean(e->buffer, BUFFER_SIZE);
    clean(td, sizeof(*td));
    clean(qh, sizeof(*qh));
    if (!e->traced) printk("EHCI first transfer: starting schedule\n");
    wr(e, ASYNC, virt_to_phys(qh));
    wr(e, CMD, rd(e, CMD) | ASE);
    if (wait_bits(e, STS, ASS, ASS))
        goto stop;
    if (!e->traced) printk("EHCI first transfer: polling completion\n");
    for (i = 0; i < limit; i++) {
        invalidate(td, sizeof(*td));
        token = __le32_to_cpu(td->token);
        if (!(token & ACTIVE))
            break;
        if (rd(e, STS) & (1 << 4)) /* Host system error. */
            break;
        mdelay(1);
    }
    if (!(token & (ACTIVE | ERRORS)))
        result = size - ((token >> 16) & 0x7fff);
stop:
    wr(e, CMD, rd(e, CMD) & ~ASE);
    if (wait_bits(e, STS, ASS, 0)) {
        e->failed = 1;
        wr(e, CMD, rd(e, CMD) & ~RUN);
        wait_bits(e, STS, HALTED, HALTED);
        printk("EHCI: schedule stop timed out; controller disabled\n");
        return -1;
    }
    if (result >= 0 && pid == 1 && result) {
        invalidate(e->buffer, BUFFER_SIZE);
        memcpy(data, e->buffer, result);
    }
    if (result < 0) {
        /* The same failure again is counted, not printed: the screen has
         * room for about 90 lines and clears when full. */
        int where = dev->address << 8 | (endpoint & 0xff);
        if (where == e->fail_where && token == e->fail_token) {
            e->fail_same++;
            if (!(e->fail_same & (e->fail_same - 1)))  /* 2, 3, 5, 9, 17, ... */
                printk("EHCI %08x address %d ep %d: token=%08x again (%u times)\n",
                       dev->controller->reg_base, dev->address, endpoint,
                       token, e->fail_same + 1);
        } else {
            e->fail_where = where;
            e->fail_token = token;
            e->fail_same = 0;
            printk("EHCI %08x address %d ep %d: transfer failed token=%08x\n",
                   dev->controller->reg_base, dev->address, endpoint, token);
        }
    }
    if (!e->traced) printk("EHCI first transfer: result=%d\n", result);
    e->traced = 1;
    return result;
}

static int control(usbdev_t *dev, direction_t dir, int reqsize, void *req,
                   int size, u8 *data)
{
    int done = 0, toggle = 1;
    int packet = dev->endpoints[0].maxpacketsize;
    if (dev->speed != HIGH_SPEED || reqsize != 8 || size < 0)
        return -1;
    if (transfer(dev, 0, packet, 2, 0, req, 8) != 8)
        return -1;
    while (done < size) {
        int count = MIN(packet, size - done);
        int actual = transfer(dev, 0, packet, dir == IN ? 1 : 0,
                              toggle, data + done, count);
        if (actual < 0 || (dir != IN && actual != count))
            return -1;
        done += actual;
        toggle ^= 1;
        if (actual < count)
            break;
    }
    return transfer(dev, 0, packet, size && dir == IN ? 0 : 1,
                    1, NULL, 0) < 0 ? -1 : 0;
}

static int bulk(endpoint_t *ep, int size, u8 *data, int finalize)
{
    int done = 0;
    if (size < 0 || ep->maxpacketsize != 512)
        return -1;
    do {
        int count = MIN(BUFFER_SIZE, size - done);
        int actual = transfer(ep->dev, ep->endpoint, ep->maxpacketsize,
                              ep->direction == IN ? 1 : 0, !!ep->toggle,
                              data ? data + done : NULL, count);
        int packets;
        if (actual < 0)
            return -1;
        packets = (actual + ep->maxpacketsize - 1) / ep->maxpacketsize;
        if (!actual || (actual < count && !(actual % ep->maxpacketsize)))
            packets++; /* terminating short zero-length packet */
        ep->toggle = (!!ep->toggle) ^ (packets & 1);
        done += actual;
        if (actual < count)
            return 0; /* USB core expects zero on successful short transfers. */
    } while (done < size);
    if (finalize && size && !(size % ep->maxpacketsize) && ep->direction == OUT) {
        if (transfer(ep->dev, ep->endpoint, 512, 0, !!ep->toggle, NULL, 0) < 0)
            return -1;
        ep->toggle = !ep->toggle;
    }
    return 0;
}

static void start(hci_t *c) { ehci_t *e = c->instance; wr(e, CMD, rd(e, CMD) | RUN); }
static void stop(hci_t *c) { ehci_t *e = c->instance; wr(e, CMD, rd(e, CMD) & ~RUN); }
static void reset(hci_t *c)
{
    ehci_t *e = c->instance;
    stop(c);
    if (wait_bits(e, STS, HALTED, HALTED)) { e->failed = 1; return; }
    wr(e, CMD, RESET);
    if (wait_bits(e, CMD, RESET, 0)) e->failed = 1;
}
static void shutdown(hci_t *c)
{
    ehci_t *e = c->instance;
    int i;
    stop(c);
    if (wait_bits(e, STS, HALTED, HALTED))
        panic("EHCI failed to halt before OS handoff");
    for (i = 1; i < 128; i++)
        if (c->devices[i]) usb_detach_device(c, i);
    wr(e, CF, 0);
    detach_controller(c);
    free(e->qh); free(e->td); free(e->buffer); free(e); free(c);
}
static int is_bulk_storage(usbdev_t *dev)
{
    configuration_descriptor_t *cd = (void *)dev->configuration;
    interface_descriptor_t *iface = (void *)((u8 *)cd + cd->bLength);
    return iface->bInterfaceClass == 8 && iface->bInterfaceProtocol == 0x50;
}
static int storage_only(usbdev_t *dev)
{
    if (is_bulk_storage(dev))
        return 0;
    device_descriptor_t *dd = (void *)dev->descriptor;
    configuration_descriptor_t *cd = (void *)dev->configuration;
    interface_descriptor_t *iface = (void *)((u8 *)cd + cd->bLength);
    printk("EHCI address %d: %04x:%04x class=%02x interface=%02x/%02x/%02x; needs OHCI\n",
           dev->address, __le16_to_cpu(dd->idVendor), __le16_to_cpu(dd->idProduct),
           dd->bDeviceClass, iface->bInterfaceClass, iface->bInterfaceSubClass,
           iface->bInterfaceProtocol);
    return -1;
}
static void port_write(ehci_t *e, int port, u32 clear, u32 set)
{
    unsigned int reg = PORT + 4 * port;
    wr(e, reg, (rd(e, reg) & ~(CHANGE | clear)) | set);
}
static void release_unsupported(hci_t *c, int port, int address)
{
    ehci_t *e = c->instance;
    usbdev_t *dev = address >= 0 ? c->devices[address] : NULL;
    /* A successful address assignment does not mean we have a class driver.
     * Unsupported high-speed devices (including hubs) must be reset and
     * enumerated by the companion, rather than left stranded on EHCI.
     * Do not reroute a controller with a failed/still-active DMA schedule.
     */
    if (!dev || e->failed || is_bulk_storage(dev))
        return;
    usb_detach_device(c, address);
    port_write(e, port, 1 << 2, OWNER);
    mdelay(100);
    printk("EHCI port %d: unsupported device handed to OHCI\n", port + 1);
}
/* Reset the port and enumerate its device: the start-up scan's steps, also
 * used by the disk wait. Returns the device's address, or -1. */
static int attach_port(hci_t *c, int port)
{
    ehci_t *e = c->instance;
    u32 status = rd(e, PORT + 4 * port);
    int address;
    if (!(status & 1) || (status & OWNER)) return -1;
    e->seen |= 1U << port;
    if ((status & (3 << 10)) == (1 << 10)) {
        port_write(e, port, 0, OWNER);
        return -1;
    }
    port_write(e, port, 1 << 2, 1 << 8);
    mdelay(50);
    port_write(e, port, 1 << 8, 0);
    if (wait_bits(e, PORT + 4 * port, 1 << 8, 0)) {
        printk("EHCI port %d: reset timeout\n", port + 1);
        return -1;
    }
    mdelay(20);
    status = rd(e, PORT + 4 * port);
    if (!(status & 1)) return -1;
    if (!(status & 4)) {
        port_write(e, port, 0, OWNER);
        printk("EHCI port %d: handed to OHCI\n", port + 1);
        return -1;
    }
    printk("EHCI port %d: high-speed device\n", port + 1);
    address = usb_attach_device(c, 0, port + 1, HIGH_SPEED);
    if (address < 0) {
        printk("EHCI port %d: enumeration failed\n", port + 1);
        return -1;
    }
    release_unsupported(c, port, address);
    return c->devices[address] ? address : -1;
}
int ob_usb_ehci_init(const char *path, uint32_t pci)
{
    u32 bar = pci_config_read32(pci, PCI_BASE_ADDR_0) & ~15U;
    u32 cap, params;
    ehci_t *e;
    hci_t *c;
    int port;
    (void)path;
    pci_config_write16(pci, PCI_COMMAND, pci_config_read16(pci, PCI_COMMAND) |
                       PCI_COMMAND_BUS_MASTER | PCI_COMMAND_MEMORY);
    cap = in_le32((volatile unsigned int *)bar);
    if (cap == ~0U || (cap & 0xff) < 0x10 || (cap & 3)) return -1;
    params = in_le32((volatile unsigned int *)(bar + 4));
    e = malloc(sizeof(*e));
    if (!e) return -1;
    memset(e, 0, sizeof(*e));
    e->op = bar + (cap & 0xff);
    e->ports = params & 15;
    e->qh = dma_alloc(sizeof(*e->qh));
    e->td = dma_alloc(sizeof(*e->td));
    e->buffer = dma_alloc(BUFFER_SIZE);
    if (!e->qh || !e->td || !e->buffer) {
        free(e->qh); free(e->td); free(e->buffer); free(e); return -1;
    }
    c = new_controller();
    if (!c) { free(e->qh); free(e->td); free(e->buffer); free(e); return -1; }
    c->instance = e; c->reg_base = bar; c->type = EHCI;
    c->start = start; c->stop = stop; c->reset = reset; c->init = start;
    c->shutdown = shutdown; c->control = control; c->bulk = bulk;
    c->set_address = generic_set_address; c->finish_device_config = storage_only;
    reset(c);
    if (e->failed) { shutdown(c); return -1; }
    wr(e, INTR, 0);
    wr(e, SEGMENT, 0);
    wr(e, CMD, (8 << 16) | RUN);
    if (wait_bits(e, STS, HALTED, 0)) { shutdown(c); return -1; }
    wr(e, CF, 1);
    for (port = 0; port < e->ports; port++)
        if (params & (1 << 4)) port_write(e, port, 0, 1 << 12);
    mdelay(100);
    printk("EHCI %08x: %u ports, direct high-speed storage enabled\n", bar, e->ports);
    for (port = 0; port < e->ports; port++)
        attach_port(c, port);
    return 0;
}

/*
 * The disk wait (branch firmware/lgr-usbwait; test files only, never a
 * default). XeLL tests a USB disk once, at its start, and a disk that fails
 * that test stops XeLL's reads from every USB device. So the owner starts
 * with the boot stick alone and plugs the disk in when this asks for it,
 * after XeLL has handed over. Called once, after the start-up scan
 * (ob_usb_init_pending). The wait ends when a disk with an Apple partition
 * map has a node, or after DISK_WAIT_SECONDS; then the start goes on as
 * before.
 *
 * Ports that had a device at the start-up scan (the stick) are never reset
 * here; their devices only get the map test, which reads up to three
 * blocks. Nothing is ever written.
 */
#define DISK_WAIT_SECONDS 120
#define DISK_WAIT_STEP 10        /* seconds between the count's lines */
#define DISK_WAIT_PORT_TRIES 3   /* enumerations of a late port */
#define DISK_WAIT_AFTER_PLUG 60  /* a disk plugged in late gets at least this */
#define DISK_WAIT_MAX 240        /* and the wait never takes longer */

extern hci_t *usb_hcs;
extern unsigned long timer_freq;
unsigned long long _get_ticks(void);  /* arch/ppc/timebase.S */

static unsigned int seconds_since(unsigned long long start)
{
    unsigned long long t = _get_ticks() - start;
    unsigned int s = 0;
    while (t >= timer_freq && s < 100000) {  /* no 64-bit division */
        t -= timer_freq;
        s++;
    }
    return s;
}

/* Seconds until when, rounded up. */
static unsigned int seconds_until(unsigned long long when)
{
    unsigned long long now = _get_ticks();
    unsigned int s = 0;
    if (when <= now)
        return 0;
    when -= now;
    while (when && s < 100000) {         /* no 64-bit division */
        when = when > timer_freq ? when - timer_freq : 0;
        s++;
    }
    return s;
}

/* A plug or a port reset during the wait: the disk gets its time. */
static unsigned long long wait_extend;
static void extend_wait(void)
{
    wait_extend = _get_ticks() +
                  (unsigned long long)DISK_WAIT_AFTER_PLUG * timer_freq;
}

static usbdev_t *port_device(hci_t *c, int port)
{
    int i;
    for (i = 1; i < 128; i++)
        if (c->devices[i] && c->devices[i]->hub == 0 &&
            c->devices[i]->port == port + 1)
            return c->devices[i];
    return NULL;
}

/* New devices on ports that had none, and ports whose device went away. */
static void wait_ports(hci_t *c)
{
    ehci_t *e = c->instance;
    int port;
    for (port = 0; port < (int)e->ports && !e->failed; port++) {
        u32 bit = 1U << port, status = rd(e, PORT + 4 * port);
        usbdev_t *dev;
        if (status & OWNER)
            continue;                    /* the companion's port */
        if (e->seen & bit) {
            if (!(status & 1)) {
                e->seen &= ~bit;
                e->late &= ~bit;
                dev = port_device(c, port);
                printk("Disk wait: EHCI %08x port %d: device gone\n",
                       c->reg_base, port + 1);
                if (dev && usb_msc_disk_state(dev) != 1)
                    usb_detach_device(c, dev->address);
            } else if ((e->late & bit) && !port_device(c, port) &&
                       e->tries[port] < DISK_WAIT_PORT_TRIES) {
                e->tries[port]++;
                printk("Disk wait: EHCI %08x port %d: enumerating again (try %d)\n",
                       c->reg_base, port + 1, e->tries[port] + 1);
                mdelay(500);
                extend_wait();
                attach_port(c, port);
            }
            continue;
        }
        if (!(status & 1))
            continue;
        mdelay(100);                     /* debounce, USB 2.0 7.1.7.3 */
        if (!(rd(e, PORT + 4 * port) & 1))
            continue;
        port_write(e, port, 0, 1 << 1);  /* clear its connect change */
        e->late |= bit;
        e->tries[port] = 0;
        printk("Disk wait: EHCI %08x port %d: device plugged in\n",
               c->reg_base, port + 1);
        extend_wait();
        attach_port(c, port);
    }
}

/* Storage that enumerated but had no ready disk: ask it again. A device on
 * a late port whose status phase failed even after reset recovery gets a
 * port reset instead: it is detached here, and wait_ports enumerates its
 * port again (up to DISK_WAIT_PORT_TRIES times). */
static void wait_ready(hci_t *c)
{
    ehci_t *e = c->instance;
    int i;
    for (i = 1; i < 128; i++) {
        usbdev_t *dev = c->devices[i];
        usbmsc_inst_t *msc;
        unsigned int tries;
        char why[24] = "";
        int port;
        if (!dev || usb_msc_disk_state(dev) != 0)
            continue;
        msc = MSC_INST(dev);
        port = dev->hub == 0 ? dev->port - 1 : -1;
        if (msc->transport_failed && port >= 0 && port < 16 &&
            (e->late & (1U << port)) && e->tries[port] < DISK_WAIT_PORT_TRIES) {
            printk("Disk wait: USB storage at EHCI address %d: transport "
                   "failed; resetting port %d\n", i, port + 1);
            usb_detach_device(c, i);
            continue;
        }
        if (msc->transport_failed)
            snprintf(why, sizeof(why), " (transport failed)");
        else if (msc->sense[0])
            snprintf(why, sizeof(why), " (sense %x/%02x/%02x)",
                     msc->sense[0], msc->sense[1], msc->sense[2]);
        tries = msc->wait_tries;
        if (!(tries & (tries - 1)))      /* 1st, 2nd, 3rd, 5th, 9th, ... */
            printk("Disk wait: USB storage at EHCI address %d not ready%s; "
                   "asking again (try %u)\n", i, why, tries + 1);
        usb_msc_retry_disk(dev);         /* may free dev */
    }
}

/* A disk with a node and an Apple partition map (or an MBR with an HFS+
 * entry), listed when found. */
static int wait_found(unsigned long long start, int waited)
{
    hci_t *c;
    int i;
    for (c = usb_hcs; c; c = c->next) {
        if (c->type != EHCI)
            continue;
        for (i = 1; i < 128; i++) {
            usbdev_t *dev = c->devices[i];
            device_descriptor_t *dd;
            int ud, entries;
            if (!dev || usb_msc_disk_state(dev) != 1 ||
                MSC_INST(dev)->map_entries != -2)
                continue;
            dd = (void *)dev->descriptor;
            ud = usb_msc_ud_index(dev);
            entries = usb_msc_apple_map(dev);  /* may free dev */
            if (entries <= 0) {
                if (!entries)
                    printk("Disk wait: ud%d (%04x:%04x) has no Apple partition map\n",
                           ud, __le16_to_cpu(dd->idVendor),
                           __le16_to_cpu(dd->idProduct));
                continue;
            }
            printk("Disk wait: ud%d is %04x:%04x on EHCI %08x port %d, found after %u s%s\n",
                   ud, __le16_to_cpu(dd->idVendor), __le16_to_cpu(dd->idProduct),
                   c->reg_base, dev->port, waited ? seconds_since(start) : 0,
                   waited ? "" : " (no wait)");
            if (ud != 1)
                printk("Disk wait: this disk is ud%d; mac-boot tries ud1, then BootX on every USB disk\n", ud);
            return 1;
        }
    }
    return 0;
}

void ob_usb_ehci_wait_for_disk(void)
{
    unsigned long long start, now, limit, next;
    unsigned int shown = 0;
    hci_t *c;
    int ehci = 0;
    for (c = usb_hcs; c; c = c->next)
        ehci += c->type == EHCI;
    start = _get_ticks();
    if (!ehci || wait_found(start, 0))
        return;
    printk("Disk wait: waiting for a USB disk with an Apple partition map or an HFS+ MBR entry: plug it in now\n");
    wait_extend = 0;
    next = start;
    for (;;) {
        /* 120 s, or 60 s after the last plug or port reset; never more
         * than 240 s. */
        limit = start + (unsigned long long)DISK_WAIT_SECONDS * timer_freq;
        if (wait_extend > limit)
            limit = wait_extend;
        if (limit > start + (unsigned long long)DISK_WAIT_MAX * timer_freq)
            limit = start + (unsigned long long)DISK_WAIT_MAX * timer_freq;
        now = _get_ticks();
        if (now >= limit)
            break;
        if (now >= next) {
            while (now >= next) {
                shown += DISK_WAIT_STEP;
                next = start + (unsigned long long)shown * timer_freq;
            }
            printk("Disk wait: %u s left\n", seconds_until(limit));
        }
        for (c = usb_hcs; c; c = c->next)
            if (c->type == EHCI)
                wait_ports(c);
        for (c = usb_hcs; c; c = c->next)
            if (c->type == EHCI)
                wait_ready(c);
        if (wait_found(start, 1))
            return;
        mdelay(100);
    }
    printk("Disk wait: no disk with an Apple partition map or an HFS+ MBR entry in %u s; going on\n",
           seconds_since(start));
}
