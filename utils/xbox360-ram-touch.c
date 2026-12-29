/*
 * xbox360-ram-touch: write a pattern into MIB MiB of anonymous memory, read it
 * back, and report the system's pageouts and free pages around each pass. The
 * test of Tiger's third RAM bank (Documentation/xbox360/tiger-ram.md) uses it:
 * with 366 MiB a size that does not fit into 272 MiB must stay in memory.
 *
 * Runs on Mac OS X 10.4 (PowerPC). Build:
 *   gcc -O2 -Wall -arch ppc -mmacosx-version-min=10.4 \
 *       -isysroot /Developer/SDKs/MacOSX10.4u.sdk -o xbox360-ram-touch xbox360-ram-touch.c
 *
 * The same command with -DXBOX360_RAM_TOUCH_PLANT builds a copy that spoils one
 * word in pass 1, to show that the check reports it (exit 1, 1 wrong word).
 *
 * Usage: xbox360-ram-touch MIB [PASSES]   (MIB 1 to 1024, PASSES 1 to 100, default 2)
 *        xbox360-ram-touch hold MIB MINUTES [SECONDS]
 *                                         (MIB 1 to 1024, MINUTES 1 to 240, SECONDS 5 to 600, default 30)
 * One line per pass, then a summary. Exit 0 when no word was wrong, 1 when one
 * was, 2 on a usage or allocation error.
 *
 * The hold mode keeps one pattern in MIB MiB for MINUTES minutes: it wires the
 * memory (mlock; if that is refused it says so and holds it unwired), writes the
 * pattern once, and reads it back every SECONDS seconds without writing again.
 * A word that changes between two reads was written by someone else: a device
 * or a processor writing into pages Tiger gave this program. The program
 * touches only its own pages. Which physical pages they are is not known to it.
 * With -DXBOX360_RAM_TOUCH_PLANT the hold mode spoils one word after its second
 * read, to show that a later change is reported from the third read on.
 */

#include <mach/mach.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/sysctl.h>
#include <sys/time.h>
#include <errno.h>
#include <string.h>
#include <unistd.h>

static void vm_numbers(unsigned long *pageouts, unsigned long *free_pages)
{
    vm_statistics_data_t s;
    mach_msg_type_number_t n = HOST_VM_INFO_COUNT;

    *pageouts = 0;
    *free_pages = 0;
    if (host_statistics(mach_host_self(), HOST_VM_INFO, (host_info_t)&s, &n) == KERN_SUCCESS) {
        *pageouts = (unsigned long)s.pageouts;
        *free_pages = (unsigned long)s.free_count;
    }
}

static double seconds(void)
{
    struct timeval tv;

    gettimeofday(&tv, NULL);
    return (double)tv.tv_sec + (double)tv.tv_usec / 1e6;
}

/* A value for each word: different in every word of every page and in every pass. */
static uint32_t pattern(uint32_t index, uint32_t pass)
{
    return (index * 2654435761u) ^ (pass * 0x9E3779B9u) ^ (index >> 10);
}

/* The hold mode: one pattern written once, read every SECONDS seconds for MINUTES minutes. */
static int hold(int argc, char **argv)
{
    unsigned long mib, words, i, total_bad = 0, reads_bad = 0;
    unsigned long po0, po1, fr0, fr1;
    uint64_t memsize = 0;
    size_t len = sizeof(memsize), bytes;
    long minutes, secs, nreads, r;
    int wired;
    volatile uint32_t *buf;
    double t0, tw, t;

    if (argc < 4 || argc > 5) {
        fprintf(stderr, "usage: %s hold MIB MINUTES [SECONDS]\n", argv[0]);
        return 2;
    }
    mib = strtoul(argv[2], NULL, 10);
    minutes = atol(argv[3]);
    secs = (argc == 5) ? atol(argv[4]) : 30;
    if (mib < 1 || mib > 1024 || minutes < 1 || minutes > 240 || secs < 5 || secs > 600) {
        fprintf(stderr, "usage: %s hold MIB MINUTES [SECONDS]   (MIB 1 to 1024, MINUTES 1 to 240, SECONDS 5 to 600)\n", argv[0]);
        return 2;
    }
    words = mib << 18;
    bytes = (size_t)mib << 20;
    nreads = (minutes * 60) / secs;
    if (nreads < 1)
        nreads = 1;

    sysctlbyname("hw.memsize", &memsize, &len, NULL, 0);
    buf = (volatile uint32_t *)mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
    if (buf == (volatile uint32_t *)MAP_FAILED) {
        perror("mmap");
        return 2;
    }
    vm_numbers(&po0, &fr0);
    t0 = seconds();
    wired = (mlock((void *)buf, bytes) == 0);
    if (wired)
        printf("hw.memsize %llu, holding %lu MiB for %ld min, a read every %ld s (%ld reads); wired\n",
               (unsigned long long)memsize, mib, minutes, secs, nreads);
    else
        printf("hw.memsize %llu, holding %lu MiB for %ld min, a read every %ld s (%ld reads); NOT wired (mlock: %s)\n",
               (unsigned long long)memsize, mib, minutes, secs, nreads, strerror(errno));
    for (i = 0; i < words; i++)
        buf[i] = pattern((uint32_t)i, 1000u);
    tw = seconds();
    vm_numbers(&po1, &fr1);
    printf("written in %.2f s; pageouts %lu -> %lu (+%lu); free pages %lu -> %lu\n",
           tw - t0, po0, po1, po1 - po0, fr0, fr1);
    fflush(stdout);

    for (r = 1; r <= nreads; r++) {
        unsigned long bad = 0, first_bad = 0;
        double next = tw + (double)(r * secs);

        while ((t = seconds()) < next)
            usleep((useconds_t)((next - t) > 1.0 ? 1000000 : (next - t) * 1e6 + 1000));
#ifdef XBOX360_RAM_TOUCH_PLANT
        if (r == 3)
            buf[words / 2] ^= 1;
#endif
        vm_numbers(&po0, &fr0);
        for (i = 0; i < words; i++) {
            if (buf[i] != pattern((uint32_t)i, 1000u)) {
                if (bad == 0)
                    first_bad = i;
                bad++;
            }
        }
        t = seconds();
        vm_numbers(&po1, &fr1);
        if (bad != 0)
            reads_bad++;
        if (bad > total_bad)
            total_bad = bad;
        printf("read %ld at %.0f s: wrong words %lu", r, t - tw, bad);
        if (bad != 0)
            printf(" (first at byte offset 0x%lx)", first_bad * 4);
        printf("; pageouts %lu; free pages %lu\n", po1, fr1);
        fflush(stdout);
    }

    if (wired)
        munlock((void *)buf, bytes);
    munmap((void *)buf, bytes);
    printf("%s: %lu wrong words at most, in %lu of %ld reads, holding %lu MiB for %ld min (%s)\n",
           total_bad == 0 ? "HOLD PASS" : "HOLD FAIL", total_bad, reads_bad, nreads, mib, minutes,
           wired ? "wired" : "not wired");
    return total_bad == 0 ? 0 : 1;
}

int main(int argc, char **argv)
{
    unsigned long mib, words, i, total_bad = 0;
    unsigned long po0, po1, fr0, fr1;
    uint64_t memsize = 0;
    size_t len = sizeof(memsize);
    int passes, pass;
    volatile uint32_t *buf;
    double t0, t1;

    if (argc >= 2 && strcmp(argv[1], "hold") == 0)
        return hold(argc, argv);
    if (argc < 2 || argc > 3) {
        fprintf(stderr, "usage: %s MIB [PASSES]\n", argv[0]);
        return 2;
    }
    mib = strtoul(argv[1], NULL, 10);
    passes = (argc == 3) ? atoi(argv[2]) : 2;
    if (mib < 1 || mib > 1024 || passes < 1 || passes > 100) {
        fprintf(stderr, "usage: %s MIB [PASSES]   (MIB 1 to 1024, PASSES 1 to 100)\n", argv[0]);
        return 2;
    }
    words = mib << 18; /* 262,144 words of 4 bytes per MiB */

    sysctlbyname("hw.memsize", &memsize, &len, NULL, 0);
    buf = (volatile uint32_t *)mmap(NULL, mib << 20, PROT_READ | PROT_WRITE,
                                    MAP_ANON | MAP_PRIVATE, -1, 0);
    if (buf == (volatile uint32_t *)MAP_FAILED) {
        perror("mmap");
        return 2;
    }
    printf("hw.memsize %llu, touching %lu MiB, %d passes\n",
           (unsigned long long)memsize, mib, passes);

    for (pass = 1; pass <= passes; pass++) {
        unsigned long bad = 0, first_bad = 0;

        vm_numbers(&po0, &fr0);
        t0 = seconds();
        for (i = 0; i < words; i++)
            buf[i] = pattern((uint32_t)i, (uint32_t)pass);
#ifdef XBOX360_RAM_TOUCH_PLANT
        /* A self-test of the check only (-DXBOX360_RAM_TOUCH_PLANT): one wrong word in pass 1. */
        if (pass == 1)
            buf[words / 2] ^= 1;
#endif
        for (i = 0; i < words; i++) {
            if (buf[i] != pattern((uint32_t)i, (uint32_t)pass)) {
                if (bad == 0)
                    first_bad = i;
                bad++;
            }
        }
        t1 = seconds();
        vm_numbers(&po1, &fr1);
        total_bad += bad;
        printf("pass %d: %lu MiB written and read in %.2f s; wrong words %lu",
               pass, mib, t1 - t0, bad);
        if (bad != 0)
            printf(" (first at byte offset 0x%lx)", first_bad * 4);
        printf("; pageouts %lu -> %lu (+%lu); free pages %lu -> %lu\n",
               po0, po1, po1 - po0, fr0, fr1);
        fflush(stdout);
    }

    munmap((void *)buf, mib << 20);
    printf("%s: %lu wrong words in %d passes of %lu MiB\n",
           total_bad == 0 ? "PASS" : "FAIL", total_bad, passes, mib);
    return total_bad == 0 ? 0 : 1;
}
