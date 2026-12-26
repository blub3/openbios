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
 * One line per pass, then a summary. Exit 0 when no word was wrong, 1 when one
 * was, 2 on a usage or allocation error.
 */

#include <mach/mach.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/sysctl.h>
#include <sys/time.h>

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

int main(int argc, char **argv)
{
    unsigned long mib, words, i, total_bad = 0;
    unsigned long po0, po1, fr0, fr1;
    uint64_t memsize = 0;
    size_t len = sizeof(memsize);
    int passes, pass;
    volatile uint32_t *buf;
    double t0, t1;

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
