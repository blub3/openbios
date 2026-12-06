/*
 *	<settings.c>
 *
 *   Settings carried in the firmware file: a slot that a tool on the PC fills
 *   (utils/xbox360-settings.py), checked again here at start. Today the only
 *   setting is boot-args, which goes into /options where BootX and the
 *   firmware's own BootX patch read it. An empty or malformed slot changes
 *   nothing. Documentation/xbox360/boot-settings.md.
 *
 *   This program is free software; you can redistribute it and/or
 *   modify it under the terms of the GNU General Public License
 *   version 2
 *
 */

#include "config.h"
#include "libopenbios/bindings.h"
#include "libc/vsprintf.h"
#include "xbox360/settings.h"

/* In a section of its own: the link script (ldscript) puts ".data.*" after
 * every ".data", so the slot and the flag below lie after the Forth
 * dictionary and the rest of the firmware's data, and move none of it; .bss
 * and the heap at _end do not move either. Not const: its bytes are written
 * into the file after the build, and it is read through a volatile pointer. */
#define SETTINGS_DATA __attribute__((section(".data.xbox360_settings")))

struct xbox360_settings_slot xbox360_settings_slot SETTINGS_DATA = { XBOX360_SETTINGS_TAG, { 0 } };

/* Is c one of the characters in set? (c is never zero here.) */
static int
settings_in(const char *set, char c)
{
    for (; *set; set++)
        if (*set == c)
            return 1;
    return 0;
}

#define SETTINGS_LOWER  "abcdefghijklmnopqrstuvwxyz0123456789"
#define SETTINGS_UPPER  "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

int
xbox360_settings_parse(const char *slot, unsigned int len, char *boot_args, unsigned int cap)
{
    /* The tag in two parts, so that the file holds its 16 bytes only once: in
     * the slot, where the tool looks for them (XBOX360_SETTINGS_TAG). */
    static const char tag_a[] = "OSX360-";
    static const char tag_b[] = "SETTINGS";
    /* Names: lower case, digits and '-'. Values: also upper case, and enough
     * punctuation for flags (-v), names with values (xe_pmapstats=1,
     * debug=0x14e) and paths (rd=/dev/disk0s3). */
    static const char name_chars[] = SETTINGS_LOWER "-";
    static const char args_chars[] = SETTINGS_LOWER SETTINGS_UPPER " -_=.,:/";
    const char *text = slot + XBOX360_SETTINGS_TAG_SIZE;
    unsigned int end, start, i, eq, value = 0, value_len = 0;

    if (cap > 0)
        boot_args[0] = '\0';
    if (len != XBOX360_SETTINGS_SLOT_SIZE || cap < XBOX360_SETTINGS_ARGS_SIZE ||
        memcmp(slot, tag_a, 7) != 0 || memcmp(slot + 7, tag_b, 9) != 0)
        return XBOX360_SETTINGS_BAD_TAG;

    for (end = 0; end < XBOX360_SETTINGS_TEXT_SIZE && text[end] != '\0'; end++)
        ;
    if (end == XBOX360_SETTINGS_TEXT_SIZE)
        return XBOX360_SETTINGS_NO_END;
    for (i = end; i < XBOX360_SETTINGS_TEXT_SIZE; i++)
        if (text[i] != '\0')
            return XBOX360_SETTINGS_TAIL;
    if (end == 0)
        return XBOX360_SETTINGS_EMPTY;
    for (i = 0; i < end; i++)
        if (text[i] != '\n' && (text[i] < 0x20 || text[i] > 0x7E))
            return XBOX360_SETTINGS_BYTE;

    /* Lines "name=value", separated by a newline; the last may end in one. */
    for (start = 0; start < end; start = i + 1) {
        for (i = start; i < end && text[i] != '\n'; i++)
            ;
        /* text[start..i) is one line */
        for (eq = start; eq < i && settings_in(name_chars, text[eq]); eq++)
            ;
        if (eq == start || eq == i || text[eq] != '=' || eq - start > 31)
            return XBOX360_SETTINGS_LINE;
        if (eq - start != 9 || memcmp(text + start, "boot-args", 9) != 0)
            return XBOX360_SETTINGS_NAME;
        if (value_len)
            return XBOX360_SETTINGS_TWICE;
        value = eq + 1;
        value_len = i - value;
        if (value_len == 0 || value_len > XBOX360_SETTINGS_ARGS_MAX ||
            text[value] == ' ' || text[i - 1] == ' ')
            return XBOX360_SETTINGS_VALUE;
        for (eq = value; eq < i; eq++)
            if (!settings_in(args_chars, text[eq]) || (text[eq] == ' ' && text[eq - 1] == ' '))
                return XBOX360_SETTINGS_VALUE;
    }
    /* Copied only now, so that a slot refused in a later line leaves
     * boot_args empty. */
    memcpy(boot_args, text + value, value_len);
    boot_args[value_len] = '\0';
    return XBOX360_SETTINGS_SET;
}

const char *
xbox360_settings_reason(int result)
{
    static const char *const reasons[] = {
        "a value not allowed", "a name given twice", "a name not known",
        "a line without name=value", "a byte not allowed", "bytes after the end",
        "text without end", "no tag", "empty", "accepted",
    };

    if (result < XBOX360_SETTINGS_VALUE || result > XBOX360_SETTINGS_SET)
        return "unknown";
    return reasons[result - XBOX360_SETTINGS_VALUE];
}

void
xbox360_settings_apply(void)
{
    static int done SETTINGS_DATA;
    const volatile char *src = (const volatile char *)&xbox360_settings_slot;
    char slot[XBOX360_SETTINGS_SLOT_SIZE];
    char args[XBOX360_SETTINGS_ARGS_SIZE];
    char record[XBOX360_SETTINGS_ARGS_SIZE + 32];
    phandle_t options, chosen;
    char *typed;
    int typed_len = 0;
    unsigned int i;
    int result;

    if (done)
        return;
    done = 1;

    for (i = 0; i < sizeof(slot); i++)
        slot[i] = src[i];
    result = xbox360_settings_parse(slot, sizeof(slot), args, sizeof(args));
    if (result == XBOX360_SETTINGS_EMPTY)
        return;     /* the file as built: nothing printed, nothing set */

    if (result != XBOX360_SETTINGS_SET) {
        snprintf(record, sizeof(record), "ignored: %s", xbox360_settings_reason(result));
    } else if (!(options = find_dev("/options"))) {
        snprintf(record, sizeof(record), "ignored: no /options");
    } else if ((typed = get_property(options, "boot-args", &typed_len)) && typed_len > 0 && typed[0]) {
        /* A value typed at the prompt before "mac-boot" wins. */
        snprintf(record, sizeof(record), "kept the prompt's boot-args");
    } else {
        set_property(options, "boot-args", args, strlen(args) + 1);
        snprintf(record, sizeof(record), "boot-args %s", args);
    }
    printk("Settings: %s\n", record);

    chosen = find_dev("/chosen");
    if (chosen)
        set_property(chosen, "xbox360-settings", record, strlen(record) + 1);
}
