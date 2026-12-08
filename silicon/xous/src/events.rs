//! Event register cases (ADR 0027): the four cores write the event register in
//! the same cycles, and the host reads what is left.
//!
//! For each case the host clears the free event bits [23:0], sets the case's
//! start value, loads one program per core and starts the four cores with one
//! write of the BIO control register. Each program writes its mask once to x28
//! (set) or x29 (clear) and then spins. After the plan's wait the host reads
//! SFR_EVENT_STATUS. The reading is `merged` when the specification permits the
//! value with every concurrent write applied, `one-writer` when it is permitted
//! only if any one writer's mask may be the one that takes effect, and `outside`
//! when neither reading of the documents permits it (a finding).

use crate::plan::{EventCase, Plan, EVENT_FREE_MASK};
use crate::run::Bio;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum EventVerdict {
    Merged,
    OneWriter,
    Outside,
}

impl EventVerdict {
    pub fn as_str(&self) -> &'static str {
        match self {
            EventVerdict::Merged => "merged",
            EventVerdict::OneWriter => "one-writer",
            EventVerdict::Outside => "outside",
        }
    }
}

/// One run of an event case on one clock.
#[derive(Clone, Debug)]
pub struct EventReading {
    pub test: String,
    pub clock: String,
    pub repeat: u32,
    pub start: u32,
    /// SFR_EVENT_STATUS, all 32 bits (bits [31:24] are the FIFO level flags).
    pub status: u32,
    pub verdict: EventVerdict,
    pub elapsed_ms: u64,
}

pub fn verdict(case: &EventCase, status: u32) -> EventVerdict {
    if case.merge.allows(status) {
        EventVerdict::Merged
    } else if case.one.allows(status) {
        EventVerdict::OneWriter
    } else {
        EventVerdict::Outside
    }
}

/// Run `case` once with the quantum divider of clock `clock`.
pub fn run_one(plan: &Plan, bio: &mut dyn Bio, case: &EventCase, clock: usize, repeat: u32) -> Result<EventReading, String> {
    let t0 = bio.now_ms();
    let c = &plan.clocks[clock];
    bio.stop_all()?;
    bio.host_event(false, EVENT_FREE_MASK)?;
    if case.start != 0 {
        bio.host_event(true, case.start)?;
    }
    bio.start_together(c.qdiv, &case.programs)?;
    bio.wait_ms(plan.event_wait_ms);
    let status = bio.event_status();
    bio.stop_all()?;
    Ok(EventReading {
        test: case.id.clone(),
        clock: c.id.clone(),
        repeat,
        start: case.start,
        status,
        verdict: verdict(case, status),
        elapsed_ms: bio.now_ms().saturating_sub(t0),
    })
}

/// The transcript line of a reading.
pub fn line(r: &EventReading) -> String {
    format!(
        "event {} {} #{} start={:#08x} status={:#010x} {}",
        r.test,
        r.clock,
        r.repeat,
        r.start,
        r.status,
        r.verdict.as_str()
    )
}

/// `N merged, N one-writer, N outside (of N event readings)`.
pub fn summary(rs: &[EventReading]) -> String {
    let n = |v: EventVerdict| rs.iter().filter(|r| r.verdict == v).count();
    format!(
        "{} merged, {} one-writer, {} outside (of {} event readings)",
        n(EventVerdict::Merged),
        n(EventVerdict::OneWriter),
        n(EventVerdict::Outside),
        rs.len()
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::plan::parse;

    fn case(id: &str) -> EventCase {
        parse(include_str!("../plan.txt")).unwrap().events.into_iter().find(|e| e.id == id).unwrap()
    }

    #[test]
    fn distinct_sets_classify_by_which_writes_landed() {
        let c = case("ev-set-distinct");
        assert_eq!(verdict(&c, 0x0000_000f), EventVerdict::Merged);
        // Only core 0's write kept: permitted when one writer's mask may win.
        assert_eq!(verdict(&c, 0x0000_0001), EventVerdict::OneWriter);
        // The FIFO level flags do not count.
        assert_eq!(verdict(&c, 0xff00_000f), EventVerdict::Merged);
        // A bit no core wrote is outside both readings.
        assert_eq!(verdict(&c, 0x0000_001f), EventVerdict::Outside);
    }

    #[test]
    fn same_bit_sets_permit_one_value() {
        let c = case("ev-set-same");
        assert_eq!(verdict(&c, 0x100), EventVerdict::Merged);
        assert_eq!(verdict(&c, 0x000), EventVerdict::Outside);
    }

    #[test]
    fn distinct_clears_keep_unwritten_start_bits_only_if_one_writer() {
        let c = case("ev-clear-distinct");
        assert_eq!(verdict(&c, 0x00), EventVerdict::Merged);
        assert_eq!(verdict(&c, 0xe0), EventVerdict::OneWriter);
        assert_eq!(verdict(&c, 0x1f0), EventVerdict::Outside);
    }
}
