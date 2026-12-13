/*
 * Driver for USB mass storage devices ported from CoreBoot
 *
 * Copyright (C) 2025 John Davis
 *
 * This file was part of the libpayload project.
 *
 * Copyright (C) 2008 coresystems GmbH
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions
 * are met:
 * 1. Redistributions of source code must retain the above copyright
 *    notice, this list of conditions and the following disclaimer.
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 * 3. The name of the author may not be used to endorse or promote products
 *    derived from this software without specific prior written permission.
 *
 * THIS SOFTWARE IS PROVIDED BY THE AUTHOR AND CONTRIBUTORS ``AS IS'' AND
 * ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
 * IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
 * ARE DISCLAIMED.  IN NO EVENT SHALL THE AUTHOR OR CONTRIBUTORS BE LIABLE
 * FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
 * DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS
 * OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
 * HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
 * LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
 * OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
 * SUCH DAMAGE.
 */

#include "config.h"
#include "libopenbios/bindings.h"
#include <libc/string.h>
#include "libc/byteorder.h"
#include "libc/vsprintf.h"
#include "drivers/usb.h"
#include "usb.h"
#include "timer.h"

DECLARE_UNNAMED_NODE( ob_usbmsc, 0, sizeof (usbdev_t*) );

enum {
	msc_subclass_rbc = 0x1,
	msc_subclass_mmc2 = 0x2,
	msc_subclass_qic157 = 0x3,
	msc_subclass_ufi = 0x4,
	msc_subclass_sff8070i = 0x5,
	msc_subclass_scsitrans = 0x6
};

#ifdef CONFIG_DEBUG_USB
static const char *msc_subclass_strings[7] = {
	"(none)",
	"RBC",
	"MMC-2",
	"QIC-157",
	"UFI",
	"SFF-8070i",
	"SCSI transparent"
};
#endif

enum {
	msc_proto_cbi_wcomp = 0x0,
	msc_proto_cbi_wocomp = 0x1,
	msc_proto_bulk_only = 0x50
};

#ifdef CONFIG_DEBUG_USB
static const char *msc_protocol_strings[0x51] = {
	"Control/Bulk/Interrupt protocol (with command completion interrupt)",
	"Control/Bulk/Interrupt protocol (with no command completion interrupt)",
	0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
	0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
	0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
	0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
	0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
	"Bulk-Only Transport"
};
#endif

const int DEV_RESET = 0xff;
const int GET_MAX_LUN = 0xfe;
/* Due to bounce buffer requirements, limit to 4KB chunk */
const int MAX_CHUNK_BYTES = 1024 * 4;

const unsigned int cbw_signature = 0x43425355;
const unsigned int csw_signature = 0x53425355;

typedef struct {
	unsigned int dCBWSignature;
	unsigned int dCBWTag;
	unsigned int dCBWDataTransferLength;
	unsigned char bmCBWFlags;
	/* Bytes, not bitfields. A big-endian compiler (this one) puts a
	 * bitfield in the high bits of its byte, so the CBW went out with
	 * byte 14 = cmdlen << 3: bCBWCBLength 16 and a reserved bit set for
	 * every 6- and 10-byte command. Such a CBW is not meaningful (Bulk-Only
	 * Transport 5.1, 6.2.2); a strict bridge stalls it. */
	unsigned char bCBWLUN;		/* bits 3..0 */
	unsigned char bCBWCBLength;	/* bits 4..0 */
	unsigned char CBWCB[31 - 15];
} __attribute__ ((packed)) cbw_t;

typedef struct {
	unsigned int dCSWSignature;
	unsigned int dCSWTag;
	unsigned int dCSWDataResidue;
	unsigned char bCSWStatus;
} __attribute__ ((packed)) csw_t;

/* The byte positions Bulk-Only Transport 5.1 fixes. offsetof does not compile
 * on a bitfield, so these also keep bitfields out. */
_Static_assert(sizeof(cbw_t) == 31 && __builtin_offsetof(cbw_t, bCBWLUN) == 13 &&
	       __builtin_offsetof(cbw_t, bCBWCBLength) == 14 &&
	       __builtin_offsetof(cbw_t, CBWCB) == 15, "CBW layout");
_Static_assert(sizeof(csw_t) == 13, "CSW layout");

enum {
	/*
	 * MSC commands can be
	 *   successful,
	 *   fail with proper response or
	 *   fail totally, which results in detaching of the USB device
	 *   and immediate cleanup of the usbdev_t structure.
	 * In the latter case the caller has to make sure, that he won't
	 * use the device any more.
	 */
	MSC_COMMAND_OK = 0, MSC_COMMAND_FAIL, MSC_COMMAND_DETACHED
};

static int
request_sense(usbdev_t *dev);
static int
request_sense_no_media(usbdev_t *dev);
static void
usb_msc_poll(usbdev_t *dev);

static int
reset_transport(usbdev_t *dev)
{
	dev_req_t dr;
	memset(&dr, 0, sizeof(dr));
	dr.bmRequestType = 0;
	dr.data_dir = host_to_device;
#ifndef QEMU
	dr.req_type = class_type;
	dr.req_recp = iface_recp;
#endif
	dr.bRequest = DEV_RESET;
	dr.wValue = 0;
	dr.wIndex = 0;
	dr.wLength = 0;

	if (MSC_INST(dev)->quirks & USB_MSC_QUIRK_NO_RESET)
		return MSC_COMMAND_FAIL;

	MSC_INST(dev)->resets++;
	printk("USB storage at address %d: reset recovery %u\n", dev->address,
	       MSC_INST(dev)->resets);
	/* if any of these fails, detach device, as we are lost */
	if (dev->controller->control(dev, OUT, sizeof(dr), &dr, 0, 0) < 0 ||
			clear_stall(MSC_INST(dev)->bulk_in) ||
			clear_stall(MSC_INST(dev)->bulk_out)) {
		usb_debug("Detaching unresponsive device.\n");
		usb_detach_device(dev->controller, dev->address);
		return MSC_COMMAND_DETACHED;
	}
	/* return fail as we are only called in case of failure */
	return MSC_COMMAND_FAIL;
}

/* device may stall this command, so beware! */
static void
initialize_luns(usbdev_t *dev)
{
	usbmsc_inst_t *msc = MSC_INST(dev);
	dev_req_t dr;
	dr.bmRequestType = 0;
	dr.data_dir = device_to_host;
#ifndef QEMU
	dr.req_type = class_type;
	dr.req_recp = iface_recp;
#endif
	dr.bRequest = GET_MAX_LUN;
	dr.wValue = 0;
	dr.wIndex = 0;
	dr.wLength = __cpu_to_le16(1);
	if (MSC_INST(dev)->quirks & USB_MSC_QUIRK_NO_LUNS ||
	    dev->controller->control(dev, IN, sizeof(dr), &dr,
			sizeof(msc->num_luns), &msc->num_luns) < 0)
		msc->num_luns = 0;	/* assume only 1 lun if req fails */
	msc->num_luns++;	/* Get Max LUN returns number of last LUN */
	msc->lun = 0;
}

unsigned int tag;

static void
wrap_cbw(cbw_t *cbw, int datalen, cbw_direction dir, const u8 *cmd,
	  int cmdlen, u8 lun)
{
	memset(cbw, 0, sizeof(cbw_t));

	/* commands are typically shorter, but we don't want overflows */
	if (cmdlen > sizeof(cbw->CBWCB)) {
		cmdlen = sizeof(cbw->CBWCB);
	}

	tag++;
	cbw->dCBWSignature = __cpu_to_le32(cbw_signature);
	cbw->dCBWTag = __cpu_to_le32(tag);
	cbw->bCBWLUN = lun & 0x0f;

	cbw->dCBWDataTransferLength = __cpu_to_le32(datalen);
	cbw->bmCBWFlags = dir;
	memcpy(cbw->CBWCB, cmd, cmdlen);
	cbw->bCBWCBLength = cmdlen & 0x1f;
}

static int
get_csw(endpoint_t *ep, csw_t *csw)
{
	hci_t *ctrlr = ep->dev->controller;
	int ret = ctrlr->bulk(ep, sizeof(csw_t), (u8 *) csw, 1);

	/* Some broken sticks send a zero-length packet at the end of their data
	   transfer which would show up here. Skip it to get the actual CSW. */
	//if (ret == 0)
	//	ret = ctrlr->bulk(ep, sizeof(csw_t), (u8 *) csw, 1);

	if (ret) {
		clear_stall(ep);
		ret = ctrlr->bulk(ep, sizeof(csw_t), (u8 *) csw, 1);
		if (ret) {
			return reset_transport(ep->dev);
		}
			
	}

	csw->dCSWSignature = __le32_to_cpu(csw->dCSWSignature);
	csw->dCSWTag = __le32_to_cpu(csw->dCSWTag);
	csw->dCSWDataResidue = __le32_to_cpu(csw->dCSWDataResidue);

	if (csw->dCSWTag != tag ||
	    csw->dCSWSignature != csw_signature) {
		usb_debug("MSC: received malformed CSW\n");
		return reset_transport(ep->dev);
	}
	return MSC_COMMAND_OK;
}

static int
execute_command(usbdev_t *dev, cbw_direction dir, const u8 *cb, int cblen,
		 u8 *buf, int buflen, int residue_ok)
{
	cbw_t cbw;
	csw_t csw;

	int always_succeed = 0;
	if ((cb[0] == 0x1b) && (cb[4] == 1)) {	//start command, always succeed
		always_succeed = 1;
	}
	wrap_cbw(&cbw, buflen, dir, cb, cblen, MSC_INST(dev)->lun);
	if (dev->controller->
	    bulk(MSC_INST(dev)->bulk_out, sizeof(cbw), (u8 *) &cbw, 0) < 0) {
		return reset_transport(dev);
	}
	if (buflen > 0) {
		if (dir == cbw_direction_data_in) {
			if (dev->controller->
			    bulk(MSC_INST(dev)->bulk_in, buflen, buf, 0) < 0)
				clear_stall(MSC_INST(dev)->bulk_in);
		} else {
			if (dev->controller->
			    bulk(MSC_INST(dev)->bulk_out, buflen, buf, 0) < 0)
				clear_stall(MSC_INST(dev)->bulk_out);
		}
	}
	memset(&csw, 0, sizeof (csw));
	int ret = get_csw(MSC_INST(dev)->bulk_in, &csw);
	if (ret) {
		return ret;
	} else if (always_succeed == 1) {
		/* return success, regardless of message */
		return MSC_COMMAND_OK;
	} else if (csw.bCSWStatus == 2) {
		/* phase error, reset transport */
		return reset_transport(dev);
	} else if (csw.bCSWStatus == 0) {
		if ((csw.dCSWDataResidue == 0) || residue_ok)
			/* no error, exit */
			return MSC_COMMAND_OK;
		else
			/* missed some bytes */
			return MSC_COMMAND_FAIL;
	} else {
		if (cb[0] == 0x03)
			/* requesting sense failed, that's bad */
			return MSC_COMMAND_FAIL;
		else if (cb[0] == 0)
			/* If command was TEST UNIT READY determine if the
			 * device is of removable type indicating no media
			 * found. */
			return request_sense_no_media(dev);
		/* error "check condition" or reserved error */
		ret = request_sense(dev);
		/* return fail or the status of request_sense if it's worse */
		return ret ? ret : MSC_COMMAND_FAIL;
	}
}

typedef struct {
	unsigned char command;	//0
	unsigned char res1;	//1
	unsigned int block;	//2-5
	unsigned char res2;	//6
	unsigned short numblocks;	//7-8
	unsigned char control;	//9 - the block is 10 bytes long
} __attribute__ ((packed)) cmdblock_t;

typedef struct {
	unsigned char command;	//0
	unsigned char res1;	//1
	unsigned char res2;	//2
	unsigned char res3;	//3
	/* REQUEST SENSE's allocation length; START STOP UNIT's START is bit 0.
	 * A byte, not a bitfield: on this big-endian compiler the bitfield set
	 * bit 7, so "START UNIT" went out as 0x80 (a power condition of 8 and
	 * START = 0). */
	unsigned char length;	//4
	unsigned char control;	//5
} __attribute__ ((packed)) cmdblock6_t;
_Static_assert(sizeof(cmdblock6_t) == 6 &&
	       __builtin_offsetof(cmdblock6_t, length) == 4, "6-byte CDB layout");

/**
 * Like readwrite_blocks, but for soft-sectors of 512b size. Converts the
 * start and count from 512b units.
 * Start and count must be aligned so that they match the native
 * sector size.
 *
 * @param dev device to access
 * @param start first sector to access
 * @param n number of sectors to access
 * @param dir direction of access: cbw_direction_data_in == read, cbw_direction_data_out == write
 * @param buf buffer to read into or write from. Must be at least n*512 bytes
 * @return 0 on success, 1 on failure
 */
int
readwrite_blocks_512(usbdev_t *dev, int start, int n,
	cbw_direction dir, u8 *buf)
{
	int blocksize_divider = MSC_INST(dev)->blocksize / 512;
	return readwrite_blocks(dev, start / blocksize_divider,
		n / blocksize_divider, dir, buf);
}

/**
 * Reads or writes a number of sequential blocks on a USB storage device.
 * As it uses the READ(10) SCSI-2 command, it's limited to storage devices
 * of at most 2TB. It assumes sectors of 512 bytes.
 *
 * @param dev device to access
 * @param start first sector to access
 * @param n number of sectors to access
 * @param dir direction of access: cbw_direction_data_in == read, cbw_direction_data_out == write
 * @param buf buffer to read into or write from. Must be at least n*sectorsize bytes
 * @return 0 on success, 1 on failure
 */
static int
readwrite_chunk(usbdev_t *dev, int start, int n, cbw_direction dir, u8 *buf)
{
	cmdblock_t cb;
	memset(&cb, 0, sizeof(cb));
	if (dir == cbw_direction_data_in) {
		// read
		cb.command = 0x28;
	} else {
		// write
		cb.command = 0x2a;
	}
	cb.block = __cpu_to_be32(start);
	cb.numblocks = __cpu_to_be16(n);

	return execute_command(dev, dir, (u8 *) &cb, sizeof(cb), buf,
				n * MSC_INST(dev)->blocksize, 0)
		!= MSC_COMMAND_OK ? 1 : 0;
}

/**
 * Reads or writes a number of sequential blocks on a USB storage device
 * that is split into MAX_CHUNK_BYTES size requests.
 *
 * As it uses the READ(10) SCSI-2 command, it's limited to storage devices
 * of at most 2TB. It assumes sectors of 512 bytes.
 *
 * @param dev device to access
 * @param start first sector to access
 * @param n number of sectors to access
 * @param dir direction of access: cbw_direction_data_in == read,
 *                                 cbw_direction_data_out == write
 * @param buf buffer to read into or write from.
 *            Must be at least n*sectorsize bytes
 * @return 0 on success, 1 on failure
 */
int
readwrite_blocks(usbdev_t *dev, int start, int n, cbw_direction dir, u8 *buf)
{
	int chunk_size = MAX_CHUNK_BYTES / MSC_INST(dev)->blocksize;
	int chunk;

	/* Read as many full chunks as needed. */
	for (chunk = 0; chunk < (n / chunk_size); chunk++) {
		if (readwrite_chunk(dev, start + (chunk * chunk_size),
				     chunk_size, dir,
				     buf + (chunk * MAX_CHUNK_BYTES))
		    != MSC_COMMAND_OK)
			return 1;
	}

	/* Read any remaining partial chunk at the end. */
	if (n % chunk_size) {
		if (readwrite_chunk(dev, start + (chunk * chunk_size),
				     n % chunk_size, dir,
				     buf + (chunk * MAX_CHUNK_BYTES))
		    != MSC_COMMAND_OK)
			return 1;
	}

	return 0;
}

/* Only request it, we don't interpret it.
   On certain errors, that's necessary to get devices out of
   a special state called "Contingent Allegiance Condition" */
static int
request_sense(usbdev_t *dev)
{
	u8 buf[19];
	cmdblock6_t cb;
	memset(&cb, 0, sizeof(cb));
	cb.command = 0x3;
	cb.length = sizeof(buf);

	return execute_command(dev, cbw_direction_data_in, (u8 *) &cb,
				sizeof(cb), buf, sizeof(buf), 1);
}

static int request_sense_no_media(usbdev_t *dev)
{
	u8 buf[19] = { 0 };
	int ret;
	cmdblock6_t cb;
	memset(&cb, 0, sizeof(cb));
	cb.command = 0x3;
	cb.length = sizeof(buf);

	ret = execute_command(dev, cbw_direction_data_in, (u8 *) &cb,
				sizeof(cb), buf, sizeof(buf), 1);

	if (ret)
		return ret;

	/* For the disk wait's line: key, additional code and qualifier. */
	MSC_INST(dev)->sense[0] = buf[2] & 0xf;
	MSC_INST(dev)->sense[1] = buf[12];
	MSC_INST(dev)->sense[2] = buf[13];

	/* Check if sense key is set to NOT READY. */
	if ((buf[2] & 0xf) != 2)
		return MSC_COMMAND_FAIL;

	/* Check if additional sense code is 0x3a. */
	if (buf[12] != 0x3a)
		return MSC_COMMAND_FAIL;

	/* No media is present. Return MSC_COMMAND_OK while marking the disk
	 * not ready. */
	usb_debug("Empty media found.\n");
	MSC_INST(dev)->ready = USB_MSC_NOT_READY;
	return MSC_COMMAND_OK;
}

static int
test_unit_ready(usbdev_t *dev)
{
	cmdblock6_t cb;
	memset(&cb, 0, sizeof(cb));	// full initialization for T-U-R
	return execute_command(dev, cbw_direction_data_out, (u8 *) &cb,
				sizeof(cb), 0, 0, 0);
}

static int
spin_up(usbdev_t *dev)
{
	cmdblock6_t cb;
	memset(&cb, 0, sizeof(cb));
	cb.command = 0x1b;
	cb.length = 0x01;	/* START */
	return execute_command(dev, cbw_direction_data_out, (u8 *) &cb,
				sizeof(cb), 0, 0, 0);
}

/* INQUIRY, the first command Linux and Windows send; some bridges answer
 * nothing else before it. The answer itself is not needed here. */
static int
inquiry_first(usbdev_t *dev)
{
	u8 buf[36];
	u8 cb[6] = { 0x12, 0, 0, 0, sizeof(buf), 0 };
	return execute_command(dev, cbw_direction_data_in, cb, sizeof(cb),
				buf, sizeof(buf), 1);
}

/* Reset recoveries in one readiness round before it gives up. A device
 * whose status phase fails even after reset recovery is not helped by
 * asking it 50 times more; the disk wait resets its port instead (Linux's
 * usb-storage also goes from the Bulk-Only reset to a port reset). */
#define USB_MSC_RESETS_PER_ROUND 2

static int
round_gave_up(usbdev_t *dev, unsigned int resets)
{
	return MSC_INST(dev)->resets - resets >= USB_MSC_RESETS_PER_ROUND;
}

static int
read_capacity(usbdev_t *dev)
{
	cmdblock_t cb;
	memset(&cb, 0, sizeof(cb));
	cb.command = 0x25;	// read capacity
	u32 buf[2];
	unsigned int resets = MSC_INST(dev)->resets;

	usb_debug("Reading capacity of mass storage device.\n");
	int count = 0, ret;
	while (count++ < 20) {
		switch (ret = execute_command
				(dev, cbw_direction_data_in, (u8 *) &cb,
				 sizeof(cb), (u8 *)buf, 8, 0)) {
		case MSC_COMMAND_OK:
			break;
		case MSC_COMMAND_FAIL:
			if (round_gave_up(dev, resets))
				break;
			continue;
		default: /* if it's worse return */
			return ret;
		}
		break;
	}
	if (ret != MSC_COMMAND_OK) {
		printk("USB storage: READ CAPACITY failed\n");
		return MSC_COMMAND_FAIL;
	} else {
		if (__be32_to_cpu(buf[0]) == UINT_MAX) {
			printk("USB storage: READ CAPACITY(16) required; disk unsupported\n");
			return MSC_COMMAND_FAIL;
		}
		MSC_INST(dev)->numblocks = __be32_to_cpu(buf[0]) + 1;
		MSC_INST(dev)->blocksize = __be32_to_cpu(buf[1]);
	}
	if (!MSC_INST(dev)->blocksize || MSC_INST(dev)->blocksize > MAX_CHUNK_BYTES)
		return MSC_COMMAND_FAIL;
	usb_debug("  %u %u-byte sectors (%u MB)\n", MSC_INST(dev)->numblocks,
		MSC_INST(dev)->blocksize,
		/* round down high block counts to avoid integer overflow */
		MSC_INST(dev)->numblocks > 1000000
			? (MSC_INST(dev)->numblocks / 1000) * MSC_INST(dev)->blocksize / 1000 :
		MSC_INST(dev)->numblocks * MSC_INST(dev)->blocksize / 1000 / 1000);
	return MSC_COMMAND_OK;
}

static int
usb_msc_test_unit_ready(usbdev_t *dev)
{
	int i;
	/* SCSI/ATA specs say we have to wait up to 30s, but most devices
	 * are ready much sooner. Use a 5 sec timeout to better accommodate
	 * devices which fail to respond. */
	int timeout = 50;
	unsigned int resets = MSC_INST(dev)->resets;

	usb_debug("  Waiting for device to become ready...");

	/* Initially mark the device ready. */
	MSC_INST(dev)->ready = USB_MSC_READY;
	MSC_INST(dev)->transport_failed = 0;
	memset(MSC_INST(dev)->sense, 0, sizeof(MSC_INST(dev)->sense));

	while (timeout--) {
		switch (test_unit_ready(dev)) {
		case MSC_COMMAND_OK:
			break;
		case MSC_COMMAND_FAIL:
			if (round_gave_up(dev, resets))
				goto transport_failed;
			mdelay(100);
			usb_debug(".");
			continue;
		default:
			/* Device detached, return immediately */
			return USB_MSC_DETACHED;
		}
		break;
	}
	if (timeout < 0) {
		usb_debug("timeout. Device not ready.\n");
		MSC_INST(dev)->ready = USB_MSC_NOT_READY;
	}

	/* Don't bother spinning up the storage device if the device is not
	 * ready. This can happen when empty card readers are present.
	 * Polling will pick it back up if readiness changes. */
	if (!MSC_INST(dev)->ready)
		return MSC_INST(dev)->ready;

	usb_debug("ok.\n");

	usb_debug("  spin up");
	for (i = 0; i < 30; i++) {
		usb_debug(".");
		switch (spin_up(dev)) {
		case MSC_COMMAND_OK:
			usb_debug(" OK.");
			break;
		case MSC_COMMAND_FAIL:
			if (round_gave_up(dev, resets))
				goto transport_failed;
			mdelay(100);
			continue;
		default:
			/* Device detached, return immediately */
			return USB_MSC_DETACHED;
		}
		break;
	}
	usb_debug("\n");

	switch (read_capacity(dev)) {
	case MSC_COMMAND_OK:
		break;
	case MSC_COMMAND_DETACHED:
		/* The device is detached and freed: do not write into it. */
		return USB_MSC_DETACHED;
	default:
		if (round_gave_up(dev, resets))
			goto transport_failed;
		MSC_INST(dev)->ready = USB_MSC_NOT_READY;
		return USB_MSC_NOT_READY;
	}

	return MSC_INST(dev)->ready;

transport_failed:
	MSC_INST(dev)->transport_failed = 1;
	MSC_INST(dev)->ready = USB_MSC_NOT_READY;
	return USB_MSC_NOT_READY;
}

//
// OpenBIOS interface functions.
//

//
// OF: Get max transfer size.
//
static void ob_usbmsc_max_transfer(int *idx)
{
    PUSH(MAX_CHUNK_BYTES);
}

//
// OF: Read blocks.
//
static void ob_usbmsc_read_blocks(int *idx)
{
    cell n = POP(), cnt=n;
    ucell blk = POP();
    unsigned char *dest = (unsigned char *)cell2pointer(POP());
    usbdev_t *dev = *(usbdev_t **)idx;

    usb_debug("ob_usbmsc_read_blocks: %lx block=%ld n=%ld\n", (unsigned long)dest, (unsigned long)blk, (long)n);

	if (readwrite_blocks(dev, blk, n, cbw_direction_data_in, dest)) {
		usb_debug("ob_usbmsc_read_blocks: error\n");
        RET(0);
	}

    PUSH(cnt);
}

//
// OF: Gets the block size.
//
static void ob_usbmsc_block_size(int *idx)
{
    usbdev_t *dev = *(usbdev_t **)idx;
    usb_debug("ob_usbmsc_block_size: block size %x\n", MSC_INST(dev)->blocksize);
    PUSH(MSC_INST(dev)->blocksize);
}

static void ob_usbmsc_open(int *idx)
{
    int ret=1;
    phandle_t ph;
    usbdev_t *dev;

    PUSH(find_ih_method("usbmsc", my_self()));
    fword("execute");
    dev = cell2pointer(POP());
    *(usbdev_t **)idx = dev;

    selfword("open-deblocker");

    /* interpose disk-label */
    ph = find_dev("/packages/disk-label");
    fword("my-args");
    PUSH_ph( ph );
    fword("interpose");

    RET ( -ret );
}

//
// OF: Close device.
//
static void ob_usbmsc_close(usbdev_t *dev) {
    selfword("close-deblocker");
}

//
// OF: DMA allocate
//
static void ob_usbmsc_dma_alloc(int *idx)
{
    call_parent_method("dma-alloc");
}

static void ob_usbmsc_dma_free(int *idx)
{
    call_parent_method("dma-free");
}

static void ob_usbmsc_dma_map_in(int *idx)
{
    call_parent_method("dma-map-in");
}

static void ob_usbmsc_dma_map_out(int *idx)
{
    call_parent_method("dma-map-out");
}

static void ob_usbmsc_dma_sync(int *idx)
{
    call_parent_method("dma-sync");
}

NODE_METHODS(ob_usbmsc) = {
    { "open",			ob_usbmsc_open			},
    { "close",			ob_usbmsc_close			},
    { "read-blocks",	ob_usbmsc_read_blocks	},
    { "block-size",		ob_usbmsc_block_size	},
    { "max-transfer",	ob_usbmsc_max_transfer	},
    { "dma-alloc",		ob_usbmsc_dma_alloc	    },
    { "dma-free",		ob_usbmsc_dma_free		},
    { "dma-map-in",		ob_usbmsc_dma_map_in	},
    { "dma-map-out",	ob_usbmsc_dma_map_out	},
    { "dma-sync",		ob_usbmsc_dma_sync		},
};

static int set_ud_alias(const char *path)
{
    static unsigned int disk_index;
    phandle_t aliases = find_dev("/aliases");
    char alias[24];

    snprintf(alias, sizeof(alias), "ud%u", disk_index++);
    set_property(aliases, alias, path, strlen(path) + 1);
    if (!get_property(aliases, "ud", NULL))
        set_property(aliases, "ud", path, strlen(path) + 1);
    printk("USB disk %s: %s\n", alias, path);
    return disk_index - 1;
}

static void usb_msc_identify(usbdev_t *dev, phandle_t node)
{
    u8 inquiry[36] = { 0 };
    u8 command[6] = { 0x12, 0, 0, 0, sizeof(inquiry), 0 };
    char model[25] = "unknown";
    const char *speed = dev->speed == HIGH_SPEED ? "480 Mbit/s (high)" :
                        dev->speed == FULL_SPEED ? "12 Mbit/s (full)" :
                        dev->speed == LOW_SPEED ? "1.5 Mbit/s (low)" : "unknown";
    unsigned int i;
    if (execute_command(dev, cbw_direction_data_in, command, sizeof(command),
                        inquiry, sizeof(inquiry), 0) == MSC_COMMAND_OK) {
        for (i = 0; i < 24; i++)
            model[i] = inquiry[8 + i] >= 32 && inquiry[8 + i] < 127 ?
                       inquiry[8 + i] : ' ';
        model[24] = 0;
        for (i = 24; i && model[i - 1] == ' '; i--)
            model[i - 1] = 0;
    }
    set_property(node, "model", model, strlen(model) + 1);
    set_int_property(node, "usb-address", dev->address);
    set_int_property(node, "usb-speed-kbps", dev->speed == HIGH_SPEED ? 480000 :
                     dev->speed == LOW_SPEED ? 1500 : 12000);
    printk("USB storage: %s, %u MiB, %u-byte sectors, %s, %s address %d\n",
           model, (unsigned int)(((uint64_t)MSC_INST(dev)->numblocks *
                   MSC_INST(dev)->blocksize) >> 20), MSC_INST(dev)->blocksize,
           speed, dev->controller->type == EHCI ? "EHCI" : "OHCI", dev->address);
}

static void
usb_msc_create_disk(usbdev_t *dev)
{
	phandle_t dnode;
    phandle_t saved = get_cur_dev();
    activate_dev(dev->controller->node);

	//
    // Create the disk device.
    //
    fword("new-device");
    dnode = get_cur_dev();
    set_int_property(dnode, "reg", dev->address);
    usb_msc_identify(dev, dnode);

    push_str("disk");
    fword("device-name");

    push_str("block");
    fword("device-type");

    PUSH(pointer2cell(dev));
    feval("value usbmsc");

    BIND_NODE_METHODS(dnode, ob_usbmsc);
    fword("is-deblocker");

    fword("finish-device");

	MSC_INST(dev)->ud_index = set_ud_alias(get_path_from_ph(dnode));

	MSC_INST(dev)->usbdisk_created = 1;
    activate_dev(saved);
}

static void
usb_msc_remove_disk(usbdev_t *dev)
{
	if (MSC_INST(dev)->usbdisk_created) {
		//usbdisk_remove(dev);
		MSC_INST(dev)->usbdisk_created = 0;
	}
}

static void
usb_msc_destroy(usbdev_t *dev)
{
	if (dev->data) {
		usb_msc_remove_disk(dev);
		free(dev->data);
	}
	dev->data = 0;
}

void
usb_msc_init(usbdev_t *dev)
{
	configuration_descriptor_t *cd =
		(configuration_descriptor_t *) dev->configuration;
	interface_descriptor_t *interface =
		(interface_descriptor_t *) (((char *) cd) + cd->bLength);

	usb_debug("  it uses %s command set\n",
		msc_subclass_strings[interface->bInterfaceSubClass]);
	usb_debug("  it uses %s protocol\n",
		msc_protocol_strings[interface->bInterfaceProtocol]);

	if (interface->bInterfaceProtocol != 0x50) {
		usb_debug("  Protocol not supported.\n");
		usb_detach_device(dev->controller, dev->address);
		return;
	}

	if ((interface->bInterfaceSubClass != 2) &&	// ATAPI 8020
		(interface->bInterfaceSubClass != 5) &&	// ATAPI 8070
		(interface->bInterfaceSubClass != 6)) {	// SCSI
		/* Other protocols, such as ATAPI don't seem to be very popular. looks like ATAPI would be really easy to add, if necessary. */
		usb_debug("  Interface SubClass not supported.\n");
		usb_detach_device(dev->controller, dev->address);
		return;
	}

	usb_msc_force_init(dev, 0);
}

void usb_msc_force_init(usbdev_t *dev, u32 quirks)
{
	int i;

	/* init .data before setting .destroy */
	dev->data = NULL;

	dev->destroy = usb_msc_destroy;
	dev->poll = usb_msc_poll;

	dev->data = malloc(sizeof(usbmsc_inst_t));
	if (!dev->data) {
		usb_debug("Not enough memory for USB MSC device.\n");
        return;
    }

	MSC_INST(dev)->bulk_in = 0;
	MSC_INST(dev)->bulk_out = 0;
	MSC_INST(dev)->usbdisk_created = 0;
	MSC_INST(dev)->quirks = quirks;
	MSC_INST(dev)->ud_index = -1;
	MSC_INST(dev)->map_entries = -2;
	MSC_INST(dev)->wait_tries = 0;
	MSC_INST(dev)->resets = 0;
	MSC_INST(dev)->transport_failed = 0;
	memset(MSC_INST(dev)->sense, 0, sizeof(MSC_INST(dev)->sense));

	for (i = 1; i < dev->num_endp; i++) {
		if (dev->endpoints[i].endpoint == 0)
			continue;
		if (dev->endpoints[i].type != BULK)
			continue;
		if ((dev->endpoints[i].direction == IN)
		    && (MSC_INST(dev)->bulk_in == 0))
			MSC_INST(dev)->bulk_in = &dev->endpoints[i];
		if ((dev->endpoints[i].direction == OUT)
		    && (MSC_INST(dev)->bulk_out == 0))
			MSC_INST(dev)->bulk_out = &dev->endpoints[i];
	}

	if (MSC_INST(dev)->bulk_in == 0) {
		usb_debug("couldn't find bulk-in endpoint.\n");
		usb_detach_device(dev->controller, dev->address);
		return;
	}
	if (MSC_INST(dev)->bulk_out == 0) {
		usb_debug("couldn't find bulk-out endpoint.\n");
		usb_detach_device(dev->controller, dev->address);
		return;
	}
	usb_debug("  using endpoint %x as in, %x as out\n",
		MSC_INST(dev)->bulk_in->endpoint,
		MSC_INST(dev)->bulk_out->endpoint);

	/* Some sticks need a little more time to get ready after SET_CONFIG. */
	udelay(50);

	initialize_luns(dev);
	usb_debug("  has %d luns\n", MSC_INST(dev)->num_luns);

	if (inquiry_first(dev) == MSC_COMMAND_DETACHED)
		return;

	/* Test if unit is ready (nothing to do if it isn't). */
	if (usb_msc_test_unit_ready(dev) != USB_MSC_READY)
		return;

	/* Create the disk. */
	usb_msc_create_disk(dev);
}

/*
 * For the disk wait (usbehci.c, ob_usb_ehci_wait_for_disk): a firmware for
 * test files only, never a default.
 */

/* -1: not a storage device of this driver; 0: storage without a disk node
 * (not ready at its tries); 1: storage with a disk node. */
int usb_msc_disk_state(usbdev_t *dev)
{
	if (!dev || dev->destroy != usb_msc_destroy || !dev->data)
		return -1;
	return MSC_INST(dev)->usbdisk_created ? 1 : 0;
}

/* Ask a storage device without a disk node once more, with the start-up's
 * steps (usb_msc_test_unit_ready), and make its node once it is ready.
 * Returns 1 with a node, 0 not ready yet, -1 detached: then dev is freed. */
int usb_msc_retry_disk(usbdev_t *dev)
{
	int state = usb_msc_disk_state(dev);
	if (state != 0)
		return state;
	MSC_INST(dev)->wait_tries++;
	switch (usb_msc_test_unit_ready(dev)) {
	case USB_MSC_READY:
		usb_msc_create_disk(dev);
		return 1;
	case USB_MSC_DETACHED:
		return -1;
	default:
		break;
	}
	/* A round that gave up on the transport: the disk wait resets the
	 * port (usbehci.c); a START UNIT would only cost another reset. */
	if (MSC_INST(dev)->transport_failed)
		return 0;
	/* The start-up sends START UNIT only after a ready answer, so a disk
	 * that waits to be told to start (sense 02/04/02) would never be
	 * ready. Send it here, for the next try. */
	if (spin_up(dev) == MSC_COMMAND_DETACHED)
		return -1;
	return 0;
}

int usb_msc_ud_index(usbdev_t *dev)
{
	return usb_msc_disk_state(dev) == 1 ? MSC_INST(dev)->ud_index : -1;
}

static unsigned int apm_be16(const u8 *p)
{
	return ((unsigned int)p[0] << 8) | p[1];
}

static unsigned int apm_be32(const u8 *p)
{
	return ((unsigned int)p[0] << 24) | ((unsigned int)p[1] << 16) |
	       ((unsigned int)p[2] << 8) | p[3];
}

/* The 32-byte name or type of a map entry, printable. */
static void apm_text(char *out, const u8 *in)
{
	unsigned int i;
	for (i = 0; i < 32 && in[i]; i++)
		out[i] = in[i] >= 32 && in[i] < 127 ? in[i] : '?';
	out[i] = 0;
}

/* The 512 bytes at offset (a multiple of 512) through a block of the disk's
 * own size. Returns NULL if the read failed: then dev may be freed. */
static const u8 *apm_read(usbdev_t *dev, unsigned int offset, u8 *block)
{
	unsigned int bs = MSC_INST(dev)->blocksize;
	if (readwrite_blocks(dev, offset / bs, 1, cbw_direction_data_in, block))
		return NULL;
	return block + offset % bs;
}

#define APM_SIGNATURE 0x504d	/* "PM" */
#define APM_SHOWN 16
#define MBR_TABLE 0x1be		/* 4 entries of 16 bytes, then 0x55 0xAA */
#define MBR_HFS 0xaf		/* the MBR type of an HFS+ partition */

/* No Apple map: an MBR (block 0's table, kept from the first read) with an
 * HFS+ entry, as one USB disk alone has it: XeLL's FAT partition first,
 * Mac OS X behind it (mac-boot then looks for BootX in every partition,
 * arch/ppc/xbox360/macboot.c). Lists the entry; 1 if there is one. */
static int mbr_hfs_entry(int ud, const u8 *table)
{
	unsigned int i, start, length;
	const u8 *e;
	if (table[64] != 0x55 || table[65] != 0xaa)
		return 0;
	for (i = 0; i < 4; i++) {
		e = table + 16 * i;
		start = e[8] | (e[9] << 8) | (e[10] << 16) | ((unsigned int)e[11] << 24);
		length = e[12] | (e[13] << 8) | (e[14] << 16) | ((unsigned int)e[15] << 24);
		if (e[4] != MBR_HFS || !length)
			continue;
		printk("MBR on ud%d: entry %u is HFS+ (0xAF) at %u, %u blocks (%u MiB)\n",
		       ud, i + 1, start, length, length >> 11);
		return 1;
	}
	return 0;
}

/* Look at a disk once: does it hold an Apple partition map, by the test
 * mac-parts makes (packages/mac-parts.c, macparts_open), and if so, list
 * its entries on the screen. Without one, an MBR with an HFS+ entry counts
 * as one entry (mbr_hfs_entry). Returns the entry count (> 0), 0 for none,
 * -1 if a read failed: then dev may be detached and freed. */
int usb_msc_apple_map(usbdev_t *dev)
{
	usbmsc_inst_t *msc;
	unsigned int bs, map_bs, count, i;
	const u8 *p;
	u8 *block;
	u8 table[66] = { 0 };	/* block 0 from MBR_TABLE to its end */
	char type[33], name[33];

	if (usb_msc_disk_state(dev) != 1)
		return 0;
	msc = MSC_INST(dev);
	if (msc->map_entries != -2)
		return msc->map_entries;
	bs = msc->blocksize;
	msc->map_entries = 0;
	if (bs < 512 || bs % 512)
		return 0;
	block = malloc(bs);
	if (!block)
		return 0;
	/* The map's block size from block 0; a map in 512-byte blocks is also
	 * taken when block 0 says otherwise (mac-parts does the same). */
	if (!(p = apm_read(dev, 0, block)))
		goto failed;
	memcpy(table, p + MBR_TABLE, sizeof(table));
	map_bs = apm_be16(p + 2);
	if (map_bs != 512) {
		if (!(p = apm_read(dev, 512, block)))
			goto failed;
		if (apm_be16(p) == APM_SIGNATURE)
			map_bs = 512;
	}
	if (map_bs < 512 || map_bs > 4096 || map_bs % 512)
		goto none;
	if (!(p = apm_read(dev, map_bs, block)))
		goto failed;
	if (apm_be16(p) != APM_SIGNATURE)
		goto none;
	count = apm_be32(p + 4);	/* pmMapBlkCnt */
	if (!count)
		count = 1;
	if (count > 1024)
		count = 1024;
	msc->map_entries = count;
	printk("Apple partition map on ud%d: %u entries, %u-byte blocks\n",
	       msc->ud_index, count, map_bs);
	for (i = 1; i <= count && i <= APM_SHOWN; i++) {
		unsigned int start, length;
		if (i > 1 && !(p = apm_read(dev, i * map_bs, block)))
			goto failed;
		if (apm_be16(p) != APM_SIGNATURE) {
			printk("  %u: no entry signature\n", i);
			break;
		}
		start = apm_be32(p + 8);
		length = apm_be32(p + 12);
		apm_text(name, p + 16);
		apm_text(type, p + 48);
		printk("  %u: %s \"%s\" at %u, %u blocks (%u MiB)\n", i, type,
		       name, start, length,
		       (unsigned int)(((uint64_t)length * map_bs) >> 20));
	}
	if (count > APM_SHOWN)
		printk("  (%u entries not shown)\n", count - APM_SHOWN);
none:
	if (!msc->map_entries)
		msc->map_entries = mbr_hfs_entry(msc->ud_index, table);
	free(block);
	return msc->map_entries;
failed:
	/* dev and msc may be freed now. */
	free(block);
	printk("USB storage: read failed while looking for a partition map\n");
	return -1;
}

static void
usb_msc_poll(usbdev_t *dev)
{
	//usbmsc_inst_t *msc = MSC_INST(dev);
	//int prev_ready = msc->ready;

	// TODO: Polling keeps the storage quite busy, hotplug in general is not supported in OpenBIOS anyway.
	/*if (usb_msc_test_unit_ready(dev) == USB_MSC_DETACHED)
		return;

	if (!prev_ready && msc->ready) {
		usb_debug("USB msc: not ready -> ready (lun %d)\n", msc->lun);
		usb_msc_create_disk(dev);
	} else if (prev_ready && !msc->ready) {
		usb_debug("USB msc: ready -> not ready (lun %d)\n", msc->lun);
		usb_msc_remove_disk(dev);
	} else if (!prev_ready && !msc->ready) {
		u8 new_lun = (msc->lun + 1) % msc->num_luns;
		usb_debug("USB msc: not ready (lun %d) -> lun %d\n", msc->lun,
			  new_lun);
		msc->lun = new_lun;
	}*/
}
