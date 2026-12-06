/*
 *	<settings.h>
 *
 *   Settings carried in the firmware file (Documentation/xbox360/boot-settings.md).
 *
 *   This program is free software; you can redistribute it and/or
 *   modify it under the terms of the GNU General Public License
 *   version 2
 *
 */

#ifndef _H_XBOX360_SETTINGS
#define _H_XBOX360_SETTINGS

/* The slot: a tag, then the settings text, zero-padded. Built empty. A tool on
 * the PC (utils/xbox360-settings.py) finds the tag in the file and writes the
 * text; the firmware checks it again at start. */
#define XBOX360_SETTINGS_TAG        "OSX360-SETTINGS"   /* 15 characters and the zero: 16 bytes */
#define XBOX360_SETTINGS_TAG_SIZE   16
#define XBOX360_SETTINGS_TEXT_SIZE  240
#define XBOX360_SETTINGS_SLOT_SIZE  (XBOX360_SETTINGS_TAG_SIZE + XBOX360_SETTINGS_TEXT_SIZE)

/* The longest boot-args value, and the size of a buffer for it. */
#define XBOX360_SETTINGS_ARGS_MAX   127
#define XBOX360_SETTINGS_ARGS_SIZE  (XBOX360_SETTINGS_ARGS_MAX + 1)

struct xbox360_settings_slot {
    char tag[XBOX360_SETTINGS_TAG_SIZE];
    char text[XBOX360_SETTINGS_TEXT_SIZE];
};

extern struct xbox360_settings_slot xbox360_settings_slot;

/* Results of xbox360_settings_parse. Anything but XBOX360_SETTINGS_SET means
 * that nothing is applied: today's boot. */
#define XBOX360_SETTINGS_EMPTY       0  /* no text: the slot as built */
#define XBOX360_SETTINGS_SET         1  /* boot-args accepted */
#define XBOX360_SETTINGS_BAD_TAG    -1  /* the tag is not there */
#define XBOX360_SETTINGS_NO_END     -2  /* no zero byte in the text area */
#define XBOX360_SETTINGS_TAIL       -3  /* a byte after the text's end is not zero */
#define XBOX360_SETTINGS_BYTE       -4  /* a byte that is neither printable ASCII nor a newline */
#define XBOX360_SETTINGS_LINE       -5  /* an empty line, or a line without a name and '=' */
#define XBOX360_SETTINGS_NAME       -6  /* a name that is not known */
#define XBOX360_SETTINGS_TWICE      -7  /* a name given twice */
#define XBOX360_SETTINGS_VALUE      -8  /* a value empty, too long, or with a character not allowed */

/* Check a slot (len bytes from slot; anything but the slot's size is refused)
 * and, if it is accepted, copy the boot-args value into boot_args (cap bytes,
 * at least XBOX360_SETTINGS_ARGS_SIZE). On any other result boot_args is the
 * empty string (when cap > 0). Reads nothing outside slot[0..len). */
int xbox360_settings_parse(const char *slot, unsigned int len,
                           char *boot_args, unsigned int cap);

/* A few words for a result, for the screen and the record. */
const char *xbox360_settings_reason(int result);

/* At boot: apply the firmware file's settings once (main.c, boot). Does
 * nothing at all when the slot is empty. */
void xbox360_settings_apply(void);

#endif /* _H_XBOX360_SETTINGS */
