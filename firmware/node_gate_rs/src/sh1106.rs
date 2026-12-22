//! Small SH1106 driver for 128x64 panels over esp-idf-hal's I2C master.
//! The chip has 132 columns of RAM; a 128-pixel panel shows columns 2..129, so every page write
//! starts at column 2. Only the pages that changed since the last flush are sent.

use esp_idf_svc::hal::delay::TickType;
use esp_idf_svc::hal::i2c::I2cDriver;
use esp_idf_svc::sys::EspError;

use crate::gfx::{BYTES, PAGES, W};

const COL_OFFSET: u8 = 2;
const XFER_MS: u64 = 30;
const W_US: usize = W as usize;

pub struct Sh1106<'d> {
    i2c: I2cDriver<'d>,
    addr: u8,
    flip: bool,
    shown: [[u8; W_US]; PAGES],
    valid: [bool; PAGES],
    ready: bool,
    buf: [u8; 1 + W_US],
}

fn ticks() -> u32 {
    TickType::from(core::time::Duration::from_millis(XFER_MS)).ticks()
}

impl<'d> Sh1106<'d> {
    pub fn new(i2c: I2cDriver<'d>, addr: u8, flip: bool) -> Self {
        Self { i2c, addr, flip, shown: [[0; W_US]; PAGES], valid: [false; PAGES], ready: false, buf: [0; 1 + W_US] }
    }

    fn cmds(&mut self, c: &[u8]) -> Result<(), EspError> {
        let mut buf = [0u8; 24];
        let n = c.len().min(buf.len() - 1);
        buf[0] = 0x00; // control byte: a run of commands
        buf[1..=n].copy_from_slice(&c[..n]);
        self.i2c.write(self.addr, &buf[..=n], ticks())
    }

    pub fn ready(&self) -> bool {
        self.ready
    }

    /// Forget what the panel shows, so the next flush sends every page (after an I2C error).
    pub fn invalidate(&mut self) {
        self.valid = [false; PAGES];
    }

    /// Probe the panel and send the start-up sequence. Safe to call again after a failure.
    pub fn init(&mut self) -> Result<(), EspError> {
        self.ready = false;
        // An empty write is an address-only probe: it fails with a NACK when nobody answers.
        self.i2c.write(self.addr, &[], ticks())?;
        let seq = [
            0xAE, // display off
            0xD5, 0x80, // clock divide / oscillator
            0xA8, 0x3F, // multiplex 64
            0xD3, 0x00, // display offset 0
            0x40, // start line 0
            0xAD, 0x8B, // DC-DC on
            if self.flip { 0xA0 } else { 0xA1 }, // segment remap
            if self.flip { 0xC0 } else { 0xC8 }, // COM scan direction
            0xDA, 0x12, // COM pins
            0x81, 0xCF, // contrast
            0xD9, 0x1F, // pre-charge
            0xDB, 0x40, // VCOM deselect
            0x32, // pump voltage 8.0 V
            0xA4, // show RAM
            0xA6, // not inverted
        ];
        self.cmds(&seq)?;
        self.invalidate();
        self.ready = true;
        if let Err(e) = self.flush(&[0; BYTES]) {
            // RAM holds noise after power-up
            self.ready = false;
            return Err(e);
        }
        if let Err(e) = self.cmds(&[0xAF]) {
            self.ready = false;
            return Err(e);
        }
        log::info!(target: "sh1106", "panel up at 0x{:02X}", self.addr);
        Ok(())
    }

    /// Send the pages of `fb` (page-major, LSB at the top) that differ from the last flush.
    pub fn flush(&mut self, fb: &[u8; BYTES]) -> Result<(), EspError> {
        if !self.ready {
            return Err(EspError::from_infallible::<{ esp_idf_svc::sys::ESP_ERR_INVALID_STATE }>());
        }
        for p in 0..PAGES {
            let row = &fb[p * W_US..(p + 1) * W_US];
            if self.valid[p] && row == self.shown[p] {
                continue;
            }
            let addr = [0xB0 | p as u8, COL_OFFSET & 0x0F, 0x10 | (COL_OFFSET >> 4)];
            let r = self.cmds(&addr).and_then(|_| {
                self.buf[0] = 0x40; // control byte: a run of data
                self.buf[1..].copy_from_slice(row);
                self.i2c.write(self.addr, &self.buf, ticks())
            });
            if let Err(e) = r {
                self.ready = false; // the caller re-inits later; the panel may be unplugged
                self.invalidate();
                return Err(e);
            }
            self.shown[p].copy_from_slice(row);
            self.valid[p] = true;
        }
        Ok(())
    }
}
