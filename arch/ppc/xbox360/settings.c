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

/* Linked after the Forth dictionary (arch/ppc/build.xml), so that the slot
 * does not move it. Not const: its bytes are written into the file after the
 * build, and it is read through a volatile pointer. */
struct xbox360_settings_slot xbox360_settings_slot = { XBOX360_SETTINGS_TAG, { 0 } };

static int
settings_name_char(char c)
{
    return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-';
}

/* Characters allowed in boot-args: enough for flags (-v), names with values
 * (xe_pmapstats=1, debug=0x14e), and paths (rd=/dev/disk0s3). */
static int
settings_args_char(char c)
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
           c == ' ' || c == '-' || c == '_' || c == '=' || c == '.' || c == ',' ||
           c == ':' || c == '/';
}

static int
settings_same(const char *a, unsigned int alen, const char *b)
{
    unsigned int i;

    for (i = 0; i < alen; i++)
        if (b[i] == '\0' || a[i] != b[i])
            return 0;
    return b[alen] == '\0';
}

int
xbox360_settings_parse(const char *slot, unsigned int len, char *boot_args, unsigned int cap)
{
    /* The tag in two parts, so that the file holds its 16 bytes only once: in
     * the slot, where the tool looks for them (XBOX360_SETTINGS_TAG). */
    static const char tag_a[] = "OSX360-";
    static const char tag_b[] = "SETTINGS";
    const char *text;
    unsigned int end, start, i, eq, vlen, value = 0, value_len = 0;
    int have_args = 0;

    if (cap > 0)
        boot_args[0] = '\0';
    if (len != XBOX360_SETTINGS_SLOT_SIZE || cap < XBOX360_SETTINGS_ARGS_SIZE)
        return XBOX360_SETTINGS_BAD_TAG;
    for (i = 0; i < 7; i++)
        if (slot[i] != tag_a[i])
            return XBOX360_SETTINGS_BAD_TAG;
    for (i = 0; i < 8; i++)
        if (slot[7 + i] != tag_b[i])
            return XBOX360_SETTINGS_BAD_TAG;
    if (slot[15] != '\0')
        return XBOX360_SETTINGS_BAD_TAG;

    text = slot + XBOX360_SETTINGS_TAG_SIZE;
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
        for (eq = start; eq < i && settings_name_char(text[eq]); eq++)
            ;
        if (eq == start || eq == i || text[eq] != '=' || eq - start > 31)
            return XBOX360_SETTINGS_LINE;
        if (!settings_same(text + start, eq - start, "boot-args"))
            return XBOX360_SETTINGS_NAME;
        if (have_args)
            return XBOX360_SETTINGS_TWICE;
        have_args = 1;

        vlen = i - (eq + 1);
        if (vlen == 0 || vlen > XBOX360_SETTINGS_ARGS_MAX)
            return XBOX360_SETTINGS_VALUE;
        if (text[eq + 1] == ' ' || text[i - 1] == ' ')
            return XBOX360_SETTINGS_VALUE;
        for (start = eq + 1; start < i; start++) {
            if (!settings_args_char(text[start]))
                return XBOX360_SETTINGS_VALUE;
            if (text[start] == ' ' && text[start - 1] == ' ')
                return XBOX360_SETTINGS_VALUE;
        }
        value = eq + 1;
        value_len = vlen;
    }
    /* Copied only now, so that a slot refused in a later line leaves
     * boot_args empty. */
    for (i = 0; i < value_len; i++)
        boot_args[i] = text[value + i];
    boot_args[value_len] = '\0';
    return XBOX360_SETTINGS_SET;
}

const char *
xbox360_settings_reason(int result)
{
    switch (result) {
    case XBOX360_SETTINGS_EMPTY:    return "empty";
    case XBOX360_SETTINGS_SET:      return "accepted";
    case XBOX360_SETTINGS_BAD_TAG:  return "no tag";
    case XBOX360_SETTINGS_NO_END:   return "text without end";
    case XBOX360_SETTINGS_TAIL:     return "bytes after the end";
    case XBOX360_SETTINGS_BYTE:     return "a byte not allowed";
    case XBOX360_SETTINGS_LINE:     return "a line without name=value";
    case XBOX360_SETTINGS_NAME:     return "a name not known";
    case XBOX360_SETTINGS_TWICE:    return "a name given twice";
    case XBOX360_SETTINGS_VALUE:    return "a value not allowed";
    }
    return "unknown";
}

void
xbox360_settings_apply(void)
{
    static int done;
    const volatile char *src = (const volatile char *)&xbox360_settings_slot;
    char slot[XBOX360_SETTINGS_SLOT_SIZE];
    char args[XBOX360_SETTINGS_ARGS_SIZE];
    char record[XBOX360_SETTINGS_ARGS_SIZE + 48];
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
        printk("Settings in this file ignored (%s): no boot-args\n",
               xbox360_settings_reason(result));
    } else {
        options = find_dev("/options");
        typed = options ? get_property(options, "boot-args", &typed_len) : NULL;
        if (!options) {
            snprintf(record, sizeof(record), "ignored: no /options");
            printk("Settings: no /options, boot-args not set\n");
        } else if (typed && typed_len > 0 && typed[0] != '\0') {
            /* A value typed at the prompt before "mac-boot" wins. */
            snprintf(record, sizeof(record), "kept the prompt's boot-args");
            printk("Settings: boot-args typed at the prompt kept\n");
        } else {
            for (i = 0; args[i] != '\0'; i++)
                ;
            set_property(options, "boot-args", args, i + 1);
            snprintf(record, sizeof(record), "boot-args %s", args);
            printk("Settings: boot-args \"%s\"\n", args);
        }
    }

    chosen = find_dev("/chosen");
    if (chosen) {
        for (i = 0; record[i] != '\0'; i++)
            ;
        set_property(chosen, "xbox360-settings", record, i + 1);
    }
}
