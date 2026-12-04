# Fork change record

## Experimental integration — 2026-11-14

These changes extend upstream baseline
`d6f664856e184e4f939606cc364d69ada678c71e`. The dates describe this integration
record; they do not replace the original authorship or copyright notices.

- `drivers/usbehci.c`: add polling EHCI control/bulk storage support with
  explicit endian conversion, aligned DMA buffers, bounded polling and
  per-port fallback to OHCI for unsupported classes.
- `drivers/usb.c`, `drivers/usb.h`, `include/drivers/usb.h`, `drivers/pci.c`,
  `drivers/pci_database.c`, `drivers/pci_database.h`: integrate EHCI discovery,
  deferred controller startup and correct controller parent selection.
- `drivers/usbohci.c`, `drivers/usbohci_rh.c`, `drivers/usbhid.c`: improve
  startup connection scanning, keyboard registration and handoff diagnostics.
- `drivers/usbmsc.c`: use distinct disk unit addresses/aliases; print model,
  capacity, sector size and speed; reject unsupported capacity results.
- `drivers/build.xml`, `config/examples/ppc_xbox360_config.xml`: include and
  enable the experimental EHCI driver for the Xbox target.
- `arch/ppc/xbox360/init.c`, `arch/ppc/xbox360/start.S`: controller diagnostics,
  boot-delay binding and exception-path fixes used during bring-up.
- `arch/ppc/xbox360/macosx/macosx.c`: extend mkext lookup across USB aliases.
- `arch/ppc/xbox360/xbox360.fs`: add the tested SSD `mac-boot` path and
  cancellable automatic startup.
- `tests/`: host simulations for EHCI transfers, class handoff and keyboard
  startup, using selected production functions and mocked hardware services.
- `README`, `README.md`, `.gitignore`, `Documentation/xbox360/`: fork scope,
  attribution, build/test/boot instructions, test evidence and publishing notes.

Known limitations and unresolved installation/network behavior are listed in
[hardware-results.md](hardware-results.md) and [usb2-bringup.md](usb2-bringup.md).
No networking fix or successful direct DVD installation is claimed.

## Low-load ELF for newer XeLL builds — 2026-12-04

Host checks only. Not yet started on a console. Background, evidence and the
console test still to do are in [xell-low-load.md](xell-low-load.md).

- `utils/xbox360-low-load.py`: write a copy of the firmware ELF whose headers
  ask for a load address of `0x02800000`. XeLL builds from libxenon `cddbd6d`
  (October 2026) on refuse an image that ends at or above `0x05FE0000`; the ELF
  as built ends at `0x07EDD894`. The firmware's entry code already copies the
  image to its link address, so code, data and the run address `0x07E00000` do
  not change. The tool refuses a firmware without the thread forward below,
  because BootX clears the memory its waiting threads would stay in.
- `arch/ppc/xbox360/start.S`: when the image was loaded away from its link
  address, send hardware threads 1 to 5 from the `b .` of the load copy to the
  `b .` at `0x07E00060`, where the platform driver expects them. Skipped when
  the image was loaded at its link address.
- `tests/xbox360-xell-load-test.py`: models of three generations of XeLL's ELF
  loader and a small PowerPC interpreter that runs the firmware's entry code
  with six threads after each load.
- `.github/workflows/main.yml`: build on pushes to branches with a `/` in the
  name as well (`*` did not match them), run the host tests on the built
  firmware and store the low-load ELFs next to the build.
