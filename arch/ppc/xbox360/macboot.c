/*
 * mac-boot's search for BootX (arch/ppc/xbox360/xbox360.fs).
 *
 * With the boot stick and a Mac OS X disk, mac-boot boots
 * "ud1:,\System\Library\CoreServices\BootX" exactly as before: ud1 is the
 * second USB disk found. With one USB disk alone (no stick) there is no
 * ud1; and on a disk with a PC partition table (MBR) BootX sits in a
 * numbered partition, because pc-parts takes entry 0 when no number is
 * given. For these cases the two words here find the first USB disk and
 * partition that holds BootX.
 *
 * This program is free software; you can redistribute it and/or
 * modify it under the terms of the GNU General Public License
 * version 2
 */

#include "config.h"
#include "libopenbios/bindings.h"
#include "libc/vsprintf.h"
#include "libc/string.h"
#include "xbox360/xbox360.h"

/* MACBOOT-SEARCH-BEGIN: tests/mac-boot-search-test.py compiles from here
 * to MACBOOT-SEARCH-END with its own open-dev, read, seek and close-dev. */

#define MACBOOT_BOOTX "\\System\\Library\\CoreServices\\BootX"
#define MACBOOT_DISKS 16	/* ud0 to ud15 */
#define MACBOOT_PARTS 10	/* partitions 0 to 9, as the mkext search */

/* Does a file begin as BootX does? Leopard's BootX (10.5.8) begins with
 * "<CHRP-BOOT>", which the loader takes by the same test
 * (libopenbios/bootinfo_load.c, is_bootinfo); an XCOFF BootX begins with
 * 0x01DF (libopenbios/xcoff_load.c). */
static int macboot_bootx_signature(const unsigned char *head, int len)
{
    if (len >= 10 && !strncasecmp((const char *)head, "<chrp-boot", 10))
        return 1;
    return len >= 2 && head[0] == 0x01 && head[1] == 0xdf;
}

static int macboot_alias(const char *name)
{
    phandle_t aliases = find_dev("/aliases");
    return aliases && get_property(aliases, name, NULL) != NULL;
}

/* Open path, read its first bytes, close it: 1 if it begins as BootX. */
static int macboot_bootx_at(const char *path)
{
    unsigned char head[16];
    ucell ih;
    int len = 0;

    push_str(path);
    fword("open-dev");
    ih = POP();
    if (!ih)
        return 0;
    PUSH(0);
    PUSH(0);
    push_str("seek");
    PUSH(ih);
    fword("$call-method");
    if (POP() == 0) {
        PUSH(pointer2cell(head));
        PUSH(sizeof(head));
        push_str("read");
        PUSH(ih);
        fword("$call-method");
        len = POP();
    }
    PUSH(ih);
    fword("close-dev");
    return len > 0 && macboot_bootx_signature(head, len);
}

/* xbox360-ud1? ( -- flag ): is there a second USB disk? Then mac-boot boots
 * it as before. */
static void macboot_ud1(void)
{
    PUSH(macboot_alias("ud1") ? -1 : 0);
}

static char macboot_command[96];

/* xbox360-find-bootx ( -- cmd-str cmd-len true | false ): "boot <path>" for
 * the first USB disk (ud0, ud1, ...) and partition (none given, then 0 to 9)
 * whose BootX opens and begins as BootX does. Partition 0 of an Apple map is
 * the whole disk and opens without a file; the signature turns it down. */
static void macboot_find(void)
{
    char alias[8], path[80];
    int disk, part;

    for (disk = 0; disk < MACBOOT_DISKS; disk++) {
        snprintf(alias, sizeof(alias), "ud%d", disk);
        if (!macboot_alias(alias))
            break;
        for (part = -1; part < MACBOOT_PARTS; part++) {
            if (part < 0)
                snprintf(path, sizeof(path), "%s:,%s", alias, MACBOOT_BOOTX);
            else
                snprintf(path, sizeof(path), "%s:%d,%s", alias, part,
                         MACBOOT_BOOTX);
            if (macboot_bootx_at(path)) {
                printk("mac-boot: BootX at %s\n", path);
                snprintf(macboot_command, sizeof(macboot_command), "boot %s",
                         path);
                push_str(macboot_command);
                PUSH(-1);
                return;
            }
        }
    }
    printk("mac-boot: no USB disk holds %s\n", MACBOOT_BOOTX);
    PUSH(0);
}

/* MACBOOT-SEARCH-END */

void xbox360_macboot_init(void)
{
    bind_func("xbox360-ud1?", macboot_ud1);
    bind_func("xbox360-find-bootx", macboot_find);
}
