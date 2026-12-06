#ifndef USB_H
#define USB_H

int ob_usb_ohci_init(const char *path, uint32_t addr);
void ob_usb_hid_add_keyboard(const char *path);
int usb_exit(void);
int ob_usb_ehci_init(const char *path, uint32_t addr);
void ob_usb_init_pending(void);

/* Trace build: set while the firmware starts its USB controllers. */
extern int usb_poll_trace;

#endif /* USB_H */
