//! Pure wire formats, no ESP-IDF: a port of the C firmware's pv2_wire.c, byte for byte.
//! The host and its tests pack exactly these.

pub const MAX_STEPS: usize = 256; // the host cuts longer input into batches
pub const STEP_BYTES: usize = 15;
pub const MAX_STEP_MS: u16 = 1000; // longest pause after one report (waits run on the host)
pub const MAX_BATCH_MS: u32 = 3000; // longest batch: a stop never waits behind more than this
pub const OP_REPORT: u8 = 2;
pub const OP_ABSOLUTE: u8 = 4;

pub const V3_HEAD_BYTES: usize = 14;
pub const V3_REQUIRE_UNCHANGED: u8 = 0x01; // refuse if the newest frame's CRC differs from the planned one's
pub const BODY_MAX: usize = V3_HEAD_BYTES + MAX_STEPS * STEP_BYTES + 4;

#[derive(Clone, Copy, Default, Debug, PartialEq, Eq)]
pub struct Step {
    pub op: u8,
    pub delay_ms: u16,
    pub data: [u8; 12],
}

/// The C firmware's error names, kept so the JSON `error` strings stay the same.
#[allow(clippy::enum_variant_names)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum WireErr {
    BadLength,
    BadMagic,
    BadCrc,
    BadCount,
    BadStep,
    BadDuration,
    BadHeader,
}

impl WireErr {
    pub fn name(self) -> &'static str {
        match self {
            WireErr::BadLength => "bad_length",
            WireErr::BadMagic => "bad_magic",
            WireErr::BadCrc => "bad_crc",
            WireErr::BadCount => "bad_count",
            WireErr::BadStep => "bad_step",
            WireErr::BadDuration => "bad_duration",
            WireErr::BadHeader => "bad_header",
        }
    }
}

pub fn crc32(p: &[u8]) -> u32 {
    let mut v = 0xffff_ffffu32;
    for &b in p {
        v ^= b as u32;
        for _ in 0..8 {
            v = (v >> 1) ^ if v & 1 != 0 { 0xedb8_8320 } else { 0 };
        }
    }
    !v
}

fn get16(p: &[u8]) -> u16 {
    u16::from_be_bytes([p[0], p[1]])
}

fn get32(p: &[u8]) -> u32 {
    u32::from_be_bytes([p[0], p[1], p[2], p[3]])
}

fn valid_report(d: &[u8; 12]) -> bool {
    if d[1] != 0 || d[8] & !7 != 0 || d[9] == 0x80 || d[10] == 0x80 || d[11] == 0x80 {
        return false;
    }
    for i in 2..8 {
        if d[i] != 0 && (d[i] < 4 || d[i] > 0x73) {
            return false;
        }
        if d[i] != 0 && d[2..i].contains(&d[i]) {
            return false;
        }
    }
    true
}

fn valid_absolute(d: &[u8; 12]) -> bool {
    d[0] & 0x80 == 0 && d[2] & 0x80 == 0 && d[4..].iter().all(|&b| b == 0)
}

/// Shared by PV2I and PV3I: the count, the length, the CRC, then every step, before any runs.
fn parse_steps(buf: &[u8], head: usize, steps: &mut Vec<Step>, max: usize) -> Result<(), WireErr> {
    let n = get16(&buf[head - 2..]) as usize;
    if n == 0 || n > MAX_STEPS || n > max {
        return Err(WireErr::BadCount);
    }
    if buf.len() != head + n * STEP_BYTES + 4 {
        return Err(WireErr::BadLength);
    }
    let len = buf.len();
    if crc32(&buf[..len - 4]) != get32(&buf[len - 4..]) {
        return Err(WireErr::BadCrc);
    }
    steps.clear();
    let mut total_ms: u32 = 0;
    for p in buf[head..len - 4].chunks_exact(STEP_BYTES) {
        let mut s = Step { op: p[0], delay_ms: get16(&p[1..]), data: [0; 12] };
        s.data.copy_from_slice(&p[3..15]);
        total_ms += s.delay_ms as u32;
        if total_ms > MAX_BATCH_MS {
            steps.clear();
            return Err(WireErr::BadDuration);
        }
        let ok = s.delay_ms <= MAX_STEP_MS
            && ((s.op == OP_REPORT && valid_report(&s.data)) || (s.op == OP_ABSOLUTE && valid_absolute(&s.data)));
        if !ok {
            steps.clear();
            return Err(WireErr::BadStep);
        }
        steps.push(s);
    }
    Ok(())
}

/// A /v2/input body: "PV2I", u16 count, count x (op u8, delay u16, report[12]), CRC-32.
/// Big endian. Every step is validated before the caller may send the first one.
pub fn input_parse(buf: &[u8], steps: &mut Vec<Step>, max: usize) -> Result<(), WireErr> {
    steps.clear();
    if buf.len() < 10 {
        return Err(WireErr::BadLength);
    }
    if &buf[..4] != b"PV2I" {
        return Err(WireErr::BadMagic);
    }
    parse_steps(buf, 6, steps, max)
}

/// PV3I: the same steps, bound to the frame the host planned them on.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct V3Head {
    pub planned_seq: u32,
    pub max_age_ms: u16,
    pub flags: u8,
}

/// "PV3I", u32 planned_seq, u16 max_age_ms, u8 flags, u8 reserved (0), u16 count, steps, CRC-32.
pub fn input_parse_v3(buf: &[u8], steps: &mut Vec<Step>, max: usize) -> Result<V3Head, WireErr> {
    steps.clear();
    if buf.len() < V3_HEAD_BYTES + 4 {
        return Err(WireErr::BadLength);
    }
    if &buf[..4] != b"PV3I" {
        return Err(WireErr::BadMagic);
    }
    parse_steps(buf, V3_HEAD_BYTES, steps, max)?;
    // Unknown flags or a used reserved byte: a newer host, refuse rather than half-honour it.
    if buf[10] & !V3_REQUIRE_UNCHANGED != 0 || buf[11] != 0 {
        steps.clear();
        return Err(WireErr::BadHeader);
    }
    Ok(V3Head { planned_seq: get32(&buf[4..]), max_age_ms: get16(&buf[8..]), flags: buf[10] })
}

/// What the board knows about the planned frame when a PV3I batch arrives.
#[derive(Clone, Copy, Debug, Default)]
pub struct Seen {
    pub known: bool,
    pub crc: u32,
    pub captured_us: i64,
    pub newest_crc: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Guard {
    Fresh,
    StaleFrame,
    ScreenChanged,
}

/// max_age_ms 0 skips the age check. Decided before the first step is sent.
pub fn guard(head: &V3Head, seen: &Seen, now_us: i64) -> Guard {
    if !seen.known {
        return Guard::StaleFrame;
    }
    if head.max_age_ms != 0 && now_us - seen.captured_us > head.max_age_ms as i64 * 1000 {
        return Guard::StaleFrame;
    }
    if head.flags & V3_REQUIRE_UNCHANGED != 0 && seen.newest_crc != seen.crc {
        return Guard::ScreenChanged;
    }
    Guard::Fresh
}

// The Pro Micro's 28-byte UART packet (unchanged from the flashed Pro Micro firmware).
// Its REPORT and ABSOLUTE ops are OP_REPORT and OP_ABSOLUTE above.
pub const PM_OPEN: u8 = 1;
pub const PM_RELEASE: u8 = 3;
pub const PM_SIZE: usize = 28;

pub fn pm_encode(op: u8, session: u32, seq: u32, data: &[u8; 12]) -> [u8; PM_SIZE] {
    let mut out = [0u8; PM_SIZE];
    out[0] = 0xaa;
    out[1] = 0x55;
    out[2] = 2;
    out[3] = op;
    out[4..8].copy_from_slice(&session.to_be_bytes());
    out[8..12].copy_from_slice(&seq.to_be_bytes());
    out[12..24].copy_from_slice(data);
    let c = crc32(&out[..24]);
    out[24..28].copy_from_slice(&c.to_be_bytes());
    out
}

/// Some((status, payload)) when `pkt` is a valid ACK for (op, session, seq).
pub fn pm_ack(pkt: &[u8; PM_SIZE], op: u8, session: u32, seq: u32) -> Option<(u8, [u8; 12])> {
    if pkt[0] != 0xaa || pkt[1] != 0x55 || pkt[2] != 2 {
        return None;
    }
    if crc32(&pkt[..24]) != get32(&pkt[24..]) {
        return None;
    }
    if pkt[3] != (op | 0x80) || get32(&pkt[4..]) != session || get32(&pkt[8..]) != seq {
        return None;
    }
    let mut d = [0u8; 12];
    d.copy_from_slice(&pkt[12..24]);
    Some((pkt[12], d))
}

/// Does this REPORT leave anything pressed (a modifier, any of the six keys, a button)?
pub fn report_held(d: &[u8; 12]) -> bool {
    d[0] != 0 || d[8] & 7 != 0 || d[2..8].iter().any(|&k| k != 0)
}

/// From an OPEN ACK: does this Pro Micro take absolute pointer reports?
pub fn pm_absolute(d: &[u8; 12]) -> bool {
    if d[0] != 0 || d[1] != 1 || d[2] & !1 != 0 {
        return false;
    }
    if d[3..].iter().any(|&b| b != 0) {
        return false;
    }
    d[2] & 1 != 0
}

/// Headers of one multipart part on /v2/stream. `same` makes an empty part that says
/// "the screen is unchanged since the JPEG with this CRC": a heartbeat, a few bytes.
/// Starts with the CRLF that ends the previous part, so a part is two writes: this and the JPEG.
pub fn part_header(jpeg_len: usize, seq: u32, crc: u32, captured_us: i64, width: u32, height: u32, same: bool) -> String {
    if same {
        format!(
            "\r\n--frame\r\nContent-Type: image/jpeg\r\nContent-Length: 0\r\nX-Same: 1\r\nX-Seq: {seq}\r\n\
             X-Crc: {crc:08x}\r\nX-Captured-Us: {captured_us}\r\n\r\n"
        )
    } else {
        format!(
            "\r\n--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {}\r\nX-Seq: {seq}\r\nX-Crc: {crc:08x}\r\n\
             X-Captured-Us: {captured_us}\r\nX-Width: {width}\r\nX-Height: {height}\r\n\r\n",
            jpeg_len as u32
        )
    }
}
